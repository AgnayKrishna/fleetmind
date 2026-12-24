"""The app restarts in the middle of the day: orders, trips, approvals and settings are as they were. "Restart" here is a
new Store and new Tenants on the same database; the last test really starts the server, kills it and starts it again."""
import json
import os
import random
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import Session

from backend import app as app_module
from backend import auth, db, migrate, services, sim, snapshot, telegram_bot
from backend.db import Store, WorldPart, WorldRun
from backend.sim import MOVING, World, task
from backend.tenants import SETUP_KEYS, REPLACE_KEY, Tenants

ROOT = Path(__file__).resolve().parent.parent
WEATHER = {"temp_c": 1.0, "precip_mm": 0, "snow_cm": 0, "wind_kmh": 5, "code": 3, "text": "Overcast", "source": "test"}


class Router:
    """Routes are ready at once, or never (lost: the app stopped before the answer)."""
    lost = False

    def __init__(self, max_workers=None):
        pass

    def submit(self, fn):
        if not Router.lost:
            fn()


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setattr(sim, "ThreadPoolExecutor", Router)
    monkeypatch.setattr(Router, "lost", False)
    monkeypatch.setattr(services, "get_routes", lambda a, b, alternatives=False, **kw:
                        services._straight_routes(a, b, alternatives))
    monkeypatch.setattr(services, "get_weather", lambda *a: dict(WEATHER))
    random.seed(5)


@pytest.fixture(scope="module")
def empty_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("restart") / "empty.db"
    Store(f"sqlite:///{path}").engine.dispose()
    return path


@pytest.fixture
def url(empty_db, tmp_path):
    shutil.copy(empty_db, tmp_path / "fm.db")
    return f"sqlite:///{tmp_path / 'fm.db'}"


def start(url, cid="default"):
    """The app starts (without its background threads). A company id that isn't there yet becomes a live company."""
    store = Store(url)
    if cid != "default":
        store.add_company(cid, cid.title(), "live")
    return Tenants(store).get(cid)


def drive(t, minutes=60, step=2.0):
    for _ in range(int(minutes / step)):
        t.world.tick(step)


def on_the_road(t, far=0.0, loaded=False):
    return next(v for v in t.world.vehicles.values() if v["status"] in MOVING and v["job_id"]
                and v["route_km"] - v["pos_km"] > far and (not loaded or v["status"] == "to_dropoff"))


def state(t, log=False):
    """Everything that must survive, comparable (JSON, so 1 == 1.0 and tuples are lists)."""
    w = t.world
    out = {k: getattr(w, k) for k in snapshot.MAIN} | {
        "sim": w.sim, "vehicles": w.vehicles, "jobs": w.jobs, "messages": list(w.messages), "actions": w.actions,
        "approvals": {k: a for k, a in w.approvals.items() if a["state"] == "pending"}, "places": w.locations,
        "settings": t.settings(), "ask": sorted(w.ask_first_kinds), "scan": [t.team.next_scan, t.team.anomaly_at]}
    out["seq"] = {k: n for k, n in w.seq.items() if k != "log"}
    if log:
        out["log"] = list(w.log)[-snapshot.LOG_LINES:]
    return json.loads(snapshot._json(out))


def differences(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in a.keys() | b.keys() for d in differences(a.get(k, "-"), b.get(k, "-"), f"{path}/{k}")]
    return [] if a == b else [f"{path}: {str(a)[:200]} != {str(b)[:200]}"]


def parts(store):
    with Session(store.engine) as s:
        return {p.part: p.data for p in s.scalars(select(WorldPart).where(WorldPart.company == store.company))}


def full_day(t):
    """A morning in the simulation with something of everything in it."""
    w = t.world
    t.store.set_setting("company_name", "Mine")
    t.store.set_setting(SETUP_KEYS["depots"], [{"key": "MY_YARD", "name": "My yard", "lat": 56.9, "lon": 24.2}])
    t.store.set_setting(SETUP_KEYS["vehicles"], [{"id": "OWN-1", "type": "van_diesel", "home_depot": "MY_YARD",
                                                  "driver": "Own Driver"}])
    t.apply_saved_setup()
    drive(t, 240)
    t.team._breakdown(on_the_road(t)["id"], "dashboard")
    t.team._traffic(on_the_road(t, far=12)["id"], "dashboard")
    t.team._weather(None, "dashboard")
    t.set_ask_first(["assign", "service_trip"], "x")
    w.new_job()
    drive(t, 10)
    v = [v for v in w.vehicles.values() if v["status"] in MOVING and v["job_id"]][-1]
    v["energy"] = v["tank"] * 0.18
    assert w.add_energy_stop(v["id"])["ok"]
    assert w.driver_action(on_the_road(t)["id"], "break")["ok"]
    w.send_message(v["id"], "call me")
    w.speed, w.paused = 5.0, True


def test_everything_is_as_it_was(url, request):
    for address in (url, request.getfixturevalue("pg_url")):
        t = start(address)
        full_day(t)
        before = state(t, log=True)
        assert before["approvals"] and before["actions"] and before["zones"] and before["storm"] and before["messages"]
        assert {"break", "to_fuel", "broken"} <= {v["status"] for v in t.world.vehicles.values()}
        assert any(j["status"] == "delivered" for j in t.world.jobs.values()) and before["kpi"]["km"] > 100
        t.stop()
        t2 = start(address)
        after = state(t2, log=True)
        assert after["log"][:-1] == before["log"][-len(after["log"]) + 1:]
        assert "as they were" in after["log"][-1]["text"]
        del before["log"], after["log"]
        assert differences(before, after) == []
        # and the day goes on from there
        km, n = t2.world.kpi["km"], t2.world.kpi["delivered"]
        drive(t2, 120)
        assert t2.world.kpi["km"] > km and t2.world.kpi["delivered"] > n
        assert t2.store.sync(t2.world)
        assert t2.store.run == t.store.run
        for x in (t, t2):
            x.store.engine.dispose()


# ---------------- approvals, Undo and Redo ----------------
def breakdown(t):
    drive(t, 60)
    for i in (1, 2):                   # two that can take over
        t.world.add_vehicle(f"SPARE-{i}", "truck_diesel", "RIGA_DEPOT")
    t.team._breakdown(on_the_road(t, loaded=True)["id"], "dashboard")


def urgent(t):
    drive(t, 20)
    t.set_ask_first(["assign"], "x")
    t.team._urgent(None, "dashboard")


def weather(t):
    drive(t, 20)
    t.set_ask_first(["customer_notice"], "x")
    for j in t.world.jobs.values():
        j["window_end"] = t.world.sim + 5
    t.team._weather(None, "dashboard")


def reroute(t):
    drive(t, 20)
    t.set_ask_first(["reroute"], "x")
    t.team._traffic(on_the_road(t, far=12)["id"], "dashboard")


def service(t):
    t.set_ask_first(["service_trip"], "x")
    v = next(iter(t.world.vehicles.values()))
    v["km_since_service"], t.team.next_scan = v["service_km"] - 10, 0
    t.team.periodic(t.world, t.world.sim)


def assignment(t):
    t.set_ask_first(["assign"], "x")
    t.world._routine_dispatch()


@pytest.mark.parametrize("make, option, approve", [
    (breakdown, "assign", True), (breakdown, "wait_repair", True), (breakdown, None, False),
    (urgent, "assign", True), (urgent, None, False),
    (weather, "notify_extend", True), (weather, "hold_long_haul", True), (reroute, "reroute_all", True),
    (reroute, "wait", True), (service, "send", True), (service, "later", False),
    (assignment, "assign", True), (assignment, "skip", False)])
def test_an_approval_does_the_same_after_a_restart(url, make, option, approve):
    t = start(url)
    make(t)
    a = next(a for a in reversed(t.world.approvals.values()) if a["state"] == "pending")
    if option and approve:
        option = next(o["id"] for o in a["options"] if o["id"].startswith(option))
    t.stop()
    t2 = start(url)
    before = state(t2)
    lines = []
    for x in (t, t2):
        n = x.world.seq["log"]
        assert x.team.resolve(a["id"], option, approve, {"name": "Eva", "username": "eva", "role": "employee"})["ok"]
        assert not x.team.resolve(a["id"], option, approve)["ok"], "only once"
        lines.append([e["text"] for e in x.world.log if e["id"] > n])
    assert lines[0] == lines[1] and differences(state(t), state(t2)) == []
    assert not approve or differences(before["jobs"] | before["vehicles"],
                                      state(t2)["jobs"] | state(t2)["vehicles"]) or option == "wait"
    t2.stop()
    row = next(r for r in t2.store.history("approvals") if r["id"] == a["id"])
    assert row["state"] == ("approved" if approve else "rejected") and "Eva" in row["decided_by"]
    assert a["id"] not in start(url).world.approvals


def decide(t, a, option=None):
    n = t.world.seq["log"]
    assert t.team.resolve(a["id"], option or a["recommended"], True)["ok"]
    return " ".join(e["text"] for e in t.world.log if e["id"] > n)


def test_an_approval_checks_the_world_again(url):
    t = start(url)
    breakdown(t)
    a = next(iter(t.world.approvals.values()))
    assert a["recommended"].startswith("assign:")
    t.stop()
    vid, args = a["recommended"].split(":")[1], a["apply"]["args"]
    # the chosen vehicle is busy by now: the next best one, not the busy one
    t2 = start(url)
    t2.world.vehicles[vid].update(status="service", phase_until=t2.world.sim + 60)
    assert f"{vid} is no longer free" in decide(t2, a)
    assert t2.world.jobs[args["jid"]]["vehicle"] not in (None, vid) and t2.world.vehicles[vid]["status"] == "service"
    # the order is gone or done: nothing changes, and the log says so
    for change in (lambda w: w.jobs.pop(args["jid"]), lambda w: w.jobs[args["jid"]].update(status="delivered")):
        t.store.take_over()
        t.store.replaced = False
        t3 = start(url)
        change(t3.world)
        before = state(t3)["vehicles"]
        assert "changed nothing" in decide(t3, a) and state(t3)["vehicles"] == before
    # "wait for the repair", but it is repaired already: it doesn't wait for a repair that never comes
    t4 = start(url)
    broken = t4.world.vehicles[args["broken_id"]]
    broken["phase_until"] = t4.world.sim
    t4.world._finish_phase(broken)
    decide(t4, a, "wait_repair")
    job = t4.world.jobs[args["jid"]]
    assert job["status"] == "assigned" and t4.world.vehicles[job["vehicle"]]["job_id"] == job["id"]


def test_undo_and_redo_after_a_restart(url):
    t = start(url)
    drive(t, 10)
    w = t.world
    t.team._traffic(on_the_road(t, far=12)["id"], "dashboard")
    v = next(v for v in w.vehicles.values() if v["status"] == "idle")
    v["km_since_service"] = v["service_km"]
    t.team._send_for_service(v, 0)
    plain_function = w.record_action("Route Agent", "old style", [v["id"]], undo=lambda w: "undone", kind="reroute")
    sent = w.record_action("Dispatch Agent", "told a customer", [v["id"]], kind="customer_notice")
    ids = {a["kind"]: a["id"] for a in w.actions.values() if a["undo"] and a["id"] != plain_function
           and (a["kind"] != "assign" or w.jobs[a["job"]]["status"] == "assigned")}
    assert set(ids) == {"assign", "reroute", "service_trip"}
    t.stop()
    t2 = start(url)
    for aid in ids.values():
        for x in (t, t2):
            assert x.world.undo_action(aid, by="Eva", reason="no")["ok"]
    assert differences(state(t)["vehicles"], state(t2)["vehicles"]) == []
    t2.stop()
    t3 = start(url)              # undone before the second restart, put back after it
    for aid in ids.values():
        assert not t3.world.undo_action(aid)["ok"]
        for x in (t, t3):
            assert x.world.redo_action(aid, by="Eva")["ok"]
    assert differences(state(t)["vehicles"], state(t3)["vehicles"]) == []
    # what can't be undone says so and shows no button
    for aid in (plain_function, sent):
        assert t3.world.undo_action(aid) == {"ok": False, "error": "this one can't be undone"}
        assert next(a for a in t3.world.actions_view() if a["id"] == aid)["reversible"] is False


# ---------------- vehicles in the middle of something ----------------
def test_a_route_that_was_being_calculated_is_asked_again(url):
    t = start(url)
    drive(t, 20)
    v, w = on_the_road(t), t.world
    Router.lost = True
    t_ = w.target_of(v)
    w.request_route(v, t_["lat"], t_["lon"], v["status"], alternatives=True, pick=1)
    u = on_the_road(t)
    u["route"], u["cum"] = [], []            # says it drives, but has no route
    x = next(x for x in w.vehicles.values() if x["status"] == "idle")
    x.update(status="routing", after_route="to_dropoff")          # nowhere to go
    t.stop()
    Router.lost = False
    w2 = start(url).world
    assert w2.vehicles[v["id"]]["status"] == v["after_route"] and w2.vehicles[v["id"]]["route"]
    assert w2.vehicles[u["id"]]["status"] == u["status"] and w2.vehicles[u["id"]]["route"]
    assert w2.vehicles[x["id"]]["status"] == "idle"
    assert not any(y["status"] == "routing" for y in w2.vehicles.values())


def test_an_order_without_a_decision_yet_goes_back_to_the_queue(url):
    t = start(url)
    drive(t, 20)
    t.team._decide = lambda *a, **k: 1 / 0              # the app stops while the agents are still thinking
    with pytest.raises(ZeroDivisionError):
        t.team._breakdown(on_the_road(t)["id"], "dashboard")
    job = next(j for j in t.world.jobs.values() if j.get("deciding"))
    assert job["hold"]
    t.stop()
    w = start(url).world
    assert w.jobs[job["id"]]["hold"] is False and "deciding" not in w.jobs[job["id"]]


def test_a_photo_added_after_delivery_is_kept(url):
    t = start(url)
    drive(t, 240)
    t.store.sync(t.world)
    jid = next(j["id"] for j in t.world.jobs.values() if j["status"] == "delivered")
    t.world.add_photo(jid, {"id": "p1", "kind": "jpg"})
    t.store.sync(t.world)
    assert start(url).world.jobs[jid]["photos"] == [{"id": "p1", "kind": "jpg"}]


def test_what_was_removed_stays_removed(url):
    t = start(url)
    ids, _ = t.world.add_sample_orders()
    t.store.sync(t.world)
    t.store.sync(t.world, forget=t.world.remove_sample_orders())
    t.store.set_setting(SETUP_KEYS["vehicles"], [{"id": "OWN-1", "type": "van_diesel", "home_depot": "RIGA_DEPOT"}])
    t.store.set_setting(REPLACE_KEY, True)
    t.apply_saved_setup()
    t.store.sync(t.world)
    t2 = start(url)
    assert set(t2.world.vehicles) == {"OWN-1"} and not set(ids) & set(t2.world.jobs)
    assert not {r["id"] for r in t2.store.history("orders", limit=1000)} & set(ids)


def test_the_daily_telegram_summary_is_not_sent_twice(url):
    from datetime import datetime, timezone
    t, evening = start(url), datetime(2026, 12, 22, 19, 0, tzinfo=timezone.utc)
    assert telegram_bot.Bot(t.world, t.store, telegram_bot.FakeTransport()).summary_due(evening)
    t2 = start(url)
    assert not telegram_bot.Bot(t2.world, t2.store, telegram_bot.FakeTransport()).summary_due(evening)


# ---------------- a live company: the real clock ----------------
@pytest.fixture
def clock(monkeypatch):
    now = {"min": sim.LIVE_BASE + 1440 * 20_000 + 10 * 60.0}
    for m in (sim, snapshot):
        monkeypatch.setattr(m, "live_now", lambda n=None: now["min"])
    return now


def live_day(url, clock):
    t = start(url, "carrier")
    w = t.world
    for i in range(3):
        w.add_vehicle(f"TR-{i}", "truck_diesel", "RIGA_DEPOT", driver=f"Driver {i}")
        w.create_order("RIGA_DEPOT", "LIEPAJA", 5000)
    for _ in range(30):
        clock["min"] += 1
        w.tick(1)
    w.add_vehicle("TR-3", "truck_diesel", "RIGA_DEPOT", driver="Driver 3")
    for v in w.vehicles.values():
        v.update(drive_today=200.0, drive_since_break=100, h_drive_week=900.0, last_drive=w.sim)
    return t


def test_live_time_passes_but_nothing_is_made_up(url, clock):
    t = live_day(url, clock)
    w = t.world
    on_break, driving, _, waiting = w.vehicles.values()
    assert (driving["status"], waiting["status"]) == ("to_pickup", "idle")
    w.driver_action(on_break["id"], "break")
    t.stop()
    before, stopped_at = state(t), clock["min"]
    clock["min"] += 90
    t2 = start(url, "carrier")
    w2 = t2.world
    assert w2.sim == stopped_at + 90 and "off for 90 min" in w2.log[-1]["text"]
    b = w2.vehicles[on_break["id"]]
    assert b["status"] == "to_pickup" and b["resume"] is None                # its 45 min break is over
    after = state(t2)
    for key in ("jobs", "kpi", "messages", "actions", "zones"):
        assert differences(before[key], after[key]) == []
    assert differences(before["vehicles"][driving["id"]], after["vehicles"][driving["id"]]) == []     # hours too
    t2.stop()
    clock["min"] += 9.6 * 60                # 11 h since the last drive: a daily rest, but not a new driving week
    w3 = start(url, "carrier").world
    rested, v = w3.vehicles[waiting["id"]], w3.vehicles[driving["id"]]
    assert (rested["drive_today"], rested["drive_since_break"], rested["h_drive_week"]) == (0, 0, 900)
    assert (v["drive_today"], v["h_drive_week"]) == (200, 900), "on a trip: nobody said that this driver rested"
    assert (v["lat"], v["lon"], v["odometer"]) == (driving["lat"], driving["lon"], driving["odometer"])


def test_a_live_break_that_is_not_over_goes_on(url, clock):
    t = live_day(url, clock)
    v = next(iter(t.world.vehicles.values()))
    t.world.driver_action(v["id"], "break")
    t.stop()
    clock["min"] += 20
    w = start(url, "carrier").world
    assert w.vehicles[v["id"]]["status"] == "break"
    clock["min"] += 26
    w.tick(26)
    assert w.vehicles[v["id"]]["status"] == "to_pickup"


# ---------------- saving: little, together, and only by one process ----------------
def written(engine, do):
    """The world_parts written while do() runs."""
    out = []

    def seen(conn, cursor, statement, params, context, many):
        if "world_parts" in statement and not statement.startswith("SELECT"):
            out.extend(str(x) for p in (params if many else [params]) for x in (p.values() if isinstance(p, dict) else p))
    event.listen(engine, "before_cursor_execute", seen)
    try:
        do()
    finally:
        event.remove(engine, "before_cursor_execute", seen)
    return {x for x in out if x in ("main", "vehicles", "log", "messages", "actions") or x.startswith("route:")}


def test_only_what_changed_is_written(url):
    t = start(url)
    drive(t, 30)
    st, w = t.store, t.world
    assert {"main", "vehicles", "log"} < written(st.engine, lambda: st.sync(w))
    assert written(st.engine, lambda: st.sync(w)) == set()
    w.send_message("LV-T01", "hello")
    assert written(st.engine, lambda: st.sync(w)) == {"main", "log", "messages"}
    routes = {k for k in parts(st) if k.startswith("route:")}
    assert routes == {f"route:{v['id']}" for v in w.vehicles.values() if v["route"]}
    v = on_the_road(t)
    w._move(v, 0.01)
    assert written(st.engine, lambda: st.sync(w)) <= {"main", "vehicles", "log"}, "no route again"
    w._arrive(v)
    st.sync(w)
    assert f"route:{v['id']}" not in parts(st)


def test_a_hundred_vehicles_hold_the_lock_only_briefly(url):
    t = start(url)
    w = t.world
    for i in range(70):
        w.add_vehicle(f"X-{i}", "truck_diesel", "RIGA_DEPOT")
        w.new_job()
    drive(t, 60)
    t.store.sync(w)
    times = []
    for _ in range(5):
        a = time.perf_counter()
        with w.lock:
            got = snapshot.pack(w)
        times.append(time.perf_counter() - a)
    print(f"pack: {min(times) * 1000:.0f} ms, {sum(map(len, got.values())) // 1024} KB, {len(w.vehicles)} vehicles")
    assert min(times) < 0.25


def test_a_failed_save_leaves_nothing_half_done(url):
    t = start(url)
    drive(t, 20)
    t.store.sync(t.world)
    with Session(t.store.engine) as s:
        orders = {r.id: r.data for r in s.scalars(select(db.Order))}
    saved = parts(t.store)
    drive(t, 60)
    line = next(e for e in reversed(t.world.log) if e["kind"] == "decision")
    agent, line["agent"] = line["agent"], None                            # refused by the database, after the orders
    with pytest.raises(Exception, match="NOT NULL"):
        t.store.sync(t.world)
    with Session(t.store.engine) as s:
        assert {r.id: r.data for r in s.scalars(select(db.Order))} == orders
    assert parts(t.store) == saved
    line["agent"] = agent
    t.store.sync(t.world)
    assert differences(state(t), state(start(url))) == []


def test_an_older_process_can_not_overwrite_the_new_one(url, request):
    for address in (url, request.getfixturevalue("pg_url")):
        old = start(address)
        drive(old, 20)
        old.store.sync(old.world)
        new = start(address)
        drive(new, 10)
        new.world.send_message("LV-T01", "from the new one")
        new.store.sync(new.world)
        saved = parts(new.store)
        old.world.create_order("OGRE", "CESIS", 700)
        drive(old, 40)
        assert old.store.sync(old.world) == 0 and old.store.replaced and not old.save()
        old.stop()
        assert parts(new.store) == saved and new.save()
        assert list(start(address).world.messages)[-1]["text"] == "from the new one"
        for x in (old, new):
            x.store.engine.dispose()


def test_a_replaced_process_refuses_changes_and_stops_if_the_new_one_dies(monkeypatch):
    t = app_module.tenants.create("Deploy carrier", "simulation")
    try:
        t.store.seed_users([{"username": "deploy-admin", "name": "D", "role": "logistics_admin", "password": "test-deploy-1"}],
                           auth.hash_password)
        c = TestClient(app_module.app)
        assert c.post("/api/auth/login", json={"username": "deploy-admin", "password": "test-deploy-1"}).status_code == 200
        order = {"pickup": "OGRE", "dropoff": "CESIS", "weight": 500}
        jid = c.post("/api/orders", json=order).json()["job"]["id"]
        assert t.store.get_order(jid), "saved before the answer"
        Store(company=t.id, shared=t.store).take_over()              # the new process starts
        r = c.post("/api/orders", json=order)
        assert r.status_code == 503 and "being updated" in r.json()["error"] and r.headers["retry-after"]
        assert c.post("/api/control", json={"action": "pause"}).status_code == 503
        assert c.get("/api/state").status_code == 200
        gave_up = []
        monkeypatch.setattr(t.store, "_give_up", lambda: gave_up.append(1))
        monkeypatch.setattr(db, "OWNER_GONE_S", 0.05)
        with Session(t.store.engine) as s, s.begin():                 # the new one is alive
            s.get(WorldRun, t.id).saved_at = "a"
        t.store._watch_owner()
        time.sleep(0.06)
        with Session(t.store.engine) as s, s.begin():
            s.get(WorldRun, t.id).saved_at = "b"
        t.store._watch_owner()
        assert not gave_up
        time.sleep(0.2)          # well over the limit: the Windows clock moves in steps of 16 ms
        t.store._watch_owner()
        assert gave_up
    finally:
        t.world.stopped = True
        app_module.tenants._t.pop(t.id)


# ---------------- a saved day that can't be read ----------------
def spoil(url, sql, **values):
    eng = create_engine(url)
    with eng.begin() as con:
        assert con.execute(text(sql), values).rowcount
    eng.dispose()


@pytest.mark.parametrize("sql, value", [
    ("UPDATE world_parts SET data = :v WHERE part = 'main'", '{"mode": "simul'),
    ("UPDATE world_parts SET data = :v WHERE part = 'vehicles'", '[{"id": "LV-T01"}]'),
    ("DELETE FROM world_parts WHERE part = 'main' AND :v = :v", "x"),
    ("UPDATE world_runs SET format = :v", 99)])
def test_a_damaged_or_newer_saved_day_never_stops_the_app(url, sql, value):
    t = start(url)
    breakdown(t)
    drive(t, 60)
    t.stop()
    spoil(url, sql, v=value)
    broken = parts(t.store)
    t2 = start(url)
    w = t2.world
    assert any(e["kind"] == "alert" and "could not be read" in e["text"] for e in w.log)
    open_before = {j["id"] for j in t.world.jobs.values() if j["status"] != "delivered"}
    assert open_before <= set(w.jobs) and w.sim == t.world.sim
    assert set(w.approvals) == {a["id"] for a in t.world.approvals.values() if a["state"] == "pending"} != set()
    for j in w.jobs.values():
        assert not j["vehicle"] or j["status"] == "delivered" or w.vehicles[j["vehicle"]]["job_id"] == j["id"]
    assert not any(v["status"] == "routing" for v in w.vehicles.values())
    t2.store.sync(w)                                    # saving goes on, and what couldn't be read is kept as it was
    kept = {k.split(":", 1)[1]: d for k, d in parts(t2.store).items() if k.startswith("unread")}
    assert kept == broken
    decide(t2, next(iter(w.approvals.values())))
    drive(t2, 30)
    t2.stop()
    t3 = start(url)
    assert differences(state(t2), state(t3)) == []
    assert {k: d for k, d in parts(t3.store).items() if k.startswith("unread")}


def test_one_damaged_part_loses_only_that_part(url):
    t = start(url)
    drive(t, 60)
    v = on_the_road(t)
    t.world.send_message("LV-T01", "hello")
    t.stop()
    for part in ("messages", f"route:{v['id']}"):
        spoil(url, "UPDATE world_parts SET data = '[[' WHERE part = :p", p=part)
    t2 = start(url)
    a, b = state(t), state(t2)
    assert b["messages"] == [] and b["vehicles"][v["id"]]["route"], "the route was asked again"
    for x in (a, b):
        x.pop("messages")
        x["vehicles"].pop(v["id"])
    assert differences(a, b) == []
    assert any("messages" in e["text"] and e["kind"] == "alert" for e in t2.world.log)
    assert sum(k.startswith("unread") for k in parts(t2.store)) == 2


def test_a_database_from_before_this_version(tmp_path, clock):
    """No saved day yet: a live company gets its open orders back; an old approval has no data to act on: expired."""
    url = f"sqlite:///{tmp_path / 'old.db'}"
    eng = create_engine(url)
    migrate.upgrade(eng, "0004")
    job = World(seed=1).new_job() | {"id": "J150"}
    with eng.begin() as con:
        con.execute(text("INSERT INTO companies (id, name, mode, status, created_at) VALUES ('carrier', 'C', 'live', 'active', 'x')"))
        con.execute(text("INSERT INTO orders (company, id, seq, run, pickup, dropoff, weight, cargo, priority, status, late, "
                         "created_sim, data, updated_at) VALUES ('carrier', 'J150', 150, 'r', 'a', 'b', 5, 'c', 'normal', "
                         "'pending', false, 1, :d, 'x')"), {"d": json.dumps(job)})
        con.execute(text("INSERT INTO approvals (company, id, seq, run, event, title, summary, state, created_sim, data, "
                         "updated_at) VALUES ('carrier', 'A5', 5, 'r', 'x', 't', 's', 'pending', 'x', '{}', 'x')"))
    eng.dispose()
    t = start(url, "carrier")
    assert list(t.world.jobs) == ["J150"] and not t.world.approvals and t.world.seq["appr"] == 5
    assert t.store.history("approvals")[0]["state"] == "expired"
    t.stop()
    assert list(start(url, "carrier").world.jobs) == ["J150"]


# ---------------- separation ----------------
def test_each_company_gets_its_own_day_and_no_secret_is_saved(url):
    a = start(url)
    a.store.add_company("other", "Other", "simulation")
    both = Tenants(Store(url))
    a, b = both.get("default"), both.get("other")
    b.store.seed_users([{"username": "b-admin", "name": "B", "role": "logistics_admin", "password": "test-carrier-9"}],
                       auth.hash_password)
    for t, mark in ((a, "AOWN"), (b, "BSECRET")):
        drive(t, 20)
        for v in t.world.vehicles.values():
            v["driver"] = mark
        breakdown(t)
        t.world.send_message("LV-T01", mark)
    both.stop()
    again = Tenants(Store(url))
    for cid, mark, other in (("default", "AOWN", "BSECRET"), ("other", "BSECRET", "AOWN")):
        saved = json.dumps(parts(again.get(cid).store))
        assert mark in saved and other not in saved
        assert differences(state(both.get(cid)), state(again.get(cid))) == []
        user = b.store.get_user("b-admin")
        assert user["password_hash"] not in saved and "test-carrier-9" not in saved and "password" not in saved.lower()


def test_tasks_are_plain_data():
    """Nothing that is saved can run code by itself: only a name from the list, with JSON arguments."""
    assert not sim.is_task({"do": "system", "args": {}}) and sim.is_task(task("undo_assignment", vid="x", jid="y"))
    assert snapshot.plain({"apply": lambda c: c}, "apply") == {"apply": None}
    for f in ("snapshot.py", "db.py", "tenants.py"):
        assert "pickle" not in (ROOT / "backend" / f).read_text(encoding="utf-8")


# ---------------- the real thing ----------------
SERVER = """
import signal, sys, threading
from backend import db, services
if sys.argv[2] == "no-sync":            # then only an answered change or a clean stop saves
    db.Store.start = lambda *a: None
services.get_routes = lambda a, b, alternatives=False, **kw: services._straight_routes(a, b, alternatives)
services.get_weather = lambda *a: {"temp_c": 1, "precip_mm": 0, "snow_cm": 0, "wind_kmh": 5, "code": 3, "text": "x", "source": "x"}
import uvicorn
from backend.app import app
threading.Thread(target=lambda: (sys.stdin.readline(), signal.raise_signal(signal.SIGTERM)), daemon=True).start()
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
"""


def server(url, tmp_path, sync="sync"):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = os.environ | {"DATABASE_URL": url, "ROUTE_CACHE": str(tmp_path / "routes.json"), "PYTHONPATH": str(ROOT)}
    p = subprocess.Popen([sys.executable, "-c", SERVER, str(port), sync], cwd=tmp_path, env=env, stdin=subprocess.PIPE, text=True)
    c = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=20)
    try:
        for _ in range(200):
            assert p.poll() is None, "the server stopped by itself"
            try:
                if c.get("/api/health").status_code == 200:
                    break
            except httpx.TransportError:
                time.sleep(0.1)
        admin = next(u for u in auth.DEMO_USERS if u["role"] == "logistics_admin")
        assert c.post("/api/auth/login", json={k: admin[k] for k in ("username", "password")}).status_code == 200
        return p, c
    except BaseException:
        p.kill()
        raise


def test_the_real_server_is_killed_and_started_again(url, tmp_path):
    running = []
    try:
        p, c = server(url, tmp_path)
        running.append(p)
        order = {"pickup": "OGRE", "dropoff": "CESIS", "weight": 500, "customer": "Kept Ltd"}
        c.post("/api/control", json={"action": "speed", "value": 10})
        time.sleep(3)                                           # some trips start
        jid = c.post("/api/orders", json=order).json()["job"]["id"]
        assert c.post("/api/vehicles/LV-T01/message", json={"text": "still here?"}).json()["ok"]
        before = c.get("/api/state").json()
        p.kill()                                                # no goodbye, right after the last answer
        p.wait(10)
        p, c = server(url, tmp_path, "no-sync")
        running.append(p)
        after = c.get("/api/state").json()
        assert before["sim"] <= after["sim"] + 25 and after["speed"] == 10             # 2 s at 10 min/s, at most
        assert after["kpi"]["km"] > 0 and len(after["vehicles"]) == len(before["vehicles"])
        assert any(j["id"] == jid and j["customer"] == "Kept Ltd" for j in after["jobs"])
        assert any("The app restarted" in e["text"] for e in after["log"])
        c.post("/api/control", json={"action": "resume"})
        time.sleep(1.5)
        end = c.get("/api/state").json()
        p.stdin.write("stop\n")                                 # SIGTERM: a clean stop
        p.stdin.flush()
        p.wait(20)
    finally:
        for p in running:
            p.kill()
            p.wait(10)
    t = start(url)
    w = t.world
    assert end["sim"] > after["sim"] and w.sim >= end["sim"] and w.kpi["km"] >= end["kpi"]["km"] - 0.1
    assert w.messages[-1]["text"] == "still here?" and w.jobs[jid]
