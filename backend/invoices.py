"""Invoices for delivered orders (company admin only). Made only when the admin asks; never sent automatically.

An invoice has the seller's details from the Settings page (name, address, registration and VAT number), the
customer from the order, one line for the transport, Latvian VAT at 21% (PVN) and the totals. The order's price
(price_eur) is the price before VAT. Numbers run on per company: FM-<year>-0001, FM-<year>-0002, ... and an order
always keeps the number it got first. The printable page (to_html) is plain HTML that the browser prints or saves;
to_pdf makes the same invoice as a real PDF file (fpdf2, pure Python).
"""
import unicodedata
from datetime import date, timedelta
from html import escape
from pathlib import Path

from .untrusted import plain
from .words import day

VAT_RATE = 0.21               # Latvian standard VAT (PVN) rate
PAYMENT_DAYS = 14
CURRENCY = "EUR"
NEEDED = {"company_name": "company name", "company_address": "address", "company_reg_no": "registration number",
          "company_vat_no": "VAT number"}


def missing_details(settings):
    """What the Settings page still needs before an invoice can be made (a Latvian invoice must show them)."""
    return [label for key, label in NEEDED.items() if not str(settings.get(key) or "").strip()]


def number_for(seq, year, prefix="FM"):
    return f"{prefix}-{year}-{seq:04d}"


def build(order, settings, seq, issued=None):
    """order: a saved order row (with data = the job). Returns the invoice dict."""
    issued = issued or date.today()
    job = order.get("data") or {}
    net = round(float(job["price_eur"]), 2)
    vat = round(net * VAT_RATE, 2)
    place = lambda n: str(n).split(" (")[0]                        # noqa: E731  "Riga depot (Kekava)" -> "Riga depot"
    desc = plain(f"Road freight {place(order['pickup'])} to {place(order['dropoff'])}, {int(order['weight']):,} kg "
                 f"{order.get('cargo') or 'goods'}" + (", urgent" if order.get("priority") == "urgent" else "")
                 + f" (order {order['id']})")
    return {
        "number": number_for(seq, issued.year), "seq": seq, "order_id": order["id"],
        "issued": issued.isoformat(), "due": (issued + timedelta(days=PAYMENT_DAYS)).isoformat(),
        "currency": CURRENCY,
        "seller": {"name": plain(settings["company_name"]), "address": plain(settings["company_address"]),
                   "reg_no": settings["company_reg_no"], "vat_no": settings["company_vat_no"]},
        "buyer": {"name": plain(job.get("customer")) or "Customer (not given on the order)"},
        "lines": [{"description": desc, "quantity": 1, "unit_price": net, "net": net}],
        "net": net, "vat_rate": VAT_RATE, "vat": vat, "total": round(net + vat, 2),
        "sample": bool(job.get("sample")),
    }


def money(v):
    return f"{v:,.2f} {CURRENCY}".replace(",", " ")


def to_html(inv):
    """A printable invoice page (A4, black on white)."""
    e = lambda v: escape(str(v if v is not None else ""))           # noqa: E731
    s, b = inv["seller"], inv["buyer"]
    rows = "".join(f"<tr><td>{e(x['description'])}</td><td class=n>{x['quantity']}</td><td class=n>{money(x['unit_price'])}</td>"
                   f"<td class=n>{money(x['net'])}</td></tr>" for x in inv["lines"])
    sample = ("<p class=sample>Sample order from the FleetMind demo: not a real delivery.</p>" if inv.get("sample") else "")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Invoice {e(inv['number'])}</title>
<style>
  @page {{ size: A4; margin: 18mm; }}
  body {{ font: 14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; color: #111; background: #fff; margin: 0 auto; max-width: 760px; padding: 24px; }}
  h1 {{ font-size: 26px; margin: 0 0 4px; }}
  .top {{ display: flex; justify-content: space-between; gap: 24px; margin-bottom: 28px; }}
  .box h2 {{ font-size: 12px; text-transform: uppercase; letter-spacing: .06em; color: #555; margin: 0 0 4px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 18px; }}
  th, td {{ text-align: left; padding: 8px 6px; border-bottom: 1px solid #ccc; vertical-align: top; }}
  th {{ font-size: 12px; color: #555; }}
  .n {{ text-align: right; white-space: nowrap; }}
  .totals {{ margin-left: auto; width: 320px; margin-top: 12px; }}
  .totals td {{ border: 0; padding: 4px 6px; }}
  .totals .grand td {{ border-top: 2px solid #111; font-weight: 800; font-size: 16px; }}
  .muted {{ color: #555; }}
  .sample {{ border: 1px solid #b45309; color: #92400e; padding: 6px 10px; border-radius: 6px; }}
</style></head>
<body>
  {sample}
  <div class=top>
    <div class=box><h1>Invoice</h1><div class=muted>No. <b>{e(inv['number'])}</b></div>
      <div class=muted>Date {day(inv['issued'])} · Payment due {day(inv['due'])}</div></div>
    <div class=box style="text-align:right"><h2>From</h2><b>{e(s['name'])}</b><br>{e(s['address'])}<br>
      Reg. no. {e(s['reg_no'])}<br>VAT no. {e(s['vat_no'])}</div>
  </div>
  <div class=box><h2>Bill to</h2><b>{e(b['name'])}</b></div>
  <table><thead><tr><th>Description</th><th class=n>Qty</th><th class=n>Unit price</th><th class=n>Amount</th></tr></thead>
    <tbody>{rows}</tbody></table>
  <table class=totals>
    <tr><td>Total before VAT</td><td class=n>{money(inv['net'])}</td></tr>
    <tr><td>VAT (PVN) {round(inv['vat_rate'] * 100)}%</td><td class=n>{money(inv['vat'])}</td></tr>
    <tr class=grand><td>Total to pay</td><td class=n>{money(inv['total'])}</td></tr>
  </table>
  <p class=muted style="margin-top:28px">Order {e(inv['order_id'])}. Please quote the invoice number with your payment.</p>
</body></html>"""


# ---------- PDF ----------
# A Unicode font so Latvian letters (ā č ē ģ ī ķ ļ ņ š ū ž) print as they are: the first (regular, bold) pair found on
# this computer is used. Without one, the built-in Helvetica is used and letters it lacks lose their accent (ā -> a).
FONT_FILES = (
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ("/usr/share/fonts/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
)
INK, MUTED, AMBER = (17, 17, 17), (85, 85, 85), (146, 64, 14)


def _latin1(text):
    """Text the built-in PDF fonts can show: letters outside Latin-1 keep their base letter (ā -> a, ļ -> l)."""
    return "".join(c if ord(c) < 256 else
                   unicodedata.normalize("NFKD", c).encode("latin-1", "ignore").decode("latin-1") for c in str(text))


def _set_up_font(pdf, fonts):
    for regular, bold in fonts:
        if Path(regular).is_file() and Path(bold).is_file():
            try:
                pdf.add_font("inv", "", regular)
                pdf.add_font("inv", "B", bold)
                return "inv", str
            except Exception:        # a broken font file: try the next one
                continue
    return "helvetica", _latin1


def to_pdf(inv, fonts=FONT_FILES, compress=True):
    """The invoice as PDF bytes (A4), with the same content as the printable page (to_html)."""
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos
    from fpdf.fonts import FontFace

    pdf = FPDF(format="A4", unit="mm")
    pdf.set_compression(compress)
    pdf.set_margins(18, 18, 18)
    pdf.set_auto_page_break(True, 18)
    family, t = _set_up_font(pdf, fonts)
    pdf.set_title(t(f"Invoice {inv['number']}"))
    pdf.set_author(t(inv["seller"]["name"]))
    pdf.set_creator("FleetMind")
    pdf.add_page()
    width, left = pdf.epw, pdf.l_margin
    s, b = inv["seller"], inv["buyer"]

    def style(size=10, bold=False, color=INK):
        pdf.set_font(family, "B" if bold else "", size)
        pdf.set_text_color(*color)

    def line(text, h=5.5, **kw):
        style(**kw)
        pdf.cell(0, h, t(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    if inv.get("sample"):
        style(10, color=AMBER)
        pdf.set_draw_color(*AMBER)
        pdf.cell(0, 8, t("Sample order from the FleetMind demo: not a real delivery."), border=1,
                 new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(4)

    top = pdf.get_y()                                   # left: title, number, dates
    line("Invoice", h=10, size=22, bold=True)
    style(10, color=MUTED)
    pdf.write(5.5, t("No. "))
    style(10, bold=True)
    pdf.write(5.5, t(inv["number"]))
    pdf.ln(5.5)
    line(f"Date {day(inv['issued'])} · Payment due {day(inv['due'])}", color=MUTED)
    below_left = pdf.get_y()

    pdf.set_xy(left + width / 2, top)                   # right: the seller
    style(8, bold=True, color=MUTED)
    pdf.cell(width / 2, 5, "FROM", align="R", new_x=XPos.LEFT, new_y=YPos.NEXT)
    style(10, bold=True)
    pdf.multi_cell(width / 2, 5.5, t(s["name"]), align="R", new_x=XPos.LEFT, new_y=YPos.NEXT)
    style(10)
    for text in (s["address"], f"Reg. no. {s['reg_no']}", f"VAT no. {s['vat_no']}"):
        pdf.multi_cell(width / 2, 5.5, t(text), align="R", new_x=XPos.LEFT, new_y=YPos.NEXT)
    pdf.set_xy(left, max(below_left, pdf.get_y()) + 8)

    line("BILL TO", h=5, size=8, bold=True, color=MUTED)
    style(10, bold=True)
    pdf.multi_cell(0, 5.5, t(b["name"]), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(5)

    style(10)
    pdf.set_draw_color(204, 204, 204)
    with pdf.table(col_widths=(width - 90, 22, 34, 34), text_align=("LEFT", "RIGHT", "RIGHT", "RIGHT"),
                   borders_layout="HORIZONTAL_LINES", line_height=6, padding=1.5,
                   headings_style=FontFace(emphasis="BOLD", color=MUTED, size_pt=8)) as table:
        table.row([t("Description"), "Qty", t("Unit price"), t("Amount")])
        for x in inv["lines"]:
            table.row([t(x["description"]), str(x["quantity"]), t(money(x["unit_price"])), t(money(x["net"]))])
    pdf.ln(4)

    box, label_w = 84, 52                              # totals, on the right
    rows = [("Total before VAT", money(inv["net"]), False),
            (f"VAT (PVN) {round(inv['vat_rate'] * 100)}%", money(inv["vat"]), False),
            ("Total to pay", money(inv["total"]), True)]
    for label, value, grand in rows:
        if grand:
            pdf.set_draw_color(*INK)
            pdf.set_line_width(0.5)
            pdf.line(left + width - box, pdf.get_y() + 1, left + width, pdf.get_y() + 1)
            pdf.set_line_width(0.2)
            pdf.ln(2)
        style(12 if grand else 10, bold=grand)
        pdf.set_x(left + width - box)
        pdf.cell(label_w, 7, t(label))
        pdf.cell(box - label_w, 7, t(value), align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.ln(10)
    style(10, color=MUTED)
    pdf.multi_cell(0, 5.5, t(f"Order {inv['order_id']}. Please quote the invoice number with your payment."),
                   new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    return bytes(pdf.output())
