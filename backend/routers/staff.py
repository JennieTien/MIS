from datetime import date as date_cls, datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import state_machine as sm
from ..auth import has_role, normalize_email, require_role
from ..config import TAIPEI
from ..database import get_db
from ..models import (DropoffAppointment, DropoffSlot, Inspection, Item, ItemStatus as S, Notification,
                      OpenDaySlot, Reservation, ResStatus, StorageSlot, User, utcnow)
from ..serializers import appointment_out, inspection_out, item_out, openday_slot_out, reservation_out, slot_out
from ..services import qr
from ..services import reservations as res_svc

router = APIRouter(prefix="/api/staff", tags=["staff"])
staff_only = require_role("staff")


def _day(d: Optional[str]) -> date_cls:
    return date_cls.fromisoformat(d) if d else datetime.now(TAIPEI).date()


@router.get("/dropoffs")
def dropoffs(date: Optional[str] = None, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    day = _day(date)
    rows = db.scalars(select(DropoffAppointment).join(DropoffSlot)
                      .where(DropoffSlot.date == day, DropoffAppointment.status != "cancelled")
                      .order_by(DropoffSlot.start_time, DropoffAppointment.id)).all()
    return [{**appointment_out(db, a, with_qr=False), "item": item_out(db, a.item, user, detail=True),
             "seller": {"name": a.item.seller.name, "email": a.item.seller.email}} for a in rows]


@router.get("/pickups")
def pickups(date: Optional[str] = None, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    day = _day(date)
    rows = db.scalars(select(Reservation).join(OpenDaySlot).where(OpenDaySlot.date == day)
                      .where(Reservation.status.in_([ResStatus.ACTIVE, ResStatus.HANDED_OVER, ResStatus.COMPLETED]))
                      .order_by(OpenDaySlot.start_time, Reservation.id)).all()
    return [reservation_out(db, r, user) for r in rows]


class ScanBody(BaseModel):
    code: str


@router.post("/scan")
def scan(body: ScanBody, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    """解析 QR Code（不核銷），回傳對應的入庫預約或取貨訂單。"""
    tok = qr.lookup(db, body.code)
    base = {"purpose": tok.purpose, "token_status": tok.status}
    if tok.purpose == "dropoff":
        a = db.get(DropoffAppointment, tok.ref_id)
        return {**base, "appointment": appointment_out(db, a, with_qr=False), "item": item_out(db, a.item, user, detail=True),
                "seller": {"name": a.item.seller.name, "email": a.item.seller.email}}
    r = db.get(Reservation, tok.ref_id)
    others = db.scalars(select(Reservation).where(Reservation.buyer_id == r.buyer_id, Reservation.id != r.id,
                                                  Reservation.status == ResStatus.ACTIVE)).all()
    return {**base, "reservation": reservation_out(db, r, user),
            "other_pending": [reservation_out(db, o, user) for o in others]}


@router.post("/dropoffs/{appt_id}/check-in")
def check_in(appt_id: int, body: ScanBody, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    a = db.get(DropoffAppointment, appt_id)
    if not a:
        raise HTTPException(404, "找不到預約")
    # 先鎖商品、再鎖預約（與賣家撤回／取消相同順序），並讀取最新狀態
    sm.lock_item(db, a.item_id)
    a = db.scalar(select(DropoffAppointment).where(DropoffAppointment.id == appt_id).with_for_update()
                  .execution_options(populate_existing=True))
    if a.status != "booked":
        raise HTTPException(409, "此預約已報到或已取消")
    if a.item.status != S.PENDING:
        raise HTTPException(409, "商品狀態不符，無法入庫")
    qr.consume(db, body.code, "dropoff", a.id, user)
    a.status = "checked_in"
    a.checked_in_at = utcnow()
    a.checked_in_by = user.id
    sm.log(db, user, "dropoff_checked_in", a.item_id)
    db.commit()
    return {"appointment": appointment_out(db, a, with_qr=False), "item": item_out(db, a.item, user, detail=True)}


class InspectionBody(BaseModel):
    length_cm: Optional[float] = Field(default=None, gt=0, le=500)
    width_cm: Optional[float] = Field(default=None, gt=0, le=500)
    height_cm: Optional[float] = Field(default=None, gt=0, le=500)
    photos_match: bool = True
    function_test: Literal["passed", "failed", "not_tested", "not_applicable"]
    test_notes: str = ""
    grade: Optional[Literal["A", "B", "C"]] = None
    result: Literal["pass", "fail"]
    notes: str = Field(default="", max_length=500)
    suggestion: Optional[Literal["donate", "recycle", "return"]] = None
    storage_slot_id: Optional[int] = None


@router.post("/items/{item_id}/inspection")
def inspect(item_id: int, body: InspectionBody, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    item = sm.lock_item(db, item_id)  # 兩位工作人員同時品管同一件商品時，只有一位會成功
    if not item or item.status != S.PENDING:
        raise HTTPException(409, "只有待入庫品管的商品可以進行品管")
    checked = db.scalar(select(DropoffAppointment).where(DropoffAppointment.item_id == item.id,
                                                         DropoffAppointment.status == "checked_in"))
    if not checked:
        raise HTTPException(400, "請先掃描賣家的入庫 QR Code 完成報到")
    if item.is_electric and body.function_test == "not_applicable":
        raise HTTPException(400, "電器商品必須記錄功能測試結果（可標記為 Not Tested）")
    if not item.is_electric:
        body.function_test = "not_applicable"
    if body.result == "fail" and not body.notes.strip():
        raise HTTPException(400, "品管未通過必須填寫原因，賣家會收到通知")
    if body.result == "pass":
        if not body.grade:
            raise HTTPException(400, "通過品管必須給定外觀等級")
        if not body.storage_slot_id:
            raise HTTPException(400, "通過品管必須分配倉庫儲位")
        if not all([body.length_cm, body.width_cm, body.height_cm]):
            raise HTTPException(400, "請確認商品實際尺寸")
        # 鎖定儲位列，避免兩位工作人員同時把商品放進同一個儲位
        slot = db.scalar(select(StorageSlot).where(StorageSlot.id == body.storage_slot_id).with_for_update())
        if not slot or not slot.active:
            raise HTTPException(400, "儲位不存在或已停用")
        occupied = db.scalar(select(Item.id).where(Item.storage_slot_id == slot.id, Item.status.in_(list(S.IN_WAREHOUSE))))
        if occupied:
            raise HTTPException(409, f"儲位 {slot.code} 已有商品")

    ins = Inspection(item_id=item.id, staff_id=user.id, length_cm=body.length_cm, width_cm=body.width_cm,
                     height_cm=body.height_cm, photos_match=body.photos_match, function_test=body.function_test,
                     test_notes=body.test_notes, grade=body.grade, result=body.result, notes=body.notes,
                     suggestion=body.suggestion, storage_slot_id=body.storage_slot_id)
    db.add(ins)
    db.flush()

    if body.result == "pass":
        item.length_cm, item.width_cm, item.height_cm = body.length_cm, body.width_cm, body.height_cm
        item.dims_source = "staff"
        item.grade = body.grade
        item.function_test = body.function_test
        item.storage_slot_id = body.storage_slot_id
        item.planned_slot_id = None
        item.stored_at = utcnow()
        sm.transition(db, item, S.STORED, user, "staff", f"inspection {ins.id} passed")
        sm.transition(db, item, S.AVAILABLE, user, "staff", "listed on marketplace after intake")
        db.add(Notification(user_id=item.seller_id, title="品管通過・已上架",
                            body=f"「{item.title}」已入庫（儲位 {slot.code}），正式在 Marketplace 上架。"))
    else:
        item.function_test = body.function_test
        item.planned_slot_id = None
        sm.transition(db, item, S.REJECTED, user, "staff", f"inspection {ins.id} failed: {body.notes}")
        tip = {"donate": "建議改為捐贈。", "recycle": "建議環保回收。", "return": "請賣家取回。"}.get(body.suggestion or "", "")
        db.add(Notification(user_id=item.seller_id, title="品管未通過",
                            body=f"「{item.title}」未通過品管。原因：{body.notes.strip()}。{tip}"
                                 "請到「我的上架」選擇改為捐贈／回收，或取消刊登後取回。".strip()))
    try:
        db.commit()
    except IntegrityError:  # 資料庫唯一索引：儲位剛被其他商品使用
        db.rollback()
        raise HTTPException(409, "此儲位剛被其他商品使用，請重新選擇")
    return {"inspection": inspection_out(ins), "item": item_out(db, item, user, detail=True)}


@router.post("/items/{item_id}/donation")
def to_donation(item_id: int, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    item = sm.lock_item(db, item_id)
    if not item:
        raise HTTPException(404, "找不到商品")
    sm.transition(db, item, S.DONATION, user, "staff", "moved to donation/recycling")
    db.commit()
    return item_out(db, item, user, detail=True)


@router.get("/storage-slots")
def storage_slots(zone: Optional[str] = None, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    stmt = select(StorageSlot).where(StorageSlot.active == True)  # noqa: E712
    if zone:
        stmt = stmt.where(StorageSlot.zone == zone)
    slots = db.scalars(stmt.order_by(StorageSlot.code)).all()
    occ = dict(db.execute(select(Item.storage_slot_id, Item.id).where(Item.storage_slot_id.is_not(None),
                                                                      Item.status.in_(list(S.IN_WAREHOUSE)))).all())
    planned = dict(db.execute(select(Item.planned_slot_id, Item.id).where(Item.planned_slot_id.is_not(None),
                                                                          Item.status == S.PENDING)).all())
    return [{**slot_out(s), "item_id": occ.get(s.id), "planned_item_id": planned.get(s.id)} for s in slots]


# ---------- 倉儲庫存 ----------
@router.get("/inventory")
def inventory(zone: Optional[str] = None, status: Optional[str] = None, q: Optional[str] = None,
              user: User = Depends(staff_only), db: Session = Depends(get_db)):
    """倉庫中的商品（已入庫、可預訂、已預訂）：儲位、入庫時間、狀態與預訂／取貨資訊。"""
    statuses = [x for x in (status or "").split(",") if x in S.IN_WAREHOUSE] or list(S.IN_WAREHOUSE)
    stmt = select(Item).join(StorageSlot, Item.storage_slot_id == StorageSlot.id).where(Item.status.in_(statuses))
    if zone:
        stmt = stmt.where(StorageSlot.zone == zone)
    if q:
        stmt = stmt.where(Item.title.like(f"%{q.strip()}%"))
    out = []
    for it in db.scalars(stmt.order_by(StorageSlot.code)):
        d = item_out(db, it, user)
        r = db.scalar(select(Reservation).where(Reservation.item_id == it.id, Reservation.status.in_(ResStatus.OPEN)))
        d["reservation"] = None if not r else {
            "id": r.id, "status": r.status, "buyer": r.buyer.name, "buyer_email": r.buyer.email,
            "pickup_slot": openday_slot_out(r.pickup_slot), "channel": r.channel}
        d["seller_email"] = it.seller.email
        out.append(d)
    return out


class RelocateBody(BaseModel):
    storage_slot_id: int
    reason: str = Field(default="", max_length=200)


@router.post("/items/{item_id}/relocate")
def relocate(item_id: int, body: RelocateBody, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    """移動倉庫中商品的儲位；目標儲位必須啟用且空著。"""
    item = db.scalar(select(Item).where(Item.id == item_id).with_for_update())
    if not item or item.status not in S.IN_WAREHOUSE or not item.storage_slot_id:
        raise HTTPException(409, "只有倉庫中的商品可以移動儲位")
    slot = db.scalar(select(StorageSlot).where(StorageSlot.id == body.storage_slot_id).with_for_update())
    if not slot or not slot.active:
        raise HTTPException(400, "儲位不存在或已停用")
    if slot.id == item.storage_slot_id:
        raise HTTPException(400, "商品已在此儲位")
    if db.scalar(select(Item.id).where(Item.storage_slot_id == slot.id, Item.status.in_(list(S.IN_WAREHOUSE)))):
        raise HTTPException(409, f"儲位 {slot.code} 已有商品")
    old = item.storage_slot.code if item.storage_slot else "—"
    item.storage_slot_id = slot.id
    sm.log(db, user, "relocate", item.id, detail=f"{old} → {slot.code} {body.reason}".strip())
    r = db.scalar(select(Reservation).where(Reservation.item_id == item.id, Reservation.status.in_(ResStatus.OPEN)))
    if r:
        db.add(Notification(user_id=r.buyer_id, title="商品儲位已更新",
                            body=f"您預訂的「{item.title}」已移至儲位 {slot.code}（{slot.area}），取貨時請以新儲位為準。"))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "此儲位剛被其他商品使用，請重新選擇")
    db.refresh(item)
    return item_out(db, item, user, detail=True)


class HandoverBody(BaseModel):
    code: str
    collect_onsite: bool = False  # 出售商品尚未付款時，由工作人員登記「現場收款（模擬）」


@router.post("/pickups/{rid}/handover")
def handover(rid: int, body: HandoverBody, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    r = res_svc.lock(db, rid)
    if not r:
        raise HTTPException(404, "找不到訂單")
    res_svc.hand_over(db, r, body.code, user, collect_onsite=body.collect_onsite)
    return reservation_out(db, r, user)


class WalkInBody(BaseModel):
    item_id: int
    buyer_email: str


@router.post("/walkin")
def walkin(body: WalkInBody, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    """Open Day 現場現貨：由工作人員以同一套原子性預訂流程登記，避免與線上預訂重複。"""
    buyer = db.scalar(select(User).where(User.email == normalize_email(body.buyer_email)))
    if not buyer or not buyer.is_active:
        raise HTTPException(404, "請先請同學以政大信箱登入一次平台")
    if not has_role(buyer, "buyer"):
        raise HTTPException(403, "此帳號沒有買家權限")
    r = res_svc.reserve(db, body.item_id, buyer, user, "staff", channel="walkin")
    return reservation_out(db, r, user, with_qr=True)
