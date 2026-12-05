"""參考物辨識測試（第 3 階段）：用合成照片測 frontend/js/marker_detect.js 的辨識率與準確度。

做法：在「實際尺寸已知的平面」上畫出背景、商品（一個箱子）與參考物，
用針孔相機的透視投影（不同角度、距離）「拍」成 1600×1200 的照片，再加上偏暗、模糊、雜訊、JPEG 壓縮等條件。
因為每個角的正確位置都已知，可以精確算出：
  - 是否找到參考物、角點誤差（像素）
  - 用辨識出的角點量箱子寬度，與真實寬度相差多少（cm）
  - 沒有參考物的照片是否被誤判（誤報）
辨識在真的瀏覽器（Microsoft Edge headless）中執行，與使用者手機上跑的是同一份程式碼與 OpenCV.js。
合成照片不能完全代表真實手機照片（鏡頭變形、反光、手震等），實際表現仍需實機測試。

執行：python qa/detect_qa.py --out detect_result.json [--shots ./detect_shots]
"""
import argparse
import base64
import io
import json
import math
import random
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageEnhance

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from backend.services import photo_measure as pm  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True)
ap.add_argument("--shots", default="")
args = ap.parse_args()
SHOTS = Path(args.shots) if args.shots else None
if SHOTS:
    SHOTS.mkdir(parents=True, exist_ok=True)

W, H = 1600, 1200
F = 1500.0          # 焦距（像素），約等於手機主鏡頭拍 1600 px 寬照片的視角
PX_PER_CM = 20      # 平面場景的解析度
rng = random.Random(20261205)

# ---------- 場景：平面上的背景、箱子、參考物（單位 cm，原點在場景中央） ----------
SCENES = {
    # 參考物、場景寬高、箱子 (x0, y0, x1, y1)、參考物左上角位置
    "marker10": dict(size=(10, 10), scene=(80, 60), box=(-30, -22, 30, 22), ref_at=(-26, -2)),
    "marker18": dict(size=(18, 18), scene=(150, 110), box=(-60, -45, 60, 45), ref_at=(-52, -10)),
    "a4": dict(size=(21.0, 29.7), scene=(150, 110), box=(-60, -45, 60, 45), ref_at=(-52, -20)),
    "card": dict(size=(8.56, 5.398), scene=(50, 38), box=(-20, -14, 20, 14), ref_at=(-16, 0)),
}


def plane_image(ref, light_bg=False, with_ref=True):
    sc = SCENES[ref]
    sw, sh = sc["scene"]
    img = Image.new("RGB", (sw * PX_PER_CM, sh * PX_PER_CM), (225, 220, 210) if light_bg else (120, 98, 76))
    d = ImageDraw.Draw(img)
    to_px = lambda x, y: ((x + sw / 2) * PX_PER_CM, (y + sh / 2) * PX_PER_CM)
    # 背景紋理（木紋般的條紋與斑點）
    for _ in range(140):
        y = rng.uniform(0, img.height)
        c = rng.randint(-18, 18)
        base = (225, 220, 210) if light_bg else (120, 98, 76)
        d.line([(0, y), (img.width, y + rng.uniform(-30, 30))], fill=tuple(max(0, min(255, v + c)) for v in base),
               width=rng.randint(2, 9))
    # 箱子（商品）：較亮的面與深色邊線
    x0, y0, x1, y1 = sc["box"]
    d.rectangle([to_px(x0, y0), to_px(x1, y1)], fill=(176, 140, 96), outline=(70, 50, 30), width=6)
    d.line([to_px(x0, (y0 + y1) / 2), to_px(x1, (y0 + y1) / 2)], fill=(150, 116, 78), width=4)  # 封箱膠帶
    if with_ref:
        rx, ry = sc["ref_at"]
        w, h = sc["size"]
        if ref.startswith("marker"):
            ox, oy, s = rx, ry, w  # 黑框外緣邊長 = 標記尺寸；外圍再留 1.2 cm 紙張白邊
            d.rectangle([to_px(ox - 1.2, oy - 1.2), to_px(ox + s + 1.2, oy + s + 1.2)], fill=(250, 250, 250))
            d.rectangle([to_px(ox, oy), to_px(ox + s, oy + s)], fill=(15, 15, 15))
            d.rectangle([to_px(ox + 0.15 * s, oy + 0.15 * s), to_px(ox + 0.85 * s, oy + 0.85 * s)], fill=(250, 250, 250))
            d.rectangle([to_px(ox + 0.35 * s, oy + 0.35 * s), to_px(ox + 0.65 * s, oy + 0.65 * s)], fill=(15, 15, 15))
        elif ref == "a4":
            d.rectangle([to_px(rx, ry), to_px(rx + w, ry + h)], fill=(246, 246, 242))
        else:  # 卡片：圓角、彩色卡面與幾行字
            d.rounded_rectangle([to_px(rx, ry), to_px(rx + w, ry + h)], radius=0.32 * PX_PER_CM, fill=(40, 110, 180))
            for k in range(3):
                d.rectangle([to_px(rx + 0.8, ry + 1.0 + k * 1.1), to_px(rx + 5.5, ry + 1.5 + k * 1.1)], fill=(230, 235, 245))
            d.rectangle([to_px(rx + 6.0, ry + 0.9), to_px(rx + 7.9, ry + 3.4)], fill=(210, 200, 180))
    return img, to_px


def camera(yaw, pitch, dist, cx=W / 2, cy=H / 2):
    yw, pt = math.radians(yaw), math.radians(pitch)

    def project(x, y):
        x1, z1 = x * math.cos(yw), x * math.sin(yw)
        y2 = y * math.cos(pt) - z1 * math.sin(pt)
        z2 = y * math.sin(pt) + z1 * math.cos(pt) + dist
        return (cx + F * x1 / z2, cy + F * y2 / z2)
    return project


def render(ref, yaw, pitch, cond, light_bg=False, with_ref=True):
    sc = SCENES[ref]
    sw, sh = sc["scene"]
    dist = F * sw / (0.78 * W)
    project = camera(yaw, pitch, dist)
    plane, to_px = plane_image(ref, light_bg, with_ref)
    # 輸出照片像素 → 平面像素 的單應性（Pillow 的 PERSPECTIVE 轉換需要反向對應）
    quad_cm = [(-sw / 2, -sh / 2), (sw / 2, -sh / 2), (sw / 2, sh / 2), (-sw / 2, sh / 2)]
    hinv = pm.homography([project(*q) for q in quad_cm], [to_px(*q) for q in quad_cm])
    photo = plane.transform((W, H), Image.PERSPECTIVE, hinv[:8], Image.BICUBIC, fillcolor=(60, 60, 60))
    if cond == "dim":
        photo = ImageEnhance.Brightness(photo).enhance(0.45)
    elif cond == "blur":
        photo = photo.filter(ImageFilter.GaussianBlur(1.4))
    elif cond == "noise":
        px = photo.load()
        for _ in range(W * H // 6):
            x, y = rng.randrange(W), rng.randrange(H)
            r, g, b = px[x, y]
            n = rng.randint(-35, 35)
            px[x, y] = (max(0, min(255, r + n)), max(0, min(255, g + n)), max(0, min(255, b + n)))
    elif cond == "dark":
        photo = ImageEnhance.Brightness(photo).enhance(0.12)
    buf = io.BytesIO()
    photo.save(buf, "JPEG", quality=60 if cond == "noise" else 88)
    rx, ry = sc["ref_at"]
    w, h = sc["size"]
    truth = [project(rx, ry), project(rx + w, ry), project(rx + w, ry + h), project(rx, ry + h)]
    x0, y0, x1, y1 = sc["box"]
    endpoints = [project(x0, y1), project(x1, y1)]  # 箱子底邊：寬度 = x1 - x0
    return buf.getvalue(), truth, endpoints, x1 - x0


# ---------- 在瀏覽器中執行辨識 ----------
from playwright.sync_api import sync_playwright  # noqa: E402

PAGE = """<!doctype html><meta charset="utf-8"><body><script type="module">
import { loadOpenCV, detectReference } from "/js/marker_detect.js";
import { orderCorners, tryEvaluate } from "/js/photo_measure_math.js";
window.ready = loadOpenCV().then(() => true);
window.run = async (dataUrl, reference, endpoints) => {
  await window.ready;
  const img = new Image(); img.src = dataUrl; await img.decode();
  const c = document.createElement("canvas"); c.width = img.width; c.height = img.height;
  const ctx = c.getContext("2d"); ctx.drawImage(img, 0, 0);
  const t0 = performance.now();
  const r = detectReference(window.cv, ctx.getImageData(0, 0, c.width, c.height), reference);
  r.ms = Math.round(performance.now() - t0);
  if (r.found && endpoints) r.measure = tryEvaluate(r.corners, reference, endpoints[0], endpoints[1], c.width, c.height, "auto");
  return r;
};
</script>"""

results = []


def record(group, name, ok, detail):
    results.append({"group": group, "name": name, "pass": bool(ok), "detail": detail})
    print(f"  {'PASS' if ok else 'FAIL'} {name}  {detail}")


def corner_err(found, truth):
    best = min(max(math.dist(found[(i + k) % 4], truth[i]) for i in range(4)) for k in range(4))
    return best


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    page = browser.new_page()

    def serve(route):
        path = route.request.url.split("detect.test", 1)[1].split("?")[0]
        if path in ("/", "/index.html"):
            return route.fulfill(body=PAGE, content_type="text/html; charset=utf-8")
        f = ROOT / "frontend" / path.lstrip("/")
        if not f.is_file():
            return route.fulfill(status=404, body="")
        ctype = "text/javascript" if f.suffix == ".js" else "text/css" if f.suffix == ".css" else "application/octet-stream"
        route.fulfill(body=f.read_bytes(), content_type=ctype)

    page.route("http://detect.test/**", serve)
    t0 = time.time()
    page.goto("http://detect.test/")
    page.evaluate("window.ready")
    load_s = round(time.time() - t0, 1)
    print(f"OpenCV.js 載入 {load_s} 秒（本機，不含網路下載時間）")

    def detect(jpeg, ref, endpoints=None):
        url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
        return page.evaluate("([u, r, e]) => window.run(u, r, e)", [url, ref, endpoints])

    angles = [(0, 0), (20, 0), (-15, 15), (30, 10), (0, 35), (-35, -10)]
    conds = ["normal", "dim", "blur", "noise"]
    summary = {}
    for ref in SCENES:
        print(f"\n## {ref}")
        found = total = 0
        corner_errs, len_errs, times = [], [], []
        for (yaw, pitch) in angles:
            for cond in conds:
                jpeg, truth, endpoints, true_len = render(ref, yaw, pitch, cond)
                r = detect(jpeg, ref, endpoints)
                total += 1
                name = f"{ref} 角度({yaw},{pitch}) {cond}"
                if SHOTS and cond == "normal" and (yaw, pitch) in [(0, 0), (30, 10)]:
                    (SHOTS / f"{ref}_{yaw}_{pitch}_{cond}.jpg").write_bytes(jpeg)
                if ref == "card":
                    # 卡片不自動辨識：確認畫面會請使用者手動對準，並模擬手動對準（每個角隨機偏差 ±2 px）後的量測
                    manual = [(x + rng.uniform(-2, 2), y + rng.uniform(-2, 2)) for x, y in truth]
                    try:
                        mm = pm.evaluate(manual, "card", endpoints[0], endpoints[1], W, H)
                        le = abs(mm["cm"] - true_len)
                        ok = r.get("manual") is True and le <= max(mm["error_cm"], 0.3)
                        len_errs.append(le)
                        detail = f"請使用者手動對準；模擬手動對準後箱寬 {mm['cm']} cm（實際 {true_len}）、估計誤差 ±{mm['error_cm']}"
                    except pm.MeasureError as e:
                        ok = r.get("manual") is True  # 判為不可靠而拒絕，也是正確行為
                        detail = f"請使用者手動對準；模擬手動對準後判為不可靠：{e}"
                    record(ref, name, ok, detail)
                    continue
                if not r["found"]:
                    record(ref, name, False, f"沒找到：{r.get('reason')}")
                    continue
                found += 1
                ce = corner_err(r["corners"], truth)
                m = r.get("measure", {})
                le = abs(m["cm"] - true_len) if m.get("ok") else None
                corner_errs.append(ce)
                times.append(r["ms"])
                if le is not None:
                    len_errs.append(le)
                # 通過：角點位置正確，而且（量測被判為不可靠而拒絕，或實際誤差落在畫面顯示的估計誤差內）
                # 注意：標記比商品小很多時，1 px 的角點誤差會被放大成約 1 cm，這正是估計誤差要反映的事
                ok = ce <= 3.0 and (le is None or le <= max(m["error_cm"], 0.3))
                record(ref, name, ok, f"角點誤差 {ce:.2f}px、箱寬 {m.get('cm')} cm（實際 {true_len}）"
                                      f"{'、估計誤差 ±' + str(m.get('error_cm')) if m.get('ok') else '、' + str(m.get('error'))}、{r['ms']}ms")
        summary[ref] = {
            "detected": f"{found}/{total}",
            "corner_err_px_max": round(max(corner_errs), 2) if corner_errs else None,
            "corner_err_px_mean": round(sum(corner_errs) / len(corner_errs), 2) if corner_errs else None,
            "length_err_cm_max": round(max(len_errs), 2) if len_errs else None,
            "length_err_cm_mean": round(sum(len_errs) / len(len_errs), 2) if len_errs else None,
            "wrong_reference": sum(1 for r in results if r["group"] == ref and "角點誤差" in r["detail"]
                                   and float(r["detail"].split("角點誤差 ")[1].split("px")[0]) > 3),
            "detect_ms_mean": round(sum(times) / len(times)) if times else None,
        }

    print("\n## 不應該找到參考物的照片（誤報）")
    false_pos = {}
    for ref in SCENES:
        fp = 0
        for (yaw, pitch) in angles:
            jpeg, *_ = render(ref, yaw, pitch, "normal", with_ref=False)
            r = detect(jpeg, ref)
            fp += r["found"]
            record("誤報", f"{ref} 沒有參考物 角度({yaw},{pitch})", not r["found"],
                   "正確回報找不到" if not r["found"] else f"誤判為參考物：{r['corners']}")
        false_pos[ref] = f"{fp}/{len(angles)}"

    print("\n## 其他情況")
    jpeg, *_ = render("marker10", 0, 0, "dark")
    r = detect(jpeg, "marker10")
    record("其他", "畫面太暗時提示光線不足", not r["found"] and "太暗" in r.get("reason", ""), r.get("reason"))
    jpeg, truth, endpoints, true_len = render("a4", 10, 5, "normal", light_bg=True)
    r = detect(jpeg, "a4", endpoints)
    ok_light = (not r["found"]) or corner_err(r["corners"], truth) <= 3
    record("其他", "A4 紙放在淺色背景：找不到時要回報，找到時角點要正確（不可給出錯誤位置）", ok_light,
           ("找不到：" + r.get("reason", "")) if not r["found"] else f"找到，角點誤差 {corner_err(r['corners'], truth):.2f}px")

    browser.close()

out = {"stamp": time.strftime("%Y-%m-%d %H:%M:%S"), "opencv_load_s": load_s, "summary": summary,
       "false_positive": false_pos, "results": results}
Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print("\n## 摘要")
for ref, s in summary.items():
    print(f"  {ref}: 找到 {s['detected']}、角點誤差平均 {s['corner_err_px_mean']} / 最大 {s['corner_err_px_max']} px、"
          f"箱寬誤差平均 {s['length_err_cm_mean']} / 最大 {s['length_err_cm_max']} cm、辨識 {s['detect_ms_mean']} ms、誤報 {false_pos[ref]}")
passed = sum(r["pass"] for r in results)
print(f"\n共 {len(results)} 項，通過 {passed}，失敗 {len(results) - passed}")
