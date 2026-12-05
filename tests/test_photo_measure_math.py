"""參考物拍照測量的前端計算（frontend/js/photo_measure_math.js），以 quickjs 直接執行前端程式碼。

前端計算給使用者即時看；使用者確認後，後端（backend/services/photo_measure.py）用同樣的點位重算驗證。
這裡用同一批輸入（含會被拒絕的情況）同時跑兩邊，確認數值與錯誤訊息一致，
避免「畫面上顯示的數字」和「後端接受的數字」不同。
"""
import itertools
import json
import random
import re
from pathlib import Path

import pytest

from backend.services import photo_measure as pm
from test_photo_measure import camera, ref_corners

quickjs = pytest.importorskip("quickjs")

SRC = Path(__file__).resolve().parent.parent / "frontend" / "js" / "photo_measure_math.js"
W, H = 1600, 1200


@pytest.fixture(scope="module")
def js():
    ctx = quickjs.Context()
    ctx.eval(re.sub(r"^export ", "", SRC.read_text(encoding="utf-8"), flags=re.M))
    return lambda expr: json.loads(ctx.eval(f"JSON.stringify({expr})"))


def run_js(js, corners, ref, p1, p2, source="manual"):
    return js(f"tryEvaluate({json.dumps(corners)}, {json.dumps(ref)}, {json.dumps(p1)}, {json.dumps(p2)}, {W}, {H}, {json.dumps(source)})")


def run_py(corners, ref, p1, p2, source="manual"):
    try:
        return {"ok": True, **pm.evaluate(corners, ref, p1, p2, W, H, source)}
    except pm.MeasureError as e:
        return {"ok": False, "error": str(e)}


def cases():
    """各種參考物、角度、距離、量測方向，以及一些點選位置隨機偏移（模擬手點不準）的情況。"""
    rng = random.Random(20261205)  # 固定種子：每次測試輸入相同
    sizes = {"a4": (29.7, 21.0), "card": (8.56, 5.398)}
    out = []
    for ref, (yaw, pitch), dist, length in itertools.product(
            sizes, [(0, 0), (20, 0), (-15, 12), (8, -20), (35, 10)], [100, 180, 320], [20, 45, 90, 140]):
        cam = camera(yaw, pitch, dist=dist)
        corners = [list(c) for c in ref_corners(cam, *sizes[ref])]
        ang = rng.uniform(0, 3.14159)
        x0, y0 = -0.4 * length, -0.3 * length
        import math
        p1 = list(cam(x0, y0))
        p2 = list(cam(x0 + length * math.cos(ang), y0 + length * math.sin(ang)))
        p2 = [p2[0] + rng.uniform(-3, 3), p2[1] + rng.uniform(-3, 3)]
        out.append((ref, corners, p1, p2))
    return out


ALL = cases()


def test_js_and_python_agree_on_every_case(js):
    accepted = rejected = 0
    for (ref, corners, p1, p2), source in itertools.product(ALL, ["manual", "auto"]):
        a, b = run_js(js, corners, ref, p1, p2, source), run_py(corners, ref, p1, p2, source)
        assert a["ok"] == b["ok"], (ref, corners, p1, p2, a, b)
        if a["ok"]:
            accepted += 1
            assert a["cm"] == pytest.approx(b["cm"], abs=0.1)
            assert a["error_cm"] == pytest.approx(b["error_cm"], abs=0.1)
            # 後端接受的容許差距：max(0.3 cm, 1%)
            assert abs(a["cm"] - b["cm"]) <= max(0.3, 0.01 * b["cm"])
        else:
            rejected += 1
            assert a["error"] == b["error"], (a, b)
    # 測資必須同時涵蓋「可以量」與「應該拒絕」兩種情況，比對才有意義
    assert accepted > 50 and rejected > 50, (accepted, rejected)


def test_rejection_messages_match(js):
    cam = camera(dist=100)
    card = [list(c) for c in ref_corners(cam, 8.56, 5.398)]
    a4 = [list(c) for c in ref_corners(camera(), 29.7, 21.0)]
    bad = [
        ("card", card, list(cam(-35, 0)), list(cam(35, 0))),                       # 超過倍數
        ("card", [list(c) for c in ref_corners(camera(dist=400), 8.56, 5.398)], [100, 100], [900, 100]),  # 太小
        ("card", [card[0], card[2], card[1], card[3]], [100, 100], [500, 100]),   # 順序錯
        ("a4", [[100, 100], [900, 100], [600, 400], [400, 400]], [100, 500], [900, 500]),  # 太斜
        ("a4", a4, [5, 5], [5, 5]),                                                 # 端點太近
        ("a4", a4, [-5, 5], [500, 5]),                                              # 端點超出
        ("coin", a4, [100, 100], [500, 100]),                                       # 不支援
        ("marker18", a4, [100, 100], [500, 100]),                                   # 校正標記已停用
        ("a4", [[c[0] + 3000, c[1]] for c in a4], [100, 100], [500, 100]),          # 角超出
    ]
    for ref, corners, p1, p2 in bad:
        a, b = run_js(js, corners, ref, p1, p2), run_py(corners, ref, p1, p2)
        assert a["ok"] is False and b["ok"] is False and a["error"] == b["error"], (ref, a, b)


def test_constants_match_backend(js):
    assert js("REFERENCES") == {k: list(v) for k, v in pm.REFERENCES.items()}
    assert js("REFERENCE_LABEL") == pm.REFERENCE_LABEL
    assert js("[MIN_REF_SIDE_PX, CORNER_SIGMA_PX, POINT_SIGMA_PX, MAX_REL_ERROR, MAX_SKEW_RATIO, COVERAGE_K]") == \
        [pm.MIN_REF_SIDE_PX, pm.CORNER_SIGMA_PX, pm.POINT_SIGMA_PX, pm.MAX_REL_ERROR, pm.MAX_SKEW_RATIO, pm.COVERAGE_K]


def test_order_corners(js):
    tl, tr, br, bl = [100, 120], [520, 90], [560, 400], [80, 430]
    for perm in itertools.permutations([tl, tr, br, bl]):
        assert js(f"orderCorners({json.dumps(list(perm))})") == [tl, tr, br, bl]


def test_to_plane_maps_reference_corners(js):
    cam = camera(15, -10)
    corners = [list(c) for c in ref_corners(cam, 29.7, 21.0)]
    got = js(f"{json.dumps(corners)}.map((p) => toPlane({json.dumps(corners)}, 'a4', p))")
    for (x, y), (ex, ey) in zip(got, [(0, 0), (29.7, 0), (29.7, 21.0), (0, 21.0)]):
        assert x == pytest.approx(ex, abs=1e-6) and y == pytest.approx(ey, abs=1e-6)


@pytest.fixture(scope="module")
def detect_js():
    """marker_detect.js 中不需要 OpenCV 的幾何函式（rectAspect）。"""
    ctx = quickjs.Context()
    # 兩個檔案有同名的頂層函式，各自包在獨立範圍執行，只把需要的函式掛到 globalThis
    math_src = re.sub(r"^export ", "", SRC.read_text(encoding="utf-8"), flags=re.M)
    ctx.eval(f"(() => {{ {math_src}\n Object.assign(globalThis, {{ orderCorners, homography, applyH }}); }})()")
    src = (SRC.parent / "marker_detect.js").read_text(encoding="utf-8")
    src = re.sub(r"^import .*$", "", src, flags=re.M)
    src = re.sub(r"^export ", "", src, flags=re.M)
    ctx.eval(f"(() => {{ {src}\n globalThis.rectAspect = rectAspect; }})()")
    return lambda expr: json.loads(ctx.eval(f"JSON.stringify({expr})"))


def test_rect_aspect_recovers_true_ratio_under_perspective(detect_js):
    """照片中的四邊形長寬比受透視影響；rectAspect 要還原實際比例，才能分辨 A4、卡片與其他長方形（例如箱子）。"""
    import math
    for (w, h), target in [((29.7, 21.0), 29.7 / 21.0), ((8.56, 5.398), 8.56 / 5.398), ((40, 30), 4 / 3)]:
        for yaw, pitch in [(0, 0), (25, 0), (0, 30), (-20, 15), (35, -10)]:
            cam = camera(yaw, pitch, dist=max(w, h) * 4)
            q = [list(c) for c in ref_corners(cam, w, h)]
            got = detect_js(f"rectAspect({json.dumps(q)}, {W}, {H}, {target})")
            # 單一方向傾斜時焦距無法確定，以手機常見焦距範圍試算，允許 3% 誤差
            assert got == pytest.approx(max(w, h) / min(w, h), rel=0.03), (w, h, yaw, pitch, got)
    # 箱子（4:3）不會被當成 A4（1.414）或卡片（1.586）：還原後的比例差距超過容許範圍（A4 4%、卡片 6%）
    cam = camera(30, 10, dist=200)
    box = [list(c) for c in ref_corners(cam, 40, 30)]
    for target in (29.7 / 21.0, 8.56 / 5.398):
        got = detect_js(f"rectAspect({json.dumps(box)}, {W}, {H}, {target})")
        assert abs(got / target - 1) > (0.04 if target < 1.5 else 0.06), (target, got)


def test_auto_corners_have_smaller_error_except_card(js):
    """自動辨識的角點不確定度較小（1.0 px）；卡片不自動辨識，傳 auto 也以手動（1.5 px）計算。"""
    for ref, size, dist in (("a4", (29.7, 21.0), 200), ("card", (8.56, 5.398), 60)):
        cam = camera(10, 5, dist=dist)
        corners = [list(c) for c in ref_corners(cam, *size)]
        p1, p2 = list(cam(-10, 12)), list(cam(20, 12))
        a, m = run_py(corners, ref, p1, p2, "auto"), run_py(corners, ref, p1, p2, "manual")
        assert a["ok"] and m["ok"]
        assert (a["error_cm"] < m["error_cm"]) if ref != "card" else (a["error_cm"] == m["error_cm"])
        assert run_js(js, corners, ref, p1, p2, "auto") == a


def test_confidence_hint_levels(js):
    assert js("confidenceHint(60, 1.2).level") == "good"
    assert js("confidenceHint(60, 3).level") == "fair"
    assert js("confidenceHint(60, 7).level") == "poor"
    assert "±3 cm" in js("confidenceHint(60, 3).text")
