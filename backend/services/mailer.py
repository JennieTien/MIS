import logging
import os
import smtplib
import ssl
from email.message import EmailMessage

log = logging.getLogger("nccu_dorm_market.mail")


class MailDeliveryError(RuntimeError):
    """The configured SMTP service could not deliver the message."""


def send_login_code(email: str, code: str, *, allow_dev_log: bool = False) -> str:
    host = os.environ.get("SMTP_HOST", "").strip()
    if not host:
        if allow_dev_log:
            log.warning("Development login code for %s: %s", email, code)
            return "dev-log"
        raise MailDeliveryError("SMTP is not configured")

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
        message["Subject"] = "NCCU Dorm Market sign-in code"
        message["From"] = sender
        message["To"] = email
        message.set_content(
            f"Your NCCU Dorm Market verification code is {code}. "
            "It expires in 10 minutes and can only be used once."
        )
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
