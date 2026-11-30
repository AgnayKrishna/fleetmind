"""What-if simulator (backend/whatif.py): a breakdown or an added order is run on a copy of the fleet and
compared with the copy left alone. Nothing real may change. Run: AGENT_MODE=rules python -m pytest tests"""
import copy
import os
import sys
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from backend import auth, services, whatif  # noqa: E402
from backend.sim import World  # noqa: E402

services.get_routes = lambda a, b, alternatives=False, **kw: [services._straight_route(a, b)] * (2 if alternatives else 1)

PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}


def make_world(minutes=90):
    """A world with straight-line routes applied at once, run for a while so trucks are on the road."""
    w = World(seed=7)

    def request_route(v, lat, lon, next_status, alternatives=False, pick=0):
        v["route_token"] += 1
        w.set_route(v, services._straight_route((v["lat"], v["lon"]), (lat, lon)))
        v["status"], v["after_route"] = next_status, next_status
    w.request_route = request_route
    for _ in range(int(minutes / 2)):
        w.tick(2)
    return w


def fingerprint(w):
    return copy.deepcopy({"sim": w.sim, "seq": w.seq, "kpi": w.kpi, "log": len(w.log),
                          "jobs": {k: (j["status"], j.get("vehicle"), j["window_end"]) for k, j in w.jobs.items()},
                          "vehicles": {k: (v["status"], v["lat"], v["lon"], v["job_id"], v["energy"], v["drive_today"])
                                       for k, v in w.vehicles.items()}})


def loaded_vehicle(w):
    return next(v for v in w.vehicles.values() if v["status"] == "to_dropoff" and v["job_id"])


def test_breakdown_of_a_loaded_truck_makes_its_delivery_late():
    w = make_world()
    v = loaded_vehicle(w)
    jid = v["job_id"]
    r = whatif.what_if(w, "breakdown", vehicle=v["id"], repair_min=10 * 60)       # a long repair
    assert r["ok"] and r["scenario"]["job"] == jid and "waits for the repair" in r["scenario"]["job_effect"]
    late = {x["id"]: x for x in r["newly_late"]}
    assert jid in late and late[jid]["late_min"] > 0 and late[jid]["baseline_late_min"] == 0
    assert r["cost_delta"]["repairs_eur"] == whatif.DEFAULT_REPAIR_EUR + 280         # repair + tow
    assert r["cost_delta"]["penalties_eur"] >= 150 and r["late_after"] > r["late_before"]
    assert r["cost_delta"]["total_eur"] == round(sum(r["cost_delta"][k] for k in ("energy_eur", "repairs_eur", "penalties_eur")), 2)


def test_short_repair_hurts_less_than_a_long_one():
    w = make_world()
    v = loaded_vehicle(w)
    short = whatif.what_if(w, "breakdown", vehicle=v["id"], repair_min=20)
    long = whatif.what_if(w, "breakdown", vehicle=v["id"], repair_min=8 * 60)
    total = lambda r: sum(x["late_min"] for x in r["newly_late"] + r["later"])   # noqa: E731
    assert total(long) > total(short)


def test_order_not_loaded_yet_goes_to_another_vehicle():
    w = make_world(20)
    v = next(x for x in w.vehicles.values() if x["status"] == "to_pickup" and x["job_id"])
    jid = v["job_id"]
    r = whatif.what_if(w, "breakdown", vehicle=v["id"])
    assert r["scenario"]["job"] == jid and "another vehicle" in r["scenario"]["job_effect"]
    assert w.jobs[jid]["vehicle"] == v["id"]                     # the real order is untouched


def test_nothing_real_changes():
    w = make_world()
    before = fingerprint(w)
    whatif.what_if(w, "breakdown", vehicle=loaded_vehicle(w)["id"], repair_min=300)
    whatif.what_if(w, "order", pickup="FREEPORT", dropoff="DAUGAVPILS", weight=12000, urgent=True)
    assert fingerprint(w) == before


def test_added_order_shows_its_own_delivery_and_cost():
    w = make_world()
    r = whatif.what_if(w, "order", pickup="FREEPORT", dropoff="VALMIERA", weight=9000)
    n = r["new_order"]
    assert r["ok"] and n["id"] == r["scenario"]["order"] and n["id"] not in w.jobs
    assert n["vehicle"] and n["delivered"] and n["at"]
    assert r["cost_delta"]["energy_eur"] > 0                     # someone drives the extra trip


def test_both_copies_cover_the_same_hours():
    w = make_world()
    r = whatif.what_if(w, "order", pickup="FREEPORT", dropoff="DAUGAVPILS", weight=12000)
    assert r["new_order"]["delivered"]                      # the long trip sets the end time for both runs
    assert r["cost_delta"]["energy_eur"] > 0                # so its fuel shows up as extra cost


def test_order_too_long_for_one_driving_day_becomes_a_two_day_trip():
    """~500 km + empty drive used to be refused; now it is planned over two days with a night rest."""
    w = make_world()
    r = whatif.what_if(w, "order", pickup="LIEPAJA", dropoff="REZEKNE", weight=15000)
    n = r["new_order"]
    assert n["delivered"] and n["vehicle"] and n["multi_day"] and n["night_rest_at"]


def test_bad_requests():
    w = make_world(10)
    assert not whatif.what_if(w, "breakdown", vehicle="LV-NOPE")["ok"]
    assert not whatif.what_if(w, "order", pickup="FREEPORT", dropoff="FREEPORT", weight=100)["ok"]
    assert not whatif.what_if(w, "order", pickup="FREEPORT", dropoff="OGRE", weight=0)["ok"]
    assert not whatif.what_if(w, "meteor")["ok"]
    v = next(iter(w.vehicles.values()))
    v["status"] = "broken"
    assert "already off the road" in whatif.what_if(w, "breakdown", vehicle=v["id"])["error"]


# ---------------- API and roles ----------------
def client_for(username):
    from backend.app import app
    c = TestClient(app)
    if username == "guest":
        assert c.post("/api/auth/guest", json={}).status_code == 200
    else:
        assert c.post("/api/auth/login", json={"username": username, "password": PW[username]}).status_code == 200
    return c


ORDER = "/api/whatif?kind=order&pickup=FREEPORT&dropoff=JELGAVA&weight=5000"


def test_api_roles():
    admin = client_for("admin").get(ORDER).json()
    assert admin["ok"] and admin["revenue_eur"] > 0 and "profit_eur" in admin
    assert admin["profit_eur"] == round(admin["revenue_eur"] - admin["cost_delta"]["total_eur"], 2)
    emp = client_for("employee").get(ORDER).json()
    assert emp["ok"] and "revenue_eur" not in emp and "profit_eur" not in emp and emp["cost_delta"]
    sup = client_for("super").get(ORDER).json()
    assert sup["ok"] and sup["cost_delta"] is None and "revenue_eur" not in sup
    assert client_for("guest").get(ORDER).status_code == 200
    assert client_for("driver").get(ORDER).status_code == 403
    assert client_for("admin").get("/api/whatif?kind=breakdown&vehicle=LV-NOPE").status_code == 422
