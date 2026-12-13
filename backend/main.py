import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .config import AI_PROVIDER, DEV_MODE, FRONTEND_DIR, ON_VERCEL, REMINDER_INTERVAL_MIN, UPLOAD_DIR
from .database import SessionLocal, engine
from .routers import admin, auth_routes, buyer, cron, public, reviewer, seller, staff, warehouse
from .seed import init_db
from .storage import LocalStorage, get_storage
from . import timing
from .services.reminders import run_reminders

log = logging.getLogger("nccu_dorm_market")


def _run_reminders_once() -> None:
    with SessionLocal() as db:
        run_reminders(db)


async def _reminder_loop(interval_min: int) -> None:
    """定期檢查重要日期並發送站內提醒；單次失敗只記錄，不影響網站運作。"""
    while True:
        try:
            await asyncio.to_thread(_run_reminders_once)
        except Exception:  # noqa: BLE001
            log.exception("reminder run failed")
        await asyncio.sleep(interval_min * 60)


def check_vercel_config() -> None:
    """Vercel 的磁碟不會保留資料：一定要使用 PostgreSQL 與 Supabase Storage，缺設定時直接說明原因。"""
    missing = []
    if engine.dialect.name == "sqlite":
        missing.append("DX_DATABASE_URL（Supabase PostgreSQL 的 Transaction pooler 網址）")
    if isinstance(get_storage(), LocalStorage):
        missing.append("SUPABASE_URL 與 SUPABASE_SERVICE_ROLE_KEY")
    if missing:
        raise RuntimeError("在 Vercel 上執行需要設定環境變數：" + "、".join(missing))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if ON_VERCEL:
        check_vercel_config()
    init_db()
    # Vercel 的函式不常駐，背景迴圈不會可靠地執行：改由 Vercel Cron 呼叫 /api/cron/reminders
    run_loop = REMINDER_INTERVAL_MIN > 0 and not ON_VERCEL
    task = asyncio.create_task(_reminder_loop(REMINDER_INTERVAL_MIN)) if run_loop else None
    yield
    if task:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="NCCU Dorm Market", lifespan=lifespan)

for r in (auth_routes.router, public.router, seller.router, buyer.router, staff.router, warehouse.router, admin.router,
          reviewer.router, cron.router):
    app.include_router(r)


timing.install(engine)


@app.middleware("http")
async def server_timing(request, call_next):
    """API 回應附上 Server-Timing（資料庫查詢次數與時間），用來找出慢的 API。"""
    if not request.url.path.startswith("/api/"):
        return await call_next(request)
    stats = timing.start()
    response = await call_next(request)
    response.headers["Server-Timing"] = timing.header(stats)
    return response


@app.middleware("http")
async def frontend_no_stale_cache(request, call_next):
    """前端 HTML/JS/CSS 每次都向伺服器確認版本（有 ETag，沒改時回 304），
    避免瀏覽器沿用舊版模組，造成更新後新頁面打不開。"""
    response = await call_next(request)
    path = request.url.path
    if not path.startswith(("/api/", "/uploads/")):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/api/health")
def health():
    return {"ok": True, "dev_mode": DEV_MODE, "ai_provider": AI_PROVIDER}


if isinstance(get_storage(), LocalStorage):  # 存在 Supabase Storage 時，照片網址直接指向 Supabase
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
