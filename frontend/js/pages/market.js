import { get } from "../api.js";
import { esc, icon, productCard } from "../ui.js";

const SIZE = { "": "尺寸", s: "小型（長寬高 ≤ 40cm）", m: "中型（≤ 70cm）", l: "大型（≤ 120cm）" };
const SIZE_MAX = { s: 40, m: 70, l: 120 };
const PRICE = { "": "價格", "0-100": "NT$ 100 以下", "100-500": "NT$ 100–500", "500-1000": "NT$ 500–1,000", "1000-": "NT$ 1,000 以上" };

export async function render(view, { query }) {
  const [cats, ov] = await Promise.all([get("/api/categories"), get("/api/overview")]);
  const f = {
    q: query.get("q") || "", category: query.get("category") || "", grade: "", type: "", price: "", size: "",
    status: "available", func: "", sort: "new",
  };
  const sel = (id, opts, val) => `<select class="chip-select ${val ? "on" : ""}" id="${id}" aria-label="${Object.values(opts)[0]}">
    ${Object.entries(opts).map(([k, v]) => `<option value="${k}" ${k === val ? "selected" : ""}>${esc(v)}</option>`).join("")}</select>`;

  view.innerHTML = `
    <h1 class="page-title">Marketplace<span class="en">在庫 ${ov.warehouse.in_stock} 件・可預訂 ${ov.warehouse.available} 件</span></h1>
    <form class="search" id="sf" role="search">${icon("search")}<input id="q" type="search" placeholder="Search for anything..." value="${esc(f.q)}" aria-label="搜尋商品"></form>
    <div class="chips" style="margin-top:12px" id="filters"></div>
    <div id="results" style="margin-top:12px"></div>`;

  const drawFilters = () => {
    view.querySelector("#filters").innerHTML =
      sel("f-cat", { "": "類別 Category", ...Object.fromEntries(cats.map((c) => [c.slug, c.name])) }, f.category) +
      sel("f-type", { "": "出售／捐贈", sell: "出售 Sell", donate: "免費 Donate" }, f.type) +
      sel("f-price", PRICE, f.price) +
      sel("f-grade", { "": "外觀等級 Condition", A: "A 級・近全新", B: "B 級・良好", C: "C 級・痕跡明顯" }, f.grade) +
      sel("f-size", SIZE, f.size) +
      sel("f-func", { "": "功能測試", passed: "測試通過", not_tested: "Not Tested" }, f.func) +
      sel("f-status", { available: "可預訂", "available,reserved": "含已預訂", "sold,picked_up": "已完成" }, f.status) +
      sel("f-sort", { new: "最新上架", price_asc: "價格低→高", price_desc: "價格高→低" }, f.sort);
    const bind = (id, key) => view.querySelector("#" + id).addEventListener("change", (e) => { f[key] = e.target.value; drawFilters(); load(); });
    bind("f-cat", "category"); bind("f-type", "type"); bind("f-price", "price"); bind("f-grade", "grade");
    bind("f-size", "size"); bind("f-func", "func"); bind("f-status", "status"); bind("f-sort", "sort");
  };

  let seq = 0;
  const load = async () => {
    const p = new URLSearchParams();
    if (f.q) p.set("q", f.q);
    if (f.category) p.set("category", f.category);
    if (f.type) p.set("listing_type", f.type);
    if (f.grade) p.set("grade", f.grade);
    if (f.func) p.set("function_test", f.func);
    p.set("status", f.status);
    p.set("sort", f.sort);
    if (f.price) { const [a, b] = f.price.split("-"); if (a) p.set("min_price", a); if (b) p.set("max_price", b); }
    if (f.size) { const m = SIZE_MAX[f.size]; p.set("max_length", m); p.set("max_width", m); p.set("max_height", m); }
    const my = ++seq;
    const res = view.querySelector("#results");
    res.innerHTML = `<div class="grid">${"<div class='skeleton' style='aspect-ratio:3/4'></div>".repeat(4)}</div>`;
    const items = await get("/api/items?" + p.toString());
    if (my !== seq) return;
    res.innerHTML = items.length
      ? `<p class="small muted" style="margin:0 0 8px">共 ${items.length} 件</p><div class="grid">${items.map(productCard).join("")}</div>`
      : `<div class="empty">${icon("search")}<p>沒有符合條件的商品，試試其他篩選條件。</p></div>`;
  };

  let t;
  view.querySelector("#q").addEventListener("input", (e) => { clearTimeout(t); t = setTimeout(() => { f.q = e.target.value.trim(); load(); }, 300); });
  view.querySelector("#sf").addEventListener("submit", (e) => { e.preventDefault(); f.q = view.querySelector("#q").value.trim(); load(); });
  drawFilters();
  await load();
}
