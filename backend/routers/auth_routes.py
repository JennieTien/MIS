import logging
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..auth import (codes_equal, get_current_user, hash_secret, is_allowed_email, issue_token, new_code,
                    normalize_email, user_out)
from ..config import ALLOWED_EMAIL_DOMAIN, BOOTSTRAP_ADMINS, CODE_TTL, DEV_MODE, TOKEN_TTL
from ..database import get_db
from ..models import AuthToken, EmailCode, User, utcnow
from ..services import mailer

router = APIRouter(prefix="/api/auth", tags=["auth"])
log = logging.getLogger("nccu_dorm_market.auth")


class CodeRequest(BaseModel):
    email: str


class VerifyRequest(BaseModel):
    email: str
    code: str


class ProfileUpdate(BaseModel):
    name: Optional[str] = None
    dorm_area: Optional[str] = None


@router.post("/request-code")
def request_code(body: CodeRequest, db: Session = Depends(get_db)):
    email = normalize_email(body.email)
    if not is_allowed_email(email):
        raise HTTPException(400, f"請使用政大信箱（@{ALLOWED_EMAIL_DOMAIN}）登入")
    user = db.scalar(select(User).where(User.email == email))
    if user and not user.is_active:
        raise HTTPException(403, "此帳號已停用，請聯絡管理員")
    recent = db.scalar(select(EmailCode).where(EmailCode.email == email).order_by(EmailCode.id.desc()))
    if recent and (utcnow() - recent.created_at).total_seconds() < 30:
        raise HTTPException(429, "請稍候 30 秒再重新寄送")
    db.execute(update(EmailCode).where(EmailCode.email == email, EmailCode.used == False).values(used=True))  # noqa: E712
    code = new_code()
    email_code = EmailCode(email=email, code_hash=hash_secret(code), expires_at=utcnow() + CODE_TTL)
    db.add(email_code)
    db.commit()
    try:
        channel = mailer.send_login_code(email, code, allow_dev_log=DEV_MODE)
    except mailer.MailDeliveryError as exc:
        db.delete(email_code)
        db.commit()
        log.warning("Verification email could not be delivered")
        raise HTTPException(503, "Email delivery is unavailable. Check the email settings and try again.") from exc
    resp = {"sent": True, "channel": channel}
    if DEV_MODE and channel == "dev-log":
        resp["dev_code"] = code  # 僅 Dev 模式；前端會標示「Dev 模式驗證碼」
    return resp


@router.post("/verify")
def verify(body: VerifyRequest, db: Session = Depends(get_db)):
    email = normalize_email(body.email)
    rec = db.scalar(select(EmailCode).where(EmailCode.email == email, EmailCode.used == False)  # noqa: E712
                    .order_by(EmailCode.id.desc()))
    if not rec or rec.expires_at < utcnow():
        raise HTTPException(400, "驗證碼已過期，請重新寄送")
    if rec.attempts >= 5:
        raise HTTPException(429, "嘗試次數過多，請重新寄送驗證碼")
    if not codes_equal(rec.code_hash, hash_secret(body.code.strip())):
        rec.attempts += 1
        db.commit()
        raise HTTPException(400, "驗證碼錯誤")
    rec.used = True
    user = db.scalar(select(User).where(User.email == email))
    if not user:
        roles = "admin" if email in BOOTSTRAP_ADMINS else "buyer,seller"
        user = User(email=email, name=email.split("@")[0], roles=roles)
        db.add(user)
        db.flush()
    if not user.is_active:
        raise HTTPException(403, "此帳號已停用")
    token = issue_token(db, user, TOKEN_TTL)
    db.commit()
    return {"token": token, "user": user_out(user)}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return user_out(user)


@router.patch("/me")
def update_me(body: ProfileUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.name is not None:
        user.name = body.name.strip()[:50]
    if body.dorm_area is not None:
        if body.dorm_area not in ("山上", "山下", ""):
            raise HTTPException(400, "宿舍位置只能是山上或山下")
        user.dorm_area = body.dorm_area or None
    db.commit()
    return user_out(user)


@router.post("/logout")
def logout(authorization: str | None = Header(default=None), db: Session = Depends(get_db)):
    if authorization and authorization.lower().startswith("bearer "):
        tok = db.scalar(select(AuthToken).where(AuthToken.token_hash == hash_secret(authorization.split(" ", 1)[1].strip())))
        if tok:
            db.delete(tok)
            db.commit()
    return {"ok": True}
