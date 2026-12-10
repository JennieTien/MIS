import { get, post } from "../api.js";
import { navigate } from "../app.js";
import { FUNC_LABEL, GRADE_LABEL, REVIEW_LABEL, checkinStatusHTML, confirmDialog, countdownHTML, datesStrip, dims, esc, fmtDate,
  fmtDateTime, icon, modal, price, run, statusBadge, stockBadge, thumb, toast } from "../ui.js";

const IN_PROGRESS = ["draft", "pending_review", "revision_requested", "listed", "stored"];
// My Review Status：每件商品目前在哪一個階段
const REVIEW_STAGES = [
  ["草稿 Draft", (i) => i.status === "draft"],
  ["等待審核 Pending Review", (i) => i.status === "pending_review"],
  ["需要修改 Revision Requested", (i) => i.status === "revision_requested"],
  ["審核未通過 Rejected", (i) => i.status === "review_rejected"],
  ["審核通過・等待入庫 Approved / Awaiting Check-in", (i) => i.status === "listed"],
  ["已入庫 Stored / Available", (i) => ["stored", "available"].includes(i.status)],
  ["已預訂 Reserved", (i) => i.status === "reserved"],
  ["已完成取貨 Sold", (i) => ["sold", "picked_up"].includes(i.status)],
];

export async function render(view) {
  const [items, ov] = await Promise.all([get("/api/seller/items"), get("/api/overview")]);
  const active = items.filter((i) => i.status !== "cancelled");
  const notCheckedIn = active.filter((i) => i.status === "listed" && !i.checkins.some((c) => c.status === "arrived"));
  const drafts = active.filter((i) => i.status === "draft");
  const revisions = active.filter((i) => i.status === "revision_requested");
  const unread = active.reduce((n, i) => n + (i.unread_messages || 0), 0);

  view.innerHTML = `
    <h1 class="page-title">My Listings<span class="en">賣家中心・我的上架</span></h1>
    ${datesStrip(ov)}
    <div class="countdowns" style="margin-top:0">
      <div class="countdown-card"><div class="k">距離退宿</div><div class="v">${countdownHTML(ov.move_out_date)}</div><div class="d">上架截止 ${fmtDate(ov.listing_deadline?.slice(0, 10))}</div></div>
      <div class="countdown-card"><div class="k">可預訂 / 處理中</div><div class="v">${active.filter((i) => ["available", "reserved"].includes(i.status)).length}<small>件</small> / ${active.filter((i) => IN_PROGRESS.includes(i.status)).length}<small>件</small></div><div class="d">完成交付 ${active.filter((i) => ["sold", "picked_up"].includes(i.status)).length} 件</div></div>
    </div>
    ${notCheckedIn.length || drafts.length || revisions.length || unread ? `<div class="notice warn" style="margin-top:14px">
      ${revisions.length ? `有 <strong>${revisions.length}</strong> 件商品被要求補件，請修改後重新送審。` : ""}
      ${unread ? `有 <strong>${unread}</strong> 則審核員訊息未讀。` : ""}
      ${notCheckedIn.length ? `有 <strong>${notCheckedIn.length}</strong> 件商品已通過審核、尚未入庫：請帶著商品到倉庫入口掃描入庫 QR Code。` : ""}
      ${drafts.length ? `有 <strong>${drafts.length}</strong> 件草稿尚未送審。` : ""}</div>` : ""}
    <div class="section-head" style="margin:18px 0 8px"><h2>My Review Status</h2></div>
    <div class="stat-grid">${REVIEW_STAGES.map(([label, fn]) => `<div class="stat"><div class="n">${active.filter(fn).length}</div><div class="l">${label}</div></div>`).join("")}</div>
    <div class="row between" style="margin:18px 0 10px"><h2 style="font-family:var(--sans);font-size:17px;font-weight:700">我的商品</h2>
      <a class="btn sm" href="#/sell">${icon("plus").replace("<svg", '<svg style="width:16px;height:16px"')} 我要上架</a></div>
    <div id="list">${active.length ? active.map(rowHTML).join("") : `<div class="empty">${icon("box")}<p>還沒有上架商品</p>
      <div class="card flat small" style="text-align:left;max-width:420px;margin:12px auto 0">
        <strong>退宿前清點清單</strong><ul class="muted" style="padding-left:18px;margin:6px 0 0"><li>小冰箱、除濕機、電風扇是最熱門的類別</li><li>整理櫃、收納用品可選擇免費捐贈</li><li>送出審核、審核通過後會產生入庫 QR Code，帶著商品到倉庫掃描報到即可，不需預約時段</li></ul></div></div>`}</div>`;

  view.querySelectorAll("[data-act]").forEach((b) => b.addEventListener("click", (e) => { e.stopPropagation(); act(b); }));
  view.querySelectorAll("[data-open]").forEach((row) => row.addEventListener("click", (e) => {
    if (e.target.closest("a,button")) return;
    navigate(`listing/${row.dataset.open}`);
  }));

  async function act(b) {
    const id = b.dataset.id, a = b.dataset.act;
    const it = items.find((x) => String(x.id) === id);
    if (a === "qr") { showQR(it); return; }
    if (a === "withdraw" && !(await confirmDialog("撤回編輯？", "商品會從 Marketplace 下架並回到草稿，目前的入庫 QR Code 會作廢。修改後需要重新送出審核，審核通過後會產生新的 QR Code。"))) return;
    if (a === "cancel" && !(await confirmDialog("取消刊登？", "取消後此商品不會上架（送審中的申請也會一併取消），入庫 QR Code 也會作廢，且無法復原。", "取消刊登"))) return;
    if (a === "donate" && !(await confirmDialog("改為捐贈／回收？", "商品將交由 NCCU Dorm Market 轉贈或環保回收，不會退回給您。"))) return;
    await run(b, async () => {
      await post(`/api/seller/items/${id}/${a}`);
      toast("已更新");
      if (a === "withdraw") navigate(`sell/${id}`); else render(view);
    });
  }
}

// 點選商品：顯示入庫 QR Code 與入庫紀錄
function showQR(it) {
  if (!it || it.status === "draft") return;
  const q = it.qr;
  const recs = it.checkins || [];
  modal(`<h3>${esc(it.title)}</h3>
    <p class="small muted" style="margin-top:0">Listing #${it.id}・${statusBadge(it.status)}</p>
    ${q?.status === "active" ? `<div class="qr-box"><img src="${q.image}" alt="入庫 QR Code"><code>Listing #${it.id}</code></div>
      <a class="btn block" href="${q.image}" download="NCCU-Dorm-Market-checkin-${it.id}.png" style="margin-top:10px">${icon("download")} 下載 QR Code</a>
      <p class="tiny muted">帶著商品到倉庫入口掃描此 QR Code 報到；每張只能使用一次。</p>`
    : q?.status === "used" ? `<div class="notice small">入庫 QR Code 已於 ${fmtDateTime(q.used_at)} 報到使用，不能再次使用。</div>`
    : `<div class="notice small">目前沒有可用的入庫 QR Code。</div>`}
    <div class="label" style="margin-top:12px">入庫紀錄</div>
    ${recs.length ? recs.map((c) => `<div class="small">• ${fmtDateTime(c.scanned_at)} ${{ arrived: "已報到，待工作人員確認放入儲位", confirmed: `已放入儲位 ${esc(c.storage_slot?.code || "")}`, cancelled: `報到已取消（${esc(c.note)}）` }[c.status]}</div>`).join("")
      : `<div class="small muted">尚未報到</div>`}
    ${it.inventory ? `<div class="small" style="margin-top:4px">• 入庫時間 ${fmtDateTime(it.inventory.stored_at)}・儲位 ${esc(it.inventory.slot)}${it.inventory.status === "released" ? `・已出庫 ${fmtDateTime(it.inventory.released_at)}` : ""}</div>` : ""}
    <div class="row" style="justify-content:flex-end;margin-top:14px"><a class="btn ghost" href="#/listing/${it.id}">完整頁面</a><button class="btn" data-close>關閉</button></div>`);
}

function rowHTML(it) {
  const ins = it.inspection;
  const arrived = (it.checkins || []).some((c) => c.status === "arrived");
  const actions = [];
  const rv = it.review;
  if (it.status === "draft") actions.push(`<a class="btn sm" href="#/sell/${it.id}">繼續編輯</a>`, `<button class="btn ghost sm" data-act="cancel" data-id="${it.id}">取消</button>`);
  if (it.status === "pending_review") actions.push(`<a class="btn ghost sm" href="#/listing/${it.id}">查看審核狀態</a>`, `<button class="btn ghost sm" data-act="cancel" data-id="${it.id}">取消申請</button>`);
  if (it.status === "revision_requested") actions.push(`<a class="btn sm" href="#/sell/${it.id}">修改並重新送審</a>`, `<a class="btn ghost sm" href="#/listing/${it.id}">查看補件要求</a>`, `<button class="btn ghost sm" data-act="cancel" data-id="${it.id}">取消</button>`);
  if (it.status === "review_rejected") actions.push(`<a class="btn sm" href="#/sell/${it.id}">修改並重新送審</a>`, `<a class="btn ghost sm" href="#/listing/${it.id}">查看拒絕原因</a>`, `<button class="btn ghost sm" data-act="cancel" data-id="${it.id}">移除</button>`);
  if (rv) actions.push(`<a class="btn ghost sm" href="#/listing/${it.id}?m=1">審核員訊息${it.unread_messages ? ` <span class="badge bad">${it.unread_messages}</span>` : ""}</a>`);
  if (it.qr?.status === "active") actions.push(`<button class="btn sm" data-act="qr" data-id="${it.id}">${icon("qr").replace("<svg", '<svg style="width:16px;height:16px"')} 入庫 QR Code</button>`);
  if (it.status === "listed" && !arrived) actions.push(`<button class="btn ghost sm" data-act="withdraw" data-id="${it.id}">撤回編輯</button>`, `<button class="btn ghost sm" data-act="cancel" data-id="${it.id}">取消</button>`);
  if (it.status === "rejected") actions.push(`<button class="btn sm" data-act="donate" data-id="${it.id}">同意改為捐贈／回收</button>`);
  if (["available", "reserved", "sold", "picked_up"].includes(it.status)) actions.push(`<a class="btn ghost sm" href="#/item/${it.id}">查看商品頁</a>`);

  return `<div class="lrow" ${it.status !== "draft" ? `data-open="${it.id}" style="cursor:pointer"` : ""}>
    <div class="pic">${thumb(it)}</div>
    <div class="grow">
      <div class="row between" style="align-items:flex-start"><div class="ttl">${esc(it.title || "（未命名草稿）")}</div><span class="badges">${statusBadge(it.status)}${["listed", "reserved"].includes(it.status) ? stockBadge(it.stock_state) : ""}</span></div>
      <div class="sub">${price(it)}・${dims(it.dims)}</div>
      <dl class="kv">
        <dt>審核</dt><dd>${rv ? `${esc(REVIEW_LABEL[rv.status] || rv.status)}・${fmtDateTime(rv.reviewed_at || rv.submitted_at)}${rv.comment && ["rejected", "revision_requested"].includes(rv.status) ? `<div class="small">${esc(rv.comment)}</div>` : ""}` : "尚未送審"}</dd>
        <dt>公開日期</dt><dd>${it.listed_at ? fmtDateTime(it.listed_at) : "審核通過後公開"}</dd>
        <dt>入庫</dt><dd>${it.status === "draft" ? "—" : checkinStatusHTML(it)}</dd>
        <dt>品管結果</dt><dd>${ins ? (ins.result === "pass"
          ? `<span class="badge ok">通過</span> ${esc(GRADE_LABEL[ins.grade] || "")}${ins.function_test !== "not_applicable" ? `・${esc(FUNC_LABEL[ins.function_test])}` : ""}`
          : `<span class="badge bad">未通過</span> ${esc(ins.notes)}${ins.suggestion ? `（建議：${{ donate: "改為捐贈", recycle: "環保回收", return: "取回" }[ins.suggestion]}）` : ""}`) : "尚未品管"}</dd>
      </dl>
      ${actions.length ? `<div class="actions">${actions.join("")}</div>` : ""}
    </div></div>`;
}
