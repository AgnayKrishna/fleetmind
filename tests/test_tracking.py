"""Live GPS in the running app: only a tracker moves a live vehicle, a simulation takes no GPS data, silent vehicles say
so, and nobody sees another company's trackers or any key. Mapon is a made-up server (httpx.MockTransport)."""
import json
import logging
import threading
import time
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from test_restart import _offline, clock, empty_db, start, url  # noqa: F401 - fixtures

from backend import auth, sealed, sim, tracking
from backend.app import app, tenants
from backend.trackers import inbox
from backend.trackers.base import Reading
from backend.tracking import Refused, Tracking, imei_error, signal

IMEI, IMEI2 = "356307042441013", "490154203237518"
KEY = "made-up-mapon-" + "key-123"
SECRET = "made-up-gateway-" + "secret-0123456789"
SEAL = "MDEyMzQ1Njc4OTAxMjM0NTY3ODkwMTIzNDU2Nzg5MDE="            # 32 made-up bytes
RIGA, NEAR = (56.95, 24.10), (56.96, 24.12)


@pytest.fixture(autouse=True)
def _secrets(monkeypatch):
    monkeypatch.setenv("TRACKER_KEY_SECRET", SEAL)
    monkeypatch.setenv("TRACKER_GATEWAY_SECRET", SECRET)
    monkeypatch.setattr(Tracking, "start", lambda self: None)       # tests ask themselves: tracking.poll()


class Mapon:
    """A made-up Mapon. units: {id: (minutes ago, lat, lon, more)}."""
    def __init__(self, now):
        self.now, self.units, self.fail, self.asked, self.route = now, {}, None, [], []
        self.transport = httpx.MockTransport(self.answer)

    def answer(self, request):
        self.asked.append(request)
        if self.fail:
            return self.fail() if callable(self.fail) else self.fail
        if request.headers.get("key") != KEY:
            return httpx.Response(200, json={"error": {"code": 1004, "msg": f"bad key {request.headers.get('key')}"}})
        if "route/list" in request.url.path:
            return httpx.Response(200, json={"data": {"units": [{"routes": [{"decoded_route": {"points": self.route}}]}]}})
        return httpx.Response(200, json={"data": {"units": [
            {"unit_id": int(u), "number": f"LV-{u}", "label": "x", "lat": lat, "lng": lon,
             "last_update": self.stamp(ago)} | more for u, (ago, lat, lon, more) in self.units.items()]}})

    def stamp(self, ago):
        return (self.now() - timedelta(minutes=ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def live(address, clock, n=2):  # noqa: F811
    t = start(address, "carrier")
    for i in range(n):
        if f"TR-{i}" not in t.world.vehicles:
            t.world.add_vehicle(f"TR-{i}", "truck_diesel", "RIGA_DEPOT", driver=f"Driver {i}")
    t.tracking.clock = lambda: datetime.fromtimestamp((clock["min"] - sim.LIVE_BASE) * 60, UTC)
    t.mapon = Mapon(t.tracking.clock)
    t.tracking.transport = t.mapon.transport
    return t


def go(t, clock, minutes):  # noqa: F811
    clock["min"] += minutes
    t.world.tick(minutes)


def at(t, place, ago=0, **more):
    return Reading("", t.tracking.clock() - timedelta(minutes=ago), *place, **more)


def shown(t, vid="TR-0"):
    return next(v for v in t.world.snapshot()["vehicles"] if v["id"] == vid)


# ---------------- pure rules ----------------
@pytest.mark.parametrize("speed, ignition, minutes", [
    (60, True, 15), (60, None, 15), (0, True, 15), (None, None, 15), (0, None, 60), (0, False, 25 * 60), (40, False, 15)])
def test_when_a_vehicle_counts_as_silent(speed, ignition, minutes):
    gps = {"at": 1000.0, "speed_kmh": speed, "ignition": ignition}
    assert signal(gps, 1000 + minutes * 60 - 1) == "ok" and signal(gps, 1000 + minutes * 60) == "no_signal"
    assert signal(gps | {"cut": True}, 1001) == "no_signal"
    assert signal(None, 0) == signal(gps | {"at": None}, 0) == "never"


def test_a_mistyped_imei_is_caught():
    assert imei_error(IMEI) is None and imei_error(IMEI2) is None
    assert "typing mistake" in imei_error("356307042441014") and "15 digits" in imei_error("123")
    assert "15 digits" in imei_error("٣" * 15)


# ---------------- a live vehicle ----------------
def test_what_nobody_measures_is_not_known(url, clock):  # noqa: F811
    t = live(url, clock)
    w = t.world
    w.kpi["revenue"], w.kpi["delivered"] = 500.0, 1
    w.history = [{"t": "10:00", "cost": 0.0, "delivered": 1, "late": 0}]
    s = w.snapshot()
    k = s["kpi"]
    assert k["revenue"] == 500 and k["costs_known"] is False and s["history"][0]["cost"] is None
    assert {k[x] for x in sim.NOT_MEASURED} == {None}, "never 0, and no profit = revenue"
    said = t.team.chat("What did fuel cost today?")["answer"]
    assert "not known" in said and "None" not in said


def test_only_gps_moves_a_live_vehicle_and_it_survives_a_restart(url, clock, request):  # noqa: F811
    for address in (url, request.getfixturevalue("pg_url")):
        t = live(address, clock)
        w = t.world
        v = shown(t)
        assert (v["lat"], v["lon"], v["energy_pct"], v["range_km"], v["gps"]) == (None, None, None, None, {"state": "never"})
        w.create_order("RIGA_DEPOT", "LIEPAJA", 5000)
        for _ in range(60):
            go(t, clock, 1)
        assert shown(t)["lat"] is None and w.kpi["km"] == 0, "time alone moves nothing"
        t.tracking.add_device(IMEI, "TR-0", "Eva")
        assert t.tracking.take_device(IMEI, [at(t, RIGA, 5, speed_kmh=50), at(t, NEAR, 0, speed_kmh=60, heading=90, fuel_pct=50)])
        v = shown(t)
        assert (v["lat"], v["lon"], v["energy_pct"]) == (*NEAR, 50)
        assert v["gps"]["state"] == "ok" and v["gps"]["source"] == "Teltonika" and v["gps"]["speed_kmh"] == 60
        assert 1 < w.kpi["km"] < 3 and shown(t, "TR-1")["gps"] == {"state": "never"}
        assert t.tracking.take_device(IMEI, [at(t, NEAR, 0)]), "a repeat is confirmed, not stored twice"
        assert len(t.store.locations("TR-0", 0, 1e12)) == 2
        # silent
        since = sim.clock_str(w.sim)[-5:]
        go(t, clock, 14)
        assert shown(t)["gps"]["state"] == "ok"
        go(t, clock, 1)
        g = shown(t)["gps"]
        assert (g["state"], g["since"], g["speed_kmh"]) == ("no_signal", since, None)
        assert shown(t)["lat"] == NEAR[0], "the last known place stays, with its time"
        t.stop()
        t2 = live(address, clock)
        assert shown(t2)["gps"] == g and shown(t2)["lat"] == NEAR[0]
        go(t2, clock, 1440)
        assert len(shown(t2)["gps"]["since"]) > 5, "another day: with the date"
        assert t2.tracking.take_device(IMEI, [at(t2, RIGA)]) and shown(t2)["gps"]["state"] == "ok"
        for x in (t, t2):
            x.store.engine.dispose()


def test_the_history_brings_back_what_the_saved_day_missed(url, clock):  # noqa: F811
    t = live(url, clock)
    t.tracking.add_device(IMEI, "TR-0", "Eva")
    go(t, clock, 2)
    t.tracking.take_device(IMEI, [at(t, RIGA, 1)])
    t.store.sync(t.world)
    t.tracking.take_device(IMEI, [at(t, NEAR)])              # confirmed to the device, then the app is killed
    t2 = live(url, clock)
    assert shown(t2)["lat"] == NEAR[0] and shown(t2)["gps"]["source"] == "Teltonika"


def test_a_failed_save_takes_nothing_so_the_device_can_send_again(url, clock, monkeypatch):  # noqa: F811
    t = live(url, clock)
    t.tracking.add_device(IMEI, "TR-0", "Eva")
    with monkeypatch.context() as m:
        m.setattr(t.store, "save_locations", lambda p: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            t.tracking.take_device(IMEI, [at(t, RIGA)])
    assert shown(t)["lat"] is None
    assert t.tracking.take_device(IMEI, [at(t, RIGA)]) and shown(t)["lat"] == RIGA[0]


def together(t, sent):
    """Every (imei, readings) in its own thread, all waiting before the first is taken. Returns the answers in order."""
    answers = [None] * len(sent)

    def send(i, imei, readings):
        try:
            answers[i] = t.tracking.take_device(imei, readings)
        except Exception as e:  # noqa: BLE001 - the answer here
            answers[i] = e
    threads = [threading.Thread(target=send, args=(i, *x)) for i, x in enumerate(sent)]
    with t.tracking.lock:
        for x in threads:
            x.start()
        end = time.monotonic() + 10
        while len(t.tracking.inbox) < len(sent) and time.monotonic() < end:
            time.sleep(0.01)
    for x in threads:
        x.join(10)
    return answers


def test_devices_that_send_together_are_stored_together_and_each_gets_its_own_answer(url, clock, monkeypatch):  # noqa: F811
    t = live(url, clock)
    t.tracking.add_device(IMEI, "TR-0", "Eva")
    t.tracking.add_device(IMEI2, "TR-1", "Eva")
    saves, save = [], t.store.save_locations
    monkeypatch.setattr(t.store, "save_locations", lambda p: saves.append(len(p)) or save(p))
    # one device twice, newest first, and one nobody knows
    sent = [(IMEI, [at(t, NEAR, 0)]), ("356307042441021", [at(t, RIGA)]), (IMEI2, [at(t, RIGA)]), (IMEI, [at(t, RIGA, 5)])]
    assert together(t, sent) == [True, False, True, True] and saves == [3]
    assert shown(t)["lat"] == NEAR[0] and shown(t, "TR-1")["lat"] == RIGA[0]
    assert len(t.store.locations("TR-0", 0, 1e12)) == 2 and t.tracking.inbox == []
    go(t, clock, 5)
    again = [(IMEI, [at(t, RIGA)]), (IMEI2, [at(t, NEAR)])]
    monkeypatch.setattr(t.store, "save_locations", lambda p: 1 / 0)
    assert [type(x) for x in together(t, again)] == [ZeroDivisionError] * 2, "nobody is told it was kept"
    monkeypatch.setattr(t.store, "save_locations", save)
    assert together(t, again) == [True, True] and shown(t)["lat"] == RIGA[0]


def test_only_the_devices_that_sent_are_looked_up(url, clock, monkeypatch):  # noqa: F811
    """With 100 vehicles, reading the whole list for every message took longer than storing it."""
    t = live(url, clock)
    t.tracking.add_device(IMEI, "TR-0", "Eva")
    t.tracking.add_device(IMEI2, "TR-1", "Eva")
    read, devices = [], t.store.devices
    monkeypatch.setattr(t.store, "devices", lambda *a: read.append(devices(*a)) or read[-1])
    assert t.tracking.take_device(IMEI, [at(t, RIGA)]) and read == [{IMEI: "TR-0"}]
    other = t.store.for_company("other")
    assert other.devices([IMEI]) == {} and t.store.devices([]) == {}, "never one of another company"


def test_one_device_that_cannot_be_stored_does_not_hold_up_the_others(url, clock, monkeypatch):  # noqa: F811
    t = live(url, clock)
    t.tracking.add_device(IMEI, "TR-0", "Eva")
    t.tracking.add_device(IMEI2, "TR-1", "Eva")
    save, calls = t.store.save_locations, []

    def picky(points):
        calls.append(len(points))
        if any(vid == "TR-0" for vid, _ in points):
            raise ValueError("bad data")
        save(points)
    monkeypatch.setattr(t.store, "save_locations", picky)
    bad, good = together(t, [(IMEI, [at(t, RIGA)]), (IMEI2, [at(t, NEAR)])])
    assert isinstance(bad, ValueError) and good is True
    assert shown(t, "TR-1")["lat"] == NEAR[0] and len(t.store.locations("TR-1", 0, 1e12)) == 1

    def away(points):
        calls.append(len(points))
        raise OperationalError("insert", {}, Exception("away"))
    go(t, clock, 5)
    calls.clear()
    monkeypatch.setattr(t.store, "save_locations", away)
    answers = together(t, [(IMEI, [at(t, RIGA)]), (IMEI2, [at(t, RIGA)])])
    assert [type(x) for x in answers] == [OperationalError] * 2 and len(calls) == 1, "no waiting for the database once per device"


def test_the_driver_confirms_the_arrival_and_gps_only_hints(url, clock):  # noqa: F811
    t = live(url, clock, n=1)
    w = t.world
    w.create_order("RIGA_DEPOT", "LIEPAJA", 5000)
    go(t, clock, 1)
    v = w.vehicles["TR-0"]
    assert v["status"] == "to_pickup"
    stop = w.target_of(v)
    t.tracking.add_device(IMEI, "TR-0", "Eva")
    place = (stop["lat"] + 0.002, stop["lon"])
    t.tracking.take_device(IMEI, [at(t, place, speed_kmh=0, ignition=True)])
    assert shown(t)["gps"]["at_stop"] == stop["name"] and v["status"] == "to_pickup", "a hint, the order doesn't advance"
    assert w.driver_action("TR-0", "arrived")["ok"] and v["status"] == "loading"
    assert (shown(t)["lat"], v["lat"]) == (round(place[0], 5), place[0]), "the driver's word doesn't move the vehicle"
    assert w.driver_view("TR-0")["vehicle"]["gps"]["state"] == "ok" and w.driver_view("TR-0")["mode"] == "live"


def test_estimates_say_what_they_count_from(url, clock):  # noqa: F811
    t = live(url, clock, n=1)
    t.world.create_order("RIGA_DEPOT", "LIEPAJA", 5000)
    go(t, clock, 1)
    assert shown(t)["trip"]["counted_from"] == "depot" and shown(t)["route"] == []
    t.tracking.add_device(IMEI, "TR-0", "Eva")
    t.tracking.take_device(IMEI, [at(t, RIGA)])
    assert shown(t)["trip"]["counted_from"] is None and shown(t)["route"]
    go(t, clock, 30)
    assert shown(t)["trip"]["counted_from"] == "last position"


def test_the_odometer_counts_better_than_straight_lines(url, clock):  # noqa: F811
    t = live(url, clock)
    t.tracking.add_device(IMEI, "TR-0", "Eva")
    before = t.world.vehicles["TR-0"]["odometer"]
    t.tracking.take_device(IMEI, [at(t, RIGA, 5, odometer_km=1000)])
    t.tracking.take_device(IMEI, [at(t, NEAR, 0, odometer_km=1004)])
    assert t.world.vehicles["TR-0"]["odometer"] - before == pytest.approx(4)


# ---------------- Mapon ----------------
def matched(t, units=None):
    t.mapon.units = units or {"7": (0, *RIGA, {"speed": 50})}
    t.tracking.connect(KEY, "Eva")
    t.tracking.set_units({"7": "TR-0"}, "Eva")


def test_mapon_from_connecting_to_disconnecting(url, clock, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    t = live(url, clock)
    assert t.tracking.poll() == tracking.MAX_WAIT_S and not t.mapon.asked, "nothing connected: nobody is asked"
    matched(t)
    assert t.tracking.poll() == tracking.POLL_S
    assert shown(t)["lat"] == RIGA[0] and shown(t)["gps"]["source"] == "Mapon"
    st = t.tracking.status()
    assert st["mapon"]["connected"] and not st["mapon"]["verified"] and st["mapon"]["last_ok"] and not st["mapon"]["error"]
    with t.store.engine.connect() as con:
        row = str(con.execute(text("SELECT * FROM trackers")).all())
    t.store.sync(t.world)
    saved = str([dict(x) for x in t.world.log]) + json.dumps(st) + caplog.text + row
    assert KEY not in saved and all(KEY not in str(r.url) for r in t.mapon.asked)
    # heard again after a gap: the route in between goes into the history, the map stays at the newest place
    go(t, clock, 30)
    t.mapon.route = [{"gmt": t.mapon.stamp(15), "lat": 56.955, "lng": 24.11}]
    t.mapon.units = {"7": (0, *NEAR, {"speed": 50})}
    t.tracking.poll()
    assert [p["lat"] for p in t.store.locations("TR-0", 0, 1e12)] == [RIGA[0], 56.955, NEAR[0]] and shown(t)["lat"] == NEAR[0]
    t.tracking.disconnect("Eva")
    assert shown(t)["gps"]["state"] == "no_signal" and shown(t)["lat"] == NEAR[0]
    assert t.store.tracker("mapon") is None and not t.tracking.status()["mapon"]["connected"]
    t.stop()
    assert shown(live(url, clock))["gps"]["state"] == "no_signal", "also after a restart"


def test_a_failing_mapon_is_asked_less_often_and_the_reason_is_plain(url, clock):  # noqa: F811
    t = live(url, clock)
    matched(t)
    t.tracking.poll()
    t.mapon.fail = httpx.Response(500)
    waits = [t.tracking.poll() for _ in range(6)]
    assert waits == [60, 120, 240, 480, 900, 900]
    assert sum("No live positions" in e["text"] for e in t.world.log) == 1, "told once"
    assert "problem on its side" in t.tracking.status()["mapon"]["error"]
    t.mapon.fail = httpx.Response(429, headers={"retry-after": "1200"})
    assert t.tracking.poll() == 1200
    t.mapon.fail = httpx.Response(401)
    assert t.tracking.poll() == tracking.WRONG_KEY_S and "does not accept" in t.tracking.status()["mapon"]["error"]
    t.mapon.fail = None
    assert t.tracking.poll() == 60 and t.tracking.status()["mapon"]["error"] is None
    with pytest.raises(Exception, match="does not accept"):
        t.tracking.connect("another-key", "Eva")
    assert t.tracking.poll() == 60, "a wrong new key doesn't replace the good one"


def test_an_answer_that_comes_after_disconnecting_is_dropped(url, clock):  # noqa: F811
    t = live(url, clock)
    matched(t)

    def late():
        t.mapon.fail = None
        r = t.mapon.answer(httpx.Request("GET", "https://x/unit/list.json", headers={"key": KEY}))
        assert t.world.lock.acquire(timeout=1), "no lock is held while Mapon is asked"
        t.world.lock.release()
        t.tracking.disconnect("Eva")
        return r
    t.mapon.fail = late
    t.tracking.poll()
    assert shown(t)["lat"] is None and not t.store.locations("TR-0", 0, 1e12)


def test_one_vehicle_has_one_tracker(url, clock):  # noqa: F811
    t = live(url, clock)
    matched(t)
    with pytest.raises(Refused, match="gets its position from Mapon"):
        t.tracking.add_device(IMEI, "TR-0", "Eva")
    t.tracking.add_device(IMEI, "TR-1", "Eva")
    for units, why in (({"7": "TR-1"}, "already has a Teltonika"), ({"7": "TR-0", "8": "TR-0"}, "twice"), ({"7": "X"}, "unknown")):
        with pytest.raises(Refused, match=why):
            t.tracking.set_units(units, "Eva")
    # moved to another vehicle: that one doesn't get the old one's place
    t.tracking.take_device(IMEI, [at(t, RIGA)])
    assert t.tracking.remove_device(IMEI, "Eva") and not t.tracking.take_device(IMEI, [at(t, NEAR)])
    assert shown(t, "TR-1")["gps"]["state"] == "no_signal"
    t.tracking.add_device(IMEI2, "TR-1", "Eva")
    assert shown(t, "TR-1")["lat"] is None
    t.stop()
    assert shown(live(url, clock), "TR-1")["lat"] is None, "nor from the history after a restart"


# ---------------- through the app ----------------
PASSWORD = "tracker-" + "pass-1"
ROLES = ("logistics_admin", "employee", "driver")


@pytest.fixture
def two():
    out = []
    for tag in ("gpsa", "gpsb"):
        t = tenants.create(f"{tag} carrier", "live")
        t.world.add_vehicle("TR-0", "truck_diesel", "RIGA_DEPOT", driver="D")
        t.world.add_vehicle("TR-1", "truck_diesel", "RIGA_DEPOT", driver="D")
        t.store.seed_users([{"username": f"{tag}-{r}", "name": f"{tag} {r}", "role": r, "password": PASSWORD,
                             "vehicle_id": "TR-0" if r == "driver" else None} for r in ROLES], auth.hash_password)
        t.mapon = Mapon(lambda: datetime.now(UTC))
        t.mapon.units = {"7": (0, *RIGA, {"speed": 50})}
        t.tracking.transport = t.mapon.transport
        out.append(t)
    yield out
    for t in out:
        for imei in t.store.devices():
            t.store.remove_device(imei)
        t.world.stopped = True
        tenants._t.pop(t.id)
        with t.store.engine.begin() as con:               # user names are unique on the server: free for the next test
            con.execute(text("DELETE FROM users WHERE company = :c"), {"c": t.id})


def client(username, password=PASSWORD):
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"username": username, "password": password}).status_code == 200
    return c


def send(imei=IMEI, place=RIGA, secret=SECRET, now=None, body=None):
    body = body or inbox.pack(imei, [Reading(imei, datetime.now(UTC), *place, speed_kmh=40)])
    return TestClient(app).post("/api/trackers/gateway", content=body, headers=inbox.headers(secret, body, now or time.time()))


def test_the_key_goes_in_and_never_comes_out(two, caplog):
    caplog.set_level(logging.DEBUG)
    a, b = two
    c = client("gpsa-logistics_admin")
    answers = [c.post("/api/trackers/mapon", json={"key": KEY})]
    assert answers[0].json()["units"] == [{"id": "7", "plate": "LV-7", "name": "x"}]
    answers += [c.post("/api/trackers/mapon/units", json={"units": {"7": "TR-0"}}), c.get("/api/trackers/mapon/units")]
    a.tracking.poll()
    answers += [c.get(p) for p in ("/api/trackers", "/api/state", "/api/settings", "/api/history/decisions")]
    assert all(r.status_code == 200 for r in answers)
    assert c.get("/api/state").json()["vehicles"][0]["gps"]["source"] == "Mapon"
    wrong = "WRONG-" + KEY
    bad = [c.post("/api/trackers/mapon", json=body) for body in ({"key": wrong}, {"key": [wrong]}, {"key": wrong + "\n x"}, {})]
    assert all(r.status_code == 422 and r.json()["error"] for r in bad)
    out = caplog.text + "".join(r.text for r in answers + bad) + str(list(a.world.log))
    assert KEY not in out and "sealed" not in out
    assert not b.tracking.status()["mapon"]["connected"]
    assert c.post("/api/trackers/mapon/disconnect").json()["ok"] and a.store.tracker("mapon") is None


@pytest.mark.parametrize("secret, why, level", [(None, "is not set", "WARNING"), ("too-short", "is not a valid secret", "ERROR")])
def test_without_the_server_secret_connecting_is_off(two, monkeypatch, caplog, secret, why, level):
    """The company admin can't do anything about the server: they are told whom to ask. The log says what is missing."""
    monkeypatch.setattr(sealed, "_logged", set())
    monkeypatch.delenv("TRACKER_KEY_SECRET") if secret is None else monkeypatch.setenv("TRACKER_KEY_SECRET", secret)
    c = client("gpsa-logistics_admin")
    r = c.post("/api/trackers/mapon", json={"key": KEY})
    assert r.status_code == 422 and r.json()["error"] == sealed.ASK and not two[0].mapon.asked
    assert c.get("/api/trackers").json()["mapon"]["problem"] == sealed.ASK
    assert "Ask FleetMind" in sealed.ASK and "SECRET" not in sealed.ASK and "python" not in sealed.ASK
    said = [(x.levelname, x.getMessage()) for x in caplog.records if "TRACKER_KEY_SECRET" in x.getMessage()]
    assert len(said) == 1 and said[0][0] == level and why in said[0][1] and "too-short" not in said[0][1]


CHANGES = (("/api/trackers/mapon", {"key": KEY}), ("/api/trackers/mapon/units", {"units": {}}),
           ("/api/trackers/mapon/disconnect", {}), ("/api/trackers/teltonika", {"imei": IMEI, "vehicle_id": "TR-0"}),
           (f"/api/trackers/teltonika/{IMEI}/remove", {}), ("/api/settings", {"location_days": 30}))


def test_who_may_do_what(two):
    for role in ("employee", "driver"):
        c = client(f"gpsa-{role}")
        assert all(c.post(p, json=body).status_code == 403 for p, body in CHANGES), role
        assert c.get("/api/trackers/mapon/units").status_code == 403
        assert c.get("/api/trackers").status_code == 403
        assert role == "driver" or c.get("/api/state").json()["vehicles"][0]["gps"] == {"state": "never"}, "positions: yes"
    support = client("super", "fleetmind-super")
    support.post(f"/api/companies/{two[0].id}/view")
    assert support.get("/api/trackers").json()["mode"] == "live"
    assert all(support.post(p, json=body).status_code == 403 for p, body in CHANGES)
    anyone = TestClient(app)
    assert anyone.get("/api/trackers").status_code == 401
    assert all(anyone.post(p, json=body).status_code == 401 for p, body in CHANGES)
    assert not two[0].store.devices() and not two[0].mapon.asked


def test_the_gateway_needs_its_own_signature(two, monkeypatch):
    a, _ = two
    assert client("gpsa-logistics_admin").post("/api/trackers/teltonika", json={"imei": "35630704-244101-3", "vehicle_id": "TR-0"}).json()["ok"]
    assert send(secret="x" * 40).status_code == 401 and send(now=time.time() - 3600).status_code == 401
    c = client("gpsa-logistics_admin")
    assert c.post("/api/trackers/gateway", json={}).status_code == 401, "a user session is not enough"
    assert send(body=b"{}").status_code == 422 and send(body=b"x" * (inbox.MAX_BODY + 1)).status_code == 413
    assert send(IMEI2).status_code == 404 and shown(a)["lat"] is None
    assert send().json() == {"ok": True} and shown(a)["lat"] == RIGA[0]
    assert send().status_code == 200
    monkeypatch.setattr(a.store, "still_mine", lambda: False)
    assert send().status_code == 503, "being replaced: the device keeps its data"
    for secret in ("", "short"):
        monkeypatch.setenv("TRACKER_GATEWAY_SECRET", secret)
        assert send().status_code == 404


def test_devices_and_trackers_stay_with_their_company(two):
    a, b = two
    ca, cb = client("gpsa-logistics_admin"), client("gpsb-logistics_admin")
    assert cb.post("/api/trackers/teltonika", json={"imei": IMEI, "vehicle_id": "TR-0"}).json()["ok"]
    assert cb.post("/api/trackers/mapon", json={"key": KEY}).json()["ok"]
    r = ca.post("/api/trackers/teltonika", json={"imei": IMEI, "vehicle_id": "TR-0"})
    assert r.status_code == 422 and "already in use" in r.json()["error"] and "gpsb" not in r.text.lower()
    assert ca.post(f"/api/trackers/teltonika/{IMEI}/remove", json={}).json()["error"] == \
        ca.post(f"/api/trackers/teltonika/{IMEI2}/remove", json={}).json()["error"], "taken or unknown: the same answer"
    for path in ("mapon/disconnect", "mapon/units"):
        assert ca.post(f"/api/trackers/{path}", json={"units": {"7": "TR-0"}}).status_code == 422
    assert ca.get("/api/trackers/mapon/units").status_code == 422
    assert IMEI not in ca.get("/api/trackers").text and b.store.devices() == {IMEI: "TR-0"} and b.store.tracker("mapon")
    assert send().status_code == 200
    assert shown(b)["lat"] == RIGA[0] and shown(a)["lat"] is None and not a.store.locations("TR-0", 0, 1e12)
    assert ca.post("/api/settings", json={"location_days": 30}).status_code == 200
    assert (a.settings()["location_days"], b.settings()["location_days"]) == (30, 90)
    assert ca.post("/api/settings", json={"location_days": 0}).status_code == 422


def test_one_broken_tracker_leaves_the_others_alone(two):
    a, b = two
    for t in two:
        t.tracking.connect(KEY, "Eva")
        t.tracking.set_units({"7": "TR-0"}, "Eva")
    a.mapon.fail = httpx.Response(500)
    a.tracking.poll(), b.tracking.poll()
    assert shown(a)["lat"] is None and a.tracking.error and shown(b)["lat"] == RIGA[0] and not b.tracking.error


def test_a_simulation_takes_no_gps_data():
    t = tenants.create("gpssim carrier", "simulation")
    try:
        t.store.seed_users([{"username": "gpssim-admin", "name": "S", "role": "logistics_admin", "password": PASSWORD}],
                           auth.hash_password)
        assert t.tracking is None
        c = client("gpssim-admin")
        assert c.get("/api/trackers").json() == {"ok": True, "mode": "simulation"}
        assert all(c.post(p, json=body).status_code == 409 for p, body in CHANGES[:-1])
        assert c.get("/api/trackers/mapon/units").status_code == 409
        assert t.store.add_device(IMEI, "LV-T01", "x")              # even with a row in the table
        before = {v["id"]: (v["lat"], v["lon"]) for v in t.world.vehicles.values()}
        with t.world.lock:
            t.world.paused = True
            before = {v["id"]: (v["lat"], v["lon"]) for v in t.world.vehicles.values()}
        assert send().status_code == 404
        assert {v["id"]: (v["lat"], v["lon"]) for v in t.world.vehicles.values()} == before
        with pytest.raises(ValueError):
            t.world.gps_update("LV-T01", {}, 0)
        v = c.get("/api/state").json()["vehicles"][0]
        assert v["gps"] is None and v["lat"] and v["energy_pct"] is not None
    finally:
        t.store.remove_device(IMEI)
        t.world.stopped = True
        tenants._t.pop(t.id)


def test_guests_see_the_simulation_only():
    c = TestClient(app)
    c.post("/api/auth/guest")
    assert c.get("/api/state").json()["company"]["mode"] == "simulation"
    assert c.get("/api/trackers").status_code in (200, 403)
    assert all(c.post(p, json=body).status_code in (401, 403) for p, body in CHANGES)
