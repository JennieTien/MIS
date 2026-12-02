"""初始化資料庫：建立資料表、預設設定、類別、儲位與時段。

所有日期都只是「初始值」，之後一律由 Admin Dashboard 修改（存在資料庫）。
DX_SEED_DEMO=1（預設）時另外建立四種角色的示範帳號與幾件已完成品管的示範商品（沒有照片）。
"""
import os
from datetime import date, timedelta

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from .database import Base, engine, SessionLocal
from .models import (Category, DropoffSlot, Inspection, Item, ItemStatus as S, OpenDaySlot, StorageSlot, User, utcnow)
from .settings_store import get_setting, set_setting

DEFAULT_SETTINGS = {
    "move_out_date": "2027-06-21T12:00:00+08:00",
    "semester_start_date": "2027-09-06T08:00:00+08:00",
    "listing_deadline": "2027-06-18T23:59:00+08:00",
    "reservation_limit": 3,
    "show_full_location": False,
    "open_day_name": "NCCU NCCU Dorm Market Open Day",
    "open_day_location": "自強十舍地下室交誼廳",
    "no_show_rule": "Open Day 結束後仍未取貨的預訂，由管理員取消並重新釋出商品。",
}

CATEGORIES = [
    ("小冰箱", "mini_fridge", True, 1500),
    ("除濕機", "dehumidifier", True, 1200),
    ("電風扇", "fan", True, 300),
    ("整理櫃", "storage", False, 200),
    ("其他", "other", False, None),
]

DEMO_USERS = [
    ("admin@g.nccu.edu.tw", "系統管理員", "admin"),
    ("staff@g.nccu.edu.tw", "NCCU Dorm Market工作人員", "staff"),
    ("seller.demo@g.nccu.edu.tw", "示範賣家", "buyer,seller"),
    ("buyer.demo@g.nccu.edu.tw", "示範買家", "buyer,seller"),
]


def init_db(seed_demo: bool | None = None) -> None:
    Base.metadata.create_all(engine)
    if "users" in inspect(engine).get_table_names():
        columns = {column["name"] for column in inspect(engine).get_columns("users")}
        if "password_hash" not in columns:
            with engine.begin() as conn:
                conn.exec_driver_sql("ALTER TABLE users ADD COLUMN password_hash VARCHAR(256)")
    if seed_demo is None:
        seed_demo = os.environ.get("DX_SEED_DEMO", "1") == "1"
    with SessionLocal() as db:
        seed_base(db)
        if seed_demo:
            seed_demo_data(db)
        db.commit()


def seed_base(db: Session) -> None:
    for k, v in DEFAULT_SETTINGS.items():
        if get_setting(db, k) is None:
            set_setting(db, k, v)
    if not db.scalar(select(Category.id)):
        for i, (name, slug, elec, ref) in enumerate(CATEGORIES):
            db.add(Category(name=name, slug=slug, is_electric=elec, reference_price=ref, sort=i))
    if not db.scalar(select(StorageSlot.id)):
        for zone, prefix, area in (("山上", "UP-A", "山上地下室 A 區"), ("山上", "UP-B", "山上地下室 B 區"),
                                   ("山下", "DN-A", "山下地下室 A 區"), ("山下", "DN-B", "山下地下室 B 區")):
            for n in range(1, 21):
                db.add(StorageSlot(code=f"{prefix}-{n:02d}", zone=zone, area=area))
    if not db.scalar(select(DropoffSlot.id)):
        week_start = date(2027, 6, 14)  # 退宿週星期一（初始值，Admin 可重新產生）
        for i in range(5):
            for area in ("山上", "山下"):
                db.add(DropoffSlot(dorm_area=area, date=week_start + timedelta(days=i), start_time="12:00",
                                   end_time="13:00", capacity=30, location=f"{area}宿舍地下室"))
    if not db.scalar(select(OpenDaySlot.id)):
        for d in (date(2027, 9, 4), date(2027, 9, 5)):
            for start, end in (("10:00", "12:00"), ("13:00", "15:00"), ("15:00", "17:00")):
                db.add(OpenDaySlot(date=d, start_time=start, end_time=end, capacity=40, location="自強十舍地下室交誼廳"))
    db.flush()


def seed_demo_data(db: Session) -> None:
    from .auth import hash_password

    demo_password = os.environ.get("DX_DEMO_PASSWORD", "NCCU-demo-2026")
    users = {}
    for email, name, roles in DEMO_USERS:
        u = db.scalar(select(User).where(User.email == email))
        if not u:
            u = User(email=email, name=name, roles=roles, password_hash=hash_password(demo_password))
            db.add(u)
            db.flush()
        elif not u.password_hash:
            u.password_hash = hash_password(demo_password)
        users[email] = u
    if db.scalar(select(Item.id)):
        return
    seller, staff = users["seller.demo@g.nccu.edu.tw"], users["staff@g.nccu.edu.tw"]
    cats = {c.slug: c for c in db.scalars(select(Category))}
    slots = list(db.scalars(select(StorageSlot).order_by(StorageSlot.code)))
    demo = [
        ("白色泰迪絨旋轉椅", "other", "sell", 190, (55, 55, 80), 4, "B", "not_applicable",
         "使用不到一年，外觀良好，絨毛有些微髒污，其他部分狀況良好。"),
        ("小型收納籃", "storage", "sell", 55, (30, 20, 25), 5, "A", "not_applicable", "使用不到一年，外觀近全新。"),
        ("桌上型化妝鏡", "other", "sell", 110, (20, 12, 35), 4, "A", "not_applicable", "使用約 1–2 年，外觀良好。"),
        ("直立式電風扇", "fan", "sell", 260, (40, 40, 120), 4, "B", "passed",
         "使用約 1–2 年，外觀良好，附說明書。實際功能以入庫時工作人員測試結果為準。"),
        ("單門小冰箱 45L", "mini_fridge", "sell", 1400, (45, 47, 50), 3, "B", "passed",
         "使用 2 年以上，外觀有明顯使用痕跡，配件完整。實際功能以入庫時工作人員測試結果為準。"),
        ("三層抽屜整理櫃", "storage", "donate", 0, (35, 40, 65), 3, "C", "not_applicable", "使用 2 年以上，免費捐贈給需要的同學。"),
        ("除濕機 6L", "dehumidifier", "sell", 900, (30, 22, 50), 4, "A", "not_tested",
         "使用約 1–2 年，外觀良好。尚未測試功能，實際功能以工作人員測試結果為準。"),
    ]
    for i, (title, slug, ltype, price, dims, cond, grade, ftest, desc) in enumerate(demo):
        slot = slots[i * 3]
        it = Item(seller_id=seller.id, title=title, category_id=cats[slug].id, listing_type=ltype, price=price,
                  status=S.AVAILABLE, length_cm=dims[0], width_cm=dims[1], height_cm=dims[2], dims_source="staff",
                  seller_condition=cond, grade=grade, function_test=ftest, description=desc,
                  description_source="template", description_confirmed=True, storage_slot_id=slot.id, stored_at=utcnow())
        db.add(it)
        db.flush()
        db.add(Inspection(item_id=it.id, staff_id=staff.id, length_cm=dims[0], width_cm=dims[1], height_cm=dims[2],
                          function_test=ftest, grade=grade, result="pass", storage_slot_id=slot.id,
                          notes="示範資料"))


if __name__ == "__main__":
    init_db()
    print("database ready")
