"""Redo in AI activity: after an Undo, Redo puts the action back if that is still possible, otherwise it says why
not. Run: AGENT_MODE=rules python -m pytest tests"""
import os
import sys
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import app as app_module, auth, services  # noqa: E402
from backend.agents import AgentTeam  # noqa: E402
from backend.sim import MOVING, World, task  # noqa: E402

PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}


def make_world(minutes=0):
    w = World(seed=7)

    def request_route(v, lat, lon, next_status, alternatives=False, pick=0):
        v["route_token"] += 1
        w.set_route(v, services._straight_route((v["lat"], v["lon"]), (lat, lon)))
        v["status"], v["after_route"] = next_status, next_status
    w.request_route = request_route
    for _ in range(int(minutes / 2)):
        w.tick(2)
    return w


def undone_assignment(w):
    """An automatic assignment that was just undone: (action id, vehicle, order)."""
    for _ in range(60):
        a = next((x for x in w.actions.values() if x["kind"] == "assign" and x["state"] == "done"), None)
        if a and w.undo_action(a["id"], by="test")["ok"]:
            return a["id"], a["vehicles"][0], a["job"]
        w.tick(2)
    raise AssertionError("no automatic assignment to undo")


def test_redo_gives_the_order_back_to_the_same_vehicle():
    w = make_world()
    aid, vid, jid = undone_assignment(w)
    assert w.jobs[jid]["status"] == "pending" and vid in w.jobs[jid]["exclude"]
    r = w.redo_action(aid, by="Alex")
    assert r["ok"] and r["done"] == f"{jid} is given to {vid} again."
    assert w.jobs[jid]["vehicle"] == vid and w.jobs[jid]["status"] == "assigned" and vid not in w.jobs[jid]["exclude"]
    a = w.actions[aid]
    assert a["state"] == "done" and a["redone_by"] == "Alex"
    assert w.undo_action(aid, by="test")["ok"]              # and it can be undone again
    assert any(f"redid {aid}" in e["text"] for e in w.log)


def test_redo_explains_when_the_order_went_to_someone_else():
    w = make_world()
    aid, vid, jid = undone_assignment(w)
    other = next(c["vehicle"] for c in w.dispatch_candidates(w.jobs[jid], limit=100) if c["vehicle"] != vid)
    assert w.assign_order(jid, other)["ok"]
    r = w.redo_action(aid)
    assert not r["ok"] and r["error"] == f"Can't redo: {jid} has been given to {other} meanwhile."
    assert w.actions[aid]["state"] == "undone" and "given to" in w.actions[aid]["redo_blocked"]


def test_redo_explains_when_the_vehicle_is_busy():
    w = make_world()
    aid, vid, jid = undone_assignment(w)
    other_job = next(j for j in w.jobs.values() if j["status"] == "pending" and j["id"] != jid)
    w.jobs[jid]["hold"] = True                               # keep the undone order out of routine dispatch
    w.assign(vid, other_job["id"])
    r = w.redo_action(aid)
    assert not r["ok"] and f"{vid} is busy now" in r["error"] and other_job["id"] in r["error"]
    assert vid in w.jobs[jid]["exclude"]                     # nothing changed


def test_redo_only_after_an_undo_and_only_for_kinds_that_can_be_put_back():
    w = make_world()
    aid = w.record_action("Dispatch Agent", "Told 2 customers", ["LV-T01"], kind="customer_notice")
    assert w.redo_action(aid)["error"] == "only an undone action can be redone"
    w.actions[aid]["state"] = "undone"
    assert w.redo_action(aid)["error"] == "this kind of action can't be put back"
    assert w.redo_action("X999")["error"] == "unknown action"
    view = next(a for a in w.actions_view() if a["id"] == aid)
    assert view["redoable"] is False and "redo" not in view and "undo" not in view


def test_reroute_redo_while_the_incident_lasts():
    w = make_world(60)
    v = next(x for x in w.vehicles.values() if x["status"] in MOVING)
    zone = {"id": "Z77", "lat": v["lat"], "lon": v["lon"], "radius_km": 5, "factor": 0.3, "until": w.sim + 90,
            "label": "Test accident"}
    w.zones.append(zone)
    v["avoid_zones"].add("Z77")
    aid = w.record_action("Route Agent", f"Rerouted {v['id']}", [v["id"]], kind="reroute",
                          undo=task("undo_reroute", vids=[v["id"]], zone_id="Z77"),
                          redo=task("redo_reroute", vids=[v["id"]], zone_id="Z77"))
    assert w.undo_action(aid)["ok"] and "Z77" not in v["avoid_zones"]
    r = w.redo_action(aid)
    assert r["ok"] and "drive around Test accident again" in r["done"] and "Z77" in v["avoid_zones"]
    assert w.undo_action(aid)["ok"]
    zone["until"] = w.sim - 1                                 # the incident is over
    r = w.redo_action(aid)
    assert not r["ok"] and "incident is over" in r["error"]


def test_service_trip_redo_when_free_and_why_not_when_busy():
    w = make_world()
    v = next(x for x in w.vehicles.values() if x["status"] == "idle" and not x["job_id"])
    team = AgentTeam(w)
    team._send_for_service(v, 100)
    aid = next(a["id"] for a in w.actions.values() if a["kind"] == "service_trip")
    assert w.undo_action(aid)["ok"] and v["status"] == "idle" and not v["service_pending"]
    r = w.redo_action(aid)
    assert r["ok"] and v["status"] == "to_depot" and v["service_pending"] and "for service again" in r["done"]
    assert w.undo_action(aid)["ok"]
    job = next(j for j in w.jobs.values() if j["status"] == "pending")
    w.assign(v["id"], job["id"])
    r = w.redo_action(aid)
    assert not r["ok"] and f"{v['id']} is busy now" in r["error"] and "asks again when it is free" in r["error"]


def offered(w, aid):
    return next(a for a in w.actions_view() if a["id"] == aid)["reversible"]


def test_undo_is_offered_only_while_it_still_works():
    w = make_world()
    aid, vid, jid = undone_assignment(w)
    assert offered(w, aid)                                    # undone: the kind can be undone, so it says nothing else
    assert w.redo_action(aid)["ok"] and offered(w, aid)       # on its way to the pickup
    w.jobs[jid]["status"] = "loading"
    assert not offered(w, aid) and not w.undo_action(aid)["ok"]
    w.jobs[jid].update(status="delivered")
    w.vehicles[vid].update(status="idle", job_id=None)
    assert not offered(w, aid) and w.actions[aid]["state"] == "done"

    v = next(x for x in w.vehicles.values() if x["status"] == "idle" and not x["job_id"] and x["id"] != vid)
    AgentTeam(w)._send_for_service(v, 100)
    trip = next(a["id"] for a in w.actions.values() if a["kind"] == "service_trip" and a["vehicles"] == [v["id"]])
    assert offered(w, trip)
    v["status"] = "service"                                   # it has arrived
    assert not offered(w, trip) and not w.undo_action(trip)["ok"]

    v["avoid_zones"].add("Z78")
    way = w.record_action("Route Agent", "Rerouted", [v["id"]], kind="reroute",
                          undo=task("undo_reroute", vids=[v["id"], "GONE"], zone_id="Z78"))
    assert offered(w, way)
    v["avoid_zones"].clear()                                  # the incident is over
    assert not offered(w, way) and not w.undo_action(way)["ok"]


@pytest.fixture
def fresh(monkeypatch):
    w = make_world()
    monkeypatch.setattr(app_module.demo, "world", w)
    return w


def client_for(username):
    c = TestClient(app_module.app)
    if username == "guest":
        assert c.post("/api/auth/guest").status_code == 200
    else:
        assert c.post("/api/auth/login", json={"username": username, "password": PW[username]}).status_code == 200
    return c


def test_api_redo_and_who_may(fresh):
    aid, vid, jid = undone_assignment(fresh)
    view = next(a for a in client_for("admin").get("/api/actions").json()["actions"] if a["id"] == aid)
    assert view["can_redo"] and not view["can_undo"] and view["redoable"]
    for user in ("guest", "super", "driver"):
        assert client_for(user).post(f"/api/actions/{aid}/redo").status_code == 403, user
    mine = set(app_module.store.trucks_for("employee"))
    emp = client_for("employee")
    if vid not in mine:
        r = emp.post(f"/api/actions/{aid}/redo")
        assert r.status_code == 403 and "own trucks" in r.json()["error"]
    r = client_for("admin").post(f"/api/actions/{aid}/redo")
    assert r.status_code == 200 and r.json()["ok"] and fresh.jobs[jid]["vehicle"] == vid
    r = client_for("admin").post(f"/api/actions/{aid}/redo")
    assert r.status_code == 409 and r.json()["error"] == "only an undone action can be redone"
    assert client_for("admin").post("/api/actions/X999/redo").status_code == 404


def test_redo_in_bundle():
    from tests.test_frontend import bundle
    _, js = bundle()
    for needle in ("/redo", "Redoing…", "Can’t redo", "Redone by"):
        assert needle in js, needle
