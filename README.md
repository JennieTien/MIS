# NCCU Dorm Market

政大住宿生專屬的宿舍二手物循環媒合平台。退宿前 AI 輔助填寫商品資料 → 送出審核 → 商品審核員人工核准（商品公開、產生入庫 QR Code）→ 到地下室倉庫掃描報到入庫 → 工作人員品管；買家線上預訂 → 選擇 Open Day 時段 → 開學現場驗收取貨。**本平台不提供面交。**

## 技術架構

- 後端：FastAPI + SQLAlchemy 2 + SQLite（`data/dorm_exchange.db`，啟動時自動建立）；設定 `DX_DATABASE_URL` 即可改用 PostgreSQL
- 架構分析、資料庫設計與各 Phase 進度：[`DEVELOPMENT_PLAN.md`](DEVELOPMENT_PLAN.md)；PostgreSQL schema：[`docs/schema_postgres.sql`](docs/schema_postgres.sql)
- 前端：原生 HTML / CSS / ES Modules，不需要建置步驟，由 FastAPI 直接提供
- QR Code：後端產生隨機 token 並存入資料庫，核銷時以條件式 UPDATE 確保每張只能使用一次

## 啟動

```bash
pip install -r requirements.txt
python -m uvicorn backend.main:app --reload --port 8000
# 開啟 http://localhost:8000
```

### 示範帳號（`DX_SEED_DEMO=1`，預設開啟）

| 角色 | 信箱 |
|---|---|
| Admin | admin@g.nccu.edu.tw |
| Staff | staff@g.nccu.edu.tw |
| Seller + Buyer | seller.demo@g.nccu.edu.tw |
| Buyer + Seller | buyer.demo@g.nccu.edu.tw |

登入方式：輸入政大信箱 → 收 6 位數驗證碼 → 登入，不需要密碼。商品審核員不使用政大信箱登入，見下方「商品審核員（Reviewer）」。Dev 模式下（未設定 `SMTP_HOST`），驗證碼會印在後端 log，並在登入頁以「Dev 模式」標示顯示。任何 `@g.nccu.edu.tw` 信箱第一次登入時，會自動建立 Buyer + Seller 帳號。正式寄信設定見 `SMTP_SETUP.md`。

### 商品審核員（Reviewer）

Reviewer 是獨立角色：所有負責商品審核的工作人員共用一組帳號密碼，由系統管理者以環境變數設定，伺服器只保存密碼的 PBKDF2 雜湊。

```bash
python -m backend.reviewer_auth          # 輸入密碼（至少 12 字元），印出 DX_REVIEWER_PASSWORD_HASH
export DX_REVIEWER_USERNAME=reviewer
export DX_REVIEWER_PASSWORD_HASH='pbkdf2_sha256$...'   # 保留單引號
# 開啟 http://localhost:8000/#/review/login
```

- 沒有設定 `DX_REVIEWER_PASSWORD_HASH` 時，審核登入停用（回傳 503）。
- 登入後是 HttpOnly、SameSite=Strict 的 Session Cookie（只送往 `/api/reviewer`）；更換帳號或密碼後，所有既有 Session 立即失效。
- 審核員只能使用審核功能（待審清單、核准、拒絕、要求補件、私訊、審核紀錄），不能刊登、預訂、交易或修改系統設定；一般使用者（含 Admin）也不能使用審核 API。
- 審核紀錄只記錄共用帳號名稱，不代表個別操作人員。

### 在手機上測試測量（iPhone／Android）

上架第 2 步選「使用手機測量」→「開始測量」會進入測量頁，有兩種方式：

| 方式 | iPhone Safari | Android Chrome |
|---|---|---|
| 參考物拍照（A4 紙／標準卡片） | ✅ | ✅ |
| AR 測量（WebXR） | ❌ iOS 瀏覽器不支援 WebXR（LiDAR 機型也一樣） | ✅ 需支援 ARCore 的手機 |

手機開相機需要 **HTTPS**（或 `localhost`）。最簡單的方式是用 GitHub Codespaces 取得 HTTPS 網址，iPhone 與 Android 都能用：

1. GitHub 專案頁 → Code → Codespaces → Create codespace on main
2. 在 Codespace 的終端機執行：
   ```bash
   pip install -r requirements.txt
   python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
   ```
   預設是開發模式（`DX_DEV_MODE=1`），登入驗證碼會直接顯示在畫面上，不需要設定 SMTP。
3. 下方「連接埠（Ports）」分頁找到 8000，複製 `https://…-8000.app.github.dev` 網址，用手機打開
   - 連接埠預設是 Private：手機瀏覽器需要先登入同一個 GitHub 帳號
   - 也可以改成 Public（右鍵 → Port Visibility → Public），手機就不用登入 GitHub；但開發模式下**任何拿到網址的人都能登入任何帳號**，測完請改回 Private 或停止 Codespace
4. 用 `seller.demo@g.nccu.edu.tw` 登入，先建立一件草稿商品
5. 準備參考物：一張平整的 A4 白紙（可自動辨識），或學生證、悠遊卡等標準尺寸卡片（需手動對準四角）
6. 測量（拿一個紙箱，先用捲尺量好長寬高）：
   - 把參考物貼在紙箱正面，拍正面量寬、高；再把參考物貼在側面，拍側面量長
   - 相機畫面左下角有參考物定位框（A4 直放 210 × 297 mm、卡片 85.6 × 53.98 mm，可按「↻ 直放／橫放」切換）：把 A4 紙或卡片放進框內、邊緣對齊框線，再讓紙箱也在畫面中；A4 對齊時框線變綠、「對齊」狀態燈亮起
   - 確認參考物四角（可拖曳，有放大鏡）→ 點選紙箱兩端 → 三邊量完按「確認並帶回表單」
   - Android Chrome 另外試「使用 AR 測量」
7. 與捲尺的數值比對，結果填在 TEST_REPORT.md 第 10 節的實機結果表
8. 也請試試失敗情況：參考物拍得很小、很斜、很暗、拒絕相機權限，畫面應顯示原因並可改用手動輸入，不會給出數字

**Android 也可以用 USB 轉接 localhost**（不需要 Codespaces）：

1. 手機：設定 → 關於手機 → 連點「版本號碼」7 次開啟開發人員選項 → 開啟「USB 偵錯」
2. 用 USB 線接電腦，手機上允許偵錯
3. 電腦開 Chrome 輸入 `chrome://inspect`（Edge 用 `edge://inspect`）→ Port forwarding → 新增 `8000` → `localhost:8000`，勾選 Enable
4. 手機 Chrome 打開 `http://localhost:8000`

## 部署到 Render（免費方案，展示用）

專案根目錄的 `render.yaml` 是 Render Blueprint，用 `Dockerfile` 建置。

1. 註冊 [Brevo](https://www.brevo.com)（寄驗證信用，免費方案一天 300 封）：
   - Senders, Domains & Dedicated IPs → Senders → 新增並驗證寄件信箱
   - SMTP & API → API Keys → 產生 API 金鑰
2. Render Dashboard → New → Blueprint → 選這個 GitHub repo
3. 依提示填入機密變數：
   - `BREVO_API_KEY`：步驟 1 的 API 金鑰
   - `BREVO_SENDER`：例如 `NCCU Dorm Market <你的寄件信箱>`
   - `DX_REVIEWER_PASSWORD_HASH`：`python -m backend.reviewer_auth` 產生的雜湊，**不要加引號**
   - `DX_ADMIN_EMAILS`：管理者的政大信箱
4. 部署完成後打開 `https://<服務名稱>.onrender.com`；審核後台在 `/#/review/login`

免費方案的限制：
- 沒有永久磁碟：重新部署、重啟或休眠後，SQLite 資料與上傳照片都會清空
- 閒置 15 分鐘會休眠，下次開啟要等約一分鐘；休眠時自動提醒不會執行
- 擋住 SMTP 連接埠（25、465、587），所以要用 Brevo 寄信
- 要長期保存資料，請改用付費方案並掛載磁碟到 `/app/data`，或設定 `DX_DATABASE_URL` 改用外部 PostgreSQL（照片仍需磁碟）

## 部署到 Vercel + Supabase（免費方案，資料會保留）

Vercel 執行網站與 API（根目錄 `app.py` 轉接 `backend.main:app`，設定在 `vercel.json`），Supabase 提供 PostgreSQL 與照片儲存。
Vercel 的函式不常駐、磁碟不保留，所以一定要設定 Supabase；缺少設定時，Vercel 的 Logs 會直接列出缺少哪些環境變數。

**1. Supabase**
1. New project，Region 要和 `vercel.json` 的 `regions` 同一區，否則每次查詢都要跨區來回，網站會很慢。目前的 Supabase 專案在 **South Asia (Mumbai)**，所以 `vercel.json` 設成 `"regions": ["bom1"]`；新建專案若選 **Southeast Asia (Singapore)**（離台灣較近），請把 `regions` 改成 `["sin1"]`。對照：Mumbai = `bom1`、Singapore = `sin1`、Tokyo = `hnd1`。資料庫密碼建議只用英文與數字。
2. Storage → New bucket：`item-photos` 勾選 **Public**；`measure-photos` **不要**勾 Public（測量照片可能拍到房間，只透過 API 給賣家本人與工作人員看）。File size limit 都設 50 MB。
3. 記下：
   - 資料庫網址：上方 **Connect** → **Transaction pooler**（port 6543），把 `[YOUR-PASSWORD]` 換成資料庫密碼
   - Project URL：`https://<專案代碼>.supabase.co`
   - 服務金鑰：Project Settings → API Keys → **Legacy API keys** 的 `service_role`（可繞過權限的機密金鑰，只放在 Vercel 的環境變數）

**2. Vercel**
1. 用 GitHub 登入 → Add New → Project → 匯入這個 repo（Framework 會偵測為 FastAPI，不需要改建置設定）。
2. 部署前在 Environment Variables 加入：

| 變數 | 值 |
|---|---|
| `DX_DATABASE_URL` | Supabase 的 Transaction pooler 網址 |
| `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` | Supabase 的 Project URL 與 `service_role` 金鑰 |
| `DX_DEV_MODE` / `DX_SEED_DEMO` / `DX_COOKIE_SECURE` | `0` / `0` / `1` |
| `DX_EMAIL_DOMAIN` / `DX_ADMIN_EMAILS` | `g.nccu.edu.tw` / 管理者的政大信箱 |
| `DX_REVIEWER_USERNAME` / `DX_REVIEWER_PASSWORD_HASH` | `reviewer` / `python -m backend.reviewer_auth` 產生的雜湊（**不要加引號**） |
| `BREVO_API_KEY` / `BREVO_SENDER` | 寄驗證信（也可以改設 `SMTP_*`：Vercel 不擋 587） |
| `CRON_SECRET` | 隨機的長字串（例如 `python -c "import secrets;print(secrets.token_urlsafe(24))"`），Vercel Cron 呼叫提醒 API 時會帶上 |

3. Deploy。之後 push 到 `main` 會自動重新部署，資料與照片都會保留。

**說明與限制**
- 到期提醒：`vercel.json` 的 Cron 每天 01:00 UTC（台灣 09:00）呼叫 `/api/cron/reminders`；免費方案一天只能一次，只在正式（Production）部署執行。管理員後台的「立即執行」照常可用。
- 第一次啟動會自動建表；多個實例同時啟動時以 PostgreSQL advisory lock 依序執行，不會重複建立資料。
- Vercel 單次請求上限約 4.5 MB：照片在瀏覽器先縮成最長邊 1600 px；影片由瀏覽器直接上傳到 Supabase。
- Supabase 免費專案連續 7 天沒有使用會暫停，到 Supabase 後台按 Restore 即可恢復，資料不會遺失。
- Vercel 免費方案限非商業用途；Supabase 免費額度為資料庫 500 MB、檔案 1 GB。

## 環境變數

| 變數 | 預設 | 說明 |
|---|---|---|
| `DX_DEV_MODE` | `1` | `0` 時 API 不回傳驗證碼；未設定 Brevo 或 SMTP 時寄送會失敗 |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_SECURITY` / `SMTP_USER` / `SMTP_PASSWORD` / `SMTP_FROM` | — | 設定後改用 SMTP 寄送驗證碼 |
| `BREVO_API_KEY` / `BREVO_SENDER` | — | 設定後改用 Brevo HTTPS API 寄送驗證碼（優先於 SMTP）；`BREVO_SENDER` 須是 Brevo 已驗證的寄件信箱 |
| `DX_EMAIL_DOMAIN` | `g.nccu.edu.tw` | 允許登入的信箱網域 |
| `DX_ADMIN_EMAILS` | `admin@g.nccu.edu.tw` | 首次登入即成為 Admin 的信箱（逗號分隔） |
| `DX_AI_PROVIDER` | `demo` | `claude`：用 Claude（`claude-opus-5-5`）做外觀分析與文案潤飾，需要 `ANTHROPIC_API_KEY` |
| `DX_SEED_DEMO` | `1` | 是否建立示範帳號與示範商品 |
| `DX_DATA_DIR` | `./data` | 資料庫與上傳檔案的位置 |
| `DX_REMINDER_INTERVAL_MIN` | `60` | 自動提醒的檢查間隔（分鐘）；`0` 表示只由 Admin 手動執行 |
| `CRON_SECRET` | — | 設定後啟用 `GET /api/cron/reminders`（Vercel Cron 每天呼叫一次，請求需帶 `Authorization: Bearer <CRON_SECRET>`）。Vercel 上不跑背景排程，改用這個 |
| `DX_DATABASE_URL`（或 `DATABASE_URL`） | SQLite | 例：`postgresql://user:pass@host:5432/dbname`，設定後改用 PostgreSQL。Supabase 請用 Connect → Transaction pooler（port 6543）的網址；密碼有特殊字元時要先做網址編碼 |
| `SUPABASE_URL` / `SUPABASE_SERVICE_ROLE_KEY` | — | 兩個都設定後，照片改存 Supabase Storage（Vercel 必須設定）；未設定時存在 `DX_DATA_DIR` 底下。服務金鑰只放在伺服器環境變數，不要放進前端或 Git |
| `DX_STORAGE_PHOTO_BUCKET` / `DX_STORAGE_MEASURE_BUCKET` | `item-photos` / `measure-photos` | Supabase 的 bucket 名稱：商品照片與影片（**Public**）、測量照片（**Private**） |
| `DX_DB_NULLPOOL` | `0` | `1`：不保留資料庫連線池，每次請求用完就關閉（較慢；Vercel 上預設改用每個實例最多 2 條的小型連線池） |
| `DX_REVIEWER_USERNAME` | `reviewer` | 商品審核員共用帳號 |
| `DX_REVIEWER_PASSWORD_HASH` | — | 審核密碼的雜湊（`python -m backend.reviewer_auth` 產生）；未設定時審核登入停用 |
| `DX_COOKIE_SECURE` | `0` | `1`：審核 Session Cookie 只透過 HTTPS 傳送（正式環境請設定） |

## 商品狀態機（`backend/state_machine.py`）

```
Draft → Pending Review ─(Reviewer 核准)→ Listed＝Approved / Awaiting Check-in → Stored → Available → Reserved → Sold / Picked Up
            │  ↑                                   （公開、可預訂、產生入庫 QR）     （已入庫）   （品管通過）
            │  └─ Revision Requested（賣家修改後重新送審）
            └──→ Review Rejected（不同意上架）
Stored ─(品管未通過)→ Rejected → Donation；任何進行中狀態 → Cancelled（依角色限制）
```

| 轉換 | 誰可以做 | 條件 |
|---|---|---|
| Draft → Pending Review | 賣家本人 | 名稱、類別、照片、描述（已確認）、售價、尺寸、使用時間、外觀狀況、功能測試狀態 |
| Pending Review → Listed | **只有 Reviewer** | 仍是待審核；同時產生入庫 QR Code |
| Pending Review → Review Rejected / Revision Requested | 只有 Reviewer | 必須填寫原因 |
| Revision Requested → Pending Review | 賣家本人 | 修改後重新送審 |
| Listed → Stored → Available | Staff | 已掃描入庫 QR、確認放入儲位、人工品管通過 |
| Listed / Stored / Available → Reserved | 買家（後端原子性鎖定） | 未達每人上限、不是自己的商品；現場登記只限 Available |
| Reserved → Listed / Stored / Available | 買家取消 / Admin 標記未取貨 | 依實際庫存決定回到哪個狀態 |
| Reserved → Sold / Picked Up | 買家確認收貨 | 已入庫、品管通過、Staff 已核銷取貨 QR 並交付 |
| Stored / Reserved → Rejected | Staff | 品管未通過（已預訂者自動取消並模擬退款） |

**商品狀態與庫存狀態分開**：審核通過即可預訂，但「是否已入庫、是否通過品管」由 `warehouse_inventory` 與品管紀錄判斷（API 的 `stock_state`），不從商品狀態推斷。每次轉換都會寫入 `audit_logs`，審核動作另寫入 `review_history`。

## 預訂的防重複機制

1. 每個交易以 `BEGIN IMMEDIATE` 開始，同一時間只有一個寫入交易
2. `UPDATE items SET status='reserved' WHERE id=? AND status=<剛讀到的可預訂狀態>`，影響筆數不是 1 就拒絕
3. 資料庫部分唯一索引：同一件商品只能有一筆 `active / handed_over` 預訂
4. 每人預訂上限（`reservation_limit`，Admin 可調整）在同一個交易中由後端檢查

## AI / AR 的誠實原則

- **AI 品管（`backend/services/ai_vision.py`）**：上架頁的「AI 智慧品管」按鈕已移除（2026-12-05），以下程式保留但目前沒有畫面使用。預設的 `DemoVisionProvider` **不是 AI**，只做真實計算的照片品質檢查（解析度、亮度、清晰度），回傳時帶 `is_demo=true`，前端會標示「Demo・非 AI 判讀」；它不產生任何瑕疵或新舊程度判斷。`ClaudeVisionProvider` 只就外觀提出建議，賣家可以修改。任何 provider 都**不會**從照片判定電器功能（`function_claim` 固定為 `not_assessed`）。
- **文案（`ai_copywriter.py`）**：預設的範本只組合賣家點選的事實；Claude 版本被限制只能使用同一份事實清單。生成後一律需要賣家確認才能送出。
- **手機測量**：
  - AR（`frontend/js/ar.js`）使用 WebXR hit-test（Android Chrome + ARCore、HTTPS），由使用者點選端點，不會自動辨識物體尺寸。
  - 參考物拍照（`frontend/js/pages/measure.js`）以 OpenCV.js 偵測參考物（不是 AI），使用者確認四角、點選兩端後以單應矩陣換算；畫面顯示估計誤差（k = 2），誤差超過 15% 或參考物太小、太斜時拒絕並說明原因，不給數字。後端用上傳的照片與點位重算一次。
  - 都不能用時可以手動輸入，或留空由 Staff 實測。尺寸來源標示為手動 / 手機 AR / 參考物拍照 / 工作人員實測。
- **金流**：只寫入 `mock_payments`（狀態 `mock_recorded`），所有介面都標示「模擬紀錄，未實際付款或撥款」。

## 測試

```bash
pip install -r requirements-dev.txt   # 測試套件（部署時不需要）
python -m pytest tests -q
```

SQLite 與 PostgreSQL 都可以跑同一套測試。涵蓋四種角色的權限、完整的上架 → 入庫 → 預訂 → 取貨流程、QR Code 只能核銷一次、每人 3 件上限、取消與未取貨釋出、8 個執行緒同時搶同一件商品（只有 1 筆成功）、品管未通過轉捐贈，現場現貨使用同一套鎖定機制，以及類別分區、尺寸篩選與舊資料庫自動升級。

## 目錄

```
backend/
  main.py            App 入口與路由註冊
  models.py          資料表
  state_machine.py   商品狀態機
  auth.py            政大信箱驗證、token、角色
  reviewer_auth.py   商品審核員共用帳號登入、Session Cookie、密碼雜湊工具
  settings_store.py  系統設定（日期、上限…，存在資料庫）
  serializers.py     API 輸出格式（含儲位公開規則）
  seed.py            初始資料
  services/          review（人工審核與私訊）, checkin, qr, reservations, ai_vision, ai_copywriter, mailer
  export_schema.py   產生 docs/schema_postgres.sql
  routers/           auth_routes, public, seller, buyer, staff, warehouse, admin, reviewer
frontend/
  index.html, css/style.css
  js/app.js（路由）, api.js, ui.js, ar.js, pages/*.js（12 個主要頁面 + 個人頁、通知）
tests/
```
