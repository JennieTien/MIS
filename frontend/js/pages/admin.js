import { del, get, patch, post, put, api } from "../api.js";
import { ITEM_STATUS_LABEL, RES_LABEL, confirmDialog, esc, fmtDate, fmtDateTime, icon, modal, price, resBadge, run, slotText,
  statusBadge, toast } from "../ui.js";

const TABS = [["overview", "總覽"], ["dates", "日期與規則"], ["openday", "Open Day"], ["dropoff", "入庫時段"], ["slots", "地下室儲位"],
  ["cats", "商品分類"], ["items", "商品"], ["orders", "訂單"], ["users", "使用者權限"], ["insp", "品管紀錄"], ["notify", "系統通知"],
  ["pay", "模擬交易紀錄"], ["audit", "稽核紀錄"]];

const table = (heads, rows) => rows.length
  ? `<div class="table-wrap"><table class="data"><thead><tr>${heads.map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table></div>`
  : `<div class="empty">${icon("box")}<p>沒有資料</p></div>`;

// 時段名額：表格內直接修改（後端會拒絕低於已預約人數的值）
const capCell = (s) => `<div class="row" style="gap:6px;flex-wrap:nowrap"><span>${s.booked} /</span>
  <input class="input" type="number" min="${Math.max(1, s.booked)}" value="${s.capacity}" data-cap="${s.id}" style="width:80px" aria-label="名額上限">
  <button class="btn ghost sm" data-cap-save="${s.id}">更新</button></div>`;
function bindCap(p, base, reload) {
  p.querySelectorAll("[data-cap-save]").forEach((b) => b.addEventListener("click", () => run(b, async () => {
    const v = +p.querySelector(`[data-cap="${b.dataset.capSave}"]`).value;
    await patch(`${base}/${b.dataset.capSave}`, { capacity: v });
    toast("名額已更新"); reload();
  })));
}
const KIND_LABEL = { listing: "上架截止（全體）", dropoff_missing: "尚未預約入庫", dropoff_day: "明天入庫", pickup: "開學前確認預訂" };

// datetime-local <-> ISO(+08:00)
const toLocal = (iso) => (iso ? iso.slice(0, 16) : "");
const fromLocal = (v) => (v ? `${v}:00+08:00` : "");

export async function render(view) {
  let tab = "overview";
  const draw = () => {
    view.innerHTML = `<h1 class="page-title">Admin Dashboard<span class="en">系統管理</span></h1>
      <div class="tabs">${TABS.map(([k, l]) => `<button class="${k === tab ? "on" : ""}" data-tab="${k}">${l}</button>`).join("")}</div>
      <div id="panel"><div class="skeleton" style="height:120px"></div></div>`;
    view.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => { tab = b.dataset.tab; draw(); }));
    const panel = view.querySelector("#panel");
    const load = () => Promise.resolve(PANELS[tab](panel, load)).catch((e) => (panel.innerHTML = `<div class="notice warn">${esc(e.message)}</div>`));
    load();
  };
  draw();
}

const PANELS = {
  async overview(p) {
    const s = await get("/api/admin/stats");
    const n = (k) => s.items[k] || 0;
    p.innerHTML = `<div class="stat-grid">
      ${[["待入庫品管", n("pending_inspection")], ["可預訂", n("available")], ["已預訂", n("reserved")], ["已售出／取貨", n("sold") + n("picked_up")],
         ["草稿", n("draft")], ["品管未通過", n("rejected")], ["使用者", s.users], ["模擬交易總額", `NT$ ${s.mock_payment_total.toLocaleString()}`]]
        .map(([l, v]) => `<div class="stat"><div class="n">${v}</div><div class="l">${l}</div></div>`).join("")}</div>
      <div class="section-head"><h2>訂單狀態</h2></div>
      <div class="stat-grid">${Object.entries(RES_LABEL).map(([k, l]) => `<div class="stat"><div class="n">${s.reservations[k] || 0}</div><div class="l">${l}</div></div>`).join("")}</div>
      <p class="notice small" style="margin-top:16px">金流尚未串接：「模擬交易總額」僅為系統紀錄，不代表已實際收款或撥款。</p>
      <div class="card stack" style="margin-top:14px" id="ai-card"><div class="skeleton" style="height:60px"></div></div>`;
    const ai = await get("/api/admin/ai/status");
    const F = { demo: "Demo（未連接 AI）", "demo-template": "Demo 範本組合（非 AI）", claude: `Claude（${ai.model}）`,
      "rule-based": "規則估算（非 AI）", "device-webxr": "裝置 WebXR（依手機支援，不支援時手動）" };
    const card = p.querySelector("#ai-card");
    card.innerHTML = `<div class="row between"><div class="card-title">AI 服務狀態</div>
        ${ai.provider === "claude" ? '<button class="btn ghost sm" id="ai-verify">測試連線</button>' : ""}</div>
      <div class="notice ${ai.provider === "demo" ? "demo" : ""} small">${esc(ai.summary)}</div>
      ${table(["功能", "目前來源"], [["商品辨識", ai.features.recognition], ["外觀評級", ai.features.condition], ["描述生成", ai.features.description],
        ["建議價", ai.features.pricing], ["AR 測量", ai.features.ar]].map(([l, k]) => `<tr><td>${l}</td><td>${esc(F[k] || k)}</td></tr>`))}
      <p class="tiny muted" style="margin:0">SDK：${ai.sdk_installed ? "已安裝" : "未安裝"}・最近一次真實 AI 結果：${ai.last_real_ai_result ? fmtDateTime(ai.last_real_ai_result) : "尚無"}。
        啟用方式：伺服器設定 <code>DX_AI_PROVIDER=claude</code> 與 <code>ANTHROPIC_API_KEY</code> 後重新啟動（API 依用量計費）。</p>
      <div id="ai-verify-out" class="small"></div>`;
    card.querySelector("#ai-verify")?.addEventListener("click", (e) => run(e.currentTarget, async () => {
      const r = await post("/api/admin/ai/verify", {});
      card.querySelector("#ai-verify-out").innerHTML = `<div class="notice ${r.ok ? "" : "warn"}">${r.ok ? "✅" : "⚠️"} ${esc(r.message)}</div>`;
    }));
  },

  async dates(p, reload) {
    const { values: v } = await get("/api/admin/settings");
    p.innerHTML = `<div class="card stack">
      <div class="form-grid two">
        <div class="field"><label>退宿日期時間</label><input class="input" type="datetime-local" id="move_out_date" value="${toLocal(v.move_out_date)}"></div>
        <div class="field"><label>上架截止時間</label><input class="input" type="datetime-local" id="listing_deadline" value="${toLocal(v.listing_deadline)}"></div>
        <div class="field"><label>開學入宿日期時間</label><input class="input" type="datetime-local" id="semester_start_date" value="${toLocal(v.semester_start_date)}"></div>
        <div class="field"><label>每人同時預訂上限</label><input class="input" type="number" min="1" max="20" id="reservation_limit" value="${v.reservation_limit}"></div>
        <div class="field"><label>Open Day 活動名稱</label><input class="input" id="open_day_name" value="${esc(v.open_day_name)}"></div>
        <div class="field"><label>Open Day 地點</label><input class="input" id="open_day_location" value="${esc(v.open_day_location)}"></div>
      </div>
      <div class="field"><label>Open Day 活動介紹（顯示在活動頁）</label><textarea class="textarea" id="open_day_intro" maxlength="500">${esc(v.open_day_intro || "")}</textarea></div>
      <div class="field"><label>未取貨處理規則（顯示給買家）</label><input class="input" id="no_show_rule" value="${esc(v.no_show_rule)}"></div>
      <label class="row small"><input type="checkbox" id="show_full_location" ${v.show_full_location ? "checked" : ""}> 對尚未預訂的買家公開完整儲位編號</label>
      <div class="form-grid two">
        <label class="row small"><input type="checkbox" id="reminders_enabled" ${v.reminders_enabled ? "checked" : ""}> 自動發送站內提醒</label>
        <div class="field"><label>重要日期前幾天開始提醒</label><input class="input" type="number" min="1" max="60" id="reminder_days_before" value="${v.reminder_days_before ?? 7}"></div>
      </div>
      <p class="tiny muted">時間以台灣時間（UTC+8）儲存。上架截止須早於退宿日，開學入宿須晚於退宿日。</p>
      <button class="btn" id="save">儲存設定</button></div>
    <div class="card stack" style="margin-top:14px">
      <div class="row between"><div class="card-title">自動提醒</div><button class="btn ghost sm" id="rem-run">立即檢查並發送</button></div>
      <p class="small muted" style="margin:0">系統每小時檢查一次：上架截止前提醒全體同學、退宿前提醒尚未預約入庫的賣家、入庫前一天提醒賣家、開學前提醒買家確認預訂。每則提醒只會發送一次。</p>
      <div id="rem-log"></div></div>`;
    const drawLog = async () => {
      const logs = await get("/api/admin/reminders");
      p.querySelector("#rem-log").innerHTML = table(["時間", "類型", "對象"], logs.slice(0, 20).map((r) =>
        `<tr><td class="small">${fmtDateTime(r.created_at)}</td><td>${esc(KIND_LABEL[r.kind] || r.kind)}</td><td>${r.user_id ? `使用者 #${r.user_id}` : "全體"}</td></tr>`));
    };
    drawLog();
    p.querySelector("#rem-run").addEventListener("click", (e) => run(e.currentTarget, async () => {
      const r = await post("/api/admin/reminders/run", {});
      const n = r.listing + r.dropoff_missing + r.dropoff_day + r.pickup;
      toast(r.enabled === false ? "自動提醒已關閉" : n ? `已發送 ${n} 則提醒` : "目前沒有需要發送的提醒");
      drawLog();
    }));
    p.querySelector("#save").addEventListener("click", (e) => run(e.currentTarget, async () => {
      const g = (id) => p.querySelector("#" + id);
      await put("/api/admin/settings", {
        move_out_date: fromLocal(g("move_out_date").value), listing_deadline: fromLocal(g("listing_deadline").value),
        semester_start_date: fromLocal(g("semester_start_date").value), reservation_limit: +g("reservation_limit").value,
        open_day_name: g("open_day_name").value, open_day_location: g("open_day_location").value, open_day_intro: g("open_day_intro").value,
        no_show_rule: g("no_show_rule").value, show_full_location: g("show_full_location").checked,
        reminders_enabled: g("reminders_enabled").checked, reminder_days_before: +g("reminder_days_before").value,
      });
      toast("設定已儲存");
      reload();
    }));
  },

  async openday(p, reload) {
    const slots = await get("/api/admin/openday-slots");
    p.innerHTML = `<div class="card stack"><div class="card-title">新增 Open Day 取貨時段</div>
      <div class="form-grid three"><div class="field"><label>日期</label><input class="input" type="date" id="d"></div>
        <div class="field"><label>開始</label><input class="input" type="time" id="s" value="10:00"></div>
        <div class="field"><label>結束</label><input class="input" type="time" id="e" value="12:00"></div>
        <div class="field"><label>人數上限</label><input class="input" type="number" id="c" value="40" min="1"></div>
        <div class="field" style="grid-column:span 2"><label>地點</label><input class="input" id="l" placeholder="例如：自強十舍地下室交誼廳"></div></div>
      <button class="btn" id="add">新增時段</button></div>
      <p class="small muted" style="margin:14px 0 6px">活動日期即為各取貨時段的日期，會顯示在 <a href="#/openday">Open Day 活動頁</a>。修改已有人選擇的時段日期、時間或地點時，系統會通知這些買家。</p>
      <div>${table(["日期", "時段", "地點", "已預約 / 上限", ""], slots.map((s) => `<tr><td>${fmtDate(s.date)}</td><td>${esc(s.start)}–${esc(s.end)}</td><td>${esc(s.location)}</td><td>${capCell(s)}</td>
        <td class="row" style="gap:6px;flex-wrap:nowrap"><button class="btn ghost sm" data-edit="${s.id}">編輯</button><button class="btn ghost sm" data-del="${s.id}" ${s.booked ? "disabled title='已有人選擇，無法刪除'" : ""}>刪除</button></td></tr>`))}</div>`;
    const g = (id) => p.querySelector("#" + id);
    g("add").addEventListener("click", (e) => run(e.currentTarget, async () => {
      if (!g("d").value) throw new Error("請選擇日期");
      await post("/api/admin/openday-slots", { date: g("d").value, start_time: g("s").value, end_time: g("e").value, capacity: +g("c").value, location: g("l").value });
      toast("已新增"); reload();
    }));
    p.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", () => run(b, async () => { await del(`/api/admin/openday-slots/${b.dataset.del}`); reload(); })));
    bindCap(p, "/api/admin/openday-slots", reload);
    p.querySelectorAll("[data-edit]").forEach((b) => b.addEventListener("click", () => {
      const s = slots.find((x) => String(x.id) === b.dataset.edit);
      modal(`<h3>編輯取貨時段</h3>
        <div class="form-grid two">
          <div class="field"><label>日期</label><input class="input" type="date" id="ed" value="${s.date}"></div>
          <div class="field"><label>人數上限（已預約 ${s.booked}）</label><input class="input" type="number" id="ec" min="${Math.max(1, s.booked)}" value="${s.capacity}"></div>
          <div class="field"><label>開始</label><input class="input" type="time" id="es" value="${s.start}"></div>
          <div class="field"><label>結束</label><input class="input" type="time" id="ee" value="${s.end}"></div></div>
        <div class="field"><label>地點</label><input class="input" id="el" value="${esc(s.location)}"></div>
        ${s.booked ? `<p class="small notice">已有 ${s.booked} 位買家選擇此時段，修改日期、時間或地點會通知他們。</p>` : ""}
        <div class="row" style="gap:8px;margin-top:12px"><button class="btn ghost grow" data-close>取消</button><button class="btn grow" id="esave">儲存</button></div>`,
      (m, close) => m.querySelector("#esave").addEventListener("click", (e) => run(e.currentTarget, async () => {
        const q = (id) => m.querySelector("#" + id).value;
        await patch(`/api/admin/openday-slots/${s.id}`, { date: q("ed"), start_time: q("es"), end_time: q("ee"), capacity: +q("ec"), location: q("el") });
        close(); toast("時段已更新"); reload();
      })));
    }));
  },

  async dropoff(p, reload) {
    const [slots, appts] = await Promise.all([get("/api/admin/dropoff-slots"), get("/api/admin/dropoff-appointments")]);
    p.innerHTML = `<div class="card stack"><div class="card-title">產生退宿週入庫時段（週一至週五）</div>
      <div class="form-grid three"><div class="field"><label>退宿週星期一</label><input class="input" type="date" id="w"></div>
        <div class="field"><label>開始</label><input class="input" type="time" id="s" value="12:00"></div>
        <div class="field"><label>結束</label><input class="input" type="time" id="e" value="13:00"></div>
        <div class="field"><label>每時段人數上限</label><input class="input" type="number" id="c" value="30"></div>
        <div class="field"><label>山上投遞地點</label><input class="input" id="lu" value="山上宿舍地下室"></div>
        <div class="field"><label>山下投遞地點</label><input class="input" id="ld" value="山下宿舍地下室"></div></div>
      <button class="btn" id="gen">產生時段</button></div>
      <div class="card stack" style="margin-top:14px"><div class="card-title">新增單一入庫時段</div>
      <div class="form-grid three"><div class="field"><label>宿舍</label><select class="select" id="oa"><option>山上</option><option>山下</option></select></div>
        <div class="field"><label>日期</label><input class="input" type="date" id="od"></div>
        <div class="field"><label>人數上限</label><input class="input" type="number" id="oc" value="30" min="1"></div>
        <div class="field"><label>開始</label><input class="input" type="time" id="os" value="12:00"></div>
        <div class="field"><label>結束</label><input class="input" type="time" id="oe" value="13:00"></div>
        <div class="field"><label>地點</label><input class="input" id="ol" placeholder="留白則為「宿舍地下室」"></div></div>
      <button class="btn" id="one">新增時段</button></div>
      <div class="section-head"><h2>入庫時段</h2></div>
      ${table(["日期", "宿舍", "時段", "地點", "已預約 / 上限", ""], slots.map((s) => `<tr><td>${fmtDate(s.date)}</td><td>${esc(s.dorm_area)}</td><td>${esc(s.start)}–${esc(s.end)}</td><td>${esc(s.location)}</td><td>${capCell(s)}</td>
        <td><button class="btn ghost sm" data-del="${s.id}">刪除</button></td></tr>`))}
      <div class="section-head"><h2>入庫預約</h2></div>
      ${table(["#", "商品", "賣家", "時段", "狀態"], appts.map((a) => `<tr><td>${a.id}</td><td>${esc(a.item_title)}</td><td>${esc(a.seller)}</td><td>${slotText(a.slot)}・${esc(a.slot.dorm_area)}</td>
        <td><span class="badge ${a.status === "checked_in" ? "ok" : a.status === "booked" ? "info" : ""}">${{ booked: "待報到", checked_in: "已報到", cancelled: "已取消" }[a.status]}</span></td></tr>`))}`;
    const g = (id) => p.querySelector("#" + id);
    g("gen").addEventListener("click", (e) => run(e.currentTarget, async () => {
      if (!g("w").value) throw new Error("請選擇退宿週的星期一");
      const r = await post("/api/admin/dropoff-slots/week", { week_start: g("w").value, start_time: g("s").value, end_time: g("e").value,
        capacity: +g("c").value, locations: { "山上": g("lu").value, "山下": g("ld").value } });
      toast(`已產生 ${r.created} 個時段`); reload();
    }));
    p.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", () => run(b, async () => { await del(`/api/admin/dropoff-slots/${b.dataset.del}`); reload(); })));
    g("one").addEventListener("click", (e) => run(e.currentTarget, async () => {
      if (!g("od").value) throw new Error("請選擇日期");
      await post("/api/admin/dropoff-slots", { dorm_area: g("oa").value, date: g("od").value, start_time: g("os").value,
        end_time: g("oe").value, capacity: +g("oc").value, location: g("ol").value.trim() });
      toast("已新增時段"); reload();
    }));
    bindCap(p, "/api/admin/dropoff-slots", reload);
  },

  async slots(p, reload) {
    const slots = await get("/api/admin/storage-slots");
    p.innerHTML = `<div class="card stack"><div class="card-title">批次新增儲位</div>
      <div class="form-grid three"><div class="field"><label>宿舍區域</label><select class="select" id="z"><option>山上</option><option>山下</option></select></div>
        <div class="field"><label>編號前綴</label><input class="input" id="px" placeholder="UP-C" pattern="[A-Z0-9-]+"></div>
        <div class="field"><label>區域名稱</label><input class="input" id="ar" placeholder="山上地下室 C 區"></div>
        <div class="field"><label>數量</label><input class="input" type="number" id="n" value="20" min="1" max="200"></div></div>
      <button class="btn" id="add">新增儲位</button></div>
      <div style="margin-top:14px">${table(["編號", "區域", "宿舍", "使用中商品", "狀態", ""], slots.map((s) => `<tr><td><strong>${esc(s.code)}</strong></td><td>${esc(s.area)}</td><td>${esc(s.zone)}</td>
        <td>${s.item_id ? `<a href="#/item/${s.item_id}">#${s.item_id}</a>` : "—"}</td><td>${s.active ? '<span class="badge ok">啟用</span>' : '<span class="badge">停用</span>'}</td>
        <td><button class="btn ghost sm" data-tog="${s.id}" data-on="${s.active ? 0 : 1}">${s.active ? "停用" : "啟用"}</button></td></tr>`))}</div>`;
    const g = (id) => p.querySelector("#" + id);
    g("add").addEventListener("click", (e) => run(e.currentTarget, async () => {
      const r = await post("/api/admin/storage-slots", { zone: g("z").value, prefix: g("px").value.trim().toUpperCase(), area: g("ar").value.trim(), count: +g("n").value });
      toast(`已新增 ${r.created} 個儲位`); reload();
    }));
    p.querySelectorAll("[data-tog]").forEach((b) => b.addEventListener("click", () => run(b, async () => {
      await api(`/api/admin/storage-slots/${b.dataset.tog}?active=${b.dataset.on === "1"}`, { method: "PATCH" }); reload();
    })));
  },

  async cats(p, reload) {
    const cats = await get("/api/admin/categories");
    const row = (c) => `<tr data-id="${c.id}"><td><input class="input" data-f="name" value="${esc(c.name)}"></td><td><input class="input" data-f="slug" value="${esc(c.slug)}"></td>
      <td><select class="select" data-f="section" style="min-width:110px"><option value="appliance" ${c.section === "appliance" ? "selected" : ""}>大型家電</option><option value="daily" ${c.section !== "appliance" ? "selected" : ""}>生活用品</option></select></td>
      <td><input type="checkbox" data-f="is_electric" ${c.is_electric ? "checked" : ""}></td><td><input class="input" type="number" data-f="reference_price" value="${c.reference_price ?? ""}" style="width:100px"></td>
      <td><input class="input" type="number" data-f="sort" value="${c.sort}" style="width:70px"></td><td><input type="checkbox" data-f="active" ${c.active ? "checked" : ""}></td>
      <td><button class="btn sm" data-save>${c.id ? "儲存" : "新增"}</button></td></tr>`;
    p.innerHTML = `<p class="small muted">參考價會在同類商品資料不足時，作為賣家的「系統建議價」。</p>
      ${table(["名稱", "代碼", "分區", "電器", "參考價", "排序", "啟用", ""], [...cats.map(row), row({ id: 0, name: "", slug: "", section: "daily", is_electric: false, reference_price: null, sort: cats.length, active: true })])}`;
    p.querySelectorAll("[data-save]").forEach((b) => b.addEventListener("click", () => run(b, async () => {
      const tr = b.closest("tr"), f = (k) => tr.querySelector(`[data-f="${k}"]`);
      const body = { name: f("name").value.trim(), slug: f("slug").value.trim(), is_electric: f("is_electric").checked, section: f("section").value,
        reference_price: f("reference_price").value ? +f("reference_price").value : null, sort: +f("sort").value, active: f("active").checked };
      const id = +tr.dataset.id;
      if (id) await put(`/api/admin/categories/${id}`, body); else await post("/api/admin/categories", body);
      toast("已儲存"); reload();
    })));
  },

  async items(p, reload) {
    const status = p.dataset.status || "";
    const items = await get(`/api/admin/items${status ? `?status=${status}` : ""}`);
    p.innerHTML = `<div class="row" style="margin-bottom:12px"><select class="select" id="st" style="max-width:220px"><option value="">全部狀態</option>
      ${Object.entries(ITEM_STATUS_LABEL).map(([k, l]) => `<option value="${k}" ${k === status ? "selected" : ""}>${l}</option>`).join("")}</select></div>
      ${table(["#", "商品", "賣家", "價格", "狀態", "儲位", "管理"], items.map((i) => `<tr><td>${i.id}</td><td><a href="#/item/${i.id}">${esc(i.title || "（草稿）")}</a></td><td class="small">${esc(i.seller_email)}</td>
        <td>${price(i)}</td><td>${statusBadge(i.status)}</td><td>${esc(i.location?.code || "—")}</td>
        <td>${i.admin_targets.length ? `<select class="select" data-item="${i.id}" style="min-width:130px"><option value="">變更狀態…</option>${i.admin_targets.map((t) => `<option value="${t}">${ITEM_STATUS_LABEL[t]}</option>`).join("")}</select>` : ""}</td></tr>`))}`;
    p.querySelector("#st").addEventListener("change", (e) => { p.dataset.status = e.target.value; reload(); });
    p.querySelectorAll("[data-item]").forEach((s) => s.addEventListener("change", async () => {
      if (!s.value) return;
      const ok = await confirmDialog("變更商品狀態", `確定將商品 #${s.dataset.item} 變更為「${ITEM_STATUS_LABEL[s.value]}」？此操作會記錄於稽核紀錄。`);
      if (!ok) { s.value = ""; return; }
      run(null, async () => { await post(`/api/admin/items/${s.dataset.item}/status`, { to: s.value }); toast("已變更"); reload(); });
    }));
  },

  async orders(p, reload) {
    const rows = await get("/api/admin/reservations");
    p.innerHTML = table(["#", "商品", "買家", "取貨時段", "管道", "狀態", ""], rows.map((r) => `<tr><td>${r.id}</td><td>${esc(r.item.title)}<div class="tiny muted">${esc(r.item.location?.code || "")}</div></td>
      <td class="small">${esc(r.buyer.email)}</td><td class="small">${slotText(r.pickup_slot)}</td><td>${r.channel === "walkin" ? "現場" : "線上"}</td><td>${resBadge(r.status)}</td>
      <td>${r.status === "active" ? `<div class="row"><button class="btn ghost sm" data-ns="${r.id}">未取貨釋出</button><button class="btn ghost sm" data-cx="${r.id}">取消</button></div>` : ""}</td></tr>`));
    const act = (attr, path, title) => p.querySelectorAll(`[${attr}]`).forEach((b) => b.addEventListener("click", async () => {
      if (!(await confirmDialog(title, "商品會重新釋出為可預訂，買家將收到通知。"))) return;
      run(b, async () => { await post(`/api/admin/reservations/${b.getAttribute(attr)}/${path}`, {}); toast("已處理"); reload(); });
    }));
    act("data-ns", "no-show", "標記未取貨並釋出？");
    act("data-cx", "cancel", "取消此預訂？");
  },

  async users(p, reload) {
    const users = await get("/api/admin/users");
    const ROLES = ["buyer", "seller", "staff", "admin"];
    p.innerHTML = `<div class="card stack"><div class="card-title">新增 Staff / Admin 帳號</div>
      <div class="form-grid three"><input class="input" id="ne" placeholder="學號@g.nccu.edu.tw"><input class="input" id="nn" placeholder="姓名">
        <select class="select" id="nr"><option value="staff">Staff 工作人員</option><option value="admin">Admin 管理員</option><option value="buyer,seller">學生（Buyer + Seller）</option></select></div>
      <button class="btn" id="add">新增帳號</button></div>
      <div style="margin-top:14px">${table(["Email", "姓名", ...ROLES.map((r) => r[0].toUpperCase() + r.slice(1)), "啟用", ""], users.map((u) => `<tr data-id="${u.id}"><td class="small">${esc(u.email)}</td><td>${esc(u.name)}</td>
        ${ROLES.map((r) => `<td><input type="checkbox" data-role="${r}" ${u.roles.includes(r) ? "checked" : ""}></td>`).join("")}
        <td><input type="checkbox" data-active ${u.is_active ? "checked" : ""}></td><td><button class="btn sm" data-save>儲存</button></td></tr>`))}</div>`;
    p.querySelector("#add").addEventListener("click", (e) => run(e.currentTarget, async () => {
      await post("/api/admin/users", { email: p.querySelector("#ne").value, name: p.querySelector("#nn").value, roles: p.querySelector("#nr").value.split(",") });
      toast("已新增"); reload();
    }));
    p.querySelectorAll("[data-save]").forEach((b) => b.addEventListener("click", () => run(b, async () => {
      const tr = b.closest("tr");
      const roles = [...tr.querySelectorAll("[data-role]:checked")].map((x) => x.dataset.role);
      await patch(`/api/admin/users/${tr.dataset.id}`, { roles, is_active: tr.querySelector("[data-active]").checked });
      toast("權限已更新");
    })));
  },

  async insp(p) {
    const rows = await get("/api/admin/inspections");
    const FT = { passed: "通過", failed: "未通過", not_tested: "Not Tested", not_applicable: "—" };
    p.innerHTML = table(["時間", "商品", "結果", "等級", "功能測試", "實測尺寸", "工作人員", "備註"], rows.map((i) => `<tr><td class="small">${fmtDateTime(i.created_at)}</td>
      <td>#${i.item_id} ${esc(i.item_title)}</td><td>${i.result === "pass" ? '<span class="badge ok">通過</span>' : '<span class="badge bad">未通過</span>'}</td><td>${esc(i.grade || "—")}</td>
      <td>${FT[i.function_test] || i.function_test}${i.test_notes ? `<div class="tiny muted">${esc(i.test_notes)}</div>` : ""}</td>
      <td class="small">${i.dims.length ? `${i.dims.length}×${i.dims.width}×${i.dims.height}` : "—"}</td><td>${esc(i.staff || "")}</td><td class="small">${esc(i.notes)}</td></tr>`));
  },

  async notify(p, reload) {
    const list = await get("/api/admin/notifications");
    p.innerHTML = `<div class="card stack"><div class="card-title">發送通知</div>
      <input class="input" id="t" placeholder="標題（例如：退宿週入庫時段開放預約）"><textarea class="textarea" id="b" placeholder="內容" style="min-height:80px"></textarea>
      <input class="input" id="u" placeholder="指定使用者信箱（留空 = 全體公告）"><button class="btn" id="send">發送</button></div>
      <div class="section-head"><h2>全體公告紀錄</h2></div>
      ${list.map((n) => `<div class="card"><strong>${esc(n.title)}</strong><p class="small" style="margin:4px 0">${esc(n.body)}</p><div class="tiny muted">${fmtDateTime(n.created_at)}</div></div>`).join("") || '<p class="muted">尚無公告</p>'}`;
    p.querySelector("#send").addEventListener("click", (e) => run(e.currentTarget, async () => {
      await post("/api/admin/notifications", { title: p.querySelector("#t").value, body: p.querySelector("#b").value, user_email: p.querySelector("#u").value || null });
      toast("已發送"); reload();
    }));
  },

  async pay(p) {
    const d = await get("/api/admin/payments");
    const ST = { mock_paid: ["ok", "模擬付款"], mock_recorded: ["ok", "模擬紀錄（舊）"], mock_refunded: ["", "模擬退款"] };
    p.innerHTML = `<p class="notice demo small"><strong>模擬交易，不是真實金流。</strong>平台尚未串接金流商：以下紀錄沒有實際扣款、收款，也沒有撥款給任何賣家。</p>
      <div class="stat-grid" style="margin:12px 0">
        <div class="stat"><div class="n">NT$ ${d.paid_total.toLocaleString()}</div><div class="l">模擬付款（有效）</div></div>
        <div class="stat"><div class="n">NT$ ${d.refunded_total.toLocaleString()}</div><div class="l">模擬退款</div></div>
        <div class="stat"><div class="n">${d.rows.length}</div><div class="l">紀錄筆數</div></div></div>
      ${table(["#", "訂單", "商品", "買家 → 賣家", "金額", "方式", "狀態", "時間"], d.rows.map((r) => `<tr><td>${r.id}</td>
        <td>#${r.reservation_id}<div class="tiny">${resBadge(r.reservation_status)}</div></td><td>${esc(r.item_title)}</td>
        <td class="small">${esc(r.buyer_email)}<br>→ ${esc(r.seller_email)}</td><td>NT$ ${r.amount.toLocaleString()}</td>
        <td class="small">${esc(r.method_label)}</td>
        <td><span class="badge ${ST[r.status]?.[0] ?? ""}">${ST[r.status]?.[1] ?? esc(r.status)}</span> <span class="badge demo">模擬</span></td>
        <td class="small">${fmtDateTime(r.created_at)}${r.refunded_at ? `<br>退款 ${fmtDateTime(r.refunded_at)}` : ""}</td></tr>`))}`;
  },

  async audit(p) {
    const rows = await get("/api/admin/audit");
    p.innerHTML = table(["時間", "操作者", "動作", "商品", "狀態變更", "說明"], rows.map((a) => `<tr><td class="small">${fmtDateTime(a.created_at)}</td><td>${a.actor_id ?? "系統"}</td>
      <td>${esc(a.action)}</td><td>${a.item_id ? `#${a.item_id}` : ""}</td><td class="small">${a.from ? `${ITEM_STATUS_LABEL[a.from] || a.from} → ${ITEM_STATUS_LABEL[a.to] || a.to}` : ""}</td><td class="small">${esc(a.detail)}</td></tr>`));
  },
};
