import { get, post } from "../api.js";
import { confirmDialog, dims, esc, fmtDateTime, icon, locationText, payBadge, price, resBadge, run, slotPicker, slotText, thumb, toast } from "../ui.js";

export async function render(view, { id }) {
  view.className = "view narrow";
  const [r, slots, ov] = await Promise.all([get(`/api/buyer/reservations/${id}`), get("/api/openday/slots"), get("/api/overview")]);
  const it = r.item;
  let chosen = r.pickup_slot?.id ?? null;
  const active = r.status === "active";
  const pay = r.payment;
  const justDone = location.hash.endsWith("/done");  // 剛從預訂頁送出
  // 取貨進度：選時段 → 付款（模擬；捐贈免付）→ 預訂完成・待取貨 → 工作人員交付 → 確認收貨
  const handed = ["handed_over", "completed"].includes(r.status);
  const done = {
    slot: !!r.pickup_slot || handed,
    paid: !pay.required || pay.state === "paid",
    handed,
    completed: r.status === "completed",
  };
  done.reserved = done.slot && done.paid;
  const stepList = [["slot", "選擇取貨時段"], ["paid", pay.required ? "付款（模擬交易）" : "免費捐贈・不需付款"],
    ["reserved", "預訂完成・待取貨"], ["handed", "工作人員掃描 QR Code 交付"], ["completed", "驗收並確認收貨"]];
  const nowKey = stepList.find(([k]) => !done[k])?.[0];
  const ended = ["cancelled", "no_show"].includes(r.status);
  const ready = active && done.reserved;  // 已選時段且已付款：顯示取貨 QR Code

  view.innerHTML = `
    <a class="back" href="#/buyer">${icon("chevL")} 我的預訂</a>
    <h1 class="page-title">Open Day Pickup<span class="en">${esc(ov.open_day.name || "Open Day")} 取貨</span></h1>
    ${ready ? `
      <div class="card center" style="margin-bottom:16px">
        ${justDone ? `<div class="success-mark">${icon("check")}</div>` : ""}
        <h2 style="margin:0">已預訂完成・待取貨</h2>
        <p class="small muted" style="margin:6px 0 12px">${slotText(r.pickup_slot)}・${esc(ov.open_day.location || "")}</p>
        ${r.qr?.image ? `<div class="qr-box"><img src="${r.qr.image}" alt="取貨 QR Code"><code>${esc(r.qr.code)}</code>
          <p class="small" style="margin:8px 0 0">Open Day 當天出示給工作人員掃描</p></div>` : `<p class="muted">QR Code 無法使用，請聯絡工作人員。</p>`}
      </div>` : ""}
    <div class="lrow"><div class="pic">${thumb(it)}</div><div class="grow">
      <div class="row between" style="align-items:flex-start"><div class="ttl">${esc(it.title)}</div>${resBadge(r.status)}</div>
      <div class="sub" style="color:var(--primary-ink)">${price(it)}</div>
      <dl class="kv"><dt>倉庫區域</dt><dd>${esc(it.location?.area || "—")}</dd><dt>儲位編號</dt><dd><strong>${esc(it.location?.code || "—")}</strong></dd>
        <dt>尺寸</dt><dd>${dims(it.dims)}</dd><dt>取貨時段</dt><dd id="cur">${slotText(r.pickup_slot)}</dd>
        <dt>付款</dt><dd>${payBadge(pay)}</dd></dl></div></div>

    ${ended ? "" : `<ol class="steps" style="margin-top:16px">${stepList.map(([k, t], i) =>
      `<li class="${done[k] ? "done" : k === nowKey ? "now" : "todo"}"><div class="n">${done[k] ? "✓" : i + 1}</div><div><strong>${t}</strong></div></li>`).join("")}</ol>`}

    ${active && pay.required && pay.state !== "paid" ? `
      <div class="card stack" style="margin-top:16px">
        <div class="row between"><div class="card-title" style="margin:0">付款</div><span class="badge demo">模擬交易</span></div>
        <p class="small" style="margin:0">完成付款並選好取貨時段後，才會產生取貨 QR Code。</p>
        <button class="btn block" id="pay">模擬付款 NT$ ${Number(it.price).toLocaleString()}</button>
        <p class="tiny muted" style="margin:0">金流尚未串接：這只是模擬紀錄，不會實際扣款，平台也不會撥款給賣家。付款不會讓訂單完成，仍需當天交付並確認收貨。</p>
      </div>` : ""}
    ${pay.state === "paid" ? `<p class="tiny muted" style="margin-top:10px">已記錄 NT$ ${pay.payment.amount.toLocaleString()}（${esc(pay.payment.method_label)}・${fmtDateTime(pay.payment.created_at)}）・模擬交易，未實際扣款。</p>` : ""}

    ${r.status === "handed_over" ? `
      <div class="card" style="margin-top:16px;border:2px solid var(--warn)">
        <div class="card-title">工作人員已交付商品</div>
        <p class="small">請現場檢查商品外觀與功能。確認無誤後點擊「確認收貨」，訂單即完成。</p>
        <button class="btn block lg ok" id="rcv">確認收貨</button></div>` : ""}

    ${active ? `
      <details style="margin-top:16px" ${r.pickup_slot ? "" : "open"}>
        <summary class="section-head" style="cursor:pointer"><h2 style="display:inline">${r.pickup_slot ? "更改取貨時段" : "選擇取貨時段"}</h2>${r.pickup_slot ? ` <span class="small muted">（點擊展開）</span>` : ""}</summary>
        <p class="small muted">地點：${esc(ov.open_day.location || "")}</p>
        <div id="slots">${slotPicker(slots, chosen, { disabledFn: (s) => s.ended })}</div>
        <p class="tiny muted">已結束的時段無法選擇。</p>
      </details>
      <button class="btn danger block" id="cancel" style="margin-top:18px">取消預訂</button>` : ""}
    ${r.status === "completed" ? `<div class="center" style="margin-top:20px"><div class="success-mark">${icon("check")}</div><p>訂單已完成，感謝使用 NCCU Dorm Market！</p>
      <a class="btn ghost" href="#/transactions">查看交易紀錄</a></div>` : ""}
    ${["cancelled", "no_show"].includes(r.status) ? `<p class="notice" style="margin-top:16px">此預訂已結束${r.cancel_reason ? `：${esc(r.cancel_reason)}` : ""}</p>` : ""}`;

  view.querySelectorAll("[data-slot]").forEach((b) => b.addEventListener("click", () => run(b, async () => {
    await post(`/api/buyer/reservations/${r.id}/pickup-slot`, { slot_id: +b.dataset.slot });
    toast("已選擇取貨時段");
    render(view, { id });
  })));
  view.querySelector("#cancel")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    if (!(await confirmDialog("取消預訂？", "取消後商品會重新開放給其他同學預訂。", "取消預訂"))) return;
    run(btn, async () => { await post(`/api/buyer/reservations/${r.id}/cancel`); toast("已取消預訂"); location.hash = "#/buyer"; });
  });
  view.querySelector("#pay")?.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    if (!(await confirmDialog("模擬付款？", `將記錄 NT$ ${Number(it.price).toLocaleString()} 的模擬付款。這不是真實交易，不會實際扣款。`, "記錄模擬付款"))) return;
    run(btn, async () => { await post(`/api/buyer/reservations/${r.id}/mock-pay`); toast("已記錄模擬付款（未實際扣款）"); render(view, { id }); });
  });
  view.querySelector("#rcv")?.addEventListener("click", (e) => run(e.currentTarget, async () => {
    await post(`/api/buyer/reservations/${r.id}/confirm-receipt`);
    toast("已確認收貨，訂單完成");
    render(view, { id });
  }));
}
