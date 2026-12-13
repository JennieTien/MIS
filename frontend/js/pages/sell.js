import { api, get, patch, post, put } from "../api.js";
import { navigate } from "../app.js";
import { arDiagnose } from "../ar.js";
import { MEASURE_METHOD, confirmDialog, dims, dimsList, esc, fmtDateTime, icon, price, run, toast } from "../ui.js";
import { parseDim } from "../measure_math.js";

const STEP_NAMES = ["商品照片", "尺寸測量", "商品問答", "描述・送出審核"];
const PHOTO_MAX_SIDE = 1600;  // 與測量照片相同

/** 上傳前把照片縮到最長邊 1600 px 的 JPEG（依照片的拍攝方向轉正）：
 *  手機原圖常有 5–8 MB，縮小後上傳快、省儲存空間，也在雲端主機的單次請求上限內。
 *  瀏覽器無法解碼（例如部分 HEIC）或縮小後反而更大時，沿用原檔，由伺服器檢查格式。 */
async function shrinkPhoto(file) {
  let bmp;
  try { bmp = await createImageBitmap(file, { imageOrientation: "from-image" }); }
  catch { return file; }
  const scale = Math.min(1, PHOTO_MAX_SIDE / Math.max(bmp.width, bmp.height));
  const c = document.createElement("canvas");
  c.width = Math.round(bmp.width * scale);
  c.height = Math.round(bmp.height * scale);
  c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
  bmp.close?.();
  const blob = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.85));
  if (!blob || (scale === 1 && blob.size >= file.size)) return file;
  return new File([blob], file.name.replace(/\.[^.]+$/, "") + ".jpg", { type: "image/jpeg" });
}

export async function render(view, { id, query }) {
  view.className = "view narrow";
  if (!id) return renderTypePicker(view);

  const [cats, arInfo] = await Promise.all([get("/api/categories"), arDiagnose()]);
  let item = await get(`/api/items/${id}`);
  if (!["draft", "revision_requested", "review_rejected"].includes(item.status)) {
    view.innerHTML = `<div class="empty">${icon("box")}<h2>此商品已送出</h2><p>目前狀態：${esc(item.status_label)}</p><a class="btn" href="#/listing/${item.id}">查看審核狀態</a></div>`;
    return;
  }
  // 審核員要求補件／審核未通過：在每一步上方顯示審核員的說明，修正後在最後一步重新送審
  let revisionNote = "";
  const isResubmit = ["revision_requested", "review_rejected"].includes(item.status);
  if (isResubmit) {
    const st = await get(`/api/seller/items/${item.id}/review`);
    const rejected = item.status === "review_rejected";
    const last = st.reviews.find((r) => r.status === (rejected ? "rejected" : "revision_requested"));
    revisionNote = `<div class="notice ${rejected ? "bad" : "warn"} small" id="review-note"><strong>${rejected ? "審核未通過原因" : "審核員要求補件"}：</strong>${esc(last?.comment || "")}
      <div class="tiny" style="margin-top:4px">可以修改照片、尺寸、問答或商品說明，完成後請在最後一步重新送出審核。<a href="#/listing/${item.id}">查看審核訊息</a></div></div>`;
  }
  let step = Math.min(Math.max(parseInt(query.get("step") || "0", 10) || 0, 0), 3);
  let copyInfo = item.description_source ? { provider: item.description_source } : null;
  const catById = (cid) => cats.find((c) => c.id === cid);
  const isElectric = () => !!catById(item.category_id ?? item.category?.id)?.is_electric;

  const save = async (data) => { item = await patch(`/api/seller/items/${item.id}`, data); return item; };
  const go = (n) => { step = n; draw(); window.scrollTo(0, 0); };

  function shell(inner, nextLabel = "下一步") {
    return `
      <div class="row between"><button class="back" id="prev">${icon("chevL")} ${step === 0 ? "我的上架" : "上一步"}</button>
        <span class="badge ${item.listing_type === "donate" ? "free" : "info"}">${item.listing_type === "donate" ? "免費捐贈 Donate" : "出售 Sell"}</span></div>
      <h1 class="page-title">${STEP_NAMES[step]}<span class="en">Step ${step + 1} / 4</span></h1>
      <div class="stepper">${STEP_NAMES.map((_, i) => `<i class="${i <= step ? "on" : ""}"></i>`).join("")}</div>
      <div class="stack-lg">${revisionNote}${inner}</div>
      <div style="margin-top:26px"><button class="btn block lg" id="next">${nextLabel}</button></div>`;
  }

  function bindCommon() {
    view.querySelector("#prev").addEventListener("click", () => (step === 0 ? navigate("seller") : go(step - 1)));
  }

  // ---------- Step 1：商品資料與照片 ----------
  function step1() {
    const photos = (item.photos || []).filter((p) => p.kind === "photo");
    const videos = (item.photos || []).filter((p) => p.kind === "video");
    const cid = item.category?.id ?? "";
    view.innerHTML = shell(`
      <div class="field"><label for="title">商品名稱</label><input id="title" class="input" maxlength="60" placeholder="例如：直立式電風扇" value="${esc(item.title)}"></div>
      <div class="dims-grid">
        <div class="field"><label for="brand">品牌（選填）</label><input id="brand" class="input" maxlength="60" placeholder="例如：大同" value="${esc(item.brand || "")}"></div>
        <div class="field"><label for="model">型號（選填）</label><input id="model" class="input" maxlength="60" placeholder="機身銘牌上的型號" value="${esc(item.model_number || "")}"></div>
        <div class="field"><label for="oprice">商品原價（選填）</label><input id="oprice" class="input" type="number" inputmode="numeric" min="1" max="1000000" step="1" placeholder="NT$" value="${item.original_price ?? ""}"></div>
      </div>
      <p class="tiny muted" style="margin:-6px 0 0">填了原價，建議售價會依原價、外觀新舊與使用年限計算；不填則依平台同類商品行情估算。原價不會公開給買家。</p>
      <div class="field"><label for="cat">商品類別</label><select id="cat" class="select"><option value="">請選擇</option>
        ${cats.map((c) => `<option value="${c.id}" ${c.id === cid ? "selected" : ""}>${esc(c.name)}${c.is_electric ? "（電器）" : ""}</option>`).join("")}</select></div>

      <div>
        <div class="label">商品外觀照片（至少 1 張，最多 8 張）</div>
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

      <div class="field"><label>外觀新舊程度（賣家自評）</label><div class="stars input-stars" id="cond">
        ${[1, 2, 3, 4, 5].map((n) => `<button type="button" data-n="${n}" aria-label="${n} 星">${icon("star", n <= (item.seller_condition || 0) ? "on" : "")}</button>`).join("")}</div>
        <div class="tiny muted">5 = 近全新・1 = 磨損嚴重</div></div>
      <div class="field"><label for="defects">瑕疵說明（選填）</label><input id="defects" class="input" maxlength="300" placeholder="例如：右側有輕微刮痕" value="${esc(item.defects_note)}"></div>
    `);
    bindCommon();
    let cond = item.seller_condition;
    const $ = (s) => view.querySelector(s);
    // 原價：空白 = 不填（清除）；不是正整數時回傳 undefined，先不送出，按「下一步」時再提示
    const readOriginal = () => {
      const raw = $("#oprice").value.trim();
      if (!raw) return $("#oprice").validity.badInput ? undefined : null;
      const n = Number(raw);
      return Number.isInteger(n) && n >= 1 && n <= 1000000 ? n : undefined;
    };
    const persistText = () => {
      const data = { title: $("#title").value.trim(), brand: $("#brand").value.trim(), model_number: $("#model").value.trim(),
        category_id: $("#cat").value ? +$("#cat").value : null,
        seller_condition: cond ?? null, defects_note: $("#defects").value.trim() };
      const op = readOriginal();
      if (op !== undefined) data.original_price = op;
      return save(data);
    };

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
        try {
          if (kind === "video" && await uploadVideoDirect(f)) continue;
          const fd = new FormData();
          fd.append("file", kind === "photo" ? await shrinkPhoto(f) : f);
          fd.append("kind", kind);
          item = await api(`/api/seller/items/${item.id}/photos`, { method: "POST", form: fd });
        } catch (e) { toast(`${f.name}：${e.message}`, true); }
      }
    };
    // 影片：伺服器使用雲端儲存（Supabase）時，瀏覽器直接上傳到儲存空間，不經過網站伺服器
    // （Vercel 單次請求約 4.5 MB 上限）；本機儲存時回傳 false，改用一般上傳。
    const uploadVideoDirect = async (f) => {
      const info = await post(`/api/seller/items/${item.id}/videos/upload-url`, { content_type: f.type, size: f.size });
      if (!info.direct) return false;
      let res;
      try { res = await fetch(info.upload_url, { method: "PUT", headers: { "Content-Type": f.type }, body: f }); }
      catch { throw new Error("影片上傳失敗，請檢查網路後再試"); }
      if (!res.ok) throw new Error(`影片上傳失敗（${res.status}）`);
      item = await post(`/api/seller/items/${item.id}/videos/complete`, { name: info.name });
      return true;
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
    $("#next").addEventListener("click", (e) => run(e.currentTarget, async () => {
      await persistText();
      if (!item.title) throw new Error("請輸入商品名稱");
      if (!item.category) throw new Error("請選擇商品類別");
      if (!(item.photos || []).some((p) => p.kind === "photo")) throw new Error("請至少上傳一張商品照片");
      if (!item.seller_condition) throw new Error("請評估外觀新舊程度");
      if (readOriginal() === undefined) throw new Error("商品原價請輸入 1 以上的整數金額（NT$），或留白不填");
      go(1);
    }));
  }

  // ---------- Step 2：商品尺寸 ----------
  // 支援 WebXR AR 的裝置：一開始就列出三個選項（手動填寫／AR 測量／對準物測量）；
  // 其他裝置（含 iPhone）：手動輸入／使用手機測量（參考物拍照）。手機測量都在獨立的測量頁（#/measure/:id）進行。
  function step2() {
    const KEYS = ["length", "width", "height"];
    const ZH = { length: "長 Length", width: "寬 Width", height: "高 Height" };
    const CAMERA = ["mobile_ar", "mobile_photo"];
    const AR = arInfo.supported;
    view.innerHTML = shell(`
      <div>
        <div class="label">商品尺寸<span class="tiny muted">・必填・單位 cm</span></div>
        <p class="small muted" style="margin:2px 0 10px">請選擇一種測量方式（${AR ? "三選一" : "二選一"}）。品管時工作人員會再實際測量。</p>
        <div class="method-pick${AR ? " three" : ""}" role="radiogroup" aria-label="尺寸測量方式">
          <button type="button" class="method-card" role="radio" data-m="manual">
            ${icon("edit").replace("<svg", '<svg class="mi"')}<strong>${AR ? "手動填寫" : "手動輸入尺寸"}</strong><span class="small muted">用捲尺量好後填入長、寬、高</span></button>
          ${AR ? `<button type="button" class="method-card" role="radio" data-m="ar">
            ${icon("ruler").replace("<svg", '<svg class="mi"')}<strong>AR 測量</strong><span class="small muted">用手機偵測地面後點商品兩端，不需要參考物</span></button>` : ""}
          <button type="button" class="method-card" role="radio" data-m="camera">
            ${icon("camera").replace("<svg", '<svg class="mi"')}<strong>${AR ? "對準物測量" : "使用手機測量"}</strong><span class="small muted">用參考物（A4 紙或標準卡片）拍照測量</span></button>
        </div>
      </div>
      <div id="mpanel"></div>`);
    bindCommon();
    const $ = (sel) => view.querySelector(sel);
    const method = () => item.dims.method;
    const family = () => (CAMERA.includes(method()) ? "camera" : method());
    const completed = () => item.dims.status === "completed";
    // 畫面上選中的選項：manual／ar（mobile_ar）／camera（mobile_photo）。不支援 AR 時 AR 結果也歸在「使用手機測量」。
    const toPick = (m) => (m === "mobile_ar" && AR ? "ar" : CAMERA.includes(m) ? "camera" : m);
    let pick = toPick(method());

    function paintPicker() {
      view.querySelectorAll(".method-card").forEach((b) => {
        const on = b.dataset.m === pick;
        b.classList.toggle("on", on);
        b.setAttribute("aria-checked", on ? "true" : "false");
      });
    }

    async function choose(m) {
      if (m === pick) return;
      const target = { manual: "manual", ar: "mobile_ar", camera: "mobile_photo" }[m];
      // AR ↔ 對準物：都是手機測量，已確認的結果保留到新結果確認後才取代，不需要詢問
      const sameFamily = m !== "manual" && family() === "camera";
      if (method() && completed() && !sameFamily) {
        const ok = await confirmDialog("切換測量方式？",
          `目前的尺寸 <strong>${esc(dims(item.dims))}</strong>（${esc(MEASURE_METHOD[method()])}）會被清除，需要${m === "manual" ? "重新填寫" : "用手機重新測量"}。`, "切換並清除");
        if (!ok) return;
      }
      item = await put(`/api/seller/items/${item.id}/dimensions/method`, { method: target });
      pick = m;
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
      const mode = !AR ? "" : pick === "ar" ? "?mode=ar" : "?mode=photo";
      const guide = pick === "ar" ? `
              <li>在光線充足、地面有紋理的地方，把商品放在地上</li>
              <li>依畫面提示移動手機偵測地面，再點商品的兩端量長、寬，從地面往上量高</li>
              <li>確認後自動帶回這裡（AR 為估算值，不提供誤差資訊）</li>` : `
              <li>準備參考物：A4 白紙，或學生證、悠遊卡等標準卡片</li>
              <li>參考物平貼在商品要量的那一面，正面拍一張（量寬、高）、側面拍一張（量長）</li>
              <li>在照片上對準參考物、點商品兩端，確認後自動帶回這裡</li>`;
      const replaceNote = done && AR && toPick(d.method) !== pick
        ? `<p class="tiny muted" id="cam-replace" style="margin:0">用${pick === "ar" ? "AR 測量" : "對準物測量"}重新測量並確認後，才會取代上面的結果。</p>` : "";
      $("#mpanel").innerHTML = `<div class="card flat stack" id="camera-panel">
        ${done ? `<div class="ar-done" id="cam-done"><div class="row between"><strong>已確認的測量結果</strong><span class="badge ok">${esc(MEASURE_METHOD[d.method])}</span></div>
            ${dimsList(d)}<div class="tiny muted">測量時間：${fmtDateTime(d.measured_at)}・${note}，品管時工作人員會再實際測量。</div></div>`
          : d.status === "failed" ? `<div class="notice warn small" id="cam-failed">上次手機測量沒有完成，沒有儲存任何尺寸。請重新測量或改用手動輸入。</div>`
          : `<ol class="small ar-guide" id="cam-guide">${guide}</ol>`}
        ${replaceNote}
        <a class="btn block" id="cam-start" href="#/measure/${item.id}${mode}">${done || d.status === "failed" ? "重新測量" : "開始測量"}</a>
      </div>`;
    }

    function paint() {
      paintPicker();
      if (pick === "manual") manualPanel();
      else if (pick === "camera" || pick === "ar") cameraPanel();
      else $("#mpanel").innerHTML = `<p class="small muted" id="pick-hint">請先選擇上方其中一種測量方式。</p>`;
    }
    paint();

    $("#next").addEventListener("click", (e) => run(e.currentTarget, async () => {
      if (!method()) throw new Error(AR ? "請選擇尺寸測量方式：手動填寫、AR 測量或對準物測量" : "請選擇尺寸測量方式：手動輸入或使用手機測量");
      if (family() === "camera") {
        if (!completed()) throw new Error(`請完成${AR ? (pick === "ar" ? "AR 測量" : "對準物測量") : "手機測量"}並按「確認並帶回表單」，或改用手動輸入`);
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
      <div class="field"><div class="label">是否附配件<span class="tiny muted">（可於商品說明欄中補充說明）</span></div>${ch("accessories", { full: "完整", partial: "部分", none: "無" }, item.accessories)}</div>
      <div class="field"><div class="label">功能測試狀態<span class="tiny muted">（可於商品說明欄中補充說明）</span></div>${elec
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
        : `<div class="notice" style="margin-top:4px">${esc(r.basis)}${r.source === "seller_original" ? "。" : "，請自行訂價。"}</div>`;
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
  // 左：AI 一般描述（原有功能）；右：AI 行銷口吻描述（選用）。賣家選擇公開哪一則，確認後才是正式內容。
  function step4() {
    // 範本模式只寫「系統自動生成」（不標示 Demo，也不宣稱是 AI）；真的串接 AI 時才標示 AI
    const isAI = (p) => !!p && !["template", "template-marketing", "manual"].includes(p);
    const label = (p) => p === "template" ? "系統依您填寫的資料自動生成的草稿，可直接修改"
      : p === "manual" ? "手動撰寫" : p ? `AI 生成草稿（${p}），只使用您提供的資訊；請確認內容正確，可直接修改` : "";
    const mLabel = (p) => p === "template-marketing" ? "系統依商品類別與實際尺寸自動生成的草稿，可直接修改"
      : p === "manual" ? "已手動修改" : p ? `AI 生成草稿（${p}），只使用您提供的資訊；請確認沒有誇大或不實內容` : "尚未生成";
    let type = item.description_type === "marketing" && item.marketing_description ? "marketing" : "general";
    let gSrc = item.description_source;
    let mSrc = item.marketing_description_source;
    const sparkBtn = icon("spark").replace("<svg", '<svg style="width:15px;height:15px"');
    view.innerHTML = shell(`
      <div class="lrow" style="box-shadow:none;border:1px solid var(--line)">
        <div class="pic">${item.photos?.[0] ? `<img src="${esc(item.photos.find((p) => p.kind === "photo")?.url || "")}" alt="">` : icon("box")}</div>
        <div class="grow"><div class="ttl">${esc(item.title)}</div><div class="sub">${price(item)}・${esc(item.category?.name || "")}</div>
          <div class="tiny muted">${item.dims.length ? `${item.dims.length}×${item.dims.width}×${item.dims.height} cm` : "尚未填寫尺寸"}</div></div>
      </div>
      <div>
        <div class="label">商品說明欄<span class="tiny muted">・選擇要公開在 Marketplace 的描述</span></div>
        <div class="desc-pair" role="radiogroup" aria-label="選擇公開的商品描述">
          <section class="desc-card general" data-type="general">
            <label class="desc-pick"><input type="radio" name="dtype" value="general" ${type === "general" ? "checked" : ""}>
              <span><strong>使用一般描述</strong><span class="en">Use General Description</span></span></label>
            <div class="desc-head"><span class="badge info">${isAI(gSrc) ? "AI " : ""}General Description</span>
              <button type="button" class="btn soft sm" id="gen">${sparkBtn} 生成描述</button></div>
            <p class="tiny muted desc-hint">客觀介紹商品名稱、用途、狀況與規格資訊。</p>
            <textarea id="desc" class="textarea" maxlength="300" aria-label="一般描述" placeholder="Please describe the item's condition, purchase date, any defects, and more...">${esc(item.general_description || "")}</textarea>
            <div class="row between"><span class="tiny muted" id="src">${esc(label(gSrc))}</span><span class="counter" id="cnt">${(item.general_description || "").length}/300</span></div>
          </section>
          <section class="desc-card marketing" data-type="marketing">
            <label class="desc-pick"><input type="radio" name="dtype" value="marketing" ${type === "marketing" ? "checked" : ""}>
              <span><strong>使用行銷描述</strong><span class="en">Use Marketing Description</span></span></label>
            <div class="desc-head"><span class="badge ok">${isAI(mSrc) ? "AI " : ""}Marketing Description</span>
              <button type="button" class="btn soft sm" id="gen-m">${sparkBtn} ${item.marketing_description ? "重新生成" : "生成行銷描述"}</button></div>
            <p class="tiny muted desc-hint">選用：以親切的口吻介紹宿舍使用情境與擺放建議，不會加入您沒提供的功能或規格。</p>
            <textarea id="desc-m" class="textarea" maxlength="500" aria-label="行銷描述" placeholder="按「生成行銷描述」產生草稿，或自行輸入">${esc(item.marketing_description || "")}</textarea>
            <div class="row between"><span class="tiny muted" id="src-m">${esc(mLabel(mSrc))}${item.marketing_description_updated_at ? `・${fmtDateTime(item.marketing_description_updated_at)}` : ""}</span><span class="counter" id="cnt-m">${(item.marketing_description || "").length}/500</span></div>
          </section>
        </div>
        <p class="tiny muted" style="margin:6px 0 0" id="pub-note"></p>
      </div>
      <label class="row small" style="align-items:flex-start"><input type="checkbox" id="ok" style="margin-top:4px">
        <span>我已確認選擇公開的描述與商品實際狀況相符，沒有誇大或遺漏重要瑕疵。按下 Submit for Review 後，商品會交由審核人員人工審核；審核通過後才會公開在 Marketplace，並產生專屬的入庫 QR Code。</span></label>
      <div class="field"><label for="note">給審核員的補充說明（選填）</label>
        <textarea id="note" class="textarea" maxlength="500" style="min-height:60px" placeholder="例如：已補上背面照片、尺寸已重新測量"></textarea></div>
    `, isResubmit ? "重新送出審核 Resubmit" : "Submit for Review 送出審核");
    view.className = "view medium";
    bindCommon();
    const $ = (s) => view.querySelector(s);
    const paintType = () => {
      view.querySelectorAll(".desc-card").forEach((c) => c.classList.toggle("on", c.dataset.type === type));
      view.querySelectorAll('input[name="dtype"]').forEach((r) => { r.checked = r.value === type; });
      $("#pub-note").textContent = type === "marketing"
        ? "Marketplace 將公開「行銷描述」。一般描述仍會保留，可隨時改回。"
        : "Marketplace 將公開「一般描述」。行銷描述為選用，不選擇就不會公開。";
    };
    paintType();
    $("#desc").addEventListener("input", () => {
      $("#cnt").textContent = `${$("#desc").value.length}/300`;
      if (gSrc && gSrc !== "manual") { gSrc = "manual"; $("#src").textContent = "已手動修改（生成內容僅為草稿）"; }
    });
    $("#desc-m").addEventListener("input", () => {
      $("#cnt-m").textContent = `${$("#desc-m").value.length}/500`;
      if (mSrc !== "manual") { mSrc = "manual"; $("#src-m").textContent = mLabel("manual"); }
    });
    const gen = async () => {
      const r = await post(`/api/seller/items/${item.id}/ai/describe`);
      item = r.item;
      gSrc = r.provider;
      $("#desc").value = r.text;
      $("#cnt").textContent = `${r.text.length}/300`;
      $("#src").textContent = label(r.provider);
    };
    const genM = async () => {
      // 先存下賣家目前寫的一般描述：手動撰寫的內容也會作為行銷描述的素材
      // （空白或未變更時不送出，避免一般描述還在生成中時被空值覆蓋）
      const gv = $("#desc").value.trim();
      if (gv && gv !== item.general_description) await save({ general_description: gv });
      const r = await post(`/api/seller/items/${item.id}/ai/marketing`);
      item = r.item;
      mSrc = r.provider;
      $("#desc-m").value = r.text;
      $("#cnt-m").textContent = `${r.text.length}/500`;
      $("#src-m").textContent = `${mLabel(r.provider)}・${fmtDateTime(item.marketing_description_updated_at)}`;
      $("#gen-m").innerHTML = `${sparkBtn} 重新生成`;
    };
    $("#gen").addEventListener("click", (e) => run(e.currentTarget, gen));
    $("#gen-m").addEventListener("click", (e) => run(e.currentTarget, async () => {
      if ($("#desc-m").value.trim() && mSrc === "manual"
        && !(await confirmDialog("重新生成行銷描述？", "您手動修改過的行銷描述會被新的草稿取代。", "重新生成"))) return;
      await genM();
    }));
    view.querySelectorAll('input[name="dtype"]').forEach((r) => r.addEventListener("change", () => run($("#gen-m"), async () => {
      type = r.value;
      paintType();
      if (type === "marketing" && !$("#desc-m").value.trim()) await genM();  // 選了行銷描述但還沒有內容：自動產生草稿
    })));
    if (!item.general_description) run($("#gen"), gen);
    $("#next").addEventListener("click", (e) => run(e.currentTarget, async () => {
      const general = $("#desc").value.trim();
      const marketing = $("#desc-m").value.trim();
      if (!general) throw new Error("請輸入或生成一般描述");
      if (type === "marketing" && !marketing) throw new Error("請生成或輸入行銷描述，或改選「使用一般描述」");
      if (!$("#ok").checked) throw new Error("請勾選確認描述內容");
      await save({ general_description: general, marketing_description: marketing, description_type: type, description_confirmed: true });
      await post(`/api/seller/items/${item.id}/submit`, { note: $("#note").value.trim() });
      toast("已送出審核");
      navigate(`listing/${item.id}?new=1`);
    }));
  }

  function draw() { view.className = "view narrow"; [step1, step2, step3, step4][step](); }
  draw();
}

function renderTypePicker(view) {
  view.innerHTML = `
    <h1 class="page-title">Upload items you want to sell...<span class="en">我要上架</span></h1>
    <p class="muted">選擇刊登方式，接著上傳照片、測量尺寸、回答幾個問題，就能完成商品描述。</p>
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
