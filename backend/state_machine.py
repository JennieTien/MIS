"""商品狀態機。

Draft → Pending Review（Submit for Review，等待人工審核）
      → Reviewer 核准 → Listed = Approved / Awaiting Check-in（公開、可預訂、產生入庫 QR Code，但尚未入庫）
      → 掃描 QR 報到（仍為 Listed，等待確認交付）→ Stored（工作人員確認放入儲位）
      → 人工品管通過 → Available → Reserved → Sold / Picked Up
審核分支：Pending Review → Revision Requested（賣家修改後重新送審 → Pending Review）
                         → Review Rejected（不同意上架，不產生 QR、不公開）
另有 Rejected（品管未通過）、Donation、Cancelled。

商品狀態與庫存狀態分開：Listed／Stored／Available 都可以被預訂，預訂後一律是 Reserved，
「是否已入庫、是否通過品管」以 warehouse_inventory（in_stock）與最新的品管紀錄判斷（見 in_stock / qc_passed），
不從 Reserved 推斷。取消預訂時依實際庫存回到 Listed／Stored／Available（見 unreserved_status）。

每個轉換都列出「誰可以做」以及「條件」，所有狀態變更都必須經過 transition()，
並寫入 AuditLog。預訂（available → reserved）在 services/reservations.py 以條件式 UPDATE
原子性地完成，但仍使用同一張表驗證與記錄。
"""
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .models import (AuditLog, Inspection, Item, ItemStatus as S, User, WarehouseCheckinRecord, WarehouseInventory,
                     utcnow)

# (from, to) -> 可執行的角色（actor 身分）
#   owner：商品賣家本人  reviewer：商品審核員（共用帳號）  staff：工作人員  admin：管理員
#   buyer：預訂該商品的買家  system：系統流程
# 注意：只有 reviewer 可以讓商品進入 Listed（Approved）；賣家、工作人員、管理員都不行。
TRANSITIONS: dict[tuple[str, str], set[str]] = {
    (S.DRAFT, S.PENDING_REVIEW): {"owner"},                 # Submit for Review
    (S.DRAFT, S.CANCELLED): {"owner", "admin"},
    (S.PENDING_REVIEW, S.LISTED): {"reviewer"},             # Approve Listing
    (S.PENDING_REVIEW, S.REVIEW_REJECTED): {"reviewer"},    # Reject Listing
    (S.PENDING_REVIEW, S.REVISION_REQUESTED): {"reviewer"},  # Request Revision
    (S.PENDING_REVIEW, S.CANCELLED): {"owner", "admin"},
    (S.REVISION_REQUESTED, S.PENDING_REVIEW): {"owner"},    # 修改後重新送審
    (S.REVISION_REQUESTED, S.CANCELLED): {"owner", "admin"},
    (S.REVIEW_REJECTED, S.PENDING_REVIEW): {"owner"},       # 審核未通過：修正照片／資料後重新送審
    (S.REVIEW_REJECTED, S.CANCELLED): {"owner", "admin"},
    (S.LISTED, S.DRAFT): {"owner"},             # 尚未報到前可撤回修改
    (S.LISTED, S.CANCELLED): {"owner", "admin"},
    (S.LISTED, S.STORED): {"staff"},            # 掃描報到後，工作人員確認放入儲位
    (S.STORED, S.AVAILABLE): {"staff", "admin"},  # 人工品管通過
    (S.STORED, S.REJECTED): {"staff"},           # 人工品管未通過
    (S.STORED, S.CANCELLED): {"admin"},
    (S.AVAILABLE, S.STORED): {"admin"},
    (S.LISTED, S.RESERVED): {"buyer"},           # 審核通過即可線上預訂（尚未入庫）
    (S.STORED, S.RESERVED): {"buyer"},           # 已入庫、品管中也可以預訂
    (S.AVAILABLE, S.RESERVED): {"buyer", "staff"},  # 現場現貨只限已入庫且通過品管
    (S.AVAILABLE, S.CANCELLED): {"admin"},
    # 取消預訂／未取貨：依實際庫存回到原本的狀態（unreserved_status）
    (S.RESERVED, S.LISTED): {"buyer", "staff", "admin", "system"},
    (S.RESERVED, S.STORED): {"buyer", "staff", "admin", "system"},
    (S.RESERVED, S.AVAILABLE): {"buyer", "staff", "admin", "system"},
    (S.RESERVED, S.REJECTED): {"staff"},         # 已預訂、入庫後品管未通過（預訂會先被取消並退款）
    (S.RESERVED, S.SOLD): {"buyer"},
    (S.RESERVED, S.PICKED_UP): {"buyer"},
    (S.REJECTED, S.DONATION): {"owner", "staff", "admin"},
    (S.REJECTED, S.CANCELLED): {"owner", "admin"},
}

STATUS_LABELS = {
    S.DRAFT: "草稿", S.PENDING_REVIEW: "等待審核", S.REVISION_REQUESTED: "需要修改", S.REVIEW_REJECTED: "審核未通過",
    S.LISTED: "審核通過・等待入庫", S.STORED: "已入庫・待品管", S.AVAILABLE: "可預訂",
    S.RESERVED: "已預訂", S.SOLD: "已售出", S.PICKED_UP: "已取貨", S.REJECTED: "品管未通過",
    S.DONATION: "轉捐贈／回收", S.CANCELLED: "已取消",
}


def lock_item(db: Session, item_id: int) -> Item | None:
    """鎖定商品列並重新讀取最新狀態（PostgreSQL：SELECT ... FOR NO KEY UPDATE；SQLite 由 BEGIN IMMEDIATE 序列化）。
    用 NO KEY UPDATE 而不是 FOR UPDATE：同樣讓改狀態的請求排隊，但不會擋住其他資料表以外鍵參照這件商品
    （例如同時寫入失敗的掃描紀錄），避免互相死結。
    會改變商品狀態的動作都先鎖商品，再鎖入庫 QR／報到紀錄或訂單，取鎖順序一致，避免兩個請求同時成功或互相死結。"""
    return db.scalar(select(Item).where(Item.id == item_id).with_for_update(key_share=True).execution_options(populate_existing=True))


def allowed_targets(item: Item, actor_role: str) -> list[str]:
    return [to for (frm, to), roles in TRANSITIONS.items() if frm == item.status and actor_role in roles]


def _arrived(db: Session, item: Item):
    return db.scalar(select(WarehouseCheckinRecord).where(WarehouseCheckinRecord.item_id == item.id,
                                                          WarehouseCheckinRecord.status == "arrived"))


def in_stock(db: Session, item: Item) -> bool:
    """商品是否實際在倉庫中（工作人員已確認放入儲位、尚未出庫）。與商品狀態分開判斷。"""
    return bool(db.scalar(select(WarehouseInventory.id).where(WarehouseInventory.item_id == item.id,
                                                              WarehouseInventory.status == "in_stock")))


def qc_passed(db: Session, item: Item) -> bool:
    """在倉庫中，且最新一次人工品管結果為通過。"""
    if not in_stock(db, item):
        return False
    ins = db.scalar(select(Inspection).where(Inspection.item_id == item.id).order_by(Inspection.id.desc()))
    return bool(ins and ins.result == "pass")


def unreserved_status(db: Session, item: Item) -> str:
    """取消預訂後商品應回到的狀態：尚未入庫 → Listed；已入庫待品管 → Stored；已通過品管 → Available。"""
    if not in_stock(db, item):
        return S.LISTED
    return S.AVAILABLE if qc_passed(db, item) else S.STORED


STOCK_LABELS = {"not_received": "尚未入庫", "arrived": "已報到・待確認交付", "stored_pending_qc": "已入庫・待品管",
                "in_stock": "已入庫・品管通過", "released": "已出庫", "none": "—"}


def stock_state(db: Session, item: Item) -> str:
    """給畫面顯示的庫存狀態（與商品狀態分開）：
    not_received（尚未入庫）、arrived（已報到待確認交付）、stored_pending_qc（已入庫待品管）、
    in_stock（已入庫且通過品管）、released（已出庫）、none（不適用，例如草稿或審核中）。"""
    if in_stock(db, item):
        return "in_stock" if qc_passed(db, item) else "stored_pending_qc"
    if item.status in (S.LISTED, S.RESERVED):
        return "arrived" if _arrived(db, item) else "not_received"
    if db.scalar(select(WarehouseInventory.id).where(WarehouseInventory.item_id == item.id)):
        return "released"
    return "none"


def publish_missing(item: Item) -> list[str]:
    """Submit for Review 的必填欄位。"""
    missing = []
    if not item.title.strip():
        missing.append("商品名稱")
    if not item.category_id:
        missing.append("商品類別")
    if not any(p.kind == "photo" for p in item.photos):
        missing.append("至少一張商品照片")
    if not item.description.strip() or not item.description_confirmed:
        missing.append("已確認的商品描述")
    if item.listing_type == "sell" and item.price <= 0:
        missing.append("售價")
    if not item.usage_period:
        missing.append("使用時間")
    if not (item.measurement_method and item.measurement_status == "completed"
            and item.length_cm and item.width_cm and item.height_cm):
        missing.append("商品尺寸（選擇手動輸入或手機 AR 測量，並完成長、寬、高）")
    if item.seller_condition is None:
        missing.append("外觀狀況")
    if not item.function_status:
        missing.append("功能測試狀態")
    return missing


def _check_conditions(db: Session, item: Item, to: str) -> None:
    if to == S.PENDING_REVIEW:
        missing = publish_missing(item)
        if missing:
            raise HTTPException(400, "尚未完成：" + "、".join(missing))
    if to == S.LISTED and item.status == S.PENDING_REVIEW:
        missing = publish_missing(item)  # 核准時再確認一次資料完整
        if missing:
            raise HTTPException(409, "商品資料不完整，無法核准：" + "、".join(missing))

    if item.status == S.RESERVED and to in (S.LISTED, S.STORED, S.AVAILABLE) and to != unreserved_status(db, item):
        raise HTTPException(409, "取消預訂後的狀態與實際庫存不符")

    if item.status == S.LISTED and to in (S.DRAFT, S.CANCELLED) and _arrived(db, item):
        raise HTTPException(409, "商品已在倉庫報到，請聯絡工作人員處理")

    if to == S.STORED and item.status == S.LISTED:
        if not _arrived(db, item):
            raise HTTPException(400, "必須先掃描入庫 QR Code 完成報到")
        if not item.storage_slot_id:
            raise HTTPException(400, "必須先分配倉庫儲位")

    if to == S.AVAILABLE and item.status in (S.STORED, S.RESERVED):
        ins = db.scalar(select(Inspection).where(Inspection.item_id == item.id).order_by(Inspection.id.desc()))
        if not ins or ins.result != "pass":
            raise HTTPException(400, "必須先通過人工品管")
        if not item.storage_slot_id:
            raise HTTPException(400, "商品尚未分配儲位")


def transition(db: Session, item: Item, to: str, actor: User | None, actor_role: str, detail: str = "",
               actor_label: str = "") -> None:
    key = (item.status, to)
    if key not in TRANSITIONS:
        raise HTTPException(409, f"不允許的狀態轉換：{STATUS_LABELS.get(item.status, item.status)} → {STATUS_LABELS.get(to, to)}")
    if actor_role not in TRANSITIONS[key]:
        raise HTTPException(403, "沒有權限執行此狀態轉換")
    _check_conditions(db, item, to)
    log(db, actor, "status_change", item.id, item.status, to, detail, actor_label=actor_label)
    if item.status in S.IN_WAREHOUSE and to not in S.IN_WAREHOUSE:
        # 商品離開倉庫（售出／取貨、品管未通過移出、取消）：庫存紀錄標記 released，保留歷史
        db.execute(update(WarehouseInventory).where(WarehouseInventory.item_id == item.id,
                                                    WarehouseInventory.status == "in_stock")
                   .values(status="released", released_at=utcnow(), release_reason=to))
    item.status = to


def log(db: Session, actor: User | None, action: str, item_id=None, frm=None, to=None, detail: str = "",
        actor_label: str = "") -> None:
    db.add(AuditLog(actor_id=actor.id if actor else None, actor_label=actor_label, action=action, item_id=item_id,
                    from_status=frm, to_status=to, detail=detail))
