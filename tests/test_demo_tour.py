"""Demo tour: sample orders tagged "sample" (one loses money), admin only, added once; and the tour itself is
in the built dashboard. Run: AGENT_MODE=rules python -m pytest tests"""
import os
import sys
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from backend import app as app_module, auth, services  # noqa: E402
from backend.app import app, world  # noqa: E402
from backend.data import PRICES  # noqa: E402
from backend.sim import World  # noqa: E402

PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}


def client_for(username):
    c = TestClient(app)
    if username == "guest":
        assert c.post("/api/auth/guest", json={}).status_code == 200
    else:
        assert c.post("/api/auth/login", json={"username": username, "password": PW[username]}).status_code == 200
    return c


def test_sample_orders_are_tagged_and_added_once():
    admin = client_for("admin")
    r = admin.post("/api/demo/sample").json()
    assert r["ok"] and len(r["orders"]) == 3
    jobs = [world.jobs[j] for j in r["orders"]]
    assert all(j["sample"] and "(sample customer)" in j["customer"] for j in jobs)
    again = admin.post("/api/demo/sample").json()
    assert again["orders"] == r["orders"] and not again["added"]          # no duplicates while still open
    state_jobs = {j["id"]: j for j in admin.get("/api/state").json()["jobs"]}
    assert all(state_jobs[j]["sample"] for j in r["orders"] if j in state_jobs)
    assert any("[Sample data]" in e["text"] for e in world.log)


def test_one_sample_order_loses_money():
    admin = client_for("admin")
    ids = admin.post("/api/demo/sample").json()["orders"]
    econ = admin.get("/api/orders/board").json()["economics"]
    baltic = next(j for j in ids if world.jobs[j]["customer"].startswith("Baltic Wood"))
    assert econ[baltic]["loses_money"]


def test_only_the_company_admin_adds_sample_orders():
    for user in ("employee", "guest", "super", "driver"):
        assert client_for(user).post("/api/demo/sample").status_code == 403, user


def test_end_the_tour_removes_the_sample_orders():
    admin = client_for("admin")
    ids = admin.post("/api/demo/sample").json()["orders"]
    app_module.store.sync(world)
    assert set(ids) <= {r["id"] for r in admin.get("/api/history/orders?limit=1000").json()["orders"]}
    r = admin.post("/api/demo/sample/remove").json()
    assert r["ok"] and set(r["removed"]) == set(ids)
    assert not any(j.get("sample") for j in world.jobs.values())
    assert not set(ids) & {j["id"] for j in admin.get("/api/state").json()["jobs"]}
    app_module.store.sync(world)
    assert not set(ids) & {r["id"] for r in admin.get("/api/history/orders?limit=1000").json()["orders"]}
    assert all(v["job_id"] not in ids for v in world.vehicles.values())
    assert admin.post("/api/demo/sample/remove").json()["removed"] == []          # nothing left: no error
    assert admin.post("/api/demo/sample").json()["added"]                        # a new tour adds them again
    admin.post("/api/demo/sample/remove")


def test_only_the_company_admin_removes_sample_orders():
    for user in ("employee", "guest", "super", "driver"):
        assert client_for(user).post("/api/demo/sample/remove").status_code == 403, user


def tour_world():
    w = World(seed=7)

    def request_route(v, lat, lon, next_status, alternatives=False, pick=0):
        v["route_token"] += 1
        w.set_route(v, services._straight_route((v["lat"], v["lon"]), (lat, lon)))
        v["status"], v["after_route"] = next_status, next_status
    w.request_route = request_route
    return w


def test_vehicles_on_sample_orders_stop_and_other_orders_stay():
    w = tour_world()
    real = w.new_job()["id"]
    ids, _ = w.add_sample_orders(by="Alex")
    free = [vid for vid, v in w.vehicles.items() if v["status"] == "idle" and not v["job_id"]]
    with w.lock:
        w.assign(free[0], ids[0])                     # driving to the pickup
        w.assign(free[1], ids[1])
        w.vehicles[free[1]]["status"], w.vehicles[free[1]]["resume"] = "break", "to_dropoff"   # on a break mid-trip
        w.jobs[ids[1]]["status"] = "in_transit"
        w.propose("assign", "Dispatch Agent", f"Assign {ids[2]}?", f"{ids[2]} waits for a vehicle.",
                  [{"id": "ok", "label": "OK"}], "ok", lambda o: None)
    removed = w.remove_sample_orders(by="Alex")
    assert set(removed) == set(ids) and real in w.jobs
    v0, v1 = w.vehicles[free[0]], w.vehicles[free[1]]
    assert v0["job_id"] is None and v0["status"] == "idle" and v0["route"] == []
    assert v1["job_id"] is None and v1["status"] == "break" and v1["resume"] is None      # the break finishes, then it waits
    assert not any(ids[2] in a["title"] for a in w.approvals.values())
    assert "removed sample orders" in w.log[-1]["text"]


def test_delivered_sample_orders_come_off_todays_totals():
    w = tour_world()
    ids, _ = w.add_sample_orders()
    before = dict(w.kpi)
    with w.lock:
        j = w.jobs[ids[0]]
        j["status"], j["delivered_at"], j["late"] = "delivered", w.sim, True
        w.kpi["delivered"] += 1
        w.kpi["late"] += 1
        w.kpi["revenue"] += j["price_eur"]
        w.kpi["penalties"] += PRICES["late_penalty_eur"]
    w.remove_sample_orders()
    for k in ("delivered", "late", "revenue", "penalties"):
        assert w.kpi[k] == before[k], k


def test_tour_in_bundle():
    from tests.test_frontend import bundle
    _, js = bundle()
    for needle in ("Demo tour", "Demo tour (5 min)", "/api/demo/sample", "/api/demo/sample/remove", "What is real and what is sample",
                   "Driving-time co-pilot", "tour", "SIA Baltic Wood (sample)"):
        assert needle in js, needle
