"""Build the nightly PDF: fish-wise totals for the market, then hotel-wise breakdown."""
import io
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import orders
from .catalog import get_hotels
from .config import settings

GRID = TableStyle([
    ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f4e79")),
    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
    ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ("ALIGN", (-1, 1), (-1, -1), "RIGHT"),
])


def _kg(q):
    return f"{round(q, 3):g}"


def build_pdf(day: str, final: bool = True) -> bytes:
    fish_totals, by_hotel = orders.consolidate(day)
    confirmed = orders.confirmed_phones(day)
    hotels = get_hotels()
    phone_by_name = {}
    for r in orders.all_items(day):
        phone_by_name[r.hotel_name] = r.hotel_phone

    ss = getSampleStyleSheet()
    small = ss["BodyText"]
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                            topMargin=15 * mm, bottomMargin=15 * mm,
                            title=f"Fish orders {day}")
    story = []
    when = datetime.now(settings.TZ).strftime("%d %b %Y, %I:%M %p")
    title = f"{settings.BUSINESS_NAME} – Orders for {datetime.fromisoformat(day).strftime('%d %b %Y')}"
    story.append(Paragraph(title, ss["Title"]))
    sub = f"Generated {when} IST" + ("" if final else " – <b>DRAFT, orders still open</b>")
    story.append(Paragraph(sub, small))
    grand = sum(v["total"] for v in fish_totals.values())
    story.append(Paragraph(
        f"Hotels ordered: <b>{len(by_hotel)}</b> of {len(hotels)} &nbsp;&nbsp; "
        f"Grand total: <b>{_kg(grand)} kg</b>", small))
    story.append(Spacer(1, 6 * mm))

    # 1. Market purchase list
    story.append(Paragraph("1. Market purchase (fish-wise totals)", ss["Heading2"]))
    if fish_totals:
        rows = [["Fish", "Cleaning style split", "Total kg"]]
        for fish in sorted(fish_totals):
            v = fish_totals[fish]
            split = ", ".join(f"{c} {_kg(q)}" for c, q in sorted(v["cuts"].items()) if c != "-") or "-"
            if "-" in v["cuts"] and len(v["cuts"]) > 1:
                split += f", unspecified {_kg(v['cuts']['-'])}"
            rows.append([Paragraph(fish, small), Paragraph(split, small), _kg(v["total"])])
        rows.append([Paragraph("<b>TOTAL</b>", small), "", _kg(grand)])
        t = Table(rows, colWidths=[50 * mm, 95 * mm, 30 * mm], repeatRows=1)
        t.setStyle(GRID)
        t.setStyle(TableStyle([("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e8eef5")),
                               ("FONTNAME", (-1, -1), (-1, -1), "Helvetica-Bold")]))
        story.append(t)
    else:
        story.append(Paragraph("No orders received.", small))
    story.append(Spacer(1, 6 * mm))

    # 2. Cleaning list: fish x cut
    if fish_totals:
        story.append(Paragraph("2. Cleaning list (fish and style)", ss["Heading2"]))
        rows = [["Fish", "Cleaning style", "kg"]]
        for fish in sorted(fish_totals):
            for cut, q in sorted(fish_totals[fish]["cuts"].items()):
                rows.append([fish, cut, _kg(q)])
        t = Table(rows, colWidths=[60 * mm, 85 * mm, 30 * mm], repeatRows=1)
        t.setStyle(GRID)
        story.append(t)
        story.append(Spacer(1, 6 * mm))

    # 3. Delivery: hotel-wise
    story.append(Paragraph("3. Hotel-wise delivery", ss["Heading2"]))
    for hotel in sorted(by_hotel):
        items = by_hotel[hotel]
        ok = phone_by_name.get(hotel) in confirmed
        head = f"<b>{hotel}</b> – {_kg(sum(q for _, q in items))} kg" + ("" if ok else " <font color='#b00'>(not confirmed)</font>")
        rows = [["Item", "kg"]] + [[Paragraph(label, small), _kg(q)] for label, q in items]
        t = Table(rows, colWidths=[145 * mm, 30 * mm], repeatRows=1)
        t.setStyle(GRID)
        story.append(KeepTogether([Paragraph(head, small), Spacer(1, 1.5 * mm), t, Spacer(1, 4 * mm)]))

    missing = [h.name for h in hotels if h.name not in by_hotel]
    if missing:
        story.append(Paragraph("Hotels with no order today", ss["Heading3"]))
        story.append(Paragraph(", ".join(sorted(missing)), small))

    doc.build(story)
    return buf.getvalue()
