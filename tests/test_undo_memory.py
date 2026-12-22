"""Learning from Undo: the reason someone gives for undoing an AI action is kept as company memory
(database, shown on the AI activity screen, given to the agents next time), and "Ask me first next time"
is a real company setting that turns that kind of action into an approval.
Run: AGENT_MODE=rules python -m pytest tests"""
import os
import sys
from pathlib import Path

import pytest

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from backend import auth, llm, services  # noqa: E402

services.get_routes = lambda a, b, alternatives=False, **kw: [services._straight_route(a, b)] * (2 if alternatives else 1)

from backend.app import app, store, team, world  # noqa: E402
from backend.db import Store  # noqa: E402

PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}


def client_for(username):
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"username": username, "password": PW[username]}).status_code == 200
    return c


@pytest.fixture(autouse=True)
def ask_first_off():
    """Every test starts and ends with Ask me first off, and no leftover proposals (the app's background
    sim keeps running during tests, so it may have proposed up to 3 while an earlier test had it on)."""
    client_for("admin").post("/api/settings", json={"ask_first": []})
    with world.lock:
        for a in world.approvals.values():
            if a.get("ask_first") and a["state"] == "pending":
                a["state"] = "expired"
    yield
    client_for("admin").post("/api/settings", json={"ask_first": []})


def reversible(kind="reroute", vehicles=None):
    vehicles = vehicles or [sorted(store.trucks_for("employee"))[0]]
    return world.record_action("Route Agent", f"test {kind} {len(world.actions)}", vehicles, undo=lambda w: "put back",
                               kind=kind)


def test_reason_is_kept_as_company_memory():
    aid = reversible()
    r = client_for("employee").post(f"/api/actions/{aid}/undo", json={"reason": "The bridge is open again"})
    assert r.status_code == 200 and r.json()["memory"]["reason"] == "The bridge is open again"
    mem = client_for("admin").get("/api/memory").json()
    top = mem["memory"][0]
    assert top["kind"] == "reroute" and top["by"] == "Eva Dispatcher" and top["agent"] == "Route Agent"
    assert any(m["reason"] == "The bridge is open again" for m in world.memory)
    assert any("Reason: The bridge is open again" in e["text"] for e in world.log)
    # kept in the database: a fresh Store on the same database still has it
    assert Store().list_memory()[0]["reason"] == "The bridge is open again"
    view = next(a for a in client_for("admin").get("/api/actions").json()["actions"] if a["id"] == aid)
    assert view["undo_reason"] == "The bridge is open again"


def test_undo_without_a_reason_still_works_but_keeps_nothing():
    before = len(store.list_memory())
    aid = reversible()
    assert client_for("admin").post(f"/api/actions/{aid}/undo").json()["ok"]
    assert len(store.list_memory()) == before


def test_only_the_company_admin_turns_on_ask_first():
    aid = reversible("assign")
    r = client_for("employee").post(f"/api/actions/{aid}/undo", json={"reason": "x", "ask_first": True})
    assert r.status_code == 403 and "company admin" in r.json()["error"]
    assert world.actions[aid]["state"] == "done"                       # nothing was undone
    assert client_for("employee").post("/api/settings", json={"ask_first": ["assign"]}).status_code == 403
    r = client_for("admin").post(f"/api/actions/{aid}/undo", json={"reason": "Wrong truck size", "ask_first": True})
    assert r.status_code == 200 and r.json()["ask_first"] == ["assign"]
    assert world.ask_first("assign") and store.get_settings(auth.DEFAULT_SETTINGS)["ask_first"] == ["assign"]
    s = client_for("employee").get("/api/state").json()
    assert s["ask_first"] == ["assign"] and "assign" in s["action_kinds"]
    assert client_for("admin").get("/api/memory").json()["memory"][0]["ask_first"] is True


def test_ask_first_setting_validation_and_off_again():
    admin = client_for("admin")
    assert admin.post("/api/settings", json={"ask_first": ["nope"]}).status_code == 422
    assert admin.post("/api/settings", json={"ask_first": ["reroute", "service_trip"]}).status_code == 200
    assert world.ask_first_kinds == {"reroute", "service_trip"}
    assert admin.post("/api/settings", json={"ask_first": []}).status_code == 200
    assert world.ask_first_kinds == set()
    assert any("turned off Ask me first" in e["text"] for e in world.log)


def test_irreversible_or_kindless_action_cannot_turn_on_ask_first():
    aid = world.record_action("Route Agent", "no kind", [sorted(world.vehicles)[0]], undo=lambda w: "ok")
    r = client_for("admin").post(f"/api/actions/{aid}/undo", json={"reason": "x", "ask_first": True})
    assert r.status_code == 422


def free_vehicle(vid="LV-V07"):
    """Other tests share this world, so make sure one rested van is free at the Riga depot."""
    with world.lock:
        v = world.vehicles[vid]
        if v["job_id"] and v["job_id"] in world.jobs and world.jobs[v["job_id"]]["status"] != "delivered":
            world.jobs[v["job_id"]].update(status="pending", vehicle=None)
        v.update(status="idle", job_id=None, route=[], cum=[], route_km=0.0, pos_km=0.0, after_route=None,
                 fuel_stop=None, resume=None, lat=56.917, lon=24.228, drive_today=0.0, drive_since_break=0,
                 h_drive_week=0.0, health=90, energy=v["tank"], service_pending=False)
    return v


def _only_this_job_pending(jid):
    free_vehicle()
    held = [j for j in world.jobs.values() if j["id"] != jid and j["status"] == "pending" and not j.get("hold")]
    for j in held:
        j["hold"] = True
    return held


def test_assignments_wait_for_approval_when_ask_first_is_on():
    client_for("admin").post("/api/settings", json={"ask_first": ["assign"]})
    with world.lock:
        job = world.new_job(pickup="RIGA_DEPOT", dropoff="FREEPORT", weight=600)
        held = _only_this_job_pending(job["id"])
        world._routine_dispatch()
        for j in held:
            j["hold"] = False
    assert job["status"] == "pending" and job["hold"]                  # not assigned, waiting
    appr = next(a for a in world.approvals.values() if a.get("ask_first") == "assign" and job["id"] in a["title"])
    assert appr["state"] == "pending" and appr["recommended"] == "assign"
    with world.lock:                                                   # asked once, not again every tick
        world._routine_dispatch()
    assert sum(job["id"] in a["title"] for a in world.approvals.values()) == 1
    r = client_for("admin").post(f"/api/approvals/{appr['id']}", json={"option_id": "assign", "approve": True})
    assert r.json()["ok"] and job["status"] == "assigned"
    act = next(a for a in world.actions_view() if a["job"] == job["id"])
    assert act["kind"] == "assign" and act["reversible"] and "(approved)" in act["text"]


def test_skipping_a_proposed_assignment_asks_again_later():
    client_for("admin").post("/api/settings", json={"ask_first": ["assign"]})
    with world.lock:
        job = world.new_job(pickup="RIGA_DEPOT", dropoff="FREEPORT", weight=600)
        held = _only_this_job_pending(job["id"])
        world._routine_dispatch()
        for j in held:
            j["hold"] = False
    appr = next(a for a in world.approvals.values() if job["id"] in a["title"] and a["state"] == "pending")
    assert client_for("admin").post(f"/api/approvals/{appr['id']}", json={"option_id": "skip", "approve": False}).json()["ok"]
    assert job["status"] == "pending" and job["hold"] and job["hold_until"] > world.sim


def test_ask_first_makes_a_low_risk_decision_an_approval():
    client_for("admin").post("/api/settings", json={"ask_first": ["reroute"]})
    applied = []
    opts = [{"id": "go", "label": "Reroute", "cost_eur": 0}]
    team._decide("traffic", "Test traffic", {}, "Route Agent", opts, {"id": "go", "why": "faster"}, [],
                 lambda c: "low", applied.append, kind="reroute")
    assert applied == []
    appr = [a for a in world.approvals.values() if a["title"] == "Test traffic"][-1]
    assert appr["state"] == "pending" and appr["ask_first"] == "reroute" and "Ask me first" in appr["summary"]
    client_for("admin").post("/api/settings", json={"ask_first": []})
    team._decide("traffic", "Test traffic 2", {}, "Route Agent", opts, {"id": "go", "why": "faster"}, [],
                 lambda c: "low", applied.append, kind="reroute")
    assert applied == ["go"]                                           # off again: applied automatically


def test_agents_get_the_reasons_next_time(monkeypatch):
    aid = reversible("assign")
    client_for("admin").post(f"/api/actions/{aid}/undo", json={"reason": "This driver doesn't know the port"})
    prompts, opts = [], [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}]
    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "ask_json", lambda prompt, role=None: prompts.append(prompt) or None)
    for now in (None, lambda: {"a": "low", "b": "low"}):               # only an exception goes to Claude
        team._decide("urgent_order", "Test order", {}, "Dispatch Agent", opts, {"id": "a", "why": "faster"}, [],
                     lambda c: "low", lambda c: None, kind="assign", now=now)
    assert len(prompts) == 1 and "This driver doesn't know the port" in prompts[0]


def test_service_trips_ask_first():
    client_for("admin").post("/api/settings", json={"ask_first": ["service_trip"]})
    with world.lock:                                # held throughout: the background sim can't step in
        v = free_vehicle("LV-V08")
        for x in world.vehicles.values():           # only our van is due for service
            if x is not v:
                x["service_snooze_until"] = world.sim + 1
        v["km_since_service"] = v["service_km"] - 100
        v["service_snooze_until"] = 0
        v.pop("service_proposed", None)
        team.next_scan = 0
        team.periodic(world, world.sim)
    assert v["status"] == "idle" and v.get("service_proposed"), (world.ask_first_kinds, v["status"], team.next_scan,
                                                                   world.sim, v.get("service_pending"))
    appr = next(a for a in world.approvals.values() if a.get("ask_first") == "service_trip" and v["id"] in a["title"])
    assert client_for("admin").post(f"/api/approvals/{appr['id']}", json={"option_id": "later", "approve": False}).json()["ok"]
    assert v["service_snooze_until"] > world.sim and not v["service_proposed"]


def test_memory_permissions():
    assert client_for("employee").get("/api/memory").status_code == 200
    assert client_for("driver").get("/api/memory").status_code == 403
    assert TestClient(app).get("/api/memory").status_code == 401
