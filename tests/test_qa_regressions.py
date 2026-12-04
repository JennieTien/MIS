"""QA 測試發現的問題之回歸測試（見 TEST_REPORT.md）。

同時操作的問題只會在 PostgreSQL 出現（SQLite 以 BEGIN IMMEDIATE 序列化所有寫入），
因此這些測試也要用 PostgreSQL 跑過：DX_DATABASE_URL=postgresql://... pytest。
"""
import threading

from sqlalchemy import func, select

from backend.database import SessionLocal
from backend.models import AuditLog, Inspection, MockPayment, Notification, QRToken, Reservation
from conftest import login
from test_flows import _create_listing
from test_phase2 import _book, _new_slot
from test_phase4 import _available, _pickup_slot, _reserve


def _race(*calls):
    """讓多個請求同時送出，回傳各自的 HTTP 狀態碼。"""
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


def test_concurrent_confirm_receipt_only_once(client, H):
    """問題 #2：同時按多次「確認收貨」曾全部成功，寫入多筆 reserved→sold 稽核與多則賣家通知。"""
    seller, buyer = login(client, "qa.r.seller1@g.nccu.edu.tw"), login(client, "qa.r.buyer1@g.nccu.edu.tw")
    iid = _available(client, H, seller, "回歸 同時確認收貨")
    res = _reserve(client, buyer, iid, _pickup_slot(client, H)["id"])
    assert client.post(f"/api/staff/pickups/{res['id']}/handover", headers=H["staff"],
                       json={"code": res["qr"]["code"], "collect_onsite": True}).status_code == 200
    codes = _race(*[lambda: client.post(f"/api/buyer/reservations/{res['id']}/confirm-receipt", headers=buyer)] * 5)
    assert sorted(codes) == [200, 409, 409, 409, 409]
    assert _count(AuditLog, AuditLog.item_id == iid, AuditLog.to_status == "sold") == 1
    assert _count(Notification, Notification.title == "商品已完成交付", Notification.body.like("%回歸 同時確認收貨%")) == 1


def test_cancel_and_mock_pay_at_same_time_leave_no_live_payment(client, H):
    """問題 #3：取消與模擬付款同時送出，曾留下「已取消卻仍有效」的付款紀錄。"""
    seller = login(client, "qa.r.seller2@g.nccu.edu.tw")
    for k in range(3):
        buyer = login(client, f"qa.r.buyer2{k}@g.nccu.edu.tw")
        iid = _available(client, H, seller, f"回歸 取消付款 {k}")
        res = _reserve(client, buyer, iid, _pickup_slot(client, H)["id"])
        codes = _race(lambda: client.post(f"/api/buyer/reservations/{res['id']}/cancel", headers=buyer),
                      lambda: client.post(f"/api/buyer/reservations/{res['id']}/mock-pay", headers=buyer))
        assert all(c < 500 for c in codes), codes
        with SessionLocal() as db:
            r = db.get(Reservation, res["id"])
            live = db.scalar(select(func.count()).select_from(MockPayment).where(
                MockPayment.reservation_id == r.id, MockPayment.status.in_(["mock_paid", "mock_recorded"])))
        assert r.status == "cancelled"  # 取消一定成功（付款不會擋住取消）
        assert live == 0


def test_cancel_and_handover_at_same_time_are_consistent(client, H):
    """問題 #4：買家取消與工作人員交付同時發生，PostgreSQL 曾死結並回傳 500。"""
    seller = login(client, "qa.r.seller3@g.nccu.edu.tw")
    for k in range(3):
        buyer = login(client, f"qa.r.buyer3{k}@g.nccu.edu.tw")
        iid = _available(client, H, seller, f"回歸 取消交付 {k}")
        res = _reserve(client, buyer, iid, _pickup_slot(client, H)["id"])
        codes = _race(lambda: client.post(f"/api/buyer/reservations/{res['id']}/cancel", headers=buyer),
                      lambda: client.post(f"/api/staff/pickups/{res['id']}/handover", headers=H["staff"],
                                          json={"code": res["qr"]["code"], "collect_onsite": True}))
        assert sorted(codes) == [200, 409], codes
        with SessionLocal() as db:
            r = db.get(Reservation, res["id"])
            tok = db.scalar(select(QRToken).where(QRToken.purpose == "pickup", QRToken.ref_id == r.id))
            state = (r.status, r.item.status, tok.status)
        assert state in {("cancelled", "available", "revoked"), ("handed_over", "reserved", "used")}, state


def test_admin_delist_and_reserve_at_same_time_are_consistent(client, H):
    """問題 #5：Admin 下架與買家預訂同時發生，曾出現「商品已下架、卻有有效預訂」。"""
    seller = login(client, "qa.r.seller4@g.nccu.edu.tw")
    for k in range(3):
        buyer = login(client, f"qa.r.buyer4{k}@g.nccu.edu.tw")
        iid = _available(client, H, seller, f"回歸 下架預訂 {k}")
        codes = _race(lambda: client.post(f"/api/admin/items/{iid}/status", headers=H["admin"], json={"to": "stored"}),
                      lambda: client.post("/api/buyer/reservations", headers=buyer, json={"item_id": iid}))
        assert sorted(codes) in ([200, 404], [200, 409]), codes
        with SessionLocal() as db:
            open_res = db.scalar(select(func.count()).select_from(Reservation).where(
                Reservation.item_id == iid, Reservation.status.in_(["active", "handed_over"])))
        status = client.get(f"/api/items/{iid}", headers=H["admin"]).json()["status"]
        assert (status, open_res) in {("stored", 0), ("reserved", 1)}, (status, open_res)


def test_two_staff_inspecting_same_item_only_one_succeeds(client, H):
    """問題 #6：兩位工作人員同時品管同一件商品，曾產生兩筆品管紀錄與兩次上架。"""
    seller, staff2 = login(client, "qa.r.seller5@g.nccu.edu.tw"), login(client, "qa.r.staff@g.nccu.edu.tw")
    client.patch(f"/api/admin/users/{client.get('/api/auth/me', headers=staff2).json()['id']}", headers=H["admin"],
                 json={"roles": ["staff"]})
    iid = _create_listing(client, seller, title="回歸 同時品管", price=300)
    client.post(f"/api/seller/items/{iid}/ai/describe", headers=seller)
    client.patch(f"/api/seller/items/{iid}", headers=seller, json={"description_confirmed": True})
    client.post(f"/api/seller/items/{iid}/submit", headers=seller)
    appt = _book(client, seller, iid, _new_slot(client, H, capacity=5, date="2027-06-24")["id"]).json()["appointment"]
    client.post(f"/api/staff/dropoffs/{appt['id']}/check-in", headers=H["staff"], json={"code": appt["qr"]["code"]})
    free = [s["id"] for s in client.get("/api/staff/storage-slots?zone=山上", headers=H["staff"]).json()
            if not s["item_id"] and not s["planned_item_id"]][:2]
    body = {"length_cm": 40, "width_cm": 40, "height_cm": 100, "function_test": "passed", "grade": "B", "result": "pass"}
    codes = _race(lambda: client.post(f"/api/staff/items/{iid}/inspection", headers=H["staff"], json={**body, "storage_slot_id": free[0]}),
                  lambda: client.post(f"/api/staff/items/{iid}/inspection", headers=staff2, json={**body, "storage_slot_id": free[1]}))
    assert sorted(codes) == [200, 409], codes
    assert _count(Inspection, Inspection.item_id == iid) == 1
    assert _count(AuditLog, AuditLog.item_id == iid, AuditLog.to_status == "available") == 1


def test_wrong_qr_reports_mismatch_before_payment(client, H):
    """問題 #1：拿別筆訂單的 QR 交付未付款訂單時，曾顯示「尚未付款」而不是「QR 不符」。"""
    seller = login(client, "qa.r.seller6@g.nccu.edu.tw")
    b1, b2 = login(client, "qa.r.buyer61@g.nccu.edu.tw"), login(client, "qa.r.buyer62@g.nccu.edu.tw")
    slot = _pickup_slot(client, H)["id"]
    r1 = _reserve(client, b1, _available(client, H, seller, "回歸 QR 不符 1"), slot)
    r2 = _reserve(client, b2, _available(client, H, seller, "回歸 QR 不符 2"), slot)
    r = client.post(f"/api/staff/pickups/{r1['id']}/handover", headers=H["staff"], json={"code": r2["qr"]["code"]})
    assert r.status_code == 400 and "不符" in r.json()["detail"]
    with SessionLocal() as db:  # 兩張 QR 都沒有被核銷
        assert {t.status for t in db.scalars(select(QRToken).where(
            QRToken.purpose == "pickup", QRToken.ref_id.in_([r1["id"], r2["id"]])))} == {"active"}


def test_qr_scanner_library_served_locally(client):
    """問題 #8：相機掃描元件 jsQR 曾從外部 CDN 載入，現場網路不穩時無法掃描。"""
    assert client.get("/js/vendor/jsQR.js").status_code == 200
    staff_js = client.get("/js/pages/staff.js").text
    assert "cdn.jsdelivr" not in staff_js and "/js/vendor/jsQR.js" in staff_js
    assert client.get("/favicon.svg").status_code == 200  # 問題 #9：每頁都有 favicon 404
