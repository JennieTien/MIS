// 參考物拍照測量的計算（不碰 DOM、不碰相機）：透視校正、端點換算、誤差估計、可靠度規則。
// 與後端 backend/services/photo_measure.py 使用完全相同的方法與門檻；使用者確認後，後端會用同樣的點位重算驗證。
// tests/test_photo_measure_math.py 以 quickjs 執行本檔，並與 Python 版本逐一比對結果。
//
// 原理：參考物（已知實際長寬的平面長方形）在照片中的四個角 → 單應性矩陣（homography），
// 把照片上「與參考物同一平面」的點換算成實際的公分座標，再計算兩個端點的距離。
// 限制：只有和參考物在同一平面上的端點才正確；不在同一平面的誤差無法從照片得知，不計入誤差估計。

// 參考物：[長邊 cm, 短邊 cm, 量測長度最多可以是參考物長邊的幾倍]
export const REFERENCES = {
  marker10: [10.0, 10.0, 15.0],   // 列印校正標記（小）
  marker18: [18.0, 18.0, 15.0],   // 列印校正標記（大）
  a4: [29.7, 21.0, 15.0],         // A4 白紙
  card: [8.56, 5.398, 8.0],       // 國際標準卡片（ISO/IEC 7810 ID-1：學生證、悠遊卡）
};
export const REFERENCE_LABEL = { marker10: "校正標記 10 cm", marker18: "校正標記 18 cm", a4: "A4 紙", card: "標準尺寸卡片" };

export const MIN_REF_SIDE_PX = 60;   // 參考物在照片中最短的邊至少要有幾像素
// 參考物角點的定位不確定度（像素）：auto＝自動辨識並精修，manual＝使用者手動對準；卡片一律視為 manual
export const CORNER_SIGMA_PX = { auto: 1.0, manual: 1.5 };
export const POINT_SIGMA_PX = 2.0;   // 使用者點選端點的不確定度（像素）
export const COVERAGE_K = 2.0;       // 顯示的估計誤差 = 標準不確定度 × 2（約 95% 的量測落在 ± 範圍內）
export const MAX_REL_ERROR = 0.15;   // 估計誤差超過量測值的 15% 視為不可靠
export const MAX_SKEW_RATIO = 3.0;   // 參考物對邊在照片中長度相差超過 3 倍：拍得太斜

export class MeasureError extends Error {}

const dist = (a, b) => Math.hypot(b[0] - a[0], b[1] - a[1]);

/** 高斯消去法（部分主元）解 n×n 線性方程組。 */
function solve(a, b) {
  const n = b.length;
  const m = a.map((row, i) => [...row, b[i]]);
  for (let col = 0; col < n; col++) {
    let piv = col;
    for (let r = col + 1; r < n; r++) if (Math.abs(m[r][col]) > Math.abs(m[piv][col])) piv = r;
    if (Math.abs(m[piv][col]) < 1e-12) throw new MeasureError("參考物的四個角無法構成有效的四邊形，請重新對準");
    [m[col], m[piv]] = [m[piv], m[col]];
    for (let r = col + 1; r < n; r++) {
      const f = m[r][col] / m[col][col];
      for (let c = col; c <= n; c++) m[r][c] -= f * m[col][c];
    }
  }
  const x = new Array(n).fill(0);
  for (let r = n - 1; r >= 0; r--) {
    let s = m[r][n];
    for (let c = r + 1; c < n; c++) s -= m[r][c] * x[c];
    x[r] = s / m[r][r];
  }
  return x;
}

/** 由四組對應點求 3×3 單應性矩陣（列優先，h33 = 1）：dst ≈ H · src。 */
export function homography(src, dst) {
  const a = [], b = [];
  for (let i = 0; i < 4; i++) {
    const [x, y] = src[i], [u, v] = dst[i];
    a.push([x, y, 1, 0, 0, 0, -u * x, -u * y]); b.push(u);
    a.push([0, 0, 0, x, y, 1, -v * x, -v * y]); b.push(v);
  }
  return [...solve(a, b), 1.0];
}

export function applyH(h, p) {
  const [x, y] = p;
  const w = h[6] * x + h[7] * y + h[8];
  if (Math.abs(w) < 1e-12) throw new MeasureError("端點位置無法換算，請確認點在參考物所在的平面上");
  return [(h[0] * x + h[1] * y + h[2]) / w, (h[3] * x + h[4] * y + h[5]) / w];
}

/** 參考物四角（照片中依序：左上、右上、右下、左下）對應的實際座標（cm）。
 *  長方形參考物的方向：照片中較長的那組對邊對應實際的長邊。 */
export function referenceRect(corners, reference) {
  const [longCm, shortCm] = REFERENCES[reference];
  const [tl, tr, br, bl] = corners;
  const horiz = dist(tl, tr) + dist(bl, br);
  const vert = dist(tr, br) + dist(tl, bl);
  const [w, h] = horiz >= vert ? [longCm, shortCm] : [shortCm, longCm];
  return [[0, 0], [w, 0], [w, h], [0, h]];
}

/** 把任意順序的四個點排成「左上、右上、右下、左下」（依畫面座標，y 向下）。 */
export function orderCorners(pts) {
  const c = [pts.reduce((s, p) => s + p[0], 0) / 4, pts.reduce((s, p) => s + p[1], 0) / 4];
  const sorted = [...pts].sort((p, q) => Math.atan2(p[1] - c[1], p[0] - c[0]) - Math.atan2(q[1] - c[1], q[0] - c[0]));
  // atan2 由 -π 開始：左上方的點角度最小（約 -135°），依順時針（畫面座標）排列
  let start = 0, best = Infinity;
  sorted.forEach((p, i) => { const s = p[0] + p[1]; if (s < best) { best = s; start = i; } });
  return [0, 1, 2, 3].map((k) => sorted[(start + k) % 4]);
}

export function checkCorners(corners, width, height) {
  if (corners.length !== 4) throw new MeasureError("參考物需要 4 個角");
  const margin = 0.02 * Math.max(width, height);
  for (const [x, y] of corners) {
    if (!(x >= -margin && x <= width + margin && y >= -margin && y <= height + margin)) {
      throw new MeasureError("參考物的角超出照片範圍，請重新拍攝，讓參考物完整入鏡");
    }
  }
  const signs = [0, 1, 2, 3].map((i) => {
    const a = corners[i], b = corners[(i + 1) % 4], c = corners[(i + 2) % 4];
    return (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]);
  });
  if (!(signs.every((s) => s > 0) || signs.every((s) => s < 0))) {
    throw new MeasureError("參考物的四個角順序不正確或不是凸四邊形，請重新對準");
  }
  const sides = [0, 1, 2, 3].map((i) => dist(corners[i], corners[(i + 1) % 4]));
  if (Math.min(...sides) < MIN_REF_SIDE_PX) throw new MeasureError("參考物在照片中太小，請靠近一點拍攝或改用較大的參考物");
  if (Math.max(sides[0], sides[2]) / Math.min(sides[0], sides[2]) > MAX_SKEW_RATIO ||
      Math.max(sides[1], sides[3]) / Math.min(sides[1], sides[3]) > MAX_SKEW_RATIO) {
    throw new MeasureError("拍攝角度太斜，請盡量正對參考物所在的平面拍攝");
  }
}

/** 兩個端點在參考物平面上的實際距離（cm，未四捨五入）。 */
export function measure(corners, reference, p1, p2) {
  const h = homography(corners, referenceRect(corners, reference));
  return dist(applyH(h, p1), applyH(h, p2));
}

/** 估計誤差（cm）：把每個角點與端點的座標各自偏移一個定位不確定度，看結果變化多少，再以平方和開根號合併，
 *  最後乘上 COVERAGE_K（擴充不確定度，約 95% 涵蓋）。
 *  只反映「點的位置不夠精確」造成的誤差；端點不在參考物平面上、鏡頭變形等誤差不包含在內。 */
export function errorEstimate(corners, reference, p1, p2, cornerSource = "manual") {
  const base = measure(corners, reference, p1, p2);
  let total = 0;
  for (let i = 0; i < 4; i++) {
    for (const axis of [0, 1]) {
      const moved = corners.map((c) => [...c]);
      moved[i][axis] += cornerSigma(reference, cornerSource);
      total += (measure(moved, reference, p1, p2) - base) ** 2;
    }
  }
  for (const which of [0, 1]) {
    for (const axis of [0, 1]) {
      const pts = [[...p1], [...p2]];
      pts[which][axis] += POINT_SIGMA_PX;
      total += (measure(corners, reference, pts[0], pts[1]) - base) ** 2;
    }
  }
  return COVERAGE_K * Math.sqrt(total);
}

const round1 = (v) => Math.round(v * 10) / 10;

/** 完整檢查一邊的量測，回傳 { cm, error_cm, ratio }；不可靠時丟出 MeasureError（訊息可直接顯示）。 */
export function cornerSigma(reference, cornerSource) {
  return CORNER_SIGMA_PX[cornerSource === "auto" && reference !== "card" ? "auto" : "manual"];
}

export function evaluate(corners, reference, p1, p2, width, height, cornerSource = "manual") {
  if (!(reference in REFERENCES)) throw new MeasureError("不支援的參考物");
  corners = corners.map((c) => [Number(c[0]), Number(c[1])]);
  p1 = [Number(p1[0]), Number(p1[1])];
  p2 = [Number(p2[0]), Number(p2[1])];
  checkCorners(corners, width, height);
  for (const [x, y] of [p1, p2]) {
    if (!(x >= 0 && x <= width && y >= 0 && y <= height)) throw new MeasureError("端點超出照片範圍");
  }
  if (dist(p1, p2) < 10) throw new MeasureError("兩個端點太近，請分別點在商品的兩端");
  const cm = measure(corners, reference, p1, p2);
  const [longCm, , maxRatio] = REFERENCES[reference];
  const ratio = cm / longCm;
  if (ratio > maxRatio) {
    throw new MeasureError(`量測長度是參考物的 ${ratio.toFixed(0)} 倍，超過可靠範圍（${maxRatio.toFixed(0)} 倍），請改用較大的參考物或手動輸入`);
  }
  if (!(cm >= 0.5 && cm <= 500)) throw new MeasureError("量測結果不在合理範圍（0.5–500 cm），請重新點選端點");
  const err = errorEstimate(corners, reference, p1, p2, cornerSource);
  if (err > MAX_REL_ERROR * cm) {
    throw new MeasureError(`估計誤差約 ±${err.toFixed(1)} cm，超過量測值的 15%，結果不可靠，請靠近一點重拍或改用手動輸入`);
  }
  return { cm: round1(cm), error_cm: round1(Math.max(err, 0.1)), ratio: Math.round(ratio * 100) / 100 };
}

/** 不丟例外的版本，給畫面即時顯示用：{ ok: true, cm, error_cm, ratio } 或 { ok: false, error }。 */
export function tryEvaluate(corners, reference, p1, p2, width, height, cornerSource = "manual") {
  try { return { ok: true, ...evaluate(corners, reference, p1, p2, width, height, cornerSource) }; }
  catch (e) { if (e instanceof MeasureError) return { ok: false, error: e.message }; throw e; }
}

/** 可信度提示（依實際算出的估計誤差佔量測值的比例）。 */
export function confidenceHint(cm, errorCm) {
  const rel = errorCm / cm;
  if (rel <= 0.03) return { level: "good", text: `估計誤差約 ±${errorCm} cm，點位精確度良好` };
  if (rel <= 0.08) return { level: "fair", text: `估計誤差約 ±${errorCm} cm，可以使用；靠近一點拍可以更準` };
  return { level: "poor", text: `估計誤差約 ±${errorCm} cm，誤差偏大，建議靠近一點重拍或換較大的參考物` };
}

/** 照片上的點（像素）換算成參考物平面的公分座標；畫面可用來顯示量測線的實際長度。 */
export function toPlane(corners, reference, p) {
  return applyH(homography(corners, referenceRect(corners, reference)), p);
}
