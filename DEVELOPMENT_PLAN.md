# NCCU Dorm Market 開發計畫（DEVELOPMENT_PLAN）

對照專案規格書檢查專案後的紀錄：專案架構、資料庫設計、目前進度與開發順序。

- **最後更新**：2026-12-04（Phase 4 完成，待確認）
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
│  ├─ serializers.py          API 輸出格式（含儲位公開規則）
│  ├─ settings_store.py       系統設定（日期、上限…）讀寫
│  ├─ routers/                API
│  │  ├─ auth_routes.py       寄送驗證碼、驗證、個人資料
│  │  ├─ public.py            市集、商品、類別、總覽、通知、Open Day 活動資訊、交易紀錄
│  │  ├─ seller.py            刊登、照片、AI、建議價、AR 量測紀錄、入庫預約
│  │  ├─ buyer.py             預訂、取貨時段、模擬付款、確認收貨
│  │  ├─ staff.py             掃描 QR、入庫報到、品管、交付、現場現貨
│  │  └─ admin.py             設定、類別、時段、儲位、使用者、統計、廣播
│  └─ services/
│     ├─ reservations.py      預訂鎖定、取消、交付、確認收貨
│     ├─ payments.py          模擬付款、模擬退款（非真實金流）
│     ├─ qr.py                QR token 產生與一次性核銷
│     ├─ mailer.py            SMTP 寄送驗證碼
│     ├─ dropoffs.py          入庫預約共用規則（取消同步、時段是否已結束）
│     ├─ reminders.py         自動提醒（站內通知）
│     ├─ ai_vision.py         商品辨識、外觀評級、照片品質（Demo / Claude）
│     ├─ ai_copywriter.py     商品描述（Demo 範本 / Claude）
│     ├─ ai_status.py         AI 服務狀態與連線測試（給 Admin）
│     └─ pricing.py           建議售價（規則估算，非 AI）
├─ frontend/                  前端（原生 HTML / CSS / JS，不需建置）
│  ├─ index.html
│  ├─ css/style.css
│  └─ js/
│     ├─ app.js               路由與導覽列
│     ├─ api.js               呼叫後端 API
│     ├─ ui.js                共用元件（商品卡、標籤、倒數、對話框）
│     ├─ ar.js                AR 測量（WebXR）
│     ├─ camera.js            智慧相機：拍攝清單引導、快門／自動拍攝
│     ├─ camera_quality.js    智慧相機即時畫質檢查（亮度、反光、清晰度、晃動；非 AI）
│     └─ pages/               market, item, sell, seller, storage, buyer, reserve, pickup,
│                             openday（活動頁）, donate（捐贈區）, transactions（交易紀錄）,
│                             staff, admin, login, me, notifications, landing（首頁＝市集）
├─ tests/
│  ├─ conftest.py             測試環境（暫存資料庫、示範帳號）
│  ├─ test_flows.py           登入、權限、完整交易流程、併發預訂
│  ├─ test_phase1.py          類別分區、尺寸篩選、舊資料庫升級
│  ├─ test_phase2.py          重要日期、提醒、入庫名額、QR 入庫、品管、倉儲庫存
│  ├─ test_phase3.py          AI 辨識／評級、描述、建議價、AR 量測紀錄、AI 服務狀態
│  ├─ test_camera_quality.py  智慧相機畫質檢查（以 quickjs 執行前端程式）
│  └─ test_phase4.py          Open Day、取貨時段、QR 交付、捐贈、模擬付款、交易紀錄（完整流程）
├─ docs/schema_postgres.sql   PostgreSQL DDL（自動產生）
├─ data/                      本機資料庫與上傳照片（不進 git）
├─ requirements.txt           Python 套件
├─ Dockerfile、docker-compose.yml、.env.example
└─ README.md、SMTP_SETUP.md、DEVELOPMENT_PLAN.md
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
| 　自動提醒 | ✅ | 上架截止前（全體）、退宿前未預約入庫、入庫前一天、開學前確認預訂；每則只發一次，Admin 可關閉、調整天數、手動立即執行 |
| F3 刊登（出售／捐贈、照片、類別） | ✅ | 類別分「大型家電／生活用品」兩區 |
| F3 AI 商品辨識（類別、名稱、品牌、型號、補拍建議） | 🟡 | **目前是 Demo**：只做照片品質檢查與依照片數量的補拍建議，畫面標示「Demo・非 AI 判讀」，不產生任何辨識結果。Claude 版本已完成並以模擬回應測試，**尚未設定 API 金鑰、從未實際連線** |
| F5 AI 外觀評級（Like New / Good / Fair / Poor） | 🟡 | 同上，Demo 模式不產生評級。Claude 版本：Poor 會建議改為捐贈；套用時對應賣家自評星數，可修改 |
| 智慧相機（拍攝引導＋即時畫質檢查） | 🟢 | 依清單引導拍正面、側面、銘牌／背面、瑕疵處；即時檢查光線、反光、清晰度、晃動，合格時框線變綠，可自動拍攝；拍完自動上傳並執行照片分析。**不判斷新舊**。計算已用合成影像測試，**尚未在手機實測** |
| F4 AR 測量 | 🟢 | WebXR hit-test，可只重量某一邊；不支援時顯示原因並改手動輸入；原始量測值留存給工作人員比對；顯示量測方式與可信度。**尚未在實機驗證** |
| F5 人工品管（最終決定由工作人員） | ✅ | AI 永遠不會判定電器功能；未測試標示 Not Tested |
| F6 按鈕式問答 + 商品描述 | ✅ / 🟡 | 範本組合賣家提供的事實（含品牌型號），標示「Demo・範本組合（非 AI）」，可直接修改；修改後標示為手動撰寫。Claude 潤飾版本未串接 |
| F6 建議售價 | ✅ | 規則估算（非 AI）：平台同類成交中位數（≥ 3 筆）或 Admin 參考價 × 外觀係數 × 使用年限係數，顯示計算步驟與 ±15% 範圍；沒有資料就不給數字 |
| AI 服務狀態 | ✅ | Admin 總覽顯示各功能目前來源（Demo／Claude／規則／裝置）、是否有金鑰、最近一次真實 AI 結果；Claude 模式可「測試連線」（不計費） |
| F7 入庫預約（名額上限、QR Code） | ✅ | 同時搶名額不會超額（SQLite、PostgreSQL 都測過）；已結束的時段不能預約；Admin 可新增、修改名額（不能低於已預約人數）。QR 含預約、商品、賣家編號與隨機 token，不含個資，編號被竄改會被拒絕 |
| F8 入庫報到、品管、儲位、退件 | ✅ | 必須「掃描入庫 QR 報到 → 工作人員人工品管通過 → 分配儲位」才會變成 Available；退件必須填原因並通知賣家；同一儲位不會放兩件。相機掃描為 🟢（需實機） |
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
| 頁面 | 規格的「AR Measurement」「Storage Reservation」等已整合在刊登與賣家流程中，沒有獨立頁面，不影響功能 | — |
| 資料庫 | Row Level Security：不採用，理由見 5.4 | — |

## 5. 資料庫設計（PostgreSQL）

可執行的完整 DDL：[`docs/schema_postgres.sql`](docs/schema_postgres.sql)，由 `python -m backend.export_schema > docs/schema_postgres.sql` 從 `backend/models.py` 產生，已在 PostgreSQL 實際執行驗證。修改資料表時改 `models.py`，再重新產生 SQL 與下方欄位表。

### 5.1 規格的 11 張表與實際資料表

| 規格 | 實際資料表 |
|---|---|
| Users | `users`、`email_codes`、`auth_tokens` |
| Products | `items`、`item_photos`、`categories`、`ai_analyses` |
| Orders | `reservations` |
| Notifications | `notifications`、`reminder_logs`（自動提醒發送紀錄，防止重複） |
| Important_Dates | `system_settings`（`move_out_date`、`semester_start_date`、`listing_deadline`） |
| Storage_Appointments | `dropoff_slots`、`dropoff_appointments` |
| Warehouse_Inventory | `storage_slots` + `items.storage_slot_id`、`items.stored_at` |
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
- 一筆入庫預約對應一位賣家、一件商品、一個時段：`dropoff_appointments.seller_id / item_id / slot_id`
- 商品通過品管才會分配儲位：`items.storage_slot_id → storage_slots.id`；一個儲位同時只放一件在庫商品（`uq_item_slot_in_use`）
- 一筆出售預訂最多一筆**有效**模擬付款（部分唯一索引 `uq_payment_reservation_paid`），取消後可保留已退款紀錄：`mock_payments.reservation_id → reservations.id`、`mock_payments.payer_id → users.id`
- QR 憑證以 `purpose`（dropoff / pickup）+ `ref_id` 指向入庫預約或預訂
- 自動提醒紀錄：`reminder_logs.user_id → users.id`（NULL = 全體廣播）；`(kind, ref_key)` 唯一，同一則提醒只發一次

### 5.3 防止重複預訂、超額、重複核銷

1. 預訂：`UPDATE items SET status='reserved' WHERE id=? AND status='available'`，影響筆數不是 1 就拒絕
2. 部分唯一索引：同一商品只能有一筆 `active / handed_over` 預訂
3. 每人預訂上限、時段容量：SQLite 以 `BEGIN IMMEDIATE` 序列化；PostgreSQL 以 `SELECT … FOR UPDATE` 鎖定買家列與時段列
4. QR 核銷：`UPDATE qr_tokens SET status='used' WHERE id=? AND status='active'`；QR 上的編號必須與資料庫紀錄一致；交付時鎖定訂單列，並確認商品仍是 reserved、出售商品已付款（模擬）
8. 模擬付款：部分唯一索引 `uq_payment_reservation_paid`，同一筆訂單同時送出多次付款只會成功一次
5. 儲位：品管與移動儲位時鎖定儲位列，並有部分唯一索引 `uq_item_slot_in_use`
6. 狀態同步：賣家撤回、取消，或 Admin 取消商品時，未報到的入庫預約一併取消、QR 作廢、名額與預計儲位釋出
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

#### `dropoff_slots`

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
| `title` | VARCHAR(100) | ✔ |  | `''` |
| `brand` | VARCHAR(60) | ✔ |  | `''` |
| `model_number` | VARCHAR(60) | ✔ |  | `''` |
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
| `defects_note` | TEXT | ✔ |  | `''` |
| `description` | TEXT | ✔ |  | `''` |
| `description_source` | VARCHAR(30) |  |  |  |
| `description_confirmed` | BOOLEAN | ✔ |  | `false` |
| `grade` | VARCHAR(2) |  |  |  |
| `function_test` | VARCHAR(20) | ✔ |  | `not_tested` |
| `storage_slot_id` | INTEGER |  | FK → `storage_slots.id` |  |
| `planned_slot_id` | INTEGER |  | FK → `storage_slots.id` |  |
| `stored_at` | TIMESTAMP WITHOUT TIME ZONE |  |  |  |
| `created_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |
| `updated_at` | TIMESTAMP WITHOUT TIME ZONE | ✔ |  | （建立時間） |

- 部分唯一索引 `uq_item_slot_in_use`（storage_slot_id）WHERE `storage_slot_id IS NOT NULL AND status IN ('stored','available','reserved')`
- CHECK `ck_item_seller_condition`：`seller_condition IS NULL OR seller_condition BETWEEN 1 AND 5`
- CHECK `ck_item_price`：`price >= 0 AND (listing_type = 'sell' OR price = 0)`
- CHECK `ck_item_status`：`status IN ('draft','pending_inspection','stored','available','reserved','sold','picked_up','rejected','donation','cancelled')`
- CHECK `ck_item_dims_positive`：`(length_cm IS NULL OR length_cm > 0) AND (width_cm IS NULL OR width_cm > 0) AND (height_cm IS NULL OR height_cm > 0)`
- CHECK `ck_item_listing_type`：`listing_type IN ('sell','donate')`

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

#### `dropoff_appointments`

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

## 7. 需要外部服務、環境變數或特殊裝置的功能

| 功能 | 需要什麼 | 目前狀態 |
|---|---|---|
| 驗證信 | SMTP 帳號：`SMTP_HOST`、`SMTP_PORT`、`SMTP_SECURITY`、`SMTP_USER`、`SMTP_PASSWORD`、`SMTP_FROM`；正式環境 `DX_DEV_MODE=0` | 本機已實測可寄出。雲端版寄不出去，可能是平台擋 SMTP port（Render 免費方案、Railway Free/Hobby 會擋），或平台上沒設定這些變數，待確認 |
| AI 商品辨識、外觀評級、描述潤飾 | `DX_AI_PROVIDER=claude`、`ANTHROPIC_API_KEY`（依用量計費） | 程式完成、模擬測試通過；**未設定金鑰、未實際連線**，目前使用 Demo。Admin 總覽可查狀態與測試連線 |
| 市場行情 | 可靠的價格資料來源 | 沒有，因此只用平台內資料與 Admin 參考價 |
| 智慧相機 | 手機或電腦相機、HTTPS（localhost 除外）；iPhone Safari 與 Android Chrome 都支援 | 未實機驗證；無法開相機時改用一般上傳 |
| AR 測量 | Android Chrome + ARCore 手機、HTTPS | 未實機驗證；不支援時頁面說明原因（非 HTTPS／無 WebXR／裝置不支援）並改手動輸入 |
| 相機掃描 QR Code | 手機相機、HTTPS；不支援 BarcodeDetector 的瀏覽器需能連到 CDN 下載 jsQR | 未實機驗證；可手動輸入代碼 |
| 真實金流 | 合法金流商（綠界、藍新、LINE Pay 等）商店帳號 | 未串接。目前為模擬付款與模擬退款紀錄，所有畫面標示「模擬交易」 |
| 正式資料庫 | `DX_DATABASE_URL` 或 `DATABASE_URL`（PostgreSQL） | 程式已支援並通過測試；雲端免費方案的硬碟常在重新部署時清空，正式上線建議使用 |
| 自動提醒排程 | `DX_REMINDER_INTERVAL_MIN`（預設 60 分鐘；0 = 只能由 Admin 手動執行） | 不需外部服務。多台伺服器同時執行也不會重複發送 |
| 其他設定 | `DX_EMAIL_DOMAIN`、`DX_ADMIN_EMAILS`、`DX_SEED_DEMO`、`DX_DATA_DIR` | 見 README |
