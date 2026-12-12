"""NCCU Dorm Market — 介面 QA（Playwright + 本機 Microsoft Edge，headless）。

用法：
    pip install playwright        # 使用系統已安裝的 Edge，不需另外下載瀏覽器
    python qa/ui_qa.py --base http://127.0.0.1:8010 --out ui_result.json --shots ./shots

伺服器需以 DX_DEV_MODE=1 啟動。測試內容：
  • 電腦（1366×850）與手機（390×844、觸控）兩種尺寸
  • 各角色（訪客／買家／賣家／Staff／Admin）可進入的頁面：無 JavaScript 錯誤、無「無法載入」、沒有水平捲動溢出
  • 角色權限：不能進入的頁面顯示「沒有權限」或導向登入
  • 實際操作：介面登入、預訂、選取貨時段、模擬付款、Staff 手動輸入 QR 交付、買家確認收貨、取消預訂
"""
import argparse
import io
import json
import os
import re
import sys
import time
from pathlib import Path

import httpx
from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

sys.stdout.reconfigure(encoding="utf-8")
ap = argparse.ArgumentParser()
ap.add_argument("--base", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--shots", required=True)
ap.add_argument("--reviewer-user", default=os.environ.get("DX_QA_REVIEWER_USER", "reviewer"))
ap.add_argument("--reviewer-pass", default=os.environ.get("DX_QA_REVIEWER_PASS", ""))
args = ap.parse_args()
B = args.base.rstrip("/")
SHOTS = Path(args.shots)
SHOTS.mkdir(parents=True, exist_ok=True)
STAMP = str(int(time.time()))[-6:]
api = httpx.Client(base_url=B, timeout=60)

# 商品審核員：帳密由執行者提供（--reviewer-pass 或環境變數 DX_QA_REVIEWER_PASS），不寫在程式碼中
_RV = {}


def reviewer():
    if "c" not in _RV:
        if not args.reviewer_pass:
            raise SystemExit("請提供審核帳號密碼：--reviewer-pass 或環境變數 DX_QA_REVIEWER_PASS")
        rc = httpx.Client(base_url=B, timeout=60, headers={"X-Requested-With": "XMLHttpRequest"})
        r = rc.post("/api/reviewer/login", json={"username": args.reviewer_user, "password": args.reviewer_pass})
        if r.status_code != 200:
            raise SystemExit(f"審核帳號登入失敗：HTTP {r.status_code} {r.text[:120]}")
        _RV["c"] = rc
    return _RV["c"]

RESULTS = []
SECTION = [""]


def section(n):
    SECTION[0] = n
    print(f"\n## {n}")


def check(name, expected, actual, ok):
    RESULTS.append({"section": SECTION[0], "name": name, "expected": expected, "actual": str(actual), "pass": bool(ok)})
    print(("  PASS " if ok else "  FAIL ") + name + ("" if ok else f"  →  預期 {expected}｜實際 {actual}"))


# ---------------------------------------------------------------- 測試資料（API）
def token(addr):
    r = api.post("/api/auth/request-code", json={"email": addr})
    if r.status_code == 429:
        time.sleep(31)
        r = api.post("/api/auth/request-code", json={"email": addr})
    code = r.json()["dev_code"]
    return api.post("/api/auth/verify", json={"email": addr, "code": code}).json()["token"]


def H(t):
    return {"Authorization": "Bearer " + t}


def j(r):
    assert r.status_code == 200, (str(r.request.url), r.status_code, r.text[:200])
    return r.json()


T = {"admin": token("admin@g.nccu.edu.tw"), "staff": token("staff@g.nccu.edu.tw"),
     "seller": token(f"ui.seller.{STAMP}@g.nccu.edu.tw"), "buyer": token(f"ui.buyer.{STAMP}@g.nccu.edu.tw")}
for tag, roles in (("buyeronly", ["buyer"]), ("staffonly", ["staff"])):
    addr = f"ui.{tag}.{STAMP}@g.nccu.edu.tw"
    j(api.post("/api/admin/users", headers=H(T["admin"]), json={"email": addr, "roles": roles}))
    T[tag] = token(addr)
cats = {x["slug"]: x["id"] for x in j(api.get("/api/categories"))}
buf = io.BytesIO()
im = Image.new("RGB", (900, 700), (170, 180, 190))
d = ImageDraw.Draw(im)
for i in range(0, 900, 25):
    d.line([(i, 0), (900 - i, 700)], fill=(30, 30, 30), width=3)
im.save(buf, "JPEG")
PHOTO = buf.getvalue()
prefix = f"U{STAMP[-5:]}"
j(api.post("/api/admin/storage-slots", headers=H(T["admin"]), json={"zone": "山上", "prefix": prefix, "area": "UI 測試區", "count": 30}))
PICK = j(api.post("/api/admin/openday-slots", headers=H(T["admin"]), json={
    "date": "2030-09-12", "start_time": "10:00", "end_time": "12:00", "capacity": 100, "location": "UI 測試地點"}))


def free_slot():
    return next(s for s in j(api.get("/api/staff/storage-slots?zone=山上", headers=H(T["staff"])))
                if s["code"].startswith(prefix) and not s["item_id"])


def listed(title, donate=False, price=520):
    """以 API 建立並 Publish Listing，回傳 (商品 ID, 入庫 QR 內容)。"""
    S = H(T["seller"])
    iid = j(api.post("/api/seller/items", headers=S, json={"listing_type": "donate" if donate else "sell"}))["id"]
    j(api.patch(f"/api/seller/items/{iid}", headers=S, json={
        "title": f"{title} {STAMP}", "category_id": cats["fan"], "price": 0 if donate else price, "seller_condition": 4,
        "usage_period": "1to2", "has_manual": True, "accessories": "full", "function_status": "normal",
        "length_cm": 40, "width_cm": 30, "height_cm": 90}))
    j(api.post(f"/api/seller/items/{iid}/photos", headers=S, files={"file": ("p.jpg", PHOTO, "image/jpeg")}, data={"kind": "photo"}))
    j(api.post(f"/api/seller/items/{iid}/ai/describe", headers=S))
    j(api.patch(f"/api/seller/items/{iid}", headers=S, json={"description_confirmed": True}))
    j(api.post(f"/api/seller/items/{iid}/submit", headers=S))
    j(reviewer().post(f"/api/reviewer/items/{iid}/approve", json={}))
    return iid, j(api.get(f"/api/seller/items/{iid}/checkin", headers=S))["qr"]["code"]


def available(title, donate=False, price=520):
    iid, code = listed(title, donate, price)
    rec = j(api.post("/api/warehouse/scan", headers=H(T["staff"]), json={"code": code}))["record"]
    j(api.post(f"/api/warehouse/checkins/{rec['id']}/confirm", headers=H(T["staff"]), json={"storage_slot_id": free_slot()["id"]}))
    j(api.post(f"/api/staff/items/{iid}/inspection", headers=H(T["staff"]), json={
        "length_cm": 40, "width_cm": 30, "height_cm": 90, "function_test": "passed", "grade": "B", "result": "pass"}))
    return iid


ITEM_VIEW = available("UI 瀏覽電扇")
ITEM_FLOW = available("UI 流程電扇")
ITEM_CANCEL = available("UI 取消測試")
ITEM_LISTED, _ = listed("UI 已上架未入庫")
RES_VIEW = j(api.post("/api/buyer/reservations", headers=H(T["buyer"]), json={"item_id": ITEM_VIEW}))
draft_id = j(api.post("/api/seller/items", headers=H(T["seller"]), json={"listing_type": "sell"}))["id"]

PAGES = {
    "anon": ["market", f"item/{ITEM_VIEW}", "openday", "donate", "login"],
    "buyer": ["market", "buyer", f"pickup/{RES_VIEW['id']}", f"reserve/{ITEM_CANCEL}", "me", "transactions", "notifications"],
    "seller": ["seller", "sell", f"sell/{draft_id}", f"listing/{ITEM_LISTED}", f"listing/{ITEM_LISTED}?new=1", "me", "transactions"],
    "staff": ["staff", "checkin"],
    "admin": ["admin"],
}
STAFF_TABS = ["scan", "checkin", "inspect", "inventory", "slots", "gate", "pickup", "walkin"]
ADMIN_TABS = ["overview", "dates", "openday", "warehouse", "slots", "cats", "items", "orders", "users", "insp", "notify", "pay", "audit"]
DENIED = [("buyeronly", "staff", "沒有權限"), ("buyeronly", "admin", "沒有權限"), ("buyeronly", "sell", "沒有權限"),
          ("staffonly", "admin", "沒有權限"), ("staffonly", "buyer", "沒有權限"), ("seller", "staff", "沒有權限"),
          ("anon", "me", "#/login"), ("anon", "buyer", "#/login"), ("anon", "staff", "#/login"), ("anon", "admin", "#/login"),
          ("anon", "transactions", "#/login")]
VIEWPORTS = {
    "desktop": {"viewport": {"width": 1366, "height": 850}},
    "mobile": {"viewport": {"width": 390, "height": 844}, "is_mobile": True, "has_touch": True, "device_scale_factor": 2,
               "user_agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148"},
}


def new_page(browser, vp, role):
    ctx = browser.new_context(**VIEWPORTS[vp], permissions=["camera"])
    if role != "anon":
        ctx.add_init_script(f"localStorage.setItem('dx_token', {json.dumps(T[role])})")
    page = ctx.new_page()
    errs = []
    page.on("pageerror", lambda e: errs.append(f"pageerror: {e}"))
    page.on("console", lambda m: m.type == "error" and errs.append(f"console: {m.text}"))
    page.on("response", lambda r: r.status >= 500 and errs.append(f"HTTP {r.status} {r.url}"))
    return ctx, page, errs


def settle(page, ms=700):
    try:
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:  # noqa: BLE001
        pass
    page.wait_for_timeout(ms)


def inspect_page(page, errs, label, shot):
    settle(page)
    txt = page.inner_text("#view")
    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    page.screenshot(path=str(SHOTS / f"{shot}.png"), full_page=True)
    problems = []
    if "無法載入" in txt or "找不到頁面" in txt:
        problems.append("頁面顯示錯誤：" + txt[:80].replace("\n", " "))
    if len(txt.strip()) < 10:
        problems.append("頁面幾乎沒有內容")
    if overflow > 1:
        problems.append(f"水平溢出 {overflow}px")
    # 返回連結（‹ 我的預訂）必須單行顯示；曾因圖示沒有尺寸，中文被擠成一字一行
    tall = page.evaluate("[...document.querySelectorAll('#view .back')].filter(b => b.innerText.trim()).map(b => b.getBoundingClientRect().height).filter(h => h > 40)")
    if tall:
        problems.append(f"返回連結被擠成多行（高度 {tall}）")
    real_errs = [e for e in errs if "getUserMedia" not in e and "NotFoundError" not in e and "Requested device not found" not in e]
    problems += real_errs
    check(label, "載入成功、無 JS 錯誤、無水平溢出", "; ".join(problems) or "OK", not problems)
    errs.clear()


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"])

    # ------------------------------------------------ 1. 各角色頁面（電腦／手機）
    for vp in VIEWPORTS:
        section(f"1. 各角色頁面顯示（{'電腦版 1366×850' if vp == 'desktop' else '手機版 390×844'}）")
        for role, pages in PAGES.items():
            ctx, page, errs = new_page(browser, vp, role)
            for pth in pages:
                page.goto(f"{B}/#/{pth}")
                inspect_page(page, errs, f"[{vp}] {role}：#/{pth}", f"{vp}_{role}_{pth.replace('/', '-').replace('?', '_').replace('=', '')}")
            if role in ("staff", "admin"):
                tabs = STAFF_TABS if role == "staff" else ADMIN_TABS
                page.goto(f"{B}/#/{role}")
                settle(page)
                for t in tabs:
                    page.click(f"[data-tab='{t}']")
                    inspect_page(page, errs, f"[{vp}] {role}：{'Staff' if role == 'staff' else 'Admin'} 分頁「{t}」", f"{vp}_{role}_tab_{t}")
            # 手機版：底部導覽列必須在畫面內
            if vp == "mobile":
                page.goto(f"{B}/#/market")
                settle(page, 300)
                box = page.locator("#tabbar").bounding_box()
                vis = page.locator("#tabbar").is_visible()
                ok = vis and box and box["y"] + box["height"] <= 844 + 1
                check(f"[mobile] {role}：底部導覽列可見且在畫面內", "可見", f"visible={vis} box={box}", ok)
            ctx.close()

    # ------------------------------------------------ 2. 權限
    section("2. 不同角色存取頁面的權限")
    for vp in VIEWPORTS:
        for role, pth, want in DENIED:
            ctx, page, errs = new_page(browser, vp, role)
            page.goto(f"{B}/#/{pth}")
            settle(page, 400)
            if want.startswith("#/"):
                ok = page.url.endswith(want)
                actual = page.url.split("#")[-1]
            else:
                ok = want in page.inner_text("#view")
                actual = page.inner_text("#view")[:40].replace("\n", " ")
            check(f"[{vp}] {role} 進入 #/{pth}", "導向登入" if want.startswith("#/") else "顯示「沒有權限」", actual, ok)
            ctx.close()

    # ------------------------------------------------ 3. 實際操作流程（電腦版與手機版各一次）
    for vp in VIEWPORTS:
        section(f"3. 實際操作流程（{'電腦版' if vp == 'desktop' else '手機版'}）")
        item_id = ITEM_FLOW if vp == "desktop" else available("UI 手機流程")
        # 3-1 介面登入
        ctx, page, errs = new_page(browser, vp, "anon")
        addr = f"ui.login.{vp}.{STAMP}@g.nccu.edu.tw"
        page.goto(f"{B}/#/login")
        settle(page, 300)
        page.fill("#em", addr)
        page.click("#f1 button[type=submit]")
        page.wait_for_selector("#cd", timeout=8000)
        code = re.search(r"驗證碼為\s*(\d{6})", page.inner_text("#view"))  # 信箱本身也含數字，不能只抓 6 位數
        check(f"[{vp}] 介面登入：Dev 模式顯示驗證碼", "畫面上有 6 位數驗證碼", code.group(1) if code else "沒有", bool(code))
        page.fill("#cd", code.group(1) if code else "000000")
        page.click("#f2 button[type=submit]")
        settle(page)
        logged = page.evaluate("localStorage.getItem('dx_token')")
        check(f"[{vp}] 介面登入成功並離開登入頁", "取得 token，網址不是 #/login", page.url.split("#")[-1],
              bool(logged) and not page.url.endswith("#/login"))
        buyer_tok = logged
        # 3-2 從商品頁預訂
        page.goto(f"{B}/#/item/{item_id}")
        settle(page)
        page.click("#rsv")
        settle(page)
        # 3-3 預訂頁：未選時段不能送出；選時段 → 付款並送出（確認對話框）
        check(f"[{vp}] 未選取貨時段不能送出預訂", "送出按鈕停用", page.locator("#go").is_disabled(), page.locator("#go").is_disabled())
        page.click(f"[data-slot='{PICK['id']}']")
        settle(page, 200)
        page.click("#go")
        page.wait_for_selector("#cd-ok", timeout=5000)
        dialog = page.inner_text("#modal-root")
        check(f"[{vp}] 付款確認框標示為模擬交易", "包含「模擬」", dialog[:60].replace("\n", " "), "模擬" in dialog)
        page.click("#cd-ok")
        settle(page)
        st = j(api.get(f"/api/items/{item_id}"))["status"]
        rid = j(api.get("/api/buyer/reservations", headers=H(buyer_tok)))["reservations"][0]["id"]
        txt = page.inner_text("#view")
        check(f"[{vp}] 送出後下一頁顯示預訂完成＋商品變成已預訂", "顯示「已預訂完成・待取貨」、狀態 reserved",
              f"{'已預訂完成・待取貨' in txt} / {st}", "已預訂完成・待取貨" in txt and st == "reserved"
              and page.url.endswith(f"#/pickup/{rid}/done"))
        res_now = j(api.get(f"/api/buyer/reservations/{rid}", headers=H(buyer_tok)))
        slot_now, pay = res_now["pickup_slot"], res_now["payment"]
        check(f"[{vp}] 送出預訂時一併寫入取貨時段", f"時段 #{PICK['id']}", slot_now and slot_now.get("id"),
              bool(slot_now) and slot_now.get("id") == PICK["id"])
        check(f"[{vp}] 送出預訂時一併寫入模擬付款", "state = paid", pay["state"], pay["state"] == "paid")
        qr_img = page.locator("img[src^='data:image/png']").count()
        check(f"[{vp}] 取貨頁顯示 QR Code 圖片", "≥ 1 張", qr_img, qr_img >= 1)
        qr_code = j(api.get(f"/api/buyer/reservations/{rid}", headers=H(buyer_tok)))["qr"]["code"]
        inspect_page(page, errs, f"[{vp}] 付款後取貨頁正常", f"{vp}_flow_pickup_paid")
        ctx.close()
        # 3-5 Staff 手動輸入 QR 並交付
        ctx, page, errs = new_page(browser, vp, "staff")
        page.goto(f"{B}/#/staff")
        settle(page)
        page.fill("#code", "DX1:pickup:亂打的內容")
        page.click("#mf button[type=submit]")
        settle(page, 500)
        check(f"[{vp}] Staff 輸入錯誤 QR 顯示錯誤訊息", "顯示錯誤、沒有交付按鈕",
              page.inner_text("#result")[:50].replace("\n", " "), page.locator("#ho").count() == 0)
        errs.clear()  # 故意輸入錯誤 QR，API 回 404 是預期結果，不算頁面錯誤
        page.fill("#code", qr_code)
        page.click("#mf button[type=submit]")
        settle(page)
        page.click("#ho")
        settle(page)
        st = j(api.get(f"/api/buyer/reservations/{rid}", headers=H(buyer_tok)))["status"]
        check(f"[{vp}] Staff 介面交付：訂單變成 handed_over", "handed_over", st, st == "handed_over")
        page.fill("#code", qr_code)
        page.click("#mf button[type=submit]")
        settle(page)
        txt = page.inner_text("#result")
        check(f"[{vp}] 再次掃描同一張 QR：顯示已交付、沒有交付按鈕", "沒有 #ho 按鈕", f"按鈕數 {page.locator('#ho').count()}",
              page.locator("#ho").count() == 0)
        inspect_page(page, errs, f"[{vp}] Staff 掃描結果頁正常", f"{vp}_flow_staff_done")
        ctx.close()
        # 3-6 買家確認收貨
        ctx = browser.new_context(**VIEWPORTS[vp])
        ctx.add_init_script(f"localStorage.setItem('dx_token', {json.dumps(buyer_tok)})")
        page = ctx.new_page()
        errs = []
        page.on("pageerror", lambda e: errs.append(f"pageerror: {e}"))
        page.goto(f"{B}/#/pickup/{rid}")
        settle(page)
        page.click("#rcv")
        if page.locator("#cd-ok").count():
            page.click("#cd-ok")
        settle(page)
        st = j(api.get(f"/api/buyer/reservations/{rid}", headers=H(buyer_tok)))["status"]
        ist = j(api.get(f"/api/items/{item_id}"))["status"]
        check(f"[{vp}] 介面確認收貨：訂單 completed、商品 sold", "completed / sold", f"{st} / {ist}", st == "completed" and ist == "sold")
        page.goto(f"{B}/#/transactions")
        settle(page)
        txt = page.inner_text("#view")
        check(f"[{vp}] 交易紀錄顯示這筆訂單並標示模擬", "含商品名稱與「模擬」", "含" if (f"{STAMP}" in txt and "模擬" in txt) else txt[:60],
              STAMP in txt and "模擬" in txt)
        inspect_page(page, errs, f"[{vp}] 交易紀錄頁正常", f"{vp}_flow_transactions")
        ctx.close()

    # 3-7 賣家以介面送審（Submit for Review）→ 審核員介面核准 → 入庫 QR → 報到機掃描 → 工作人員確認交付（電腦版與手機版）
    photo_path = SHOTS / "_upload_photo.jpg"
    photo_path.write_bytes(PHOTO)
    for vp in VIEWPORTS:
        section(f"3. 實際操作流程：賣家上架與 QR 入庫報到（{'電腦版' if vp == 'desktop' else '手機版'}）")
        ctx, page, errs = new_page(browser, vp, "seller")
        page.goto(f"{B}/#/sell")
        settle(page)
        page.click("[data-t='sell']")
        settle(page)
        m = re.search(r"#/sell/(\d+)", page.url)
        check(f"[{vp}] 選擇「出售」後建立草稿", "網址 #/sell/<id>", page.url.split("#")[-1], bool(m))
        sid = int(m.group(1)) if m else 0
        page.click("#next")
        settle(page, 400)
        check(f"[{vp}] 未填資料按下一步會被擋下", "仍在 Step 1", "STEP 1" in page.inner_text("#view").upper(), "STEP 1 / 4" in page.inner_text("#view").upper())
        cap = (page.get_attribute("#ph", "capture"), page.get_attribute("#ph-cam", "capture"))
        check(f"[{vp}] 商品照片可以從相簿／檔案選擇，也可以直接拍照", "#ph 沒有 capture 且可多選、#ph-cam 為 environment",
              str(cap), cap == (None, "environment") and page.get_attribute("#ph", "multiple") is not None)
        check(f"[{vp}] 上架第 1 步沒有「智慧相機拍攝」與「AI 智慧品管」", "兩者都不存在",
              f"{page.locator('#smartcam').count()} / {page.locator('.ai-box').count()}",
              page.locator("#smartcam").count() == 0 and page.locator(".ai-box").count() == 0
              and "AI 智慧品管" not in page.inner_text("#view") and "智慧相機" not in page.inner_text("#view"))
        page.set_input_files("#ph", str(photo_path))
        settle(page, 1200)
        title = f"UI 介面刊登 {vp} {STAMP}"
        page.fill("#title", title)
        page.fill("#brand", "UI牌")
        page.select_option("#cat", str(cats["fan"]))
        settle(page, 300)
        page.click("#cond [data-n='4']")
        page.click("#next")
        settle(page)
        check(f"[{vp}] Step 1 完成進入尺寸測量", "Step 2 / 4", "STEP 2 / 4" in page.inner_text("#view").upper(), "STEP 2 / 4" in page.inner_text("#view").upper())
        page.click("#next")
        settle(page, 400)
        check(f"[{vp}] 未選尺寸測量方式不能進下一步（必填）", "仍在 Step 2", "STEP 2 / 4" in page.inner_text("#view").upper(), "STEP 2 / 4" in page.inner_text("#view").upper())
        check(f"[{vp}] 尺寸步驟顯示兩種測量方式，選擇前不顯示輸入欄位", "2 個選項、0 個輸入欄位",
              f"{page.locator('.method-card').count()} 個選項、{page.locator('#d-length').count()} 個輸入欄位",
              page.locator(".method-card").count() == 2 and page.locator("#d-length").count() == 0)
        page.click("[data-m='manual']")
        settle(page, 400)
        check(f"[{vp}] 選擇手動輸入後顯示長寬高欄位與輸入範例", "3 個欄位、含「長 60 cm、寬 40 cm、高 30 cm」",
              f"{page.locator('#manual-panel input').count()} 個欄位",
              page.locator("#manual-panel input").count() == 3 and "長 60 cm、寬 40 cm、高 30 cm" in page.inner_text("#view"))
        for k, v in (("length", "abc"), ("width", "0"), ("height", "-3")):
            page.fill(f"#d-{k}", v)
        page.click("#next")
        settle(page, 400)
        errs_txt = " / ".join(page.inner_text(f"#e-{k}") for k in ("length", "width", "height"))
        check(f"[{vp}] 手動輸入文字、0、負數時顯示錯誤且不能進下一步", "三個欄位都有錯誤、仍在 Step 2", errs_txt,
              "請輸入數字" in page.inner_text("#e-length") and "大於 0" in page.inner_text("#e-width")
              and "大於 0" in page.inner_text("#e-height") and "STEP 2 / 4" in page.inner_text("#view").upper())
        page.fill("#d-length", "35")
        page.fill("#d-width", "30")
        page.fill("#d-height", "")
        page.click("#next")
        settle(page, 400)
        check(f"[{vp}] 缺少高度不能進下一步", "高度欄位顯示「請填寫」", page.inner_text("#e-height"),
              "請填寫" in page.inner_text("#e-height") and "STEP 2 / 4" in page.inner_text("#view").upper())
        inspect_page(page, errs, f"[{vp}] 手動輸入尺寸（錯誤提示）正常", f"{vp}_dims_manual_errors")
        page.fill("#d-height", "95")
        page.click("#next")
        settle(page)
        d = j(api.get(f"/api/items/{sid}", headers=H(T["seller"])))["dims"]
        check(f"[{vp}] 手動輸入完整長寬高後儲存，記錄測量方式", "35×30×95、manual、completed",
              f"{d['length']}×{d['width']}×{d['height']}、{d['method']}、{d['status']}",
              (d["length"], d["width"], d["height"], d["method"], d["status"]) == (35, 30, 95, "manual", "completed"))
        for q, v in (("usage_period", "1to2"), ("has_manual", "true"), ("accessories", "full")):
            page.click(f"[data-q='{q}'] [data-v='{v}']")
        page.fill("#price", "480")
        page.click("#next")
        settle(page, 400)
        check(f"[{vp}] 未選功能測試狀態不能進下一步（必填）", "仍在 Step 3", "STEP 3 / 4" in page.inner_text("#view").upper(), "STEP 3 / 4" in page.inner_text("#view").upper())
        page.click("[data-q='function_status'] [data-v='normal']")
        page.click("#next")
        settle(page)
        page.wait_for_function("document.querySelector('#desc') && document.querySelector('#desc').value.trim().length > 0", timeout=15000)
        btn = page.inner_text("#next")
        check(f"[{vp}] 最後一步按鈕為 Submit for Review", "Submit for Review", btn, "Submit for Review" in btn)
        check(f"[{vp}] 不再要求預約入庫時段", "頁面沒有「預約」入庫字樣", "有" if "預約入庫" in page.inner_text("#view") else "沒有",
              "預約入庫" not in page.inner_text("#view"))
        page.click("#next")
        settle(page, 400)
        check(f"[{vp}] 未勾選確認描述不能送審", "仍在 Step 4", "STEP 4 / 4" in page.inner_text("#view").upper(), "STEP 4 / 4" in page.inner_text("#view").upper())
        page.check("#ok")
        page.fill("#note", "UI 測試：電源線完整")
        page.click("#next")
        settle(page)
        it = j(api.get(f"/api/items/{sid}", headers=H(T["seller"])))
        got = (it["status"], it["title"], it["price"], len(it["photos"]), it.get("brand"), it["dims"].get("length"), it["dims"].get("height"),
               it.get("function_status"))
        want = ("pending_review", title, 480, 1, "UI牌", 35, 95, "normal")
        check(f"[{vp}] Submit for Review：狀態 Pending Review、所有欄位正確寫入資料庫", str(want), str(got), got == want)
        check(f"[{vp}] 送審後導向成功頁", f"#/listing/{sid}?new=1", page.url.split("#")[-1], page.url.endswith(f"#/listing/{sid}?new=1"))
        txt = page.inner_text("#view")
        check(f"[{vp}] 送審成功頁：顯示已送出審核與 Listing ID，沒有入庫 QR", "已送出審核、Listing ID、沒有 QR 圖",
              f"{'已送出審核' in txt}/{f'#{sid}' in txt}/QR {page.locator('#qr-img').count()}",
              "已送出審核" in txt and f"#{sid}" in txt and page.locator("#qr-img").count() == 0)
        inspect_page(page, errs, f"[{vp}] 送審成功頁正常", f"{vp}_flow_submitted")
        public = [x["id"] for x in j(api.get("/api/items?status=listed,stored,available,reserved"))]
        check(f"[{vp}] 送審中的商品不在 Marketplace", "不在清單中", "在" if sid in public else "不在", sid not in public)
        page.goto(f"{B}/#/seller")
        settle(page)
        stxt = page.inner_text("#view")
        check(f"[{vp}] 賣家中心顯示 My Review Status 與「等待審核」", "含 My Review Status、等待審核", stxt[:0] or ("有" if "My Review Status" in stxt and "等待審核" in stxt else "沒有"),
              "My Review Status" in stxt and "等待審核" in stxt)
        inspect_page(page, errs, f"[{vp}] 賣家中心（審核狀態）正常", f"{vp}_seller_review_status")
        ctx.close()

        # 審核員：以獨立的審核帳號從介面登入 → Dashboard → 審核詳細頁 → 私訊 → Approve
        ctx, page, errs = new_page(browser, vp, "anon")
        page.goto(f"{B}/#/review/overview")
        settle(page)
        check(f"[{vp}] 未登入審核帳號會被導向審核登入頁", "#/review/login", page.url.split("#")[-1], page.url.endswith("#/review/login"))
        page.fill("#ru", args.reviewer_user)
        page.fill("#rp", "wrong-password-for-ui-test")
        page.click("#rf button[type=submit]")
        settle(page)
        check(f"[{vp}] 審核密碼錯誤無法登入", "仍在登入頁", page.url.split("#")[-1], page.url.endswith("#/review/login"))
        page.fill("#rp", args.reviewer_pass)
        page.click("#rf button[type=submit]")
        try:  # 等登入後的導向完成再檢查（避免太早讀到網址）
            page.wait_for_function("location.hash.startsWith('#/review/overview')", timeout=8000)
        except Exception:
            pass
        settle(page)
        errs.clear()  # 未登入時的 401 與刻意輸入錯誤密碼屬預期
        otxt = page.inner_text("#view")
        check(f"[{vp}] 登入後進入 Reviewer Dashboard Overview", "#/review/overview、含 Pending Reviews",
              page.url.split("#")[-1], page.url.endswith("#/review/overview") and "Pending Reviews" in otxt)
        tabtxt = page.inner_text("#tabbar") + page.inner_text("#topnav")
        check(f"[{vp}] 審核後台導覽沒有上架、預訂等買賣功能", "沒有「上架」「預訂」", tabtxt.replace("\n", " ")[:80],
              "上架" not in tabtxt and "預訂" not in tabtxt and "Upload" not in tabtxt)
        inspect_page(page, errs, f"[{vp}] Reviewer Overview 正常", f"{vp}_review_overview")
        page.goto(f"{B}/#/review/pending")
        settle(page)
        check(f"[{vp}] Pending Reviews 列出剛送審的申請", "含商品名稱與賣家", "有" if title in page.inner_text("#view") else "沒有",
              title in page.inner_text("#view"))
        inspect_page(page, errs, f"[{vp}] Pending Reviews 正常", f"{vp}_review_pending")
        page.goto(f"{B}/#/review/item/{sid}")
        settle(page)
        dtxt = page.inner_text("#view")
        need = ("1–2 年", "35×30×95 cm", "UI 測試：電源線完整", "AI 商品辨識", "歷史修改紀錄", "與賣家的私訊")
        check(f"[{vp}] 審核詳細頁顯示照片、尺寸、使用時間、賣家補充說明、AI 分析、歷史與私訊", "全部顯示",
              ",".join(k for k in need if k not in dtxt) or "全部顯示",
              all(k in dtxt for k in need) and page.locator(".photo-grid img").count() == 1)
        inspect_page(page, errs, f"[{vp}] 審核詳細頁正常", f"{vp}_review_detail")
        page.fill("#mb", "請確認三段風速都正常")
        page.click("#mf button[type=submit]")
        settle(page)
        check(f"[{vp}] 審核員從審核頁傳送私訊", "訊息出現在對話中", "有" if "請確認三段風速都正常" in page.inner_text("#thread") else "沒有",
              "請確認三段風速都正常" in page.inner_text("#thread"))
        page.click("#a-reject")
        settle(page, 300)
        page.click("#go")
        settle(page, 400)
        check(f"[{vp}] 不同意上架未填原因會被擋下", "仍是 pending_review", j(api.get(f"/api/items/{sid}", headers=H(T["seller"])))["status"],
              j(api.get(f"/api/items/{sid}", headers=H(T["seller"])))["status"] == "pending_review")
        page.click("#modal-root [data-close]")
        settle(page, 300)
        page.click("#a-approve")
        settle(page, 300)
        page.screenshot(path=str(SHOTS / f"{vp}_review_approve_dialog.png"))
        page.click("#go")
        settle(page)
        it = j(api.get(f"/api/items/{sid}", headers=H(T["seller"])))
        check(f"[{vp}] 介面 Approve：商品變成 Listed（審核通過、尚未入庫）", "listed / not_received", f"{it['status']} / {it['stock_state']}",
              it["status"] == "listed" and it["stock_state"] == "not_received")
        check(f"[{vp}] 核准後審核頁不能再次審核", "沒有 Approve 按鈕", page.locator("#a-approve").count(), page.locator("#a-approve").count() == 0)
        inspect_page(page, errs, f"[{vp}] 核准後審核頁正常", f"{vp}_review_approved")
        page.goto(f"{B}/#/review/history")
        settle(page)
        check(f"[{vp}] Review History 顯示同意上架紀錄與共用帳號", "含「同意上架」與帳號", "有" if "同意上架" in page.inner_text("#view") else "沒有",
              "同意上架" in page.inner_text("#view") and args.reviewer_user in page.inner_text("#view"))
        inspect_page(page, errs, f"[{vp}] Review History 正常", f"{vp}_review_history")
        page.click("#rv-logout")
        settle(page)
        check(f"[{vp}] 審核帳號登出", "#/review/login", page.url.split("#")[-1], page.url.endswith("#/review/login"))
        ctx.close()

        # 一般賣家不能進審核後台（前端導向登入頁，後端 401）
        ctx, page, errs = new_page(browser, vp, "seller")
        page.goto(f"{B}/#/review/pending")
        settle(page)
        errs.clear()
        check(f"[{vp}] 一般賣家開啟審核後台網址會被導向審核登入頁", "#/review/login", page.url.split("#")[-1], page.url.endswith("#/review/login"))
        # 賣家：審核通過後才看到入庫 QR，並看得到審核員訊息、可以回覆
        page.goto(f"{B}/#/listing/{sid}")
        settle(page)
        txt = page.inner_text("#view")
        img_ok = page.evaluate("(() => { const i = document.querySelector('#qr-img'); return !!i && i.complete && i.naturalWidth > 100; })()")
        dl = page.get_attribute("#dl", "download")
        check(f"[{vp}] 審核通過後賣家看到入庫 QR Code 與審核員訊息", "QR 圖片、Listing ID、審核員訊息",
              f"{img_ok}/{f'#{sid}' in txt}/{'請確認三段風速都正常' in txt}", img_ok and f"#{sid}" in txt and "請確認三段風速都正常" in txt)
        check(f"[{vp}] QR Code 可下載儲存", "download 屬性為 .png 檔名", dl, bool(dl) and dl.endswith(".png"))
        page.fill("#mb", "三段風速都正常")
        page.click("#mf button[type=submit]")
        settle(page)
        check(f"[{vp}] 賣家回覆審核員", "訊息出現在對話中", "有" if "三段風速都正常" in page.inner_text("#thread") else "沒有",
              "三段風速都正常" in page.inner_text("#thread"))
        inspect_page(page, errs, f"[{vp}] 審核通過後的 QR 頁正常", f"{vp}_flow_listing_success")
        code = next(x for x in j(api.get("/api/seller/items", headers=H(T["seller"]))) if x["id"] == sid)["qr"]["code"]
        # 我的上架：點「入庫 QR Code」顯示 QR
        page.goto(f"{B}/#/seller")
        settle(page)
        page.click(f"[data-act='qr'][data-id='{sid}']")
        settle(page, 400)
        mtxt = page.inner_text("#modal-root")
        check(f"[{vp}] 我的上架：點選入庫 QR Code 顯示 QR 與入庫紀錄", "modal 含 QR 圖與「入庫紀錄」",
              mtxt[:60].replace("\n", " "), "入庫紀錄" in mtxt and page.locator("#modal-root .qr-box img").count() == 1)
        page.screenshot(path=str(SHOTS / f"{vp}_flow_seller_qr_modal.png"))
        ctx.close()

        # 倉庫入口報到機（以工作人員帳號登入）：手動輸入 QR 內容
        ctx, page, errs = new_page(browser, vp, "staff")
        page.goto(f"{B}/#/checkin")
        settle(page)
        check(f"[{vp}] 報到機清楚標示 Mock Gate Demo", "顯示 Mock Gate Demo", "有" if "Mock Gate Demo" in page.inner_text("#view") else "沒有",
              "Mock Gate Demo" in page.inner_text("#view"))
        page.fill("#code", "DX1:checkin:" + "Z" * 32)
        page.click("#mf button[type=submit]")
        settle(page)
        check(f"[{vp}] 無效 QR：驗證失敗、閘門未開啟", "gate denied", page.get_attribute("#gate", "class"),
              "denied" in page.get_attribute("#gate", "class") and "驗證失敗" in page.inner_text("#result"))
        errs.clear()  # 刻意送出無效 QR 產生的 404 屬預期
        page.wait_for_timeout(5300)  # 等閘門回到關閉
        page.fill("#code", code)
        page.click("#mf button[type=submit]")
        settle(page)
        gate_cls, gate_txt = page.get_attribute("#gate", "class"), page.inner_text("#gate-label")
        check(f"[{vp}] 有效 QR：報到成功、閘門開啟（模擬）", "gate open／閘門已開啟（模擬）", f"{gate_cls}／{gate_txt}",
              "open" in gate_cls and "模擬" in gate_txt and "報到成功" in page.inner_text("#result"))
        check(f"[{vp}] 報到後商品仍為 Listed（等待確認交付）", "listed", j(api.get(f"/api/items/{sid}", headers=H(T["seller"])))["status"],
              j(api.get(f"/api/items/{sid}", headers=H(T["seller"])))["status"] == "listed")
        page.screenshot(path=str(SHOTS / f"{vp}_flow_checkin_granted.png"))
        page.wait_for_timeout(5300)
        page.fill("#code", code)
        page.click("#mf button[type=submit]")
        settle(page)
        check(f"[{vp}] 同一張 QR 再掃一次：拒絕、閘門不開", "denied、已使用", page.inner_text("#result")[:50].replace("\n", " "),
              "denied" in page.get_attribute("#gate", "class") and "已使用" in page.inner_text("#result"))
        errs.clear()  # 刻意重複報到的 409 屬預期
        inspect_page(page, errs, f"[{vp}] 報到機頁面正常", f"{vp}_flow_checkin_denied")
        # Staff：入庫確認分頁 → 選儲位 → 確認已放入
        page.goto(f"{B}/#/staff")
        settle(page)
        page.click("[data-tab='checkin']")
        settle(page)
        rec_id = next(r["id"] for r in j(api.get("/api/warehouse/checkins?status=arrived", headers=H(T["staff"]))) if r["item"]["id"] == sid)
        slot = free_slot()
        page.select_option(f"#cs-{rec_id}", str(slot["id"]))
        page.locator(f"#cs-{rec_id}").locator("xpath=ancestor::div[contains(@class,'card')][1]").locator("[data-cf='ok']").click()
        settle(page)
        it = j(api.get(f"/api/items/{sid}", headers=H(T["staff"])))
        check(f"[{vp}] 工作人員確認放入儲位後商品為 Stored", f"stored @ {slot['code']}", f"{it['status']} @ {(it.get('location') or {}).get('code')}",
              it["status"] == "stored" and (it.get("location") or {}).get("code") == slot["code"])
        page.click("[data-tab='inspect']")
        settle(page)
        check(f"[{vp}] 品管分頁列出待品管商品", f"含 #{sid}", "有" if f"#{sid}" in page.inner_text("#panel") else "沒有", f"#{sid}" in page.inner_text("#panel"))
        page.click(f"[data-insp='{sid}']")
        settle(page)
        page.click("#gr [data-v='A']")
        page.click("#ft [data-v='passed']")
        page.click("#pass")
        settle(page)
        st = j(api.get(f"/api/items/{sid}", headers=H(T["staff"])))["status"]
        check(f"[{vp}] 介面品管通過後才變成可預訂", "available", st, st == "available")
        inspect_page(page, errs, f"[{vp}] Staff 入庫確認與品管頁正常", f"{vp}_flow_staff_inspect")
        ctx.close()

    # 3-8 介面取消預訂
    section("3. 實際操作流程（取消預訂）")
    ctx, page, errs = new_page(browser, "mobile", "buyer")
    rr = j(api.post("/api/buyer/reservations", headers=H(T["buyer"]), json={"item_id": ITEM_CANCEL}))
    page.goto(f"{B}/#/pickup/{rr['id']}")
    settle(page)
    page.click("#cancel")
    page.wait_for_selector("#cd-ok", timeout=5000)
    page.click("#cd-ok")
    settle(page)
    st = j(api.get(f"/api/buyer/reservations/{rr['id']}", headers=H(T["buyer"])))["status"]
    ist = j(api.get(f"/api/items/{ITEM_CANCEL}"))["status"]
    check("[mobile] 介面取消預訂：訂單 cancelled、商品回到 available", "cancelled / available", f"{st} / {ist}",
          st == "cancelled" and ist == "available")
    ctx.close()

    # 3-8 商品尺寸：手機 AR 測量（模擬 WebXR 裝置；真實手機需實機測試）
    FAKE_XR = (Path(__file__).resolve().parent / "fake_webxr.js").read_text(encoding="utf-8")

    def bare_draft(title):
        S = H(T["seller"])
        iid = j(api.post("/api/seller/items", headers=S, json={"listing_type": "sell"}))["id"]
        j(api.patch(f"/api/seller/items/{iid}", headers=S, json={
            "title": f"{title} {STAMP}", "category_id": cats["fan"], "price": 300, "seller_condition": 4,
            "usage_period": "1to2", "has_manual": True, "accessories": "full", "function_status": "normal"}))
        j(api.post(f"/api/seller/items/{iid}/photos", headers=S, files={"file": ("p.jpg", PHOTO, "image/jpeg")}, data={"kind": "photo"}))
        return iid

    def xr_page(vp, mode):
        ctx, page, errs = new_page(browser, vp, "seller")
        ctx.add_init_script(f"window.__XR_MODE__ = {json.dumps(mode)};")
        ctx.add_init_script(FAKE_XR)
        return ctx, page, errs

    def dims_of(iid):
        return j(api.get(f"/api/items/{iid}", headers=H(T["seller"])))["dims"]

    def to_measure(page, iid, pick="camera"):
        """上架表單 Step 2 選「AR 測量」（ar）或「對準物／使用手機測量」（camera）→ 按「開始測量」進入測量頁。"""
        page.goto(f"{B}/#/sell/{iid}?step=1")
        settle(page)
        page.click(f"[data-m='{pick}']")
        settle(page, 400)
        page.click("#cam-start")
        page.wait_for_selector("#m-ar-start" if pick == "ar" else "[data-ref]", timeout=10000)
        settle(page, 300)

    for vp in VIEWPORTS:
        section(f"3. 實際操作流程：商品尺寸與手機測量（{'電腦版' if vp == 'desktop' else '手機版'}，模擬 WebXR 裝置）")
        # 不支援 AR（沒有 WebXR、有 WebXR 但不支援 AR）：測量頁只提供參考物拍照，並說明原因
        for mode, why in (("none", "沒有 WebXR"), ("no-ar", "裝置不支援 AR 工作階段")):
            iid = bare_draft(f"AR 不支援 {mode} {vp}")
            ctx, page, errs = xr_page(vp, mode)
            page.goto(f"{B}/#/sell/{iid}?step=1")
            settle(page)
            page.click("[data-m='camera']")
            settle(page, 400)
            g = page.inner_text("#camera-panel")
            check(f"[{vp}] 不支援 AR（{why}）：Step 2 說明參考物拍照、不提 AR", "有參考物說明、沒有 AR 說明、有「開始測量」",
                  g.split("\n")[0][:40], "參考物" in g and "支援 AR" not in g and page.inner_text("#cam-start") == "開始測量")
            page.click("#cam-start")
            page.wait_for_selector("[data-ref]", timeout=10000)
            settle(page, 300)
            check(f"[{vp}] 不支援 AR（{why}）：測量頁說明原因、只提供參考物拍照", "#m-ar-na 有原因、沒有 AR 按鈕、2 種參考物（A4、卡片）",
                  page.inner_text("#m-ar-na")[:50] if page.locator("#m-ar-na").count() else "無",
                  page.locator("#m-ar-na").count() == 1 and page.locator("#m-ar-start").count() == 0 and page.locator("[data-ref]").count() == 2)
            if mode == "none":
                inspect_page(page, errs, f"[{vp}] 測量頁（不支援 AR）畫面正常", f"{vp}_measure_no_ar")
            page.click("#m-manual")
            settle(page)
            page.click("[data-m='manual']")
            settle(page, 400)
            check(f"[{vp}] 不支援 AR（{why}）可以改用手動輸入", "顯示手動輸入欄位、方式 manual",
                  f"{page.locator('#manual-panel input').count()} 欄位 / {dims_of(iid)['method']}",
                  page.locator("#manual-panel input").count() == 3 and dims_of(iid)["method"] == "manual")
            ctx.close()

        # 拒絕相機權限（AR）
        iid = bare_draft(f"AR 拒絕權限 {vp}")
        ctx, page, errs = xr_page(vp, "deny")
        to_measure(page, iid, "ar")
        page.click("#m-ar-start")
        settle(page, 500)
        txt = page.inner_text("#m-ar") if page.locator("#m-ar").count() else ""
        d = dims_of(iid)
        check(f"[{vp}] 拒絕相機權限：顯示清楚的錯誤、不儲存任何尺寸", "含「相機權限」、status failed、沒有數值",
              f"{'相機權限' in txt} / {d['status']} / {d['length']}", "相機權限" in txt and d["status"] == "failed" and d["length"] is None)
        inspect_page(page, errs + [], f"[{vp}] 拒絕相機權限的畫面正常", f"{vp}_dims_ar_denied")
        page.click("#m-manual")
        settle(page)
        check(f"[{vp}] 回到表單後顯示上次手機測量未完成", "含「沒有完成」", page.inner_text("#mpanel")[:40].replace("\n", " "),
              "沒有完成" in page.inner_text("#mpanel"))
        page.click("[data-m='manual']")
        settle(page, 400)
        page.fill("#d-length", "50")
        page.fill("#d-width", "40")
        page.fill("#d-height", "30")
        page.click("#next")
        settle(page)
        d = dims_of(iid)
        check(f"[{vp}] 拒絕權限後改用手動輸入，可以完成尺寸並進入下一步", "50×40×30、manual、Step 3",
              f"{d['length']}×{d['width']}×{d['height']}、{d['method']}", (d["length"], d["width"], d["height"], d["method"]) == (50, 40, 30, "manual")
              and "STEP 3 / 4" in page.inner_text("#view").upper())
        ctx.close()

        # 支援 AR 的裝置：測量頁中的 AR 完整流程（點選兩端量長、寬；垂直射線量高；重新測量；確認尺寸）
        iid = bare_draft(f"AR 測量 {vp}")
        ctx, page, errs = xr_page(vp, "device")
        page.goto(f"{B}/#/sell/{iid}?step=1")
        settle(page)
        labels = [page.inner_text(f".method-card[data-m='{m}'] strong") for m in ("manual", "ar", "camera")]
        check(f"[{vp}] 支援 AR 的裝置：Step 2 一開始就有三個選項", "手動填寫、AR 測量、對準物測量", "、".join(labels),
              page.locator(".method-card").count() == 3 and labels == ["手動填寫", "AR 測量", "對準物測量"])
        page.click("[data-m='camera']")
        settle(page, 400)
        check(f"[{vp}] 選「對準物測量」：說明參考物拍照、記錄為 mobile_photo", "含「參考物」、mobile_photo",
              f"{page.inner_text('#camera-panel')[:30]} / {dims_of(iid)['method']}",
              "參考物" in page.inner_text("#camera-panel") and dims_of(iid)["method"] == "mobile_photo")
        page.click("[data-m='ar']")
        settle(page, 400)
        check(f"[{vp}] 改選「AR 測量」：說明偵測地面、不需參考物，記錄為 mobile_ar", "含「偵測地面」、mobile_ar",
              f"{page.inner_text('#camera-panel')[:30]} / {dims_of(iid)['method']}",
              "偵測地面" in page.inner_text("#camera-panel") and dims_of(iid)["method"] == "mobile_ar")
        page.click("#cam-start")
        page.wait_for_selector("#m-ar-start", timeout=10000)
        check(f"[{vp}] 測量頁只顯示 AR 測量（不顯示參考物拍照）", "有 AR 按鈕、沒有參考物選項", page.inner_text("#m-ar-start"),
              page.inner_text("#m-ar-start") == "開始 AR 測量" and page.locator("[data-ref]").count() == 0)
        page.click("#m-ar-start")
        page.wait_for_selector(".ar-overlay", timeout=5000)
        page.wait_for_timeout(200)
        check(f"[{vp}] 開始測量後進入 AR 畫面（進度、長寬高、準心、重新測量）", "步驟 1 / 3：長度",
              page.inner_text("#ar-prog"), "步驟 1 / 3：長度" in page.inner_text("#ar-prog")
              and page.locator(".ar-steps li").count() == 3 and page.locator("#ar-restart").count() == 1)

        def tap(x, y, z):
            page.evaluate(f"window.__xr.hit = {{x:{x}, y:{y}, z:{z}}}")
            page.wait_for_timeout(80)
            page.evaluate("window.__xr.select()")
            page.wait_for_timeout(60)

        def measure_all(length=0.6, width=0.4, height=0.3):
            tap(0, 0, -1)
            page.evaluate(f"window.__xr.hit = {{x:{length / 2}, y:0, z:-1}}")
            page.wait_for_timeout(80)
            live = page.inner_text("#ar-live")
            tap(length, 0, -1)
            tap(0, 0, -1)
            tap(0, 0, -1 - width)
            tap(0, 0, -1)  # 高度：先點底部地面
            page.evaluate(f"window.__xr.hit = null; window.__xr.lookAt([0.5, 1.3, 0.2], [0, {height}, -1])")
            page.wait_for_timeout(150)
            hlive = page.inner_text("#ar-live")
            page.evaluate("window.__xr.select()")
            page.wait_for_timeout(100)
            return live, hlive

        live, hlive = measure_all()
        check(f"[{vp}] AR 畫面即時顯示正在量的長度與高度", "長度 30 cm（量到一半）、高度 30 cm", f"{live} / {hlive}",
              "30" in live and "30" in hlive)
        res = page.inner_text("#ar-result")
        check(f"[{vp}] 量完三邊顯示測量結果與確認／重新測量按鈕", "長 60、寬 40、高 30", res.replace("\n", " "),
              all(x in res for x in ("長：60 cm", "寬：40 cm", "高：30 cm")) and page.locator("#ar-confirm").is_visible())
        page.screenshot(path=str(SHOTS / f"{vp}_dims_ar_review.png"))
        page.click("#ar-redo")
        page.wait_for_timeout(150)
        check(f"[{vp}] 重新測量：清除結果回到第 1 步", "步驟 1 / 3", page.inner_text("#ar-prog"),
              "步驟 1 / 3" in page.inner_text("#ar-prog") and not page.locator("#ar-review").is_visible())
        page.evaluate("window.__xr.lookAt([0, 1.2, 0], [0, 0, -1])")
        measure_all(0.612, 0.4, 0.3)
        check(f"[{vp}] 尚未確認前不會儲存尺寸", "資料庫沒有尺寸", str(dims_of(iid)["length"]), dims_of(iid)["length"] is None)
        page.click("#ar-confirm")
        page.wait_for_function(f"location.hash.startsWith('#/sell/{iid}')", timeout=10000)
        settle(page)
        d = dims_of(iid)
        check(f"[{vp}] 確認尺寸後儲存三個尺寸、測量方式（AR）與時間", "61.2×40×30、mobile_ar、completed、有時間",
              f"{d['length']}×{d['width']}×{d['height']}、{d['method']}、{d['status']}、{bool(d['measured_at'])}",
              (d["length"], d["width"], d["height"], d["method"], d["status"]) == (61.2, 40, 30, "mobile_ar", "completed") and bool(d["measured_at"]))
        check(f"[{vp}] 確認後帶回表單，顯示已確認的 AR 測量結果", "含「已確認的測量結果」「手機 AR 測量」與 61.2 cm",
              page.inner_text("#mpanel")[:60].replace("\n", " "),
              all(x in page.inner_text("#mpanel") for x in ("已確認的測量結果", "手機 AR 測量", "61.2")) and page.locator(".ar-overlay").count() == 0)
        inspect_page(page, errs, f"[{vp}] 手機測量完成畫面正常", f"{vp}_dims_ar_done")

        # AR 中斷：不留下任何數值，已確認的尺寸保留
        page.click("#cam-start")
        page.wait_for_selector("#m-ar-start", timeout=10000)
        check(f"[{vp}] 重新測量時測量頁顯示目前已儲存的尺寸", "含 61.2×40×30", page.inner_text("#m-saved") if page.locator("#m-saved").count() else "無",
              page.locator("#m-saved").count() == 1 and "61.2×40×30" in page.inner_text("#m-saved"))
        page.click("#m-ar-start")
        page.wait_for_selector(".ar-overlay", timeout=5000)
        tap(0, 0, -1)
        page.evaluate("window.__xr.interrupt()")
        settle(page, 400)
        d = dims_of(iid)
        check(f"[{vp}] 重新測量途中 AR 中斷：顯示錯誤，保留先前確認的尺寸", "含「中斷」、仍是 61.2 / completed",
              f"{'中斷' in page.inner_text('#view')} / {d['length']} / {d['status']}",
              page.locator("#m-ar-error").count() == 1 and "中斷" in page.inner_text("#m-ar-error") and d["length"] == 61.2 and d["status"] == "completed")

        # 回到表單切換為手動輸入：需確認，AR 數值清除
        page.click("#m-back")
        settle(page)
        page.click("[data-m='manual']")
        page.wait_for_selector("#cd-ok", timeout=5000)
        check(f"[{vp}] 切換測量方式前提醒會清除目前尺寸", "對話框含 61.2×40×30 cm", page.inner_text("#modal-root")[:60].replace("\n", " "),
              "61.2×40×30 cm" in page.inner_text("#modal-root"))
        page.click("#cd-ok")
        settle(page, 400)
        d = dims_of(iid)
        vals = [page.input_value(f"#d-{k}") for k in ("length", "width", "height")]
        check(f"[{vp}] 切換後不混用舊資料：AR 數值清除、手動欄位為空", "None / manual / 三個空欄位",
              f"{d['length']} / {d['method']} / {vals}", d["length"] is None and d["measured_at"] is None and d["method"] == "manual" and vals == ["", "", ""])
        ctx.close()

    # 商品詳細頁：顯示長、寬、高與測量方式（買家）
    S = H(T["seller"])
    iid = bare_draft("AR 詳細頁")
    j(api.put(f"/api/seller/items/{iid}/dimensions/method", headers=S, json={"method": "mobile_ar"}))
    j(api.post(f"/api/seller/items/{iid}/ar-measurement", headers=S, json={"length_cm": 61.2, "width_cm": 40, "height_cm": 30}))
    j(api.post(f"/api/seller/items/{iid}/ai/describe", headers=S))
    j(api.patch(f"/api/seller/items/{iid}", headers=S, json={"description_confirmed": True}))
    j(api.post(f"/api/seller/items/{iid}/submit", headers=S))
    j(reviewer().post(f"/api/reviewer/items/{iid}/approve", json={}))
    for vp in VIEWPORTS:
        ctx, page, errs = new_page(browser, vp, "buyer")
        page.goto(f"{B}/#/item/{iid}")
        settle(page)
        txt = page.inner_text("#item-dims")
        check(f"[{vp}] 商品詳細頁顯示長、寬、高與測量方式", "長：61.2 cm、寬：40 cm、高：30 cm、手機 AR 測量", txt.replace("\n", " "),
              all(x in txt for x in ("長：61.2 cm", "寬：40 cm", "高：30 cm", "手機 AR 測量")))
        inspect_page(page, errs, f"[{vp}] 商品詳細頁（尺寸）正常", f"{vp}_dims_item_detail")
        ctx.close()
    browser.close()

    # ------------------------------------------------ 4. 以模擬相機實際掃描 QR Code
    # 把取貨 QR Code 做成 Y4M 影片，讓 Edge 當成相機畫面；測試「開啟相機 → 解碼 → 查詢訂單」整條路徑
    section("4. Staff 以相機掃描 QR Code（模擬相機畫面）")
    import qrcode
    scan_item = available("UI 相機掃描")
    sres = j(api.post("/api/buyer/reservations", headers=H(T["buyer"]), json={"item_id": scan_item}))
    W_, H_ = 640, 480
    qimg = qrcode.make(sres["qr"]["code"], box_size=6, border=4).convert("L").resize((400, 400), Image.NEAREST)
    frame = Image.new("L", (W_, H_), 255)
    frame.paste(qimg, ((W_ - 400) // 2, (H_ - 400) // 2))
    y4m = SHOTS / "_qr_camera.y4m"
    with open(y4m, "wb") as f:
        f.write(f"YUV4MPEG2 W{W_} H{H_} F15:1 Ip A1:1 C420jpeg\n".encode())
        chroma = bytes([128]) * ((W_ // 2) * (H_ // 2))
        for _ in range(15):
            f.write(b"FRAME\n" + frame.tobytes() + chroma + chroma)
    cam_browser = p.chromium.launch(channel="msedge", args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                                                            f"--use-file-for-fake-video-capture={y4m}"])
    for vp in VIEWPORTS:
        ctx = cam_browser.new_context(**VIEWPORTS[vp], permissions=["camera"])
        ctx.add_init_script(f"localStorage.setItem('dx_token', {json.dumps(T['staff'])})")
        # 封鎖所有外部網址（模擬 Open Day 現場沒有對外網路）：掃描元件必須由本站提供
        blocked = []
        ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1|localhost).*"), lambda route: (blocked.append(route.request.url), route.abort()))
        page = ctx.new_page()
        page.goto(f"{B}/#/staff")
        settle(page)
        decoder = page.evaluate("'BarcodeDetector' in window ? 'BarcodeDetector' : 'jsQR'")
        page.click("#cam")
        try:
            page.wait_for_function(f"document.querySelector('#result') && document.querySelector('#result').innerText.includes('#{sres['id']}')",
                                   timeout=20000)
            got = page.inner_text("#result")[:40].replace("\n", " ")
            ok = True
        except Exception as e:  # noqa: BLE001
            got, ok = f"20 秒內沒有解碼成功（{type(e).__name__}）", False
        check(f"[{vp}] 相機掃描取貨 QR 並查到訂單 #{sres['id']}（解碼器：{decoder}）", "顯示該訂單", got, ok)
        check(f"[{vp}] 相機掃描只查詢、不核銷", "token 仍 active",
              j(api.post("/api/staff/scan", headers=H(T["staff"]), json={"code": sres["qr"]["code"]}))["token_status"],
              j(api.post("/api/staff/scan", headers=H(T["staff"]), json={"code": sres["qr"]["code"]}))["token_status"] == "active")
        cdn = [u for u in blocked if "fonts.g" not in u]
        check(f"[{vp}] 相機掃描不依賴外部 CDN（外部網路全部封鎖）", "沒有嘗試連外部掃描元件", cdn or "無", not cdn)
        page.screenshot(path=str(SHOTS / f"{vp}_camera_scan.png"))
        ctx.close()
    cam_browser.close()

    # ------------------------------------------------ 5. 倉庫報到機以相機掃描入庫 QR Code（模擬相機畫面）
    section("5. 倉庫報到機以相機掃描入庫 QR Code（模擬相機畫面）")
    for vp in VIEWPORTS:
        cid, ccode = listed(f"UI 相機報到 {vp}")
        qimg = qrcode.make(ccode, box_size=6, border=4).convert("L").resize((400, 400), Image.NEAREST)
        frame = Image.new("L", (W_, H_), 255)
        frame.paste(qimg, ((W_ - 400) // 2, (H_ - 400) // 2))
        y4m = SHOTS / f"_checkin_camera_{vp}.y4m"
        with open(y4m, "wb") as f:
            f.write(f"YUV4MPEG2 W{W_} H{H_} F15:1 Ip A1:1 C420jpeg\n".encode())
            chroma = bytes([128]) * ((W_ // 2) * (H_ // 2))
            for _ in range(15):
                f.write(b"FRAME\n" + frame.tobytes() + chroma + chroma)
        kb = p.chromium.launch(channel="msedge", args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                                                       f"--use-file-for-fake-video-capture={y4m}"])
        ctx = kb.new_context(**VIEWPORTS[vp], permissions=["camera"])
        ctx.add_init_script(f"localStorage.setItem('dx_token', {json.dumps(T['staff'])})")
        page = ctx.new_page()
        page.goto(f"{B}/#/checkin")
        settle(page)
        page.click("#cam")
        try:
            page.wait_for_function("document.querySelector('#gate') && document.querySelector('#gate').classList.contains('open')", timeout=20000)
            got, ok = page.inner_text("#gate-label"), True
        except Exception as e:  # noqa: BLE001
            got, ok = f"20 秒內閘門沒有開啟（{type(e).__name__}）", False
        recs = [r for r in j(api.get("/api/warehouse/checkins?status=all", headers=H(T["staff"]))) if r["item"]["id"] == cid]
        check(f"[{vp}] 相機掃描入庫 QR：報到成功、模擬閘門開啟", "閘門已開啟（模擬）、1 筆報到紀錄", f"{got}／{len(recs)} 筆",
              ok and len(recs) == 1 and recs[0]["status"] == "arrived")
        page.screenshot(path=str(SHOTS / f"{vp}_camera_checkin.png"))
        # 掃描器會在 5 秒後重新開啟：同一張 QR 仍在畫面上，再次掃描必須被拒絕，且不會產生第二筆報到
        page.wait_for_timeout(9000)
        recs = [r for r in j(api.get("/api/warehouse/checkins?status=all", headers=H(T["staff"]))) if r["item"]["id"] == cid]
        logs = [l for l in j(api.get("/api/warehouse/gate-logs", headers=H(T["staff"]))) if l["item_id"] == cid]
        check(f"[{vp}] 相機持續對著同一張 QR：只報到一次、閘門只開一次", "1 筆報到、1 次開啟",
              f"{len(recs)} 筆報到、{sum(l['opened'] for l in logs)} 次開啟、{len(logs)} 筆掃描紀錄",
              len(recs) == 1 and sum(l["opened"] for l in logs) == 1)
        ctx.close()
        kb.close()

json.dump({"base": B, "stamp": STAMP, "results": RESULTS}, open(args.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
fails = [r for r in RESULTS if not r["pass"]]
print(f"\n共 {len(RESULTS)} 項，通過 {len(RESULTS) - len(fails)}，失敗 {len(fails)}")
sys.exit(1 if fails else 0)
