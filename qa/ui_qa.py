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
args = ap.parse_args()
B = args.base.rstrip("/")
SHOTS = Path(args.shots)
SHOTS.mkdir(parents=True, exist_ok=True)
STAMP = str(int(time.time()))[-6:]
api = httpx.Client(base_url=B, timeout=60)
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
DROP = j(api.post("/api/admin/dropoff-slots", headers=H(T["admin"]), json={
    "dorm_area": "山上", "date": "2030-06-25", "start_time": "12:00", "end_time": "13:00", "capacity": 100}))
PICK = j(api.post("/api/admin/openday-slots", headers=H(T["admin"]), json={
    "date": "2030-09-12", "start_time": "10:00", "end_time": "12:00", "capacity": 100, "location": "UI 測試地點"}))


def available(title, donate=False, price=520):
    S = H(T["seller"])
    iid = j(api.post("/api/seller/items", headers=S, json={"listing_type": "donate" if donate else "sell"}))["id"]
    j(api.patch(f"/api/seller/items/{iid}", headers=S, json={
        "title": f"{title} {STAMP}", "category_id": cats["fan"], "price": 0 if donate else price, "seller_condition": 4,
        "usage_period": "1to2", "has_manual": True, "accessories": "full", "function_status": "normal"}))
    j(api.post(f"/api/seller/items/{iid}/photos", headers=S, files={"file": ("p.jpg", PHOTO, "image/jpeg")}, data={"kind": "photo"}))
    j(api.post(f"/api/seller/items/{iid}/ai/describe", headers=S))
    j(api.patch(f"/api/seller/items/{iid}", headers=S, json={"description_confirmed": True}))
    j(api.post(f"/api/seller/items/{iid}/submit", headers=S))
    a = j(api.post("/api/seller/appointments", headers=S, json={"item_id": iid, "slot_id": DROP["id"]}))["appointment"]
    j(api.post(f"/api/staff/dropoffs/{a['id']}/check-in", headers=H(T["staff"]), json={"code": a["qr"]["code"]}))
    slot = next(s for s in j(api.get("/api/staff/storage-slots?zone=山上", headers=H(T["staff"])))
                if s["code"].startswith(prefix) and not s["item_id"] and not s["planned_item_id"])
    j(api.post(f"/api/staff/items/{iid}/inspection", headers=H(T["staff"]), json={
        "length_cm": 40, "width_cm": 30, "height_cm": 90, "function_test": "passed", "grade": "B", "result": "pass",
        "storage_slot_id": slot["id"]}))
    return iid


ITEM_VIEW = available("UI 瀏覽電扇")
ITEM_FLOW = available("UI 流程電扇")
ITEM_CANCEL = available("UI 取消測試")
RES_VIEW = j(api.post("/api/buyer/reservations", headers=H(T["buyer"]), json={"item_id": ITEM_VIEW}))
draft_id = j(api.post("/api/seller/items", headers=H(T["seller"]), json={"listing_type": "sell"}))["id"]

PAGES = {
    "anon": ["market", f"item/{ITEM_VIEW}", "openday", "donate", "login"],
    "buyer": ["market", "buyer", f"pickup/{RES_VIEW['id']}", f"reserve/{ITEM_CANCEL}", "me", "transactions", "notifications"],
    "seller": ["seller", "sell", f"sell/{draft_id}", "me", "transactions"],
    "staff": ["staff"],
    "admin": ["admin"],
}
STAFF_TABS = ["scan", "dropoff", "inventory", "slots", "pickup", "walkin"]
ADMIN_TABS = ["overview", "dates", "openday", "dropoff", "slots", "cats", "items", "orders", "users", "insp", "notify", "pay", "audit"]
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
                inspect_page(page, errs, f"[{vp}] {role}：#/{pth}", f"{vp}_{role}_{pth.replace('/', '-')}")
            if role in ("staff", "admin"):
                tabs = STAFF_TABS if role == "staff" else ADMIN_TABS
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
        page.click("#go")
        settle(page)
        txt = page.inner_text("#view")
        st = j(api.get(f"/api/items/{item_id}"))["status"]
        check(f"[{vp}] 介面預訂：成功畫面＋商品變成已預訂", "顯示「選擇取貨時段」、狀態 reserved", f"{'選擇取貨時段' in txt} / {st}",
              "選擇取貨時段" in txt and st == "reserved")
        rid = j(api.get("/api/buyer/reservations", headers=H(buyer_tok)))["reservations"][0]["id"]
        # 3-3 選取貨時段
        page.goto(f"{B}/#/pickup/{rid}")
        settle(page)
        page.click(f"[data-slot='{PICK['id']}']")
        settle(page)
        slot_now = j(api.get(f"/api/buyer/reservations/{rid}", headers=H(buyer_tok)))["pickup_slot"]
        check(f"[{vp}] 介面選擇取貨時段並寫入資料庫", f"時段 #{PICK['id']}", slot_now and slot_now.get("id"),
              bool(slot_now) and slot_now.get("id") == PICK["id"])
        # 3-4 模擬付款（確認對話框）
        page.click("#pay")
        page.wait_for_selector("#cd-ok", timeout=5000)
        dialog = page.inner_text("#modal-root")
        check(f"[{vp}] 付款確認框標示為模擬交易", "包含「模擬」", dialog[:60].replace("\n", " "), "模擬" in dialog)
        page.click("#cd-ok")
        settle(page)
        pay = j(api.get(f"/api/buyer/reservations/{rid}", headers=H(buyer_tok)))["payment"]
        check(f"[{vp}] 介面模擬付款寫入資料庫", "state = paid", pay["state"], pay["state"] == "paid")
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

    # 3-7 賣家以介面刊登商品並預約入庫（電腦版與手機版）
    photo_path = SHOTS / "_upload_photo.jpg"
    photo_path.write_bytes(PHOTO)
    for vp in VIEWPORTS:
        section(f"3. 實際操作流程：賣家刊登商品（{'電腦版' if vp == 'desktop' else '手機版'}）")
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
        for k, v in (("length", "35"), ("width", "30"), ("height", "95")):
            page.fill(f"#d-{k}", v)
        page.click("#next")
        settle(page)
        for q, v in (("usage_period", "1to2"), ("has_manual", "true"), ("accessories", "full"), ("function_status", "normal")):
            page.click(f"[data-q='{q}'] [data-v='{v}']")
        page.fill("#price", "480")
        page.click("#next")
        settle(page)
        page.wait_for_function("document.querySelector('#desc') && document.querySelector('#desc').value.trim().length > 0", timeout=15000)
        page.click("#next")
        settle(page, 400)
        check(f"[{vp}] 未勾選確認描述不能送出", "仍在 Step 4", "STEP 4 / 4" in page.inner_text("#view").upper(), "STEP 4 / 4" in page.inner_text("#view").upper())
        page.check("#ok")
        page.click("#next")
        settle(page)
        it = j(api.get(f"/api/items/{sid}", headers=H(T["seller"])))
        got = (it["status"], it["title"], it["price"], len(it["photos"]), it.get("brand"), it["dims"].get("length"), it["dims"].get("height"))
        want = ("pending_inspection", title, 480, 1, "UI牌", 35, 95)
        check(f"[{vp}] 介面刊登送出：所有欄位正確寫入資料庫", str(want), str(got), got == want)
        check(f"[{vp}] 送出後導向入庫預約頁", f"#/storage/{sid}", page.url.split("#")[-1], page.url.endswith(f"#/storage/{sid}"))
        page.click(f"[data-slot='{DROP['id']}']")
        page.click("#book")
        settle(page)
        appts = [x for x in j(api.get("/api/seller/items", headers=H(T["seller"]))) if x["id"] == sid]
        ap_ = appts[0]["appointment"] if appts else None
        check(f"[{vp}] 介面預約入庫時段", "appointment booked、有入庫 QR", ap_ and ap_["status"],
              bool(ap_) and ap_["status"] == "booked" and bool(ap_.get("qr")))
        inspect_page(page, errs, f"[{vp}] 入庫預約頁正常", f"{vp}_flow_storage")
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

json.dump({"base": B, "stamp": STAMP, "results": RESULTS}, open(args.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
fails = [r for r in RESULTS if not r["pass"]]
print(f"\n共 {len(RESULTS)} 項，通過 {len(RESULTS) - len(fails)}，失敗 {len(fails)}")
sys.exit(1 if fails else 0)
