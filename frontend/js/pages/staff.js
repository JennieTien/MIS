import { get, post, session } from "../api.js";
import { startScanner } from "../scanner.js";
import { payBadge, MEASURE_METHOD, FUNC_STATUS, USAGE, ACCESSORIES, dims, esc, fmtDate, fmtDateTime, icon, locationText, modal, price, resBadge, run,
  slotText, statusBadge, thumb, toast } from "../ui.js";

const TABS = [["scan", "掃描 QR Code"], ["checkin", "入庫確認"], ["inspect", "品管"], ["inventory", "倉儲庫存"], ["slots", "儲位"],
  ["gate", "閘門紀錄"], ["pickup", "Open Day 取貨"], ["walkin", "現場現貨"]];
// 校正標記已停用（2026-12-05），保留名稱只為顯示舊的測量紀錄
const REF_LABEL = { marker10: "校正標記 10 cm", marker18: "校正標記 18 cm", a4: "A4 紙", card: "標準卡片" };
const CHECKIN_PREFIX = "DX1:checkin:";
const today = () => new Date(Date.now() - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 10);

export async function render(view) {
  let tab = "scan";
  let stopCam = null;
  const state = { pickDate: today() };

  const drawTabs = () => {
    view.innerHTML = `<div class="row between wrap"><h1 class="page-title">Staff Dashboard<span class="en">工作人員・入庫報到、品管與取貨核銷</span></h1>
        <a class="btn ghost sm" href="#/checkin">${icon("qr")} 開啟入庫報到機畫面</a></div>
      <div class="tabs">${TABS.map(([k, l]) => `<button class="${k === tab ? "on" : ""}" data-tab="${k}">${l}</button>`).join("")}</div>
      <div id="panel"></div>`;
    view.querySelectorAll("[data-tab]").forEach((b) => b.addEventListener("click", () => { tab = b.dataset.tab; stop(); drawTabs(); }));
    const panel = view.querySelector("#panel");
    ({ scan: scanTab, checkin: checkinTab, inspect: inspectTab, inventory: invTab, pickup: pickTab, slots: slotTab, gate: gateTab, walkin: walkTab })[tab](panel);
  };
  const stop = () => { if (stopCam) { stopCam(); stopCam = null; } };

  // ---------- 掃描 ----------
  function scanTab(panel) {
    panel.innerHTML = `
      <div class="card stack">
        <div class="row wrap"><button class="btn" id="cam">${icon("camera").replace("<svg", '<svg style="width:18px"')} 開啟相機掃描</button>
          <span class="small muted">或手動輸入 QR Code 內容</span></div>
        <div id="cam-box" class="hidden"><div class="scanner"><video id="vid" playsinline muted></video><div class="frame"></div></div></div>
        <form id="mf" class="row"><input id="code" class="input grow" placeholder="DX1:checkin:xxxx 或 DX1:pickup:xxxx" autocomplete="off"><button class="btn" type="submit">查詢</button></form>
      </div>
      <div id="result" style="margin-top:14px"></div>`;
    const $ = (s) => panel.querySelector(s);
    $("#mf").addEventListener("submit", (e) => { e.preventDefault(); lookup($("#code").value.trim()); });
    $("#cam").addEventListener("click", async (e) => {
      stop();
      try {
        $("#cam-box").classList.remove("hidden");
        stopCam = await startScanner($("#vid"), (code) => { stop(); $("#cam-box").classList.add("hidden"); $("#code").value = code; lookup(code); });
      } catch (err) { $("#cam-box").classList.add("hidden"); toast(err.message || "無法開啟相機", true); }
    });
    async function lookup(code) {
      if (!code) return;
      const box = $("#result");
      try {
        if (code.startsWith(CHECKIN_PREFIX)) {
          // 入庫 QR：掃描即報到（驗證成功才開閘門），接著由工作人員確認放入儲位
          const r = await post("/api/warehouse/scan", { code });
          box.innerHTML = `<div class="notice">${icon("check")} 報到成功・${r.gate.opened ? esc(r.gate.message) : "閘門未開啟：" + esc(r.gate.message)}</div><div id="cf"></div>`;
          confirmForm(box.querySelector("#cf"), r.record, () => {});
        } else {
          pickupResult(box, await post("/api/staff/scan", { code }), code);
        }
      } catch (e) { box.innerHTML = `<div class="notice warn"><strong>驗證失敗</strong>：${esc(e.message)}${code.startsWith(CHECKIN_PREFIX) ? "<div class=\"small\">閘門未開啟，商品狀態沒有改變。</div>" : ""}</div>`; }
    }
  }

  // 確認交付：商品已實際放入儲位 → Stored；或取消報到（沒有實際交付）
  async function confirmForm(box, rec, onDone) {
    const it = rec.item;
    const slots = (await get("/api/staff/storage-slots")).filter((s) => !s.item_id);
    box.innerHTML = `<div class="card stack" style="margin-top:12px">
        <div class="row between"><strong>報到紀錄 #${rec.id}</strong><span class="badge ${rec.status === "arrived" ? "warn" : rec.status === "confirmed" ? "ok" : ""}">${{ arrived: "已報到・待確認交付", confirmed: "已放入儲位", cancelled: "已取消" }[rec.status]}</span></div>
        <div class="lrow" style="box-shadow:none;border:1px solid var(--line)"><div class="pic">${thumb(it)}</div>
          <div class="grow"><div class="ttl">${esc(it.title)}</div><div class="sub">Listing #${it.id}・${esc(it.category || "")}・賣家 ${esc(it.seller)}</div>
            <div class="tiny muted">賣家申報尺寸：${dims(it.dims)}・報到 ${fmtDateTime(rec.scanned_at)}</div></div></div>
        ${rec.status === "arrived" ? `
          <div class="field"><label for="cs-${rec.id}">放入的儲位</label><select id="cs-${rec.id}" class="select"><option value="">選擇儲位</option>
            ${slots.map((s) => `<option value="${s.id}">${esc(s.code)}・${esc(s.area)}</option>`).join("")}</select></div>
          <div class="row"><button class="btn ok grow" data-cf="ok">確認已放入儲位・完成入庫</button><button class="btn ghost" data-cf="no">未實際交付</button></div>
          <p class="tiny muted" style="margin:0">確認後商品變成「已入庫・待品管」，品管通過才會開放買家預訂。</p>`
        : rec.status === "confirmed" ? `<div class="notice small">已放入儲位 <strong>${esc(rec.storage_slot?.code || "")}</strong>，請到「品管」分頁進行人工品管。</div>` : ""}
      </div>`;
    box.querySelector('[data-cf="ok"]')?.addEventListener("click", (e) => run(e.currentTarget, async () => {
      const sid = +box.querySelector(`#cs-${rec.id}`).value;
      if (!sid) throw new Error("請選擇儲位");
      const r = await post(`/api/warehouse/checkins/${rec.id}/confirm`, { storage_slot_id: sid });
      toast(`已入庫：儲位 ${r.storage_slot?.code}`);
      confirmForm(box, r, onDone);
      onDone();
    }));
    box.querySelector('[data-cf="no"]')?.addEventListener("click", () => {
      modal(`<h3>取消報到</h3><p class="small muted">賣家沒有實際交付商品（或交付的不是這件商品）時使用。商品會維持「已上架・尚未入庫」，系統會發給賣家新的入庫 QR Code。</p>
        <div class="field"><label for="cn-r">原因</label><input class="input" id="cn-r" maxlength="200" placeholder="例如：賣家未帶商品到場"></div>
        <div class="row" style="justify-content:flex-end;margin-top:12px"><button class="btn ghost" data-close>返回</button><button class="btn danger" id="cn-ok">取消報到</button></div>`,
      (m, close) => m.querySelector("#cn-ok").addEventListener("click", (e) => run(e.currentTarget, async () => {
        const reason = m.querySelector("#cn-r").value.trim();
        if (!reason) throw new Error("請填寫原因");
        const r = await post(`/api/warehouse/checkins/${rec.id}/cancel`, { reason });
        close(); toast("已取消報到，賣家會收到新的 QR Code");
        confirmForm(box, r, onDone);
        onDone();
      })));
    });
  }

  // ---------- 入庫確認（已掃描報到、待確認放入儲位） ----------
  async function checkinTab(panel) {
    const [arrived, recent] = await Promise.all([get("/api/warehouse/checkins?status=arrived"), get("/api/warehouse/checkins?status=all")]);
    panel.innerHTML = `<p class="small muted">賣家在倉庫入口掃描 QR Code 報到後會出現在這裡。請確認商品已實際放入儲位，商品才會正式入庫。</p>
      <div id="arr">${arrived.length ? "" : `<div class="empty">${icon("box")}<p>目前沒有待確認的報到</p></div>`}</div>
      <div class="section-head" style="margin-top:18px"><h2>最近報到紀錄</h2></div>
      ${recent.length ? `<div class="table-wrap"><table class="data"><thead><tr><th>報到時間</th><th>商品</th><th>賣家</th><th>結果</th><th>儲位</th></tr></thead><tbody>
        ${recent.slice(0, 50).map((c) => `<tr><td class="small">${fmtDateTime(c.scanned_at)}</td><td>#${c.item.id} ${esc(c.item.title)}</td><td class="small">${esc(c.item.seller)}</td>
          <td>${{ arrived: '<span class="badge warn">待確認</span>', confirmed: '<span class="badge ok">已入庫</span>', cancelled: '<span class="badge">已取消</span>' }[c.status]}</td>
          <td>${esc(c.storage_slot?.code || "—")}</td></tr>`).join("")}</tbody></table></div>` : `<p class="small muted">尚無紀錄</p>`}`;
    const box = panel.querySelector("#arr");
    for (const rec of arrived) {
      const d = document.createElement("div");
      box.appendChild(d);
      await confirmForm(d, rec, () => {});
    }
  }

  // ---------- 品管（已入庫、待品管） ----------
  async function inspectTab(panel) {
    const rows = await get("/api/staff/inspections/queue");
    panel.innerHTML = rows.length ? `<div class="table-wrap"><table class="data"><thead><tr><th>儲位</th><th>商品</th><th>賣家</th><th>入庫時間</th><th></th></tr></thead><tbody>
      ${rows.map((it) => `<tr><td><strong>${esc(it.location?.code || "—")}</strong></td><td>#${it.id} ${esc(it.title)}</td><td class="small">${esc(it.seller.name)}</td>
        <td class="small">${fmtDateTime(it.stored_at)}</td><td><button class="btn sm" data-insp="${it.id}">品管</button></td></tr>`).join("")}</tbody></table></div>
      <div id="insp-area"></div>` : `<div class="empty">${icon("check")}<p>沒有等待品管的商品</p></div>`;
    panel.querySelectorAll("[data-insp]").forEach((b) => b.addEventListener("click", () => {
      const it = rows.find((x) => String(x.id) === b.dataset.insp);
      const area = panel.querySelector("#insp-area");
      area.innerHTML = `<div class="card" style="margin-top:14px">${itemInfo(it)}</div><div id="f"></div>`;
      inspectionForm(area.querySelector("#f"), it);
      area.scrollIntoView({ behavior: "smooth" });
    }));
  }

  // ---------- 閘門紀錄 ----------
  async function gateTab(panel) {
    const [g, logs] = await Promise.all([get("/api/warehouse/gate"), get("/api/warehouse/gate-logs?limit=200")]);
    panel.innerHTML = `${g.is_mock ? `<div class="notice warn small"><strong>Mock Gate Demo</strong>：目前閘門為模擬展示，紀錄中的「開啟」只代表模擬閘門，沒有控制實體設備。</div>` : ""}
      ${logs.length ? `<div class="table-wrap" style="margin-top:12px"><table class="data"><thead><tr><th>時間</th><th>閘門</th><th>結果</th><th>原因</th><th>商品</th><th>開門</th></tr></thead><tbody>
        ${logs.map((l) => `<tr><td class="small">${fmtDateTime(l.created_at)}</td><td class="small">${esc(l.gate_id)}<div class="tiny muted">${esc(l.controller)}</div></td>
          <td>${l.result === "granted" ? '<span class="badge ok">驗證成功</span>' : '<span class="badge bad">拒絕</span>'}</td>
          <td class="small">${esc(l.reason)}</td><td class="small">${l.item_id ? `#${l.item_id}` : "—"}</td><td class="small">${l.opened ? "已開啟" : "未開啟"}</td></tr>`).join("")}</tbody></table></div>`
        : `<div class="empty">${icon("lock")}<p>尚無掃描紀錄</p></div>`}`;
  }

  function itemInfo(it) {
    const media = it.photos || [];
    return `<div class="row" style="align-items:flex-start;gap:12px"><div class="lrow" style="padding:0;box-shadow:none;background:none"><div class="pic">${thumb(it)}</div></div>
      <div class="grow"><div class="ttl" style="font-size:16px">${esc(it.title)}</div><div class="small">${price(it)}・${esc(it.category?.name || "")}${it.category?.is_electric ? "（電器）" : ""}</div>
        <div class="small muted">賣家申報尺寸：${dims(it.dims)}${it.dims.method ? `（${MEASURE_METHOD[it.dims.method]}）` : ""}</div>
        <div class="small muted">賣家自評 ${it.seller_condition || "—"}/5・使用 ${USAGE[it.usage_period] || "—"}・配件 ${ACCESSORIES[it.accessories] || "—"}${it.function_status ? `・功能申報：${FUNC_STATUS[it.function_status]}` : ""}</div>
        ${it.defects_note ? `<div class="small">瑕疵：${esc(it.defects_note)}</div>` : ""}</div></div>
      ${media.length ? `<div class="thumbs">${media.map((m) => `<a class="t" href="${esc(m.url)}" target="_blank" rel="noopener">${m.kind === "video" ? `<video src="${esc(m.url)}" muted></video><span class="badge kind">影片</span>` : `<img src="${esc(m.url)}" alt="">`}</a>`).join("")}</div>` : ""}
      <p class="small" style="margin:0">${esc(it.description)}</p>`;
  }

  function aiRefHTML(ref) {
    if (!ref || (!ref.vision && !ref.ar && !ref.photo)) return "";
    const v = ref.vision, a = ref.ar, ph = ref.photo;
    const G = { like_new: "Like New", good: "Good", fair: "Fair", poor: "Poor" };
    const rows = [];
    if (v && v.is_demo) rows.push("賣家執行的是 Demo 照片檢查，沒有 AI 外觀判讀");
    if (v && !v.is_demo) {
      if (v.product_name || v.brand || v.model_number) rows.push(`辨識：${esc([v.product_name, v.brand, v.model_number].filter(Boolean).join("・"))}`);
      if (v.condition_grade) rows.push(`AI 外觀評級：${G[v.condition_grade]}${v.recommend_donation ? "（建議捐贈）" : ""}`);
      if (v.defects?.length) rows.push(`AI 標示瑕疵：${esc(v.defects.join("、"))}`);
    }
    if (a) rows.push(`AR 原始量測：${a.length_cm}×${a.width_cm}×${a.height_cm} cm`);
    if (ph) {
      const s = ph.sides || {};
      const side = (k, zh) => (s[k] ? `${zh} ${s[k].cm} cm（±${s[k].error_cm}，第 ${s[k].photo + 1} 張）` : "");
      rows.push(`參考物拍照測量（${esc(REF_LABEL[ph.reference] || ph.reference)}）：${[side("length", "長"), side("width", "寬"), side("height", "高")].filter(Boolean).join("、")}`);
      rows.push(`參考物角點：${(ph.photos || []).map((x, i) => `第 ${i + 1} 張${x.corner_source === "auto" ? "自動辨識" : "賣家手動對準"}`).join("、")}・綠框＝參考物、紅線＝量測的兩端，請確認是否對準`);
    }
    return `<details class="small" ${ph ? "open" : ""}><summary>賣家 AI／手機測量參考（僅供參考，請以實物為準）</summary><ul class="muted">${rows.map((r) => `<li>${r}</li>`).join("")}</ul>
      ${ph ? `<div class="mphotos" id="mphotos">${(ph.photos || []).map((x, i) => `<canvas class="mphoto" data-i="${i}" aria-label="測量照片 ${i + 1}"></canvas>`).join("")}</div>` : ""}</details>`;
  }

  /** 測量照片需登入才能取得（非公開網址）：帶 token 下載後畫出參考物四角與量測端點，供工作人員比對。 */
  async function drawMeasurePhotos(box, ph) {
    if (!ph) return;
    for (const [i, info] of (ph.photos || []).entries()) {
      const c = box.querySelector(`.mphoto[data-i="${i}"]`);
      if (!c) continue;
      try {
        const res = await fetch(info.url, { headers: { Authorization: `Bearer ${session.token}` } });
        if (!res.ok) throw new Error(res.status);
        const bmp = await createImageBitmap(await res.blob());
        const k = Math.min(1, 640 / bmp.width);
        c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
        const ctx = c.getContext("2d");
        ctx.drawImage(bmp, 0, 0, c.width, c.height);
        ctx.lineWidth = 3;
        ctx.strokeStyle = "#2fd35a";
        ctx.beginPath();
        info.corners.forEach(([x, y], j) => (j ? ctx.lineTo(x * k, y * k) : ctx.moveTo(x * k, y * k)));
        ctx.closePath();
        ctx.stroke();
        ctx.font = "600 15px system-ui, sans-serif";
        for (const [key, sd] of Object.entries(ph.sides || {})) {
          if (sd.photo !== i) continue;
          const [[x1, y1], [x2, y2]] = sd.points.map(([x, y]) => [x * k, y * k]);
          ctx.strokeStyle = "#ff3b5c"; ctx.lineWidth = 3;
          ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
          const t = `${{ length: "長", width: "寬", height: "高" }[key]} ${sd.cm}`;
          ctx.fillStyle = "rgba(0,0,0,.7)"; ctx.fillRect((x1 + x2) / 2 - 4, (y1 + y2) / 2 - 18, ctx.measureText(t).width + 8, 18);
          ctx.fillStyle = "#fff"; ctx.fillText(t, (x1 + x2) / 2, (y1 + y2) / 2 - 5);
        }
      } catch {
        c.replaceWith(Object.assign(document.createElement("p"), { className: "tiny muted", textContent: `第 ${i + 1} 張測量照片無法載入` }));
      }
    }
  }

  async function inspectionForm(box, it) {
    const elec = it.category?.is_electric;
    const d = it.dims;
    box.innerHTML = `
      <div class="card stack" style="margin-top:12px">
        <div class="card-title">人工品管紀錄</div>
        ${aiRefHTML(it.ai_reference)}
        <label class="row small"><input type="checkbox" id="pm" checked> 實物與賣家照片相符</label>
        <div><div class="label">實際尺寸（cm）</div><div class="dims-grid">
          ${["length", "width", "height"].map((k) => `<div class="input-suffix"><input class="input" id="i-${k}" type="number" step="0.5" min="1" value="${d[k] ?? ""}" placeholder="${{ length: "長", width: "寬", height: "高" }[k]}"><span>cm</span></div>`).join("")}</div></div>
        ${elec ? `<div class="field"><div class="label">電器功能測試（實際通電測試）</div>
          <div class="choice-group" id="ft">${[["passed", "測試通過"], ["failed", "測試未通過"], ["not_tested", "Not Tested 未測試"]].map(([k, l]) => `<button type="button" class="choice" data-v="${k}">${l}</button>`).join("")}</div>
          <input class="input" id="tn" placeholder="測試紀錄（例如：三段風速正常、無異音）" style="margin-top:8px"></div>` : ""}
        <div class="field"><div class="label">外觀品管等級</div><div class="choice-group" id="gr">
          ${[["A", "A 近全新"], ["B", "B 良好"], ["C", "C 痕跡明顯"]].map(([k, l]) => `<button type="button" class="choice" data-v="${k}">${l}</button>`).join("")}</div></div>
        <div class="small">儲位：<strong>${esc(it.location?.code || "—")}</strong> ${esc(it.location?.area || "")}</div>
        <div class="field"><label for="nt">備註／未通過原因</label><input id="nt" class="input" maxlength="500" placeholder="未通過時必填，賣家會收到這段說明"></div>
        <div class="field"><div class="label">未通過時建議</div><select id="sg" class="select"><option value="">—</option><option value="donate">改為捐贈</option><option value="recycle">環保回收</option><option value="return">請賣家取回</option></select></div>
        <div class="row"><button class="btn ok grow" id="pass">品管通過・開放預訂</button><button class="btn danger" id="fail">未通過</button></div>
      </div>`;
    drawMeasurePhotos(box, it.ai_reference?.photo);
    const pick = (id) => { let v = null; box.querySelectorAll(`#${id} [data-v]`).forEach((b) => b.addEventListener("click", () => { v = b.dataset.v; box.querySelectorAll(`#${id} [data-v]`).forEach((x) => x.classList.toggle("on", x === b)); })); return () => v; };
    const ft = elec ? pick("ft") : () => "not_applicable";
    const gr = pick("gr");
    const $ = (s) => box.querySelector(s);
    const submit = (result) => async () => {
      const f = ft();
      if (elec && !f) throw new Error("請記錄功能測試結果（未測試請選 Not Tested）");
      if (result === "fail" && !$("#nt").value.trim()) { $("#nt").focus(); throw new Error("品管未通過請填寫原因"); }
      const body = { length_cm: +$("#i-length").value || null, width_cm: +$("#i-width").value || null, height_cm: +$("#i-height").value || null,
        photos_match: $("#pm").checked, function_test: f, test_notes: $("#tn")?.value || "", grade: gr(), result,
        notes: $("#nt").value, suggestion: $("#sg").value || null };
      const r = await post(`/api/staff/items/${it.id}/inspection`, body);
      box.innerHTML = `<div class="notice" style="margin-top:12px">${result === "pass" ? `✅ 品管通過，已開放預訂（儲位 <strong>${esc(r.item.location?.code)}</strong>）` : "已標記品管未通過，商品移出可售庫存，賣家將收到通知。"}</div>`;
      toast(result === "pass" ? "品管通過，已開放預訂" : "已記錄品管未通過");
    };
    $("#pass").addEventListener("click", (e) => run(e.currentTarget, submit("pass")));
    $("#fail").addEventListener("click", (e) => run(e.currentTarget, submit("fail")));
  }

  function pickupResult(box, r, code) {
    const res = r.reservation, it = res.item;
    const canHand = res.status === "active" && r.token_status === "active";
    const pay = res.payment;
    const unpaid = pay.required && pay.state !== "paid";
    box.innerHTML = `
      <div class="card stack">
        <div class="row between"><strong>取貨訂單 #${res.id}</strong>${resBadge(res.status)}</div>
        <dl class="kv" style="font-size:14px"><dt>買家</dt><dd>${esc(res.buyer.name)}（${esc(res.buyer.email)}）</dd>
          <dt>取貨時段</dt><dd>${slotText(res.pickup_slot)}</dd><dt>儲位</dt><dd><strong style="font-size:18px">${esc(it.location?.code || "—")}</strong> ${esc(it.location?.area || "")}</dd></dl>
        <div class="lrow" style="box-shadow:none;border:1px solid var(--line)"><div class="pic">${thumb(it)}</div><div class="grow"><div class="ttl">${esc(it.title)}</div><div class="sub">${price(it)}・${dims(it.dims)}</div></div></div>
        <div><div class="label">付款</div>${payBadge(pay)}
          ${pay.state === "paid" ? `<div class="small muted">${esc(pay.payment.method_label)}・NT$ ${pay.payment.amount.toLocaleString()}</div>` : ""}</div>
        ${r.token_status !== "active" && res.status === "active" ? `<div class="notice warn">此 QR Code 已使用或已失效（${esc(r.token_status)}），不能再次核銷。</div>` : ""}
        ${canHand && unpaid ? `<label class="notice warn row small" style="align-items:flex-start"><input type="checkbox" id="onsite" style="margin-top:3px">
          <span>此訂單尚未付款。已在現場向買家收取 NT$ ${Number(it.price).toLocaleString()}，登記為「現場收款（模擬）」。<br><span class="tiny">金流尚未串接，此登記僅為模擬紀錄。</span></span></label>` : ""}
        ${canHand ? `<button class="btn block lg" id="ho">確認交付商品・核銷取貨 QR Code</button>` : ""}
        ${res.status === "handed_over" ? `<div class="notice">已交付，等待買家現場驗收並於手機點擊「確認收貨」。</div>` : ""}
        ${r.other_pending.length ? `<div><div class="label">此買家其他待取貨商品</div>${r.other_pending.map((o) => `<div class="small">• #${o.id} ${esc(o.item.title)}・儲位 ${esc(o.item.location?.code || "—")}（需掃描各自的 QR Code）</div>`).join("")}</div>` : ""}
      </div>`;
    box.querySelector("#ho")?.addEventListener("click", (e) => run(e.currentTarget, async () => {
      const onsite = !!box.querySelector("#onsite")?.checked;
      if (unpaid && !onsite) throw new Error("尚未付款：請確認已現場收款並勾選登記，或請買家先完成模擬付款");
      const updated = await post(`/api/staff/pickups/${res.id}/handover`, { code, collect_onsite: onsite });
      toast("已交付，請買家確認收貨");
      pickupResult(box, { ...r, reservation: updated, token_status: "used" }, code);
    }));
  }

  // ---------- 倉儲庫存 ----------
  async function invTab(panel) {
    state.inv ||= { zone: "", status: "", q: "" };
    const f = state.inv;
    const p = new URLSearchParams();
    if (f.zone) p.set("zone", f.zone);
    if (f.status) p.set("status", f.status);
    if (f.q) p.set("q", f.q);
    const rows = await get(`/api/staff/inventory?${p}`);
    const opt = (v, l, cur) => `<option value="${v}" ${v === cur ? "selected" : ""}>${l}</option>`;
    panel.innerHTML = `<div class="row wrap" style="margin-bottom:12px;gap:8px">
        <select class="select" id="iz" style="max-width:140px">${opt("", "全部宿舍", f.zone)}${opt("山上", "山上", f.zone)}${opt("山下", "山下", f.zone)}</select>
        <select class="select" id="is" style="max-width:160px">${opt("", "全部在庫狀態", f.status)}${opt("stored", "已入庫（待品管／未開放）", f.status)}${opt("available", "可預訂", f.status)}${opt("reserved", "已預訂", f.status)}</select>
        <input class="input" id="iq" placeholder="搜尋商品名稱" value="${esc(f.q)}" style="max-width:220px">
        <span class="small muted">共 ${rows.length} 件</span></div>
      ${rows.length ? `<div class="table-wrap"><table class="data"><thead><tr><th>儲位</th><th>商品</th><th>狀態</th><th>入庫時間</th><th>預訂／取貨</th><th></th></tr></thead><tbody>
        ${rows.map((it) => `<tr><td><strong>${esc(it.location?.code || "—")}</strong><div class="tiny muted">${esc(it.location?.area || "")}</div></td>
          <td><a href="#/item/${it.id}">${esc(it.title)}</a><div class="tiny muted">${price(it)}・${esc(it.seller_email)}</div></td>
          <td>${statusBadge(it.status)}</td><td class="small">${fmtDateTime(it.stored_at)}</td>
          <td class="small">${it.reservation ? `${esc(it.reservation.buyer)}<div class="tiny muted">${slotText(it.reservation.pickup_slot)}</div>` : "—"}</td>
          <td><button class="btn ghost sm" data-move="${it.id}">移動儲位</button></td></tr>`).join("")}</tbody></table></div>`
        : `<div class="empty">${icon("box")}<p>沒有符合條件的在庫商品</p></div>`}`;
    const $ = (s) => panel.querySelector(s);
    $("#iz").addEventListener("change", (e) => { f.zone = e.target.value; invTab(panel); });
    $("#is").addEventListener("change", (e) => { f.status = e.target.value; invTab(panel); });
    let t;
    $("#iq").addEventListener("input", (e) => { clearTimeout(t); t = setTimeout(() => { f.q = e.target.value.trim(); invTab(panel); }, 400); });
    panel.querySelectorAll("[data-move]").forEach((b) => b.addEventListener("click", async () => {
      const it = rows.find((x) => String(x.id) === b.dataset.move);
      const free = (await get(`/api/staff/storage-slots${it.location?.zone ? `?zone=${encodeURIComponent(it.location.zone)}` : ""}`))
        .filter((s) => !s.item_id);
      modal(`<h3>移動儲位</h3><p class="small muted">「${esc(it.title)}」目前在 <strong>${esc(it.location?.code || "—")}</strong>。${it.reservation ? "已預訂的買家會收到儲位變更通知。" : ""}</p>
        <div class="field"><label for="mv-slot">新儲位</label><select class="select" id="mv-slot">${free.map((s) => `<option value="${s.id}">${esc(s.code)}・${esc(s.area)}</option>`).join("")}</select></div>
        <div class="field"><label for="mv-r">原因（選填）</label><input class="input" id="mv-r" maxlength="200"></div>
        <div class="row" style="justify-content:flex-end;margin-top:12px"><button class="btn ghost" data-close>取消</button><button class="btn" id="mv-ok" ${free.length ? "" : "disabled"}>確認移動</button></div>`,
      (m, close) => m.querySelector("#mv-ok").addEventListener("click", (e) => run(e.currentTarget, async () => {
        const r = await post(`/api/staff/items/${it.id}/relocate`, { storage_slot_id: +m.querySelector("#mv-slot").value, reason: m.querySelector("#mv-r").value.trim() });
        close(); toast(`已移至 ${r.location?.code}`); invTab(panel);
      })));
    }));
  }

  // ---------- Open Day 取貨清單 ----------
  async function pickTab(panel) {
    panel.innerHTML = `<div class="row" style="margin-bottom:12px"><input type="date" class="input" id="pd" value="${state.pickDate}" style="max-width:200px">
      <span class="small muted">交付商品請使用「掃描 QR Code」核銷</span></div><div id="pl"></div>`;
    panel.querySelector("#pd").addEventListener("change", (e) => { state.pickDate = e.target.value; pickTab(panel); });
    const rows = await get(`/api/staff/pickups?date=${state.pickDate}`);
    panel.querySelector("#pl").innerHTML = rows.length ? `<div class="table-wrap"><table class="data"><thead><tr><th>時段</th><th>儲位</th><th>商品</th><th>買家</th><th>付款</th><th>狀態</th></tr></thead><tbody>
      ${rows.map((r) => `<tr><td>${esc(r.pickup_slot.start)}–${esc(r.pickup_slot.end)}</td><td><strong>${esc(r.item.location?.code || "—")}</strong></td><td>${esc(r.item.title)}</td><td>${esc(r.buyer.name)}<div class="tiny muted">${esc(r.buyer.email)}</div></td><td>${payBadge(r.payment)}</td><td>${resBadge(r.status)}</td></tr>`).join("")}
      </tbody></table></div>` : `<div class="empty">${icon("ticket")}<p>${fmtDate(state.pickDate)} 沒有取貨預約</p></div>`;
  }

  // ---------- 儲位 ----------
  async function slotTab(panel) {
    const slots = await get("/api/staff/storage-slots");
    const byArea = {};
    slots.forEach((s) => (byArea[s.area] ||= []).push(s));
    panel.innerHTML = Object.entries(byArea).map(([area, list]) => `<div class="card"><div class="row between"><div class="card-title">${esc(area)}</div>
      <span class="small muted">使用中 ${list.filter((s) => s.item_id).length} / ${list.length}</span></div>
      <div class="slot-grid" style="grid-template-columns:repeat(auto-fill,minmax(88px,1fr))">${list.map((s) => `<div class="slot" style="cursor:default;${s.item_id ? "background:var(--primary-tint);border-color:var(--primary-soft)" : ""}">
        <strong style="font-size:13px">${esc(s.code)}</strong><span>${s.item_id ? `商品 #${s.item_id}` : "空"}</span></div>`).join("")}</div></div>`).join("");
  }

  // ---------- 現場現貨 ----------
  async function walkTab(panel) {
    const items = await get("/api/items?status=available");
    panel.innerHTML = `
      <p class="notice small">Open Day 現場未預訂的同學：由工作人員登記，系統使用與線上預訂相同的鎖定機制，避免同一件商品重複交付。同學需先以政大信箱登入平台一次。</p>
      <div class="card stack" style="margin-top:12px">
        <div class="field"><label for="wi">現貨商品（剩餘 ${items.length} 件）</label><select id="wi" class="select">${items.map((i) => `<option value="${i.id}">${esc(i.location?.code || "")}・${esc(i.title)}・${price(i)}</option>`).join("")}</select></div>
        <div class="field"><label for="we">同學政大信箱</label><input id="we" class="input" type="email" placeholder="學號@g.nccu.edu.tw"></div>
        <button class="btn block" id="wgo" ${items.length ? "" : "disabled"}>登記預訂</button>
      </div><div id="wres" style="margin-top:12px"></div>`;
    panel.querySelector("#wgo").addEventListener("click", (e) => run(e.currentTarget, async () => {
      const r = await post("/api/staff/walkin", { item_id: +panel.querySelector("#wi").value, buyer_email: panel.querySelector("#we").value.trim() });
      toast("已登記，請核銷交付");
      pickupResult(panel.querySelector("#wres"), { reservation: r, token_status: "active", other_pending: [] }, r.qr.code);
    }));
  }

  drawTabs();
  return stop;
}
