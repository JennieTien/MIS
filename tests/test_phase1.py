"""Phase 1 補強：類別分區、尺寸篩選、既有資料庫升級。"""
import tempfile
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from backend import seed
from backend.database import Base, make_engine


def test_categories_grouped_into_sections(client):
    cats = client.get("/api/categories").json()
    by_slug = {c["slug"]: c["section"] for c in cats}
    for slug in ("mini_fridge", "dehumidifier", "fan", "storage"):
        assert by_slug[slug] == "appliance"
    for slug in ("storage_box", "hanger", "kitchenware", "bedding", "other"):
        assert by_slug[slug] == "daily"
    # 尚無可靠價格資料的新類別不提供參考價（不虛構行情）
    assert all(c["reference_price"] is None for c in cats if c["slug"] in ("storage_box", "hanger", "kitchenware", "bedding"))


def test_marketplace_section_filter(client):
    appliances = client.get("/api/items?section=appliance").json()
    daily = client.get("/api/items?section=daily").json()
    assert appliances and daily
    assert all(i["category"]["slug"] in ("mini_fridge", "dehumidifier", "fan", "storage") for i in appliances)
    assert all(i["category"]["slug"] not in ("mini_fridge", "dehumidifier", "fan", "storage") for i in daily)
    everything = client.get("/api/items").json()
    assert len(appliances) + len(daily) == len(everything)


def test_marketplace_custom_size_limits(client):
    # 每個維度分別限制；只回傳長、寬、高都在上限內的商品
    items = client.get("/api/items?max_length=45&max_width=47&max_height=50").json()
    assert items
    for i in items:
        d = i["dims"]
        assert d["length"] <= 45 and d["width"] <= 47 and d["height"] <= 50
    assert not client.get("/api/items?max_height=1").json()


def test_admin_can_set_category_section(client, H):
    r = client.post("/api/admin/categories", json={"name": "檯燈", "slug": "desk_lamp", "is_electric": True,
                                                   "section": "daily", "sort": 20}, headers=H["admin"])
    assert r.status_code == 200, r.text
    assert client.post("/api/admin/categories", json={"name": "x", "slug": "bad_sec", "section": "garage"},
                       headers=H["admin"]).status_code == 422
    lamp = next(c for c in client.get("/api/categories").json() if c["slug"] == "desk_lamp")
    assert lamp["section"] == "daily"


def test_existing_database_is_upgraded(monkeypatch):
    """舊版資料庫（categories 沒有 section 欄位、只有 5 個類別）啟動時會自動升級，且保留原有資料。"""
    db_file = Path(tempfile.mkdtemp(prefix="dx_old_")) / "old.db"
    eng = make_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(eng)
    with eng.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE categories DROP COLUMN section")
        for i, (name, slug, elec, ref) in enumerate([("小冰箱", "mini_fridge", 1, 1500), ("除濕機", "dehumidifier", 1, 1200),
                                                     ("電風扇", "fan", 1, 300), ("整理櫃", "storage", 0, 999),
                                                     ("其他", "other", 0, None)]):
            conn.execute(text("INSERT INTO categories (name, slug, is_electric, reference_price, sort, active) "
                              "VALUES (:n, :s, :e, :r, :o, 1)"), {"n": name, "s": slug, "e": elec, "r": ref, "o": i})
        conn.exec_driver_sql("INSERT INTO system_settings (key, value, updated_at) "
                             "VALUES ('open_day_name', 'NCCU NCCU Dorm Market Open Day', CURRENT_TIMESTAMP)")

    monkeypatch.setattr(seed, "engine", eng)
    monkeypatch.setattr(seed, "SessionLocal", sessionmaker(bind=eng, autoflush=False, expire_on_commit=False))
    seed.init_db(seed_demo=False)
    seed.init_db(seed_demo=False)  # 再啟動一次不應重複新增

    with eng.connect() as conn:
        rows = {r.slug: r for r in conn.execute(text("SELECT slug, section, reference_price, sort FROM categories"))}
        name = conn.execute(text("SELECT value FROM system_settings WHERE key='open_day_name'")).scalar()
    assert len(rows) == 9
    assert rows["storage"].section == "appliance" and rows["storage"].reference_price == 999  # 保留 Admin 改過的值
    assert rows["bedding"].section == "daily"
    assert rows["other"].sort == max(r.sort for r in rows.values())
    assert name == "NCCU Dorm Market Open Day"
    eng.dispose()
