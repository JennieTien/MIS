// 可列印的校正標記（拍照測量用的參考物）。以 CSS 的 mm 單位排版：列印時選「實際大小／100%」即為正確尺寸。
// 圖案：黑色外框 → 白色 → 黑色中心方塊（比例需與 marker_detect.js 的 MARKER_DESIGN 一致）。
import { esc } from "../ui.js";

const SIZES = { 10: { mm: 100, label: "小標記 10 × 10 cm", use: "電風扇、電鍋、檯燈等小東西（約 1.5 公尺以內）" },
  18: { mm: 180, label: "大標記 18 × 18 cm", use: "書桌、衣櫃、床架等大型家具" } };

export async function render(view, { query }) {
  view.className = "view narrow marker-page";
  const size = query.get("size") === "18" ? 18 : 10;
  const s = SIZES[size];
  view.innerHTML = `
    <div class="no-print stack">
      <h1 class="page-title">列印校正標記<span class="en">Calibration Marker</span></h1>
      <div class="method-pick">${Object.entries(SIZES).map(([k, v]) => `<a class="method-card ${+k === size ? "on" : ""}" href="#/marker?size=${k}">
        <strong>${esc(v.label)}</strong><span class="small muted">${esc(v.use)}</span></a>`).join("")}</div>
      <ol class="small" style="line-height:1.8;padding-left:20px">
        <li>按「列印」，紙張選 <strong>A4</strong>，縮放選 <strong>實際大小／100%</strong>（不要選「符合頁面」）</li>
        <li>印好後用尺量紙上的檢查線，必須是 <strong>10 cm</strong>；不是的話代表印表機有縮放，量出來的尺寸會不準</li>
        <li>測量時把標記平貼在商品要量的那一面（正面量寬和高、側面量長），不要彎折</li>
      </ol>
      <button class="btn block" id="print">列印</button>
    </div>
    <div class="print-sheet" aria-label="${esc(s.label)}">
      <div class="marker" style="width:${s.mm}mm" id="marker-art">
        <div class="marker-white"><div class="marker-center"></div></div>
      </div>
      <div class="marker-caption">NCCU Dorm Market 校正標記・外框 ${size} × ${size} cm・請平貼在要測量的平面上</div>
      <div class="check-line" style="width:100mm"><span></span></div>
      <div class="marker-caption">↑ 檢查線：印好後用尺量，必須是 10 cm</div>
    </div>`;
  view.querySelector("#print").addEventListener("click", () => window.print());
}
