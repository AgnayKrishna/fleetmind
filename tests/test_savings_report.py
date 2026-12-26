"""Weekly savings report for the company admin: fuel saved, late deliveries avoided, decisions handled
automatically, planning time saved, each with how it was worked out, sample data tagged, CSV export.
Run: AGENT_MODE=rules python -m pytest tests"""
import csv
import io
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import app as app_module, auth, report, services  # noqa: E402
from backend.agents import AgentTeam  # noqa: E402
from backend.data import PRICES  # noqa: E402
from backend.db import Store, iso_week  # noqa: E402
from backend.sim import World  # noqa: E402

services.get_routes = lambda a, b, alternatives=False, **kw: [services._straight_route(a, b)] * (2 if alternatives else 1)
PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}
KINDS = World.ACTION_KINDS
WEEK = {"week": "2026-W49", "label": "30 Nov – 6 Dec", "from": "2026-11-30", "to": "2026-12-06"}


def client_for(username):
    c = TestClient(app_module.app)
    if username == "guest":
        assert c.post("/api/auth/guest").status_code == 200
    else:
        assert c.post("/api/auth/login", json={"username": username, "password": PW[username]}).status_code == 200
    return c


def test_build_adds_up_each_figure_and_says_how():
    events = [{"metric": "fuel_saved_eur", "value": 12.5, "detail": {"litres": 300}, "sample": True},
              {"metric": "fuel_saved_eur", "value": -2.0, "detail": {"litres": 100}, "sample": True},
              {"metric": "late_avoided", "value": 1, "detail": {}, "sample": True}]
    autonomy = {"assign": {"auto": 10}, "reroute": {"auto": 2}, "customer_notice": {"auto": 1}}
    r = report.build(WEEK, events, autonomy, KINDS, "Baltic Freight (demo)")
    f = {x["id"]: x for x in r["figures"]}
    assert f["fuel_saved"]["value"] == 10.5 and "400 L" in f["fuel_saved"]["basis"]
    assert f["late_avoided"]["value"] == 1
    assert f["auto_decisions"]["value"] == 13
    assert f["planning_time"]["value"] == round((10 * 4 + 2 * 6 + 1 * 3) / 60, 1)
    assert all(x["how"] and x["sample"] for x in r["figures"]) and r["sample"] and "Sample data" in r["note"]
    assert next(k for k in r["by_kind"] if k["kind"] == "assign") == {"kind": "assign", "label": KINDS["assign"],
                                                                      "auto": 10, "minutes_each": 4, "minutes": 40}


def test_real_data_is_not_tagged_sample():
    r = report.build(WEEK, [{"metric": "fuel_saved_eur", "value": 3, "detail": {}, "sample": False}], {}, KINDS, "X",
                     simulated=False)
    assert not r["sample"] and r["note"] is None and not any(f["sample"] for f in r["figures"])
    r = report.build(WEEK, [{"metric": "fuel_saved_eur", "value": 3, "detail": {}, "sample": True}], {}, KINDS, "X",
                     simulated=False)
    assert next(f for f in r["figures"] if f["id"] == "fuel_saved")["sample"]        # made-up stations


def test_csv_has_every_figure_and_the_method():
    r = report.build(WEEK, [], {"assign": {"auto": 3}}, KINDS, "Baltic Freight (demo)")
    text = report.to_csv(r)
    assert text.startswith("﻿") and "week 2026-W49 (30.11.2026 to 06.12.2026)" in text
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    head = rows.index(["Figure", "Value", "Unit", "Sample data", "Based on", "How it was worked out"])
    labels = [row[0] for row in rows[head + 1:head + 5]]
    assert labels == ["Fuel saved", "Late deliveries avoided", "Decisions handled automatically", "Planning time saved"]
    assert all(row[3] == "yes" and row[5] for row in rows[head + 1:head + 5])
    assert any(row[:2] == [KINDS["assign"], "3"] for row in rows)


def test_a_refuel_at_a_cheaper_station_is_recorded_with_its_method():
    w = World(seed=7)
    v = next(x for x in w.vehicles.values() if x["energy_type"] == "diesel")
    v["energy"] = v["tank"] - 200
    w._count_refuel_saving(v, {"price_eur_l": PRICES["diesel_eur_l"] - 0.10, "detour_km": 0, "name": "Test", "sample": True})
    e = w.report_events[-1]
    assert e["metric"] == "fuel_saved_eur" and e["value"] == pytest.approx(20.0, abs=0.01)
    assert e["detail"]["litres"] == 200 and e["sample"]


def test_a_reroute_that_saves_a_deadline_counts_as_late_avoided():
    w = World(seed=7)
    team = AgentTeam(w)
    v = next(x for x in w.vehicles.values() if x["energy_type"] == "diesel")
    job = w.new_job(pickup="FREEPORT", dropoff="OGRE", weight=500)
    v["job_id"], v["status"] = job["id"], "to_dropoff"
    spd = max(25.0, v["base_speed"] * w.speed_factor(v))
    a = {"remaining_km": 30.0, "delay_min_if_wait": 22, "extra_km_if_reroute": 3.6}
    job["window_end"] = w.sim + 30 / spd * 60 + 20 + 10          # 10 min to spare: the 22 min jam makes it late
    team._count_late_avoided(v, a)
    assert w.report_events[-1]["metric"] == "late_avoided" and w.report_events[-1]["detail"]["job"] == job["id"]
    job["window_end"] = w.sim + 300                                # plenty of time: nothing avoided
    n = len(w.report_events)
    team._count_late_avoided(v, a)
    assert len(w.report_events) == n


def test_the_database_keeps_report_figures_by_week():
    w = World(seed=7)
    st = Store(f"sqlite:///{Path(tempfile.mkdtemp(prefix='fm-rep-')) / 't.db'}")
    w.count_report("fuel_saved_eur", 4.5, {"litres": 50})
    w.count_report("late_avoided", 1)
    w.count_report("nonsense", 1)
    st.sync(w)
    st.sync(w)
    week = iso_week(datetime.now(timezone.utc).date())
    rows = st.report_events(week)
    assert [(r["metric"], r["value"]) for r in rows] == [("fuel_saved_eur", 4.5), ("late_avoided", 1.0)]
    assert all(r["sample"] for r in rows) and st.report_events("2000-W01") == []


def test_api_admin_only_with_csv_and_week_choice():
    admin = client_for("admin")
    r = admin.get("/api/report/savings")
    assert r.status_code == 200
    d = r.json()
    assert len(d["figures"]) == 4 and d["sample"] and len(d["weeks"]) == 12 and d["week"] == d["weeks"][0]["week"]
    older = d["weeks"][3]["week"]
    assert admin.get(f"/api/report/savings?week={older}").json()["week"] == older
    assert admin.get("/api/report/savings?week=1999-W01").status_code == 422
    c = admin.get("/api/report/savings.csv")
    assert c.status_code == 200 and c.headers["content-type"].startswith("text/csv")
    assert "attachment" in c.headers["content-disposition"] and "Fuel saved" in c.text
    for user in ("employee", "guest", "super", "driver"):
        cl = client_for(user)
        assert cl.get("/api/report/savings").status_code == 403, user
        assert cl.get("/api/report/savings.csv").status_code == 403, user


def test_admin_is_allowed_on_every_report_route():
    """The bug: as admin the report said "not allowed" (a route the server had no rule for). Each route the
    report uses must have a rule that lets the company admin in, and the admin must actually get through."""
    admin = client_for("admin")
    for path in ("/api/report/savings", "/api/report/savings.csv", "/api/report/savings/weeks"):
        found, roles = auth.rule_for("GET", path)
        assert found and "logistics_admin" in roles, path
        assert admin.get(path).status_code == 200, path


def test_past_weeks_list_with_a_csv_for_each():
    admin = client_for("admin")
    d = admin.get("/api/report/savings/weeks").json()
    assert d["ok"] and len(d["weeks"]) == 12
    first = d["weeks"][0]
    assert set(first) >= {"week", "label", "from", "to", "sample", "fuel_saved", "late_avoided", "auto_decisions",
                          "planning_time"}
    assert first["week"] == admin.get("/api/report/savings").json()["week"]          # newest first
    for w in (d["weeks"][0], d["weeks"][5], d["weeks"][-1]):
        c = admin.get(f"/api/report/savings.csv?week={w['week']}")
        assert c.status_code == 200 and w["week"] in c.headers["content-disposition"] and w["week"] in c.text
    for user in ("employee", "guest", "super", "driver"):
        assert client_for(user).get("/api/report/savings/weeks").status_code == 403, user


def test_no_week_from_before_the_company_existed(monkeypatch):
    weeks = app_module.autonomy_weeks(12)
    demo = app_module.demo
    for created, n in (("", 12), (weeks[0]["from"], 1), (weeks[2]["to"], 3), (weeks[2]["from"], 3), ("2020-01-01", 12)):
        monkeypatch.setattr(demo, "info", demo.info | {"created_at": created and f"{created}T10:00:00+00:00"})
        assert app_module.report_weeks(demo) == weeks[:n], created
    monkeypatch.setattr(demo, "info", demo.info | {"created_at": f"{weeks[2]['from']}T10:00:00+00:00"})
    admin = client_for("admin")
    assert len(admin.get("/api/report/savings").json()["weeks"]) == len(admin.get("/api/report/savings/weeks").json()["weeks"]) == 3
    assert admin.get(f"/api/report/savings?week={weeks[3]['week']}").status_code == 422


def test_unknown_route_says_the_server_may_be_older():
    r = client_for("admin").get("/api/report/nothing-here")
    assert r.status_code == 403
    assert r.json()["error"].startswith("not allowed") and "restart the server" in r.json()["error"]


def test_every_api_path_the_dashboard_calls_has_a_rule():
    """A dashboard calling a path the server has no rule for shows "not allowed" to everyone."""
    import re
    src = Path(__file__).resolve().parent.parent / "frontend" / "src"
    missing = []
    for f in src.rglob("*.ts*"):
        for m in re.finditer(r"['`](/api/[A-Za-z0-9_/.\-]*)", f.read_text(encoding="utf-8")):
            p = m.group(1)
            if p.endswith("/") or p == "/api/map/tile":          # the start of a longer path built in code
                continue
            if not any(auth.rule_for(meth, p)[0] for meth in ("GET", "POST")):
                missing.append(f"{f.name}: {p}")
    assert not missing, missing


def test_savings_report_in_bundle():
    from tests.test_frontend import bundle
    _, js = bundle()
    for needle in ("Savings report", "/api/report/savings", "How it was worked out", "Export CSV", "print",
                   "Past weeks' reports", "/api/report/savings/weeks"):
        assert needle in js, needle
