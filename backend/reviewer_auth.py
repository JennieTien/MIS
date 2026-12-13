"""商品審核員（Reviewer）登入與 Session。

- Reviewer 是獨立角色：不使用政大信箱驗證碼登入，也不是 users 資料表中的一般帳號。
  所有審核人員共用一組帳號密碼，由系統管理者以環境變數設定：
    DX_REVIEWER_USERNAME        共用帳號（預設 reviewer）
    DX_REVIEWER_PASSWORD_HASH   密碼的 PBKDF2-SHA256 雜湊（伺服器上不存明碼）
  產生雜湊：python -m backend.reviewer_auth（會提示輸入密碼，不會出現在 shell 歷史紀錄）
- 登入成功後發一個隨機 Session token，放在 HttpOnly、SameSite=Strict、只送往 /api/reviewer 的 Cookie；
  資料庫只存 token 的雜湊。審核員因此沒有一般使用者的 Bearer token，買賣、預訂、交易 API 一律無法使用。
- 改變狀態的請求另外要求 X-Requested-With 標頭（跨站表單無法加上），作為 CSRF 的第二道防線。
- 同一 IP 15 分鐘內失敗 5 次即暫時鎖定。
"""
import base64
import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass
from datetime import timedelta

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .config import REVIEWER_SESSION_TTL
from .database import get_db
from .models import ReviewerLoginAttempt, ReviewerSession, utcnow

COOKIE_NAME = "dx_reviewer_session"
COOKIE_PATH = "/api/reviewer"
PBKDF2_ITERATIONS = 390_000
MAX_FAILURES = 5
LOCK_WINDOW = timedelta(minutes=15)
# 帳號不存在或未設定時，仍跑一次同樣成本的雜湊，讓回應時間不洩漏帳號是否正確


# ---------- 密碼雜湊 ----------

def hash_password(password: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algo, iterations, salt_b64, hash_b64 = encoded.split("$")
        if algo != "pbkdf2_sha256":
            return False
        salt, expected = base64.b64decode(salt_b64), base64.b64decode(hash_b64)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(iterations))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(dk, expected)


_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


@dataclass
class ReviewerCredentials:
    username: str
    password_hash: str

    @property
    def configured(self) -> bool:
        return bool(self.username and self.password_hash.startswith("pbkdf2_sha256$"))

    @property
    def fingerprint(self) -> str:
        """帳密設定的指紋（不可逆）：更換帳號或密碼後，舊的 Session 全部失效。"""
        return hashlib.sha256(f"{self.username}\n{self.password_hash}".encode()).hexdigest()


def credentials() -> ReviewerCredentials:
    return ReviewerCredentials(os.environ.get("DX_REVIEWER_USERNAME", "reviewer").strip(),
                               os.environ.get("DX_REVIEWER_PASSWORD_HASH", "").strip())


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _client_ip(request: Request) -> str:
    if os.environ.get("VERCEL") == "1":
        # Vercel 的代理會覆寫 x-real-ip／x-forwarded-for 為使用者的公開 IP（使用者無法偽造）；
        # request.client 只是 Vercel 內部的位址，用它計算失敗次數會讓所有人共用同一個鎖定。
        ip = request.headers.get("x-real-ip") or request.headers.get("x-forwarded-for", "").split(",")[0]
        if ip.strip():
            return ip.strip()[:64]
    return (request.client.host if request.client else "") or "unknown"


def _cookie_secure(request: Request) -> bool:
    return os.environ.get("DX_COOKIE_SECURE") == "1" or request.url.scheme == "https"


# ---------- 登入／登出 ----------

def login(db: Session, request: Request, response: Response, username: str, password: str) -> str:
    cred = credentials()
    if not cred.configured:
        raise HTTPException(503, "審核帳號尚未設定，請系統管理者設定 DX_REVIEWER_USERNAME 與 DX_REVIEWER_PASSWORD_HASH")
    ip = _client_ip(request)
    since = utcnow() - LOCK_WINDOW
    failures = db.scalar(select(func.count()).select_from(ReviewerLoginAttempt).where(
        ReviewerLoginAttempt.ip == ip, ReviewerLoginAttempt.success == False,  # noqa: E712
        ReviewerLoginAttempt.created_at >= since)) or 0
    if failures >= MAX_FAILURES:
        raise HTTPException(429, "登入失敗次數過多，請 15 分鐘後再試")

    name_ok = hmac.compare_digest(username.strip().encode(), cred.username.encode())
    pass_ok = verify_password(password, cred.password_hash if name_ok else _DUMMY_HASH)
    ok = name_ok and pass_ok
    db.add(ReviewerLoginAttempt(ip=ip, account=username.strip()[:60], success=ok))
    if not ok:
        db.commit()
        raise HTTPException(401, "帳號或密碼錯誤")

    # 清掉過期的 Session，避免資料表無限增長
    db.execute(delete(ReviewerSession).where(ReviewerSession.expires_at < utcnow()))
    raw = secrets.token_urlsafe(32)
    db.add(ReviewerSession(token_hash=_hash_token(raw), account=cred.username, credential_fp=cred.fingerprint,
                           ip=ip, expires_at=utcnow() + REVIEWER_SESSION_TTL))
    db.commit()
    response.set_cookie(COOKIE_NAME, raw, max_age=int(REVIEWER_SESSION_TTL.total_seconds()), path=COOKIE_PATH,
                        httponly=True, samesite="strict", secure=_cookie_secure(request))
    return cred.username


def logout(db: Session, request: Request, response: Response) -> None:
    raw = request.cookies.get(COOKIE_NAME)
    if raw:
        db.execute(delete(ReviewerSession).where(ReviewerSession.token_hash == _hash_token(raw)))
        db.commit()
    response.delete_cookie(COOKIE_NAME, path=COOKIE_PATH)


# ---------- 權限檢查 ----------

@dataclass
class Reviewer:
    account: str          # 共用審核帳號名稱（不代表個別操作人員）
    session_id: int


def current_reviewer_optional(request: Request, db: Session = Depends(get_db)) -> Reviewer | None:
    raw = request.cookies.get(COOKIE_NAME)
    if not raw:
        return None
    s = db.scalar(select(ReviewerSession).where(ReviewerSession.token_hash == _hash_token(raw)))
    cred = credentials()
    if (not s or s.expires_at < utcnow() or not cred.configured
            or not hmac.compare_digest(s.credential_fp, cred.fingerprint)):
        return None
    return Reviewer(account=s.account, session_id=s.id)


def require_reviewer(request: Request, reviewer: Reviewer | None = Depends(current_reviewer_optional)) -> Reviewer:
    """所有 Reviewer API 的伺服器端權限檢查。一般使用者（含 Admin）的 Bearer token 在這裡完全無效。"""
    if not reviewer:
        raise HTTPException(401, "請先以審核帳號登入")
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-requested-with") != "XMLHttpRequest":
        raise HTTPException(403, "請從審核後台操作")
    return reviewer


if __name__ == "__main__":  # 產生密碼雜湊：python -m backend.reviewer_auth
    import getpass
    pw = getpass.getpass("Reviewer 密碼（至少 12 字元）：")
    if len(pw) < 12:
        raise SystemExit("密碼太短，請至少使用 12 個字元")
    if pw != getpass.getpass("再輸入一次："):
        raise SystemExit("兩次輸入不一致")
    print("請把下面這行設定為伺服器的環境變數（不要提交到 Git）：")
    print(f"DX_REVIEWER_PASSWORD_HASH='{hash_password(pw)}'")
