"""初始化資料庫：建立資料表、預設設定、類別、儲位與時段。

所有日期都只是「初始值」，之後一律由 Admin Dashboard 修改（存在資料庫）。
DX_SEED_DEMO=1（預設）時另外建立四種角色的示範帳號與幾件已完成品管的示範商品（沒有照片）。
"""
import json
import os
from datetime import date, timedelta

from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateIndex, CreateTable

from .database import Base, engine, SessionLocal
from .models import (ITEM_STATUS_CHECK, CheckinToken, Category, DropoffAppointment, Inspection, Item, ItemStatus as S,
                     OpenDaySlot, ProductReview, StorageSlot, User, WarehouseCheckinRecord, WarehouseInventory, utcnow)
from .settings_store import get_setting, set_setting

DEFAULT_SETTINGS = {
    "move_out_date": "2027-06-21T12:00:00+08:00",
    "semester_start_date": "2027-09-06T08:00:00+08:00",
    "listing_deadline": "2027-06-18T23:59:00+08:00",
    "reservation_limit": 3,
    "show_full_location": False,
    "open_day_name": "NCCU Dorm Market Open Day",
    "open_day_location": "自強十舍地下室交誼廳",
    "open_day_intro": "開學入宿週，學長姐退宿時留下的家電與生活用品集中在宿舍地下室。已線上預訂的同學請在選定的時段，帶著取貨 QR Code 到現場取貨；沒有預訂的新生也可以到現場挑選尚未被預訂的商品。",
    "no_show_rule": "Open Day 結束後仍未取貨的預訂，由管理員取消並重新釋出商品。",
    "reminders_enabled": True,
    "reminder_days_before": 7,
}

# (名稱, 代碼, 是否電器, 參考價, 分區)。參考價只是管理員可調整的初始值；None = 不提供建議價，不虛構行情
CATEGORIES = [
    ("小冰箱", "mini_fridge", True, 1500, "appliance"),
    ("除濕機", "dehumidifier", True, 1200, "appliance"),
    ("電風扇", "fan", True, 300, "appliance"),
    ("整理櫃", "storage", False, 200, "appliance"),
    ("收納箱", "storage_box", False, None, "daily"),
    ("衣架", "hanger", False, None, "daily"),
    ("廚具", "kitchenware", False, None, "daily"),
    ("寢具", "bedding", False, None, "daily"),
    ("其他", "other", False, None, "daily"),
]
SECTIONS = {"appliance": "大型家電", "daily": "生活用品"}

DEMO_USERS = [
    ("admin@g.nccu.edu.tw", "系統管理員", "admin"),
    ("staff@g.nccu.edu.tw", "NCCU Dorm Market 工作人員", "staff"),
    ("seller.demo@g.nccu.edu.tw", "示範賣家", "buyer,seller"),
    ("buyer.demo@g.nccu.edu.tw", "示範買家", "buyer,seller"),
]


def _rebuild_sqlite_items() -> None:
    """SQLite 無法修改 CHECK 限制：依官方建議的步驟重建 items 資料表（保留所有資料與外鍵）。
    舊狀態 pending_inspection（舊版「待入庫品管」）改為 listed（已上架、尚未入庫）；
    商品審核上線時，CHECK 限制需要加入 pending_review／revision_requested／review_rejected。"""
    raw = engine.raw_connection()
    try:
        cur = raw.cursor()
        row = cur.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='items'").fetchone()
        if not row or not _items_check_outdated(row[0]):
            return
        old_cols = [r[1] for r in cur.execute("PRAGMA table_info(items)").fetchall()]
        table = Item.__table__
        new_cols = [c.name for c in table.columns]
        ddl = str(CreateTable(table).compile(engine)).strip().replace("CREATE TABLE items ", "CREATE TABLE items__new ", 1)
        common = [c for c in new_cols if c in old_cols]
        select_cols = ["CASE WHEN status = 'pending_inspection' THEN 'listed' ELSE status END" if c == "status" else c
                       for c in common]
        cur.execute("PRAGMA foreign_keys=OFF")  # 必須在交易外設定
        cur.execute("BEGIN IMMEDIATE")
        cur.execute(ddl)
        cur.execute(f"INSERT INTO items__new ({', '.join(common)}) SELECT {', '.join(select_cols)} FROM items")
        cur.execute("DROP TABLE items")
        cur.execute("ALTER TABLE items__new RENAME TO items")
        for idx in table.indexes:
            cur.execute(str(CreateIndex(idx).compile(engine)))
        problems = cur.execute("PRAGMA foreign_key_check").fetchall()
        if problems:
            raise RuntimeError(f"items 重建後外鍵檢查失敗：{problems[:5]}")
        cur.execute("COMMIT")
    except Exception:
        with __import__("contextlib").suppress(Exception):
            raw.cursor().execute("ROLLBACK")
        raise
    finally:
        with __import__("contextlib").suppress(Exception):
            raw.cursor().execute("PRAGMA foreign_keys=ON")
        raw.close()


def _items_check_outdated(sql: str) -> bool:
    return "pending_inspection" in sql or ("ck_item_status" in sql and "pending_review" not in sql)


def _migrate_item_status_pg(db: Session) -> None:
    checks = inspect(db.connection()).get_check_constraints("items")
    ck = next((c for c in checks if c["name"] == "ck_item_status"), None)
    if ck and ("pending_inspection" in ck["sqltext"] or "pending_review" not in ck["sqltext"]):
        db.execute(text("ALTER TABLE items DROP CONSTRAINT ck_item_status"))
        db.execute(text("UPDATE items SET status = 'listed' WHERE status = 'pending_inspection'"))
        db.execute(text(f"ALTER TABLE items ADD CONSTRAINT ck_item_status CHECK ({ITEM_STATUS_CHECK})"))


def backfill_warehouse(db: Session) -> None:
    """QR Code 入庫報到上線時，把既有資料接到新的資料表（可重複執行）：
    - 已上架但還沒有入庫 QR 的商品：產生 QR（舊版已掃描報到者，建立一筆已報到、待確認的紀錄）；
    - 倉庫中的商品：補上庫存紀錄。"""
    from .services import checkin
    has_token = select(CheckinToken.item_id)
    for item in db.scalars(select(Item).where(Item.status == S.LISTED, Item.id.not_in(has_token))):
        item.listed_at = item.listed_at or item.updated_at or utcnow()
        legacy = db.scalar(select(DropoffAppointment).where(DropoffAppointment.item_id == item.id,
                                                            DropoffAppointment.status == "checked_in"))
        tok = checkin.issue(db, item)
        if legacy:
            tok.status, tok.used_at = "used", legacy.checked_in_at or utcnow()
            db.add(WarehouseCheckinRecord(item_id=item.id, seller_id=item.seller_id, token_id=tok.id,
                                          gate_id="legacy-dropoff", scanned_at=tok.used_at,
                                          scanned_by=legacy.checked_in_by, note="舊版入庫預約已報到（系統轉換）"))
    in_stock = select(WarehouseInventory.item_id).where(WarehouseInventory.status == "in_stock")
    for item in db.scalars(select(Item).where(Item.status.in_(list(S.IN_WAREHOUSE)), Item.storage_slot_id.is_not(None),
                                              Item.id.not_in(in_stock))):
        db.add(WarehouseInventory(item_id=item.id, seller_id=item.seller_id, storage_slot_id=item.storage_slot_id,
                                  stored_at=item.stored_at or item.created_at or utcnow()))
    db.flush()


def migrate(db: Session) -> None:
    """為既有資料庫補上新欄位（create_all 只會建立新資料表，不會修改舊表）。"""
    cols = {c["name"] for c in inspect(db.connection()).get_columns("categories")}
    if "section" not in cols:
        db.execute(text("ALTER TABLE categories ADD COLUMN section VARCHAR(20) NOT NULL DEFAULT 'daily'"))
        by_slug = {c.slug: c for c in db.scalars(select(Category))}
        for i, (name, slug, elec, ref, section) in enumerate(CATEGORIES):
            if slug in by_slug:
                by_slug[slug].section = section
                if slug == "other":
                    by_slug[slug].sort = len(CATEGORIES) - 1  # 「其他」排在最後
            else:  # 只在這次升級時補上規格要求的新類別；之後由 Admin 管理
                db.add(Category(name=name, slug=slug, is_electric=elec, reference_price=ref, section=section, sort=i))
    # Phase 3：商品品牌／型號（賣家填寫，可套用 AI 辨識建議）
    item_cols = {c["name"] for c in inspect(db.connection()).get_columns("items")}
    for col in ("brand", "model_number"):
        if col not in item_cols:
            db.execute(text(f"ALTER TABLE items ADD COLUMN {col} VARCHAR(60) NOT NULL DEFAULT ''"))
    # Phase 4：模擬付款的付款方式、付款人、退款時間，以及「每筆訂單只有一筆有效付款」索引
    pay_cols = {c["name"] for c in inspect(db.connection()).get_columns("mock_payments")}
    for col, ddl in (("method", "VARCHAR(20) NOT NULL DEFAULT 'legacy'"), ("payer_id", "INTEGER"),
                     ("refunded_at", "TIMESTAMP")):
        if col not in pay_cols:
            db.execute(text(f"ALTER TABLE mock_payments ADD COLUMN {col} {ddl}"))
    db.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_payment_reservation_paid ON mock_payments (reservation_id) "
                    "WHERE status IN ('mock_paid','mock_recorded')"))
    # QR Code 入庫報到：上架時間欄位、商品狀態 pending_inspection → listed
    if "listed_at" not in item_cols:
        db.execute(text("ALTER TABLE items ADD COLUMN listed_at TIMESTAMP"))
    if db.get_bind().dialect.name == "postgresql":
        _migrate_item_status_pg(db)
    # 早期建立、沒有 CHECK 限制的資料表不會經過重建，這裡統一轉換狀態值
    db.execute(text("UPDATE items SET status = 'listed' WHERE status = 'pending_inspection'"))
    # 商品審核：稽核紀錄的非使用者操作者（共用審核帳號）、入庫 QR 對應的核准紀錄
    audit_cols = {c["name"] for c in inspect(db.connection()).get_columns("audit_logs")}
    if "actor_label" not in audit_cols:
        db.execute(text("ALTER TABLE audit_logs ADD COLUMN actor_label VARCHAR(60) NOT NULL DEFAULT ''"))
    token_cols = {c["name"] for c in inspect(db.connection()).get_columns("checkin_tokens")}
    if "review_id" not in token_cols:
        db.execute(text("ALTER TABLE checkin_tokens ADD COLUMN review_id INTEGER REFERENCES product_reviews(id)"))
    # 修正改名時留下的重複字樣（只有仍是舊預設值時才改，不覆蓋 Admin 自訂的名稱）
    if get_setting(db, "open_day_name") in ("NCCU NCCU Dorm Market Open Day", "NCCU 宿續 Open Day"):
        set_setting(db, "open_day_name", DEFAULT_SETTINGS["open_day_name"])
    # 示範工作人員帳號仍是舊預設名稱時一併更新（不改使用者自己設定的名字）
    staff = db.scalar(select(User).where(User.email == "staff@g.nccu.edu.tw"))
    if staff and staff.name in ("NCCU Dorm Market工作人員", "NCCU Dorm Exchange 工作人員"):
        staff.name = "NCCU Dorm Market 工作人員"
    db.flush()


def init_db(seed_demo: bool | None = None) -> None:
    Base.metadata.create_all(engine)
    if engine.dialect.name == "sqlite":
        _rebuild_sqlite_items()
    if seed_demo is None:
        seed_demo = os.environ.get("DX_SEED_DEMO", "1") == "1"
    with SessionLocal() as db:
        migrate(db)
        seed_base(db)
        if seed_demo:
            seed_demo_data(db)
        backfill_warehouse(db)
        db.commit()


def seed_base(db: Session) -> None:
    for k, v in DEFAULT_SETTINGS.items():
        if get_setting(db, k) is None:
            set_setting(db, k, v)
    if not db.scalar(select(Category.id)):
        for i, (name, slug, elec, ref, section) in enumerate(CATEGORIES):
            db.add(Category(name=name, slug=slug, is_electric=elec, reference_price=ref, section=section, sort=i))
    if not db.scalar(select(StorageSlot.id)):
        for zone, prefix, area in (("山上", "UP-A", "山上地下室 A 區"), ("山上", "UP-B", "山上地下室 B 區"),
                                   ("山下", "DN-A", "山下地下室 A 區"), ("山下", "DN-B", "山下地下室 B 區")):
            for n in range(1, 21):
                db.add(StorageSlot(code=f"{prefix}-{n:02d}", zone=zone, area=area))
    if not db.scalar(select(OpenDaySlot.id)):
        for d in (date(2027, 9, 4), date(2027, 9, 5)):
            for start, end in (("10:00", "12:00"), ("13:00", "15:00"), ("15:00", "17:00")):
                db.add(OpenDaySlot(date=d, start_time=start, end_time=end, capacity=40, location="自強十舍地下室交誼廳"))
    db.flush()


def seed_demo_data(db: Session) -> None:
    users = {}
    for email, name, roles in DEMO_USERS:
        u = db.scalar(select(User).where(User.email == email))
        if not u:
            u = User(email=email, name=name, roles=roles)
            db.add(u)
            db.flush()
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
                  status=S.AVAILABLE, listed_at=utcnow(), function_status="normal" if ftest == "passed" else
                  ("not_tested" if ftest == "not_tested" else "not_applicable"), length_cm=dims[0], width_cm=dims[1], height_cm=dims[2], dims_source="staff",
                  seller_condition=cond, grade=grade, function_test=ftest, description=desc,
                  description_source="template", description_confirmed=True, storage_slot_id=slot.id, stored_at=utcnow())
        db.add(it)
        db.flush()
        db.add(Inspection(item_id=it.id, staff_id=staff.id, length_cm=dims[0], width_cm=dims[1], height_cm=dims[2],
                          function_test=ftest, grade=grade, result="pass", storage_slot_id=slot.id,
                          notes="示範資料"))
    # 一件等待人工審核的示範申請（Reviewer Dashboard 的 Pending Reviews 會看到）
    pending = Item(seller_id=seller.id, title="LED 檯燈", category_id=cats["other"].id, listing_type="sell", price=150,
                   status=S.PENDING_REVIEW, function_status="normal", length_cm=15, width_cm=15, height_cm=40,
                   dims_source="manual", seller_condition=4, usage_period="1to2", has_manual=False, accessories="full",
                   description="使用約 1–2 年，三段亮度皆正常，燈罩有輕微刮痕。", description_source="manual",
                   description_confirmed=True)
    db.add(pending)
    db.flush()
    from .services import review as review_svc
    db.add(ProductReview(item_id=pending.id, seller_id=seller.id, round=1, seller_note="示範資料：尚未上傳照片",
                         snapshot_json=json.dumps(review_svc.snapshot(pending), ensure_ascii=False)))


if __name__ == "__main__":
    init_db()
    print("database ready")
