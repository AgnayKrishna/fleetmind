"""Invoices (company admin only): from a delivered order, printable and downloadable, company details from Settings,
Latvian VAT 21%, numbers per company, never sent automatically. Run: AGENT_MODE=rules python -m pytest tests"""
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import app as app_module, auth, invoices  # noqa: E402
from backend.app import app, store, world  # noqa: E402
from backend.db import Store  # noqa: E402

PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}
DETAILS = {"company_name": "Test Freight SIA", "company_address": "Brivibas iela 1, Riga, LV-1010",
           "company_reg_no": "40003012345", "company_vat_no": "LV40003012345"}
ORDER = {"id": "J9001", "pickup": "Riga depot (Kekava)", "dropoff": "Jelgava", "weight": 5000, "cargo": "pallets",
         "priority": "normal", "status": "delivered", "vehicle": "LV-T01",
         "data": {"price_eur": 123.45, "customer": "Acme <SIA>"}}


def client_for(username):
    c = TestClient(app)
    if username == "guest":
        assert c.post("/api/auth/guest").status_code == 200
    else:
        assert c.post("/api/auth/login", json={"username": username, "password": PW[username]}).status_code == 200
    return c


@pytest.fixture
def details():
    before = app_module.company_settings()
    for k, v in DETAILS.items():
        store.set_setting(k, v)
    yield
    for k in DETAILS:
        store.set_setting(k, before[k])


def delivered_order(price=250.0, customer="Daugava Foods SIA", status="delivered"):
    """A delivered order in the live world, saved to the database like any other."""
    with world.lock:
        j = world.new_job(pickup="FREEPORT", dropoff="OGRE", weight=3000)
        j["price_eur"], j["customer"], j["status"] = price, customer, status
        if status == "delivered":
            j["delivered_at"] = world.sim
    store.sync(world)
    return j["id"]


def test_build_adds_latvian_vat_and_the_details():
    inv = invoices.build(ORDER, DETAILS, 7, issued=date(2026, 12, 2))
    assert inv["number"] == "FM-2026-0007" and inv["issued"] == "2026-12-02" and inv["due"] == "2026-12-16"
    assert inv["net"] == 123.45 and inv["vat"] == 25.92 and inv["total"] == 149.37 and inv["vat_rate"] == 0.21
    assert inv["seller"] == {"name": "Test Freight SIA", "address": "Brivibas iela 1, Riga, LV-1010",
                             "reg_no": "40003012345", "vat_no": "LV40003012345"}
    assert inv["buyer"]["name"] == "Acme <SIA>"
    line = inv["lines"][0]
    assert "Riga depot to Jelgava" in line["description"] and "5,000 kg pallets" in line["description"]
    assert "J9001" in line["description"] and line["net"] == 123.45
    no_customer = invoices.build(ORDER | {"data": {"price_eur": 10}}, DETAILS, 1)
    assert "not given" in no_customer["buyer"]["name"]


def test_printable_page_shows_everything_and_escapes_text():
    page = invoices.to_html(invoices.build(ORDER, DETAILS, 7, issued=date(2026, 12, 2)))
    for needle in ("FM-2026-0007", "Test Freight SIA", "LV40003012345", "40003012345", "VAT (PVN) 21%",
                   "123.45 EUR", "25.92 EUR", "149.37 EUR", "Acme &lt;SIA&gt;", "@page"):
        assert needle in page, needle
    assert "<SIA>" not in page


def test_pdf_is_a_real_pdf_with_the_same_content_as_the_printed_invoice():
    inv = invoices.build(ORDER | {"data": {"price_eur": 123.45, "customer": "Ķekavas Būvnieks SIA", "sample": True}},
                         DETAILS | {"company_address": "Brīvības iela 1, Rīga"}, 7, issued=date(2026, 12, 2))
    pdf = invoices.to_pdf(inv)                         # the normal path (a Unicode font if this computer has one)
    assert pdf.startswith(b"%PDF-") and pdf.rstrip().endswith(b"%%EOF") and len(pdf) > 1000
    # Built-in font and no compression, so the text can be read straight from the file
    raw = invoices.to_pdf(inv, fonts=(), compress=False).decode("latin-1")
    for needle in ("Invoice", "FM-2026-0007", "Date 2026-12-02", "Payment due 2026-12-16", "Test Freight SIA",
                   "Brivibas iela 1, Riga", "Reg. no. 40003012345", "VAT no. LV40003012345", "Kekavas Buvnieks SIA",
                   "Riga depot to Jelgava, 5,000 kg", "J9001", "Total before VAT", "123.45 EUR", "VAT \\(PVN\\) 21%",
                   "25.92 EUR", "Total to pay", "149.37 EUR", "Sample order from the FleetMind demo"):
        assert needle in raw, needle
    assert invoices.to_pdf(inv, fonts=(("no/such/font.ttf", "no/such/bold.ttf"),)).startswith(b"%PDF-")


def test_latvian_letters_keep_their_base_letter_in_the_built_in_font():
    assert invoices._latin1("Ķekava Rīga ļ ž ü é") == "Kekava Riga l z ü é"


def test_missing_details_are_listed():
    assert invoices.missing_details(DETAILS) == []
    assert invoices.missing_details({"company_name": "X"}) == ["address", "registration number", "VAT number"]


def test_numbers_run_on_per_company_without_gaps():
    st = Store(f"sqlite:///{Path(tempfile.mkdtemp(prefix='fm-inv-')) / 't.db'}")
    mk = lambda oid: (lambda seq: {"number": f"X-{oid}-{seq}", "seq": seq})     # noqa: E731
    a1, new = st.create_invoice("J1", "acme", mk("J1"))
    a2, _ = st.create_invoice("J2", "acme", mk("J2"))
    b1, _ = st.create_invoice("J3", "other", mk("J3"))
    again, created = st.create_invoice("J1", "acme", mk("J1"))
    assert (a1["seq"], a2["seq"], b1["seq"]) == (1, 2, 1) and new
    assert again == a1 and not created
    assert [i["seq"] for i in st.invoices("acme")] == [2, 1] and st.invoiced_orders("other") == {"J3"}


def test_api_makes_an_invoice_for_a_delivered_order(details):
    admin = client_for("admin")
    first, second = delivered_order(price=250.0), delivered_order(price=99.99, customer="")
    lst = admin.get("/api/invoices").json()
    assert lst["missing"] == [] and {first, second} <= {o["order_id"] for o in lst["ready"]}
    r1 = admin.post("/api/invoices", json={"order_id": first}).json()
    r2 = admin.post("/api/invoices", json={"order_id": second}).json()
    i1, i2 = r1["invoice"], r2["invoice"]
    assert r1["created"] and i1["net"] == 250.0 and i1["vat"] == 52.5 and i1["total"] == 302.5
    assert i2["seq"] == i1["seq"] + 1 and i2["number"].startswith(f"FM-{date.today().year}-")
    assert i1["seller"]["vat_no"] == "LV40003012345" and i1["buyer"]["name"] == "Daugava Foods SIA"
    again = admin.post("/api/invoices", json={"order_id": first}).json()
    assert not again["created"] and again["invoice"]["number"] == i1["number"]
    lst = admin.get("/api/invoices").json()
    assert first not in {o["order_id"] for o in lst["ready"]} and i1["number"] in {x["number"] for x in lst["invoices"]}
    assert admin.get(f"/api/invoices/{i1['number']}").json()["invoice"]["total"] == 302.5
    page = admin.get(f"/api/invoices/{i1['number']}.html")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html") and i1["number"] in page.text
    assert "attachment" not in page.headers.get("content-disposition", "")
    dl = admin.get(f"/api/invoices/{i1['number']}.html?download=1")
    assert f'invoice-{i1["number"]}.html' in dl.headers["content-disposition"]
    pdf = admin.get(f"/api/invoices/{i1['number']}.pdf")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert f'attachment; filename="invoice-{i1["number"]}.pdf"' in pdf.headers["content-disposition"]
    assert pdf.content.startswith(b"%PDF-")
    assert any(f"made invoice {i1['number']}" in e["text"] and "(not sent)" in e["text"] for e in world.log)


def test_refusals(details):
    admin = client_for("admin")
    assert admin.post("/api/invoices", json={"order_id": "NOPE1"}).status_code == 404
    assert admin.post("/api/invoices", json={"order_id": delivered_order(status="pending")}).status_code == 409
    assert admin.post("/api/invoices", json={"order_id": delivered_order(price=None)}).status_code == 422
    assert admin.get("/api/invoices/FM-1999-0001").status_code == 404
    assert admin.get("/api/invoices/FM-1999-0001.html").status_code == 404
    assert admin.get("/api/invoices/FM-1999-0001.pdf").status_code == 404


def test_no_invoice_without_the_company_details():
    store.set_setting("company_vat_no", "")
    r = client_for("admin").post("/api/invoices", json={"order_id": delivered_order()})
    assert r.status_code == 422 and "VAT number" in r.json()["error"] and "Settings" in r.json()["error"]


def test_never_sent_automatically(details, monkeypatch):
    import httpx

    def no_network(*a, **kw):
        raise AssertionError("an invoice must never be sent anywhere")
    monkeypatch.setattr(httpx, "post", no_network)
    monkeypatch.setattr(httpx, "get", no_network)
    assert client_for("admin").post("/api/invoices", json={"order_id": delivered_order()}).json()["created"]


@pytest.mark.parametrize("user", ["employee", "guest", "super", "driver"])
def test_only_the_company_admin(user, details):
    c = client_for(user)
    assert c.get("/api/invoices").status_code == 403
    assert c.post("/api/invoices", json={"order_id": "J1"}).status_code == 403
    assert c.get("/api/invoices/FM-2026-0001").status_code == 403
    assert c.get("/api/invoices/FM-2026-0001.html").status_code == 403
    assert c.get("/api/invoices/FM-2026-0001.pdf").status_code == 403


def test_invoices_in_bundle():
    from tests.test_frontend import bundle
    _, js = bundle()
    for needle in ("Invoices", "/api/invoices", "Make invoice", "Never sent automatically", "Download PDF", ".pdf"):
        assert needle in js, needle
