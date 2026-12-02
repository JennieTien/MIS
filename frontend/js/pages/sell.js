import { api, get, patch, post } from "../api.js";
import { navigate } from "../app.js";
import { arSupported, measureWithAR } from "../ar.js";
import { DIMS_SOURCE, esc, icon, price, run, toast } from "../ui.js";

const STEP_NAMES = ["照片・AI 品管", "尺寸測量", "商品問答", "描述・確認刊登"];

export async function render(view, { id, query }) {
  view.className = "view narrow";
  if (!id) return renderTypePicker(view);

  const [cats, ar] = await Promise.all([get("/api/categories"), arSupported()]);
  let item = await get(`/api/items/${id}`);
  if (item.status !== "draft") {
    view.innerHTML = `<div class="empty">${icon("box")}<h2>此商品已送出</h2><p>目前狀態：${esc(item.status_label)}</p><a class="btn" href="#/seller">查看我的上架</a></div>`;
    return;
  }
  let step = Math.min(Math.max(parseInt(query.get("step") || "0", 10) || 0, 0), 3);
  let aiResult = null;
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
      <div class="stack-lg">${inner}</div>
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
      <div class="field"><label for="cat">商品類別</label><select id="cat" class="select"><option value="">請選擇</option>
        ${cats.map((c) => `<option value="${c.id}" ${c.id === cid ? "selected" : ""}>${esc(c.name)}${c.is_electric ? "（電器）" : ""}</option>`).join("")}</select></div>

      <div>
        <div class="label">商品外觀照片（至少 1 張，最多 8 張）</div>
        <label class="upload-zone" for="ph">
          <div>${icon("camera")}<div class="small">正面、側面、瑕疵處各拍一張最清楚</div><span class="pill">Upload product pic...</span></div>
        </label>
        <input id="ph" type="file" accept="image/jpeg,image/png,image/webp" capture="environment" multiple hidden>
        <div class="thumbs">${photos.map((p) => `<div class="t"><img src="${esc(p.url)}" alt=""><button data-del="${p.id}" aria-label="刪除">×</button></div>`).join("")}</div>
      </div>

      <div id="vid-block" class="${isElectric() ? "" : "hidden"}">
        <div class="label">電器運轉影片（選填）</div>
        <p class="small muted" style="margin:0 0 8px">影片只作為工作人員參考，功能是否正常以入庫時的實際測試為準。</p>
        <label class="btn ghost sm" for="vd">${icon("camera")} 上傳運轉影片</label>
        <input id="vd" type="file" accept="video/mp4,video/webm,video/quicktime" hidden>
        <div class="thumbs">${videos.map((p) => `<div class="t"><video src="${esc(p.url)}" muted></video><span class="badge kind">影片</span><button data-del="${p.id}" aria-label="刪除">×</button></div>`).join("")}</div>
      </div>

      <div class="ai-box">
        <div class="row between"><strong>${icon("spark").replace("<svg", '<svg style="width:18px;height:18px;vertical-align:-3px;color:var(--primary)"')} AI 智慧品管</strong>
          <button class="btn soft sm" id="ai" ${photos.length ? "" : "disabled"}>分析照片</button></div>
        <div id="ai-out" class="small" style="margin-top:8px">${aiResult ? aiHTML(aiResult) : '<span class="muted">上傳照片後可分析外觀瑕疵、商品類型與照片品質。AI 建議僅供參考，最終由工作人員人工品管。</span>'}</div>
      </div>

      <div class="field"><label>外觀新舊程度（賣家自評）</label><div class="stars input-stars" id="cond">
        ${[1, 2, 3, 4, 5].map((n) => `<button type="button" data-n="${n}" aria-label="${n} 星">${icon("star", n <= (item.seller_condition || 0) ? "on" : "")}</button>`).join("")}</div>
        <div class="tiny muted">5 = 近全新・1 = 磨損嚴重</div></div>
      <div class="field"><label for="defects">瑕疵說明（選填）</label><input id="defects" class="input" maxlength="300" placeholder="例如：右側有輕微刮痕" value="${esc(item.defects_note)}"></div>
    `);
    bindCommon();
    let cond = item.seller_condition;
    const $ = (s) => view.querySelector(s);
    const persistText = () => save({ title: $("#title").value.trim(), category_id: $("#cat").value ? +$("#cat").value : null,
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
    $("#ph").addEventListener("change", async (e) => {
      toast("上傳中…");
      await persistText();
      await upload([...e.target.files], "photo");
      draw();
    });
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
      $("#ai-cat")?.addEventListener("click", () => { $("#cat").value = aiResult.category_id; $("#cat").dispatchEvent(new Event("change")); toast("已套用 AI 建議類別"); });
      $("#ai-cond")?.addEventListener("click", () => { $("#cond").querySelector(`[data-n="${aiResult.condition_suggestion}"]`).click(); toast("已套用建議，仍可修改"); });
      $("#ai-def")?.addEventListener("click", () => { $("#defects").value = aiResult.defects.join("、"); });
      $("#ai-donate")?.addEventListener("click", () => run(null, async () => { await save({ listing_type: "donate" }); toast("已改為免費捐贈"); draw(); }));
    }
    bindAI();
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
    return `
      ${r.is_demo ? `<div class="notice demo" style="margin-bottom:8px"><strong>Demo・非 AI 判讀</strong>：${esc(r.notes[0] || "")}</div>` : `<span class="badge info">AI 建議（${esc(r.provider)}）</span>`}
      <ul>
        ${r.detected_type ? `<li>辨識類型：${esc(r.detected_type)}</li>` : ""}
        ${cat ? `<li>建議類別：${esc(cat.name)} <button class="btn ghost sm" id="ai-cat">套用</button></li>` : ""}
        ${r.condition_suggestion ? `<li>建議外觀新舊：${r.condition_suggestion}/5 ${r.condition_notes ? `（${esc(r.condition_notes)}）` : ""} <button class="btn ghost sm" id="ai-cond">套用</button></li>` : ""}
        ${r.defects?.length ? `<li>可見瑕疵：${r.defects.map(esc).join("、")} <button class="btn ghost sm" id="ai-def">加入說明</button></li>` : ""}
        ${issues.length ? issues.map((i) => `<li>照片品質：${esc(i)}</li>`).join("") : "<li>照片品質檢查：解析度、亮度、清晰度皆正常</li>"}
      </ul>
      ${r.recommend_donation ? `<div class="notice warn" style="margin-top:8px">外觀狀況可能不適合出售，建議改為免費捐贈或環保回收。<button class="btn ghost sm" id="ai-donate">改為捐贈</button></div>` : ""}
      <p class="tiny muted" style="margin:8px 0 0">AI 不會從照片判定電器功能；功能以入庫時工作人員實際測試為準。${r.is_demo ? "" : esc(r.notes[0] || "")}</p>`;
  }

  // ---------- Step 2：AR 尺寸 ----------
  function step2() {
    const d = item.dims;
    view.innerHTML = shell(`
      ${ar ? `<div class="card flat stack">
          <div class="row">${icon("ruler").replace("<svg", '<svg style="width:28px;height:28px;color:var(--primary)"')}<div><strong>AR 智慧測量</strong><div class="small muted">用手機相機點擊商品兩端，自動估算長、寬、高。量完仍可手動修正。</div></div></div>
          <button class="btn block" id="ar">開始 AR 測量</button></div>`
        : `<div class="notice">此裝置或瀏覽器不支援 AR 測量（需 Android Chrome + ARCore，並透過 HTTPS 開啟）。請使用捲尺手動測量，或留空由工作人員入庫時實測。</div>`}
      <div>
        <div class="label">商品規格（cm）</div>
        <div class="dims-grid">
          ${["length", "width", "height"].map((k) => `<div class="field"><label for="d-${k}" class="small">${{ length: "長", width: "寬", height: "高" }[k]}</label>
            <div class="input-suffix"><input id="d-${k}" class="input" type="number" inputmode="decimal" min="1" max="500" step="0.5" value="${d[k] ?? ""}"><span>cm</span></div></div>`).join("")}
        </div>
        <p class="tiny muted" id="dsrc" style="margin-top:6px">${d.source ? `目前數值來源：${DIMS_SOURCE[d.source]}` : "尚未填寫尺寸。可留空，工作人員入庫時會實際測量。"}</p>
      </div>
      <details class="small"><summary>手動測量小提醒</summary>
        <ul class="muted"><li>長：商品最長的水平邊</li><li>寬：與長垂直的水平邊</li><li>高：從地面量到最高點</li><li>四捨五入到 0.5 公分即可</li></ul></details>
    `);
    bindCommon();
    let source = d.source;
    const $ = (s) => view.querySelector(s);
    ["length", "width", "height"].forEach((k) => $(`#d-${k}`).addEventListener("input", () => { source = "manual"; $("#dsrc").textContent = "目前數值來源：賣家手動測量"; }));
    $("#ar")?.addEventListener("click", (e) => run(e.currentTarget, async () => {
      const r = await measureWithAR();
      if (!r) { toast("已取消 AR 測量"); return; }
      ["length", "width", "height"].forEach((k) => ($(`#d-${k}`).value = r[k]));
      source = "ar";
      $("#dsrc").textContent = "目前數值來源：AR 測量（可手動修正）";
      toast("AR 測量完成，請確認數值");
    }));
    $("#next").addEventListener("click", (e) => run(e.currentTarget, async () => {
      const vals = ["length", "width", "height"].map((k) => $(`#d-${k}`).value.trim());
      const filled = vals.filter(Boolean).length;
      if (filled && filled < 3) throw new Error("請完整填寫長、寬、高，或全部留空");
      if (filled) await save({ length_cm: +vals[0], width_cm: +vals[1], height_cm: +vals[2], dims_source: source === "ar" ? "ar" : "manual" });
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
      ${elec ? `<div class="field"><div class="label">功能狀態</div>${ch("function_status", { normal: "正常", partial: "部分異常", not_tested: "尚未測試" }, item.function_status)}
        <div class="tiny muted" style="margin-top:4px">此為賣家申報，買家看到的功能狀態以工作人員實測為準；未測試者標示 Not Tested。</div></div>` : ""}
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
      const r = await get(`/api/seller/price-suggestion?category_id=${item.category.id}`);
      $("#sug-out").innerHTML = r.price ? `建議 NT$ ${r.price}（${esc(r.basis)}） <a href="#" id="use-sug">使用此價格</a>` : esc(r.basis);
      $("#use-sug")?.addEventListener("click", (ev) => { ev.preventDefault(); $("#price").value = r.price; });
    }));
    $("#next").addEventListener("click", (e) => run(e.currentTarget, async () => {
      if (!ans.usage_period) throw new Error("請選擇使用時間");
      if (ans.has_manual === null || ans.has_manual === undefined) throw new Error("請選擇是否有說明書");
      if (!ans.accessories) throw new Error("請選擇配件狀況");
      if (elec && !ans.function_status) throw new Error("請選擇功能狀態");
      const data = { ...ans };
      if (!elec) delete data.function_status;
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
    const label = (p) => p === "template" ? "依您的選擇自動組合（範本生成，非 AI）"
      : p === "manual" ? "手動撰寫" : p ? `AI 生成草稿（${p}），請確認內容正確` : "";
    view.innerHTML = shell(`
      <div class="lrow" style="box-shadow:none;border:1px solid var(--line)">
        <div class="pic">${item.photos?.[0] ? `<img src="${esc(item.photos.find((p) => p.kind === "photo")?.url || "")}" alt="">` : icon("box")}</div>
        <div class="grow"><div class="ttl">${esc(item.title)}</div><div class="sub">${price(item)}・${esc(item.category?.name || "")}</div>
          <div class="tiny muted">${item.dims.length ? `${item.dims.length}×${item.dims.width}×${item.dims.height} cm` : "尺寸由工作人員實測"}</div></div>
      </div>
      <div class="field">
        <div class="row between"><label for="desc" style="margin:0">Briefly describe the usage and condition</label>
          <button type="button" class="btn soft sm" id="gen">${icon("spark").replace("<svg", '<svg style="width:15px;height:15px"')} 生成描述</button></div>
        <textarea id="desc" class="textarea" maxlength="300" style="margin-top:8px" placeholder="Please describe the item's condition, purchase date, any defects, and more...">${esc(item.description)}</textarea>
        <div class="row between"><span class="tiny muted" id="src">${esc(label(copyInfo?.provider))}</span><span class="counter" id="cnt">${item.description.length}/300</span></div>
      </div>
      <label class="row small" style="align-items:flex-start"><input type="checkbox" id="ok" style="margin-top:4px">
        <span>我已確認以上描述與商品實際狀況相符，沒有誇大或遺漏重要瑕疵。送出後商品會進入「待入庫品管」，下一步請預約地下室入庫時段。</span></label>
    `, "Confirm upload 確認刊登");
    bindCommon();
    const $ = (s) => view.querySelector(s);
    $("#desc").addEventListener("input", () => { $("#cnt").textContent = `${$("#desc").value.length}/300`; });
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
      await post(`/api/seller/items/${item.id}/submit`);
      toast("刊登已送出，請預約入庫時段");
      navigate(`storage/${item.id}`);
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
        <li>送出後需預約退宿週地下室入庫時段（週一至週五 12:00–13:00）</li></ul>
    </div>`;
  view.querySelectorAll("[data-t]").forEach((b) => b.addEventListener("click", () => run(b, async () => {
    const it = await post("/api/seller/items", { listing_type: b.dataset.t });
    navigate(`sell/${it.id}`);
  })));
}
