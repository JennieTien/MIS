"""Vercel 部署：進入點、缺少必要設定時的錯誤訊息、審核登入的使用者 IP、vercel.json 設定。"""
import json
from pathlib import Path

import pytest
from starlette.requests import Request

from backend import main, reviewer_auth, storage

ROOT = Path(__file__).resolve().parent.parent


def test_root_entrypoint_exposes_the_app():
    import app as vercel_entry
    assert vercel_entry.app is main.app


class _FakeEngine:
    def __init__(self, dialect):
        self.dialect = type("D", (), {"name": dialect})()


def test_vercel_requires_postgres_and_supabase(monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    storage.get_storage.cache_clear()
    try:
        monkeypatch.setattr(main, "engine", _FakeEngine("sqlite"))
        with pytest.raises(RuntimeError) as e:  # SQLite + 本機磁碟：兩個都缺
            main.check_vercel_config()
        assert "DX_DATABASE_URL" in str(e.value) and "SUPABASE_URL" in str(e.value)

        monkeypatch.setattr(main, "engine", _FakeEngine("postgresql"))
        with pytest.raises(RuntimeError) as e:  # 只缺 Supabase
            main.check_vercel_config()
        assert "DX_DATABASE_URL" not in str(e.value) and "SUPABASE_URL" in str(e.value)

        monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
        monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "k")
        storage.get_storage.cache_clear()
        main.check_vercel_config()  # 都設定好：不報錯

        monkeypatch.setattr(main, "engine", _FakeEngine("sqlite"))
        with pytest.raises(RuntimeError) as e:  # 只缺資料庫
            main.check_vercel_config()
        assert "DX_DATABASE_URL" in str(e.value) and "SUPABASE_URL" not in str(e.value)
    finally:
        storage.get_storage.cache_clear()


def _request(headers: dict, client=("10.0.0.1", 1234)) -> Request:
    return Request({"type": "http", "method": "POST", "path": "/", "client": client,
                    "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]})


def test_client_ip_uses_vercel_header_only_on_vercel(monkeypatch):
    req = _request({"x-real-ip": "203.0.113.7", "x-forwarded-for": "203.0.113.7, 10.0.0.2"})
    monkeypatch.delenv("VERCEL", raising=False)
    assert reviewer_auth._client_ip(req) == "10.0.0.1"  # 不在 Vercel：不相信使用者可偽造的標頭
    monkeypatch.setenv("VERCEL", "1")
    assert reviewer_auth._client_ip(req) == "203.0.113.7"
    assert reviewer_auth._client_ip(_request({"x-forwarded-for": "198.51.100.4, 10.0.0.2"})) == "198.51.100.4"
    assert reviewer_auth._client_ip(_request({})) == "10.0.0.1"


def test_vercel_json():
    cfg = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    fn = cfg["functions"]["app.py"]
    assert fn["maxDuration"] <= 300  # 免費方案上限
    for excluded in ("tests/**", "data/**"):  # 本機資料庫與測試不部署
        assert excluded in fn["excludeFiles"]
    crons = {c["path"]: c["schedule"] for c in cfg["crons"]}
    assert crons == {"/api/cron/reminders": "0 1 * * *"}  # 每天一次（免費方案上限），台灣時間 09:00
    assert "/api/cron/reminders" in main.app.openapi()["paths"]


def test_deploy_requirements_exclude_test_tools():
    deps = [l.split("#")[0].strip().lower() for l in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()]
    assert "pytest" not in deps and "quickjs" not in deps
    assert any(d.startswith("fastapi") for d in deps) and any(d.startswith("psycopg") for d in deps)


def test_vercel_uses_small_reusable_db_pool(monkeypatch):
    """Vercel 上每個實例保留少量連線重複使用（每次重新連線實測每個請求多約 0.5 秒）。"""
    pytest.importorskip("psycopg")
    from sqlalchemy.pool import NullPool, QueuePool

    from backend import database
    url = "postgresql://u:p@127.0.0.1:1/db"  # 只建立 engine，不會真的連線
    monkeypatch.setattr(database, "DB_NULLPOOL", False)
    monkeypatch.setattr(database, "ON_VERCEL", True)
    eng = database.make_engine(url)
    assert isinstance(eng.pool, QueuePool) and eng.pool.size() == 2 and eng.pool._max_overflow == 3
    assert eng.pool._pre_ping and eng.pool._recycle == 300
    monkeypatch.setattr(database, "DB_NULLPOOL", True)  # 明確要求不保留連線
    assert isinstance(database.make_engine(url).pool, NullPool)
    monkeypatch.setattr(database, "DB_NULLPOOL", False)
    monkeypatch.setattr(database, "ON_VERCEL", False)  # 一般主機：預設連線池
    assert isinstance(database.make_engine(url).pool, QueuePool)


def test_api_responses_report_server_timing(client):
    """API 回應附上 Server-Timing：查詢次數、新連線數、總時間（只有數字）。"""
    import re
    r = client.get("/api/categories")
    st = r.headers["server-timing"]
    m = re.fullmatch(r'db;desc="(\d+) queries";dur=[\d.]+, connect;desc="(\d+) new";dur=[\d.]+, total;dur=[\d.]+', st)
    assert m and int(m.group(1)) >= 1, st
    h = client.get("/api/health").headers["server-timing"]
    assert h.startswith('db;desc="0 queries"')
    assert "server-timing" not in client.get("/").headers  # 前端頁面不加
