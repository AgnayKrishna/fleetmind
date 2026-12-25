"""Profit-aware quotes (backend/quotes.py): the cost and price maths, pricing as company settings, the
"this order loses money" data on the orders board, and who may see prices.
Run: AGENT_MODE=rules python -m pytest tests"""
import os
import sys
from pathlib import Path

import pytest

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from backend import auth, quotes, services  # noqa: E402

services.get_routes = lambda a, b, alternatives=False, **kw: [services._straight_route(a, b)] * (2 if alternatives else 1)

from backend.app import app, store, world as app_world  # noqa: E402

PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}
RATES = dict(quotes.DEFAULTS)
Q = "/api/quote?pickup=RIGA_DEPOT&dropoff=FREEPORT&weight=5000"


def client_for(username):
    c = TestClient(app)
    if username == "guest":
        assert c.post("/api/auth/guest", json={}).status_code == 200
    else:
        assert c.post("/api/auth/login", json={"username": username, "password": PW[username]}).status_code == 200
    return c


@pytest.fixture
def default_pricing():
    """Put the pricing settings back to the defaults after a test changes them."""
    yield
    for k, v in quotes.DEFAULTS.items():
        store.set_setting(k, v)


# ---------------- maths ----------------
def test_trip_cost_adds_fuel_driver_and_tolls():
    c = quotes.trip_cost(RATES, "truck_diesel", 100, empty_km=24)
    # 124 km x 0.32 L/km x 2.08 = 82.53; (124/62 + 40/60) h x 16 = 42.67; 124 x 0.06 = 7.44
    assert c["km"] == 124 and c["energy_eur"] == 82.53 and c["driver_eur"] == 42.67 and c["tolls_eur"] == 7.44
    assert c["cost_eur"] == pytest.approx(82.53 + 42.67 + 7.44, abs=0.01)


def test_vans_pay_no_tolls_and_evs_use_electricity():
    van = quotes.trip_cost(RATES, "van_diesel", 100)
    assert van["tolls_eur"] == 0 and van["energy_eur"] == round(100 * 0.09 * 2.08, 2)
    ev = quotes.trip_cost(RATES, "truck_ev", 100)
    assert ev["energy_eur"] == round(100 * 1.30 * 0.40, 2) and ev["energy_unit"] == "kWh"


def test_quote_keeps_the_margin():
    q = quotes.quote(RATES, "truck_diesel", 100)
    assert q["price_eur"] == round(q["cost_eur"] / 0.85)
    assert q["profit_eur"] / q["price_eur"] == pytest.approx(0.15, abs=0.005)
    urgent = quotes.quote(RATES, "truck_diesel", 100, urgent=True)
    assert urgent["price_eur"] == round(q["cost_eur"] / 0.85 * 1.2)


def test_smallest_vehicle_that_fits():
    assert quotes.pick_type(800) == "van_diesel"
    assert quotes.pick_type(5000) == "truck_diesel"
    assert quotes.pick_type(900, electric=True) == "van_ev"


def test_loses_money_and_under_margin():
    cost = quotes.trip_cost(RATES, "truck_diesel", 100)
    assert quotes.economics(RATES, cost["cost_eur"] - 1, cost)["loses_money"]
    e = quotes.economics(RATES, cost["cost_eur"] * 1.05, cost)          # makes money, 4.8 % margin
    assert not e["loses_money"] and e["under_margin"]
    e = quotes.economics(RATES, cost["cost_eur"] * 1.5, cost)
    assert not e["loses_money"] and not e["under_margin"] and e["margin_pct"] == pytest.approx(33.3, abs=0.1)


def test_setting_limits():
    assert quotes.check("pricing_margin_pct", 15) is None
    assert quotes.check("pricing_margin_pct", 95) and quotes.check("pricing_driver_eur_h", -1)
    assert quotes.check("pricing_nope", 1)


# ---------------- who sees prices ----------------
@pytest.mark.parametrize("user,code", [("admin", 200), ("guest", 403), ("employee", 403), ("super", 403), ("driver", 403)])
def test_only_the_company_admin_view_gets_quotes(user, code):
    r = client_for(user).get(Q)
    assert r.status_code == code
    if code == 200:
        q = r.json()["quote"]
        assert q["vehicle_type"] == "truck_diesel" and q["price_eur"] > q["cost_eur"] > 0


def test_pricing_settings_are_admin_only(default_pricing):
    admin = client_for("admin")
    s = admin.get("/api/settings").json()["settings"]
    assert s["pricing_margin_pct"] == 15 and s["pricing_driver_eur_h"] == 16
    assert not any(k.startswith("pricing_") for k in client_for("super").get("/api/settings").json()["settings"])
    assert client_for("employee").post("/api/settings", json={"pricing_margin_pct": 50}).status_code == 403
    assert client_for("super").post("/api/settings", json={"pricing_margin_pct": 50}).status_code == 403
    assert client_for("guest").post("/api/settings", json={"pricing_margin_pct": 50}).status_code == 403
    assert admin.post("/api/settings", json={"pricing_margin_pct": 95}).status_code == 422
    before = admin.get(Q).json()["quote"]["price_eur"]
    r = admin.post("/api/settings", json={"pricing_margin_pct": 30, "pricing_driver_eur_h": 20})
    assert r.status_code == 200 and r.json()["settings"]["pricing_margin_pct"] == 30
    assert admin.get(Q).json()["quote"]["price_eur"] > before


def test_board_economics_only_for_the_admin():
    admin = client_for("admin").get("/api/orders/board").json()
    assert admin["economics"] and admin["target_margin_pct"] == 15
    e = next(iter(admin["economics"].values()))
    assert {"price_eur", "cost_eur", "profit_eur", "margin_pct", "loses_money", "under_margin", "breakdown"} <= e.keys()
    for user in ("employee", "super"):
        b = client_for(user).get("/api/orders/board").json()
        assert "economics" not in b and "target_margin_pct" not in b
        assert all("price_eur" not in j for j in b["delivered"])


def test_board_flags_an_order_that_loses_money():
    with app_world.lock:
        job = app_world.new_job(pickup="RIGA_DEPOT", dropoff="DAUGAVPILS", weight=12000)
        job["price_eur"] = 50                                   # far below the cost of a 230 km trip
    e = client_for("admin").get("/api/orders/board").json()["economics"][job["id"]]
    assert e["loses_money"] and e["profit_eur"] < 0
    with app_world.lock:
        job["price_eur"] = 5000
    e = client_for("admin").get("/api/orders/board").json()["economics"][job["id"]]
    assert not e["loses_money"] and not e["under_margin"]


def test_new_orders_are_priced_by_the_quote():
    admin = client_for("admin")
    r = admin.post("/api/orders", json={"pickup": "RIGA_DEPOT", "dropoff": "FREEPORT", "weight": 5000}).json()
    assert r["ok"] and r["job"]["price_eur"] == admin.get(Q).json()["quote"]["price_eur"]
    r = admin.post("/api/orders", json={"pickup": "RIGA_DEPOT", "dropoff": "FREEPORT", "weight": 5000, "price_eur": 999}).json()
    assert app_world.jobs[r["job"]["id"]]["price_eur"] == 999
    emp = client_for("employee")
    assert emp.post("/api/orders", json={"pickup": "RIGA_DEPOT", "dropoff": "FREEPORT", "weight": 5000,
                                         "price_eur": 1}).status_code == 403
    r = emp.post("/api/orders", json={"pickup": "RIGA_DEPOT", "dropoff": "FREEPORT", "weight": 5000}).json()
    assert r["ok"] and "price_eur" not in r["job"]                 # priced, but the dispatcher doesn't see it
    assert app_world.jobs[r["job"]["id"]]["price_eur"] > 0


def test_assignment_records_the_empty_drive():
    with app_world.lock:
        job = app_world.new_job(pickup="RIGA_DEPOT", dropoff="FREEPORT", weight=500)
        v = app_world.add_vehicle("LV-QUOTE", "van_diesel", "RIGA_DEPOT")     # its own: earlier tests may leave none idle
        try:
            app_world.assign(v["id"], job["id"])
        finally:
            del app_world.vehicles[v["id"]], app_world.jobs[job["id"]]
    assert job["vehicle_type"] == "van_diesel" and job["empty_km"] >= 0
