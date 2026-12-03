import threading

from conftest import login, png_bytes


# ---------- 登入與角色權限 ----------

def test_login_requires_nccu_email(client):
    r = client.post("/api/auth/request-code", json={"email": "someone@gmail.com"})
    assert r.status_code == 400


def test_wrong_code_rejected(client):
    client.post("/api/auth/request-code", json={"email": "wrongcode@g.nccu.edu.tw"})
    r = client.post("/api/auth/verify", json={"email": "wrongcode@g.nccu.edu.tw", "code": "000000x"})
    assert r.status_code == 400


def test_role_permissions(client, H):
    # 未登入
    assert client.get("/api/seller/items").status_code == 401
    # Buyer/Seller 不能進 Staff 與 Admin
    for who in ("buyer", "seller"):
        assert client.get("/api/staff/dropoffs", headers=H[who]).status_code == 403
        assert client.get("/api/admin/settings", headers=H[who]).status_code == 403
    # Staff 不能進 Admin、不能上架或預訂（沒有 seller/buyer 角色）
    assert client.get("/api/admin/settings", headers=H["staff"]).status_code == 403
    assert client.post("/api/seller/items", json={}, headers=H["staff"]).status_code == 403
    assert client.post("/api/buyer/reservations", json={"item_id": 1}, headers=H["staff"]).status_code == 403
    # Admin 可以進所有後台
    assert client.get("/api/staff/dropoffs", headers=H["admin"]).status_code == 200
    assert client.get("/api/admin/settings", headers=H["admin"]).status_code == 200
    # 新註冊的學生預設是 buyer + seller
    me = client.get("/api/auth/me", headers=H["buyer2"]).json()
    assert set(me["roles"]) == {"buyer", "seller"}


def test_dates_come_from_database(client, H):
    r = client.put("/api/admin/settings", json={"move_out_date": "2027-06-25T12:00:00+08:00"}, headers=H["admin"])
    assert r.status_code == 200
    assert client.get("/api/overview").json()["move_out_date"] == "2027-06-25T12:00:00+08:00"


# ---------- 賣家完整流程 → Staff 入庫 → 買家預訂 → Open Day 取貨 ----------

def _create_listing(client, h, title="測試電風扇", slug="fan", price=250):
    cats = {c["slug"]: c["id"] for c in client.get("/api/categories").json()}
    item = client.post("/api/seller/items", json={"listing_type": "sell"}, headers=h).json()
    iid = item["id"]
    r = client.patch(f"/api/seller/items/{iid}", headers=h, json={
        "title": title, "category_id": cats[slug], "price": price, "seller_condition": 4, "usage_period": "1to2",
        "has_manual": True, "accessories": "full", "function_status": "normal",
        "length_cm": 40, "width_cm": 40, "height_cm": 110, "dims_source": "manual"})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/seller/items/{iid}/photos", headers=h, files={"file": ("a.png", png_bytes(), "image/png")},
                    data={"kind": "photo"})
    assert r.status_code == 200, r.text
    return iid


def test_full_flow(client, H):
    iid = _create_listing(client, H["seller"])

    # AI 品管（Demo）：必須標示 is_demo，且不可產生新舊程度或功能判斷
    ai = client.post(f"/api/seller/items/{iid}/ai/analyze", headers=H["seller"]).json()
    assert ai["is_demo"] is True and ai["condition_suggestion"] is None and ai["defects"] == []
    assert ai["function_claim"] == "not_assessed"

    # 文案：只能組合賣家提供的事實
    d = client.post(f"/api/seller/items/{iid}/ai/describe", headers=H["seller"]).json()
    assert "測試電風扇" in d["text"] and "工作人員測試" in d["text"]

    # 未確認描述不能送出
    assert client.post(f"/api/seller/items/{iid}/submit", headers=H["seller"]).status_code == 400
    client.patch(f"/api/seller/items/{iid}", headers=H["seller"], json={"description_confirmed": True})
    r = client.post(f"/api/seller/items/{iid}/submit", headers=H["seller"])
    assert r.status_code == 200 and r.json()["status"] == "pending_inspection"

    # 待品管商品不會出現在 Marketplace，其他人也看不到
    assert iid not in [i["id"] for i in client.get("/api/items").json()]
    assert client.get(f"/api/items/{iid}", headers=H["buyer"]).status_code == 404

    # 預約入庫 → QR Code
    slots = client.get("/api/seller/dropoff-slots?dorm_area=山下", headers=H["seller"]).json()
    r = client.post("/api/seller/appointments", headers=H["seller"], json={"item_id": iid, "slot_id": slots[0]["id"]})
    assert r.status_code == 200, r.text
    appt = r.json()["appointment"]
    code = appt["qr"]["code"]
    assert appt["qr"]["image"].startswith("data:image/png")
    assert r.json()["item"]["planned_location"]["zone"] == "山下"

    # Staff：未報到不能品管
    free = [s for s in client.get("/api/staff/storage-slots?zone=山下", headers=H["staff"]).json()
            if not s["item_id"] and not s["planned_item_id"]]
    body = {"length_cm": 41, "width_cm": 40, "height_cm": 112, "function_test": "passed", "grade": "A",
            "result": "pass", "storage_slot_id": free[0]["id"]}
    assert client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json=body).status_code == 400

    # Staff：掃描 + 報到；同一張 QR 不能再用
    scan = client.post("/api/staff/scan", headers=H["staff"], json={"code": code}).json()
    assert scan["purpose"] == "dropoff" and scan["item"]["id"] == iid
    assert client.post(f"/api/staff/dropoffs/{appt['id']}/check-in", headers=H["staff"], json={"code": code}).status_code == 200
    assert client.post(f"/api/staff/dropoffs/{appt['id']}/check-in", headers=H["staff"], json={"code": code}).status_code == 409

    # 賣家報到後不能撤回
    assert client.post(f"/api/seller/items/{iid}/withdraw", headers=H["seller"]).status_code == 400

    # 品管通過 → Available
    r = client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json=body)
    assert r.status_code == 200, r.text
    item = r.json()["item"]
    assert item["status"] == "available" and item["grade"] == "A" and item["function_test"] == "passed"
    assert item["dims"]["source"] == "staff"
    assert iid in [i["id"] for i in client.get("/api/items").json()]
    # 未預訂的買家看不到完整儲位編號（預設設定）
    assert client.get(f"/api/items/{iid}", headers=H["buyer2"]).json()["location"]["code"] is None

    # 賣家不能預訂自己的商品
    assert client.post("/api/buyer/reservations", headers=H["seller"], json={"item_id": iid}).status_code == 400

    # 買家預訂 → Reserved；第二位買家被拒
    r = client.post("/api/buyer/reservations", headers=H["buyer"], json={"item_id": iid})
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["item"]["status"] == "reserved" and res["item"]["location"]["code"]
    assert client.post("/api/buyer/reservations", headers=H["buyer2"], json={"item_id": iid}).status_code == 409

    # 選擇 Open Day 時段
    od = client.get("/api/openday/slots").json()
    r = client.post(f"/api/buyer/reservations/{res['id']}/pickup-slot", headers=H["buyer"], json={"slot_id": od[0]["id"]})
    assert r.status_code == 200
    pcode = r.json()["qr"]["code"]

    # 交付前不能確認收貨
    assert client.post(f"/api/buyer/reservations/{res['id']}/confirm-receipt", headers=H["buyer"]).status_code == 409

    # Staff 掃描取貨 QR → 交付；QR 只能核銷一次
    scan = client.post("/api/staff/scan", headers=H["staff"], json={"code": pcode}).json()
    assert scan["purpose"] == "pickup" and scan["reservation"]["id"] == res["id"]
    # 出售商品未付款不能交付（QR 也不會被核銷）；買家完成模擬付款後才可交付
    assert client.post(f"/api/staff/pickups/{res['id']}/handover", headers=H["staff"], json={"code": pcode}).status_code == 409
    paid = client.post(f"/api/buyer/reservations/{res['id']}/mock-pay", headers=H["buyer"]).json()
    assert paid["payment"]["state"] == "paid" and paid["status"] == "active" and paid["item"]["status"] == "reserved"
    assert client.post(f"/api/staff/pickups/{res['id']}/handover", headers=H["staff"], json={"code": pcode}).status_code == 200
    assert client.post(f"/api/staff/pickups/{res['id']}/handover", headers=H["staff"], json={"code": pcode}).status_code == 409

    # 交付後買家不能取消；其他人不能代為確認
    assert client.post(f"/api/buyer/reservations/{res['id']}/cancel", headers=H["buyer"]).status_code == 409
    assert client.post(f"/api/buyer/reservations/{res['id']}/confirm-receipt", headers=H["buyer2"]).status_code == 404

    r = client.post(f"/api/buyer/reservations/{res['id']}/confirm-receipt", headers=H["buyer"])
    assert r.status_code == 200 and r.json()["status"] == "completed"
    assert r.json()["item"]["status"] == "sold"

    pays = client.get("/api/admin/payments", headers=H["admin"]).json()
    assert pays["is_mock"] is True
    assert any(p["amount"] == 250 and p["status"] == "mock_paid" and p["reservation_id"] == res["id"] for p in pays["rows"])


def test_reservation_limit_and_cancel(client, H):
    h = login(client, "limit.test@g.nccu.edu.tw")
    avail = [i["id"] for i in client.get("/api/items").json()]
    assert len(avail) >= 4
    ids = []
    for iid in avail[:3]:
        r = client.post("/api/buyer/reservations", headers=h, json={"item_id": iid})
        assert r.status_code == 200, r.text
        ids.append(r.json()["id"])
    r = client.post("/api/buyer/reservations", headers=h, json={"item_id": avail[3]})
    assert r.status_code == 409 and "3" in r.json()["detail"]

    # 取消後商品重新釋出，也可以再預訂
    r = client.post(f"/api/buyer/reservations/{ids[0]}/cancel", headers=h)
    assert r.status_code == 200 and r.json()["item"]["status"] == "available"
    assert client.post("/api/buyer/reservations", headers=h, json={"item_id": avail[3]}).status_code == 200

    # Admin 標記未取貨 → 釋出
    r = client.post(f"/api/admin/reservations/{ids[1]}/no-show", headers=H["admin"], json={})
    assert r.status_code == 200 and r.json()["status"] == "no_show" and r.json()["item"]["status"] == "available"
    # 清理
    for rid in [ids[2]]:
        client.post(f"/api/buyer/reservations/{rid}/cancel", headers=h)
    for r in client.get("/api/buyer/reservations", headers=h).json()["reservations"]:
        if r["status"] == "active":
            client.post(f"/api/buyer/reservations/{r['id']}/cancel", headers=h)


def test_concurrent_reservations_only_one_wins(client, H):
    avail = client.get("/api/items").json()
    iid = avail[0]["id"]
    heads = [login(client, f"race{n}@g.nccu.edu.tw") for n in range(8)]
    results = []

    def go(h):
        results.append(client.post("/api/buyer/reservations", headers=h, json={"item_id": iid}).status_code)

    ts = [threading.Thread(target=go, args=(h,)) for h in heads]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert results.count(200) == 1, results
    assert all(c == 409 for c in results if c != 200), results


def test_state_machine_guards(client, H):
    # 賣家不能直接把草稿變成可預訂；Admin 也不能做不合法的轉換
    iid = _create_listing(client, H["seller"], title="狀態測試櫃", slug="storage", price=100)
    r = client.post(f"/api/admin/items/{iid}/status", headers=H["admin"], json={"to": "available"})
    assert r.status_code == 409
    r = client.post(f"/api/admin/items/{iid}/status", headers=H["admin"], json={"to": "sold"})
    assert r.status_code == 409
    # 草稿不會出現在公開清單，也不能被預訂
    assert client.post("/api/buyer/reservations", headers=H["buyer"], json={"item_id": iid}).status_code == 404
    # 其他賣家不能修改別人的商品
    assert client.patch(f"/api/seller/items/{iid}", headers=H["buyer"], json={"title": "x"}).status_code == 404


def test_rejected_then_donation(client, H):
    iid = _create_listing(client, H["seller"], title="壞掉的除濕機", slug="dehumidifier", price=300)
    client.post(f"/api/seller/items/{iid}/ai/describe", headers=H["seller"])
    client.patch(f"/api/seller/items/{iid}", headers=H["seller"], json={"description_confirmed": True})
    assert client.post(f"/api/seller/items/{iid}/submit", headers=H["seller"]).status_code == 200
    slots = client.get("/api/seller/dropoff-slots?dorm_area=山上", headers=H["seller"]).json()
    appt = client.post("/api/seller/appointments", headers=H["seller"], json={"item_id": iid, "slot_id": slots[0]["id"]}).json()["appointment"]
    client.post(f"/api/staff/dropoffs/{appt['id']}/check-in", headers=H["staff"], json={"code": appt["qr"]["code"]})
    # 電器不能標成「不適用」
    bad = {"function_test": "not_applicable", "result": "fail"}
    assert client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json=bad).status_code == 400
    r = client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"],
                    json={"function_test": "failed", "result": "fail", "notes": "無法運轉", "suggestion": "recycle"})
    assert r.status_code == 200 and r.json()["item"]["status"] == "rejected"
    r = client.post(f"/api/seller/items/{iid}/donate", headers=H["seller"])
    assert r.status_code == 200 and r.json()["status"] == "donation"


def test_walkin_uses_same_lock(client, H):
    avail = client.get("/api/items").json()
    iid = avail[-1]["id"]
    login(client, "walkin@g.nccu.edu.tw")
    r = client.post("/api/staff/walkin", headers=H["staff"], json={"item_id": iid, "buyer_email": "walkin@g.nccu.edu.tw"})
    assert r.status_code == 200, r.text
    assert client.post("/api/buyer/reservations", headers=H["buyer2"], json={"item_id": iid}).status_code == 409
    assert client.post("/api/staff/walkin", headers=H["buyer"], json={"item_id": iid, "buyer_email": "x@g.nccu.edu.tw"}).status_code == 403
