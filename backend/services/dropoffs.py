"""入庫預約的共用規則：取消時同步作廢 QR Code、釋放預計儲位與時段名額。"""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import TAIPEI
from ..models import DropoffAppointment, DropoffSlot, Item
from . import qr

OPEN = ("booked", "checked_in")  # 佔用時段名額的狀態


def slot_ended(slot: DropoffSlot, now: datetime | None = None) -> bool:
    """時段結束後就不能再預約（以台灣時間判斷，同一天已過結束時間也算）。"""
    now = (now or datetime.now(TAIPEI)).astimezone(TAIPEI)
    end = datetime.fromisoformat(f"{slot.date.isoformat()}T{slot.end_time}").replace(tzinfo=TAIPEI)
    return now >= end


def cancel_open_appointment(db: Session, item: Item) -> DropoffAppointment | None:
    """取消商品尚未報到的入庫預約；已報到的預約保留（代表商品已交到倉庫）。"""
    a = db.scalar(select(DropoffAppointment).where(DropoffAppointment.item_id == item.id,
                                                   DropoffAppointment.status == "booked"))
    if a:
        a.status = "cancelled"
        qr.revoke_for(db, "dropoff", a.id)
    item.planned_slot_id = None
    return a
