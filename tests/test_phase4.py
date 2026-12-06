"""Phase 4：Open Day 活動頁、取貨時段管理、取貨核銷、捐贈、模擬付款與交易紀錄。

每個測試都從「賣家上架 → 入庫 → 人工品管 → 可預訂」開始，走完整流程。
"""
import threading

from conftest import login, publish
from test_flows import _create_listing
from test_phase2 import PASS

FUTURE = "2030-09-01"


def _available(client, H, seller, title, donate=False, price=300):
    """建立一件真正經過上架、QR 入庫報到、確認放入儲位與人工品管，狀態為 available 的商品。"""
    iid = _create_listing(client, seller, title=title, price=price)
    if donate:
        assert client.patch(f"/api/seller/items/{iid}", headers=seller, json={"listing_type": "donate"}).json()["price"] == 0
    client.post(f"/api/seller/items/{iid}/ai/describe", headers=seller)
    client.patch(f"/api/seller/items/{iid}", headers=seller, json={"description_confirmed": True})
    r = publish(client, iid, seller)
    assert r.status_code == 200, r.text
    rec = client.post("/api/warehouse/scan", headers=H["staff"], json={"code": r.json()["qr"]["code"]}).json()["record"]
    slot = next(s for s in client.get("/api/staff/storage-slots?zone=山上", headers=H["staff"]).json() if not s["item_id"])
    assert client.post(f"/api/warehouse/checkins/{rec['id']}/confirm", headers=H["staff"],
                       json={"storage_slot_id": slot["id"]}).status_code == 200
    r = client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json={**PASS, "height_cm": 100})
    assert r.status_code == 200 and r.json()["item"]["status"] == "available", r.text
    return iid


def _pickup_slot(client, H, date=FUTURE, start="10:00", end="12:00", capacity=10):
    r = client.post("/api/admin/openday-slots", headers=H["admin"], json={
        "date": date, "start_time": start, "end_time": end, "capacity": capacity, "location": "自強十舍地下室"})
    assert r.status_code == 200, r.text
    return r.json()


def _reserve(client, buyer, iid, slot_id):
    r = client.post("/api/buyer/reservations", headers=buyer, json={"item_id": iid})
    assert r.status_code == 200, r.text
    res = r.json()
    r = client.post(f"/api/buyer/reservations/{res['id']}/pickup-slot", headers=buyer, json={"slot_id": slot_id})
    assert r.status_code == 200, r.text
    return r.json()


def _item(client, H, iid):
    return client.get(f"/api/items/{iid}", headers=H["admin"]).json()


# ---------- Open Day 活動頁 ----------

def test_openday_event_page_is_public(client, H):
    client.put("/api/admin/settings", headers=H["admin"], json={"open_day_intro": "歡迎新生到地下室挑選二手好物"})
    slot = _pickup_slot(client, H, date="2030-09-02")
    ev = client.get("/api/openday").json()  # 不需登入
    assert ev["name"] == "NCCU Dorm Market Open Day" and ev["intro"] == "歡迎新生到地下室挑選二手好物"
    assert "2030-09-02" in ev["dates"]
    assert any(s["id"] == slot["id"] and s["ended"] is False and s["booked"] == 0 for s in ev["slots"])
    donate = client.get("/api/items?listing_type=donate").json()
    assert ev["stock"]["donation_available"] == len(donate)
    assert ev["stock"]["available"] == len(client.get("/api/items").json())


# ---------- 活動日期與取貨時段管理 ----------

def test_admin_manages_pickup_slots(client, H):
    seller, buyer = login(client, "p4.seller1@g.nccu.edu.tw"), login(client, "p4.buyer1@g.nccu.edu.tw")
    iid = _available(client, H, seller, "時段管理用電扇")
    slot = _pickup_slot(client, H, date="2030-09-03", capacity=1)
    res = _reserve(client, buyer, iid, slot["id"])

    # 已有人選：名額不能低於已預約、不能刪除
    assert client.patch(f"/api/admin/openday-slots/{slot['id']}", headers=H["admin"], json={"capacity": 0}).status_code == 422
    assert client.delete(f"/api/admin/openday-slots/{slot['id']}", headers=H["admin"]).status_code == 409
    # 額滿時其他買家選不到
    other = login(client, "p4.buyer2@g.nccu.edu.tw")
    iid2 = _available(client, H, seller, "時段管理用檯燈")
    r2 = client.post("/api/buyer/reservations", headers=other, json={"item_id": iid2}).json()
    assert client.post(f"/api/buyer/reservations/{r2['id']}/pickup-slot", headers=other, json={"slot_id": slot["id"]}).status_code == 409

    # 改日期與時間 → 已選此時段的買家收到通知
    r = client.patch(f"/api/admin/openday-slots/{slot['id']}", headers=H["admin"],
                     json={"date": "2030-09-04", "start_time": "13:00", "end_time": "15:00", "capacity": 2})
    assert r.status_code == 200 and r.json()["date"] == "2030-09-04" and r.json()["booked"] == 1
    notes = client.get("/api/notifications", headers=buyer).json()
    assert any(n["title"] == "Open Day 取貨時段已變更" and "09/04 13:00" in n["body"] for n in notes)
    assert client.get(f"/api/buyer/reservations/{res['id']}", headers=buyer).json()["pickup_slot"]["date"] == "2030-09-04"
    # 結束時間不能早於開始時間；非 Admin 不能修改
    assert client.patch(f"/api/admin/openday-slots/{slot['id']}", headers=H["admin"], json={"end_time": "12:00"}).status_code == 400
    assert client.patch(f"/api/admin/openday-slots/{slot['id']}", headers=H["staff"], json={"capacity": 5}).status_code == 403


def test_ended_pickup_slot_cannot_be_chosen(client, H):
    seller, buyer = login(client, "p4.seller2@g.nccu.edu.tw"), login(client, "p4.buyer3@g.nccu.edu.tw")
    iid = _available(client, H, seller, "過期時段測試")
    past = _pickup_slot(client, H, date="2020-09-01")
    assert next(s for s in client.get("/api/openday/slots").json() if s["id"] == past["id"])["ended"] is True
    res = client.post("/api/buyer/reservations", headers=buyer, json={"item_id": iid}).json()
    r = client.post(f"/api/buyer/reservations/{res['id']}/pickup-slot", headers=buyer, json={"slot_id": past["id"]})
    assert r.status_code == 400 and "已結束" in r.json()["detail"]


def test_reserve_with_slot_and_payment_in_one_submit(client, H):
    """預訂頁一次送出：選時段＋模擬付款＋保留商品同時完成；任一步失敗整筆回滾。"""
    seller, buyer = login(client, "p4.seller2@g.nccu.edu.tw"), login(client, "p4.buyer3@g.nccu.edu.tw")
    iid = _available(client, H, seller, "一次送出小書桌", price=500)
    past, slot = _pickup_slot(client, H, date="2020-09-01"), _pickup_slot(client, H)

    # 時段已結束 → 整筆失敗：商品沒被保留、沒有訂單也沒有付款
    r = client.post("/api/buyer/reservations", headers=buyer, json={"item_id": iid, "slot_id": past["id"], "pay": True})
    assert r.status_code == 400
    assert _item(client, H, iid)["status"] == "available"
    assert all(x["item"]["id"] != iid for x in client.get("/api/buyer/reservations", headers=buyer).json()["reservations"])

    r = client.post("/api/buyer/reservations", headers=buyer, json={"item_id": iid, "slot_id": slot["id"], "pay": True})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["status"] == "active" and res["pickup_slot"]["id"] == slot["id"]
    assert res["payment"]["state"] == "paid" and res["payment"]["payment"]["method"] == "online_mock"
    assert res["qr"]["code"]
    assert _item(client, H, iid)["status"] == "reserved"


# ---------- 完整出售流程：線上模擬付款 → QR 交付 → 確認收貨 ----------

def test_full_sale_flow_with_mock_payment(client, H):
    seller, buyer = login(client, "p4.seller3@g.nccu.edu.tw"), login(client, "p4.buyer4@g.nccu.edu.tw")
    iid = _available(client, H, seller, "完整流程小冰箱", price=1200)
    slot = _pickup_slot(client, H)
    res = _reserve(client, buyer, iid, slot["id"])
    rid, code = res["id"], res["qr"]["code"]
    assert res["payment"] == {"required": True, "state": "unpaid", "label": "尚未付款", "is_mock": True, "payment": None}

    # 模擬付款：只記錄，不改變訂單與商品狀態；不能重複付款；其他人不能付
    assert client.post(f"/api/buyer/reservations/{rid}/mock-pay", headers=H["buyer2"]).status_code == 404
    paid = client.post(f"/api/buyer/reservations/{rid}/mock-pay", headers=buyer)
    assert paid.status_code == 200
    p = paid.json()
    assert p["status"] == "active" and p["item"]["status"] == "reserved"
    assert p["payment"]["state"] == "paid" and p["payment"]["payment"]["method"] == "online_mock"
    assert p["payment"]["payment"]["is_mock"] is True and "模擬" in p["payment"]["payment"]["note"]
    assert client.post(f"/api/buyer/reservations/{rid}/mock-pay", headers=buyer).status_code == 409

    # 交付前不能確認收貨
    assert client.post(f"/api/buyer/reservations/{rid}/confirm-receipt", headers=buyer).status_code == 409

    # QR 必須經後端驗證：竄改、拿錯訂單、非工作人員都會被拒
    tampered = code[:-1] + ("A" if code[-1] != "A" else "B")
    assert client.post("/api/staff/scan", headers=H["staff"], json={"code": tampered}).status_code in (400, 404)
    assert client.post(f"/api/staff/pickups/{rid}/handover", headers=H["staff"], json={"code": tampered}).status_code in (400, 404)
    assert client.post(f"/api/staff/pickups/{rid}/handover", headers=buyer, json={"code": code}).status_code == 403
    scan = client.post("/api/staff/scan", headers=H["staff"], json={"code": code}).json()
    assert scan["purpose"] == "pickup" and scan["token_status"] == "active" and scan["reservation"]["payment"]["state"] == "paid"

    # 交付：訂單 handed_over，但商品仍是 reserved（尚未 Sold）
    r = client.post(f"/api/staff/pickups/{rid}/handover", headers=H["staff"], json={"code": code})
    assert r.status_code == 200 and r.json()["status"] == "handed_over"
    assert _item(client, H, iid)["status"] == "reserved"
    # 同一張 QR 不能重複核銷
    assert client.post(f"/api/staff/pickups/{rid}/handover", headers=H["staff"], json={"code": code}).status_code == 409
    assert client.post("/api/staff/scan", headers=H["staff"], json={"code": code}).json()["token_status"] == "used"
    # 交付後不能取消，只有本人能確認
    assert client.post(f"/api/buyer/reservations/{rid}/cancel", headers=buyer).status_code == 409
    assert client.post(f"/api/buyer/reservations/{rid}/confirm-receipt", headers=H["buyer2"]).status_code == 404

    # 買家確認收貨 → Completed、Sold、儲位釋出
    r = client.post(f"/api/buyer/reservations/{rid}/confirm-receipt", headers=buyer)
    assert r.status_code == 200 and r.json()["status"] == "completed"
    it = _item(client, H, iid)
    assert it["status"] == "sold" and it["location"] is None

    # 交易紀錄：買家、賣家、Admin 都看得到，且皆標示模擬
    tb = client.get("/api/me/transactions", headers=buyer).json()
    mine = next(x for x in tb["purchases"] if x["id"] == rid)
    assert tb["is_mock"] is True and "模擬" in tb["note"] and mine["status"] == "completed" and tb["mock_paid_total"] >= 1200
    ts = client.get("/api/me/transactions", headers=seller).json()
    sale = next(x for x in ts["sales"] if x["id"] == rid)
    assert "不會撥款" in sale["payout_label"] and "email" not in sale["buyer"]
    pays = client.get("/api/admin/payments", headers=H["admin"]).json()
    row = next(x for x in pays["rows"] if x["reservation_id"] == rid)
    assert pays["is_mock"] is True and row["amount"] == 1200 and row["status"] == "mock_paid"
    assert client.get("/api/admin/payments", headers=buyer).status_code == 403
    # 稽核紀錄：reserved → sold 由買家確認收貨觸發
    audit = client.get(f"/api/admin/audit?item_id={iid}", headers=H["admin"]).json()
    assert ("reserved", "sold") in [(a["from"], a["to"]) for a in audit if a["action"] == "status_change"]


# ---------- Open Day 現場收款（模擬） ----------

def test_onsite_payment_recorded_at_handover(client, H):
    seller, buyer = login(client, "p4.seller4@g.nccu.edu.tw"), login(client, "p4.buyer5@g.nccu.edu.tw")
    iid = _available(client, H, seller, "現場收款除濕機", price=800)
    res = _reserve(client, buyer, iid, _pickup_slot(client, H)["id"])
    rid, code = res["id"], res["qr"]["code"]
    # 未付款、也沒有登記現場收款 → 拒絕，而且 QR 不會被核銷
    r = client.post(f"/api/staff/pickups/{rid}/handover", headers=H["staff"], json={"code": code})
    assert r.status_code == 409 and "尚未付款" in r.json()["detail"]
    assert client.post("/api/staff/scan", headers=H["staff"], json={"code": code}).json()["token_status"] == "active"
    # 工作人員登記現場收款（模擬）後交付
    r = client.post(f"/api/staff/pickups/{rid}/handover", headers=H["staff"], json={"code": code, "collect_onsite": True})
    assert r.status_code == 200
    pay = r.json()["payment"]
    assert pay["state"] == "paid" and pay["payment"]["method"] == "onsite_mock" and pay["payment"]["amount"] == 800
    assert client.post(f"/api/buyer/reservations/{rid}/confirm-receipt", headers=buyer).json()["item"]["status"] == "sold"


# ---------- 捐贈：免費、不需付款 ----------

def test_donation_needs_no_payment(client, H):
    seller, buyer = login(client, "p4.seller5@g.nccu.edu.tw"), login(client, "p4.buyer6@g.nccu.edu.tw")
    iid = _available(client, H, seller, "免費衣架一組", donate=True)
    assert iid in [i["id"] for i in client.get("/api/items?listing_type=donate").json()]
    res = _reserve(client, buyer, iid, _pickup_slot(client, H)["id"])
    rid, code = res["id"], res["qr"]["code"]
    assert res["payment"]["required"] is False and res["payment"]["state"] == "free"
    r = client.post(f"/api/buyer/reservations/{rid}/mock-pay", headers=buyer)
    assert r.status_code == 400 and "不需要付款" in r.json()["detail"]
    # 不需付款即可交付；確認收貨後為 picked_up（不是 sold）
    assert client.post(f"/api/staff/pickups/{rid}/handover", headers=H["staff"], json={"code": code}).status_code == 200
    assert _item(client, H, iid)["status"] == "reserved"
    r = client.post(f"/api/buyer/reservations/{rid}/confirm-receipt", headers=buyer).json()
    assert r["status"] == "completed" and r["item"]["status"] == "picked_up"
    pays = client.get("/api/admin/payments", headers=H["admin"]).json()["rows"]
    assert not any(x["reservation_id"] == rid for x in pays)
    sale = next(x for x in client.get("/api/me/transactions", headers=seller).json()["sales"] if x["id"] == rid)
    assert sale["payout_label"] == "免費捐贈，無款項"


# ---------- 取消、未取貨：模擬退款 ----------

def test_cancel_and_no_show_mark_mock_refund(client, H):
    seller = login(client, "p4.seller6@g.nccu.edu.tw")
    b1, b2 = login(client, "p4.buyer7@g.nccu.edu.tw"), login(client, "p4.buyer8@g.nccu.edu.tw")
    slot = _pickup_slot(client, H)
    iid = _available(client, H, seller, "取消退款電扇")
    res = _reserve(client, b1, iid, slot["id"])
    client.post(f"/api/buyer/reservations/{res['id']}/mock-pay", headers=b1)
    r = client.post(f"/api/buyer/reservations/{res['id']}/cancel", headers=b1).json()
    assert r["item"]["status"] == "available"
    assert r["payment"]["state"] == "refunded" and r["payment"]["payment"]["refunded_at"]
    # 取消後 QR 失效，不能再交付
    assert client.post(f"/api/staff/pickups/{res['id']}/handover", headers=H["staff"],
                       json={"code": res["qr"]["code"], "collect_onsite": True}).status_code == 409

    # 同一件商品被另一人預訂、付款後未取貨 → Admin 標記未取貨 → 模擬退款、商品釋出
    res2 = _reserve(client, b2, iid, slot["id"])
    client.post(f"/api/buyer/reservations/{res2['id']}/mock-pay", headers=b2)
    r = client.post(f"/api/admin/reservations/{res2['id']}/no-show", headers=H["admin"], json={"reason": "未於 Open Day 取貨"}).json()
    assert r["status"] == "no_show" and r["payment"]["state"] == "refunded" and r["item"]["status"] == "available"
    rows = [x for x in client.get("/api/admin/payments", headers=H["admin"]).json()["rows"] if x["item_id"] == iid]
    assert sorted(x["status"] for x in rows) == ["mock_refunded", "mock_refunded"]
    stats = client.get("/api/admin/stats", headers=H["admin"]).json()
    assert stats["mock_payment_total"] == client.get("/api/admin/payments", headers=H["admin"]).json()["paid_total"]


# ---------- 併發：同一張 QR 同時被兩位工作人員掃描 ----------

def test_concurrent_handover_consumes_qr_once(client, H):
    seller, buyer = login(client, "p4.seller7@g.nccu.edu.tw"), login(client, "p4.buyer9@g.nccu.edu.tw")
    staff2 = login(client, "staff@g.nccu.edu.tw")
    iid = _available(client, H, seller, "併發交付測試")
    res = _reserve(client, buyer, iid, _pickup_slot(client, H)["id"])
    client.post(f"/api/buyer/reservations/{res['id']}/mock-pay", headers=buyer)
    codes = []

    def go(h):
        codes.append(client.post(f"/api/staff/pickups/{res['id']}/handover", headers=h, json={"code": res["qr"]["code"]}).status_code)

    ts = [threading.Thread(target=go, args=(h,)) for h in (H["staff"], staff2, H["staff"], staff2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(codes) == [200, 409, 409, 409]


def test_concurrent_mock_payment_only_once(client, H):
    seller, buyer = login(client, "p4.seller8@g.nccu.edu.tw"), login(client, "p4.buyer10@g.nccu.edu.tw")
    iid = _available(client, H, seller, "併發付款測試")
    res = _reserve(client, buyer, iid, _pickup_slot(client, H)["id"])
    codes = []

    def go():
        codes.append(client.post(f"/api/buyer/reservations/{res['id']}/mock-pay", headers=buyer).status_code)

    ts = [threading.Thread(target=go) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(codes) == [200, 409, 409, 409, 409]
    rows = [x for x in client.get("/api/admin/payments", headers=H["admin"]).json()["rows"] if x["reservation_id"] == res["id"]]
    assert len(rows) == 1


# ---------- 既有資料庫升級 ----------

def test_mock_payment_columns_added_on_upgrade(monkeypatch):
    import tempfile
    from pathlib import Path

    from sqlalchemy import text
    from sqlalchemy.orm import sessionmaker

    from backend import seed
    from backend.database import Base, make_engine

    eng = make_engine(f"sqlite:///{(Path(tempfile.mkdtemp(prefix='dx_p4_')) / 'old.db').as_posix()}")
    Base.metadata.create_all(eng)
    with eng.begin() as conn:  # 換成 Phase 3 以前的 mock_payments 結構，並放一筆舊紀錄
        conn.exec_driver_sql("DROP TABLE mock_payments")
        conn.exec_driver_sql("CREATE TABLE mock_payments (id INTEGER PRIMARY KEY, reservation_id INTEGER NOT NULL, "
                             "amount INTEGER NOT NULL, status VARCHAR(20) NOT NULL, "
                             "note VARCHAR(200) NOT NULL, created_at DATETIME NOT NULL)")
        conn.exec_driver_sql("INSERT INTO mock_payments (reservation_id, amount, status, note, created_at) "
                             "VALUES (1, 250, 'mock_recorded', '模擬紀錄', CURRENT_TIMESTAMP)")
    monkeypatch.setattr(seed, "engine", eng)
    monkeypatch.setattr(seed, "SessionLocal", sessionmaker(bind=eng, autoflush=False, expire_on_commit=False))
    seed.init_db(seed_demo=False)
    seed.init_db(seed_demo=False)
    with eng.connect() as conn:
        cols = {r[1] for r in conn.execute(text("PRAGMA table_info(mock_payments)"))}
        idx = {r[1] for r in conn.execute(text("PRAGMA index_list(mock_payments)"))}
        old = conn.execute(text("SELECT method, status, amount FROM mock_payments")).one()
    assert {"method", "payer_id", "refunded_at"} <= cols and "uq_payment_reservation_paid" in idx
    assert tuple(old) == ("legacy", "mock_recorded", 250)  # 舊紀錄保留
    eng.dispose()


def test_frontend_files_are_revalidated(client):
    # 前端模組必須每次向伺服器確認版本，否則更新後瀏覽器會沿用舊的 JS，新頁面打不開
    for path in ("/", "/js/app.js", "/js/pages/openday.js", "/js/pages/donate.js"):
        r = client.get(path)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache", path
    assert "no-cache" not in client.get("/api/openday").headers.get("cache-control", "")
