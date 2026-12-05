"""倉庫 QR Code 入庫報到、工作人員確認交付、Gate Access 紀錄。

報到機（倉庫入口的平板／掃描器）與 Staff Scanner 都以工作人員帳號登入後使用；
之後接上實體閘門設備時，閘門控制見 services/gate.py。
"""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import require_role
from ..database import get_db
from ..models import GateAccessLog, User, WarehouseCheckinRecord
from ..serializers import dt
from ..services import checkin, gate

router = APIRouter(prefix="/api/warehouse", tags=["warehouse"])
staff_only = require_role("staff")


@router.get("/gate")
def gate_info(user: User = Depends(staff_only)):
    return gate.info()


class ScanBody(BaseModel):
    code: str = Field(max_length=200)
    gate_id: Optional[str] = Field(default=None, max_length=30)


@router.post("/scan")
def scan(body: ScanBody, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    """掃描入庫 QR Code：驗證成功才寫入報到紀錄並開啟閘門；失敗時商品狀態不變、閘門不開，並記錄掃描結果。"""
    return checkin.scan(db, body.code, user, body.gate_id)


@router.get("/checkins")
def list_checkins(status: Literal["arrived", "confirmed", "cancelled", "all"] = "arrived",
                  user: User = Depends(staff_only), db: Session = Depends(get_db)):
    stmt = select(WarehouseCheckinRecord)
    if status != "all":
        stmt = stmt.where(WarehouseCheckinRecord.status == status)
    rows = db.scalars(stmt.order_by(WarehouseCheckinRecord.id.desc()).limit(300)).all()
    return [checkin.record_out(db, r) for r in rows]


class ConfirmBody(BaseModel):
    storage_slot_id: int


@router.post("/checkins/{record_id}/confirm")
def confirm(record_id: int, body: ConfirmBody, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    """工作人員確認商品已實際放入儲位：建立庫存紀錄，商品變成 Stored（等待品管）。"""
    rec = checkin.confirm(db, record_id, body.storage_slot_id, user)
    try:
        db.commit()
    except IntegrityError:  # 唯一索引：儲位剛被其他商品使用
        db.rollback()
        raise HTTPException(409, "此儲位剛被其他商品使用，請重新選擇")
    return checkin.record_out(db, rec)


class CancelBody(BaseModel):
    reason: str = Field(min_length=1, max_length=200)


@router.post("/checkins/{record_id}/cancel")
def cancel(record_id: int, body: CancelBody, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    """報到後沒有實際交付：取消報到，商品維持 Listed，賣家會收到新的 QR Code。"""
    rec = checkin.cancel_arrival(db, record_id, user, body.reason.strip())
    db.commit()
    return checkin.record_out(db, rec)


@router.get("/gate-logs")
def gate_logs(result: Optional[Literal["granted", "denied"]] = None, limit: int = 200,
              user: User = Depends(staff_only), db: Session = Depends(get_db)):
    stmt = select(GateAccessLog)
    if result:
        stmt = stmt.where(GateAccessLog.result == result)
    rows = db.scalars(stmt.order_by(GateAccessLog.id.desc()).limit(max(1, min(limit, 1000)))).all()
    return [{"id": g.id, "created_at": dt(g.created_at), "gate_id": g.gate_id, "result": g.result, "reason": g.reason,
             "opened": g.opened, "controller": g.controller, "item_id": g.item_id,
             "checkin_record_id": g.checkin_record_id} for g in rows]
