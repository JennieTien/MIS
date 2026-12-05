"""尺寸測量的計算（frontend/js/measure_math.js），以 quickjs 直接執行前端程式碼。

驗證手動輸入的驗證規則，以及 AR 測量用到的幾何計算：兩點距離、垂直射線法量高度、3D 點投影到螢幕。
這只證明計算正確；實際手機 AR 追蹤的準確度需要實機測試。
"""
import json
import math
import re
from pathlib import Path

import pytest

quickjs = pytest.importorskip("quickjs")

SRC = Path(__file__).resolve().parent.parent / "frontend" / "js" / "measure_math.js"


@pytest.fixture(scope="module")
def js():
    ctx = quickjs.Context()
    ctx.eval(re.sub(r"^export ", "", SRC.read_text(encoding="utf-8"), flags=re.M))
    return lambda expr: json.loads(ctx.eval(f"JSON.stringify({expr})"))


@pytest.mark.parametrize("raw,value", [("60", 60), (" 42.5 ", 42.5), ("30cm", 30), ("12.34", 12.3), ("0.5", 0.5), ("500", 500)])
def test_parse_dim_accepts_positive_numbers(js, raw, value):
    assert js(f"parseDim({json.dumps(raw)})") == {"value": value}


@pytest.mark.parametrize("raw,msg", [("", "請填寫"), ("   ", "請填寫"), ("0", "必須大於 0"), ("0.0", "必須大於 0"),
                                     ("-5", "必須大於 0"), ("abc", "請輸入數字"), ("1e3", "請輸入數字"), ("60x40", "請輸入數字"),
                                     ("501", "不可超過"), ("NaN", "請輸入數字")])
def test_parse_dim_rejects_invalid(js, raw, msg):
    r = js(f"parseDim({json.dumps(raw)})")
    assert "value" not in r and msg in r["error"]


def test_distance_between_hit_points(js):
    assert js("distanceCm({x:0,y:0,z:-1},{x:0.6,y:0,z:-1})") == 60
    assert js("distanceCm({x:0.1,y:0,z:-1},{x:0.4,y:0,z:-1.4})") == 50  # 3-4-5


def _look_at(origin, target):
    """產生 WebXR viewer transform（column-major），鏡頭從 origin 看向 target（-Z 為正前方，Y 軸向上）。"""
    f = [t - o for t, o in zip(target, origin)]
    n = math.sqrt(sum(v * v for v in f))
    f = [v / n for v in f]
    up = [0, 1, 0]
    r = [f[1] * up[2] - f[2] * up[1], f[2] * up[0] - f[0] * up[2], f[0] * up[1] - f[1] * up[0]]
    rn = math.sqrt(sum(v * v for v in r))
    r = [v / rn for v in r]
    u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]]
    back = [-v for v in f]
    return [*r, 0, *u, 0, *back, 0, *origin, 1]


@pytest.mark.parametrize("cam", [(0, 1.4, 0), (0.5, 1.2, 0.3), (-0.8, 0.6, 0.5)])
def test_vertical_ray_height(js, cam):
    """商品底部在 (0,0,-1)、最高處離地 0.45 m：從不同位置瞄準最高處，量到 45 cm。"""
    m = _look_at(cam, (0, 0.45, -1))
    h = js(f"(() => {{ const r = viewerRay({json.dumps(m)}); return verticalHeightCm({{x:0,y:0,z:-1}}, r.origin, r.dir); }})()")
    assert h == pytest.approx(45, abs=0.1)


def test_vertical_ray_rejects_bad_aim(js):
    # 鏡頭幾乎垂直往下看：視線與垂直線平行，無法計算
    m = _look_at((0, 1.4, -0.999), (0, 0, -1))
    assert js(f"(() => {{ const r = viewerRay({json.dumps(m)}); return verticalHeightCm({{x:0,y:0,z:-1}}, r.origin, r.dir); }})()") is None
    # 瞄準點低於底部（往地面下方）
    m = _look_at((0, 1.4, 0), (0, -0.5, -1))
    assert js(f"(() => {{ const r = viewerRay({json.dumps(m)}); return verticalHeightCm({{x:0,y:0,z:-1}}, r.origin, r.dir); }})()") is None


def test_project_point_to_screen(js):
    # 鏡頭在原點看 -Z；簡單透視矩陣（fov 90°、aspect 1）：正前方的點投影到畫面中央
    proj = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, -1.0002, -1, 0, 0, -0.02, 0]
    view = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    assert js(f"project({{x:0,y:0,z:-2}}, {proj}, {view}, 400, 800)") == {"x": 200, "y": 400}
    p = js(f"project({{x:1,y:0,z:-2}}, {proj}, {view}, 400, 800)")
    assert p["x"] == pytest.approx(300) and p["y"] == pytest.approx(400)
    assert js(f"project({{x:0,y:0,z:2}}, {proj}, {view}, 400, 800)") is None  # 鏡頭後方


def test_plausible_range(js):
    assert js("[plausibleCm(0.4), plausibleCm(0.5), plausibleCm(500), plausibleCm(501), plausibleCm(NaN)]") == \
        [False, True, True, False, False]
