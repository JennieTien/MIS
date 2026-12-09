import json
import logging
import os
import smtplib
import ssl
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.utils import parseaddr

log = logging.getLogger("nccu_dorm_market.mail")


BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"
SUBJECT = "NCCU Dorm Market sign-in code"


class MailDeliveryError(RuntimeError):
    """The configured email service could not deliver the message."""


def _body(code: str) -> str:
    return (f"Your NCCU Dorm Market verification code is {code}. "
            "It expires in 10 minutes and can only be used once.")


def _send_brevo(api_key: str, email: str, code: str) -> str:
    """Send through Brevo's HTTPS API (port 443). Used where SMTP ports are blocked, e.g. Render's free plan."""
    name, address = parseaddr(os.environ.get("BREVO_SENDER", "").strip())
    if not address or "@" not in address:
        raise MailDeliveryError("Set BREVO_SENDER to a sender address verified in Brevo")
    sender = {"email": address, **({"name": name} if name else {})}
    payload = {"sender": sender, "to": [{"email": email}], "subject": SUBJECT, "textContent": _body(code)}
    request = urllib.request.Request(
        BREVO_API_URL, data=json.dumps(payload).encode(), method="POST",
        headers={"api-key": api_key, "content-type": "application/json", "accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            if response.status >= 300:
                raise MailDeliveryError(f"Brevo returned HTTP {response.status}")
    except urllib.error.HTTPError as exc:
        detail = exc.read(500).decode("utf-8", "replace")
        log.error("Brevo delivery failed: HTTP %s %s", exc.code, detail)
        raise MailDeliveryError("Brevo delivery failed") from exc
    except OSError as exc:
        log.exception("Brevo delivery failed")
        raise MailDeliveryError("Brevo delivery failed") from exc
    return "brevo"


def send_login_code(email: str, code: str, *, allow_dev_log: bool = False) -> str:
    api_key = os.environ.get("BREVO_API_KEY", "").strip()
    if api_key:
        return _send_brevo(api_key, email, code)

    host = os.environ.get("SMTP_HOST", "").strip()
    if not host:
        if allow_dev_log:
            log.warning("Development login code for %s: %s", email, code)
            return "dev-log"
        raise MailDeliveryError("Email delivery is not configured (set BREVO_API_KEY or SMTP_HOST)")

    username = os.environ.get("SMTP_USER", "").strip()
    password = os.environ.get("SMTP_PASSWORD", "")
    if bool(username) != bool(password):
        raise MailDeliveryError("Set both SMTP_USER and SMTP_PASSWORD, or leave both empty")

    sender = os.environ.get("SMTP_FROM", "").strip() or username
    if not sender:
        raise MailDeliveryError("Set SMTP_FROM when the SMTP relay has no login account")

    try:
        port = int(os.environ.get("SMTP_PORT", "587"))
    except ValueError as exc:
        raise MailDeliveryError("SMTP_PORT must be a number") from exc

    security = os.environ.get("SMTP_SECURITY", "starttls").strip().lower()
    if security not in {"starttls", "ssl"}:
        raise MailDeliveryError("SMTP_SECURITY must be starttls or ssl")

    try:
        message = EmailMessage()
        message["Subject"] = SUBJECT
        message["From"] = sender
        message["To"] = email
        message.set_content(_body(code))
    except ValueError as exc:
        raise MailDeliveryError("SMTP email headers are invalid") from exc

    try:
        context = ssl.create_default_context()
        if security == "ssl":
            client = smtplib.SMTP_SSL(host, port, timeout=15, context=context)
        else:
            client = smtplib.SMTP(host, port, timeout=15)

        with client as smtp:
            if security == "starttls":
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
            if username:
                smtp.login(username, password)
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        log.exception("SMTP delivery failed")
        raise MailDeliveryError("SMTP delivery failed") from exc

    return "smtp"
