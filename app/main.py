"""Web server: WhatsApp webhook + cron endpoints."""
import hashlib
import hmac
import logging
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse

from . import bot, jobs, orders
from .config import settings
from .db import engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("fishbot")
_scheduler = None


@asynccontextmanager
async def lifespan(app):
    global _scheduler
    engine()  # create tables
    if settings.ENABLE_INTERNAL_SCHEDULER:
        from apscheduler.schedulers.background import BackgroundScheduler
        _scheduler = BackgroundScheduler(timezone=settings.TZ)
        _scheduler.add_job(jobs.tick, "cron", minute="*/5", id="tick", max_instances=1, coalesce=True)
        _scheduler.start()
        log.info("Internal scheduler started")
    yield
    if _scheduler:
        _scheduler.shutdown(wait=False)


app = FastAPI(title="Fish order bot", lifespan=lifespan)


@app.get("/")
def health():
    return {"ok": True, "order_date": orders.order_date(), "open": orders.is_open()}


# ---------- WhatsApp webhook ----------
@app.get("/webhook")
def verify(request: Request):
    p = request.query_params
    if p.get("hub.mode") == "subscribe" and settings.WA_VERIFY_TOKEN and \
            hmac.compare_digest(p.get("hub.verify_token", ""), settings.WA_VERIFY_TOKEN):
        return PlainTextResponse(p.get("hub.challenge", ""))
    raise HTTPException(403, "verification failed")


def _valid_signature(raw: bytes, header: str | None) -> bool:
    if not settings.WA_APP_SECRET:
        return True  # not configured (local testing)
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(settings.WA_APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[7:])


def extract_messages(payload: dict):
    """Yield (message_id, phone, text, reply_id) from a webhook payload."""
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for m in change.get("value", {}).get("messages", []) or []:
                text, reply_id = "", ""
                t = m.get("type")
                if t == "text":
                    text = m.get("text", {}).get("body", "")
                elif t == "interactive":
                    inter = m.get("interactive", {})
                    r = inter.get("button_reply") or inter.get("list_reply") or {}
                    reply_id, text = r.get("id", ""), r.get("title", "")
                elif t == "button":  # quick-reply button on a template
                    text = m.get("button", {}).get("text", "")
                yield m.get("id", ""), m.get("from", ""), text, reply_id, t


def extract_statuses(payload: dict):
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for st in change.get("value", {}).get("statuses", []) or []:
                yield st.get("id", ""), st.get("status", ""), st.get("errors")


def _process(payload: dict):
    for sid, status, errors in extract_statuses(payload):
        try:
            jobs.on_status(sid, status, errors)
        except Exception:
            log.exception("Failed handling status %s", sid)
    for mid, phone, text, reply_id, mtype in extract_messages(payload):
        try:
            if mid and not orders.first_time_seen(mid):
                continue
            if mtype not in ("text", "interactive", "button"):
                text = "menu"
            bot.handle(phone, text, reply_id)
        except Exception:
            log.exception("Failed handling message %s from %s", mid, phone)


@app.post("/webhook")
async def receive(request: Request, background: BackgroundTasks,
                  x_hub_signature_256: str | None = Header(default=None)):
    raw = await request.body()
    if not _valid_signature(raw, x_hub_signature_256):
        raise HTTPException(401, "bad signature")
    payload = await request.json()
    background.add_task(_process, payload)  # reply to Meta fast; work in background
    return Response(status_code=200)


# ---------- cron endpoints (for an external free cron service) ----------
def _check(secret: str):
    if not settings.CRON_SECRET or not hmac.compare_digest(secret or "", settings.CRON_SECRET):
        raise HTTPException(403, "bad secret")


@app.api_route("/cron/tick", methods=["GET", "POST"])
def cron_tick(secret: str = ""):
    _check(secret)
    return jobs.tick()


@app.api_route("/cron/report", methods=["GET", "POST"])
def cron_report(secret: str = "", force: bool = False):
    _check(secret)
    return jobs.send_report(force=force, reason="requested" if force else "scheduled")
