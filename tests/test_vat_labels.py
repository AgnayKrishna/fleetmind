"""Prices exclude VAT: order prices, quotes, revenue and profit are before VAT and labelled "excl. VAT" wherever
the app shows them; an invoice uses that same price as its net amount and adds 21% VAT on top.
Run: AGENT_MODE=rules .venv/Scripts/python.exe -m pytest tests -q (build the frontend first)"""
import os
import re
import sys
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import invoices, quotes  # noqa: E402

SRC = ROOT / "frontend" / "src"


def src(rel):
    return (SRC / rel).read_text(encoding="utf-8")


def test_label_helper_says_excl_vat():
    fleet = src("lib/fleet.ts")
    assert "export const EXCL_VAT = 'excl. VAT'" in fleet
    assert re.search(r"export const net = .*\$\{eur\(v, digits\)\} \$\{EXCL_VAT\}", fleet)


def test_every_order_price_and_quote_is_labelled():
    orders = src("pages/Orders.tsx")
    assert "${net(planned)} revenue planned" in orders                        # board header
    assert "`Price ${net(e.price_eur)}" in orders                             # price and cost tooltip
    assert re.search(r"\{eur\(j\.price_eur\)\} <span[^>]*>\{EXCL_VAT\}", orders)  # each order card
    assert re.search(r"\{eur\(q\.price_eur\)\} <span[^>]*>\{EXCL_VAT\}", orders)  # quote calculator
    assert "net(q.profit_eur)" in orders
    whatif = src("components/WhatIf.tsx")
    assert "the customer pays about {net(res.revenue_eur)}" in whatif and "net(Math.abs(res.profit_eur))" in whatif
    reports = src("pages/Reports.tsx")
    assert "`revenue, ${EXCL_VAT}`" in reports and "`profit, ${EXCL_VAT}`" in reports
    assert "net(o.price_eur, 2)" in src("components/Invoices.tsx")
    # no order price, quote or revenue is shown with the bare euro formatter any more
    for rel, pattern in (("pages/Orders.tsx", r"eur\(planned\)|Price \$\{eur\("),
                         ("components/WhatIf.tsx", r"eur\(res\.revenue_eur\)"),
                         ("components/Invoices.tsx", r"\+ VAT`")):
        assert not re.search(pattern, src(rel)), (rel, pattern)


def test_label_is_in_the_built_app():
    from tests.test_frontend import bundle
    _, js = bundle()
    assert "excl. VAT" in js


def test_quoted_price_is_the_invoice_net_and_vat_goes_on_top():
    q = quotes.quote(dict(quotes.DEFAULTS), "truck_diesel", 100)
    order = {"id": "J9100", "pickup": "Riga depot (Kekava)", "dropoff": "Jelgava", "weight": 5000, "cargo": "pallets",
             "priority": "normal", "status": "delivered", "vehicle": "LV-T01",
             "data": {"price_eur": q["price_eur"], "customer": "Acme SIA"}}
    settings = {"company_name": "Test Freight SIA", "company_address": "Brivibas iela 1, Riga",
                "company_reg_no": "40003012345", "company_vat_no": "LV40003012345"}
    inv = invoices.build(order, settings, 1)
    assert inv["net"] == round(q["price_eur"], 2)
    assert inv["vat_rate"] == 0.21 and inv["vat"] == round(inv["net"] * 0.21, 2)
    assert inv["total"] == round(inv["net"] + inv["vat"], 2) > inv["net"]
