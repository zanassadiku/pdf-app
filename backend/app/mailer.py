"""Outgoing email (SMTP). The only message so far is the password reset link."""
import logging
import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlsplit

from app.config import Settings

log = logging.getLogger(__name__)

SMTP_TIMEOUT_SECONDS = 15
SUBJECT = "Reset your Convertly password"


def _reset_message(settings: Settings, to: str, link: str) -> EmailMessage:
    minutes = max(1, settings.reset_ttl_seconds // 60)
    msg = EmailMessage()
    msg["Subject"] = SUBJECT
    msg["From"] = settings.smtp_from or settings.smtp_user or f"no-reply@{urlsplit(settings.public_url).hostname or 'localhost'}"
    msg["To"] = to
    msg.set_content(
        "Hello,\n\n"
        "Open this link to choose a new password for your Convertly account:\n\n"
        f"{link}\n\n"
        f"This link works for {minutes} minutes and can be used once. If you did not ask for this, ignore this email.\n"
    )
    return msg


def send(settings: Settings, to: str, msg: EmailMessage) -> None:
    """Deliver one message. Raises on any SMTP or network error."""
    security = settings.smtp_security.strip().lower()
    if security == "ssl":
        smtp = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT_SECONDS, context=ssl.create_default_context())
    else:
        smtp = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT_SECONDS)
    with smtp:
        if security not in ("ssl", "none"):  # anything unrecognised gets the safe default, STARTTLS
            smtp.starttls(context=ssl.create_default_context())
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(msg, to_addrs=[to])  # exactly the account's address, however the header parses


def send_password_reset(settings: Settings, user_id: int, to: str, token: str) -> None:
    """Email the reset link, or only log it when mail is not set up. Never raises.

    The link is built from the configured public URL, never from the request (Host-header poisoning)."""
    base = settings.public_url.strip().rstrip("/")
    if not (settings.smtp_host and base):
        log.warning("password reset link for user %s: %s/#/reset/%s", user_id, base or "http://localhost", token)
        return
    try:
        send(settings, to, _reset_message(settings, to, f"{base}/#/reset/{token}"))
    except Exception as exc:  # the message text can hold the address or server replies: log the type only
        log.warning("could not send the password reset email for user %s: %s %s", user_id, type(exc).__name__, getattr(exc, "smtp_code", ""))
