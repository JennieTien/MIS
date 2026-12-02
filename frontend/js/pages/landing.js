import { get, session } from "../api.js";
import { countdownHTML, esc, fmtDate, icon, productCard } from "../ui.js";

export async function render(view) {
  const [ov, items] = await Promise.all([get("/api/overview"), get("/api/items?sort=new")]);
  const u = session.user;
  view.innerHTML = `
    <section class="hero">
      <h1>NCCU</h1>
      <div class="sub">宿續 Dorm Exchange<br>Secondhand Dorm Essentials Marketplace</div>
      <p class="lead">政大住宿生專屬的宿舍二手物循環平台。退宿前上架、地下室統一保管，開學 Open Day 現場驗收取貨。</p>
    </section>

    <div class="countdowns">
      <div class="countdown-card"><div class="k">距離退宿</div><div class="v">${countdownHTML(ov.move_out_date)}</div><div class="d">${fmtDate(ov.move_out_date?.slice(0, 10))}</div></div>
      <div class="countdown-card"><div class="k">距離開學入宿</div><div class="v">${countdownHTML(ov.semester_start_date)}</div><div class="d">${fmtDate(ov.semester_start_date?.slice(0, 10))}</div></div>
      <div class="countdown-card"><div class="k">目前倉庫在庫</div><div class="v">${ov.warehouse.in_stock}<small>件</small></div><div class="d">可預訂 ${ov.warehouse.available} 件・已預訂 ${ov.warehouse.reserved} 件</div></div>
    </div>

    <div class="cta-row">
      <a class="btn lg" href="#/sell">${icon("plus")} 我要上架</a>
      <a class="btn lg slate" href="#/market">${icon("shop")} 逛 Marketplace</a>
    </div>

    <div class="section-head"><h2>推薦商品 Recommended Items</h2><a href="#/market">More ›</a></div>
    ${items.length ? `<div class="grid">${items.slice(0, 8).map(productCard).join("")}</div>` : `<div class="empty">${icon("box")}<p>倉庫目前還沒有上架商品</p></div>`}

    <div class="section-head"><h2>怎麼運作？</h2></div>
    <div class="steps">
      <div class="card">
        <div class="card-title serif" style="font-size:18px;color:var(--primary-ink)">賣家・退宿前</div>
        <ol class="step-list">
          <li><div><strong>AI 輔助上架</strong><div class="small muted">拍照、AR 量尺寸、點選問答，自動產生商品描述</div></div></li>
          <li><div><strong>預約地下室入庫</strong><div class="small muted">退宿週 週一至週五 12:00–13:00，憑 QR Code 投遞</div></div></li>
          <li><div><strong>工作人員品管</strong><div class="small muted">核對照片、實測尺寸與電器功能</div></div></li>
          <li><div><strong>正式上架</strong><div class="small muted">通過品管後才會出現在 Marketplace</div></div></li>
        </ol>
      </div>
      <div class="card">
        <div class="card-title serif" style="font-size:18px;color:var(--primary-ink)">買家・暑假到開學</div>
        <ol class="step-list">
          <li><div><strong>瀏覽商品</strong><div class="small muted">依類別、尺寸、外觀等級、價格篩選</div></div></li>
          <li><div><strong>線上預訂 Reserve Online</strong><div class="small muted">商品立即鎖定，每人同時最多 ${ov.reservation_limit} 件</div></div></li>
          <li><div><strong>預約 Open Day 時段</strong><div class="small muted">${esc(ov.open_day.name || "Open Day")}・${esc(ov.open_day.location || "")}</div></div></li>
          <li><div><strong>現場驗收取貨</strong><div class="small muted">出示 QR Code，驗收後確認收貨</div></div></li>
        </ol>
      </div>
    </div>
    <p class="notice" style="margin-top:16px">本平台不提供買賣雙方自行面交。所有商品統一由地下室倉庫保管，並於開學 Open Day 取貨。</p>
    ${u ? "" : `<p class="center" style="margin-top:18px"><a class="btn ghost" href="#/login">使用政大信箱登入</a></p>`}
  `;
}
