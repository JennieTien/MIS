"""合成測量照片：平面場景（背景、商品的一個面、參考物）經針孔相機透視投影成照片，所有點的正確位置都已知。
供 qa/measure_qa.py 的假相機影片、相簿照片使用。單位：場景 cm、照片像素。"""
import io
import math
import random

from PIL import Image, ImageDraw

from backend.services import photo_measure as pm

PX_PER_CM = 20


def camera(yaw, pitch, dist, f, w, h):
    yw, pt = math.radians(yaw), math.radians(pitch)

    def project(x, y):
        x1, z1 = x * math.cos(yw), x * math.sin(yw)
        y2 = y * math.cos(pt) - z1 * math.sin(pt)
        z2 = y * math.sin(pt) + z1 * math.cos(pt) + dist
        return (w / 2 + f * x1 / z2, h / 2 + f * y2 / z2)
    return project


def draw_reference(d, to_px, ref, rx, ry):
    """在平面上畫參考物，(rx, ry) 為左上角（cm）。"""
    if ref.startswith("marker"):
        s = float(ref[6:])
        d.rectangle([to_px(rx - 1.2, ry - 1.2), to_px(rx + s + 1.2, ry + s + 1.2)], fill=(250, 250, 250))
        d.rectangle([to_px(rx, ry), to_px(rx + s, ry + s)], fill=(15, 15, 15))
        d.rectangle([to_px(rx + .15 * s, ry + .15 * s), to_px(rx + .85 * s, ry + .85 * s)], fill=(250, 250, 250))
        d.rectangle([to_px(rx + .35 * s, ry + .35 * s), to_px(rx + .65 * s, ry + .65 * s)], fill=(15, 15, 15))
        return s, s
    if ref == "a4":
        d.rectangle([to_px(rx, ry), to_px(rx + 29.7, ry + 21.0)], fill=(246, 246, 242))
        return 29.7, 21.0
    d.rounded_rectangle([to_px(rx, ry), to_px(rx + 8.56, ry + 5.398)], radius=0.32 * PX_PER_CM, fill=(40, 110, 180))
    return 8.56, 5.398


def scene_photo(*, box_w, box_h, ref, ref_at, yaw, pitch, size=(1600, 1200), fill=0.78, f=None, seed=1):
    """回傳 (PIL 影像, 資訊)。商品面在平面中央，box_w × box_h（cm）；資訊含箱子四角、參考物四角的照片座標。"""
    rng = random.Random(seed)
    W, H = size
    f = f or 0.95 * W
    sw, sh = box_w * 1.5, box_h * 1.5 + 10
    plane = Image.new("RGB", (int(sw * PX_PER_CM), int(sh * PX_PER_CM)), (120, 98, 76))
    d = ImageDraw.Draw(plane)
    to_px = lambda x, y: ((x + sw / 2) * PX_PER_CM, (y + sh / 2) * PX_PER_CM)
    for _ in range(120):
        y = rng.uniform(0, plane.height)
        c = rng.randint(-18, 18)
        d.line([(0, y), (plane.width, y + rng.uniform(-30, 30))], fill=(120 + c, 98 + c, 76 + c), width=rng.randint(2, 9))
    x0, y0, x1, y1 = -box_w / 2, -box_h / 2, box_w / 2, box_h / 2
    d.rectangle([to_px(x0, y0), to_px(x1, y1)], fill=(176, 140, 96), outline=(70, 50, 30), width=6)
    rx, ry = x0 + ref_at[0], y0 + ref_at[1]
    rw, rh = draw_reference(d, to_px, ref, rx, ry)
    dist = f * sw / (fill * W)
    project = camera(yaw, pitch, dist, f, W, H)
    quad = [(-sw / 2, -sh / 2), (sw / 2, -sh / 2), (sw / 2, sh / 2), (-sw / 2, sh / 2)]
    hinv = pm.homography([project(*q) for q in quad], [to_px(*q) for q in quad])
    photo = plane.transform((W, H), Image.PERSPECTIVE, hinv[:8], Image.BICUBIC, fillcolor=(60, 60, 60))
    info = {
        "box": {"tl": project(x0, y0), "tr": project(x1, y0), "br": project(x1, y1), "bl": project(x0, y1),
                "left_mid": project(x0, 0), "right_mid": project(x1, 0),
                "top_mid": project(box_w * 0.25, y0), "bottom_mid": project(box_w * 0.25, y1)},
        "ref": [project(rx, ry), project(rx + rw, ry), project(rx + rw, ry + rh), project(rx, ry + rh)],
        "box_w": box_w, "box_h": box_h, "size": size,
    }
    return photo, info


def jpeg_bytes(img, q=90):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=q)
    return buf.getvalue()


def write_y4m(img, path, frames=30):
    """Chromium 假相機（--use-file-for-fake-video-capture）用的 Y4M 影片：同一張圖重複數幀。"""
    w, h = img.size
    ycc = img.convert("YCbCr")
    y, cb, cr = ycc.split()
    cb = cb.resize((w // 2, h // 2))
    cr = cr.resize((w // 2, h // 2))
    frame = b"FRAME\n" + y.tobytes() + cb.tobytes() + cr.tobytes()
    with open(path, "wb") as fh:
        fh.write(f"YUV4MPEG2 W{w} H{h} F30:1 Ip A1:1 C420jpeg\n".encode())
        for _ in range(frames):
            fh.write(frame)
