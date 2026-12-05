// 尺寸測量的純計算（不碰 DOM、不碰 WebXR）：手動輸入驗證、AR 幾何計算、3D 點投影到螢幕。
// tests/test_ar_math.py 以 quickjs 直接執行這個檔案測試。

export const MAX_CM = 500;

/** 驗證手動輸入的一邊（cm）。回傳 { value } 或 { error }。只接受正數，四捨五入到 0.1 cm。 */
export function parseDim(raw) {
  const s = String(raw ?? "").trim().replace(/\s*cm$/i, "");
  if (!s) return { error: "請填寫" };
  if (/^-\s*\d/.test(s)) return { error: "必須大於 0" };
  if (!/^\d+(\.\d+)?$/.test(s)) return { error: "請輸入數字（例如 60 或 42.5）" };
  const v = Math.round(parseFloat(s) * 10) / 10;
  if (!(v > 0)) return { error: "必須大於 0" };
  if (v > MAX_CM) return { error: `不可超過 ${MAX_CM} cm` };
  return { value: v };
}

/** 兩個 3D 點（公尺）的直線距離，回傳 cm（小數一位）。 */
export function distanceCm(a, b) {
  return Math.round(Math.hypot(b.x - a.x, b.y - a.y, b.z - a.z) * 1000) / 10;
}

/** 由 XRRigidTransform.matrix（4×4，column-major）取得手機鏡頭位置與正前方方向（-Z）。 */
export function viewerRay(m) {
  const dx = -m[8], dy = -m[9], dz = -m[10];
  const n = Math.hypot(dx, dy, dz) || 1;
  return { origin: { x: m[12], y: m[13], z: m[14] }, dir: { x: dx / n, y: dy / n, z: dz / n } };
}

/** 高度量測（垂直射線法）：通過底部點 base 的垂直線，與手機鏡頭視線最接近的位置有多高。
 *  使用者先點商品底部所在的地面，再把準心對準商品最高處；不需要商品頂端被偵測成平面。
 *  前提：參考座標系的 Y 軸是重力方向（Chrome + ARCore 的 local 座標系如此）。
 *  回傳 cm（小數一位）；視線幾乎垂直、交點在鏡頭後方或低於底部時回傳 null。 */
export function verticalHeightCm(base, origin, dir) {
  const w0 = { x: origin.x - base.x, y: origin.y - base.y, z: origin.z - base.z };
  const a = dir.x * dir.x + dir.y * dir.y + dir.z * dir.z;
  const b = dir.y;              // dir · (0,1,0)
  const d = dir.x * w0.x + dir.y * w0.y + dir.z * w0.z;
  const e = w0.y;               // (0,1,0) · w0
  const denom = a - b * b;      // c = 1
  if (denom < 0.02) return null; // 視線與垂直線幾乎平行（手機直直朝上或朝下）
  const s = (b * e - d) / denom; // 視線上的位置
  const t = (a * e - b * d) / denom; // 垂直線上的高度（公尺）
  if (s <= 0 || t <= 0.005) return null;
  return Math.round(t * 1000) / 10;
}

/** 把 3D 點投影到螢幕座標（px）。proj、view 為 column-major 4×4。點在鏡頭後方時回傳 null。 */
export function project(p, proj, view, width, height) {
  const v = mul(view, [p.x, p.y, p.z, 1]);
  const c = mul(proj, v);
  if (c[3] <= 1e-6) return null;
  return { x: (c[0] / c[3] + 1) / 2 * width, y: (1 - c[1] / c[3]) / 2 * height };
}

function mul(m, v) {
  const out = [0, 0, 0, 0];
  for (let r = 0; r < 4; r++) out[r] = m[r] * v[0] + m[4 + r] * v[1] + m[8 + r] * v[2] + m[12 + r] * v[3];
  return out;
}

/** AR 量到的一邊是否合理（cm）。 */
export function plausibleCm(cm) {
  return typeof cm === "number" && cm >= 0.5 && cm <= MAX_CM;
}
