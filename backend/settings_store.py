"""系統設定（退宿日、開學日、預訂上限…）一律存放在資料庫，由 Admin Dashboard 修改。"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import SystemSetting

# key -> (型別, 說明)。預設值只在資料庫沒有該筆設定時於 seed 階段寫入。
SETTING_SPECS = {
    "move_out_date": ("datetime", "退宿日期時間"),
    "semester_start_date": ("datetime", "開學入宿日期時間"),
    "listing_deadline": ("datetime", "上架截止時間（退宿週前）"),
    "reservation_limit": ("int", "每人同時有效預訂上限"),
    "show_full_location": ("bool", "是否對尚未預訂的買家公開完整儲位編號"),
    "open_day_name": ("str", "Open Day 活動名稱"),
    "open_day_location": ("str", "Open Day 活動地點"),
    "open_day_intro": ("str", "Open Day 活動介紹"),
    "no_show_rule": ("str", "未取貨處理規則說明"),
    "reminders_enabled": ("bool", "是否自動發送提醒通知"),
    "reminder_days_before": ("int", "重要日期前幾天開始提醒"),
}


def get_setting(db: Session, key: str, default=None):
    row = db.get(SystemSetting, key)
    return default if row is None else _parse(key, row.value, default)


def _parse(key: str, value: str, default=None):
    kind = SETTING_SPECS.get(key, ("str",))[0]
    if kind == "int":
        try:
            return int(value)
        except ValueError:
            return default
    if kind == "bool":
        return value.lower() in ("1", "true", "yes")
    return value


def set_setting(db: Session, key: str, value) -> None:
    kind = SETTING_SPECS[key][0]
    if kind == "bool":
        value = "true" if value in (True, "true", "1", 1) else "false"
    elif kind == "int":
        value = str(int(value))
    else:
        value = str(value)
    row = db.get(SystemSetting, key)
    if row:
        row.value = value
    else:
        db.add(SystemSetting(key=key, value=value))


def all_settings(db: Session) -> dict:
    # 一次查出全部設定：在 Vercel 上每次查詢都要等一趟資料庫來回，逐筆查會明顯變慢
    rows = {r.key: r.value for r in db.scalars(select(SystemSetting).where(SystemSetting.key.in_(list(SETTING_SPECS))))}
    return {k: _parse(k, rows[k]) if k in rows else None for k in SETTING_SPECS}


def reservation_limit(db: Session) -> int:
    return get_setting(db, "reservation_limit", 3) or 3
