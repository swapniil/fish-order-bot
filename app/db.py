"""Database tables. Works with SQLite (local) or Postgres (hosted, e.g. Neon free tier)."""
from datetime import datetime, timezone

from sqlalchemy import (
    Column, DateTime, Float, Integer, MetaData, String, Table, Text, UniqueConstraint,
    create_engine,
)

from .config import settings

metadata = MetaData()


def utcnow():
    return datetime.now(timezone.utc)


# One line per (day, hotel, fish, cut). Re-adding the same fish + cut replaces the quantity.
order_items = Table(
    "order_items", metadata,
    Column("id", Integer, primary_key=True),
    Column("order_date", String(10), nullable=False, index=True),   # YYYY-MM-DD (IST)
    Column("hotel_phone", String(20), nullable=False, index=True),
    Column("hotel_name", String(120), nullable=False),
    Column("fish", String(80), nullable=False),
    Column("cut", String(80), nullable=False, default=""),
    Column("note", String(200), nullable=False, default=""),          # used for "Other"
    Column("qty_kg", Float, nullable=False),
    Column("updated_at", DateTime(timezone=True), default=utcnow, onupdate=utcnow),
    UniqueConstraint("order_date", "hotel_phone", "fish", "cut", "note", name="uq_item"),
)

# A hotel pressing "Confirm order" for a day.
confirmations = Table(
    "confirmations", metadata,
    Column("order_date", String(10), primary_key=True),
    Column("hotel_phone", String(20), primary_key=True),
    Column("confirmed_at", DateTime(timezone=True), default=utcnow),
)

# Chat state per phone (which step of the conversation they are on).
sessions = Table(
    "sessions", metadata,
    Column("phone", String(20), primary_key=True),
    Column("state", String(40), nullable=False, default="idle"),
    Column("data", Text, nullable=False, default="{}"),
    Column("updated_at", DateTime(timezone=True), default=utcnow, onupdate=utcnow),
)

# WhatsApp can deliver the same webhook twice; remember message ids we processed.
seen_messages = Table(
    "seen_messages", metadata,
    Column("message_id", String(128), primary_key=True),
    Column("seen_at", DateTime(timezone=True), default=utcnow),
)

# Jobs already done for a day (so the 11 PM / 11:30 PM steps run only once).
job_runs = Table(
    "job_runs", metadata,
    Column("job", String(40), primary_key=True),
    Column("order_date", String(10), primary_key=True),
    Column("ran_at", DateTime(timezone=True), default=utcnow),
    Column("detail", Text, nullable=False, default=""),
)

_engine = None


def engine():
    global _engine
    if _engine is None:
        url = settings.DATABASE_URL
        if url.startswith("postgres://"):
            url = "postgresql+psycopg://" + url[len("postgres://"):]
        elif url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
        _engine = create_engine(url, pool_pre_ping=True, future=True)
        metadata.create_all(_engine)
    return _engine


def reset_engine():
    """For tests."""
    global _engine
    _engine = None
