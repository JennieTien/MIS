# NCCU Dorm Market 開發計畫（DEVELOPMENT_PLAN）

對照專案規格書檢查專案後的紀錄：專案架構、資料庫設計、目前進度與開發順序。

- **最後更新**：2026-12-05（新增：跨平台網頁測距（參考物拍照測量），第 6 階段 QA 與文件，待實機確認）
- **團隊已決定**：保留現有技術架構、維持現在的藍灰配色、首頁直接打開市集（不另做介紹頁）

**狀態標示**

| 標示 | 意思 |
|---|---|
| ✅ | 已完成，有自動測試 |
| 🟢 | 程式已完成，但需要實機或外部服務才能驗證，**尚未驗證** |
| 🟡 | Demo 或部分完成，**不是正式功能** |
| ⬜ | 尚未開始 |

---

## 1. 檔案總覽

```
MIS/
├─ backend/                   後端（Python / FastAPI）
│  ├─ main.py                 App 入口、路由註冊、提供前端靜態檔
│  ├─ config.py               讀取環境變數
│  ├─ database.py             資料庫連線（SQLite / PostgreSQL）與鎖定策略
│  ├─ models.py               資料表定義（資料庫結構的唯一來源）
│  ├─ seed.py                 初始資料、既有資料庫自動升級（migrate）
│  ├─ export_schema.py        由 models.py 產生 docs/schema_postgres.sql
│  ├─ state_machine.py        商品狀態機：每種狀態轉換由誰執行、需要什麼條件
│  ├─ auth.py                 政大信箱驗證、登入 token、角色檢查
│  ├─ reviewer_auth.py        商品審核員共用帳號：登入、Session Cookie、鎖定、密碼雜湊工具
│  ├─ serializers.py          API 輸出格式（含儲位公開規則）
│  ├─ settings_store.py       系統設定（日期、上限…）讀寫
│  ├─ routers/                API
│  │  ├─ auth_routes.py       寄送驗證碼、驗證、個人資料
│  │  ├─ public.py            市集、商品、類別、總覽、通知、Open Day 活動資訊、交易紀錄
│  │  ├─ seller.py            刊登、照片、AI、建議價、AR 量測紀錄、Publish Listing、入庫 QR
│  │  ├─ buyer.py             預訂、取貨時段、模擬付款、確認收貨
│  │  ├─ staff.py             取貨 QR、品管、倉儲庫存、交付、現場現貨
│  │  ├─ warehouse.py         入庫 QR 掃描報到、確認交付、閘門紀錄
│  │  ├─ admin.py             設定、類別、時段、儲位、使用者、統計、廣播
│  │  └─ reviewer.py          審核後台 API（只能審核、私訊、看紀錄）
│  └─ services/
│     ├─ reservations.py      預訂鎖定、取消、交付、確認收貨
│     ├─ payments.py          模擬付款、模擬退款（非真實金流）
│     ├─ qr.py                QR token 產生與一次性核銷
│     ├─ mailer.py            SMTP 寄送驗證碼
│     ├─ review.py            送審、核准／拒絕／要求補件、審核紀錄、賣家↔審核員私訊
│     ├─ checkin.py           入庫 QR 產生（只在核准後）、掃描報到驗證、確認交付、庫存紀錄
│     ├─ gate.py              Gate Access Service（Mock Gate Demo；實體閘門介面）
│     ├─ timeslots.py         時段是否已結束
│     ├─ reminders.py         自動提醒（站內通知）
│     ├─ ai_vision.py         商品辨識、外觀評級、照片品質（Demo / Claude）
│     ├─ ai_copywriter.py     商品描述（Demo 範本 / Claude）
│     ├─ ai_status.py         AI 服務狀態與連線測試（給 Admin）
│     ├─ pricing.py           建議售價（規則估算，非 AI）
│     └─ photo_measure.py     參考物拍照測量：後端重算單應矩陣、誤差估計、拒絕不可靠結果
├─ frontend/                  前端（原生 HTML / CSS / JS，不需建置）
│  ├─ index.html
│  ├─ css/style.css
│  └─ js/
│     ├─ app.js               路由與導覽列
│     ├─ api.js               呼叫後端 API
│     ├─ ui.js                共用元件（商品卡、標籤、倒數、對話框）
│     ├─ ar.js                手機 AR 測量（WebXR hit-test、AR 畫面、錯誤處理）
│     ├─ measure_math.js      尺寸計算：手動輸入驗證、兩點距離、垂直射線量高、3D 投影
│     ├─ photo_measure_math.js 參考物拍照測量：單應矩陣、像素→公分、誤差估計（與後端相同公式）
│     ├─ marker_detect.js     以 OpenCV.js 偵測 A4 紙、角點精修、即時畫面檢查
│     ├─ photo_editor.js      照片上拖曳四角與點選兩端（含放大鏡）、顯示拍攝時的定位框
│     ├─ ref_guide.js         參考物定位框：依實際長寬比放在畫面左下角、畫面↔照片座標換算、對齊程度
│     ├─ vendor/opencv.js     OpenCV.js 4.10.0（本機提供，不需網路）
│     ├─ scanner.js           相機掃描 QR（BarcodeDetector／本機 jsQR）
│     ├─ camera.js            相機可用性檢查（測量頁使用）
│     ├─ camera_quality.js    測量頁即時畫質檢查（亮度、反光、清晰度、晃動；非 AI）
│     └─ pages/               market, item, sell, seller, listing（審核狀態／入庫 QR）, review（審核後台）, checkin（倉庫報到機）,
│                             buyer, reserve, pickup,
│                             openday（活動頁）, donate（捐贈區）, transactions（交易紀錄）,
│                             staff, admin, login, me, notifications, landing（首頁＝市集）,
│                             measure（手機測量頁）
├─ tests/
│  ├─ conftest.py             測試環境（暫存資料庫、示範帳號）
│  ├─ test_flows.py           登入、權限、完整交易流程、併發預訂
│  ├─ test_phase1.py          類別分區、尺寸篩選、舊資料庫升級
│  ├─ test_phase2.py          重要日期、提醒、入庫與品管順序、倉儲庫存
│  ├─ test_warehouse_checkin.py  上架必填、入庫 QR、閘門、重複報到、確認交付、同時操作、資料庫限制
│  ├─ test_dimensions.py      尺寸二選一：手動輸入、AR 結果、失敗、切換、資料庫限制
│  ├─ test_ar_math.py         AR 幾何計算與手動輸入驗證（以 quickjs 執行前端程式）
│  ├─ test_photo_measure.py   參考物拍照測量 API：上傳、重算、拒絕、權限、照片存取
│  ├─ test_photo_measure_math.py 前端與後端測量公式交叉比對、偵測程式（quickjs）
│  ├─ test_review.py          審核帳號登入與權限、送審／核准／拒絕／補件、私訊、同時核准、庫存狀態分離
│  ├─ test_qa_regressions.py  QA 發現問題的回歸測試
│  ├─ test_phase3.py          AI 辨識／評級、描述、建議價、AR 量測紀錄、AI 服務狀態
│  ├─ test_camera_quality.py  相機畫質檢查（以 quickjs 執行前端程式）
│  └─ test_phase4.py          Open Day、取貨時段、QR 交付、捐贈、模擬付款、交易紀錄（完整流程）
├─ docs/schema_postgres.sql   PostgreSQL DDL（自動產生）
├─ data/                      本機資料庫與上傳照片（不進 git）
├─ requirements.txt           Python 套件
├─ Dockerfile、docker-compose.yml、.env.example
├─ qa/                       黑箱 API QA、瀏覽器 UI QA、合成照片偵測 QA（detect_qa / synth_scene）、測量頁假相機 QA（measure_qa）
└─ README.md、SMTP_SETUP.md、DEVELOPMENT_PLAN.md、TEST_REPORT.md
```

## 2. 技術與套件

| 層 | 技術 | 說明 |
|---|---|---|
| 後端 | Python 3.11+、FastAPI、Uvicorn、SQLAlchemy 2、Pydantic 2 | REST API，所有規則在後端驗證 |
| 資料庫 | SQLite（預設）／PostgreSQL | 設定 `DX_DATABASE_URL` 或 `DATABASE_URL` 即改用 PostgreSQL（驅動：psycopg 3） |
| 前端 | 原生 HTML / CSS / ES Modules | 沒有 npm 套件、不需建置；由 FastAPI 直接提供 |
| 圖片 | Pillow | 照片品質檢查、送 AI 前壓縮 |
| QR Code | `qrcode`（後端產生）；瀏覽器 BarcodeDetector 或 jsQR（掃描） | jsQR 在需要時**從 CDN 載入**，Staff 裝置需能上網 |
| 寄信 | Python 內建 smtplib | |
| AI（選配） | `anthropic` SDK | 只有 `DX_AI_PROVIDER=claude` 時才會使用 |
| 測試 | pytest、httpx | 同一套測試可在 SQLite 與 PostgreSQL 執行 |
| 部署 | Docker | |

**為什麼不換成規格建議的 React + Node + Supabase**：規格寫的是「目前專案沒有既定架構時」才建議那套技術。本專案已有可運作的架構和測試，規格也要求不覆蓋已完成的程式碼，開發機也沒有安裝 Node.js。因此保留現有架構，只補上 PostgreSQL 支援。

## 3. 已完成的功能

| 規格功能 | 狀態 | 說明 |
|---|---|---|
| F1 政大信箱驗證 | ✅ | 只限 `@g.nccu.edu.tw`；6 位數驗證碼 10 分鐘有效、單次使用、30 秒內不能重寄、錯 5 次失效 |
| 　寄出真實驗證信 | 🟢 | 本機搭配 Gmail SMTP 已實測收信成功；**雲端部署版寄不出去，原因尚未確認**（見第 7 節） |
| F2 倒數、重要日期 | ✅ | 退宿、上架截止、開學入宿、Open Day 顯示在賣家、買家、「我的」頁頂端；Admin 設定時檢查日期順序 |
| 　站內通知、Admin 廣播 | ✅ | |
| 　自動提醒 | ✅ | 上架截止前（全體）、退宿前「已上架但尚未入庫」、開學前確認預訂；每則只發一次，Admin 可關閉、調整天數、手動立即執行 |
| F3 刊登（出售／捐贈、照片、類別） | ✅ | 類別分「大型家電／生活用品」兩區 |
| F3 AI 商品辨識（類別、名稱、品牌、型號、補拍建議） | ⛔ 已從上架頁移除 | 2026-12-05 依需求移除上架第 1 步的「AI 智慧品管」。後端 API（`POST /api/seller/items/{id}/ai/analyze`）與 Demo／Claude 程式保留，目前沒有畫面使用
| F5 AI 外觀評級（Like New / Good / Fair / Poor） | ⛔ 已從上架頁移除 | 同上；外觀改由賣家自評星數，品管時由工作人員判定
| 智慧相機（拍攝引導＋即時畫質檢查） | ⛔ 已移除 | 2026-12-05 依需求移除。上架照片改為「從相簿或檔案選擇」與「直接拍照」（系統相機）。即時畫質檢查（`camera_quality.js`）仍用於測量頁
| F4 商品尺寸：手動輸入／手機 AR 測量（二選一） | ✅ / 🟢 | 手動輸入有逐欄錯誤提示；手機測量用 WebXR（hit-test 量長寬、垂直射線量高），使用者確認後才儲存；切換方式會清除舊數值；記錄測量方式、狀態與時間。流程已用模擬 WebXR 裝置測試，**尚未在真實手機上驗證** |
| F5 人工品管（最終決定由工作人員） | ✅ | AI 永遠不會判定電器功能；未測試標示 Not Tested |
| F6 按鈕式問答 + 商品描述 | ✅ / 🟡 | 範本組合賣家提供的事實（含品牌型號），標示「Demo・範本組合（非 AI）」，可直接修改；修改後標示為手動撰寫。Claude 潤飾版本未串接 |
| F6 AI 行銷口吻描述（選用） | ✅ / 🟡 | 上架第 4 步：一般描述與行銷描述兩個區塊（桌面並排、手機上下），賣家選擇公開哪一則、可修改、可重新生成；未選擇就公開一般描述。Demo 為「依類別情境＋實際尺寸推算擺放建議」的範本組合（非 AI）；Claude 版本只用賣家提供的事實，程式邏輯以假用戶端測試，**尚未以真實金鑰驗證** |
| 大型商品推車租借提醒 | ✅ | Admin「推車租借」分頁設定是否啟用、單邊尺寸門檻、體積門檻與租借地點／方式／時間／注意事項；商品詳細頁與預訂確認頁依最新設定即時判斷（任一邊 > 門檻 或 長×寬×高 > 門檻），缺尺寸不判斷；未設定地點時只顯示「推車可向宿舍服務台登記借用」 |
| F6 建議售價 | ✅ | 規則估算（非 AI）：平台同類成交中位數（≥ 3 筆）或 Admin 參考價 × 外觀係數 × 使用年限係數，顯示計算步驟與 ±15% 範圍；沒有資料就不給數字 |
| AI 服務狀態 | ✅ | Admin 總覽顯示各功能目前來源（Demo／Claude／規則／裝置）、是否有金鑰、最近一次真實 AI 結果；Claude 模式可「測試連線」（不計費） |
| F7 送出審核 → 人工審核 → 入庫 QR Code | ✅ | 必填欄位齊全才能送審（Pending Review，不公開、不能預訂、沒有 QR）；**Reviewer 核准後**才變成 Listed（公開、可預訂），同時由後端產生綁定 Listing ID + Seller ID 的入庫 QR（只含隨機 token，不含個資），可下載／分享 |
| 商品審核員（Reviewer）獨立帳號 | ✅ | 共用帳密由伺服器環境變數設定（只存 PBKDF2 雜湊）；HttpOnly Session Cookie；登入失敗鎖定；只能審核、私訊、看紀錄，不能買賣或改設定（前端路由與後端 API 都檢查） |
| 審核後台（Overview／Pending／Approved／Rejected／Revision／Messages／History） | ✅ | 審核詳細頁顯示照片、所有欄位、AI 分析、賣家說明、歷次送審差異、歷史與私訊；Approve／Reject（必填原因）／Request Revision（必填說明）；防止重複審核。審核未通過（Reject）的商品，賣家可修正照片與資料後重新送審（2026-12-10 起） |
| 賣家「My Review Status」與審核私訊 | ✅ | 各階段件數、拒絕原因、補件要求、修改後重新送審；每件商品一個賣家↔審核員對話，含時間與未讀數 |
| F8 倉庫 QR 報到、閘門、確認交付、品管 | ✅ | 掃描驗證成功才開閘門並記錄；掃描只代表報到，工作人員確認放入儲位後才是 Stored，品管通過才是 Available；失敗、重複掃描一律拒絕且不改狀態；每次掃描都有紀錄。閘門為 **Mock Gate Demo**（未連接實體設備）；相機掃描為 🟢（需實機） |
| 倉儲庫存管理 | ✅ | Staff「倉儲庫存」：在庫商品、儲位、入庫時間、預訂／取貨資訊，可移動儲位（已預訂的買家會收到通知） |
| F9 買家 Dashboard | ✅ | 開學倒數、可預訂件數、預訂清單 |
| F10 市集（搜尋、篩選、排序、規格比較） | ✅ | 類別、價格／免費、外觀、自訂長寬高、功能測試、供應狀態 |
| F11 線上預訂（防重複） | ✅ | 8 個人同時搶同一件只有 1 人成功（SQLite 與 PostgreSQL 都測過） |
| F12 Open Day 活動頁 | ✅ | 不需登入：活動名稱、介紹、日期（取自取貨時段）、地點、各時段剩餘名額、即時庫存與可領捐贈數、取貨流程 |
| F12 Open Day 時段管理與選擇 | ✅ | Admin 可新增、編輯日期／時間／地點／名額（不能低於已預約）、刪除無人選擇的時段；修改時通知已選的買家。買家不能選已結束或額滿的時段 |
| F13 Staff QR 掃描與取貨核銷 | ✅ | QR 由後端驗證（竄改、拿錯訂單都會被拒）；條件式 UPDATE 確保只能核銷一次，4 位工作人員同時掃描只有 1 次成功。相機掃描為 🟢（需實機） |
| 訂單完成規則 | ✅ | 交付後訂單為「已交付」、商品仍是「已預訂」；買家確認收貨後訂單才 Completed、商品才 Sold（捐贈為 Picked Up） |
| 捐贈（Donation Area） | ✅ | 捐贈區頁面、NT$0、不需也不能付款；品管未通過可轉捐贈 |
| 金流（Mock Payment） | 🟡 | **模擬交易**：買家可線上模擬付款，或 Open Day 由工作人員登記現場收款；出售商品未付款不能交付；取消或未取貨會標記模擬退款。每筆訂單只能有一筆有效付款。所有畫面標示「模擬交易」，不會宣稱已實際扣款或撥款 |
| 交易紀錄 | ✅ | 買家（購買、捐贈領取）、賣家（出售、捐贈）、Admin（全部模擬交易、有效與退款合計） |
| Admin 統計、品管、倉儲、Open Day 管理 | ✅ | |
| 操作紀錄（audit log） | ✅ | 每次狀態轉換都記錄 |

## 4. 缺少的功能

| 規格 | 缺少什麼 | Phase |
|---|---|---|
| F3/F5 | 實際連上 Claude 驗證辨識、評級、描述（程式已完成，需要 API 金鑰） | 3（待金鑰） |
| 金流 | 真實金流（需合法金流商合約）；目前維持模擬 | 之後 |
| 頁面 | 規格的「AR Measurement」已整合在刊登流程中；「Storage Reservation」已由 QR 入庫報到取代 | — |
| 閘門 | 實體閘門硬體串接（目前只有 Mock Gate Demo 與控制器介面） | 之後 |
| 資料庫 | Row Level Security：不採用，理由見 5.4 | — |

## 5. 資料庫設計（PostgreSQL）

可執行的完整 DDL：[`docs/schema_postgres.sql`](docs/schema_postgres.sql)，由 `python -m backend.export_schema > docs/schema_postgres.sql` 從 `backend/models.py` 產生，已在 PostgreSQL 實際執行驗證。修改資料表時改 `models.py`，再重新產生 SQL 與下方欄位表。

### 5.1 規格的 11 張表與實際資料表

| 規格 | 實際資料表 |
|---|---|
| Users | `users`、`email_codes`、`auth_tokens` |
| Products | `items`、`item_photos`、`categories`、`ai_analyses` |
| Orders | `reservations` |
| Notifications | `notifications`、`reminder_logs`（自動提醒發送紀錄，防止重複）、`reviewer_notifications`（給審核員） |
| Reviewer 認證 | 帳密不入資料庫（環境變數，只存雜湊）；`reviewer_sessions`（只存 Session token 雜湊）、`reviewer_login_attempts`（登入失敗鎖定） |
| Product_Reviews | `product_reviews`（每次送審一筆，含送審當下的資料快照與審核結果） |
| Review_History | `review_history` |
| Review_Conversations / Review_Messages | `review_conversations`（每件商品一個）、`review_messages` |
| Important_Dates | `system_settings`（`move_out_date`、`semester_start_date`、`listing_deadline`） |
| QR_Codes / Checkin_Tokens | `checkin_tokens`（入庫 QR）、`qr_tokens`（取貨 QR） |
| Warehouse_Checkin_Records | `warehouse_checkin_records` |
| Gate_Access_Logs | `gate_access_logs` |
| Warehouse_Inventory | `warehouse_inventory` + `storage_slots`（`items.storage_slot_id` 為目前儲位） |
| （已停用） | `dropoff_slots`、`dropoff_appointments`：舊的預約入庫流程，保留歷史資料，程式不再讀寫 |
| Quality_Inspections | `inspections` |
| Pickup_Records | `reservations.handed_over_at / handed_over_by`、`qr_tokens.used_at / used_by` |
| Open_Day_Events | `openday_slots` + `system_settings`（`open_day_name`、`open_day_location`） |
| Payment_Records | `mock_payments`（模擬） |
| （額外） | `audit_logs`（操作紀錄）、`qr_tokens`（QR 憑證） |

### 5.2 資料關聯

- 一位使用者（`users`）可刊登多件商品：`items.seller_id → users.id`
- 一件商品有多張照片、多筆 AI 分析、多筆品管紀錄：`item_photos / ai_analyses / inspections.item_id → items.id`
- 每筆品管記錄經手的工作人員：`inspections.staff_id → users.id`
- 一件商品可有多筆歷史預訂，但**同時只能有一筆有效預訂**（部分唯一索引 `uq_reservation_item_open`）
- 一筆預訂對應一位買家、一件商品、一個取貨時段：`reservations.buyer_id / item_id / pickup_slot_id`
- 入庫 QR 綁定商品與賣家：`checkin_tokens.item_id / seller_id`；每件商品同時只有一張有效 QR（`uq_checkin_token_item_active`）
- 報到紀錄：`warehouse_checkin_records.token_id`（UNIQUE，一張 QR 只能報到一次）、`item_id`、`seller_id`、`storage_slot_id`；同一商品同時只有一筆待確認（`uq_checkin_record_item_arrived`）
- 庫存紀錄：`warehouse_inventory.item_id / seller_id / checkin_record_id / storage_slot_id`；同一商品、同一儲位同時只有一筆 in_stock
- 閘門紀錄：`gate_access_logs.token_id / item_id / seller_id / checkin_record_id`（失敗的掃描可能沒有對應資料）；CHECK 保證只有 granted 才能 opened
- 商品通過品管才會分配儲位：`items.storage_slot_id → storage_slots.id`；一個儲位同時只放一件在庫商品（`uq_item_slot_in_use`）
- 一筆出售預訂最多一筆**有效**模擬付款（部分唯一索引 `uq_payment_reservation_paid`），取消後可保留已退款紀錄：`mock_payments.reservation_id → reservations.id`、`mock_payments.payer_id → users.id`
- 取貨 QR 憑證：`qr_tokens.purpose = 'pickup'` + `ref_id` 指向預訂（`dropoff` 為舊資料）
- 自動提醒紀錄：`reminder_logs.user_id → users.id`（NULL = 全體廣播）；`(kind, ref_key)` 唯一，同一則提醒只發一次

### 5.3 防止重複預訂、超額、重複核銷

1. 預訂：`UPDATE items SET status='reserved' WHERE id=? AND status='available'`，影響筆數不是 1 就拒絕
2. 部分唯一索引：同一商品只能有一筆 `active / handed_over` 預訂
3. 每人預訂上限、時段容量：SQLite 以 `BEGIN IMMEDIATE` 序列化；PostgreSQL 以 `SELECT … FOR UPDATE` 鎖定買家列與時段列
4. QR 核銷：`UPDATE qr_tokens SET status='used' WHERE id=? AND status='active'`；QR 上的編號必須與資料庫紀錄一致；交付時鎖定訂單列，並確認商品仍是 reserved、出售商品已付款（模擬）
8. 模擬付款：部分唯一索引 `uq_payment_reservation_paid`，同一筆訂單同時送出多次付款只會成功一次
5. 儲位：品管與移動儲位時鎖定儲位列，並有部分唯一索引 `uq_item_slot_in_use`
6. 狀態同步：賣家撤回、取消，或 Admin 取消商品時，入庫 QR 一併作廢；商品離開倉庫（售出、品管未通過、取消）時庫存紀錄標記 released、儲位釋出
9. 入庫報到：先鎖商品列、再鎖 QR 列（PostgreSQL `FOR NO KEY UPDATE`），條件式 `UPDATE checkin_tokens SET status='used' WHERE id=? AND status='active'`，再加上 `token_id` UNIQUE；驗證失敗整個交易回滾，另以新交易寫入失敗紀錄
7. CHECK 限制：狀態值、價格 ≥ 0、捐贈品價格必須為 0、尺寸 > 0、容量 > 0

### 5.4 Row Level Security

RLS 是給「瀏覽器直接連資料庫」的架構用的（例如 Supabase 前端直接查詢）。本專案的瀏覽器不會直接接觸資料庫，所有讀寫都經過後端，由後端依角色檢查權限（`auth.py`、`state_machine.py`），並有自動測試。因此目前不啟用 RLS。若日後改成前端直連資料庫，再依擁有者欄位（`items.seller_id`、`reservations.buyer_id`、`notifications.user_id`）撰寫 policy。

### 5.5 各資料表欄位

#### `categories`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `name` | VARCHAR(50) | ✔ |  |  |
| `slug` | VARCHAR(50) | ✔ | UNIQUE |  |
| `is_electric` | BOOLEAN | ✔ |  | `false` |
| `section` | VARCHAR(20) | ✔ |  | `daily` |
| `reference_price` | INTEGER |  |  |  |
| `sort` | INTEGER | ✔ |  | `0` |
| `active` | BOOLEAN | ✔ |  | `true` |

#### `dropoff_slots`（已停用，保留歷史資料）

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `dorm_area` | VARCHAR(10) | ✔ |  |  |
| `date` | DATE | ✔ |  |  |
| `start_time` | VARCHAR(5) | ✔ |  |  |
| `end_time` | VARCHAR(5) | ✔ |  |  |
| `capacity` | INTEGER | ✔ |  | `30` |
| `location` | VARCHAR(100) | ✔ |  | `''` |

- CHECK `ck_dropoff_slots_capacity`：`capacity > 0`

#### `email_codes`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `email` | VARCHAR(200) | ✔ | INDEX |  |
| `code_hash` | VARCHAR(128) | ✔ |  |  |
| `expires_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  |  |
| `attempts` | INTEGER | ✔ |  | `0` |
| `used` | BOOLEAN | ✔ |  | `false` |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |

#### `openday_slots`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `date` | DATE | ✔ |  |  |
| `start_time` | VARCHAR(5) | ✔ |  |  |
| `end_time` | VARCHAR(5) | ✔ |  |  |
| `capacity` | INTEGER | ✔ |  | `40` |
| `location` | VARCHAR(100) | ✔ |  | `''` |

- CHECK `ck_openday_slots_capacity`：`capacity > 0`

#### `storage_slots`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `code` | VARCHAR(30) | ✔ | UNIQUE |  |
| `zone` | VARCHAR(10) | ✔ |  |  |
| `area` | VARCHAR(50) | ✔ |  |  |
| `active` | BOOLEAN | ✔ |  | `true` |

#### `system_settings`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `key` | VARCHAR(60) | ✔ | PK |  |
| `value` | TEXT | ✔ |  |  |
| `updated_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |

#### `users`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `email` | VARCHAR(200) | ✔ | UNIQUE INDEX |  |
| `name` | VARCHAR(100) | ✔ |  | `''` |
| `roles` | VARCHAR(100) | ✔ |  | `buyer,seller` |
| `dorm_area` | VARCHAR(10) |  |  |  |
| `is_active` | BOOLEAN | ✔ |  | `true` |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |

#### `audit_logs`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `actor_id` | INTEGER |  | FK → `users.id` |  |
| `action` | VARCHAR(50) | ✔ |  |  |
| `item_id` | INTEGER |  | INDEX |  |
| `from_status` | VARCHAR(30) |  |  |  |
| `to_status` | VARCHAR(30) |  |  |  |
| `detail` | TEXT | ✔ |  | `''` |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |

#### `auth_tokens`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `token_hash` | VARCHAR(128) | ✔ | UNIQUE INDEX |  |
| `user_id` | INTEGER | ✔ | FK → `users.id` |  |
| `expires_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  |  |

#### `items`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `seller_id` | INTEGER | ✔ | FK → `users.id` INDEX |  |
| `title` | VARCHAR(100) | ✔ |  | `` |
| `brand` | VARCHAR(60) | ✔ |  | `` |
| `model_number` | VARCHAR(60) | ✔ |  | `` |
| `category_id` | INTEGER |  | FK → `categories.id` |  |
| `listing_type` | VARCHAR(10) | ✔ |  | `sell` |
| `price` | INTEGER | ✔ |  | `0` |
| `status` | VARCHAR(30) | ✔ | INDEX | `draft` |
| `length_cm` | FLOAT |  |  |  |
| `width_cm` | FLOAT |  |  |  |
| `height_cm` | FLOAT |  |  |  |
| `dims_source` | VARCHAR(10) |  |  |  |
| `seller_condition` | INTEGER |  |  |  |
| `usage_period` | VARCHAR(20) |  |  |  |
| `has_manual` | BOOLEAN |  |  |  |
| `accessories` | VARCHAR(10) |  |  |  |
| `function_status` | VARCHAR(20) |  |  |  |
| `defects_note` | TEXT | ✔ |  | `` |
| `description` | TEXT | ✔ |  | `` |
| `description_source` | VARCHAR(30) |  |  |  |
| `description_confirmed` | BOOLEAN | ✔ |  | `false` |
| `grade` | VARCHAR(2) |  |  |  |
| `function_test` | VARCHAR(20) | ✔ |  | `not_tested` |
| `storage_slot_id` | INTEGER |  | FK → `storage_slots.id` |  |
| `planned_slot_id` | INTEGER |  | FK → `storage_slots.id` |  |
| `stored_at` | TIMESTAMP WITHOUT TIME ZONE |  |  |  |
| `listed_at` | TIMESTAMP WITHOUT TIME ZONE |  |  |  |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |
| `updated_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |

- 部分唯一索引 `uq_item_slot_in_use`（storage_slot_id）WHERE `storage_slot_id IS NOT NULL AND status IN ('stored','available','reserved')`
- CHECK `ck_item_listing_type`：`listing_type IN ('sell','donate')`
- CHECK `ck_item_dims_positive`：`(length_cm IS NULL OR length_cm > 0) AND (width_cm IS NULL OR width_cm > 0) AND (height_cm IS NULL OR height_cm > 0)`
- CHECK `ck_item_price`：`price >= 0 AND (listing_type = 'sell' OR price = 0)`
- CHECK `ck_item_status`：`status IN ('draft','listed','stored','available','reserved','sold','picked_up','rejected','donation','cancelled')`
- CHECK `ck_item_seller_condition`：`seller_condition IS NULL OR seller_condition BETWEEN 1 AND 5`

#### `notifications`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `user_id` | INTEGER |  | FK → `users.id` INDEX |  |
| `title` | VARCHAR(100) | ✔ |  |  |
| `body` | TEXT | ✔ |  | `''` |
| `read` | BOOLEAN | ✔ |  | `false` |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |

#### `qr_tokens`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `token` | VARCHAR(64) | ✔ | UNIQUE INDEX |  |
| `purpose` | VARCHAR(10) | ✔ |  |  |
| `ref_id` | INTEGER | ✔ |  |  |
| `user_id` | INTEGER | ✔ | FK → `users.id` |  |
| `status` | VARCHAR(10) | ✔ |  | `active` |
| `used_at` | TIMESTAMP WITHOUT TIME ZONE |  |  |  |
| `used_by` | INTEGER |  | FK → `users.id` |  |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |

- CHECK `ck_qr_status`：`status IN ('active','used','revoked')`
- CHECK `ck_qr_purpose`：`purpose IN ('dropoff','pickup')`

#### `reminder_logs`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `kind` | VARCHAR(30) | ✔ |  |  |
| `ref_key` | VARCHAR(120) | ✔ |  |  |
| `user_id` | INTEGER |  | FK → `users.id` |  |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |

#### `ai_analyses`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `item_id` | INTEGER | ✔ | FK → `items.id` INDEX |  |
| `kind` | VARCHAR(20) | ✔ |  |  |
| `provider` | VARCHAR(50) | ✔ |  |  |
| `is_demo` | BOOLEAN | ✔ |  |  |
| `result_json` | TEXT | ✔ |  |  |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |

#### `dropoff_appointments`（已停用，保留歷史資料）

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `item_id` | INTEGER | ✔ | FK → `items.id` INDEX |  |
| `seller_id` | INTEGER | ✔ | FK → `users.id` |  |
| `slot_id` | INTEGER | ✔ | FK → `dropoff_slots.id` |  |
| `status` | VARCHAR(20) | ✔ |  | `booked` |
| `checked_in_at` | TIMESTAMP WITHOUT TIME ZONE |  |  |  |
| `checked_in_by` | INTEGER |  | FK → `users.id` |  |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |

- 部分唯一索引 `uq_dropoff_item_open`（item_id）WHERE `status IN ('booked','checked_in')`
- CHECK `ck_dropoff_status`：`status IN ('booked','checked_in','cancelled')`

#### `inspections`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `item_id` | INTEGER | ✔ | FK → `items.id` INDEX |  |
| `staff_id` | INTEGER | ✔ | FK → `users.id` |  |
| `length_cm` | FLOAT |  |  |  |
| `width_cm` | FLOAT |  |  |  |
| `height_cm` | FLOAT |  |  |  |
| `photos_match` | BOOLEAN | ✔ |  | `true` |
| `function_test` | VARCHAR(20) | ✔ |  |  |
| `test_notes` | TEXT | ✔ |  | `''` |
| `grade` | VARCHAR(2) |  |  |  |
| `result` | VARCHAR(10) | ✔ |  |  |
| `notes` | TEXT | ✔ |  | `''` |
| `suggestion` | VARCHAR(20) |  |  |  |
| `storage_slot_id` | INTEGER |  | FK → `storage_slots.id` |  |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |

#### `item_photos`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `item_id` | INTEGER | ✔ | FK → `items.id` INDEX |  |
| `path` | VARCHAR(200) | ✔ |  |  |
| `kind` | VARCHAR(10) | ✔ |  | `photo` |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |

#### `reservations`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `item_id` | INTEGER | ✔ | FK → `items.id` INDEX |  |
| `buyer_id` | INTEGER | ✔ | FK → `users.id` INDEX |  |
| `status` | VARCHAR(20) | ✔ |  | `active` |
| `pickup_slot_id` | INTEGER |  | FK → `openday_slots.id` |  |
| `channel` | VARCHAR(10) | ✔ |  | `online` |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |
| `handed_over_at` | TIMESTAMP WITHOUT TIME ZONE |  |  |  |
| `handed_over_by` | INTEGER |  | FK → `users.id` |  |
| `completed_at` | TIMESTAMP WITHOUT TIME ZONE |  |  |  |
| `cancelled_at` | TIMESTAMP WITHOUT TIME ZONE |  |  |  |
| `cancel_reason` | VARCHAR(200) | ✔ |  | `''` |

- 部分唯一索引 `uq_reservation_item_open`（item_id）WHERE `status IN ('active','handed_over')`
- CHECK `ck_reservation_status`：`status IN ('active','handed_over','completed','cancelled','no_show')`
- CHECK `ck_reservation_channel`：`channel IN ('online','walkin')`

#### `mock_payments`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `reservation_id` | INTEGER | ✔ | FK → `reservations.id` |  |
| `amount` | INTEGER | ✔ |  |  |
| `status` | VARCHAR(20) | ✔ |  | `mock_paid`（另有 `mock_refunded`、舊資料 `mock_recorded`） |
| `method` | VARCHAR(20) | ✔ |  | `legacy`（`online_mock` 線上模擬、`onsite_mock` 現場模擬） |
| `payer_id` | INTEGER |  | FK → `users.id` |  |
| `note` | VARCHAR(200) | ✔ |  | `模擬紀錄：未進行真實付款或撥款` |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |
| `refunded_at` | TIMESTAMP WITHOUT TIME ZONE |  |  |  |

- CHECK `ck_payment_amount`：`amount >= 0`
- 部分唯一索引 `uq_payment_reservation_paid`：`reservation_id`，條件 `status IN ('mock_paid','mock_recorded')`

#### `checkin_tokens`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `token` | VARCHAR(64) | ✔ | UNIQUE INDEX |  |
| `item_id` | INTEGER | ✔ | FK → `items.id` INDEX |  |
| `seller_id` | INTEGER | ✔ | FK → `users.id` |  |
| `status` | VARCHAR(10) | ✔ |  | `active` |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |
| `used_at` | TIMESTAMP WITHOUT TIME ZONE |  |  |  |
| `revoked_at` | TIMESTAMP WITHOUT TIME ZONE |  |  |  |

- 部分唯一索引 `uq_checkin_token_item_active`（item_id）WHERE `status = 'active'`
- CHECK `ck_checkin_token_status`：`status IN ('active','used','revoked')`

#### `warehouse_checkin_records`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `item_id` | INTEGER | ✔ | FK → `items.id` INDEX |  |
| `seller_id` | INTEGER | ✔ | FK → `users.id` |  |
| `token_id` | INTEGER | ✔ | FK → `checkin_tokens.id` UNIQUE |  |
| `gate_id` | VARCHAR(30) | ✔ |  | `` |
| `status` | VARCHAR(10) | ✔ |  | `arrived` |
| `scanned_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |
| `scanned_by` | INTEGER |  | FK → `users.id` |  |
| `confirmed_at` | TIMESTAMP WITHOUT TIME ZONE |  |  |  |
| `confirmed_by` | INTEGER |  | FK → `users.id` |  |
| `storage_slot_id` | INTEGER |  | FK → `storage_slots.id` |  |
| `note` | VARCHAR(200) | ✔ |  | `` |

- 部分唯一索引 `uq_checkin_record_item_arrived`（item_id）WHERE `status = 'arrived'`
- CHECK `ck_checkin_record_status`：`status IN ('arrived','confirmed','cancelled')`

#### `warehouse_inventory`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `item_id` | INTEGER | ✔ | FK → `items.id` INDEX |  |
| `seller_id` | INTEGER | ✔ | FK → `users.id` |  |
| `checkin_record_id` | INTEGER |  | FK → `warehouse_checkin_records.id` UNIQUE |  |
| `storage_slot_id` | INTEGER | ✔ | FK → `storage_slots.id` |  |
| `status` | VARCHAR(10) | ✔ |  | `in_stock` |
| `stored_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |
| `stored_by` | INTEGER |  | FK → `users.id` |  |
| `released_at` | TIMESTAMP WITHOUT TIME ZONE |  |  |  |
| `release_reason` | VARCHAR(50) | ✔ |  | `` |

- 部分唯一索引 `uq_inventory_item_in_stock`（item_id）WHERE `status = 'in_stock'`
- 部分唯一索引 `uq_inventory_slot_in_stock`（storage_slot_id）WHERE `status = 'in_stock'`
- CHECK `ck_inventory_status`：`status IN ('in_stock','released')`

#### `gate_access_logs`

| 欄位 | 型態 | 必填 | 鍵 | 預設 |
|---|---|---|---|---|
| `id` | SERIAL | ✔ | PK |  |
| `gate_id` | VARCHAR(30) | ✔ |  | `` |
| `result` | VARCHAR(10) | ✔ |  |  |
| `reason` | VARCHAR(200) | ✔ |  | `` |
| `token_id` | INTEGER |  | FK → `checkin_tokens.id` |  |
| `item_id` | INTEGER |  | FK → `items.id` INDEX |  |
| `seller_id` | INTEGER |  | FK → `users.id` |  |
| `checkin_record_id` | INTEGER |  | FK → `warehouse_checkin_records.id` |  |
| `controller` | VARCHAR(20) | ✔ |  | `mock` |
| `opened` | BOOLEAN | ✔ |  | `false` |
| `scanned_by` | INTEGER |  | FK → `users.id` |  |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ | INDEX | （建立時間） |

- CHECK `ck_gate_open_only_granted`：`opened = false OR result = 'granted'`
- CHECK `ck_gate_result`：`result IN ('granted','denied')`

#### 審核相關資料表（2026-12-05 新增）

| 資料表 | 主要欄位 | 限制 |
|---|---|---|
| `product_reviews` | `item_id`、`seller_id`、`round`（第幾次送審）、`status`（pending / approved / rejected / revision_requested / withdrawn）、`seller_note`、`snapshot_json`（送審當下的商品資料）、`reviewer_account`、`comment`、`created_at`、`reviewed_at` | 同一商品只能有一筆 pending（部分唯一索引 `uq_review_item_pending`）；已審核必須有帳號與時間；拒絕與補件必須有原因（CHECK） |
| `review_history` | `item_id`、`review_id`、`action`、`actor_role`（seller / reviewer / admin / system）、`actor_user_id` 或 `actor_account`、`from_status`、`to_status`、`comment`、`created_at` | 只新增、不修改 |
| `review_conversations` | `item_id`（UNIQUE）、`seller_id`、`last_message_at` | 每件商品一個對話 |
| `review_messages` | `conversation_id`、`item_id`、`sender_role`、`sender_user_id` 或 `sender_account`、`body`、`created_at`、`read_at` | 寄件者必須與角色相符；內容不能空白 |
| `reviewer_notifications` | `item_id`、`kind`（new_submission / resubmission / message）、`title`、`body`、`read_at` | |
| `reviewer_sessions` | `token_hash`（UNIQUE）、`account`、`credential_fp`、`ip`、`expires_at` | 不存明文 token；帳密更換後 `credential_fp` 不符即失效 |
| `reviewer_login_attempts` | `ip`、`account`、`success`、`created_at` | 同 IP 15 分鐘內失敗 5 次即鎖定 |
| 既有表新增欄位 | `items.status` 新增 `pending_review`、`revision_requested`、`review_rejected`；`checkin_tokens.review_id`；`audit_logs.actor_label`（例如 `reviewer:reviewer`） | 舊資料庫自動升級 |

共用審核帳號不代表個別人員，因此紀錄只寫帳號名稱，不建立假的個人身分。

## 6. 開發順序

### Phase 1：基本市集　✅ 已完成（2026-12-03）

架構與資料庫設計、PostgreSQL 支援、政大信箱驗證、市集、商品頁、刊登、線上預訂、買家與賣家 Dashboard。

本次補上：類別分區與新類別、免費篩選、自訂長寬高篩選、規格並排比較、買家歡迎列、CHECK 限制、PostgreSQL schema。

### Phase 2：宿舍倉儲　✅ 已完成並確認（2026-12-04）

先檢查既有程式碼：重要日期、倒數、站內通知、入庫預約、名額、儲位、Staff Dashboard、品管、QR 入庫核銷都已存在，沒有重寫，只補缺漏與修正錯誤。

| 順序 | 工作 | 狀態 |
|---|---|---|
| 2-1 | 自動提醒（背景每 60 分鐘檢查；`reminder_logs` 確保只發一次） | ✅ |
| 2-2 | Admin 可開關提醒、調整提前天數、手動立即執行、查看發送紀錄 | ✅ |
| 2-3 | 重要日期列（退宿／上架截止／開學入宿／Open Day，剩餘天數）放在賣家、買家、「我的」頁頂端 | ✅ |
| 2-4 | 重要日期順序檢查（上架截止 ≤ 退宿 < 開學入宿） | ✅ |
| 2-5 | Admin 新增單一入庫時段；修改入庫、Open Day 時段名額（不能低於已預約人數） | ✅ |
| 2-6 | 修正：Admin 取消商品時，入庫預約與 QR 沒有一起作廢、名額沒有釋出 | ✅ |
| 2-7 | 修正：當天已結束的入庫時段仍可預約 | ✅ |
| 2-8 | 品管未通過必須填寫原因；通知賣家原因與後續處理方式 | ✅ |
| 2-9 | 品管分配儲位時鎖定儲位，兩位工作人員同時操作也不會放進同一格 | ✅ |
| 2-10 | Staff「倉儲庫存」頁與移動儲位 | ✅ |
| 2-11 | 入庫 QR 內容加入預約、商品、賣家編號（規格要求），後端核對編號；舊格式仍可使用 | ✅ |
| 2-12 | 實機驗證：手機相機掃描入庫 QR Code、各頁面在手機上的版面 | 🟢 待人工確認 |

**自動測試**：`tests/test_phase2.py` 共 13 項，全部測試（28 項）在 SQLite 與 PostgreSQL 都通過。涵蓋：日期驗證、名額不超額（含 6 人同時搶 2 個名額）、已結束時段、取消同步、QR 編號與竄改、只能經人工品管上架、退件原因、儲位不重複、倉儲庫存與移動、各種提醒只發一次、提醒開關與權限。

**請人工確認**（在 http://localhost:8001）：
1. Admin →「日期與規則」：重要日期、提醒設定、「立即檢查並發送」
2. Admin →「入庫時段」：新增單一時段、修改名額
3. 賣家預約入庫 → Staff「掃描 QR Code」報到 → 品管通過／未通過
4. Staff →「倉儲庫存」：篩選、移動儲位
5. 賣家、買家、「我的」頁頂端的重要日期列（手機與電腦各看一次）

### Phase 3：AI 智慧功能　✅ 已確認（2026-12-04）

**開始前確認**
- API 金鑰：本機與伺服器環境都**沒有** `ANTHROPIC_API_KEY`，`DX_AI_PROVIDER` 未設定 → 目前為 Demo 模式。`anthropic` SDK 已安裝。
- 服務供應商：Anthropic Claude（`claude-opus-5-5`，structured outputs）；未設定時一律使用 Demo，並清楚標示。
- 裝置支援：AR 需 Android Chrome + ARCore + HTTPS；iPhone Safari 與電腦瀏覽器不支援，頁面會說明原因並改手動測量。尚未在實機測試。

| 順序 | 工作 | 狀態 |
|---|---|---|
| 3-1 | AI 商品辨識：類別、商品類型、建議名稱、品牌、型號（只有照片看得到時才填）、辨識把握度、補拍建議；每項可個別「套用」或「全部套用」，套用後仍可修改；新增 `items.brand / model_number` 讓賣家填寫 | Claude 🟡（未連線）／Demo ✅ |
| 3-2 | AI 外觀評級 Like New / Good / Fair / Poor + 可見瑕疵；Poor 建議改捐贈；評級對應星數由程式決定；不從照片判斷電器功能 | Claude 🟡（未連線）／Demo ✅ |
| 3-3 | 描述生成：範本版標示 Demo、加入品牌型號；賣家改寫後來源改為「手動」；Claude 版只能使用事實清單 | Demo ✅／Claude 🟡 |
| 3-4 | 建議價：基準價 × 外觀係數 × 使用年限係數，顯示步驟、範圍與「非 AI、非市場行情」說明；無資料不給數字 | ✅ |
| 3-5 | AR 測量：支援判斷與原因、只重量單邊、原始值留存（`ai_analyses.kind = ar`）、可信度標示、AR 後修改標示「AR 測量後手動修正」、不支援時手動測量 | 🟢 待實機 |
| 3-6 | Staff 品管表單顯示賣家 AI／AR 參考（只有工作人員看得到，標明僅供參考） | ✅ |
| 3-7 | Admin「AI 服務狀態」與「測試連線」 | ✅（Claude 連線部分未實測） |
| 3-8 | 智慧相機（不需金鑰）：拍攝清單、即時畫質檢查、自動拍攝、拍完自動上傳與分析；無法開相機時說明原因並改用一般上傳 | 🟢 待手機實測 |

**建議價係數**（`backend/services/pricing.py`）：外觀 5★ ×1.15、4★ ×1.0、3★ ×0.85、2★ ×0.65、1★ ×0.45；使用一年內 ×1.05、1–2 年 ×1.0、2 年以上 ×0.9；四捨五入到 10 元。

**智慧相機畫質門檻**（`frontend/js/camera_quality.js`，每 0.25 秒檢查一次，取畫面中央 60% 縮成 240 px 寬）：平均亮度 60–215、全白像素 ≤ 25%、拉普拉斯變異數 ≥ 50、與前一幀平均差異 ≤ 12；連續約 1 秒合格才算準備好。門檻只影響提示與自動拍攝，快門永遠可以按；畫質不佳的照片在縮圖上標示 ⚠，點縮圖可刪除重拍。實測合成影像的清晰度分數：清楚 2518、模糊半徑 4 px 為 225、6 px 為 55、10 px 為 7.7。素面商品（例如白色冰箱）紋理少，實機上可能誤報模糊，需要實測調整。

**尺寸可信度**（固定規則，不是演算法算出的機率）：工作人員實測＝高；賣家手動或 AR 後修正＝中；AR＝中，有任一邊小於 10 cm 時＝低。

**測試**
- 自動測試：`tests/test_phase3.py` 共 9 項、`tests/test_camera_quality.py` 共 6 項；全部 43 項在 SQLite 通過，PostgreSQL 37 項通過（畫質檢查不使用資料庫）。
- Claude 路徑以**模擬的 SDK 回應**測試請求參數與結果對應，只證明程式邏輯正確，**不代表已實際連上 Claude**。
- 在本機以真實 HTTP 走過一次完整流程（開發模式測試伺服器）：Demo 照片檢查抓到昏暗、低解析度照片並給補拍建議；AR 數值寫入與標示；建議價 NT$1,500（範圍 1,280–1,720）與計算步驟；範本描述含品牌型號；工作人員看到 AI／AR 參考。本機正式資料庫已自動新增 `brand`、`model_number` 欄位。

**要真正啟用 Claude**：伺服器設定 `DX_AI_PROVIDER=claude` 與 `ANTHROPIC_API_KEY`（依用量計費）後重新啟動 → Admin 總覽按「測試連線」→ 上傳實際商品照片分析，確認結果後才能把 3-1～3-3 改為 ✅。

**請人工確認**（在 http://localhost:8001）：
1. 賣家「我要上架」第 1 步：「分析照片」的 Demo 標示、照片品質與補拍建議、品牌型號欄位
2. 第 2 步：電腦上應看到「無法使用 AR」與原因，以及手動測量；有 Android 手機可用 HTTPS 實測 AR
3. 第 3 步：「系統建議價」的金額、範圍、計算步驟
4. 第 4 步：「生成描述」的 Demo 標示，修改後顯示「已手動修改」
5. Admin 總覽的「AI 服務狀態」
6. Staff 品管表單的「賣家 AI／AR 參考」
7. 手機（HTTPS）上點「智慧相機拍攝」：允許相機權限、依序拍照、在暗處／晃動時的提示、自動拍攝、刪除重拍、完成後自動上傳並分析。電腦有視訊鏡頭也可在 localhost 試用

### Phase 4：Open Day 與交易　✅ 程式完成（2026-12-04），待確認

先檢查既有程式碼：預訂、取貨時段、取貨 QR、Staff 掃描與交付、確認收貨、現場現貨都已存在，沒有重寫；補上活動頁、捐贈區、模擬付款流程與交易紀錄，並修正規則缺口。

| 順序 | 工作 | 狀態 |
|---|---|---|
| 4-1 | Open Day 活動頁（`#/openday`，不需登入）；Admin 可設定活動介紹 | ✅ |
| 4-2 | 活動日期與取貨時段管理：可編輯日期／時間／地點／名額，修改時通知已選的買家；已有人選的時段不能刪除 | ✅ |
| 4-3 | 修正：買家可以選到已結束的取貨時段 | ✅ |
| 4-4 | 買家取貨頁：五步驟進度（預訂 → 選時段 → 付款或免付 → 交付 → 確認收貨）、付款狀態、QR Code | ✅ |
| 4-5 | Staff 掃描與核銷：顯示付款狀態；未付款需登記現場收款（模擬）才能交付；QR 已使用時明確提示 | ✅（相機掃描 🟢 待實機） |
| 4-6 | 修正：交付時沒有確認商品仍是「已預訂」；交付時鎖定訂單列 | ✅ |
| 4-7 | 捐贈區頁面（`#/donate`）；捐贈不需付款，也不能建立付款紀錄 | ✅ |
| 4-8 | Mock Payment：線上模擬付款、現場模擬收款、取消／未取貨模擬退款、每筆訂單一筆有效付款；付款不會改變訂單或商品狀態 | 🟡 模擬（依規格） |
| 4-9 | 交易紀錄：買家與賣家（`#/transactions`）、Admin「模擬交易紀錄」（有效與退款合計） | ✅ |
| 4-10 | 修正：前端檔案沒有快取標頭，瀏覽器沿用舊版 JS，導致新頁面打不開；改為每次確認版本（`Cache-Control: no-cache`） | ✅ |
| 4-11 | 真實金流（需合法金流商合約） | ⬜ 不在本階段 |

**規則變更**：以前買家確認收貨時才自動寫一筆模擬款項；現在出售商品必須在**交付前**完成模擬付款（線上或現場登記），確認收貨不再自動建立款項。舊的模擬紀錄保留（`method = legacy`）。

**測試**
- 自動測試：`tests/test_phase4.py` 共 11 項，每項都從上架、入庫、品管開始走完整流程。涵蓋：活動頁、時段編輯與通知、已結束時段、線上付款完整流程、竄改與拿錯的 QR、重複核銷、交付後仍未 Sold、確認收貨後 Sold、現場收款、捐贈免付、取消與未取貨模擬退款、4 人同時交付只成功 1 次、5 次同時付款只成功 1 次、舊資料庫升級。
- 全部 54 項在 SQLite 通過；PostgreSQL 47 項通過（畫質檢查不使用資料庫，在該環境略過）；新的部分唯一索引已在 PostgreSQL 確認建立。
- 在本機以真實 HTTP 走過一次（開發模式測試伺服器）：出售（未付款交付被拒 → 模擬付款 → 掃描 → 交付 → 重複核銷 409 → 確認收貨 → Sold）、捐贈（付款被拒 → 交付 → Picked Up）、現場收款，以及三方交易紀錄。本機正式資料庫已自動升級 `mock_payments`。

**請人工確認**（在 http://localhost:8001）：
1. 導覽列「Open Day」活動頁、「免費捐贈」捐贈區（未登入也能看）
2. Admin →「日期與規則」：活動介紹；Admin →「Open Day」：編輯時段
3. 買家預訂 → 取貨頁：選時段、模擬付款（確認對話框與「模擬交易」標示）、QR Code
4. Staff →「掃描 QR Code」：付款狀態、未付款時的現場收款勾選、交付；同一張 QR 再掃一次
5. 買家「確認收貨」→「我的」→「交易紀錄」；賣家的交易紀錄；Admin「模擬交易紀錄」
6. 手機實機：相機掃描取貨 QR Code

### 流程變更：Seller 上架與 QR Code 倉庫報到　✅ 程式完成（2026-12-04），待確認

以新規格取代原本的「預約入庫時段（Storage Reservation）→ 工作人員報到」流程。Marketplace、線上預訂、Open Day 取貨、人工品管、倉儲庫存都保留，沒有重寫。

**新流程**：填寫商品資料 → Publish Listing（Listed，自動產生入庫 QR）→ 賣家自行帶商品到倉庫 → 報到機掃描 QR → 後端驗證成功、寫入報到紀錄、閘門開啟（Mock）→ 工作人員確認商品已放入儲位（Stored，建立庫存紀錄）→ 人工品管通過（Available，才能線上預訂）／未通過（Rejected，儲位釋出）

**設計決定**
- 掃描 QR 只代表「已到場報到」（arrived），**不會**直接標記已入庫：必須由工作人員在「入庫確認」選擇儲位、確認已放入，商品才變成 Stored。賣家沒有實際交付時，工作人員可「取消報到」：商品維持 Listed，系統發新的 QR（舊的已使用）。之後若有儲位感應設備，可改由設備呼叫同一個確認 API。
- 狀態值 `pending_inspection` 改為 `listed`；`stored` 改為代表「已放入儲位、等待品管」。Listed 與 Stored 都不在 Marketplace 顯示、不能預訂。
- 報到機（`#/checkin`）與 Staff 掃描器都需以工作人員帳號登入；賣家、買家呼叫掃描 API 會被拒（403）。
- 閘門：`backend/services/gate.py` 定義控制器介面，目前只有 Mock Gate Demo；設定未實作的控制器（`DX_GATE_CONTROLLER`）時一律回報「閘門未開啟」，不會假裝已開門。先寫入報到紀錄，再要求閘門開啟。
- 上架必填：名稱、分類、照片、已確認的描述、出售／捐贈、售價（出售）、長寬高、外觀狀況、功能測試狀態（非電器可選「不適用」）。

| 順序 | 工作 | 狀態 |
|---|---|---|
| W-1 | 資料表：`checkin_tokens`、`warehouse_checkin_records`、`warehouse_inventory`、`gate_access_logs`；`items.listed_at`；FK、UNIQUE、部分唯一索引、CHECK | ✅ |
| W-2 | 既有資料庫自動升級：SQLite 依官方步驟重建 `items`（CHECK 限制）、PostgreSQL 替換 CHECK；`pending_inspection` → `listed`；補發 QR、舊版已報到者轉為待確認、在庫商品補庫存紀錄（可重複執行） | ✅ |
| W-3 | Publish Listing API、上架成功頁（`#/listing/:id`，QR 下載／分享）、賣家中心（照片、名稱、售價、刊登日期、狀態、入庫 QR、入庫紀錄；點選商品顯示 QR） | ✅ |
| W-4 | 移除預約入庫時段：賣家預約 API／頁面、Admin 入庫時段、Staff 入庫預約清單、相關提醒 | ✅ |
| W-5 | 倉庫報到機頁（`#/checkin`）、Staff 掃描入庫 QR、驗證（token、商品存在、屬於該賣家、尚未入庫）、Gate Access Service、掃描紀錄 | ✅（閘門為 Mock） |
| W-6 | 工作人員確認交付／取消報到、品管分頁（只品管已入庫商品）、閘門紀錄分頁；Admin「入庫報到・閘門」分頁 | ✅ |
| W-7 | 狀態機：Listed → Stored 需要待確認報到與儲位；Stored → Available 需要品管通過；離開倉庫時釋出庫存紀錄 | ✅ |
| W-8b | 修正：早期建立、沒有 CHECK 限制的 SQLite 資料庫（例如本機 `data/dorm_exchange.db`）升級時狀態沒有轉換；改為一律轉換。本機資料庫已升級：3 件舊「待入庫」商品變成 Listed 並補發 QR，7 件在庫商品補上庫存紀錄 | ✅ |
| W-8 | 修正：PostgreSQL 同時掃描同一張 QR 時，寫入失敗紀錄與鎖定商品列互相死結（改用 `FOR NO KEY UPDATE`） | ✅ |
| W-9 | 實體閘門硬體串接 | ⬜ 不在本階段 |

**測試**（全部實際執行）
- 自動測試：SQLite 73 項全部通過；PostgreSQL 67 項通過、1 項略過（畫質檢查不使用資料庫），連續兩次。新增 `tests/test_warehouse_checkin.py` 18 項：必填欄位、QR 不含個資、Listed 不能預訂、成功掃描只報到不入庫、各種失敗掃描不開閘門且不改狀態、重複報到、撤回後舊 QR 失效、賣家不符、確認交付建立庫存紀錄、取消報到重發 QR、出庫釋放庫存、5 個掃描器同時掃同一張 QR 只成功 1 次、兩位工作人員同時放入同一儲位、撤回與報到同時發生、資料庫層級限制、未設定的閘門控制器不會回報開門。
- 黑箱 API QA（`qa/api_qa.py`，真實 HTTP）：SQLite 226/226、PostgreSQL 226/226（連續兩次），伺服器紀錄沒有任何 HTTP 500。
- 瀏覽器 UI QA（`qa/ui_qa.py`，Edge，電腦版與手機版）：202/202，包含介面上架 → 成功頁 QR → 報到機手動輸入（無效 QR、成功、重複）→ 入庫確認 → 品管，以及用模擬相機畫面實際解碼入庫 QR、相機持續對著同一張 QR 只報到一次。
- 資料庫升級：以上一版程式（acd2526）建立的 SQLite 與 PostgreSQL 資料庫，各放入未預約、已預約、已報到三種舊狀態商品，升級兩次後檢查：資料列沒有遺失、狀態正確轉換、新 CHECK 生效、外鍵與完整性檢查通過、不重複產生資料。

**請人工確認**（在 http://localhost:8001）：
1. 賣家「我要上架」：尺寸、功能測試狀態必填；最後按 Publish Listing → 成功頁顯示 QR，可下載
2. 「我的上架」：點商品顯示 QR 與入庫紀錄
3. Staff →「開啟入庫報到機畫面」：輸入或掃描 QR → 模擬閘門開啟；同一張再掃一次被拒
4. Staff →「入庫確認」選儲位確認 →「品管」通過 → Marketplace 出現該商品
5. Staff／Admin「閘門紀錄」：成功與失敗的掃描都有紀錄
6. 手機實機：相機掃描入庫 QR

### 新功能：獨立審核帳號與人工商品審核　✅ 程式完成（2026-12-05），待確認

在「上架 → 入庫 QR」流程中間加入人工審核。Marketplace、線上預訂、Open Day、倉庫報到、品管都保留，沒有重寫。

**新流程**：Draft → 送出審核（Pending Review：建立 Listing ID、通知審核員；不公開、不能預訂、沒有 QR）→ Reviewer
- **Approve**：Listed（＝Approved / Awaiting Check-in）：公開、可預訂，後端同時產生入庫 QR，通知賣家
- **Reject**（必填原因）：Review Rejected：不公開、沒有 QR
- **Request Revision**（必填說明）：Revision Requested：賣家修改後重新送審，回到 Pending Review

之後照原流程：倉庫掃描報到 → 入庫確認（Stored）→ 品管通過（Available）。

**設計決定**
- **審核通過＝公開可預訂，但不等於已入庫**：Listed、Stored、Available 都可預訂。「是否已入庫、是否通過品管」由 `warehouse_inventory` 與品管紀錄判斷，API 另外回傳 `stock_state`，畫面同時顯示商品狀態與庫存狀態，不互相推斷。
- 尚未入庫就被預訂的商品，仍可報到、入庫、品管，過程中維持 Reserved。交付前後端檢查「已入庫且品管通過」。品管未通過時自動取消預訂並模擬退款、通知買家。
- 買家取消或未取貨時，商品依實際庫存回到 Listed、Stored 或 Available。現場登記（Staff 代登記）只限 Available。
- **Review Rejected 是最終結果**：賣家只能移除（取消），不能修改後重送。需要修改的情況請審核員用 Request Revision。
- 狀態轉換的角色限制寫在狀態機：只有 `reviewer` 角色能讓商品離開 Pending Review；賣家 API 沒有任何可以寫入 Approved 的路徑。核准用條件式 UPDATE（`status='pending'`）加商品列鎖，同時核准兩次只有一次成功，QR 不重複產生。
- 審核員憑證：`DX_REVIEWER_USERNAME`、`DX_REVIEWER_PASSWORD_HASH`（PBKDF2-SHA256，用 `python -m backend.reviewer_auth` 產生），只在伺服器端，程式碼與前端都沒有密碼。Session 為 HttpOnly、SameSite=Strict、Path=/api/reviewer 的 Cookie。資料庫只存 token 雜湊，帳密更換後舊 Session 立即失效。修改資料的請求需要 `X-Requested-With`（防 CSRF）。登入失敗鎖定，帳號不存在時比對時間一致。
- 審核員與一般使用者是兩套驗證：一般使用者（含 Admin）的 token 不能呼叫審核 API（401），審核 Cookie 也不能用在買賣 API。
- **行為改變**：以前 Admin 把商品從 Available 改回 Stored 可以「下架」。現在 Stored 依規格是公開可預訂的，所以這個操作不再隱藏商品；要隱藏請用「取消」。若需要獨立的下架開關，可以另外加。

| 順序 | 工作 | 狀態 |
|---|---|---|
| R-1 | 資料表：`product_reviews`、`review_history`、`review_conversations`、`review_messages`、`reviewer_notifications`、`reviewer_sessions`、`reviewer_login_attempts`；`items` 新狀態與 CHECK；舊資料庫自動升級 | ✅ |
| R-2 | 審核員登入、Session、登出、鎖定、密碼雜湊工具（`backend/reviewer_auth.py`） | ✅ |
| R-3 | 狀態機與庫存狀態分離（`stock_state`）；預訂、取消、交付、品管、報到配合新規則 | ✅ |
| R-4 | 賣家：送出審核／重新送審 API、My Review Status、審核狀態頁（`#/listing/:id`）、私訊 | ✅ |
| R-5 | 審核後台（`#/review/...`）：Overview、Pending、Approved、Rejected、Revision、Messages、History、詳細頁與三種決定 | ✅ |
| R-6 | Marketplace、商品頁、預訂頁顯示「審核通過・尚未入庫」 | ✅ |
| R-7 | 測試與 QA 腳本更新（`tests/test_review.py` 17 項） | ✅ |

**測試**（全部實際執行，詳見 TEST_REPORT.md 第 8 節）
- 自動測試（SQLite）：90 項全部通過。**PostgreSQL 本次沒有執行**。
- 黑箱 API QA：237/237；瀏覽器 UI QA（Edge，電腦版與手機版）：250/250。
- 資料庫升級：用本機資料庫的複本，以及有舊版 CHECK 限制的模擬資料庫，升級後資料列沒有遺失，外鍵檢查通過。

**請人工確認**（需先設定審核帳號，見 README「商品審核員」）：
1. 賣家上架 → 最後一步「Submit for Review 送出審核」→ 成功頁沒有 QR、Marketplace 看不到
2. `#/review/login` 登入 → Pending Reviews → 審核詳細頁：照片、欄位、AI 分析、私訊
3. 分別試 Reject（不填原因會被擋）、Request Revision（賣家修改後重送）、Approve（賣家看到 QR、Marketplace 出現、可預訂）
4. 一般帳號開 `#/review/pending` 會被導向審核登入頁
5. 預訂一件尚未入庫的商品 → 報到 → 入庫確認 → 品管 → 交付

### 新功能：商品尺寸手動輸入與手機 AR 測量　✅ 程式完成（2026-12-05），待確認

> 2026-12-05 更新：「使用手機測量」改為獨立的測量頁，加入**參考物拍照測量**（iPhone 也能用），見本節最後「跨平台網頁測距」。

上架第 2 步「尺寸測量」改成先選擇測量方式（二選一），選了才顯示對應的操作畫面。其他上架步驟、審核、倉儲流程不變。

**A. 手動輸入**：長、寬、高三個欄位（cm），附範例「長 60 cm、寬 40 cm、高 30 cm」。空白、文字、0、負數、超過 500 cm 都會在該欄位下方顯示錯誤，三邊都正確才能進下一步。

**B. 手機 AR 測量**：
1. 檢查裝置：先檢查 HTTPS、WebXR、`immersive-ar` 支援；不支援時顯示「目前裝置不支援手機 AR 測量，請改用手動輸入」與原因，並提供「改用手動輸入」按鈕。
2. 開始測量：先查詢相機權限（已拒絕就直接提示），再啟動 AR（瀏覽器會詢問相機權限）。
3. AR 畫面（相機畫面上疊加）：進度「步驟 1 / 3：長度」、長寬高結果、操作說明、準心（對到表面變綠）、即時數值、已點的點與線、重量這項、重新測量、取消。
4. 長、寬：在商品底部兩端各點一下，以裝置 hit-test 取得的 3D 點計算距離。
5. 高：先點商品旁的地面，再把準心對準商品最高處點一下。計算「通過地面點的垂直線」與「手機視線」最接近的位置（垂直射線法），因此商品頂端不需要被偵測成平面。
6. 量完顯示結果，可「確認尺寸」或「重新測量」；按確認後才寫入資料庫。

**二選一**：後端記錄 `measurement_method`；選手動時 AR API 回 409，選手機時手動 API 回 409；切換方式會清除原本的尺寸（已有尺寸時先跳出確認）。送審後不能再改。

**資料表 `items`（Migration 自動執行）**

| 欄位 | 說明 |
|---|---|
| `length_cm`、`width_cm`、`height_cm` | 沿用既有欄位 |
| `measurement_method` | `manual` / `mobile_ar`（賣家選擇的方式） |
| `measurement_status` | `not_measured` / `completed` / `failed` |
| `measured_at` | 手機 AR 測量確認的時間；手動輸入為 NULL |
| `dims_source` | 目前數值的來源：`manual` / `mobile_ar` / `staff`（品管後由工作人員實測覆蓋） |

- CHECK 限制：方式只能是兩種之一；`completed` ⇔ 三邊都有值（不可能存下只有一部分的尺寸）；手動輸入不能有 `measured_at`。
- AR 原始資料（每一邊的量測方式與 3D 點位、裝置）存在 `ai_analyses`（kind=`ar`），失敗原因存 kind=`ar_failed`，工作人員可比對。
- **不記錄可信度或誤差**：WebXR 不提供量測誤差，因此不產生任何可信度數字；原本依固定規則顯示的「可信度高／中／低」已移除，改為說明「AR 測量為估算值，品管時工作人員會再實際測量」。
- 舊資料轉換：三邊齊全才算 `completed`；`ar` → `mobile_ar`（測量時間取原本的 AR 紀錄）；`ar_edited`（AR 後手動改過）→ `manual`；只填一部分的草稿清空成 `not_measured`；工作人員實測的商品保留 `staff`、沒有賣家方式。
- 升級方式：有 CHECK 的 SQLite 依官方步驟重建 `items`；沒有 CHECK 的 SQLite 與 PostgreSQL 以 `ALTER TABLE` 加欄位再轉換（PostgreSQL 同時加上 CHECK）。

**API**：`PUT /api/seller/items/{id}/dimensions/method`、`PUT …/dimensions/manual`、`POST …/ar-measurement`（三邊與原始點位）、`POST …/ar-measurement/failed`。舊的 `PATCH` 帶長寬高仍可用，視為手動輸入。商品 API 的 `dims` 多了 `method`、`status`、`measured_at`。

**限制（請注意）**
- iPhone／iPad：Safari 與 iOS 上所有瀏覽器都不支援 WebXR AR，**有 LiDAR 的 Pro 機型也一樣**。網頁無法使用 ARKit／LiDAR，要用必須另外開發原生 App 或 App Clip。
- Android：需要支援 ARCore 的手機與 Chrome。WebXR 只能量「點到點」的距離，**不能自動辨識物體的長寬高**，要由使用者點選端點；準確度取決於光線、地面紋理與點選位置，一般約數公分。
- 高度計算假設 AR 座標的 Y 軸是重力方向（Chrome + ARCore 如此），尚未實機驗證。
- 需要 HTTPS；本機測試可用 USB 轉接 `localhost`（見 README）。

| 順序 | 工作 | 狀態 |
|---|---|---|
| D-1 | 資料表欄位、CHECK、三種升級路徑 | ✅ |
| D-2 | API：選擇方式、手動輸入、AR 結果、AR 失敗；送審完整性檢查 | ✅ |
| D-3 | 上架第 2 步：二選一介面、手動輸入驗證、AR 說明與錯誤處理 | ✅ |
| D-4 | AR 測量畫面（`frontend/js/ar.js`）、幾何計算（`frontend/js/measure_math.js`） | ✅（未實機驗證） |
| D-5 | 商品詳細頁顯示長／寬／高與測量方式；審核頁、品管頁顯示方式 | ✅ |
| D-6 | 實機測試（Android ARCore 手機） | ⬜ 需要手機 |

**測試**：pytest 129 項全部通過（新增 `tests/test_dimensions.py` 16 項、`tests/test_ar_math.py` 23 項）；API QA 237/237；UI QA 306/306（新增尺寸與 AR 流程 56 項，AR 使用模擬 WebXR 裝置 `qa/fake_webxr.js`）；資料庫升級兩種路徑皆通過。詳見 TEST_REPORT.md 第 9 節。

**請人工確認**：
1. 電腦上架一件商品到第 2 步：選「手動輸入」→ 輸入 abc、0、-3 看錯誤提示 → 填好後下一步
2. 選「使用手機測量」：電腦會顯示不支援的提示與「改用手動輸入」
3. 用 Android 手機（見 README「在手機上測試測量」）實際量一件商品，與捲尺比對
4. 商品頁「商品尺寸」顯示長、寬、高與測量方式

#### 跨平台網頁測距（參考物拍照測量）　✅ 程式完成（2026-12-05），待實機確認

純網頁、不需安裝 App；iPhone Safari 與 Android Chrome 都能用。上架第 2 步選「使用手機測量」→「開始測量」進入獨立的測量頁 `#/measure/{id}`。

**流程**
1. 選參考物：A4 紙（29.7 × 21 cm）或標準尺寸卡片（8.56 × 5.398 cm）。參考物必須和要量的那一面貼齊、同一平面。
   （列印校正標記 10 cm／18 cm 與 `#/marker` 列印頁已於 2026-12-05 依需求移除；後端只接受 `a4`、`card`，舊紀錄仍可顯示。）
2. 拍正面（量寬、高）與側面（量長）兩張照片：相機畫面即時顯示「參考物／對齊／光線／清晰度／穩定」狀態；也可以從相簿選照片。
   - **參考物定位框**（`frontend/js/ref_guide.js`）：疊在即時影像上的半透明虛線框，位於影片實際顯示範圍的左下角（避開下方按鈕列），比例依實際尺寸（A4 210 × 297 mm 預設直放、卡片 85.6 × 53.98 mm 預設橫放，可切換方向），並顯示四項拍攝提示。
   - 定位框以「照片比例座標」保存，與相機解析度、畫面縮放無關；拍照時記下位置，結果確認畫面以虛線畫在照片上。
   - A4：即時辨識到的紙張與定位框比對（對應角點最大距離 ÷ 框對角線：≤ 12% 已對齊、≤ 30% 接近；也判斷直放／橫放是否相反），對齊時框線變綠。對齊程度只是提示，不擋拍攝。
   - **定位框不參與計算**：尺寸一律以照片中辨識到（或使用者對準）的參考物四角建立單應矩陣換算，已考慮透視；不會把定位框的像素尺寸當成參考物尺寸。
3. 確認參考物四角（結果確認畫面）：A4 由 OpenCV.js 自動偵測（找不到時顯示「辨識失敗」與原因，例如太暗、太小、拍太斜，並建議重拍）；**卡片不自動偵測**（合成測試誤判率太高），一律手動拖曳四角，起始位置為拍攝時的定位框。拖曳時有放大鏡。畫面顯示辨識是否成功、與定位框的對齊程度、換算比例（像素 / 公分）；四個角沒有離開起始位置就確認時會先跳出提醒。
4. 點選商品兩端：每一邊點兩下，畫面顯示公分數與估計誤差（±）。
5. 三邊都量完 →「確認並帶回表單」：上傳照片與點位，後端重算後儲存，回到上架第 2 步。
6. 支援 WebXR AR 的裝置（主要是 Android Chrome）在測量頁另外顯示「使用 AR 測量」。

**計算方式**
- 由參考物四角與實際尺寸求單應矩陣（homography，DLT），把照片上點選的兩端換算成參考物平面上的公分距離。
- 估計誤差：參考物四角各抖動 σ（自動偵測 1.0 px、手動 1.5 px）、端點各 2 px，合成標準不確定度後乘以涵蓋因子 k = 2（約 95%）。
- **不顯示假結果**：估計誤差超過 15%、參考物太小（最短邊 < 60 px）、拍得太斜（對邊長度差 > 3 倍）、兩點太近時拒絕，請使用者重拍或改用手動輸入。
- 前端（`photo_measure_math.js`）與後端（`services/photo_measure.py`）使用相同公式，pytest 交叉比對。

**後端驗證**：至少 2 張照片（不能只用一張照片推算三邊）；照片數量、尺寸與點位必須相符；每張照片都要用到；後端重算的數值與畫面數值相差超過 max(0.3 cm, 1%) 時拒絕；JPG/PNG/WebP、有大小上限。測量方式記為 `mobile_photo`，原始點位與參考物存在 `ai_analyses`。

**照片隱私**：測量照片存在不公開的資料夾，只能透過 `GET /api/seller/items/{id}/measure-photos/{name}` 由賣家本人、工作人員與 Admin 以登入 token 取得。品管頁會顯示測量照片，並畫出參考物外框（綠）與量測線（紅），方便工作人員比對。

**API**：`POST /api/seller/items/{id}/photo-measurement`（multipart：`payload` JSON + `files`）、`GET /api/seller/items/{id}/measure-photos/{name}`。`measurement_method` 增加 `mobile_photo`（CHECK 與 SQLite／PostgreSQL 升級已處理）；手動 ↔ 手機切換仍會清除尺寸。

**限制（請注意）**
- 只能量「和參考物同一平面」上的距離；商品是圓弧面、參考物沒貼齊或商品邊緣不清楚時會有誤差。
- 準確度取決於拍攝距離、角度與點選位置；合成照片測試：A4 的平均誤差 < 1%、最大約 2%，斜 35° 又有雜訊時偶爾找不到（會請使用者手動對準）；卡片手動對齊最大約 3%；合成照片沒有鏡頭變形與手震，**真實手機尚未驗證**。
- 鏡頭變形（廣角邊緣）未校正，建議參考物與商品都放在畫面中央附近。
- 需要 HTTPS 才能開相機（localhost 除外）。

| 順序 | 工作 | 狀態 |
|---|---|---|
| D-7 | 後端：參考物拍照測量 API、重算與誤差、照片私密存取、`mobile_photo` 欄位升級 | ✅ |
| D-8 | 前端計算（單應矩陣、誤差）與後端交叉比對 | ✅ |
| D-9 | OpenCV.js 參考物偵測、角點精修（校正標記已移除，只保留 A4 自動偵測） | ✅ |
| D-10 | 測量頁：相機引導、拍攝／重拍、四角調整、點選兩端、結果與錯誤提示 | ✅ |
| D-11 | 整合：上架第 2 步、品管頁顯示測量照片、AR 移入測量頁 | ✅ |
| D-12 | QA：合成照片偵測、假相機瀏覽器測試、文件 | ✅ |
| D-14 | 參考物定位框：相機畫面左下角 A4／卡片框、拍攝提示、對齊判斷、結果確認畫面 | ✅（未實機驗證） |
| D-13 | 實機測試（iPhone Safari、Android Chrome） | ⬜ 需要手機（步驟見 README） |

**測試**：pytest 162 項；`qa/detect_qa.py` 122/122（合成照片偵測與量測）；`qa/measure_qa.py` 58/58（假相機瀏覽器測試）；`qa/ui_qa.py` 316/316。詳見 TEST_REPORT.md 第 10 節。
移除校正標記後（2026-12-05）：pytest 154 項；detect_qa 61/62（A4 斜 35° 加雜訊 1 張找不到，會請使用者手動對準）；measure_qa 58/58；ui_qa 320/320。詳見 TEST_REPORT.md 第 10.7 節。
參考物定位框（2026-12-05）：pytest 170 項；measure_qa 93/93；ui_qa 320/320。詳見 TEST_REPORT.md 第 10.8 節。

**請人工確認**：
1. 依 README「在手機上測試測量」用 iPhone 與 Android 各量一件紙箱，與捲尺比對，填寫 TEST_REPORT.md 第 10 節的實機結果表
2. 試著把參考物拍得很小、很斜、很暗，確認會顯示原因而不是給出數字
3. 品管頁打開該商品，確認看得到測量照片與量測線

## 7. 需要外部服務、環境變數或特殊裝置的功能

| 功能 | 需要什麼 | 目前狀態 |
|---|---|---|
| 倉庫閘門 | 實體閘門或門禁控制器，並在 `backend/services/gate.py` 實作對應的 Gate Controller；`DX_GATE_CONTROLLER`（預設 `mock`）、`DX_GATE_ID`（預設 `WH-MAIN`） | 只有 Mock Gate Demo，未連接、也未測試任何實體設備 |
| 驗證信 | SMTP 帳號：`SMTP_HOST`、`SMTP_PORT`、`SMTP_SECURITY`、`SMTP_USER`、`SMTP_PASSWORD`、`SMTP_FROM`；正式環境 `DX_DEV_MODE=0` | 本機已實測可寄出。雲端版寄不出去，可能是平台擋 SMTP port（Render 免費方案、Railway Free/Hobby 會擋），或平台上沒設定這些變數，待確認 |
| AI 商品辨識、外觀評級、描述潤飾 | `DX_AI_PROVIDER=claude`、`ANTHROPIC_API_KEY`（依用量計費） | 程式完成、模擬測試通過；**未設定金鑰、未實際連線**，目前使用 Demo。Admin 總覽可查狀態與測試連線 |
| 市場行情 | 可靠的價格資料來源 | 沒有，因此只用平台內資料與 Admin 參考價 |
| 智慧相機 | — | 已移除（上架照片改用一般上傳或系統相機）
| 手機 AR 測量 | 支援 ARCore 的 Android 手機 + Chrome（含 Google Play Services for AR）、HTTPS（或透過 USB 轉接的 localhost） | 未實機驗證；iPhone（含 LiDAR 機型）的瀏覽器不支援 WebXR，測量頁只提供參考物拍照 |
| 參考物拍照測量 | 手機相機（iPhone Safari、Android Chrome）、HTTPS（或 localhost）；A4 紙或標準尺寸卡片 | 合成照片與假相機測試通過；**未實機驗證**。OpenCV.js 由本機提供，不需連外網 |
| 相機掃描 QR Code | 手機相機、HTTPS；不支援 BarcodeDetector 的瀏覽器需能連到 CDN 下載 jsQR | 未實機驗證；可手動輸入代碼 |
| 真實金流 | 合法金流商（綠界、藍新、LINE Pay 等）商店帳號 | 未串接。目前為模擬付款與模擬退款紀錄，所有畫面標示「模擬交易」 |
| 正式資料庫 | `DX_DATABASE_URL` 或 `DATABASE_URL`（PostgreSQL） | 程式已支援並通過測試；雲端免費方案的硬碟常在重新部署時清空，正式上線建議使用 |
| 自動提醒排程 | `DX_REMINDER_INTERVAL_MIN`（預設 60 分鐘；0 = 只能由 Admin 手動執行） | 不需外部服務。多台伺服器同時執行也不會重複發送 |
| 商品審核員帳號 | `DX_REVIEWER_USERNAME`、`DX_REVIEWER_PASSWORD_HASH`（`python -m backend.reviewer_auth` 產生）；HTTPS 環境設 `DX_COOKIE_SECURE=1` | 不需外部服務。未設定雜湊時審核登入停用（503），送審的商品無法被核准 |
| 其他設定 | `DX_EMAIL_DOMAIN`、`DX_ADMIN_EMAILS`、`DX_SEED_DEMO`、`DX_DATA_DIR` | 見 README |
