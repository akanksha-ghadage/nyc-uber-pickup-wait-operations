"""Create the one-page operations recommendation for the delivered TLC study."""
from pathlib import Path
import json

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph

ROOT = Path(__file__).resolve().parents[1]
summary = json.loads((ROOT / "data" / "analysis_summary.json").read_text(encoding="utf-8"))
slot = summary["priority_hotspot"]
if (slot["zone_id"], slot["day_type"], slot["pickup_hour"]) != (132, "Weekday", 21):
    raise ValueError("Update the recommendation's investigation plan for the newly ranked slot.")

navy, muted, teal, pale, border = map(HexColor, ["#18313a", "#4c646d", "#19776c", "#eaf5ef", "#d6e5df"])
target = ROOT / "docs" / "operations_recommendation.pdf"
pdf = canvas.Canvas(str(target), pagesize=letter)
pdf.setTitle("Investigate weekday evening pickups at JFK Airport")
pdf.setAuthor("NYC TLC Uber pickup wait analysis")
left, width = 47, 518


def text(content, x, top, available, *, font="Helvetica", size=10.5, leading=15, ink=navy):
    style = ParagraphStyle("copy", fontName=font, fontSize=size, leading=leading, textColor=ink)
    paragraph = Paragraph(content, style)
    _, height = paragraph.wrap(available, 792)
    paragraph.drawOn(pdf, x, top - height)
    return top - height


def section(title, content, y):
    y = text(title, left, y, width, font="Helvetica-Bold", size=13.6, leading=16)
    return text(content, left, y - 5, width) - 16


text("PICKUP OPERATIONS RECOMMENDATION", left, 748, width, font="Helvetica-Bold", size=9.5, leading=12, ink=teal)
text("Investigate 9 p.m. pickups at JFK", left, 723, width, font="Helvetica-Bold", size=27, leading=33)
text("Weekdays 21:00-22:00 local time, January 2025", left, 683, width, size=12, leading=15, ink=muted)
pdf.setFillColor(pale)
pdf.roundRect(left, 572, width, 91, 8, fill=1, stroke=0)
for x, value, label, detail in [
    (62, f"{slot['delay_share']:.2%}", "JFK delay share", f"{slot['delayed_trips']:,} / {slot['valid_trips']:,} valid trips"),
    (243, f"{slot['peer_delay_share']:.2%}", "Other Queens zones", f"{slot['peer_delayed_trips']:,} / {slot['peer_valid_trips']:,} valid trips"),
    (426, f"{slot['weeks_pattern']} of {slot['weeks_comparable']}", "Weeks with the pattern", "Same day type and hour"),
]:
    text(value, x, 648, 130, font="Helvetica-Bold", size=22, leading=25, ink=teal)
    text(label, x, 618, 128, font="Helvetica-Bold", size=9.7, leading=12)
    text(detail, x, 602, 135, size=8.4, leading=11, ink=muted)

y = section("Why this slot deserves investigation",
            f"The JFK slot had the most delayed trips among the {summary['ranking']['baseline_hotspots']} "
            f"recurring January hotspots. Its median was {slot['median_wait_min']:.1f} minutes and its 90th "
            f"percentile was {slot['p90_wait_min']:.1f} minutes. The share exceeded the matched Queens baseline "
            f"by {(slot['delay_share']-slot['peer_delay_share'])*100:.2f} percentage points. Removing "
            f"{slot['extreme_trips']} waits over 60 minutes left the slot first, at "
            f"{slot['delay_share_without_extremes']:.2%}.", 550)
y = section("What to collect",
            "Pull request, offer, acceptance, reassignment, driver-arrival and pickup timestamps linked by trip ID. "
            "Request scheduled-booking flags and promised pickup times, terminal and pickup-point IDs, active "
            "vehicles and airport queue counts, and request outcomes including cancellations. Use flight arrivals "
            "and temporary pickup restrictions as timing context.", y)
y = section("How to diagnose it",
            "Review JFK weekday requests around 21:00, including requests preceding the pickup window, and use "
            "weekday 20:00-21:00 at JFK and the same-hour Queens comparison for context. Split on-demand and "
            "scheduled trips. Measure time from request to match, match to driver arrival, and arrival to pickup, "
            "by terminal and in 15-minute intervals. Report the rate, numbers of affected trips and the relevant "
            "denominator for each comparison.", y)
y = section("What would justify an operational test",
            "Look for the same stage to account for the excessive waits on multiple dates and in the relevant "
            "terminal or pickup area. Use that result to choose the intervention and track delayed pickups and "
            "cancellations during the test. The TLC extract records trips that occurred and cannot identify "
            "cancellations, scheduled bookings, or the cause of a long wait.", y)
assert y > 69

pdf.setStrokeColor(border)
pdf.line(left, 65, left + width, 65)
text('Project threshold: request-to-pickup time strictly over 10 minutes. '
     '<link href="https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page" color="#19776c">NYC TLC Trip Record Data</link>.',
     left, 52, width, size=8.3, leading=11, ink=muted)
pdf.showPage()
pdf.save()
print(target)
