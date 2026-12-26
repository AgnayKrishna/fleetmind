"""A brand new live company on its way from the setup to an invoice, and the faults it met there: the customer on an order,
where a quote starts, what a breakdown costs, a problem report without a connection."""
import json
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest
from test_company_setup import _offline, add, client, live, simulated, yard  # noqa: F401 - fixtures

from backend import agents, invoices, quotes, services, sim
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
    t.world._routine_dispatch = lambda: None      # a live company's loop also runs while paused: it would assign the orders first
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
    for needle in (inv["number"], "Kekavas Buvnieks SIA", "VAT \\(PVN\\) 21%", f"Payment due {today + timedelta(days=14):%d.%m.%Y}",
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


# ---------------- 3. what a breakdown costs in a live company ----------------
def broken(live, loaded=False, seen=True):  # noqa: F811
    """The card after NC-1 broke down with an order; NC-2 is free. seen: NC-1 has sent a position before."""
    t, c, tag, _ = ready(live, trucks=2)
    assert c.post("/api/settings", json={"pricing_driver_eur_h": 20, "pricing_diesel_eur_l": 1.5}).status_code == 200
    jid = c.post("/api/orders", json=SHORT).json()["job"]["id"]
    assert c.post(f"/api/orders/{jid}/assign", json={"vehicle_id": "NC-1"}).json()["ok"]
    if loaded:
        for step in ("arrived", "loaded"):
            assert t.world.driver_action("NC-1", step)["ok"]
    with pytest.MonkeyPatch.context() as m:
        if seen:
            m.setattr(t.world, "signal", lambda v: "ok")
        t.team._breakdown("NC-1", "driver", "Smoke")
    card = next(a for a in t.world.approvals.values() if a["state"] == "pending")
    return t, c, tag, jid, card


def shown(c):
    return c.get("/api/state").json()["approvals"][0]


def test_a_breakdown_is_estimated_from_the_companys_own_rates(live):  # noqa: F811
    t, c, tag, jid, card = broken(live)
    send, wait = card["options"]
    km = services.haversine(56.95, 24.1, *LOCATIONS["OGRE"][1:]) * 1.25
    own = quotes.trip_cost(t.rates(), "truck_diesel", t.world.jobs[jid]["est_km"], km)["cost_eur"]
    assert send["cost_state"] == "estimate" and send["cost_eur"] == pytest.approx(own, rel=0.05) and card["cost_eur"] == send["cost_eur"]
    assert send["cost_eur"] != quotes.trip_cost(quotes.DEFAULTS, "truck_diesel", t.world.jobs[jid]["est_km"], km)["cost_eur"]
    assert wait["cost_state"] == "unknown" and "cost_eur" not in wait and t.world.kpi["repairs"] == 0, "no repair is priced"
    assert "EUR" not in json.dumps([card["options"], card["summary"], card["notes"]]), "money only in the money fields"

    d = client(f"{tag}-employee")
    assert shown(d)["can_decide"] and shown(d)["cost_eur"] == card["cost_eur"]
    c.post("/api/settings", json={"approval_limit_eur": 10})
    assert not shown(d)["can_decide"] and "Over your €10 limit" in shown(d)["blocked_reason"]
    r = d.post(f"/api/approvals/{card['id']}", json={"option_id": send["id"]})
    assert r.status_code == 403 and card["state"] == "pending", "the limit counts now"
    c.post("/api/settings", json={"approval_limit_eur": 300})
    assert d.post(f"/api/approvals/{card['id']}", json={"option_id": send["id"]}).json()["ok"]
    assert t.world.jobs[jid]["vehicle"] == "NC-2"


def test_support_sees_no_cost_on_a_card(live):  # noqa: F811
    t, _, _, _, card = broken(live)
    support = client("super", "fleetmind-super")
    support.post(f"/api/companies/{t.id}/view")
    a = shown(support)
    assert a["cost_eur"] is None and all(o.get("cost_eur") is None for o in a["options"]) and not a["can_decide"]
    saved = support.get("/api/history/approvals")
    assert card["id"] in saved.text and str(card["cost_eur"]) not in saved.text


@pytest.mark.parametrize("why", ["no rates", "no position"])
def test_an_unknown_cost_is_for_the_admin_and_the_admin_can_decide(live, monkeypatch, why):  # noqa: F811
    def away(_):
        raise OSError("database away")
    if why == "no rates":
        monkeypatch.setattr(agents, "_rates_of", away)
    t, c, tag, jid, card = broken(live, loaded=why == "no position", seen=why == "no rates")
    assert len(card["options"]) == 2 and card["cost_eur"] is None and {o["cost_state"] for o in card["options"]} == {"unknown"}
    d = client(f"{tag}-employee")
    c.post("/api/settings", json={"approval_limit_eur": 100000})
    assert not shown(d)["can_decide"] and "cost isn't known: sent to" in shown(d)["blocked_reason"]
    assert d.post(f"/api/approvals/{card['id']}", json={}).status_code == 403 and card["state"] == "pending"
    assert shown(c)["can_decide"] and c.post(f"/api/approvals/{card['id']}", json={}).json()["ok"]
    assert t.world.jobs[jid]["vehicle"] == "NC-2"


def test_a_load_on_board_is_priced_from_where_it_stands(live):  # noqa: F811
    t, _, _, jid, card = broken(live, loaded=True)
    site, d = t.world.jobs[jid]["transfer_from"], t.world.jobs[jid]["dropoff"]
    km = services.haversine(site["lat"], site["lon"], d["lat"], d["lon"]) * 1.25
    v = t.world.vehicles["NC-2"]
    empty = services.haversine(v["lat"], v["lon"], site["lat"], site["lon"]) * 1.25
    assert card["options"][0]["cost_eur"] == pytest.approx(quotes.trip_cost(t.rates(), "truck_diesel", km, empty)["cost_eur"], abs=0.1)


def test_the_new_server_sentences_are_translated():
    for lang in ("lv", "ru"):
        known = (ROOT / f"frontend/src/i18n/{lang}/server.ts").read_text(encoding="utf-8")
        for said in ("The cost isn't known: sent to {admin} for approval.", "The cost isn't known, so the company admin decides.",
                     "The costs are estimates from the company's own rates and straight-line distances. The repair is not in them.",
                     "this report is about {id}, which isn't your vehicle any more: call the office"):
            assert said in known, (lang, said)
    js = bundle("/")
    assert "Cost unknown" in js and "without the repair" in js


# ---------------- 4. a problem report without a connection ----------------
def test_a_problem_report_counts_once(live, monkeypatch):  # noqa: F811
    t, _, tag, _ = ready(live, trucks=2)
    started = []
    monkeypatch.setattr(t.team, "trigger", lambda *a, **k: started.append((a, k)) or {"ok": True, "event": "breakdown"})
    d = client(f"{tag}-driver")
    report = {"note": "Flat tyre", "id": "r-1", "vehicle": "NC-1"}
    assert d.post("/api/driver/problem", json=report).json()["ok"]
    assert d.post("/api/driver/problem", json=report).json()["ok"] and len(started) == 1, "the first answer got lost: sent again"
    assert started[0][1]["note"] == "Flat tyre"
    r = d.post("/api/driver/problem", json=report | {"id": "r-2", "vehicle": "NC-2"})
    assert r.status_code == 409 and "NC-2" in r.json()["error"] and len(started) == 1, "written in another truck"
    assert d.post("/api/driver/problem", json={"note": "an older page"}).json()["ok"] and len(started) == 2


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_a_report_waits_on_the_phone_for_its_own_driver(tmp_path):
    queue = ROOT / "frontend/src/driver/queue.ts"
    script = tmp_path / "queue.mts"
    script.write_text("import assert from 'node:assert/strict'\nconst Q = await import(" + json.dumps(queue.as_uri()) + ")\n" + r"""
    let kept = '', blocked = false
    globalThis.localStorage = { getItem: () => kept, setItem: (_, v) => { if (blocked) throw new Error('blocked'); kept = v } }
    const report = { action: 'problem', at: 1, id: 'r-1', note: 'Flat tyre', vehicle: 'NC-1', user: 'eva' }
    Q.writeQueue([report, { action: 'break', at: 2, user: 'eva' }])
    assert.equal(Q.isKept('r-1'), true)
    assert.equal(Q.isKept('r-2'), false)
    assert.deepEqual(Q.requestOf(report), ['/api/driver/problem', { note: 'Flat tyre', id: 'r-1', vehicle: 'NC-1' }])
    assert.deepEqual(Q.requestOf({ action: 'break', at: 2 }), ['/api/driver/action', { action: 'break', proof: undefined }])

    assert.deepEqual(Q.splitQueue(Q.readQueue(), 'juris', 10).mine, [])            // another driver on this phone
    const { mine } = Q.splitQueue(Q.readQueue(), 'eva', 10)
    const sent = []
    let signal = false
    const act = async p => { if (!signal) throw new Error('fetch'); sent.push(p.id ?? p.action) }
    const left = await Q.sendQueue(mine, async () => 'sent', act, 10)
    assert.deepEqual(left.map(p => [p.action, p.note, p.id, p.user]), [['problem', 'Flat tyre', 'r-1', 'eva'], ['break', undefined, undefined, 'eva']])
    signal = true
    assert.deepEqual(await Q.sendQueue(left, async () => 'sent', act, 20), [])
    assert.deepEqual(sent, ['r-1', 'break'])                                       // once each, in order

    for (const s of [401, 408, 429, 502, 503, 504]) assert.equal(Q.tryLater(s), true, String(s))
    for (const s of [403, 404, 409, 422, 500]) assert.equal(Q.tryLater(s), false, String(s))
    """, encoding="utf-8")
    r = subprocess.run(["node", "--experimental-strip-types", str(script)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr


def test_the_driver_page_says_that_the_report_waits():
    js = bundle("/driver.html")
    for needle in ("will be sent when there is a connection", "tiks nosūtīts, kad būs savienojums", "отправится, когда появится связь"):
        assert needle in js, needle
