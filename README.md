# NCCU Dorm Market

政大住宿生專屬的宿舍二手物循環媒合平台。退宿前 AI 輔助上架 → 預約地下室入庫 → 工作人員品管 → 正式上架；買家線上預訂 → 預約 Open Day → 開學現場驗收取貨。**本平台不提供面交。**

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

登入方式：輸入政大信箱 → 收 6 位數驗證碼 → 登入，不需要密碼。Dev 模式下（未設定 `SMTP_HOST`），驗證碼會印在後端 log，並在登入頁以「Dev 模式」標示顯示。任何 `@g.nccu.edu.tw` 信箱第一次登入時，會自動建立 Buyer + Seller 帳號。正式寄信設定見 `SMTP_SETUP.md`。

## 環境變數

| 變數 | 預設 | 說明 |
|---|---|---|
| `DX_DEV_MODE` | `1` | `0` 時 API 不回傳驗證碼；未設定 SMTP 時寄送會失敗 |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_SECURITY` / `SMTP_USER` / `SMTP_PASSWORD` / `SMTP_FROM` | — | 設定後改用 SMTP 寄送驗證碼 |
| `DX_EMAIL_DOMAIN` | `g.nccu.edu.tw` | 允許登入的信箱網域 |
| `DX_ADMIN_EMAILS` | `admin@g.nccu.edu.tw` | 首次登入即成為 Admin 的信箱（逗號分隔） |
| `DX_AI_PROVIDER` | `demo` | `claude`：用 Claude（`claude-opus-5-5`）做外觀分析與文案潤飾，需要 `ANTHROPIC_API_KEY` |
| `DX_SEED_DEMO` | `1` | 是否建立示範帳號與示範商品 |
| `DX_DATA_DIR` | `./data` | 資料庫與上傳檔案的位置 |
| `DX_REMINDER_INTERVAL_MIN` | `60` | 自動提醒的檢查間隔（分鐘）；`0` 表示只由 Admin 手動執行 |
| `DX_DATABASE_URL`（或 `DATABASE_URL`） | SQLite | 例：`postgresql://user:pass@host:5432/dbname`，設定後改用 PostgreSQL |

## 商品狀態機（`backend/state_machine.py`）

```
Draft → Pending Inspection → Stored → Available → Reserved → Sold（出售）/ Picked Up（捐贈）
                         ↘ Rejected → Donation
任何進行中狀態 → Cancelled（依角色限制）
```

| 轉換 | 誰可以做 | 條件 |
|---|---|---|
| Draft → Pending Inspection | 賣家本人 | 名稱、類別、照片、售價、外觀自評、已確認描述 |
| Pending → Draft / Cancelled | 賣家本人 | 尚未入庫報到 |
| Pending → Stored → Available | Staff | 已掃描入庫 QR、人工品管通過、已分配儲位 |
| Pending → Rejected | Staff | 品管未通過 |
| Available → Reserved | 買家（後端原子性鎖定） | 未達每人上限、不是自己的商品 |
| Reserved → Available | 買家取消 / Admin 標記未取貨 | 尚未交付 |
| Reserved → Sold / Picked Up | 買家確認收貨 | Staff 已核銷取貨 QR 並交付 |
| Rejected → Donation | 賣家 / Staff / Admin | — |

每次轉換都會寫入 `audit_logs`。

## 預訂的防重複機制

1. 每個交易以 `BEGIN IMMEDIATE` 開始，同一時間只有一個寫入交易
2. `UPDATE items SET status='reserved' WHERE id=? AND status='available'`，影響筆數不是 1 就拒絕
3. 資料庫部分唯一索引：同一件商品只能有一筆 `active / handed_over` 預訂
4. 每人預訂上限（`reservation_limit`，Admin 可調整）在同一個交易中由後端檢查

## AI / AR 的誠實原則

- **AI 品管（`backend/services/ai_vision.py`）**：預設的 `DemoVisionProvider` **不是 AI**，只做真實計算的照片品質檢查（解析度、亮度、清晰度），回傳時帶 `is_demo=true`，前端會標示「Demo・非 AI 判讀」；它不產生任何瑕疵或新舊程度判斷。`ClaudeVisionProvider` 只就外觀提出建議，賣家可以修改。任何 provider 都**不會**從照片判定電器功能（`function_claim` 固定為 `not_assessed`）。
- **文案（`ai_copywriter.py`）**：預設的範本只組合賣家點選的事實；Claude 版本被限制只能使用同一份事實清單。生成後一律需要賣家確認才能送出。
- **AR 測量（`frontend/js/ar.js`）**：使用 WebXR hit-test（Android Chrome + ARCore、HTTPS）。不支援的裝置會改用手動測量，或留空由 Staff 實測。系統不會產生虛構數值，尺寸來源會標示為 AR / 手動 / 工作人員實測。
- **金流**：只寫入 `mock_payments`（狀態 `mock_recorded`），所有介面都標示「模擬紀錄，未實際付款或撥款」。

## 測試

```bash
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
  settings_store.py  系統設定（日期、上限…，存在資料庫）
  serializers.py     API 輸出格式（含儲位公開規則）
  seed.py            初始資料
  services/          qr, reservations, ai_vision, ai_copywriter, mailer
  export_schema.py   產生 docs/schema_postgres.sql
  routers/           auth_routes, public, seller, buyer, staff, admin
frontend/
  index.html, css/style.css
  js/app.js（路由）, api.js, ui.js, ar.js, pages/*.js（12 個主要頁面 + 個人頁、通知）
tests/
```
