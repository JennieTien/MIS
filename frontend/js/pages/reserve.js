import { get, post } from "../api.js";
import { GRADE_LABEL, FUNC_LABEL, cartReminderHTML, confirmDialog, dims, esc, icon, locationText, price, run, slotPicker, thumb } from "../ui.js";

const OK = ["listed", "stored", "available"];  // 可預訂的商品狀態（與後端 ItemStatus.RESERVABLE 一致）

export async function render(view, { id }) {
  view.className = "view narrow";
  const [it, mine, ov, slots] = await Promise.all([get(`/api/items/${id}`), get("/api/buyer/reservations"), get("/api/overview"),
    get("/api/openday/slots")]);
  const full = mine.open_count >= mine.limit;
  const canReserve = OK.includes(it.status) && !full && !it.is_owner;
  const needPay = it.listing_type === "sell" && Number(it.price) > 0;
  const amount = `NT$ ${Number(it.price).toLocaleString()}`;
  let chosen = null;
  view.innerHTML = `
    <button class="back" onclick="history.back()">${icon("chevL")} 返回</button>
    <h1 class="page-title">Reserve Online<span class="en">確認預訂</span></h1>
    <div class="lrow"><div class="pic">${thumb(it)}</div><div class="grow">
      <div class="ttl">${esc(it.title)}</div><div class="sub" style="color:var(--primary-ink)">${price(it)}</div>
      <dl class="kv"><dt>尺寸</dt><dd>${dims(it.dims)}</dd><dt>外觀</dt><dd>${esc(GRADE_LABEL[it.grade] || "—")}</dd>
        ${it.function_test !== "not_applicable" ? `<dt>功能</dt><dd>${esc(FUNC_LABEL[it.function_test])}</dd>` : ""}
        <dt>位置</dt><dd>${esc(locationText(it.location))}</dd></dl></div></div>
    ${it.cart_reminder?.show ? `<div style="margin-top:14px" id="cart-rem">${cartReminderHTML(it.cart_reminder)}</div>` : ""}
    <div class="card" style="margin-top:14px">
      <div class="card-title">預訂須知</div>
      <ul class="small" style="margin:0;padding-left:18px">
        <li>選好取貨時段${needPay ? "並完成付款" : ""}後送出，商品立即為您保留，其他人無法預訂。</li>
        <li>每人同時最多預訂 <strong>${mine.limit}</strong> 件（目前 ${mine.open_count} 件）。</li>
        <li>請於 <strong>${esc(ov.open_day.name || "Open Day")}</strong> 到 ${esc(ov.open_day.location || "")} 現場驗收取貨，不提供面交。</li>
        <li>${needPay ? "目前尚未串接線上金流：付款為模擬交易紀錄，不會實際扣款；取消預訂會自動模擬退款。" : "此商品為免費捐贈，不需付款。"}</li>
        <li>${esc(ov.no_show_rule || "")}</li>
      </ul>
    </div>
    ${!OK.includes(it.status) ? `<div class="notice warn" style="margin-top:14px">此商品目前無法預訂（${esc(it.status_label)}）。</div>` : ""}
    ${OK.includes(it.status) && it.stock_state !== "in_stock" ? `<div class="notice small" style="margin-top:14px">此商品已通過上架審核，但尚未完成入庫與品管（${esc(it.stock_label)}）。完成後才能在 Open Day 取貨；若品管未通過，預訂會自動取消並退款。</div>` : ""}
    ${full ? `<div class="notice warn" style="margin-top:14px">您已達預訂上限，請先完成取貨或取消其他預訂。</div>` : ""}

    ${canReserve ? `
      <div class="section-head"><h2>1. 選擇取貨時段</h2></div>
      <p class="small muted" style="margin-top:-6px">地點：${esc(ov.open_day.location || "")}</p>
      <div id="slots">${slotPicker(slots, chosen, { disabledFn: (s) => s.ended })}</div>
      <p class="tiny muted">已結束或額滿的時段無法選擇。</p>
      <div class="section-head"><h2>2. ${needPay ? "付款" : "付款（免費捐贈）"}</h2></div>
      <div class="card stack">
        ${needPay ? `<div class="row between"><div><strong>線上付款</strong><div class="small muted">應付金額 ${amount}</div></div><span class="badge demo">模擬交易</span></div>
          <p class="tiny muted" style="margin:0">這只是模擬紀錄，不會實際扣款，平台也不會撥款給賣家。</p>`
          : `<p class="small" style="margin:0">此商品為免費捐贈，不需付款。</p>`}
      </div>` : ""}
    <button class="btn block lg" id="go" style="margin-top:18px" ${canReserve ? "" : "disabled"}>${needPay ? `付款 ${amount} 並送出預訂` : "送出預訂"}</button>
    ${canReserve ? `<p class="tiny muted center" id="hint" style="margin-top:6px">請先選擇取貨時段</p>` : ""}`;

  const go = view.querySelector("#go");
  const hint = view.querySelector("#hint");
  const sync = () => {
    if (!canReserve) return;
    go.disabled = chosen == null;
    hint.hidden = chosen != null;
  };
  sync();
  view.querySelectorAll("[data-slot]").forEach((b) => b.addEventListener("click", () => {
    chosen = +b.dataset.slot;
    view.querySelectorAll("[data-slot]").forEach((x) => x.classList.toggle("on", x === b));
    sync();
  }));

  go.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    if (chosen == null) return;
    if (needPay && !(await confirmDialog("確認付款並送出預訂？",
      `將記錄 ${amount} 的模擬付款並送出預訂。這不是真實交易，不會實際扣款。`, "付款並送出"))) return;
    run(btn, async () => {
      const r = await post("/api/buyer/reservations", { item_id: it.id, slot_id: chosen, pay: needPay });
      location.replace(`#/pickup/${r.id}/done`);  // replace：返回鍵不會回到已送出的預訂表單
    });
  });
}
