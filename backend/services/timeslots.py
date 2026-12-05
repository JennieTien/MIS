"""時段共用規則（Open Day 取貨時段）。"""
from datetime import datetime

from ..config import TAIPEI


def slot_ended(slot, now: datetime | None = None) -> bool:
    """時段結束後就不能再預約（以台灣時間判斷，同一天已過結束時間也算）。"""
    now = (now or datetime.now(TAIPEI)).astimezone(TAIPEI)
    end = datetime.fromisoformat(f"{slot.date.isoformat()}T{slot.end_time}").replace(tzinfo=TAIPEI)
    return now >= end
