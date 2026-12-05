// 照片點位編輯器（拍照測量用）：在照片上拖曳參考物的四個角、點選商品兩端，拖曳時顯示放大鏡。
// 所有座標都是「照片像素」座標（與上傳給後端的照片一致），顯示縮放只影響畫面。
// 拖曳既有的點時，點會跟著手指「相對移動」，不會跳到手指下方被擋住；放大鏡顯示點所在位置的局部放大。

const HANDLE_R = 11;    // 控制點半徑（CSS px）
const HIT_R = 28;       // 手指點擊判定半徑（CSS px）
const LOUPE = 132;      // 放大鏡直徑（CSS px）
const LOUPE_ZOOM = 3;   // 放大鏡相對於畫面顯示的倍率

export class PhotoEditor {
  /** host：放置畫布的元素；photo：{ bitmap, width, height }。
   *  onChange()：點位改變（拖曳結束、新增點）時呼叫。 */
  constructor(host, photo, { onChange = () => {}, maxHeightRatio = 0.62 } = {}) {
    this.photo = photo;
    this.onChange = onChange;
    this.maxHeightRatio = maxHeightRatio;
    this.quad = null;            // [[x,y] ×4]：參考物四角（左上、右上、右下、左下）
    this.quadEditable = false;
    this.quadOk = true;          // false 時畫成橘色（例如太小、太斜）
    this.guide = null;           // [[x,y] ×4]：拍攝時的定位框（虛線，只供比對，不可拖曳）
    this.points = [];            // 商品兩端
    this.pointsEditable = false;
    this.label = "";             // 顯示在量測線中間的文字
    this.canvas = document.createElement("canvas");
    this.canvas.className = "pe-canvas";
    this.canvas.setAttribute("role", "img");
    this.loupe = document.createElement("canvas");
    this.loupe.className = "pe-loupe hidden";
    host.innerHTML = "";
    host.append(this.canvas, this.loupe);
    this.drag = null;
    this._bind();
    this._resize = () => this.layout();
    window.addEventListener("resize", this._resize);
    this.layout();
  }

  destroy() { window.removeEventListener("resize", this._resize); }

  layout() {
    const host = this.canvas.parentElement;
    const availW = Math.max(200, host.clientWidth || 360);
    const availH = Math.max(240, window.innerHeight * this.maxHeightRatio);
    this.scale = Math.min(availW / this.photo.width, availH / this.photo.height);
    const cssW = Math.round(this.photo.width * this.scale), cssH = Math.round(this.photo.height * this.scale);
    const dpr = Math.min(window.devicePixelRatio || 1, 3);
    this.canvas.style.width = cssW + "px";
    this.canvas.style.height = cssH + "px";
    this.canvas.width = Math.round(cssW * dpr);
    this.canvas.height = Math.round(cssH * dpr);
    this.dpr = dpr;
    this.loupe.width = Math.round(LOUPE * dpr);
    this.loupe.height = Math.round(LOUPE * dpr);
    this.loupe.style.width = this.loupe.style.height = LOUPE + "px";
    this.draw();
  }

  /** 照片像素 → 畫布 CSS px */
  toView([x, y]) { return [x * this.scale, y * this.scale]; }

  _eventPoint(e) {
    const r = this.canvas.getBoundingClientRect();
    return [(e.clientX - r.left) / this.scale, (e.clientY - r.top) / this.scale];
  }

  _clamp([x, y]) {
    return [Math.min(Math.max(x, 0), this.photo.width), Math.min(Math.max(y, 0), this.photo.height)];
  }

  _handles() {
    const out = [];
    if (this.quad && this.quadEditable) this.quad.forEach((p, i) => out.push({ list: this.quad, i }));
    if (this.pointsEditable) this.points.forEach((p, i) => out.push({ list: this.points, i }));
    return out;
  }

  _bind() {
    const c = this.canvas;
    c.addEventListener("pointerdown", (e) => {
      const p = this._eventPoint(e);
      let best = null, bestD = HIT_R / this.scale;
      for (const h of this._handles()) {
        const q = h.list[h.i];
        const d = Math.hypot(q[0] - p[0], q[1] - p[1]);
        if (d < bestD) { best = h; bestD = d; }
      }
      if (!best && this.pointsEditable && this.points.length < 2) {
        this.points.push(this._clamp(p));
        best = { list: this.points, i: this.points.length - 1 };
      }
      if (!best) return;
      e.preventDefault();
      c.setPointerCapture(e.pointerId);
      const q = best.list[best.i];
      this.drag = { ...best, off: [q[0] - p[0], q[1] - p[1]], id: e.pointerId };
      this._showLoupe(e);
      this.draw();
    });
    c.addEventListener("pointermove", (e) => {
      if (!this.drag || e.pointerId !== this.drag.id) return;
      e.preventDefault();
      const p = this._eventPoint(e);
      this.drag.list[this.drag.i] = this._clamp([p[0] + this.drag.off[0], p[1] + this.drag.off[1]]);
      this._showLoupe(e);
      this.draw();
      this.onMove?.();
    });
    const end = (e) => {
      if (!this.drag || e.pointerId !== this.drag.id) return;
      this.drag = null;
      this.loupe.classList.add("hidden");
      this.draw();
      this.onChange();
    };
    c.addEventListener("pointerup", end);
    c.addEventListener("pointercancel", end);
  }

  _showLoupe(e) {
    const q = this.drag.list[this.drag.i];
    const L = this.loupe, ctx = L.getContext("2d"), d = this.dpr;
    const src = LOUPE / (this.scale * LOUPE_ZOOM);   // 放大鏡涵蓋的照片範圍（像素）
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = "#000";
    ctx.fillRect(0, 0, L.width, L.height);
    ctx.drawImage(this.photo.bitmap, q[0] - src / 2, q[1] - src / 2, src, src, 0, 0, L.width, L.height);
    // 放大鏡內也畫出參考物邊線與量測線，方便對齊
    const k = L.width / src;
    const map = ([x, y]) => [(x - q[0] + src / 2) * k, (y - q[1] + src / 2) * k];
    ctx.lineWidth = 1.5 * d;
    if (this.quad) {
      ctx.strokeStyle = this.quadOk ? "#5BE37A" : "#F5A623";
      ctx.beginPath();
      this.quad.forEach((p, i) => { const [x, y] = map(p); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
      ctx.closePath();
      ctx.stroke();
    }
    if (this.points.length === 2) {
      ctx.strokeStyle = "#FF4D6D";
      ctx.beginPath();
      ctx.moveTo(...map(this.points[0]));
      ctx.lineTo(...map(this.points[1]));
      ctx.stroke();
    }
    // 十字準星（中心就是被拖曳的點）
    const m = L.width / 2;
    ctx.strokeStyle = "#fff";
    ctx.lineWidth = 1 * d;
    ctx.beginPath();
    ctx.moveTo(m - 14 * d, m); ctx.lineTo(m - 4 * d, m); ctx.moveTo(m + 4 * d, m); ctx.lineTo(m + 14 * d, m);
    ctx.moveTo(m, m - 14 * d); ctx.lineTo(m, m - 4 * d); ctx.moveTo(m, m + 4 * d); ctx.lineTo(m, m + 14 * d);
    ctx.stroke();
    ctx.restore();
    // 放在手指左上方；靠近畫面上緣時改放下方
    let left = e.clientX - LOUPE - 18, top = e.clientY - LOUPE - 36;
    if (left < 6) left = e.clientX + 18;
    if (top < 6) top = e.clientY + 36;
    L.style.left = left + "px";
    L.style.top = top + "px";
    L.classList.remove("hidden");
  }

  draw() {
    const ctx = this.canvas.getContext("2d"), d = this.dpr;
    ctx.setTransform(d, 0, 0, d, 0, 0);
    const w = this.photo.width * this.scale, h = this.photo.height * this.scale;
    ctx.clearRect(0, 0, w, h);
    ctx.drawImage(this.photo.bitmap, 0, 0, w, h);
    if (this.guide) {
      const path = () => {
        ctx.beginPath();
        this.guide.forEach((p, i) => { const [x, y] = this.toView(p); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
        ctx.closePath();
      };
      ctx.save();
      ctx.setLineDash([7, 5]);
      path(); ctx.lineWidth = 4; ctx.strokeStyle = "rgba(0,0,0,.45)"; ctx.stroke();      // 深色外框：淺色照片上也看得到
      path(); ctx.lineWidth = 2; ctx.strokeStyle = "rgba(255,255,255,.95)"; ctx.stroke();
      ctx.restore();
    }
    if (this.quad) {
      const col = this.quadOk ? "#5BE37A" : "#F5A623";
      ctx.beginPath();
      this.quad.forEach((p, i) => { const [x, y] = this.toView(p); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
      ctx.closePath();
      ctx.fillStyle = this.quadOk ? "rgba(91,227,122,.16)" : "rgba(245,166,35,.16)";
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = col;
      ctx.stroke();
      if (this.quadEditable) {
        this.quad.forEach((p, i) => this._handle(ctx, this.toView(p), col, this.drag?.list === this.quad && this.drag.i === i, String(i + 1)));
      }
    }
    if (this.points.length) {
      const v = this.points.map((p) => this.toView(p));
      if (v.length === 2) {
        ctx.lineWidth = 3;
        ctx.strokeStyle = "#FF4D6D";
        ctx.beginPath();
        ctx.moveTo(...v[0]);
        ctx.lineTo(...v[1]);
        ctx.stroke();
        if (this.label) {
          const mx = (v[0][0] + v[1][0]) / 2, my = (v[0][1] + v[1][1]) / 2;
          ctx.font = "600 14px system-ui, sans-serif";
          const tw = ctx.measureText(this.label).width;
          ctx.fillStyle = "rgba(0,0,0,.72)";
          ctx.fillRect(mx - tw / 2 - 7, my - 24, tw + 14, 22);
          ctx.fillStyle = "#fff";
          ctx.textAlign = "center";
          ctx.fillText(this.label, mx, my - 8);
          ctx.textAlign = "start";
        }
      }
      v.forEach((p, i) => this._handle(ctx, p, "#FF4D6D", this.drag?.list === this.points && this.drag.i === i, i ? "B" : "A"));
    }
  }

  _handle(ctx, [x, y], color, active, text) {
    ctx.beginPath();
    ctx.arc(x, y, active ? HANDLE_R + 3 : HANDLE_R, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(0,0,0,.35)";
    ctx.fill();
    ctx.lineWidth = 2.5;
    ctx.strokeStyle = color;
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(x, y, 2, 0, Math.PI * 2);
    ctx.fillStyle = "#fff";
    ctx.fill();
    ctx.font = "700 11px system-ui, sans-serif";
    ctx.fillStyle = color;
    ctx.fillText(text, x + HANDLE_R + 3, y - HANDLE_R + 2);
  }
}
