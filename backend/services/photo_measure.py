"""參考物拍照測量：透視校正、端點換算、誤差估計與可靠度規則（後端驗證用）。

前端（frontend/js/photo_measure_math.js）用同樣的方法即時計算給使用者看；使用者確認後，
後端用上傳的參考物四角與端點座標「重新計算」一次，與前端數值不符或不可靠時拒絕，
因此資料庫裡的尺寸一定是由實際照片上的點位算出來的。

原理：參考物（已知實際長寬的平面長方形）在照片中的四個角 → 單應性矩陣（homography），
把照片上「與參考物同一平面」的點換算成實際的公分座標，再計算兩個端點的距離。
限制：只有和參考物在同一平面上的端點才正確；不在同一平面的誤差無法由照片得知，不計入誤差估計。
"""
from __future__ import annotations

import math

# 參考物：(長邊 cm, 短邊 cm, 量測長度最多可以是參考物長邊的幾倍)
REFERENCES: dict[str, tuple[float, float, float]] = {
    "marker10": (10.0, 10.0, 15.0),    # 列印校正標記（小）
    "marker18": (18.0, 18.0, 15.0),    # 列印校正標記（大）
    "a4": (29.7, 21.0, 15.0),          # A4 白紙
    "card": (8.56, 5.398, 8.0),        # 國際標準卡片（ISO/IEC 7810 ID-1：學生證、悠遊卡）
}
REFERENCE_LABEL = {"marker10": "校正標記 10 cm", "marker18": "校正標記 18 cm", "a4": "A4 紙", "card": "標準尺寸卡片"}

MIN_REF_SIDE_PX = 60          # 參考物在照片中最短的邊至少要有幾像素，太小角點定位誤差會被放大
# 參考物角點的定位不確定度（像素）。auto：OpenCV 辨識後以邊緣直線擬合精修（合成照片測試平均 0.9、最大 1.6 px）；
# manual：使用者用放大鏡拖曳對準。卡片不自動辨識，一律視為 manual。
CORNER_SIGMA_PX = {"auto": 1.0, "manual": 1.5}
POINT_SIGMA_PX = 2.0          # 使用者點選端點的不確定度（像素，前端有放大鏡）
COVERAGE_K = 2.0              # 顯示的估計誤差 = 標準不確定度 × 2（約 95% 的量測落在 ± 範圍內）
MAX_REL_ERROR = 0.15          # 估計誤差超過量測值的 15% 視為不可靠
MAX_SKEW_RATIO = 3.0          # 參考物對邊在照片中長度相差超過 3 倍：拍得太斜


class MeasureError(ValueError):
    """量測資料不合理或不可靠，訊息可以直接顯示給使用者。"""


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """高斯消去法（部分主元）解 n×n 線性方程組。"""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            raise MeasureError("參考物的四個角無法構成有效的四邊形，請重新對準")
        m[col], m[piv] = m[piv], m[col]
        for r in range(col + 1, n):
            f = m[r][col] / m[col][col]
            for c in range(col, n + 1):
                m[r][c] -= f * m[col][c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][c] * x[c] for c in range(r + 1, n))) / m[r][r]
    return x


def homography(src: list[tuple[float, float]], dst: list[tuple[float, float]]) -> list[float]:
    """由四組對應點求 3×3 單應性矩陣（列優先，h33 = 1）：dst ≈ H · src。"""
    a, b = [], []
    for (x, y), (u, v) in zip(src, dst):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y]); b.append(u)
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y]); b.append(v)
    return _solve(a, b) + [1.0]


def apply(h: list[float], p: tuple[float, float]) -> tuple[float, float]:
    x, y = p
    w = h[6] * x + h[7] * y + h[8]
    if abs(w) < 1e-12:
        raise MeasureError("端點位置無法換算，請確認點在參考物所在的平面上")
    return (h[0] * x + h[1] * y + h[2]) / w, (h[3] * x + h[4] * y + h[5]) / w


def _dist(a, b) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def reference_rect(corners: list[tuple[float, float]], reference: str) -> list[tuple[float, float]]:
    """參考物四角（照片中依序：左上、右上、右下、左下）對應的實際座標（cm）。
    長方形參考物的方向：照片中較長的那組對邊對應實際的長邊。"""
    long_cm, short_cm, _ = REFERENCES[reference]
    tl, tr, br, bl = corners
    horiz = _dist(tl, tr) + _dist(bl, br)
    vert = _dist(tr, br) + _dist(tl, bl)
    w, h = (long_cm, short_cm) if horiz >= vert else (short_cm, long_cm)
    return [(0.0, 0.0), (w, 0.0), (w, h), (0.0, h)]


def check_corners(corners: list[tuple[float, float]], width: int, height: int) -> None:
    if len(corners) != 4:
        raise MeasureError("參考物需要 4 個角")
    margin = 0.02 * max(width, height)
    for x, y in corners:
        if not (-margin <= x <= width + margin and -margin <= y <= height + margin):
            raise MeasureError("參考物的角超出照片範圍，請重新拍攝，讓參考物完整入鏡")
    # 必須是凸四邊形，且頂點依序繞行（不能交叉）
    signs = []
    for i in range(4):
        a, b, c = corners[i], corners[(i + 1) % 4], corners[(i + 2) % 4]
        signs.append((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]))
    if not (all(s > 0 for s in signs) or all(s < 0 for s in signs)):
        raise MeasureError("參考物的四個角順序不正確或不是凸四邊形，請重新對準")
    sides = [_dist(corners[i], corners[(i + 1) % 4]) for i in range(4)]
    if min(sides) < MIN_REF_SIDE_PX:
        raise MeasureError("參考物在照片中太小，請靠近一點拍攝或改用較大的參考物")
    if max(sides[0], sides[2]) / min(sides[0], sides[2]) > MAX_SKEW_RATIO or \
            max(sides[1], sides[3]) / min(sides[1], sides[3]) > MAX_SKEW_RATIO:
        raise MeasureError("拍攝角度太斜，請盡量正對參考物所在的平面拍攝")


def measure(corners, reference: str, p1, p2) -> float:
    """兩個端點在參考物平面上的實際距離（cm，未四捨五入）。"""
    h = homography(list(corners), reference_rect(list(corners), reference))
    return _dist(apply(h, p1), apply(h, p2))


def error_estimate(corners, reference: str, p1, p2, corner_source: str = "manual") -> float:
    """估計誤差（cm）：把每個角點與端點的座標各自偏移一個定位不確定度，看結果變化多少，再以平方和開根號合併，
    最後乘上 COVERAGE_K（擴充不確定度，約 95% 涵蓋）；合成照片測試顯示只用一倍時約有兩成量測超出顯示的範圍。
    這只反映「點的位置不夠精確」造成的誤差；端點不在參考物平面上、鏡頭變形等誤差不包含在內。"""
    corners = [tuple(c) for c in corners]
    base = measure(corners, reference, p1, p2)
    total = 0.0
    for i in range(4):
        for axis in (0, 1):
            moved = [list(c) for c in corners]
            moved[i][axis] += corner_sigma(reference, corner_source)
            total += (measure([tuple(c) for c in moved], reference, p1, p2) - base) ** 2
    for which in (0, 1):
        for axis in (0, 1):
            pts = [list(p1), list(p2)]
            pts[which][axis] += POINT_SIGMA_PX
            total += (measure(corners, reference, tuple(pts[0]), tuple(pts[1])) - base) ** 2
    return COVERAGE_K * math.sqrt(total)


def corner_sigma(reference: str, corner_source: str) -> float:
    return CORNER_SIGMA_PX["auto" if corner_source == "auto" and reference != "card" else "manual"]


def evaluate(corners, reference: str, p1, p2, width: int, height: int, corner_source: str = "manual") -> dict:
    """完整檢查一邊的量測，回傳 {cm, error_cm, ratio}；不可靠時丟出 MeasureError。"""
    if reference not in REFERENCES:
        raise MeasureError("不支援的參考物")
    corners = [tuple(map(float, c)) for c in corners]
    p1, p2 = tuple(map(float, p1)), tuple(map(float, p2))
    check_corners(corners, width, height)
    for x, y in (p1, p2):
        if not (0 <= x <= width and 0 <= y <= height):
            raise MeasureError("端點超出照片範圍")
    if _dist(p1, p2) < 10:
        raise MeasureError("兩個端點太近，請分別點在商品的兩端")
    cm = measure(corners, reference, p1, p2)
    long_cm, _, max_ratio = REFERENCES[reference]
    ratio = cm / long_cm
    if ratio > max_ratio:
        raise MeasureError(f"量測長度是參考物的 {ratio:.0f} 倍，超過可靠範圍（{max_ratio:.0f} 倍），"
                           "請改用較大的參考物或手動輸入")
    if not (0.5 <= cm <= 500):
        raise MeasureError("量測結果不在合理範圍（0.5–500 cm），請重新點選端點")
    err = error_estimate(corners, reference, p1, p2, corner_source)
    if err > MAX_REL_ERROR * cm:
        raise MeasureError(f"估計誤差約 ±{err:.1f} cm，超過量測值的 15%，結果不可靠，請靠近一點重拍或改用手動輸入")
    return {"cm": round(cm, 1), "error_cm": round(max(err, 0.1), 1), "ratio": round(ratio, 2)}
