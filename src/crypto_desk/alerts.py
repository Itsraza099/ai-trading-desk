"""Alerts: Telegram and email, switched on in config/config.yaml (alerts:), credentials in .env only.

.env keys (you add these yourself; this code never prints them):
  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
  SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, ALERT_EMAIL_TO

A failed or unconfigured channel is logged and skipped; it never stops the desk.
"""
from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage

import requests

from .config import secret

log = logging.getLogger(__name__)


class Alerter:
    def __init__(self, cfg: dict, prefix: str = "[crypto-desk PAPER]"):
        self.cfg = cfg or {}
        self.prefix = prefix
        self.sent: list[tuple[str, str]] = []   # (subject, body) for tests / the journal

    def channels(self) -> dict[str, str]:
        """Status per channel: 'ready', 'off' or what is missing (names only, never values)."""
        out = {}
        if self.cfg.get("telegram"):
            miss = [k for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID") if not secret(k)]
            out["telegram"] = "ready" if not miss else "missing " + ", ".join(miss)
        else:
            out["telegram"] = "off"
        if self.cfg.get("email"):
            miss = [k for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "ALERT_EMAIL_TO") if not secret(k)]
            out["email"] = "ready" if not miss else "missing " + ", ".join(miss)
        else:
            out["email"] = "off"
        return out

    def send(self, subject: str, body: str) -> dict[str, str]:
        subject = f"{self.prefix} {subject}"
        self.sent.append((subject, body))
        log.info("ALERT %s | %s", subject, body.replace("\n", " / "))
        result = {}
        st = self.channels()
        if st["telegram"] == "ready":
            result["telegram"] = self._telegram(f"{subject}\n\n{body}")
        if st["email"] == "ready":
            result["email"] = self._email(subject, body)
        for k, v in st.items():
            if v not in ("ready", "off"):
                log.warning("alert channel %s not configured: %s", k, v)
        return result

    def _telegram(self, text: str) -> str:
        try:
            r = requests.post(f"https://api.telegram.org/bot{secret('TELEGRAM_BOT_TOKEN')}/sendMessage",
                              data={"chat_id": secret("TELEGRAM_CHAT_ID"), "text": text[:4000]}, timeout=15)
            if r.ok:
                return "sent"
            log.warning("telegram failed: HTTP %s", r.status_code)
            return f"failed (HTTP {r.status_code})"
        except requests.RequestException as e:
            log.warning("telegram failed: %s", type(e).__name__)
            return f"failed ({type(e).__name__})"

    def _email(self, subject: str, body: str) -> str:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = secret("SMTP_USER")
        msg["To"] = secret("ALERT_EMAIL_TO")
        msg.set_content(body)
        try:
            with smtplib.SMTP(secret("SMTP_HOST"), int(secret("SMTP_PORT") or 587), timeout=20) as s:
                s.starttls()
                s.login(secret("SMTP_USER"), secret("SMTP_PASSWORD"))
                s.send_message(msg)
            return "sent"
        except (smtplib.SMTPException, OSError) as e:
            log.warning("email failed: %s", type(e).__name__)
            return f"failed ({type(e).__name__})"


def telegram_chat_ids() -> list[tuple[str, str]]:
    """Chats that have messaged the bot recently: [(chat_id, name)]. Uses TELEGRAM_BOT_TOKEN from .env."""
    token = secret("TELEGRAM_BOT_TOKEN")
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not set in .env")
    r = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=15)
    if not r.ok:
        raise RuntimeError(f"Telegram said HTTP {r.status_code}: check the bot token")
    out = {}
    for u in r.json().get("result", []):
        msg = u.get("message") or u.get("edited_message") or u.get("channel_post") or {}
        chat = msg.get("chat") or {}
        if "id" in chat:
            name = chat.get("title") or " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x)
            out[str(chat["id"])] = name or chat.get("username", "")
    return list(out.items())
