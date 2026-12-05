"""Phase 2（QR Code 入庫報到版）：重要日期、自動提醒、倉儲庫存、品管。

入庫流程：Publish Listing → 入庫 QR Code → 倉庫入口掃描報到 → 工作人員確認放入儲位（Stored）→ 品管 → Available。
詳細的 QR、閘門與重複報到測試見 test_warehouse_checkin.py。
"""
from datetime import datetime, timedelta

from conftest import login, publish
from test_flows import _create_listing

from backend.database import SessionLocal
from backend.services.reminders import run_reminders

PASS = {"length_cm": 40, "width_cm": 40, "height_cm": 110, "function_test": "passed", "grade": "B", "result": "pass"}


def _published(client, h, title="Phase2 電扇", **kw):
    """建立並 Publish Listing，回傳 (商品 ID, 入庫 QR 內容)。"""
    iid = _create_listing(client, h, title=title, **kw)
    client.post(f"/api/seller/items/{iid}/ai/describe", headers=h)
    client.patch(f"/api/seller/items/{iid}", headers=h, json={"description_confirmed": True})
    r = publish(client, iid, h)
    assert r.status_code == 200, r.text
    return iid, r.json()["qr"]["code"]


def _submitted(client, h, title="Phase2 電扇"):
    return _published(client, h, title)[0]


def _free_slot(client, H, zone="山上"):
    return next(s for s in client.get(f"/api/staff/storage-slots?zone={zone}", headers=H["staff"]).json()
                if not s["item_id"])


def _scan(client, H, code):
    return client.post("/api/warehouse/scan", headers=H["staff"], json={"code": code})


def _stored(client, H, h, title, zone="山上", **kw):
    """上架 → 掃描報到 → 工作人員確認放入儲位，回傳商品 ID（狀態 stored，等待品管）。"""
    iid, code = _published(client, h, title, **kw)
    r = _scan(client, H, code)
    assert r.status_code == 200, r.text
    rec = r.json()["record"]
    r = client.post(f"/api/warehouse/checkins/{rec['id']}/confirm", headers=H["staff"],
                    json={"storage_slot_id": _free_slot(client, H, zone)["id"]})
    assert r.status_code == 200 and r.json()["item"]["status"] == "stored", r.text
    return iid


# ---------- 重要日期 ----------

def test_important_dates_validated(client, H):
    bad = client.put("/api/admin/settings", headers=H["admin"], json={"listing_deadline": "2027-07-01T00:00:00+08:00"})
    assert bad.status_code == 400  # 上架截止不能晚於退宿日
    bad = client.put("/api/admin/settings", headers=H["admin"], json={"semester_start_date": "2027-06-01T08:00:00+08:00"})
    assert bad.status_code == 400  # 開學必須晚於退宿
    assert client.put("/api/admin/settings", headers=H["seller"], json={"reminder_days_before": 3}).status_code == 403
    ov = client.get("/api/overview").json()
    assert ov["move_out_date"] < ov["semester_start_date"]


# ---------- 入庫與品管 ----------

def test_available_only_after_checkin_storage_and_inspection(client, H):
    iid, code = _published(client, H["seller"], "不能跳過品管")
    # Listed（審核通過、尚未入庫）沒有任何角色能把它直接改成可預訂（Available）或已入庫（Stored）
    assert client.post(f"/api/admin/items/{iid}/status", headers=H["admin"], json={"to": "available"}).status_code == 409
    assert client.post(f"/api/admin/items/{iid}/status", headers=H["admin"], json={"to": "stored"}).status_code == 403
    assert client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json=PASS).status_code == 409  # 未入庫
    rec = _scan(client, H, code).json()["record"]
    assert client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json=PASS).status_code == 409  # 只報到、未確認交付
    slot = _free_slot(client, H)["id"]
    assert client.post(f"/api/warehouse/checkins/{rec['id']}/confirm", headers=H["seller"],
                       json={"storage_slot_id": slot}).status_code == 403
    assert client.post(f"/api/warehouse/checkins/{rec['id']}/confirm", headers=H["staff"],
                       json={"storage_slot_id": slot}).status_code == 200
    # Stored（尚未品管）不能被直接改成可預訂（Available）
    assert client.post(f"/api/admin/items/{iid}/status", headers=H["admin"], json={"to": "available"}).status_code == 400
    assert client.post(f"/api/staff/items/{iid}/inspection", headers=H["seller"], json=PASS).status_code == 403
    r = client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json=PASS)
    assert r.status_code == 200 and r.json()["item"]["status"] == "available"
    audit = client.get(f"/api/admin/audit?item_id={iid}", headers=H["admin"]).json()
    steps = {(a["from"], a["to"]) for a in audit if a["action"] == "status_change"}
    assert {("draft", "pending_review"), ("pending_review", "listed"), ("listed", "stored"),
            ("stored", "available")} <= steps


def test_rejection_requires_reason_releases_slot_and_notifies(client, H):
    iid = _stored(client, H, H["seller"], "品管退件")
    slot_id = client.get(f"/api/items/{iid}", headers=H["staff"]).json()["location"]["id"]
    fail = {"function_test": "failed", "result": "fail", "notes": "  "}
    assert client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json=fail).status_code == 400
    fail["notes"] = "外殼破裂"
    fail["suggestion"] = "donate"
    assert client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json=fail).json()["item"]["status"] == "rejected"
    notes = client.get("/api/notifications", headers=H["seller"]).json()
    assert any(n["title"] == "品管未通過" and "外殼破裂" in n["body"] for n in notes)
    # 品管未通過：離開可售庫存，儲位釋出
    assert next(s for s in client.get("/api/staff/storage-slots", headers=H["staff"]).json() if s["id"] == slot_id)["item_id"] is None
    assert iid not in [i["id"] for i in client.get("/api/staff/inventory", headers=H["staff"]).json()]


def test_storage_slot_cannot_hold_two_items(client, H):
    target = _free_slot(client, H)["id"]
    recs = []
    for t in ("同儲位 1", "同儲位 2"):
        _, code = _published(client, H["seller"], t)
        recs.append(_scan(client, H, code).json()["record"])
    assert client.post(f"/api/warehouse/checkins/{recs[0]['id']}/confirm", headers=H["staff"],
                       json={"storage_slot_id": target}).status_code == 200
    r = client.post(f"/api/warehouse/checkins/{recs[1]['id']}/confirm", headers=H["staff"], json={"storage_slot_id": target})
    assert r.status_code == 409
    # 失敗的確認不會改變商品狀態
    assert client.get(f"/api/items/{recs[1]['item']['id']}", headers=H["staff"]).json()["status"] == "listed"


# ---------- 倉儲庫存 ----------

def test_inventory_and_relocate(client, H):
    inv = client.get("/api/staff/inventory", headers=H["staff"]).json()
    assert inv and all(i["status"] in ("stored", "available", "reserved") and i["location"]["code"] for i in inv)
    assert client.get("/api/staff/inventory", headers=H["buyer"]).status_code == 403
    # 移到已被使用的儲位會被拒絕；移到空儲位成功，並寫入稽核紀錄
    a, b = inv[0], inv[1]
    assert client.post(f"/api/staff/items/{a['id']}/relocate", headers=H["staff"],
                       json={"storage_slot_id": b["location"]["id"]}).status_code == 409
    free = _free_slot(client, H, zone=a["location"]["zone"])
    r = client.post(f"/api/staff/items/{a['id']}/relocate", headers=H["staff"], json={"storage_slot_id": free["id"], "reason": "整理"})
    assert r.status_code == 200 and r.json()["location"]["code"] == free["code"]
    audit = client.get(f"/api/admin/audit?item_id={a['id']}", headers=H["admin"]).json()
    assert any(x["action"] == "relocate" for x in audit)
    reserved = client.get("/api/staff/inventory?status=reserved", headers=H["staff"]).json()
    assert all(i["status"] == "reserved" and i["reservation"] for i in reserved)


# ---------- 自動提醒 ----------

def test_reminders_target_right_users_once(client, H):
    ov = client.get("/api/overview").json()
    deadline = datetime.fromisoformat(ov["listing_deadline"])
    move_out = datetime.fromisoformat(ov["move_out_date"])
    # 一件已上架但尚未到倉庫報到的商品
    iid = _submitted(client, login(client, "remind@g.nccu.edu.tw"), "提醒測試")
    with SessionLocal() as db:  # 上架截止前 3 天：全體廣播
        assert run_reminders(db, now=deadline - timedelta(days=3))["listing"] == 1
    with SessionLocal() as db:  # 距離截止太遠：不發送
        assert run_reminders(db, now=deadline - timedelta(days=30))["listing"] == 0
    now = move_out - timedelta(days=2)
    with SessionLocal() as db:
        first = run_reminders(db, now=now)
    with SessionLocal() as db:
        again = run_reminders(db, now=now)
    assert first["checkin_missing"] >= 1
    assert sum(v for k, v in again.items() if k != "enabled") == 0  # 不會重複發送
    mine = client.get("/api/notifications", headers=login(client, "remind@g.nccu.edu.tw")).json()
    assert any(n["title"] == "商品尚未入庫" and "提醒測試" in n["body"] for n in mine)
    assert any(n["title"] == "上架截止提醒" and n["broadcast"] for n in mine)
    # 別人的提醒不會出現在其他使用者的通知裡
    others = client.get("/api/notifications", headers=H["buyer2"]).json()
    assert not any("提醒測試" in n["body"] for n in others)
    assert iid


def test_reminders_before_move_in_and_disabled(client, H):
    ov = client.get("/api/overview").json()
    move_in = datetime.fromisoformat(ov["semester_start_date"])
    with SessionLocal() as db:
        sent = run_reminders(db, now=move_in - timedelta(days=2))
    assert sent["pickup"] >= 1  # 有有效預訂的買家
    client.put("/api/admin/settings", headers=H["admin"], json={"reminders_enabled": False})
    try:
        r = client.post("/api/admin/reminders/run", headers=H["admin"]).json()
        assert r["enabled"] is False
    finally:
        client.put("/api/admin/settings", headers=H["admin"], json={"reminders_enabled": True})
    assert client.post("/api/admin/reminders/run", headers=H["staff"]).status_code == 403
