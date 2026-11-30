"""Autonomy metrics: per action kind, decisions the AI made on its own, ones that needed approval, and
automatic ones a person undid; autonomy rate and Undo rate per week. Run: AGENT_MODE=rules python -m pytest tests"""
import os
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import app as app_module, auth, services, whatif  # noqa: E402
from backend.agents import AgentTeam  # noqa: E402
from backend.db import Store, iso_week  # noqa: E402
from backend.sim import World  # noqa: E402

services.get_routes = lambda a, b, alternatives=False, **kw: [services._straight_route(a, b)] * (2 if alternatives else 1)
PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}


def make_world():
    w = World(seed=7)

    def request_route(v, lat, lon, next_status, alternatives=False, pick=0):
        v["route_token"] += 1
        w.set_route(v, services._straight_route((v["lat"], v["lon"]), (lat, lon)))
        v["status"], v["after_route"] = next_status, next_status
    w.request_route = request_route
    return w


def outcomes(w, kind=None):
    return [e["outcome"] for e in w.autonomy_events if kind is None or e["kind"] == kind]


def test_automatic_assignments_count_as_on_its_own():
    w = make_world()
    w.tick(2)
    assigned = [a for a in w.actions.values() if a["kind"] == "assign"]
    assert assigned and all(a["decided"] == "auto" for a in assigned)
    assert outcomes(w, "assign").count("auto") == len(assigned)


def test_ask_me_first_counts_as_needing_approval_and_the_approved_action_is_not_automatic():
    w = make_world()
    team = AgentTeam(w)
    w.ask_first_kinds = {"assign"}
    w.tick(2)
    asked = [a for a in w.approvals.values() if a.get("kind") == "assign" and a["state"] == "pending"]
    assert asked and outcomes(w, "assign").count("approval") == len(asked) and "auto" not in outcomes(w, "assign")
    r = team.resolve(asked[0]["id"], "assign", True, by={"name": "Alex", "username": "admin", "role": "logistics_admin"})
    assert r["ok"]
    done = [a for a in w.actions.values() if a["kind"] == "assign"]
    assert done and done[-1]["decided"] == "approved" and done[-1]["approval"] == asked[0]["id"]
    assert "auto" not in outcomes(w, "assign")                     # approved by a person: not counted as automatic
    assert w.applying_approval() is None


def test_undoing_an_automatic_action_counts_as_undone():
    w = make_world()
    w.tick(2)
    a = next(x for x in w.actions.values() if x["kind"] == "assign" and x["reversible"])
    assert w.undo_action(a["id"], by="Alex")["ok"]
    assert outcomes(w, "assign").count("undone") == 1


def test_other_kinds_and_unknown_kinds():
    w = make_world()
    w.count_autonomy("reroute", "auto", "X1")
    w.count_autonomy("customer_notice", "approval", "A1")
    w.count_autonomy("not_a_kind", "auto", "X2")
    w.count_autonomy("reroute", "maybe", "X3")
    assert [(e["kind"], e["outcome"]) for e in w.autonomy_events if e["ref"] in ("X1", "A1", "X2", "X3")] == \
        [("reroute", "auto"), ("customer_notice", "approval")]


def test_what_if_copies_are_not_counted():
    w = make_world()
    w.tick(2)
    before = len(w.autonomy_events)
    whatif.what_if(w, "order", pickup="FREEPORT", dropoff="OGRE", weight=500)
    assert len(w.autonomy_events) == before


def test_the_database_keeps_counts_per_iso_week():
    w = make_world()
    st = Store(f"sqlite:///{Path(tempfile.mkdtemp(prefix='fm-aut-')) / 't.db'}")
    for kind, outcome in [("assign", "auto")] * 8 + [("assign", "approval")] * 2 + [("assign", "undone")] * 2 \
            + [("reroute", "auto")] * 3:
        w.count_autonomy(kind, outcome, "X")
    st.sync(w)
    st.sync(w)                                        # a second sync adds nothing
    week = iso_week(datetime.now(timezone.utc).date())
    c = st.autonomy_counts([week, "2000-W01"])
    assert c[week]["assign"] == {"auto": 8, "approval": 2, "undone": 2} and c[week]["reroute"]["auto"] == 3
    assert c["2000-W01"] == {}


def test_rates_and_the_api(monkeypatch):
    assert app_module._rates({"auto": 8, "approval": 2, "undone": 2}) == {
        "auto": 8, "approval": 2, "undone": 2, "decisions": 10, "autonomy_pct": 80.0, "undo_pct": 25.0}
    assert app_module._rates({})["autonomy_pct"] is None and app_module._rates({})["undo_pct"] is None
    ws = app_module.autonomy_weeks(3, today=date(2026, 11, 30))
    assert [w["week"] for w in ws] == ["2026-W49", "2026-W48", "2026-W47"] and ws[0]["label"] == "30 Nov – 6 Dec"
    monkeypatch.setattr(app_module.store, "autonomy_counts", lambda weeks: {weeks[0]: {
        "assign": {"auto": 9, "approval": 1, "undone": 3}, "reroute": {"auto": 1, "approval": 0, "undone": 0}}})
    for user in ("admin", "employee", "guest", "super"):
        c = TestClient(app_module.app)
        if user == "guest":
            c.post("/api/auth/guest")
        else:
            c.post("/api/auth/login", json={"username": user, "password": PW[user]})
        r = c.get("/api/autonomy?weeks=4")
        assert r.status_code == 200, user
        d = r.json()
        assert len(d["weeks"]) == 4 and set(d["weeks"][0]["kinds"]) == set(World.ACTION_KINDS)
        t = d["weeks"][0]["total"]
        assert (t["auto"], t["approval"], t["undone"], t["autonomy_pct"], t["undo_pct"]) == (10, 1, 3, 90.9, 30.0)
        assert d["weeks"][0]["kinds"]["assign"]["undo_pct"] == 33.3 and "autonomy_rate" in d["how"]
    driver = TestClient(app_module.app)
    driver.post("/api/auth/login", json={"username": "driver", "password": PW["driver"]})
    assert driver.get("/api/autonomy").status_code == 403


@pytest.mark.parametrize("needle", ["Autonomy rate", "Undo rate", "/api/autonomy"])
def test_autonomy_in_bundle(needle):
    from tests.test_frontend import bundle
    _, js = bundle()
    assert needle in js
