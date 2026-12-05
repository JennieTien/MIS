"""NCCU Dorm Market — 黑箱 API QA（以真實 HTTP 呼叫執行中的伺服器）。

用法：
    python qa/api_qa.py --base http://127.0.0.1:8010 --db sqlite:///path/to/dorm_exchange.db --out result.json

伺服器需以 DX_DEV_MODE=1 啟動（登入驗證碼會直接回傳 dev_code）。--db 用來在測試後直接查資料庫，
檢查資料是否正確保存、有沒有遺失或重複紀錄。每一項檢查都會記錄：預期結果、實際結果、Pass / Fail。
"""
import argparse
import io
import json
import os
import sys
import threading
import time
from collections import Counter

import httpx
from PIL import Image, ImageDraw
from sqlalchemy import create_engine, text

sys.stdout.reconfigure(encoding="utf-8")
ap = argparse.ArgumentParser()
ap.add_argument("--base", required=True)
ap.add_argument("--db", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--label", default="")
ap.add_argument("--reviewer-user", default=os.environ.get("DX_QA_REVIEWER_USER", "reviewer"))
ap.add_argument("--reviewer-pass", default=os.environ.get("DX_QA_REVIEWER_PASS", ""))
args = ap.parse_args()

B = args.base.rstrip("/")
c = httpx.Client(base_url=B, timeout=60)
STAMP = str(int(time.time()))[-6:]
RESULTS: list[dict] = []
SECTION = [""]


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


def section(name):
    SECTION[0] = name
    print(f"\n## {name}")


def check(name, expected, actual, ok):
    RESULTS.append({"section": SECTION[0], "name": name, "expected": expected, "actual": str(actual), "pass": bool(ok)})
    print(("  PASS " if ok else "  FAIL ") + name + ("" if ok else f"  →  預期 {expected}｜實際 {actual}"))


def status_is(name, r, want, expected=None):
    detail = ""
    try:
        d = r.json()
        detail = d.get("detail", "") if isinstance(d, dict) else ""
    except Exception:
        pass
    check(name, expected or f"HTTP {want}", f"HTTP {r.status_code} {str(detail)[:80]}".strip(), r.status_code == want)
    return r


def email(tag):
    return f"qa.{tag}.{STAMP}@g.nccu.edu.tw"


def login(addr):
    r = c.post("/api/auth/request-code", json={"email": addr})
    if r.status_code == 429:  # 重跑時，同一信箱 30 秒內只能寄一次
        time.sleep(31)
        r = c.post("/api/auth/request-code", json={"email": addr})
    assert r.status_code == 200, (addr, r.text)
    code = r.json()["dev_code"]
    r = c.post("/api/auth/verify", json={"email": addr, "code": code})
    assert r.status_code == 200, (addr, r.text)
    return {"Authorization": "Bearer " + r.json()["token"]}


def j(r, want=200):
    assert r.status_code == want, (r.request.method, str(r.request.url), r.status_code, r.text[:300])
    return r.json()


def photo(color=(180, 170, 160)):
    im = Image.new("RGB", (900, 700), color)
    d = ImageDraw.Draw(im)
    for i in range(0, 900, 25):
        d.line([(i, 0), (900 - i, 700)], fill=(30, 30, 30), width=3)
    buf = io.BytesIO()
    im.save(buf, "JPEG")
    return buf.getvalue()


PHOTO = photo()
eng = create_engine(args.db.replace("postgresql://", "postgresql+psycopg://", 1))


def sql(q, **kw):
    with eng.connect() as conn:
        return conn.execute(text(q), kw).fetchall()


# ---------------------------------------------------------------- 帳號
ADMIN = login("admin@g.nccu.edu.tw")
STAFF = login("staff@g.nccu.edu.tw")
cats = {x["slug"]: x["id"] for x in j(c.get("/api/categories"))}
SELLER_EMAIL = email("seller")
SELLER = login(SELLER_EMAIL)
SELLER2 = login(email("seller2"))
BUYERS_EMAILS = [email(f"buyer{i}") for i in range(12)]
BUYERS = [login(e) for e in BUYERS_EMAILS]
BUYER, BUYER2 = BUYERS[0], BUYERS[1]


def make_user(tag, roles):
    addr = email(tag)
    j(c.post("/api/admin/users", headers=ADMIN, json={"email": addr, "name": tag, "roles": roles}))
    return addr, login(addr)


_, BUYER_ONLY = make_user("buyeronly", ["buyer"])
_, SELLER_ONLY = make_user("selleronly", ["seller"])
_, STAFF_ONLY = make_user("staffonly", ["staff"])

PICK_SLOT = j(c.post("/api/admin/openday-slots", headers=ADMIN, json={
    "date": "2030-09-10", "start_time": "10:00", "end_time": "12:00", "capacity": 500, "location": "QA 測試地點"}))
j(c.put("/api/admin/settings", headers=ADMIN, json={"reservation_limit": 3}))
QA_PREFIX = f"Q{STAMP[-5:]}"
j(c.post("/api/admin/storage-slots", headers=ADMIN, json={"zone": "山上", "prefix": QA_PREFIX, "area": "QA 測試區", "count": 150}))


def draft(seller=None, title="QA 電扇", donate=False, price=450, cat="fan"):
    seller = seller or SELLER
    it = j(c.post("/api/seller/items", headers=seller, json={"listing_type": "donate" if donate else "sell"}))
    iid = it["id"]
    j(c.patch(f"/api/seller/items/{iid}", headers=seller, json={
        "title": title, "category_id": cats[cat], "price": 0 if donate else price, "seller_condition": 4,
        "usage_period": "1to2", "has_manual": True, "accessories": "full", "function_status": "normal",
        "length_cm": 30, "width_cm": 30, "height_cm": 90}))
    j(c.post(f"/api/seller/items/{iid}/photos", headers=seller, files={"file": ("p.jpg", PHOTO, "image/jpeg")},
             data={"kind": "photo"}))
    j(c.post(f"/api/seller/items/{iid}/ai/describe", headers=seller))
    j(c.patch(f"/api/seller/items/{iid}", headers=seller, json={"description_confirmed": True}))
    return iid


def free_slot():
    slots = j(c.get("/api/staff/storage-slots?zone=山上", headers=STAFF))
    return next(s for s in slots if s["code"].startswith(QA_PREFIX) and not s["item_id"])


def publish(iid, seller=None):
    """Submit for Review → 審核員 Approve，回傳入庫 QR 內容（只有核准後才會產生）。"""
    j(c.post(f"/api/seller/items/{iid}/submit", headers=seller or SELLER))
    j(reviewer().post(f"/api/reviewer/items/{iid}/approve", json={}))
    return j(c.get(f"/api/seller/items/{iid}/checkin", headers=seller or SELLER))["qr"]["code"]


def checkin(code):
    """倉庫入口掃描報到，回傳報到紀錄。"""
    return j(c.post("/api/warehouse/scan", headers=STAFF, json={"code": code}))["record"]


def to_stored(iid, seller=None):
    rec = checkin(publish(iid, seller))
    j(c.post(f"/api/warehouse/checkins/{rec['id']}/confirm", headers=STAFF, json={"storage_slot_id": free_slot()["id"]}))
    return rec


def to_available(iid, seller=None):
    to_stored(iid, seller)
    r = j(c.post(f"/api/staff/items/{iid}/inspection", headers=STAFF, json={
        "length_cm": 30, "width_cm": 30, "height_cm": 90, "function_test": "passed", "grade": "B", "result": "pass"}))
    return r["item"]


def available(title="QA 電扇", donate=False, price=450, seller=None):
    iid = draft(seller, f"{title} {STAMP}", donate, price)
    to_available(iid, seller)
    return iid


def item_status(iid):
    return sql("SELECT status FROM items WHERE id=:i", i=iid)[0][0]


PARALLEL_LOG: list = []


def parallel(fns):
    """以 Barrier 讓所有請求同時送出，回傳各自的 HTTP 狀態碼。"""
    barrier = threading.Barrier(len(fns))
    out = [None] * len(fns)

    def run(i, fn):
        cl = httpx.Client(base_url=B, timeout=60)
        barrier.wait()
        try:
            out[i] = fn(cl).status_code
        except Exception as e:  # noqa: BLE001
            out[i] = repr(e)
        finally:
            cl.close()

    ts = [threading.Thread(target=run, args=(i, f)) for i, f in enumerate(fns)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    PARALLEL_LOG.extend(out)
    return out


# ================================================================ 1. 登入與帳號
section("1. 登入與帳號驗證")
status_is("非政大信箱不能申請驗證碼", c.post("/api/auth/request-code", json={"email": "someone@gmail.com"}), 400)
status_is("偽裝政大網域（g.nccu.edu.tw.evil.com）被拒", c.post("/api/auth/request-code", json={"email": "a@g.nccu.edu.tw.evil.com"}), 400)
status_is("信箱格式錯誤被拒", c.post("/api/auth/request-code", json={"email": "not-an-email"}), 400)
a = email("auth")
j(c.post("/api/auth/request-code", json={"email": a}))
status_is("30 秒內重複寄送驗證碼被限制", c.post("/api/auth/request-code", json={"email": a}), 429)
status_is("驗證碼錯誤被拒", c.post("/api/auth/verify", json={"email": a, "code": "000000"}), 400)
for _ in range(4):
    c.post("/api/auth/verify", json={"email": a, "code": "000001"})
status_is("錯誤 5 次後即使驗證碼正確也被鎖定", c.post("/api/auth/verify", json={"email": a, "code": "123456"}), 429)
# 過期：直接把資料庫中的到期時間改到過去
b = email("expire")
code_b = j(c.post("/api/auth/request-code", json={"email": b}))["dev_code"]
with eng.begin() as conn:
    conn.execute(text("UPDATE email_codes SET expires_at = '2000-01-01 00:00:00' WHERE email=:e"), {"e": b})
status_is("過期的驗證碼不能登入", c.post("/api/auth/verify", json={"email": b, "code": code_b}), 400)
# 驗證碼只能用一次
d = email("once")
code_d = j(c.post("/api/auth/request-code", json={"email": d}))["dev_code"]
tok = j(c.post("/api/auth/verify", json={"email": d, "code": code_d}))
status_is("同一組驗證碼不能重複使用", c.post("/api/auth/verify", json={"email": d, "code": code_d}), 400)
check("新使用者預設角色為 buyer + seller", "['buyer', 'seller']", tok["user"]["roles"], tok["user"]["roles"] == ["buyer", "seller"])
check("驗證碼以雜湊保存（資料庫找不到明碼）", "code_hash ≠ 明碼",
      "找到明碼" if sql("SELECT 1 FROM email_codes WHERE code_hash=:c", c=code_d) else "未找到明碼",
      not sql("SELECT 1 FROM email_codes WHERE code_hash=:c", c=code_d))
H = {"Authorization": "Bearer " + tok["token"]}
status_is("登入後可讀取 /api/auth/me", c.get("/api/auth/me", headers=H), 200)
r = c.patch("/api/auth/me", headers=H, json={"name": "QA", "roles": ["admin"]})
check("使用者不能透過個人資料把自己升級為 admin", "roles 不變", r.json().get("roles"), r.json().get("roles") == ["buyer", "seller"])
status_is("宿舍位置只接受山上／山下", c.patch("/api/auth/me", headers=H, json={"dorm_area": "火星"}), 400)
j(c.post("/api/auth/logout", headers=H))
status_is("登出後舊 token 失效", c.get("/api/auth/me", headers=H), 401)
status_is("偽造 token 被拒", c.get("/api/auth/me", headers={"Authorization": "Bearer forged"}), 401)
# 停用帳號
uid = sql("SELECT id FROM users WHERE email=:e", e=BUYERS_EMAILS[11])[0][0]
j(c.patch(f"/api/admin/users/{uid}", headers=ADMIN, json={"is_active": False}))
status_is("停用帳號的既有 token 立即失效", c.get("/api/auth/me", headers=BUYERS[11]), 401)
status_is("停用帳號不能再申請驗證碼", c.post("/api/auth/request-code", json={"email": BUYERS_EMAILS[11]}), 403)
j(c.patch(f"/api/admin/users/{uid}", headers=ADMIN, json={"is_active": True}))
status_is("Admin 不能設定不存在的角色", c.post("/api/admin/users", headers=ADMIN, json={"email": email("bad"), "roles": ["superuser"]}), 400)

# ================================================================ 2. 角色權限
section("2. 角色權限（未登入 401／角色不符 403／他人資料 404）")
anon = {
    "GET /api/seller/items": ("GET", "/api/seller/items"), "POST /api/seller/items": ("POST", "/api/seller/items"),
    "GET /api/buyer/reservations": ("GET", "/api/buyer/reservations"),
    "POST /api/buyer/reservations": ("POST", "/api/buyer/reservations"),
    "GET /api/staff/pickups": ("GET", "/api/staff/pickups"), "POST /api/staff/scan": ("POST", "/api/staff/scan"),
    "GET /api/admin/stats": ("GET", "/api/admin/stats"), "GET /api/admin/users": ("GET", "/api/admin/users"),
    "GET /api/me/transactions": ("GET", "/api/me/transactions"), "GET /api/notifications": ("GET", "/api/notifications"),
}
for label, (m, p) in anon.items():
    status_is(f"未登入：{label} → 401", c.request(m, p, json={}), 401)
for label, p in {"市集商品列表": "/api/items", "類別": "/api/categories", "Open Day 活動": "/api/openday",
                 "總覽": "/api/overview"}.items():
    status_is(f"未登入可瀏覽公開資料：{label}", c.get(p), 200)

matrix = [
    ("只有 buyer 角色：不能上架", BUYER_ONLY, "POST", "/api/seller/items", {"listing_type": "sell"}, 403),
    ("只有 buyer 角色：不能看賣家商品", BUYER_ONLY, "GET", "/api/seller/items", None, 403),
    ("只有 seller 角色：不能預訂", SELLER_ONLY, "POST", "/api/buyer/reservations", {"item_id": 1}, 403),
    ("一般使用者：不能使用 Staff 掃描", BUYER, "POST", "/api/staff/scan", {"code": "x"}, 403),
    ("一般使用者：不能看取貨清單", BUYER, "GET", "/api/staff/pickups", None, 403),
    ("一般使用者：不能現場登記", BUYER, "POST", "/api/staff/walkin", {"item_id": 1, "buyer_email": "x"}, 403),
    ("一般使用者：不能進 Admin", BUYER, "GET", "/api/admin/stats", None, 403),
    ("一般使用者：不能改系統設定", BUYER, "PUT", "/api/admin/settings", {"reservation_limit": 99}, 403),
    ("Staff：不能進 Admin 設定", STAFF_ONLY, "PUT", "/api/admin/settings", {"reservation_limit": 99}, 403),
    ("Staff：不能管理帳號", STAFF_ONLY, "GET", "/api/admin/users", None, 403),
    ("Staff：不能改商品狀態（Admin 功能）", STAFF_ONLY, "POST", "/api/admin/items/1/status", {"to": "cancelled"}, 403),
    ("只有 staff 角色：不能預訂", STAFF_ONLY, "POST", "/api/buyer/reservations", {"item_id": 1}, 403),
    ("Staff：可以看取貨清單", STAFF_ONLY, "GET", "/api/staff/pickups", None, 200),
    ("Admin：可以使用 Staff 功能", ADMIN, "GET", "/api/staff/pickups", None, 200),
    ("Admin：可以進 Admin", ADMIN, "GET", "/api/admin/stats", None, 200),
]
for name, h, m, p, body, want in matrix:
    status_is(name, c.request(m, p, headers=h, json=body) if body is not None else c.request(m, p, headers=h), want)
limit_after = j(c.get("/api/admin/settings", headers=ADMIN))["values"].get("reservation_limit")
check("被拒絕的設定修改沒有寫入資料庫", "reservation_limit = 3", limit_after, str(limit_after) == "3")

# 他人資料
other_draft = draft(SELLER2, "QA 他人草稿")
status_is("賣家不能修改別人的商品", c.patch(f"/api/seller/items/{other_draft}", headers=SELLER, json={"title": "hacked"}), 404)
status_is("賣家不能上架別人的商品", c.post(f"/api/seller/items/{other_draft}/publish", headers=SELLER), 404)
status_is("賣家不能取消別人的商品", c.post(f"/api/seller/items/{other_draft}/cancel", headers=SELLER), 404)
check("別人的商品名稱沒有被改", "QA 他人草稿", sql("SELECT title FROM items WHERE id=:i", i=other_draft)[0][0],
      sql("SELECT title FROM items WHERE id=:i", i=other_draft)[0][0] == "QA 他人草稿")
status_is("未上架（草稿）商品對外不可見", c.get(f"/api/items/{other_draft}"), 404)
status_is("草稿商品對其他使用者不可見", c.get(f"/api/items/{other_draft}", headers=BUYER), 404)
status_is("賣家本人可以看自己的草稿", c.get(f"/api/items/{other_draft}", headers=SELLER2), 200)

# ================================================================ 3. 商品新增、修改、查詢
section("3. 商品新增、修改及查詢")
iid = j(c.post("/api/seller/items", headers=SELLER, json={"listing_type": "sell"}))["id"]
check("新增商品為草稿", "draft", item_status(iid), item_status(iid) == "draft")
status_is("售價不能為負數", c.patch(f"/api/seller/items/{iid}", headers=SELLER, json={"price": -1}), 422)
status_is("售價不能超過上限 100000", c.patch(f"/api/seller/items/{iid}", headers=SELLER, json={"price": 100001}), 422)
status_is("商品名稱不能超過 60 字", c.patch(f"/api/seller/items/{iid}", headers=SELLER, json={"title": "長" * 61}), 422)
status_is("不存在的類別被拒", c.patch(f"/api/seller/items/{iid}", headers=SELLER, json={"category_id": 99999}), 400)
status_is("新舊程度只能 1–5", c.patch(f"/api/seller/items/{iid}", headers=SELLER, json={"seller_condition": 6}), 422)
status_is("尺寸不能為 0", c.patch(f"/api/seller/items/{iid}", headers=SELLER, json={"length_cm": 0}), 422)
r = status_is("缺少必填資料時不能上架", c.post(f"/api/seller/items/{iid}/publish", headers=SELLER), 400)
check("上架失敗時列出缺少的項目", "包含 商品名稱、照片、售價、尺寸、功能測試狀態", r.json().get("detail"),
      all(k in r.json().get("detail", "") for k in ("商品名稱", "照片", "售價", "尺寸", "功能測試狀態")))
check("上架失敗不會產生入庫 QR", "0", sql("SELECT count(*) FROM checkin_tokens WHERE item_id=:i", i=iid)[0][0],
      sql("SELECT count(*) FROM checkin_tokens WHERE item_id=:i", i=iid)[0][0] == 0)
status_is("不能上傳非圖片檔", c.post(f"/api/seller/items/{iid}/photos", headers=SELLER,
                                   files={"file": ("x.txt", b"hello", "text/plain")}, data={"kind": "photo"}), 400)
status_is("副檔名偽裝成 JPG 的非圖片被拒", c.post(f"/api/seller/items/{iid}/photos", headers=SELLER,
                                          files={"file": ("x.jpg", b"not an image", "image/jpeg")}, data={"kind": "photo"}), 400)
j(c.patch(f"/api/seller/items/{iid}", headers=SELLER, json={
    "title": f"QA 書桌燈 {STAMP}", "category_id": cats["fan"], "price": 300, "seller_condition": 5, "usage_period": "lt1",
    "has_manual": True, "accessories": "full", "function_status": "normal", "brand": "QA牌", "model_number": "M-1",
    "length_cm": 25, "width_cm": 20, "height_cm": 45}))
j(c.post(f"/api/seller/items/{iid}/photos", headers=SELLER, files={"file": ("p.jpg", PHOTO, "image/jpeg")}, data={"kind": "photo"}))
row = sql("SELECT title, price, seller_condition, brand, model_number, category_id FROM items WHERE id=:i", i=iid)[0]
check("修改的欄位正確寫入資料庫", f"QA 書桌燈 {STAMP}/300/5/QA牌/M-1",
      f"{row[0]}/{row[1]}/{row[2]}/{row[3]}/{row[4]}", tuple(row[:5]) == (f"QA 書桌燈 {STAMP}", 300, 5, "QA牌", "M-1"))
check("照片寫入資料庫", "1 張", sql("SELECT count(*) FROM item_photos WHERE item_id=:i", i=iid)[0][0],
      sql("SELECT count(*) FROM item_photos WHERE item_id=:i", i=iid)[0][0] == 1)
j(c.patch(f"/api/seller/items/{iid}", headers=SELLER, json={"description": "手寫描述", "description_confirmed": True}))
j(c.patch(f"/api/seller/items/{iid}", headers=SELLER, json={"price": 280}))
r = status_is("改了商品資料後，描述必須重新確認才能上架", c.post(f"/api/seller/items/{iid}/publish", headers=SELLER), 400)
j(c.patch(f"/api/seller/items/{iid}", headers=SELLER, json={"description_confirmed": True}))
r = status_is("資料完整後可以 Submit for Review", c.post(f"/api/seller/items/{iid}/submit", headers=SELLER), 200)
check("送審後為 Pending Review", "pending_review", item_status(iid), item_status(iid) == "pending_review")
check("送審後尚未產生入庫 QR", "0", sql("SELECT count(*) FROM checkin_tokens WHERE item_id=:i", i=iid)[0][0],
      sql("SELECT count(*) FROM checkin_tokens WHERE item_id=:i", i=iid)[0][0] == 0)
status_is("送審中的商品不在 Marketplace", c.get(f"/api/items/{iid}", headers=BUYER), 404)
status_is("送審中的商品不能預訂", c.post("/api/buyer/reservations", headers=BUYER, json={"item_id": iid}), 404)
status_is("一般使用者不能進審核 API", c.post(f"/api/reviewer/items/{iid}/approve", headers={**ADMIN, "X-Requested-With": "XMLHttpRequest"}, json={}), 401)
status_is("審核員可以核准", reviewer().post(f"/api/reviewer/items/{iid}/approve", json={}), 200)
check("核准後為 Listed（審核通過、尚未入庫）", "listed", item_status(iid), item_status(iid) == "listed")
pub_code = j(c.get(f"/api/seller/items/{iid}/checkin", headers=SELLER))["qr"]["code"]
tok_row = sql("SELECT item_id, seller_id, status FROM checkin_tokens WHERE token=:t", t=pub_code.split(":")[-1])
seller_id = j(c.get("/api/auth/me", headers=SELLER))["id"]
check("核准時自動產生入庫 QR，綁定 Listing ID 與 Seller ID", f"({iid}, {seller_id}, active)", tok_row,
      [tuple(x) for x in tok_row] == [(iid, seller_id, "active")])
check("入庫 QR 只含隨機 token，不含 ID 或個人資料", "DX1:checkin:<token>", pub_code,
      pub_code.startswith("DX1:checkin:") and pub_code.count(":") == 2 and SELLER_EMAIL.split("@")[0] not in pub_code)
status_is("上架後不能直接編輯", c.patch(f"/api/seller/items/{iid}", headers=SELLER, json={"price": 1}), 409)
r = status_is("審核通過（Listed）商品公開可瀏覽", c.get(f"/api/items/{iid}", headers=BUYER), 200)
check("審核通過不代表已入庫：庫存狀態為尚未入庫", "not_received", r.json().get("stock_state"), r.json().get("stock_state") == "not_received")
status_is("可以撤回修改", c.post(f"/api/seller/items/{iid}/withdraw", headers=SELLER), 200)
check("撤回後回到草稿，入庫 QR 作廢", "draft / revoked",
      f"{item_status(iid)} / {sql('SELECT status FROM checkin_tokens WHERE item_id=:i', i=iid)[0][0]}",
      item_status(iid) == "draft" and sql("SELECT status FROM checkin_tokens WHERE item_id=:i", i=iid)[0][0] == "revoked")
don = j(c.post("/api/seller/items", headers=SELLER, json={"listing_type": "donate"}))["id"]
j(c.patch(f"/api/seller/items/{don}", headers=SELLER, json={"price": 999}))
check("捐贈商品價格固定為 0", "0", sql("SELECT price FROM items WHERE id=:i", i=don)[0][0],
      sql("SELECT price FROM items WHERE id=:i", i=don)[0][0] == 0)
mine = j(c.get("/api/seller/items", headers=SELLER))
check("賣家「我的商品」列出自己的商品", f"包含 #{iid}、#{don}", [x["id"] for x in mine][:5], {iid, don} <= {x["id"] for x in mine})
check("賣家「我的商品」不含別人的商品", f"不含 #{other_draft}", "含" if other_draft in {x["id"] for x in mine} else "不含",
      other_draft not in {x["id"] for x in mine})

# 查詢
q1 = available("QA 查詢電扇", price=120)
q2 = available("QA 查詢冰箱", price=2500)
q3 = available("QA 查詢捐贈", donate=True)
lst = j(c.get("/api/items", params={"q": f"查詢電扇 {STAMP}"}))
check("關鍵字搜尋", f"只找到 #{q1}", [x["id"] for x in lst], [x["id"] for x in lst] == [q1])
lst = j(c.get("/api/items", params={"q": STAMP, "min_price": 1000}))
check("最低價格篩選", f"只有 #{q2}", [x["id"] for x in lst], [x["id"] for x in lst] == [q2])
lst = j(c.get("/api/items", params={"q": STAMP, "max_price": 200, "listing_type": "sell"}))
check("最高價格 + 出售篩選", f"只有 #{q1}", [x["id"] for x in lst], [x["id"] for x in lst] == [q1])
lst = j(c.get("/api/items", params={"q": STAMP, "listing_type": "donate"}))
check("捐贈篩選", f"包含 #{q3}，全部價格 0", [(x["id"], x["price"]) for x in lst],
      q3 in [x["id"] for x in lst] and all(x["price"] == 0 for x in lst))
lst = j(c.get("/api/items", params={"q": STAMP, "sort": "price_asc"}))
prices = [x["price"] for x in lst]
check("價格由低到高排序", "遞增", prices, prices == sorted(prices))
lst = j(c.get("/api/items", params={"q": STAMP, "sort": "price_desc"}))
prices = [x["price"] for x in lst]
check("價格由高到低排序", "遞減", prices, prices == sorted(prices, reverse=True))
lst = j(c.get("/api/items", params={"status": "draft"}))
check("公開列表無法用 status 參數看到草稿", "沒有 draft", Counter(x["status"] for x in lst),
      all(x["status"] != "draft" for x in lst))
status_is("SQL 特殊字元搜尋不會出錯", c.get("/api/items", params={"q": "' OR 1=1 --"}), 200)
check("SQL 特殊字元搜尋沒有回傳全部商品", "0 筆", len(c.get("/api/items", params={"q": "' OR 1=1 --"}).json()),
      len(c.get("/api/items", params={"q": "' OR 1=1 --"}).json()) == 0)
det = j(c.get(f"/api/items/{q1}"))
check("商品詳情有儲位以外的必要資訊", "title/price/photos/grade",
      {k: det.get(k) is not None for k in ("title", "price", "photos", "grade")},
      all(det.get(k) is not None for k in ("title", "price", "photos", "grade")))
check("一般訪客看不到精確儲位編號（只顯示區域）", "location.code 為空", det.get("location"), not (det.get("location") or {}).get("code"))
check("賣家本人看得到精確儲位編號", "有 code", (j(c.get(f"/api/items/{q1}", headers=SELLER)).get("location") or {}).get("code"),
      bool((j(c.get(f"/api/items/{q1}", headers=SELLER)).get("location") or {}).get("code")))

# ================================================================ 4. 商品狀態轉換
section("4. 商品狀態轉換")
s_id = draft(title=f"QA 狀態 {STAMP}")
code = publish(s_id)
status_is("未入庫前，品管被拒", c.post(f"/api/staff/items/{s_id}/inspection", headers=STAFF, json={
    "function_test": "passed", "grade": "B", "result": "pass"}), 409)
status_is("賣家不能自己掃描報到", c.post("/api/warehouse/scan", headers=SELLER, json={"code": code}), 403)
status_is("偽造的入庫 QR 被拒", c.post("/api/warehouse/scan", headers=STAFF, json={"code": "DX1:checkin:" + "A" * 32}), 404)
check("驗證失敗不改變商品狀態", "listed", item_status(s_id), item_status(s_id) == "listed")
rec = checkin(code)
check("掃描報到成功：商品仍為 Listed（等待確認交付）", "listed / arrived", f"{item_status(s_id)} / {rec['status']}",
      item_status(s_id) == "listed" and rec["status"] == "arrived")
glog = sql("SELECT result, opened, controller FROM gate_access_logs WHERE item_id=:i ORDER BY id DESC LIMIT 1", i=s_id)
check("驗證成功才開啟閘門（Mock Gate）並記錄", "granted / 開啟 / mock", glog, [tuple(x) for x in glog] == [("granted", True, "mock")])
status_is("入庫 QR 不能重複報到", c.post("/api/warehouse/scan", headers=STAFF, json={"code": code}), 409)
glog = sql("SELECT result, opened FROM gate_access_logs WHERE item_id=:i ORDER BY id DESC LIMIT 1", i=s_id)
check("重複報到被拒、閘門不開，且有紀錄", "denied / 未開啟", glog, [tuple(x) for x in glog] == [("denied", False)])
status_is("已報到但未確認交付，品管被拒", c.post(f"/api/staff/items/{s_id}/inspection", headers=STAFF, json={
    "function_test": "passed", "grade": "B", "result": "pass"}), 409)
status_is("已報到的商品，賣家不能自行取消", c.post(f"/api/seller/items/{s_id}/cancel", headers=SELLER), 409)
status_is("已報到的商品，賣家不能撤回", c.post(f"/api/seller/items/{s_id}/withdraw", headers=SELLER), 409)
slot_ = free_slot()
j(c.post(f"/api/warehouse/checkins/{rec['id']}/confirm", headers=STAFF, json={"storage_slot_id": slot_["id"]}))
inv = sql("SELECT status, storage_slot_id, seller_id FROM warehouse_inventory WHERE item_id=:i", i=s_id)
check("確認交付後才變成 Stored，並建立庫存紀錄", f"stored / in_stock@{slot_['code']}", f"{item_status(s_id)} / {inv}",
      item_status(s_id) == "stored" and [tuple(x) for x in inv] == [("in_stock", slot_["id"], seller_id)])
st_ = j(c.get(f"/api/items/{s_id}", headers=BUYER)).get("stock_state")
check("Stored（待品管）的庫存狀態與可預訂分開顯示", "stored_pending_qc", st_, st_ == "stored_pending_qc")
it = j(c.post(f"/api/staff/items/{s_id}/inspection", headers=STAFF, json={
    "length_cm": 30, "width_cm": 30, "height_cm": 80, "function_test": "passed", "grade": "A", "result": "pass"}))["item"]
check("品管通過後才變成可預訂", "available", it["status"], it["status"] == "available")
for to in ("sold", "picked_up", "draft"):
    status_is(f"Admin 不能把可預訂商品直接改成 {to}", c.post(f"/api/admin/items/{s_id}/status", headers=ADMIN, json={"to": to}), 409)
status_is("Admin 不能設成不存在的狀態", c.post(f"/api/admin/items/{s_id}/status", headers=ADMIN, json={"to": "teleported"}), 409)
check("非法轉換後狀態不變", "available", item_status(s_id), item_status(s_id) == "available")
j(c.post(f"/api/admin/items/{s_id}/status", headers=ADMIN, json={"to": "stored", "reason": "QA 下架"}))
check("Admin 可下架回到已入庫", "stored", item_status(s_id), item_status(s_id) == "stored")
# 商品審核上線後，Stored 屬於公開、可預訂的狀態（見 DEVELOPMENT_PLAN.md「Admin 下架」說明）
status_is("Stored 商品仍公開可瀏覽", c.get(f"/api/items/{s_id}", headers=BUYER), 200)
j(c.post(f"/api/admin/items/{s_id}/status", headers=ADMIN, json={"to": "available"}))
# 品管不通過 → 捐贈
f_id = draft(title=f"QA 不通過 {STAMP}")
to_stored(f_id)
it = j(c.post(f"/api/staff/items/{f_id}/inspection", headers=STAFF, json={
    "function_test": "failed", "result": "fail", "notes": "QA 無法運轉", "suggestion": "donate"}))["item"]
check("品管不通過為 rejected", "rejected", it["status"], it["status"] == "rejected")
status_is("品管不通過的商品不能預訂", c.post("/api/buyer/reservations", headers=BUYER, json={"item_id": f_id}), 404)
j(c.post(f"/api/seller/items/{f_id}/donate", headers=SELLER))
check("賣家同意後轉捐贈／回收", "donation", item_status(f_id), item_status(f_id) == "donation")
# 稽核紀錄
aud = sql("SELECT from_status, to_status FROM audit_logs WHERE item_id=:i AND action='status_change' ORDER BY id", i=s_id)
check("每次狀態變更都寫入稽核紀錄", "draft→pending_review→listed→stored→available→stored→available",
      " → ".join(f"{a}>{b}" for a, b in aud),
      [tuple(x) for x in aud] == [("draft", "pending_review"), ("pending_review", "listed"), ("listed", "stored"),
                                  ("stored", "available"),
                                  ("available", "stored"), ("stored", "available")])

# ================================================================ 5. 預訂與取消
section("5. 商品預訂與取消")
r1 = available("QA 預訂 A")
status_is("賣家不能預訂自己的商品", c.post("/api/buyer/reservations", headers=SELLER, json={"item_id": r1}), 400)
status_is("不存在的商品不能預訂", c.post("/api/buyer/reservations", headers=BUYER, json={"item_id": 9999999}), 404)
res = j(c.post("/api/buyer/reservations", headers=BUYER, json={"item_id": r1}))
check("預訂後訂單為待取貨、商品為已預訂", "active / reserved", f"{res['status']} / {item_status(r1)}",
      res["status"] == "active" and item_status(r1) == "reserved")
check("預訂時發出取貨 QR Code（含圖片）", "有 code 與 image", bool(res["qr"] and res["qr"]["image"]), bool(res["qr"] and res["qr"]["image"]))
status_is("已被預訂的商品，別人不能再預訂", c.post("/api/buyer/reservations", headers=BUYER2, json={"item_id": r1}), 409)
status_is("同一人不能重複預訂同一件", c.post("/api/buyer/reservations", headers=BUYER, json={"item_id": r1}), 409)
status_is("別人不能查看我的訂單", c.get(f"/api/buyer/reservations/{res['id']}", headers=BUYER2), 404)
status_is("別人不能取消我的訂單", c.post(f"/api/buyer/reservations/{res['id']}/cancel", headers=BUYER2), 404)
status_is("別人不能替我付款", c.post(f"/api/buyer/reservations/{res['id']}/mock-pay", headers=BUYER2), 404)
status_is("交付前不能確認收貨", c.post(f"/api/buyer/reservations/{res['id']}/confirm-receipt", headers=BUYER), 409)
status_is("已預訂商品 Admin 不能直接改狀態", c.post(f"/api/admin/items/{r1}/status", headers=ADMIN, json={"to": "available"}), 409)
qr_code = res["qr"]["code"]
j(c.post(f"/api/buyer/reservations/{res['id']}/pickup-slot", headers=BUYER, json={"slot_id": PICK_SLOT["id"]}))
j(c.post(f"/api/buyer/reservations/{res['id']}/cancel", headers=BUYER))
check("取消後商品回到可預訂", "available", item_status(r1), item_status(r1) == "available")
qs = sql("SELECT status FROM qr_tokens WHERE purpose='pickup' AND ref_id=:r", r=res["id"])
check("取消後取貨 QR Code 作廢", "revoked", [x[0] for x in qs], [x[0] for x in qs] == ["revoked"])
status_is("已取消的 QR Code 不能交付", c.post(f"/api/staff/pickups/{res['id']}/handover", headers=STAFF, json={"code": qr_code}), 409)
status_is("已取消的訂單不能再取消", c.post(f"/api/buyer/reservations/{res['id']}/cancel", headers=BUYER), 409)
status_is("已取消的訂單不能付款", c.post(f"/api/buyer/reservations/{res['id']}/mock-pay", headers=BUYER), 409)
status_is("已取消的訂單不能選時段", c.post(f"/api/buyer/reservations/{res['id']}/pickup-slot", headers=BUYER, json={"slot_id": PICK_SLOT["id"]}), 409)
res2 = status_is("取消後別人可以預訂", c.post("/api/buyer/reservations", headers=BUYER2, json={"item_id": r1}), 200).json()
# 每人上限
lim_items = [available(f"QA 上限 {i}") for i in range(4)]
codes = [c.post("/api/buyer/reservations", headers=BUYERS[2], json={"item_id": x}).status_code for x in lim_items]
check("每人同時最多 3 件（第 4 件被拒）", "[200, 200, 200, 409]", codes, codes == [200, 200, 200, 409])
check("第 4 件仍是可預訂", "available", item_status(lim_items[3]), item_status(lim_items[3]) == "available")
# Admin 取消／未取貨
open_res = j(c.get("/api/buyer/reservations", headers=BUYERS[2]))["reservations"]
rid_a, rid_b = open_res[0]["id"], open_res[1]["id"]
j(c.post(f"/api/buyer/reservations/{rid_a}/mock-pay", headers=BUYERS[2]))
j(c.post(f"/api/admin/reservations/{rid_a}/no-show", headers=ADMIN, json={"reason": "QA 未取貨"}))
row = sql("SELECT r.status, i.status FROM reservations r JOIN items i ON i.id=r.item_id WHERE r.id=:r", r=rid_a)[0]
check("Admin 標記未取貨：訂單 no_show、商品釋出", "no_show / available", f"{row[0]} / {row[1]}", tuple(row) == ("no_show", "available"))
pays = sql("SELECT status FROM mock_payments WHERE reservation_id=:r", r=rid_a)
check("未取貨時模擬付款標記為退款", "mock_refunded", [x[0] for x in pays], [x[0] for x in pays] == ["mock_refunded"])
j(c.post(f"/api/admin/reservations/{rid_b}/cancel", headers=ADMIN, json={"reason": "QA"}))
check("Admin 取消訂單後商品釋出", "available", sql("SELECT i.status FROM reservations r JOIN items i ON i.id=r.item_id WHERE r.id=:r", r=rid_b)[0][0],
      sql("SELECT i.status FROM reservations r JOIN items i ON i.id=r.item_id WHERE r.id=:r", r=rid_b)[0][0] == "available")
codes = c.post("/api/buyer/reservations", headers=BUYERS[2], json={"item_id": lim_items[3]}).status_code
check("釋出名額後可再預訂", "200", codes, codes == 200)

# ================================================================ 6. QR Code 與交付
section("6. QR Code 驗證與交付")
p1 = available("QA 取貨")
res = j(c.post("/api/buyer/reservations", headers=BUYER, json={"item_id": p1}))
code = res["qr"]["code"]
parts = code.split(":")
check("QR 內容格式 DX1:pickup:訂單:商品:買家:token", "6 段、用途 pickup", code[:40], len(parts) == 6 and parts[1] == "pickup")
scan = j(c.post("/api/staff/scan", headers=STAFF, json={"code": code}))
check("Staff 掃描可讀到正確訂單", f"訂單 #{res['id']}、token active",
      f"#{scan['reservation']['id']} {scan['token_status']}", scan["reservation"]["id"] == res["id"] and scan["token_status"] == "active")
check("掃描不會核銷 QR", "仍 active", sql("SELECT status FROM qr_tokens WHERE purpose='pickup' AND ref_id=:r", r=res["id"])[0][0],
      sql("SELECT status FROM qr_tokens WHERE purpose='pickup' AND ref_id=:r", r=res["id"])[0][0] == "active")
bad = parts[:]
bad[5] = bad[5][:-2] + ("aa" if not bad[5].endswith("aa") else "bb")
status_is("竄改 token 的 QR 被拒", c.post("/api/staff/scan", headers=STAFF, json={"code": ":".join(bad)}), 404)
bad2 = parts[:]
bad2[4] = str(int(bad2[4]) + 1)
status_is("改了買家編號的 QR 被拒", c.post("/api/staff/scan", headers=STAFF, json={"code": ":".join(bad2)}), 400)
status_is("亂碼 QR 被拒", c.post("/api/staff/scan", headers=STAFF, json={"code": "hello world"}), 404, "HTTP 404 無效的 QR Code")
status_is("空白 QR 被拒", c.post("/api/staff/scan", headers=STAFF, json={"code": ""}), 404, "HTTP 404 無效的 QR Code")
status_is("買家不能自己核銷 QR", c.post(f"/api/staff/pickups/{res['id']}/handover", headers=BUYER, json={"code": code}), 403)
other = available("QA 取貨 2")
res_o = j(c.post("/api/buyer/reservations", headers=BUYER2, json={"item_id": other}))
status_is("拿別人訂單的 QR 交付被拒", c.post(f"/api/staff/pickups/{res['id']}/handover", headers=STAFF, json={"code": res_o["qr"]["code"]}), 400)
status_is("出售商品未付款不能交付", c.post(f"/api/staff/pickups/{res['id']}/handover", headers=STAFF, json={"code": code}), 409)
check("未付款被拒時 QR 沒有被核銷", "active", sql("SELECT status FROM qr_tokens WHERE purpose='pickup' AND ref_id=:r", r=res["id"])[0][0],
      sql("SELECT status FROM qr_tokens WHERE purpose='pickup' AND ref_id=:r", r=res["id"])[0][0] == "active")
j(c.post(f"/api/buyer/reservations/{res['id']}/mock-pay", headers=BUYER))
status_is("重複付款被拒", c.post(f"/api/buyer/reservations/{res['id']}/mock-pay", headers=BUYER), 409)
h = j(c.post(f"/api/staff/pickups/{res['id']}/handover", headers=STAFF, json={"code": code}))
check("交付後訂單 handed_over、商品仍 reserved", "handed_over / reserved", f"{h['status']} / {item_status(p1)}",
      h["status"] == "handed_over" and item_status(p1) == "reserved")
status_is("同一張 QR 不能重複核銷", c.post(f"/api/staff/pickups/{res['id']}/handover", headers=STAFF, json={"code": code}), 409)
check("重新掃描已使用的 QR 會顯示 used", "used", j(c.post("/api/staff/scan", headers=STAFF, json={"code": code}))["token_status"],
      j(c.post("/api/staff/scan", headers=STAFF, json={"code": code}))["token_status"] == "used")
status_is("交付後買家不能取消", c.post(f"/api/buyer/reservations/{res['id']}/cancel", headers=BUYER), 409)
status_is("別人不能替我確認收貨", c.post(f"/api/buyer/reservations/{res['id']}/confirm-receipt", headers=BUYER2), 404)
done = j(c.post(f"/api/buyer/reservations/{res['id']}/confirm-receipt", headers=BUYER))
check("確認收貨後訂單 completed、商品 sold", "completed / sold", f"{done['status']} / {item_status(p1)}",
      done["status"] == "completed" and item_status(p1) == "sold")
status_is("不能重複確認收貨", c.post(f"/api/buyer/reservations/{res['id']}/confirm-receipt", headers=BUYER), 409)
check("完成後儲位釋出", "storage_slot_id 為空", sql("SELECT storage_slot_id FROM items WHERE id=:i", i=p1)[0][0],
      sql("SELECT storage_slot_id FROM items WHERE id=:i", i=p1)[0][0] is None)
# 捐贈
dn = available("QA 捐贈取貨", donate=True)
dres = j(c.post("/api/buyer/reservations", headers=BUYER, json={"item_id": dn}))
status_is("捐贈不能付款", c.post(f"/api/buyer/reservations/{dres['id']}/mock-pay", headers=BUYER), 400)
j(c.post(f"/api/staff/pickups/{dres['id']}/handover", headers=STAFF, json={"code": dres["qr"]["code"]}))
j(c.post(f"/api/buyer/reservations/{dres['id']}/confirm-receipt", headers=BUYER))
check("捐贈免付款，確認後為 picked_up", "picked_up", item_status(dn), item_status(dn) == "picked_up")
check("捐贈沒有付款紀錄", "0 筆", sql("SELECT count(*) FROM mock_payments WHERE reservation_id=:r", r=dres["id"])[0][0],
      sql("SELECT count(*) FROM mock_payments WHERE reservation_id=:r", r=dres["id"])[0][0] == 0)
# 現場現貨
wk = available("QA 現場")
status_is("現場登記：未註冊的信箱被拒", c.post("/api/staff/walkin", headers=STAFF, json={"item_id": wk, "buyer_email": "nobody@g.nccu.edu.tw"}), 404)
wres = status_is("現場登記成功", c.post("/api/staff/walkin", headers=STAFF, json={"item_id": wk, "buyer_email": BUYERS_EMAILS[3]}), 200).json()
check("現場登記的訂單管道為 walkin", "walkin", wres.get("channel"), wres.get("channel") == "walkin")
j(c.post(f"/api/staff/pickups/{wres['id']}/handover", headers=STAFF, json={"code": wres["qr"]["code"], "collect_onsite": True}))
pm = sql("SELECT method, status FROM mock_payments WHERE reservation_id=:r", r=wres["id"])
check("現場收款登記為 onsite_mock", "onsite_mock / mock_paid", pm, [tuple(x) for x in pm] == [("onsite_mock", "mock_paid")])

# ================================================================ 7. 多人同時操作
section("7. 多人同時預訂與同時操作")
hot = available("QA 搶購")
codes = parallel([(lambda cl, h=h: cl.post("/api/buyer/reservations", headers=h, json={"item_id": hot})) for h in BUYERS[4:11]])
check("7 人同時預訂同一件：只有 1 人成功", "1 個 200、其餘 409", sorted(map(str, codes)), codes.count(200) == 1 and codes.count(409) == 6)
n_open = sql("SELECT count(*) FROM reservations WHERE item_id=:i AND status IN ('active','handed_over')", i=hot)[0][0]
check("資料庫中該商品只有 1 筆有效預訂", "1", n_open, n_open == 1)
n_qr = sql("SELECT count(*) FROM qr_tokens q JOIN reservations r ON r.id=q.ref_id AND q.purpose='pickup' WHERE r.item_id=:i", i=hot)[0][0]
check("只發出 1 張取貨 QR", "1", n_qr, n_qr == 1)
n_aud = sql("SELECT count(*) FROM audit_logs WHERE item_id=:i AND from_status='available' AND to_status='reserved'", i=hot)[0][0]
check("稽核紀錄只有 1 筆 available→reserved", "1", n_aud, n_aud == 1)

many = [available(f"QA 同人 {i}") for i in range(6)]
codes = parallel([(lambda cl, x=x: cl.post("/api/buyer/reservations", headers=BUYERS[11], json={"item_id": x})) for x in many])
n = sql("SELECT count(*) FROM reservations r JOIN users u ON u.id=r.buyer_id WHERE u.email=:e AND r.status IN ('active','handed_over')",
        e=BUYERS_EMAILS[11])[0][0]
check("同一人同時預訂 6 件：最多成功 3 件", "3 個 200、3 個 409；資料庫 3 筆", f"{sorted(map(str, codes))}；資料庫 {n} 筆",
      codes.count(200) == 3 and n == 3)

# 同時確認收貨
cc = available("QA 同時確認")
cr = j(c.post("/api/buyer/reservations", headers=BUYER, json={"item_id": cc}))
j(c.post(f"/api/staff/pickups/{cr['id']}/handover", headers=STAFF, json={"code": cr["qr"]["code"], "collect_onsite": True}))
codes = parallel([(lambda cl: cl.post(f"/api/buyer/reservations/{cr['id']}/confirm-receipt", headers=BUYER)) for _ in range(5)])
n_aud = sql("SELECT count(*) FROM audit_logs WHERE item_id=:i AND to_status='sold'", i=cc)[0][0]
check("同時按 5 次確認收貨：只成功 1 次", "1 個 200、4 個 409", sorted(map(str, codes)), codes.count(200) == 1 and codes.count(409) == 4)
check("同時確認收貨：稽核紀錄只有 1 筆 reserved→sold", "1", n_aud, n_aud == 1)
n_ntf = sql("SELECT count(*) FROM notifications WHERE title='商品已完成交付' AND body LIKE :t", t=f"%QA 同時確認 {STAMP}%")[0][0]
check("同時確認收貨：賣家只收到 1 則通知", "1", n_ntf, n_ntf == 1)

# 同時：買家取消 vs 工作人員交付
race_bad = 0
for k in range(4):
    x = available(f"QA 取消交付競爭 {k}")
    rr = j(c.post("/api/buyer/reservations", headers=BUYERS[5 + k], json={"item_id": x}))
    codes = parallel([
        lambda cl, rr=rr, k=k: cl.post(f"/api/buyer/reservations/{rr['id']}/cancel", headers=BUYERS[5 + k]),
        lambda cl, rr=rr: cl.post(f"/api/staff/pickups/{rr['id']}/handover", headers=STAFF,
                                  json={"code": rr["qr"]["code"], "collect_onsite": True}),
    ])
    rs, ist = sql("SELECT r.status, i.status FROM reservations r JOIN items i ON i.id=r.item_id WHERE r.id=:r", r=rr["id"])[0]
    qs = sql("SELECT status FROM qr_tokens WHERE purpose='pickup' AND ref_id=:r", r=rr["id"])[0][0]
    ok = (codes.count(200) == 1 and ((rs == "cancelled" and ist == "available" and qs == "revoked")
                                     or (rs == "handed_over" and ist == "reserved" and qs == "used")))
    if not ok:
        race_bad += 1
        print("    競爭結果", codes, rs, ist, qs)
check("買家取消與工作人員交付同時發生（4 次）：只有一方成功，狀態一致", "每次只有 1 個成功；訂單、商品、QR 一致",
      f"{race_bad} 次不一致", race_bad == 0)

# 同時：取消 vs 模擬付款
race_bad = 0
for k in range(4):
    x = available(f"QA 取消付款競爭 {k}")
    rr = j(c.post("/api/buyer/reservations", headers=BUYERS[5 + k], json={"item_id": x}))
    parallel([
        lambda cl, rr=rr, k=k: cl.post(f"/api/buyer/reservations/{rr['id']}/cancel", headers=BUYERS[5 + k]),
        lambda cl, rr=rr, k=k: cl.post(f"/api/buyer/reservations/{rr['id']}/mock-pay", headers=BUYERS[5 + k]),
    ])
    rs = sql("SELECT status FROM reservations WHERE id=:r", r=rr["id"])[0][0]
    live = sql("SELECT count(*) FROM mock_payments WHERE reservation_id=:r AND status IN ('mock_paid','mock_recorded')", r=rr["id"])[0][0]
    if rs != "active" and live:
        race_bad += 1
        print("    競爭結果", rs, live)
    if rs == "active":  # 取消失敗時把它清掉，避免占用上限
        c.post(f"/api/buyer/reservations/{rr['id']}/cancel", headers=BUYERS[5 + k])
check("取消與模擬付款同時發生（4 次）：已取消的訂單不會留下有效付款", "0 次留下有效付款", f"{race_bad} 次", race_bad == 0)

# 同時：最後一個取貨名額
small = j(c.post("/api/admin/openday-slots", headers=ADMIN, json={
    "date": "2030-09-11", "start_time": "10:00", "end_time": "11:00", "capacity": 1}))
rids = []
for k in range(4):
    x = available(f"QA 名額 {k}")
    rids.append((j(c.post("/api/buyer/reservations", headers=BUYERS[5 + k], json={"item_id": x}))["id"], BUYERS[5 + k]))
codes = parallel([(lambda cl, rid=rid, h=h: cl.post(f"/api/buyer/reservations/{rid}/pickup-slot", headers=h,
                                                    json={"slot_id": small["id"]})) for rid, h in rids])
n = sql("SELECT count(*) FROM reservations WHERE pickup_slot_id=:s AND status IN ('active','handed_over')", s=small["id"])[0][0]
check("4 人同時搶最後 1 個取貨名額：不超賣", "1 個 200；資料庫 1 筆", f"{sorted(map(str, codes))}；資料庫 {n} 筆", n == 1 and codes.count(200) == 1)
for rid, h in rids:
    c.post(f"/api/buyer/reservations/{rid}/cancel", headers=h)

# 同時：Admin 下架 vs 買家預訂
race_bad = 0
for k in range(4):
    x = available(f"QA 下架預訂競爭 {k}")
    codes = parallel([
        lambda cl, x=x: cl.post(f"/api/admin/items/{x}/status", headers=ADMIN, json={"to": "stored", "reason": "QA"}),
        lambda cl, x=x, k=k: cl.post("/api/buyer/reservations", headers=BUYERS[5 + k], json={"item_id": x}),
    ])
    ist = item_status(x)
    nres = sql("SELECT count(*) FROM reservations WHERE item_id=:i AND status IN ('active','handed_over')", i=x)[0][0]
    # Stored 現在也可以預訂：先下架再預訂時兩者都會成功，只要商品狀態與有效預訂數一致即可
    ok = codes.count(200) >= 1 and ((ist == "stored" and nres == 0) or (ist == "reserved" and nres == 1))
    if not ok:
        race_bad += 1
        print("    競爭結果", codes, ist, nres)
    for rr in j(c.get("/api/buyer/reservations", headers=BUYERS[5 + k]))["reservations"]:
        if rr["status"] == "active":
            c.post(f"/api/buyer/reservations/{rr['id']}/cancel", headers=BUYERS[5 + k])
check("Admin 改狀態與買家預訂同時發生（4 次）：商品狀態與有效預訂一致", "狀態一致",
      f"{race_bad} 次不一致", race_bad == 0)

# 同時：賣家撤回 vs 倉庫入口掃描報到
race_bad = 0
for k in range(4):
    x = draft(title=f"QA 撤回報到競爭 {k} {STAMP}")
    code_ = publish(x)
    codes = parallel([lambda cl, x=x: cl.post(f"/api/seller/items/{x}/withdraw", headers=SELLER),
                      lambda cl, code_=code_: cl.post("/api/warehouse/scan", headers=STAFF, json={"code": code_})])
    ist = item_status(x)
    nrec = sql("SELECT count(*) FROM warehouse_checkin_records WHERE item_id=:i", i=x)[0][0]
    tst = sql("SELECT status FROM checkin_tokens WHERE item_id=:i ORDER BY id", i=x)[0][0]
    ok = sorted(codes) == [200, 409] and ((ist == "listed" and nrec == 1 and tst == "used") or (ist == "draft" and nrec == 0 and tst == "revoked"))
    if not ok:
        race_bad += 1
        print("    競爭結果", codes, ist, nrec, tst)
check("賣家撤回與入庫掃描同時發生（4 次）：只有一方成功，狀態一致", "每次只有 1 個成功",
      f"{race_bad} 次不一致", race_bad == 0)

# 同時：同一張入庫 QR 在多個掃描器同時掃描
race_bad = 0
for k in range(3):
    x = draft(title=f"QA 同時掃描 {k} {STAMP}")
    code_ = publish(x)
    codes = parallel([lambda cl, code_=code_: cl.post("/api/warehouse/scan", headers=STAFF, json={"code": code_})] * 6)
    nrec = sql("SELECT count(*) FROM warehouse_checkin_records WHERE item_id=:i", i=x)[0][0]
    nopen = sql("SELECT count(*) FROM gate_access_logs WHERE item_id=:i AND opened = :t", i=x, t=True)[0][0]
    if not (codes.count(200) == 1 and nrec == 1 and nopen == 1):
        race_bad += 1
        print("    同時掃描", codes, nrec, nopen)
check("同一張入庫 QR 同時掃描 6 次（3 輪）：只報到 1 次、閘門只開 1 次", "每輪 1 個成功", f"{race_bad} 輪不一致", race_bad == 0)

# 同時：兩位工作人員品管同一件商品
x = draft(title=f"QA 同時品管 {STAMP}")
to_stored(x)
codes = parallel([(lambda cl, h=h: cl.post(f"/api/staff/items/{x}/inspection", headers=h, json={
    "length_cm": 30, "width_cm": 30, "height_cm": 90, "function_test": "passed", "grade": "B", "result": "pass"}))
    for h in (STAFF, STAFF_ONLY)])
n_ins = sql("SELECT count(*) FROM inspections WHERE item_id=:i", i=x)[0][0]
n_aud = sql("SELECT count(*) FROM audit_logs WHERE item_id=:i AND to_status='available'", i=x)[0][0]
check("兩位工作人員同時品管同一件商品：只有 1 筆品管紀錄", "1 個 200；品管 1 筆、上架紀錄 1 筆",
      f"{sorted(map(str, codes))}；品管 {n_ins} 筆、上架紀錄 {n_aud} 筆", codes.count(200) == 1 and n_ins == 1 and n_aud == 1)

five = [x for x in PARALLEL_LOG if not isinstance(x, int) or x >= 500]
check(f"所有同時操作（{len(PARALLEL_LOG)} 個請求）沒有 500 錯誤或連線失敗", "0 個", five, not five)

# ================================================================ 8. API 錯誤處理
section("8. API 錯誤處理（不應出現 500）")
probes = [
    ("GET", "/api/items/abc", None, 422), ("GET", "/api/items/99999999", None, 404),
    ("POST", "/api/buyer/reservations", "not json", 422), ("POST", "/api/buyer/reservations", {}, 422),
    ("POST", "/api/buyer/reservations", {"item_id": "x"}, 422), ("POST", "/api/buyer/reservations", {"item_id": -1}, 404),
    ("POST", "/api/buyer/reservations/99999999/cancel", {}, 404), ("POST", "/api/staff/scan", {"code": "DX1:pickup:1:1:1"}, 404),
    ("POST", "/api/staff/scan", {"code": "DX1:pickup:a:b:c:d"}, 400), ("POST", "/api/staff/scan", {"code": "x" * 5000}, 404),
    ("GET", "/api/items?min_price=abc", None, 422), ("GET", "/api/items?sort=weird", None, 200),
    ("GET", "/api/items?status=draft,sold,available", None, 200), ("PATCH", "/api/seller/items/99999999", {"title": "x"}, 404),
    ("POST", "/api/staff/pickups/99999999/handover", {"code": "x"}, 404), ("GET", "/api/nonexistent", None, 404),
]
hdr = {"/api/buyer": BUYER, "/api/staff": STAFF, "/api/seller": SELLER}
for m, p, body, want in probes:
    h = next((v for k, v in hdr.items() if p.startswith(k)), {})
    if body == "not json":
        r = c.request(m, p, headers={**h, "Content-Type": "application/json"}, content=b"{oops")
    else:
        r = c.request(m, p, headers=h, json=body) if body is not None else c.request(m, p, headers=h)
    check(f"{m} {p[:60]} {'(' + str(body)[:20] + ')' if body else ''}", f"HTTP {want}（不是 500）", f"HTTP {r.status_code}",
          r.status_code == want)

# ================================================================ 9. 資料一致性（直接查資料庫）
section("9. 資料庫一致性：沒有遺失或重複紀錄")
q = lambda s: sql(s)[0][0]  # noqa: E731
check("每件商品最多 1 筆有效預訂", "0 件違反",
      q("SELECT count(*) FROM (SELECT item_id FROM reservations WHERE status IN ('active','handed_over') GROUP BY item_id HAVING count(*)>1) t"),
      q("SELECT count(*) FROM (SELECT item_id FROM reservations WHERE status IN ('active','handed_over') GROUP BY item_id HAVING count(*)>1) t") == 0)
v = q("SELECT count(*) FROM items i WHERE i.status='reserved' AND NOT EXISTS (SELECT 1 FROM reservations r WHERE r.item_id=i.id AND r.status IN ('active','handed_over'))")
check("已預訂商品都有對應的有效預訂", "0 件遺失", v, v == 0)
v = q("SELECT count(*) FROM items i WHERE i.status='available' AND EXISTS (SELECT 1 FROM reservations r WHERE r.item_id=i.id AND r.status IN ('active','handed_over'))")
check("可預訂商品沒有殘留的有效預訂", "0 件", v, v == 0)
v = q("SELECT count(*) FROM reservations r JOIN items i ON i.id=r.item_id WHERE r.status='completed' AND i.status NOT IN ('sold','picked_up')")
check("已完成訂單的商品都是 sold／picked_up", "0 筆不一致", v, v == 0)
v = q("SELECT count(*) FROM items i WHERE i.status IN ('sold','picked_up') AND NOT EXISTS (SELECT 1 FROM reservations r WHERE r.item_id=i.id AND r.status='completed')")
check("sold／picked_up 商品都有已完成的訂單", "0 件（seed 示範資料除外則另計）", v, v == 0)
v = q("SELECT count(*) FROM (SELECT reservation_id FROM mock_payments WHERE status IN ('mock_paid','mock_recorded') GROUP BY reservation_id HAVING count(*)>1) t")
check("沒有重複的有效付款", "0", v, v == 0)
v = q("SELECT count(*) FROM mock_payments p JOIN reservations r ON r.id=p.reservation_id WHERE r.status IN ('cancelled','no_show') AND p.status IN ('mock_paid','mock_recorded')")
check("已取消／未取貨的訂單沒有殘留有效付款", "0", v, v == 0)
v = q("SELECT count(*) FROM mock_payments p JOIN reservations r ON r.id=p.reservation_id JOIN items i ON i.id=r.item_id WHERE i.listing_type='donate'")
check("捐贈訂單沒有付款紀錄", "0", v, v == 0)
v = q("SELECT count(*) FROM reservations r JOIN qr_tokens t ON t.purpose='pickup' AND t.ref_id=r.id WHERE r.status IN ('handed_over','completed') AND t.status<>'used'")
check("已交付的訂單，取貨 QR 都已核銷", "0", v, v == 0)
v = q("SELECT count(*) FROM reservations r JOIN qr_tokens t ON t.purpose='pickup' AND t.ref_id=r.id WHERE r.status IN ('cancelled','no_show') AND t.status='active'")
check("已取消的訂單，取貨 QR 都已作廢", "0", v, v == 0)
v = q("SELECT count(*) FROM (SELECT ref_id FROM qr_tokens WHERE purpose='pickup' GROUP BY ref_id HAVING count(*)>1) t")
check("每筆訂單只有 1 張取貨 QR", "0 筆重複", v, v == 0)
v = q("SELECT count(*) FROM (SELECT storage_slot_id FROM items WHERE storage_slot_id IS NOT NULL AND status IN ('stored','available','reserved') GROUP BY storage_slot_id HAVING count(*)>1) t")
check("同一儲位沒有兩件商品", "0", v, v == 0)
IN_STOCK = "EXISTS (SELECT 1 FROM warehouse_inventory w WHERE w.item_id=i.id AND w.status='in_stock')"
# 審核通過即可預訂：已預訂但尚未入庫的商品本來就沒有儲位，只檢查「實際在倉庫中」的商品
v = q("SELECT count(*) FROM items i WHERE (i.status IN ('stored','available') OR (i.status='reserved' AND " + IN_STOCK + ")) "
      "AND i.storage_slot_id IS NULL")
check("倉庫中的商品都有儲位", "0 件遺失儲位", v, v == 0)
v = q("SELECT count(*) FROM (SELECT item_id FROM checkin_tokens WHERE status='active' GROUP BY item_id HAVING count(*)>1) t")
check("每件商品最多 1 張有效入庫 QR", "0", v, v == 0)
v = q("SELECT count(*) FROM checkin_tokens t JOIN items i ON i.id=t.item_id WHERE t.status='active' AND i.status <> 'listed' "
      "AND NOT (i.status='reserved' AND NOT " + IN_STOCK + ")")
check("只有審核通過、尚未入庫的商品有有效的入庫 QR", "0", v, v == 0)
v = q("SELECT count(*) FROM checkin_tokens t JOIN items i ON i.id=t.item_id WHERE i.status IN ('draft','pending_review','revision_requested','review_rejected') AND t.status='active'")
check("送審中、要求補件、審核未通過的商品沒有入庫 QR", "0", v, v == 0)
v = q("SELECT count(*) FROM checkin_tokens t WHERE t.review_id IS NOT NULL AND NOT EXISTS "
      "(SELECT 1 FROM product_reviews r WHERE r.id=t.review_id AND r.status='approved')")
check("每張入庫 QR 都對應一筆核准紀錄", "0", v, v == 0)
v = q("SELECT count(*) FROM (SELECT item_id FROM product_reviews WHERE status='pending' GROUP BY item_id HAVING count(*)>1) t")
check("每件商品最多 1 筆待審核申請", "0", v, v == 0)
v = q("SELECT count(*) FROM items i WHERE i.status='pending_review' AND NOT EXISTS "
      "(SELECT 1 FROM product_reviews r WHERE r.item_id=i.id AND r.status='pending')")
check("等待審核的商品都有待審核申請", "0", v, v == 0)
v = q("SELECT count(*) FROM gate_access_logs WHERE opened = true AND result <> 'granted'")
check("閘門只在驗證成功時開啟", "0", v, v == 0)
v = q("SELECT count(*) FROM items i WHERE (i.status IN ('stored','available') OR (i.status='reserved' AND i.storage_slot_id IS NOT NULL)) AND NOT EXISTS "
      "(SELECT 1 FROM warehouse_inventory w WHERE w.item_id=i.id AND w.status='in_stock' AND w.storage_slot_id=i.storage_slot_id)")
check("倉庫中的商品都有一致的庫存紀錄（儲位相同）", "0", v, v == 0)
v = q("SELECT count(*) FROM warehouse_inventory w JOIN items i ON i.id=w.item_id WHERE w.status='in_stock' "
      "AND i.status NOT IN ('stored','available','reserved')")
check("離開倉庫的商品，庫存紀錄都已釋出", "0", v, v == 0)
v = q("SELECT count(*) FROM items i WHERE i.status='stored' AND NOT EXISTS (SELECT 1 FROM warehouse_checkin_records r "
      "WHERE r.item_id=i.id AND r.status='confirmed') AND EXISTS (SELECT 1 FROM checkin_tokens t WHERE t.item_id=i.id)")
check("每件 Stored 商品都有「確認交付」的報到紀錄", "0", v, v == 0)
# 稽核紀錄的最後狀態必須等於商品目前狀態（本次測試建立的商品）
rows = sql("""SELECT i.id, i.status, (SELECT a.to_status FROM audit_logs a WHERE a.item_id=i.id AND a.action='status_change'
              ORDER BY a.id DESC LIMIT 1) FROM items i WHERE i.title LIKE :t""", t=f"%{STAMP}%")
bad = [(r[0], r[1], r[2]) for r in rows if (r[2] or "draft") != r[1]]
check(f"本次 {len(rows)} 件商品：稽核紀錄最後狀態 = 商品目前狀態", "0 件不一致", bad[:5], not bad)
v = q("SELECT count(*) FROM users GROUP BY email HAVING count(*)>1") if sql("SELECT count(*) FROM (SELECT email FROM users GROUP BY email HAVING count(*)>1) t")[0][0] else 0
check("沒有重複的帳號", "0", v, v == 0)
tx = j(c.get("/api/me/transactions", headers=BUYER))
db_n = q(f"SELECT count(*) FROM reservations r JOIN users u ON u.id=r.buyer_id WHERE u.email='{BUYERS_EMAILS[0]}'")
check("買家交易紀錄筆數與資料庫一致", f"{db_n}", len(tx["purchases"]), len(tx["purchases"]) == db_n)
pay = j(c.get("/api/admin/payments", headers=ADMIN))
db_total = q("SELECT coalesce(sum(amount),0) FROM mock_payments WHERE status IN ('mock_paid','mock_recorded')")
check("Admin 模擬交易合計與資料庫一致", f"{db_total}", pay["paid_total"], pay["paid_total"] == db_total)
check("Admin 交易紀錄標示為模擬", "is_mock = true", pay.get("is_mock"), pay.get("is_mock") is True)
st = j(c.get("/api/admin/stats", headers=ADMIN))
check("Admin 統計回應正常", "有內容", list(st)[:6], bool(st))

json.dump({"label": args.label, "base": B, "stamp": STAMP, "results": RESULTS}, open(args.out, "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
fails = [r for r in RESULTS if not r["pass"]]
print(f"\n共 {len(RESULTS)} 項，通過 {len(RESULTS) - len(fails)}，失敗 {len(fails)}")
sys.exit(1 if fails else 0)
