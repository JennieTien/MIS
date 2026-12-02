import hashlib
import hmac
import secrets

from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import ALLOWED_EMAIL_DOMAIN
from .database import get_db
from .models import AuthToken, User, utcnow

ROLES = {"buyer", "seller", "staff", "admin"}
PASSWORD_ITERATIONS = 600_000


def hash_secret(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str | None) -> bool:
    if not encoded:
        return False
    try:
        algorithm, iterations, salt_hex, digest_hex = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iterations))
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def is_allowed_email(email: str) -> bool:
    local, separator, domain = email.partition("@")
    return (
        bool(separator)
        and bool(local)
        and "@" not in local
        and not any(char.isspace() for char in email)
        and not local.startswith(".")
        and not local.endswith(".")
        and ".." not in local
        and domain == ALLOWED_EMAIL_DOMAIN.lower()
    )


def issue_token(db: Session, user: User, ttl) -> str:
    raw = secrets.token_urlsafe(32)
    db.add(AuthToken(token_hash=hash_secret(raw), user_id=user.id, expires_at=utcnow() + ttl))
    return raw


def get_current_user_optional(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    raw = authorization.split(" ", 1)[1].strip()
    tok = db.scalar(select(AuthToken).where(AuthToken.token_hash == hash_secret(raw)))
    if not tok or tok.expires_at < utcnow() or not tok.user.is_active:
        return None
    return tok.user


def get_current_user(user: User | None = Depends(get_current_user_optional)) -> User:
    if not user:
        raise HTTPException(401, "請先登入")
    return user


def has_role(user: User, role: str) -> bool:
    roles = user.role_set
    if "admin" in roles:  # Admin 具備所有權限
        return True
    return role in roles


def require_role(*roles: str):
    def dep(user: User = Depends(get_current_user)) -> User:
        if not any(has_role(user, r) for r in roles):
            raise HTTPException(403, "權限不足")
        return user
    return dep


def user_out(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name or u.email.split("@")[0],
            "roles": sorted(u.role_set), "dorm_area": u.dorm_area, "is_active": u.is_active}
