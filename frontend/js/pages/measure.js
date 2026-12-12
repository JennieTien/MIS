// 手機相機測量（參考物拍照）：#/measure/:id
// 流程：選參考物 → 拍正面照片（量寬、高）→ 拍側面照片（量長）→ 每張照片先對準參考物四角，再點商品兩端
//       → 確認並帶回表單（上傳照片與點位，後端重算驗證後才存成正式尺寸）。
// 支援 WebXR AR 的裝置（主要是 Android Chrome）另外提供 AR 測量（不需參考物）；iPhone 等其他裝置只用參考物拍照。
// 上架表單在支援 AR 的裝置上已讓使用者三選一：?mode=ar 只顯示 AR 測量，?mode=photo 只顯示對準物（參考物）測量；
// 沒有 mode 時兩種都顯示。
// 原則：只顯示由照片實際算出的數值；算不出來或不可靠就說明原因，不給數字。隨時可以改回手動輸入。
import { api, get, post, put } from "../api.js";
import { navigate } from "../app.js";
import { ARError, arDiagnose, cameraPermission, measureWithAR } from "../ar.js";
import { cameraDiagnose } from "../camera.js";
import { assess, frameStats, motionBetween, toGray } from "../camera_quality.js";
import { AUTO_DETECT, detectReference, loadOpenCV } from "../marker_detect.js";
import { PhotoEditor } from "../photo_editor.js";
import { GUIDE_SPEC, alignment, alignmentText, normToQuad, placeGuide, toNorm } from "../ref_guide.js";
import { MeasureError, REFERENCES, REFERENCE_LABEL, checkCorners, confidenceHint, tryEvaluate } from "../photo_measure_math.js";
import { MEASURE_METHOD, confirmDialog, dims, esc, icon, run, toast } from "../ui.js";

const PLAN = [
  { key: "front", label: "正面照片", sides: ["width", "height"],
    hint: "參考物平貼在商品正面，正對正面拍攝，商品左右、上下兩端都要入鏡" },
  { key: "side", label: "側面照片", sides: ["length"],
    hint: "把參考物移到商品側面平貼，正對側面拍攝，商品前後兩端都要入鏡" },
];
const SIDE_ZH = { length: "長", width: "寬", height: "高" };
const SIDE_HINT = { width: "點商品正面最左與最右的兩端", height: "點商品正面最上與最下的兩端", length: "點商品側面最前與最後的兩端（深度）" };
const REFS = [
  { key: "a4", desc: "一張平整的 A4 白紙，平貼在顏色較深的商品表面上（可自動辨識）" },
  { key: "card", desc: "學生證、悠遊卡等標準卡片（需手動對準四角）" },
];
/** 相機畫面上的拍攝提示（依參考物）。 */
function guideTips(ref) {
  const name = ref === "card" ? "卡片" : " A4 紙", it = ref === "card" ? "卡片" : "紙張";  // A4 前留空格：「請將 A4 紙…」
  return [`請將${name}放置於左下角參考框內`, `請盡量讓${it}邊緣與框線對齊`, `請保持${it}平整，避免傾斜或遮擋`,
    `請確認欲測量的物品與${name}同時出現在畫面中`];
}
/** 參考物所在位置的換算比例（像素 / 公分），只供使用者參考；量測時每一點都用單應矩陣換算（已考慮透視）。 */
function scaleText(q, ref) {
  const d = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  const horiz = (d(q[0], q[1]) + d(q[3], q[2])) / 2, vert = (d(q[0], q[3]) + d(q[1], q[2])) / 2;
  return `約 ${(Math.max(horiz, vert) / REFERENCES[ref][0]).toFixed(1)} 像素 / 公分`;
}
const sameQuad = (a, b) => a && b && a.every((p, i) => Math.hypot(p[0] - b[i][0], p[1] - b[i][1]) < 0.5);
const MAX_SIDE = 1600;        // 測量照片最長邊（與上傳照片相同）
const LIVE_W = 640;           // 預覽時即時辨識的取樣寬度
const LIVE_MS = 600;          // 即時辨識間隔

function camError(e) {
  const map = { NotAllowedError: "相機權限被拒絕，請在瀏覽器設定中允許使用相機", NotFoundError: "找不到相機",
    NotReadableError: "相機正被其他 App 使用中", OverconstrainedError: "相機不支援要求的設定" };
  return map[e?.name] || `無法開啟相機：${e?.message || e}`;
}

/** 把圖片（video、ImageBitmap、Image）畫到最長邊 ≤ MAX_SIDE 的畫布，回傳照片物件（含 JPEG 檔與 ImageData）。 */
async function makePhoto(source, sw, sh) {
  const scale = Math.min(1, MAX_SIDE / Math.max(sw, sh));
  const c = document.createElement("canvas");
  c.width = Math.round(sw * scale);
  c.height = Math.round(sh * scale);
  const ctx = c.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(source, 0, 0, c.width, c.height);
  const blob = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.9));
  if (!blob) throw new Error("拍照失敗，請再試一次");
  const bitmap = await createImageBitmap(blob);
  return { blob, bitmap, url: URL.createObjectURL(blob), width: c.width, height: c.height,
    imageData: ctx.getImageData(0, 0, c.width, c.height) };
}

export async function render(view, { id, query }) {
  view.className = "view narrow measure-page";
  let [item, arInfo] = await Promise.all([get(`/api/items/${id}`), arDiagnose()]);
  let arError = null;   // 最近一次 AR 失敗：{ code, message }
  const asked = query?.get?.("mode");
  let mode = arInfo.supported && ["ar", "photo"].includes(asked) ? asked : null;   // null：兩種都顯示
  if (!item.is_owner) {  // 真正的權限檢查在後端（只允許賣家本人寫入）；這裡只是給清楚的說明
    view.innerHTML = `<div class="empty">${icon("lock")}<h2>這不是你的商品</h2><p>只有刊登的賣家本人可以測量尺寸。</p><a class="btn" href="#/">回首頁</a></div>`;
    return;
  }
  if (!["draft", "revision_requested"].includes(item.status)) {
    view.innerHTML = `<div class="empty">${icon("box")}<h2>此商品已送出，不能再修改尺寸</h2><a class="btn" href="#/listing/${item.id}">查看狀態</a></div>`;
    return;
  }
  const backToForm = () => navigate(`sell/${item.id}?step=1`);

  // ---------- 狀態 ----------
  const S = {
    reference: null,
    guidePortrait: { a4: GUIDE_SPEC.a4.portrait, card: GUIDE_SPEC.card.portrait },  // 定位框直放／橫放
    photos: { front: null, side: null },          // { blob, bitmap, url, width, height, imageData, corners, cornerSource, detect }
    sides: { length: null, width: null, height: null },  // { points: [[x,y],[x,y]], result }
  };
  let cv = null, cvError = null, cvLoading = null;
  const ensureCV = () => (cvLoading ??= loadOpenCV().then((m) => (cv = m)).catch((e) => { cvError = e.message; cvLoading = null; }));
  let stopCamera = null;      // 相機畫面開啟時的關閉函式
  let editor = null;
  const $ = (s) => view.querySelector(s);

  const planOf = (side) => PLAN.find((p) => p.sides.includes(side));
  const allDone = () => Object.values(S.sides).every((s) => s?.result?.ok);
  const photoIndex = () => PLAN.filter((p) => S.photos[p.key]).map((p) => p.key);

  /** 依照片目前的參考物四角重新計算某一邊（參考物調整後，已量的邊要重算）。 */
  function evalSide(side) {
    const s = S.sides[side], ph = S.photos[planOf(side).key];
    if (!s || !ph || s.points.length < 2) return null;
    s.result = tryEvaluate(ph.corners, S.reference, s.points[0], s.points[1], ph.width, ph.height, ph.cornerSource);
    return s.result;
  }

  function resetPhoto(key) {
    const ph = S.photos[key];
    if (ph) { URL.revokeObjectURL(ph.url); ph.bitmap.close?.(); }
    S.photos[key] = null;
    PLAN.find((p) => p.key === key).sides.forEach((s) => { S.sides[s] = null; });
  }

  // ---------- 1. 總覽 ----------
  function overview() {
    editor?.destroy(); editor = null;
    const saved = item.dims.status === "completed" && ["mobile_ar", "mobile_photo", "manual"].includes(item.dims.method);
    const ref = S.reference;
    const sideRow = (side) => {
      const r = S.sides[side]?.result;
      const v = r?.ok ? `<b>${r.cm}</b> cm <span class="tiny muted">±${r.error_cm}</span>` :
        r ? `<span class="tiny bad-text">${esc(r.error)}</span>` : `<span class="tiny muted">尚未量測</span>`;
      return `<li data-side="${side}">${SIDE_ZH[side]}：${v}</li>`;
    };
    const steps = PLAN.map((p, i) => {
      const ph = S.photos[p.key];
      const done = p.sides.every((s) => S.sides[s]?.result?.ok);
      return `<div class="mstep card flat" data-plan="${p.key}">
        <div class="row between"><strong>${i + 1}. ${p.label}<span class="tiny muted">・量${p.sides.map((s) => SIDE_ZH[s]).join("、")}</span></strong>
          ${done ? '<span class="badge ok">完成</span>' : ph ? '<span class="badge warn">未完成</span>' : ""}</div>
        <div class="mstep-body">
          ${ph ? `<img class="mstep-thumb" src="${ph.url}" alt="${p.label}">` : `<div class="mstep-thumb empty-thumb">${icon("camera")}</div>`}
          <div class="stack" style="gap:4px;flex:1">
            <p class="tiny muted" style="margin:0">${esc(p.hint)}</p>
            <ul class="mstep-sides">${p.sides.map(sideRow).join("")}</ul>
          </div>
        </div>
        <div class="row" style="gap:8px;flex-wrap:wrap">
          <button class="btn sm ${ph ? "ghost" : ""}" data-shoot="${p.key}" ${ref ? "" : "disabled"}>${icon("camera")} ${ph ? "重拍" : "拍照"}</button>
          ${ph ? `<button class="btn ghost sm" data-corners="${p.key}">調整參考物</button>
            <button class="btn ghost sm" data-points="${p.key}">${done ? "重新點選" : "點選兩端"}</button>` : ""}
        </div></div>`;
    }).join("");
    const result = allDone() ? (() => {
      const L = S.sides.length.result, W = S.sides.width.result, Hh = S.sides.height.result;
      const worst = [L, W, Hh].map((r) => confidenceHint(r.cm, r.error_cm)).sort((a, b) => "good fair poor".indexOf(b.level) - "good fair poor".indexOf(a.level))[0];
      return `<div class="card mresult" id="m-result">
        <div class="label">測量結果（由照片計算）</div>
        <div class="mresult-dims">長 <b>${L.cm}</b> × 寬 <b>${W.cm}</b> × 高 <b>${Hh.cm}</b> cm</div>
        <ul class="tiny" style="margin:6px 0 0;padding-left:18px">
          <li>估計誤差：長 ±${L.error_cm}、寬 ±${W.error_cm}、高 ±${Hh.error_cm} cm（約 95% 的量測落在這個範圍內）</li>
          <li class="${worst.level === "poor" ? "bad-text" : ""}">${esc(worst.text)}</li>
          <li>估計誤差只包含點位精確度；端點若不在參考物所在的平面上，實際誤差會更大。品管時工作人員會再實際測量。</li></ul>
      </div>`;
    })() : "";
    view.innerHTML = `
      <div class="row between"><button class="back" id="m-back">${icon("chevL")} 回到上架表單</button>
        <span class="badge info">${esc(item.title || "商品")}</span></div>
      <h1 class="page-title">${mode === "ar" ? "AR 測量<span class=\"en\">AR Measurement</span>" : mode === "photo" ? "對準物測量<span class=\"en\">Reference Measurement</span>" : "使用手機測量<span class=\"en\">Phone Measurement</span>"}</h1>
      ${mode === "ar" ? `<div class="notice small">用手機偵測地面後，點商品的兩端量長、寬，從地面往上量高，不需要參考物。
          <a href="#" id="m-manual">改用手動填寫</a>・<a href="#" id="m-to-photo">改用對準物測量</a></div>`
        : `<div class="notice small">把<strong>已知尺寸的參考物</strong>平貼在商品要量的那一面，拍照後對準參考物的四個角、再點商品的兩端，
        系統依參考物換算實際長度。正面照片量寬和高，側面照片量長。<a href="#" id="m-manual">不想拍照？改用手動輸入</a>${mode === "photo" ? '・<a href="#" id="m-to-ar">改用 AR 測量</a>' : ""}</div>`}
      ${mode === "ar" || cameraDiagnose().supported ? "" : `<div class="notice warn small" id="m-nocam">${esc(cameraDiagnose().reason)}可以改用「從相簿選擇」上傳照片。</div>`}
      ${saved ? `<p class="small" id="m-saved" style="margin:10px 0 0">目前已儲存：<strong>${esc(dims(item.dims))}</strong>（${esc(MEASURE_METHOD[item.dims.method])}）。重新測量並確認後才會取代。</p>` : ""}
      ${mode === "photo" ? "" : arInfo.supported ? `<div class="card flat stack" id="m-ar" style="margin-top:14px">
          <div class="row between"><strong>AR 測量<span class="tiny muted">・此裝置支援，不需要參考物</span></strong></div>
          <p class="small muted" style="margin:0">用手機偵測地面後，點商品的兩端量長、寬，從地面往上量高。AR 為估算值，不提供誤差資訊。</p>
          ${arError ? `<div class="notice bad small" id="m-ar-error"><strong>${esc(arError.message)}</strong><div class="tiny" style="margin-top:2px">${mode === "ar" ? "可以重試，或改用對準物測量、手動填寫。" : "可以改用下方的參考物拍照測量，或手動輸入。"}</div></div>` : ""}
          <button class="btn" id="m-ar-start">${arError ? "重新 AR 測量" : mode === "ar" ? "開始 AR 測量" : "使用 AR 測量"}</button>
          ${mode === "ar" ? (arError ? '<button class="btn ghost" id="m-ar-to-photo">改用對準物測量</button>' : "")
            : '<p class="tiny muted center" style="margin:0">或使用下方的參考物拍照測量</p>'}</div>`
        : `<p class="tiny muted" id="m-ar-na" style="margin:8px 0 0">此裝置無法使用 AR 測量（${esc(arInfo.reason)}），請使用參考物拍照測量。</p>`}
      ${mode === "ar" ? "" : `<div class="stack-lg" style="margin-top:14px">
        <div>
          <div class="label">1. 選擇參考物</div>
          <div class="method-pick ref-pick" role="radiogroup" aria-label="參考物">
            ${REFS.map((r) => `<button type="button" class="method-card ${ref === r.key ? "on" : ""}" role="radio" aria-checked="${ref === r.key}" data-ref="${r.key}">
              <strong>${esc(REFERENCE_LABEL[r.key])}</strong><span class="small muted">${esc(r.desc)}</span></button>`).join("")}
          </div>
        </div>
        <div>
          <div class="label">2. 拍照並量測${ref ? "" : '<span class="tiny muted">・請先選擇參考物</span>'}</div>
          <div class="stack">${steps}</div>
        </div>
        ${result}
      </div>
      <div style="margin-top:22px" class="stack">
        <button class="btn block lg" id="m-confirm" ${allDone() ? "" : "disabled"}>確認並帶回表單</button>
        ${allDone() ? "" : '<p class="tiny muted center" id="m-confirm-hint" style="margin:0">長、寬、高都量測完成後才能確認</p>'}
      </div>`}`;
    $("#m-back").addEventListener("click", backToForm);
    $("#m-manual").addEventListener("click", (e) => { e.preventDefault(); backToForm(); });
    [["#m-to-photo", "photo"], ["#m-ar-to-photo", "photo"], ["#m-to-ar", "ar"]].forEach(([sel, m]) =>
      $(sel)?.addEventListener("click", (e) => { e.preventDefault(); switchMode(m); }));
    view.querySelectorAll("[data-ref]").forEach((b) => b.addEventListener("click", async () => {
      if (b.dataset.ref === S.reference) return;
      if (Object.values(S.photos).some(Boolean)) {
        const ok = await confirmDialog("更換參考物", "已拍的照片是用原本的參考物對準的，更換後需要重新拍照。", "更換並清除照片");
        if (!ok) return;
        PLAN.forEach((p) => resetPhoto(p.key));
      }
      S.reference = b.dataset.ref;
      if (AUTO_DETECT.has(S.reference)) ensureCV();
      overview();
    }));
    view.querySelectorAll("[data-shoot]").forEach((b) => b.addEventListener("click", () => camera(b.dataset.shoot)));
    view.querySelectorAll("[data-corners]").forEach((b) => b.addEventListener("click", () => corners(b.dataset.corners)));
    view.querySelectorAll("[data-points]").forEach((b) => b.addEventListener("click", () => points(b.dataset.points, 0)));
    $("#m-confirm")?.addEventListener("click", (e) => run(e.currentTarget, submit));
    $("#m-ar-start")?.addEventListener("click", (e) => run(e.currentTarget, startAR));
  }

  /** 在 AR 測量與對準物測量之間切換（同一頁內）。尚未有確認結果時一併更新記錄的方式，回到表單時選項才一致。 */
  async function switchMode(m) {
    mode = m; arError = null;
    history.replaceState(null, "", `#/measure/${item.id}?mode=${m}`);
    const target = m === "ar" ? "mobile_ar" : "mobile_photo";
    if (["mobile_ar", "mobile_photo"].includes(item.dims.method) && item.dims.status !== "completed" && item.dims.method !== target) {
      try { item = await put(`/api/seller/items/${item.id}/dimensions/method`, { method: target }); } catch { /* 不影響畫面 */ }
    }
    overview();
    window.scrollTo(0, 0);
  }

  // ---------- 2. 相機 ----------
  async function camera(key) {
    const plan = PLAN.find((p) => p.key === key);
    const auto = AUTO_DETECT.has(S.reference);
    if (auto) ensureCV();
    const el = document.createElement("div");
    el.className = "cam-overlay measure-cam";
    el.innerHTML = `
      <video playsinline muted autoplay></video>
      <canvas class="mc-live"></canvas>
      <div class="mc-guide hidden" id="mc-guide" aria-hidden="true"><span class="mc-guide-label">${esc(GUIDE_SPEC[S.reference].label)} 定位框</span></div>
      <div class="cam-hud">
        <div class="row between"><strong>${plan.label}・量${plan.sides.map((s) => SIDE_ZH[s]).join("、")}</strong>
          <button type="button" class="mc-rotate" id="mc-rotate">↻ 直放／橫放</button></div>
        <div class="small">${esc(plan.hint)}</div>
        <ul class="mc-tips" id="mc-tips">${guideTips(S.reference).map((t) => `<li>${esc(t)}</li>`).join("")}</ul>
        <div class="cam-checks"><span data-c="ref">參考物</span>${auto ? '<span data-c="align">對齊</span>' : ""}<span data-c="light">光線</span><span data-c="sharp">清晰</span><span data-c="steady">穩定</span></div>
        <div class="tiny" id="mc-msg" style="margin-top:4px">開啟相機中…</div>
      </div>
      <div class="cam-bottom">
        <button class="btn ghost sm" id="mc-cancel" style="background:#fff">取消</button>
        <button class="cam-shutter" id="mc-shot" aria-label="拍照" disabled></button>
        <label class="btn ghost sm" style="background:#fff">從相簿選擇<input type="file" accept="image/*" id="mc-file" hidden></label>
      </div>`;
    document.body.appendChild(el);
    document.body.style.overflow = "hidden";
    const q = (s) => el.querySelector(s);
    const video = q("video"), live = q(".mc-live"), guideEl = q("#mc-guide"), bar = q(".cam-bottom");
    let guideNorm = null;   // 定位框在照片中的比例座標（0–1）
    let align = null;       // 即時辨識到的參考物與定位框的對齊程度
    let relayout = null;    // 畫面大小或方向改變時重新配置（相機開啟後才設定）
    const sample = document.createElement("canvas");
    const sctx = sample.getContext("2d", { willReadFrequently: true });
    let stream = null, timer = null, busy = false, prevGray = null, lastQuad = null, refState = auto ? "searching" : "manual";
    const setChip = (k, on) => q(`[data-c="${k}"]`)?.classList.toggle("on", !!on);
    const msg = (t) => { q("#mc-msg").textContent = t; };

    const close = () => {
      clearInterval(timer);
      if (relayout) {
        window.removeEventListener("resize", relayout);
        window.removeEventListener("orientationchange", relayout);
      }
      stream?.getTracks().forEach((t) => t.stop());
      el.remove();
      document.body.style.overflow = "";
      stopCamera = null;
    };
    stopCamera = close;

    const accept = async (photo, withGuide) => {
      // 記下拍攝當下定位框在照片中的位置（只用來顯示與比對，不用來計算尺寸）；相簿照片沒有定位框
      photo.guide = withGuide && guideNorm ? { norm: { ...guideNorm }, portrait: S.guidePortrait[S.reference] } : null;
      close();
      resetPhoto(key);
      S.photos[key] = photo;
      corners(key, true);
    };

    q("#mc-cancel").addEventListener("click", () => { close(); overview(); });
    q("#mc-rotate").addEventListener("click", () => {
      S.guidePortrait[S.reference] = !S.guidePortrait[S.reference];
      relayout?.();
    });
    q("#mc-file").addEventListener("change", async (e) => {
      const f = e.target.files?.[0];
      if (!f) return;
      try {
        const bmp = await createImageBitmap(f);  // 依 EXIF 方向轉正
        const photo = await makePhoto(bmp, bmp.width, bmp.height);
        bmp.close?.();
        accept(photo, false);
      } catch { msg("無法讀取這張照片，請換一張或改用相機拍攝"); }
    });

    if (!cameraDiagnose().supported) {
      msg(cameraDiagnose().reason + "請按「從相簿選擇」。");
      return;
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1080 } }, audio: false });
    } catch (e) {
      msg(camError(e) + "。也可以按「從相簿選擇」。");
      return;
    }
    if (!el.isConnected) { stream.getTracks().forEach((t) => t.stop()); return; }
    video.srcObject = stream;
    try { await video.play(); } catch {}
    q("#mc-shot").disabled = false;

    // 預覽畫面與即時辨識框的對齊：影片以 contain 顯示（完整畫面＝實際拍下的範圍）
    const layoutLive = () => {
      const W = el.clientWidth, H = el.clientHeight, vw = video.videoWidth, vh = video.videoHeight;
      if (!vw) return null;
      const s = Math.min(W / vw, H / vh);
      const r = { x: (W - vw * s) / 2, y: (H - vh * s) / 2, w: vw * s, h: vh * s };
      Object.assign(live.style, { left: r.x + "px", top: r.y + "px", width: r.w + "px", height: r.h + "px" });
      if (live.width !== Math.round(r.w)) { live.width = Math.round(r.w); live.height = Math.round(r.h); }
      // 定位框放在「影片實際顯示範圍」的左下角，並避開下方按鈕列；再換算成照片比例座標
      const bottom = Math.min(r.y + r.h, bar.offsetTop - 8);
      const area = { x: r.x, y: r.y, w: r.w, h: Math.max(60, bottom - r.y) };
      const g = placeGuide(S.reference, S.guidePortrait[S.reference], area);
      Object.assign(guideEl.style, { left: g.x + "px", top: g.y + "px", width: g.w + "px", height: g.h + "px" });
      guideEl.classList.remove("hidden");
      guideEl.classList.toggle("ok", align?.level === "good" && !align.rotated);
      guideNorm = toNorm(g, r);
      return r;
    };
    const drawLive = () => {
      const r = layoutLive();
      const ctx = live.getContext("2d");
      ctx.clearRect(0, 0, live.width, live.height);
      if (!r || !lastQuad) return;
      const k = live.width / sample.width;
      ctx.beginPath();
      lastQuad.forEach(([x, y], i) => (i ? ctx.lineTo(x * k, y * k) : ctx.moveTo(x * k, y * k)));
      ctx.closePath();
      ctx.lineWidth = 3;
      ctx.strokeStyle = "#5BE37A";
      ctx.fillStyle = "rgba(91,227,122,.18)";
      ctx.fill();
      ctx.stroke();
    };

    const tick = () => {
      if (busy || !video.videoWidth) return;
      busy = true;
      try {
        const vw = video.videoWidth, vh = video.videoHeight;
        sample.width = Math.min(LIVE_W, vw);
        sample.height = Math.round(vh * sample.width / vw);
        sctx.drawImage(video, 0, 0, sample.width, sample.height);
        const img = sctx.getImageData(0, 0, sample.width, sample.height);
        const gray = toGray(img.data, sample.width, sample.height);
        const a = assess(frameStats(gray, sample.width, sample.height), motionBetween(prevGray, gray));
        prevGray = gray;
        setChip("light", a.checks.light); setChip("sharp", a.checks.sharp); setChip("steady", a.checks.steady);
        let refMsg = "";
        if (!auto) { refState = "manual"; refMsg = "卡片不自動辨識：拍照後請手動對準卡片四個角"; setChip("ref", true); }
        else if (cvError) { refState = "manual"; refMsg = `${cvError}`; setChip("ref", false); }
        else if (!cv) { refMsg = "載入辨識元件中（約 10 MB，第一次較久）…"; setChip("ref", false); }
        else {
          const d = detectReference(cv, img, S.reference);
          lastQuad = d.found ? d.corners : null;
          refState = d.found ? "found" : "searching";
          setChip("ref", d.found);
          refMsg = d.found ? "已偵測到參考物" : d.reason;
          align = d.found && guideNorm ? alignment(d.corners, normToQuad(guideNorm, sample.width, sample.height)) : null;
          setChip("align", align?.level === "good" && !align.rotated);
        }
        drawLive();
        const issue = a.hints[0];
        // 畫質與參考物辨識都說「太暗」時只顯示一次
        const ref = issue?.startsWith("太暗") && refMsg.includes("太暗") ? "" : refMsg;
        const aligned = !align || (align.level === "good" && !align.rotated);
        msg(refState === "found" && !issue && aligned ? "參考物與畫面都合格，已對齊定位框，可以拍攝"
          : refState === "found" && !issue ? `${alignmentText(align, S.reference)}（也可以直接拍攝）`
          : [issue, ref].filter(Boolean).join("；"));
      } finally { busy = false; }
    };
    timer = setInterval(tick, LIVE_MS);
    video.addEventListener("loadedmetadata", drawLive);
    relayout = drawLive;
    window.addEventListener("resize", relayout);
    window.addEventListener("orientationchange", relayout);
    drawLive();

    q("#mc-shot").addEventListener("click", async () => {
      if (!video.videoWidth) return;
      q("#mc-shot").disabled = true;
      el.classList.add("flash");
      try {
        drawLive();  // 以拍攝當下的畫面配置記下定位框位置
        const photo = await makePhoto(video, video.videoWidth, video.videoHeight);
        accept(photo, true);
      } catch (e) {
        el.classList.remove("flash");
        q("#mc-shot").disabled = false;
        msg(e.message);
      }
    });
  }

  // ---------- 3. 對準參考物四角 ----------
  async function corners(key, fresh = false) {
    const plan = PLAN.find((p) => p.key === key);
    const ph = S.photos[key];
    const auto = AUTO_DETECT.has(S.reference);
    view.innerHTML = `
      <div class="row between"><button class="back" id="m-back">${icon("chevL")} 測量總覽</button><span class="badge info">${plan.label}</span></div>
      <h1 class="page-title">對準參考物<span class="en">Step A・${esc(REFERENCE_LABEL[S.reference])}</span></h1>
      <div class="notice small" id="c-status">${auto && fresh ? "辨識參考物中…" : ""}</div>
      <div class="pe-host" id="c-editor"></div>
      <p class="small" id="c-check" style="margin:6px 0 0"></p>
      <p class="tiny muted" style="margin:4px 0 0">拖曳四個圓點，讓它們分別對準參考物的四個角（紙張或卡片的邊角）。拖曳時會出現放大鏡。</p>
      <div class="row" style="gap:10px;margin-top:16px">
        <button class="btn ghost" id="c-retake">${icon("camera")} 重拍</button>
        <button class="btn" id="c-ok" style="flex:1">確認參考物位置</button>
      </div>`;
    $("#m-back").addEventListener("click", overview);
    $("#c-retake").addEventListener("click", () => camera(key));
    editor?.destroy();
    editor = new PhotoEditor($("#c-editor"), ph);
    editor.quadEditable = true;
    // 拍攝時的定位框（虛線）：只用來顯示與比對對齊程度，不用來計算
    const guideQuad = ph.guide ? normToQuad(ph.guide.norm, ph.width, ph.height) : null;
    editor.guide = guideQuad;
    if (guideQuad) $("#c-editor").dataset.guide = JSON.stringify(guideQuad.map((p) => p.map((v) => Math.round(v * 10) / 10)));

    const validate = () => {
      try { checkCorners(editor.quad, ph.width, ph.height); editor.quadOk = true; $("#c-check").textContent = ""; return true; }
      catch (e) {
        if (!(e instanceof MeasureError)) throw e;
        editor.quadOk = false;
        $("#c-check").innerHTML = `<span class="bad-text">${esc(e.message)}</span>`;
        return false;
      }
    };
    const status = (cls, html) => { const s = $("#c-status"); s.className = `notice small ${cls}`; s.innerHTML = html; };

    if (fresh || !ph.corners) {
      let d = { found: false, reason: "" };
      if (auto) {
        await ensureCV();
        if (cv) {
          await new Promise((r) => setTimeout(r, 30));  // 讓「辨識中」先顯示
          d = detectReference(cv, ph.imageData, S.reference);
        } else d = { found: false, reason: cvError || "辨識元件無法載入" };
      } else d = detectReference(null, null, S.reference);
      ph.detect = d;
      if (d.found) { ph.corners = d.corners; ph.cornerSource = "auto"; ph.initialCorners = null; }
      else {
        // 起始位置：有定位框就放在定位框（使用者照著框擺，通常最接近），否則放在畫面中央；之後由使用者拖到實際的角
        const w = ph.width, h = ph.height, s = Math.min(w, h) * 0.18;
        ph.corners = guideQuad ? guideQuad.map((p) => [...p])
          : [[w / 2 - s, h / 2 - s], [w / 2 + s, h / 2 - s], [w / 2 + s, h / 2 + s], [w / 2 - s, h / 2 + s]];
        ph.cornerSource = "manual";
        ph.initialCorners = ph.corners.map((p) => [...p]);
      }
    }
    const d = ph.detect || {};
    const what = S.reference === "card" ? "卡片" : "紙張";
    const showStatus = () => {
      const q = editor.quad;
      const al = guideQuad ? alignment(q, guideQuad) : null;
      const alignLine = !al ? '<div class="tiny" id="c-align">這張照片不是用定位框拍的，請確認四個角的位置。</div>'
        : `<div class="tiny" id="c-align">與定位框：${esc(alignmentText(al, S.reference))}${al.level === "good" && !al.rotated ? ""
          : `。計算以照片中${what}實際的邊界為準，不受定位框影響；若要更準確，可以重拍讓${what}貼齊框線。`}</div>`;
      const scale = `<div class="tiny" id="c-scale">換算比例（參考物所在位置）：${scaleText(q, S.reference)}；量測時每一點都會依透視校正換算。</div>`;
      if (d.found && ph.cornerSource === "auto") {
        status("", `<strong>辨識成功：已自動找到參考物（${esc(REFERENCE_LABEL[S.reference])}）的四個角（綠框）。</strong>請確認四個角都貼齊；沒貼齊就拖曳調整。${alignLine}${scale}`);
      } else if (d.found) {
        status("", `已手動調整參考物的四個角。${alignLine}${scale}`);
      } else if (d.manual) {
        status("", `<strong>請手動對準卡片</strong>：${esc(d.reason || "")}`
          + `<div class="tiny" id="c-start">${guideQuad ? "圓點的起始位置是拍攝時的定位框，只是方便調整，不代表卡片的實際位置。" : ""}</div>${scale}`);
      } else {
        status("warn", `<strong>辨識失敗：沒有自動找到參考物</strong>：${esc(d.reason || "")}`
          + `<div class="tiny" id="c-start">建議按「重拍」，讓${what}四個角都在畫面內並對齊左下角定位框；也可以手動拖曳四個圓點對準${what}的角。</div>`);
        $("#c-retake").classList.remove("ghost");
      }
    };
    editor.quad = ph.corners.map((p) => [...p]);
    showStatus();
    validate();
    editor.draw();
    editor.onMove = () => { validate(); };
    editor.onChange = () => { ph.cornerSource = "manual"; validate(); showStatus(); editor.draw(); };

    $("#c-ok").addEventListener("click", async () => {
      if (!validate()) { editor.draw(); return toast($("#c-check").textContent, true); }
      // 四個角還在起始位置（定位框或畫面中央）：不能直接把起始位置當成參考物，先請使用者確認
      if (ph.cornerSource === "manual" && sameQuad(editor.quad, ph.initialCorners)) {
        const ok = await confirmDialog("四個角還沒有移動",
          `圓點目前在起始位置${guideQuad ? "（拍攝時的定位框）" : ""}，不一定是${what}實際的角。請確認四個圓點都已經對準${what}的四個角，否則量出來的尺寸會不準。`,
          "已對準，繼續");
        if (!ok) return;
      }
      ph.corners = editor.quad.map((p) => [...p]);
      plan.sides.forEach(evalSide);  // 參考物位置改變：已量的邊重新計算
      points(key, 0);
    });
  }

  // ---------- 4. 點選商品兩端 ----------
  function points(key, idx) {
    const plan = PLAN.find((p) => p.key === key);
    const side = plan.sides[idx];
    const ph = S.photos[key];
    if (!ph.corners) return corners(key);
    S.sides[side] ??= { points: [], result: null };
    const st = S.sides[side];
    const last = idx === plan.sides.length - 1;
    view.innerHTML = `
      <div class="row between"><button class="back" id="m-back">${icon("chevL")} 測量總覽</button><span class="badge info">${plan.label}</span></div>
      <h1 class="page-title">量「${SIDE_ZH[side]}」<span class="en">Step B・${idx + 1} / ${plan.sides.length}</span></h1>
      <div class="notice small"><strong>${esc(SIDE_HINT[side])}</strong>：在照片上點兩下放 A、B 兩點，拖曳可以微調（會出現放大鏡）。
        兩端要和參考物在<strong>同一個平面</strong>上，否則結果會不準。</div>
      <div class="pe-host" id="p-editor"></div>
      <div class="mlive" id="p-result" aria-live="polite"></div>
      <div class="row" style="gap:8px;margin-top:14px;flex-wrap:wrap">
        <button class="btn ghost sm" id="p-ref">調整參考物</button>
        <button class="btn ghost sm" id="p-clear">重新點選</button>
        <button class="btn" id="p-next" style="flex:1">${last ? "完成這張照片" : `下一邊：${SIDE_ZH[plan.sides[idx + 1]]}`}</button>
      </div>`;
    $("#m-back").addEventListener("click", overview);
    $("#p-ref").addEventListener("click", () => corners(key));
    editor?.destroy();
    editor = new PhotoEditor($("#p-editor"), ph);
    editor.quad = ph.corners;
    editor.pointsEditable = true;
    editor.points = st.points;

    const show = () => {
      const box = $("#p-result");
      if (st.points.length < 2) {
        st.result = null;
        editor.label = "";
        box.innerHTML = `<p class="small muted">已放 ${st.points.length} / 2 個點</p>`;
      } else {
        const r = evalSide(side);
        if (r.ok) {
          const h = confidenceHint(r.cm, r.error_cm);
          editor.label = `${r.cm} cm`;
          box.innerHTML = `<div class="mlive-value">${SIDE_ZH[side]} <b>${r.cm}</b> cm <span class="small">±${r.error_cm}</span></div>
            <p class="small ${h.level === "poor" ? "bad-text" : h.level === "fair" ? "warn-text" : "ok-text"}" style="margin:2px 0 0">${esc(h.text)}</p>`;
        } else {
          editor.label = "";
          box.innerHTML = `<div class="notice bad small" id="p-error"><strong>無法採用這個量測</strong>：${esc(r.error)}</div>`;
        }
      }
      editor.draw();
    };
    editor.onMove = show;
    editor.onChange = show;
    show();
    $("#p-clear").addEventListener("click", () => { st.points.length = 0; show(); });
    $("#p-next").addEventListener("click", () => {
      if (!st.result?.ok) return toast(st.points.length < 2 ? "請在照片上點選商品的兩端" : "這個量測不可靠，請調整點位、重拍，或改用手動輸入", true);
      if (!last) return points(key, idx + 1);
      const next = PLAN.find((p) => !S.photos[p.key]);
      if (next) toast(`${plan.label}完成，接著拍${next.label}`);
      overview();
    });
  }

  /** 儲存前把測量方式設為手機測量；原本是已完成的手動輸入時先詢問。回傳 false 表示使用者取消。 */
  async function ensureMethod(m) {
    const d = item.dims;
    if (d.method === "manual" && d.status === "completed") {
      const ok = await confirmDialog("改用手機測量",
        `目前手動輸入的尺寸 <strong>${esc(dims(d))}</strong> 會被這次的測量結果取代。`, "取代");
      if (!ok) return false;
    }
    if (!["mobile_ar", "mobile_photo"].includes(d.method)) item = await put(`/api/seller/items/${item.id}/dimensions/method`, { method: m });
    return true;
  }

  // ---------- AR 測量（支援 WebXR 的裝置；不需參考物） ----------
  async function reportARFailure(code, detail) {
    if (!["mobile_ar", "mobile_photo"].includes(item.dims.method)) return;  // 尚未選手機測量時不記錄
    try { item = await post(`/api/seller/items/${item.id}/ar-measurement/failed`, { reason: code, detail: String(detail || "").slice(0, 200) }); }
    catch { /* 回報失敗不影響畫面 */ }
  }
  async function startAR() {
    arError = null;
    if ((await cameraPermission()) === "denied") {
      arError = { code: "permission", message: "相機權限已被拒絕：請在瀏覽器的網站設定中允許相機後重試，或改用對準物（參考物）測量、手動輸入。" };
      await reportARFailure("permission", "camera permission denied");
      return overview();
    }
    let r;
    try {
      r = await measureWithAR();
    } catch (e) {
      const code = e instanceof ARError ? e.code : "session_failed";
      arError = { code, message: e.message || "AR 測量失敗" };
      await reportARFailure(code, e.message);
      return overview();
    }
    if (!r) { toast("已取消 AR 測量，尺寸沒有變更"); return; }
    if (!(await ensureMethod("mobile_ar"))) return;
    item = await post(`/api/seller/items/${item.id}/ar-measurement`, {
      length_cm: r.length, width_cm: r.width, height_cm: r.height, device: navigator.userAgent.slice(0, 200), sides: r.sides });
    toast(`已儲存 AR 測量的尺寸：${dims(item.dims)}`);
    backToForm();
  }

  // ---------- 5. 確認並帶回表單 ----------
  async function submit() {
    if (!allDone()) throw new Error("長、寬、高都量測完成後才能確認");
    if (!(await ensureMethod("mobile_photo"))) return;
    const keys = photoIndex();
    const payload = {
      reference: S.reference,
      photos: keys.map((k) => {
        const p = S.photos[k];
        return { width: p.width, height: p.height, corners: p.corners, corner_source: p.cornerSource };
      }),
      sides: Object.fromEntries(Object.entries(S.sides).map(([side, s]) => [side,
        { photo: keys.indexOf(planOf(side).key), points: s.points, cm: s.result.cm }])),
      device: navigator.userAgent.slice(0, 200),
    };
    const fd = new FormData();
    fd.append("payload", JSON.stringify(payload));
    keys.forEach((k) => fd.append("files", S.photos[k].blob, `${k}.jpg`));
    item = await api(`/api/seller/items/${item.id}/photo-measurement`, { method: "POST", form: fd });
    toast(`已儲存尺寸：${dims(item.dims)}（${MEASURE_METHOD.mobile_photo}）`);
    backToForm();
  }

  overview();
  return () => {
    stopCamera?.();
    editor?.destroy();
    PLAN.forEach((p) => { const ph = S.photos[p.key]; if (ph) URL.revokeObjectURL(ph.url); });
  };
}
