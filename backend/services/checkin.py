"""QR Code 入庫報到。

流程：Submit for Review → Reviewer 核准（商品 Listed = Approved / Awaiting Check-in）→ 後端產生入庫 QR Code
     → 賣家帶商品到倉庫 → 掃描 QR Code 報到
     → 驗證成功：寫入報到紀錄（arrived）、閘門開啟（Gate Access Service）
     → 工作人員確認商品已實際放入儲位：建立庫存紀錄、商品變成 Stored
     → 人工品管通過：Available；未通過：Rejected
審核通過後商品就可以被預訂，因此「已預訂（Reserved）但尚未入庫」的商品也可以掃描報到、確認入庫與品管，
此時商品狀態維持 Reserved，入庫與品管結果記錄在庫存紀錄與品管紀錄（商品狀態與庫存狀態分開）。

掃描成功「不等於」已入庫：只代表賣家帶著商品到場報到。必須由工作人員（或之後的儲位感應設備）
確認交付後，商品才正式標記為 Stored。工作人員也可以取消報到（例如賣家沒有實際交付），
此時商品維持 Listed，並自動發給賣家一張新的 QR Code。

防止重複報到：
1. 先鎖定商品列、再鎖定 token 列（與其他會改變商品狀態的動作取鎖順序一致）；
2. 以條件式 UPDATE（status = 'active' 才改成 used）核銷 token；
3. warehouse_checkin_records.token_id 為 UNIQUE、且每件商品只能有一筆 arrived 紀錄（部分唯一索引）。
驗證失敗時整個交易回滾（商品狀態不變），另以新的交易寫入失敗的掃描紀錄。
"""
import base64
import io
import secrets

import qrcode
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import state_machine as sm
from ..models import (CheckinToken, GateAccessLog, Item, ItemStatus as S, Notification, Reservation, ResStatus, StorageSlot, User,
                      WarehouseCheckinRecord, WarehouseInventory, utcnow)
from . import gate
from ..storage import get_storage

PREFIX = "DX1:checkin:"


# ---------- QR Code ----------

def awaiting_checkin(db: Session, item: Item) -> bool:
    """審核已通過、尚未實際入庫的商品（Listed，或已被預訂但還沒入庫的 Reserved）。"""
    return item.status == S.LISTED or (item.status == S.RESERVED and not sm.in_stock(db, item))


def issue(db: Session, item: Item, review_id: int | None = None) -> CheckinToken:
    """發一張新的入庫 QR Code（同一件商品舊的有效 QR 會先作廢）。
    只有審核通過（Listed）或已預訂但尚未入庫的商品可以有 QR Code；送審中、要求補件、審核未通過的商品一律拒絕。"""
    if not awaiting_checkin(db, item):
        raise HTTPException(409, "商品尚未通過審核或已入庫，不能產生入庫 QR Code")
    if review_id is None:  # 重新發 QR（例如報到被取消）時沿用核准該次上架的審核紀錄
        prev = latest(db, item.id)
        review_id = prev.review_id if prev else None
    revoke(db, item.id)
    tok = CheckinToken(token=secrets.token_urlsafe(24), item_id=item.id, seller_id=item.seller_id, review_id=review_id)
    db.add(tok)
    db.flush()
    return tok


def revoke(db: Session, item_id: int) -> None:
    db.execute(update(CheckinToken).where(CheckinToken.item_id == item_id, CheckinToken.status == "active")
               .values(status="revoked", revoked_at=utcnow()))


def latest(db: Session, item_id: int) -> CheckinToken | None:
    return db.scalar(select(CheckinToken).where(CheckinToken.item_id == item_id).order_by(CheckinToken.id.desc()))


def payload(tok: CheckinToken) -> str:
    return PREFIX + tok.token  # 只有隨機 token，不含商品、賣家或任何個人資料


def parse(code: str) -> str | None:
    code = (code or "").strip()
    if code.startswith(PREFIX):
        code = code[len(PREFIX):]
    elif ":" in code:
        return None
    if not (16 <= len(code) <= 64) or not all(c.isalnum() or c in "-_" for c in code):
        return None
    return code


def qr_out(tok: CheckinToken | None) -> dict | None:
    if not tok:
        return None
    d = {"code": payload(tok) if tok.status == "active" else None, "status": tok.status,
         "image": None, "created_at": _dt(tok.created_at), "used_at": _dt(tok.used_at)}
    if tok.status == "active":
        img = qrcode.make(payload(tok), box_size=8, border=2)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        d["image"] = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    return d


def _dt(v):
    return v.isoformat() if v else None


# ---------- 掃描報到 ----------

class ScanDenied(Exception):
    def __init__(self, status: int, reason: str, token_id=None, item_id=None, seller_id=None):
        self.status, self.reason = status, reason
        self.token_id, self.item_id, self.seller_id = token_id, item_id, seller_id


def _validate_and_record(db: Session, code: str, actor: User, gate_id: str) -> tuple[WarehouseCheckinRecord, Item]:
    token = parse(code)
    if not token:
        raise ScanDenied(400, "QR Code 格式錯誤，這不是 NCCU Dorm Market 的入庫 QR Code")
    found = db.scalar(select(CheckinToken).where(CheckinToken.token == token))
    if not found:
        raise ScanDenied(404, "無效的 QR Code")
    ids = {"token_id": found.id, "item_id": found.item_id, "seller_id": found.seller_id}
    item = sm.lock_item(db, found.item_id)  # 先鎖商品，再鎖 token
    tok = db.scalar(select(CheckinToken).where(CheckinToken.id == found.id).with_for_update(key_share=True)
                    .execution_options(populate_existing=True))
    if tok.status == "used":
        raise ScanDenied(409, "此 QR Code 已使用過，不能重複報到", **ids)
    if tok.status != "active":
        raise ScanDenied(409, "此 QR Code 已失效，請賣家開啟「我的刊登」使用最新的 QR Code", **ids)
    if not item or item.seller_id != tok.seller_id:
        raise ScanDenied(400, "QR Code 與商品賣家不符", **ids)
    if sm.in_stock(db, item):
        raise ScanDenied(409, "此商品已入庫", **ids)
    if not awaiting_checkin(db, item):
        raise ScanDenied(409, f"商品目前狀態為「{sm.STATUS_LABELS.get(item.status, item.status)}」，無法入庫報到", **ids)
    if db.scalar(select(WarehouseCheckinRecord.id).where(WarehouseCheckinRecord.item_id == item.id,
                                                         WarehouseCheckinRecord.status == "arrived")):
        raise ScanDenied(409, "此商品已報到，等待工作人員確認放入儲位", **ids)

    res = db.execute(update(CheckinToken).where(CheckinToken.id == tok.id, CheckinToken.status == "active")
                     .values(status="used", used_at=utcnow()))
    if res.rowcount != 1:
        raise ScanDenied(409, "此 QR Code 已使用過，不能重複報到", **ids)
    rec = WarehouseCheckinRecord(item_id=item.id, seller_id=item.seller_id, token_id=tok.id, gate_id=gate_id,
                                 scanned_by=actor.id)
    db.add(rec)
    db.flush()
    sm.log(db, actor, "checkin_scanned", item.id, detail=f"checkin record {rec.id} at gate {gate_id}")
    db.add(Notification(user_id=item.seller_id, title="已完成入庫報到",
                        body=f"「{item.title}」已在倉庫報到，工作人員確認放入儲位後即完成入庫。"))
    return rec, item


def scan(db: Session, code: str, actor: User, gate_id: str | None = None) -> dict:
    """驗證入庫 QR Code。成功：寫入報到紀錄後才要求閘門開啟；失敗：商品狀態不變、閘門不開，只記錄掃描結果。"""
    gate_id = gate_id or gate.gate_id()
    controller = gate.get_controller()
    try:
        rec, item = _validate_and_record(db, code, actor, gate_id)
        log = GateAccessLog(gate_id=gate_id, result="granted", reason="驗證成功", token_id=rec.token_id,
                            item_id=item.id, seller_id=item.seller_id, checkin_record_id=rec.id,
                            controller=controller.name, opened=False, scanned_by=actor.id)
        db.add(log)
        db.commit()
    except ScanDenied as e:
        db.rollback()
        _log_denied(db, gate_id, controller.name, actor, e.reason, e.token_id, e.item_id, e.seller_id)
        raise HTTPException(e.status, e.reason)
    except IntegrityError:  # 另一個請求同時用同一張 QR 報到成功
        db.rollback()
        _log_denied(db, gate_id, controller.name, actor, "此 QR Code 已使用過，不能重複報到")
        raise HTTPException(409, "此 QR Code 已使用過，不能重複報到")

    # 報到紀錄已寫入資料庫，才要求閘門開啟
    result = controller.open(gate_id)
    log.opened = result.opened
    if not result.opened:
        log.reason = f"驗證成功；{result.message}"
    db.commit()
    return {"ok": True, "record": record_out(db, rec),
            "gate": {"opened": result.opened, "message": result.message, "controller": controller.name,
                     "is_mock": controller.is_mock, "gate_id": gate_id, "log_id": log.id}}


def _log_denied(db, gate_id, controller, actor, reason, token_id=None, item_id=None, seller_id=None):
    db.add(GateAccessLog(gate_id=gate_id, result="denied", reason=reason, token_id=token_id, item_id=item_id,
                         seller_id=seller_id, controller=controller, opened=False, scanned_by=actor.id))
    db.commit()


# ---------- 工作人員確認交付 ----------

def _lock_record(db: Session, record_id: int) -> tuple[WarehouseCheckinRecord, Item]:
    rec = db.get(WarehouseCheckinRecord, record_id)
    if not rec:
        raise HTTPException(404, "找不到報到紀錄")
    item = sm.lock_item(db, rec.item_id)  # 先商品、再報到紀錄
    rec = db.scalar(select(WarehouseCheckinRecord).where(WarehouseCheckinRecord.id == record_id).with_for_update(key_share=True)
                    .execution_options(populate_existing=True))
    if rec.status != "arrived":
        raise HTTPException(409, "此報到紀錄已處理")
    return rec, item


def confirm(db: Session, record_id: int, slot_id: int, staff: User) -> WarehouseCheckinRecord:
    """工作人員確認商品已實際放入儲位：建立庫存紀錄，商品 Listed → Stored（等待人工品管）。
    已被預訂（Reserved）但尚未入庫的商品：維持 Reserved，只建立庫存紀錄（庫存狀態變成已入庫、待品管）。"""
    rec, item = _lock_record(db, record_id)
    if not awaiting_checkin(db, item):
        raise HTTPException(409, f"商品目前狀態為「{sm.STATUS_LABELS.get(item.status, item.status)}」，無法確認入庫")
    slot = db.scalar(select(StorageSlot).where(StorageSlot.id == slot_id).with_for_update())
    if not slot or not slot.active:
        raise HTTPException(400, "儲位不存在或已停用")
    if db.scalar(select(Item.id).where(Item.storage_slot_id == slot.id, Item.status.in_(list(S.IN_WAREHOUSE)),
                                       Item.id != item.id)):
        raise HTTPException(409, f"儲位 {slot.code} 已有商品")
    item.storage_slot_id = slot.id
    item.stored_at = utcnow()
    reserved = item.status == S.RESERVED
    if reserved:
        sm.log(db, staff, "checkin_confirmed", item.id, detail=f"checkin record {rec.id} confirmed at {slot.code} (reserved)")
    else:
        sm.transition(db, item, S.STORED, staff, "staff", f"checkin record {rec.id} confirmed at {slot.code}")
    rec.status, rec.confirmed_at, rec.confirmed_by, rec.storage_slot_id = "confirmed", utcnow(), staff.id, slot.id
    db.add(WarehouseInventory(item_id=item.id, seller_id=item.seller_id, checkin_record_id=rec.id,
                              storage_slot_id=slot.id, stored_at=item.stored_at, stored_by=staff.id))
    db.add(Notification(user_id=item.seller_id, title="商品已入庫",
                        body=f"「{item.title}」已放入倉庫儲位，接下來由工作人員進行人工品管。"))
    if reserved:
        r = db.scalar(select(Reservation).where(Reservation.item_id == item.id, Reservation.status.in_(ResStatus.OPEN)))
        if r:
            db.add(Notification(user_id=r.buyer_id, title="預訂的商品已入庫",
                                body=f"您預訂的「{item.title}」已送到倉庫，工作人員品管通過後即可在 Open Day 取貨。"))
    db.flush()
    return rec


def cancel_arrival(db: Session, record_id: int, staff: User, reason: str) -> WarehouseCheckinRecord:
    """報到後沒有實際交付（或交付的不是這件商品）：取消報到，商品維持 Listed，並發新的 QR Code。"""
    rec, item = _lock_record(db, record_id)
    rec.status, rec.note = "cancelled", reason[:200]
    sm.log(db, staff, "checkin_cancelled", item.id, detail=f"checkin record {rec.id}: {reason}")
    if awaiting_checkin(db, item):
        issue(db, item)
        db.add(Notification(user_id=item.seller_id, title="入庫報到已取消",
                            body=f"「{item.title}」的入庫報到已由工作人員取消（{reason}）。"
                                 "商品仍為審核通過、尚未入庫，請使用「我的上架」中的新 QR Code 重新報到。"))
    db.flush()
    return rec


# ---------- 庫存紀錄 ----------

def move_inventory(db: Session, item: Item, slot_id: int) -> None:
    db.execute(update(WarehouseInventory).where(WarehouseInventory.item_id == item.id,
                                                WarehouseInventory.status == "in_stock")
               .values(storage_slot_id=slot_id))


# ---------- 輸出 ----------

def record_out(db: Session, rec: WarehouseCheckinRecord, with_item: bool = True) -> dict:
    d = {"id": rec.id, "item_id": rec.item_id, "status": rec.status, "gate_id": rec.gate_id,
         "scanned_at": _dt(rec.scanned_at), "confirmed_at": _dt(rec.confirmed_at), "note": rec.note,
         "storage_slot": {"id": rec.storage_slot.id, "code": rec.storage_slot.code, "zone": rec.storage_slot.zone}
         if rec.storage_slot else None}
    if with_item:
        it = rec.item
        cover = next((get_storage().public_url(p.path) for p in it.photos if p.kind == "photo"), None)
        d["item"] = {"id": it.id, "title": it.title, "status": it.status,
                     "status_label": sm.STATUS_LABELS.get(it.status, it.status), "cover": cover,
                     "seller": it.seller.name or it.seller.email.split("@")[0],
                     "dims": {"length": it.length_cm, "width": it.width_cm, "height": it.height_cm},
                     "category": it.category.name if it.category else None}
    return d


def history(db: Session, item_id: int) -> list[dict]:
    rows = db.scalars(select(WarehouseCheckinRecord).where(WarehouseCheckinRecord.item_id == item_id)
                      .order_by(WarehouseCheckinRecord.id.desc())).all()
    return [record_out(db, r, with_item=False) for r in rows]
