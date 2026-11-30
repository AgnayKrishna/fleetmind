"""Multi-day trips: orders of about 450 km and more are planned over two days with an 11 h night rest,
within the EU driving-time rules (hours.plan_trip), and the simulation really takes that rest.
Run: AGENT_MODE=rules python -m pytest tests"""
import os
import sys
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from backend import auth, hours, services, whatif  # noqa: E402
from backend.sim import MULTI_DAY_KM, World  # noqa: E402

services.get_routes = lambda a, b, alternatives=False, **kw: [services._straight_route(a, b)] * (2 if alternatives else 1)
PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}


def fresh(now=360.0):
    return hours.DriverHours(day_start=now, week_start=now)


def check_rules(plan, h_start):
    """Walk a plan: never over 4 h 30 without a break, 9 h a day, rest starting within 13 h of the day."""
    since, today, day_start = h_start.drive_since_break, h_start.drive_today, h_start.day_start
    for s in plan["segments"]:
        if s["kind"] == "drive":
            since += s["min"]
            today += s["min"]
            assert since <= hours.BREAK_AFTER + 1 and today <= hours.DAILY_DRIVE + 1, plan
            assert s["start"] + s["min"] <= day_start + hours.DUTY_WINDOW + 1, plan
        elif s["kind"] == "break":
            assert s["min"] >= hours.BREAK_SPLIT_SECOND
            since = 0
        elif s["kind"] == "rest":
            assert s["min"] == hours.DAILY_REST and s["start"] <= day_start + hours.DUTY_WINDOW + 1
            since = today = 0
            day_start = s["start"] + s["min"]


# ---------------- the planner ----------------
def test_a_short_trip_needs_no_rest():
    p = hours.plan_trip(fresh(), 360, [("drive", 120), ("work", 20), ("drive", 90)])
    assert p["ok"] and p["rests"] == 0 and p["breaks"] == 0 and p["end"] == 360 + 230


def test_a_long_trip_gets_breaks_and_one_night_rest():
    h = fresh()
    p = hours.plan_trip(h, 360, [("drive", 60), ("work", 20), ("drive", 720), ("work", 20)])
    assert p["ok"] and p["rests"] == 1 and p["drive_min"] == 780
    kinds = [s["kind"] for s in p["segments"]]
    assert kinds == ["drive", "work", "drive", "break", "drive", "rest", "drive", "work"]
    rest = next(s for s in p["segments"] if s["kind"] == "rest")
    assert sum(s["min"] for s in p["segments"] if s["kind"] == "drive" and s["start"] < rest["start"]) == 540
    check_rules(p, h)
    assert h.drive_today == 0                                    # the driver's record isn't changed


def test_a_tired_driver_rests_sooner():
    h = fresh()
    h.drive_today, h.drive_since_break = 480, 200                # 8 h already today
    p = hours.plan_trip(h, 900, [("drive", 300)])
    rest = next(s for s in p["segments"] if s["kind"] == "rest")
    assert p["ok"] and rest["start"] == 960                       # after the last hour of today's 9 h
    check_rules(p, h)


def test_the_13_hour_duty_window_starts_the_rest():
    h = fresh(now=0)
    p = hours.plan_trip(h, 12 * 60, [("drive", 200)])             # 12 h after the day started, little driven
    rest = next(s for s in p["segments"] if s["kind"] == "rest")
    assert rest["start"] == 13 * 60
    check_rules(p, h)


def test_too_long_or_no_weekly_time_is_refused():
    assert not hours.plan_trip(fresh(), 360, [("drive", 1500)])["ok"]            # two nights
    h = fresh()
    h.drive_week = hours.WEEKLY_DRIVE - 60
    p = hours.plan_trip(h, 360, [("drive", 300)])
    assert not p["ok"] and "weekly" in p["reason"]


# ---------------- in the simulation ----------------
def make_world():
    w = World(seed=7)

    def request_route(v, lat, lon, next_status, alternatives=False, pick=0):
        v["route_token"] += 1
        w.set_route(v, services._straight_route((v["lat"], v["lon"]), (lat, lon)))
        v["status"], v["after_route"] = next_status, next_status
    w.request_route = request_route
    return w


def test_long_orders_are_two_day_orders_with_a_later_deadline():
    w = make_world()
    long_ = w.new_job(pickup="LIEPAJA", dropoff="REZEKNE", weight=8000)
    short = w.new_job(pickup="FREEPORT", dropoff="OGRE", weight=8000)
    assert long_["est_km"] >= MULTI_DAY_KM and long_["multi_day"]
    assert long_["window_end"] - long_["created"] > hours.DAILY_REST + 9 * 60
    assert not short.get("multi_day")
    jobs = {j["id"]: j for j in w.snapshot()["jobs"]}
    assert jobs[long_["id"]]["window_end_str"].startswith("Day ")


def test_dispatch_plans_the_night_rest():
    w = make_world()
    job = w.new_job(pickup="LIEPAJA", dropoff="REZEKNE", weight=8000)
    c = w.dispatch_candidates(job, limit=1)[0]
    plan = c["plan"]
    assert plan["days"] == 2 and plan["rest_min"] == hours.DAILY_REST and "km" in plan["rest_where"]
    assert c["eta"] == plan["arrive_str"] and plan["rest_start"] > w.sim


def test_a_driver_with_too_few_weekly_hours_is_not_given_a_two_day_order():
    w = make_world()
    job = w.new_job(pickup="LIEPAJA", dropoff="REZEKNE", weight=500)
    for v in w.vehicles.values():
        v["h_drive_week"] = hours.WEEKLY_DRIVE - 120
    assert w.dispatch_candidates(job, limit=5) == []


def test_the_truck_really_takes_the_night_rest_and_stays_within_the_rules():
    w = make_world()
    with w.lock:
        for j in list(w.jobs.values()):          # only our order, so the truck isn't busy elsewhere
            j["hold"] = True
        job = w.new_job(pickup="LIEPAJA", dropoff="REZEKNE", weight=8000)
        c = w.dispatch_candidates(job, limit=1)[0]
        w.assign(c["vehicle"], job["id"])
    v = w.vehicles[c["vehicle"]]
    assert job["plan"]["days"] == 2
    most_today, rested_at = 0.0, None
    for _ in range(int(40 * 60 / 2)):
        w.tick(2)
        if v.get("night_rest") and rested_at is None:
            rested_at = w.sim
            assert v["status"] == "break"
        most_today = max(most_today, v["drive_today"])
        if job["status"] == "delivered":
            break
    assert job["status"] == "delivered" and job.get("night_rest_at") is not None
    assert most_today <= hours.DAILY_DRIVE + 2                   # never over 9 h of driving in a day
    assert any("11 h night rest started" in e["text"] for e in w.log)
    assert any("night rest over" in e["text"] for e in w.log)
    assert job["delivered_at"] - job["night_rest_at"] >= hours.DAILY_REST


def test_vehicle_popup_shows_the_rest_ahead():
    w = make_world()
    job = w.new_job(pickup="LIEPAJA", dropoff="REZEKNE", weight=8000)
    c = w.dispatch_candidates(job, limit=1)[0]
    with w.lock:
        w.assign(c["vehicle"], job["id"])
    trip = next(x for x in w.snapshot()["vehicles"] if x["id"] == c["vehicle"])["trip"]
    assert trip["multi_day"] and trip["night_rest"] == "ahead" and trip["eta"].startswith("Day ")


# ---------------- orders board and what-if ----------------
def client_for(username):
    from backend.app import app
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"username": username, "password": PW[username]}).status_code == 200
    return c


def test_orders_board_shows_the_two_day_plan(monkeypatch):
    """The board passes the two-day plan through. The shared app world's trucks may all be busy, so the
    candidate is the planner's answer for one fresh vehicle."""
    from backend.app import world
    admin = client_for("admin")
    with world.lock:                                  # held: the live dispatcher leaves it alone
        job = world.new_job(pickup="LIEPAJA", dropoff="REZEKNE", weight=3000)
        job["hold"] = True
    probe = make_world()
    v = next(iter(probe.vehicles.values()))
    plan = probe.plan_for(v, job)
    monkeypatch.setattr(world, "dispatch_candidates", lambda j, limit=1, **kw: [
        {"vehicle": v["id"], "type": v["label"], "driver": v["driver"], "deadhead_km": 1.0, "eta": plan["arrive_str"],
         "on_time": True, "energy_cost_eur": 1.0, "plan": plan}] if j["id"] == job["id"] else [])
    try:
        s = admin.get("/api/orders/board").json()["suggestions"].get(job["id"])
        assert s and s["plan"]["days"] == 2 and s["plan"]["rest_start_str"].startswith("Day ")
        state_job = next(j for j in admin.get("/api/state").json()["jobs"] if j["id"] == job["id"])
        assert state_job["multi_day"] and state_job["window_end_str"].startswith("Day ")
    finally:
        with world.lock:
            world.jobs.pop(job["id"], None)


def test_what_if_a_two_day_order_is_added():
    w = make_world()
    for _ in range(20):
        w.tick(2)
    r = whatif.what_if(w, "order", pickup="LIEPAJA", dropoff="REZEKNE", weight=6000)
    assert r["ok"] and r["scenario"]["multi_day"] and "two-day trip" in r["scenario"]["text"]
    n = r["new_order"]
    assert n and n["multi_day"] and n["plan"]["days"] == 2
    assert n["delivered"] and n["night_rest_at"] and n["at"].startswith("Day ")


def test_two_day_trips_in_bundle():
    from tests.test_frontend import bundle
    _, js = bundle()
    for needle in ("2-day trip", "night rest"):
        assert needle in js, needle
