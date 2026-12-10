"""商品上架人工審核：送審、核准、拒絕、要求補件、審核歷史、賣家與審核員私訊。

規則（全部在後端檢查，前端按鈕只是介面）：
- 賣家只能把自己的商品送審（Draft／Revision Requested → Pending Review），不能產生 Approved。
- 只有 Reviewer（共用審核帳號、伺服器端 Session）可以核准、拒絕、要求補件。
- 核准時：鎖定商品 → 確認仍是 Pending Review → 以條件式 UPDATE 結案審核紀錄（status='pending' 才會成功）
  → 商品變成 Listed（Approved / Awaiting Check-in）→ 後端產生入庫 QR Code。
  兩位審核員同時按下時只有一位成功，另一位得到 409，不會重複審核或重複產生 QR Code。
- 審核通過只代表可以公開刊登與預訂，不代表已入庫；入庫仍要掃描 QR、工作人員確認放入儲位、人工品管。
"""
import json

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import state_machine as sm
from ..models import (Item, ItemStatus as S, Notification, ProductReview, ReviewConversation, ReviewerNotification,
                      ReviewHistory, ReviewMessage, User, utcnow)
from . import checkin

REVIEW_LABELS = {"pending": "等待審核", "approved": "審核通過", "rejected": "審核未通過",
                 "revision_requested": "要求補件", "withdrawn": "已取消申請"}
ACTION_LABELS = {"submitted": "送出審核", "resubmitted": "重新送審", "approved": "同意上架", "rejected": "不同意上架",
                 "revision_requested": "要求補件", "qr_issued": "產生入庫 QR Code", "withdrawn": "取消申請"}
SNAPSHOT_FIELDS = {
    "title": "商品名稱", "category": "商品分類", "listing_type": "刊登方式", "price": "售價", "dims": "尺寸", "measurement_method": "尺寸測量方式",
    "usage_period": "使用時間", "seller_condition": "外觀狀況", "function_status": "功能測試狀態",
    "accessories": "配件", "has_manual": "說明書", "defects_note": "瑕疵說明", "description": "商品描述",
    "brand": "品牌", "model_number": "型號", "photos": "照片",
}


def _dt(v):
    return v.isoformat() if v else None


# ---------- 送審 ----------

def snapshot(item: Item) -> dict:
    return {
        "title": item.title, "category": item.category.name if item.category else None,
        "listing_type": item.listing_type, "price": item.price,
        "dims": [item.length_cm, item.width_cm, item.height_cm], "measurement_method": item.measurement_method,
        "usage_period": item.usage_period,
        "seller_condition": item.seller_condition, "function_status": item.function_status,
        "accessories": item.accessories, "has_manual": item.has_manual, "defects_note": item.defects_note,
        "description": item.description, "brand": item.brand, "model_number": item.model_number,
        "photos": [p.id for p in item.photos if p.kind == "photo"],
    }


def add_history(db: Session, item: Item, action: str, actor_role: str, *, review: ProductReview | None = None,
                user: User | None = None, account: str | None = None, frm: str | None = None, to: str | None = None,
                comment: str = "") -> None:
    db.add(ReviewHistory(item_id=item.id, review_id=review.id if review else None, action=action,
                         actor_role=actor_role, actor_user_id=user.id if user else None, actor_account=account,
                         from_status=frm, to_status=to, comment=comment))


def pending_review(db: Session, item_id: int, lock: bool = False) -> ProductReview | None:
    stmt = select(ProductReview).where(ProductReview.item_id == item_id, ProductReview.status == "pending")
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return db.scalar(stmt)


def latest_review(db: Session, item_id: int) -> ProductReview | None:
    return db.scalar(select(ProductReview).where(ProductReview.item_id == item_id).order_by(ProductReview.id.desc()))


def submit(db: Session, item: Item, seller: User, note: str = "") -> ProductReview:
    """賣家送審（或修改後重新送審）。呼叫前 item 已由 own_item 鎖定並確認是本人的商品。"""
    frm = item.status
    if frm not in (S.DRAFT, S.REVISION_REQUESTED, S.REVIEW_REJECTED):
        raise HTTPException(409, f"商品目前狀態為「{sm.STATUS_LABELS.get(frm, frm)}」，無法送出審核")
    sm.transition(db, item, S.PENDING_REVIEW, seller, "owner", "seller submitted for review")
    rounds = db.scalar(select(func.count()).select_from(ProductReview).where(ProductReview.item_id == item.id)) or 0
    rv = ProductReview(item_id=item.id, seller_id=seller.id, round=rounds + 1, seller_note=note.strip()[:500],
                       snapshot_json=json.dumps(snapshot(item), ensure_ascii=False))
    db.add(rv)
    try:
        db.flush()
    except IntegrityError:  # 部分唯一索引：同一件商品已有待審核申請
        db.rollback()
        raise HTTPException(409, "此商品已在等待審核")
    action = "resubmitted" if frm in (S.REVISION_REQUESTED, S.REVIEW_REJECTED) or rounds else "submitted"
    add_history(db, item, action, "seller", review=rv, user=seller, frm=frm, to=S.PENDING_REVIEW, comment=rv.seller_note)
    db.add(ReviewerNotification(item_id=item.id, kind="resubmission" if action == "resubmitted" else "new_submission",
                                title="賣家重新送審" if action == "resubmitted" else "新的待審核商品",
                                body=f"Listing #{item.id}「{item.title}」（第 {rv.round} 次送審）"))
    db.add(Notification(user_id=seller.id, title="已送出審核",
                        body=f"「{item.title}」（Listing #{item.id}）已送出審核。審核通過後商品才會公開，並產生入庫 QR Code。"))
    return rv


def close_pending(db: Session, item: Item, actor_role: str, user: User | None, reason: str) -> None:
    """商品在審核完成前被取消：待審核申請標記為 withdrawn。"""
    rv = pending_review(db, item.id, lock=True)
    if rv:
        rv.status = "withdrawn"
        add_history(db, item, "withdrawn", actor_role, review=rv, user=user, frm=item.status, to=S.CANCELLED,
                    comment=reason)


# ---------- 審核（只有 Reviewer） ----------

def _lock_for_decision(db: Session, item_id: int) -> tuple[Item, ProductReview]:
    item = sm.lock_item(db, item_id)  # 先鎖商品，再鎖審核紀錄（與其他動作取鎖順序一致）
    if not item:
        raise HTTPException(404, "找不到商品")
    rv = pending_review(db, item.id, lock=True)
    if item.status != S.PENDING_REVIEW or not rv:
        raise HTTPException(409, f"此商品目前不在等待審核狀態（{sm.STATUS_LABELS.get(item.status, item.status)}），"
                                 "可能已由其他審核人員處理")
    return item, rv


def _close(db: Session, rv: ProductReview, status: str, account: str, comment: str) -> None:
    res = db.execute(update(ProductReview).where(ProductReview.id == rv.id, ProductReview.status == "pending")
                     .values(status=status, reviewer_account=account, comment=comment, reviewed_at=utcnow())
                     .execution_options(synchronize_session=False))
    if res.rowcount != 1:
        raise HTTPException(409, "此申請已由其他審核人員處理")
    db.refresh(rv)


def approve(db: Session, item_id: int, account: str, comment: str = "") -> tuple[Item, ProductReview]:
    item, rv = _lock_for_decision(db, item_id)
    comment = comment.strip()[:500]
    _close(db, rv, "approved", account, comment)
    sm.transition(db, item, S.LISTED, None, "reviewer", f"review {rv.id} approved", actor_label=f"reviewer:{account}")
    item.listed_at = utcnow()
    add_history(db, item, "approved", "reviewer", review=rv, account=account, frm=S.PENDING_REVIEW, to=S.LISTED,
                comment=comment)
    tok = checkin.issue(db, item, review_id=rv.id)  # 只有核准成功後，後端才產生正式入庫 QR Code
    add_history(db, item, "qr_issued", "system", review=rv, comment=f"checkin token #{tok.id}")
    db.add(Notification(user_id=item.seller_id, title="審核通過・商品已公開",
                        body=f"「{item.title}」（Listing #{item.id}）已通過審核，現在已公開並開放買家預訂。"
                             "請到「我的上架」查看專屬入庫 QR Code，帶著商品到倉庫掃描報到。"
                             "注意：審核通過不代表已入庫，入庫並通過品管後才算完成。"))
    return item, rv


def reject(db: Session, item_id: int, account: str, reason: str) -> tuple[Item, ProductReview]:
    reason = (reason or "").strip()
    if not reason:
        raise HTTPException(400, "請填寫不同意上架的原因")
    item, rv = _lock_for_decision(db, item_id)
    _close(db, rv, "rejected", account, reason[:1000])
    sm.transition(db, item, S.REVIEW_REJECTED, None, "reviewer", f"review {rv.id} rejected: {reason}",
                  actor_label=f"reviewer:{account}")
    add_history(db, item, "rejected", "reviewer", review=rv, account=account, frm=S.PENDING_REVIEW,
                to=S.REVIEW_REJECTED, comment=reason)
    db.add(Notification(user_id=item.seller_id, title="審核未通過",
                        body=f"「{item.title}」（Listing #{item.id}）未通過上架審核。原因：{reason}。"
                             "您可以依原因修改照片或商品資料後重新送出審核，或移除此商品。"))
    return item, rv


def request_revision(db: Session, item_id: int, account: str, request: str) -> tuple[Item, ProductReview]:
    request = (request or "").strip()
    if not request:
        raise HTTPException(400, "請說明需要賣家補充或修改的內容")
    item, rv = _lock_for_decision(db, item_id)
    _close(db, rv, "revision_requested", account, request[:1000])
    sm.transition(db, item, S.REVISION_REQUESTED, None, "reviewer", f"review {rv.id} revision requested",
                  actor_label=f"reviewer:{account}")
    add_history(db, item, "revision_requested", "reviewer", review=rv, account=account, frm=S.PENDING_REVIEW,
                to=S.REVISION_REQUESTED, comment=request)
    db.add(Notification(user_id=item.seller_id, title="審核員要求補充資料",
                        body=f"「{item.title}」（Listing #{item.id}）需要修改：{request}。修改後請重新送出審核。"))
    return item, rv


# ---------- 私訊 ----------

def has_submission(db: Session, item_id: int) -> bool:
    return bool(db.scalar(select(ProductReview.id).where(ProductReview.item_id == item_id)))


def conversation(db: Session, item: Item, create: bool = False) -> ReviewConversation | None:
    conv = db.scalar(select(ReviewConversation).where(ReviewConversation.item_id == item.id))
    if not conv and create:
        conv = ReviewConversation(item_id=item.id, seller_id=item.seller_id)
        db.add(conv)
        try:
            db.flush()
        except IntegrityError:  # 另一個請求同時建立了同一個對話
            db.rollback()
            raise HTTPException(409, "請重新傳送訊息")
    return conv


def send_message(db: Session, item: Item, body: str, *, seller: User | None = None, account: str | None = None) -> ReviewMessage:
    body = (body or "").strip()
    if not body:
        raise HTTPException(400, "訊息內容不能空白")
    if len(body) > 1000:
        raise HTTPException(400, "訊息最多 1000 字")
    if not has_submission(db, item.id):
        raise HTTPException(409, "商品送出審核後才能與審核員私訊")
    conv = conversation(db, item, create=True)
    if seller:
        msg = ReviewMessage(conversation_id=conv.id, item_id=item.id, sender_role="seller", sender_user_id=seller.id,
                            body=body)
        db.add(ReviewerNotification(item_id=item.id, kind="message", title="賣家傳來新訊息",
                                    body=f"Listing #{item.id}「{item.title}」：{body[:80]}"))
    else:
        msg = ReviewMessage(conversation_id=conv.id, item_id=item.id, sender_role="reviewer", sender_account=account,
                            body=body)
        db.add(Notification(user_id=item.seller_id, title="審核員傳來新訊息",
                            body=f"關於「{item.title}」（Listing #{item.id}）：{body[:80]}"))
    db.add(msg)
    conv.last_message_at = utcnow()
    db.flush()
    return msg


def mark_read(db: Session, item_id: int, reader_role: str) -> None:
    """讀取對話時，把「對方」傳來的未讀訊息標記為已讀。"""
    other = "reviewer" if reader_role == "seller" else "seller"
    db.execute(update(ReviewMessage).where(ReviewMessage.item_id == item_id, ReviewMessage.sender_role == other,
                                           ReviewMessage.read_at.is_(None)).values(read_at=utcnow()))


def unread_count(db: Session, reader_role: str, item_id: int | None = None, seller_id: int | None = None) -> int:
    other = "reviewer" if reader_role == "seller" else "seller"
    stmt = select(func.count()).select_from(ReviewMessage).where(ReviewMessage.sender_role == other,
                                                                ReviewMessage.read_at.is_(None))
    if item_id is not None:
        stmt = stmt.where(ReviewMessage.item_id == item_id)
    if seller_id is not None:
        stmt = stmt.join(ReviewConversation, ReviewConversation.id == ReviewMessage.conversation_id) \
                   .where(ReviewConversation.seller_id == seller_id)
    return db.scalar(stmt) or 0


def messages(db: Session, item_id: int) -> list[dict]:
    rows = db.scalars(select(ReviewMessage).where(ReviewMessage.item_id == item_id).order_by(ReviewMessage.id)).all()
    return [message_out(m) for m in rows]


# ---------- 輸出 ----------

def message_out(m: ReviewMessage) -> dict:
    return {"id": m.id, "item_id": m.item_id, "sender_role": m.sender_role,
            "sender": "審核員" if m.sender_role == "reviewer" else "賣家",
            "body": m.body, "created_at": _dt(m.created_at), "read_at": _dt(m.read_at)}


def review_out(rv: ProductReview | None, with_snapshot: bool = False) -> dict | None:
    if not rv:
        return None
    d = {"id": rv.id, "round": rv.round, "status": rv.status, "status_label": REVIEW_LABELS.get(rv.status, rv.status),
         "seller_note": rv.seller_note, "comment": rv.comment, "reviewer_account": rv.reviewer_account,
         "submitted_at": _dt(rv.created_at), "reviewed_at": _dt(rv.reviewed_at)}
    if with_snapshot:
        d["snapshot"] = json.loads(rv.snapshot_json or "{}")
    return d


def history_out(h: ReviewHistory, item_title: str | None = None) -> dict:
    who = {"seller": "賣家", "reviewer": f"審核員（共用帳號 {h.actor_account}）" if h.actor_account else "審核員",
           "admin": "管理員", "system": "系統"}.get(h.actor_role, h.actor_role)
    d = {"id": h.id, "item_id": h.item_id, "review_id": h.review_id, "action": h.action,
         "action_label": ACTION_LABELS.get(h.action, h.action), "actor_role": h.actor_role, "actor": who,
         "from": h.from_status, "to": h.to_status, "comment": h.comment, "created_at": _dt(h.created_at)}
    if item_title is not None:
        d["item_title"] = item_title
    return d


def item_history(db: Session, item_id: int) -> list[dict]:
    rows = db.scalars(select(ReviewHistory).where(ReviewHistory.item_id == item_id).order_by(ReviewHistory.id)).all()
    return [history_out(h) for h in rows]


def revision_diff(db: Session, item_id: int) -> list[dict]:
    """歷史修改紀錄：每一次送審與前一次送審相比，改了哪些欄位。"""
    rows = db.scalars(select(ProductReview).where(ProductReview.item_id == item_id).order_by(ProductReview.id)).all()
    out, prev = [], None
    for rv in rows:
        snap = json.loads(rv.snapshot_json or "{}")
        changes = []
        if prev is not None:
            for key, label in SNAPSHOT_FIELDS.items():
                if snap.get(key) != prev.get(key):
                    before, after = prev.get(key), snap.get(key)
                    if key == "photos":
                        before, after = f"{len(before or [])} 張", f"{len(after or [])} 張"
                    changes.append({"field": key, "label": label, "before": before, "after": after})
        out.append({"round": rv.round, "submitted_at": _dt(rv.created_at), "status": rv.status,
                    "status_label": REVIEW_LABELS.get(rv.status, rv.status), "changes": changes})
        prev = snap
    return out
