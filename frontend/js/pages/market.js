import { get } from "../api.js";
import { FUNC_LABEL, GRADE_LABEL, SECTION_LABEL, dims, esc, icon, modal, price, productCard, statusBadge, thumb, toast } from "../ui.js";

const SIZE = { "": "尺寸", s: "小型（長寬高 ≤ 40cm）", m: "中型（≤ 70cm）", l: "大型（≤ 120cm）", custom: "自訂長寬高上限…" };
const SIZE_MAX = { s: 40, m: 70, l: 120 };
const PRICE = { "": "價格", free: "免費 Free / Donation", "0-100": "NT$ 100 以下", "100-500": "NT$ 100–500", "500-1000": "NT$ 500–1,000", "1000-": "NT$ 1,000 以上" };
const COMPARE_MAX = 3;
const COMPARE_KEY = "dx_compare";

// 比較清單存在 sessionStorage（存商品快照），換篩選條件或回到市集時仍保留
function loadCompare() {
  try { return new Map(JSON.parse(sessionStorage.getItem(COMPARE_KEY) || "[]").map((it) => [it.id, it])); } catch { return new Map(); }
}
function saveCompare(map) {
  try { sessionStorage.setItem(COMPARE_KEY, JSON.stringify([...map.values()])); } catch {}
}

export async function render(view, { query }) {
  const [cats, ov] = await Promise.all([get("/api/categories"), get("/api/overview")]);
  const f = {
    q: query.get("q") || "", category: query.get("category") || "", grade: "", price: "", size: "",
    len: "", wid: "", hei: "", status: "listed,stored,available", func: "", sort: "new",
  };
  const compare = loadCompare();
  let shown = [];

  const opt = (k, v, val) => `<option value="${esc(k)}" ${k === val ? "selected" : ""}>${esc(v)}</option>`;
  const sel = (id, opts, val, label) => `<select class="chip-select ${val ? "on" : ""}" id="${id}" aria-label="${esc(label)}">
    ${Object.entries(opts).map(([k, v]) => opt(k, v, val)).join("")}</select>`;
  // 類別：依「大型家電／生活用品」分組，也可以選整個分區
  const catSelect = () => {
    const groups = Object.entries(SECTION_LABEL).map(([sec, label]) => {
      const inSec = cats.filter((c) => (c.section || "daily") === sec);
      if (!inSec.length) return "";
      return `<optgroup label="${esc(label)}">${opt("section:" + sec, `全部${label.split(" ")[0]}`, f.category)}
        ${inSec.map((c) => opt(c.slug, c.name, f.category)).join("")}</optgroup>`;
    }).join("");
    return `<select class="chip-select ${f.category ? "on" : ""}" id="f-cat" aria-label="類別">${opt("", "類別 Category", f.category)}${groups}</select>`;
  };

  view.innerHTML = `
    <h1 class="page-title">Marketplace<span class="en">在庫 ${ov.warehouse.in_stock} 件・可預訂 ${ov.warehouse.available} 件</span></h1>
    <div class="row" style="gap:8px;margin:-4px 0 12px;flex-wrap:wrap">
      <a class="pill" href="#/openday">${icon("clock").replace("<svg", '<svg style="width:14px;vertical-align:-2px"')} ${esc(ov.open_day.name)}</a>
      <a class="pill" href="#/donate">${icon("gift").replace("<svg", '<svg style="width:14px;vertical-align:-2px"')} 免費捐贈區</a></div>
    <form class="search" id="sf" role="search">${icon("search")}<input id="q" type="search" placeholder="Search for anything..." value="${esc(f.q)}" aria-label="搜尋商品"></form>
    <div class="chips" style="margin-top:12px" id="filters"></div>
    <div id="size-row"></div>
    <div id="results" style="margin-top:12px"></div>
    <div id="cmp-bar"></div>`;

  const drawFilters = () => {
    view.querySelector("#filters").innerHTML =
      catSelect() +
      sel("f-price", PRICE, f.price, "價格") +
      sel("f-grade", { "": "外觀 Condition", A: GRADE_LABEL.A, B: GRADE_LABEL.B, C: GRADE_LABEL.C }, f.grade, "外觀狀況") +
      sel("f-size", SIZE, f.size, "尺寸") +
      sel("f-func", { "": "功能測試", passed: FUNC_LABEL.passed, not_tested: FUNC_LABEL.not_tested }, f.func, "功能測試") +
      sel("f-status", { "listed,stored,available": "可預訂 Available", available: "已入庫・品管通過", "listed,stored,available,reserved": "含已預訂 Reserved", "sold,picked_up": "已完成" }, f.status, "供應狀態") +
      sel("f-sort", { new: "最新上架", price_asc: "價格低→高", price_desc: "價格高→低" }, f.sort, "排序");
    const bind = (id, key) => view.querySelector("#" + id).addEventListener("change", (e) => { f[key] = e.target.value; drawFilters(); load(); });
    bind("f-cat", "category"); bind("f-price", "price"); bind("f-grade", "grade");
    bind("f-size", "size"); bind("f-func", "func"); bind("f-status", "status"); bind("f-sort", "sort");

    // 自訂尺寸：分別輸入長、寬、高的上限（cm），只顯示放得進去的商品
    const sr = view.querySelector("#size-row");
    sr.innerHTML = f.size === "custom" ? `<div class="size-row"><span>尺寸上限（cm）</span>
      <input class="input" id="s-len" type="number" min="1" inputmode="decimal" placeholder="長 L" value="${esc(f.len)}" aria-label="長度上限">
      <input class="input" id="s-wid" type="number" min="1" inputmode="decimal" placeholder="寬 W" value="${esc(f.wid)}" aria-label="寬度上限">
      <input class="input" id="s-hei" type="number" min="1" inputmode="decimal" placeholder="高 H" value="${esc(f.hei)}" aria-label="高度上限">
      <span class="tiny muted">尺寸尚未確認的商品不會出現在結果中</span></div>` : "";
    let st;
    sr.querySelectorAll("input").forEach((inp) => inp.addEventListener("input", () => {
      clearTimeout(st);
      st = setTimeout(() => { f.len = sr.querySelector("#s-len").value; f.wid = sr.querySelector("#s-wid").value; f.hei = sr.querySelector("#s-hei").value; load(); }, 350);
    }));
  };

  const drawCompareBar = () => {
    const bar = view.querySelector("#cmp-bar");
    view.classList.toggle("has-actionbar", compare.size > 0);  // 留出底部空間，避免比較列蓋住最後一排商品
    if (!compare.size) { bar.innerHTML = ""; return; }
    bar.innerHTML = `<div class="compare-bar" role="region" aria-label="規格比較">
      <div class="grow">已選 ${compare.size} / ${COMPARE_MAX} 件比較</div>
      <button type="button" id="cmp-clear">清除</button>
      <button type="button" class="solid" id="cmp-open" ${compare.size < 2 ? "disabled" : ""}>${compare.size < 2 ? "再選 1 件" : "開始比較"}</button></div>`;
    bar.querySelector("#cmp-clear").addEventListener("click", () => { compare.clear(); saveCompare(compare); drawCompareBar(); drawResults(); });
    bar.querySelector("#cmp-open").addEventListener("click", openCompare);
  };

  const drawResults = () => {
    const res = view.querySelector("#results");
    res.innerHTML = shown.length
      ? `<p class="small muted" style="margin:0 0 8px">共 ${shown.length} 件・點商品右上角「比較」可並排比較規格</p>
         <div class="grid">${shown.map((it) => productCard(it, { compare })).join("")}</div>`
      : `<div class="empty">${icon("search")}<p>沒有符合條件的商品，試試其他篩選條件。</p></div>`;
    res.querySelectorAll("[data-cmp]").forEach((b) => b.addEventListener("click", () => {
      const id = +b.dataset.cmp;
      if (compare.has(id)) compare.delete(id);
      else if (compare.size >= COMPARE_MAX) { toast(`最多同時比較 ${COMPARE_MAX} 件商品`, true); return; }
      else compare.set(id, shown.find((x) => x.id === id));
      saveCompare(compare);
      drawCompareBar();
      drawResults();
    }));
  };

  let seq = 0;
  const load = async () => {
    const p = new URLSearchParams();
    if (f.q) p.set("q", f.q);
    if (f.category.startsWith("section:")) p.set("section", f.category.slice(8));
    else if (f.category) p.set("category", f.category);
    if (f.grade) p.set("grade", f.grade);
    if (f.func) p.set("function_test", f.func);
    p.set("status", f.status);
    p.set("sort", f.sort);
    if (f.price === "free") p.set("listing_type", "donate");
    else if (f.price) { const [a, b] = f.price.split("-"); if (a) p.set("min_price", a); if (b) p.set("max_price", b); p.set("listing_type", "sell"); }
    if (SIZE_MAX[f.size]) { const m = SIZE_MAX[f.size]; p.set("max_length", m); p.set("max_width", m); p.set("max_height", m); }
    if (f.size === "custom") {
      if (+f.len > 0) p.set("max_length", f.len);
      if (+f.wid > 0) p.set("max_width", f.wid);
      if (+f.hei > 0) p.set("max_height", f.hei);
    }
    const my = ++seq;
    view.querySelector("#results").innerHTML = `<div class="grid">${"<div class='skeleton' style='aspect-ratio:3/4'></div>".repeat(4)}</div>`;
    const items = await get("/api/items?" + p.toString());
    if (my !== seq) return;
    shown = items;
    drawResults();
  };

  // 並排比較：尺寸取最小值、價格取最低者標示，方便判斷放不放得下、哪件划算
  function openCompare() {
    const list = [...compare.values()];
    const num = (x) => (typeof x === "number" ? x : null);
    const best = (vals) => { const v = vals.filter((x) => x !== null); return v.length > 1 ? Math.min(...v) : null; };
    const priceVal = (it) => (it.listing_type === "donate" ? 0 : it.price);
    const bestPrice = best(list.map(priceVal));
    const dimRow = (label, key) => {
      const vals = list.map((it) => num(it.dims?.[key]));
      const b = best(vals);
      return `<tr><th>${label}</th>${vals.map((v) => `<td class="${v !== null && v === b ? "best" : ""}">${v === null ? '<span class="muted">待確認</span>' : `${Math.round(v * 10) / 10} cm`}</td>`).join("")}</tr>`;
    };
    modal(`<h3>規格比較 Size Comparison</h3>
      <div class="table-wrap" style="box-shadow:none"><table class="compare-table">
        <tr><th></th>${list.map((it) => `<td><a href="#/item/${it.id}" class="pic" style="display:block">${thumb(it)}</a></td>`).join("")}</tr>
        <tr><th>商品</th>${list.map((it) => `<td><a href="#/item/${it.id}">${esc(it.title)}</a></td>`).join("")}</tr>
        <tr><th>價格</th>${list.map((it) => `<td class="${priceVal(it) === bestPrice ? "best" : ""}">${price(it)}</td>`).join("")}</tr>
        <tr><th>類別</th>${list.map((it) => `<td>${esc(it.category?.name || "—")}</td>`).join("")}</tr>
        ${dimRow("長 L", "length")}${dimRow("寬 W", "width")}${dimRow("高 H", "height")}
        <tr><th>尺寸</th>${list.map((it) => `<td class="small">${dims(it.dims)}</td>`).join("")}</tr>
        <tr><th>外觀</th>${list.map((it) => `<td>${it.grade ? esc(GRADE_LABEL[it.grade]) : "待品管"}</td>`).join("")}</tr>
        <tr><th>功能測試</th>${list.map((it) => `<td>${esc(FUNC_LABEL[it.function_test] || "—")}</td>`).join("")}</tr>
        <tr><th>狀態</th>${list.map((it) => `<td>${statusBadge(it.status)}</td>`).join("")}</tr>
      </table></div>
      <p class="tiny muted">粗體為該列最小尺寸或最低價格。比較資料為加入比較當下的內容，最新狀態以商品頁為準。</p>
      <div class="row" style="justify-content:flex-end;margin-top:12px"><button class="btn ghost" data-close>關閉</button></div>`,
    (m) => m.classList.add("wide"));
  }

  let t;
  view.querySelector("#q").addEventListener("input", (e) => { clearTimeout(t); t = setTimeout(() => { f.q = e.target.value.trim(); load(); }, 300); });
  view.querySelector("#sf").addEventListener("submit", (e) => { e.preventDefault(); f.q = view.querySelector("#q").value.trim(); load(); });
  drawFilters();
  drawCompareBar();
  await load();
}
