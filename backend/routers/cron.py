"""排程呼叫的 API（Vercel Cron Jobs）。

Vercel 的函式不常駐，無法在背景每小時檢查提醒；改由 Vercel Cron 定時呼叫 GET /api/cron/reminders。
設定環境變數 CRON_SECRET 後，Vercel 每次呼叫都會帶上 `Authorization: Bearer <CRON_SECRET>`，
這裡只接受帶著正確密碼的請求。沒有設定 CRON_SECRET 時，這個 API 停用（本機與 Render 仍用背景排程）。
"""
import hmac
import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import state_machine as sm
from ..database import get_db
from ..services.reminders import run_reminders

log = logging.getLogger("nccu_dorm_market.cron")
router = APIRouter(prefix="/api/cron", tags=["cron"])


def require_cron_secret(request: Request) -> None:
    secret = os.environ.get("CRON_SECRET", "").strip()
    if not secret:
        raise HTTPException(404, "Not Found")
    given = request.headers.get("authorization", "")
    if not hmac.compare_digest(given.encode(), f"Bearer {secret}".encode()):
        raise HTTPException(401, "Unauthorized")


@router.get("/reminders", dependencies=[Depends(require_cron_secret)])
def cron_reminders(db: Session = Depends(get_db)):
    """檢查並發送到期提醒。已發過的提醒不會重複發送，所以重複呼叫是安全的。"""
    try:
        sent = run_reminders(db)
        sm.log(db, None, "reminders_run", detail=str(sent), actor_label="cron")
        db.commit()
    except IntegrityError:
        # 兩次排程同時執行：另一次已寫入同樣的提醒（reminder_logs 有唯一索引），這次全部取消
        db.rollback()
        log.info("reminders already sent by a concurrent run")
        return {"skipped": "concurrent run"}
    return sent
