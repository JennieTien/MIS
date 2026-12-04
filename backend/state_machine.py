"""商品狀態機。

Draft → Pending Inspection → Stored → Available → Reserved → Sold / Picked Up
另有 Rejected、Donation、Cancelled。

每個轉換都列出「誰可以做」以及「條件」，所有狀態變更都必須經過 transition()，
並寫入 AuditLog。預訂（available → reserved）在 services/reservations.py 以條件式 UPDATE
原子性地完成，但仍使用同一張表驗證與記錄。
"""
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import AuditLog, DropoffAppointment, Inspection, Item, ItemStatus as S, User

# (from, to) -> 可執行的角色（actor 身分）
#   owner：商品賣家本人  staff：工作人員  admin：管理員  buyer：預訂該商品的買家  system：系統流程
TRANSITIONS: dict[tuple[str, str], set[str]] = {
    (S.DRAFT, S.PENDING): {"owner"},
    (S.DRAFT, S.CANCELLED): {"owner", "admin"},
    (S.PENDING, S.DRAFT): {"owner"},
    (S.PENDING, S.CANCELLED): {"owner", "admin"},
    (S.PENDING, S.STORED): {"staff"},
    (S.PENDING, S.REJECTED): {"staff"},
    (S.STORED, S.AVAILABLE): {"staff", "admin"},
    (S.STORED, S.CANCELLED): {"admin"},
    (S.AVAILABLE, S.STORED): {"admin"},
    (S.AVAILABLE, S.RESERVED): {"buyer", "staff"},
    (S.AVAILABLE, S.CANCELLED): {"admin"},
    (S.RESERVED, S.AVAILABLE): {"buyer", "staff", "admin", "system"},
    (S.RESERVED, S.SOLD): {"buyer"},
    (S.RESERVED, S.PICKED_UP): {"buyer"},
    (S.REJECTED, S.DONATION): {"owner", "staff", "admin"},
    (S.REJECTED, S.CANCELLED): {"owner", "admin"},
}

STATUS_LABELS = {
    S.DRAFT: "草稿", S.PENDING: "待入庫品管", S.STORED: "已入庫", S.AVAILABLE: "可預訂",
    S.RESERVED: "已預訂", S.SOLD: "已售出", S.PICKED_UP: "已取貨", S.REJECTED: "品管未通過",
    S.DONATION: "轉捐贈／回收", S.CANCELLED: "已取消",
}


def lock_item(db: Session, item_id: int) -> Item | None:
    """鎖定商品列並重新讀取最新狀態（PostgreSQL：SELECT ... FOR UPDATE；SQLite 由 BEGIN IMMEDIATE 序列化）。
    會改變商品狀態的動作都先鎖商品，再鎖入庫預約，取鎖順序一致，避免兩個請求同時成功或互相死結。"""
    return db.scalar(select(Item).where(Item.id == item_id).with_for_update().execution_options(populate_existing=True))


def allowed_targets(item: Item, actor_role: str) -> list[str]:
    return [to for (frm, to), roles in TRANSITIONS.items() if frm == item.status and actor_role in roles]


def _check_conditions(db: Session, item: Item, to: str) -> None:
    if to == S.PENDING:
        missing = []
        if not item.title.strip():
            missing.append("商品名稱")
        if not item.category_id:
            missing.append("商品類別")
        if not any(p.kind == "photo" for p in item.photos):
            missing.append("至少一張商品照片")
        if item.listing_type == "sell" and item.price <= 0:
            missing.append("售價")
        if not item.description.strip() or not item.description_confirmed:
            missing.append("已確認的商品描述")
        if item.seller_condition is None:
            missing.append("外觀新舊程度")
        if missing:
            raise HTTPException(400, "尚未完成：" + "、".join(missing))

    if to == S.DRAFT and item.status == S.PENDING:
        checked = db.scalar(select(DropoffAppointment).where(
            DropoffAppointment.item_id == item.id, DropoffAppointment.status == "checked_in"))
        if checked:
            raise HTTPException(400, "商品已入庫報到，無法退回草稿")

    if to == S.STORED:
        ins = db.scalar(select(Inspection).where(Inspection.item_id == item.id).order_by(Inspection.id.desc()))
        if not ins or ins.result != "pass":
            raise HTTPException(400, "必須先通過人工品管")
        if not item.storage_slot_id:
            raise HTTPException(400, "必須先分配倉庫儲位")
        checked = db.scalar(select(DropoffAppointment).where(
            DropoffAppointment.item_id == item.id, DropoffAppointment.status == "checked_in"))
        if not checked:
            raise HTTPException(400, "必須先掃描入庫 QR Code 完成報到")

    if to == S.AVAILABLE and item.status == S.STORED:
        if not item.storage_slot_id:
            raise HTTPException(400, "商品尚未分配儲位")


def transition(db: Session, item: Item, to: str, actor: User | None, actor_role: str, detail: str = "") -> None:
    key = (item.status, to)
    if key not in TRANSITIONS:
        raise HTTPException(409, f"不允許的狀態轉換：{STATUS_LABELS.get(item.status, item.status)} → {STATUS_LABELS.get(to, to)}")
    if actor_role not in TRANSITIONS[key]:
        raise HTTPException(403, "沒有權限執行此狀態轉換")
    _check_conditions(db, item, to)
    log(db, actor, "status_change", item.id, item.status, to, detail)
    item.status = to


def log(db: Session, actor: User | None, action: str, item_id=None, frm=None, to=None, detail: str = "") -> None:
    db.add(AuditLog(actor_id=actor.id if actor else None, action=action, item_id=item_id,
                    from_status=frm, to_status=to, detail=detail))
