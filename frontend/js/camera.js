// 智慧相機：依拍攝清單引導拍照，並即時檢查光線、清晰度、穩定度。
// 不是 AI，不判斷商品新舊；照片拍完後照常上傳，由後端分析（目前為 Demo）。
import { assess, frameStats, motionBetween, toGray } from "./camera_quality.js";

/** 檢查瀏覽器能否開相機，並說明原因（實際查詢，不猜測）。 */
export function cameraDiagnose() {
  if (!window.isSecureContext) return { supported: false, reason: "目前不是透過 HTTPS（或 localhost）開啟，瀏覽器不允許使用相機。" };
  if (!navigator.mediaDevices?.getUserMedia) return { supported: false, reason: "此瀏覽器不支援在網頁中開啟相機。" };
  return { supported: true, reason: "" };
}

export function shotList(isElectric) {
  return [
    { key: "front", label: "正面", hint: "把整個商品放進框內，正面朝向鏡頭", required: true },
    { key: "side", label: "側面", hint: "轉 90 度拍側面，讓買家看出厚度", required: true },
    { key: "label", label: isElectric ? "銘牌／插頭" : "背面", hint: isElectric ? "靠近拍機身上的品牌型號標示，或電源線與插頭" : "拍商品背面或底部", required: false },
    { key: "defect", label: "瑕疵特寫", hint: "靠近拍刮痕、髒污或破損處；沒有瑕疵可略過", required: false },
  ];
}

const SAMPLE_W = 240;     // 畫質檢查用的取樣寬度
const SAMPLE_CROP = 0.6;  // 只取畫面中央 60%（商品框所在位置）
const MAX_SIDE = 1600;    // 拍下的照片最長邊
const STABLE_TICKS = 4;   // 連續幾次檢查合格才算「準備好」（約 1 秒）

function cameraError(e) {
  const map = {
    NotAllowedError: "相機權限被拒絕，請在瀏覽器設定中允許使用相機",
    NotFoundError: "找不到相機",
    NotReadableError: "相機正被其他 App 使用中",
    OverconstrainedError: "相機不支援要求的設定",
  };
  return new Error(map[e?.name] || `無法開啟相機：${e?.message || e}`);
}

/** 開啟智慧相機。maxShots：最多可拍幾張。
 *  完成回傳 [{file, shot, issues}]；取消回傳 []。無法開相機會丟出 Error（頁面改用一般上傳）。 */
export async function openSmartCamera({ isElectric = false, maxShots = 8 } = {}) {
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1080 } }, audio: false });
  } catch (e) {
    throw cameraError(e);
  }

  const shots = shotList(isElectric);
  const el = document.createElement("div");
  el.className = "cam-overlay";
  el.innerHTML = `
    <video playsinline muted autoplay></video>
    <div class="cam-frame"></div>
    <div class="cam-hud">
      <div class="row between"><strong id="cam-step"></strong><span class="tiny" id="cam-count"></span></div>
      <div class="small" id="cam-hint"></div>
      <div class="cam-checks"><span data-c="light">光線</span><span data-c="sharp">清晰</span><span data-c="steady">穩定</span></div>
      <div class="tiny" id="cam-msg" style="margin-top:4px"></div>
    </div>
    <div class="cam-strip" id="cam-strip"></div>
    <div class="cam-bottom">
      <button class="btn ghost sm" id="cam-cancel" style="background:#fff">取消</button>
      <button class="cam-shutter" id="cam-shot" aria-label="拍照"></button>
      <div class="stack" style="gap:6px;align-items:flex-end">
        <button class="btn ghost sm" id="cam-skip" style="background:#fff">略過</button>
        <button class="btn sm" id="cam-done">完成</button>
      </div>
    </div>
    <label class="cam-auto tiny"><input type="checkbox" id="cam-auto"> 畫面合格時自動拍攝</label>`;
  document.body.appendChild(el);
  document.body.style.overflow = "hidden";
  const $ = (s) => el.querySelector(s);
  const video = $("video");
  video.srcObject = stream;
  try { await video.play(); } catch {}

  const sample = document.createElement("canvas");
  const sctx = sample.getContext("2d", { willReadFrequently: true });
  let prevGray = null, good = 0, latest = null, step = 0, busy = false, lastShotAt = 0;
  const taken = [];

  const lowRes = () => Math.min(video.videoWidth, video.videoHeight) < 480;
  const drawStep = () => {
    const s = shots[Math.min(step, shots.length - 1)];
    const extra = step >= shots.length;
    $("#cam-step").textContent = extra ? "補充照片（選拍）" : `${step + 1}/${shots.length} ${s.label}${s.required ? "" : "（建議）"}`;
    $("#cam-hint").textContent = extra ? "清單已拍完，可再補拍其他角度，或按「完成」" : s.hint;
    $("#cam-count").textContent = `已拍 ${taken.length}/${maxShots}`;
    $("#cam-skip").classList.toggle("hidden", extra || s.required);
    $("#cam-shot").disabled = taken.length >= maxShots;
    $("#cam-strip").innerHTML = taken.map((t, i) => `<button class="cam-thumb ${t.issues.length ? "warn" : ""}" data-i="${i}" title="點一下刪除重拍">
        <img src="${t.url}" alt=""><span>${t.issues.length ? "⚠" : "✓"} ${t.label}</span></button>`).join("");
    el.querySelectorAll(".cam-thumb").forEach((b) => b.addEventListener("click", () => {
      const [t] = taken.splice(+b.dataset.i, 1);
      URL.revokeObjectURL(t.url);
      const idx = shots.findIndex((s) => s.key === t.shot);
      if (idx >= 0 && idx < step) step = idx;  // 回到被刪除的那一張重拍
      drawStep();
    }));
  };

  const tick = () => {
    if (!video.videoWidth) return;
    const cw = video.videoWidth * SAMPLE_CROP, ch = video.videoHeight * SAMPLE_CROP;
    const w = SAMPLE_W, h = Math.max(1, Math.round((ch / cw) * SAMPLE_W));
    sample.width = w; sample.height = h;
    sctx.drawImage(video, (video.videoWidth - cw) / 2, (video.videoHeight - ch) / 2, cw, ch, 0, 0, w, h);
    const gray = toGray(sctx.getImageData(0, 0, w, h).data, w, h);
    const motion = motionBetween(prevGray, gray);
    prevGray = gray;
    latest = assess(frameStats(gray, w, h), motion);
    good = latest.ok ? good + 1 : 0;
    Object.entries(latest.checks).forEach(([k, v]) => el.querySelector(`[data-c="${k}"]`).classList.toggle("on", v));
    const ready = good >= STABLE_TICKS;
    $("#cam-msg").textContent = lowRes() ? "相機解析度偏低，照片可能不夠清楚" : ready ? "畫面合格，可以拍攝" : latest.hints[0] || "請對準商品";
    $(".cam-frame").classList.toggle("ok", ready);
    if (ready && $("#cam-auto").checked && Date.now() - lastShotAt > 2500 && taken.length < maxShots) capture();
  };
  const timer = setInterval(tick, 250);

  async function capture() {
    if (busy || !video.videoWidth || taken.length >= maxShots) return;
    busy = true;
    lastShotAt = Date.now();
    try {
      const scale = Math.min(1, MAX_SIDE / Math.max(video.videoWidth, video.videoHeight));
      const c = document.createElement("canvas");
      c.width = Math.round(video.videoWidth * scale);
      c.height = Math.round(video.videoHeight * scale);
      c.getContext("2d").drawImage(video, 0, 0, c.width, c.height);
      const blob = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.9));
      if (!blob) throw new Error("拍照失敗，請再試一次");
      const s = shots[step] || { key: "extra", label: "補充" };
      const issues = [...(latest?.hints || [])];
      if (lowRes()) issues.push("解析度偏低");
      taken.push({ file: new File([blob], `${s.key}-${Date.now()}.jpg`, { type: "image/jpeg" }), shot: s.key, label: s.label,
        issues, url: URL.createObjectURL(blob) });
      el.classList.add("flash");
      setTimeout(() => el.classList.remove("flash"), 150);
      if (step < shots.length) step++;
      good = 0;
      drawStep();
    } finally {
      busy = false;
    }
  }

  return new Promise((resolve) => {
    const close = (result) => {
      clearInterval(timer);
      stream.getTracks().forEach((t) => t.stop());
      taken.forEach((t) => URL.revokeObjectURL(t.url));
      el.remove();
      document.body.style.overflow = "";
      resolve(result);
    };
    $("#cam-shot").addEventListener("click", capture);
    $("#cam-skip").addEventListener("click", () => { if (step < shots.length) step++; drawStep(); });
    $("#cam-cancel").addEventListener("click", () => close([]));
    $("#cam-done").addEventListener("click", () => {
      const missing = shots.filter((s) => s.required && !taken.some((t) => t.shot === s.key));
      if (taken.length && missing.length && !confirm(`還沒拍：${missing.map((m) => m.label).join("、")}。仍要完成嗎？`)) return;
      close(taken.map(({ file, shot, issues }) => ({ file, shot, issues })));
    });
    drawStep();
  });
}
