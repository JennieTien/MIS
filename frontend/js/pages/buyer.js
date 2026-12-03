import { get } from "../api.js";
import { countdownHTML, datesStrip, dims, esc, fmtDate, icon, locationText, payBadge, price, resBadge, slotText, thumb } from "../ui.js";

export async function render(view) {
  const [data, ov] = await Promise.all([get("/api/buyer/reservations"), get("/api/overview")]);
  const open = data.reservations.filter((r) => ["active", "handed_over"].includes(r.status));
  const past = data.reservations.filter((r) => !["active", "handed_over"].includes(r.status));
  const total = open.reduce((s, r) => s + (r.item.listing_type === "sell" ? r.item.price : 0), 0);

  view.innerHTML = `
    <h1 class="page-title">My Reservations<span class="en">買家中心・我的預訂</span></h1>
    ${datesStrip(ov)}
    <div class="notice" style="margin-bottom:14px">Welcome to NCCU Dorm Market！倉庫目前有 <strong>${ov.warehouse.available}</strong> 件商品可預訂，
      已預訂 ${ov.warehouse.reserved} 件。${ov.open_day?.name ? `取貨活動：${esc(ov.open_day.name)}` : ""}　<a href="#/market">去逛逛 ›</a></div>
    <div class="countdowns" style="margin-top:0">
      <div class="countdown-card"><div class="k">距離開學入宿</div><div class="v">${countdownHTML(ov.semester_start_date)}</div><div class="d">${fmtDate(ov.semester_start_date?.slice(0, 10))}</div></div>
      <div class="countdown-card"><div class="k">有效預訂</div><div class="v">${data.open_count}<small>/ ${data.limit} 件</small></div><div class="d">合計 NT$ ${total.toLocaleString()}（尚未串接線上金流）</div></div>
    </div>
    ${open.some((r) => !r.pickup_slot) ? `<div class="notice warn" style="margin-top:14px">有預訂尚未選擇 Open Day 取貨時段，請盡快選擇。</div>` : ""}
    <div class="section-head"><h2>待取貨</h2><a href="#/market">繼續逛 ›</a></div>
    ${open.length ? open.map(row).join("") : `<div class="empty">${icon("ticket")}<p>目前沒有預訂商品</p><a class="btn" href="#/market">逛 Marketplace</a></div>`}
    ${past.length ? `<div class="section-head"><h2>歷史紀錄</h2></div>${past.map(row).join("")}` : ""}
    <p class="tiny muted" style="margin-top:16px">${esc(ov.no_show_rule || "")}</p>`;
}

function row(r) {
  const it = r.item;
  return `<a class="lrow" href="#/pickup/${r.id}" style="color:inherit">
    <div class="pic">${thumb(it)}</div>
    <div class="grow">
      <div class="row between" style="align-items:flex-start"><div class="ttl">${esc(it.title)}</div>${resBadge(r.status)}</div>
      <div class="sub" style="color:var(--primary-ink)">${price(it)}</div>
      <dl class="kv">
        <dt>倉庫位置</dt><dd>${esc(locationText(it.location))}</dd>
        <dt>取貨時段</dt><dd>${r.pickup_slot ? slotText(r.pickup_slot) : '<span class="badge warn">尚未選擇</span>'}</dd>
        <dt>尺寸</dt><dd>${dims(it.dims)}</dd>
        <dt>付款</dt><dd>${payBadge(r.payment)}</dd>
      </dl>
    </div>
    ${icon("chevR").replace("<svg", '<svg style="width:18px;flex:none;align-self:center;color:var(--muted)"')}
  </a>`;
}
