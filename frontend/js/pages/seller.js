import { get, post } from "../api.js";
import { navigate } from "../app.js";
import { FUNC_LABEL, GRADE_LABEL, confirmDialog, countdownHTML, datesStrip, dims, esc, fmtDate, icon, locationText, modal, price,
  run, slotText, statusBadge, thumb, toast } from "../ui.js";

export async function render(view) {
  const [items, ov] = await Promise.all([get("/api/seller/items"), get("/api/overview")]);
  const active = items.filter((i) => i.status !== "cancelled");
  const needsBooking = active.filter((i) => i.status === "pending_inspection" && !i.appointment);
  const drafts = active.filter((i) => i.status === "draft");

  view.innerHTML = `
    <h1 class="page-title">My Listings<span class="en">賣家中心・我的上架</span></h1>
    ${datesStrip(ov)}
    <div class="countdowns" style="margin-top:0">
      <div class="countdown-card"><div class="k">距離退宿</div><div class="v">${countdownHTML(ov.move_out_date)}</div><div class="d">上架截止 ${fmtDate(ov.listing_deadline?.slice(0, 10))}</div></div>
      <div class="countdown-card"><div class="k">已上架 / 處理中</div><div class="v">${active.filter((i) => ["available", "reserved"].includes(i.status)).length}<small>件</small> / ${active.filter((i) => ["draft", "pending_inspection"].includes(i.status)).length}<small>件</small></div><div class="d">完成交付 ${active.filter((i) => ["sold", "picked_up"].includes(i.status)).length} 件</div></div>
    </div>
    ${needsBooking.length || drafts.length ? `<div class="notice warn" style="margin-top:14px">
      ${needsBooking.length ? `有 <strong>${needsBooking.length}</strong> 件商品尚未預約入庫時段。` : ""}
      ${drafts.length ? `有 <strong>${drafts.length}</strong> 件草稿尚未送出。` : ""}</div>` : ""}
    <div class="row between" style="margin:18px 0 10px"><h2 style="font-family:var(--sans);font-size:17px;font-weight:700">我的商品</h2>
      <a class="btn sm" href="#/sell">${icon("plus").replace("<svg", '<svg style="width:16px;height:16px"')} 我要上架</a></div>
    <div id="list">${active.length ? active.map(rowHTML).join("") : `<div class="empty">${icon("box")}<p>還沒有上架商品</p>
      <div class="card flat small" style="text-align:left;max-width:420px;margin:12px auto 0">
        <strong>退宿前清點清單</strong><ul class="muted" style="padding-left:18px;margin:6px 0 0"><li>小冰箱、除濕機、電風扇是最熱門的類別</li><li>整理櫃、收納用品可選擇免費捐贈</li><li>入庫時段：退宿週週一至週五 12:00–13:00</li></ul></div></div>`}</div>`;

  view.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", () => act(b)));

  async function act(b) {
    const id = b.dataset.id, a = b.dataset.act;
    const it = items.find((x) => String(x.id) === id);
    if (a === "qr") {
      const q = it.appointment.qr;
      modal(`<h3>入庫 QR Code</h3><div class="qr-box"><img src="${q.image}" alt="入庫 QR Code"><code>${esc(q.code)}</code></div>
        <p class="small">${esc(it.title)}<br>${slotText(it.appointment.slot)}・${esc(it.appointment.slot.location)}</p>
        <button class="btn block" data-close>關閉</button>`);
      return;
    }
    if (a === "withdraw" && !(await confirmDialog("撤回編輯？", "商品會回到草稿狀態，入庫預約也會一併取消。"))) return;
    if (a === "cancel" && !(await confirmDialog("取消刊登？", "取消後此商品不會上架，且無法復原。", "取消刊登"))) return;
    if (a === "donate" && !(await confirmDialog("改為捐贈／回收？", "商品將交由 NCCU Dorm Market 轉贈或環保回收，不會退回給您。"))) return;
    await run(b, async () => {
      await post(`/api/seller/items/${id}/${a}`);
      toast("已更新");
      if (a === "withdraw") navigate(`sell/${id}`); else render(view);
    });
  }
}

function rowHTML(it) {
  const ap = it.appointment;
  const ins = it.inspection;
  const actions = [];
  if (it.status === "draft") actions.push(`<a class="btn sm" href="#/sell/${it.id}">繼續編輯</a>`, `<button class="btn ghost sm" data-act="cancel" data-id="${it.id}">取消</button>`);
  if (it.status === "pending_inspection" && !ap) actions.push(`<a class="btn sm" href="#/storage/${it.id}">預約入庫</a>`);
  if (it.status === "pending_inspection" && ap?.status === "booked") actions.push(`<button class="btn sm" data-act="qr" data-id="${it.id}">${icon("qr").replace("<svg", '<svg style="width:16px;height:16px"')} 入庫 QR Code</button>`, `<a class="btn ghost sm" href="#/storage/${it.id}">改時段</a>`);
  if (it.status === "pending_inspection" && ap?.status !== "checked_in") actions.push(`<button class="btn ghost sm" data-act="withdraw" data-id="${it.id}">撤回編輯</button>`, `<button class="btn ghost sm" data-act="cancel" data-id="${it.id}">取消</button>`);
  if (it.status === "rejected") actions.push(`<button class="btn sm" data-act="donate" data-id="${it.id}">同意改為捐贈／回收</button>`);
  if (["available", "reserved", "sold", "picked_up"].includes(it.status)) actions.push(`<a class="btn ghost sm" href="#/item/${it.id}">查看商品頁</a>`);

  const loc = it.location ? locationText(it.location) : it.planned_location ? `預計 ${it.planned_location.area}・${it.planned_location.code}` : "入庫時由工作人員分配";
  return `<div class="lrow">
    <div class="pic">${thumb(it)}</div>
    <div class="grow">
      <div class="row between" style="align-items:flex-start"><div class="ttl">${esc(it.title || "（未命名草稿）")}</div>${statusBadge(it.status)}</div>
      <div class="sub">${price(it)}・${dims(it.dims)}</div>
      <dl class="kv">
        <dt>入庫預約</dt><dd>${ap ? `${slotText(ap.slot)}${ap.status === "checked_in" ? ' <span class="badge ok">已報到</span>' : ""}` : "—"}</dd>
        <dt>儲位</dt><dd>${esc(loc)}</dd>
        <dt>品管結果</dt><dd>${ins ? (ins.result === "pass"
          ? `<span class="badge ok">通過</span> ${esc(GRADE_LABEL[ins.grade] || "")}${ins.function_test !== "not_applicable" ? `・${esc(FUNC_LABEL[ins.function_test])}` : ""}`
          : `<span class="badge bad">未通過</span> ${esc(ins.notes)}${ins.suggestion ? `（建議：${{ donate: "改為捐贈", recycle: "環保回收", return: "取回" }[ins.suggestion]}）` : ""}`) : "尚未品管"}</dd>
      </dl>
      ${actions.length ? `<div class="actions">${actions.join("")}</div>` : ""}
    </div></div>`;
}
