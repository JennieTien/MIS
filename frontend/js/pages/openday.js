// Open Day 活動頁（不需登入）：活動資訊、取貨時段名額、即時庫存、取貨流程。
import { get, session } from "../api.js";
import { countdownHTML, esc, fmtDate, icon, productCard } from "../ui.js";

export async function render(view) {
  view.className = "view";
  const [ev, items] = await Promise.all([get("/api/openday"), get("/api/items?sort=new")]);
  const byDate = {};
  ev.slots.forEach((s) => (byDate[s.date] ||= []).push(s));
  const upcoming = ev.slots.filter((s) => !s.ended);
  const left = ev.capacity.total - ev.capacity.booked;
  const firstDate = upcoming[0]?.date;
  const steps = [
    ["shop", "線上預訂", `在 Marketplace 預訂想要的商品（每人同時最多 ${ev.reservation_limit} 件）`],
    ["clock", "選擇取貨時段", "到「我的預訂」選一個 Open Day 時段"],
    ["ticket", "付款（模擬）", "出售商品可先在平台模擬付款，或當天由工作人員登記現場收款；免費捐贈不需付款"],
    ["qr", "出示取貨 QR Code", "工作人員掃描並核對訂單，每張 QR Code 只能使用一次"],
    ["check", "驗收並確認收貨", "現場檢查商品後在手機點「確認收貨」，訂單才會完成"],
  ];

  view.innerHTML = `
    <section class="hero card" style="background:var(--primary);color:#fff">
      <div class="caps" style="opacity:.8">Open Day Event</div>
      <h1 style="margin:4px 0 8px;font-family:var(--sans)">${esc(ev.name)}</h1>
      <div class="row" style="gap:16px;flex-wrap:wrap">
        <span>${icon("clock").replace("<svg", '<svg style="width:16px;vertical-align:-3px"')} ${ev.dates.length ? ev.dates.map((d) => fmtDate(d)).join("、") : "日期尚未公布"}</span>
        <span>${icon("pin").replace("<svg", '<svg style="width:16px;vertical-align:-3px"')} ${esc(ev.location || "地點尚未公布")}</span>
      </div>
      ${firstDate ? `<div style="margin-top:10px">${countdownHTML(firstDate + "T00:00:00+08:00")}</div>` : ""}
    </section>

    ${ev.intro ? `<p style="margin:16px 0">${esc(ev.intro)}</p>` : ""}

    <div class="stat-grid" style="margin-top:12px">
      <div class="stat"><div class="n">${ev.stock.available}</div><div class="l">現在可預訂</div></div>
      <div class="stat"><div class="n">${ev.stock.reserved}</div><div class="l">已被預訂</div></div>
      <div class="stat"><div class="n">${ev.stock.donation_available}</div><div class="l">免費捐贈可領</div></div>
      <div class="stat"><div class="n">${upcoming.length ? left : "—"}</div><div class="l">取貨名額剩餘</div></div>
    </div>

    <div class="section-head"><h2>取貨時段</h2></div>
    ${ev.slots.length ? Object.entries(byDate).map(([d, ss]) => `
      <div class="card flat" style="margin-bottom:10px"><strong>${fmtDate(d)}</strong>
        <div class="slot-grid" style="margin-top:8px">${ss.map((s) => {
          const full = s.booked >= s.capacity;
          return `<div class="slot ${s.ended || full ? "" : "on"}" style="cursor:default;${s.ended ? "opacity:.5" : ""}">
            <strong>${esc(s.start)}–${esc(s.end)}</strong>
            <span>${s.ended ? "已結束" : full ? "已額滿" : `剩 ${s.capacity - s.booked} / ${s.capacity} 名`}</span>
            ${s.location && s.location !== ev.location ? `<span class="tiny">${esc(s.location)}</span>` : ""}</div>`;
        }).join("")}</div></div>`).join("")
      : `<p class="muted">取貨時段尚未公布，請留意系統通知。</p>`}

    <div class="section-head"><h2>取貨流程</h2></div>
    <ol class="steps">${steps.map(([ic, t, d], i) => `<li><div class="n">${i + 1}</div><div><strong>${icon(ic).replace("<svg", '<svg style="width:16px;vertical-align:-3px"')} ${t}</strong><div class="small muted">${d}</div></div></li>`).join("")}</ol>
    <p class="notice demo small">金流尚未串接：平台上的付款皆為「模擬交易」，不會實際扣款，也不會撥款給賣家。</p>
    <p class="small muted">沒有預訂也可以到現場：工作人員可為你登記尚未被預訂的商品（現場現貨）。${esc(ev.no_show_rule || "")}</p>

    <div class="row" style="gap:10px;margin:18px 0">
      <a class="btn grow" href="#/market">逛 Marketplace</a>
      <a class="btn ghost grow" href="#/donate">免費捐贈區</a>
      ${session.user ? `<a class="btn ghost grow" href="#/buyer">我的預訂</a>` : `<a class="btn ghost grow" href="#/login">登入預訂</a>`}
    </div>

    ${items.length ? `<div class="section-head"><h2>現在可預訂</h2><a href="#/market">全部 ›</a></div>
      <div class="grid">${items.slice(0, 8).map((it) => productCard(it)).join("")}</div>` : ""}`;
}
