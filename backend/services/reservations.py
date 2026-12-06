"""預訂與取貨流程。所有規則都在後端驗證，前端按鈕只是介面。

- 每人同時有效預訂（active / handed_over）上限由 SystemSetting.reservation_limit 控制（預設 3）。
- 審核通過（Listed）、已入庫待品管（Stored）、可預訂（Available）的商品都可以線上預訂；
  Pending Review／Revision Requested／Review Rejected 等未公開商品一律不能預訂。
  現場現貨（walk-in）只限已入庫且通過品管的 Available 商品。
- 取消預訂時依實際庫存決定商品回到 Listed／Stored／Available；交付前必須已入庫且通過品管。
- 鎖定商品使用條件式 UPDATE（WHERE status=讀到的可預訂狀態），並搭配資料庫部分唯一索引，
  確保同一件商品只會有一筆有效預訂。SQLite 以 BEGIN IMMEDIATE 序列化整個交易；
  PostgreSQL 以 SELECT ... FOR UPDATE 鎖定買家列。
"""
from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import state_machine as sm
from ..models import Item, ItemStatus as S, Notification, OpenDaySlot, Reservation, ResStatus, User, utcnow
from ..settings_store import reservation_limit
from . import payments, qr, timeslots


def lock(db: Session, rid: int) -> Reservation | None:
    """鎖定訂單列並重新讀取最新狀態（PostgreSQL：SELECT ... FOR UPDATE；SQLite 已由 BEGIN IMMEDIATE 序列化）。

    所有會改變訂單的動作（取消、未取貨、付款、交付、確認收貨、選時段）都先呼叫這裡，
    同一筆訂單的操作因此依序執行、取鎖順序一致：不會同時成功兩次，也不會互相死結。
    populate_existing 確保等到鎖之後，讀到的是對方提交後的狀態，而不是快取中的舊值。"""
    return db.scalar(select(Reservation).where(Reservation.id == rid).with_for_update()
                     .execution_options(populate_existing=True))


def open_count(db: Session, buyer_id: int) -> int:
    return db.scalar(select(func.count()).select_from(Reservation)
                     .where(Reservation.buyer_id == buyer_id, Reservation.status.in_(ResStatus.OPEN))) or 0


def assign_slot(db: Session, r: Reservation, slot_id: int) -> None:
    """設定取貨時段（不 commit）。鎖定時段列（PostgreSQL：FOR UPDATE；SQLite 已由 BEGIN IMMEDIATE 序列化），避免超額。"""
    slot = db.scalar(select(OpenDaySlot).where(OpenDaySlot.id == slot_id).with_for_update())
    if not slot:
        raise HTTPException(404, "時段不存在")
    if timeslots.slot_ended(slot):
        raise HTTPException(400, "此時段已結束，請選擇其他時段")
    if r.pickup_slot_id != slot.id:
        booked = db.scalar(select(func.count()).select_from(Reservation).where(
            Reservation.pickup_slot_id == slot.id, Reservation.status.in_(ResStatus.OPEN))) or 0
        if booked >= slot.capacity:
            raise HTTPException(409, "此時段已額滿")
    r.pickup_slot_id = slot.id


def reserve(db: Session, item_id: int, buyer: User, actor: User, actor_role: str = "buyer", channel: str = "online",
            slot_id: int | None = None, pay: bool = False) -> Reservation:
    """建立預訂。線上預訂可一併指定取貨時段（slot_id）與模擬付款（pay），三者在同一個交易內完成：
    任一步失敗就整筆回滾，不會留下「已保留商品但沒時段／沒付款」的半成品訂單。"""
    item = db.get(Item, item_id)
    if not item or item.status not in S.PUBLIC:
        raise HTTPException(404, "找不到商品")
    if item.seller_id == buyer.id:
        raise HTTPException(400, "不能預訂自己上架的商品")
    frm = item.status
    if frm not in S.RESERVABLE:
        raise HTTPException(409, "此商品已被預訂或目前無法預訂")
    if actor_role not in sm.TRANSITIONS[(frm, S.RESERVED)]:
        raise HTTPException(409 if actor_role == "staff" else 403,
                            "現場登記只限已入庫且通過品管的商品" if actor_role == "staff" else "沒有權限預訂")

    # 鎖定買家列：同一買家的預訂依序處理，「每人上限」檢查才不會被同時送出的請求繞過
    db.execute(select(User.id).where(User.id == buyer.id).with_for_update())
    limit = reservation_limit(db)
    if open_count(db, buyer.id) >= limit:
        raise HTTPException(409, f"每人同時最多預訂 {limit} 件商品，請先完成取貨或取消其他預訂")

    # 原子性鎖定：只有狀態仍是剛才讀到的可預訂狀態，商品才會被更新
    res = db.execute(update(Item).where(Item.id == item_id, Item.status == frm)
                     .values(status=S.RESERVED, updated_at=utcnow()).execution_options(synchronize_session=False))
    if res.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "此商品已被預訂或目前無法預訂")
    sm.log(db, actor, "status_change", item.id, frm, S.RESERVED, f"reserved by user {buyer.id} ({channel})")

    r = Reservation(item_id=item.id, buyer_id=buyer.id, channel=channel)
    db.add(r)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "此商品已被預訂")
    try:
        if slot_id is not None:
            assign_slot(db, r, slot_id)
        if pay and payments.requires_payment(r):
            payments.create(db, r, buyer, "online_mock")
    except HTTPException:
        db.rollback()
        raise
    qr.issue(db, "pickup", r.id, buyer.id)
    note = "" if frm == S.AVAILABLE else "此商品尚未完成入庫與品管，完成後才能取貨，若品管未通過預訂會自動取消並退款。"
    nxt = "請於選定的 Open Day 時段出示取貨 QR Code。" if r.pickup_slot_id else "請選擇 Open Day 取貨時段。"
    db.add(Notification(user_id=buyer.id, title="預訂成功",
                        body=f"已為您保留「{item.title}」，{nxt}{note}"))
    db.add(Notification(user_id=item.seller_id, title="您的商品已被預訂", body=f"「{item.title}」已被同學預訂。"))
    db.commit()
    db.refresh(r)
    db.refresh(item)
    return r


def release(db: Session, r: Reservation, actor: User, actor_role: str, reason: str = "",
            status: str = ResStatus.CANCELLED, restore_item: bool = True) -> None:
    """取消預訂（不 commit）：撤銷取貨 QR、模擬退款、通知買家；商品依實際庫存回到 Listed／Stored／Available。
    restore_item=False：呼叫端會自行處理商品狀態（例如品管未通過直接移出可售庫存）。"""
    if r.status != ResStatus.ACTIVE:
        raise HTTPException(409, "此預訂目前無法取消")
    r.status = status
    r.cancelled_at = utcnow()
    r.cancel_reason = reason
    item = r.item
    if restore_item and item.status == S.RESERVED:
        sm.transition(db, item, sm.unreserved_status(db, item), actor, actor_role, f"reservation {r.id} {status}: {reason}")
    qr.revoke_for(db, "pickup", r.id)
    payments.refund_if_paid(db, r, "取消" if status == ResStatus.CANCELLED else "因未取貨釋出")
    db.add(Notification(user_id=r.buyer_id, title="預訂已取消" if status == ResStatus.CANCELLED else "預訂因未取貨已釋出",
                        body=f"「{item.title}」的預訂已{'取消' if status == ResStatus.CANCELLED else '依規則釋出'}。{reason}"))


def cancel(db: Session, r: Reservation, actor: User, actor_role: str, reason: str = "", status: str = ResStatus.CANCELLED) -> None:
    release(db, r, actor, actor_role, reason, status)
    db.commit()


def hand_over(db: Session, r: Reservation, code: str, staff: User, collect_onsite: bool = False) -> None:
    """工作人員交付商品：QR 必須由後端核銷成功（只能一次）；出售商品必須已付款或在現場登記收款（皆為模擬）。
    交付後訂單為 handed_over，商品仍是 reserved；買家確認收貨後才會 completed／sold。"""
    if r.status != ResStatus.ACTIVE:
        raise HTTPException(409, "此預訂不在待取貨狀態")
    if r.item.status != S.RESERVED:
        raise HTTPException(409, "商品目前不是已預訂狀態，無法交付")
    if not r.item.storage_slot_id or not sm.qc_passed(db, r.item):
        # 審核通過即可預訂，但交付前商品必須已實際入庫且通過人工品管
        raise HTTPException(409, "此商品尚未入庫或尚未通過品管，暫時無法交付")
    qr.verify_for(db, code, "pickup", r.id)  # 先確認 QR 屬於這筆訂單，錯誤訊息才不會誤導成「未付款」
    need_pay = payments.requires_payment(r) and not payments.active_payment(db, r)
    if need_pay and not collect_onsite:
        raise HTTPException(409, "此訂單尚未付款：請買家先完成模擬付款，或由工作人員登記現場收款（模擬）")
    qr.consume(db, code, "pickup", r.id, staff)  # 條件式 UPDATE：同一張 QR 只會成功一次
    if need_pay:
        payments.create(db, r, r.buyer, "onsite_mock")
    r.status = ResStatus.HANDED_OVER
    r.handed_over_at = utcnow()
    r.handed_over_by = staff.id
    sm.log(db, staff, "handover", r.item_id, detail=f"reservation {r.id}")
    db.add(Notification(user_id=r.buyer_id, title="商品已交付", body=f"請現場驗收「{r.item.title}」後點擊「確認收貨」。"))
    db.commit()


def confirm_receipt(db: Session, r: Reservation, buyer: User) -> None:
    if r.buyer_id != buyer.id:
        raise HTTPException(403, "只能確認自己的訂單")
    if r.status != ResStatus.HANDED_OVER:
        raise HTTPException(409, "工作人員交付商品後才能確認收貨")
    if payments.requires_payment(r) and not payments.active_payment(db, r):
        raise HTTPException(409, "此訂單尚未付款，無法完成")
    item = r.item
    target = S.SOLD if item.listing_type == "sell" else S.PICKED_UP
    sm.transition(db, item, target, buyer, "buyer", f"reservation {r.id} completed")
    r.status = ResStatus.COMPLETED
    r.completed_at = utcnow()
    item.storage_slot_id = None  # 釋出儲位
    db.add(Notification(user_id=item.seller_id, title="商品已完成交付",
                        body=f"「{item.title}」已由買家取貨。" + ("款項為模擬交易紀錄，尚未串接真實金流，平台不會實際撥款。"
                                                              if payments.requires_payment(r) else "感謝您的捐贈！")))
    db.commit()
