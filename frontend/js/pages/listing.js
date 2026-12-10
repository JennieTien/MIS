import { get, post } from "../api.js";
import { REVIEW_LABEL, checkinStatusHTML, esc, fmtDateTime, icon, price, run, statusBadge, stockBadge, thumb } from "../ui.js";
import { threadHTML } from "./review.js";

// 單件商品的「審核狀態・入庫 QR Code」頁（#/listing/:id）。送審成功頁也在這裡（?new=1）。
// QR Code 只有在審核員核准後，由後端產生；送審中、要求補件、審核未通過時都不會出現。
export async function render(view, { id, query }) {
  view.className = "view narrow";
  const r = await get(`/api/seller/items/${encodeURIComponent(id)}/review`);
  const it = { ...r.item, stock_state: r.stock_state };
  const q = r.qr;
  const last = r.reviews[0];
  const isNew = query?.get("new") === "1" && it.status === "pending_review";
  const fileName = `NCCU-Dorm-Market-checkin-${it.id}.png`;

  const statusBox = {
    pending_review: `<div class="notice" style="margin-top:14px"><strong>等待審核中</strong>：審核人員確認商品資料後，商品才會公開在 Marketplace，並產生入庫 QR Code。審核期間無法修改商品資料，如需補充說明請直接傳訊息給審核員。</div>`,
    revision_requested: `<div class="notice warn" style="margin-top:14px"><strong>審核員要求補件</strong><div style="margin-top:4px;white-space:pre-wrap">${esc(last?.comment || "")}</div>
      <a class="btn sm" href="#/sell/${it.id}" style="margin-top:10px">修改商品資訊並重新送審</a></div>`,
    review_rejected: `<div class="notice bad" style="margin-top:14px"><strong>審核未通過</strong><div style="margin-top:4px;white-space:pre-wrap">原因：${esc(last?.comment || "")}</div>
      <div class="tiny" style="margin-top:6px">目前不會公開，也不會產生入庫 QR Code。可以依原因修正照片或商品資料後重新送審；有疑問可以在下方傳訊息給審核員。</div>
      <a class="btn sm" href="#/sell/${it.id}" id="fix-rejected" style="margin-top:10px">修改商品資訊並重新送審</a></div>`,
  }[it.status] || "";

  view.innerHTML = `
    <a class="back" href="#/seller">${icon("chevL")} 我的上架</a>
    ${isNew ? `<div class="center"><div class="success-mark">${icon("check")}</div>
      <h1 class="page-title" style="margin:0">已送出審核</h1>
      <p class="muted">Listing #${it.id} 已建立，正在等待審核人員人工審核。<br>審核通過後商品才會公開，並產生專屬入庫 QR Code；結果會以通知告訴您。</p></div>`
    : `<h1 class="page-title">My Review Status<span class="en">審核狀態・入庫 QR Code</span></h1>`}

    <div class="lrow" style="margin-top:14px"><div class="pic">${thumb(it)}</div>
      <div class="grow"><div class="row between" style="align-items:flex-start"><div class="ttl">${esc(it.title)}</div><span class="badges">${statusBadge(it.status)}</span></div>
        <div class="sub">${price(it)}・${esc(it.category?.name || "")}</div>
        <dl class="kv"><dt>Listing ID</dt><dd>#${it.id}</dd>
          <dt>審核</dt><dd>${last ? `${esc(REVIEW_LABEL[last.status] || last.status)}・送審 ${fmtDateTime(last.submitted_at)}${last.reviewed_at ? `・審核 ${fmtDateTime(last.reviewed_at)}` : ""}` : "尚未送審"}</dd>
          ${it.listed_at ? `<dt>公開日期</dt><dd>${fmtDateTime(it.listed_at)}</dd>` : ""}
          <dt>入庫狀態</dt><dd>${stockBadge(it.stock_state) || checkinStatusHTML(it, r)}</dd></dl></div></div>
    ${statusBox}

    ${q && q.status === "active" ? `
      <div class="section-head" style="margin-top:18px"><h2>入庫 QR Code</h2></div>
      <div class="qr-box"><img id="qr-img" src="${q.image}" alt="入庫 QR Code"><code>Listing #${it.id}</code></div>
      <div class="row" style="margin-top:10px;gap:8px">
        <a class="btn grow" id="dl" href="${q.image}" download="${esc(fileName)}">${icon("download")} 下載 QR Code</a>
        <button class="btn ghost grow" id="share">儲存／分享</button></div>
      <div class="card flat small" style="margin-top:14px"><strong>入庫方式</strong>
        <ol class="muted" style="padding-left:18px;margin:6px 0 0">
          <li>帶著商品到宿舍地下室倉庫入口</li>
          <li>在報到機掃描此 QR Code，驗證成功後閘門開啟</li>
          <li>把商品交給工作人員，確認放入儲位後即完成入庫</li>
          <li>工作人員完成人工品管後，預訂的買家才可以在 Open Day 取貨</li></ol>
        <p class="tiny muted" style="margin:8px 0 0">審核通過代表商品已公開、可以被預訂，但<strong>還沒有入庫</strong>。QR Code 只包含隨機代碼，不含您的個人資料；每張只能報到一次。</p></div>`
    : q && q.status === "used" ? `<div class="notice" style="margin-top:14px">此商品的入庫 QR Code 已於 ${fmtDateTime(q.used_at)} 完成報到，不能再次使用。</div>` : ""}

    ${r.checkins.length ? `<div class="section-head" style="margin-top:18px"><h2>入庫紀錄</h2></div>
      <div class="table-wrap"><table class="data"><thead><tr><th>報到時間</th><th>結果</th><th>儲位</th></tr></thead><tbody>
      ${r.checkins.map((c) => `<tr><td class="small">${fmtDateTime(c.scanned_at)}</td><td>${{ arrived: '<span class="badge warn">已報到・待確認交付</span>',
        confirmed: '<span class="badge ok">已放入儲位</span>', cancelled: `<span class="badge">已取消</span> <span class="tiny muted">${esc(c.note)}</span>` }[c.status]}</td>
        <td>${esc(c.storage_slot?.code || "—")}</td></tr>`).join("")}</tbody></table></div>` : ""}

    ${r.history.length ? `<div class="section-head" style="margin-top:18px"><h2>審核歷史</h2></div>
      <div class="card">${r.history.map((h) => `<div class="small" style="padding:4px 0">• ${fmtDateTime(h.created_at)} <strong>${esc(h.action_label)}</strong>・${esc(h.actor)}${h.comment ? `<div class="tiny muted" style="padding-left:12px;white-space:pre-wrap">${esc(h.comment)}</div>` : ""}</div>`).join("")}</div>` : ""}

    ${r.can_message ? `<div class="section-head" style="margin-top:18px" id="messages"><h2>審核員訊息</h2></div>
      <div class="card"><div id="thread">${threadHTML(r.messages, "seller")}</div>
        <form id="mf" class="stack" style="margin-top:10px">
          <textarea id="mb" class="textarea" maxlength="1000" placeholder="回覆審核員，例如：已補上背面照片" style="min-height:72px" aria-label="訊息內容"></textarea>
          <button class="btn" type="submit">傳送給審核員</button></form></div>` : ""}
    <a class="btn ghost block" href="#/seller" style="margin-top:16px">回我的上架</a>`;

  if (query?.get("m") === "1") view.querySelector("#messages")?.scrollIntoView();
  view.querySelector("#mf")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const t = view.querySelector("#mb");
    run(e.submitter, async () => {
      if (!t.value.trim()) throw new Error("訊息內容不能空白");
      await post(`/api/seller/items/${it.id}/messages`, { body: t.value.trim() });
      t.value = "";
      view.querySelector("#thread").innerHTML = threadHTML((await get(`/api/seller/items/${it.id}/review`)).messages, "seller");
    });
  });
  view.querySelector("#share")?.addEventListener("click", async () => {
    const blob = await (await fetch(q.image)).blob();
    const file = new File([blob], fileName, { type: "image/png" });
    if (navigator.canShare?.({ files: [file] })) {
      try { await navigator.share({ files: [file], title: `入庫 QR Code・Listing #${it.id}` }); } catch {}
    } else {
      view.querySelector("#dl").click();  // 不支援分享時改為下載
    }
  });
}
