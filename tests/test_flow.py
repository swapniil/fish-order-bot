"""Simulates hotels chatting with the bot through a whole day, with a fake WhatsApp."""
import os
import tempfile
from datetime import datetime

import pytest

os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "t.db")
os.environ["OWNER_WHATSAPP"] = "919999900000"
os.environ["WA_TOKEN"] = ""
os.environ["ENABLE_INTERNAL_SCHEDULER"] = "0"
os.environ["CRON_SECRET"] = "s3cret"

from app import bot, catalog, db, jobs, orders  # noqa: E402
from app.config import settings  # noqa: E402
from app.whatsapp import FakeWhatsApp, set_client  # noqa: E402

H1, H2, STRANGER = "919800000001", "919800000002", "919800000099"


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    fish = tmp_path / "fish.csv"
    hotels = tmp_path / "hotels.csv"
    (tmp_path / "fish.csv").write_text(
        (catalog.DATA_DIR / "fish.csv").read_text(encoding="utf-8"), encoding="utf-8")
    hotels.write_text("name,phone,active\nHotel Mayur,9800000001,yes\nHotel Krishna,+91 98000 00002,yes\n"
                      "Hotel Deepa,9800000003,yes\nOld Hotel,9800000004,no\n")
    monkeypatch.setattr(catalog, "DATA_DIR", tmp_path)
    catalog.clear_cache()
    db.reset_engine()
    os.environ["DATABASE_URL"] = "sqlite:///" + str(tmp_path / "t.db")
    monkeypatch.setattr(settings, "DATABASE_URL", os.environ["DATABASE_URL"])
    set_time(20, 0)
    fake = FakeWhatsApp()
    set_client(fake)
    yield fake


def set_time(h, m, day=5):
    orders.CLOCK = lambda: datetime(2026, 12, day, h, m, tzinfo=settings.TZ)


def last(fake):
    return fake.sent[-1]


def say(phone, text="", rid=""):
    bot.handle(phone, text, rid)


def test_unregistered_number(setup):
    say(STRANGER, "hi")
    assert "not registered" in last(setup)["body"]


def test_menu_and_fish_list(setup):
    say(H1, "Hi")
    m = last(setup)
    assert m["kind"] == "list" and "Hotel Mayur" in m["body"]
    say(H1, rid="M:ADD")
    rows = last(setup)["rows"]
    assert [r[0] for r in rows][:3] == ["F:Pomfret", "F:Surmai", "F:Rawas"]
    assert len(rows) == 10 and rows[-1][0] == "F:Other"


def test_full_order_view_edit_confirm(setup):
    say(H1, "hi")
    say(H1, rid="M:ADD")
    say(H1, rid="F:Pomfret")
    assert last(setup)["kind"] == "buttons"
    assert [b[1] for b in last(setup)["buttons"]] == ["Head cut", "Full cut"]
    say(H1, rid="C:0")
    assert "How many kg" in last(setup)["body"]
    say(H1, "abc")
    assert "number" in last(setup)["body"]
    say(H1, "1")              # "1" is a quantity here, not a menu shortcut
    assert "Added: Pomfret (Head cut) – 1 kg" in last(setup)["body"]
    # single-style fish skips the style question
    say(H1, rid="M:ADD"); say(H1, rid="F:Rawas")
    assert "Rawas (रावस) – Full cut" in last(setup)["body"]
    say(H1, "5 kg")
    # same fish+style again replaces quantity
    say(H1, rid="M:ADD"); say(H1, rid="F:Pomfret"); say(H1, rid="C:0"); say(H1, "1.5")
    assert "Updated" in last(setup)["body"]
    # other fish
    say(H1, rid="M:ADD"); say(H1, rid="F:Other"); say(H1, "Halwa"); say(H1, "2")
    items = orders.get_items("2026-12-05", H1)
    assert [(i.label, i.qty_kg) for i in items] == [
        ("Pomfret (Head cut)", 1.5), ("Rawas (Full cut)", 5.0), ("Other: Halwa", 2.0)]
    # view
    say(H1, "view")
    assert "Not confirmed" in last(setup)["body"] and "Total: 8.5 kg" in last(setup)["body"]
    # confirm
    say(H1, rid="M:CONFIRM")
    assert "Confirmed" in last(setup)["body"]
    # edit -> change kg -> unconfirms
    say(H1, rid="M:EDIT")
    rid = last(setup)["rows"][1][0]
    say(H1, rid=rid)
    say(H1, rid="A:QTY:" + rid[2:]); say(H1, "4")
    assert orders.get_items("2026-12-05", H1)[1].qty_kg == 4
    assert H1 not in orders.confirmed_phones("2026-12-05")
    # remove
    say(H1, rid="A:DEL:" + rid[2:])
    assert len(orders.get_items("2026-12-05", H1)) == 2


def test_cancel_whole_order(setup):
    say(H2, rid="M:ADD"); say(H2, rid="F:Crab"); say(H2, "5")
    say(H2, "cancel")
    assert last(setup)["kind"] == "buttons"
    say(H2, rid="Y:CLEAR")
    assert orders.get_items("2026-12-05", H2) == []


def test_cutoff_reminder_close_and_report(setup, monkeypatch):
    say(H1, rid="M:ADD"); say(H1, rid="F:Pomfret"); say(H1, rid="C:0"); say(H1, "1")
    say(H1, rid="M:ADD"); say(H1, rid="F:Pomfret"); say(H1, rid="C:1"); say(H1, "2")
    say(H1, rid="M:CONFIRM")
    say(H2, rid="M:ADD"); say(H2, rid="F:Prawns"); say(H2, rid="C:1"); say(H2, "9")
    say(H2, rid="M:ADD"); say(H2, rid="F:Pomfret"); say(H2, rid="C:1"); say(H2, "0.5")

    set_time(22, 30)
    out = jobs.tick()
    assert out["reminder"]["sent"] == ["Hotel Deepa"]       # only hotel without an order
    assert jobs.tick()["reminder"] == {"skipped": "already sent"}

    set_time(23, 0)
    out = jobs.tick()
    assert out["close"]["notified"] == 2
    say(H1, "hi")
    assert "closed" in last(setup)["body"]
    say(H1, rid="M:ADD")
    assert "closed" in last(setup)["body"]
    assert len(orders.get_items("2026-12-05", H1)) == 2

    fish, hotels = orders.consolidate("2026-12-05")
    assert fish["Pomfret"]["total"] == 3.5
    assert dict(fish["Pomfret"]["cuts"]) == {"Head cut": 1, "Full cut": 2.5}

    emails = []
    monkeypatch.setattr(jobs, "send_email", lambda *a, **k: emails.append(a))
    monkeypatch.setattr(settings, "OWNER_EMAIL", "owner@example.com")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "x")
    set_time(23, 30)
    out = jobs.tick()
    assert out["report"]["whatsapp"] == "document" and out["report"]["email"] == "sent"
    doc = [m for m in setup.sent if m["kind"] == "document"][-1]
    assert doc["to"] == settings.OWNER_WHATSAPP and doc["filename"] == "fish-orders-2026-12-05.pdf"
    assert "Pomfret: *3.5 kg*" in doc["body"]
    assert emails and emails[0][2][:4] == b"%PDF"
    assert jobs.tick()["report"] == {"skipped": "already sent"}

    # next day opens again
    set_time(0, 5, day=6)
    say(H1, rid="M:ADD")
    assert last(setup)["kind"] == "list"


def test_owner_commands(setup):
    say(H1, rid="M:ADD"); say(H1, rid="F:Surmai"); say(H1, rid="C:0"); say(H1, "2")
    say(settings.OWNER_WHATSAPP, "summary")
    assert "Surmai: *2 kg* (Head cut 2)" in last(setup)["body"]
    say(settings.OWNER_WHATSAPP, "report")
    assert last(setup)["kind"] == "document" and "draft" in last(setup)["filename"]


def test_webhook_parsing_and_dedupe(setup):
    from fastapi.testclient import TestClient
    from app.main import app
    payload = {"entry": [{"changes": [{"value": {"messages": [
        {"id": "wamid.1", "from": H1, "type": "interactive",
         "interactive": {"type": "list_reply", "list_reply": {"id": "M:ADD", "title": "Add fish"}}}]}}]}]}
    with TestClient(app) as c:
        assert c.post("/webhook", json=payload).status_code == 200
        n = len(setup.sent)
        c.post("/webhook", json=payload)               # duplicate delivery ignored
        assert len(setup.sent) == n
        assert setup.sent[-1]["kind"] == "list"
        assert c.get("/cron/tick?secret=wrong").status_code == 403
        assert c.get("/cron/tick?secret=s3cret").status_code == 200


def test_pdf_builds(setup, tmp_path):
    from app.report import build_pdf
    say(H1, rid="M:ADD"); say(H1, rid="F:Bombil"); say(H1, "4")
    pdf = build_pdf("2026-12-05")
    assert pdf[:4] == b"%PDF"
    (tmp_path / "r.pdf").write_bytes(pdf)


def test_report_resent_when_owner_writes_if_not_delivered(setup):
    say(H1, rid="M:ADD"); say(H1, rid="F:Crab"); say(H1, "5")
    set_time(23, 30)
    out = jobs.tick()
    assert out["report"]["whatsapp"] == "document" and out["report"]["email"] is None  # email not set up
    first_id = setup.sent[-1]  # document
    docs = lambda: [m for m in setup.sent if m["kind"] == "document"]
    assert len(docs()) == 1
    # No "delivered" status came back (owner outside 24h window). Next morning owner says hi:
    set_time(7, 0, day=6)
    say(settings.OWNER_WHATSAPP, "hi")
    assert len(docs()) == 2 and docs()[-1]["filename"] == "fish-orders-2026-12-05.pdf"
    say(settings.OWNER_WHATSAPP, "summary")       # only resent once
    assert len(docs()) == 2


def test_report_not_resent_after_delivered_status(setup):
    from fastapi.testclient import TestClient
    from app.main import app
    say(H1, rid="M:ADD"); say(H1, rid="F:Crab"); say(H1, "5")
    set_time(23, 30)
    jobs.tick()
    wamid = f"fake.{len(setup.sent)}"
    status = {"entry": [{"changes": [{"value": {"statuses": [{"id": wamid, "status": "delivered"}]}}]}]}
    with TestClient(app) as c:
        c.post("/webhook", json=status)
    assert orders.job_done("report_delivered", "2026-12-05")
    set_time(7, 0, day=6)
    say(settings.OWNER_WHATSAPP, "summary")
    assert len([m for m in setup.sent if m["kind"] == "document"]) == 1
