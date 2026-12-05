// 相機掃描：優先使用瀏覽器內建 BarcodeDetector，不支援時（iPhone Safari、Windows Edge 等）使用本機的 jsQR。
// 先準備好解碼器再開相機：解碼器載入失敗時不會留下開著的相機。
export async function startScanner(video, onCode) {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error("此瀏覽器不支援相機，請手動輸入");
  const native = "BarcodeDetector" in window;
  if (!native) await loadJsQR();
  const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
  video.srcObject = stream;
  await video.play();
  let detect;
  if (native) {
    const bd = new BarcodeDetector({ formats: ["qr_code"] });
    detect = async () => (await bd.detect(video))[0]?.rawValue;
  } else {
    const c = document.createElement("canvas");
    const ctx = c.getContext("2d", { willReadFrequently: true });
    detect = async () => {
      c.width = video.videoWidth; c.height = video.videoHeight;
      if (!c.width) return null;
      ctx.drawImage(video, 0, 0);
      return window.jsQR(ctx.getImageData(0, 0, c.width, c.height).data, c.width, c.height)?.data;
    };
  }
  let alive = true;
  const loop = async () => {
    if (!alive) return;
    try { const v = await detect(); if (v) { onCode(v); return; } } catch {}
    setTimeout(loop, 250);
  };
  loop();
  return () => { alive = false; stream.getTracks().forEach((t) => t.stop()); };
}

function loadJsQR() {
  if (window.jsQR) return Promise.resolve();
  return new Promise((res, rej) => {
    const s = document.createElement("script");
    s.src = "/js/vendor/jsQR.js";  // jsQR 1.4.0（Apache-2.0），隨專案提供，不依賴外部 CDN；Open Day 現場網路不穩也能掃描
    s.onload = res;
    s.onerror = () => rej(new Error("無法載入掃描元件，請手動輸入"));
    document.head.appendChild(s);
  });
}
