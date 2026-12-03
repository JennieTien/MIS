import { get, post } from "../api.js";
import { confirmDialog, dims, esc, icon, locationText, price, resBadge, run, slotPicker, slotText, thumb, toast } from "../ui.js";

export async function render(view, { id }) {
  view.className = "view narrow";
  const [r, slots, ov] = await Promise.all([get(`/api/buyer/reservations/${id}`), get("/api/openday/slots"), get("/api/overview")]);
  const it = r.item;
  let chosen = r.pickup_slot?.id ?? null;
  const active = r.status === "active";

  view.innerHTML = `
    <a class="back" href="#/buyer">${icon("chevL")} 我的預訂</a>
    <h1 class="page-title">Open Day Pickup<span class="en">${esc(ov.open_day.name || "Open Day")} 取貨</span></h1>
    <div class="lrow"><div class="pic">${thumb(it)}</div><div class="grow">
      <div class="row between" style="align-items:flex-start"><div class="ttl">${esc(it.title)}</div>${resBadge(r.status)}</div>
      <div class="sub" style="color:var(--primary-ink)">${price(it)}</div>
      <dl class="kv"><dt>倉庫區域</dt><dd>${esc(it.location?.area || "—")}</dd><dt>儲位編號</dt><dd><strong>${esc(it.location?.code || "—")}</strong></dd>
        <dt>尺寸</dt><dd>${dims(it.dims)}</dd><dt>取貨時段</dt><dd id="cur">${slotText(r.pickup_slot)}</dd></dl></div></div>

    ${r.status === "handed_over" ? `
      <div class="card" style="margin-top:16px;border:2px solid var(--warn)">
        <div class="card-title">工作人員已交付商品</div>
        <p class="small">請現場檢查商品外觀與功能。確認無誤後點擊「確認收貨」，訂單即完成。</p>
        <button class="btn block lg ok" id="rcv">確認收貨</button></div>` : ""}

    ${active ? `
      <div class="section-head"><h2>選擇取貨時段</h2></div>
      <p class="small muted" style="margin-top:-6px">地點：${esc(ov.open_day.location || "")}</p>
      <div id="slots">${slotPicker(slots, chosen)}</div>
      <div class="section-head"><h2>專屬取貨 QR Code</h2></div>
      ${r.qr?.image ? `<div class="qr-box"><img src="${r.qr.image}" alt="取貨 QR Code"><code>${esc(r.qr.code)}</code>
        <p class="small" style="margin:8px 0 0">Open Day 當天出示給工作人員掃描</p></div>` : `<p class="muted">QR Code 無法使用，請聯絡工作人員。</p>`}
      <button class="btn danger block" id="cancel" style="margin-top:18px">取消預訂</button>` : ""}
    ${r.status === "completed" ? `<div class="center" style="margin-top:20px"><div class="success-mark">${icon("check")}</div><p>訂單已完成，感謝使用 NCCU Dorm Market！</p></div>` : ""}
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
  view.querySelector("#rcv")?.addEventListener("click", (e) => run(e.currentTarget, async () => {
    await post(`/api/buyer/reservations/${r.id}/confirm-receipt`);
    toast("已確認收貨，訂單完成");
    render(view, { id });
  }));
}
