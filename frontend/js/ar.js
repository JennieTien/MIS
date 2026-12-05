// 手機 AR 測量（WebXR immersive-ar + hit-test + dom-overlay）。
// - 長、寬：在商品兩端各點一下，用裝置 hit-test 取得的 3D 點計算距離。
// - 高：先點商品底部所在的地面，再把準心對準商品最高處（垂直射線法，見 measure_math.js）。
// 只使用裝置實際追蹤到的位置計算，不從照片推測尺寸；不支援的裝置直接說明原因，由頁面改用手動輸入。

import { distanceCm, plausibleCm, project, verticalHeightCm, viewerRay } from "./measure_math.js";

/** code：unsupported（裝置／瀏覽器不支援）、permission（相機權限被拒）、session_failed（AR 中斷）、tracking_lost（追蹤失敗） */
export class ARError extends Error {
  constructor(code, message) { super(message); this.code = code; }
}

const isIOS = () => /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

/** 檢查裝置與瀏覽器支援情況並說明原因（實際查詢瀏覽器，不猜測）。 */
export async function arDiagnose() {
  if (!window.isSecureContext) return { supported: false, reason: "目前不是透過 HTTPS（或 localhost）開啟，瀏覽器不允許使用 AR 與相機。" };
  if (!navigator.xr) {
    return { supported: false, reason: isIOS()
      ? "iPhone／iPad 的瀏覽器目前不支援網頁 AR（WebXR），包含有 LiDAR 的 Pro 機型。"
      : "此瀏覽器沒有 WebXR 功能（多數電腦瀏覽器與部分手機瀏覽器不支援）。" };
  }
  try {
    if (await navigator.xr.isSessionSupported("immersive-ar")) return { supported: true, reason: "此裝置支援 WebXR AR。" };
    return { supported: false, reason: "此裝置不支援 AR 工作階段（需要支援 ARCore 的 Android 手機、Chrome，並安裝 Google Play Services for AR）。" };
  } catch (e) {
    return { supported: false, reason: "無法確認 AR 支援：" + (e.message || e) };
  }
}

/** 相機權限狀態：granted / prompt / denied / unknown（部分瀏覽器不提供查詢）。 */
export async function cameraPermission() {
  try { return (await navigator.permissions.query({ name: "camera" })).state; } catch { return "unknown"; }
}

const SIDES = [
  { key: "length", label: "長度", hint: ["把準心對準商品「長邊」底部的一端，點一下畫面", "移到長邊的另一端，再點一下"] },
  { key: "width", label: "寬度", hint: ["把準心對準商品「寬邊」底部的一端，點一下畫面", "移到寬邊的另一端，再點一下"] },
  { key: "height", label: "高度", hint: ["把準心對準商品底部旁的地面（或桌面），點一下畫面", "把準心往上移到商品最高處，數值穩定後點一下"] },
];
const ZH = { length: "長", width: "寬", height: "高" };
const LOST_LIMIT_MS = 10000;  // 追蹤中斷超過 10 秒視為測量失敗
const r3 = (p) => [p.x, p.y, p.z].map((v) => Math.round(v * 1000) / 1000);

/** 開始 AR 測量。使用者在 AR 畫面按「確認尺寸」後回傳
 *  { length, width, height（cm）, sides: { length: { method, points } … } }；使用者取消回傳 null；失敗丟出 ARError。 */
export async function measureWithAR() {
  if (!navigator.xr) throw new ARError("unsupported", "此瀏覽器不支援 WebXR AR");
  const overlay = document.createElement("div");
  overlay.className = "ar-overlay";
  overlay.innerHTML = `
    <svg class="ar-draw" id="ar-draw"></svg>
    <div class="hud">
      <div class="row between"><strong>手機 AR 測量</strong><span class="ar-prog" id="ar-prog"></span></div>
      <ol class="ar-steps">${SIDES.map((s) => `<li data-k="${s.key}"><span>${ZH[s.key]}</span><b>—</b></li>`).join("")}</ol>
      <div class="ar-hint" id="ar-hint">正在偵測地面…請慢慢左右移動手機</div>
      <div class="ar-live" id="ar-live"></div>
    </div>
    <div class="reticle" id="ar-ret"></div>
    <div class="bottom" id="ar-tools">
      <button type="button" class="btn ghost" id="ar-undo">重量這項</button>
      <button type="button" class="btn ghost" id="ar-restart">重新測量</button>
      <button type="button" class="btn danger" id="ar-cancel">取消</button>
    </div>
    <div class="ar-review" id="ar-review" hidden>
      <strong>測量結果</strong>
      <ul class="dims-list" id="ar-result"></ul>
      <p class="tiny">AR 測量為估算值，品管時工作人員會再實際測量。</p>
      <div class="row" style="gap:8px"><button type="button" class="btn ghost" id="ar-redo">重新測量</button>
        <button type="button" class="btn" id="ar-confirm">確認尺寸</button></div>
      <button type="button" class="btn ghost sm" id="ar-cancel2" style="margin-top:8px">取消</button>
    </div>`;
  document.body.appendChild(overlay);
  const $ = (s) => overlay.querySelector(s);
  // 點按 AR 畫面上的按鈕或面板時，不要同時觸發 AR 點選
  overlay.addEventListener("beforexrselect", (e) => { if (e.target.closest("button, .hud, .ar-review")) e.preventDefault(); });

  const canvas = document.createElement("canvas");
  const gl = canvas.getContext("webgl", { xrCompatible: true, alpha: true });
  let session;
  try {
    session = await navigator.xr.requestSession("immersive-ar", {
      requiredFeatures: ["hit-test", "dom-overlay"], domOverlay: { root: overlay },
    });
  } catch (e) {
    overlay.remove();
    if (e?.name === "NotAllowedError" || e?.name === "SecurityError") {
      throw new ARError("permission", "無法取得相機權限：請在瀏覽器的網站設定中允許相機，或改用手動輸入。");
    }
    if (e?.name === "NotSupportedError") throw new ARError("unsupported", "此裝置無法啟動 AR 測量（不支援 hit-test 或畫面疊加）。");
    throw new ARError("session_failed", "無法啟動 AR：" + (e?.message || e));
  }

  return new Promise((resolve, reject) => {
    const results = {};           // key → { cm, method, points }
    let step = 0, points = [], live = null, lastHit = null, lastRay = null, lastView = null, done = false;
    let lostSince = null, everTracked = false;

    const end = () => { done = true; session.end().catch(() => {}); overlay.remove(); };
    const finish = (val) => { if (!done) { end(); resolve(val); } };
    const fail = (code, msg) => { if (!done) { end(); reject(new ARError(code, msg)); } };

    const side = () => SIDES[step];
    const render = () => {
      overlay.querySelectorAll(".ar-steps li").forEach((li) => {
        const k = li.dataset.k;
        li.classList.toggle("on", side()?.key === k);
        li.classList.toggle("done", !!results[k]);
        li.querySelector("b").textContent = results[k] ? `${results[k].cm} cm` : "—";
      });
      if (step >= SIDES.length) {
        $("#ar-prog").textContent = "完成";
        $("#ar-hint").textContent = "三邊都量好了，請確認下方的測量結果";
        $("#ar-live").textContent = "";
        $("#ar-tools").hidden = true;
        $("#ar-ret").hidden = true;
        $("#ar-review").hidden = false;
        $("#ar-result").innerHTML = SIDES.map((s) => `<li>${ZH[s.key]}：<b>${results[s.key].cm} cm</b></li>`).join("");
        return;
      }
      $("#ar-prog").textContent = `步驟 ${step + 1} / ${SIDES.length}：${side().label}`;
      $("#ar-tools").hidden = false;
      $("#ar-ret").hidden = false;
      $("#ar-review").hidden = true;
      if (everTracked && !lostSince) $("#ar-hint").textContent = side().hint[points.length ? 1 : 0];
    };
    const restart = () => { Object.keys(results).forEach((k) => delete results[k]); step = 0; points = []; render(); };

    $("#ar-cancel").addEventListener("click", () => finish(null));
    $("#ar-cancel2").addEventListener("click", () => finish(null));
    $("#ar-undo").addEventListener("click", () => { points = []; delete results[side()?.key]; render(); });
    $("#ar-restart").addEventListener("click", restart);
    $("#ar-redo").addEventListener("click", restart);
    $("#ar-confirm").addEventListener("click", () => {
      const out = { sides: {} };
      for (const s of SIDES) {
        out[s.key] = results[s.key].cm;
        out.sides[s.key] = { method: results[s.key].method, points: results[s.key].points };
      }
      finish(out);
    });

    session.addEventListener("end", () => { if (!done) { done = true; overlay.remove(); reject(new ARError("session_failed", "AR 測量被中斷（可能切換了 App 或螢幕關閉），沒有儲存任何尺寸。")); } });

    session.addEventListener("select", () => {
      if (done || step >= SIDES.length) return;
      const s = side();
      if (s.key === "height" && points.length === 1) {  // 高度第二步：使用垂直射線的結果
        if (live == null) { $("#ar-hint").textContent = "還沒有對準商品最高處，請把準心往上移"; return; }
        save(s, live, "vertical-ray", [points[0], { x: points[0].x, y: points[0].y + live / 100, z: points[0].z }]);
        return;
      }
      if (!lastHit) { $("#ar-hint").textContent = "準心沒有對到表面（圓圈變綠才能點），請慢慢移動手機"; return; }
      points.push({ ...lastHit });
      if (points.length === 2) save(s, distanceCm(points[0], points[1]), "hit-test", points);
      else render();
    });

    function save(s, cm, method, pts) {
      if (!plausibleCm(cm)) {
        points = [];
        $("#ar-hint").textContent = `量到 ${cm} cm，不在合理範圍（0.5–500 cm），請重量${ZH[s.key]}`;
        return;
      }
      results[s.key] = { cm, method, points: pts.map(r3) };
      points = [];
      live = null;
      step++;
      render();
    }

    function draw(width, height) {
      const svg = $("#ar-draw");
      if (!lastView) { svg.innerHTML = ""; return; }
      const P = (p) => project(p, lastView.proj, lastView.view, width, height);
      const parts = [];
      const dot = (q) => q && parts.push(`<circle cx="${q.x}" cy="${q.y}" r="7" class="pt"/>`);
      const line = (a, b) => a && b && parts.push(`<line x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" class="ln"/>`);
      if (points.length === 1 && step < SIDES.length) {
        const a = P(points[0]);
        dot(a);
        if (side().key === "height") {
          if (live != null) line(a, P({ x: points[0].x, y: points[0].y + live / 100, z: points[0].z }));
        } else if (lastHit) line(a, P(lastHit));
      }
      svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
      svg.innerHTML = parts.join("");
    }

    (async () => {
      try {
        await gl.makeXRCompatible?.();
        session.updateRenderState({ baseLayer: new XRWebGLLayer(session, gl) });
        const refSpace = await session.requestReferenceSpace("local");
        const viewerSpace = await session.requestReferenceSpace("viewer");
        const hitSource = await session.requestHitTestSource({ space: viewerSpace });

        const onFrame = (t, frame) => {
          if (done) return;
          session.requestAnimationFrame(onFrame);
          const pose = frame.getViewerPose(refSpace);
          if (!pose || pose.emulatedPosition) {  // 追蹤中斷
            lastHit = null;
            lostSince = lostSince ?? t;
            $("#ar-hint").textContent = everTracked ? "追蹤中斷：請把手機對準有紋理的地面，慢慢移動" : "正在偵測地面…請慢慢左右移動手機";
            if (t - lostSince > LOST_LIMIT_MS) fail("tracking_lost", "無法追蹤手機位置（光線太暗或地面沒有紋理），沒有儲存任何尺寸。");
          } else {
            if (lostSince != null || !everTracked) { lostSince = null; everTracked = true; render(); }
            const v = pose.views[0];
            lastView = { proj: v.projectionMatrix, view: v.transform.inverse.matrix };
            lastRay = viewerRay(pose.transform.matrix);
            const hits = frame.getHitTestResults(hitSource);
            const p = hits.length ? hits[0].getPose(refSpace)?.transform.position : null;
            lastHit = p ? { x: p.x, y: p.y, z: p.z } : null;
          }
          $("#ar-ret").classList.toggle("hit", !!lastHit);
          // 即時數值
          let text = "";
          if (step < SIDES.length && points.length === 1) {
            if (side().key === "height") {
              live = lastRay ? verticalHeightCm(points[0], lastRay.origin, lastRay.dir) : null;
              text = live != null ? `高度 ${live} cm` : "請把準心往上對準商品最高處";
            } else if (lastHit) text = `${side().label} ${distanceCm(points[0], lastHit)} cm`;
          }
          $("#ar-live").textContent = text;
          const layer = session.renderState.baseLayer;
          gl.bindFramebuffer(gl.FRAMEBUFFER, layer.framebuffer);
          gl.clearColor(0, 0, 0, 0);
          gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
          draw(overlay.clientWidth || window.innerWidth, overlay.clientHeight || window.innerHeight);
        };
        render();
        session.requestAnimationFrame(onFrame);
      } catch (e) {
        fail("session_failed", "AR 初始化失敗：" + (e?.message || e));
      }
    })();
  });
}
