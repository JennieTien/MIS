"""寄送驗證碼：Brevo HTTPS API（Render 免費方案擋 SMTP 時使用）與 SMTP 的切換。不會真的連網。"""
import io
import json
import urllib.error

import pytest

from backend.services import mailer


class _Resp:
    status = 201

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def brevo_env(monkeypatch):
    monkeypatch.setenv("BREVO_API_KEY", "test-key")
    monkeypatch.setenv("BREVO_SENDER", "NCCU Dorm Market <sender@example.com>")
    monkeypatch.setenv("SMTP_HOST", "smtp.should-not-be-used.invalid")


def test_brevo_is_used_when_api_key_is_set(brevo_env, monkeypatch):
    sent = {}

    def fake_urlopen(request, timeout):
        sent["url"], sent["headers"] = request.full_url, dict(request.header_items())
        sent["body"] = json.loads(request.data)
        return _Resp()

    monkeypatch.setattr(mailer.urllib.request, "urlopen", fake_urlopen)
    assert mailer.send_login_code("student@g.nccu.edu.tw", "123456") == "brevo"
    assert sent["url"] == mailer.BREVO_API_URL
    assert sent["headers"]["Api-key"] == "test-key"
    assert sent["body"]["sender"] == {"email": "sender@example.com", "name": "NCCU Dorm Market"}
    assert sent["body"]["to"] == [{"email": "student@g.nccu.edu.tw"}]
    assert "123456" in sent["body"]["textContent"]


def test_brevo_http_error_raises_delivery_error(brevo_env, monkeypatch):
    def fake_urlopen(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, io.BytesIO(b'{"code":"unauthorized"}'))

    monkeypatch.setattr(mailer.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(mailer.MailDeliveryError):
        mailer.send_login_code("student@g.nccu.edu.tw", "123456")


def test_brevo_requires_sender(monkeypatch):
    monkeypatch.setenv("BREVO_API_KEY", "test-key")
    monkeypatch.delenv("BREVO_SENDER", raising=False)
    with pytest.raises(mailer.MailDeliveryError):
        mailer.send_login_code("student@g.nccu.edu.tw", "123456")


def test_no_mail_service_falls_back_to_dev_log(monkeypatch):
    monkeypatch.delenv("BREVO_API_KEY", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    assert mailer.send_login_code("student@g.nccu.edu.tw", "123456", allow_dev_log=True) == "dev-log"
    with pytest.raises(mailer.MailDeliveryError):
        mailer.send_login_code("student@g.nccu.edu.tw", "123456")
