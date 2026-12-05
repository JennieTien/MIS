// 參考物定位框（相機預覽左下角）：協助使用者把 A4 紙或卡片擺在固定位置，拍出參考物夠大、方向一致的照片。
// 重要：定位框只是擺放的視覺引導，計算一律使用照片中「辨識到（或使用者對準）」的參考物四角，
//       不會把定位框的像素尺寸當成參考物的實際尺寸（照片有透視變形，紙也不一定剛好貼齊框）。
// 座標：定位框以「照片的比例座標」（0–1）保存，與相機解析度、畫面縮放無關；
//       顯示時換算成畫面 px，拍照後換算成照片像素，三者一致。
import { orderCorners } from "./photo_measure_math.js";

// 實際尺寸（cm）：A4 210 × 297 mm；國際標準卡片 ISO/IEC 7810 ID-1 85.6 × 53.98 mm
// box：定位框最大可以佔可用畫面寬、高的比例；portrait：預設直放（高 > 寬）
export const GUIDE_SPEC = {
  a4: { long: 29.7, short: 21.0, box: [0.36, 0.5], portrait: true, label: "A4" },
  card: { long: 8.56, short: 5.398, box: [0.34, 0.26], portrait: false, label: "卡片" },
};
const MARGIN = 0.04;   // 與畫面邊緣的距離（可用區域短邊的比例）

/** 定位框的寬 / 高（依實際尺寸，不可任意比例）。 */
export function guideAspect(ref, portrait = GUIDE_SPEC[ref].portrait) {
  const g = GUIDE_SPEC[ref];
  return portrait ? g.short / g.long : g.long / g.short;
}

/** 在可用區域 area {x, y, w, h}（畫面 px）的左下角放定位框，回傳 {x, y, w, h}。 */
export function placeGuide(ref, portrait, area) {
  const g = GUIDE_SPEC[ref], r = guideAspect(ref, portrait);
  const maxW = area.w * g.box[0], maxH = area.h * g.box[1];
  const w = Math.min(maxW, maxH * r), h = w / r;
  const m = MARGIN * Math.min(area.w, area.h);
  return { x: area.x + m, y: area.y + area.h - m - h, w, h };
}

/** 畫面上的定位框 → 照片比例座標（content：影片實際顯示的範圍，畫面 px）。 */
export function toNorm(rect, content) {
  return { x: (rect.x - content.x) / content.w, y: (rect.y - content.y) / content.h, w: rect.w / content.w, h: rect.h / content.h };
}

/** 照片比例座標 → 照片像素的四個角（左上、右上、右下、左下）。 */
export function normToQuad(n, width, height) {
  const x0 = n.x * width, y0 = n.y * height, x1 = (n.x + n.w) * width, y1 = (n.y + n.h) * height;
  return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
}

const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);

/** 參考物四角與定位框的對齊程度（兩者同一個座標系）。
 *  offset：對應角點的最大距離 ÷ 定位框對角線；level：good（≤ 12%）/ near（≤ 30%）/ off。
 *  rotated：參考物的方向（直放或橫放）與定位框不同。 */
export function alignment(quad, guideQuad) {
  const [tl, tr, br, bl] = orderCorners(quad);
  const g = guideQuad;
  const diag = dist(g[0], g[2]);
  const offset = Math.max(dist(tl, g[0]), dist(tr, g[1]), dist(br, g[2]), dist(bl, g[3])) / diag;
  const horiz = (dist(tl, tr) + dist(bl, br)) / 2, vert = (dist(tl, bl) + dist(tr, br)) / 2;
  const guidePortrait = dist(g[0], g[3]) > dist(g[0], g[1]);
  const rotated = (vert > horiz) !== guidePortrait;
  const level = offset <= 0.12 ? "good" : offset <= 0.3 ? "near" : "off";
  return { offset: Math.round(offset * 1000) / 1000, level, rotated };
}

/** 給使用者看的對齊說明。 */
export function alignmentText(a, ref) {
  const what = ref === "card" ? "卡片" : "紙張";
  if (a.rotated) return `${what}方向與定位框不同：可以按「↻ 直放／橫放」切換定位框，或轉動${what}`;
  if (a.level === "good") return `${what}已對齊定位框`;
  if (a.level === "near") return `${what}接近定位框，請讓邊緣再貼齊框線`;
  return `${what}沒有在左下角定位框內，請移進框內並對齊框線`;
}
