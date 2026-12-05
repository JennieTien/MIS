# 第三方檔案（隨專案提供，不依賴外部 CDN）

| 檔案 | 版本 | 來源 | 授權 | 用途 |
|---|---|---|---|---|
| `jsQR.js` | 1.4.0 | https://github.com/cozmo/jsQR | Apache-2.0 | 相機掃描 QR Code（瀏覽器沒有 BarcodeDetector 時） |
| `opencv.js` | 4.10.0 | https://docs.opencv.org/4.10.0/opencv.js（OpenCV 官方建置） | Apache-2.0（OpenCV 4.5 起） | 拍照測量：辨識參考物（校正標記、A4 紙、卡片）的四個角 |

`opencv.js` 約 10 MB（WebAssembly 已內嵌），只有打開拍照測量時才載入。
SHA-256：`e9aa95159522347410aba2321a72b19a71764de737b29030a341439ab60ea724`
