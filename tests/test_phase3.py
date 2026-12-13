"""Phase 3：AI 商品辨識、外觀評級、描述生成、建議價、AR 測量。

這台測試環境沒有 Anthropic API 金鑰，因此：
- Demo 路徑是真實執行（照片品質檢查、範本描述、規則建議價）。
- Claude 路徑以「假的 SDK 用戶端」測試程式邏輯（請求參數、結果對應、標示），
  只證明程式正確處理回應，不代表已實際連上 Claude。
"""
import tempfile
from pathlib import Path
from types import SimpleNamespace

import anthropic
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from backend import seed
from backend.database import Base, make_engine
from backend.routers import seller as seller_router
from backend.services import ai_status, ai_vision
from conftest import png_bytes, publish
from test_flows import _create_listing


# ---------- 3-1 / 3-2 Demo：不可產生任何辨識或評級 ----------

def test_demo_vision_has_no_recognition_or_grade(client, H):
    iid = _create_listing(client, H["seller"], title="Demo 檢查")
    r = client.post(f"/api/seller/items/{iid}/ai/analyze", headers=H["seller"])
    assert r.status_code == 200, r.text
    ai = r.json()
    assert ai["is_demo"] is True and ai["provider"] == "demo-photo-check"
    for k in ("product_name", "brand", "model_number", "condition_grade", "condition_suggestion", "recognition_confidence",
              "category_guess"):
        assert ai[k] is None, k
    assert ai["defects"] == [] and ai["recommend_donation"] is False
    # 補拍建議只依實際照片數量（1 張 < 3 張）
    assert any("至少拍 3 張" in s for s in ai["retake_suggestions"])
    assert "Demo" in ai["notes"][0]


# ---------- 3-1 / 3-2 Claude 路徑（假用戶端，只測程式邏輯） ----------

class _FakeAnthropic:
    calls: list = []
    output = None

    def __init__(self, *a, **kw):
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, **kw):
        _FakeAnthropic.calls.append(kw)
        return SimpleNamespace(stop_reason="end_turn", parsed_output=_FakeAnthropic.output)


def test_claude_vision_result_mapping(client, H, monkeypatch):
    iid = _create_listing(client, H["seller"], title="冰箱", slug="mini_fridge", price=1200)
    _FakeAnthropic.calls = []
    _FakeAnthropic.output = ai_vision._ClaudeVisionOutput(
        category_guess="mini_fridge", detected_type="單門小冰箱", product_name="單門小冰箱 90L", brand="  聲寶 ",
        model_number="  ", recognition_confidence="medium", condition_grade="poor",
        condition_notes="門把斷裂、表面嚴重鏽蝕", defects=["門把斷裂", " ", "側面鏽蝕"], retake_suggestions=["請補拍背面銘牌"])
    monkeypatch.setattr(anthropic, "Anthropic", _FakeAnthropic)
    monkeypatch.setattr(seller_router, "get_vision_provider", lambda: ai_vision.ClaudeVisionProvider())

    r = client.post(f"/api/seller/items/{iid}/ai/analyze", headers=H["seller"])
    assert r.status_code == 200, r.text
    ai = r.json()
    req = _FakeAnthropic.calls[0]
    assert req["model"] == "claude-opus-5-5" and req["output_format"] is ai_vision._ClaudeVisionOutput
    assert any(b["type"] == "image" for b in req["messages"][0]["content"])
    assert "電器功能只能由實際通電測試確認" in req["system"]

    assert ai["is_demo"] is False
    assert ai["product_name"] == "單門小冰箱 90L" and ai["brand"] == "聲寶" and ai["model_number"] is None
    assert ai["condition_grade"] == "poor" and ai["condition_suggestion"] == 2 and ai["recommend_donation"] is True
    assert ai["defects"] == ["門把斷裂", "側面鏽蝕"]
    assert "請補拍背面銘牌" in ai["retake_suggestions"]
    cats = {c["slug"]: c["id"] for c in client.get("/api/categories").json()}
    assert ai["category_id"] == cats["mini_fridge"]
    assert ai["function_claim"] == "not_assessed"

    # AI 結果不會自動寫入商品：賣家自行決定套用或修改
    item = client.get(f"/api/items/{iid}", headers=H["seller"]).json()
    assert item["brand"] == "" and item["seller_condition"] == 4
    r = client.patch(f"/api/seller/items/{iid}", headers=H["seller"],
                     json={"brand": "聲寶", "model_number": "SR-B10", "seller_condition": 3})
    assert r.status_code == 200 and r.json()["brand"] == "聲寶" and r.json()["model_number"] == "SR-B10"


def test_claude_vision_failure_returns_502(client, H, monkeypatch):
    iid = _create_listing(client, H["seller"], title="失敗測試")

    class Boom:
        def analyze(self, *a):
            raise RuntimeError("no credentials")
    monkeypatch.setattr(seller_router, "get_vision_provider", lambda: Boom())
    r = client.post(f"/api/seller/items/{iid}/ai/analyze", headers=H["seller"])
    assert r.status_code == 502 and "手動填寫" in r.json()["detail"]


# ---------- 3-3 描述生成 ----------

def test_template_description_is_demo_and_editable(client, H):
    iid = _create_listing(client, H["seller"], title="檯扇")
    client.patch(f"/api/seller/items/{iid}", headers=H["seller"], json={"brand": "大同", "model_number": "TF-12"})
    d = client.post(f"/api/seller/items/{iid}/ai/describe", headers=H["seller"]).json()
    assert d["is_demo"] is True and d["provider"] == "template"
    assert "大同 TF-12" in d["text"] and "品牌：大同" in d["facts"]
    assert d["item"]["description_source"] == "template" and d["item"]["description_confirmed"] is False
    # 原文送回不改來源；改寫後標示為手動
    same = client.patch(f"/api/seller/items/{iid}", headers=H["seller"], json={"description": d["text"]}).json()
    assert same["description_source"] == "template"
    edited = client.patch(f"/api/seller/items/{iid}", headers=H["seller"], json={"description": d["text"] + "附遙控器。"}).json()
    assert edited["description_source"] == "manual"


# ---------- 3-4 建議價 ----------

def test_price_suggestion_rule_based(client, H):
    r = client.post("/api/admin/categories", json={"name": "書桌燈", "slug": "price_lamp", "is_electric": True,
                                                   "section": "daily", "reference_price": 1000, "sort": 30}, headers=H["admin"])
    assert r.status_code == 200, r.text
    iid = _create_listing(client, H["seller"], title="燈", slug="price_lamp", price=500)
    client.patch(f"/api/seller/items/{iid}", headers=H["seller"], json={"seller_condition": 4, "usage_period": "gt2"})
    s = client.get(f"/api/seller/price-suggestion?item_id={iid}", headers=H["seller"]).json()
    # 平台無同類成交 → 使用 Admin 參考價 1000 × 1.0（4 星）× 0.9（2 年以上）
    assert s["source"] == "admin_reference" and s["base"] == 1000
    assert s["price"] == 900 and s["low"] == 760 and s["high"] == 1040
    assert s["is_ai"] is False and "非 AI" in s["disclaimer"] and len(s["steps"]) == 3

    client.patch(f"/api/seller/items/{iid}", headers=H["seller"], json={"seller_condition": 5, "usage_period": "lt1"})
    s = client.get(f"/api/seller/price-suggestion?item_id={iid}", headers=H["seller"]).json()
    assert s["price"] == 1210  # 1000 × 1.15 × 1.05 = 1207.5 → 1210

    # 沒有資料、也沒有參考價 → 不給數字
    cats = {c["slug"]: c["id"] for c in client.get("/api/categories").json()}
    s = client.get(f"/api/seller/price-suggestion?category_id={cats['bedding']}", headers=H["seller"]).json()
    assert s["price"] is None and s["source"] is None and "暫不提供" in s["basis"]
    # 只能查自己的商品
    assert client.get(f"/api/seller/price-suggestion?item_id={iid}", headers=H["buyer2"]).status_code == 404


# ---------- 3-5 AR 測量 ----------

def test_ar_measurement_recorded_and_editable(client, H):
    iid = _create_listing(client, H["seller"], title="AR 測試")
    # 已用手動輸入時不能直接寫入 AR 數值（兩種方式不混用），要先切換
    assert client.post(f"/api/seller/items/{iid}/ar-measurement", headers=H["seller"],
                       json={"length_cm": 31, "width_cm": 28, "height_cm": 45}).status_code == 409
    r = client.put(f"/api/seller/items/{iid}/dimensions/method", headers=H["seller"], json={"method": "mobile_ar"})
    assert r.json()["dims"]["length"] is None and r.json()["dims"]["status"] == "not_measured"
    r = client.post(f"/api/seller/items/{iid}/ar-measurement", headers=H["seller"],
                    json={"length_cm": 31.24, "width_cm": 28.0, "height_cm": 45.66, "device": "test-agent"})
    assert r.status_code == 200, r.text
    d = r.json()["dims"]
    assert (d["length"], d["width"], d["height"], d["source"], d["method"], d["status"]) == \
        (31.2, 28.0, 45.7, "mobile_ar", "mobile_ar", "completed") and d["measured_at"]
    # 不合理的值會被拒絕（不寫入）
    assert client.post(f"/api/seller/items/{iid}/ar-measurement", headers=H["seller"],
                       json={"length_cm": 900, "width_cm": 1, "height_cm": 1}).status_code == 422
    assert client.post(f"/api/seller/items/{iid}/ar-measurement", headers=H["seller"],
                       json={"length_cm": 0, "width_cm": 1, "height_cm": 1}).status_code == 422
    # 選擇手機 AR 時不能再用手動修改 AR 數值
    assert client.patch(f"/api/seller/items/{iid}", headers=H["seller"],
                        json={"length_cm": 32, "width_cm": 28, "height_cm": 45.7}).status_code == 409

    # 送出後，工作人員可看到 AR 原始值作參考；一般買家看不到
    client.post(f"/api/seller/items/{iid}/ai/describe", headers=H["seller"])
    client.patch(f"/api/seller/items/{iid}", headers=H["seller"], json={"description_confirmed": True})
    assert publish(client, iid, H["seller"]).status_code == 200
    staff_view = client.get(f"/api/items/{iid}", headers=H["staff"]).json()
    assert staff_view["ai_reference"]["ar"]["length_cm"] == 31.2
    assert staff_view["ai_reference"]["ar"]["provider"] == "webxr-hit-test"
    assert "ai_reference" not in client.get(f"/api/items/{iid}", headers=H["seller"]).json()


# ---------- 服務狀態 ----------

def test_ai_status_reports_demo(client, H):
    s = client.get("/api/admin/ai/status", headers=H["admin"]).json()
    assert s["provider"] == "demo" and s["features"]["description"] == "demo-template"
    assert s["features"]["pricing"] == "rule-based"
    assert "ANTHROPIC" not in str(s.get("credential_source") or "") or s["credential_source"] in (
        "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
    v = client.post("/api/admin/ai/verify", headers=H["admin"]).json()
    assert v["ok"] is False and v["provider"] == "demo"
    assert client.get("/api/admin/ai/status", headers=H["seller"]).status_code == 403


def test_ai_verify_reports_failure_without_network(monkeypatch):
    class NoCred:
        def __init__(self, *a, **kw):
            raise anthropic.AnthropicError("Could not resolve authentication method")
    monkeypatch.setattr(ai_status, "AI_PROVIDER", "claude")
    monkeypatch.setattr(anthropic, "Anthropic", NoCred)
    v = ai_status.verify()
    assert v["ok"] is False and v["provider"] == "claude"


# ---------- 既有資料庫升級 ----------

def test_items_brand_columns_added_on_upgrade(monkeypatch):
    db_file = Path(tempfile.mkdtemp(prefix="dx_p3_")) / "old.db"
    eng = make_engine(f"sqlite:///{db_file.as_posix()}")
    Base.metadata.create_all(eng)
    with eng.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE items DROP COLUMN brand")
        conn.exec_driver_sql("ALTER TABLE items DROP COLUMN model_number")
    monkeypatch.setattr(seed, "engine", eng)
    monkeypatch.setattr(seed, "SessionLocal", sessionmaker(bind=eng, autoflush=False, expire_on_commit=False))
    seed.init_db(seed_demo=False)
    seed.init_db(seed_demo=False)
    with eng.connect() as conn:
        cols = {r[1] for r in conn.execute(text("PRAGMA table_info(items)"))}
    assert {"brand", "model_number"} <= cols
    eng.dispose()


def test_price_suggestion_from_original_price(client, H):
    iid = _create_listing(client, H["seller"], title="原價電風扇", slug="fan", price=500)
    item = client.patch(f"/api/seller/items/{iid}", headers=H["seller"],
                        json={"original_price": 1990, "usage_period": "1to2", "description_confirmed": True}).json()
    assert item["original_price"] == 1990
    assert item["description_confirmed"] is True  # 原價不影響描述，不需重新確認
    s = client.get(f"/api/seller/price-suggestion?item_id={iid}", headers=H["seller"]).json()
    # 原價 1990 × 1.0（外觀 4 星）× 0.65（1–2 年）= 1293.5 → 1290
    assert s["source"] == "seller_original" and s["base"] == 1990
    assert s["price"] == 1290 and s["low"] == 1100 and s["high"] == 1480
    assert s["is_ai"] is False and len(s["steps"]) == 3

    # 5 星 × 1.1 × 0.8（一年內）= 1751.2 → 1750；範圍上限 2010 超過原價 → 1990
    client.patch(f"/api/seller/items/{iid}", headers=H["seller"], json={"seller_condition": 5, "usage_period": "lt1"})
    s = client.get(f"/api/seller/price-suggestion?item_id={iid}", headers=H["seller"]).json()
    assert s["price"] == 1750 and s["high"] == 1990

    # 1 星 × 0.6 × 0.35（2 年以上）= 417.9 → 420
    client.patch(f"/api/seller/items/{iid}", headers=H["seller"], json={"seller_condition": 1, "usage_period": "gt2"})
    assert client.get(f"/api/seller/price-suggestion?item_id={iid}", headers=H["seller"]).json()["price"] == 420

    # 清除原價 → 回到原本的平台行情算法
    client.patch(f"/api/seller/items/{iid}", headers=H["seller"], json={"original_price": None})
    s = client.get(f"/api/seller/price-suggestion?item_id={iid}", headers=H["seller"]).json()
    assert s["source"] != "seller_original"

    # 原價不公開給買家；不合理的金額會被拒絕
    assert "original_price" not in client.get(f"/api/items/{iid}", headers=H["buyer2"]).json()
    assert client.patch(f"/api/seller/items/{iid}", headers=H["seller"], json={"original_price": 0}).status_code == 422
