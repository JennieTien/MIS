import { get, post } from "../api.js";
import { startScanner } from "../scanner.js";
import { esc, fmtDateTime, icon, thumb } from "../ui.js";

// 倉庫入口報到機（#/checkin）：以工作人員帳號登入的平板／電腦，賣家在此掃描入庫 QR Code。
// 驗證成功才會要求閘門開啟；目前閘門為 Mock Gate Demo，只在畫面上模擬，未控制任何實體設備。
export async function render(view) {
  view.className = "view narrow";
  const gate = await get("/api/warehouse/gate");
  let stopCam = null, timer = null, busy = false;

  view.innerHTML = `
    <a class="back" href="#/staff">${icon("chevL")} Staff Dashboard</a>
    <h1 class="page-title">Warehouse Check-in<span class="en">倉庫入庫報到・閘門 ${esc(gate.gate_id)}</span></h1>
    ${gate.is_mock ? `<div class="notice warn small" id="mock-banner"><strong>Mock Gate Demo</strong>：此閘門為模擬展示，畫面上的「閘門開啟」不會控制任何實體閘門。
      實體閘門設備尚未串接。</div>`
      : `<div class="notice small">閘門控制器：${esc(gate.label || gate.controller)}</div>`}
    <div class="gate ${"closed"}" id="gate" aria-live="polite">
      <div class="gate-door l"></div><div class="gate-door r"></div>
      <div class="gate-label" id="gate-label">閘門關閉・請掃描入庫 QR Code</div>
    </div>
    <div class="card stack" style="margin-top:14px">
      <div id="cam-box"><div class="scanner"><video id="vid" playsinline muted></video><div class="frame"></div></div></div>
      <div class="row wrap"><button class="btn" id="cam">${icon("camera")} 開啟相機掃描</button>
        <span class="small muted">或手動輸入 QR Code 內容</span></div>
      <form id="mf" class="row"><input id="code" class="input grow" placeholder="DX1:checkin:xxxx" autocomplete="off"><button class="btn" type="submit">報到</button></form>
    </div>
    <div id="result" style="margin-top:14px"></div>
    <p class="tiny muted" style="margin-top:12px">掃描成功代表「已到場報到」，商品要交給工作人員確認放入儲位後才算正式入庫。同一張 QR Code 只能報到一次；每次掃描（成功或失敗）都會記錄。</p>`;

  const $ = (s) => view.querySelector(s);
  const setGate = (state, text) => {
    $("#gate").className = `gate ${state}`;
    $("#gate-label").textContent = text;
  };

  const startCam = async () => {
    stop();
    try {
      $("#cam-box").classList.remove("hidden");
      stopCam = await startScanner($("#vid"), (code) => { stop(); submit(code); });
    } catch (err) {
      $("#cam-box").classList.add("hidden");
      $("#result").innerHTML = `<div class="notice warn small">${esc(err.message || "無法開啟相機")}，請手動輸入。</div>`;
    }
  };
  const stop = () => { if (stopCam) { stopCam(); stopCam = null; } };

  async function submit(code) {
    if (!code || busy) return;
    busy = true;
    clearTimeout(timer);
    const box = $("#result");
    try {
      const r = await post("/api/warehouse/scan", { code });
      const it = r.record.item;
      setGate(r.gate.opened ? "open" : "closed",
        r.gate.opened ? (r.gate.is_mock ? "閘門已開啟（模擬）" : "閘門已開啟") : "驗證成功，但閘門未開啟：請工作人員手動放行");
      box.innerHTML = `<div class="card stack checkin-ok">
        <div class="row" style="gap:10px"><div class="success-mark" style="margin:0;width:48px;height:48px">${icon("check")}</div>
          <div><strong style="font-size:18px">報到成功</strong><div class="small muted">${fmtDateTime(r.record.scanned_at)}・Listing #${it.id}</div></div></div>
        <div class="lrow" style="box-shadow:none;border:1px solid var(--line)"><div class="pic">${thumb(it)}</div>
          <div class="grow"><div class="ttl">${esc(it.title)}</div><div class="sub">${esc(it.category || "")}・賣家 ${esc(it.seller)}</div></div></div>
        <div class="notice small">請把商品交給工作人員，確認放入儲位後才算完成入庫。</div>
        ${r.gate.is_mock ? `<div class="tiny muted">${esc(r.gate.message)}</div>` : ""}</div>`;
    } catch (e) {
      setGate("denied", "驗證失敗・閘門未開啟");
      box.innerHTML = `<div class="notice warn"><strong>驗證失敗</strong>：${esc(e.message)}<div class="small">閘門不會開啟，商品狀態沒有改變。</div></div>`;
    } finally {
      busy = false;
      $("#code").value = "";
      // 幾秒後關閉閘門並繼續掃描下一位
      timer = setTimeout(() => {
        setGate("closed", "閘門關閉・請掃描入庫 QR Code");
        if (view.isConnected && !stopCam && $("#cam-box") && !$("#cam-box").classList.contains("hidden")) startCam();
      }, 5000);
    }
  }

  $("#mf").addEventListener("submit", (e) => { e.preventDefault(); submit($("#code").value.trim()); });
  $("#cam").addEventListener("click", startCam);
  $("#cam-box").classList.add("hidden");
  return () => { stop(); clearTimeout(timer); };
}
