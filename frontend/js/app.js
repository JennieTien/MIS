import { get, session } from "./api.js";
import { esc, icon, toast } from "./ui.js";

// 路由表：path pattern → { load: 動態載入頁面, auth: 需登入, roles: 需具備任一角色 }
const ROUTES = [
  ["", { load: () => import("./pages/market.js") }],
  ["login", { load: () => import("./pages/login.js") }],
  ["market", { load: () => import("./pages/market.js") }],
  ["item/:id", { load: () => import("./pages/item.js") }],
  ["openday", { load: () => import("./pages/openday.js") }],
  ["donate", { load: () => import("./pages/donate.js") }],
  ["transactions", { load: () => import("./pages/transactions.js"), auth: true }],
  ["sell", { load: () => import("./pages/sell.js"), auth: true, roles: ["seller"] }],
  ["sell/:id", { load: () => import("./pages/sell.js"), auth: true, roles: ["seller"] }],
  ["measure/:id", { load: () => import("./pages/measure.js"), auth: true, roles: ["seller"] }],  // 手機相機測量（參考物拍照）
  ["seller", { load: () => import("./pages/seller.js"), auth: true, roles: ["seller"] }],
  ["listing/:id", { load: () => import("./pages/listing.js"), auth: true, roles: ["seller"] }],
  ["storage/:id", { load: () => import("./pages/listing.js"), auth: true, roles: ["seller"] }],  // 舊連結
  ["checkin", { load: () => import("./pages/checkin.js"), auth: true, roles: ["staff"] }],
  ["buyer", { load: () => import("./pages/buyer.js"), auth: true, roles: ["buyer"] }],
  ["reserve/:id", { load: () => import("./pages/reserve.js"), auth: true, roles: ["buyer"] }],
  ["pickup/:id", { load: () => import("./pages/pickup.js"), auth: true, roles: ["buyer"] }],
  ["pickup/:id/done", { load: () => import("./pages/pickup.js"), auth: true, roles: ["buyer"] }],  // 剛送出預訂
  ["staff", { load: () => import("./pages/staff.js"), auth: true, roles: ["staff"] }],
  ["admin", { load: () => import("./pages/admin.js"), auth: true, roles: ["admin"] }],
  ["me", { load: () => import("./pages/me.js"), auth: true }],
  ["notifications", { load: () => import("./pages/notifications.js"), auth: true }],
  // 商品審核後台：獨立的審核帳號（伺服器端 Cookie Session），與政大信箱登入無關。
  // 頁面會先向後端確認審核 Session，未登入就導向 review/login；真正的權限檢查在後端。
  ["review/login", { load: () => import("./pages/review.js").then((m) => ({ render: m.renderLogin })) }],
  ["review/item/:id", { load: () => import("./pages/review.js").then((m) => ({ render: m.renderDetail })) }],
  ["review", { load: () => import("./pages/review.js") }],
  ["review/:tab", { load: () => import("./pages/review.js") }],
];

export const hasRole = (role) => {
  const r = session.user?.roles || [];
  return r.includes("admin") || r.includes(role);
};

export function navigate(path) {
  if (location.hash === "#/" + path) render();
  else location.hash = "#/" + path;
}

function match(path) {
  const parts = path.split("/").filter(Boolean);
  for (const [pattern, route] of ROUTES) {
    const pp = pattern.split("/").filter(Boolean);
    if (pp.length !== parts.length) continue;
    const params = {};
    if (pp.every((p, i) => (p.startsWith(":") ? ((params[p.slice(1)] = decodeURIComponent(parts[i])), true) : p === parts[i])))
      return { route, params };
  }
  return null;
}

function tabs() {
  const u = session.user;
  const t = [["market", "shop", "Marketplace", "\u5546\u54c1\u5e02\u96c6"]];
  const own = u?.roles || [];
  if (own.includes("staff") || own.includes("admin")) {
    // 工作人員／管理員：手機底部只放後台入口（買賣功能仍可從「我的」進入）
    t.push(["staff", "staff", "Staff", "工作"]);
    if (own.includes("admin")) t.push(["admin", "admin", "Admin", "管理"]);
  } else {
    if (!u || hasRole("seller")) t.push(["sell", "plus", "Upload", "上架"]);
    if (!u || hasRole("buyer")) t.push(["buyer", "ticket", "Reserved", "預訂"]);
  }
  t.push([u ? "me" : "login", "user", "Me", "我的"]);
  return t;
}

// 審核後台只顯示審核相關的導覽，不出現上架、預訂等買賣功能
const REVIEW_NAV = [["review/overview", "info", "Overview", "總覽"], ["review/pending", "box", "Pending", "待審核"],
  ["review/messages", "bell", "Messages", "私訊"], ["review/history", "clock", "History", "紀錄"]];

function renderNav(path) {
  const root = path.split("/")[0] || "market";
  if (root === "review") {
    const cur = "review/" + (path.split("/")[1] || "overview");
    document.getElementById("tabbar").innerHTML = REVIEW_NAV.map(([p, ic, en, zh]) =>
      `<a href="#/${p}" class="${cur === p ? "active" : ""}" aria-label="${zh}">${icon(ic)}<span>${en}</span></a>`).join("");
    document.getElementById("topnav").innerHTML = `<span class="small muted" style="align-self:center">Reviewer Console</span>` +
      REVIEW_NAV.map(([p, , en]) => `<a href="#/${p}" class="${cur === p ? "active" : ""}">${en}</a>`).join("") +
      `<a href="#/market">回到 Marketplace</a>`;
    return;
  }
  const alias = { item: "market", reserve: "buyer", pickup: "buyer", storage: "seller", listing: "seller", measure: "sell", checkin: "staff", seller: "me", notifications: "me", login: "login",
    openday: "market", donate: "market", transactions: "me" };
  const active = alias[root] ?? root;
  const tb = tabs();
  document.getElementById("tabbar").innerHTML = tb.map(([p, ic, en, zh]) =>
    `<a href="#/${p}" class="${active === p ? "active" : ""}" aria-label="${zh}">${icon(ic)}<span>${en}</span></a>`).join("");
  const u = session.user;
  const top = [["market", "Marketplace"], ["openday", "Open Day"], ["donate", "免費捐贈"]];
  if (!u || hasRole("seller")) top.push(["sell", "我要上架"], ["seller", "我的上架"]);
  if (!u || hasRole("buyer")) top.push(["buyer", "我的預訂"]);
  if (u && hasRole("staff")) top.push(["staff", "Staff"]);
  if (u && hasRole("admin")) top.push(["admin", "Admin"]);
  top.push(u ? ["me", esc(u.name)] : ["login", "登入"]);
  document.getElementById("topnav").innerHTML = top.map(([p, l]) =>
    `<a href="#/${p}" class="${(p === root || (p === "me" && active === "me" && root !== "seller")) ? "active" : ""}">${l}</a>`).join("");
}

let cleanup = null;
let renderSeq = 0;

async function render() {
  const path = (location.hash || "#/").replace(/^#\/?/, "").split("?")[0];
  const seq = ++renderSeq;
  const view = document.getElementById("view");
  if (typeof cleanup === "function") { try { cleanup(); } catch {} }
  cleanup = null;
  document.getElementById("modal-root").innerHTML = "";
  const m = match(path);
  renderNav(path);
  if (!m) { view.className = "view"; view.innerHTML = `<div class="empty"><h2>找不到頁面</h2><p><a href="#/">回首頁</a></p></div>`; return; }
  const { route, params } = m;
  if (route.auth && !session.user) {
    sessionStorageSet("dx_next", path);
    location.hash = "#/login";
    return;
  }
  if (route.roles && !route.roles.some(hasRole)) {
    view.className = "view narrow";
    view.innerHTML = `<div class="empty">${icon("lock")}<h2>沒有權限</h2><p>此頁面需要 ${route.roles.join(" / ")} 權限。</p><a class="btn" href="#/">回首頁</a></div>`;
    return;
  }
  view.className = "view";
  view.innerHTML = `<div class="skeleton" style="height:180px"></div>`;
  try {
    const mod = await route.load();
    if (seq !== renderSeq) return;
    const params2 = { ...params, query: new URLSearchParams((location.hash.split("?")[1]) || "") };
    cleanup = await mod.render(view, params2);
    if (seq === renderSeq) { view.focus({ preventScroll: true }); window.scrollTo(0, 0); }
  } catch (e) {
    if (seq !== renderSeq) return;
    console.error(e);
    if (e.status === 401) { location.hash = "#/login"; return; }
    view.innerHTML = `<div class="empty">${icon("info")}<h2>無法載入</h2><p>${esc(e.message || e)}</p><a class="btn ghost" href="#/">回首頁</a></div>`;
  }
}

function sessionStorageSet(k, v) { try { sessionStorage.setItem(k, v); } catch {} }
export function takeNext() {
  try { const v = sessionStorage.getItem("dx_next"); sessionStorage.removeItem("dx_next"); return v; } catch { return null; }
}

export async function refreshUser() {
  if (!session.token) { session.user = null; return null; }
  try { session.user = await get("/api/auth/me"); }
  catch { session.user = null; session.token = null; }
  return session.user;
}

window.addEventListener("hashchange", render);
window.addEventListener("unhandledrejection", (e) => { if (e.reason?.message) toast(e.reason.message, true); });

(async () => {
  await refreshUser();
  render();
})();
