from datetime import timedelta

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth import (get_current_user, hash_password, hash_secret, is_allowed_email, issue_token,
                    normalize_email, user_out, verify_password)
from ..config import ALLOWED_EMAIL_DOMAIN, BOOTSTRAP_ADMINS, TOKEN_TTL
from ..database import get_db
from ..models import AuthToken, LoginFailure, User, utcnow

router = APIRouter(prefix="/api/auth", tags=["auth"])


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=8, max_length=128)


class ProfileUpdate(BaseModel):
    name: str | None = None
    dorm_area: str | None = None


def _email_or_error(value: str) -> str:
    email = normalize_email(value)
    if not is_allowed_email(email):
        raise HTTPException(400, f"\u8acb\u4f7f\u7528\u653f\u5927\u4fe1\u7bb1\uff08@{ALLOWED_EMAIL_DOMAIN}\uff09\u3002")
    return email


def _credential_error(db: Session, email: str) -> None:
    now = utcnow()
    failure = db.get(LoginFailure, email)
    if failure is None:
        failure = LoginFailure(email=email, attempts=0, window_started_at=now)
        db.add(failure)
    elif now - failure.window_started_at >= timedelta(minutes=15):
        failure.attempts = 0
        failure.window_started_at = now
        failure.locked_until = None

    failure.attempts += 1
    if failure.attempts >= 8:
        failure.locked_until = now + timedelta(minutes=15)
    db.commit()


@router.post("/register")
def register(body: Credentials, db: Session = Depends(get_db)):
    email = _email_or_error(body.email)
    if email in BOOTSTRAP_ADMINS:
        raise HTTPException(403, "\u7ba1\u7406\u54e1\u5e33\u865f\u5fc5\u9808\u7531\u4f3a\u670d\u5668\u7ba1\u7406\u54e1\u5efa\u7acb\u3002")
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "\u9019\u500b\u4fe1\u7bb1\u5df2\u8a3b\u518a\uff0c\u8acb\u76f4\u63a5\u767b\u5165\u3002")

    user = User(email=email, name=email.split("@", 1)[0], password_hash=hash_password(body.password), roles="buyer,seller")
    db.add(user)
    db.flush()
    token = issue_token(db, user, TOKEN_TTL)
    db.commit()
    return {"token": token, "user": user_out(user)}


@router.post("/login")
def login(body: Credentials, db: Session = Depends(get_db)):
    email = _email_or_error(body.email)
    failure = db.get(LoginFailure, email)
    now = utcnow()
    if failure and failure.locked_until and failure.locked_until > now:
        raise HTTPException(429, "\u767b\u5165\u5931\u6557\u6b21\u6578\u904e\u591a\uff0c\u8acb 15 \u5206\u9418\u5f8c\u518d\u8a66\u3002")

    user = db.scalar(select(User).where(User.email == email))
    if not user or not verify_password(body.password, user.password_hash):
        _credential_error(db, email)
        raise HTTPException(401, "\u4fe1\u7bb1\u6216\u5bc6\u78bc\u932f\u8aa4\u3002")
    if not user.is_active:
        raise HTTPException(403, "\u6b64\u5e33\u865f\u5df2\u505c\u7528\uff0c\u8acb\u806f\u7d61\u7db2\u7ad9\u7ba1\u7406\u54e1\u3002")

    if failure:
        db.delete(failure)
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
        if body.dorm_area not in ("\u5c71\u4e0a", "\u5c71\u4e0b", ""):
            raise HTTPException(400, "\u5bbf\u820d\u4f4d\u7f6e\u53ea\u80fd\u9078\u64c7\u5c71\u4e0a\u6216\u5c71\u4e0b\u3002")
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
