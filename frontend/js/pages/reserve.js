import { get, post } from "../api.js";
import { navigate } from "../app.js";
import { GRADE_LABEL, FUNC_LABEL, dims, esc, icon, locationText, price, run, thumb } from "../ui.js";

const OK = ["listed", "stored", "available"];  // 可預訂的商品狀態（與後端 ItemStatus.RESERVABLE 一致）

export async function render(view, { id }) {
  view.className = "view narrow";
  const [it, mine, ov] = await Promise.all([get(`/api/items/${id}`), get("/api/buyer/reservations"), get("/api/overview")]);
  const full = mine.open_count >= mine.limit;
  view.innerHTML = `
    <button class="back" onclick="history.back()">${icon("chevL")} 返回</button>
    <h1 class="page-title">Reserve Online<span class="en">確認預訂</span></h1>
    <div class="lrow"><div class="pic">${thumb(it)}</div><div class="grow">
      <div class="ttl">${esc(it.title)}</div><div class="sub" style="color:var(--primary-ink)">${price(it)}</div>
      <dl class="kv"><dt>尺寸</dt><dd>${dims(it.dims)}</dd><dt>外觀</dt><dd>${esc(GRADE_LABEL[it.grade] || "—")}</dd>
        ${it.function_test !== "not_applicable" ? `<dt>功能</dt><dd>${esc(FUNC_LABEL[it.function_test])}</dd>` : ""}
        <dt>位置</dt><dd>${esc(locationText(it.location))}</dd></dl></div></div>
    <div class="card" style="margin-top:14px">
      <div class="card-title">預訂須知</div>
      <ul class="small" style="margin:0;padding-left:18px">
        <li>確認後商品立即為您保留，其他人無法預訂。</li>
        <li>每人同時最多預訂 <strong>${mine.limit}</strong> 件（目前 ${mine.open_count} 件）。</li>
        <li>請於 <strong>${esc(ov.open_day.name || "Open Day")}</strong> 到 ${esc(ov.open_day.location || "")} 現場驗收取貨，不提供面交。</li>
        <li>${it.listing_type === "sell" ? "目前尚未串接線上金流，付款方式依 Open Day 現場公告；系統僅保留模擬交易紀錄。" : "此商品為免費捐贈。"}</li>
        <li>${esc(ov.no_show_rule || "")}</li>
      </ul>
    </div>
    ${!OK.includes(it.status) ? `<div class="notice warn" style="margin-top:14px">此商品目前無法預訂（${esc(it.status_label)}）。</div>` : ""}
    ${OK.includes(it.status) && it.stock_state !== "in_stock" ? `<div class="notice small" style="margin-top:14px">此商品已通過上架審核，但尚未完成入庫與品管（${esc(it.stock_label)}）。完成後才能在 Open Day 取貨；若品管未通過，預訂會自動取消並退款。</div>` : ""}
    ${full ? `<div class="notice warn" style="margin-top:14px">您已達預訂上限，請先完成取貨或取消其他預訂。</div>` : ""}
    <button class="btn block lg" id="go" style="margin-top:18px" ${!OK.includes(it.status) || full || it.is_owner ? "disabled" : ""}>確認預訂</button>`;

  view.querySelector("#go").addEventListener("click", (e) => run(e.currentTarget, async () => {
    const r = await post("/api/buyer/reservations", { item_id: it.id });
    view.innerHTML = `
      <div class="center"><div class="success-mark">${icon("check")}</div>
        <h1 class="page-title" style="margin:0">預訂成功</h1>
        <p class="muted">「${esc(r.item.title)}」已為您保留<br>倉庫位置：${esc(locationText(r.item.location))}</p></div>
      <div class="card" style="margin-top:16px"><div class="card-title">下一步：選擇 Open Day 取貨時段</div>
        <p class="small muted" style="margin:0 0 12px">選好時段後會產生專屬取貨 QR Code。</p>
        <a class="btn block" href="#/pickup/${r.id}">選擇取貨時段</a></div>
      <a class="btn ghost block" href="#/market" style="margin-top:10px">繼續逛 Marketplace</a>`;
  }));
}
