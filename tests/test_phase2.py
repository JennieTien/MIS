"""Phase 2：重要日期、自動提醒、入庫預約名額、倉儲庫存、品管與 QR 入庫核銷。"""
import threading
from datetime import datetime, timedelta

from conftest import login
from test_flows import _create_listing

from backend.config import TAIPEI
from backend.database import SessionLocal
from backend.services.reminders import run_reminders


def _submitted(client, h, title="Phase2 電扇"):
    iid = _create_listing(client, h, title=title)
    client.post(f"/api/seller/items/{iid}/ai/describe", headers=h)
    client.patch(f"/api/seller/items/{iid}", headers=h, json={"description_confirmed": True})
    assert client.post(f"/api/seller/items/{iid}/submit", headers=h).status_code == 200
    return iid


def _new_slot(client, H, capacity=1, area="山上", date="2027-06-30"):
    r = client.post("/api/admin/dropoff-slots", headers=H["admin"], json={
        "dorm_area": area, "date": date, "start_time": "14:00", "end_time": "15:00", "capacity": capacity})
    assert r.status_code == 200, r.text
    return r.json()


def _book(client, h, iid, slot_id):
    return client.post("/api/seller/appointments", headers=h, json={"item_id": iid, "slot_id": slot_id})


def _free_slot(client, H, zone="山上"):
    return next(s for s in client.get(f"/api/staff/storage-slots?zone={zone}", headers=H["staff"]).json()
                if not s["item_id"] and not s["planned_item_id"])


# ---------- 重要日期 ----------

def test_important_dates_validated(client, H):
    bad = client.put("/api/admin/settings", headers=H["admin"], json={"listing_deadline": "2027-07-01T00:00:00+08:00"})
    assert bad.status_code == 400  # 上架截止不能晚於退宿日
    bad = client.put("/api/admin/settings", headers=H["admin"], json={"semester_start_date": "2027-06-01T08:00:00+08:00"})
    assert bad.status_code == 400  # 開學必須晚於退宿
    assert client.put("/api/admin/settings", headers=H["seller"], json={"reminder_days_before": 3}).status_code == 403
    ov = client.get("/api/overview").json()
    assert ov["move_out_date"] < ov["semester_start_date"]


# ---------- 入庫預約名額 ----------

def test_dropoff_capacity_cannot_be_exceeded(client, H):
    slot = _new_slot(client, H, capacity=1)
    a = _submitted(client, H["seller"], "名額測試 A")
    b = _submitted(client, H["buyer"], "名額測試 B")  # buyer.demo 也有賣家身分
    assert _book(client, H["seller"], a, slot["id"]).status_code == 200
    r = _book(client, H["buyer"], b, slot["id"])
    assert r.status_code == 409 and "額滿" in r.json()["detail"]
    # 名額不能調到低於已預約人數；調高後就能預約
    assert client.patch(f"/api/admin/dropoff-slots/{slot['id']}", headers=H["admin"], json={"capacity": 0}).status_code == 422
    assert client.patch(f"/api/admin/dropoff-slots/{slot['id']}", headers=H["admin"], json={"capacity": 2}).status_code == 200
    assert _book(client, H["buyer"], b, slot["id"]).status_code == 200
    r = client.patch(f"/api/admin/dropoff-slots/{slot['id']}", headers=H["admin"], json={"capacity": 1})
    assert r.status_code == 409


def test_dropoff_capacity_under_concurrency(client, H):
    slot = _new_slot(client, H, capacity=2, date="2027-06-29")
    sellers = [login(client, f"cap{i}@g.nccu.edu.tw") for i in range(6)]
    items = [_submitted(client, h, f"併發入庫 {i}") for i, h in enumerate(sellers)]
    codes = []

    def go(h, iid):
        codes.append(_book(client, h, iid, slot["id"]).status_code)

    ts = [threading.Thread(target=go, args=(h, i)) for h, i in zip(sellers, items)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert codes.count(200) == 2 and codes.count(409) == 4
    listed = next(s for s in client.get("/api/admin/dropoff-slots", headers=H["admin"]).json() if s["id"] == slot["id"])
    assert listed["booked"] == 2


def test_ended_slot_cannot_be_booked(client, H):
    yesterday = (datetime.now(TAIPEI) - timedelta(days=1)).date().isoformat()
    slot = _new_slot(client, H, capacity=5, date=yesterday)
    iid = _submitted(client, H["seller"], "過期時段")
    r = _book(client, H["seller"], iid, slot["id"])
    assert r.status_code == 400
    assert next(s for s in client.get("/api/seller/dropoff-slots?dorm_area=山上", headers=H["seller"]).json()
                if s["id"] == slot["id"])["past"] is True


def test_admin_cancel_releases_appointment_and_qr(client, H):
    slot = _new_slot(client, H, capacity=1, date="2027-06-28")
    iid = _submitted(client, H["seller"], "管理員取消")
    appt = _book(client, H["seller"], iid, slot["id"]).json()["appointment"]
    r = client.post(f"/api/admin/items/{iid}/status", headers=H["admin"], json={"to": "cancelled", "reason": "重複刊登"})
    assert r.status_code == 200
    # QR 作廢、名額釋出、預計儲位清除
    assert client.post(f"/api/staff/dropoffs/{appt['id']}/check-in", headers=H["staff"],
                       json={"code": appt["qr"]["code"]}).status_code == 409
    listed = next(s for s in client.get("/api/admin/dropoff-slots", headers=H["admin"]).json() if s["id"] == slot["id"])
    assert listed["booked"] == 0
    item = client.get(f"/api/items/{iid}", headers=H["seller"]).json()
    assert item["status"] == "cancelled" and item["planned_location"] is None


# ---------- QR Code 入庫核銷 ----------

def test_qr_contains_ids_without_personal_data(client, H):
    slot = _new_slot(client, H, capacity=3, date="2027-06-27")
    iid = _submitted(client, H["seller"], "QR 內容")
    appt = _book(client, H["seller"], iid, slot["id"]).json()["appointment"]
    code = appt["qr"]["code"]
    prefix, purpose, appt_id, item_id, user_id, token = code.split(":")
    me = client.get("/api/auth/me", headers=H["seller"]).json()
    assert (prefix, purpose, int(appt_id), int(item_id), int(user_id)) == ("DX1", "dropoff", appt["id"], iid, me["id"])
    assert "@" not in code and len(token) >= 20
    # 竄改編號會被拒絕
    forged = ":".join([prefix, purpose, appt_id, str(iid + 999), user_id, token])
    assert client.post("/api/staff/scan", headers=H["staff"], json={"code": forged}).status_code == 400
    # 只能由工作人員核銷，且只能核銷一次
    assert client.post(f"/api/staff/dropoffs/{appt['id']}/check-in", headers=H["seller"], json={"code": code}).status_code == 403
    assert client.post(f"/api/staff/dropoffs/{appt['id']}/check-in", headers=H["staff"], json={"code": code}).status_code == 200
    assert client.post(f"/api/staff/dropoffs/{appt['id']}/check-in", headers=H["staff"], json={"code": code}).status_code == 409


def test_available_only_after_staff_intake(client, H):
    slot = _new_slot(client, H, capacity=3, date="2027-06-26")
    iid = _submitted(client, H["seller"], "不能跳過品管")
    # 沒有任何角色能把待品管商品直接改成可預訂
    r = client.post(f"/api/admin/items/{iid}/status", headers=H["admin"], json={"to": "available"})
    assert r.status_code == 409
    appt = _book(client, H["seller"], iid, slot["id"]).json()["appointment"]
    body = {"length_cm": 40, "width_cm": 40, "height_cm": 110, "function_test": "passed", "grade": "B",
            "result": "pass", "storage_slot_id": _free_slot(client, H)["id"]}
    assert client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json=body).status_code == 400  # 未報到
    client.post(f"/api/staff/dropoffs/{appt['id']}/check-in", headers=H["staff"], json={"code": appt["qr"]["code"]})
    assert client.post(f"/api/staff/items/{iid}/inspection", headers=H["seller"], json=body).status_code == 403
    r = client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json=body)
    assert r.status_code == 200 and r.json()["item"]["status"] == "available"
    audit = client.get(f"/api/admin/audit?item_id={iid}", headers=H["admin"]).json()
    steps = [(a["from"], a["to"]) for a in audit if a["action"] == "status_change"]
    assert ("pending_inspection", "stored") in steps and ("stored", "available") in steps


def test_rejection_requires_reason_and_notifies(client, H):
    slot = _new_slot(client, H, capacity=3, date="2027-06-25")
    iid = _submitted(client, H["seller"], "品管退件")
    appt = _book(client, H["seller"], iid, slot["id"]).json()["appointment"]
    client.post(f"/api/staff/dropoffs/{appt['id']}/check-in", headers=H["staff"], json={"code": appt["qr"]["code"]})
    fail = {"function_test": "failed", "result": "fail", "notes": "  "}
    assert client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json=fail).status_code == 400
    fail["notes"] = "外殼破裂"
    fail["suggestion"] = "donate"
    assert client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json=fail).json()["item"]["status"] == "rejected"
    notes = client.get("/api/notifications", headers=H["seller"]).json()
    assert any(n["title"] == "品管未通過" and "外殼破裂" in n["body"] for n in notes)


def test_storage_slot_cannot_hold_two_items(client, H):
    slot = _new_slot(client, H, capacity=5, date="2027-06-24")
    body = {"length_cm": 30, "width_cm": 30, "height_cm": 30, "function_test": "passed", "grade": "A", "result": "pass"}
    target = _free_slot(client, H)["id"]
    ids = []
    for t in ("同儲位 1", "同儲位 2"):
        iid = _submitted(client, H["seller"], t)
        appt = _book(client, H["seller"], iid, slot["id"]).json()["appointment"]
        client.post(f"/api/staff/dropoffs/{appt['id']}/check-in", headers=H["staff"], json={"code": appt["qr"]["code"]})
        ids.append(iid)
    assert client.post(f"/api/staff/items/{ids[0]}/inspection", headers=H["staff"], json={**body, "storage_slot_id": target}).status_code == 200
    assert client.post(f"/api/staff/items/{ids[1]}/inspection", headers=H["staff"], json={**body, "storage_slot_id": target}).status_code == 409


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
    # 一件已送出但未預約入庫的商品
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
    assert first["dropoff_missing"] >= 1
    assert sum(v for k, v in again.items() if k != "enabled") == 0  # 不會重複發送
    mine = client.get("/api/notifications", headers=login(client, "remind@g.nccu.edu.tw")).json()
    assert any(n["title"] == "尚未預約入庫" and "提醒測試" in n["body"] for n in mine)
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


def test_dropoff_day_before_reminder(client, H):
    slot = _new_slot(client, H, capacity=3, date="2027-06-23")
    h = login(client, "tomorrow@g.nccu.edu.tw")
    iid = _submitted(client, h, "明天入庫提醒")
    assert _book(client, h, iid, slot["id"]).status_code == 200
    day_before = datetime.fromisoformat("2027-06-22T10:00:00+08:00")
    with SessionLocal() as db:
        assert run_reminders(db, now=day_before)["dropoff_day"] >= 1
    notes = client.get("/api/notifications", headers=h).json()
    assert any(n["title"] == "明天入庫提醒" and "14:00–15:00" in n["body"] for n in notes)
