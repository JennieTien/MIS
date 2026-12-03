"""智慧相機的即時畫質檢查（frontend/js/camera_quality.js）。

以 quickjs 直接執行前端程式碼，輸入用 Pillow 產生的影像（取中央 60%、縮成 240 px 寬，與相機取樣相同），
確認太暗、過曝、模糊、晃動都能被偵測，清楚的照片會通過。這只驗證計算本身；
手機相機實際畫面的門檻仍需實機調整。
"""
import json
import re
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFilter

quickjs = pytest.importorskip("quickjs")

SRC = Path(__file__).resolve().parent.parent / "frontend" / "js" / "camera_quality.js"


@pytest.fixture(scope="module")
def js():
    code = re.sub(r"^export ", "", SRC.read_text(encoding="utf-8"), flags=re.M)
    ctx = quickjs.Context()
    ctx.eval(code)
    return ctx


def sample_like_camera(im: Image.Image) -> tuple[list[int], int, int]:
    """模擬前端 camera.js 的取樣：畫面中央 60%，縮到 240 px 寬。"""
    W, H = im.size
    cw, ch = W * 0.6, H * 0.6
    w = 240
    h = max(1, round(ch / cw * w))
    small = im.convert("RGB").crop(((W - cw) / 2, (H - ch) / 2, (W + cw) / 2, (H + ch) / 2)).resize((w, h), Image.BILINEAR)
    rgba = list(small.convert("RGBA").tobytes())
    return rgba, w, h


def run(js, im, prev=None):
    rgba, w, h = sample_like_camera(im)
    prev_js = "null"
    if prev is not None:
        p, _, _ = sample_like_camera(prev)
        prev_js = f"toGray({json.dumps(p)}, {w}, {h})"
    out = js.eval(f"""(() => {{
        const g = toGray({json.dumps(rgba)}, {w}, {h});
        const s = frameStats(g, {w}, {h});
        const m = motionBetween({prev_js}, g);
        return JSON.stringify({{ stats: s, motion: m, result: assess(s, m) }});
    }})()""")
    return json.loads(out)


def product_photo(brightness=150, size=(1600, 1200)) -> Image.Image:
    """有清楚邊緣與文字的「商品」畫面。"""
    im = Image.new("RGB", size, (brightness, brightness, brightness - 10))
    d = ImageDraw.Draw(im)
    d.rectangle([400, 250, 1200, 950], outline=(30, 30, 30), width=12, fill=(brightness + 40, brightness + 35, brightness + 30))
    for y in range(300, 900, 60):
        d.line([(450, y), (1150, y)], fill=(40, 40, 40), width=6)
    for x in range(450, 1150, 90):
        d.ellipse([x, 600, x + 50, 650], outline=(20, 20, 20), width=5)
    return im


def test_sharp_well_lit_photo_passes(js):
    r = run(js, product_photo())
    assert r["result"]["ok"] is True, r
    assert r["result"]["hints"] == []


def test_blurred_photo_detected(js):
    sharp = run(js, product_photo())["stats"]["sharpness"]
    r = run(js, product_photo().filter(ImageFilter.GaussianBlur(8)))  # 中度模糊（1600 px 上半徑 8 px）
    assert r["stats"]["sharpness"] < sharp / 10
    assert r["result"]["checks"]["sharp"] is False
    assert any("不夠清楚" in h for h in r["result"]["hints"])


def test_dark_photo_detected(js):
    r = run(js, product_photo(brightness=25))
    assert r["result"]["checks"]["light"] is False and r["result"]["ok"] is False
    assert any("太暗" in h for h in r["result"]["hints"])


def test_overexposed_photo_detected(js):
    r = run(js, Image.new("RGB", (1600, 1200), (255, 255, 255)))
    assert r["result"]["checks"]["light"] is False
    assert any("過亮" in h or "反光" in h for h in r["result"]["hints"])


def test_glare_detected(js):
    im = product_photo()
    ImageDraw.Draw(im).rectangle([0, 0, 1600, 500], fill=(255, 255, 255))  # 大片反光
    r = run(js, im)
    assert r["stats"]["clipped"] > 0.25 and r["result"]["checks"]["light"] is False


def test_motion_detected(js):
    a = product_photo()
    b = a.transform(a.size, Image.AFFINE, (1, 0, 120, 0, 1, 40))  # 手晃：畫面整個位移
    still = run(js, a, prev=a)
    moved = run(js, b, prev=a)
    assert still["motion"] == 0 and still["result"]["checks"]["steady"] is True
    assert moved["result"]["checks"]["steady"] is False
    assert any("晃動" in h for h in moved["result"]["hints"])
