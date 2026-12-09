import io
import os
import sys
import tempfile
from pathlib import Path

import pytest

_tmp = tempfile.mkdtemp(prefix="dx_test_")
os.environ["DX_DATA_DIR"] = _tmp
os.environ["DX_DEV_MODE"] = "1"
os.environ["DX_SEED_DEMO"] = "1"
os.environ["DX_AI_PROVIDER"] = "demo"
os.environ["DX_REMINDER_INTERVAL_MIN"] = "0"  # 測試中不啟動背景提醒，改由測試直接呼叫
os.environ.pop("SMTP_HOST", None)
os.environ.pop("BREVO_API_KEY", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from backend.main import app  # noqa: E402
from backend.reviewer_auth import hash_password  # noqa: E402

# 測試用的審核員共用帳號：只在測試程序的環境變數中，密碼以雜湊設定（與正式環境相同的方式）
REVIEWER_USER, REVIEWER_PASS = "reviewer", "test-reviewer-pass-123"
os.environ["DX_REVIEWER_USERNAME"] = REVIEWER_USER
os.environ["DX_REVIEWER_PASSWORD_HASH"] = hash_password(REVIEWER_PASS, iterations=1000)
XHR = {"X-Requested-With": "XMLHttpRequest"}

_reviewer_client: TestClient | None = None


def reviewer_client() -> TestClient:
    """已登入的審核員瀏覽器（獨立的 Cookie Jar，與一般使用者的 client 分開）。"""
    global _reviewer_client
    if _reviewer_client is None:
        _reviewer_client = TestClient(app)
        r = _reviewer_client.post("/api/reviewer/login", headers=XHR,
                                  json={"username": REVIEWER_USER, "password": REVIEWER_PASS})
        assert r.status_code == 200, r.text
    return _reviewer_client


def publish(client, iid, h):
    """賣家 Submit for Review → 審核員 Approve → 回傳賣家看到的 {item, qr}（與舊版 publish 回應相同格式）。
    送審失敗時直接回傳送審的回應（例如缺少必填欄位 400）。"""
    r = client.post(f"/api/seller/items/{iid}/submit", headers=h)
    if r.status_code != 200:
        return r
    a = reviewer_client().post(f"/api/reviewer/items/{iid}/approve", headers=XHR, json={})
    assert a.status_code == 200, a.text
    return client.get(f"/api/seller/items/{iid}/checkin", headers=h)


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


_tokens: dict[str, str] = {}


def login(client, email: str) -> dict:
    if email in _tokens:
        return {"Authorization": f"Bearer {_tokens[email]}"}
    r = client.post("/api/auth/request-code", json={"email": email})
    assert r.status_code == 200, r.text
    code = r.json()["dev_code"]
    r = client.post("/api/auth/verify", json={"email": email, "code": code})
    assert r.status_code == 200, r.text
    _tokens[email] = r.json()["token"]
    return {"Authorization": f"Bearer {_tokens[email]}"}


@pytest.fixture(scope="session")
def H(client):
    return {
        "admin": login(client, "admin@g.nccu.edu.tw"),
        "staff": login(client, "staff@g.nccu.edu.tw"),
        "seller": login(client, "seller.demo@g.nccu.edu.tw"),
        "buyer": login(client, "buyer.demo@g.nccu.edu.tw"),
        "buyer2": login(client, "buyer2@g.nccu.edu.tw"),
    }


def png_bytes(color=(200, 190, 170)) -> bytes:
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (800, 600), color)
    d = ImageDraw.Draw(im)
    for i in range(0, 800, 20):
        d.line([(i, 0), (800 - i, 600)], fill=(40, 40, 40), width=3)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()
