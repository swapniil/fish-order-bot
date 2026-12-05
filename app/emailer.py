"""Send the report by email (Gmail SMTP with an App Password)."""
import smtplib
from email.message import EmailMessage

from .config import settings


def send_email(subject: str, body: str, attachment: bytes | None = None, filename: str = "report.pdf"):
    if not (settings.SMTP_USER and settings.SMTP_PASSWORD and settings.OWNER_EMAIL):
        raise RuntimeError("Email not configured (SMTP_USER, SMTP_PASSWORD, OWNER_EMAIL)")
    msg = EmailMessage()
    msg["From"] = settings.SMTP_USER
    msg["To"] = settings.OWNER_EMAIL
    msg["Subject"] = subject
    msg.set_content(body)
    if attachment:
        msg.add_attachment(attachment, maintype="application", subtype="pdf", filename=filename)
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=30) as s:
        s.starttls()
        s.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        s.send_message(msg)
