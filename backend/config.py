"""集中管理環境變數設定。重要的營運日期與時段一律存在資料庫（SystemSetting / 各 Slot 表），不寫在這裡。"""
import os
from datetime import timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DX_DATA_DIR", BASE_DIR / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
# 拍照測量的照片（可能拍到房間），不放在公開的 uploads，只有賣家本人與工作人員能透過 API 讀取
MEASURE_DIR = DATA_DIR / "measure_photos"
FRONTEND_DIR = BASE_DIR / "frontend"

# 資料庫：預設 SQLite；設定 DX_DATABASE_URL（或雲端平台提供的 DATABASE_URL）即可改用 PostgreSQL
DATABASE_URL = os.environ.get("DX_DATABASE_URL") or os.environ.get("DATABASE_URL") or (f"sqlite:///{(DATA_DIR / 'dorm_exchange.db').as_posix()}")
# Vercel 會自動設定 VERCEL=1：資料庫改用小型連線池（見 database.make_engine）
ON_VERCEL = os.environ.get("VERCEL") == "1"
# DX_DB_NULLPOOL=1：完全不保留連線，每次請求用完就關閉（較慢，連線數最少）
DB_NULLPOOL = os.environ.get("DX_DB_NULLPOOL") == "1"

# 允許登入的信箱網域
ALLOWED_EMAIL_DOMAIN = os.environ.get("DX_EMAIL_DOMAIN", "g.nccu.edu.tw")

# Dev 模式：驗證碼會印在後端 log，並在 API 回應中附上（UI 會明確標示為 Dev 模式）
DEV_MODE = os.environ.get("DX_DEV_MODE", "1") == "1"

# 預設 Admin 信箱（首次登入時自動給 admin 權限），逗號分隔
BOOTSTRAP_ADMINS = [e.strip().lower() for e in os.environ.get("DX_ADMIN_EMAILS", "admin@g.nccu.edu.tw").split(",") if e.strip()]

# AI 服務：demo（預設，規則式、明確標示非 AI）或 claude（需要 ANTHROPIC_API_KEY 或 ant auth login）
AI_PROVIDER = os.environ.get("DX_AI_PROVIDER", "demo").lower()

# 自動提醒的檢查間隔（分鐘）；0 = 不自動執行（仍可由 Admin 手動執行）
REMINDER_INTERVAL_MIN = int(os.environ.get("DX_REMINDER_INTERVAL_MIN", "60"))

# 商品審核員（Reviewer）共用帳號：帳號與「密碼雜湊」只放在伺服器環境變數（不寫進程式碼或前端）。
# 每次登入時才讀取（見 backend/reviewer_auth.py），雜湊用 `python -m backend.reviewer_auth` 產生。
#   DX_REVIEWER_USERNAME        共用審核帳號（預設 reviewer）
#   DX_REVIEWER_PASSWORD_HASH   pbkdf2_sha256$<iterations>$<salt>$<hash>；未設定時審核登入停用
#   DX_COOKIE_SECURE            1 = Session Cookie 只走 HTTPS（部署在 HTTPS 反向代理後面時請設定）
REVIEWER_SESSION_TTL = timedelta(hours=12)

TOKEN_TTL = timedelta(days=7)
CODE_TTL = timedelta(minutes=10)
TAIPEI = timezone(timedelta(hours=8))

MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_VIDEO_BYTES = 40 * 1024 * 1024
IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
VIDEO_TYPES = {"video/mp4": ".mp4", "video/webm": ".webm", "video/quicktime": ".mov"}
