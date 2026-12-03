// 智慧相機的即時畫質檢查（純計算，不是 AI，不判斷商品新舊）。
// 輸入：畫面中央 60%（商品框）縮成 240 px 寬的灰階影像（Uint8 陣列，長度 w*h，值 0–255）。
// 只取中央是為了保留細節：整個畫面縮太小會把模糊抹掉。
// 門檻是經驗值，可依實機測試調整；只用來提示拍攝，不影響後端判斷。

export const THRESHOLDS = {
  dark: 60,          // 平均亮度低於此值 → 太暗（與後端照片檢查相同）
  bright: 215,       // 平均亮度高於此值 → 過曝（與後端照片檢查相同）
  clipped: 0.25,     // 超過 25% 像素接近全白 → 反光或過曝
  sharp: 50,         // 拉普拉斯變異數低於此值 → 模糊（以 240 px 寬的中央取樣計算；1600 px 照片約模糊半徑 6 px 以上）
  motion: 12,        // 與前一幀的平均差異高於此值 → 晃動
};

/** 把 RGBA 像素轉成灰階（ITU-R BT.601）。 */
export function toGray(rgba, w, h) {
  const g = new Uint8Array(w * h);
  for (let i = 0, j = 0; j < g.length; i += 4, j++) {
    g[j] = (rgba[i] * 299 + rgba[i + 1] * 587 + rgba[i + 2] * 114) / 1000;
  }
  return g;
}

/** 計算單一畫面的亮度、過曝比例、清晰度。 */
export function frameStats(gray, w, h) {
  let sum = 0, clipped = 0;
  for (let i = 0; i < gray.length; i++) {
    sum += gray[i];
    if (gray[i] >= 250) clipped++;
  }
  // 拉普拉斯（4 鄰點）變異數：邊緣越清楚數值越大
  let n = 0, mean = 0, m2 = 0;
  for (let y = 1; y < h - 1; y++) {
    for (let x = 1; x < w - 1; x++) {
      const i = y * w + x;
      const v = gray[i - 1] + gray[i + 1] + gray[i - w] + gray[i + w] - 4 * gray[i];
      n++;
      const d = v - mean;
      mean += d / n;
      m2 += d * (v - mean);
    }
  }
  return { brightness: sum / gray.length, clipped: clipped / gray.length, sharpness: n > 1 ? m2 / (n - 1) : 0 };
}

/** 與前一幀的平均絕對差異（判斷手是否在晃）。 */
export function motionBetween(prev, cur) {
  if (!prev || prev.length !== cur.length) return 0;
  let s = 0;
  for (let i = 0; i < cur.length; i++) s += Math.abs(cur[i] - prev[i]);
  return s / cur.length;
}

/** 回傳各項檢查結果與給使用者的提示。 */
export function assess(stats, motion = 0, t = THRESHOLDS) {
  const checks = {
    light: stats.brightness >= t.dark && stats.brightness <= t.bright && stats.clipped <= t.clipped,
    sharp: stats.sharpness >= t.sharp,
    steady: motion <= t.motion,
  };
  const hints = [];
  if (stats.brightness < t.dark) hints.push("太暗：請移到光線充足處或開燈");
  else if (stats.brightness > t.bright) hints.push("過亮：請避開直射光");
  else if (stats.clipped > t.clipped) hints.push("反光：請換個角度避開反光");
  if (!checks.steady) hints.push("晃動中：請拿穩手機");
  else if (!checks.sharp) hints.push("不夠清楚：請對焦（點一下畫面）或稍微拉遠");
  return { ok: checks.light && checks.sharp && checks.steady, checks, hints };
}
