// 測試用的模擬 WebXR 裝置（只在 qa/ui_qa.py 中以 add_init_script 注入，正式網站不會載入）。
// 用途：在沒有 AR 手機的環境中，讓 frontend/js/ar.js 的真實程式碼跑完整個測量流程。
// 模擬裝置提供手機位置與 hit-test 結果；距離與高度仍由 ar.js / measure_math.js 計算。
// window.__XR_MODE__：
//   "none"      → 瀏覽器沒有 WebXR
//   "no-ar"     → 有 WebXR，但裝置不支援 immersive-ar
//   "deny"      → 支援 AR，但使用者拒絕相機權限（requestSession 回傳 NotAllowedError）
//   "device"    → 支援 AR 的裝置，可由測試控制 hit-test 點與手機位置
(() => {
  const mode = window.__XR_MODE__ || "device";
  if (mode === "none") { Object.defineProperty(navigator, "xr", { value: undefined, configurable: true }); return; }

  const lookAt = (o, t) => {
    let f = [t[0] - o[0], t[1] - o[1], t[2] - o[2]];
    const n = Math.hypot(...f); f = f.map((v) => v / n);
    let r = [f[1] * 0 - f[2] * 1, f[2] * 0 - f[0] * 0, f[0] * 1 - f[1] * 0];
    const rn = Math.hypot(...r) || 1; r = r.map((v) => v / rn);
    const u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]];
    return [...r, 0, ...u, 0, -f[0], -f[1], -f[2], 0, ...o, 1];
  };
  const invertRigid = (m) => {  // 旋轉＋平移矩陣的反矩陣
    const R = [m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10]];
    const t = [m[12], m[13], m[14]];
    const RT = [R[0], R[3], R[6], R[1], R[4], R[7], R[2], R[5], R[8]];
    const ti = [-(RT[0] * t[0] + RT[3] * t[1] + RT[6] * t[2]), -(RT[1] * t[0] + RT[4] * t[1] + RT[7] * t[2]), -(RT[2] * t[0] + RT[5] * t[1] + RT[8] * t[2])];
    return [RT[0], RT[1], RT[2], 0, RT[3], RT[4], RT[5], 0, RT[6], RT[7], RT[8], 0, ...ti, 1];
  };
  const PROJ = [1.6, 0, 0, 0, 0, 0.9, 0, 0, 0, 0, -1.0002, -1, 0, 0, -0.02, 0];

  const state = window.__xr = {
    hit: null, viewer: lookAt([0, 1.2, 0], [0, 0, -1]), tracking: true, session: null, started: 0,
    lookAt(o, t) { this.viewer = lookAt(o, t); },
    select() { this.session?._emit("select"); },
    interrupt() { this.session?.end(); },  // 模擬切換 App 造成 AR 中斷
  };

  class FakeSession {
    constructor() { this.handlers = {}; this.renderState = { baseLayer: null }; this.ended = false; }
    addEventListener(t, fn) { (this.handlers[t] ||= []).push(fn); }
    _emit(t) { (this.handlers[t] || []).forEach((fn) => fn({ type: t })); }
    updateRenderState(s) { Object.assign(this.renderState, s); }
    async requestReferenceSpace(type) { return { type }; }
    async requestHitTestSource() { return {}; }
    requestAnimationFrame(cb) {
      setTimeout(() => {
        if (this.ended) return;
        const frame = {
          getViewerPose: () => state.tracking ? {
            emulatedPosition: false, transform: { matrix: state.viewer },
            views: [{ projectionMatrix: PROJ, transform: { inverse: { matrix: invertRigid(state.viewer) } } }],
          } : null,
          getHitTestResults: () => state.hit ? [{ getPose: () => ({ transform: { position: { ...state.hit } } }) }] : [],
        };
        cb(performance.now(), frame);
      }, 16);
    }
    async end() { if (this.ended) return; this.ended = true; state.session = null; this._emit("end"); }
  }

  window.XRWebGLLayer = class { constructor() { this.framebuffer = null; } };
  const realGetContext = HTMLCanvasElement.prototype.getContext;
  HTMLCanvasElement.prototype.getContext = function (type, opts) {
    if (type === "webgl" && opts?.xrCompatible) {
      return { makeXRCompatible: async () => {}, bindFramebuffer() {}, clearColor() {}, clear() {}, FRAMEBUFFER: 0, COLOR_BUFFER_BIT: 0, DEPTH_BUFFER_BIT: 0 };
    }
    return realGetContext.call(this, type, opts);
  };
  Object.defineProperty(navigator, "xr", {
    configurable: true,
    value: {
      isSessionSupported: async (m) => m === "immersive-ar" && mode !== "no-ar",
      requestSession: async (m, opts) => {
        if (mode === "deny") throw new DOMException("Permission denied", "NotAllowedError");
        if (!opts?.requiredFeatures?.includes("hit-test")) throw new DOMException("hit-test required", "NotSupportedError");
        state.session = new FakeSession();
        state.started++;
        return state.session;
      },
    },
  });
})();
