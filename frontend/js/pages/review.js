// Reviewer（商品審核員）後台：獨立登入、Dashboard、商品審核詳細頁。
// 登入狀態存在伺服器端的 HttpOnly Cookie Session，前端拿不到也不保存任何帳密或 token。
// 這裡的頁面檢查只是介面；真正的權限檢查在後端 /api/reviewer/*（require_reviewer）。
import { get, post } from "../api.js";
import { navigate } from "../app.js";
import { ACCESSORIES, FUNC_STATUS, REVIEW_LABEL, USAGE, dims, dimsSourceText, esc, fmtDateTime, icon, modal, price,
  run, stars, statusBadge, stockBadge, thumb, toast } from "../ui.js";

export const REVIEW_TABS = [
  ["overview", "Overview", "總覽"], ["pending", "Pending Reviews", "待審核"], ["approved", "Approved Listings", "已核准"],
  ["rejected", "Rejected Listings", "已拒絕"], ["revision", "Revision Requests", "要求補件"],
  ["messages", "Messages", "私訊"], ["history", "Review History", "審核紀錄"],
];
const GRADE_TEXT = { like_new: "Like New 近全新", good: "Good 良好", fair: "Fair 使用痕跡明顯", poor: "Poor 磨損嚴重" };
const CONF_TEXT = { high: "高", medium: "中", low: "低" };
const REVISION_EXAMPLES = ["請補充商品細節照片", "請補充尺寸資訊", "請確認商品功能", "請修改商品描述"];

async function requireSession() {
  try { return await get("/api/reviewer/session"); }
  catch (e) {
    if (e.status === 401) { navigate("review/login"); return null; }
    throw e;
  }
}

function header(me, active, unread = 0) {
  return `
    <div class="row between" style="flex-wrap:wrap;gap:8px">
      <h1 class="page-title" style="margin:0">Reviewer Console<span class="en">商品上架審核・共用帳號 ${esc(me.account)}</span></h1>
      <div class="row" style="gap:8px"><a class="btn ghost sm" href="#/market" id="rv-to-market">回到 Marketplace</a>
        <button class="btn ghost sm" id="rv-logout">登出審核帳號</button></div></div>
    <nav class="tabs review-tabs" style="margin:14px 0 16px" aria-label="審核後台">
      ${REVIEW_TABS.map(([k, en, zh]) => `<a href="#/review/${k}" class="${k === active ? "on" : ""}">${zh}<span class="tiny"> ${en}</span>${k === "messages" && unread ? ` <span class="badge bad">${unread}</span>` : ""}</a>`).join("")}
    </nav>`;
}

function bindHeader(view) {
  view.querySelector("#rv-logout")?.addEventListener("click", (e) => run(e.currentTarget, async () => {
    await post("/api/reviewer/logout");
    toast("已登出審核帳號");
    navigate("review/login");
  }));
}

// ---------- 登入 ----------
export async function renderLogin(view) {
  view.className = "view narrow";
  try { await get("/api/reviewer/session"); navigate("review/overview"); return; } catch {}
  view.innerHTML = `
    <div class="hero"><h1>Reviewer Console</h1></div>
    <div class="card stack" style="margin-top:18px">
      <h2>商品審核人員登入</h2>
      <p class="muted small">此入口僅供負責商品上架審核的工作人員使用，請使用系統管理者提供的共用審核帳號。</p>
      <form id="rf" class="stack" autocomplete="on">
        <div class="field"><label for="ru">審核帳號</label><input id="ru" class="input" autocomplete="username" required maxlength="60"></div>
        <div class="field"><label for="rp">密碼</label><input id="rp" class="input" type="password" autocomplete="current-password" required maxlength="200"></div>
        <button class="btn block lg" type="submit">登入審核後台</button>
      </form>
      <p class="tiny muted" style="margin:0">審核紀錄只會記錄共用審核帳號，不代表個別操作人員。連續輸入錯誤 5 次將暫停登入 15 分鐘。</p>
    </div>
    <p class="center tiny muted" style="margin-top:14px">一般買家與賣家請由 <a href="#/login" id="to-student">學生登入</a></p>`;
  view.querySelector("#ru").focus();
  view.querySelector("#rf").addEventListener("submit", (e) => {
    e.preventDefault();
    run(e.submitter, async () => {
      await post("/api/reviewer/login", { username: view.querySelector("#ru").value.trim(), password: view.querySelector("#rp").value });
      view.querySelector("#rp").value = "";
      toast("已登入審核後台");
      navigate("review/overview");
    });
  });
}

// ---------- Dashboard ----------
export async function render(view, { tab }) {
  view.className = "view";
  tab = REVIEW_TABS.some(([k]) => k === tab) ? tab : "overview";
  const me = await requireSession();
  if (!me) return;
  const ov = await get("/api/reviewer/overview");
  view.innerHTML = header(me, tab, ov.unread_messages) + `<div id="rv-body"></div>`;
  bindHeader(view);
  const body = view.querySelector("#rv-body");
  if (tab === "overview") return overviewTab(body, ov);
  if (tab === "messages") return messagesTab(body);
  if (tab === "history") return historyTab(body);
  return listTab(body, tab);
}

async function overviewTab(body, ov) {
  const notes = await get("/api/reviewer/notifications");
  const c = ov.counts;
  const stat = (n, label, href, tone = "") => `<a class="stat ${tone}" href="#/review/${href}" style="text-decoration:none">
    <div class="n">${n}</div><div class="l">${label}</div></a>`;
  body.innerHTML = `
    <div class="stat-grid">
      ${stat(c.pending, "Pending Reviews 待審核", "pending")}
      ${stat(c.approved, "Approved Listings 已核准", "approved")}
      ${stat(c.rejected, "Rejected Listings 已拒絕", "rejected")}
      ${stat(c.revision_requested, "Revision Requests 等待賣家修改", "revision")}
    </div>
    <div class="grid-2" style="margin-top:16px">
      <div class="card">
        <div class="card-title">待辦</div>
        <ul class="small" style="margin:0;padding-left:18px">
          <li>${c.pending ? `有 <strong>${c.pending}</strong> 件刊登申請等待審核${ov.oldest_pending_at ? `（最早送審：${fmtDateTime(ov.oldest_pending_at)}）` : ""}` : "目前沒有待審核的申請"}</li>
          <li>${ov.unread_messages ? `有 <strong>${ov.unread_messages}</strong> 則賣家訊息未讀` : "沒有未讀訊息"}</li>
        </ul>
        <a class="btn block" href="#/review/pending" style="margin-top:12px">開始審核</a>
      </div>
      <div class="card">
        <div class="row between"><div class="card-title" style="margin:0">通知</div>${ov.unread_notifications ? `<button class="btn ghost sm" id="nr">全部標為已讀</button>` : ""}</div>
        ${notes.length ? notes.slice(0, 8).map((n) => `<a href="#/review/item/${n.item_id}" class="small" style="display:block;padding:6px 0;border-bottom:1px solid var(--line);${n.read ? "color:var(--muted)" : ""}">
          ${n.read ? "" : '<span class="badge info">新</span> '}<strong>${esc(n.title)}</strong>・${esc(n.body)}<div class="tiny muted">${fmtDateTime(n.created_at)}</div></a>`).join("")
          : `<p class="small muted">尚無通知</p>`}
      </div>
    </div>
    <p class="tiny muted" style="margin-top:14px">審核通過只代表商品可以公開刊登與預訂，不代表已入庫；入庫仍需賣家到倉庫掃描 QR Code、工作人員確認放入儲位並完成人工品管。</p>`;
  body.querySelector("#nr")?.addEventListener("click", (e) => run(e.currentTarget, async () => {
    await post("/api/reviewer/notifications/read"); toast("已標為已讀"); navigate("review/overview");
  }));
}

async function listTab(body, tab) {
  body.innerHTML = `<form class="search" id="sf" role="search">${icon("search")}<input id="q" type="search" placeholder="搜尋商品名稱" aria-label="搜尋商品名稱"></form>
    <div id="rows" style="margin-top:12px"><div class="skeleton" style="height:120px"></div></div>`;
  const load = async () => {
    const q = body.querySelector("#q").value.trim();
    const rows = await get(`/api/reviewer/reviews?tab=${tab}${q ? `&q=${encodeURIComponent(q)}` : ""}`);
    body.querySelector("#rows").innerHTML = rows.length ? rows.map((r) => rowHTML(r, tab)).join("")
      : `<div class="empty">${icon("box")}<p>${{ pending: "目前沒有待審核的申請", approved: "尚無核准紀錄", rejected: "尚無拒絕紀錄", revision: "尚無補件要求" }[tab]}</p></div>`;
  };
  body.querySelector("#sf").addEventListener("submit", (e) => { e.preventDefault(); load(); });
  await load();
}

function rowHTML(r, tab) {
  const rv = r.review || {};
  return `<a class="lrow" href="#/review/item/${r.id}" style="text-decoration:none;color:inherit">
    <div class="pic">${thumb(r)}</div>
    <div class="grow">
      <div class="row between" style="align-items:flex-start"><div class="ttl">${esc(r.title)}${r.unread_messages ? ` <span class="badge bad">${r.unread_messages} 則新訊息</span>` : ""}</div>
        <span class="badges">${statusBadge(r.status)}${tab === "approved" ? stockBadge(r.stock_state) : ""}</span></div>
      <div class="sub">${price(r)}・${esc(r.category?.name || "未分類")}・${dims(r.dims)}</div>
      <dl class="kv">
        <dt>Listing ID</dt><dd>#${r.id}${rv.round > 1 ? `（第 ${rv.round} 次送審）` : ""}</dd>
        <dt>賣家</dt><dd>${esc(r.seller.name)} <span class="tiny muted">${esc(r.seller.email)}</span></dd>
        <dt>申請時間</dt><dd>${fmtDateTime(rv.submitted_at)}</dd>
        <dt>商品狀況</dt><dd>${r.seller_condition ? `外觀自評 ${r.seller_condition}/5` : "—"}・功能 ${esc(FUNC_STATUS[r.function_status] || "—")}</dd>
        ${tab !== "pending" ? `<dt>審核</dt><dd>${esc(REVIEW_LABEL[rv.status] || "")}・${fmtDateTime(rv.reviewed_at)}${rv.comment ? `<div class="small">${esc(rv.comment)}</div>` : ""}</dd>` : ""}
      </dl>
    </div></a>`;
}

async function messagesTab(body) {
  const convs = await get("/api/reviewer/conversations");
  body.innerHTML = convs.length ? convs.map((c) => `<a class="lrow" href="#/review/item/${c.item_id}?m=1" style="text-decoration:none;color:inherit">
    <div class="pic">${thumb({ cover: c.cover, title: c.title })}</div>
    <div class="grow"><div class="row between"><div class="ttl">${esc(c.title)}</div>${c.unread ? `<span class="badge bad">${c.unread} 則未讀</span>` : statusBadge(c.status)}</div>
      <div class="sub">Listing #${c.item_id}・賣家 ${esc(c.seller)}</div>
      <div class="small" style="margin-top:4px"><strong>${esc(c.last_message.sender)}：</strong>${esc(c.last_message.body.slice(0, 80))}</div>
      <div class="tiny muted">${fmtDateTime(c.last_message.created_at)}</div></div></a>`).join("")
    : `<div class="empty">${icon("info")}<p>尚無賣家私訊</p></div>`;
}

async function historyTab(body) {
  const rows = await get("/api/reviewer/history");
  body.innerHTML = rows.length ? `<div class="table-wrap"><table class="data"><thead><tr><th>時間</th><th>商品</th><th>動作</th><th>操作者</th><th>說明</th></tr></thead><tbody>
    ${rows.map((h) => `<tr><td class="small">${fmtDateTime(h.created_at)}</td><td><a href="#/review/item/${h.item_id}">#${h.item_id} ${esc(h.item_title)}</a></td>
      <td>${esc(h.action_label)}</td><td class="small">${esc(h.actor)}</td><td class="small">${esc(h.comment)}</td></tr>`).join("")}</tbody></table></div>`
    : `<div class="empty">${icon("info")}<p>尚無審核紀錄</p></div>`;
}

// ---------- Product Review Detail ----------
export async function renderDetail(view, { id, query }) {
  view.className = "view";
  const me = await requireSession();
  if (!me) return;
  const it = await get(`/api/reviewer/items/${encodeURIComponent(id)}`);
  const rv = it.reviews[0] || {};
  const v = it.ai?.vision;
  const ar = it.ai?.ar;
  const photos = (it.photos || []);

  view.innerHTML = `
    ${header(me, "", 0)}
    <a class="back" href="#/review/${it.status === "pending_review" ? "pending" : "history"}">${icon("chevL")} 返回清單</a>
    <div class="row between" style="align-items:flex-start;flex-wrap:wrap;gap:8px">
      <h2 style="font-family:var(--sans);font-weight:700;margin:0">${esc(it.title)} <span class="muted small">Listing #${it.id}</span></h2>
      <span class="badges">${statusBadge(it.status)}${stockBadge(it.stock_state)}</span></div>

    <div class="grid-2" style="margin-top:14px;align-items:start">
      <div class="stack">
        <div class="card"><div class="card-title">商品照片（${photos.filter((p) => p.kind === "photo").length} 張）</div>
          ${photos.length ? `<div class="photo-grid">${photos.map((p, i) => p.kind === "video"
            ? `<video src="${esc(p.url)}" controls playsinline style="width:100%;border-radius:10px"></video>`
            : `<a href="${esc(p.url)}" target="_blank" rel="noopener"><img src="${esc(p.url)}" alt="商品照片 ${i + 1}" style="width:100%;aspect-ratio:1;object-fit:cover;border-radius:10px"></a>`).join("")}</div>`
            : `<p class="small muted">賣家沒有上傳照片</p>`}</div>

        <div class="card"><div class="card-title">商品資料</div>
          <table class="spec">
            <tr><th>商品名稱</th><td>${esc(it.title)}</td></tr>
            <tr><th>分類</th><td>${esc(it.category?.name || "—")}${it.category?.is_electric ? "（電器）" : ""}</td></tr>
            <tr><th>價格</th><td>${it.listing_type === "donate" ? "免費捐贈" : price(it)}</td></tr>
            <tr><th>尺寸</th><td>${dims(it.dims)}<div class="tiny muted">測量方式：${esc(dimsSourceText(it.dims) || "—")}</div></td></tr>
            <tr><th>使用時間</th><td>${esc(USAGE[it.usage_period] || "—")}</td></tr>
            <tr><th>外觀狀況</th><td>${it.seller_condition ? `${stars(it.seller_condition)} 賣家自評 ${it.seller_condition}/5` : "—"}</td></tr>
            <tr><th>功能測試狀態</th><td>${esc(FUNC_STATUS[it.function_status] || "—")}（賣家申報）</td></tr>
            <tr><th>配件</th><td>${esc(ACCESSORIES[it.accessories] || "—")}</td></tr>
            <tr><th>說明書</th><td>${it.has_manual === true ? "有" : it.has_manual === false ? "無" : "—"}</td></tr>
            ${it.brand || it.model_number ? `<tr><th>品牌／型號</th><td>${esc([it.brand, it.model_number].filter(Boolean).join(" "))}</td></tr>` : ""}
            ${it.defects_note ? `<tr><th>瑕疵說明</th><td>${esc(it.defects_note)}</td></tr>` : ""}
          </table>
          <div class="label" style="margin-top:10px">商品描述 <span class="badge ${it.description_type === "marketing" ? "ok" : "info"}">${it.description_type === "marketing" ? "賣家選用行銷描述" : "一般描述"}</span></div>
          <p class="small" style="margin:4px 0 0;white-space:pre-wrap">${esc(it.description) || '<span class="muted">（無）</span>'}</p>
        </div>

        <div class="card"><div class="card-title">AI 商品辨識與外觀分析 <span class="tiny muted">僅供參考</span></div>
          ${v ? `<div class="small">${v.is_demo ? '<span class="badge">系統照片檢查</span>' : `<span class="badge info">${esc(v.provider)}</span>`} <span class="tiny muted">${fmtDateTime(v.created_at)}</span></div>
            <dl class="kv" style="margin-top:6px">
              <dt>辨識</dt><dd>${esc(v.detected_type || v.product_name || "無法判斷")}${v.recognition_confidence ? `（可信度${CONF_TEXT[v.recognition_confidence]}）` : ""}</dd>
              ${v.brand || v.model_number ? `<dt>品牌／型號</dt><dd>${esc([v.brand, v.model_number].filter(Boolean).join(" "))}</dd>` : ""}
              <dt>外觀評級</dt><dd>${esc(GRADE_TEXT[v.condition_grade] || "未評級")}${v.condition_notes ? `<div class="tiny">${esc(v.condition_notes)}</div>` : ""}</dd>
              <dt>瑕疵</dt><dd>${(v.defects || []).length ? v.defects.map(esc).join("、") : "未偵測到"}</dd>
              ${v.recommend_donation ? `<dt>建議</dt><dd>AI 建議改為捐贈</dd>` : ""}
              ${(v.retake_suggestions || []).length ? `<dt>補拍建議</dt><dd>${v.retake_suggestions.map(esc).join("；")}</dd>` : ""}
            </dl>` : `<p class="small muted">賣家沒有執行 AI 照片分析</p>`}
          ${ar ? `<div class="small" style="margin-top:8px">AR 原始量測：${ar.length_cm}×${ar.width_cm}×${ar.height_cm} cm</div>` : ""}
          ${it.ai?.copy ? `<div class="tiny muted" style="margin-top:6px">描述草稿來源：${esc(it.ai.copy.is_demo ? "系統自動生成" : `AI（${it.ai.copy.provider}）`)}（賣家已確認）</div>` : ""}
        </div>
      </div>

      <div class="stack">
        <div class="card">
          <div class="card-title">審核</div>
          <dl class="kv">
            <dt>賣家</dt><dd>${esc(it.seller.name)} <span class="tiny muted">${esc(it.seller.email)}</span></dd>
            <dt>申請時間</dt><dd>${fmtDateTime(rv.submitted_at)}（第 ${rv.round || 1} 次送審）</dd>
            <dt>目前結果</dt><dd>${esc(REVIEW_LABEL[rv.status] || "—")}${rv.reviewed_at ? `・${fmtDateTime(rv.reviewed_at)}` : ""}</dd>
            ${rv.comment ? `<dt>審核意見</dt><dd>${esc(rv.comment)}</dd>` : ""}
            <dt>入庫 QR</dt><dd>${it.checkin_qr ? `已產生（${{ active: "有效", used: "已報到", revoked: "已作廢" }[it.checkin_qr.status] || it.checkin_qr.status}）` : "尚未產生（核准後由系統產生）"}</dd>
          </dl>
          ${rv.seller_note ? `<div class="notice small" style="margin-top:8px"><strong>賣家補充說明：</strong>${esc(rv.seller_note)}</div>` : ""}
          ${it.can_decide ? `<div class="stack" style="margin-top:12px">
            <button class="btn ok block" id="a-approve">${icon("check").replace("<svg", '<svg style="width:16px;height:16px"')} Approve Listing 同意上架</button>
            <button class="btn ghost block" id="a-revise">Request Revision 要求補件</button>
            <button class="btn danger block" id="a-reject">Reject Listing 不同意上架</button></div>`
            : `<p class="small muted" style="margin-top:10px">此申請已完成審核，無法再次審核。</p>`}
        </div>

        <div class="card"><div class="card-title">歷史修改紀錄</div>
          ${it.revisions.map((r) => `<div class="small" style="padding:6px 0;border-bottom:1px solid var(--line)">
            <strong>第 ${r.round} 次送審</strong>・${fmtDateTime(r.submitted_at)}・${esc(r.status_label)}
            ${r.round === 1 ? "" : r.changes.length ? `<ul style="margin:4px 0 0;padding-left:18px">${r.changes.map((c) => `<li>${esc(c.label)}：${esc(fmtVal(c.before))} → ${esc(fmtVal(c.after))}</li>`).join("")}</ul>` : `<div class="tiny muted">與上次送審相比沒有修改</div>`}</div>`).join("")}
        </div>

        <div class="card"><div class="card-title">審核歷史</div>
          ${it.history.map((h) => `<div class="small" style="padding:4px 0">• ${fmtDateTime(h.created_at)} <strong>${esc(h.action_label)}</strong>・${esc(h.actor)}${h.comment ? `<div class="tiny muted" style="padding-left:12px">${esc(h.comment)}</div>` : ""}</div>`).join("")}
        </div>

        <div class="card" id="messages"><div class="card-title">與賣家的私訊</div>
          <div id="thread">${threadHTML(it.messages, "reviewer")}</div>
          <form id="mf" class="stack" style="margin-top:10px">
            <textarea id="mb" class="textarea" maxlength="1000" placeholder="例如：請補一張商品背面的照片" style="min-height:72px" aria-label="訊息內容"></textarea>
            <button class="btn" type="submit">傳送訊息</button>
            <p class="tiny muted" style="margin:0">訊息只用於溝通審核內容，無法進行任何交易操作。</p>
          </form>
        </div>
      </div>
    </div>`;
  bindHeader(view);
  if (query?.get("m") === "1") view.querySelector("#messages").scrollIntoView();

  const reload = () => renderDetail(view, { id, query });
  view.querySelector("#mf").addEventListener("submit", (e) => {
    e.preventDefault();
    const t = view.querySelector("#mb");
    run(e.submitter, async () => {
      if (!t.value.trim()) throw new Error("訊息內容不能空白");
      await post(`/api/reviewer/items/${it.id}/messages`, { body: t.value.trim() });
      t.value = "";
      view.querySelector("#thread").innerHTML = threadHTML(await get(`/api/reviewer/items/${it.id}/messages`), "reviewer");
    });
  });

  view.querySelector("#a-approve")?.addEventListener("click", () => {
    modal(`<h3>同意上架？</h3>
      <p class="small muted">核准後商品會立即公開在 Marketplace、可被買家預訂，系統會為賣家產生專屬入庫 QR Code。核准不代表已入庫。</p>
      <div class="field"><label for="ac">備註（選填）</label><textarea id="ac" class="textarea" maxlength="500" style="min-height:60px"></textarea></div>
      <div class="row" style="justify-content:flex-end"><button class="btn ghost" data-close>取消</button><button class="btn ok" id="go">確認同意上架</button></div>`,
    (m, close) => m.querySelector("#go").addEventListener("click", (e) => run(e.currentTarget, async () => {
      await post(`/api/reviewer/items/${it.id}/approve`, { comment: m.querySelector("#ac").value.trim() });
      close(); toast("已核准上架，已產生入庫 QR Code"); reload();
    })));
  });
  const reasonDialog = (title, hint, examples, url, okText, done) => modal(`<h3>${title}</h3>
      <p class="small muted">${hint}</p>
      ${examples.length ? `<div class="chips" style="margin-bottom:8px">${examples.map((x) => `<button type="button" class="chip-btn" data-ex="${esc(x)}">${esc(x)}</button>`).join("")}</div>` : ""}
      <div class="field"><label for="rr">原因（必填）</label><textarea id="rr" class="textarea" maxlength="1000" required style="min-height:90px"></textarea></div>
      <div class="row" style="justify-content:flex-end"><button class="btn ghost" data-close>取消</button><button class="btn danger" id="go">${okText}</button></div>`,
  (m, close) => {
    m.querySelectorAll("[data-ex]").forEach((b) => b.addEventListener("click", () => {
      const t = m.querySelector("#rr"); t.value = (t.value ? t.value.trim() + "\n" : "") + b.dataset.ex; t.focus();
    }));
    m.querySelector("#go").addEventListener("click", (e) => run(e.currentTarget, async () => {
      const reason = m.querySelector("#rr").value.trim();
      if (!reason) throw new Error("請填寫原因");
      await post(url, { reason });
      close(); toast(done); reload();
    }));
  });
  view.querySelector("#a-reject")?.addEventListener("click", () => reasonDialog("不同意上架", "賣家會收到通知並看到原因。不會產生入庫 QR Code，商品不會公開。", [],
    `/api/reviewer/items/${it.id}/reject`, "確認不同意上架", "已拒絕此申請"));
  view.querySelector("#a-revise")?.addEventListener("click", () => reasonDialog("要求賣家補件", "賣家可以依您的說明修改商品資料後重新送審。", REVISION_EXAMPLES,
    `/api/reviewer/items/${it.id}/request-revision`, "送出補件要求", "已要求賣家補件"));
}

function fmtVal(v) {
  if (v === null || v === undefined || v === "") return "—";
  if (Array.isArray(v)) return v.map((x) => x ?? "—").join("×");
  if (typeof v === "boolean") return v ? "有" : "無";
  return String(v).length > 60 ? String(v).slice(0, 60) + "…" : String(v);
}

// 私訊串（賣家與審核員共用的畫面）。me：目前讀者的角色（seller / reviewer），自己的訊息靠右。
export function threadHTML(msgs, me) {
  if (!msgs.length) return `<p class="small muted">尚無訊息</p>`;
  return `<div class="thread">${msgs.map((m) => `<div class="msg ${m.sender_role === me ? "mine" : ""}">
    <div class="tiny muted">${esc(m.sender)}・${fmtDateTime(m.created_at)}${m.sender_role === me ? (m.read_at ? "・已讀" : "・未讀") : ""}</div>
    <div class="bubble">${esc(m.body)}</div></div>`).join("")}</div>`;
}

