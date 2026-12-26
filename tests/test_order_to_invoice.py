"""A brand new live company on its way from the setup to an invoice, and the faults it met there: the customer on an order,
where a quote starts, what a breakdown costs, a problem report without a connection."""
import json
import re
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest
from test_company_setup import _offline, add, client, live, simulated, yard  # noqa: F401 - fixtures

from backend import invoices, sim
from backend.data import LOCATIONS

ROOT = Path(__file__).resolve().parent.parent
DETAILS = {"company_name": "Jaunais Ceļš SIA", "company_address": "Brīvības iela 1, Rīga", "company_reg_no": "40003012345",
           "company_vat_no": "LV40003012345"}
SHORT = {"pickup": "OGRE", "dropoff": "CESIS", "weight": 5000}


def bundle(page):
    from tests.test_frontend import bundle as read
    return read(page)[1]


def ready(live, trucks=1):  # noqa: F811
    """The company set up by hand like its admin does it: (tenant, admin, tag, its depot)."""
    t, tag = live
    c = client(f"{tag}-logistics_admin")
    home = yard(c)
    for n in range(1, trucks + 1):
        assert add(c, "vehicles", id=f"NC-{n}", type="truck_diesel", home_depot=home).status_code == 200
    assert add(c, "drivers", name="Ilze Test", vehicle_id="NC-1").status_code == 200
    assert c.post("/api/settings", json=DETAILS).status_code == 200
    r = c.post("/api/users/" + f"{tag}-driver", json={"role": "driver", "vehicle_id": "NC-1"})
    assert r.status_code == 200, r.text
    return t, c, tag, home


# ---------------- the whole way ----------------
def test_from_the_setup_to_the_invoice(live, monkeypatch):  # noqa: F811
    t, c, tag, home = ready(live)
    assert c.post("/api/setup/finish").json()["ok"]
    dispatcher, driver = client(f"{tag}-employee"), client(f"{tag}-driver")
    quoted = c.get("/api/quote", params={"pickup": home, "dropoff": "CESIS", "weight": 5000}).json()["quote"]["price_eur"]
    r = dispatcher.post("/api/orders", json={"pickup": home, "dropoff": "CESIS", "weight": 5000, "cargo": "pallets",
                                             "customer": "Ķekavas Būvnieks SIA", "deadline": "23:30"})
    assert r.status_code == 200 and "price" not in r.text, r.text
    jid = r.json()["job"]["id"]
    job = t.world.jobs[jid]
    assert job["customer"] == "Ķekavas Būvnieks SIA" and sim.clock_str(job["window_end"]).endswith("23:30")
    assert job["price_eur"] == quoted
    assert c.post("/api/invoices", json={"order_id": jid}).status_code == 409, "not delivered yet"
    assert dispatcher.post(f"/api/orders/{jid}/assign", json={"vehicle_id": "NC-1"}).json()["ok"]
    for step in ("arrived", "loaded", "arrived"):
        assert driver.post("/api/driver/action", json={"action": step}).status_code == 200, step
    done = {"action": "delivered", "proof": {"receiver": "Juris", "signed": True}}
    assert driver.post("/api/driver/action", json=done).status_code == 200
    assert driver.post("/api/driver/action", json=done).status_code == 409, "only once"

    listed = c.get("/api/invoices").json()
    assert listed["missing"] == [] and [(o["order_id"], o["customer"], o["price_eur"], o["sample"]) for o in listed["ready"]] \
        == [(jid, "Ķekavas Būvnieks SIA", quoted, False)]
    assert dispatcher.post("/api/invoices", json={"order_id": jid}).status_code == 403
    inv = c.post("/api/invoices", json={"order_id": jid}).json()["invoice"]
    today = date.today()
    assert inv["number"] == f"FM-{today.year}-0001" and inv["buyer"]["name"] == "Ķekavas Būvnieks SIA"
    assert (inv["issued"], inv["due"]) == (today.isoformat(), (today + timedelta(days=14)).isoformat())
    assert inv["net"] == quoted and inv["vat"] == round(quoted * 0.21, 2) and inv["total"] == round(quoted * 1.21, 2)
    assert inv["seller"]["name"] == "Jaunais Ceļš SIA" and not inv["sample"]
    assert "Our yard to Cesis, 5,000 kg pallets" in inv["lines"][0]["description"]
    pdf = c.get(f"/api/invoices/{inv['number']}.pdf")
    assert pdf.headers["content-type"] == "application/pdf" and pdf.content.startswith(b"%PDF-")
    text = invoices.to_pdf(inv, fonts=(), compress=False).decode("latin-1")            # the same, in letters a test can read
    for needle in (inv["number"], "Kekavas Buvnieks SIA", "VAT \\(PVN\\) 21%", f"Payment due {inv['due']}",
                   invoices.money(inv["net"]), invoices.money(inv["vat"]), invoices.money(inv["total"])):
        assert needle in text, needle


# ---------------- 1. the customer on a new order ----------------
def test_customer_and_deadline_are_optional(live):  # noqa: F811
    t, c, _, _ = ready(live)
    assert c.post("/api/orders", json=SHORT | {"deadline": "25:00"}).status_code == 422
    r = c.post("/api/orders", json=SHORT).json()
    assert r["ok"] and "customer" not in t.world.jobs[r["job"]["id"]]


def test_the_new_order_form_has_both_fields():
    page = (ROOT / "frontend/src/pages/Orders.tsx").read_text(encoding="utf-8")
    form = page[page.index("function NewOrderDialog"):page.index("interface QuoteResult")]
    for needle in ("set('customer')", "set('deadline')", "customer: f.customer.trim() || undefined", "deadline: f.deadline.trim() || undefined"):
        assert needle in form, needle
    assert "Customer (optional" in bundle("/")


# ---------------- 2. where a quote starts ----------------
def test_a_quote_starts_from_the_companys_own_depot(live):  # noqa: F811
    t, tag = live
    c = client(f"{tag}-logistics_admin")

    def depot():
        b = c.get("/api/orders/board").json()
        assert b["depot"] is None or b["depot"] in {p["key"] for p in b["places"]}
        return b["depot"]
    assert depot() is None, "nothing made up"
    first = yard(c)
    second = yard(c, "Second yard")
    assert depot() == first
    add(c, "vehicles", id="NC-1", type="truck_diesel", home_depot=second)
    assert depot() == second, "where its vehicles live"
    assert "useState({ pickup: depot," in (ROOT / "frontend/src/pages/Orders.tsx").read_text(encoding="utf-8")


def test_the_hidden_sample_depot_is_refused(live):  # noqa: F811
    t, c, _, _ = ready(live)
    q = {"pickup": "RIGA_DEPOT", "dropoff": "CESIS", "weight": 5000}
    assert c.get("/api/quote", params=q).status_code == 422
    assert c.get("/api/whatif", params=q | {"kind": "order"}).status_code == 422
    assert c.post("/api/orders", json=q).status_code == 422 and not t.world.jobs
    assert c.get("/api/quote", params=q | {"pickup": "OGRE"}).status_code == 200


def test_a_company_that_lives_at_the_sample_depot_can_use_it(live):  # noqa: F811
    t, tag = live
    c = client(f"{tag}-logistics_admin")
    add(c, "vehicles", id="NC-1", type="truck_diesel", home_depot="RIGA_DEPOT")
    assert c.get("/api/orders/board").json()["depot"] == "RIGA_DEPOT"
    assert c.get("/api/quote", params={"pickup": "RIGA_DEPOT", "dropoff": "CESIS", "weight": 5000}).status_code == 200


def test_a_simulation_still_starts_at_the_sample_depot(simulated):  # noqa: F811
    assert simulated[1].get("/api/orders/board").json()["depot"] == "RIGA_DEPOT" in LOCATIONS
