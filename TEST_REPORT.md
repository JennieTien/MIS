# NCCU Dorm Market 測試報告（QA）

- **測試日期**：2026-12-04
- **受測版本**：commit `c6f8455`（Phase 4）加上本次 QA 修正（修正內容見第 4 節）
- **測試方式**：實際啟動伺服器，以真實 HTTP 請求與真實瀏覽器（Microsoft Edge，headless）操作，並直接查詢資料庫核對結果。**本報告只把實際執行過的測試標為 Pass**；沒有執行的項目列在第 5 節。

---

## 1. 結論摘要

| 測試類別 | 項目數 | Pass | Fail | 說明 |
|---|---|---|---|---|
| API 黑箱測試（SQLite） | 209 | 209 | 0 | `qa/api_qa.py`，真實 HTTP + 查資料庫 |
| API 黑箱測試（PostgreSQL） | 209 | 209 | 0 | 同一份測試，連續 3 次執行皆全數通過 |
| 介面測試（電腦版＋手機版） | 156 | 156 | 0 | `qa/ui_qa.py`，Edge 實際點擊操作 |
| 自動化測試 pytest（SQLite） | 61 | 61 | 0 | 含本次新增 7 項回歸測試 |
| 自動化測試 pytest（PostgreSQL） | 56 | 55 | 0 | 1 項略過：畫質檢查需要 quickjs，該環境未安裝（不涉及資料庫） |
| 伺服器重啟後資料完整性 | 10 張資料表 | 10 | 0 | 重啟前後筆數與內容雜湊完全相同 |
| 伺服器錯誤紀錄 | 8,858 個請求 | — | — | **0 個 HTTP 500、0 個 Traceback**（修正後，SQLite 與 PostgreSQL 合計） |

**整體結論**：測試共發現 **9 個問題，已全部修正並重新測試通過**。最嚴重的 5 個是「多人同時操作」才會出現的問題，而且只在 PostgreSQL（正式部署使用的資料庫）發生，SQLite 開發環境測不出來。尚未解決或無法在本機測試的項目列在第 5 節，最重要的是**真實手機相機掃描**與**真實寄信**。

---

## 2. 測試環境與方法

| 項目 | 內容 |
|---|---|
| 作業系統 | Windows 11 |
| 後端 | FastAPI（uvicorn，單一程序、多執行緒處理請求） |
| 資料庫 | SQLite（全新資料庫）與 PostgreSQL 16（pgserver 暫存資料庫），兩者都完整測試 |
| 瀏覽器 | Microsoft Edge（Chromium），headless，Playwright 操作 |
| 電腦版畫面 | 1366 × 850 |
| 手機版畫面 | 390 × 844、觸控、iPhone User-Agent（**以 Edge 模擬，不是真的 iPhone Safari**） |
| 伺服器模式 | Dev 模式（驗證碼直接顯示在畫面與 API 回應中，不寄信）、AI 為 Demo 模式 |
| 同時操作測試 | 以多執行緒加 Barrier，讓多個請求在同一瞬間送出 |
| 資料核對 | 每個操作後直接以 SQL 查詢資料庫，不只看 API 回應 |

測試資料與你本機 8001 的資料庫完全分開（另開 8010／8011 測試伺服器與全新資料庫）。

**重新執行測試的方式**

```bash
# 1. 以 Dev 模式啟動一台測試用伺服器（使用全新資料夾，避免影響正式資料）
DX_DATA_DIR=./qa_data DX_DEV_MODE=1 DX_SEED_DEMO=1 DX_AI_PROVIDER=demo python -m uvicorn backend.main:app --port 8010

# 2. API 黑箱測試（--db 指向同一個資料庫，用來核對資料）
python qa/api_qa.py --base http://127.0.0.1:8010 --db sqlite:///qa_data/dorm_exchange.db --out api_result.json

# 3. 介面測試（需要 pip install playwright，使用系統已安裝的 Edge）
python qa/ui_qa.py --base http://127.0.0.1:8010 --out ui_result.json --shots ./shots

# 4. 自動化測試（PostgreSQL：先設定 DX_DATABASE_URL=postgresql://...）
python -m pytest -q
```

---

## 3. 測試範圍對照

| 要求的測試內容 | 測試方式 | 項目編號 | 結果 |
|---|---|---|---|
| 登入與權限驗證 | 非政大信箱、偽裝網域、驗證碼錯誤／過期／重複使用、錯 5 次鎖定、30 秒限制、登出、偽造 token、停用帳號、不能自行升級為 Admin | A1–A18 | Pass |
| 不同角色存取正確頁面 | API：未登入 401、角色不符 403、他人資料 404；介面：4 種角色 × 電腦／手機，被拒時顯示「沒有權限」或導向登入 | A19–A55、U1–U103 | Pass |
| 商品新增、修改及查詢 | API：欄位驗證、照片格式、送出條件、撤回、捐贈價格；查詢：關鍵字、價格、類別、排序、SQL 特殊字元；介面：賣家實際走完 4 步驟刊登並預約入庫 | A56–A89、U134–U149 | Pass |
| 商品狀態轉換 | 完整生命週期、非法轉換被拒且狀態不變、品管不通過轉捐贈、每次轉換都有稽核紀錄 | A90–A107 | Pass |
| 商品預訂與取消 | 不能訂自己的、不能重複預訂、每人上限 3 件、取消後 QR 作廢且商品釋出、Admin 取消／未取貨並模擬退款；介面：預訂、選時段、取消 | A108–A131、U104–U133、U150 | Pass |
| 多人同時預訂同一商品 | 7 人同時預訂同一件、同一人同時訂 6 件、5 次同時確認收貨、取消 vs 交付、取消 vs 付款、下架 vs 預訂、搶最後 1 個名額、兩位 Staff 同時品管 | A159–A173 | Pass（**修正後**；修正前 PostgreSQL 有 7 項 Fail，見第 6 節） |
| QR Code 驗證 | 格式、掃描不核銷、竄改／改編號／亂碼／空白、拿別人的 QR、買家自行核銷、未付款不可核銷、重複核銷；介面：手動輸入與**模擬相機畫面實際解碼** | A132–A158、U151–U156 | Pass（真實手機相機未測，見第 5 節） |
| 資料庫資料正確保存 | 每個操作後查資料庫；伺服器重啟前後 10 張資料表比對 | A56–A89、第 7.3 節 | Pass |
| 手機及電腦版介面 | 所有角色的所有頁面與分頁：無 JavaScript 錯誤、無「無法載入」、無水平溢出、返回連結單行、手機底部導覽列可見；並人工檢視截圖 | U1–U81 | Pass（**修正後**；修正前返回連結排版錯誤） |
| API 是否有錯誤 | 錯誤型別、不存在的 ID、壞掉的 JSON、超長輸入、未知參數；檢查伺服器紀錄所有請求 | A174–A189 | Pass，0 個 500 |
| 資料遺失或重複紀錄 | 有效預訂、付款、QR、儲位、入庫預約皆無重複；狀態與訂單、稽核紀錄皆一致；交易紀錄與 Admin 合計和資料庫一致 | A190–A209 | Pass |

---

## 4. 發現的問題與修正內容

### 4.1 程式問題（共 9 個，皆已修正）

| # | 嚴重度 | 問題 | 發生條件 | 修正內容 | 修正後驗證 |
|---|---|---|---|---|---|
| 1 | 高 | **同時按多次「確認收貨」全部成功**：5 次都回傳成功，寫入 5 筆「已預訂 → 已售出」稽核紀錄，賣家收到 5 則通知 | PostgreSQL、同一訂單同時送出確認 | 會改變訂單的動作一律先鎖定訂單列（`SELECT … FOR UPDATE`）並重新讀取最新狀態，第二個請求會看到已完成而被拒（409） | A164–A166 Pass；回歸測試 `test_concurrent_confirm_receipt_only_once` |
| 2 | 高 | **取消與模擬付款同時發生，留下「已取消卻仍有效」的付款**（4 次中 4 次發生），金額會被算進有效交易合計 | PostgreSQL、買家幾乎同時按取消與付款 | 同上：取消、付款都先鎖定訂單；付款看到已取消會被拒，或取消時看到已付款會標記模擬退款 | A168、A196 Pass；`test_cancel_and_mock_pay_at_same_time_leave_no_live_payment` |
| 3 | 高 | **取消與交付同時發生時資料庫死結，交付回傳 HTTP 500**（4 次中 4 次） | PostgreSQL、買家取消時工作人員正好掃描交付 | 所有動作取鎖順序統一為「先訂單、再其他資料」，不再互相等待 | A167、A173 Pass；`test_cancel_and_handover_at_same_time_are_consistent` |
| 4 | 高 | **Admin 下架與買家預訂同時發生，出現「商品已下架，卻有一筆有效預訂」** | PostgreSQL、Admin 把商品改回已入庫的同時有人預訂 | Admin 改狀態前先鎖定商品列並讀取最新狀態 | A170 Pass；`test_admin_delist_and_reserve_at_same_time_are_consistent` |
| 5 | 中 | **兩位工作人員同時品管同一件商品，兩位都成功**：產生 2 筆品管紀錄、2 次上架紀錄 | PostgreSQL、兩台裝置同時送出品管結果 | 品管、轉捐贈、賣家編輯／撤回／取消、入庫報到、取消入庫預約，都先鎖定商品列（再鎖入庫預約，順序一致） | A172 Pass；`test_two_staff_inspecting_same_item_only_one_succeeds` |
| 6 | 中 | **拿別人訂單的 QR Code 交付時，系統顯示「此訂單尚未付款」**，而不是「QR Code 不符」，會誤導工作人員去收款 | 交付一筆未付款訂單、但掃到另一筆訂單的 QR | 交付時先驗證 QR 屬於這筆訂單（不核銷），再檢查付款 | A140 Pass；`test_wrong_qr_reports_mismatch_before_payment` |
| 7 | 中 | **返回連結（‹ 我的預訂、‹ 我的）被擠成一字一行**，手機與電腦版都有，圖示也會消失 | 取貨頁、交易紀錄、通知、入庫預約等頁面 | 返回連結的圖示設定固定尺寸，文字不換行（`frontend/css/style.css`） | 人工檢視截圖；介面測試新增「返回連結單行」檢查，U1–U81 Pass |
| 8 | 中 | **相機掃描元件 jsQR 從外部 CDN 載入**。iPhone Safari 與 Windows 版 Edge 沒有內建 QR 解碼，都要靠它；Open Day 現場網路不穩或擋 CDN 時就無法掃描。另外載入失敗時相機不會關閉 | Staff 用相機掃描取貨／入庫 QR | jsQR 1.4.0（Apache-2.0）放進專案 `frontend/js/vendor/jsQR.js`；改為先準備解碼器再開相機 | U151–U156：**封鎖所有外部網路**仍能解碼成功；`test_qr_scanner_library_served_locally` |
| 9 | 低 | 每個頁面都有一個 favicon 404 錯誤（瀏覽器主控台紅字） | 所有頁面 | 新增 `frontend/favicon.svg` | 介面測試無主控台錯誤 |

**修改的檔案**

- 後端：`backend/services/reservations.py`（新增訂單鎖定 `lock()`、交付先驗證 QR）、`backend/state_machine.py`（新增商品鎖定 `lock_item()`）、`backend/services/qr.py`（新增 `verify_for()`）、`backend/routers/buyer.py`、`backend/routers/staff.py`、`backend/routers/seller.py`、`backend/routers/admin.py`
- 前端：`frontend/css/style.css`、`frontend/js/pages/staff.js`、`frontend/js/vendor/jsQR.js`（新增）、`frontend/favicon.svg`（新增）、`frontend/index.html`
- 測試：`tests/test_qa_regressions.py`（新增 7 項回歸測試）、`qa/api_qa.py`、`qa/ui_qa.py`（新增）

### 4.2 不是程式問題、而是測試預期需修正的項目

第一次執行時有幾項 Fail，檢查後確認程式行為合理，是測試的預期寫得太嚴格，已修正測試：

| 原本的 Fail | 實際行為 | 判斷 |
|---|---|---|
| 「一般訪客看不到倉庫儲位」 | 訪客看得到區域（例如「山上地下室 A 區」），但看不到精確儲位編號 | 符合設計：只有賣家、工作人員、預訂的買家看得到編號。測試改為檢查編號隱藏（A88–A89） |
| 亂碼／空白 QR 回傳 404 而非 400 | 回傳 404「無效的 QR Code」，一樣被拒 | 合理，測試改為預期 404 |
| 介面登入抓錯驗證碼 | 測試用信箱本身含 6 位數字，被誤當成驗證碼 | 測試錯誤，改為讀取「驗證碼為 ……」 |
| 刊登步驟「Step 1 / 4」比對失敗 | 該文字以 CSS 轉成大寫 | 測試錯誤，改為不分大小寫 |
| Staff 頁面 404 主控台錯誤 | 測試故意輸入錯誤 QR，API 正確回傳 404 | 預期行為，不算頁面錯誤 |

---

## 5. 尚未解決的問題與未測試項目

以下項目**沒有實際執行或無法在本機完整測試**，因此不標記為 Pass：

| # | 項目 | 狀態與原因 | 建議 |
|---|---|---|---|
| 1 | **真實手機相機掃描 QR Code** | 已用「模擬相機畫面」實際解碼成功，但沒有在真的手機上測試（對焦、光線、螢幕反光、權限詢問） | Open Day 前用 iPhone 與 Android 各掃一次入庫與取貨 QR |
| 2 | **真實 iPhone Safari／Android Chrome 顯示** | 手機版是用 Edge 模擬 iPhone 尺寸與觸控，不是真的 Safari（WebKit） | 用真機開啟主要頁面確認 |
| 3 | **真實寄送驗證碼信件** | 測試伺服器為 Dev 模式，不寄信；雲端部署無法寄信的問題仍待處理（需要部署平台、網址與錯誤訊息） | 提供雲端部署資訊後一起排查 |
| 4 | 智慧相機、AR 尺寸測量 | 需要真實相機與 AR 支援，本次未測 | 真機測試 |
| 5 | 真實 AI（Claude API） | 未設定 API 金鑰，只測了 Demo 模式 | 取得金鑰後測試 |
| 6 | 真實金流 | 依規格維持模擬交易，未串接 | — |
| 7 | 大量使用者壓力測試 | 只測了最多 7 人同時操作同一筆資料；沒有測數百人同時上線 | 正式上線前視需要做負載測試 |
| 8 | 多台伺服器／多個 worker 部署 | 只測了單一程序。鎖定機制使用資料庫列鎖，理論上可跨程序，但未實測 | 部署時若開多個 worker，再跑一次 PostgreSQL 測試 |
| 9 | 賣家撤回 vs 工作人員報到同時發生 | 修正前後都沒有重現問題；仍已預防性加鎖 | — |
| 10 | 小瑕疵：Staff 掃描結果中「取貨時段」標籤在手機上斷成兩行 | 不影響使用，未修正 | 之後調整欄寬 |
| 11 | 字型由 Google Fonts 載入 | 沒有網路時會改用系統字型，功能不受影響 | 可接受 |

---

## 6. 修正前後對照（PostgreSQL）

用修正前的程式（commit `c6f8455`）跑同一份 API 測試，確認測試確實抓得到這些問題：

| 測試項目 | 修正前 | 修正後（連續 3 次） |
|---|---|---|
| 拿別人訂單的 QR 交付 | Fail：顯示「此訂單尚未付款」 | Pass：顯示「QR Code 與此筆資料不符」 |
| 同時按 5 次確認收貨只成功 1 次 | Fail：5 次都成功 | Pass |
| 同時確認收貨：稽核紀錄只有 1 筆 | Fail：5 筆 | Pass |
| 同時確認收貨：賣家只收到 1 則通知 | Fail：5 則 | Pass |
| 取消與付款同時發生不留下有效付款 | Fail：4 次中 4 次留下 | Pass |
| Admin 下架與預訂同時發生狀態一致 | Fail：1 次「已下架卻有有效預訂」 | Pass |
| 兩位工作人員同時品管只有 1 筆紀錄 | Fail：2 筆品管、2 次上架 | Pass |
| 同時操作沒有 500 錯誤 | Fail：4 個 500（死結） | Pass：0 個 |
| 已取消訂單沒有殘留有效付款 | Fail：4 筆 | Pass |
| 稽核紀錄最後狀態 = 商品目前狀態 | Fail：1 件不一致 | Pass |
| **合計** | **209 項中 10 項 Fail** | **209 項全部 Pass** |

新增的回歸測試在修正前的程式上也跑過：7 項中 6 項 Fail。「同時確認收貨」這項當次剛好沒有撞到競爭時機而通過，但上表 API 測試已在修正前重現該問題。

---

## 7. 詳細測試結果

### 7.1 API 黑箱測試（`qa/api_qa.py`）

同一份測試分別在 SQLite 與 PostgreSQL 執行。「同左」表示兩種資料庫結果相同。測試帳號皆為測試用假帳號（`qa.*`、`ui.*`）。

#### 1. 登入與帳號驗證

| # | 測試項目 | 預期結果 | 實際結果：SQLite | 實際結果：PostgreSQL | 結果 |
|---|---|---|---|---|---|
| A1 | 非政大信箱不能申請驗證碼 | HTTP 400 | HTTP 400 請使用政大信箱（@g.nccu.edu.tw）登入 | 同左 | Pass |
| A2 | 偽裝政大網域（g.nccu.edu.tw.evil.com）被拒 | HTTP 400 | HTTP 400 請使用政大信箱（@g.nccu.edu.tw）登入 | 同左 | Pass |
| A3 | 信箱格式錯誤被拒 | HTTP 400 | HTTP 400 請使用政大信箱（@g.nccu.edu.tw）登入 | 同左 | Pass |
| A4 | 30 秒內重複寄送驗證碼被限制 | HTTP 429 | HTTP 429 請稍候 30 秒再重新寄送 | 同左 | Pass |
| A5 | 驗證碼錯誤被拒 | HTTP 400 | HTTP 400 驗證碼錯誤 | 同左 | Pass |
| A6 | 錯誤 5 次後即使驗證碼正確也被鎖定 | HTTP 429 | HTTP 429 嘗試次數過多，請重新寄送驗證碼 | 同左 | Pass |
| A7 | 過期的驗證碼不能登入 | HTTP 400 | HTTP 400 驗證碼已過期，請重新寄送 | 同左 | Pass |
| A8 | 同一組驗證碼不能重複使用 | HTTP 400 | HTTP 400 驗證碼已過期，請重新寄送 | 同左 | Pass |
| A9 | 新使用者預設角色為 buyer + seller | ['buyer', 'seller'] | ['buyer', 'seller'] | 同左 | Pass |
| A10 | 驗證碼以雜湊保存（資料庫找不到明碼） | code_hash ≠ 明碼 | 未找到明碼 | 同左 | Pass |
| A11 | 登入後可讀取 /api/auth/me | HTTP 200 | HTTP 200 | 同左 | Pass |
| A12 | 使用者不能透過個人資料把自己升級為 admin | roles 不變 | ['buyer', 'seller'] | 同左 | Pass |
| A13 | 宿舍位置只接受山上／山下 | HTTP 400 | HTTP 400 宿舍位置只能是山上或山下 | 同左 | Pass |
| A14 | 登出後舊 token 失效 | HTTP 401 | HTTP 401 請先登入 | 同左 | Pass |
| A15 | 偽造 token 被拒 | HTTP 401 | HTTP 401 請先登入 | 同左 | Pass |
| A16 | 停用帳號的既有 token 立即失效 | HTTP 401 | HTTP 401 請先登入 | 同左 | Pass |
| A17 | 停用帳號不能再申請驗證碼 | HTTP 403 | HTTP 403 此帳號已停用，請聯絡管理員 | 同左 | Pass |
| A18 | Admin 不能設定不存在的角色 | HTTP 400 | HTTP 400 角色只能是 buyer / seller / staff / admin | 同左 | Pass |

#### 2. 角色權限（未登入 401／角色不符 403／他人資料 404）

| # | 測試項目 | 預期結果 | 實際結果：SQLite | 實際結果：PostgreSQL | 結果 |
|---|---|---|---|---|---|
| A19 | 未登入：GET /api/seller/items → 401 | HTTP 401 | HTTP 401 請先登入 | 同左 | Pass |
| A20 | 未登入：POST /api/seller/items → 401 | HTTP 401 | HTTP 401 請先登入 | 同左 | Pass |
| A21 | 未登入：GET /api/buyer/reservations → 401 | HTTP 401 | HTTP 401 請先登入 | 同左 | Pass |
| A22 | 未登入：POST /api/buyer/reservations → 401 | HTTP 401 | HTTP 401 請先登入 | 同左 | Pass |
| A23 | 未登入：GET /api/staff/pickups → 401 | HTTP 401 | HTTP 401 請先登入 | 同左 | Pass |
| A24 | 未登入：POST /api/staff/scan → 401 | HTTP 401 | HTTP 401 請先登入 | 同左 | Pass |
| A25 | 未登入：GET /api/admin/stats → 401 | HTTP 401 | HTTP 401 請先登入 | 同左 | Pass |
| A26 | 未登入：GET /api/admin/users → 401 | HTTP 401 | HTTP 401 請先登入 | 同左 | Pass |
| A27 | 未登入：GET /api/me/transactions → 401 | HTTP 401 | HTTP 401 請先登入 | 同左 | Pass |
| A28 | 未登入：GET /api/notifications → 401 | HTTP 401 | HTTP 401 請先登入 | 同左 | Pass |
| A29 | 未登入可瀏覽公開資料：市集商品列表 | HTTP 200 | HTTP 200 | 同左 | Pass |
| A30 | 未登入可瀏覽公開資料：類別 | HTTP 200 | HTTP 200 | 同左 | Pass |
| A31 | 未登入可瀏覽公開資料：Open Day 活動 | HTTP 200 | HTTP 200 | 同左 | Pass |
| A32 | 未登入可瀏覽公開資料：總覽 | HTTP 200 | HTTP 200 | 同左 | Pass |
| A33 | 只有 buyer 角色：不能上架 | HTTP 403 | HTTP 403 權限不足 | 同左 | Pass |
| A34 | 只有 buyer 角色：不能看賣家商品 | HTTP 403 | HTTP 403 權限不足 | 同左 | Pass |
| A35 | 只有 seller 角色：不能預訂 | HTTP 403 | HTTP 403 權限不足 | 同左 | Pass |
| A36 | 一般使用者：不能使用 Staff 掃描 | HTTP 403 | HTTP 403 權限不足 | 同左 | Pass |
| A37 | 一般使用者：不能看取貨清單 | HTTP 403 | HTTP 403 權限不足 | 同左 | Pass |
| A38 | 一般使用者：不能現場登記 | HTTP 403 | HTTP 403 權限不足 | 同左 | Pass |
| A39 | 一般使用者：不能進 Admin | HTTP 403 | HTTP 403 權限不足 | 同左 | Pass |
| A40 | 一般使用者：不能改系統設定 | HTTP 403 | HTTP 403 權限不足 | 同左 | Pass |
| A41 | Staff：不能進 Admin 設定 | HTTP 403 | HTTP 403 權限不足 | 同左 | Pass |
| A42 | Staff：不能管理帳號 | HTTP 403 | HTTP 403 權限不足 | 同左 | Pass |
| A43 | Staff：不能改商品狀態（Admin 功能） | HTTP 403 | HTTP 403 權限不足 | 同左 | Pass |
| A44 | 只有 staff 角色：不能預訂 | HTTP 403 | HTTP 403 權限不足 | 同左 | Pass |
| A45 | Staff：可以看取貨清單 | HTTP 200 | HTTP 200 | 同左 | Pass |
| A46 | Admin：可以使用 Staff 功能 | HTTP 200 | HTTP 200 | 同左 | Pass |
| A47 | Admin：可以進 Admin | HTTP 200 | HTTP 200 | 同左 | Pass |
| A48 | 被拒絕的設定修改沒有寫入資料庫 | reservation_limit = 3 | 3 | 同左 | Pass |
| A49 | 賣家不能修改別人的商品 | HTTP 404 | HTTP 404 找不到商品 | 同左 | Pass |
| A50 | 賣家不能送出別人的商品 | HTTP 404 | HTTP 404 找不到商品 | 同左 | Pass |
| A51 | 賣家不能取消別人的商品 | HTTP 404 | HTTP 404 找不到商品 | 同左 | Pass |
| A52 | 別人的商品名稱沒有被改 | QA 他人草稿 | QA 他人草稿 | 同左 | Pass |
| A53 | 未上架（草稿）商品對外不可見 | HTTP 404 | HTTP 404 找不到商品 | 同左 | Pass |
| A54 | 草稿商品對其他使用者不可見 | HTTP 404 | HTTP 404 找不到商品 | 同左 | Pass |
| A55 | 賣家本人可以看自己的草稿 | HTTP 200 | HTTP 200 | 同左 | Pass |

#### 3. 商品新增、修改及查詢

| # | 測試項目 | 預期結果 | 實際結果：SQLite | 實際結果：PostgreSQL | 結果 |
|---|---|---|---|---|---|
| A56 | 新增商品為草稿 | draft | draft | 同左 | Pass |
| A57 | 售價不能為負數 | HTTP 422 | HTTP 422 [{'type': 'greater_than_equal', 'loc': ['body', 'price'], 'msg': 'Input should b | 同左 | Pass |
| A58 | 售價不能超過上限 100000 | HTTP 422 | HTTP 422 [{'type': 'less_than_equal', 'loc': ['body', 'price'], 'msg': 'Input should be l | 同左 | Pass |
| A59 | 商品名稱不能超過 60 字 | HTTP 422 | HTTP 422 [{'type': 'string_too_long', 'loc': ['body', 'title'], 'msg': 'String should hav | 同左 | Pass |
| A60 | 不存在的類別被拒 | HTTP 400 | HTTP 400 類別不存在 | 同左 | Pass |
| A61 | 新舊程度只能 1–5 | HTTP 422 | HTTP 422 [{'type': 'less_than_equal', 'loc': ['body', 'seller_condition'], 'msg': 'Input | 同左 | Pass |
| A62 | 尺寸不能為 0 | HTTP 422 | HTTP 422 [{'type': 'greater_than', 'loc': ['body', 'length_cm'], 'msg': 'Input should be | 同左 | Pass |
| A63 | 缺少必填資料時不能送出 | HTTP 400 | HTTP 400 尚未完成：商品名稱、商品類別、至少一張商品照片、售價、已確認的商品描述、外觀新舊程度 | 同左 | Pass |
| A64 | 送出失敗時列出缺少的項目 | 包含 商品名稱、照片、售價 | 尚未完成：商品名稱、商品類別、至少一張商品照片、售價、已確認的商品描述、外觀新舊程度 | 同左 | Pass |
| A65 | 不能上傳非圖片檔 | HTTP 400 | HTTP 400 檔案格式不支援（照片：JPG/PNG/WebP；影片：MP4/WebM/MOV） | 同左 | Pass |
| A66 | 副檔名偽裝成 JPG 的非圖片被拒 | HTTP 400 | HTTP 400 無法讀取此圖片 | 同左 | Pass |
| A67 | 修改的欄位正確寫入資料庫 | QA 書桌燈 334312/300/5/QA牌/M-1 | QA 書桌燈 334312/300/5/QA牌/M-1 | QA 書桌燈 334374/300/5/QA牌/M-1 | Pass |
| A68 | 照片寫入資料庫 | 1 張 | 1 | 同左 | Pass |
| A69 | 改了商品資料後，描述必須重新確認才能送出 | HTTP 400 | HTTP 400 尚未完成：已確認的商品描述 | 同左 | Pass |
| A70 | 資料完整後可以送出 | HTTP 200 | HTTP 200 | 同左 | Pass |
| A71 | 送出後為待入庫品管 | pending_inspection | pending_inspection | 同左 | Pass |
| A72 | 送出後不能直接編輯 | HTTP 409 | HTTP 409 只有草稿狀態可以編輯，請先撤回 | 同左 | Pass |
| A73 | 可以撤回修改 | HTTP 200 | HTTP 200 | 同左 | Pass |
| A74 | 撤回後回到草稿 | draft | draft | 同左 | Pass |
| A75 | 捐贈商品價格固定為 0 | 0 | 0 | 同左 | Pass |
| A76 | 賣家「我的商品」列出自己的商品 | 包含 #57、#58 | [58, 57] | [102, 101] | Pass |
| A77 | 賣家「我的商品」不含別人的商品 | 不含 #56 | 不含 | 同左 | Pass |
| A78 | 關鍵字搜尋 | 只找到 #59 | [59] | [103] | Pass |
| A79 | 最低價格篩選 | 只有 #60 | [60] | [104] | Pass |
| A80 | 最高價格 + 出售篩選 | 只有 #59 | [59] | [103] | Pass |
| A81 | 捐贈篩選 | 包含 #61，全部價格 0 | [(61, 0)] | [(105, 0)] | Pass |
| A82 | 價格由低到高排序 | 遞增 | [0, 120, 2500] | 同左 | Pass |
| A83 | 價格由高到低排序 | 遞減 | [2500, 120, 0] | 同左 | Pass |
| A84 | 公開列表無法用 status 參數看到草稿 | 沒有 draft | Counter({'available': 20}) | Counter({'available': 53}) | Pass |
| A85 | SQL 特殊字元搜尋不會出錯 | HTTP 200 | HTTP 200 | 同左 | Pass |
| A86 | SQL 特殊字元搜尋沒有回傳全部商品 | 0 筆 | 0 | 同左 | Pass |
| A87 | 商品詳情有儲位以外的必要資訊 | title/price/photos/grade | {'title': True, 'price': True, 'photos': True, 'grade': True} | 同左 | Pass |
| A88 | 一般訪客看不到精確儲位編號（只顯示區域） | location.code 為空 | {'id': 322, 'zone': '山上', 'area': 'QA 測試區', 'code': None} | {'id': 381, 'zone': '山上', 'area': 'QA 測試區', 'code': None} | Pass |
| A89 | 賣家本人看得到精確儲位編號 | 有 code | Q34312-02 | Q34374-01 | Pass |

#### 4. 商品狀態轉換

| # | 測試項目 | 預期結果 | 實際結果：SQLite | 實際結果：PostgreSQL | 結果 |
|---|---|---|---|---|---|
| A90 | 未報到前，品管被拒 | HTTP 400 | HTTP 400 請先掃描賣家的入庫 QR Code 完成報到 | 同左 | Pass |
| A91 | 同一商品不能重複預約入庫 | HTTP 409 | HTTP 409 此商品已有入庫預約 | 同左 | Pass |
| A92 | 入庫 QR 拿去核銷別的預約被拒 | HTTP 400 | HTTP 400 QR Code 內容與系統紀錄不符 | 同左 | Pass |
| A93 | 入庫報到 QR 不能重複核銷 | HTTP 409 | HTTP 409 此預約已報到或已取消 | 同左 | Pass |
| A94 | 已報到的商品，賣家不能自行取消 | HTTP 400 | HTTP 400 商品已入庫報到，無法退回草稿 | 同左 | Pass |
| A95 | 已報到的商品，賣家不能撤回 | HTTP 400 | HTTP 400 商品已入庫報到，無法退回草稿 | 同左 | Pass |
| A96 | 品管通過後上架為可預訂 | available | available | 同左 | Pass |
| A97 | Admin 不能把可預訂商品直接改成 sold | HTTP 409 | HTTP 409 不允許的狀態轉換：可預訂 → 已售出 | 同左 | Pass |
| A98 | Admin 不能把可預訂商品直接改成 picked_up | HTTP 409 | HTTP 409 不允許的狀態轉換：可預訂 → 已取貨 | 同左 | Pass |
| A99 | Admin 不能把可預訂商品直接改成 draft | HTTP 409 | HTTP 409 不允許的狀態轉換：可預訂 → 草稿 | 同左 | Pass |
| A100 | Admin 不能設成不存在的狀態 | HTTP 409 | HTTP 409 不允許的狀態轉換：可預訂 → teleported | 同左 | Pass |
| A101 | 非法轉換後狀態不變 | available | available | 同左 | Pass |
| A102 | Admin 可下架回到已入庫 | stored | stored | 同左 | Pass |
| A103 | 已入庫（未上架）商品不能預訂 | HTTP 404 | HTTP 404 找不到商品 | 同左 | Pass |
| A104 | 品管不通過為 rejected | rejected | rejected | 同左 | Pass |
| A105 | 品管不通過的商品不能預訂 | HTTP 404 | HTTP 404 找不到商品 | 同左 | Pass |
| A106 | 賣家同意後轉捐贈／回收 | donation | donation | 同左 | Pass |
| A107 | 每次狀態變更都寫入稽核紀錄 | draft→pending→stored→available→stored→available | draft>pending_inspection → pending_inspection>stored → stored>available → available>store… | 同左 | Pass |

#### 5. 商品預訂與取消

| # | 測試項目 | 預期結果 | 實際結果：SQLite | 實際結果：PostgreSQL | 結果 |
|---|---|---|---|---|---|
| A108 | 賣家不能預訂自己的商品 | HTTP 400 | HTTP 400 不能預訂自己上架的商品 | 同左 | Pass |
| A109 | 不存在的商品不能預訂 | HTTP 404 | HTTP 404 找不到商品 | 同左 | Pass |
| A110 | 預訂後訂單為待取貨、商品為已預訂 | active / reserved | active / reserved | 同左 | Pass |
| A111 | 預訂時發出取貨 QR Code（含圖片） | 有 code 與 image | True | 同左 | Pass |
| A112 | 已被預訂的商品，別人不能再預訂 | HTTP 409 | HTTP 409 此商品已被預訂或目前無法預訂 | 同左 | Pass |
| A113 | 同一人不能重複預訂同一件 | HTTP 409 | HTTP 409 此商品已被預訂或目前無法預訂 | 同左 | Pass |
| A114 | 別人不能查看我的訂單 | HTTP 404 | HTTP 404 找不到預訂 | 同左 | Pass |
| A115 | 別人不能取消我的訂單 | HTTP 404 | HTTP 404 找不到預訂 | 同左 | Pass |
| A116 | 別人不能替我付款 | HTTP 404 | HTTP 404 找不到預訂 | 同左 | Pass |
| A117 | 交付前不能確認收貨 | HTTP 409 | HTTP 409 工作人員交付商品後才能確認收貨 | 同左 | Pass |
| A118 | 已預訂商品 Admin 不能直接改狀態 | HTTP 409 | HTTP 409 已預訂商品請從訂單管理取消或標記未取貨 | 同左 | Pass |
| A119 | 取消後商品回到可預訂 | available | available | 同左 | Pass |
| A120 | 取消後取貨 QR Code 作廢 | revoked | ['revoked'] | 同左 | Pass |
| A121 | 已取消的 QR Code 不能交付 | HTTP 409 | HTTP 409 此預訂不在待取貨狀態 | 同左 | Pass |
| A122 | 已取消的訂單不能再取消 | HTTP 409 | HTTP 409 此預訂目前無法取消 | 同左 | Pass |
| A123 | 已取消的訂單不能付款 | HTTP 409 | HTTP 409 只有待取貨的訂單可以付款 | 同左 | Pass |
| A124 | 已取消的訂單不能選時段 | HTTP 409 | HTTP 409 此預訂無法變更取貨時段 | 同左 | Pass |
| A125 | 取消後別人可以預訂 | HTTP 200 | HTTP 200 | 同左 | Pass |
| A126 | 每人同時最多 3 件（第 4 件被拒） | [200, 200, 200, 409] | [200, 200, 200, 409] | 同左 | Pass |
| A127 | 第 4 件仍是可預訂 | available | available | 同左 | Pass |
| A128 | Admin 標記未取貨：訂單 no_show、商品釋出 | no_show / available | no_show / available | 同左 | Pass |
| A129 | 未取貨時模擬付款標記為退款 | mock_refunded | ['mock_refunded'] | 同左 | Pass |
| A130 | Admin 取消訂單後商品釋出 | available | available | 同左 | Pass |
| A131 | 釋出名額後可再預訂 | 200 | 200 | 同左 | Pass |

#### 6. QR Code 驗證與交付

| # | 測試項目 | 預期結果 | 實際結果：SQLite | 實際結果：PostgreSQL | 結果 |
|---|---|---|---|---|---|
| A132 | QR 內容格式 DX1:pickup:訂單:商品:買家:token | 6 段、用途 pickup | DX1:pickup:35:69:57:NufB48DFCT4_FEoYgeSD | DX1:pickup:61:113:43:7oKK86OoM3RYuYUxxLT | Pass |
| A133 | Staff 掃描可讀到正確訂單 | 訂單 #35、token active | #35 active | #61 active | Pass |
| A134 | 掃描不會核銷 QR | 仍 active | active | 同左 | Pass |
| A135 | 竄改 token 的 QR 被拒 | HTTP 404 | HTTP 404 無效的 QR Code | 同左 | Pass |
| A136 | 改了買家編號的 QR 被拒 | HTTP 400 | HTTP 400 QR Code 內容與系統紀錄不符 | 同左 | Pass |
| A137 | 亂碼 QR 被拒 | HTTP 404 無效的 QR Code | HTTP 404 無效的 QR Code | 同左 | Pass |
| A138 | 空白 QR 被拒 | HTTP 404 無效的 QR Code | HTTP 404 無效的 QR Code | 同左 | Pass |
| A139 | 買家不能自己核銷 QR | HTTP 403 | HTTP 403 權限不足 | 同左 | Pass |
| A140 | 拿別人訂單的 QR 交付被拒 | HTTP 400 | HTTP 400 QR Code 與此筆資料不符 | 同左 | Pass |
| A141 | 出售商品未付款不能交付 | HTTP 409 | HTTP 409 此訂單尚未付款：請買家先完成模擬付款，或由工作人員登記現場收款（模擬） | 同左 | Pass |
| A142 | 未付款被拒時 QR 沒有被核銷 | active | active | 同左 | Pass |
| A143 | 重複付款被拒 | HTTP 409 | HTTP 409 此訂單已完成模擬付款 | 同左 | Pass |
| A144 | 交付後訂單 handed_over、商品仍 reserved | handed_over / reserved | handed_over / reserved | 同左 | Pass |
| A145 | 同一張 QR 不能重複核銷 | HTTP 409 | HTTP 409 此預訂不在待取貨狀態 | 同左 | Pass |
| A146 | 重新掃描已使用的 QR 會顯示 used | used | used | 同左 | Pass |
| A147 | 交付後買家不能取消 | HTTP 409 | HTTP 409 此預訂目前無法取消 | 同左 | Pass |
| A148 | 別人不能替我確認收貨 | HTTP 404 | HTTP 404 找不到預訂 | 同左 | Pass |
| A149 | 確認收貨後訂單 completed、商品 sold | completed / sold | completed / sold | 同左 | Pass |
| A150 | 不能重複確認收貨 | HTTP 409 | HTTP 409 工作人員交付商品後才能確認收貨 | 同左 | Pass |
| A151 | 完成後儲位釋出 | storage_slot_id 為空 | None | 同左 | Pass |
| A152 | 捐贈不能付款 | HTTP 400 | HTTP 400 免費捐贈不需要付款 | 同左 | Pass |
| A153 | 捐贈免付款，確認後為 picked_up | picked_up | picked_up | 同左 | Pass |
| A154 | 捐贈沒有付款紀錄 | 0 筆 | 0 | 同左 | Pass |
| A155 | 現場登記：未註冊的信箱被拒 | HTTP 404 | HTTP 404 請先請同學以政大信箱登入一次平台 | 同左 | Pass |
| A156 | 現場登記成功 | HTTP 200 | HTTP 200 | 同左 | Pass |
| A157 | 現場登記的訂單管道為 walkin | walkin | walkin | 同左 | Pass |
| A158 | 現場收款登記為 onsite_mock | onsite_mock / mock_paid | [('onsite_mock', 'mock_paid')] | 同左 | Pass |

#### 7. 多人同時預訂與同時操作

| # | 測試項目 | 預期結果 | 實際結果：SQLite | 實際結果：PostgreSQL | 結果 |
|---|---|---|---|---|---|
| A159 | 7 人同時預訂同一件：只有 1 人成功 | 1 個 200、其餘 409 | ['200', '409', '409', '409', '409', '409', '409'] | 同左 | Pass |
| A160 | 資料庫中該商品只有 1 筆有效預訂 | 1 | 1 | 同左 | Pass |
| A161 | 只發出 1 張取貨 QR | 1 | 1 | 同左 | Pass |
| A162 | 稽核紀錄只有 1 筆 available→reserved | 1 | 1 | 同左 | Pass |
| A163 | 同一人同時預訂 6 件：最多成功 3 件 | 3 個 200、3 個 409；資料庫 3 筆 | ['200', '200', '200', '409', '409', '409']；資料庫 3 筆 | 同左 | Pass |
| A164 | 同時按 5 次確認收貨：只成功 1 次 | 1 個 200、4 個 409 | ['200', '409', '409', '409', '409'] | 同左 | Pass |
| A165 | 同時確認收貨：稽核紀錄只有 1 筆 reserved→sold | 1 | 1 | 同左 | Pass |
| A166 | 同時確認收貨：賣家只收到 1 則通知 | 1 | 1 | 同左 | Pass |
| A167 | 買家取消與工作人員交付同時發生（4 次）：只有一方成功，狀態一致 | 每次只有 1 個成功；訂單、商品、QR 一致 | 0 次不一致 | 同左 | Pass |
| A168 | 取消與模擬付款同時發生（4 次）：已取消的訂單不會留下有效付款 | 0 次留下有效付款 | 0 次 | 同左 | Pass |
| A169 | 4 人同時搶最後 1 個取貨名額：不超賣 | 1 個 200；資料庫 1 筆 | ['200', '409', '409', '409']；資料庫 1 筆 | 同左 | Pass |
| A170 | Admin 下架與買家預訂同時發生（4 次）：不會出現「已下架卻有有效預訂」 | 每次只有 1 個成功，狀態一致 | 0 次不一致 | 同左 | Pass |
| A171 | 賣家撤回／取消入庫預約與工作人員報到同時發生（4 次）：只有一方成功，狀態一致 | 每次只有 1 個成功 | 0 次不一致 | 同左 | Pass |
| A172 | 兩位工作人員同時品管同一件商品：只有 1 筆品管紀錄 | 1 個 200；品管 1 筆、上架紀錄 1 筆 | ['200', '409']；品管 1 筆、上架紀錄 1 筆 | 同左 | Pass |
| A173 | 所有同時操作（56 個請求）沒有 500 錯誤或連線失敗 | 0 個 | [] | 同左 | Pass |

#### 8. API 錯誤處理（不應出現 500）

| # | 測試項目 | 預期結果 | 實際結果：SQLite | 實際結果：PostgreSQL | 結果 |
|---|---|---|---|---|---|
| A174 | GET /api/items/abc | HTTP 422（不是 500） | HTTP 422 | 同左 | Pass |
| A175 | GET /api/items/99999999 | HTTP 404（不是 500） | HTTP 404 | 同左 | Pass |
| A176 | POST /api/buyer/reservations (not json) | HTTP 422（不是 500） | HTTP 422 | 同左 | Pass |
| A177 | POST /api/buyer/reservations | HTTP 422（不是 500） | HTTP 422 | 同左 | Pass |
| A178 | POST /api/buyer/reservations ({'item_id': 'x'}) | HTTP 422（不是 500） | HTTP 422 | 同左 | Pass |
| A179 | POST /api/buyer/reservations ({'item_id': -1}) | HTTP 404（不是 500） | HTTP 404 | 同左 | Pass |
| A180 | POST /api/buyer/reservations/99999999/cancel | HTTP 404（不是 500） | HTTP 404 | 同左 | Pass |
| A181 | POST /api/staff/scan ({'code': 'DX1:pickup) | HTTP 404（不是 500） | HTTP 404 | 同左 | Pass |
| A182 | POST /api/staff/scan ({'code': 'DX1:pickup) | HTTP 400（不是 500） | HTTP 400 | 同左 | Pass |
| A183 | POST /api/staff/scan ({'code': 'xxxxxxxxxx) | HTTP 404（不是 500） | HTTP 404 | 同左 | Pass |
| A184 | GET /api/items?min_price=abc | HTTP 422（不是 500） | HTTP 422 | 同左 | Pass |
| A185 | GET /api/items?sort=weird | HTTP 200（不是 500） | HTTP 200 | 同左 | Pass |
| A186 | GET /api/items?status=draft,sold,available | HTTP 200（不是 500） | HTTP 200 | 同左 | Pass |
| A187 | PATCH /api/seller/items/99999999 ({'title': 'x'}) | HTTP 404（不是 500） | HTTP 404 | 同左 | Pass |
| A188 | POST /api/staff/pickups/99999999/handover ({'code': 'x'}) | HTTP 404（不是 500） | HTTP 404 | 同左 | Pass |
| A189 | GET /api/nonexistent | HTTP 404（不是 500） | HTTP 404 | 同左 | Pass |

#### 9. 資料庫一致性：沒有遺失或重複紀錄

| # | 測試項目 | 預期結果 | 實際結果：SQLite | 實際結果：PostgreSQL | 結果 |
|---|---|---|---|---|---|
| A190 | 每件商品最多 1 筆有效預訂 | 0 件違反 | 0 | 同左 | Pass |
| A191 | 已預訂商品都有對應的有效預訂 | 0 件遺失 | 0 | 同左 | Pass |
| A192 | 可預訂商品沒有殘留的有效預訂 | 0 件 | 0 | 同左 | Pass |
| A193 | 已完成訂單的商品都是 sold／picked_up | 0 筆不一致 | 0 | 同左 | Pass |
| A194 | sold／picked_up 商品都有已完成的訂單 | 0 件（seed 示範資料除外則另計） | 0 | 同左 | Pass |
| A195 | 沒有重複的有效付款 | 0 | 0 | 同左 | Pass |
| A196 | 已取消／未取貨的訂單沒有殘留有效付款 | 0 | 0 | 同左 | Pass |
| A197 | 捐贈訂單沒有付款紀錄 | 0 | 0 | 同左 | Pass |
| A198 | 已交付的訂單，取貨 QR 都已核銷 | 0 | 0 | 同左 | Pass |
| A199 | 已取消的訂單，取貨 QR 都已作廢 | 0 | 0 | 同左 | Pass |
| A200 | 每筆訂單只有 1 張取貨 QR | 0 筆重複 | 0 | 同左 | Pass |
| A201 | 同一儲位沒有兩件商品 | 0 | 0 | 同左 | Pass |
| A202 | 倉庫中的商品都有儲位 | 0 件遺失儲位 | 0 | 同左 | Pass |
| A203 | 每件商品最多 1 筆有效入庫預約 | 0 | 0 | 同左 | Pass |
| A204 | 本次 44 件商品：稽核紀錄最後狀態 = 商品目前狀態 | 0 件不一致 | [] | 同左 | Pass |
| A205 | 沒有重複的帳號 | 0 | 0 | 同左 | Pass |
| A206 | 買家交易紀錄筆數與資料庫一致 | 4 | 4 | 同左 | Pass |
| A207 | Admin 模擬交易合計與資料庫一致 | 8940 | 8940 | 6750 | Pass |
| A208 | Admin 交易紀錄標示為模擬 | is_mock = true | True | 同左 | Pass |
| A209 | Admin 統計回應正常 | 有內容 | ['items', 'reservations', 'users', 'mock_payment_total', 'status_labels'] | 同左 | Pass |

### 7.2 介面測試（`qa/ui_qa.py`）

每個頁面檢查：頁面載入成功（沒有「無法載入」「找不到頁面」）、沒有 JavaScript 錯誤與主控台錯誤、沒有 HTTP 500、沒有水平溢出、返回連結單行顯示，並存下整頁截圖人工檢視。

#### 1. 各角色頁面顯示（電腦版 1366×850）

| # | 測試項目 | 預期結果 | 實際結果 | 結果 |
|---|---|---|---|---|
| U1 | [desktop] anon：#/market | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U2 | [desktop] anon：#/item/48 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U3 | [desktop] anon：#/openday | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U4 | [desktop] anon：#/donate | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U5 | [desktop] anon：#/login | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U6 | [desktop] buyer：#/market | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U7 | [desktop] buyer：#/buyer | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U8 | [desktop] buyer：#/pickup/24 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U9 | [desktop] buyer：#/reserve/50 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U10 | [desktop] buyer：#/me | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U11 | [desktop] buyer：#/transactions | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U12 | [desktop] buyer：#/notifications | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U13 | [desktop] seller：#/seller | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U14 | [desktop] seller：#/sell | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U15 | [desktop] seller：#/sell/51 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U16 | [desktop] seller：#/me | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U17 | [desktop] seller：#/transactions | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U18 | [desktop] staff：#/staff | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U19 | [desktop] staff：Staff 分頁「scan」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U20 | [desktop] staff：Staff 分頁「dropoff」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U21 | [desktop] staff：Staff 分頁「inventory」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U22 | [desktop] staff：Staff 分頁「slots」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U23 | [desktop] staff：Staff 分頁「pickup」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U24 | [desktop] staff：Staff 分頁「walkin」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U25 | [desktop] admin：#/admin | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U26 | [desktop] admin：Admin 分頁「overview」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U27 | [desktop] admin：Admin 分頁「dates」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U28 | [desktop] admin：Admin 分頁「openday」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U29 | [desktop] admin：Admin 分頁「dropoff」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U30 | [desktop] admin：Admin 分頁「slots」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U31 | [desktop] admin：Admin 分頁「cats」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U32 | [desktop] admin：Admin 分頁「items」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U33 | [desktop] admin：Admin 分頁「orders」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U34 | [desktop] admin：Admin 分頁「users」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U35 | [desktop] admin：Admin 分頁「insp」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U36 | [desktop] admin：Admin 分頁「notify」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U37 | [desktop] admin：Admin 分頁「pay」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U38 | [desktop] admin：Admin 分頁「audit」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |

#### 1. 各角色頁面顯示（手機版 390×844）

| # | 測試項目 | 預期結果 | 實際結果 | 結果 |
|---|---|---|---|---|
| U39 | [mobile] anon：#/market | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U40 | [mobile] anon：#/item/48 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U41 | [mobile] anon：#/openday | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U42 | [mobile] anon：#/donate | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U43 | [mobile] anon：#/login | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U44 | [mobile] anon：底部導覽列可見且在畫面內 | 可見 | visible=True box={'x': 0, 'y': 780, 'width': 390, 'height': 64} | Pass |
| U45 | [mobile] buyer：#/market | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U46 | [mobile] buyer：#/buyer | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U47 | [mobile] buyer：#/pickup/24 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U48 | [mobile] buyer：#/reserve/50 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U49 | [mobile] buyer：#/me | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U50 | [mobile] buyer：#/transactions | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U51 | [mobile] buyer：#/notifications | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U52 | [mobile] buyer：底部導覽列可見且在畫面內 | 可見 | visible=True box={'x': 0, 'y': 780, 'width': 390, 'height': 64} | Pass |
| U53 | [mobile] seller：#/seller | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U54 | [mobile] seller：#/sell | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U55 | [mobile] seller：#/sell/51 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U56 | [mobile] seller：#/me | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U57 | [mobile] seller：#/transactions | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U58 | [mobile] seller：底部導覽列可見且在畫面內 | 可見 | visible=True box={'x': 0, 'y': 780, 'width': 390, 'height': 64} | Pass |
| U59 | [mobile] staff：#/staff | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U60 | [mobile] staff：Staff 分頁「scan」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U61 | [mobile] staff：Staff 分頁「dropoff」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U62 | [mobile] staff：Staff 分頁「inventory」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U63 | [mobile] staff：Staff 分頁「slots」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U64 | [mobile] staff：Staff 分頁「pickup」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U65 | [mobile] staff：Staff 分頁「walkin」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U66 | [mobile] staff：底部導覽列可見且在畫面內 | 可見 | visible=True box={'x': 0, 'y': 780, 'width': 390, 'height': 64} | Pass |
| U67 | [mobile] admin：#/admin | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U68 | [mobile] admin：Admin 分頁「overview」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U69 | [mobile] admin：Admin 分頁「dates」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U70 | [mobile] admin：Admin 分頁「openday」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U71 | [mobile] admin：Admin 分頁「dropoff」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U72 | [mobile] admin：Admin 分頁「slots」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U73 | [mobile] admin：Admin 分頁「cats」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U74 | [mobile] admin：Admin 分頁「items」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U75 | [mobile] admin：Admin 分頁「orders」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U76 | [mobile] admin：Admin 分頁「users」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U77 | [mobile] admin：Admin 分頁「insp」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U78 | [mobile] admin：Admin 分頁「notify」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U79 | [mobile] admin：Admin 分頁「pay」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U80 | [mobile] admin：Admin 分頁「audit」 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U81 | [mobile] admin：底部導覽列可見且在畫面內 | 可見 | visible=True box={'x': 0, 'y': 780, 'width': 390, 'height': 64} | Pass |

#### 2. 不同角色存取頁面的權限

| # | 測試項目 | 預期結果 | 實際結果 | 結果 |
|---|---|---|---|---|
| U82 | [desktop] buyeronly 進入 #/staff | 顯示「沒有權限」 | 沒有權限  此頁面需要 staff 權限。  回首頁 | Pass |
| U83 | [desktop] buyeronly 進入 #/admin | 顯示「沒有權限」 | 沒有權限  此頁面需要 admin 權限。  回首頁 | Pass |
| U84 | [desktop] buyeronly 進入 #/sell | 顯示「沒有權限」 | 沒有權限  此頁面需要 seller 權限。  回首頁 | Pass |
| U85 | [desktop] staffonly 進入 #/admin | 顯示「沒有權限」 | 沒有權限  此頁面需要 admin 權限。  回首頁 | Pass |
| U86 | [desktop] staffonly 進入 #/buyer | 顯示「沒有權限」 | 沒有權限  此頁面需要 buyer 權限。  回首頁 | Pass |
| U87 | [desktop] seller 進入 #/staff | 顯示「沒有權限」 | 沒有權限  此頁面需要 staff 權限。  回首頁 | Pass |
| U88 | [desktop] anon 進入 #/me | 導向登入 | /login | Pass |
| U89 | [desktop] anon 進入 #/buyer | 導向登入 | /login | Pass |
| U90 | [desktop] anon 進入 #/staff | 導向登入 | /login | Pass |
| U91 | [desktop] anon 進入 #/admin | 導向登入 | /login | Pass |
| U92 | [desktop] anon 進入 #/transactions | 導向登入 | /login | Pass |
| U93 | [mobile] buyeronly 進入 #/staff | 顯示「沒有權限」 | 沒有權限  此頁面需要 staff 權限。  回首頁 | Pass |
| U94 | [mobile] buyeronly 進入 #/admin | 顯示「沒有權限」 | 沒有權限  此頁面需要 admin 權限。  回首頁 | Pass |
| U95 | [mobile] buyeronly 進入 #/sell | 顯示「沒有權限」 | 沒有權限  此頁面需要 seller 權限。  回首頁 | Pass |
| U96 | [mobile] staffonly 進入 #/admin | 顯示「沒有權限」 | 沒有權限  此頁面需要 admin 權限。  回首頁 | Pass |
| U97 | [mobile] staffonly 進入 #/buyer | 顯示「沒有權限」 | 沒有權限  此頁面需要 buyer 權限。  回首頁 | Pass |
| U98 | [mobile] seller 進入 #/staff | 顯示「沒有權限」 | 沒有權限  此頁面需要 staff 權限。  回首頁 | Pass |
| U99 | [mobile] anon 進入 #/me | 導向登入 | /login | Pass |
| U100 | [mobile] anon 進入 #/buyer | 導向登入 | /login | Pass |
| U101 | [mobile] anon 進入 #/staff | 導向登入 | /login | Pass |
| U102 | [mobile] anon 進入 #/admin | 導向登入 | /login | Pass |
| U103 | [mobile] anon 進入 #/transactions | 導向登入 | /login | Pass |

#### 3. 實際操作流程（電腦版）

| # | 測試項目 | 預期結果 | 實際結果 | 結果 |
|---|---|---|---|---|
| U104 | [desktop] 介面登入：Dev 模式顯示驗證碼 | 畫面上有 6 位數驗證碼 | 666546 | Pass |
| U105 | [desktop] 介面登入成功並離開登入頁 | 取得 token，網址不是 #/login | / | Pass |
| U106 | [desktop] 介面預訂：成功畫面＋商品變成已預訂 | 顯示「選擇取貨時段」、狀態 reserved | True / reserved | Pass |
| U107 | [desktop] 介面選擇取貨時段並寫入資料庫 | 時段 #14 | 14 | Pass |
| U108 | [desktop] 付款確認框標示為模擬交易 | 包含「模擬」 | 模擬付款？  將記錄 NT$ 520 的模擬付款。這不是真實交易，不會實際扣款。  取消 記錄模擬付款 | Pass |
| U109 | [desktop] 介面模擬付款寫入資料庫 | state = paid | paid | Pass |
| U110 | [desktop] 取貨頁顯示 QR Code 圖片 | ≥ 1 張 | 1 | Pass |
| U111 | [desktop] 付款後取貨頁正常 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U112 | [desktop] Staff 輸入錯誤 QR 顯示錯誤訊息 | 顯示錯誤、沒有交付按鈕 | 無效的 QR Code | Pass |
| U113 | [desktop] Staff 介面交付：訂單變成 handed_over | handed_over | handed_over | Pass |
| U114 | [desktop] 再次掃描同一張 QR：顯示已交付、沒有交付按鈕 | 沒有 #ho 按鈕 | 按鈕數 0 | Pass |
| U115 | [desktop] Staff 掃描結果頁正常 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U116 | [desktop] 介面確認收貨：訂單 completed、商品 sold | completed / sold | completed / sold | Pass |
| U117 | [desktop] 交易紀錄顯示這筆訂單並標示模擬 | 含商品名稱與「模擬」 | 含 | Pass |
| U118 | [desktop] 交易紀錄頁正常 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |

#### 3. 實際操作流程（手機版）

| # | 測試項目 | 預期結果 | 實際結果 | 結果 |
|---|---|---|---|---|
| U119 | [mobile] 介面登入：Dev 模式顯示驗證碼 | 畫面上有 6 位數驗證碼 | 950563 | Pass |
| U120 | [mobile] 介面登入成功並離開登入頁 | 取得 token，網址不是 #/login | / | Pass |
| U121 | [mobile] 介面預訂：成功畫面＋商品變成已預訂 | 顯示「選擇取貨時段」、狀態 reserved | True / reserved | Pass |
| U122 | [mobile] 介面選擇取貨時段並寫入資料庫 | 時段 #14 | 14 | Pass |
| U123 | [mobile] 付款確認框標示為模擬交易 | 包含「模擬」 | 模擬付款？  將記錄 NT$ 520 的模擬付款。這不是真實交易，不會實際扣款。  取消 記錄模擬付款 | Pass |
| U124 | [mobile] 介面模擬付款寫入資料庫 | state = paid | paid | Pass |
| U125 | [mobile] 取貨頁顯示 QR Code 圖片 | ≥ 1 張 | 1 | Pass |
| U126 | [mobile] 付款後取貨頁正常 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U127 | [mobile] Staff 輸入錯誤 QR 顯示錯誤訊息 | 顯示錯誤、沒有交付按鈕 | 無效的 QR Code | Pass |
| U128 | [mobile] Staff 介面交付：訂單變成 handed_over | handed_over | handed_over | Pass |
| U129 | [mobile] 再次掃描同一張 QR：顯示已交付、沒有交付按鈕 | 沒有 #ho 按鈕 | 按鈕數 0 | Pass |
| U130 | [mobile] Staff 掃描結果頁正常 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |
| U131 | [mobile] 介面確認收貨：訂單 completed、商品 sold | completed / sold | completed / sold | Pass |
| U132 | [mobile] 交易紀錄顯示這筆訂單並標示模擬 | 含商品名稱與「模擬」 | 含 | Pass |
| U133 | [mobile] 交易紀錄頁正常 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |

#### 3. 實際操作流程：賣家刊登商品（電腦版）

| # | 測試項目 | 預期結果 | 實際結果 | 結果 |
|---|---|---|---|---|
| U134 | [desktop] 選擇「出售」後建立草稿 | 網址 #/sell/<id> | /sell/53 | Pass |
| U135 | [desktop] 未填資料按下一步會被擋下 | 仍在 Step 1 | True | Pass |
| U136 | [desktop] Step 1 完成進入尺寸測量 | Step 2 / 4 | True | Pass |
| U137 | [desktop] 未勾選確認描述不能送出 | 仍在 Step 4 | True | Pass |
| U138 | [desktop] 介面刊登送出：所有欄位正確寫入資料庫 | ('pending_inspection', 'UI 介面刊登 desktop 333968', 480, 1, 'UI牌', 35, 95) | ('pending_inspection', 'UI 介面刊登 desktop 333968', 480, 1, 'UI牌', 35.0, 95.0) | Pass |
| U139 | [desktop] 送出後導向入庫預約頁 | #/storage/53 | /storage/53 | Pass |
| U140 | [desktop] 介面預約入庫時段 | appointment booked、有入庫 QR | booked | Pass |
| U141 | [desktop] 入庫預約頁正常 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |

#### 3. 實際操作流程：賣家刊登商品（手機版）

| # | 測試項目 | 預期結果 | 實際結果 | 結果 |
|---|---|---|---|---|
| U142 | [mobile] 選擇「出售」後建立草稿 | 網址 #/sell/<id> | /sell/54 | Pass |
| U143 | [mobile] 未填資料按下一步會被擋下 | 仍在 Step 1 | True | Pass |
| U144 | [mobile] Step 1 完成進入尺寸測量 | Step 2 / 4 | True | Pass |
| U145 | [mobile] 未勾選確認描述不能送出 | 仍在 Step 4 | True | Pass |
| U146 | [mobile] 介面刊登送出：所有欄位正確寫入資料庫 | ('pending_inspection', 'UI 介面刊登 mobile 333968', 480, 1, 'UI牌', 35, 95) | ('pending_inspection', 'UI 介面刊登 mobile 333968', 480, 1, 'UI牌', 35.0, 95.0) | Pass |
| U147 | [mobile] 送出後導向入庫預約頁 | #/storage/54 | /storage/54 | Pass |
| U148 | [mobile] 介面預約入庫時段 | appointment booked、有入庫 QR | booked | Pass |
| U149 | [mobile] 入庫預約頁正常 | 載入成功、無 JS 錯誤、無水平溢出 | OK | Pass |

#### 3. 實際操作流程（取消預訂）

| # | 測試項目 | 預期結果 | 實際結果 | 結果 |
|---|---|---|---|---|
| U150 | [mobile] 介面取消預訂：訂單 cancelled、商品回到 available | cancelled / available | cancelled / available | Pass |

#### 4. Staff 以相機掃描 QR Code（模擬相機畫面）

| # | 測試項目 | 預期結果 | 實際結果 | 結果 |
|---|---|---|---|---|
| U151 | [desktop] 相機掃描取貨 QR 並查到訂單 #28（解碼器：jsQR） | 顯示該訂單 | 取貨訂單 #28 待取貨 買家 ui.buyer.333968（ui.buyer | Pass |
| U152 | [desktop] 相機掃描只查詢、不核銷 | token 仍 active | active | Pass |
| U153 | [desktop] 相機掃描不依賴外部 CDN（外部網路全部封鎖） | 沒有嘗試連外部掃描元件 | 無 | Pass |
| U154 | [mobile] 相機掃描取貨 QR 並查到訂單 #28（解碼器：jsQR） | 顯示該訂單 | 取貨訂單 #28 待取貨 買家 ui.buyer.333968（ui.buyer | Pass |
| U155 | [mobile] 相機掃描只查詢、不核銷 | token 仍 active | active | Pass |
| U156 | [mobile] 相機掃描不依賴外部 CDN（外部網路全部封鎖） | 沒有嘗試連外部掃描元件 | 無 | Pass |

### 7.3 伺服器重啟後資料完整性（SQLite）

第一輪 API 測試後停止伺服器、以同一個資料庫重新啟動，比對 10 張資料表的筆數與全部內容的雜湊值：

| 資料表 | 重啟前筆數 | 重啟後筆數 | 內容 | 結果 |
|---|---|---|---|---|
| users | 39 | 39 | 相同 | Pass |
| items | 44 | 44 | 相同 | Pass |
| item_photos | 36 | 36 | 相同 | Pass |
| reservations | 27 | 27 | 相同 | Pass |
| qr_tokens | 61 | 61 | 相同 | Pass |
| mock_payments | 9 | 9 | 相同 | Pass |
| audit_logs | 272 | 272 | 相同 | Pass |
| notifications | 192 | 192 | 相同 | Pass |
| dropoff_appointments | 34 | 34 | 相同 | Pass |
| inspections | 41 | 41 | 相同 | Pass |

重啟後也沒有重複寫入示範資料，公開商品列表正常。

### 7.4 自動化測試（pytest）

| 環境 | 結果 | 說明 |
|---|---|---|
| SQLite | 61 passed | 含 Phase 1–4 全部測試與 `tests/test_qa_regressions.py` 7 項 |
| PostgreSQL | 55 passed、1 skipped | 略過的是畫質檢查（需要 quickjs，該測試環境未安裝，與資料庫無關） |
| PostgreSQL（修正前程式＋新回歸測試） | 6 failed、1 passed | 證明回歸測試抓得到第 4 節的問題 |

### 7.5 伺服器錯誤紀錄

| 伺服器 | 請求數 | HTTP 500 | Traceback |
|---|---|---|---|
| SQLite 測試伺服器（API 測試 + 介面測試） | 6,658 | 0 | 0 |
| PostgreSQL 測試伺服器（修正後，3 次 API 測試） | 2,200 | 0 | 0 |
| PostgreSQL 測試伺服器（修正前） | — | 4（死結） | 4 |

---

## 8. 新功能測試：獨立審核帳號與人工商品審核（2026-12-05）

- **受測版本**：commit `acd2526` 加上本次未提交的變更（審核功能）
- **環境**：Windows 11、SQLite、Microsoft Edge（headless）。Dev 模式測試伺服器使用全新資料夾，與本機正式資料庫分開。審核密碼只在執行時以環境變數提供，沒有寫進程式或報告。
- **PostgreSQL 本次沒有執行**，所以這一節的結果只代表 SQLite。

### 8.1 結果摘要

| 測試類別 | 項目數 | Pass | Fail | 說明 |
|---|---|---|---|---|
| 自動化測試 pytest（SQLite） | 90 | 90 | 0 | 含新增 `tests/test_review.py` 17 項；舊測試已改成新流程（送審 → 核准） |
| API 黑箱測試（SQLite） | 237 | 237 | 0 | `qa/api_qa.py`，加上審核相關檢查與資料庫一致性查詢 |
| 介面測試（電腦版＋手機版） | 250 | 250 | 0 | `qa/ui_qa.py`，賣家送審、審核員從介面登入與核准、賣家看到 QR 並回覆 |
| 伺服器錯誤紀錄 | 4,326 個請求 | — | — | 0 個 HTTP 500、0 個 Traceback |
| 資料庫自動升級 | 2 個資料庫 | 2 | 0 | 見 8.4 |

重新執行 QA 時需提供審核帳密：`--reviewer-user`、`--reviewer-pass`，或環境變數 `DX_QA_REVIEWER_USER`、`DX_QA_REVIEWER_PASS`。伺服器端要設定對應的 `DX_REVIEWER_PASSWORD_HASH`。

### 8.2 指定測試項目對照

| # | 要求 | 結果 | 測試位置 |
|---|---|---|---|
| 1 | Pending 商品不出現在 Marketplace | Pass：列表沒有、商品頁 404（任何篩選條件都只能查公開狀態） | `test_submit_for_review_is_not_public_not_reservable_and_has_no_qr`；API QA 第 3、4 節；UI QA 第 3 節 |
| 2 | 未審核商品不能預訂 | Pass：Draft、Pending、Revision、Rejected 預訂皆被拒，資料庫沒有新增預訂 | 同上；API QA 第 5 節 |
| 3 | Reviewer 核准後商品才公開 | Pass：核准前 404，核准後 Listed、出現在 Marketplace、可預訂 | `test_approve_publishes_and_issues_qr_only_after_approval`；UI QA |
| 4 | QR 只在核准後產生 | Pass：送審、補件、拒絕都沒有 `checkin_tokens`；核准後恰好 1 筆，且記錄對應的審核編號；同時核准兩次只有 1 次成功、只有 1 張 QR | 同上；`test_concurrent_approvals_only_one_succeeds`；API QA 第 9 節 |
| 5 | 拒絕必須填寫原因 | Pass：空白或只有空白字元回 400，狀態不變（資料庫另有 CHECK 限制，未單獨測試） | `test_reject_requires_reason_and_seller_sees_it`；UI QA（不填原因按確定，狀態仍是 Pending） |
| 6 | Seller 可以看到審核結果 | Pass：賣家中心與審核狀態頁顯示結果、原因、時間、審核帳號 | 同上；`test_request_revision_then_resubmit` |
| 7 | Seller 與 Reviewer 可以互傳訊息 | Pass：雙向傳送、未讀數、開啟後標記已讀；其他賣家、買家看不到（404）；未送審前不能傳 | `test_seller_reviewer_messaging`；UI QA |
| 8 | 一般 Seller 無法進入 Reviewer Dashboard | Pass：前端導向審核登入頁；後端所有審核 API 對賣家、買家、Staff、Admin 的 token 都回 401 | `test_regular_users_cannot_use_reviewer_api`；UI QA 第 3 節 |
| 9 | Reviewer 無法執行買賣、交易功能 | Pass：審核 Session 呼叫上架、預訂、付款、Staff、Admin API 都被拒（401），審核後台沒有這些功能 | `test_reviewer_cannot_buy_sell_or_manage`；UI QA（導覽列沒有上架、預訂） |
| 10 | 已入庫與未入庫商品不會混淆 | Pass：核准後是 Listed／未入庫，預訂後是 Reserved／未入庫；報到、入庫確認、品管後才是已入庫；未入庫或未品管不能交付；取消預訂依實際庫存回到 Listed、Stored 或 Available | `test_approved_item_reserved_before_checkin_keeps_stock_separate`、`test_cancel_reservation_restores_status_by_actual_stock`、`test_walkin_only_for_items_in_stock`；API QA 第 9 節 |

### 8.3 其他安全與流程測試

| 項目 | 結果 |
|---|---|
| 登入 Cookie 為 HttpOnly、SameSite=Strict、Path=/api/reviewer；登出後 Session 失效 | Pass |
| 同一 IP 連續 5 次密碼錯誤後鎖定（429），正確密碼也暫時不能登入 | Pass |
| 更換審核密碼或帳號後，舊 Session 立即失效 | Pass |
| 前端程式、`config.py`、`.env.example` 中沒有測試用明文密碼；環境變數只放 `pbkdf2_sha256$` 雜湊 | Pass |
| 修改資料的審核請求沒有 `X-Requested-With` 時被拒（防 CSRF） | Pass |
| 已審核的申請不能再審核（409），所有審核動作都寫入 `review_history` 與 `audit_logs` | Pass |
| 賣家不能改變審核結果：沒有任何賣家 API 能把商品改成 Listed | Pass |
| 要求補件 → 賣家修改 → 重新送審（第 2 輪），審核頁顯示兩輪之間的欄位差異 | Pass |
| 賣家取消送審中的商品，申請標記為撤回、從待審清單消失 | Pass |
| 已預訂、尚未入庫的商品品管未通過：自動取消預訂、模擬退款、商品不再公開 | Pass |

### 8.4 資料庫升級

| 資料庫 | 結果 |
|---|---|
| 本機 `data/dorm_exchange.db` 的複本（含 WAL 檔，13 件商品，沒有 CHECK 限制） | 升級成功，新資料表與新欄位建立，商品資料不變 |
| 模擬舊版資料庫（`items` 有舊版 CHECK 限制） | 依 SQLite 官方步驟重建 `items`，資料列全部保留，`foreign_key_check` 與 `integrity_check` 通過，新狀態可以寫入 |

本機正式資料庫本身沒有被修改；下次啟動伺服器時才會自動升級。

### 8.5 未測試項目

- PostgreSQL：本次沒有執行 pytest、API QA 與升級測試。程式沿用既有的 PostgreSQL 鎖定方式（`FOR NO KEY UPDATE`、條件式 UPDATE、部分唯一索引），但沒有實際驗證。
- 真實 HTTPS 部署下的 `Secure` Cookie（`DX_COOKIE_SECURE=1`）：沒有測試。
- 真實手機瀏覽器：手機版畫面為 Edge 模擬。

---

## 9. 新功能測試：商品尺寸手動輸入與手機 AR 測量（2026-12-05）

- **環境**：Windows 11、SQLite、Microsoft Edge（headless）。Dev 模式測試伺服器使用全新資料夾，與本機正式資料庫分開。
- **重要**：這台電腦沒有 AR 裝置。AR 流程是用**模擬的 WebXR 裝置**（`qa/fake_webxr.js`，只在測試時注入）跑頁面上真實的程式碼：模擬裝置只提供手機位置與點選到的 3D 點，距離與高度仍由正式程式計算。**真實手機的追蹤與準確度尚未測試**。
- PostgreSQL 本次沒有執行。

### 9.1 結果摘要

| 測試類別 | 項目數 | Pass | Fail | 說明 |
|---|---|---|---|---|
| 自動化測試 pytest（SQLite） | 129 | 129 | 0 | 新增 `test_dimensions.py` 16 項、`test_ar_math.py` 23 項 |
| API 黑箱測試 | 237 | 237 | 0 | 舊的上架方式（PATCH 帶尺寸）仍可用 |
| 介面測試（電腦版＋手機版） | 306 | 306 | 0 | 新增尺寸與 AR 流程 56 項 |
| 伺服器錯誤紀錄 | 2,349 個請求 | — | — | 0 個 HTTP 500、0 個 Traceback |
| 資料庫升級 | 2 個資料庫 | 2 | 0 | 見 9.3 |

### 9.2 指定測試項目對照

| # | 情境 | 結果 | 測試位置 |
|---|---|---|---|
| 1 | 手動輸入完整長寬高，可以成功提交 | Pass：儲存為 manual / completed，可以送審 | `test_manual_complete_dims_can_be_submitted`；UI QA |
| 2 | 手動輸入缺少任一尺寸時，無法提交 | Pass：缺長、寬、高任一邊都被拒，狀態維持未測量，送審回 400；介面顯示「高：請填寫」 | `test_missing_dimension_blocks_submit`；UI QA |
| 3 | 手動輸入 0、負數或無效文字時，顯示錯誤 | Pass：介面三個欄位分別顯示「請輸入數字」「必須大於 0」；後端拒絕 0、-5、abc、空白、null、501、NaN、Infinity | `test_invalid_manual_values_rejected`、`test_parse_dim_*`；UI QA |
| 4 | 支援 AR 的裝置可以進入真正的測量流程 | Pass（模擬裝置）：進入 AR 畫面，顯示進度、即時數值；點兩端量出 60 cm、40 cm，垂直射線量出 30 cm | UI QA（模擬 WebXR）；幾何計算 `test_vertical_ray_height` 從 3 個不同位置量 45 cm 皆正確 |
| 5 | 不支援 AR 的裝置會顯示替代提示 | Pass：沒有 WebXR、或有 WebXR 但不支援 AR，都顯示「目前裝置不支援手機 AR 測量，請改用手動輸入」，可一鍵改用手動輸入 | UI QA |
| 6 | 拒絕相機權限時，可以正常返回手動輸入 | Pass：顯示相機權限錯誤，不儲存任何數值（狀態 failed），改用手動輸入後可完成並進下一步 | UI QA；`test_ar_failure_never_stores_partial_values` |
| 7 | 手機測量完成後，可以確認並儲存三個尺寸 | Pass：按確認前資料庫沒有尺寸；按確認後儲存 61.2 × 40 × 30、mobile_ar、測量時間 | UI QA；`test_ar_result_saved_only_when_confirmed_and_complete` |
| 8 | 切換測量方式時，不會混用舊的尺寸資料 | Pass：切換前跳出確認並顯示會清除的尺寸；切換後數值、測量時間清空，另一種方式的 API 回 409 | `test_switching_method_clears_old_values`；UI QA |
| 9 | 商品詳細頁正確顯示尺寸及測量方式 | Pass：顯示「長：61.2 cm、寬：40 cm、高：30 cm」與「測量方式：手機 AR 測量」 | `test_detail_page_shows_dims_and_method`；UI QA |

其他：AR 途中中斷會顯示錯誤，並保留先前已確認的尺寸；AR 畫面的「重新測量」會清除結果、回到第 1 步；送審後不能修改尺寸；資料庫拒絕「完成但缺一邊」「有數值但標示未測量」「不存在的方式」「手動輸入卻有 AR 時間」。

### 9.3 資料庫升級

| 資料庫 | 結果 |
|---|---|
| 本機 `data/dorm_exchange.db` 的複本（沒有 CHECK，14 件商品） | 新增三個欄位並轉換資料：2 件手動 → manual / completed、7 件工作人員實測 → staff / completed、5 件沒有尺寸 → not_measured；資料列不變，連續執行兩次結果相同 |
| 上一版程式（`77af972`）建立的資料庫（有 CHECK），另加入 AR、AR 後手動修改、只填一部分三種舊資料 | 重建 `items`：ar → mobile_ar（保留原本的測量時間）、ar_edited → manual、部分尺寸清空；新 CHECK 生效；`integrity_check`、`foreign_key_check` 通過 |

本機正式資料庫已在重新啟動時自動升級，升級前備份在 `data/backup/dorm_exchange.before-dims-20261205.db`。

### 9.4 未測試項目

- **真實手機的 AR 測量**：追蹤、點選手感、準確度都需要用支援 ARCore 的 Android 手機實測。
- iPhone：瀏覽器不支援 WebXR，只能驗證「不支援」提示與手動輸入。
- PostgreSQL 的升級與測試。


---

## 10. 新功能測試：跨平台網頁測距（參考物拍照測量）（2026-12-05）

- **環境**：Windows 11、SQLite、Microsoft Edge（headless，Playwright）。測試伺服器為 Dev 模式、使用全新資料夾，與本機正式資料庫分開。
- **重要**：這台電腦沒有手機可以測試。相機畫面使用**合成照片**：`qa/synth_scene.py` 用針孔相機模型把紙箱與參考物投影到指定角度，再加上暗光、模糊、雜訊；瀏覽器測試以 Edge 的假相機（`--use-file-for-fake-video-capture`）播放同樣的合成畫面。偵測、四角、計算、上傳、後端重算都是正式程式。**真實手機的相機、鏡頭變形、手震與實際準確度尚未測試**。
- PostgreSQL 本次沒有執行。

### 10.1 結果摘要

| 測試類別 | 項目數 | Pass | Fail | 說明 |
|---|---|---|---|---|
| 自動化測試 pytest（SQLite） | 162 | 162 | 0 | 新增 `test_photo_measure.py`、`test_photo_measure_math.py`（前端／後端公式交叉比對、偵測程式以 quickjs 執行）、AR 方式紀錄 |
| 合成照片偵測 `qa/detect_qa.py` | 122 | 122 | 0 | 4 種參考物 × 6 個角度 × 4 種畫質，另含誤報測試，見 10.3 |
| 測量頁假相機測試 `qa/measure_qa.py` | 58 | 58 | 0 | 完整流程、品管照片、卡片、A4、小標記、太暗、錯誤與權限，見 10.2 |
| 介面測試 `qa/ui_qa.py`（電腦版＋手機版） | 316 | 316 | 0 | 尺寸步驟改為新流程（測量頁、AR 移入測量頁） |
| 測量頁測試伺服器紀錄 | 381 個請求 | — | — | 0 個 HTTP 500、0 個 Traceback |

### 10.2 測量頁測試項目（`qa/measure_qa.py`）

| 類別 | 驗證內容 | 結果 |
|---|---|---|
| 完整流程（校正標記 18 cm） | 選參考物前不能拍照；即時預覽 1.1 秒內偵測到參考物；拍照後自動找到四角（角點誤差 0.93／1.12 px）；拍完相機確實關閉 | Pass |
| 量測準確度 | 寬 59.8 ± 2.6（實際 60）、高 44.9 ± 2.0（實際 45）、長 49.7 ± 1.2（實際 50），實際誤差都在估計誤差內 | Pass |
| 不給假結果 | 兩點太近時顯示原因、不給數字，也不能進下一邊；只拍一張照片時不能確認 | Pass |
| 照片來源 | 正面用假相機拍、側面從相簿選，都能自動偵測；上傳的照片尺寸與點位一致 | Pass |
| 確認與儲存 | 「確認並帶回表單」後回到上架第 2 步；後端存為 `mobile_photo`、三邊數值與畫面相同、角點來源為自動 | Pass |
| 更換參考物 | 已有照片時先詢問，取消則保留結果 | Pass |
| 品管頁 | 送審、入庫後，品管頁顯示長寬高、誤差、角點來源，畫出 2 張照片的參考物框與量測線；未登入（401）、其他使用者都拿不到照片 | Pass |
| 卡片 | 預覽與拍照後都說明需手動對準；對準後結果落在估計誤差內，或明確判為不可靠 | Pass |
| A4 | 即時預覽與拍照都找到 A4；寬 80.1 ± 2.8（實際 80） | Pass |
| 小標記 10 cm | 自動找到；寬 29.9 ± 1.0（實際 30） | Pass |
| 太暗 | 預覽提示光線不足；拍照後不自動給位置，說明原因並可手動對準 | Pass |
| 錯誤與權限 | 相機權限被拒時說明原因並提供相簿選擇；離開頁面時相機關閉；其他使用者不能開別人草稿的測量頁、不能透過 API 寫入；別人已公開的商品顯示「不是你的商品」；未登入導向登入頁 | Pass |
| JavaScript 錯誤 | 每一段流程結束都檢查 console 與頁面錯誤 | 0 個 |

### 10.3 合成照片偵測與量測（`qa/detect_qa.py`）

每種參考物 24 張照片（6 個角度：正面，以及水平轉 15°–35°、上下傾斜 10°–35° 的組合；4 種畫質：正常、暗、模糊、雜訊），另外把同樣 6 個角度的場景拿掉參考物，測試是否誤報。箱寬為紙箱真實寬度。

| 參考物 | 自動找到 | 角點誤差（平均／最大） | 箱寬誤差（平均／最大） | 誤報 |
|---|---|---|---|---|
| 校正標記 10 cm（箱寬 60 cm） | 24/24 | 1.00／1.32 px | 0.40／1.3 cm | 0/6 |
| 校正標記 18 cm（箱寬 120 cm） | 24/24 | 0.91／1.18 px | 0.63／2.3 cm | 0/6 |
| A4 紙（箱寬 120 cm） | 24/24 | 0.77／1.59 px | 0.57／2.1 cm | 0/6 |
| 卡片（箱寬 120 cm，模擬手動對準） | 不自動偵測 | — | 1.26／3.6 cm | 0/6 |

通過條件：角點位置正確，而且「量測被判為不可靠而拒絕」或「實際誤差落在畫面顯示的估計誤差內」。估計誤差太大的照片（例如小標記斜 35° 又模糊）會被拒絕，不給數字。

### 10.4 測試中發現並修正的問題

| # | 問題 | 修正 |
|---|---|---|
| 1 | OpenCV.js 載入後一直卡住：`cv` 物件本身有 `then`，`await` 時會無限等待 | 載入完成時刪除 `cv.then` 再回傳 |
| 2 | 紙箱本身被誤判成 A4 或卡片（長寬比剛好接近） | 先由四角推回真實長寬比（排除透視影響），A4 另外檢查是否為白紙（顏色、亮度均勻、比周圍亮） |
| 3 | 卡片在合成測試中誤報率仍太高 | 卡片不自動偵測，一律請使用者手動對準四角 |
| 4 | 顯示的誤差範圍太窄，部分實際誤差超出 ± 範圍 | 改為 k = 2（約 95%）涵蓋；並依角點來源設定不確定度（自動 1.0 px、手動 1.5 px），避免好的照片被誤判為不可靠 |
| 5 | 已公開的別人商品打開測量頁時訊息不正確 | 測量頁檢查是否為商品擁有者，顯示「不是你的商品」 |
| 6 | 畫面太暗時同時顯示兩次「太暗」 | 畫質提示與參考物提示都是太暗時只顯示一次 |
| 7 | 舊的 UI QA 仍測上架表單內的 AR 按鈕 | 改為測試新流程：上架第 2 步 → 測量頁 → AR 或參考物 |

### 10.5 未測試項目

- **真實手機**：iPhone Safari、Android Chrome 的相機開啟、即時偵測速度、拍照解析度、鏡頭變形與實際準確度都需要實測（步驟見 README「在手機上測試測量」）。
- **Android 真實 AR**：仍只用模擬 WebXR 裝置測過。
- **列印的校正標記**：沒有實際列印並確認比例。
- PostgreSQL 的 `mobile_photo` 升級與測試。

### 10.6 實機測試結果（請填寫）

建議用一個紙箱，先用捲尺量好長寬高，再用手機量測比對。

| 裝置／瀏覽器 | 方式 | 參考物 | 捲尺 長×寬×高（cm） | 手機量測（含 ±） | 誤差 | 問題或備註 |
|---|---|---|---|---|---|---|
| iPhone ／ Safari | 參考物拍照 | A4 紙 | | | | |
| iPhone ／ Safari | 參考物拍照 | 卡片 | | | | |
| Android ／ Chrome | 參考物拍照 | A4 紙 | | | | |
| Android ／ Chrome | AR 測量 | — | | | | |

失敗情況（請勾選畫面是否顯示原因且沒有給出數字）：

| 情況 | iPhone | Android |
|---|---|---|
| 拒絕相機權限 | ☐ | ☐ |
| 參考物拍得很小 | ☐ | ☐ |
| 參考物拍得很斜 | ☐ | ☐ |
| 光線很暗 | ☐ | ☐ |
| 改用手動輸入可以完成 | ☐ | ☐ |

### 10.7 更新：移除列印校正標記（2026-12-05）

依需求，手機測量的參考物只保留 **A4 紙**與**標準尺寸卡片**；校正標記 10 cm／18 cm 與 `#/marker` 列印頁移除，後端只接受 `a4`、`card`（送出校正標記回 422），品管頁仍能顯示舊紀錄。

| 測試 | 結果 | 說明 |
|---|---|---|
| pytest | 154/154 | 少了 8 個校正標記參數案例；新增「校正標記被拒絕」 |
| `qa/detect_qa.py` | 61/62 | 見下方 |
| `qa/measure_qa.py` | 58/58 | 主流程改用 A4：寬 60.0 ± 1.1、高 45.1 ± 1.1、長 49.9 ± 0.5 cm（實際 60、45、50）；新增「參考物只有 A4 與卡片」「列印頁已移除」 |
| `qa/ui_qa.py` | 320/320 | 測量頁顯示 2 種參考物 |

**detect_qa 的 1 項失敗**：A4 在水平轉 -35°、上下 -10°、加雜訊的照片沒有自動找到，回報「找不到參考物」並請使用者手動對準（沒有給出錯誤位置）。偵測程式沒有改變；移除校正標記場景後，共用的隨機數序列改變，A4 照片的背景紋理與雜訊跟著不同，因此發現這個角度並非每次都找得到。A4 其他 23 張：角點誤差平均 0.76／最大 1.59 px、箱寬誤差平均 0.47／最大 2.1 cm，誤報 0/6。

**測試腳本修正**：ui_qa 的審核員登入檢查改為等頁面導向完成再判斷（先前偶爾太早讀取網址；伺服器紀錄顯示登入本身成功）。

### 10.8 新功能：參考物定位框（2026-12-05）

相機畫面左下角加入參考物定位框（A4 210 × 297 mm 預設直放、卡片 85.6 × 53.98 mm 預設橫放，可切換方向），加上四項拍攝提示、A4 的即時對齊判斷，以及結果確認畫面（辨識是否成功、對齊程度、換算比例、照片上的定位框）。定位框只是擺放引導，**不參與尺寸計算**。

| 測試 | 結果 | 說明 |
|---|---|---|
| pytest | 170/170 | 新增 `tests/test_ref_guide.py` 16 項：長寬比、左下角位置（直向、橫向、電腦）、畫面↔照片座標換算與解析度無關、對齊判斷與方向相反 |
| `qa/measure_qa.py` | 93/93 | 新增 35 項，見下方 |
| `qa/ui_qa.py` | 320/320 | 其他功能不受影響 |

measure_qa 新增的瀏覽器測試（Edge 假相機）：
- 定位框看得到、不攔截點擊；實際顯示的長寬比與 A4／卡片相差 < 2%（例：77.5 × 109.7 px = 0.7070，A4 為 0.7071）；位於影片顯示範圍的左下角、按鈕列上方；四項提示文字齊全。
- 「直放／橫放」切換後比例正確；手機橫向（844 × 390）時定位框位置正確、提示框不蓋住定位框；轉回直向會重新配置。
- **A4 擺在定位框內**：即時顯示「已對齊定位框」、對齊燈亮起、框線變綠；結果確認顯示辨識成功與已對齊；換算比例依辨識到的紙張（紙張比框內縮 3 px，比例仍正確），量出箱寬 61.1 ± 3.0 cm（應約 61.0）。
- A4 方向與定位框相反時提示可以切換；相簿照片說明「不是用定位框拍的」、不畫定位框。
- 卡片：不顯示對齊燈；四個角從定位框開始，並說明「不代表卡片的實際位置」；沒有移動就確認會先提醒；取消後仍在對準畫面。

**測試腳本修正**：measure_qa 的 API 用戶端改為不重複使用閒置連線（瀏覽器測試等待較久時，伺服器關閉閒置連線，重用會出現 ReadError；受測伺服器沒有錯誤）。

**未測試**：真實手機的相機畫面比例（直向手機通常輸出直向影像，定位框會較大）、iOS Safari 與 Android Chrome 的實際顯示與轉向。實機測試時請一併確認：

| 項目 | iPhone | Android |
|---|---|---|
| 相機畫面左下角看得到定位框，比例看起來像 A4／卡片 | ☐ | ☐ |
| 手機轉成橫向，定位框仍在左下角、沒有被擋住 | ☐ | ☐ |
| A4 對齊定位框時框線變綠 | ☐ | ☐ |
| 結果確認畫面顯示定位框與辨識到的四個角 | ☐ | ☐ |
