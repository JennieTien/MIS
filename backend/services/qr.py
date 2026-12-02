"""QR Code 憑證：由後端產生隨機 token，存在資料庫；核銷時由後端驗證，且每張只能使用一次。"""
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


def payload(tok: QRToken) -> str:
    return f"{PREFIX}:{tok.purpose}:{tok.token}"


def parse(code: str) -> str:
    code = (code or "").strip()
    parts = code.split(":")
    if len(parts) == 3 and parts[0] == PREFIX:
        return parts[2]
    return code  # 也接受直接輸入 token


def lookup(db: Session, code: str) -> QRToken:
    tok = db.scalar(select(QRToken).where(QRToken.token == parse(code)))
    if not tok:
        raise HTTPException(404, "無效的 QR Code")
    return tok


def consume(db: Session, code: str, purpose: str, ref_id: int, staff: User) -> QRToken:
    """原子性核銷：只有 active 狀態且用途、對象相符時才能核銷成功。"""
    tok = lookup(db, code)
    if tok.purpose != purpose or tok.ref_id != ref_id:
        raise HTTPException(400, "QR Code 與此筆資料不符")
    res = db.execute(update(QRToken).where(QRToken.id == tok.id, QRToken.status == "active")
                     .values(status="used", used_at=utcnow(), used_by=staff.id))
    if res.rowcount != 1:
        raise HTTPException(409, "此 QR Code 已使用或已失效")
    db.refresh(tok)
    return tok


def png_data_url(tok: QRToken) -> str:
    img = qrcode.make(payload(tok), box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def out(tok: QRToken | None) -> dict | None:
    if not tok:
        return None
    return {"code": payload(tok), "status": tok.status, "image": png_data_url(tok) if tok.status == "active" else None,
            "used_at": tok.used_at.isoformat() if tok.used_at else None}


def active_for(db: Session, purpose: str, ref_id: int) -> QRToken | None:
    return db.scalar(select(QRToken).where(QRToken.purpose == purpose, QRToken.ref_id == ref_id)
                     .order_by(QRToken.id.desc()))
