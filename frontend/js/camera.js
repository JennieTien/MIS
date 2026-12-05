// 相機可用性檢查（測量頁使用）。上架頁的「智慧相機」已移除（2026-12-05），改為一般上傳或直接拍照。

/** 檢查瀏覽器能否開相機，並說明原因（實際查詢，不猜測）。 */
export function cameraDiagnose() {
  if (!window.isSecureContext) return { supported: false, reason: "目前不是透過 HTTPS（或 localhost）開啟，瀏覽器不允許使用相機。" };
  if (!navigator.mediaDevices?.getUserMedia) return { supported: false, reason: "此瀏覽器不支援在網頁中開啟相機。" };
  return { supported: true, reason: "" };
}
