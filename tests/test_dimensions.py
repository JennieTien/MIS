"""商品尺寸：手動輸入與手機 AR 測量二選一（後端規則）。

AR 的實際量測只能在支援 WebXR 的手機上進行；這裡驗證後端只接受「使用者確認、三邊齊全」的結果，
測量失敗不會留下數值，切換方式不會混用舊資料。前端流程另由 qa/ui_qa.py 以模擬的 WebXR 裝置測試，
幾何計算由 tests/test_ar_math.py 以 quickjs 執行前端程式碼測試。
"""
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from backend.database import SessionLocal
from backend.models import Item
from conftest import png_bytes, publish
from test_flows import _create_listing


def _bare_listing(client, h, title="尺寸測試"):
    """其他欄位都填好、只差尺寸的草稿。"""
    cats = {c["slug"]: c["id"] for c in client.get("/api/categories").json()}
    iid = client.post("/api/seller/items", json={"listing_type": "sell"}, headers=h).json()["id"]
    r = client.patch(f"/api/seller/items/{iid}", headers=h, json={
        "title": title, "category_id": cats["fan"], "price": 200, "seller_condition": 4, "usage_period": "1to2",
        "has_manual": True, "accessories": "full", "function_status": "normal"})
    assert r.status_code == 200, r.text
    client.post(f"/api/seller/items/{iid}/photos", headers=h, files={"file": ("a.png", png_bytes(), "image/png")},
                data={"kind": "photo"})
    client.post(f"/api/seller/items/{iid}/ai/describe", headers=h)
    return iid


def _confirm_desc(client, h, iid):
    client.patch(f"/api/seller/items/{iid}", headers=h, json={"description_confirmed": True})


def _dims(client, h, iid):
    return client.get(f"/api/items/{iid}", headers=h).json()["dims"]


AR = {"length_cm": 61.24, "width_cm": 40.0, "height_cm": 29.96, "device": "test-device",
      "sides": {"length": {"method": "hit-test", "points": [[0, 0, -1], [0.6124, 0, -1]]},
                "width": {"method": "hit-test", "points": [[0, 0, -1], [0, 0, -1.4]]},
                "height": {"method": "vertical-ray", "points": [[0, 0, -1], [0, 0.2996, -1]]}}}


def test_manual_complete_dims_can_be_submitted(client, H):
    h = H["seller"]
    iid = _bare_listing(client, h)
    r = client.put(f"/api/seller/items/{iid}/dimensions/method", headers=h, json={"method": "manual"})
    assert r.json()["dims"]["method"] == "manual" and r.json()["dims"]["status"] == "not_measured"
    r = client.put(f"/api/seller/items/{iid}/dimensions/manual", headers=h,
                   json={"length_cm": 60, "width_cm": 40, "height_cm": 30})
    assert r.status_code == 200, r.text
    d = r.json()["dims"]
    assert (d["length"], d["width"], d["height"], d["method"], d["status"], d["measured_at"]) == \
        (60, 40, 30, "manual", "completed", None)
    _confirm_desc(client, h, iid)
    assert client.post(f"/api/seller/items/{iid}/submit", headers=h).status_code == 200


def test_missing_dimension_blocks_submit(client, H):
    h = H["seller"]
    iid = _bare_listing(client, h)
    _confirm_desc(client, h, iid)
    r = client.post(f"/api/seller/items/{iid}/submit", headers=h)  # 還沒選測量方式
    assert r.status_code == 400 and "商品尺寸" in r.text
    # 缺任何一邊都不能存
    for missing in ("length_cm", "width_cm", "height_cm"):
        body = {"length_cm": 60, "width_cm": 40, "height_cm": 30}
        body.pop(missing)
        assert client.put(f"/api/seller/items/{iid}/dimensions/manual", headers=h, json=body).status_code == 422
        assert client.patch(f"/api/seller/items/{iid}", headers=h, json=body).status_code == 400
    assert _dims(client, h, iid)["status"] == "not_measured"
    assert client.post(f"/api/seller/items/{iid}/submit", headers=h).status_code == 400


@pytest.mark.parametrize("bad", [0, -5, "abc", "", None, 501, "NaN", "Infinity"])
def test_invalid_manual_values_rejected(client, H, bad):
    h = H["seller"]
    iid = _bare_listing(client, h, title=f"無效值 {bad}")
    r = client.put(f"/api/seller/items/{iid}/dimensions/manual", headers=h,
                   json={"length_cm": bad, "width_cm": 40, "height_cm": 30})
    assert r.status_code == 422, (bad, r.status_code, r.text)
    assert _dims(client, h, iid)["length"] is None


def test_ar_result_saved_only_when_confirmed_and_complete(client, H):
    h = H["seller"]
    iid = _bare_listing(client, h)
    client.put(f"/api/seller/items/{iid}/dimensions/method", headers=h, json={"method": "mobile_ar"})
    # 只量了兩邊：不完整，不接受
    partial = {k: v for k, v in AR.items() if k != "height_cm"}
    assert client.post(f"/api/seller/items/{iid}/ar-measurement", headers=h, json=partial).status_code == 422
    assert _dims(client, h, iid)["status"] == "not_measured"
    r = client.post(f"/api/seller/items/{iid}/ar-measurement", headers=h, json=AR)
    assert r.status_code == 200, r.text
    d = r.json()["dims"]
    assert (d["length"], d["width"], d["height"], d["method"], d["status"]) == (61.2, 40.0, 30.0, "mobile_ar", "completed")
    assert d["measured_at"]
    # 原始點位與量測方式留存，工作人員可以比對
    _confirm_desc(client, h, iid)
    publish(client, iid, h)
    ref = client.get(f"/api/items/{iid}", headers=H["staff"]).json()["ai_reference"]["ar"]
    assert ref["sides"]["height"]["method"] == "vertical-ray" and ref["length_cm"] == 61.2


def test_ar_from_phone_measurement_page_records_actual_method(client, H):
    """「使用手機測量」預設為參考物拍照（mobile_photo）；在測量頁改用 AR 時，記錄的方式要是 AR，不是拍照。"""
    h = H["seller"]
    iid = _bare_listing(client, h)
    client.put(f"/api/seller/items/{iid}/dimensions/method", headers=h, json={"method": "mobile_photo"})
    d = client.post(f"/api/seller/items/{iid}/ar-measurement", headers=h, json=AR).json()["dims"]
    assert (d["method"], d["source"], d["status"]) == ("mobile_ar", "mobile_ar", "completed")
    # 手動輸入狀態下不能直接寫入 AR 結果（前端會先詢問並切換方式）
    iid2 = _bare_listing(client, h)
    client.put(f"/api/seller/items/{iid2}/dimensions/manual", headers=h, json={"length_cm": 10, "width_cm": 10, "height_cm": 10})
    assert client.post(f"/api/seller/items/{iid2}/ar-measurement", headers=h, json=AR).status_code == 409


def test_ar_failure_never_stores_partial_values(client, H):
    h = H["seller"]
    iid = _bare_listing(client, h)
    # 沒有選擇手機測量時不能回報 AR 失敗
    assert client.post(f"/api/seller/items/{iid}/ar-measurement/failed", headers=h,
                       json={"reason": "tracking_lost"}).status_code == 409
    client.put(f"/api/seller/items/{iid}/dimensions/method", headers=h, json={"method": "mobile_ar"})
    r = client.post(f"/api/seller/items/{iid}/ar-measurement/failed", headers=h, json={"reason": "permission"})
    d = r.json()["dims"]
    assert d["status"] == "failed" and d["length"] is None and d["width"] is None and d["height"] is None
    _confirm_desc(client, h, iid)
    assert client.post(f"/api/seller/items/{iid}/submit", headers=h).status_code == 400
    # 失敗後重新量測成功；之後再失敗一次，已確認的尺寸保留
    client.post(f"/api/seller/items/{iid}/ar-measurement", headers=h, json=AR)
    r = client.post(f"/api/seller/items/{iid}/ar-measurement/failed", headers=h, json={"reason": "tracking_lost"})
    assert r.json()["dims"]["status"] == "completed" and r.json()["dims"]["length"] == 61.2


def test_switching_method_clears_old_values(client, H):
    h = H["seller"]
    iid = _bare_listing(client, h)
    client.put(f"/api/seller/items/{iid}/dimensions/method", headers=h, json={"method": "manual"})
    client.put(f"/api/seller/items/{iid}/dimensions/manual", headers=h, json={"length_cm": 60, "width_cm": 40, "height_cm": 30})
    # 手動 → 手機：手動數值清除，AR 端點才可用；手動端點被拒
    d = client.put(f"/api/seller/items/{iid}/dimensions/method", headers=h, json={"method": "mobile_ar"}).json()["dims"]
    assert (d["length"], d["width"], d["height"], d["status"], d["source"]) == (None, None, None, "not_measured", None)
    assert client.put(f"/api/seller/items/{iid}/dimensions/manual", headers=h,
                      json={"length_cm": 60, "width_cm": 40, "height_cm": 30}).status_code == 409
    client.post(f"/api/seller/items/{iid}/ar-measurement", headers=h, json=AR)
    # 手機 → 手動：AR 數值與測量時間清除
    d = client.put(f"/api/seller/items/{iid}/dimensions/method", headers=h, json={"method": "manual"}).json()["dims"]
    assert (d["length"], d["measured_at"], d["status"], d["method"]) == (None, None, "not_measured", "manual")
    assert client.post(f"/api/seller/items/{iid}/ar-measurement", headers=h, json=AR).status_code == 409
    # 選同一種方式不會清除資料
    client.put(f"/api/seller/items/{iid}/dimensions/manual", headers=h, json={"length_cm": 55, "width_cm": 35, "height_cm": 25})
    d = client.put(f"/api/seller/items/{iid}/dimensions/method", headers=h, json={"method": "manual"}).json()["dims"]
    assert d["length"] == 55 and d["status"] == "completed"


def test_detail_page_shows_dims_and_method(client, H):
    h = H["seller"]
    iid = _bare_listing(client, h, title="詳細頁尺寸")
    client.put(f"/api/seller/items/{iid}/dimensions/method", headers=h, json={"method": "mobile_ar"})
    client.post(f"/api/seller/items/{iid}/ar-measurement", headers=h, json=AR)
    _confirm_desc(client, h, iid)
    publish(client, iid, h)
    d = client.get(f"/api/items/{iid}", headers=H["buyer"]).json()["dims"]
    assert (d["length"], d["width"], d["height"], d["method"]) == (61.2, 40.0, 30.0, "mobile_ar")
    listed = next(x for x in client.get("/api/items?q=詳細頁尺寸").json() if x["id"] == iid)
    assert listed["dims"]["method"] == "mobile_ar"
    # 送審快照記錄測量方式，審核員看得到
    from conftest import reviewer_client
    rv = reviewer_client().get(f"/api/reviewer/items/{iid}").json()
    assert rv["reviews"][0]["snapshot"]["measurement_method"] == "mobile_ar"


def test_cannot_change_dims_after_submission(client, H):
    h = H["seller"]
    iid = _create_listing(client, h, title="送審後不能改尺寸")
    client.post(f"/api/seller/items/{iid}/ai/describe", headers=h)
    _confirm_desc(client, h, iid)
    assert client.post(f"/api/seller/items/{iid}/submit", headers=h).status_code == 200
    for path, body in ((f"/api/seller/items/{iid}/dimensions/method", {"method": "mobile_ar"}),
                       (f"/api/seller/items/{iid}/dimensions/manual", {"length_cm": 1, "width_cm": 1, "height_cm": 1})):
        assert client.put(path, headers=h, json=body).status_code == 409
    assert client.post(f"/api/seller/items/{iid}/ar-measurement", headers=h, json=AR).status_code == 409


def test_database_rejects_inconsistent_measurement(client, H):
    iid = _create_listing(client, H["seller"], title="資料庫限制")
    bad = [
        "UPDATE items SET height_cm = NULL WHERE id = :i",                       # completed 但缺一邊
        "UPDATE items SET measurement_status = 'not_measured' WHERE id = :i",    # 有數值但標示未測量
        "UPDATE items SET measurement_method = 'photo_ai' WHERE id = :i",        # 不存在的方式
        "UPDATE items SET measured_at = CURRENT_TIMESTAMP WHERE id = :i",        # 手動輸入不應有 AR 測量時間
    ]
    for sql in bad:
        with SessionLocal() as db, pytest.raises(IntegrityError):
            db.execute(text(sql), {"i": iid})
            db.commit()
    with SessionLocal() as db:
        it = db.scalar(select(Item).where(Item.id == iid))
        assert it.measurement_status == "completed" and it.height_cm == 110


def test_switch_between_ar_and_photo_before_completion(client, H):
    """支援 AR 的裝置三選一：尚未完成時可在 AR 測量與對準物測量之間切換；已完成的結果不因切換而改變或清除。"""
    h = H["seller"]
    iid = _bare_listing(client, h)
    put = lambda m: client.put(f"/api/seller/items/{iid}/dimensions/method", headers=h, json={"method": m}).json()["dims"]
    assert put("mobile_photo")["method"] == "mobile_photo"
    assert put("mobile_ar")["method"] == "mobile_ar"
    assert put("mobile_photo")["method"] == "mobile_photo"
    client.post(f"/api/seller/items/{iid}/ar-measurement", headers=h, json=AR)
    d = put("mobile_photo")
    assert (d["method"], d["status"], d["length"]) == ("mobile_ar", "completed", 61.2)
