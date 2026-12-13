"""Vercel Cron 呼叫的到期提醒 API：只接受正確的 CRON_SECRET，重複或同時執行都安全。"""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.database import SessionLocal
from backend.models import AuditLog
from backend.routers import cron

URL = "/api/cron/reminders"


def test_cron_disabled_without_secret(client, monkeypatch):
    monkeypatch.delenv("CRON_SECRET", raising=False)
    assert client.get(URL).status_code == 404
    assert client.get(URL, headers={"Authorization": "Bearer "}).status_code == 404


def test_cron_requires_matching_secret(client, H, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "s3cret-value")
    assert client.get(URL).status_code == 401
    assert client.get(URL, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get(URL, headers={"Authorization": "s3cret-value"}).status_code == 401
    assert client.get(URL, headers=H["admin"]).status_code == 401  # 一般登入 token 無效


def test_cron_runs_reminders_and_logs(client, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "s3cret-value")
    ok = {"Authorization": "Bearer s3cret-value"}
    r = client.get(URL, headers=ok)
    assert r.status_code == 200, r.text
    assert {"listing", "checkin_missing", "pickup"} <= set(r.json())
    with SessionLocal() as db:
        last = db.scalars(select(AuditLog).where(AuditLog.action == "reminders_run")
                          .order_by(AuditLog.id.desc())).first()
    assert last.actor_id is None and last.actor_label == "cron"
    # 再呼叫一次：已發過的提醒不會重複發送
    again = client.get(URL, headers=ok).json()
    assert sum(v for k, v in again.items() if k != "enabled") == 0


def test_cron_concurrent_run_is_skipped(client, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "s3cret-value")

    def clash(db, now=None):
        raise IntegrityError("INSERT INTO reminder_logs", {}, Exception("duplicate key"))

    monkeypatch.setattr(cron, "run_reminders", clash)
    r = client.get(URL, headers={"Authorization": "Bearer s3cret-value"})
    assert r.status_code == 200 and r.json() == {"skipped": "concurrent run"}
