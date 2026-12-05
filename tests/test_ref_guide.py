"""參考物定位框（frontend/js/ref_guide.js），以 quickjs 直接執行前端程式碼。

確認：定位框依實際尺寸的長寬比（A4 210 × 297 mm、卡片 85.6 × 53.98 mm）、放在可用畫面的左下角，
畫面 px → 照片比例座標 → 照片像素的換算與相機解析度、畫面縮放無關，以及對齊程度的判斷。
定位框只是擺放的視覺引導；量測一律使用照片中辨識到或使用者對準的參考物四角（見 test_photo_measure*.py）。
"""
import json
import re
from pathlib import Path

import pytest

quickjs = pytest.importorskip("quickjs")

JS = Path(__file__).resolve().parent.parent / "frontend" / "js"
A4, CARD = 21.0 / 29.7, 8.56 / 5.398


@pytest.fixture(scope="module")
def g():
    ctx = quickjs.Context()
    math_src = re.sub(r"^export ", "", (JS / "photo_measure_math.js").read_text(encoding="utf-8"), flags=re.M)
    ctx.eval(f"(() => {{ {math_src}\n globalThis.orderCorners = orderCorners; }})()")
    src = (JS / "ref_guide.js").read_text(encoding="utf-8")
    src = re.sub(r"^import .*$", "", src, flags=re.M)
    src = re.sub(r"^export ", "", src, flags=re.M)
    ctx.eval(f"(() => {{ {src}\n Object.assign(globalThis, {{ GUIDE_SPEC, guideAspect, placeGuide, toNorm, normToQuad, alignment, alignmentText }}); }})()")
    return lambda expr: json.loads(ctx.eval(f"JSON.stringify({expr})"))


def test_aspect_follows_real_size(g):
    assert g('guideAspect("a4", true)') == pytest.approx(A4)          # 直放：寬 210、高 297
    assert g('guideAspect("a4", false)') == pytest.approx(1 / A4)
    assert g('guideAspect("card", false)') == pytest.approx(CARD)     # 卡片預設橫放
    assert g('guideAspect("card", true)') == pytest.approx(1 / CARD)
    assert g('[GUIDE_SPEC.a4.portrait, GUIDE_SPEC.card.portrait]') == [True, False]


# 可用區域（畫面 px）：手機直向、手機橫向、電腦
AREAS = [{"x": 0, "y": 75, "w": 390, "h": 669}, {"x": 75, "y": 0, "w": 693, "h": 290}, {"x": 140, "y": 0, "w": 1000, "h": 560}]


@pytest.mark.parametrize("area", AREAS)
@pytest.mark.parametrize("ref,portrait", [("a4", True), ("a4", False), ("card", False), ("card", True)])
def test_guide_in_bottom_left_with_exact_ratio(g, area, ref, portrait):
    r = g(f'placeGuide({json.dumps(ref)}, {json.dumps(portrait)}, {json.dumps(area)})')
    want = (A4 if ref == "a4" else CARD) ** (1 if portrait == (ref == "a4") else -1)
    assert r["w"] / r["h"] == pytest.approx(want, rel=1e-9)
    m = 0.04 * min(area["w"], area["h"])
    assert r["x"] == pytest.approx(area["x"] + m)                                 # 靠左
    assert r["y"] + r["h"] == pytest.approx(area["y"] + area["h"] - m)            # 靠下
    assert r["x"] >= area["x"] and r["y"] >= area["y"]                              # 完全在可用區域內
    assert r["x"] + r["w"] <= area["x"] + area["w"] and r["y"] + r["h"] <= area["y"] + area["h"]
    assert r["w"] > 40 and r["h"] > 40                                              # 不會小到看不見


def test_screen_to_photo_coordinates_are_resolution_independent(g):
    """影片 1280×720 以 contain 顯示成 390×219.4（上下留黑邊）。定位框換算成照片比例座標後，
    不論照片存成 1280×720 或縮成 1600×900，對應的照片位置與長寬比都一致。"""
    content = {"x": 0, "y": 312.3, "w": 390, "h": 390 * 720 / 1280}
    area = {"x": 0, "y": content["y"], "w": 390, "h": content["h"]}
    rect = g(f'placeGuide("a4", true, {json.dumps(area)})')
    n = g(f'toNorm({json.dumps(rect)}, {json.dumps(content)})')
    for W, H in ((1280, 720), (1600, 900), (640, 360)):
        q = g(f'normToQuad({json.dumps(n)}, {W}, {H})')
        s = W / content["w"]
        assert q[0][0] == pytest.approx((rect["x"] - content["x"]) * s)
        assert q[0][1] == pytest.approx((rect["y"] - content["y"]) * s)
        w, h = q[1][0] - q[0][0], q[3][1] - q[0][1]
        assert w / h == pytest.approx(A4)   # 照片中的定位框仍是 A4 比例


def test_alignment_levels(g):
    guide = [[20, 300], [230, 300], [230, 597], [20, 597]]          # 直放 A4 框（210 × 297 px）
    exact = g(f'alignment({json.dumps(guide)}, {json.dumps(guide)})')
    assert exact == {"offset": 0, "level": "good", "rotated": False}
    # 角點順序打亂也能正確對應
    assert g(f'alignment({json.dumps([guide[2], guide[0], guide[3], guide[1]])}, {json.dumps(guide)})')["level"] == "good"
    # 輕微透視（紙稍微斜拍）：仍算對齊
    persp = [[26, 306], [226, 298], [236, 590], [16, 600]]
    assert g(f'alignment({json.dumps(persp)}, {json.dumps(guide)})')["level"] == "good"
    near = [[p[0] + 60, p[1] - 30] for p in guide]                   # 偏移約 18% 對角線
    assert g(f'alignment({json.dumps(near)}, {json.dumps(guide)})')["level"] == "near"
    far = [[p[0] + 400, p[1] - 200] for p in guide]
    assert g(f'alignment({json.dumps(far)}, {json.dumps(guide)})')["level"] == "off"
    # 紙橫放、框直放：判斷為方向不同
    land = [[20, 390], [317, 390], [317, 600], [20, 600]]
    a = g(f'alignment({json.dumps(land)}, {json.dumps(guide)})')
    assert a["rotated"] is True


def test_alignment_text(g):
    assert "已對齊" in g('alignmentText({level: "good", rotated: false}, "a4")')
    assert "直放／橫放" in g('alignmentText({level: "good", rotated: true}, "card")')
    assert "卡片" in g('alignmentText({level: "off", rotated: false}, "card")')
    assert "紙張" in g('alignmentText({level: "near", rotated: false}, "a4")')
