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
from ..models import (Inspection, Item, ItemStatus as S, Notification, OpenDaySlot, Reservation, ResStatus, StorageSlot,
                      User)
from ..serializers import inspection_out, item_out, openday_slot_out, reservation_out, slot_out
from ..services import checkin, qr
from ..services import reservations as res_svc

router = APIRouter(prefix="/api/staff", tags=["staff"])
staff_only = require_role("staff")


def _day(d: Optional[str]) -> date_cls:
    return date_cls.fromisoformat(d) if d else datetime.now(TAIPEI).date()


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
    """解析取貨 QR Code（不核銷），回傳對應的訂單。入庫 QR Code 請改用 /api/warehouse/scan（報到＋閘門）。"""
    if body.code.strip().startswith(checkin.PREFIX):
        raise HTTPException(400, "這是入庫 QR Code，請使用「入庫報到」掃描")
    tok = qr.lookup(db, body.code)
    if tok.purpose != "pickup":
        raise HTTPException(410, "舊版入庫預約 QR Code 已停用，請賣家使用「我的刊登」中的入庫 QR Code")
    r = db.get(Reservation, tok.ref_id)
    others = db.scalars(select(Reservation).where(Reservation.buyer_id == r.buyer_id, Reservation.id != r.id,
                                                  Reservation.status == ResStatus.ACTIVE)).all()
    return {"purpose": tok.purpose, "token_status": tok.status, "reservation": reservation_out(db, r, user),
            "other_pending": [reservation_out(db, o, user) for o in others]}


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


def _needs_inspection(db: Session, item: Item) -> bool:
    """已實際入庫、尚未通過品管：Stored，或審核通過後先被預訂、之後才入庫的 Reserved。"""
    return item.status in (S.STORED, S.RESERVED) and sm.in_stock(db, item) and not sm.qc_passed(db, item)


@router.get("/inspections/queue")
def inspection_queue(user: User = Depends(staff_only), db: Session = Depends(get_db)):
    """已確認放入儲位、尚未通過人工品管的商品。"""
    items = db.scalars(select(Item).where(Item.status.in_([S.STORED, S.RESERVED]), Item.storage_slot_id.is_not(None))
                       .order_by(Item.stored_at, Item.id)).all()
    return [{**item_out(db, it, user, detail=True),
             "seller": {"name": it.seller.name, "email": it.seller.email}}
            for it in items if _needs_inspection(db, it)]


@router.post("/items/{item_id}/inspection")
def inspect(item_id: int, body: InspectionBody, user: User = Depends(staff_only), db: Session = Depends(get_db)):
    item = sm.lock_item(db, item_id)  # 兩位工作人員同時品管同一件商品時，只有一位會成功
    if not item or not _needs_inspection(db, item):
        raise HTTPException(409, "只有已入庫、等待品管的商品可以進行品管")
    if item.is_electric and body.function_test == "not_applicable":
        raise HTTPException(400, "電器商品必須記錄功能測試結果（可標記為 Not Tested）")
    if not item.is_electric:
        body.function_test = "not_applicable"
    if body.result == "fail" and not body.notes.strip():
        raise HTTPException(400, "品管未通過必須填寫原因，賣家會收到通知")
    if body.result == "pass":
        if not body.grade:
            raise HTTPException(400, "通過品管必須給定外觀等級")
        if not all([body.length_cm, body.width_cm, body.height_cm]):
            raise HTTPException(400, "請確認商品實際尺寸")
    slot = item.storage_slot
    open_res = db.scalar(select(Reservation).where(Reservation.item_id == item.id, Reservation.status.in_(ResStatus.OPEN))
                         .with_for_update()) if item.status == S.RESERVED else None

    ins = Inspection(item_id=item.id, staff_id=user.id, length_cm=body.length_cm, width_cm=body.width_cm,
                     height_cm=body.height_cm, photos_match=body.photos_match, function_test=body.function_test,
                     test_notes=body.test_notes, grade=body.grade, result=body.result, notes=body.notes,
                     suggestion=body.suggestion, storage_slot_id=item.storage_slot_id)
    db.add(ins)
    db.flush()

    if body.result == "pass":
        item.length_cm, item.width_cm, item.height_cm = body.length_cm, body.width_cm, body.height_cm
        item.dims_source = "staff"
        item.measurement_status = "completed"  # 工作人員實測的三邊一定齊全；賣家原本選的方式保留
        item.grade = body.grade
        item.function_test = body.function_test
        if item.status == S.RESERVED:  # 已被預訂：維持 Reserved，庫存狀態變成「已入庫・品管通過」，可以交付
            sm.log(db, user, "inspection_passed", item.id, detail=f"inspection {ins.id} passed (reserved)")
            if open_res:
                db.add(Notification(user_id=open_res.buyer_id, title="預訂的商品已通過品管",
                                    body=f"「{item.title}」已入庫並通過品管，請在選定的 Open Day 時段攜帶取貨 QR Code 取貨。"))
        else:
            sm.transition(db, item, S.AVAILABLE, user, "staff", f"inspection {ins.id} passed")
        db.add(Notification(user_id=item.seller_id, title="品管通過",
                            body=f"「{item.title}」已通過品管（儲位 {slot.code if slot else '—'}）。"))
    else:
        item.function_test = body.function_test
        if open_res:  # 已預訂的商品品管未通過：先取消預訂並模擬退款，同一個交易內完成
            res_svc.release(db, open_res, user, "staff", f"商品品管未通過：{body.notes.strip()}", restore_item=False)
        # 品管未通過：離開可售庫存，儲位釋出（庫存紀錄標記 released），商品移到待處理區
        sm.transition(db, item, S.REJECTED, user, "staff", f"inspection {ins.id} failed: {body.notes}")
        tip = {"donate": "建議改為捐贈。", "recycle": "建議環保回收。", "return": "請賣家取回。"}.get(body.suggestion or "", "")
        db.add(Notification(user_id=item.seller_id, title="品管未通過",
                            body=f"「{item.title}」未通過品管。原因：{body.notes.strip()}。{tip}"
                                 "請到「我的上架」選擇改為捐贈／回收，或取消刊登後取回。".strip()))
    db.commit()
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
    return [{**slot_out(s), "item_id": occ.get(s.id)} for s in slots]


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
    item = sm.lock_item(db, item_id)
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
    checkin.move_inventory(db, item, slot.id)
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
