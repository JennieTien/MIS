// Donation Area：所有免費捐贈的商品（NT$0、不需付款），以及捐贈方式說明。
import { get, session } from "../api.js";
import { hasRole } from "../app.js";
import { esc, icon, productCard } from "../ui.js";

export async function render(view) {
  view.className = "view";
  const [items, ev] = await Promise.all([get("/api/items?listing_type=donate&sort=new"), get("/api/openday")]);
  view.innerHTML = `
    <h1 class="page-title">Donation Area<span class="en">免費捐贈區</span></h1>
    <p class="muted" style="margin-top:-4px">學長姐留下、經工作人員品管通過的免費物品。預訂方式與一般商品相同，<strong>不需付款</strong>；
      Open Day 當天出示取貨 QR Code 領取即可。</p>

    <div class="stat-grid" style="margin:14px 0">
      <div class="stat"><div class="n">${items.length}</div><div class="l">目前可領取</div></div>
      <div class="stat"><div class="n">${ev.reservation_limit}</div><div class="l">每人同時預訂上限（含捐贈）</div></div>
    </div>

    ${items.length ? `<div class="grid">${items.map((it) => productCard(it)).join("")}</div>`
      : `<div class="empty">${icon("gift")}<p>目前沒有可領取的捐贈物品，之後有新物品入庫會出現在這裡。</p><a class="btn ghost" href="#/market">逛 Marketplace</a></div>`}

    <div class="section-head"><h2>想捐贈物品？</h2></div>
    <ol class="steps">
      <li><div class="n">1</div><div><strong>上架時選「免費捐贈 Donate」</strong><div class="small muted">拍照、填寫物品狀況，價格固定為 NT$0</div></div></li>
      <li><div class="n">2</div><div><strong>帶著入庫 QR Code 到倉庫報到</strong><div class="small muted">上架後自動產生 QR Code，不需預約時段；工作人員確認放入儲位並品管後開放領取</div></div></li>
      <li><div class="n">3</div><div><strong>開學 Open Day 由學弟妹領取</strong><div class="small muted">領取後你會收到通知</div></div></li>
    </ol>
    <p class="small muted">品管未通過、不適合出售的物品，工作人員也可能建議改為捐贈或環保回收。</p>
    ${session.user && hasRole("seller") ? `<a class="btn block" href="#/sell" style="margin-top:12px">我要捐贈物品</a>`
      : !session.user ? `<a class="btn block ghost" href="#/login" style="margin-top:12px">登入後捐贈</a>` : ""}
    <p class="tiny muted" style="margin-top:12px">Open Day：${esc(ev.name)}・${esc(ev.location || "")}　<a href="#/openday">活動資訊 ›</a></p>`;
}
