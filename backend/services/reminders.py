"""自動提醒（站內通知）。

依 Admin 設定的重要日期，在「日期前 N 天」（reminder_days_before，預設 7）內發送：

1. listing        上架截止前：全體廣播，提醒退宿前刊登商品
2. dropoff_missing 退宿前：已送出刊登、但尚未預約入庫時段的賣家（每件商品一次）
3. dropoff_day    入庫前一天：提醒已預約的賣家明天攜帶商品與 QR Code（每筆預約一次）
4. pickup         開學入宿前：有有效預訂的買家，提醒確認預訂與選擇 Open Day 取貨時段（每筆預訂一次）

每則提醒都寫入 reminder_logs（kind + ref_key 唯一），排程重複執行也不會重複通知。
日期改變時 ref_key 也會改變，因此改期後會再提醒一次。
"""
import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import TAIPEI
from ..models import (DropoffAppointment, DropoffSlot, Item, ItemStatus as S, Notification, ReminderLog, Reservation,
                      ResStatus)
from ..settings_store import get_setting

log = logging.getLogger("nccu_dorm_market.reminders")


def _parse(value) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=TAIPEI)


def _days_left(target: datetime, now: datetime) -> int:
    return (target.astimezone(TAIPEI).date() - now.astimezone(TAIPEI).date()).days


def _send(db: Session, kind: str, ref_key: str, user_id: int | None, title: str, body: str) -> bool:
    if db.scalar(select(ReminderLog.id).where(ReminderLog.kind == kind, ReminderLog.ref_key == ref_key)):
        return False
    db.add(ReminderLog(kind=kind, ref_key=ref_key, user_id=user_id))
    db.add(Notification(user_id=user_id, title=title, body=body))
    return True


def run_reminders(db: Session, now: datetime | None = None) -> dict:
    """檢查所有提醒條件並發送尚未發過的提醒，回傳各類發送數量。"""
    now = (now or datetime.now(TAIPEI)).astimezone(TAIPEI)
    sent = {"listing": 0, "dropoff_missing": 0, "dropoff_day": 0, "pickup": 0}
    if not get_setting(db, "reminders_enabled", True):
        return {**sent, "enabled": False}
    window = timedelta(days=max(1, get_setting(db, "reminder_days_before", 7) or 7))

    deadline = _parse(get_setting(db, "listing_deadline"))
    move_out = _parse(get_setting(db, "move_out_date"))
    move_in = _parse(get_setting(db, "semester_start_date"))

    # 1. 上架截止前：全體廣播
    if deadline and now < deadline <= now + window:
        d = _days_left(deadline, now)
        if _send(db, "listing", deadline.isoformat(), None, "上架截止提醒",
                 f"距離上架截止還有 {d} 天（{deadline:%m/%d %H:%M}）。即將退宿的同學，請盡快刊登要出售或捐贈的物品。"):
            sent["listing"] += 1

    # 2. 退宿前：已送出刊登但尚未預約入庫的商品
    if move_out and now < move_out <= now + window:
        d = _days_left(move_out, now)
        booked = select(DropoffAppointment.item_id).where(DropoffAppointment.status.in_(["booked", "checked_in"]))
        for item in db.scalars(select(Item).where(Item.status == S.PENDING, Item.id.not_in(booked))):
            if _send(db, "dropoff_missing", f"{item.id}:{move_out.isoformat()}", item.seller_id, "尚未預約入庫",
                     f"距離退宿還有 {d} 天，「{item.title}」尚未預約地下室入庫時段，請到「我的上架」選擇時段。"):
                sent["dropoff_missing"] += 1

    # 3. 入庫前一天：提醒已預約的賣家
    tomorrow = (now + timedelta(days=1)).date()
    rows = db.scalars(select(DropoffAppointment).join(DropoffSlot).where(
        DropoffAppointment.status == "booked", DropoffSlot.date == tomorrow))
    for a in rows:
        s = a.slot
        if _send(db, "dropoff_day", f"{a.id}:{s.date.isoformat()}", a.seller_id, "明天入庫提醒",
                 f"明天 {s.start_time}–{s.end_time} 請攜帶「{a.item.title}」與入庫 QR Code 到{s.location or s.dorm_area + '地下室'}。"):
            sent["dropoff_day"] += 1

    # 4. 開學入宿前：提醒買家確認預訂、選擇取貨時段
    if move_in and now < move_in <= now + window:
        d = _days_left(move_in, now)
        for r in db.scalars(select(Reservation).where(Reservation.status == ResStatus.ACTIVE)):
            tip = "請到「我的預訂」選擇 Open Day 取貨時段。" if r.pickup_slot_id is None else \
                f"取貨時段：{r.pickup_slot.date:%m/%d} {r.pickup_slot.start_time}–{r.pickup_slot.end_time}，請攜帶取貨 QR Code。"
            if _send(db, "pickup", f"{r.id}:{move_in.isoformat()}", r.buyer_id, "開學前請確認預訂",
                     f"距離開學入宿還有 {d} 天，您預訂了「{r.item.title}」。{tip}"):
                sent["pickup"] += 1

    try:
        db.commit()
    except IntegrityError:  # 另一個程序同時發送了同一則提醒；放棄這一輪，下次再補
        db.rollback()
        log.info("reminder run skipped: concurrent run")
        return {k: 0 for k in sent} | {"enabled": True}
    return {**sent, "enabled": True}
