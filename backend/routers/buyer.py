from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth import require_role
from ..database import get_db
from ..models import OpenDaySlot, Reservation, ResStatus, User
from ..serializers import reservation_out
from ..services import dropoffs as dropoff_svc, payments, reservations as svc
from ..settings_store import reservation_limit

router = APIRouter(prefix="/api/buyer", tags=["buyer"])
buyer_only = require_role("buyer")


class ReserveBody(BaseModel):
    item_id: int


class SlotBody(BaseModel):
    slot_id: int


def own_res(db: Session, rid: int, user: User, for_update: bool = False) -> Reservation:
    """for_update=True：會改變訂單的動作先鎖定訂單列（見 services/reservations.lock）。"""
    r = svc.lock(db, rid) if for_update else db.get(Reservation, rid)
    if not r or r.buyer_id != user.id:
        raise HTTPException(404, "找不到預訂")
    return r


@router.post("/reservations")
def reserve(body: ReserveBody, user: User = Depends(buyer_only), db: Session = Depends(get_db)):
    r = svc.reserve(db, body.item_id, user, user, "buyer")
    return reservation_out(db, r, user, with_qr=True)


@router.get("/reservations")
def my_reservations(user: User = Depends(buyer_only), db: Session = Depends(get_db)):
    rows = db.scalars(select(Reservation).where(Reservation.buyer_id == user.id).order_by(Reservation.id.desc())).all()
    return {"limit": reservation_limit(db), "open_count": svc.open_count(db, user.id),
            "reservations": [reservation_out(db, r, user, with_qr=r.status == ResStatus.ACTIVE) for r in rows]}


@router.get("/reservations/{rid}")
def get_reservation(rid: int, user: User = Depends(buyer_only), db: Session = Depends(get_db)):
    r = own_res(db, rid, user)
    return reservation_out(db, r, user, with_qr=r.status == ResStatus.ACTIVE)


@router.post("/reservations/{rid}/cancel")
def cancel(rid: int, user: User = Depends(buyer_only), db: Session = Depends(get_db)):
    r = own_res(db, rid, user, for_update=True)
    svc.cancel(db, r, user, "buyer", "買家取消")
    return reservation_out(db, r, user)


@router.post("/reservations/{rid}/pickup-slot")
def choose_slot(rid: int, body: SlotBody, user: User = Depends(buyer_only), db: Session = Depends(get_db)):
    r = own_res(db, rid, user, for_update=True)
    if r.status != ResStatus.ACTIVE:
        raise HTTPException(409, "此預訂無法變更取貨時段")
    # 鎖定時段列（PostgreSQL：FOR UPDATE；SQLite 已由 BEGIN IMMEDIATE 序列化），避免超額
    slot = db.scalar(select(OpenDaySlot).where(OpenDaySlot.id == body.slot_id).with_for_update())
    if not slot:
        raise HTTPException(404, "時段不存在")
    if dropoff_svc.slot_ended(slot):
        raise HTTPException(400, "此時段已結束，請選擇其他時段")
    if r.pickup_slot_id != slot.id:
        booked = db.scalar(select(func.count()).select_from(Reservation).where(
            Reservation.pickup_slot_id == slot.id, Reservation.status.in_(ResStatus.OPEN))) or 0
        if booked >= slot.capacity:
            raise HTTPException(409, "此時段已額滿")
    r.pickup_slot_id = slot.id
    db.commit()
    return reservation_out(db, r, user, with_qr=True)


@router.post("/reservations/{rid}/mock-pay")
def mock_pay(rid: int, user: User = Depends(buyer_only), db: Session = Depends(get_db)):
    """模擬付款：只建立模擬紀錄，不會實際扣款，也不會改變訂單或商品狀態。"""
    r = own_res(db, rid, user, for_update=True)
    if r.status != ResStatus.ACTIVE:
        raise HTTPException(409, "只有待取貨的訂單可以付款")
    payments.create(db, r, user, "online_mock")
    db.commit()
    return reservation_out(db, r, user, with_qr=True)


@router.post("/reservations/{rid}/confirm-receipt")
def confirm(rid: int, user: User = Depends(buyer_only), db: Session = Depends(get_db)):
    r = own_res(db, rid, user, for_update=True)
    svc.confirm_receipt(db, r, user)
    return reservation_out(db, r, user)
