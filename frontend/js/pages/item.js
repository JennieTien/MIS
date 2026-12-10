import { get, session } from "../api.js";
import { hasRole, navigate } from "../app.js";
import { ACCESSORIES, CAT_ICON, cartReminderHTML, dimsList, dimsSourceText, FUNC_LABEL, FUNC_STATUS, GRADE_LABEL, USAGE, dims, esc, funcBadge, gradeBadge,
  icon, locationText, price, stars, statusBadge, stockBadge } from "../ui.js";

export async function render(view, { id }) {
  const it = await get(`/api/items/${id}`);
  const media = (it.photos || []);
  let idx = 0;
  const elec = it.category?.is_electric;

  const funcText = elec
    ? `${FUNC_LABEL[it.function_test] || "未測試"}${it.function_status ? `<div class="tiny muted">賣家申報：${FUNC_STATUS[it.function_status]}</div>` : ""}`
    : "非電器商品";

  view.className = "view has-actionbar";
  view.innerHTML = `
    <div class="row between"><button class="back" onclick="history.back()">${icon("chevL")} 返回</button><span class="badges">${statusBadge(it.status)}${stockBadge(it.stock_state)}</span></div>
    <div class="detail">
      <div>
        <div class="gallery" id="gal"></div>
      </div>
      <div class="stack">
        <div class="row between"><div class="price-big">${price(it)}</div>${it.seller_condition ? stars(it.seller_condition) : ""}</div>
        <h2 style="font-family:var(--sans);font-weight:700">${esc(it.title)}</h2>
        <div class="badges">${it.category ? `<span class="badge">${esc(it.category.name)}</span>` : ""}${it.listing_type === "donate" ? '<span class="badge free">免費捐贈</span>' : ""}${gradeBadge(it.grade)}${funcBadge(it.function_test)}</div>
        <div>
          <div class="caps">Usage and Condition</div>
          <p style="margin:6px 0 0">${esc(it.description) || '<span class="muted">尚無描述</span>'}</p>
        </div>
        <hr class="divider">
        <table class="spec">
          <tr><th>商品尺寸</th><td id="item-dims">${dimsList(it.dims)}${dimsSourceText(it.dims) ? `<div class="tiny muted">測量方式：${esc(dimsSourceText(it.dims))}</div>` : ""}</td></tr>
          ${it.brand || it.model_number ? `<tr><th>品牌／型號</th><td>${esc([it.brand, it.model_number].filter(Boolean).join(" "))}<div class="tiny muted">賣家填寫</div></td></tr>` : ""}
          <tr><th>外觀品管等級</th><td>${it.grade ? GRADE_LABEL[it.grade] : "待工作人員品管"}${it.seller_condition ? `<div class="tiny muted">賣家自評 ${it.seller_condition}/5</div>` : ""}</td></tr>
          <tr><th>功能測試</th><td>${funcText}</td></tr>
          ${it.usage_period ? `<tr><th>使用時間</th><td>${USAGE[it.usage_period]}</td></tr>` : ""}
          ${it.has_manual !== null && it.has_manual !== undefined ? `<tr><th>說明書</th><td>${it.has_manual ? "有" : "無"}</td></tr>` : ""}
          ${it.accessories ? `<tr><th>配件</th><td>${ACCESSORIES[it.accessories]}</td></tr>` : ""}
          <tr><th>存放位置</th><td>${icon("pin", "")
            .replace("<svg", '<svg style="width:15px;height:15px;vertical-align:-2px"')} ${esc(locationText(it.location))}</td></tr>
        </table>
        ${cartReminderHTML(it.cart_reminder)}
        ${["not_received", "arrived", "stored_pending_qc"].includes(it.stock_state) ? `<div class="notice warn small">此商品已通過上架審核，但${it.stock_state === "stored_pending_qc" ? "仍在等待工作人員品管" : "賣家尚未送到倉庫"}。可以先預訂；商品入庫並通過品管後才能取貨，若品管未通過，預訂會自動取消並退款。</div>` : ""}
        <div class="card flat" style="background:var(--surface)">
          <div class="row">${icon("info").replace("<svg", '<svg style="width:20px;height:20px;flex:none;color:var(--primary)"')}
            <div class="small">本商品由 NCCU Dorm Market 倉庫統一保管，不提供面交。預訂後請於 <strong>Open Day</strong> 憑 QR Code 現場驗收取貨。</div></div>
        </div>
        ${it.inspection && it.inspection.result === "pass" ? `<p class="tiny muted">品管時間：${esc((it.inspection.created_at || "").slice(0, 10))}・工作人員已核對照片${it.inspection.photos_match ? "（相符）" : "（有差異）"}</p>` : ""}
        <div class="actionbar" id="ab"></div>
      </div>
    </div>`;

  const gal = view.querySelector("#gal");
  const drawGal = () => {
    if (!media.length) { gal.innerHTML = `<div class="ph" style="height:100%;display:grid;place-items:center;color:var(--muted)">${icon(CAT_ICON[it.category?.slug] || "box").replace("<svg", '<svg style="width:80px;height:80px"')}</div>`; return; }
    const m = media[idx];
    gal.innerHTML = (m.kind === "video" ? `<video src="${esc(m.url)}" controls playsinline></video>` : `<img src="${esc(m.url)}" alt="${esc(it.title)} 照片 ${idx + 1}">`) +
      (media.length > 1 ? `<button class="nav prev" aria-label="上一張">${icon("chevL").replace("<svg", '<svg style="width:20px"')}</button><button class="nav next" aria-label="下一張">${icon("chevR").replace("<svg", '<svg style="width:20px"')}</button>
      <div class="dots">${media.map((_, i) => `<i class="${i === idx ? "on" : ""}"></i>`).join("")}</div>` : "");
    gal.querySelector(".prev")?.addEventListener("click", () => { idx = (idx - 1 + media.length) % media.length; drawGal(); });
    gal.querySelector(".next")?.addEventListener("click", () => { idx = (idx + 1) % media.length; drawGal(); });
  };
  drawGal();

  const ab = view.querySelector("#ab");
  if (["listed", "stored", "available"].includes(it.status) && !it.is_owner) {
    ab.innerHTML = `<button id="rsv">RESERVE ONLINE 線上預訂</button>`;
    ab.querySelector("#rsv").addEventListener("click", () => {
      if (!session.user) { try { sessionStorage.setItem("dx_next", `reserve/${it.id}`); } catch {} navigate("login"); return; }
      if (!hasRole("buyer")) { alert("此帳號沒有買家權限"); return; }
      navigate(`reserve/${it.id}`);
    });
  } else if (it.is_owner) {
    ab.innerHTML = `<a href="#/seller">這是您上架的商品・查看狀態</a>`;
  } else {
    ab.innerHTML = `<button disabled>${it.status === "reserved" ? "已被預訂" : "目前無法預訂"}</button>`;
  }
}
