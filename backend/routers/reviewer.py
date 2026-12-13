"""Reviewer（商品審核員）API。

所有路由（登入除外）都經過 require_reviewer：只認伺服器端的審核員 Session Cookie，
一般使用者（含 Seller、Buyer、Staff、Admin）的 Bearer token 一律無效。
Reviewer 只能使用商品審核相關功能：查看待審商品、核准、拒絕、要求補件、與賣家私訊、查看審核歷史。
這裡刻意不提供任何刊登、預訂、交易、付款或系統設定的操作。
"""
import json
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .. import reviewer_auth
from .. import state_machine as sm
from ..database import get_db
from ..models import (AIAnalysis, Item, ItemStatus as S, ProductReview, ReviewConversation, ReviewerNotification,
                      ReviewHistory, ReviewMessage, utcnow)
from ..reviewer_auth import Reviewer, require_reviewer
from ..serializers import dt, item_out, photo_url
from ..services import checkin
from ..services import review as svc

router = APIRouter(prefix="/api/reviewer", tags=["reviewer"])


# ---------- 登入 ----------
class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=1, max_length=200)


@router.post("/login")
def login(body: LoginBody, request: Request, response: Response, db: Session = Depends(get_db)):
    if request.headers.get("x-requested-with") != "XMLHttpRequest":
        raise HTTPException(403, "請從審核後台登入")
    account = reviewer_auth.login(db, request, response, body.username, body.password)
    return {"account": account, "role": "reviewer"}


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    reviewer_auth.logout(db, request, response)
    return {"ok": True}


@router.get("/session")
def session(rv: Reviewer = Depends(require_reviewer)):
    return {"account": rv.account, "role": "reviewer"}


# ---------- 輸出 ----------
def _row(db: Session, item: Item, review: ProductReview | None) -> dict:
    d = item_out(db, item, None)
    d.update({
        "seller": {"id": item.seller_id, "name": item.seller.name or item.seller.email.split("@")[0],
                   "email": item.seller.email},
        "review": svc.review_out(review),
        "usage_period": item.usage_period, "function_status": item.function_status,
        "unread_messages": svc.unread_count(db, "reviewer", item_id=item.id),
    })
    return d


def _ai(db: Session, item: Item) -> dict:
    out = {}
    for kind in ("vision", "ar", "copy"):
        a = db.scalar(select(AIAnalysis).where(AIAnalysis.item_id == item.id, AIAnalysis.kind == kind)
                      .order_by(AIAnalysis.id.desc()))
        if a:
            data = json.loads(a.result_json)
            if kind == "copy":
                data = {"text": data.get("text")}
            out[kind] = {"provider": a.provider, "is_demo": a.is_demo, "created_at": dt(a.created_at), **data}
        else:
            out[kind] = None
    return out


# ---------- Overview ----------
@router.get("/overview")
def overview(rv: Reviewer = Depends(require_reviewer), db: Session = Depends(get_db)):
    by_review = dict(db.execute(select(ProductReview.status, func.count()).group_by(ProductReview.status)).all())
    pending = db.scalar(select(func.count()).select_from(Item).where(Item.status == S.PENDING_REVIEW)) or 0
    revision = db.scalar(select(func.count()).select_from(Item).where(Item.status == S.REVISION_REQUESTED)) or 0
    unread_notes = db.scalar(select(func.count()).select_from(ReviewerNotification)
                             .where(ReviewerNotification.read_at.is_(None))) or 0
    oldest = db.scalar(select(func.min(ProductReview.created_at)).where(ProductReview.status == "pending"))
    return {"account": rv.account,
            "counts": {"pending": pending, "approved": by_review.get("approved", 0),
                       "rejected": by_review.get("rejected", 0), "revision_requested": revision,
                       "revision_requests_total": by_review.get("revision_requested", 0)},
            "unread_messages": svc.unread_count(db, "reviewer"), "unread_notifications": unread_notes,
            "oldest_pending_at": dt(oldest)}


# ---------- 清單 ----------
@router.get("/reviews")
def reviews(tab: Literal["pending", "approved", "rejected", "revision"] = "pending", q: Optional[str] = None,
            rv: Reviewer = Depends(require_reviewer), db: Session = Depends(get_db)):
    """Pending Reviews：所有尚未完成審核的申請（最早送審的排最前面）。
    Approved／Rejected／Revision Requests：審核紀錄（最新的排最前面），附上商品目前的狀態。"""
    status = {"pending": "pending", "approved": "approved", "rejected": "rejected",
              "revision": "revision_requested"}[tab]
    stmt = select(ProductReview).join(Item, Item.id == ProductReview.item_id).where(ProductReview.status == status)
    if q:
        stmt = stmt.where(Item.title.like(f"%{q.strip()}%"))
    stmt = stmt.order_by(ProductReview.created_at.asc() if tab == "pending" else ProductReview.reviewed_at.desc(),
                         ProductReview.id)
    out = []
    for r in db.scalars(stmt.limit(300)):
        d = _row(db, r.item, r)
        d["stock_state"] = sm.stock_state(db, r.item)
        d["stock_label"] = sm.STOCK_LABELS.get(d["stock_state"], "")
        out.append(d)
    return out


# ---------- Product Review Detail ----------
def _item(db: Session, item_id: int) -> Item:
    item = db.get(Item, item_id)
    if not item or not svc.has_submission(db, item.id):  # 只能看「送審過」的商品，不能看賣家尚未送出的草稿
        raise HTTPException(404, "找不到刊登申請")
    return item


@router.get("/items/{item_id}")
def detail(item_id: int, rv: Reviewer = Depends(require_reviewer), db: Session = Depends(get_db)):
    item = _item(db, item_id)
    svc.mark_read(db, item.id, "reviewer")
    db.execute(update(ReviewerNotification).where(ReviewerNotification.item_id == item.id,
                                                  ReviewerNotification.read_at.is_(None)).values(read_at=utcnow()))
    db.commit()
    rows = db.scalars(select(ProductReview).where(ProductReview.item_id == item.id).order_by(ProductReview.id.desc())).all()
    d = _row(db, item, rows[0] if rows else None)
    d.update(item_out(db, item, None, detail=True))
    tok = checkin.latest(db, item.id)
    d.update({
        "ai": _ai(db, item),
        "reviews": [svc.review_out(r, with_snapshot=True) for r in rows],
        "revisions": svc.revision_diff(db, item.id),
        "history": svc.item_history(db, item.id),
        "messages": svc.messages(db, item.id),
        "stock_state": sm.stock_state(db, item), "stock_label": sm.STOCK_LABELS.get(sm.stock_state(db, item), ""),
        # 只顯示 QR 是否已產生，不提供 QR 內容（QR 只給賣家本人）
        "checkin_qr": {"status": tok.status, "created_at": dt(tok.created_at)} if tok else None,
        "can_decide": item.status == S.PENDING_REVIEW,
    })
    return d


class ApproveBody(BaseModel):
    comment: str = Field(default="", max_length=500)


class ReasonBody(BaseModel):
    reason: str = Field(default="", max_length=1000)


@router.post("/items/{item_id}/approve")
def approve(item_id: int, body: Optional[ApproveBody] = None, rv: Reviewer = Depends(require_reviewer),
            db: Session = Depends(get_db)):
    item, review = svc.approve(db, item_id, rv.account, body.comment if body else "")
    db.commit()
    return {"item": item_out(db, item, None), "review": svc.review_out(review)}


@router.post("/items/{item_id}/reject")
def reject(item_id: int, body: ReasonBody, rv: Reviewer = Depends(require_reviewer), db: Session = Depends(get_db)):
    item, review = svc.reject(db, item_id, rv.account, body.reason)
    db.commit()
    return {"item": item_out(db, item, None), "review": svc.review_out(review)}


@router.post("/items/{item_id}/request-revision")
def request_revision(item_id: int, body: ReasonBody, rv: Reviewer = Depends(require_reviewer),
                     db: Session = Depends(get_db)):
    item, review = svc.request_revision(db, item_id, rv.account, body.reason)
    db.commit()
    return {"item": item_out(db, item, None), "review": svc.review_out(review)}


# ---------- 私訊 ----------
class MessageBody(BaseModel):
    body: str = Field(min_length=1, max_length=1000)


@router.get("/items/{item_id}/messages")
def item_messages(item_id: int, rv: Reviewer = Depends(require_reviewer), db: Session = Depends(get_db)):
    item = _item(db, item_id)
    svc.mark_read(db, item.id, "reviewer")
    db.commit()
    return svc.messages(db, item.id)


@router.post("/items/{item_id}/messages")
def send_message(item_id: int, body: MessageBody, rv: Reviewer = Depends(require_reviewer),
                 db: Session = Depends(get_db)):
    item = _item(db, item_id)
    msg = svc.send_message(db, item, body.body, account=rv.account)
    db.commit()
    return svc.message_out(msg)


@router.get("/conversations")
def conversations(rv: Reviewer = Depends(require_reviewer), db: Session = Depends(get_db)):
    rows = db.scalars(select(ReviewConversation).order_by(ReviewConversation.last_message_at.desc(),
                                                          ReviewConversation.id.desc()).limit(300)).all()
    out = []
    for c in rows:
        last = db.scalar(select(ReviewMessage).where(ReviewMessage.conversation_id == c.id).order_by(ReviewMessage.id.desc()))
        if not last:
            continue
        it = c.item
        out.append({"item_id": it.id, "title": it.title, "status": it.status,
                    "status_label": sm.STATUS_LABELS.get(it.status, it.status),
                    "cover": next((photo_url(p.path) for p in it.photos if p.kind == "photo"), None),
                    "seller": it.seller.name or it.seller.email.split("@")[0],
                    "last_message": svc.message_out(last), "unread": svc.unread_count(db, "reviewer", item_id=it.id)})
    return out


# ---------- 審核歷史、通知 ----------
@router.get("/history")
def history(item_id: Optional[int] = None, rv: Reviewer = Depends(require_reviewer), db: Session = Depends(get_db)):
    stmt = select(ReviewHistory, Item.title).join(Item, Item.id == ReviewHistory.item_id) \
        .order_by(ReviewHistory.id.desc()).limit(300)
    if item_id:
        stmt = stmt.where(ReviewHistory.item_id == item_id)
    return [svc.history_out(h, title) for h, title in db.execute(stmt).all()]


@router.get("/notifications")
def notifications(rv: Reviewer = Depends(require_reviewer), db: Session = Depends(get_db)):
    rows = db.scalars(select(ReviewerNotification).order_by(ReviewerNotification.id.desc()).limit(50)).all()
    return [{"id": n.id, "item_id": n.item_id, "kind": n.kind, "title": n.title, "body": n.body,
             "created_at": dt(n.created_at), "read": n.read_at is not None} for n in rows]


@router.post("/notifications/read")
def notifications_read(rv: Reviewer = Depends(require_reviewer), db: Session = Depends(get_db)):
    db.execute(update(ReviewerNotification).where(ReviewerNotification.read_at.is_(None)).values(read_at=utcnow()))
    db.commit()
    return {"ok": True}
