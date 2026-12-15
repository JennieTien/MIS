// 共用 UI 小工具：跳脫、圖示、狀態標籤、倒數、Toast、Modal
export const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const P = {
  home: '<path d="M3 11.5 12 4l9 7.5"/><path d="M5 10v10h5v-6h4v6h5V10"/>',
  plus: '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>',
  ticket: '<path d="M4 7h16v3a2 2 0 0 0 0 4v3H4v-3a2 2 0 0 0 0-4z"/><path d="M14 7v10" stroke-dasharray="2 2"/>',
  cart: '<path d="M3 4h2l2.4 11h10.2L20 7H6.2"/><circle cx="9" cy="19" r="1.4"/><circle cx="17" cy="19" r="1.4"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1-4.5 4.5-6.5 8-6.5s7 2 8 6.5"/>',
  shop: '<path d="M4 9h16l-1 11H5z"/><path d="M8 9V7a4 4 0 0 1 8 0v2"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  camera: '<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/>',
  image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="9.5" r="1.8"/><path d="M21 16l-5-5-9 9"/>',
  heart: '<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/>',
  chevR: '<path d="m9 6 6 6-6 6"/>',
  chevL: '<path d="m15 6-6 6 6 6"/>',
  box: '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9z"/><path d="m4 7.5 8 4.5 8-4.5M12 12v9"/>',
  bag: '<path d="M5 8h14l-1 12H6z"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/>',
  bell: '<path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4z"/><path d="M10 20a2 2 0 0 0 4 0"/>',
  lock: '<rect x="5" y="10" width="14" height="10" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
  download: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
  qr: '<rect x="4" y="4" width="6" height="6"/><rect x="14" y="4" width="6" height="6"/><rect x="4" y="14" width="6" height="6"/><path d="M14 14h2v2h-2zM18 14h2M14 18h2M18 18h2v2"/>',
  ruler: '<path d="m3 17 14-14 4 4L7 21z"/><path d="m7 13 2 2M10 10l2 2M13 7l2 2"/>',
  spark: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6"/>',
  check: '<path d="m5 12.5 4.5 4.5L19 7"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  star: '<path d="m12 3.5 2.6 5.4 5.9.8-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8L3.5 9.7l5.9-.8z"/>',
  staff: '<path d="M4 20V9l8-5 8 5v11"/><path d="M9 20v-6h6v6"/>',
  admin: '<rect x="3" y="4" width="18" height="14" rx="2"/><path d="M7 9h10M7 13h6"/>',
  logout: '<path d="M10 4H5v16h5"/><path d="M15 8l4 4-4 4M19 12H9"/>',
  pin: '<path d="M12 21s-6-5.6-6-11a6 6 0 0 1 12 0c0 5.4-6 11-6 11z"/><circle cx="12" cy="10" r="2.2"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  fridge: '<rect x="6" y="3" width="12" height="18" rx="2"/><path d="M6 10h12M9 6v2M9 13v3"/>',
  fan: '<circle cx="12" cy="9" r="6"/><circle cx="12" cy="9" r="1.2"/><path d="M12 15v5M8 21h8"/>',
  drop: '<path d="M12 3s6 6.5 6 11a6 6 0 0 1-12 0c0-4.5 6-11 6-11z"/>',
  shelf: '<rect x="5" y="3" width="14" height="18" rx="1"/><path d="M5 9h14M5 15h14M11 6h2M11 12h2M11 18h2"/>',
  gift: '<rect x="4" y="9" width="16" height="11"/><path d="M3 9h18M12 9v11M12 9c-2-4-6-4-6-1.5S10 9 12 9zm0 0c2-4 6-4 6-1.5S14 9 12 9z"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
  edit: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m14 6 4 4"/>',
  avatar: '<circle cx="12" cy="8" r="5"/><path d="M2 24c1-6 5.5-9 10-9s9 3 10 9z"/>',
};

export function icon(name, cls = "") {
  return `<svg class="${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${P[name] || ""}</svg>`;
}

export const CAT_ICON = { mini_fridge: "fridge", dehumidifier: "drop", fan: "fan", storage: "shelf", storage_box: "box", hanger: "bag", kitchenware: "box", bedding: "box", other: "box" };
export const SECTION_LABEL = { appliance: "大型家電 Large Appliances", daily: "生活用品 Daily Necessities" };

export function stars(n, max = 5) {
  let s = "";
  for (let i = 1; i <= max; i++) s += icon("star", i <= (n || 0) ? "on" : "");
  return `<span class="stars" aria-label="${n || 0} / ${max}">${s}</span>`;
}

const ITEM_STATUS_TONE = {
  draft: "", pending_review: "info", revision_requested: "warn", review_rejected: "bad",
  listed: "ok", stored: "ok", available: "ok", reserved: "info",
  sold: "", picked_up: "", rejected: "bad", donation: "warn", cancelled: "",
};
export const ITEM_STATUS_LABEL = {
  draft: "草稿 Draft", pending_review: "等待審核 Pending Review", revision_requested: "需要修改 Revision Requested",
  review_rejected: "審核未通過 Rejected", listed: "審核通過・等待入庫", stored: "已入庫・待品管", available: "可預訂",
  reserved: "已預訂", sold: "已售出", picked_up: "已取貨", rejected: "品管未通過", donation: "轉捐贈／回收", cancelled: "已取消",
};
// 庫存狀態（與商品狀態分開；審核通過可以預訂，但不代表已入庫）
const STOCK_TONE = { not_received: "warn", arrived: "warn", stored_pending_qc: "info", in_stock: "ok", released: "" };
export const STOCK_LABEL = { not_received: "尚未入庫", arrived: "已報到・待確認交付", stored_pending_qc: "已入庫・待品管",
  in_stock: "已入庫・品管通過", released: "已出庫" };
export const stockBadge = (s) => (STOCK_LABEL[s] ? `<span class="badge ${STOCK_TONE[s] ?? ""}">${esc(STOCK_LABEL[s])}</span>` : "");
export const REVIEW_LABEL = { pending: "等待審核", approved: "審核通過", rejected: "審核未通過", revision_requested: "要求補件", withdrawn: "已取消申請" };
// 入庫進度（賣家看得懂的說明）。r 為 /api/seller/items 或 /checkin 回傳的 checkins、inventory
export function checkinStatusHTML(it, r = it) {
  const arrived = (r.checkins || []).find((c) => c.status === "arrived");
  const slot = r.inventory?.slot || it.location?.code;
  if (["draft", "pending_review", "revision_requested", "review_rejected"].includes(it.status)) return "審核通過後才會產生入庫 QR Code";
  if (it.status === "listed" || (it.status === "reserved" && ["not_received", "arrived"].includes(it.stock_state)))
    return arrived ? '<span class="badge warn">已報到・待工作人員確認放入儲位</span>' : "尚未入庫・請帶商品到倉庫掃描 QR Code";
  if (it.status === "reserved" && it.stock_state === "stored_pending_qc") return `已入庫${slot ? `（儲位 ${esc(slot)}）` : ""}・等待人工品管`;
  if (it.status === "stored") return `已入庫${slot ? `（儲位 ${esc(slot)}）` : ""}・等待人工品管`;
  if (["available", "reserved"].includes(it.status)) return `已入庫${slot ? `・儲位 ${esc(slot)}` : ""}`;
  if (["sold", "picked_up"].includes(it.status)) return "已交付買家・已出庫";
  if (it.status === "rejected") return "品管未通過・已移出可售庫存";
  return "—";
}

export const statusBadge = (s) => `<span class="badge ${ITEM_STATUS_TONE[s] ?? ""}">${esc(ITEM_STATUS_LABEL[s] || s)}</span>`;

const RES_TONE = { active: "info", handed_over: "warn", completed: "ok", cancelled: "", no_show: "bad" };
export const RES_LABEL = { active: "待取貨", handed_over: "已交付・待確認收貨", completed: "已完成", cancelled: "已取消", no_show: "未取貨・已釋出" };
export const resBadge = (s) => `<span class="badge ${RES_TONE[s] ?? ""}">${esc(RES_LABEL[s] || s)}</span>`;

export const FUNC_LABEL = { passed: "功能測試通過", failed: "功能測試未通過", not_tested: "Not Tested 未測試", not_applicable: "非電器" };
export function funcBadge(f) {
  if (!f || f === "not_applicable") return "";
  const tone = { passed: "ok", failed: "bad", not_tested: "warn" }[f] || "";
  return `<span class="badge ${tone}">${esc(FUNC_LABEL[f] || f)}</span>`;
}
// 工作人員品管的外觀等級（A/B/C）對應規格的 Like New / Good / Fair；Poor 的商品不會入庫（轉捐贈或回收）
export const GRADE_EN = { A: "Like New", B: "Good", C: "Fair" };
export const GRADE_LABEL = { A: "A 級・Like New 近全新", B: "B 級・Good 良好", C: "C 級・Fair 使用痕跡明顯" };
export const gradeBadge = (g) => (g ? `<span class="badge info">${esc(GRADE_EN[g] || g)}</span>` : "");

export const USAGE = { lt1: "一年內", "1to2": "1–2 年", gt2: "2 年以上" };
export const ACCESSORIES = { full: "完整", partial: "部分", none: "無" };
export const FUNC_STATUS = { normal: "正常", partial: "部分異常", not_tested: "尚未測試", not_applicable: "不適用" };
// 尺寸：賣家選擇的測量方式（二選一），以及目前數值的來源（品管後改為工作人員實測）
export const MEASURE_METHOD = { manual: "手動輸入", mobile_ar: "手機 AR 測量", mobile_photo: "手機相機測量（參考物）" };
export const DIMS_SOURCE = { manual: "手動輸入", mobile_ar: "手機 AR 測量", mobile_photo: "手機相機測量（參考物）", staff: "工作人員實測" };
/** 尺寸測量方式的說明文字。WebXR 不提供誤差資訊，因此不顯示任何「可信度」數字。 */
export const dimsSourceText = (d) => {
  if (!d?.length) return "";
  if (d.source === "staff") return `工作人員實測${d.method ? `（賣家原本以${MEASURE_METHOD[d.method]}申報）` : ""}`;
  return d.method ? `${MEASURE_METHOD[d.method]}${["mobile_ar", "mobile_photo"].includes(d.method) ? "・估算值，品管時由工作人員實測" : ""}` : "";
};
/** 長／寬／高分行顯示。 */
export function dimsList(d) {
  if (!d || !d.length || !d.width || !d.height) return `<p class="small muted">尺寸待確認</p>`;
  const f = (x) => (Math.round(x * 10) / 10).toString();
  return `<ul class="dims-list"><li>長：<b>${f(d.length)}</b> cm</li><li>寬：<b>${f(d.width)}</b> cm</li><li>高：<b>${f(d.height)}</b> cm</li></ul>`;
}

export const price = (it) => (it.listing_type === "donate" ? "FREE" : `NT$ ${Number(it.price).toLocaleString()}`);
export function dims(d) {
  if (!d || !d.length || !d.width || !d.height) return "尺寸待確認";
  const f = (x) => (Math.round(x * 10) / 10).toString();
  return `${f(d.length)}×${f(d.width)}×${f(d.height)} cm`;
}
export function locationText(loc) {
  if (!loc) return "尚未入庫";
  return loc.code ? `${loc.area}・${loc.code}` : `${loc.area}（預訂後顯示儲位編號）`;
}

const WEEK = "日一二三四五六";
export function fmtDate(iso, withWeek = true) {
  if (!iso) return "—";
  const d = new Date(iso.length === 10 ? iso + "T00:00:00" : iso);
  const s = `${d.getFullYear()}/${String(d.getMonth() + 1).padStart(2, "0")}/${String(d.getDate()).padStart(2, "0")}`;
  return withWeek ? `${s}（${WEEK[d.getDay()]}）` : s;
}
export function fmtDateTime(iso) {
  if (!iso) return "—";
  // 後端回傳 UTC（無時區字尾），轉為使用者當地時間
  const d = new Date(/Z$|[+-]\d\d:\d\d$/.test(iso) ? iso : iso + "Z");
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}/${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
export const slotText = (s) => (s ? `${fmtDate(s.date)} ${s.start}–${s.end}` : "尚未選擇");

// 倒數：<span data-countdown="ISO"></span>，全域每秒更新
export function countdownHTML(iso) {
  return `<span data-countdown="${esc(iso || "")}">${countdownText(iso)}</span>`;
}
export function countdownText(iso) {
  if (!iso) return "未設定";
  const diff = new Date(iso) - new Date();
  if (isNaN(diff)) return "未設定";
  if (diff <= 0) return "已到期";
  const d = Math.floor(diff / 864e5), h = Math.floor((diff % 864e5) / 36e5), m = Math.floor((diff % 36e5) / 6e4);
  return `${d}<small>天</small> ${h}<small>時</small> ${m}<small>分</small>`;
}
setInterval(() => {
  document.querySelectorAll("[data-countdown]").forEach((el) => { el.innerHTML = countdownText(el.dataset.countdown); });
}, 30000);

// 重要日期列：退宿、上架截止、開學入宿、Open Day（日期皆由 Admin 設定，來自 /api/overview）
export function daysLeft(iso) {
  if (!iso) return null;
  const d = new Date(iso.length === 10 ? iso + "T00:00:00" : iso);
  if (isNaN(d)) return null;
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate());
  return Math.round((day(d) - day(new Date())) / 864e5);
}
export function datesStrip(ov) {
  // Open Day 可能有多天（例如 9/4、9/5）：全部列出，倒數以最近一個尚未過去的日期計算
  const openDays = [...new Set((ov.open_day?.slots || []).map((s) => s.date))].sort();
  const openDay = openDays.find((d) => daysLeft(d) >= 0) || openDays[openDays.length - 1];
  const md = (iso) => { const [, m, d] = iso.slice(0, 10).split("-"); return `${+m}/${+d}`; };
  const cells = [["退宿 Move-out", ov.move_out_date], ["上架截止", ov.listing_deadline],
    ["開學入宿 Move-in", ov.semester_start_date], ["Open Day", openDay, openDays.map(md).join(" ")]];
  return `<div class="dates-strip" role="list" aria-label="重要日期">${cells.map(([k, iso, label]) => {
    const n = daysLeft(iso);
    const left = n === null ? "未設定" : n > 0 ? `${n} Days Left・剩 ${n} 天` : n === 0 ? "就是今天" : "已過";
    return `<div role="listitem" class="${n !== null && n >= 0 && n <= 7 ? "soon" : ""}${n !== null && n < 0 ? " past" : ""}">
      <span class="k">${k}</span><strong>${label || (iso ? fmtDate(iso.slice(0, 10), false).slice(5) : "—")}</strong><span class="d">${left}</span></div>`;
  }).join("")}</div>`;
}

let toastTimer;
export function toast(msg, isError = false) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.className = "toast show" + (isError ? " error" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.className = "toast"), 3200);
}

export function modal(html, onMount) {
  const root = document.getElementById("modal-root");
  root.innerHTML = `<div class="modal-bg"><div class="modal" role="dialog" aria-modal="true">${html}</div></div>`;
  const bg = root.firstElementChild;
  const close = () => (root.innerHTML = "");
  bg.addEventListener("click", (e) => { if (e.target === bg) close(); });
  bg.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", close));
  onMount?.(bg.firstElementChild, close);
  return close;
}

export function confirmDialog(title, body, okText = "確認") {
  return new Promise((resolve) => {
    modal(`<h3>${esc(title)}</h3><p class="muted">${body}</p>
      <div class="row" style="justify-content:flex-end;margin-top:16px"><button class="btn ghost" data-close>取消</button><button class="btn" id="cd-ok">${esc(okText)}</button></div>`,
      (m, close) => {
        m.querySelector("[data-close]").addEventListener("click", () => resolve(false));
        m.querySelector("#cd-ok").addEventListener("click", () => { close(); resolve(true); });
      });
  });
}

// 按鈕包裝：執行期間停用，錯誤以 toast 顯示
export async function run(btn, fn) {
  if (btn) btn.disabled = true;
  try { return await fn(); }
  catch (e) { toast(e.message || "發生錯誤", true); }
  finally { if (btn && btn.isConnected) btn.disabled = false; }
}

export function thumb(it, cls = "") {
  const ic = CAT_ICON[it.category?.slug] || "box";
  return it.cover ? `<img class="${cls}" src="${esc(it.cover)}" alt="${esc(it.title)}" loading="lazy">` : `<div class="ph">${icon(ic)}</div>`;
}

export function productCard(it, { compare = null } = {}) {
  const card = `<a class="pcard" href="#/item/${it.id}">
    <div class="thumb">${thumb(it)}${it.listing_type === "donate" ? '<span class="badge free corner">FREE</span>' : ""}</div>
    <div class="meta">
      <div class="name">${esc(it.title)}</div>
      <div class="price">${price(it)}</div>
      <div class="dims">${dims(it.dims)}</div>
      <div class="badges">${gradeBadge(it.grade)}${funcBadge(it.function_test)}${it.status === "reserved" || it.status === "sold" || it.status === "picked_up" ? statusBadge(it.status) : stockBadge(it.stock_state)}</div>
    </div></a>`;
  if (!compare) return card;
  // 規格比較：卡片右上角的切換鈕（放在連結外面，避免點擊時跳到商品頁）
  const on = compare.has(it.id);
  return `<div class="pcard-wrap">${card}<button type="button" class="cmp-toggle ${on ? "on" : ""}" data-cmp="${it.id}"
    aria-pressed="${on}" aria-label="${on ? "移出比較" : "加入比較"}：${esc(it.title)}">${on ? icon("check") : "比較"}</button></div>`;
}

export function slotPicker(slots, selectedId, { disabledFn } = {}) {
  if (!slots.length) return `<p class="muted small">目前沒有可選擇的時段，請留意系統通知。</p>`;
  return `<div class="slot-grid">${slots.map((s) => {
    const full = s.booked >= s.capacity;
    const dis = full || (disabledFn && disabledFn(s));
    return `<button type="button" class="slot ${s.id === selectedId ? "on" : ""}" data-slot="${s.id}" ${dis ? "disabled" : ""}>
      <strong>${fmtDate(s.date)}</strong><span>${esc(s.start)}–${esc(s.end)}・${full ? "已額滿" : `剩 ${s.capacity - (s.booked || 0)} 名`}</span></button>`;
  }).join("")}</div>`;
}

// 付款狀態（皆為模擬交易）。payment 為後端 reservation.payment（payments.summary）。
export function payBadge(payment) {
  if (!payment) return "";
  const tone = { free: "free", paid: "ok", unpaid: "warn", refunded: "" }[payment.state] ?? "";
  const text = payment.state === "free" ? "免費・不需付款" : payment.state === "paid" ? "已模擬付款"
    : payment.state === "refunded" ? "已模擬退款" : "尚未付款";
  return `<span class="badge ${tone}">${text}</span>${payment.state === "free" ? "" : ' <span class="badge demo">模擬交易</span>'}`;
}

// 大型商品推車租借提醒：判斷由後端依 Admin 最新設定即時計算（cr = item.cart_reminder）。
// 只顯示管理員設定的租借資訊；沒有設定地點時顯示預設訊息（向宿舍服務台登記借用）。
export function cartReminderHTML(cr) {
  if (!cr?.show) return "";
  const r = cr.rental;
  const row = (label, v) => (v ? `<dt>${label}</dt><dd>${esc(v).replace(/\n/g, "<br>")}</dd>` : "");
  return `<section class="cart-reminder" role="note" aria-labelledby="cart-rem-title">
    <div class="cart-reminder-head">${icon("cart")}<div><strong id="cart-rem-title">Large Item - Cart Rental Reminder</strong>
      <div class="tiny">大型商品・推車租借提醒</div></div></div>
    ${r ? `<p class="small">此商品尺寸較大，建議使用推車協助搬運。你可以前往以下地點租借推車。</p>
      <dl class="kv cart-reminder-info">${row("租借地點", r.rental_location_name)}${row("詳細位置", r.rental_location_address)}${row("租借方式", r.rental_method)}${row("開放時間", r.opening_hours)}${row("注意事項", r.rental_notes)}</dl>`
      : `<p class="small">此商品尺寸較大，建議事先準備搬運工具。推車可向宿舍服務台登記借用。</p>`}
  </section>`;
}
