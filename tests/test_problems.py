"""Breakdowns in "Needs you": a simulated breakdown (or a what-if with late deliveries) is a problem card with the
affected deliveries and a suggested fix. Run: AGENT_MODE=rules python -m pytest tests"""
import os
import sys
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from backend import auth, services, whatif  # noqa: E402
from backend.agents import AgentTeam  # noqa: E402
from backend.sim import World  # noqa: E402

services.get_routes = lambda a, b, alternatives=False, **kw: [services._straight_route(a, b)] * (2 if alternatives else 1)
PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}


def make_world(minutes=90):
    w = World(seed=7)

    def request_route(v, lat, lon, next_status, alternatives=False, pick=0):
        v["route_token"] += 1
        w.set_route(v, services._straight_route((v["lat"], v["lon"]), (lat, lon)))
        v["status"], v["after_route"] = next_status, next_status
    w.request_route = request_route
    for _ in range(int(minutes / 2)):
        w.tick(2)
    return w


def loaded_vehicle(w):
    return next(v for v in w.vehicles.values() if v["status"] == "to_dropoff" and v["job_id"])


def card_for(w, vid):
    with w.lock:
        return next(p for p in w.problems() if p["vehicle"] == vid)


def test_breakdown_card_lists_the_delivery_and_points_at_the_approval():
    w = make_world()
    team = AgentTeam(w)
    v = loaded_vehicle(w)
    jid = v["job_id"]
    team._breakdown(v["id"], "dashboard")
    p = card_for(w, v["id"])
    assert p["kind"] == "breakdown" and p["title"] == f"{v['id']} broke down" and p["fault"] and p["ready_at"]
    d = next(x for x in p["deliveries"] if x["id"] == jid)
    assert d["cargo_on_board"] and d["waiting_for_vehicle"] and d["deadline"]
    appr = next(a for a in w.approvals.values() if a["state"] == "pending" and v["id"] in a["title"])
    assert p["fix"]["action"] == "approval" and p["fix"]["id"] == appr["id"] and "Approve" in p["fix"]["text"]
    assert any(x["key"] == f"breakdown-{v['id']}" for x in w.snapshot()["problems"])


def test_without_an_approval_the_fix_is_a_vehicle_that_can_really_take_it():
    w = make_world()
    team = AgentTeam(w)
    v = loaded_vehicle(w)
    jid = v["job_id"]
    team._breakdown(v["id"], "dashboard")
    for a in w.approvals.values():
        a["state"] = "rejected"                       # nobody decided: the order still waits for a vehicle
    fix = card_for(w, v["id"])["fix"]
    if fix["action"] != "assign":                     # everyone busy: free a big truck next to the breakdown
        assert fix["action"] is None and ("No free vehicle" in fix["text"] or "Wait for the repair" in fix["text"])
        free = next(x for x in w.vehicles.values() if x["id"] != v["id"] and x["status"] != "broken"
                    and x["capacity"] >= w.jobs[jid]["weight"] and x["energy_type"] == "diesel")
        if free["job_id"] and free["job_id"] in w.jobs:
            w.jobs[free["job_id"]].update(status="pending", vehicle=None)
        free.update(status="idle", job_id=None, route=[], cum=[], route_km=0.0, pos_km=0.0, fuel_stop=None,
                    lat=v["lat"] + 0.01, lon=v["lon"] + 0.01, health=100, energy=free["tank"])
        fix = card_for(w, v["id"])["fix"]
    assert fix["action"] == "assign", fix
    assert fix["id"] == jid and fix["vehicle"] in fix["text"] and fix["label"] == f"Send {fix['vehicle']}"
    r = w.assign_order(jid, fix["vehicle"], by="test")          # the suggested vehicle is accepted
    assert r["ok"] and w.jobs[jid]["vehicle"] == fix["vehicle"]
    assert all(d["id"] != jid for d in card_for(w, v["id"])["deliveries"])     # handed over: off the card


def test_a_breakdown_with_no_order_says_nothing_is_affected():
    w = make_world()
    team = AgentTeam(w)
    v = next(x for x in w.vehicles.values() if not x["job_id"] and x["status"] == "idle")
    team._breakdown(v["id"], "dashboard")
    p = card_for(w, v["id"])
    assert p["deliveries"] == [] and p["fix"]["action"] is None and "No delivery affected" in p["fix"]["text"]
    w.vehicles[v["id"]]["status"] = "idle"           # repaired: the card goes
    with w.lock:
        assert all(x["vehicle"] != v["id"] for x in w.problems())


def test_what_if_breakdown_suggests_a_handover_and_checks_it():
    w = make_world()
    v = loaded_vehicle(w)
    jid = v["job_id"]
    r = whatif.what_if(w, "breakdown", vehicle=v["id"], repair_min=10 * 60)    # long repair: the load is late
    assert any(x["id"] == jid for x in r["newly_late"])
    fix = r["fix"]
    assert fix and fix["text"]
    if fix.get("vehicle"):
        assert fix["verified"] and fix["job"] == jid and fix["late_after_fix"] <= r["late_after"]
        assert fix["result"].startswith("With this fix:")
    assert w.vehicles[v["id"]]["status"] != "broken"      # nothing real changed


def test_what_if_with_nothing_late_has_no_fix():
    w = make_world()
    v = next(x for x in w.vehicles.values() if not x["job_id"] and x["status"] == "idle")
    r = whatif.what_if(w, "breakdown", vehicle=v["id"], repair_min=30)
    assert not r["newly_late"] and not r["later"] and "fix" not in r


def client_for(username):
    from backend.app import app
    c = TestClient(app)
    if username == "guest":
        assert c.post("/api/auth/guest", json={}).status_code == 200
    else:
        assert c.post("/api/auth/login", json={"username": username, "password": PW[username]}).status_code == 200
    return c


def test_state_has_problems_for_every_dashboard_role():
    from backend.app import world
    with world.lock:
        # any vehicle: tests before this one may have left none idle in the shared world
        idle = next(x for x in world.vehicles.values() if x["status"] != "broken")
        before = {k: idle[k] for k in ("status", "fault", "phase_until")}
        idle["status"], idle["fault"], idle["phase_until"] = "broken", "Test fault", world.sim + 60
    try:
        for user in ("admin", "employee", "guest", "super"):
            ps = client_for(user).get("/api/state").json()["problems"]
            p = next(x for x in ps if x["vehicle"] == idle["id"])
            assert p["fault"] == "Test fault" and p["fix"]["text"], user
    finally:
        with world.lock:
            idle.update(before)


def test_problem_cards_in_bundle():
    from tests.test_frontend import bundle
    _, js = bundle()
    for needle in ("Suggested fix", "Affected deliveries", "What-if, not real", "Also shown in Needs you"):
        assert needle in js, needle
