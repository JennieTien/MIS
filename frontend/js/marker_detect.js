// 參考物辨識（OpenCV.js）：在照片中找出參考物的四個角（左上、右上、右下、左下，像素座標）。
// - 校正標記（marker10 / marker18）：黑色外框 → 白色 → 黑色中心方塊，三層巢狀四邊形且面積比例相符才算，誤判率低。
// - A4 白紙：還原透視後長寬比接近 1 : 1.414、白色（低彩度、比周圍亮、內部均勻）的四邊形；淺色背景上找不到時會回報找不到。
// - 標準卡片：不自動辨識。卡片沒有可靠的視覺特徵（卡面花色各異、圓角），合成照片測試中角點誤差 5–8 px，
//   且沒有卡片的照片 6/6 誤判（箱子、背景紋理同比例即被當成卡片）。改由使用者手動對準四個角（畫面提供放大鏡）。
// 長寬比：照片中的四邊形受透視影響，直接量的長寬比不準（箱子等其他長方形容易被誤認），
// 這裡用 Zhang & He（白板掃描）的方法由四個角估計焦距並還原實際長寬比。
// 角點精修：用每一條邊上的邊緣點擬合直線，再取相鄰直線的交點（子像素）。
// 只做影像幾何辨識，不猜尺寸；找不到就回報找不到，由使用者手動對準四個角。

import { orderCorners, homography, applyH } from "./photo_measure_math.js";

// 校正標記的設計（相對於外框邊長）：外框 1、白色區域 0.7、黑色中心 0.3 → 面積比 0.49、0.09
export const MARKER_DESIGN = { border: 0.15, center: 0.3 };
const INNER_AREA = (1 - 2 * MARKER_DESIGN.border) ** 2;   // 0.49
const CENTER_AREA = MARKER_DESIGN.center ** 2;              // 0.09

let loading = null;
/** OpenCV.js 的 cv 是 Emscripten Module，本身帶有 then()；直接拿去 resolve / await 會被當成 Promise 反覆展開而卡住。
 *  初始化完成後移除 then，之後就能當一般物件傳遞。 */
async function ready(cv) {
  if (cv instanceof Promise) cv = await cv;
  else if (!cv?.Mat) await new Promise((r) => { cv.onRuntimeInitialized = r; });
  if (typeof cv.then === "function") delete cv.then;
  window.cv = cv;
  return cv;
}
/** 載入 OpenCV.js（約 10 MB，只載入一次）。回傳 cv。 */
export function loadOpenCV(src = "/js/vendor/opencv.js") {
  if (window.cv) return (loading ??= ready(window.cv));
  loading ??= new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = src;
    s.async = true;
    s.onerror = () => { loading = null; reject(new Error("影像辨識元件下載失敗，請確認網路後重試，或手動對準參考物的四個角")); };
    s.onload = () => ready(window.cv).then(resolve, (e) => { loading = null; reject(e); });
    document.head.appendChild(s);
  });
  return loading;
}

// ---------- 幾何小工具 ----------
const dist = (a, b) => Math.hypot(b[0] - a[0], b[1] - a[1]);
function polyArea(p) {
  let s = 0;
  for (let i = 0; i < p.length; i++) { const a = p[i], b = p[(i + 1) % p.length]; s += a[0] * b[1] - b[0] * a[1]; }
  return Math.abs(s) / 2;
}
function isConvex(p) {
  let sign = 0;
  for (let i = 0; i < 4; i++) {
    const a = p[i], b = p[(i + 1) % 4], c = p[(i + 2) % 4];
    const z = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]);
    if (z === 0) return false;
    if (sign && Math.sign(z) !== sign) return false;
    sign = Math.sign(z);
  }
  return true;
}
/** 四邊形「長邊 / 短邊」（對邊取平均），透視下的近似長寬比。 */
function aspect(q) {
  const a = (dist(q[0], q[1]) + dist(q[2], q[3])) / 2, b = (dist(q[1], q[2]) + dist(q[3], q[0])) / 2;
  return Math.max(a, b) / Math.min(a, b);
}
function matToPoints(m) {
  const out = [];
  for (let i = 0; i < m.rows; i++) out.push([m.data32S[i * 2], m.data32S[i * 2 + 1]]);
  return out;
}

/** 還原透視後的實際長寬比（長邊 / 短邊）。quad 依序為左上、右上、右下、左下；假設主點在影像中央、像素為正方形。
 *  焦距能由四個角算出時用算出的值；接近正對或只朝單一方向傾斜時焦距無法確定，改在手機常見範圍（0.6–1.3 倍影像長邊）
 *  逐一試算，回傳最接近 target 的長寬比。 */
export function rectAspect(quad, width, height, target) {
  const cx = width / 2, cy = height / 2;
  const [m1, m2, m4, m3] = quad.map(([x, y]) => [x - cx, y - cy, 1]);  // m1 左上、m2 右上、m4 右下、m3 左下
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const k2 = dot(cross(m1, m4), m3) / dot(cross(m2, m4), m3);
  const k3 = dot(cross(m1, m4), m2) / dot(cross(m3, m4), m2);
  if (!Number.isFinite(k2) || !Number.isFinite(k3)) return null;
  const n2 = m2.map((v, i) => k2 * v - m1[i]), n3 = m3.map((v, i) => k3 * v - m1[i]);
  const ratioAt = (f) => {
    const a = Math.sqrt((n2[0] ** 2 + n2[1] ** 2) / f ** 2 + n2[2] ** 2);
    const b = Math.sqrt((n3[0] ** 2 + n3[1] ** 2) / f ** 2 + n3[2] ** 2);
    return a >= b ? a / b : b / a;
  };
  const L = Math.max(width, height);
  const f2 = -(n2[0] * n3[0] + n2[1] * n3[1]) / (n2[2] * n3[2]);
  if (Number.isFinite(f2) && f2 > (0.5 * L) ** 2 && f2 < (2.5 * L) ** 2 && Math.abs(n2[2] * n3[2]) > 1e-4) {
    return ratioAt(Math.sqrt(f2));
  }
  let best = null;
  for (let k = 0.6; k <= 1.3001; k += 0.05) {
    const r = ratioAt(k * L);
    if (best === null || Math.abs(r - target) < Math.abs(best - target)) best = r;
  }
  return best;
}

/** 依四邊形內的相對位置（u, v，0–1）取樣 RGBA 像素：平均亮度、亮度標準差、平均彩度（RGB 最大減最小）。 */
function sampleQuad(rgba, quad, uv) {
  const h = homography([[0, 0], [1, 0], [1, 1], [0, 1]], quad);
  const d = rgba.data, w = rgba.cols, H = rgba.rows;
  const grays = [];
  let chroma = 0;
  for (const p of uv) {
    const [x, y] = applyH(h, p);
    const xi = Math.round(x), yi = Math.round(y);
    if (xi < 0 || yi < 0 || xi >= w || yi >= H) continue;
    const o = (yi * w + xi) * 4, r = d[o], g = d[o + 1], b = d[o + 2];
    grays.push(0.299 * r + 0.587 * g + 0.114 * b);
    chroma += Math.max(r, g, b) - Math.min(r, g, b);
  }
  if (grays.length < uv.length * 0.6) return null;
  const mean = grays.reduce((a, b) => a + b, 0) / grays.length;
  const sd = Math.sqrt(grays.reduce((a, b) => a + (b - mean) ** 2, 0) / grays.length);
  return { mean, sd, chroma: chroma / grays.length };
}
const INSIDE_UV = [], RING_UV = [];
for (let i = 0; i <= 8; i++) for (let j = 0; j <= 8; j++) INSIDE_UV.push([0.15 + 0.7 * i / 8, 0.15 + 0.7 * j / 8]);
for (let i = 0; i <= 10; i++) { const t = i / 10; RING_UV.push([t, -0.08], [t, 1.08], [-0.08, t], [1.08, t]); }

/** A4 白紙的顏色特徵：內部低彩度、均勻，且明顯比四周亮（用相對亮度判斷，光線偏暗也適用）。 */
function looksLikeWhitePaper(rgba, quad) {
  const inside = sampleQuad(rgba, quad, INSIDE_UV), ring = sampleQuad(rgba, quad, RING_UV);
  if (!inside || !ring) return false;
  return inside.chroma < 0.25 * inside.mean + 8 && inside.sd < 0.18 * inside.mean + 6 && inside.mean > ring.mean * 1.25 + 8;
}

/** 用輪廓點擬合四條邊的直線，交點作為精確角點（子像素）。點數不足時保留原本的頂點。 */
export function refineCorners(quad, contour) {
  const lines = [];
  for (let i = 0; i < 4; i++) {
    const a = quad[i], b = quad[(i + 1) % 4];
    const len = dist(a, b);
    const ux = (b[0] - a[0]) / len, uy = (b[1] - a[1]) / len;
    const tol = Math.max(2, 0.03 * len);
    const pts = contour.filter(([x, y]) => {
      const t = ((x - a[0]) * ux + (y - a[1]) * uy) / len;
      const d = Math.abs((x - a[0]) * uy - (y - a[1]) * ux);
      return t > 0.15 && t < 0.85 && d < tol;
    });
    if (pts.length < 5) return quad;
    // 最小平方直線（主成分方向）
    const mx = pts.reduce((s, p) => s + p[0], 0) / pts.length, my = pts.reduce((s, p) => s + p[1], 0) / pts.length;
    let sxx = 0, sxy = 0, syy = 0;
    for (const [x, y] of pts) { sxx += (x - mx) ** 2; sxy += (x - mx) * (y - my); syy += (y - my) ** 2; }
    const th = 0.5 * Math.atan2(2 * sxy, sxx - syy);
    lines.push({ p: [mx, my], d: [Math.cos(th), Math.sin(th)] });
  }
  const out = [];
  for (let i = 0; i < 4; i++) {
    const L1 = lines[(i + 3) % 4], L2 = lines[i];  // 角 i 是邊 i-1 與邊 i 的交點
    const den = L1.d[0] * L2.d[1] - L1.d[1] * L2.d[0];
    if (Math.abs(den) < 1e-6) return quad;
    const t = ((L2.p[0] - L1.p[0]) * L2.d[1] - (L2.p[1] - L1.p[1]) * L2.d[0]) / den;
    const c = [L1.p[0] + t * L1.d[0], L1.p[1] + t * L1.d[1]];
    if (dist(c, quad[i]) > 0.1 * Math.min(dist(quad[i], quad[(i + 1) % 4]), dist(quad[i], quad[(i + 3) % 4])) + 3) return quad;
    out.push(c);
  }
  return out;
}

/** 四邊形附近（外擴 8%）的邊緣像素座標，用來精修角點。edges 為 Canny 結果（未膨脹，邊緣位置不偏移）。 */
function edgePointsNear(edges, quad) {
  const xs = quad.map((p) => p[0]), ys = quad.map((p) => p[1]);
  const mx = (Math.max(...xs) - Math.min(...xs)) * 0.08 + 4, my = (Math.max(...ys) - Math.min(...ys)) * 0.08 + 4;
  const x0 = Math.max(0, Math.floor(Math.min(...xs) - mx)), x1 = Math.min(edges.cols - 1, Math.ceil(Math.max(...xs) + mx));
  const y0 = Math.max(0, Math.floor(Math.min(...ys) - my)), y1 = Math.min(edges.rows - 1, Math.ceil(Math.max(...ys) + my));
  const out = [], d = edges.data, w = edges.cols;
  for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) if (d[y * w + x]) out.push([x, y]);
  return out;
}

/** 輪廓近似成四邊形；不是凸四邊形時回傳 null。 */
function approxQuad(cv, contour, eps) {
  const approx = new cv.Mat();
  try {
    cv.approxPolyDP(contour, approx, eps * cv.arcLength(contour, true), true);
    if (approx.rows !== 4) return null;
    const q = matToPoints(approx);
    return isConvex(q) ? q : null;
  } finally { approx.delete(); }
}

function readImage(cv, image) {
  const rgba = image instanceof ImageData ? cv.matFromImageData(image) : cv.imread(image);
  const gray = new cv.Mat();
  cv.cvtColor(rgba, gray, cv.COLOR_RGBA2GRAY);
  return { rgba, gray };
}

// ---------- 校正標記 ----------
function findMarker(cv, gray, edges) {
  const minSide = 30;
  const bin = new cv.Mat(), contours = new cv.MatVector(), hier = new cv.Mat();
  const block = Math.max(31, (Math.round(Math.min(gray.cols, gray.rows) / 12) | 1));
  try {
    cv.adaptiveThreshold(gray, bin, 255, cv.ADAPTIVE_THRESH_MEAN_C, cv.THRESH_BINARY_INV, block, 10);
    cv.findContours(bin, contours, hier, cv.RETR_TREE, cv.CHAIN_APPROX_NONE);
    const H = hier.data32S;  // 每個輪廓 [next, prev, firstChild, parent]
    let best = null;
    for (let i = 0; i < contours.size(); i++) {
      const c = contours.get(i);
      const area = cv.contourArea(c);
      if (area < minSide * minSide) continue;
      const quad = approxQuad(cv, c, 0.03);
      if (!quad) continue;
      // 第二層（白色）與第三層（黑色中心）
      let ok = false;
      for (let ch = H[i * 4 + 2]; ch >= 0 && !ok; ch = H[ch * 4]) {
        const r1 = cv.contourArea(contours.get(ch)) / area;
        if (r1 < INNER_AREA * 0.6 || r1 > INNER_AREA * 1.35) continue;
        if (!approxQuad(cv, contours.get(ch), 0.04)) continue;
        for (let g = H[ch * 4 + 2]; g >= 0; g = H[g * 4]) {
          const r2 = cv.contourArea(contours.get(g)) / area;
          if (r2 > CENTER_AREA * 0.45 && r2 < CENTER_AREA * 1.8 && approxQuad(cv, contours.get(g), 0.06)) { ok = true; break; }
        }
      }
      if (!ok) continue;
      if (!best || area > best.area) best = { area, quad, contour: matToPoints(c) };
    }
    if (!best) return null;
    const q = orderCorners(best.quad);
    return { corners: refineCorners(q, edgePointsNear(edges, q)), score: 1 };
  } finally { bin.delete(); contours.delete(); hier.delete(); }
}

// ---------- A4 紙：找還原後長寬比相符、顏色像白紙的四邊形 ----------
function findRect(cv, gray, rgba, edges, { aspectTarget, aspectTol, minAreaFrac, maxAreaFrac, eps, whitePaper }) {
  const imgArea = gray.cols * gray.rows;
  const candidates = [];
  const blur = new cv.Mat();
  cv.GaussianBlur(gray, blur, new cv.Size(5, 5), 0);
  const tryMask = (mask) => {
    const contours = new cv.MatVector(), hier = new cv.Mat();
    try {
      cv.findContours(mask, contours, hier, cv.RETR_LIST, cv.CHAIN_APPROX_NONE);
      for (let i = 0; i < contours.size(); i++) {
        const c = contours.get(i);
        const area = cv.contourArea(c);
        if (area < minAreaFrac * imgArea || area > maxAreaFrac * imgArea) continue;
        let quad = null;
        for (const e of eps) { quad = approxQuad(cv, c, e); if (quad) break; }
        if (!quad) continue;
        if (aspect(quad) > 4) continue;
        if (polyArea(quad) < 0.85 * area) continue;  // 輪廓要接近四邊形（不是 L 形等）
        const q = orderCorners(quad);
        const ar = rectAspect(q, gray.cols, gray.rows, aspectTarget);
        if (ar === null || Math.abs(ar / aspectTarget - 1) > aspectTol) continue;
        if (whitePaper && !looksLikeWhitePaper(rgba, q)) continue;
        candidates.push({ area, quad: q, ar });
      }
    } finally { contours.delete(); hier.delete(); }
  };
  const m1 = new cv.Mat(), m2 = new cv.Mat(), kernel = cv.getStructuringElement(cv.MORPH_RECT, new cv.Size(5, 5));
  try {
    // 1) 亮區（白紙）：Otsu 二值化 + 閉運算
    cv.threshold(blur, m1, 0, 255, cv.THRESH_BINARY + cv.THRESH_OTSU);
    cv.morphologyEx(m1, m1, cv.MORPH_CLOSE, kernel);
    tryMask(m1);
    // 2) 邊緣（與背景對比不足的紙）：Canny + 膨脹
    cv.dilate(edges, m2, kernel);
    tryMask(m2);
  } finally { m1.delete(); m2.delete(); kernel.delete(); blur.delete(); }
  if (!candidates.length) return null;
  // 長寬比越接近越優先；差不多時取面積較大的（同一物體的內外輪廓取外側）
  for (const c of candidates) c.score = -Math.abs(c.ar / aspectTarget - 1) / aspectTol + 0.5 * Math.sqrt(c.area / imgArea);
  candidates.sort((a, b) => b.score - a.score);
  const best = candidates[0];
  return { corners: refineCorners(best.quad, edgePointsNear(edges, best.quad)), score: best.score };
}

const RULES = {
  a4: { aspectTarget: 29.7 / 21.0, aspectTol: 0.04, minAreaFrac: 0.01, maxAreaFrac: 0.85, eps: [0.02, 0.03], whitePaper: true },
};

/** 這些參考物會嘗試自動辨識；其餘（卡片）一律手動對準四個角。 */
export const AUTO_DETECT = new Set(["marker10", "marker18", "a4"]);

/** 在影像（ImageData 或 canvas）中找參考物。
 *  回傳 { found: true, corners, brightness } 或 { found: false, reason, brightness, manual? }。
 *  manual: true 表示這種參考物不自動辨識，直接請使用者手動對準。 */
const TOO_DARK = "畫面太暗，請到光線充足的地方或開燈後再拍";
export function detectReference(cv, image, reference) {
  if (reference === "card") {
    return { found: false, manual: true, reason: "卡片沒有可靠的自動辨識特徵，請拖曳四個角對準卡片的四個角（可用放大鏡微調）" };
  }
  const { rgba, gray } = readImage(cv, image);
  const edges = new cv.Mat(), blur = new cv.Mat();
  try {
    const brightness = cv.mean(gray)[0];
    if (brightness < 20) return { found: false, brightness, reason: TOO_DARK };
    cv.GaussianBlur(gray, blur, new cv.Size(5, 5), 0);
    cv.Canny(blur, edges, 40, 120);
    let r = null;
    if (reference === "marker10" || reference === "marker18") r = findMarker(cv, gray, edges);
    else if (RULES[reference]) r = findRect(cv, gray, rgba, edges, RULES[reference]);
    else return { found: false, brightness, reason: "不支援的參考物" };
    if (!r) {
      if (brightness < 50) return { found: false, brightness, reason: `找不到參考物，${TOO_DARK}。也可以手動對準四個角。` };
      const tip = { marker10: "請確認整張校正標記都在畫面內、沒有反光或被遮住",
        marker18: "請確認整張校正標記都在畫面內、沒有反光或被遮住",
        a4: "請把 A4 紙放在顏色較深的背景上，四個角都要入鏡" }[reference];
      return { found: false, brightness, reason: `找不到參考物：${tip}。也可以手動對準四個角。` };
    }
    return { found: true, brightness, corners: r.corners.map(([x, y]) => [Math.round(x * 100) / 100, Math.round(y * 100) / 100]) };
  } finally { rgba.delete(); gray.delete(); edges.delete(); blur.delete(); }
}
