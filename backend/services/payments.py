"""模擬付款（Mock Payment）。

尚未串接真實金流：這裡只建立「模擬紀錄」，沒有任何實際扣款、收款或撥款給賣家。
所有回傳給前端的付款資訊都帶 is_mock=True，介面必須標示「模擬交易」。

規則：
- 只有出售（sell）且售價 > 0 的訂單需要付款；免費捐贈不需要付款，也不能建立付款紀錄。
- 同一筆訂單只能有一筆有效付款（資料庫部分唯一索引 uq_payment_reservation_paid 保證）。
- 付款不會改變訂單或商品狀態；訂單只有在工作人員交付、買家確認收貨後才會 Completed／Sold。
- 訂單取消或未取貨釋出時，已付的模擬款項標記為模擬退款。
"""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import MockPayment, Notification, Reservation, ResStatus, User, utcnow

ACTIVE = ("mock_paid", "mock_recorded")
METHOD_LABEL = {"online_mock": "線上模擬付款", "onsite_mock": "Open Day 現場收款（模擬）", "legacy": "模擬紀錄"}
STATUS_LABEL = {"mock_paid": "已模擬付款", "mock_recorded": "已模擬付款", "mock_refunded": "已模擬退款"}
MOCK_NOTE = "模擬交易：未進行真實付款或撥款"


def requires_payment(r: Reservation) -> bool:
    return r.item.listing_type == "sell" and r.item.price > 0


def active_payment(db: Session, r: Reservation) -> MockPayment | None:
    return db.scalar(select(MockPayment).where(MockPayment.reservation_id == r.id, MockPayment.status.in_(ACTIVE)))


def payment_out(p: MockPayment | None) -> dict | None:
    if not p:
        return None
    return {"id": p.id, "amount": p.amount, "status": p.status, "status_label": STATUS_LABEL.get(p.status, p.status),
            "method": p.method, "method_label": METHOD_LABEL.get(p.method, p.method), "is_mock": True,
            "note": p.note, "created_at": p.created_at.isoformat() if p.created_at else None,
            "refunded_at": p.refunded_at.isoformat() if p.refunded_at else None}


def summary(db: Session, r: Reservation) -> dict:
    """訂單的付款狀態（給買家、工作人員、交易紀錄使用）。"""
    if not requires_payment(r):
        return {"required": False, "state": "free", "label": "免費捐贈，不需付款", "is_mock": True, "payment": None}
    p = active_payment(db, r)
    if p:
        return {"required": True, "state": "paid", "label": f"{STATUS_LABEL[p.status]}（{METHOD_LABEL.get(p.method, '')}）",
                "is_mock": True, "payment": payment_out(p)}
    last = db.scalar(select(MockPayment).where(MockPayment.reservation_id == r.id).order_by(MockPayment.id.desc()))
    if last and last.status == "mock_refunded":
        return {"required": True, "state": "refunded", "label": "已模擬退款", "is_mock": True, "payment": payment_out(last)}
    return {"required": True, "state": "unpaid", "label": "尚未付款", "is_mock": True, "payment": None}


def create(db: Session, r: Reservation, payer: User, method: str) -> MockPayment:
    """建立模擬付款（呼叫端負責 commit）。"""
    if not requires_payment(r):
        raise HTTPException(400, "免費捐贈不需要付款")
    if r.status not in (ResStatus.ACTIVE, ResStatus.HANDED_OVER):
        raise HTTPException(409, "此訂單目前無法付款")
    if active_payment(db, r):
        raise HTTPException(409, "此訂單已完成模擬付款")
    p = MockPayment(reservation_id=r.id, amount=r.item.price, status="mock_paid", method=method, payer_id=r.buyer_id,
                    note=MOCK_NOTE)
    db.add(p)
    try:
        db.flush()
    except IntegrityError:  # 同時送出兩次付款：唯一索引只會讓一筆成功
        db.rollback()
        raise HTTPException(409, "此訂單已完成模擬付款")
    db.add(Notification(user_id=r.buyer_id, title="模擬付款已記錄",
                        body=f"「{r.item.title}」NT$ {r.item.price:,} 已記錄為{METHOD_LABEL[method]}。"
                             "這是模擬交易，沒有實際扣款。"))
    return p


def refund_if_paid(db: Session, r: Reservation, reason: str) -> MockPayment | None:
    """訂單取消或未取貨釋出時，把有效的模擬付款標記為模擬退款（呼叫端負責 commit）。"""
    p = active_payment(db, r)
    if not p:
        return None
    p.status = "mock_refunded"
    p.refunded_at = utcnow()
    p.note = f"{MOCK_NOTE}；訂單{reason}，已標記為模擬退款"
    db.add(Notification(user_id=r.buyer_id, title="模擬退款已記錄",
                        body=f"「{r.item.title}」的訂單已{reason}，NT$ {p.amount:,} 的模擬付款已標記為退款（未實際退款，因為從未實際扣款）。"))
    return p
