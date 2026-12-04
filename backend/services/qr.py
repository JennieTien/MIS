"""QR Code 憑證：由後端產生隨機 token，存在資料庫；核銷時由後端驗證，且每張只能使用一次。

QR 內容格式：DX1:<用途>:<預約或訂單 ID>:<商品 ID>:<使用者 ID>:<隨機 token>
只包含編號與隨機 token，不含姓名、信箱等個人資料。後端以 token 查詢，並核對其餘編號是否一致；
只有 token 本身無法偽造，編號只是方便工作人員核對。舊格式 DX1:<用途>:<token> 仍可使用。
"""
import base64
import io
import secrets

import qrcode
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..models import QRToken, User, utcnow

PREFIX = "DX1"


def issue(db: Session, purpose: str, ref_id: int, user_id: int) -> QRToken:
    tok = QRToken(token=secrets.token_urlsafe(18), purpose=purpose, ref_id=ref_id, user_id=user_id)
    db.add(tok)
    db.flush()
    return tok


def revoke_for(db: Session, purpose: str, ref_id: int) -> None:
    db.execute(update(QRToken).where(QRToken.purpose == purpose, QRToken.ref_id == ref_id,
                                     QRToken.status == "active").values(status="revoked"))


def payload(tok: QRToken, item_id: int | None = None) -> str:
    if item_id is None:
        return f"{PREFIX}:{tok.purpose}:{tok.token}"
    return f"{PREFIX}:{tok.purpose}:{tok.ref_id}:{item_id}:{tok.user_id}:{tok.token}"


def parse(code: str) -> tuple[str, dict]:
    """回傳 (token, QR 上標示的編號)。也接受舊格式與直接輸入 token。"""
    code = (code or "").strip()
    parts = code.split(":")
    if len(parts) == 6 and parts[0] == PREFIX:
        try:
            claims = {"purpose": parts[1], "ref_id": int(parts[2]), "item_id": int(parts[3]), "user_id": int(parts[4])}
        except ValueError:
            raise HTTPException(400, "QR Code 格式錯誤")
        return parts[5], claims
    if len(parts) == 3 and parts[0] == PREFIX:
        return parts[2], {"purpose": parts[1]}
    return code, {}


def _item_id(db: Session, tok: QRToken) -> int | None:
    from ..models import DropoffAppointment, Reservation
    model = DropoffAppointment if tok.purpose == "dropoff" else Reservation
    return db.scalar(select(model.item_id).where(model.id == tok.ref_id))


def lookup(db: Session, code: str) -> QRToken:
    token, claims = parse(code)
    tok = db.scalar(select(QRToken).where(QRToken.token == token))
    if not tok:
        raise HTTPException(404, "無效的 QR Code")
    # QR 上的編號必須和資料庫紀錄一致，避免被竄改或拼湊
    expected = {"purpose": tok.purpose, "ref_id": tok.ref_id, "user_id": tok.user_id}
    if "item_id" in claims:
        expected["item_id"] = _item_id(db, tok)
    if any(claims[k] != v for k, v in expected.items() if k in claims):
        raise HTTPException(400, "QR Code 內容與系統紀錄不符")
    return tok


def verify_for(db: Session, code: str, purpose: str, ref_id: int) -> QRToken:
    """只驗證（不核銷）：QR 必須有效，且屬於這一筆資料。"""
    tok = lookup(db, code)
    if tok.purpose != purpose or tok.ref_id != ref_id:
        raise HTTPException(400, "QR Code 與此筆資料不符")
    return tok


def consume(db: Session, code: str, purpose: str, ref_id: int, staff: User) -> QRToken:
    """原子性核銷：只有 active 狀態且用途、對象相符時才能核銷成功。"""
    tok = verify_for(db, code, purpose, ref_id)
    res = db.execute(update(QRToken).where(QRToken.id == tok.id, QRToken.status == "active")
                     .values(status="used", used_at=utcnow(), used_by=staff.id))
    if res.rowcount != 1:
        raise HTTPException(409, "此 QR Code 已使用或已失效")
    db.refresh(tok)
    return tok


def png_data_url(tok: QRToken, item_id: int | None = None) -> str:
    img = qrcode.make(payload(tok, item_id), box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def out(tok: QRToken | None, item_id: int | None = None) -> dict | None:
    if not tok:
        return None
    return {"code": payload(tok, item_id), "status": tok.status,
            "image": png_data_url(tok, item_id) if tok.status == "active" else None,
            "used_at": tok.used_at.isoformat() if tok.used_at else None}


def active_for(db: Session, purpose: str, ref_id: int) -> QRToken | None:
    return db.scalar(select(QRToken).where(QRToken.purpose == purpose, QRToken.ref_id == ref_id)
                     .order_by(QRToken.id.desc()))
