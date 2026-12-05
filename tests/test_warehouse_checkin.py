"""Seller 上架 → 入庫 QR Code → 倉庫報到（Gate Access）→ 確認交付 → 品管 的完整規則。

同時操作的測試在 PostgreSQL 才會真正平行（SQLite 以 BEGIN IMMEDIATE 序列化寫入），
因此也要用 DX_DATABASE_URL=postgresql://... 跑過。
"""
import threading

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from backend.database import SessionLocal
from backend.models import (CheckinToken, GateAccessLog, Item, WarehouseCheckinRecord, WarehouseInventory)
from conftest import login, png_bytes, publish
from test_flows import _create_listing
from test_phase2 import PASS, _free_slot, _published, _scan, _stored


def _race(*calls):
    barrier = threading.Barrier(len(calls))
    out = [None] * len(calls)

    def run(i, fn):
        barrier.wait()
        out[i] = fn().status_code

    ts = [threading.Thread(target=run, args=(i, f)) for i, f in enumerate(calls)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return out


def _count(model, *where):
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(model).where(*where))


def _status(iid):
    with SessionLocal() as db:
        return db.get(Item, iid).status


def _token(code):
    return code.split(":")[-1]


# ---------- Publish Listing ----------

def test_publish_requires_all_fields(client, H):
    h = login(client, "wh.fields@g.nccu.edu.tw")
    cats = {c["slug"]: c["id"] for c in client.get("/api/categories").json()}
    iid = client.post("/api/seller/items", headers=h, json={"listing_type": "sell"}).json()["id"]
    r = publish(client, iid, h)
    assert r.status_code == 400
    for name in ("商品名稱", "商品類別", "商品照片", "商品描述", "售價", "使用時間", "尺寸", "外觀狀況", "功能測試狀態"):
        assert name in r.json()["detail"], name
    client.patch(f"/api/seller/items/{iid}", headers=h, json={
        "title": "欄位測試", "category_id": cats["storage"], "price": 100, "seller_condition": 4, "usage_period": "lt1",
        "description": "整理櫃，狀況良好", "description_confirmed": True})
    client.post(f"/api/seller/items/{iid}/photos", headers=h, files={"file": ("a.png", png_bytes(), "image/png")}, data={"kind": "photo"})
    r = publish(client, iid, h)
    assert r.status_code == 400 and "尺寸" in r.json()["detail"] and "功能測試狀態" in r.json()["detail"]
    assert _status(iid) == "draft" and _count(CheckinToken, CheckinToken.item_id == iid) == 0
    client.patch(f"/api/seller/items/{iid}", headers=h, json={"length_cm": 35, "width_cm": 40, "height_cm": 65,
                                                             "function_status": "not_applicable", "description_confirmed": True})
    r = publish(client, iid, h)
    assert r.status_code == 200, r.text
    assert r.json()["item"]["status"] == "listed" and r.json()["item"]["listed_at"]


def test_publish_creates_listing_and_private_qr(client, H):
    h = login(client, "wh.publish@g.nccu.edu.tw")
    me = client.get("/api/auth/me", headers=h).json()
    iid, code = _published(client, h, "上架 QR 測試")
    # QR 只包含隨機 token：沒有商品 ID、賣家 ID、姓名或信箱
    assert code.startswith("DX1:checkin:")
    tok = _token(code)
    assert len(tok) >= 32
    assert me["email"].split("@")[0] not in code and str(me["id"]) not in code.split(":")[:-1]
    assert code.count(":") == 2
    with SessionLocal() as db:
        t = db.scalar(select(CheckinToken).where(CheckinToken.token == tok))
        assert (t.item_id, t.seller_id, t.status) == (iid, me["id"], "active")
    # 不需要預約入庫時段：舊的預約 API 已移除
    assert client.get("/api/seller/dropoff-slots?dorm_area=山上", headers=h).status_code == 404
    assert client.post("/api/seller/appointments", headers=h, json={"item_id": iid, "slot_id": 1}).status_code in (404, 405)
    assert client.get("/api/admin/dropoff-slots", headers=H["admin"]).status_code == 404
    # 賣家中心：照片、名稱、售價、刊登日期、狀態、入庫 QR、入庫紀錄
    mine = next(i for i in client.get("/api/seller/items", headers=h).json() if i["id"] == iid)
    assert mine["status"] == "listed" and mine["status_label"] == "審核通過・等待入庫"
    assert mine["stock_state"] == "not_received" and mine["review"]["status"] == "approved"
    assert mine["cover"] and mine["price"] == 250 and mine["listed_at"]
    assert mine["qr"]["code"] == code and mine["qr"]["image"].startswith("data:image/png")
    assert mine["checkins"] == [] and mine["inventory"] is None
    page = client.get(f"/api/seller/items/{iid}/checkin", headers=h).json()
    assert page["qr"]["code"] == code
    # 別人看不到這張 QR
    assert client.get(f"/api/seller/items/{iid}/checkin", headers=H["buyer"]).status_code == 404
    # 審核通過（Listed）公開在 Marketplace；預訂規則另見 test_review.py
    assert iid in [i["id"] for i in client.get("/api/items").json()]


# ---------- 掃描報到與閘門 ----------

def test_scan_success_opens_mock_gate_but_does_not_store(client, H):
    h = login(client, "wh.scan@g.nccu.edu.tw")
    iid, code = _published(client, h, "報到測試")
    r = _scan(client, H, code)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["gate"]["opened"] is True and body["gate"]["is_mock"] is True and "模擬" in body["gate"]["message"]
    assert body["record"]["status"] == "arrived" and body["record"]["item"]["id"] == iid
    # 掃描只代表報到：商品仍是 Listed，尚未入庫
    assert _status(iid) == "listed"
    assert _count(WarehouseInventory, WarehouseInventory.item_id == iid) == 0
    with SessionLocal() as db:
        log = db.get(GateAccessLog, body["gate"]["log_id"])
        assert (log.result, log.opened, log.controller, log.item_id) == ("granted", True, "mock", iid)
        assert db.scalar(select(CheckinToken).where(CheckinToken.token == _token(code))).status == "used"
    mine = next(i for i in client.get("/api/seller/items", headers=h).json() if i["id"] == iid)
    assert mine["checkins"][0]["status"] == "arrived" and mine["qr"]["status"] == "used" and mine["qr"]["image"] is None
    assert any(n["title"] == "已完成入庫報到" for n in client.get("/api/notifications", headers=h).json())


def test_failed_scans_never_open_gate_or_change_status(client, H):
    h = login(client, "wh.fail@g.nccu.edu.tw")
    iid, code = _published(client, h, "失敗掃描")
    before = _count(GateAccessLog)
    cases = [("DX1:checkin:" + "x" * 32, 404), ("hello world", 400), ("DX1:pickup:abc:1:2:zzz", 400), ("", 400)]
    for bad, status in cases:
        r = _scan(client, H, bad)
        assert r.status_code in (status, 422), (bad, r.status_code)
    assert _status(iid) == "listed"
    with SessionLocal() as db:
        logs = db.scalars(select(GateAccessLog).order_by(GateAccessLog.id.desc()).limit(_count(GateAccessLog) - before)).all()
    assert logs and all(l.result == "denied" and not l.opened for l in logs)
    # 第一次成功、之後同一張 QR 一律拒絕
    assert _scan(client, H, code).status_code == 200
    r = _scan(client, H, code)
    assert r.status_code == 409 and "已使用" in r.json()["detail"]
    with SessionLocal() as db:
        last = db.scalar(select(GateAccessLog).order_by(GateAccessLog.id.desc()))
    assert (last.result, last.opened, last.item_id) == ("denied", False, iid)
    assert _count(WarehouseCheckinRecord, WarehouseCheckinRecord.item_id == iid) == 1


def test_only_staff_devices_can_scan(client, H):
    _, code = _published(client, login(client, "wh.role@g.nccu.edu.tw"), "權限測試")
    for who in ("seller", "buyer"):
        assert client.post("/api/warehouse/scan", headers=H[who], json={"code": code}).status_code == 403
    assert client.post("/api/warehouse/scan", json={"code": code}).status_code == 401
    assert client.get("/api/warehouse/gate-logs", headers=H["buyer"]).status_code == 403


def test_revoked_qr_after_withdraw_and_new_qr_on_republish(client, H):
    h = login(client, "wh.withdraw@g.nccu.edu.tw")
    iid, old = _published(client, h, "撤回測試")
    assert client.post(f"/api/seller/items/{iid}/withdraw", headers=h).status_code == 200
    r = _scan(client, H, old)
    assert r.status_code == 409 and "失效" in r.json()["detail"]
    assert _status(iid) == "draft"
    client.patch(f"/api/seller/items/{iid}", headers=h, json={"description_confirmed": True})
    new = publish(client, iid, h).json()["qr"]["code"]
    assert new != old
    assert _scan(client, H, new).status_code == 200
    # 報到後賣家不能自行撤回或取消
    assert client.post(f"/api/seller/items/{iid}/withdraw", headers=h).status_code == 409
    assert client.post(f"/api/seller/items/{iid}/cancel", headers=h).status_code == 409


def test_qr_must_belong_to_item_seller(client, H):
    a, b = login(client, "wh.owner.a@g.nccu.edu.tw"), login(client, "wh.owner.b@g.nccu.edu.tw")
    iid, code = _published(client, a, "賣家綁定")
    other = client.get("/api/auth/me", headers=b).json()["id"]
    with SessionLocal() as db:  # 模擬 token 被竄改成別的賣家
        t = db.scalar(select(CheckinToken).where(CheckinToken.token == _token(code)))
        t.seller_id = other
        db.commit()
    r = _scan(client, H, code)
    assert r.status_code == 400 and "賣家不符" in r.json()["detail"]
    assert _status(iid) == "listed"
    with SessionLocal() as db:
        assert db.scalar(select(CheckinToken).where(CheckinToken.token == _token(code))).status == "active"


def test_cancelled_or_stored_items_cannot_check_in(client, H):
    h = login(client, "wh.state@g.nccu.edu.tw")
    iid, code = _published(client, h, "已取消商品")
    assert client.post(f"/api/seller/items/{iid}/cancel", headers=h).status_code == 200
    assert _scan(client, H, code).status_code == 409
    assert _status(iid) == "cancelled"


# ---------- 確認交付 ----------

def test_confirm_delivery_creates_inventory_and_stores(client, H):
    h = login(client, "wh.confirm@g.nccu.edu.tw")
    iid, code = _published(client, h, "確認交付")
    rec = _scan(client, H, code).json()["record"]
    slot = _free_slot(client, H)
    assert client.post(f"/api/warehouse/checkins/{rec['id']}/confirm", headers=H["staff"],
                       json={"storage_slot_id": 999999}).status_code == 400
    assert _status(iid) == "listed"
    r = client.post(f"/api/warehouse/checkins/{rec['id']}/confirm", headers=H["staff"], json={"storage_slot_id": slot["id"]})
    assert r.status_code == 200 and r.json()["status"] == "confirmed" and r.json()["storage_slot"]["code"] == slot["code"]
    assert _status(iid) == "stored"
    seller_id = client.get("/api/auth/me", headers=h).json()["id"]
    with SessionLocal() as db:
        inv = db.scalar(select(WarehouseInventory).where(WarehouseInventory.item_id == iid))
        assert (inv.status, inv.storage_slot_id, inv.seller_id, inv.checkin_record_id) == ("in_stock", slot["id"], seller_id, rec["id"])
        assert inv.stored_at is not None
    # 同一筆報到不能確認兩次
    assert client.post(f"/api/warehouse/checkins/{rec['id']}/confirm", headers=H["staff"],
                       json={"storage_slot_id": _free_slot(client, H)["id"]}).status_code == 409
    # 已入庫、待品管
    assert iid in [i["id"] for i in client.get("/api/staff/inspections/queue", headers=H["staff"]).json()]
    mine = next(i for i in client.get("/api/seller/items", headers=h).json() if i["id"] == iid)
    assert mine["inventory"]["slot"] == slot["code"] and mine["checkins"][0]["status"] == "confirmed"


def test_cancel_arrival_keeps_listed_and_issues_new_qr(client, H):
    h = login(client, "wh.noshow@g.nccu.edu.tw")
    iid, code = _published(client, h, "未實際交付")
    rec = _scan(client, H, code).json()["record"]
    assert client.post(f"/api/warehouse/checkins/{rec['id']}/cancel", headers=H["staff"], json={"reason": ""}).status_code == 422
    r = client.post(f"/api/warehouse/checkins/{rec['id']}/cancel", headers=H["staff"], json={"reason": "賣家未帶商品"})
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert _status(iid) == "listed"
    assert _scan(client, H, code).status_code == 409  # 舊 QR 已用過
    mine = next(i for i in client.get("/api/seller/items", headers=h).json() if i["id"] == iid)
    new = mine["qr"]["code"]
    assert new != code and mine["qr"]["status"] == "active"
    assert any(n["title"] == "入庫報到已取消" for n in client.get("/api/notifications", headers=h).json())
    assert _scan(client, H, new).status_code == 200


def test_inventory_released_when_item_leaves_warehouse(client, H):
    iid = _stored(client, H, login(client, "wh.release@g.nccu.edu.tw"), "出庫測試")
    assert client.post(f"/api/admin/items/{iid}/status", headers=H["admin"], json={"to": "cancelled", "reason": "測試"}).status_code == 200
    with SessionLocal() as db:
        inv = db.scalar(select(WarehouseInventory).where(WarehouseInventory.item_id == iid))
        assert (inv.status, inv.release_reason) == ("released", "cancelled") and inv.released_at


def test_relocate_updates_inventory_record(client, H):
    iid = _stored(client, H, login(client, "wh.move@g.nccu.edu.tw"), "移動儲位")
    client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json=PASS)
    target = _free_slot(client, H)
    assert client.post(f"/api/staff/items/{iid}/relocate", headers=H["staff"], json={"storage_slot_id": target["id"]}).status_code == 200
    with SessionLocal() as db:
        assert db.scalar(select(WarehouseInventory).where(WarehouseInventory.item_id == iid,
                                                         WarehouseInventory.status == "in_stock")).storage_slot_id == target["id"]


# ---------- 同時操作 ----------

def test_same_qr_scanned_concurrently_checks_in_once(client, H):
    h = login(client, "wh.race@g.nccu.edu.tw")
    for k in range(3):
        iid, code = _published(client, h, f"同時掃描 {k}")
        before = _count(GateAccessLog, GateAccessLog.item_id == iid)
        codes = _race(*[lambda: _scan(client, H, code)] * 5)
        assert sorted(codes) == [200, 409, 409, 409, 409], codes
        assert _count(WarehouseCheckinRecord, WarehouseCheckinRecord.item_id == iid) == 1
        assert _count(GateAccessLog, GateAccessLog.item_id == iid, GateAccessLog.result == "granted") == 1
        assert _count(GateAccessLog, GateAccessLog.item_id == iid, GateAccessLog.opened.is_(True)) == 1
        assert _count(GateAccessLog, GateAccessLog.item_id == iid) - before == 5
        assert _status(iid) == "listed"


def test_two_staff_confirm_into_same_slot_only_one_succeeds(client, H):
    h = login(client, "wh.race2@g.nccu.edu.tw")
    staff2 = login(client, "wh.staff2@g.nccu.edu.tw")
    client.patch(f"/api/admin/users/{client.get('/api/auth/me', headers=staff2).json()['id']}", headers=H["admin"],
                 json={"roles": ["staff"]})
    recs = []
    for k in range(2):
        _, code = _published(client, h, f"同儲位同時確認 {k}")
        recs.append(_scan(client, H, code).json()["record"])
    slot = _free_slot(client, H)["id"]
    codes = _race(lambda: client.post(f"/api/warehouse/checkins/{recs[0]['id']}/confirm", headers=H["staff"], json={"storage_slot_id": slot}),
                  lambda: client.post(f"/api/warehouse/checkins/{recs[1]['id']}/confirm", headers=staff2, json={"storage_slot_id": slot}))
    assert sorted(codes) == [200, 409], codes
    assert _count(WarehouseInventory, WarehouseInventory.storage_slot_id == slot, WarehouseInventory.status == "in_stock") == 1


def test_withdraw_and_scan_at_same_time_are_consistent(client, H):
    h = login(client, "wh.race3@g.nccu.edu.tw")
    for k in range(3):
        iid, code = _published(client, h, f"撤回與報到 {k}")
        codes = _race(lambda: client.post(f"/api/seller/items/{iid}/withdraw", headers=h), lambda: _scan(client, H, code))
        assert sorted(codes) == [200, 409], codes
        state = (_status(iid), _count(WarehouseCheckinRecord, WarehouseCheckinRecord.item_id == iid))
        assert state in {("draft", 0), ("listed", 1)}, state


# ---------- 資料庫限制與閘門控制器 ----------

def test_database_rejects_double_checkin_and_opening_on_denied(client, H):
    _, code = _published(client, login(client, "wh.db@g.nccu.edu.tw"), "資料庫限制")
    rec = _scan(client, H, code).json()["record"]
    with SessionLocal() as db:
        r = db.get(WarehouseCheckinRecord, rec["id"])
        db.add(WarehouseCheckinRecord(item_id=r.item_id, seller_id=r.seller_id, token_id=r.token_id, status="cancelled"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        db.add(GateAccessLog(gate_id="T", result="denied", reason="x", opened=True))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
        t = db.get(CheckinToken, r.token_id)
        db.add(CheckinToken(token="dup-" + t.token[:20], item_id=t.item_id, seller_id=t.seller_id, status="active"))
        db.add(CheckinToken(token="dup2-" + t.token[:20], item_id=t.item_id, seller_id=t.seller_id, status="active"))
        with pytest.raises(IntegrityError):  # 每件商品只能有一張有效 QR
            db.commit()
        db.rollback()


def test_unconfigured_gate_controller_never_reports_open(client, H, monkeypatch):
    monkeypatch.setenv("DX_GATE_CONTROLLER", "relay-not-installed")
    iid, code = _published(client, login(client, "wh.gate@g.nccu.edu.tw"), "未設定閘門")
    r = _scan(client, H, code)
    assert r.status_code == 200
    g = r.json()["gate"]
    assert g["opened"] is False and g["is_mock"] is False and "尚未實作" in g["message"]
    with SessionLocal() as db:
        log = db.get(GateAccessLog, g["log_id"])
        assert (log.result, log.opened, log.controller) == ("granted", False, "unconfigured")
    assert client.get("/api/warehouse/gate", headers=H["staff"]).json()["controller"] == "unconfigured"
    monkeypatch.delenv("DX_GATE_CONTROLLER")
    assert client.get("/api/warehouse/gate", headers=H["staff"]).json() == {
        "controller": "mock", "is_mock": True, "label": "Mock Gate Demo（模擬閘門，未連接實體設備）", "gate_id": "WH-MAIN"}


def test_new_frontend_pages_served(client):
    for path in ("/js/pages/listing.js", "/js/pages/checkin.js", "/js/scanner.js"):
        assert client.get(path).status_code == 200, path
    assert client.get("/js/pages/storage.js").status_code == 404
    assert "Mock Gate Demo" in client.get("/js/pages/checkin.js").text
