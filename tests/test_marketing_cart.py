"""AI 行銷口吻描述 + 大型商品推車租借提醒。

測試環境沒有 Anthropic API 金鑰：Demo（範本）路徑是真實執行；
Claude 路徑以假的 SDK 用戶端只驗證送出的提示內容與結果處理，不代表已實際連上 Claude。
"""
import tempfile
from pathlib import Path
from types import SimpleNamespace

import anthropic
import pytest
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from backend import seed
from backend.database import Base, make_engine
from backend.routers import seller as seller_router
from backend.services import ai_copywriter as cw
from backend.services import large_item
from conftest import publish
from test_flows import _create_listing


def _set_dims(client, h, iid, l, w, hh):
    r = client.put(f"/api/seller/items/{iid}/dimensions/manual", headers=h,
                   json={"length_cm": l, "width_cm": w, "height_cm": hh})
    assert r.status_code == 200, r.text


def _marketing(client, h, iid):
    r = client.post(f"/api/seller/items/{iid}/ai/marketing", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


# ======================================================= Feature 1：AI 行銷描述

def test_storage_cabinet_gets_size_based_placement(client, H):
    h = H["seller"]
    # 窄矮的整理櫃 35×40×60：書桌旁／床邊，桌下（高 ≤ 65）；不應建議床底（高 > 30）
    iid = _create_listing(client, h, title="三層抽屜整理櫃", slug="storage", price=200)
    _set_dims(client, h, iid, 35, 40, 60)
    m = _marketing(client, h, iid)
    assert m["is_demo"] is True and m["provider"] == "template-marketing"
    t = m["text"]
    assert "書桌旁或床邊" in t and "床底" not in t
    assert "35×40×60 cm" in t
    # 扁平的收納箱 60×40×25：可建議床底；高大的櫃子 45×40×150：只建議衣櫃旁／牆邊，不可放桌上或床底
    iid2 = _create_listing(client, h, title="扁平收納箱", slug="storage_box", price=80)
    _set_dims(client, h, iid2, 60, 40, 25)
    assert "床底" in _marketing(client, h, iid2)["text"]
    iid3 = _create_listing(client, h, title="高櫃", slug="storage", price=300)
    _set_dims(client, h, iid3, 45, 40, 150)
    t3 = _marketing(client, h, iid3)["text"]
    assert "衣櫃旁或牆邊" in t3 and "書桌上" not in t3 and "床底" not in t3


def test_placement_hints_never_recommend_spaces_too_small():
    # 純規則檢查：大小不同的收納商品
    big = cw.placement_hints("storage", {"length_cm": 120, "width_cm": 60, "height_cm": 180})
    assert not any(k in "".join(big) for k in ("書桌上", "床底", "桌下"))
    tiny = cw.placement_hints("storage_box", {"length_cm": 20, "width_cm": 15, "height_cm": 10})
    assert any("書桌上" in x for x in tiny) and any("小東西" in x for x in tiny)
    tall_fridge = cw.placement_hints("mini_fridge", {"length_cm": 50, "width_cm": 50, "height_cm": 120})
    assert not any("桌下" in x for x in tall_fridge)
    small_fridge = cw.placement_hints("mini_fridge", {"length_cm": 45, "width_cm": 47, "height_cm": 50})
    assert any("桌下" in x for x in small_fridge)
    # 缺尺寸：不給任何擺放位置
    assert cw.placement_hints("storage", {"length_cm": 40, "width_cm": None, "height_cm": 60}) == []


def test_fan_fridge_dehumidifier_get_different_copy_without_invented_features(client, H):
    h = H["seller"]
    texts = {}
    for slug, title in (("fan", "直立式電風扇"), ("mini_fridge", "單門小冰箱"), ("dehumidifier", "除濕機")):
        iid = _create_listing(client, h, title=title, slug=slug, price=500)
        texts[slug] = _marketing(client, h, iid)["text"]
    assert texts["fan"] != texts["mini_fridge"] != texts["dehumidifier"]
    assert "夏天" in texts["fan"] and "冰" in texts["mini_fridge"] and "濕氣" in texts["dehumidifier"]
    # 不得自行加上賣家沒提供的功能／規格
    banned = ("遙控", "定時", "擺頭", "公升", "容量", "耗電", "省電", "節能", "一級", "坪", "每日除濕", "靜音", "變頻")
    for slug, t in texts.items():
        assert not any(b in t for b in banned), (slug, t)
        assert "實際功能以入庫時工作人員測試結果為準" in t  # 電器功能維持保守說法


def test_marketing_keeps_defects_and_uses_only_seller_facts(client, H):
    h = H["seller"]
    iid = _create_listing(client, h, title="小冰箱", slug="mini_fridge", price=900)
    client.patch(f"/api/seller/items/{iid}", headers=h, json={"defects_note": "門邊有一處凹痕", "brand": "聲寶"})
    m = _marketing(client, h, iid)
    assert "門邊有一處凹痕" in m["text"] and "聲寶" in m["text"]
    assert "品牌：聲寶" in m["facts"]
    # 缺尺寸時不給擺放建議、不寫尺寸
    res = cw.MarketingTemplate().write({"title": "某商品", "category_slug": "storage"})
    assert "書桌" not in res.text and "cm" not in res.text


def test_seller_choice_edit_regenerate_and_public_description(client, H):
    h = H["seller"]
    iid = _create_listing(client, h, title="收納櫃", slug="storage", price=150)
    g = client.post(f"/api/seller/items/{iid}/ai/describe", headers=h).json()
    item = g["item"]
    assert item["description_type"] == "general" and item["description"] == item["general_description"] == g["text"]

    # 生成行銷描述不會自動變成公開內容
    m = _marketing(client, h, iid)
    assert m["item"]["description"] == g["text"] and m["item"]["marketing_description"] == m["text"]
    assert m["item"]["marketing_description_updated_at"]

    # 不能選擇空白的行銷描述
    r = client.patch(f"/api/seller/items/{iid}", headers=h, json={"marketing_description": "", "description_type": "marketing"})
    assert r.status_code == 400

    # 賣家修改行銷描述並選用 → 公開 description = 修改後的行銷描述，來源標示為手動
    edited = m["text"] + "歡迎私訊詢問。"
    r = client.patch(f"/api/seller/items/{iid}", headers=h, json={
        "general_description": g["text"], "marketing_description": edited, "description_type": "marketing",
        "description_confirmed": True})
    it = r.json()
    assert r.status_code == 200 and it["description"] == edited and it["description_type"] == "marketing"
    assert it["marketing_description_source"] == "manual"

    # 重新生成：草稿更新，但目前仍選擇行銷描述 → 公開內容跟著更新，且需要重新確認
    m2 = _marketing(client, h, iid)
    assert m2["item"]["description"] == m2["text"] and m2["item"]["description_confirmed"] is False

    # 改回一般描述
    it = client.patch(f"/api/seller/items/{iid}", headers=h, json={"description_type": "general",
                                                                    "description_confirmed": True}).json()
    assert it["description"] == g["text"] and it["marketing_description"] == m2["text"]

    # 送審 → 通過：Marketplace 公開的是一般描述；買家看不到行銷草稿
    assert publish(client, iid, h).status_code == 200
    pub = client.get(f"/api/items/{iid}", headers=H["buyer"]).json()
    assert pub["description"] == g["text"] and pub["description_type"] == "general"
    assert "marketing_description" not in pub and "general_description" not in pub


def test_marketplace_shows_marketing_when_chosen(client, H):
    h = H["seller"]
    iid = _create_listing(client, h, title="電扇 B", slug="fan", price=200)
    client.post(f"/api/seller/items/{iid}/ai/describe", headers=h)
    m = _marketing(client, h, iid)
    client.patch(f"/api/seller/items/{iid}", headers=h, json={"description_type": "marketing", "description_confirmed": True})
    assert publish(client, iid, h).status_code == 200
    pub = client.get(f"/api/items/{iid}").json()
    assert pub["description"] == m["text"] and pub["description_type"] == "marketing"
    # 搜尋也用公開的那一則
    hits = client.get("/api/items", params={"q": "電扇 B"}).json()
    assert any(x["id"] == iid for x in (hits["items"] if isinstance(hits, dict) else hits))


def test_legacy_description_field_still_maps_to_general(client, H):
    h = H["seller"]
    iid = _create_listing(client, h, title="舊版用戶端")
    it = client.patch(f"/api/seller/items/{iid}", headers=h, json={"description": "手寫描述"}).json()
    assert it["general_description"] == "手寫描述" and it["description"] == "手寫描述"
    assert it["description_source"] == "manual"


class _FakeAnthropic:
    calls: list = []

    def __init__(self, *a, **kw):
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        _FakeAnthropic.calls.append(kw)
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="假的行銷文案")])


def test_claude_marketing_prompt_contains_only_facts_and_size_hints(client, H, monkeypatch):
    h = H["seller"]
    iid = _create_listing(client, h, title="整理櫃 C", slug="storage", price=100)
    _set_dims(client, h, iid, 35, 40, 60)
    client.patch(f"/api/seller/items/{iid}", headers=h, json={"description": "抽屜滑軌順暢"})
    _FakeAnthropic.calls = []
    monkeypatch.setattr(anthropic, "Anthropic", _FakeAnthropic)
    monkeypatch.setattr(seller_router, "get_marketing_copywriter", lambda: cw.ClaudeMarketingCopywriter())
    m = _marketing(client, h, iid)
    req = _FakeAnthropic.calls[0]
    prompt = req["messages"][0]["content"]
    assert "不得新增或推測任何規格" in req["system"]
    assert "賣家撰寫的商品說明：抽屜滑軌順暢" in prompt      # 賣家手寫的說明會被使用
    assert "書桌旁或床邊" in prompt and "不可推薦其他位置" in prompt
    assert "收納類" in prompt
    assert m["is_demo"] is False and m["text"] == "假的行銷文案"


# ======================================================= Feature 2：大型商品推車提醒

def _admin_cart(client, H, **kw):
    body = {"enabled": True, "max_dimension_threshold_cm": 80, "volume_threshold_cm3": 120000,
            "rental_location_name": "", "rental_location_address": "", "rental_method": "", "opening_hours": "",
            "rental_notes": ""}
    body.update(kw)
    r = client.put("/api/admin/cart-rental", headers=H["admin"], json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _public_item(client, H, dims, title):
    h = H["seller"]
    iid = _create_listing(client, h, title=title, slug="other", price=100)
    if dims:
        _set_dims(client, h, iid, *dims)
    client.post(f"/api/seller/items/{iid}/ai/describe", headers=h)
    client.patch(f"/api/seller/items/{iid}", headers=h, json={"description_confirmed": True})
    assert publish(client, iid, h).status_code == 200
    return iid


def test_classify_formula():
    assert large_item.classify((90, 30, 30), 80, 120000)["reasons"][0]["rule"] == "max_dimension"
    r = large_item.classify((50, 50, 50), 80, 120000)           # 125,000 cm³ > 120,000
    assert r["status"] == "large" and [x["rule"] for x in r["reasons"]] == ["volume"]
    assert large_item.classify((80, 40, 30), 80, 120000)["status"] == "not_large"  # 等於門檻不算超過
    assert large_item.classify((None, 40, 30), 80, 120000)["status"] == "unknown"
    assert large_item.classify((100, 100, 100), None, None)["status"] == "no_threshold"


def test_cart_reminder_on_item_and_reserve_pages(client, H):
    _admin_cart(client, H)
    long_side = _public_item(client, H, (90, 30, 30), "長邊超過門檻")
    big_vol = _public_item(client, H, (50, 50, 50), "體積超過門檻")
    small = _public_item(client, H, (30, 20, 20), "小商品")

    for iid, rule in ((long_side, "max_dimension"), (big_vol, "volume")):
        cr = client.get(f"/api/items/{iid}", headers=H["buyer"]).json()["cart_reminder"]
        assert cr["show"] is True and cr["status"] == "large" and rule in [x["rule"] for x in cr["reasons"]]
        assert cr["rental"] is None  # 尚未設定租借地點：不顯示任何虛構資訊
    assert client.get(f"/api/items/{small}").json()["cart_reminder"]["show"] is False


def test_missing_dims_never_trigger(client, H):
    from backend.database import SessionLocal
    from backend.models import Item
    _admin_cart(client, H)
    iid = _public_item(client, H, None, "缺尺寸商品")
    with SessionLocal() as db:   # 模擬缺少尺寸資料的舊商品
        it = db.get(Item, iid)
        db.execute(text("UPDATE items SET length_cm=NULL, width_cm=NULL, height_cm=NULL, "
                        "measurement_status='not_measured', measurement_method=NULL WHERE id=:i"), {"i": it.id})
        db.commit()
    cr = client.get(f"/api/items/{iid}").json()["cart_reminder"]
    assert cr["show"] is False and cr["status"] == "unknown" and cr["is_large"] is None


def test_admin_threshold_change_applies_immediately_and_rental_info(client, H):
    _admin_cart(client, H)
    iid = _public_item(client, H, (70, 40, 40), "門檻調整測試")          # 112,000 cm³、最長 70：不是大型
    assert client.get(f"/api/items/{iid}").json()["cart_reminder"]["show"] is False
    out = _admin_cart(client, H, max_dimension_threshold_cm=60, rental_location_name="自強十舍服務台",
                      rental_location_address="自強十舍一樓大廳", rental_method="憑學生證登記借用",
                      opening_hours="", rental_notes="請於當日歸還")
    assert out["settings"]["updated_by"] is not None
    cr = client.get(f"/api/items/{iid}").json()["cart_reminder"]
    assert cr["show"] is True
    assert cr["rental"] == {"rental_location_name": "自強十舍服務台", "rental_location_address": "自強十舍一樓大廳",
                            "rental_method": "憑學生證登記借用", "opening_hours": "", "rental_notes": "請於當日歸還"}
    # 管理員預覽也即時更新
    prev = client.get("/api/admin/cart-rental", headers=H["admin"]).json()["preview"]
    assert any(x["id"] == iid for x in prev["large_examples"]) or prev["counts"]["large"] > 8
    # 關閉提醒
    _admin_cart(client, H, enabled=False)
    assert client.get(f"/api/items/{iid}").json()["cart_reminder"]["show"] is False
    _admin_cart(client, H)  # 還原


def test_cart_settings_validation_and_permissions(client, H):
    r = client.put("/api/admin/cart-rental", headers=H["admin"], json={"enabled": True, "max_dimension_threshold_cm": None,
                                                                       "volume_threshold_cm3": None})
    assert r.status_code == 400
    r = client.put("/api/admin/cart-rental", headers=H["admin"], json={"enabled": True, "max_dimension_threshold_cm": -5})
    assert r.status_code == 422
    assert client.get("/api/admin/cart-rental", headers=H["buyer"]).status_code == 403


# ======================================================= 既有資料庫升級

def test_description_columns_and_cart_table_added_on_upgrade(monkeypatch):
    db_file = Path(tempfile.mkdtemp(prefix="dx_mk_")) / "old.db"
    eng = make_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(eng)
    with eng.begin() as conn:
        for col in ("general_description", "marketing_description", "marketing_description_source",
                    "marketing_description_updated_at"):
            conn.exec_driver_sql(f"ALTER TABLE items DROP COLUMN {col}")
        conn.exec_driver_sql("DROP TABLE cart_rental_settings")
        conn.exec_driver_sql("INSERT INTO users (id, email, name, roles, is_active, created_at) "
                             "VALUES (1, 'old@g.nccu.edu.tw', 'old', 'seller', 1, '2026-01-01')")
        conn.exec_driver_sql("INSERT INTO items (id, seller_id, title, brand, model_number, listing_type, price, status, "
                             "measurement_status, defects_note, description, description_confirmed, function_test, "
                             "description_type, created_at, updated_at) VALUES (1, 1, '舊商品', '', '', 'sell', 10, 'draft', "
                             "'not_measured', '', '舊描述', 0, 'not_tested', 'general', '2026-01-01', '2026-01-01')")
    monkeypatch.setattr(seed, "engine", eng)
    monkeypatch.setattr(seed, "SessionLocal", sessionmaker(bind=eng, autoflush=False, expire_on_commit=False))
    seed.init_db(seed_demo=False)
    seed.init_db(seed_demo=False)
    with eng.connect() as conn:
        cols = {r[1] for r in conn.execute(text("PRAGMA table_info(items)"))}
        assert {"general_description", "marketing_description", "description_type",
                "marketing_description_updated_at"} <= cols
        assert conn.execute(text("SELECT general_description FROM items WHERE id = 1")).scalar() == "舊描述"
        row = conn.execute(text("SELECT enabled, max_dimension_threshold_cm, rental_location_name "
                                "FROM cart_rental_settings WHERE id = 1")).one()
        assert row[1] == 80 and row[2] == ""
    eng.dispose()
