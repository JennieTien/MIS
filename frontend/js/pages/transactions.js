// 交易紀錄：我買的（含捐贈領取）與我賣的。所有金額皆為模擬交易。
import { get } from "../api.js";
import { esc, fmtDateTime, icon, payBadge, price, resBadge, thumb } from "../ui.js";

export async function render(view) {
  view.className = "view narrow";
  const t = await get("/api/me/transactions");
  let tab = t.purchases.length || !t.sales.length ? "buy" : "sell";

  const row = (r, side) => {
    const p = r.payment;
    const pay = p.payment;
    return `<a class="lrow" href="${side === "buy" ? `#/pickup/${r.id}` : `#/item/${r.item.id}`}" style="color:inherit">
      <div class="pic">${thumb(r.item)}</div>
      <div class="grow">
        <div class="row between" style="align-items:flex-start"><div class="ttl">${esc(r.item.title)}</div>${resBadge(r.status)}</div>
        <div class="sub" style="color:var(--primary-ink)">${price(r.item)}</div>
        <div class="badges" style="margin:4px 0">${payBadge(p)}</div>
        <dl class="kv">
          <dt>訂單</dt><dd>#${r.id}・${r.channel === "walkin" ? "現場現貨" : "線上預訂"}</dd>
          ${side === "sell" ? `<dt>買家</dt><dd>${esc(r.buyer.name)}</dd><dt>款項</dt><dd>${esc(r.payout_label)}</dd>` : ""}
          ${pay ? `<dt>付款方式</dt><dd>${esc(pay.method_label)}・${fmtDateTime(pay.created_at)}</dd>` : ""}
          ${pay?.refunded_at ? `<dt>模擬退款</dt><dd>${fmtDateTime(pay.refunded_at)}</dd>` : ""}
          <dt>預訂時間</dt><dd>${fmtDateTime(r.created_at)}</dd>
          ${r.completed_at ? `<dt>完成時間</dt><dd>${fmtDateTime(r.completed_at)}</dd>` : ""}
          ${r.cancel_reason ? `<dt>取消原因</dt><dd>${esc(r.cancel_reason)}</dd>` : ""}
        </dl>
      </div></a>`;
  };

  const draw = () => {
    const list = tab === "buy" ? t.purchases : t.sales;
    view.innerHTML = `
      <a class="back" href="#/me">${icon("chevL")} 我的</a>
      <h1 class="page-title">Transactions<span class="en">交易紀錄</span></h1>
      <p class="notice demo small">${esc(t.note)}</p>
      <div class="tabs" style="margin-top:12px">
        <button class="${tab === "buy" ? "on" : ""}" data-t="buy">我買的・領取的（${t.purchases.length}）</button>
        <button class="${tab === "sell" ? "on" : ""}" data-t="sell">我賣的・捐贈的（${t.sales.length}）</button></div>
      ${tab === "buy" && t.mock_paid_total ? `<p class="small muted">模擬付款合計：NT$ ${t.mock_paid_total.toLocaleString()}（未實際扣款）</p>` : ""}
      ${list.length ? list.map((r) => row(r, tab)).join("") : `<div class="empty">${icon("ticket")}<p>目前沒有紀錄</p></div>`}`;
    view.querySelectorAll("[data-t]").forEach((b) => b.addEventListener("click", () => { tab = b.dataset.t; draw(); }));
  };
  draw();
}
