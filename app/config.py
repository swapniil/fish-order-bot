"""All settings come from environment variables (never hard-code secrets)."""
import os
from datetime import time
from zoneinfo import ZoneInfo


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _time(value: str) -> time:
    h, m = value.split(":")
    return time(int(h), int(m))


class Settings:
    # --- Meta WhatsApp Cloud API ---
    WA_TOKEN = _env("WA_TOKEN")                      # System User access token (secret)
    WA_PHONE_NUMBER_ID = _env("WA_PHONE_NUMBER_ID", "1574561152387742")
    WA_API_VERSION = _env("WA_API_VERSION", "v23.0")
    WA_VERIFY_TOKEN = _env("WA_VERIFY_TOKEN")        # any random string you choose, also typed in Meta's webhook setup
    WA_APP_SECRET = _env("WA_APP_SECRET")            # Meta app secret, used to verify webhook signatures
    # Approved templates for messages sent outside the 24h window (optional)
    WA_REPORT_TEMPLATE = _env("WA_REPORT_TEMPLATE")      # utility template with a DOCUMENT header
    WA_REMINDER_TEMPLATE = _env("WA_REMINDER_TEMPLATE")  # utility template, no variables
    WA_TEMPLATE_LANG = _env("WA_TEMPLATE_LANG", "en")

    # --- Owner ---
    OWNER_WHATSAPP = _env("OWNER_WHATSAPP")          # e.g. 918999363856 (digits only)
    OWNER_EMAIL = _env("OWNER_EMAIL")

    # --- Email (Gmail SMTP with an App Password) ---
    SMTP_HOST = _env("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT = int(_env("SMTP_PORT", "587"))
    SMTP_USER = _env("SMTP_USER")
    SMTP_PASSWORD = _env("SMTP_PASSWORD")

    # --- Google Sheet (published as CSV) ---
    SHEET_FISH_CSV_URL = _env("SHEET_FISH_CSV_URL")
    SHEET_HOTELS_CSV_URL = _env("SHEET_HOTELS_CSV_URL")
    SHEET_CACHE_SECONDS = int(_env("SHEET_CACHE_SECONDS", "300"))

    # --- Storage ---
    DATABASE_URL = _env("postgresql://neondb_owner:npg_RstD0GZ3HUBW@ep-misty-forest-be4dycoo-pooler.c-9.us-east-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require", "sqlite:///./fishbot.db")

    # --- Schedule ---
    TZ = ZoneInfo(_env("TIMEZONE", "Asia/Kolkata"))
    CUTOFF = _time(_env("CUTOFF_TIME", "23:00"))
    REPORT_AT = _time(_env("REPORT_TIME", "23:30"))
    REMINDER_AT = _time(_env("REMINDER_TIME", "22:30"))
    ENABLE_INTERNAL_SCHEDULER = _env("ENABLE_INTERNAL_SCHEDULER", "1") == "1"
    CRON_SECRET = _env("CRON_SECRET")                # protects /cron/* endpoints

    BUSINESS_NAME = _env("BUSINESS_NAME", "Fish Supply")
    MAX_KG_PER_ITEM = float(_env("MAX_KG_PER_ITEM", "200"))


settings = Settings()
