import { api, get, patch, post, put } from "../api.js";
import { navigate } from "../app.js";
import { arDiagnose } from "../ar.js";
import { cameraDiagnose, openSmartCamera } from "../camera.js";
import { MEASURE_METHOD, confirmDialog, dims, dimsList, esc, fmtDateTime, icon, price, run, toast } from "../ui.js";
import { parseDim } from "../measure_math.js";

const GRADE_TEXT = { like_new: "Like New 近全新", good: "Good 良好", fair: "Fair 使用痕跡明顯", poor: "Poor 磨損嚴重" };
const CONF_TEXT = { high: "高", medium: "中", low: "低" };

const STEP_NAMES = ["照片・AI 品管", "尺寸測量", "商品問答", "描述・送出審核"];

export async function render(view, { id, query }) {
  view.className = "view narrow";
  if (!id) return renderTypePicker(view);

  const [cats, arInfo] = await Promise.all([get("/api/categories"), arDiagnose()]);
  let item = await get(`/api/items/${id}`);
  if (!["draft", "revision_requested"].includes(item.status)) {
    view.innerHTML = `<div class="empty">${icon("box")}<h2>此商品已送出</h2><p>目前狀態：${esc(item.status_label)}</p><a class="btn" href="#/listing/${item.id}">查看審核狀態</a></div>`;
    return;
  }
  // 審核員要求補件：在每一步上方顯示補件要求
  let revisionNote = "";
  if (item.status === "revision_requested") {
    const st = await get(`/api/seller/items/${item.id}/review`);
    const last = st.reviews.find((r) => r.status === "revision_requested");
    revisionNote = `<div class="notice warn small"><strong>審核員要求補件：</strong>${esc(last?.comment || "")}
      <div class="tiny" style="margin-top:4px">修改完成後請在最後一步重新送出審核。<a href="#/listing/${item.id}">查看審核訊息</a></div></div>`;
  }
  let step = Math.min(Math.max(parseInt(query.get("step") || "0", 10) || 0, 0), 3);
  let aiResult = null;
  let pendingAnalyze = false;  // 智慧相機拍完後自動執行一次照片分析
  const cam = cameraDiagnose();
  let copyInfo = item.description_source ? { provider: item.description_source } : null;
  const catById = (cid) => cats.find((c) => c.id === cid);
  const isElectric = () => !!catById(item.category_id ?? item.category?.id)?.is_electric;

  const save = async (data) => { item = await patch(`/api/seller/items/${item.id}`, data); return item; };
  const go = (n) => { step = n; draw(); window.scrollTo(0, 0); };

  function shell(inner, nextLabel = "下一步") {
    return `
      <div class="row between"><button class="back" id="prev">${icon("chevL")} ${step === 0 ? "我的上架" : "上一步"}</button>
        <span class="badge ${item.listing_type === "donate" ? "free" : "info"}">${item.listing_type === "donate" ? "免費捐贈 Donate" : "出售 Sell"}</span></div>
      <h1 class="page-title">${STEP_NAMES[step]}<span class="en">AI Smart Listing・Step ${step + 1} / 4</span></h1>
      <div class="stepper">${STEP_NAMES.map((_, i) => `<i class="${i <= step ? "on" : ""}"></i>`).join("")}</div>
      <div class="stack-lg">${revisionNote}${inner}</div>
      <div style="margin-top:26px"><button class="btn block lg" id="next">${nextLabel}</button></div>`;
  }

  function bindCommon() {
    view.querySelector("#prev").addEventListener("click", () => (step === 0 ? navigate("seller") : go(step - 1)));
  }

  // ---------- Step 1：照片 + AI 品管 ----------
  function step1() {
    const photos = (item.photos || []).filter((p) => p.kind === "photo");
    const videos = (item.photos || []).filter((p) => p.kind === "video");
    const cid = item.category?.id ?? "";
    view.innerHTML = shell(`
      <div class="field"><label for="title">商品名稱</label><input id="title" class="input" maxlength="60" placeholder="例如：直立式電風扇" value="${esc(item.title)}"></div>
      <div class="dims-grid" style="grid-template-columns:1fr 1fr">
        <div class="field"><label for="brand">品牌（選填）</label><input id="brand" class="input" maxlength="60" placeholder="例如：大同" value="${esc(item.brand || "")}"></div>
        <div class="field"><label for="model">型號（選填）</label><input id="model" class="input" maxlength="60" placeholder="機身銘牌上的型號" value="${esc(item.model_number || "")}"></div>
      </div>
      <div class="field"><label for="cat">商品類別</label><select id="cat" class="select"><option value="">請選擇</option>
        ${cats.map((c) => `<option value="${c.id}" ${c.id === cid ? "selected" : ""}>${esc(c.name)}${c.is_electric ? "（電器）" : ""}</option>`).join("")}</select></div>

      <div>
        <div class="label">商品外觀照片（至少 1 張，最多 8 張）</div>
        ${cam.supported ? `<button type="button" class="btn block" id="smartcam" style="margin-bottom:8px" ${photos.length >= 8 ? "disabled" : ""}>${icon("camera").replace("<svg", '<svg style="width:18px;height:18px;vertical-align:-3px"')} 智慧相機拍攝</button>
          <p class="tiny muted" style="margin:0 0 8px">依序引導拍正面、側面、${isElectric() ? "銘牌" : "背面"}與瑕疵處，並即時檢查光線、清晰度與穩定度（畫質檢查，不判斷新舊）。</p>`
          : `<p class="tiny muted" style="margin:0 0 8px">無法使用智慧相機：${esc(cam.reason)}請改用下方上傳。</p>`}
        ${photos.length >= 8 ? `<p class="tiny muted" style="margin:0 0 8px">已達 8 張上限，要換照片請先刪除下方的照片。</p>` : `
        <label class="upload-zone" for="ph">
          <div>${icon("image")}<div class="small">從相簿或檔案選擇照片（可一次選多張）</div><span class="pill">選擇照片</span></div>
        </label>
        <label class="btn ghost block only-touch" for="ph-cam" style="margin-top:8px">${icon("camera").replace("<svg", '<svg style="width:18px;height:18px;vertical-align:-3px"')} 直接拍照</label>
        <p class="tiny muted" style="margin:6px 0 0">正面、側面、瑕疵處各一張最清楚。支援 JPG、PNG、WebP；還可以再加 ${8 - photos.length} 張。</p>`}
        <!-- 不加 capture：手機會讓使用者選相簿、檔案或相機；ph-cam 才直接開相機 -->
        <input id="ph" type="file" accept="image/jpeg,image/png,image/webp" multiple hidden>
        <input id="ph-cam" type="file" accept="image/jpeg,image/png,image/webp" capture="environment" hidden>
        <div class="thumbs">${photos.map((p) => `<div class="t"><img src="${esc(p.url)}" alt=""><button data-del="${p.id}" aria-label="刪除">×</button></div>`).join("")}</div>
      </div>

      <div id="vid-block" class="${isElectric() ? "" : "hidden"}">
        <div class="label">電器運轉影片（選填）</div>
        <p class="small muted" style="margin:0 0 8px">影片只作為工作人員參考，功能是否正常以入庫品管時的實際測試為準。</p>
        <label class="btn ghost sm" for="vd">${icon("camera")} 上傳運轉影片</label>
        <input id="vd" type="file" accept="video/mp4,video/webm,video/quicktime" hidden>
        <div class="thumbs">${videos.map((p) => `<div class="t"><video src="${esc(p.url)}" muted></video><span class="badge kind">影片</span><button data-del="${p.id}" aria-label="刪除">×</button></div>`).join("")}</div>
      </div>

      <div class="ai-box">
        <div class="row between"><strong>${icon("spark").replace("<svg", '<svg style="width:18px;height:18px;vertical-align:-3px;color:var(--primary)"')} AI 智慧品管</strong>
          <button class="btn soft sm" id="ai" ${photos.length ? "" : "disabled"}>分析照片</button></div>
        <div id="ai-out" class="small" style="margin-top:8px">${aiResult ? aiHTML(aiResult) : '<span class="muted">上傳照片後可辨識商品類型、品牌型號、外觀評級與照片品質。AI 建議僅供參考，可逐項套用或修改，最終由工作人員人工品管。</span>'}</div>
      </div>

      <div class="field"><label>外觀新舊程度（賣家自評）</label><div class="stars input-stars" id="cond">
        ${[1, 2, 3, 4, 5].map((n) => `<button type="button" data-n="${n}" aria-label="${n} 星">${icon("star", n <= (item.seller_condition || 0) ? "on" : "")}</button>`).join("")}</div>
        <div class="tiny muted">5 = 近全新・1 = 磨損嚴重</div></div>
      <div class="field"><label for="defects">瑕疵說明（選填）</label><input id="defects" class="input" maxlength="300" placeholder="例如：右側有輕微刮痕" value="${esc(item.defects_note)}"></div>
    `);
    bindCommon();
    let cond = item.seller_condition;
    const $ = (s) => view.querySelector(s);
    const persistText = () => save({ title: $("#title").value.trim(), brand: $("#brand").value.trim(), model_number: $("#model").value.trim(),
      category_id: $("#cat").value ? +$("#cat").value : null,
      seller_condition: cond ?? null, defects_note: $("#defects").value.trim() });

    $("#cat").addEventListener("change", () => {
      const c = catById(+$("#cat").value);
      $("#vid-block").classList.toggle("hidden", !c?.is_electric);
    });
    $("#cond").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
      cond = +b.dataset.n;
      $("#cond").querySelectorAll("button").forEach((x) => x.querySelector("svg").classList.toggle("on", +x.dataset.n <= cond));
    }));
    const upload = async (files, kind) => {
      for (const f of files) {
        const fd = new FormData();
        fd.append("file", f);
        fd.append("kind", kind);
        try { item = await api(`/api/seller/items/${item.id}/photos`, { method: "POST", form: fd }); }
        catch (e) { toast(`${f.name}：${e.message}`, true); }
      }
    };
    // 相簿／檔案（可多選）與直接拍照共用：超過剩餘張數只上傳前幾張並說明
    const onPhotos = async (e) => {
      const input = e.target;
      let files = [...input.files];
      input.value = "";  // 清空，才能再次選同一張
      if (!files.length) return;
      const left = 8 - (item.photos || []).filter((p) => p.kind === "photo").length;
      if (left <= 0) { toast("已達 8 張上限，請先刪除照片", true); return; }
      if (files.length > left) {
        toast(`最多 8 張，這次只上傳前 ${left} 張`, true);
        files = files.slice(0, left);
      } else toast(files.length > 1 ? `上傳 ${files.length} 張照片中…` : "上傳中…");
      await persistText();
      await upload(files, "photo");
      draw();
    };
    $("#ph").addEventListener("change", onPhotos);
    $("#ph-cam").addEventListener("change", onPhotos);
    $("#smartcam")?.addEventListener("click", (e) => run(e.currentTarget, async () => {
      await persistText();
      const left = 8 - (item.photos || []).filter((p) => p.kind === "photo").length;
      let shots;
      try { shots = await openSmartCamera({ isElectric: !!catById(+$("#cat").value)?.is_electric, maxShots: left }); }
      catch (err) { toast(`${err.message}，請改用一般上傳`, true); return; }
      if (!shots.length) return;
      toast(`上傳 ${shots.length} 張照片中…`);
      await upload(shots.map((x) => x.file), "photo");
      pendingAnalyze = true;
      draw();
    }));
    $("#vd").addEventListener("change", async (e) => {
      toast("影片上傳中…");
      await persistText();
      await upload([...e.target.files], "video");
      draw();
    });
    view.querySelectorAll("[data-del]").forEach((b) => b.addEventListener("click", () => run(b, async () => {
      await persistText();
      item = await api(`/api/seller/items/${item.id}/photos/${b.dataset.del}`, { method: "DELETE" });
      draw();
    })));
    $("#ai").addEventListener("click", (e) => run(e.currentTarget, async () => {
      await persistText();
      $("#ai-out").innerHTML = '<span class="muted">分析中…</span>';
      try { aiResult = await post(`/api/seller/items/${item.id}/ai/analyze`); }
      catch (err) { $("#ai-out").innerHTML = `<span class="muted">${esc(err.message)}</span>`; return; }
      $("#ai-out").innerHTML = aiHTML(aiResult);
      bindAI();
    }));
    function bindAI() {
      const r = aiResult;
      if (!r) return;
      const setVal = (sel, v, msg) => { $(sel).value = v; toast(msg || "已套用 AI 建議，仍可修改"); };
      const actions = {
        "ai-title": () => setVal("#title", r.product_name),
        "ai-brand": () => setVal("#brand", r.brand),
        "ai-model": () => setVal("#model", r.model_number),
        "ai-cat": () => { $("#cat").value = r.category_id; $("#cat").dispatchEvent(new Event("change")); toast("已套用 AI 建議類別，仍可修改"); },
        "ai-cond": () => { $("#cond").querySelector(`[data-n="${r.condition_suggestion}"]`).click(); toast("已套用外觀建議，仍可修改星數"); },
        "ai-def": () => setVal("#defects", r.defects.join("、"), "已加入瑕疵說明，可再編輯"),
      };
      Object.entries(actions).forEach(([id, fn]) => $(`#${id}`)?.addEventListener("click", fn));
      $("#ai-all")?.addEventListener("click", () => {
        Object.keys(actions).forEach((id) => { if ($(`#${id}`)) actions[id](); });
        toast("已套用全部 AI 建議，請逐項確認");
      });
      $("#ai-donate")?.addEventListener("click", () => run(null, async () => { await persistText(); await save({ listing_type: "donate" }); toast("已改為免費捐贈"); draw(); }));
    }
    bindAI();
    if (pendingAnalyze) { pendingAnalyze = false; $("#ai").click(); }
    $("#next").addEventListener("click", (e) => run(e.currentTarget, async () => {
      await persistText();
      if (!item.title) throw new Error("請輸入商品名稱");
      if (!item.category) throw new Error("請選擇商品類別");
      if (!(item.photos || []).some((p) => p.kind === "photo")) throw new Error("請至少上傳一張商品照片");
      if (!item.seller_condition) throw new Error("請評估外觀新舊程度");
      go(1);
    }));
  }

  function aiHTML(r) {
    const cat = r.category_guess ? cats.find((c) => c.slug === r.category_guess) : null;
    const issues = (r.photo_checks || []).flatMap((c) => c.issues.map((i) => `${c.file.slice(0, 8)}…：${i}`));
    const btn = (id, t = "套用") => `<button class="btn ghost sm" id="${id}">${t}</button>`;
    const recog = [
      r.product_name ? `<li>建議名稱：${esc(r.product_name)} ${btn("ai-title")}</li>` : "",
      cat ? `<li>建議類別：${esc(cat.name)}${r.detected_type ? `（${esc(r.detected_type)}）` : ""} ${r.category_id ? btn("ai-cat") : ""}</li>`
        : r.detected_type ? `<li>辨識類型：${esc(r.detected_type)}</li>` : "",
      r.brand ? `<li>品牌：${esc(r.brand)} ${btn("ai-brand")}</li>` : "",
      r.model_number ? `<li>型號：${esc(r.model_number)} ${btn("ai-model")}</li>` : "",
    ].join("");
    const cond = [
      r.condition_grade ? `<li>外觀評級：<strong>${GRADE_TEXT[r.condition_grade]}</strong>${r.condition_notes ? `（${esc(r.condition_notes)}）` : ""} ${btn("ai-cond", `套用為 ${r.condition_suggestion} 星`)}</li>` : "",
      r.defects?.length ? `<li>可見瑕疵：${r.defects.map(esc).join("、")} ${btn("ai-def", "加入說明")}</li>` : "",
    ].join("");
    const any = recog || cond;
    return `
      ${r.is_demo ? `<div class="notice demo" style="margin-bottom:8px"><strong>Demo・非 AI 判讀</strong>：${esc(r.notes[0] || "")}</div>`
        : `<div class="row between"><span class="badge info">AI 建議（${esc(r.provider)}）${r.recognition_confidence ? `・辨識把握度${CONF_TEXT[r.recognition_confidence]}` : ""}</span>${any ? btn("ai-all", "全部套用") : ""}</div>`}
      ${recog ? `<div class="label" style="margin-top:8px">商品辨識</div><ul>${recog}</ul>` : ""}
      ${cond ? `<div class="label" style="margin-top:8px">外觀評估</div><ul>${cond}</ul>` : ""}
      ${!r.is_demo && !any ? '<p class="muted">AI 無法從照片辨識商品或判斷外觀，請手動填寫，或依下方建議補拍。</p>' : ""}
      <div class="label" style="margin-top:8px">照片品質（實際計算）</div>
      <ul>${issues.length ? issues.map((i) => `<li>${esc(i)}</li>`).join("") : "<li>解析度、亮度、清晰度皆正常</li>"}</ul>
      ${r.retake_suggestions?.length ? `<div class="label" style="margin-top:8px">補拍建議</div><ul>${r.retake_suggestions.map((i) => `<li>${esc(i)}</li>`).join("")}</ul>` : ""}
      ${r.recommend_donation ? `<div class="notice warn" style="margin-top:8px">AI 評估外觀為 Poor，可能不適合出售，建議改為免費捐贈或環保回收（最後仍由工作人員判定）。<button class="btn ghost sm" id="ai-donate">改為捐贈</button></div>` : ""}
      <p class="tiny muted" style="margin:8px 0 0">AI 不會從照片判定電器功能；功能以入庫品管時工作人員實際測試為準。${r.is_demo ? "" : esc(r.notes[0] || "")}</p>`;
  }

  // ---------- Step 2：商品尺寸（手動輸入／使用手機測量，二選一） ----------
  // 使用手機測量在獨立的測量頁（#/measure/:id）進行：支援 WebXR 的 Android 可用 AR，其他手機（含 iPhone）用參考物拍照。
  function step2() {
    const KEYS = ["length", "width", "height"];
    const ZH = { length: "長 Length", width: "寬 Width", height: "高 Height" };
    const CAMERA = ["mobile_ar", "mobile_photo"];
    view.innerHTML = shell(`
      <div>
        <div class="label">商品尺寸<span class="tiny muted">・必填・單位 cm</span></div>
        <p class="small muted" style="margin:2px 0 10px">請選擇一種測量方式（二選一）。品管時工作人員會再實際測量。</p>
        <div class="method-pick" role="radiogroup" aria-label="尺寸測量方式">
          <button type="button" class="method-card" role="radio" data-m="manual">
            ${icon("edit").replace("<svg", '<svg class="mi"')}<strong>手動輸入尺寸</strong><span class="small muted">用捲尺量好後填入長、寬、高</span></button>
          <button type="button" class="method-card" role="radio" data-m="camera">
            ${icon("ruler").replace("<svg", '<svg class="mi"')}<strong>使用手機測量</strong><span class="small muted">${arInfo.supported ? "AR 測量，或用參考物拍照測量" : "用參考物（校正標記、A4 紙等）拍照測量"}</span></button>
        </div>
      </div>
      <div id="mpanel"></div>`);
    bindCommon();
    const $ = (sel) => view.querySelector(sel);
    const method = () => item.dims.method;
    const family = () => (CAMERA.includes(method()) ? "camera" : method());
    const completed = () => item.dims.status === "completed";

    function paintPicker() {
      view.querySelectorAll(".method-card").forEach((b) => {
        const on = b.dataset.m === family();
        b.classList.toggle("on", on);
        b.setAttribute("aria-checked", on ? "true" : "false");
      });
    }

    async function choose(m) {
      if (m === family()) return;
      const target = m === "camera" ? "mobile_photo" : "manual";
      if (method() && completed()) {
        const ok = await confirmDialog("切換測量方式？",
          `目前的尺寸 <strong>${esc(dims(item.dims))}</strong>（${esc(MEASURE_METHOD[method()])}）會被清除，需要${m === "manual" ? "重新填寫" : "用手機重新測量"}。`, "切換並清除");
        if (!ok) return;
      }
      item = await put(`/api/seller/items/${item.id}/dimensions/method`, { method: target });
      paint();
    }
    view.querySelectorAll(".method-card").forEach((b) => b.addEventListener("click", () => run(b, () => choose(b.dataset.m))));

    // ----- A. 手動輸入 -----
    function manualPanel() {
      const d = item.dims;
      $("#mpanel").innerHTML = `<div class="card flat stack" id="manual-panel">
        <div class="small muted">範例：長 60 cm、寬 40 cm、高 30 cm（可輸入到小數點後一位）</div>
        <div class="dims-grid">
          ${KEYS.map((k) => `<div class="field"><label for="d-${k}" class="small">${ZH[k]}</label>
            <div class="input-suffix"><input id="d-${k}" class="input" type="text" inputmode="decimal" autocomplete="off"
              placeholder="例 ${{ length: 60, width: 40, height: 30 }[k]}" value="${d.method === "manual" && d[k] != null ? d[k] : ""}"
              aria-describedby="e-${k}"><span>cm</span></div>
            <div class="field-err" id="e-${k}" role="alert"></div></div>`).join("")}
        </div>
        <details class="small"><summary>怎麼量？</summary>
          <ul class="muted"><li>長：商品最長的水平邊</li><li>寬：與長垂直的水平邊</li><li>高：從地面量到最高點</li></ul></details>
        <p class="tiny muted" id="manual-state">${d.method === "manual" && completed() ? "已儲存。修改後按「下一步」會更新。" : "尚未儲存，填完按「下一步」。"}</p></div>`;
      KEYS.forEach((k) => {
        const el = $(`#d-${k}`);
        el.addEventListener("blur", () => { if (el.value.trim()) check(k); });
        el.addEventListener("input", () => { if (el.classList.contains("invalid")) check(k); });
      });
    }
    function check(k) {
      const r = parseDim($(`#d-${k}`).value);
      $(`#d-${k}`).classList.toggle("invalid", !!r.error);
      $(`#e-${k}`).textContent = r.error ? `${ZH[k].split(" ")[0]}：${r.error}` : "";
      return r;
    }

    // ----- B. 使用手機測量（在測量頁進行，這裡顯示結果） -----
    function cameraPanel() {
      const d = item.dims;
      const done = completed();
      const note = d.method === "mobile_ar" ? "AR 測量為估算值" : "由照片與參考物計算，含估計誤差";
      $("#mpanel").innerHTML = `<div class="card flat stack" id="camera-panel">
        ${done ? `<div class="ar-done" id="cam-done"><div class="row between"><strong>已確認的測量結果</strong><span class="badge ok">${esc(MEASURE_METHOD[d.method])}</span></div>
            ${dimsList(d)}<div class="tiny muted">測量時間：${fmtDateTime(d.measured_at)}・${note}，品管時工作人員會再實際測量。</div></div>`
          : d.status === "failed" ? `<div class="notice warn small" id="cam-failed">上次手機測量沒有完成，沒有儲存任何尺寸。請重新測量或改用手動輸入。</div>`
          : `<ol class="small ar-guide" id="cam-guide">
              ${arInfo.supported ? "<li>此裝置支援 AR：可以直接用 AR 量測，不需要參考物</li>" : ""}
              <li>準備參考物：列印的校正標記（建議）、A4 白紙或學生證等標準卡片</li>
              <li>參考物平貼在商品要量的那一面，正面拍一張（量寬、高）、側面拍一張（量長）</li>
              <li>在照片上對準參考物、點商品兩端，確認後自動帶回這裡</li></ol>`}
        <a class="btn block" id="cam-start" href="#/measure/${item.id}">${done || d.status === "failed" ? "重新測量" : "開始測量"}</a>
      </div>`;
    }

    function paint() {
      paintPicker();
      if (family() === "manual") manualPanel();
      else if (family() === "camera") cameraPanel();
      else $("#mpanel").innerHTML = `<p class="small muted" id="pick-hint">請先選擇上方其中一種測量方式。</p>`;
    }
    paint();

    $("#next").addEventListener("click", (e) => run(e.currentTarget, async () => {
      if (!method()) throw new Error("請選擇尺寸測量方式：手動輸入或使用手機測量");
      if (family() === "camera") {
        if (!completed()) throw new Error("請完成手機測量並按「確認並帶回表單」，或改用手動輸入");
        return go(2);
      }
      const res = KEYS.map(check);
      if (res.some((r) => r.error)) throw new Error("請修正尺寸欄位的錯誤（長、寬、高都必須是大於 0 的數字）");
      const [l, w, h] = res.map((r) => r.value);
      const d = item.dims;
      if (!(completed() && d.length === l && d.width === w && d.height === h)) {
        item = await put(`/api/seller/items/${item.id}/dimensions/manual`, { length_cm: l, width_cm: w, height_cm: h });
      }
      go(2);
    }));
  }

  // ---------- Step 3：按鈕式問答 ----------
  function step3() {
    const elec = isElectric();
    const ch = (name, opts, val) => `<div class="choice-group" data-q="${name}">${Object.entries(opts).map(([k, v]) =>
      `<button type="button" class="choice ${String(val) === k ? "on" : ""}" data-v="${k}">${v}</button>`).join("")}</div>`;
    view.innerHTML = shell(`
      <div class="field"><div class="label">刊登方式</div>
        <div class="choice-big" data-q="listing_type">
          <button type="button" class="choice-tile ${item.listing_type === "sell" ? "on" : ""}" data-v="sell"><strong>出售 Sell</strong><span class="small muted">設定售價</span></button>
          <button type="button" class="choice-tile ${item.listing_type === "donate" ? "on" : ""}" data-v="donate"><strong>免費捐贈 Donate</strong><span class="small muted">送給需要的同學</span></button>
        </div></div>
      <div class="field"><div class="label">使用時間</div>${ch("usage_period", { lt1: "一年內", "1to2": "1–2 年", gt2: "2 年以上" }, item.usage_period)}</div>
      <div class="field"><div class="label">是否有說明書</div>${ch("has_manual", { true: "有", false: "無" }, item.has_manual)}</div>
      <div class="field"><div class="label">是否附配件</div>${ch("accessories", { full: "完整", partial: "部分", none: "無" }, item.accessories)}</div>
      <div class="field"><div class="label">功能測試狀態</div>${elec
          ? ch("function_status", { normal: "測試正常", partial: "部分異常", not_tested: "尚未測試" }, item.function_status)
          : ch("function_status", { normal: "功能正常", partial: "部分異常", not_applicable: "不適用（無功能可測）" }, item.function_status)}
        <div class="tiny muted" style="margin-top:4px">此為賣家申報，買家看到的功能狀態以工作人員品管實測為準；未測試者標示 Not Tested。</div></div>
      <div class="field ${item.listing_type === "donate" ? "hidden" : ""}" id="price-block"><label for="price">預期售價（NT$）</label>
        <div class="row"><div class="input-suffix grow"><input id="price" class="input" type="number" inputmode="numeric" min="1" max="100000" value="${item.price || ""}" placeholder="Enter item value..."><span>NT$</span></div>
          <button type="button" class="btn ghost sm" id="sug">系統建議價</button></div>
        <div class="tiny muted" id="sug-out" style="margin-top:4px"></div></div>
    `);
    bindCommon();
    const $ = (s) => view.querySelector(s);
    const ans = { listing_type: item.listing_type, usage_period: item.usage_period, has_manual: item.has_manual,
      accessories: item.accessories, function_status: item.function_status };
    view.querySelectorAll("[data-q]").forEach((g) => g.querySelectorAll("[data-v]").forEach((b) => b.addEventListener("click", () => {
      g.querySelectorAll("[data-v]").forEach((x) => x.classList.toggle("on", x === b));
      let v = b.dataset.v;
      if (g.dataset.q === "has_manual") v = v === "true";
      ans[g.dataset.q] = v;
      if (g.dataset.q === "listing_type") $("#price-block").classList.toggle("hidden", v === "donate");
    })));
    $("#sug").addEventListener("click", (e) => run(e.currentTarget, async () => {
      if (ans.usage_period && ans.usage_period !== item.usage_period) await save({ usage_period: ans.usage_period });
      const r = await get(`/api/seller/price-suggestion?item_id=${item.id}`);
      $("#sug-out").innerHTML = r.price
        ? `<div class="notice" style="margin-top:4px"><strong>建議 NT$ ${r.price}</strong>（合理範圍 NT$ ${r.low}–${r.high}） <a href="#" id="use-sug">使用此價格</a>
            <ul style="margin:6px 0 0;padding-left:18px">${r.steps.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
            <div class="tiny muted" style="margin-top:4px">${esc(r.disclaimer)}</div></div>`
        : `<div class="notice" style="margin-top:4px">${esc(r.basis)}，請自行訂價。</div>`;
      $("#use-sug")?.addEventListener("click", (ev) => { ev.preventDefault(); $("#price").value = r.price; toast("已填入建議價，可自行修改"); });
    }));
    $("#next").addEventListener("click", (e) => run(e.currentTarget, async () => {
      if (!ans.usage_period) throw new Error("請選擇使用時間");
      if (ans.has_manual === null || ans.has_manual === undefined) throw new Error("請選擇是否有說明書");
      if (!ans.accessories) throw new Error("請選擇配件狀況");
      if (!ans.function_status) throw new Error("請選擇功能測試狀態");
      if (elec && ans.function_status === "not_applicable") throw new Error("電器請選擇測試正常、部分異常或尚未測試");
      const data = { ...ans };
      if (ans.listing_type === "sell") {
        const p = parseInt($("#price").value, 10);
        if (!p || p <= 0) throw new Error("請輸入售價");
        data.price = p;
      }
      await save(data);
      go(3);
    }));
  }

  // ---------- Step 4：描述與確認 ----------
  function step4() {
    const label = (p) => p === "template" ? "Demo・範本組合（非 AI）：依您的問答自動組合，可直接修改"
      : p === "manual" ? "手動撰寫" : p ? `AI 生成草稿（${p}），只使用您提供的資訊；請確認內容正確，可直接修改` : "";
    view.innerHTML = shell(`
      <div class="lrow" style="box-shadow:none;border:1px solid var(--line)">
        <div class="pic">${item.photos?.[0] ? `<img src="${esc(item.photos.find((p) => p.kind === "photo")?.url || "")}" alt="">` : icon("box")}</div>
        <div class="grow"><div class="ttl">${esc(item.title)}</div><div class="sub">${price(item)}・${esc(item.category?.name || "")}</div>
          <div class="tiny muted">${item.dims.length ? `${item.dims.length}×${item.dims.width}×${item.dims.height} cm` : "尚未填寫尺寸"}</div></div>
      </div>
      <div class="field">
        <div class="row between"><label for="desc" style="margin:0">Briefly describe the usage and condition</label>
          <button type="button" class="btn soft sm" id="gen">${icon("spark").replace("<svg", '<svg style="width:15px;height:15px"')} 生成描述</button></div>
        <textarea id="desc" class="textarea" maxlength="300" style="margin-top:8px" placeholder="Please describe the item's condition, purchase date, any defects, and more...">${esc(item.description)}</textarea>
        <div class="row between"><span class="tiny muted" id="src">${esc(label(copyInfo?.provider))}</span><span class="counter" id="cnt">${item.description.length}/300</span></div>
      </div>
      <label class="row small" style="align-items:flex-start"><input type="checkbox" id="ok" style="margin-top:4px">
        <span>我已確認以上描述與商品實際狀況相符，沒有誇大或遺漏重要瑕疵。按下 Submit for Review 後，商品會交由審核人員人工審核；審核通過後才會公開在 Marketplace，並產生專屬的入庫 QR Code。</span></label>
      <div class="field"><label for="note">給審核員的補充說明（選填）</label>
        <textarea id="note" class="textarea" maxlength="500" style="min-height:60px" placeholder="例如：已補上背面照片、尺寸已重新測量"></textarea></div>
    `, item.status === "revision_requested" ? "重新送出審核 Resubmit" : "Submit for Review 送出審核");
    bindCommon();
    const $ = (s) => view.querySelector(s);
    $("#desc").addEventListener("input", () => {
      $("#cnt").textContent = `${$("#desc").value.length}/300`;
      if (copyInfo?.provider && copyInfo.provider !== "manual") { copyInfo = { provider: "manual" }; $("#src").textContent = "已手動修改（生成內容僅為草稿）"; }
    });
    const gen = async () => {
      const r = await post(`/api/seller/items/${item.id}/ai/describe`);
      item = r.item;
      copyInfo = r;
      $("#desc").value = r.text;
      $("#cnt").textContent = `${r.text.length}/300`;
      $("#src").textContent = label(r.provider);
    };
    $("#gen").addEventListener("click", (e) => run(e.currentTarget, gen));
    if (!item.description) run($("#gen"), gen);
    $("#next").addEventListener("click", (e) => run(e.currentTarget, async () => {
      const text = $("#desc").value.trim();
      if (!text) throw new Error("請輸入或生成商品描述");
      if (!$("#ok").checked) throw new Error("請勾選確認描述內容");
      await save({ description: text, description_confirmed: true });
      await post(`/api/seller/items/${item.id}/submit`, { note: $("#note").value.trim() });
      toast("已送出審核");
      navigate(`listing/${item.id}?new=1`);
    }));
  }

  function draw() { [step1, step2, step3, step4][step](); }
  draw();
}

function renderTypePicker(view) {
  view.innerHTML = `
    <h1 class="page-title">Upload items you want to sell...<span class="en">我要上架</span></h1>
    <p class="muted">選擇刊登方式，接著用 AI 輔助完成拍照、測量與商品描述，全程只需點選、幾乎不用打字。</p>
    <div class="choice-big" style="margin-top:16px">
      <button class="choice-tile" data-t="sell"><strong>出售 Sell</strong><span class="small muted">設定售價，開學時由買家取貨</span></button>
      <button class="choice-tile" data-t="donate"><strong>免費捐贈 Donate</strong><span class="small muted">免費送給需要的學弟妹</span></button>
    </div>
    <div class="card flat" style="margin-top:18px">
      <div class="card-title">上架前清點提醒</div>
      <ul class="small muted" style="margin:0;padding-left:18px">
        <li>清潔商品，電器請準備好電源線與配件</li><li>拍照時光線充足，瑕疵處請另外拍一張</li>
        <li>送出後由審核人員人工審核；審核通過後商品才會公開，並產生專屬入庫 QR Code</li>
        <li>不需預約時段：審核通過後帶著商品到倉庫入口掃描 QR Code 報到即可</li></ul>
    </div>`;
  view.querySelectorAll("[data-t]").forEach((b) => b.addEventListener("click", () => run(b, async () => {
    const it = await post("/api/seller/items", { listing_type: b.dataset.t });
    navigate(`sell/${it.id}`);
  })));
}
