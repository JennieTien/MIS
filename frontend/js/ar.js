// AR 智慧測量（WebXR hit-test）。
// 支援的裝置（多為 Android Chrome + ARCore，需 HTTPS 或 localhost）可點兩點量測距離；
// 不支援時回傳 null，由頁面改用手動測量。絕不產生虛構的測量數值。

export async function arSupported() {
  return (await arDiagnose()).supported;
}

/** 檢查裝置支援情況並說明原因（實際查詢瀏覽器，不猜測）。 */
export async function arDiagnose() {
  if (!window.isSecureContext) return { supported: false, reason: "目前不是透過 HTTPS（或 localhost）開啟，瀏覽器不允許使用 AR 與相機。" };
  if (!navigator.xr) return { supported: false, reason: "此瀏覽器沒有 WebXR 功能（iPhone Safari、多數電腦瀏覽器目前都不支援）。" };
  try {
    if (await navigator.xr.isSessionSupported("immersive-ar")) return { supported: true, reason: "此裝置支援 WebXR AR。" };
    return { supported: false, reason: "此裝置不支援 AR 工作階段（需要 Android Chrome 並安裝 Google Play Services for AR）。" };
  } catch (e) {
    return { supported: false, reason: "無法確認 AR 支援：" + (e.message || e) };
  }
}

const STEPS = [
  { key: "length", label: "長度", hint: "請對準商品「長邊」的一端點擊，再點擊另一端" },
  { key: "width", label: "寬度", hint: "請對準商品「寬邊」的一端點擊，再點擊另一端" },
  { key: "height", label: "高度", hint: "先點擊商品底部所在的地面／桌面，再點擊商品最高處的表面" },
];

/** 開始 AR 測量。keys 可指定只量部分邊（例如 ["height"]）。
 *  成功回傳 {length?,width?,height?}（cm，為裝置實際 hit-test 量到的值），使用者取消回傳 null。 */
export async function measureWithAR(keys = ["length", "width", "height"]) {
  const steps = STEPS.filter((s) => keys.includes(s.key));
  const overlay = document.createElement("div");
  overlay.className = "ar-overlay";
  overlay.innerHTML = `<div class="hud"><strong id="ar-title">AR 測量</strong><div id="ar-hint" class="small"></div><div id="ar-val" class="small"></div></div>
    <div class="reticle" id="ar-ret"></div>
    <div class="bottom"><button class="btn ghost" id="ar-undo" style="background:#fff">重量這項</button><button class="btn danger" id="ar-cancel">取消</button></div>`;
  document.body.appendChild(overlay);

  const canvas = document.createElement("canvas");
  const gl = canvas.getContext("webgl", { xrCompatible: true, alpha: true });
  let session;
  try {
    session = await navigator.xr.requestSession("immersive-ar", {
      requiredFeatures: ["hit-test"], optionalFeatures: ["dom-overlay"], domOverlay: { root: overlay },
    });
  } catch (e) {
    overlay.remove();
    throw new Error("無法啟動 AR：" + (e.message || e));
  }

  return new Promise(async (resolve) => {
    const result = {};
    let step = 0, points = [], lastHit = null, done = false;
    const $ = (id) => overlay.querySelector(id);
    const update = () => {
      const s = steps[step];
      $("#ar-title").textContent = `AR 測量 ${step + 1}/${steps.length}：${s.label}`;
      $("#ar-hint").textContent = s.hint + (points.length ? "（已點第 1 點）" : "");
      $("#ar-val").textContent = Object.entries(result).map(([k, v]) => `${STEPS.find((x) => x.key === k).label} ${v} cm`).join("・");
    };
    const finish = (val) => {
      if (done) return;
      done = true;
      session.end().catch(() => {});
      overlay.remove();
      resolve(val);
    };
    $("#ar-cancel").addEventListener("click", () => finish(null));
    $("#ar-undo").addEventListener("click", () => { points = []; update(); });

    await gl.makeXRCompatible?.();
    session.updateRenderState({ baseLayer: new XRWebGLLayer(session, gl) });
    const refSpace = await session.requestReferenceSpace("local");
    const viewerSpace = await session.requestReferenceSpace("viewer");
    const hitSource = await session.requestHitTestSource({ space: viewerSpace });
    session.addEventListener("end", () => { if (!done) { done = true; overlay.remove(); resolve(null); } });

    session.addEventListener("select", () => {
      if (!lastHit) return;
      points.push({ ...lastHit });
      if (points.length === 2) {
        const [a, b] = points;
        const key = steps[step].key;
        const meters = key === "height" ? Math.abs(b.y - a.y) : Math.hypot(b.x - a.x, b.y - a.y, b.z - a.z);
        result[key] = Math.round(meters * 1000) / 10; // cm，小數一位
        points = [];
        step++;
        if (step >= steps.length) { finish(result); return; }
      }
      update();
    });

    const onFrame = (_t, frame) => {
      if (done) return;
      session.requestAnimationFrame(onFrame);
      const hits = frame.getHitTestResults(hitSource);
      if (hits.length) {
        const p = hits[0].getPose(refSpace).transform.position;
        lastHit = { x: p.x, y: p.y, z: p.z };
        $("#ar-ret").classList.add("hit");
      } else {
        lastHit = null;
        $("#ar-ret").classList.remove("hit");
      }
      const layer = session.renderState.baseLayer;
      gl.bindFramebuffer(gl.FRAMEBUFFER, layer.framebuffer);
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    };
    update();
    session.requestAnimationFrame(onFrame);
  });
}
