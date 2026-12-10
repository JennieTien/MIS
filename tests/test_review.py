"""商品上架人工審核（Reviewer）：獨立登入、權限、送審 → 核准／拒絕／要求補件、QR 產生時機、
Marketplace 顯示規則、賣家與審核員私訊，以及「審核通過 ≠ 已入庫」的庫存狀態分離。"""
import threading

from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from backend.database import SessionLocal
from backend.main import app
from backend.models import (AuditLog, CheckinToken, Item, ProductReview, ReviewerLoginAttempt, ReviewHistory,
                            ReviewMessage)
from backend.reviewer_auth import hash_password
from conftest import REVIEWER_PASS, REVIEWER_USER, XHR, login, png_bytes, publish, reviewer_client
from test_flows import _create_listing
from test_phase2 import PASS, _free_slot, _scan
from test_phase4 import _pickup_slot


def _draft(client, h, title):
    iid = _create_listing(client, h, title=title)
    client.post(f"/api/seller/items/{iid}/ai/describe", headers=h)
    client.patch(f"/api/seller/items/{iid}", headers=h, json={"description_confirmed": True})
    return iid


def _submit(client, h, title, note=""):
    iid = _draft(client, h, title)
    r = client.post(f"/api/seller/items/{iid}/submit", headers=h, json={"note": note})
    assert r.status_code == 200, r.text
    return iid


def _tokens(iid):
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(CheckinToken).where(CheckinToken.item_id == iid))


def _public_ids(client):
    ids = set()
    for st in ("listed", "stored", "available", "reserved", "sold,picked_up"):
        ids |= {i["id"] for i in client.get(f"/api/items?status={st}").json()}
    return ids


RV = reviewer_client


# ---------- Reviewer 登入與 Session ----------

def test_reviewer_login_session_cookie_and_logout(client):
    c = TestClient(app)
    assert c.get("/api/reviewer/session").status_code == 401
    assert c.get("/api/reviewer/overview").status_code == 401
    # 錯誤的帳號或密碼
    assert c.post("/api/reviewer/login", headers=XHR, json={"username": REVIEWER_USER, "password": "wrong"}).status_code == 401
    assert c.post("/api/reviewer/login", headers=XHR, json={"username": "admin", "password": REVIEWER_PASS}).status_code == 401
    # 沒有 X-Requested-With（例如跨站表單）不能登入
    assert c.post("/api/reviewer/login", json={"username": REVIEWER_USER, "password": REVIEWER_PASS}).status_code == 403
    r = c.post("/api/reviewer/login", headers=XHR, json={"username": REVIEWER_USER, "password": REVIEWER_PASS})
    assert r.status_code == 200 and r.json() == {"account": REVIEWER_USER, "role": "reviewer"}
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api/reviewer" in cookie
    assert REVIEWER_PASS not in r.text and "token" not in r.json()  # Session token 只在 HttpOnly Cookie
    assert c.get("/api/reviewer/session").json()["account"] == REVIEWER_USER
    # 改變狀態的請求必須帶 X-Requested-With
    assert c.post("/api/reviewer/notifications/read").status_code == 403
    assert c.post("/api/reviewer/notifications/read", headers=XHR).status_code == 200
    c.post("/api/reviewer/logout", headers=XHR)
    assert c.get("/api/reviewer/session").status_code == 401


def test_reviewer_login_lockout_and_credential_rotation(client, monkeypatch):
    c = TestClient(app)
    with SessionLocal() as db:  # 前面測試留下的失敗紀錄不算
        db.execute(delete(ReviewerLoginAttempt))
        db.commit()
    try:
        for _ in range(5):
            assert c.post("/api/reviewer/login", headers=XHR,
                          json={"username": REVIEWER_USER, "password": "nope"}).status_code == 401
        # 第 6 次即使密碼正確也暫時鎖定
        assert c.post("/api/reviewer/login", headers=XHR,
                      json={"username": REVIEWER_USER, "password": REVIEWER_PASS}).status_code == 429
    finally:
        with SessionLocal() as db:
            db.execute(delete(ReviewerLoginAttempt))
            db.commit()
    assert c.post("/api/reviewer/login", headers=XHR,
                  json={"username": REVIEWER_USER, "password": REVIEWER_PASS}).status_code == 200
    # 管理者更換密碼後，舊 Session 立即失效
    monkeypatch.setenv("DX_REVIEWER_PASSWORD_HASH", hash_password("another-password-456", iterations=1000))
    assert c.get("/api/reviewer/session").status_code == 401
    # 未設定帳密時審核登入停用
    monkeypatch.setenv("DX_REVIEWER_PASSWORD_HASH", "")
    assert c.post("/api/reviewer/login", headers=XHR,
                  json={"username": REVIEWER_USER, "password": REVIEWER_PASS}).status_code == 503


def test_password_is_hashed_not_stored_in_plaintext():
    import os
    assert os.environ["DX_REVIEWER_PASSWORD_HASH"].startswith("pbkdf2_sha256$")
    assert REVIEWER_PASS not in os.environ["DX_REVIEWER_PASSWORD_HASH"]
    for path in ("frontend/js/pages/review.js", "frontend/js/api.js", "backend/config.py", ".env.example"):
        with open(path, encoding="utf-8") as f:
            assert REVIEWER_PASS not in f.read()


# ---------- 權限：一般使用者不能進 Reviewer；Reviewer 不能買賣 ----------

def test_regular_users_cannot_use_reviewer_api(client, H):
    iid = _submit(client, H["seller"], "權限：送審中")
    for who in ("seller", "buyer", "staff", "admin"):
        h = {**H[who], **XHR}
        assert client.get("/api/reviewer/overview", headers=h).status_code == 401, who
        assert client.get("/api/reviewer/reviews?tab=pending", headers=h).status_code == 401, who
        assert client.get(f"/api/reviewer/items/{iid}", headers=h).status_code == 401, who
        assert client.post(f"/api/reviewer/items/{iid}/approve", headers=h, json={}).status_code == 401, who
    # 賣家不能自行產生 Approved：任何角色都不能用狀態 API 把待審商品改成 listed
    assert client.post(f"/api/admin/items/{iid}/status", headers=H["admin"], json={"to": "listed"}).status_code == 403
    assert client.post(f"/api/seller/items/{iid}/publish", headers=H["seller"]).status_code == 409  # 已在等待審核
    with SessionLocal() as db:
        assert db.get(Item, iid).status == "pending_review"
    assert _tokens(iid) == 0


def test_reviewer_cannot_buy_sell_or_manage(client, H):
    rv = RV()
    avail = client.get("/api/items?status=available").json()[0]["id"]
    for method, path, body in (
            ("post", "/api/buyer/reservations", {"item_id": avail}),
            ("get", "/api/buyer/reservations", None),
            ("post", "/api/seller/items", {"listing_type": "sell"}),
            ("get", "/api/seller/items", None),
            ("get", "/api/me/transactions", None),
            ("patch", "/api/auth/me", {"name": "x"}),
            ("get", "/api/notifications", None),
            ("get", "/api/admin/settings", None),
            ("put", "/api/admin/settings", {"reservation_limit": 9}),
            ("get", "/api/admin/payments", None),
            ("post", "/api/staff/walkin", {"item_id": avail, "buyer_email": "buyer.demo@g.nccu.edu.tw"}),
            ("post", "/api/warehouse/scan", {"code": "x"})):
        kw = {"headers": XHR}
        if body is not None:
            kw["json"] = body
        assert getattr(rv, method)(path, **kw).status_code == 401, path
    # Reviewer API 本身沒有任何交易／付款／設定的端點
    paths = {r.path for r in app.routes if getattr(r, "path", "").startswith("/api/reviewer")}
    assert not any(w in p for p in paths for w in ("reserv", "pay", "settings", "handover", "walkin"))


# ---------- 送審：不公開、不可預訂、沒有 QR ----------

def test_submit_for_review_is_not_public_not_reservable_and_has_no_qr(client, H):
    h = login(client, "rv.submit@g.nccu.edu.tw")
    iid = _submit(client, h, "送審商品", note="冰箱門把有一點鬆")
    with SessionLocal() as db:
        item = db.get(Item, iid)
        rv = db.scalar(select(ProductReview).where(ProductReview.item_id == iid))
        assert item.status == "pending_review" and item.listed_at is None
        assert (rv.status, rv.round, rv.seller_note, rv.reviewer_account) == ("pending", 1, "冰箱門把有一點鬆", None)
    assert _tokens(iid) == 0
    page = client.get(f"/api/seller/items/{iid}/checkin", headers=h).json()
    assert page["qr"] is None
    # 不在 Marketplace（任何狀態篩選都不會出現），其他人也看不到商品頁
    assert iid not in _public_ids(client)
    assert iid not in {i["id"] for i in client.get("/api/items?status=pending_review").json()}
    assert client.get(f"/api/items/{iid}", headers=H["buyer"]).status_code == 404
    assert client.get(f"/api/items/{iid}").status_code == 404
    # 買家不能預訂
    assert client.post("/api/buyer/reservations", headers=H["buyer"], json={"item_id": iid}).status_code == 404
    # 送審中賣家不能直接修改，也不能重複送審
    assert client.patch(f"/api/seller/items/{iid}", headers=h, json={"price": 1}).status_code == 409
    assert client.post(f"/api/seller/items/{iid}/submit", headers=h).status_code == 409
    # 出現在 Reviewer Dashboard，並通知審核員
    rows = RV().get("/api/reviewer/reviews?tab=pending").json()
    row = next(r for r in rows if r["id"] == iid)
    assert row["title"] == "送審商品" and row["category"]["slug"] == "fan" and row["price"] == 250
    assert row["dims"]["length"] == 40 and row["seller"]["email"] == "rv.submit@g.nccu.edu.tw"
    assert row["review"]["submitted_at"] and row["cover"]
    notes = RV().get("/api/reviewer/notifications").json()
    assert any(n["item_id"] == iid and n["kind"] == "new_submission" for n in notes)
    mine = next(i for i in client.get("/api/seller/items", headers=h).json() if i["id"] == iid)
    assert mine["status_label"] == "等待審核" and mine["review"]["status"] == "pending"


# ---------- 核准：公開、可預訂、產生 QR ----------

def test_approve_publishes_and_issues_qr_only_after_approval(client, H):
    h = login(client, "rv.approve@g.nccu.edu.tw")
    me = client.get("/api/auth/me", headers=h).json()
    iid = _submit(client, h, "核准商品")
    detail = RV().get(f"/api/reviewer/items/{iid}").json()
    assert detail["can_decide"] and detail["photos"] and detail["ai"]["copy"]
    assert detail["usage_period"] == "1to2" and detail["accessories"] == "full" and detail["has_manual"] is True
    assert detail["function_status"] == "normal" and detail["seller_condition"] == 4
    assert detail["checkin_qr"] is None
    assert _tokens(iid) == 0

    r = RV().post(f"/api/reviewer/items/{iid}/approve", headers=XHR, json={"comment": "資料完整"})
    assert r.status_code == 200 and r.json()["item"]["status"] == "listed"
    with SessionLocal() as db:
        rv = db.scalar(select(ProductReview).where(ProductReview.item_id == iid))
        tok = db.scalar(select(CheckinToken).where(CheckinToken.item_id == iid))
        item = db.get(Item, iid)
        assert rv.status == "approved" and rv.reviewer_account == REVIEWER_USER and rv.reviewed_at
        assert item.listed_at is not None
        # QR 綁定 Listing ID、Seller ID 與核准紀錄；內容只有隨機 token
        assert (tok.item_id, tok.seller_id, tok.review_id, tok.status) == (iid, me["id"], rv.id, "active")
        actions = [x.action for x in db.scalars(select(ReviewHistory).where(ReviewHistory.item_id == iid)
                                                .order_by(ReviewHistory.id))]
        assert actions == ["submitted", "approved", "qr_issued"]
        audit = db.scalar(select(AuditLog).where(AuditLog.item_id == iid, AuditLog.to_status == "listed"))
        assert audit.actor_id is None and audit.actor_label == f"reviewer:{REVIEWER_USER}"
    page = client.get(f"/api/seller/items/{iid}/checkin", headers=h).json()
    code = page["qr"]["code"]
    assert code.startswith("DX1:checkin:") and str(iid) not in code and "rv.approve" not in code
    assert page["stock_state"] == "not_received"
    # Reviewer 只看得到「已產生 QR」，看不到 QR 內容
    d = RV().get(f"/api/reviewer/items/{iid}").json()
    assert d["checkin_qr"]["status"] == "active" and code not in str(d)
    # 現在公開在 Marketplace，可以被瀏覽與預訂
    assert iid in {i["id"] for i in client.get("/api/items").json()}
    assert client.get(f"/api/items/{iid}").status_code == 200
    notes = client.get("/api/notifications", headers=h).json()
    assert any(n["title"] == "審核通過・商品已公開" for n in notes)
    # 不能重複審核或重複產生 QR
    assert RV().post(f"/api/reviewer/items/{iid}/approve", headers=XHR, json={}).status_code == 409
    assert RV().post(f"/api/reviewer/items/{iid}/reject", headers=XHR, json={"reason": "x"}).status_code == 409
    assert _tokens(iid) == 1


def test_concurrent_approvals_only_one_succeeds(client, H):
    h = login(client, "rv.race@g.nccu.edu.tw")
    for k in range(3):
        iid = _submit(client, h, f"同時核准 {k}")
        a, b = TestClient(app), TestClient(app)
        for c in (a, b):
            assert c.post("/api/reviewer/login", headers=XHR,
                          json={"username": REVIEWER_USER, "password": REVIEWER_PASS}).status_code == 200
        barrier, out = threading.Barrier(2), []

        def go(c, path, body):
            barrier.wait()
            out.append(c.post(path, headers=XHR, json=body).status_code)

        ts = [threading.Thread(target=go, args=(a, f"/api/reviewer/items/{iid}/approve", {})),
              threading.Thread(target=go, args=(b, f"/api/reviewer/items/{iid}/reject", {"reason": "同時拒絕"}))]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert sorted(out) == [200, 409], out
        with SessionLocal() as db:
            decided = db.scalar(select(func.count()).select_from(ProductReview).where(
                ProductReview.item_id == iid, ProductReview.status.in_(["approved", "rejected"])))
            status = db.get(Item, iid).status
        assert decided == 1
        assert (status, _tokens(iid)) in {("listed", 1), ("review_rejected", 0)}


# ---------- 拒絕：必須填原因、不公開、沒有 QR ----------

def test_reject_requires_reason_and_seller_sees_it(client, H):
    h = login(client, "rv.reject@g.nccu.edu.tw")
    iid = _submit(client, h, "拒絕商品")
    for reason in ("", "   "):
        r = RV().post(f"/api/reviewer/items/{iid}/reject", headers=XHR, json={"reason": reason})
        assert r.status_code == 400
    assert RV().post(f"/api/reviewer/items/{iid}/reject", headers=XHR, json={}).status_code == 400
    with SessionLocal() as db:
        assert db.get(Item, iid).status == "pending_review"
    r = RV().post(f"/api/reviewer/items/{iid}/reject", headers=XHR, json={"reason": "照片與商品不符"})
    assert r.status_code == 200 and r.json()["item"]["status"] == "review_rejected"
    assert _tokens(iid) == 0
    assert iid not in _public_ids(client)
    assert client.post("/api/buyer/reservations", headers=H["buyer"], json={"item_id": iid}).status_code == 404
    st = client.get(f"/api/seller/items/{iid}/review", headers=h).json()
    assert st["item"]["status"] == "review_rejected" and st["item"]["status_label"] == "審核未通過"
    assert st["reviews"][0]["status"] == "rejected" and st["reviews"][0]["comment"] == "照片與商品不符"
    assert st["qr"] is None and st["can_edit"] and st["can_resubmit"]
    assert any(n["title"] == "審核未通過" and "照片與商品不符" in n["body"] and "重新送出審核" in n["body"]
               for n in client.get("/api/notifications", headers=h).json())
    assert any(r["id"] == iid for r in RV().get("/api/reviewer/reviews?tab=rejected").json())
    # 審核未通過：賣家可以修正照片與商品說明後重新送審（仍不會公開、也不會有 QR，直到審核員核准）
    old_photo = st["item"]["photos"][0]["id"] if st["item"].get("photos") else None
    up = client.post(f"/api/seller/items/{iid}/photos", headers=h,
                     files={"file": ("new.png", png_bytes((90, 120, 150)), "image/png")}, data={"kind": "photo"})
    assert up.status_code == 200, up.text
    if old_photo:
        assert client.delete(f"/api/seller/items/{iid}/photos/{old_photo}", headers=h).status_code == 200
    r = client.patch(f"/api/seller/items/{iid}", headers=h, json={"general_description": "已重新拍攝正面照片",
                                                                   "description_confirmed": True})
    assert r.status_code == 200 and r.json()["description"] == "已重新拍攝正面照片"
    assert iid not in _public_ids(client) and _tokens(iid) == 0
    r = client.post(f"/api/seller/items/{iid}/submit", headers=h, json={"note": "照片已重拍"})
    assert r.status_code == 200, r.text
    st = client.get(f"/api/seller/items/{iid}/review", headers=h).json()
    assert st["item"]["status"] == "pending_review" and st["reviews"][0]["round"] == 2
    assert any(r["id"] == iid for r in RV().get("/api/reviewer/reviews?tab=pending").json())
    # 送審中又不能修改
    assert client.patch(f"/api/seller/items/{iid}", headers=h, json={"title": "x"}).status_code == 409
    assert client.post(f"/api/seller/items/{iid}/cancel", headers=h).status_code == 200


# ---------- 要求補件 → 賣家修改 → 重新送審 ----------

def test_request_revision_then_resubmit(client, H):
    h = login(client, "rv.revise@g.nccu.edu.tw")
    iid = _submit(client, h, "補件商品")
    assert RV().post(f"/api/reviewer/items/{iid}/request-revision", headers=XHR, json={"reason": " "}).status_code == 400
    r = RV().post(f"/api/reviewer/items/{iid}/request-revision", headers=XHR, json={"reason": "請補充尺寸與細節照片"})
    assert r.status_code == 200 and r.json()["item"]["status"] == "revision_requested"
    assert _tokens(iid) == 0 and iid not in _public_ids(client)
    st = client.get(f"/api/seller/items/{iid}/review", headers=h).json()
    assert st["can_edit"] and st["can_resubmit"] and st["reviews"][0]["comment"] == "請補充尺寸與細節照片"
    # 賣家可以修改（描述需要重新確認）後重新送審
    assert client.patch(f"/api/seller/items/{iid}", headers=h, json={"height_cm": 95, "price": 220}).status_code == 200
    assert client.post(f"/api/seller/items/{iid}/submit", headers=h).status_code == 400  # 描述尚未重新確認
    client.patch(f"/api/seller/items/{iid}", headers=h, json={"description_confirmed": True})
    r = client.post(f"/api/seller/items/{iid}/submit", headers=h, json={"note": "已補上尺寸"})
    assert r.status_code == 200 and r.json()["item"]["status"] == "pending_review"
    assert r.json()["review"]["round"] == 2
    d = RV().get(f"/api/reviewer/items/{iid}").json()
    assert [x["round"] for x in d["reviews"]] == [2, 1] and d["reviews"][0]["seller_note"] == "已補上尺寸"
    changed = {c["field"] for c in d["revisions"][1]["changes"]}
    assert {"price", "dims"} <= changed
    assert [x["action"] for x in d["history"]] == ["submitted", "revision_requested", "resubmitted"]
    assert any(n["item_id"] == iid and n["kind"] == "resubmission" for n in RV().get("/api/reviewer/notifications").json())
    assert RV().post(f"/api/reviewer/items/{iid}/approve", headers=XHR, json={}).status_code == 200
    assert _tokens(iid) == 1


# ---------- 私訊 ----------

def test_seller_reviewer_messaging(client, H):
    h = login(client, "rv.msg@g.nccu.edu.tw")
    draft = _draft(client, h, "私訊草稿")
    # 尚未送審不能私訊；Reviewer 看不到草稿
    assert client.post(f"/api/seller/items/{draft}/messages", headers=h, json={"body": "hi"}).status_code == 409
    assert RV().get(f"/api/reviewer/items/{draft}").status_code == 404
    iid = _submit(client, h, "私訊商品")
    assert client.post(f"/api/seller/items/{iid}/messages", headers=h, json={"body": "請問需要補照片嗎？"}).status_code == 200
    assert client.post(f"/api/seller/items/{iid}/messages", headers=h, json={"body": "   "}).status_code == 400
    ov = RV().get("/api/reviewer/overview").json()
    assert ov["unread_messages"] >= 1
    conv = next(c for c in RV().get("/api/reviewer/conversations").json() if c["item_id"] == iid)
    assert conv["unread"] == 1 and conv["last_message"]["body"] == "請問需要補照片嗎？"
    msgs = RV().get(f"/api/reviewer/items/{iid}/messages").json()  # 開啟對話 → 標記已讀
    assert [m["sender_role"] for m in msgs] == ["seller"] and msgs[0]["created_at"]
    assert next(c for c in RV().get("/api/reviewer/conversations").json() if c["item_id"] == iid)["unread"] == 0
    r = RV().post(f"/api/reviewer/items/{iid}/messages", headers=XHR, json={"body": "請補一張背面照片"})
    assert r.status_code == 200 and r.json()["sender"] == "審核員"
    RV().post(f"/api/reviewer/items/{iid}/messages", headers=XHR, json={"body": "謝謝"})
    mine = next(i for i in client.get("/api/seller/items", headers=h).json() if i["id"] == iid)
    assert mine["unread_messages"] == 2
    assert client.get("/api/seller/review-inbox", headers=h).json()["unread"] >= 2
    st = client.get(f"/api/seller/items/{iid}/review", headers=h).json()
    assert [m["body"] for m in st["messages"]] == ["請問需要補照片嗎？", "請補一張背面照片", "謝謝"]
    assert next(i for i in client.get("/api/seller/items", headers=h).json() if i["id"] == iid)["unread_messages"] == 0
    with SessionLocal() as db:
        m = db.scalar(select(ReviewMessage).where(ReviewMessage.item_id == iid, ReviewMessage.sender_role == "reviewer"))
        assert m.sender_user_id is None and m.sender_account == REVIEWER_USER and m.read_at
    # 其他使用者（買家、別的賣家）不能讀或寫這段對話
    for who in ("buyer", "seller"):
        assert client.get(f"/api/seller/items/{iid}/review", headers=H[who]).status_code == 404
        assert client.post(f"/api/seller/items/{iid}/messages", headers=H[who], json={"body": "x"}).status_code == 404
    assert client.get(f"/api/reviewer/items/{iid}/messages", headers=H["admin"]).status_code == 401


# ---------- 審核通過 ≠ 已入庫：商品狀態與庫存狀態分開 ----------

def test_approved_item_reserved_before_checkin_keeps_stock_separate(client, H):
    seller = login(client, "rv.stock.seller@g.nccu.edu.tw")
    buyer = login(client, "rv.stock.buyer@g.nccu.edu.tw")
    iid = _draft(client, seller, "先預訂後入庫")
    code = publish(client, iid, seller).json()["qr"]["code"]
    slot = _pickup_slot(client, H)["id"]
    res = client.post("/api/buyer/reservations", headers=buyer, json={"item_id": iid}).json()
    client.post(f"/api/buyer/reservations/{res['id']}/pickup-slot", headers=buyer, json={"slot_id": slot})
    item = client.get(f"/api/items/{iid}").json()
    assert item["status"] == "reserved" and item["stock_state"] == "not_received"
    # 已預訂不能重複預訂
    assert client.post("/api/buyer/reservations", headers=H["buyer"], json={"item_id": iid}).status_code == 409
    # 尚未入庫：不在倉儲庫存、不能品管、不能交付
    assert iid not in [i["id"] for i in client.get("/api/staff/inventory", headers=H["staff"]).json()]
    assert client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json=PASS).status_code == 409
    r = client.post(f"/api/staff/pickups/{res['id']}/handover", headers=H["staff"],
                    json={"code": res["qr"]["code"], "collect_onsite": True})
    assert r.status_code == 409 and "尚未入庫" in r.json()["detail"]
    # 仍可用入庫 QR 報到；確認放入儲位後商品維持 Reserved，庫存變成「已入庫・待品管」
    assert client.get(f"/api/seller/items/{iid}/checkin", headers=seller).json()["qr"]["code"] == code
    rec = _scan(client, H, code).json()["record"]
    assert client.get(f"/api/items/{iid}").json()["stock_state"] == "arrived"
    assert client.post(f"/api/warehouse/checkins/{rec['id']}/confirm", headers=H["staff"],
                       json={"storage_slot_id": _free_slot(client, H)["id"]}).status_code == 200
    item = client.get(f"/api/items/{iid}").json()
    assert item["status"] == "reserved" and item["stock_state"] == "stored_pending_qc"
    assert iid in [i["id"] for i in client.get("/api/staff/inspections/queue", headers=H["staff"]).json()]
    assert client.post(f"/api/staff/pickups/{res['id']}/handover", headers=H["staff"],
                       json={"code": res["qr"]["code"], "collect_onsite": True}).status_code == 409
    r = client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json=PASS)
    assert r.status_code == 200 and r.json()["item"]["status"] == "reserved"
    assert client.get(f"/api/items/{iid}").json()["stock_state"] == "in_stock"
    # 入庫且品管通過後才能交付
    r = client.post(f"/api/staff/pickups/{res['id']}/handover", headers=H["staff"],
                    json={"code": res["qr"]["code"], "collect_onsite": True})
    assert r.status_code == 200, r.text
    assert client.post(f"/api/buyer/reservations/{res['id']}/confirm-receipt", headers=buyer).json()["item"]["status"] == "sold"
    assert client.post("/api/buyer/reservations", headers=H["buyer"], json={"item_id": iid}).status_code == 409


def test_cancel_reservation_restores_status_by_actual_stock(client, H):
    seller = login(client, "rv.cancel.seller@g.nccu.edu.tw")
    buyer = login(client, "rv.cancel.buyer@g.nccu.edu.tw")
    iid = _draft(client, seller, "取消回到待入庫")
    publish(client, iid, seller)
    res = client.post("/api/buyer/reservations", headers=buyer, json={"item_id": iid}).json()
    r = client.post(f"/api/buyer/reservations/{res['id']}/cancel", headers=buyer)
    assert r.status_code == 200 and r.json()["item"]["status"] == "listed"  # 沒有入庫，不會變成 available


def test_qc_failure_on_reserved_item_cancels_reservation(client, H):
    seller = login(client, "rv.qc.seller@g.nccu.edu.tw")
    buyer = login(client, "rv.qc.buyer@g.nccu.edu.tw")
    iid = _draft(client, seller, "預訂後品管失敗")
    code = publish(client, iid, seller).json()["qr"]["code"]
    res = client.post("/api/buyer/reservations", headers=buyer, json={"item_id": iid}).json()
    assert client.post(f"/api/buyer/reservations/{res['id']}/mock-pay", headers=buyer).status_code == 200
    rec = _scan(client, H, code).json()["record"]
    client.post(f"/api/warehouse/checkins/{rec['id']}/confirm", headers=H["staff"],
                json={"storage_slot_id": _free_slot(client, H)["id"]})
    r = client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"],
                    json={"function_test": "failed", "result": "fail", "notes": "無法啟動"})
    assert r.status_code == 200 and r.json()["item"]["status"] == "rejected"
    r = client.get(f"/api/buyer/reservations/{res['id']}", headers=buyer).json()
    assert r["status"] == "cancelled" and r["payment"]["state"] == "refunded"
    assert client.get(f"/api/items/{iid}").status_code == 404


def test_walkin_only_for_items_in_stock(client, H):
    seller = login(client, "rv.walkin@g.nccu.edu.tw")
    login(client, "rv.walkin.buyer@g.nccu.edu.tw")
    iid = _draft(client, seller, "現場現貨限制")
    publish(client, iid, seller)
    r = client.post("/api/staff/walkin", headers=H["staff"], json={"item_id": iid, "buyer_email": "rv.walkin.buyer@g.nccu.edu.tw"})
    assert r.status_code == 409


def test_seller_cancel_pending_withdraws_review(client, H):
    h = login(client, "rv.withdraw@g.nccu.edu.tw")
    iid = _submit(client, h, "送審後取消")
    assert client.post(f"/api/seller/items/{iid}/cancel", headers=h).status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(ProductReview.status).where(ProductReview.item_id == iid)) == "withdrawn"
    assert RV().post(f"/api/reviewer/items/{iid}/approve", headers=XHR, json={}).status_code == 409
    assert _tokens(iid) == 0


def test_reviewer_dashboard_lists_and_history(client, H):
    rv = RV()
    ov = rv.get("/api/reviewer/overview").json()
    assert set(ov["counts"]) >= {"pending", "approved", "rejected", "revision_requested"}
    assert ov["counts"]["approved"] >= 1 and ov["account"] == REVIEWER_USER
    for tab in ("pending", "approved", "rejected", "revision"):
        assert rv.get(f"/api/reviewer/reviews?tab={tab}").status_code == 200
    hist = rv.get("/api/reviewer/history").json()
    assert hist and all(h["item_title"] is not None for h in hist)
    reviewer_rows = [h for h in hist if h["actor_role"] == "reviewer"]
    assert reviewer_rows and all(REVIEWER_USER in h["actor"] for h in reviewer_rows)
