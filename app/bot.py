"""The WhatsApp conversation: pick fish -> cleaning style -> kg, then view / edit / confirm."""
import logging
import re

from . import orders
from .catalog import find_fish, get_fish, hotel_by_phone, normalize_phone
from .config import settings
from .whatsapp import client

log = logging.getLogger(__name__)

MENU_WORDS = {"hi", "hii", "hello", "hey", "menu", "start", "order", "namaste", "namaskar", "नमस्कार", "हाय"}
PAGE = 9  # fish per list page (WhatsApp lists allow 10 rows; 1 kept for "More")


# ---------------- entry point ----------------
def handle(phone: str, text: str = "", reply_id: str = ""):
    phone = normalize_phone(phone)
    word = (text or "").strip().lower()

    if phone == normalize_phone(settings.OWNER_WHATSAPP):
        from . import jobs
        jobs.resend_undelivered_reports()   # owner just opened the 24h window
        if _owner_command(phone, word):
            return

    hotel = hotel_by_phone(phone)
    if not hotel:
        client().text(phone, f"Sorry, this number is not registered with {settings.BUSINESS_NAME}. "
                             "Please contact us to be added.")
        return

    day = orders.order_date()
    state, data = orders.get_session(phone)

    # Viewing is allowed anytime; everything else needs the window to be open.
    if reply_id == "M:VIEW" or word in ("view", "my order"):
        return show_order(phone, day, hotel.name)

    if not orders.is_open():
        orders.set_session(phone, "idle")
        items = orders.get_items(day, phone)
        msg = (f"Orders for today are closed (cut-off {settings.CUTOFF.strftime('%I:%M %p')}). "
               "You can place tomorrow's order from 12:00 AM.")
        if items:
            msg += "\n\n" + _order_text(items, day, phone)
        client().text(phone, msg)
        return

    # Global commands / menu buttons
    if reply_id.startswith("M:") or word in MENU_WORDS | {"add", "edit", "change", "confirm", "cancel"}:
        cmd = reply_id[2:] if reply_id.startswith("M:") else {
            "add": "ADD", "edit": "EDIT", "change": "EDIT", "confirm": "CONFIRM", "cancel": "CLEAR",
        }.get(word, "MENU")
        return _menu_command(phone, day, hotel.name, cmd)

    if reply_id.startswith("F:"):
        return choose_fish(phone, reply_id[2:])
    if reply_id.startswith("P:"):
        return send_fish_list(phone, int(reply_id[2:]))
    if reply_id.startswith("C:"):
        return choose_cut(phone, data, int(reply_id[2:]))
    if reply_id.startswith("I:"):
        return choose_item(phone, day, int(reply_id[2:]))
    if reply_id.startswith("A:QTY:"):
        orders.set_session(phone, "edit_qty", {"item_id": int(reply_id[6:])})
        return client().text(phone, "Type the new quantity in kg (for example 2.5).")
    if reply_id.startswith("A:DEL:"):
        orders.remove_item(day, phone, int(reply_id[6:]))
        orders.unconfirm(day, phone)
        orders.set_session(phone, "idle")
        client().text(phone, "Item removed.")
        return show_order(phone, day, hotel.name)
    if reply_id == "Y:CLEAR":
        orders.clear_items(day, phone)
        orders.set_session(phone, "idle")
        return _after_change(phone, "Your order for today has been cancelled.")

    # Free text depending on where they are in the flow
    if state == "ask_other":
        name = (text or "").strip()[:60]
        if not name:
            return client().text(phone, "Please type the fish name.")
        orders.set_session(phone, "ask_qty", {"fish": "Other", "cut": "", "note": name})
        return client().text(phone, f"How many kg of *{name}*? Type a number, e.g. 2 or 1.5")

    if state == "ask_qty":
        return save_qty(phone, day, hotel.name, data, word)

    if state == "edit_qty":
        qty = _parse_kg(word)
        if qty is None:
            return client().text(phone, _qty_error())
        orders.set_qty(day, phone, data["item_id"], qty)
        orders.unconfirm(day, phone)
        orders.set_session(phone, "idle")
        return _after_change(phone, f"Quantity changed to {orders.fmt_kg(qty)}.")

    return send_menu(phone, hotel.name)


# ---------------- menu ----------------
def send_menu(phone, hotel_name, intro=""):
    orders.set_session(phone, "idle")
    cutoff = settings.CUTOFF.strftime("%I:%M %p").lstrip("0")
    body = (intro + "\n\n" if intro else "") + (
        f"Hello {hotel_name} 🙏\nPlace or change today's fish order until *{cutoff}*.\nWhat would you like to do?")
    client().list(phone, body, "Menu", [
        ("M:ADD", "Add fish", "Pick a fish, cleaning style and kg"),
        ("M:VIEW", "View my order", "See today's order"),
        ("M:EDIT", "Change / remove item", "Edit kg or remove a fish"),
        ("M:CONFIRM", "Confirm order", "Tell us your order is final"),
        ("M:CLEAR", "Cancel whole order", "Remove everything for today"),
    ], header=settings.BUSINESS_NAME)


def _menu_command(phone, day, hotel_name, cmd):
    if cmd == "ADD":
        return send_fish_list(phone, 0)
    if cmd == "VIEW":
        return show_order(phone, day, hotel_name)
    if cmd == "EDIT":
        return send_edit_list(phone, day)
    if cmd == "CONFIRM":
        return do_confirm(phone, day)
    if cmd == "CLEAR":
        if not orders.get_items(day, phone):
            return send_menu(phone, hotel_name, "You have no order today.")
        return client().buttons(phone, "Cancel your whole order for today?",
                                [("Y:CLEAR", "Yes, cancel all"), ("M:MENU", "No, keep it")])
    return send_menu(phone, hotel_name)


# ---------------- add flow ----------------
def send_fish_list(phone, page=0):
    fish = get_fish()
    if len(fish) <= 10:
        chunk, more = fish, False
    else:
        chunk = fish[page * PAGE:(page + 1) * PAGE]
        more = (page + 1) * PAGE < len(fish)
    rows = [(f"F:{f.name}", f.label, ", ".join(f.cuts)) for f in chunk]
    if more:
        rows.append((f"P:{page + 1}", "More fish ➡️", ""))
    orders.set_session(phone, "choose_fish")
    client().list(phone, "Which fish?", "Choose fish", rows)


def choose_fish(phone, name):
    fish = find_fish(name)
    if not fish:
        return send_fish_list(phone)
    if fish.is_other:
        orders.set_session(phone, "ask_other")
        return client().text(phone, "Type the name of the fish you need.")
    if len(fish.cuts) <= 1:
        cut = fish.cuts[0] if fish.cuts else ""
        orders.set_session(phone, "ask_qty", {"fish": fish.name, "cut": cut, "note": ""})
        what = f"{fish.label}" + (f" – {cut}" if cut else "")
        return client().text(phone, f"How many kg of *{what}*? Type a number, e.g. 2 or 1.5")
    orders.set_session(phone, "choose_cut", {"fish": fish.name})
    opts = [(f"C:{i}", c) for i, c in enumerate(fish.cuts)]
    if len(opts) <= 3:
        return client().buttons(phone, f"{fish.label}: which cleaning style?", opts)
    return client().list(phone, f"{fish.label}: which cleaning style?", "Choose style",
                         [(i, t, "") for i, t in opts])


def choose_cut(phone, data, idx):
    fish = find_fish(data.get("fish", ""))
    if not fish or idx >= len(fish.cuts):
        return send_fish_list(phone)
    cut = fish.cuts[idx]
    orders.set_session(phone, "ask_qty", {"fish": fish.name, "cut": cut, "note": ""})
    client().text(phone, f"How many kg of *{fish.label} – {cut}*? Type a number, e.g. 2 or 1.5")


def save_qty(phone, day, hotel_name, data, word):
    qty = _parse_kg(word)
    if qty is None:
        return client().text(phone, _qty_error())
    result = orders.upsert_item(day, phone, hotel_name, data["fish"], data.get("cut", ""), data.get("note", ""), qty)
    orders.unconfirm(day, phone)
    orders.set_session(phone, "idle")
    label = orders.Item(0, data["fish"], data.get("cut", ""), data.get("note", ""), qty).label
    verb = "Updated" if result == "updated" else "Added"
    _after_change(phone, f"✅ {verb}: {label} – {orders.fmt_kg(qty)}")


def _after_change(phone, msg):
    client().buttons(phone, msg + "\n\nAnything else?", [
        ("M:ADD", "Add more fish"), ("M:VIEW", "View order"), ("M:CONFIRM", "Confirm order")])


# ---------------- view / edit / confirm ----------------
def _order_text(items, day, phone):
    lines = [f"{i}. {it.label} – {orders.fmt_kg(it.qty_kg)}" for i, it in enumerate(items, 1)]
    total = sum(it.qty_kg for it in items)
    status = "✅ Confirmed" if phone in orders.confirmed_phones(day) else "📝 Not confirmed yet"
    return f"*Your order for {day}*\n" + "\n".join(lines) + f"\n\nTotal: {orders.fmt_kg(round(total, 3))}\nStatus: {status}"


def show_order(phone, day, hotel_name):
    items = orders.get_items(day, phone)
    if not items:
        if orders.is_open():
            return send_menu(phone, hotel_name, "You have no order for today yet.")
        return client().text(phone, "You have no order for today.")
    if not orders.is_open():
        return client().text(phone, _order_text(items, day, phone))
    client().buttons(phone, _order_text(items, day, phone), [
        ("M:ADD", "Add more fish"), ("M:EDIT", "Change / remove"), ("M:CONFIRM", "Confirm order")])


def send_edit_list(phone, day):
    items = orders.get_items(day, phone)
    if not items:
        return client().text(phone, "You have no items to change. Send *Hi* to add fish.")
    orders.set_session(phone, "choose_item")
    rows = [(f"I:{it.id}", it.label, orders.fmt_kg(it.qty_kg)) for it in items[:10]]
    client().list(phone, "Which item do you want to change?", "Choose item", rows)


def choose_item(phone, day, item_id):
    item = next((i for i in orders.get_items(day, phone) if i.id == item_id), None)
    if not item:
        return send_edit_list(phone, day)
    client().buttons(phone, f"{item.label} – {orders.fmt_kg(item.qty_kg)}", [
        (f"A:QTY:{item.id}", "Change kg"), (f"A:DEL:{item.id}", "Remove"), ("M:MENU", "Back")])


def do_confirm(phone, day):
    items = orders.get_items(day, phone)
    if not items:
        return client().text(phone, "Your order is empty. Send *Hi* to add fish.")
    orders.confirm(day, phone)
    cutoff = settings.CUTOFF.strftime("%I:%M %p").lstrip("0")
    client().text(phone, _order_text(items, day, phone) +
                  f"\n\n🙏 Thank you! You can still change it until {cutoff}. Send *Hi* for the menu.")


# ---------------- owner ----------------
def _owner_command(phone, word) -> bool:
    from . import jobs  # avoid import cycle
    if word in ("report", "report now"):
        jobs.send_report(force=True, reason="requested")
        return True
    if word in ("summary", "total", "totals"):
        client().text(phone, jobs.summary_text(orders.order_date()))
        return True
    if word == "close now":
        jobs.close_orders(force=True)
        client().text(phone, "Orders closed for today.")
        return True
    if word in ("owner", "admin", "owner help"):
        client().text(phone, "Owner commands:\n• *summary* – today's totals so far\n"
                             "• *report* – send the PDF report now\n• *close now* – close today's orders early")
        return True
    return False


# ---------------- helpers ----------------
def _parse_kg(word: str):
    w = (word or "").lower().replace(",", ".").strip()
    w = re.sub(r"\s*(kgs?|kilo|kilos|किलो)\s*$", "", w)
    try:
        q = float(w)
    except ValueError:
        return None
    if q <= 0 or q > settings.MAX_KG_PER_ITEM:
        return None
    return round(q, 3)


def _qty_error():
    return f"Please type the quantity in kg as a number, e.g. 2 or 1.5 (max {settings.MAX_KG_PER_ITEM:g})."
