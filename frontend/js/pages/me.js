import { get, patch, post, session } from "../api.js";
import { hasRole, navigate, refreshUser } from "../app.js";
import { datesStrip, esc, icon, modal, run, toast } from "../ui.js";

const ROLE_LABEL = { buyer: "Buyer 買家", seller: "Seller 賣家", staff: "Staff 工作人員", admin: "Admin 管理員" };

export async function render(view) {
  view.className = "view narrow";
  const u = session.user;
  const ov = await get("/api/overview");
  const item = (href, ic, t, d, cls = "") => `<li><a href="${href}">${icon(ic, "ic " + cls)}<div><div class="t">${t}</div><div class="d">${d}</div></div>${icon("chevR", "chev")}</a></li>`;
  view.innerHTML = `
    <div class="profile">
      <div class="avatar">${icon("avatar")}</div>
      <div class="grow">
        <div class="row"><span class="nm">${esc(u.name)}</span><button class="back" id="edit" aria-label="編輯個人資料" style="padding:0">${icon("edit").replace("<svg", '<svg style="width:15px;height:15px"')}</button></div>
        <div class="small muted">E-mail：${esc(u.email)}</div>
        <div class="small muted">宿舍：${esc(u.dorm_area || "未設定")}</div>
        <div class="badges" style="margin-top:6px">${u.roles.map((r) => `<span class="badge">${ROLE_LABEL[r] || r}</span>`).join("")}</div>
      </div>
    </div>
    ${datesStrip(ov)}
    <ul class="menu">
      ${hasRole("seller") ? item("#/seller", "box", "My Listings", "我的上架・入庫 QR Code 與品管結果") : ""}
      ${hasRole("buyer") ? item("#/buyer", "bag", "My Reservations", "我的預訂・Open Day 取貨 QR Code") : ""}
      ${item("#/transactions", "ticket", "Transactions", "交易紀錄・模擬付款與捐贈領取")}
      ${item("#/openday", "clock", "Open Day", "活動日期、地點與取貨時段")}
      ${item("#/notifications", "bell", "Notifications", "預約、品管、取貨與系統通知")}
      ${hasRole("staff") ? item("#/staff", "staff", "Staff Dashboard", "入庫報到・品管・Open Day 取貨核銷") : ""}
      ${hasRole("admin") ? item("#/admin", "admin", "Admin Dashboard", "日期、時段、儲位、權限與訂單管理") : ""}
      <li><button id="logout">${icon("logout", "ic")}<div><div class="t">Log out</div><div class="d">登出</div></div></button></li>
    </ul>`;

  view.querySelector("#logout").addEventListener("click", async () => {
    try { await post("/api/auth/logout"); } catch {}
    session.token = null; session.user = null;
    toast("已登出");
    navigate("");
  });
  view.querySelector("#edit").addEventListener("click", () => {
    modal(`<h3>編輯個人資料</h3>
      <div class="stack"><div class="field"><label for="nm">暱稱</label><input id="nm" class="input" maxlength="50" value="${esc(u.name)}"></div>
      <div class="field"><label for="da">宿舍位置</label><select id="da" class="select"><option value="">未設定</option>
        ${["山上", "山下"].map((a) => `<option ${a === u.dorm_area ? "selected" : ""}>${a}</option>`).join("")}</select></div>
      <div class="row" style="justify-content:flex-end"><button class="btn ghost" data-close>取消</button><button class="btn" id="sv">儲存</button></div></div>`,
      (m, close) => m.querySelector("#sv").addEventListener("click", (e) => run(e.currentTarget, async () => {
        await patch("/api/auth/me", { name: m.querySelector("#nm").value, dorm_area: m.querySelector("#da").value });
        await refreshUser();
        close();
        render(view);
      })));
  });
}
