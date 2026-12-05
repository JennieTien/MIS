"""參考物拍照測量（第 1 階段：後端計算與 API）。

計算測試用「已知真實尺寸的平面，經過模擬相機的透視投影」產生照片座標，
確認換算回來的長度正確、誤差估計合理、不可靠的情況會被拒絕。
API 測試確認只有通過後端重新計算的結果才會存成正式尺寸，且照片不公開。
"""
import io
import json
import math

import pytest
from PIL import Image

from backend.config import MEASURE_DIR, UPLOAD_DIR
from backend.services import photo_measure as pm
from conftest import login, png_bytes, publish
from test_dimensions import _bare_listing, _confirm_desc, _dims, AR


# ---------- 模擬相機：把參考物平面上的點（cm）投影成照片像素 ----------
def camera(yaw_deg=0.0, pitch_deg=0.0, dist=200.0, f=1500.0, cx=800.0, cy=600.0, shift=(0.0, 0.0)):
    """針孔相機看著 z=0 平面（單位 cm），可以左右、上下傾斜。回傳 project(x, y) → (u, v)。"""
    yw, pt = math.radians(yaw_deg), math.radians(pitch_deg)
    # 平面座標 → 相機座標：先繞 y 軸（左右）再繞 x 軸（上下），再往前推 dist
    def project(x, y):
        x, y = x + shift[0], y + shift[1]
        x1, z1 = x * math.cos(yw), x * math.sin(yw)
        y2 = y * math.cos(pt) - z1 * math.sin(pt)
        z2 = y * math.sin(pt) + z1 * math.cos(pt) + dist
        return (cx + f * x1 / z2, cy + f * y2 / z2)
    return project


def ref_corners(project, w, h, x0=0.0, y0=0.0):
    return [project(x0, y0), project(x0 + w, y0), project(x0 + w, y0 + h), project(x0, y0 + h)]


@pytest.mark.parametrize("ref,w,h", [("a4", 29.7, 21.0), ("card", 8.56, 5.398)])
@pytest.mark.parametrize("yaw,pitch", [(0, 0), (25, 0), (-20, 15), (10, -25)])
def test_measure_recovers_true_length(ref, w, h, yaw, pitch):
    """參考物與被測邊在同一平面：不同參考物、不同拍攝角度都能還原真實長度（容許 0.1 cm 的數值誤差）。"""
    project = camera(yaw, pitch, dist=100 if ref == "card" else 200)  # 卡片很小，要靠近拍
    corners = ref_corners(project, w, h)
    true_len = 45.0 if ref == "card" else 70.0
    x0, y0 = -0.4 * true_len, -0.3 * true_len
    p1, p2 = project(x0, y0), project(x0 + true_len * 0.8, y0 + true_len * 0.6)  # 斜向的一段，長度 true_len
    r = pm.evaluate(corners, ref, p1, p2, 1600, 1200)
    assert r["cm"] == pytest.approx(true_len, abs=0.1)
    assert 0.1 <= r["error_cm"] < 0.15 * true_len


def test_rectangle_orientation_follows_long_side():
    """A4 直放或橫放都能正確對應長邊 29.7 cm。"""
    project = camera(5, 5)
    landscape = ref_corners(project, 29.7, 21.0)
    portrait = ref_corners(project, 21.0, 29.7)
    for corners in (landscape, portrait):
        assert pm.evaluate(corners, "a4", project(0, 50), project(60, 50), 1600, 1200)["cm"] == pytest.approx(60, abs=0.1)


def test_pixels_are_not_centimetres():
    """同樣的實際長度，站遠一點拍（像素變少）結果仍相同：換算靠參考物，不是把像素當公分。"""
    near, far = camera(dist=150), camera(dist=300)
    a = pm.evaluate(ref_corners(near, 29.7, 21.0), "a4", near(-40, 10), near(40, 10), 1600, 1200)
    b = pm.evaluate(ref_corners(far, 29.7, 21.0), "a4", far(-40, 10), far(40, 10), 1600, 1200)
    assert a["cm"] == pytest.approx(80, abs=0.1) and b["cm"] == pytest.approx(80, abs=0.1)
    assert b["error_cm"] > a["error_cm"]  # 遠拍時參考物較小，估計誤差較大


def test_error_grows_with_extrapolation():
    project = camera(10, 5)
    corners = ref_corners(project, 29.7, 21.0)
    short = pm.evaluate(corners, "a4", project(-10, 15), project(10, 15), 1600, 1200)
    long_ = pm.evaluate(corners, "a4", project(-60, 15), project(60, 15), 1600, 1200)
    assert long_["error_cm"] > short["error_cm"]


def test_rejects_unreliable_measurements():
    project = camera(dist=100)
    corners = ref_corners(project, 8.56, 5.398)
    with pytest.raises(pm.MeasureError, match="倍"):  # 卡片只能量到約 8 倍（68 cm）
        pm.evaluate(corners, "card", project(-35, 0), project(35, 0), 1600, 1200)
    tiny = ref_corners(camera(dist=400), 8.56, 5.398)   # 卡片短邊只有約 20 px
    with pytest.raises(pm.MeasureError, match="太小"):
        pm.evaluate(tiny, "card", tiny[0], tiny[2], 1600, 1200)
    with pytest.raises(pm.MeasureError, match="順序|凸"):
        pm.evaluate([corners[0], corners[2], corners[1], corners[3]], "card", project(0, 0), project(30, 0), 1600, 1200)
    with pytest.raises(pm.MeasureError, match="超出"):
        pm.evaluate([(c[0] + 2000, c[1]) for c in corners], "card", project(0, 0), project(30, 0), 1600, 1200)
    with pytest.raises(pm.MeasureError, match="太斜"):
        pm.evaluate([(100, 100), (900, 100), (600, 400), (400, 400)], "a4",  # 上邊 800 px、下邊 200 px
                    (100, 500), (900, 500), 1600, 1200)
    with pytest.raises(pm.MeasureError, match="太近"):
        pm.evaluate(ref_corners(project, 29.7, 21.0), "a4", project(5, 5), project(5.05, 5), 1600, 1200)
    with pytest.raises(pm.MeasureError, match="不支援"):
        pm.evaluate(corners, "coin", project(0, 0), project(30, 0), 1600, 1200)
    with pytest.raises(pm.MeasureError, match="不支援"):   # 列印校正標記已停用
        pm.evaluate(corners, "marker18", project(0, 0), project(30, 0), 1600, 1200)


# ---------- API ----------
def _jpeg(w=1600, h=1200):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 190, 170)).save(buf, "JPEG")
    return buf.getvalue()


def _payload(front=None, side=None, reference="a4", tweak=None):
    """正面照量寬、高；側面照量長。數值由同一套計算產生（模擬前端顯示給使用者的值）。"""
    front, side = front or camera(8, 4), side or camera(-12, 6)
    fc, sc = ref_corners(front, 29.7, 21.0), ref_corners(side, 29.7, 21.0)
    sides = {
        "width": {"photo": 0, "points": [front(-10, 40), front(50, 40)]},    # 60 cm
        "height": {"photo": 0, "points": [front(-10, -5), front(-10, 40)]},  # 45 cm
        "length": {"photo": 1, "points": [side(-5, 30), side(35, 30)]},      # 40 cm
    }
    corners = [fc, sc]
    for k, s in sides.items():
        s["cm"] = pm.evaluate(corners[s["photo"]], reference, *s["points"], 1600, 1200)["cm"]
    data = {"reference": reference, "device": "pytest",
            "photos": [{"width": 1600, "height": 1200, "corners": fc, "corner_source": "auto"},
                       {"width": 1600, "height": 1200, "corners": sc, "corner_source": "manual"}],
            "sides": sides}
    if tweak:
        tweak(data)
    return data


def _post(client, h, iid, data, n_files=None, size=(1600, 1200)):
    files = [("files", (f"m{i}.jpg", _jpeg(*size), "image/jpeg")) for i in range(n_files or len(data["photos"]))]
    return client.post(f"/api/seller/items/{iid}/photo-measurement", headers=h,
                       data={"payload": json.dumps(data)}, files=files)


def test_photo_measurement_saved_after_server_recomputes(client, H):
    h = H["seller"]
    iid = _bare_listing(client, h, title="拍照測量")
    client.put(f"/api/seller/items/{iid}/dimensions/method", headers=h, json={"method": "mobile_photo"})
    r = _post(client, h, iid, _payload())
    assert r.status_code == 200, r.text
    d = r.json()["dims"]
    assert (d["length"], d["width"], d["height"], d["method"], d["source"], d["status"]) == \
        (40.0, 60.0, 45.0, "mobile_photo", "mobile_photo", "completed") and d["measured_at"]
    pmr = r.json()["photo_measurement"]
    assert all(0.1 <= pmr[k]["error_cm"] < 10 for k in ("length", "width", "height"))
    # 照片存在非公開資料夾，不在公開的 uploads
    ref = None
    _confirm_desc(client, h, iid)
    publish(client, iid, h)
    ref = client.get(f"/api/items/{iid}", headers=H["staff"]).json()["ai_reference"]["photo"]
    assert ref["reference"] == "a4" and ref["sides"]["width"]["cm"] == 60.0 and len(ref["photos"]) == 2
    name = ref["photos"][0]["file"]
    assert (MEASURE_DIR / name).is_file() and not (UPLOAD_DIR / name).exists()
    url = ref["photos"][0]["url"]
    assert client.get(url, headers=h).status_code == 200            # 賣家本人
    assert client.get(url, headers=H["staff"]).status_code == 200   # 工作人員
    assert client.get(url, headers=H["buyer"]).status_code == 404   # 其他人看不到
    assert client.get(url).status_code == 401
    assert client.get(f"/uploads/{name}").status_code == 404
    assert client.get(url.replace(name, "../dorm_exchange.db"), headers=h).status_code == 404
    # 買家看到的商品資料沒有測量照片
    assert "ai_reference" not in client.get(f"/api/items/{iid}", headers=H["buyer"]).json()


def test_photo_measurement_rejects_mismatch_and_unreliable(client, H):
    h = H["seller"]
    iid = _bare_listing(client, h, title="拍照測量拒絕")
    client.put(f"/api/seller/items/{iid}/dimensions/method", headers=h, json={"method": "mobile_photo"})

    def wrong_cm(d):
        d["sides"]["width"]["cm"] = 75  # 畫面數值與點位算出的不同（例如被竄改）
    assert _post(client, h, iid, _payload(tweak=wrong_cm)).status_code == 422

    def one_photo(d):
        d["sides"]["length"]["photo"] = 0
        d["sides"]["length"]["points"] = d["sides"]["width"]["points"]
        d["photos"] = d["photos"][:1]
    r = _post(client, h, iid, _payload(tweak=one_photo))
    assert r.status_code == 400 and "不能只用一張照片" in r.text

    def missing_side(d):
        d["sides"].pop("height")
    assert _post(client, h, iid, _payload(tweak=missing_side)).status_code == 400

    def marker(d):  # 列印校正標記已停用：只接受 A4 與卡片
        d["reference"] = "marker18"
    assert _post(client, h, iid, _payload(tweak=marker)).status_code == 422

    def card_too_far(d):  # 用卡片量 60 cm 以上會超過可靠範圍
        d["reference"] = "card"
    r = _post(client, h, iid, _payload(tweak=card_too_far))
    assert r.status_code == 422
    assert _post(client, h, iid, _payload(), size=(1280, 960)).status_code == 400   # 照片尺寸與點位不符
    assert _post(client, h, iid, _payload(), n_files=1).status_code == 400           # 照片數量不符
    bad = client.post(f"/api/seller/items/{iid}/photo-measurement", headers=h, data={"payload": "{not json"},
                      files=[("files", ("a.jpg", _jpeg(), "image/jpeg"))])
    assert bad.status_code == 422
    d = _dims(client, h, iid)
    assert d["status"] == "not_measured" and d["length"] is None   # 全部被拒，沒有留下任何數值


def test_camera_methods_replace_only_after_confirm_and_manual_is_exclusive(client, H):
    h = H["seller"]
    iid = _bare_listing(client, h, title="相機方式切換")
    client.put(f"/api/seller/items/{iid}/dimensions/method", headers=h, json={"method": "mobile_ar"})
    client.post(f"/api/seller/items/{iid}/ar-measurement", headers=h, json=AR)
    # 在測量頁改選拍照測量：還沒確認新結果前，原本的 AR 結果不被清除
    d = client.put(f"/api/seller/items/{iid}/dimensions/method", headers=h, json={"method": "mobile_photo"}).json()["dims"]
    assert d["method"] == "mobile_ar" and d["length"] == 61.2
    # 確認新的拍照結果後才取代
    d = _post(client, h, iid, _payload()).json()["dims"]
    assert (d["method"], d["length"], d["width"]) == ("mobile_photo", 40.0, 60.0)
    # 手動輸入與手機相機互斥
    assert client.put(f"/api/seller/items/{iid}/dimensions/manual", headers=h,
                      json={"length_cm": 1, "width_cm": 1, "height_cm": 1}).status_code == 409
    d = client.put(f"/api/seller/items/{iid}/dimensions/method", headers=h, json={"method": "manual"}).json()["dims"]
    assert d["length"] is None and d["method"] == "manual"
    assert _post(client, h, iid, _payload()).status_code == 409
    # 回報相機測量失敗只限手機相機方式
    assert client.post(f"/api/seller/items/{iid}/ar-measurement/failed", headers=h,
                       json={"reason": "no_reference"}).status_code == 409


def test_photo_measurement_only_by_owner_on_draft(client, H):
    h = H["seller"]
    iid = _bare_listing(client, h, title="拍照測量權限")
    other = login(client, "photo.other@g.nccu.edu.tw")
    assert _post(client, other, iid, _payload()).status_code in (403, 404)
    assert _post(client, H["buyer"], iid, _payload()).status_code in (403, 404)
    assert _post(client, h, iid, _payload()).status_code == 200
    _confirm_desc(client, h, iid)
    assert client.post(f"/api/seller/items/{iid}/submit", headers=h).status_code == 200
    assert _post(client, h, iid, _payload()).status_code == 409   # 送審後不能再改尺寸
