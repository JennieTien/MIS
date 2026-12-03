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
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from backend.main import app  # noqa: E402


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
