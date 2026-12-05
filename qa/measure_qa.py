"""手機相機測量頁（#/measure/:id）介面測試：Playwright + Microsoft Edge（headless）+ 假相機。

假相機播放合成的「商品正面 + 校正標記」影片（qa/synth_scene.py，箱子實際尺寸已知），
側面照片用「從相簿選擇」上傳合成照片。測試實際操作整個流程：選參考物 → 拍照 → 自動辨識 → 確認四角
→ 在照片上點兩端 → 即時結果 → 確認並帶回表單 → 後端重算後儲存；並測錯誤情況與權限。
注意：合成影像不能代表真實手機鏡頭，實際準確度需實機測試。

執行（伺服器需 DX_DEV_MODE=1）：
    python qa/measure_qa.py --base http://127.0.0.1:8010 --out measure_result.json --shots ./measure_shots
"""
import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")
from qa.synth_scene import jpeg_bytes, scene_photo, write_y4m  # noqa: E402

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
api = httpx.Client(base_url=B, timeout=60)
RESULTS, SECTION = [], [""]


def section(n):
    SECTION[0] = n
    print(f"\n## {n}")


def check(name, ok, detail=""):
    RESULTS.append({"section": SECTION[0], "name": name, "pass": bool(ok), "detail": str(detail)})
    print(("  PASS " if ok else "  FAIL ") + name + (f"  （{detail}）" if detail else ""))


def token(addr):
    r = api.post("/api/auth/request-code", json={"email": addr})
    if r.status_code == 429:
        time.sleep(31)
        r = api.post("/api/auth/request-code", json={"email": addr})
    return api.post("/api/auth/verify", json={"email": addr, "code": r.json()["dev_code"]}).json()["token"]


H = lambda t: {"Authorization": "Bearer " + t}
seller = token("seller.demo@g.nccu.edu.tw")
buyer = token("buyer.demo@g.nccu.edu.tw")


def new_item():
    it = api.post("/api/seller/items", headers=H(seller), json={"listing_type": "sell"}).json()
    api.patch(f"/api/seller/items/{it['id']}", headers=H(seller), json={"title": "QA 測量收納箱"})
    return it["id"]


# ---------- 合成照片：正面（假相機影片）與側面（相簿上傳） ----------
FRONT_W, FRONT_H, SIDE_L = 60.0, 45.0, 50.0
front, FI = scene_photo(box_w=FRONT_W, box_h=FRONT_H, ref="marker18", ref_at=(3, 24), yaw=12, pitch=6, size=(1280, 720), seed=3)
side, SI = scene_photo(box_w=SIDE_L, box_h=FRONT_H, ref="marker18", ref_at=(3, 24), yaw=-10, pitch=5, size=(1600, 1200), seed=4)
card_scene, CI = scene_photo(box_w=40, box_h=28, ref="card", ref_at=(4, 16), yaw=8, pitch=4, size=(1280, 720), seed=5)
Y4M = SHOTS / "_front.y4m"
write_y4m(front, Y4M)
CARD_Y4M = SHOTS / "_card.y4m"
write_y4m(card_scene, CARD_Y4M)
SIDE_JPG = SHOTS / "_side.jpg"
SIDE_JPG.write_bytes(jpeg_bytes(side))


def corner_err(a, b):
    return min(max(math.dist(a[(i + k) % 4], b[i]) for i in range(4)) for k in range(4))


with sync_playwright() as p:
    def launch(y4m=None, fake_ui=True):
        a = ["--use-fake-device-for-media-stream"]
        if fake_ui:
            a.append("--use-fake-ui-for-media-stream")
        if y4m:
            a.append(f"--use-file-for-fake-video-capture={y4m}")
        return p.chromium.launch(channel="msedge", args=a)

    def login_as(ctx, tok):
        # 在頁面載入前放入登入 token（App 啟動時讀取）
        # 同時記錄送出的測量資料（multipart 的 payload 欄位），供與正確答案比對
        ctx.add_init_script(f"""localStorage.setItem('dx_token', {json.dumps(tok)});
          const _f = window.fetch;
          window.fetch = (u, o) => {{ if (o && o.body instanceof FormData && o.body.get('payload')) window.__payload = o.body.get('payload'); return _f(u, o); }};""")

    def open_page(browser, tok, path):
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, has_touch=True)
        login_as(ctx, tok)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{B}/#/{path}")
        page.wait_for_selector("#view .page-title, #view .empty", timeout=15000)
        return page, errors

    def click_photo(page, sel, pt, photo_w):
        """在照片編輯器上點照片像素座標 pt。"""
        box = page.locator(sel).bounding_box()
        s = box["width"] / photo_w
        page.mouse.click(box["x"] + pt[0] * s, box["y"] + pt[1] * s)
        page.wait_for_timeout(120)

    def result_text(page):
        return page.locator("#p-result").inner_text()

    def value_of(text):
        import re
        m = re.search(r"([\d.]+)\s*cm\s*±([\d.]+)", text.replace("\n", " "))
        return (float(m.group(1)), float(m.group(2))) if m else (None, None)

    # =============== 完整流程：校正標記 18 cm ===============
    section("完整流程（校正標記 18 cm、假相機 + 相簿照片）")
    iid = new_item()
    br = launch(Y4M)
    page, errors = open_page(br, seller, f"measure/{iid}")
    check("測量頁開啟，顯示四種參考物", page.locator("[data-ref]").count() == 4)
    check("未選參考物前不能拍照", page.locator("[data-shoot=front]").is_disabled())
    check("未完成前「確認並帶回表單」不能按", page.locator("#m-confirm").is_disabled())
    page.screenshot(path=str(SHOTS / "m1_overview.png"), full_page=True)
    page.click("[data-ref=marker18]")
    check("選擇參考物後可以拍照", page.locator("[data-shoot=front]").is_enabled())

    page.click("[data-shoot=front]")
    page.wait_for_selector(".measure-cam video")
    t0 = time.time()
    found = False
    while time.time() - t0 < 40:
        txt = page.locator("#mc-msg").inner_text()
        if "偵測到參考物" in txt or "可以拍攝" in txt:
            found = True
            break
        page.wait_for_timeout(300)
    check("即時預覽偵測到參考物（含 OpenCV 載入）", found, f"{time.time() - t0:.1f} 秒；訊息：{page.locator('#mc-msg').inner_text()}")
    check("偵測狀態燈「參考物」亮起", "on" in (page.locator('[data-c="ref"]').get_attribute("class") or ""))
    page.screenshot(path=str(SHOTS / "m2_camera.png"))
    page.click("#mc-shot")
    page.wait_for_selector("#c-editor .pe-canvas")
    page.wait_for_function("document.querySelector('#c-status').textContent.trim().length > 0 && !document.querySelector('#c-status').textContent.includes('辨識參考物中')", timeout=30000)
    st = page.locator("#c-status").inner_text()
    check("拍照後自動找到參考物", "已自動找到參考物" in st, st)
    check("相機已關閉（沒有殘留的相機畫面）", page.locator(".cam-overlay").count() == 0)
    page.screenshot(path=str(SHOTS / "m3_corners.png"), full_page=True)
    page.click("#c-ok")

    # 寬：箱子左右兩端（中間高度）
    page.wait_for_selector("#p-editor .pe-canvas")
    check("進入量「寬」", "量「寬」" in page.locator("h1").inner_text())
    click_photo(page, "#p-editor .pe-canvas", FI["box"]["left_mid"], 1280)
    check("放一個點時提示 1 / 2", "1 / 2" in result_text(page))
    click_photo(page, "#p-editor .pe-canvas", FI["box"]["right_mid"], 1280)
    w_cm, w_err = value_of(result_text(page))
    check("寬：即時顯示由照片算出的數值與估計誤差", w_cm is not None, result_text(page))
    check("寬：實際誤差在估計誤差內", w_cm is not None and abs(w_cm - FRONT_W) <= max(w_err, 0.3),
          f"{w_cm} ±{w_err}（實際 {FRONT_W}）")
    page.screenshot(path=str(SHOTS / "m4_points.png"), full_page=True)

    # 拖曳點時出現放大鏡
    box = page.locator("#p-editor .pe-canvas").bounding_box()
    s = box["width"] / 1280
    rx, ry = FI["box"]["right_mid"]
    page.mouse.move(box["x"] + rx * s, box["y"] + ry * s)
    page.mouse.down()
    page.mouse.move(box["x"] + rx * s - 6, box["y"] + ry * s, steps=3)
    loupe = page.locator(".pe-loupe").is_visible()
    page.screenshot(path=str(SHOTS / "m5_loupe.png"))
    page.mouse.move(box["x"] + rx * s, box["y"] + ry * s, steps=3)
    page.mouse.up()
    check("拖曳點時顯示放大鏡，放開後隱藏", loupe and not page.locator(".pe-loupe").is_visible())

    # 錯誤：兩點太近
    page.click("#p-clear")
    # 點 A、B 後把 B 拖到 A 旁邊（直接點在 A 附近會被當成拖曳 A）
    click_photo(page, "#p-editor .pe-canvas", (300, 300), 1280)
    click_photo(page, "#p-editor .pe-canvas", (700, 300), 1280)
    box = page.locator("#p-editor .pe-canvas").bounding_box()
    s = box["width"] / 1280
    page.mouse.move(box["x"] + 700 * s, box["y"] + 300 * s)
    page.mouse.down()
    page.mouse.move(box["x"] + 302 * s, box["y"] + 301 * s, steps=6)
    page.mouse.up()
    page.wait_for_timeout(150)
    check("兩點太近時顯示原因、不給數字", page.locator("#p-error").count() == 1 and "太近" in result_text(page), result_text(page))
    page.click("#p-next")
    page.wait_for_timeout(300)
    check("不可靠時不能進入下一邊", "量「寬」" in page.locator("h1").inner_text())
    page.click("#p-clear")
    click_photo(page, "#p-editor .pe-canvas", FI["box"]["left_mid"], 1280)
    click_photo(page, "#p-editor .pe-canvas", FI["box"]["right_mid"], 1280)
    page.click("#p-next")

    # 高
    page.wait_for_function("document.querySelector('h1').textContent.includes('量「高」')")
    click_photo(page, "#p-editor .pe-canvas", FI["box"]["top_mid"], 1280)
    click_photo(page, "#p-editor .pe-canvas", FI["box"]["bottom_mid"], 1280)
    h_cm, h_err = value_of(result_text(page))
    check("高：實際誤差在估計誤差內", h_cm is not None and abs(h_cm - FRONT_H) <= max(h_err, 0.3), f"{h_cm} ±{h_err}（實際 {FRONT_H}）")
    page.click("#p-next")
    page.wait_for_selector("[data-plan=front]")
    check("正面完成後回到總覽並標示完成", "完成" in page.locator("[data-plan=front] .badge").inner_text())
    check("只拍一張時還不能確認（長、寬、高需不同照片）", page.locator("#m-confirm").is_disabled())

    # 側面：從相簿選擇
    page.click("[data-shoot=side]")
    page.wait_for_selector("#mc-file", state="attached")
    page.set_input_files("#mc-file", str(SIDE_JPG))
    page.wait_for_selector("#c-editor .pe-canvas")
    page.wait_for_function("!document.querySelector('#c-status').textContent.includes('辨識參考物中')", timeout=30000)
    check("相簿照片也能自動找到參考物", "已自動找到參考物" in page.locator("#c-status").inner_text(), page.locator("#c-status").inner_text())
    page.click("#c-ok")
    page.wait_for_selector("#p-editor .pe-canvas")
    click_photo(page, "#p-editor .pe-canvas", SI["box"]["left_mid"], 1600)
    click_photo(page, "#p-editor .pe-canvas", SI["box"]["right_mid"], 1600)
    l_cm, l_err = value_of(result_text(page))
    check("長：實際誤差在估計誤差內", l_cm is not None and abs(l_cm - SIDE_L) <= max(l_err, 0.3), f"{l_cm} ±{l_err}（實際 {SIDE_L}）")
    page.click("#p-next")
    page.wait_for_selector("#m-result")
    check("長寬高都完成後顯示結果與誤差說明", "估計誤差" in page.locator("#m-result").inner_text())
    check("可以按「確認並帶回表單」", page.locator("#m-confirm").is_enabled())
    page.screenshot(path=str(SHOTS / "m6_result.png"), full_page=True)

    # 換參考物會先確認
    page.click("[data-ref=a4]")
    page.wait_for_selector("#modal-root .modal, #modal-root [role=dialog], #modal-root button", timeout=5000)
    check("已有照片時更換參考物會先詢問", "重新拍照" in page.locator("#modal-root").inner_text())
    cancel = page.locator("#modal-root button", has_text="取消")
    (cancel.first if cancel.count() else page.locator("#modal-root button").first).click()
    page.wait_for_timeout(300)
    check("取消後保留原本的結果", page.locator("#m-result").count() == 1)

    # 送出
    page.click("#m-confirm")
    page.wait_for_function(f"location.hash.startsWith('#/sell/{iid}')", timeout=20000)
    check("確認後帶回上架表單（尺寸步驟）", "step=1" in page.evaluate("location.hash"), page.evaluate("location.hash"))
    dims = api.get(f"/api/items/{iid}", headers=H(seller)).json()["dims"]
    check("後端已儲存為手機相機測量的正式尺寸",
          dims["method"] == "mobile_photo" and dims["status"] == "completed" and (dims["length"], dims["width"], dims["height"]) == (l_cm, w_cm, h_cm),
          dims)
    payload = json.loads(page.evaluate("window.__payload || '{}'"))
    ph = payload.get("photos", [])
    check("上傳的照片尺寸與假相機一致（點位以照片像素為準）", ph and (ph[0]["width"], ph[0]["height"]) == (1280, 720), [(x["width"], x["height"]) for x in ph])
    if ph:
        ce0, ce1 = corner_err(ph[0]["corners"], FI["ref"]), corner_err(ph[1]["corners"], SI["ref"])
        check("自動辨識的參考物角點誤差 ≤ 3 px", ce0 <= 3 and ce1 <= 3, f"正面 {ce0:.2f} px、側面 {ce1:.2f} px")
        check("角點來源標記為自動辨識", [x["corner_source"] for x in ph] == ["auto", "auto"])
    check("流程中沒有 JavaScript 錯誤", not errors, errors)
    page.context.close()
    br.close()

    # =============== 工作人員品管時看到測量照片（參考物框與量測線） ===============
    section("工作人員品管：測量照片比對")
    if not args.reviewer_pass:
        check("需要審核帳號密碼（--reviewer-pass 或 DX_QA_REVIEWER_PASS）才能測這一段", False, "未提供")
    else:
        S = H(seller)
        cats = {x["slug"]: x["id"] for x in api.get("/api/categories").json()}
        api.patch(f"/api/seller/items/{iid}", headers=S, json={
            "category_id": cats["storage_box"], "price": 200, "seller_condition": 4, "usage_period": "1to2",
            "has_manual": False, "accessories": "full", "function_status": "not_applicable"})
        api.post(f"/api/seller/items/{iid}/photos", headers=S, files={"file": ("p.jpg", jpeg_bytes(front), "image/jpeg")}, data={"kind": "photo"})
        api.post(f"/api/seller/items/{iid}/ai/describe", headers=S)
        api.patch(f"/api/seller/items/{iid}", headers=S, json={"description_confirmed": True})
        r = api.post(f"/api/seller/items/{iid}/submit", headers=S)
        check("用手機相機測量的商品可以送出審核", r.status_code == 200, r.text[:120])
        rv = httpx.Client(base_url=B, timeout=60, headers={"X-Requested-With": "XMLHttpRequest"})
        rv.post("/api/reviewer/login", json={"username": args.reviewer_user, "password": args.reviewer_pass})
        rv.post(f"/api/reviewer/items/{iid}/approve", json={})
        staff = token("staff@g.nccu.edu.tw")
        code = api.get(f"/api/seller/items/{iid}/checkin", headers=S).json()["qr"]["code"]
        rec = api.post("/api/warehouse/scan", headers=H(staff), json={"code": code}).json()["record"]
        slot = next(s for s in api.get("/api/staff/storage-slots", headers=H(staff)).json() if not s["item_id"])
        api.post(f"/api/warehouse/checkins/{rec['id']}/confirm", headers=H(staff), json={"storage_slot_id": slot["id"]})
        check("商品已入庫、等待品管", api.get(f"/api/items/{iid}", headers=H(staff)).json()["status"] == "stored")
        # 測量照片不是公開網址：沒有登入不能取得
        ref = api.get(f"/api/items/{iid}", headers=H(staff)).json()["ai_reference"]["photo"]
        url = ref["photos"][0]["url"]
        check("測量照片沒有登入時無法取得", api.get(url).status_code == 401, api.get(url).status_code)
        check("其他使用者無法取得別人的測量照片", api.get(url, headers=H(buyer)).status_code in (403, 404))
        br = launch(None)
        ctx = br.new_context(viewport={"width": 1366, "height": 900})
        login_as(ctx, staff)
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{B}/#/staff")
        page.wait_for_selector("[data-tab='inspect']", timeout=15000)
        page.click("[data-tab='inspect']")
        page.wait_for_selector(f"[data-insp='{iid}']", timeout=15000)
        page.click(f"[data-insp='{iid}']")
        page.wait_for_function("[...document.querySelectorAll('.mphoto')].length === 2 && [...document.querySelectorAll('.mphoto')].every(c => c.width > 0)", timeout=15000)
        txt = page.locator("#insp-area").inner_text()
        check("品管頁顯示參考物拍照測量的長寬高、誤差與角點來源",
              all(x in txt for x in ("參考物拍照測量", "校正標記 18 cm", f"長 {l_cm} cm", "自動辨識")), txt[txt.find("參考物拍照"):][:120])
        check("品管頁畫出 2 張測量照片（參考物框與量測線）", page.locator(".mphoto").count() == 2)
        page.locator("#mphotos").screenshot(path=str(SHOTS / "m8_staff_photos.png"))
        check("品管頁沒有 JavaScript 錯誤", not errors, errors)
        ctx.close()
        br.close()

    # =============== 卡片：不自動辨識，手動對準 ===============
    section("卡片（手動對準四角）")
    iid2 = new_item()
    br = launch(CARD_Y4M)
    page, errors = open_page(br, seller, f"measure/{iid2}")
    page.click("[data-ref=card]")
    page.click("[data-shoot=front]")
    page.wait_for_selector(".measure-cam video")
    page.wait_for_function("document.querySelector('#mc-msg').textContent.includes('卡片')", timeout=15000)
    check("預覽時說明卡片要拍照後手動對準", "手動對準" in page.locator("#mc-msg").inner_text(), page.locator("#mc-msg").inner_text())
    page.click("#mc-shot")
    page.wait_for_selector("#c-editor .pe-canvas")
    page.wait_for_timeout(300)
    check("拍照後請使用者手動對準卡片", "請手動對準卡片" in page.locator("#c-status").inner_text())
    # 把預設在中央的四個角拖到卡片的四個角
    box = page.locator("#c-editor .pe-canvas").bounding_box()
    s = box["width"] / 1280
    w, h = 1280, 720
    sz = min(w, h) * 0.18
    start = [(w / 2 - sz, h / 2 - sz), (w / 2 + sz, h / 2 - sz), (w / 2 + sz, h / 2 + sz), (w / 2 - sz, h / 2 + sz)]
    for (sx, sy), (tx, ty) in zip(start, CI["ref"]):
        page.mouse.move(box["x"] + sx * s, box["y"] + sy * s)
        page.mouse.down()
        page.mouse.move(box["x"] + tx * s, box["y"] + ty * s, steps=8)
        page.mouse.up()
        page.wait_for_timeout(80)
    page.screenshot(path=str(SHOTS / "m7_card_corners.png"), full_page=True)
    check("對準後沒有角點錯誤提示", page.locator("#c-check").inner_text().strip() == "", page.locator("#c-check").inner_text())
    page.click("#c-ok")
    page.wait_for_selector("#p-editor .pe-canvas")
    click_photo(page, "#p-editor .pe-canvas", CI["box"]["left_mid"], 1280)
    click_photo(page, "#p-editor .pe-canvas", CI["box"]["right_mid"], 1280)
    c_cm, c_err = value_of(result_text(page))
    # 手動拖曳的精度受觸控座標取整影響（畫面 1 px ≈ 照片 4 px），結果應落在估計誤差內或被判為不可靠
    ok = (c_cm is not None and abs(c_cm - 40) <= max(c_err, 0.3)) or page.locator("#p-error").count() == 1
    check("卡片手動對準後的寬：落在估計誤差內，或明確判為不可靠", ok, result_text(page))
    check("卡片流程沒有 JavaScript 錯誤", not errors, errors)
    page.context.close()
    br.close()

    # =============== 其他參考物與拍攝條件（假相機） ===============
    section("其他參考物與拍攝條件（假相機）")

    def camera_case(name, ref, img, info, true_w, expect_found=True):
        """假相機播放 img：選參考物 → 即時預覽 → 拍照 → 辨識 → 量寬，回傳測量頁物件以便追加檢查。"""
        y4m = SHOTS / f"_{name}.y4m"
        write_y4m(img, y4m)
        br = launch(y4m)
        page, errs = open_page(br, seller, f"measure/{new_item()}")
        page.click(f"[data-ref={ref}]")
        page.click("[data-shoot=front]")
        page.wait_for_selector(".measure-cam video")
        t0, msg = time.time(), ""
        while time.time() - t0 < 30:
            msg = page.locator("#mc-msg").inner_text()
            if ("偵測到參考物" in msg or "可以拍攝" in msg) if expect_found else ("太暗" in msg):
                break
            page.wait_for_timeout(300)
        page.screenshot(path=str(SHOTS / f"m9_{name}_camera.png"))
        live_msg = msg
        page.click("#mc-shot")
        page.wait_for_selector("#c-editor .pe-canvas")
        page.wait_for_function("!document.querySelector('#c-status').textContent.includes('辨識參考物中')", timeout=30000)
        status = page.locator("#c-status").inner_text()
        result = (None, None)
        if expect_found and "已自動找到參考物" in status:
            page.click("#c-ok")
            page.wait_for_selector("#p-editor .pe-canvas")
            w = info["size"][0]
            click_photo(page, "#p-editor .pe-canvas", info["box"]["left_mid"], w)
            click_photo(page, "#p-editor .pe-canvas", info["box"]["right_mid"], w)
            result = value_of(result_text(page))
            page.screenshot(path=str(SHOTS / f"m9_{name}_points.png"), full_page=True)
        return br, page, errs, live_msg, status, result

    # A4 白紙（放在箱子正面）
    img, info = scene_photo(box_w=80, box_h=55, ref="a4", ref_at=(4, 28), yaw=10, pitch=5, size=(1280, 720), seed=7)
    br, page, errs, live, status, (cm, err) = camera_case("a4", "a4", img, info, 80)
    check("A4：即時預覽偵測到 A4 紙", "偵測到參考物" in live or "可以拍攝" in live, live)
    check("A4：拍照後自動找到 A4 紙", "已自動找到參考物" in status, status)
    check("A4：量寬的實際誤差在估計誤差內", cm is not None and abs(cm - 80) <= max(err, 0.3), f"{cm} ±{err}（實際 80）")
    check("A4 流程沒有 JavaScript 錯誤", not errs, errs)
    page.context.close(); br.close()

    # 小標記 10 cm（量小東西）
    img, info = scene_photo(box_w=30, box_h=22, ref="marker10", ref_at=(2, 10.5), yaw=-12, pitch=8, size=(1280, 720), seed=8)
    br, page, errs, live, status, (cm, err) = camera_case("marker10", "marker10", img, info, 30)
    check("小標記 10 cm：拍照後自動找到", "已自動找到參考物" in status, status)
    check("小標記 10 cm：量寬的實際誤差在估計誤差內", cm is not None and abs(cm - 30) <= max(err, 0.3), f"{cm} ±{err}（實際 30）")
    page.context.close(); br.close()

    # 光線不足：畫面太暗時提示，且不會自動給出參考物位置
    from PIL import ImageEnhance
    img, info = scene_photo(box_w=60, box_h=45, ref="marker18", ref_at=(3, 24), yaw=12, pitch=6, size=(1280, 720), seed=9)
    dark = ImageEnhance.Brightness(img).enhance(0.1)
    br, page, errs, live, status, _ = camera_case("dark", "marker18", dark, info, 60, expect_found=False)
    check("太暗：即時預覽提示光線不足", "太暗" in live, live)
    check("太暗：拍照後不自動給位置，說明原因並可手動對準", "沒有自動找到參考物" in status and "太暗" in status, status)
    page.context.close(); br.close()

    # =============== 錯誤情況與權限 ===============
    section("錯誤情況與權限")
    br = launch(None, fake_ui=False)
    ctx = br.new_context(viewport={"width": 390, "height": 844})
    ctx.grant_permissions([])  # 不給相機權限
    login_as(ctx, seller)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"{B}/#/measure/{new_item()}")
    page.wait_for_selector("[data-ref]", timeout=15000)
    page.click("[data-ref=marker10]")
    page.click("[data-shoot=front]")
    page.wait_for_function("!document.querySelector('#mc-msg').textContent.includes('開啟相機中')", timeout=15000)
    m = page.locator("#mc-msg").inner_text()
    check("相機無法使用時說明原因並提供相簿選擇", ("權限" in m or "無法開啟" in m or "找不到相機" in m) and page.locator("#mc-file").count() == 1, m)
    page.click("#mc-cancel")
    check("取消後回到總覽", page.locator("[data-plan=front]").count() == 1)
    page.click("[data-shoot=front]")
    page.evaluate("location.hash = '#/market'")
    page.wait_for_timeout(800)
    check("離開頁面時相機畫面一併關閉", page.locator(".cam-overlay").count() == 0)
    check("沒有 JavaScript 錯誤", not errors, errors)
    ctx.close()

    ctx = br.new_context(viewport={"width": 390, "height": 844})
    login_as(ctx, buyer)
    page = ctx.new_page()
    # 示範帳號都同時有買家、賣家身分：別人的草稿讀不到；已公開的商品也不能測量，後端只允許本人修改
    draft = new_item()
    page.goto(f"{B}/#/measure/{draft}")
    page.wait_for_timeout(1500)
    check("其他使用者不能開啟別人草稿的測量頁", "找不到商品" in page.locator("#view").inner_text(), page.locator("#view").inner_text()[:60])
    page.goto(f"{B}/#/measure/{iid}")
    page.wait_for_timeout(1500)
    check("其他使用者開啟別人已公開商品的測量頁：顯示不是你的商品", "這不是你的商品" in page.locator("#view").inner_text(),
          page.locator("#view").inner_text()[:60])
    r = api.post(f"/api/seller/items/{draft}/photo-measurement", headers=H(buyer),
                 data={"payload": json.dumps({"reference": "marker18", "photos": [], "sides": {}})},
                 files=[("files", ("a.jpg", b"x", "image/jpeg"))])
    check("其他使用者不能透過 API 寫入別人商品的測量結果", r.status_code in (403, 404), r.status_code)
    ctx.close()
    ctx = br.new_context(viewport={"width": 390, "height": 844})
    page = ctx.new_page()
    page.goto(f"{B}/#/measure/{iid}")
    page.wait_for_timeout(1500)
    check("未登入時導向登入頁", page.evaluate("location.hash") == "#/login")
    ctx.close()
    br.close()

out = {"stamp": time.strftime("%Y-%m-%d %H:%M:%S"), "results": RESULTS}
Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
passed = sum(r["pass"] for r in RESULTS)
print(f"\n共 {len(RESULTS)} 項，通過 {passed}，失敗 {len(RESULTS) - passed}")
