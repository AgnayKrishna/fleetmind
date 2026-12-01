"""Public demo: "View as guest" is a read-only company admin view; super is not listed publicly;
DEMO_KEY still locks writes. Run: AGENT_MODE=rules python -m pytest tests"""
import os
import re
import sys
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from backend import app as app_module, auth, services  # noqa: E402

services.get_routes = lambda a, b, alternatives=False, **kw: [services._straight_route(a, b)] * (2 if alternatives else 1)

from backend.app import app, world as app_world  # noqa: E402

WRITES = [("POST", "/api/event", {"type": "traffic"}), ("POST", "/api/approvals/A999", {"option_id": "x"}),
          ("POST", "/api/control", {"action": "pause"}), ("POST", "/api/chat", {"message": "hi"}),
          ("POST", "/api/orders", {"pickup": "FREEPORT", "dropoff": "OGRE", "weight": 100}),
          ("POST", "/api/orders/J1/assign", {}), ("POST", "/api/vehicles/LV-T01/message", {"text": "hi"}),
          ("POST", "/api/vehicles/LV-T01/energy_stop", {}), ("POST", "/api/actions/X1/undo", {}),
          ("POST", "/api/settings", {"approval_limit_eur": 1}), ("POST", "/api/users/employee/trucks", {"vehicle_ids": []}),
          ("POST", "/api/gtm/x/status", {"status": "sent"}), ("POST", "/api/driver/action", {"action": "arrived"}),
          ("POST", "/api/driver/problem", {})]


def guest():
    c = TestClient(app)
    r = c.post("/api/auth/guest")
    assert r.status_code == 200 and r.json()["user"]["role"] == "guest"
    return c


def test_super_is_not_listed_but_still_works():
    accounts = TestClient(app).get("/api/auth/demo-accounts").json()
    assert "super" not in [a["username"] for a in accounts["accounts"]] and accounts["guest"]
    assert {"admin", "employee", "driver"} <= {a["username"] for a in accounts["accounts"]}
    r = TestClient(app).post("/api/auth/login", json={"username": "super", "password": "fleetmind-super"})
    assert r.status_code == 200 and r.json()["user"]["role"] == "superadmin"


def test_guest_sees_the_company_admin_view():
    s = guest().get("/api/state").json()
    assert s["user"]["role"] == "guest" and s["me"]["can_write"] is False
    assert s["kpi"]["delivered"] is not None and "on_time_pct" in s["kpi"]     # the operations figures stay
    assert s["gtm_kpi"] is None and not any(e["agent"] == "GTM Agent" for e in s["log"])
    assert all(a["can_decide"] is False for a in s["approvals"])
    assert all(not a["can_undo"] for a in s["actions"])
    c = guest()
    assert c.get("/api/history/orders").status_code == 200 and c.get("/api/settings").status_code == 200
    assert c.get("/api/gtm").status_code == 403 and c.get("/api/users").status_code == 403


def admin():
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"username": "admin", "password": "fleetmind-admin"}).status_code == 200
    return c


MONEY_IN_TEXT = re.compile(r"(?:EUR|€)\s?-?\d|\d\s?(?:EUR|€)")


def money_left(obj, path="$"):
    """Every place in a JSON answer that still holds money: a money field with a value, or an amount in text."""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if auth.is_money_key(k) and v is not None:
                out.append(f"{path}.{k}")
            out += money_left(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += money_left(v, f"{path}[{i}]")
    elif isinstance(obj, str) and MONEY_IN_TEXT.search(obj):
        out.append(f"{path}: {obj[:80]}")
    return out


def with_money_everywhere():
    """Sample orders (one loses money), a refuel log line with prices and an approval with a cost."""
    admin().post("/api/demo/sample")
    app_world.add_log("Fuel & Cost Agent", "LV-T01: refuel stop added (EUR 1.52/L, saves about EUR 12.4).", "info")
    with app_world.lock:
        app_world.approvals["A951"] = {"id": "A951", "event": "x", "title": "Reroute for EUR 40",
                                       "summary": "Detour costs about EUR 40; a late delivery costs 120 EUR.",
                                       "options": [{"id": "x", "label": "Reroute", "detail": "+12 km, about EUR 40",
                                                    "cost_eur": 40}],
                                       "recommended": "x", "state": "pending", "created": "Day 1 06:00",
                                       "notes": {"Fuel & Cost Agent": "about €40"}, "apply": lambda o: None,
                                       "fallback": None, "cost_eur": 40}


def test_the_admin_still_sees_the_money():
    with_money_everywhere()
    c = admin()
    s = c.get("/api/state").json()
    assert s["kpi"]["revenue"] is not None and s["kpi"]["fuel_cost"] is not None
    assert any(j.get("price_eur") for j in s["jobs"])
    board = c.get("/api/orders/board").json()
    assert board["economics"] and any(e["loses_money"] for e in board["economics"].values())
    assert c.get("/api/quote", params={"pickup": "FREEPORT", "dropoff": "OGRE", "weight": 500}).status_code == 200
    assert any(k.startswith("pricing_") for k in c.get("/api/settings").json()["settings"])


def test_guest_sees_no_money_anywhere():
    with_money_everywhere()
    c = guest()
    s = c.get("/api/state").json()
    assert s["jobs"] and s["approvals"] and s["log"]          # the view itself is still there
    assert not any(j.get("price_eur") for j in s["jobs"]) and s["kpi"].get("revenue") is None
    assert all(v["energy_stop"] is None for v in s["vehicles"])
    answers = {"state": s, "board": c.get("/api/orders/board").json(), "actions": c.get("/api/actions").json(),
               "memory": c.get("/api/memory").json(), "settings": c.get("/api/settings").json(),
               "whatif_order": c.get("/api/whatif", params={"kind": "order", "pickup": "FREEPORT", "dropoff": "OGRE",
                                                            "weight": 500}).json(),
               "whatif_breakdown": c.get("/api/whatif", params={"kind": "breakdown",
                                                                "vehicle": sorted(app_world.vehicles)[0]}).json()}
    for what in ("orders", "approvals", "decisions"):
        answers[f"history_{what}"] = c.get(f"/api/history/{what}").json()
    for name, body in answers.items():
        assert not money_left(body), f"{name} still shows money: {money_left(body)[:5]}"
    assert answers["board"].get("economics") is None                       # no "loses money" warnings
    assert answers["whatif_order"]["ok"] and answers["whatif_order"]["cost_delta"] is None
    assert not any(k.startswith("pricing_") for k in answers["settings"]["settings"])


def test_guest_gets_no_quotes():
    r = guest().get("/api/quote", params={"pickup": "FREEPORT", "dropoff": "OGRE", "weight": 500})
    assert r.status_code == 403


def test_money_filter_rules():
    assert auth.mask_money_text("Detour about EUR 12.50, late costs 120 EUR, diesel €1.52/L") == \
        "Detour about EUR ··, late costs EUR ··, diesel EUR ··"
    assert auth.mask_money_text("LV-T01 drove 120 km in 2 h, 95% on time") == "LV-T01 drove 120 km in 2 h, 95% on time"
    out = auth.hide_money({"price_eur": 9, "kpi": {"fuel_cost": 3, "km": 10}, "list": [{"cost": 1, "t": "06:00"}],
                           "pricing_margin_pct": 15, "energy_pct": 80, "service_due_km": 900})
    assert out == {"price_eur": None, "kpi": {"fuel_cost": None, "km": 10}, "list": [{"cost": None, "t": "06:00"}],
                   "pricing_margin_pct": None, "energy_pct": 80, "service_due_km": 900}


def test_guest_cannot_write_anything():
    c = guest()
    for m, p, body in WRITES:
        assert c.request(m, p, json=body).status_code == 403, f"guest reached {m} {p}"


def test_every_write_route_refuses_guest():
    """Any POST route added later must not let a guest in (except signing in and out)."""
    for r in app.routes:
        path = getattr(r, "path", "")
        if not path.startswith("/api/") or "POST" not in getattr(r, "methods", ()):
            continue
        sample = re.sub(r"\{[^}]+\}", "abc", path)
        found, roles = auth.rule_for("POST", sample)
        if roles is auth.OPEN:
            continue
        assert "guest" not in roles, path


def test_guest_cannot_approve_a_real_approval():
    with app_world.lock:
        app_world.approvals["A950"] = {"id": "A950", "event": "x", "title": "t", "summary": "s",
                                       "options": [{"id": "x", "label": "X"}], "recommended": "x", "state": "pending",
                                       "created": "Day 1 06:00", "notes": {}, "apply": lambda o: None,
                                       "fallback": None, "cost_eur": 1}
    assert guest().post("/api/approvals/A950", json={"option_id": "x"}).status_code == 403
    assert app_world.approvals["A950"]["state"] == "pending"


def test_demo_key_still_locks_writes(monkeypatch):
    monkeypatch.setattr(app_module, "DEMO_KEY", "s3cret")
    c = TestClient(app)
    assert c.post("/api/auth/guest").status_code == 200             # signing in is never locked
    assert c.post("/api/auth/login", json={"username": "admin", "password": "fleetmind-admin"}).status_code == 200
    assert c.post("/api/control", json={"action": "speed", "value": 2}).status_code == 401      # no key
    assert c.post("/api/control", json={"action": "speed", "value": 2},
                  headers={"X-Demo-Key": "s3cret"}).status_code == 200
    assert c.get("/api/state").status_code == 200                    # reading stays open


def test_login_page_has_guest_button():
    from tests.test_frontend import bundle
    _, js = bundle()
    assert "View as guest" in js and "/api/auth/guest" in js
