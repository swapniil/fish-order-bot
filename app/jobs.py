"""Scheduled jobs: 10:30 PM reminder, 11:00 PM close, 11:30 PM report."""
import logging
from datetime import datetime

from . import orders
from .catalog import get_hotels
from .config import settings
from .emailer import send_email
from .report import build_pdf
from .whatsapp import WhatsAppError, client

log = logging.getLogger(__name__)

# Meta error codes meaning "outside the 24-hour window, use a template"
REENGAGE_CODES = {131047, 131026, 470}


def summary_text(day: str) -> str:
    fish_totals, by_hotel = orders.consolidate(day)
    if not fish_totals:
        return f"No orders yet for {day}."
    lines = [f"*Totals for {day}* ({len(by_hotel)} hotels)"]
    for fish in sorted(fish_totals):
        v = fish_totals[fish]
        split = ", ".join(f"{c} {q:g}" for c, q in sorted(v["cuts"].items()) if c != "-")
        lines.append(f"• {fish}: *{round(v['total'], 3):g} kg*" + (f" ({split})" if split else ""))
    lines.append(f"\nGrand total: {round(sum(v['total'] for v in fish_totals.values()), 3):g} kg")
    return "\n".join(lines)


def send_reminders(force: bool = False) -> dict:
    day = orders.order_date()
    if orders.job_done("reminder", day) and not force:
        return {"skipped": "already sent"}
    cutoff = settings.CUTOFF.strftime("%I:%M %p").lstrip("0")
    ordered = {r.hotel_phone for r in orders.all_items(day)}
    sent, failed = [], []
    for h in get_hotels():
        if h.phone in ordered or h.phone == settings.OWNER_WHATSAPP:
            continue
        try:
            try:
                client().text(h.phone, f"Reminder 🐟 Please send today's fish order before {cutoff}. Reply *Hi* to start.")
            except WhatsAppError as e:
                if e.code in REENGAGE_CODES and settings.WA_REMINDER_TEMPLATE:
                    client().template(h.phone, settings.WA_REMINDER_TEMPLATE, settings.WA_TEMPLATE_LANG)
                else:
                    raise
            sent.append(h.name)
        except Exception as e:
            log.warning("Reminder to %s failed: %s", h.name, e)
            failed.append(h.name)
    orders.mark_job("reminder", day, f"sent={len(sent)} failed={len(failed)}")
    return {"sent": sent, "failed": failed}


def close_orders(force: bool = False) -> dict:
    day = orders.order_date()
    if orders.job_done("close", day):
        return {"skipped": "already closed"}
    now = orders.now_local()
    if not force and now.time() < settings.CUTOFF:
        return {"skipped": "before cut-off"}
    orders.mark_job("close", day, now.isoformat())
    # Send each hotel that ordered its final order (free: they messaged within 24h)
    notified = 0
    phones = {r.hotel_phone for r in orders.all_items(day)}
    for phone in phones:
        items = orders.get_items(day, phone)
        lines = "\n".join(f"• {it.label} – {orders.fmt_kg(it.qty_kg)}" for it in items)
        try:
            client().text(phone, f"🔒 Orders are now closed. Your final order for {day}:\n{lines}\n\nThank you!")
            notified += 1
        except Exception as e:
            log.warning("Close notice to %s failed: %s", phone, e)
    return {"closed": day, "notified": notified}


def send_report(force: bool = False, reason: str = "scheduled") -> dict:
    day = orders.order_date()
    if not force and orders.job_done("report", day):
        return {"skipped": "already sent"}
    if not orders.job_done("close", day) and orders.now_local().time() >= settings.CUTOFF:
        close_orders()
    final = orders.job_done("close", day)
    pdf = build_pdf(day, final=final)
    filename = f"fish-orders-{day}{'' if final else '-draft'}.pdf"
    caption = summary_text(day)
    result = {"day": day, "final": final, "whatsapp": None, "email": None}

    if settings.OWNER_WHATSAPP:
        try:
            media_id = client().upload_media(pdf, filename)
            try:
                client().document(settings.OWNER_WHATSAPP, media_id, filename, caption)
                result["whatsapp"] = "document"
            except WhatsAppError as e:
                if e.code in REENGAGE_CODES and settings.WA_REPORT_TEMPLATE:
                    client().template(settings.OWNER_WHATSAPP, settings.WA_REPORT_TEMPLATE, settings.WA_TEMPLATE_LANG, [
                        {"type": "header", "parameters": [
                            {"type": "document", "document": {"id": media_id, "filename": filename}}]},
                    ])
                    result["whatsapp"] = "template"
                else:
                    raise
        except Exception as e:
            log.exception("WhatsApp report failed")
            result["whatsapp"] = f"failed: {e}"

    if settings.OWNER_EMAIL:
        try:
            send_email(f"Fish orders for {day}" + ("" if final else " (draft)"), caption.replace("*", ""), pdf, filename)
            result["email"] = "sent"
        except Exception as e:
            log.exception("Email report failed")
            result["email"] = f"failed: {e}"

    delivered = result["whatsapp"] in ("document", "template") or result["email"] == "sent"
    if final and reason == "scheduled" and delivered:
        orders.mark_job("report", day, str(result))
    return result


def tick(now: datetime | None = None) -> dict:
    """Run whatever is due. Safe to call every few minutes (e.g. from a free cron service)."""
    now = orders.now_local(now)
    t = now.time()
    out = {}
    if t >= settings.REMINDER_AT and t < settings.CUTOFF:
        out["reminder"] = send_reminders()
    if t >= settings.CUTOFF:
        out["close"] = close_orders()
    if t >= settings.REPORT_AT:
        out["report"] = send_report()
    return out
