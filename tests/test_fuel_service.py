"""Fuel cards, mileage and service plans in the running app: who may do and see what, a file imported twice counts once,
undo, the odometer of a live vehicle, reminders, and the tables on a fresh and an upgraded database."""
import base64
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine, inspect, text
from test_fuel_import import xlsx
from test_migrations import url as both_urls  # noqa: F401 - fixture
from test_restart import _offline, clock, empty_db, start, url  # noqa: F401 - fixtures
from test_separation import PASSWORD, ROLES, client

from backend import auth, fuel_service, migrate, sim
from backend.app import tenants
from backend.db import Store
from backend.trackers.base import Reading

TODAY = datetime.now(sim.LOCAL_TZ).date()


def day(ago):
    return (TODAY - timedelta(days=ago)).isoformat()


def b64(content):
    return base64.b64encode(content.encode()).decode()


FUEL = "date,plate,litres,amount,currency,product,odometer,station,card number\n" + "".join(
    f"{day(ago)} 10:00,{vid},{litres},{amount},EUR,Diesel,{km},Station {n},7000123412341234\n"
    for n, (ago, vid, litres, amount, km) in enumerate(
        [(20, "LV-T01", 300, 451.23, 100000), (10, "LV-T01", 280, 420.55, 101000), (5, "LV-T02", 200, 300.75, 50000)]))
KM = f"date,vehicle,odometer\n{day(3)},LV-T01,101500\n{day(3)},LV-T02,50400\n"


def file(kind="fuel", content=FUEL, name="cards.csv"):
    return {"kind": kind, "filename": name, "content_b64": b64(content)}


@pytest.fixture
def firm():
    """(tenant, {role: client}) of a new simulation company; its dispatcher looks after LV-T01 only."""
    t = tenants.create("Fuel firm", "simulation")
    with t.world.lock:
        t.world.paused = True
    t.store.seed_users([{"username": f"{t.id}-{r}", "name": f"The {r}", "role": r, "password": PASSWORD,
                         "vehicle_id": "LV-T01" if r == "driver" else None} for r in ROLES], auth.hash_password)
    t.store.set_trucks(f"{t.id}-employee", ["LV-T01"])
    support = client("super", "fleetmind-super")
    support.post(f"/api/companies/{t.id}/view")
    yield t, {r: client(f"{t.id}-{r}") for r in ROLES} | {"superadmin": support}
    tenants._t.pop(t.id)


# ---------------- import ----------------
def test_a_preview_saves_nothing_and_names_every_bad_row(firm):
    t, c = firm
    bad = FUEL + f"{day(1)},NOPE-1,10,15,EUR,Diesel,,,\n{day(1)},LV-T01,ten,15,EUR,Diesel,,,\n"
    r = c["logistics_admin"].post("/api/fuel/preview", json=file(content=bad)).json()
    assert r["ok"] and r["counts"]["rows"] == 3 and [e["row"] for e in r["errors"]] == [5, 6]
    assert "NOPE-1" in r["errors"][0]["message"] and r["errors"][1]["column"] == "litres"
    assert t.store.imports() == [] and t.store.fuel("", "9999") == []
    bad += f"someday,NOPE-1,ten,x,EUR,Diesel,,,\n"                  # one row with several problems
    r = c["logistics_admin"].post("/api/fuel/import", json=file(content=bad)).json()
    assert r["import"]["rows"] == 3 and r["import"]["refused"] == 3, "the good rows are saved, the bad ones named"
    listed = c["employee"].get("/api/fuel").json()["readings"]
    assert listed[0] == {"vehicle_id": "LV-T02", "date": day(5), "time": "10:00:00", "km": 50000} and len(listed) == 3
    for body in (file(kind="gps"), file(content=""), file() | {"content_b64": "%%"}, file() | {"date_order": "x"}):
        assert c["logistics_admin"].post("/api/fuel/preview", json=body).status_code == 422


@pytest.mark.parametrize("kind, content, rows", [("fuel", FUEL, 3), ("mileage", KM, 2)])
def test_the_same_file_twice_counts_once(firm, kind, content, rows):
    t, c = firm
    admin = c["logistics_admin"]
    first = admin.post("/api/fuel/import", json=file(kind, content)).json()
    assert first["import"]["rows"] == rows
    before = (t.store.fuel("", "9999"), t.store.odometer_readings())
    again = admin.post("/api/fuel/import", json=file(kind, content, "other name.csv"))
    assert again.status_code == 409 and "already imported" in again.json()["error"]
    seen = admin.post("/api/fuel/preview", json=file(kind, content)).json()["counts"]
    assert (seen["rows"], seen["duplicates"]) == (0, rows)
    assert (t.store.fuel("", "9999"), t.store.odometer_readings()) == before and len(t.store.imports()) == 1
    # a longer file that has the old rows too: only the new one is added
    more = content + (f"{day(1)} 11:00,LV-T01,90,130,EUR,Diesel,102000,,\n" if kind == "fuel" else f"{day(1)},LV-T01,102000\n")
    r = admin.post("/api/fuel/import", json=file(kind, more)).json()["import"]
    assert (r["rows"], r["duplicates"]) == (1, rows)
    # undo takes out only its own row, and only once
    assert admin.post(f"/api/fuel/imports/{r['id']}/undo").json()["ok"]
    assert (t.store.fuel("", "9999"), t.store.odometer_readings()) == before
    assert admin.post(f"/api/fuel/imports/{r['id']}/undo").status_code == 404
    assert admin.post("/api/fuel/import", json=file(kind, more)).json()["import"]["rows"] == 1, "after an undo it can come again"


def test_two_people_import_the_same_file_at_the_same_moment(both_urls):  # noqa: F811
    s = Store(both_urls)
    fuel = [{"key": f"k{n}", "vehicle": "V", "date": "2026-12-01", "time": None, "category": "fuel", "product": None,
             "quantity": 1.0, "unit": "L", "amount": 1.5, "currency": "EUR", "vat": None, "vat_rate": None, "refund": False,
             "station": None, "card_last4": None, "receipt": None, "odometer_km": 5} for n in range(3)]
    km = [{"key": x["key"], "vehicle": "V", "date": x["date"], "time": None, "km": 5} for x in fuel]
    assert s.save_import("i1", "fuel", "a.csv", fuel[:2], km[:2], 0, 0, False)["rows"] == 2
    assert s.save_import("i2", "fuel", "a.csv", fuel[:2], km[:2], 0, 0, False) is None
    late = s.save_import("i3", "fuel", "a.csv", fuel, km, 0, 0, False)
    assert (late["rows"], late["duplicates"]) == (1, 2) and len(s.fuel("", "9999")) == 3
    s.add_company("other", "Other", "live")
    other = s.for_company("other")
    assert other.save_import("i1", "fuel", "a.csv", fuel, km, 0, 0, False)["rows"] == 3, "another company has its own rows"
    assert s.undo_import("i1")[1] == {"V"} and len(s.fuel("", "9999")) == 1 and len(other.fuel("", "9999")) == 3


def test_an_excel_file_is_the_same_as_its_csv(firm):
    t, c = firm
    book = xlsx([["date", "vehicle", "odometer"], [day(3), "LV-T01", 101500], [day(3), "LV-T02", 50400]])
    f = {"kind": "mileage", "filename": "km.xlsx", "content_b64": base64.b64encode(book).decode()}
    assert c["logistics_admin"].post("/api/fuel/import", json=f).json()["import"]["rows"] == 2
    assert c["logistics_admin"].post("/api/fuel/import", json=file("mileage", KM)).status_code == 409


# ---------------- roles and money ----------------
def test_only_the_company_admin_sees_money(firm):
    t, c = firm
    assert c["logistics_admin"].post("/api/fuel/import", json=file()).json()["ok"]
    r = c["logistics_admin"].get("/api/fuel").json()
    t01 = next(v for v in r["vehicles"] if v["vehicle_id"] == "LV-T01")
    assert r["total"] == 3 and t01["cost"] == 871.78 and t01["km"] == 1000 and t01["l_per_100km"] == 28.0
    assert "1234" == r["rows"][0]["card_last4"] and "70001234" not in str(r)
    for role in ("employee", "superadmin"):
        got = c[role].get("/api/fuel")
        assert got.status_code == 200 and got.json()["total"] == 3
        for secret in ("451.23", "420.55", "871.78", "amount", "cost", "currency", "vat"):
            assert secret not in got.text, (role, secret)
        assert next(v for v in got.json()["vehicles"] if v["vehicle_id"] == "LV-T01")["litres"] == 580
    assert c["driver"].get("/api/fuel").status_code == c["driver"].get("/api/service").status_code == 403


def test_who_may_change_what(firm):
    t, c = firm
    iid = c["logistics_admin"].post("/api/fuel/import", json=file()).json()["import"]["id"]
    plan = {"name": "Oil change", "every_km": 30000, "last_km": 90000}
    pid = c["logistics_admin"].post("/api/service/LV-T01", json=plan).json()["plans"][0]["id"]
    for role in ("employee", "driver", "superadmin"):
        for path in ("/api/fuel/preview", "/api/fuel/import", f"/api/fuel/imports/{iid}/undo"):
            assert c[role].post(path, json=file()).status_code == 403, (role, path)
    for role in ("driver", "superadmin"):
        for path, body in (("/api/service/LV-T01", plan), (f"/api/service/LV-T01/{pid}/done", {"km": 95000}),
                           (f"/api/service/LV-T01/{pid}/remove", {}), ("/api/vehicles/LV-T01/back-in-use", {})):
            assert c[role].post(path, json=body).status_code == 403, (role, path)
    assert c["superadmin"].get("/api/service").json()["ok"], "support may look"
    assert c["employee"].post("/api/service/LV-T01", json={"name": "Tyres", "every_months": 6}).json()["ok"]
    other = c["employee"].post("/api/service/LV-T02", json=plan)
    assert other.status_code == 403 and "your trucks" in other.json()["error"]
    assert len(t.world.service_plans) == 2


# ---------------- service plans ----------------
def test_a_plan_from_adding_to_done(firm):
    t, c = firm
    admin, v = c["logistics_admin"], t.world.vehicles["LV-T01"]
    v["odometer"] = 100000
    assert admin.post("/api/service/LV-T01", json={"name": "Oil"}).status_code == 422
    assert admin.post("/api/service/LV-T01", json={"name": "Oil", "every_km": 5, "last_date": "2999-01-01"}).status_code == 422
    p = admin.post("/api/service/LV-T01", json={"name": "Oil", "every_km": 10000, "last_km": 89000}).json()["plans"][0]
    assert (p["status"], p["km_left"], p["due_km"]) == ("overdue", -1000, 99000)
    assert admin.post("/api/service/LV-T01", json={"name": "oil", "every_km": 5000}).status_code == 409
    p = admin.post("/api/service/LV-T01", json={"id": p["id"], "name": "Oil", "every_km": 11500, "last_km": 89000}).json()["plans"][0]
    assert (p["status"], p["km_left"]) == ("due soon", 500)
    shown = next(x for x in c["employee"].get("/api/state").json()["vehicles"] if x["id"] == "LV-T01")
    assert shown["service_plans"][0]["status"] == "due soon" and shown["service_due_km"] == 500
    done = f"/api/service/LV-T01/{p['id']}/done"
    assert admin.post(done, json={}).status_code == 422, "by km: it needs the odometer"
    p = admin.post(done, json={"km": 100000}).json()["plans"][0]
    assert (p["status"], p["km_left"], p["last_date"]) == ("ok", 11500, t.world.today().isoformat())
    assert admin.post(done, json={"km": 100000, "date": day(5)}).status_code == 422, "it was done later than that already"
    # a fixed date asks for the next one
    ins = admin.post("/api/service/LV-T01", json={"name": "Insurance", "due_date": day(1)}).json()["plans"][0]
    assert ins["status"] == "overdue"
    done = f"/api/service/LV-T01/{ins['id']}/done"
    assert admin.post(done, json={}).status_code == 422
    assert admin.post(done, json={"next_date": day(-365)}).json()["ok"]
    assert all(x["status"] == "ok" for x in admin.get("/api/service").json()["vehicles"][0]["plans"])
    t.store.sync(t.world)
    assert t.store.load_service_plans() == t.world.service_plans, "saved as it is"
    assert admin.post(f"/api/service/LV-T02/{ins['id']}/remove").status_code == 404, "not a plan of that vehicle"
    assert admin.post(f"/api/service/LV-T01/{ins['id']}/remove").json()["ok"]
    t.store.sync(t.world)
    assert len(t.store.load_service_plans()) == 1


def test_a_strange_plan_name_cannot_stop_the_saving(firm):
    t, c = firm
    odd = '{"name": "Oil\\ud800\\u0000\\u202e change", "every_months": 6}'
    r = c["logistics_admin"].post("/api/service/LV-T01", content=odd, headers={"Content-Type": "application/json"})
    assert r.json()["plans"][0]["name"] == "Oil change"
    t.store.sync(t.world)
    assert t.store.load_service_plans() == t.world.service_plans


# ---------------- a live company ----------------
IMEI = "356307042441013"


def live(address, minutes):
    t = start(address, "carrier")
    if "TR-0" not in t.world.vehicles:
        t.world.add_vehicle("TR-0", "truck_diesel", "RIGA_DEPOT", driver="Eva")
        t.tracking.add_device(IMEI, "TR-0", "Eva")
    t.tracking.clock = lambda: datetime.fromtimestamp((minutes["min"] - sim.LIVE_BASE) * 60, sim.timezone.utc)
    return t


def readings(t, *rows):
    """An imported mileage file: (stamp, km)."""
    iid = f"i{len(t.store.imports())}"
    t.store.save_import(iid, "mileage", "km.csv", [], [
        {"key": f"{iid}-{n}", "vehicle": "TR-0", "date": s[:10], "time": s[11:] or None, "km": km} for n, (s, km) in enumerate(rows)],
        0, 0, False)
    fuel_service.apply_readings(t, {"TR-0"})
    return iid


def view(t):
    return next(v for v in t.world.snapshot()["vehicles"] if v["id"] == "TR-0")


def undo(t, iid):
    fuel_service.apply_readings(t, t.store.undo_import(iid)[1])


def test_the_odometer_of_a_live_vehicle(url, clock):  # noqa: F811
    t = live(url, clock)
    today = sim.local_time(clock["min"]).date()
    assert view(t)["odometer"] is None and view(t)["service_due_km"] is None, "never a made-up number"
    old = readings(t, ((today - timedelta(days=9)).isoformat(), 100000))
    newer = readings(t, ((today - timedelta(days=1)).isoformat(), 101000))
    assert view(t)["odometer"] == 101000
    older = readings(t, ((today - timedelta(days=5)).isoformat(), 100500))
    assert view(t)["odometer"] == 101000, "an older file only adds history"
    for x in (0, 1):                                              # what the GPS measures comes on top
        t.tracking.take_device(IMEI, [Reading("", t.tracking.clock(), 56.95 + x / 100, 24.10, speed_kmh=50)])
        clock["min"] += 2
        t.world.tick(2)
    driven = view(t)["odometer"] - 101000
    assert driven == 1
    t.stop()
    t = live(url, clock)
    assert view(t)["odometer"] == 101001, "also after a restart"
    undo(t, newer)
    assert view(t)["odometer"] == 100501
    undo(t, older)
    undo(t, old)
    assert view(t)["odometer"] is None


def test_undo_goes_back_to_what_the_setup_file_said(url, clock):  # noqa: F811
    """Also in a company saved before the app knew where an odometer comes from (odo_known)."""
    t = live(url, clock)
    row = {"id": "TR-0", "type": "truck_diesel", "home_depot": "RIGA_DEPOT", "driver": "Eva", "odometer_km": 90000}
    t.store.set_setting("setup_vehicles", [row])
    with t.world.lock:
        t.world.vehicles["TR-0"]["odometer"] = 90010
        for k in ("odo_known", "odo_base", "odo_at"):
            t.world.vehicles["TR-0"].pop(k, None)
    t.stop()
    t = live(url, clock)
    assert view(t)["odometer"] == 90010
    iid = readings(t, ("2026-01-02", 95000))
    assert view(t)["odometer"] == 95000, "when the setup was read isn't known, so any file is newer"
    undo(t, iid)
    assert view(t)["odometer"] == 90010
    assert t.world.service_view(t.world.vehicles["TR-0"]) == []


def test_a_lost_day_still_has_the_imported_odometer(url, clock):  # noqa: F811
    t = live(url, clock)
    t.store.set_setting("setup_vehicles", [{"id": "TR-0", "type": "truck_diesel", "home_depot": "RIGA_DEPOT", "driver": "Eva",
                                            "odometer_km": 90000}])
    readings(t, (sim.local_time(clock["min"] - 1440).date().isoformat(), 95000))
    t.stop()
    with t.store.engine.begin() as con:
        con.execute(text("UPDATE world_parts SET data = '{broken' WHERE company = 'carrier' AND part = 'vehicles'"))
    assert view(live(url, clock))["odometer"] == 95000


def test_reminders_are_said_once_and_nobody_is_sent_away(url, clock):  # noqa: F811
    t = live(url, clock)
    w = t.world
    readings(t, (sim.local_time(clock["min"]).date().isoformat(), 100000))
    w.service_plans["p"] = {"id": "p", "vehicle_id": "TR-0", "name": "Oil", "every_km": 10000, "every_months": None,
                            "due_date": None, "last_km": 89000, "last_date": None, "warn_km": 1000, "warn_days": 30,
                            "updated_by": "Eva", "updated_at": "x"}
    for _ in range(4):
        clock["min"] += 100
        w.tick(100)
    said = [e["text"] for e in w.log if "Oil" in e["text"]]
    assert len(said) == 1 and "overdue by 1 000 km" in said[0]
    assert w.vehicles["TR-0"]["status"] == "idle"


def test_a_real_breakdown_makes_nothing_up_and_ends_when_a_person_says_so(url, clock):  # noqa: F811
    t = live(url, clock)
    w = t.world
    w.create_order("RIGA_DEPOT", "LIEPAJA", 5000)
    clock["min"] += 1
    w.tick(1)
    v = w.vehicles["TR-0"]
    jid = v["job_id"]
    assert jid
    t.team._breakdown("TR-0", "driver", "Smoke from the engine")
    assert v["status"] == "broken" and v["fault"] == "Smoke from the engine" and w.kpi["repairs"] == 0
    card = w.problems()[0]
    assert card["ready_at"] is None and all(d["late_min_if_wait"] is None for d in card["deliveries"])
    clock["min"] += 600
    w.tick(600)
    assert v["status"] == "broken", "the clock repairs nothing"
    r = w.back_in_use("TR-0", {"name": "Eva", "username": "eva", "role": "employee"})
    assert r["ok"] and v["status"] in ("to_pickup", "routing") and v["job_id"] == jid and v["fault"] is None
    assert not [a for a in w.approvals.values() if a["state"] == "pending"]
    assert not w.back_in_use("TR-0", {"name": "Eva", "username": "eva", "role": "employee"})["ok"]


# ---------------- the tables ----------------
TABLES = {"file_imports", "fuel_transactions", "odometer_readings", "service_plans"}


def test_the_tables_come_with_a_fresh_and_an_upgraded_database(both_urls):  # noqa: F811
    eng = create_engine(migrate.normal_url(both_urls))
    migrate.upgrade(eng, "0006")
    assert not TABLES & set(inspect(eng).get_table_names())
    with eng.begin() as con:
        con.execute(text("INSERT INTO settings (company, key, value, updated_at) VALUES ('default', 'company_name', '{\"v\": \"Mine\"}', 'x')"))
    eng.dispose()
    s = Store(both_urls)
    assert migrate.current(s.engine) == migrate.head() and TABLES <= set(inspect(s.engine).get_table_names())
    assert s.get_settings({"company_name": "?"})["company_name"] == "Mine"
    assert s.save_import("i", "mileage", "k.csv", [], [{"key": "k", "vehicle": "V", "date": date.today().isoformat(),
                                                       "time": None, "km": 7}], 0, 0, False)["rows"] == 1
    assert list(s.odometer_readings()) == ["V"] and s.load_service_plans() == {}
