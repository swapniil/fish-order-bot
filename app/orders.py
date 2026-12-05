"""Order storage and the daily open/closed window."""
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, delete, insert, select, update

from .config import settings
from .db import confirmations, engine, job_runs, order_items, seen_messages, sessions, utcnow


# ---------- time window ----------
CLOCK = None  # tests can set this to a function returning a datetime


def now_local(now: datetime | None = None) -> datetime:
    if now is None:
        now = CLOCK() if CLOCK else datetime.now(settings.TZ)
    return now.astimezone(settings.TZ)


def order_date(now: datetime | None = None) -> str:
    """Orders placed on a calendar day (IST) belong to that day's report."""
    return now_local(now).date().isoformat()


def is_open(now: datetime | None = None) -> bool:
    n = now_local(now)
    if job_done("close", n.date().isoformat()):   # closed manually or by the 11 PM job
        return False
    return n.time() < settings.CUTOFF


# ---------- items ----------
@dataclass
class Item:
    id: int
    fish: str
    cut: str
    note: str
    qty_kg: float

    @property
    def label(self) -> str:
        name = f"{self.fish}: {self.note}" if self.note else self.fish
        return f"{name} ({self.cut})" if self.cut else name


def fmt_kg(q: float) -> str:
    return f"{q:g} kg"


def upsert_item(day, hotel_phone, hotel_name, fish, cut, note, qty):
    cond = and_(order_items.c.order_date == day, order_items.c.hotel_phone == hotel_phone,
                order_items.c.fish == fish, order_items.c.cut == cut, order_items.c.note == note)
    with engine().begin() as c:
        existing = c.execute(select(order_items.c.id).where(cond)).first()
        if existing:
            c.execute(update(order_items).where(order_items.c.id == existing.id)
                      .values(qty_kg=qty, hotel_name=hotel_name, updated_at=utcnow()))
            return "updated"
        c.execute(insert(order_items).values(order_date=day, hotel_phone=hotel_phone, hotel_name=hotel_name,
                                             fish=fish, cut=cut, note=note, qty_kg=qty))
        return "added"


def get_items(day, hotel_phone) -> list[Item]:
    with engine().connect() as c:
        rows = c.execute(select(order_items).where(and_(
            order_items.c.order_date == day, order_items.c.hotel_phone == hotel_phone))
            .order_by(order_items.c.id)).all()
    return [Item(r.id, r.fish, r.cut, r.note, r.qty_kg) for r in rows]


def set_qty(day, hotel_phone, item_id, qty):
    with engine().begin() as c:
        c.execute(update(order_items).where(and_(
            order_items.c.id == item_id, order_items.c.order_date == day,
            order_items.c.hotel_phone == hotel_phone)).values(qty_kg=qty, updated_at=utcnow()))


def remove_item(day, hotel_phone, item_id):
    with engine().begin() as c:
        c.execute(delete(order_items).where(and_(
            order_items.c.id == item_id, order_items.c.order_date == day,
            order_items.c.hotel_phone == hotel_phone)))


def clear_items(day, hotel_phone):
    with engine().begin() as c:
        c.execute(delete(order_items).where(and_(
            order_items.c.order_date == day, order_items.c.hotel_phone == hotel_phone)))
    unconfirm(day, hotel_phone)


def all_items(day) -> list:
    with engine().connect() as c:
        return c.execute(select(order_items).where(order_items.c.order_date == day)
                         .order_by(order_items.c.hotel_name, order_items.c.id)).all()


# ---------- confirmations ----------
def confirm(day, hotel_phone):
    with engine().begin() as c:
        c.execute(delete(confirmations).where(and_(
            confirmations.c.order_date == day, confirmations.c.hotel_phone == hotel_phone)))
        c.execute(insert(confirmations).values(order_date=day, hotel_phone=hotel_phone))


def unconfirm(day, hotel_phone):
    with engine().begin() as c:
        c.execute(delete(confirmations).where(and_(
            confirmations.c.order_date == day, confirmations.c.hotel_phone == hotel_phone)))


def confirmed_phones(day) -> set[str]:
    with engine().connect() as c:
        return {r.hotel_phone for r in c.execute(
            select(confirmations.c.hotel_phone).where(confirmations.c.order_date == day))}


# ---------- consolidation ----------
def consolidate(day):
    """Returns (fish_totals, hotel_breakdown).

    fish_totals:     {fish: {"total": kg, "cuts": {cut: kg}}}
    hotel_breakdown: {hotel_name: [(label, kg), ...]}
    """
    fish_totals: dict = defaultdict(lambda: {"total": 0.0, "cuts": defaultdict(float)})
    hotels: dict = defaultdict(list)
    for r in all_items(day):
        fish_key = f"{r.fish}: {r.note}" if r.note else r.fish
        fish_totals[fish_key]["total"] += r.qty_kg
        fish_totals[fish_key]["cuts"][r.cut or "-"] += r.qty_kg
        hotels[r.hotel_name].append((Item(r.id, r.fish, r.cut, r.note, r.qty_kg).label, r.qty_kg))
    return fish_totals, hotels


# ---------- chat sessions ----------
def get_session(phone) -> tuple[str, dict]:
    with engine().connect() as c:
        r = c.execute(select(sessions).where(sessions.c.phone == phone)).first()
    return (r.state, json.loads(r.data or "{}")) if r else ("idle", {})


def set_session(phone, state, data=None):
    data = json.dumps(data or {})
    with engine().begin() as c:
        if c.execute(select(sessions.c.phone).where(sessions.c.phone == phone)).first():
            c.execute(update(sessions).where(sessions.c.phone == phone)
                      .values(state=state, data=data, updated_at=utcnow()))
        else:
            c.execute(insert(sessions).values(phone=phone, state=state, data=data))


# ---------- dedupe / jobs ----------
def first_time_seen(message_id: str) -> bool:
    with engine().begin() as c:
        if c.execute(select(seen_messages).where(seen_messages.c.message_id == message_id)).first():
            return False
        c.execute(insert(seen_messages).values(message_id=message_id))
        return True


def job_done(job, day) -> bool:
    with engine().connect() as c:
        return c.execute(select(job_runs).where(and_(job_runs.c.job == job, job_runs.c.order_date == day))).first() is not None


def mark_job(job, day, detail="", replace=False):
    cond = and_(job_runs.c.job == job, job_runs.c.order_date == day)
    with engine().begin() as c:
        if not c.execute(select(job_runs).where(cond)).first():
            c.execute(insert(job_runs).values(job=job, order_date=day, detail=detail))
        elif replace:
            c.execute(update(job_runs).where(cond).values(detail=detail, ran_at=utcnow()))


def find_job_day(job, detail) -> str | None:
    with engine().connect() as c:
        r = c.execute(select(job_runs.c.order_date).where(and_(job_runs.c.job == job, job_runs.c.detail == detail))).first()
    return r.order_date if r else None


def recent_job_days(job, limit=2) -> list[str]:
    with engine().connect() as c:
        return [r.order_date for r in c.execute(
            select(job_runs.c.order_date).where(job_runs.c.job == job)
            .order_by(job_runs.c.order_date.desc()).limit(limit))]
