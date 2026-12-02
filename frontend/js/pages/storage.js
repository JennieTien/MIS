import { del, get, post, session } from "../api.js";
import { esc, fmtDate, icon, run, slotPicker, slotText, thumb, toast } from "../ui.js";

export async function render(view, { id }) {
  view.className = "view narrow";
  const items = await get("/api/seller/items");
  const it = items.find((x) => String(x.id) === String(id));
  if (!it) throw new Error("找不到商品");
  if (it.status !== "pending_inspection") {
    view.innerHTML = `<div class="empty">${icon("box")}<h2>目前無法預約入庫</h2><p>商品狀態：${esc(it.status_label)}</p><a class="btn" href="#/seller">回我的上架</a></div>`;
    return;
  }
  if (it.appointment?.status === "checked_in") {
    view.innerHTML = `<div class="empty">${icon("check")}<h2>已完成入庫報到</h2><a class="btn" href="#/seller">回我的上架</a></div>`;
    return;
  }
  let area = session.user.dorm_area || "";
  let slotId = null;

  const draw = async () => {
    const slots = area ? await get(`/api/seller/dropoff-slots?dorm_area=${encodeURIComponent(area)}`) : [];
    view.innerHTML = `
      <a class="back" href="#/seller">${icon("chevL")} 我的上架</a>
      <h1 class="page-title">Storage Appointment<span class="en">預約地下室入庫</span></h1>
      <div class="lrow"><div class="pic">${thumb(it)}</div><div class="grow"><div class="ttl">${esc(it.title)}</div><div class="sub">${esc(it.category?.name || "")}</div>
        ${it.appointment ? `<div class="small" style="margin-top:6px">目前預約：<strong>${slotText(it.appointment.slot)}</strong></div>` : ""}</div></div>
      <div class="stack-lg" style="margin-top:20px">
        <div class="field"><div class="label">宿舍位置</div>
          <div class="choice-big">${["山上", "山下"].map((a) => `<button class="choice-tile ${a === area ? "on" : ""}" data-area="${a}"><strong>${a}</strong><span class="small muted">${a}宿舍地下室</span></button>`).join("")}</div></div>
        ${area ? `<div class="field"><div class="label">退宿週投遞時段（週一至週五 12:00–13:00）</div>${slotPicker(slots, slotId, { disabledFn: (s) => s.past })}</div>` : ""}
        <p class="notice small">請於預約時段攜帶商品與入庫 QR Code 到地下室，工作人員會現場核對照片、實測尺寸並測試電器功能。通過品管後商品才會正式上架。</p>
        <button class="btn block lg" id="book" ${slotId ? "" : "disabled"}>確認預約</button>
      </div>`;
    view.querySelectorAll("[data-area]").forEach((b) => b.addEventListener("click", () => { area = b.dataset.area; slotId = null; draw(); }));
    view.querySelectorAll("[data-slot]").forEach((b) => b.addEventListener("click", () => { slotId = +b.dataset.slot; draw(); }));
    view.querySelector("#book").addEventListener("click", (e) => run(e.currentTarget, async () => {
      if (it.appointment?.status === "booked") await del(`/api/seller/appointments/${it.appointment.id}`);
      const r = await post("/api/seller/appointments", { item_id: it.id, slot_id: slotId });
      toast("預約成功");
      success(r);
    }));
  };

  const success = ({ appointment: a, item }) => {
    view.innerHTML = `
      <div class="center"><div class="success-mark">${icon("check")}</div><h1 class="page-title" style="margin:0">預約成功</h1>
        <p class="muted">請於時段內攜帶商品與下方 QR Code 至地下室</p></div>
      <div class="qr-box" style="margin-top:14px"><img src="${a.qr.image}" alt="入庫 QR Code"><code>${esc(a.qr.code)}</code></div>
      <div class="card" style="margin-top:14px"><dl class="kv" style="font-size:14px">
        <dt>商品</dt><dd>${esc(item.title)}</dd>
        <dt>日期時段</dt><dd>${fmtDate(a.slot.date)} ${esc(a.slot.start)}–${esc(a.slot.end)}</dd>
        <dt>投遞地點</dt><dd>${esc(a.slot.location)}</dd>
        <dt>預計儲位</dt><dd>${item.planned_location ? `${esc(item.planned_location.area)}・${esc(item.planned_location.code)}` : "由工作人員現場分配"}</dd>
        <dt>商品狀態</dt><dd>待入庫品管</dd></dl></div>
      <p class="tiny muted center">QR Code 也可以隨時在「我的上架」中查看。每張 QR Code 只能使用一次。</p>
      <a class="btn block lg" href="#/seller" style="margin-top:10px">回我的上架</a>`;
  };
  await draw();
}
