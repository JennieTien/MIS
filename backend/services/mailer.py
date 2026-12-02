"""寄信服務介面。設定 SMTP_HOST 時用 SMTP 寄出；否則為 Dev 模式，只印在後端 log。"""
import logging
import os
import smtplib
from email.message import EmailMessage

log = logging.getLogger("dorm_exchange.mail")


def send_login_code(email: str, code: str) -> str:
    """回傳實際使用的寄送方式：smtp / dev-log"""
    host = os.environ.get("SMTP_HOST")
    if not host:
        print(f"[DEV MAIL] 驗證碼 {code} → {email}", flush=True)
        log.warning("Dev mode: login code for %s is %s", email, code)
        return "dev-log"
    msg = EmailMessage()
    msg["Subject"] = "NCCU 宿續 Dorm Exchange 登入驗證碼"
    msg["From"] = os.environ.get("SMTP_FROM", "no-reply@dorm-exchange.local")
    msg["To"] = email
    msg.set_content(f"您的登入驗證碼是 {code}，10 分鐘內有效。若非本人操作請忽略此信。")
    with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT", "587"))) as s:
        s.starttls()
        if os.environ.get("SMTP_USER"):
            s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
        s.send_message(msg)
    return "smtp"
