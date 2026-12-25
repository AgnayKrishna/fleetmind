"""The first-run setup of a new live company, depots, vehicles and drivers typed in by hand, and the way back from
"Replace the sample fleet"."""
import base64
import io
import json
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from backend import app as app_module
from backend import auth, retention, services, sim
from backend.app import app, tenants
from backend.db import Store
from backend.tenants import UNDO_PART, Tenant, Tenants

PASSWORD = "first-" + "setup-1"
ROLES = ("logistics_admin", "employee", "driver")
FLEET = "id,type,home depot,driver\nAB-1001,diesel truck,RIGA_DEPOT,Ilze Test\nAB-1002,electric van,RIGA_DEPOT,Juris Test\n"
ORDER = {"pickup": "OGRE", "dropoff": "CESIS", "weight": 300}


class Now:
    """Routes are ready at once."""
    def __init__(self, max_workers=None):
        pass

    def submit(self, fn):
        fn()


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setattr(sim, "ThreadPoolExecutor", Now)
    monkeypatch.setattr(services, "get_routes", lambda a, b, alternatives=False, **kw: services._straight_routes(a, b, alternatives))


def client(username, password=PASSWORD):
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"username": username, "password": password}).status_code == 200
    return c


def company(mode, tag):
    t = tenants.create(f"Setup carrier {tag}", mode)
    t.world.paused = True
    t.store.seed_users([{"username": f"{tag}-{r}", "name": f"{r} {tag}", "role": r, "password": PASSWORD, "vehicle_id": None}
                        for r in ROLES], auth.hash_password)
    return t


@pytest.fixture
def live(request):
    tag = f"s{abs(hash(request.node.name)) % 10 ** 7}"
    t = company("live", tag)
    yield t, tag
    tenants._t.pop(t.id).world.stopped = True


@pytest.fixture
def simulated(request):
    tag = f"r{abs(hash(request.node.name)) % 10 ** 7}"
    t = company("simulation", tag)
    for _ in range(30):
        t.world.paused = False
        t.world.tick(2)
    t.world.paused = True
    yield t, client(f"{tag}-logistics_admin")
    tenants._t.pop(t.id).world.stopped = True


def restart(t):
    """A new process takes over this one company (the others in the test database stay with theirs). The old one stops
    first: its save thread would end the whole test run once it sees that nobody saves the company (Store._watch_owner)."""
    t.stop()
    return Tenant(t.info, app_module.store.for_company(t.id))


def add(c, kind, **values):
    return c.post("/api/setup/add", json={"kind": kind, "values": values})


def yard(c, name="Our yard"):
    r = add(c, "depots", name=name, lat="56.95", lon=24.1)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def actions(t):
    return [a["action"] for a in t.store.audit(t.id, limit=1000)]


def steps(c):
    return {s["id"]: s for s in c.get("/api/setup").json()["guide"]["steps"]}


# ---------------- the guide ----------------
def test_a_small_carrier_types_everything_in(live):
    t, tag = live
    c = client(f"{tag}-logistics_admin")
    assert c.get("/api/state").json()["setup"] == {"finished": False, "ready": False}
    g = c.get("/api/setup").json()["guide"]
    assert [s["id"] for s in g["steps"]] == ["company", "depots", "vehicles", "drivers", "users", "tracker"]
    assert g["missing"] == ["depots", "vehicles"] and not g["finished"]
    r = c.post("/api/setup/finish")
    assert r.status_code == 409 and r.json()["error"] == "still missing: a depot and a vehicle"

    home = yard(c)
    r = add(c, "vehicles", id="AB-1001", type="diesel truck", home_depot=home)
    assert r.status_code == 200 and t.world.vehicles["AB-1001"]["home"] == home, r.text
    assert add(c, "drivers", name="Ilze Test", vehicle_id="AB-1001", phone="+371 20000000").status_code == 200
    assert t.world.vehicles["AB-1001"]["driver"] == "Ilze Test"
    for key, value in (("company_address", "Street 1"), ("company_reg_no", "40003012345"), ("company_vat_no", "LV40003012345")):
        assert c.post("/api/settings", json={key: value}).status_code == 200
    s = steps(c)
    assert all(s[k]["done"] for k in ("company", "depots", "vehicles", "drivers", "users")) and not s["tracker"]["done"]

    assert c.post("/api/setup/skip", json={"step": "tracker"}).json()["ok"] and steps(c)["tracker"]["skipped"]
    assert c.post("/api/setup/skip", json={"step": "vehicles"}).status_code == 422
    assert c.post("/api/setup/skip", json={"step": "nope"}).status_code == 422
    assert c.post("/api/setup/finish").json()["guide"]["finished"]
    state = c.get("/api/state").json()
    assert state["setup"] == {"finished": True, "ready": True}
    assert [v["id"] for v in state["vehicles"]] == ["AB-1001"] and not t.world.jobs          # nothing made up
    done = actions(t)
    assert done.count("import.add") == 3 and "settings.setup_skip" in done and "settings.setup_finish" in done


def test_progress_and_what_was_typed_survive_a_restart(live):
    t, tag = live
    c = client(f"{tag}-logistics_admin")
    home = yard(c)
    add(c, "vehicles", id="AB-1001", type="van_diesel", home_depot=home)
    c.post("/api/setup/skip", json={"step": "users"})
    again = restart(t)
    assert again.setup_state() == {"finished": False, "ready": True} and again.guide()["skipped"] == ["users"]
    assert list(again.world.vehicles) == ["AB-1001"] and again.world.locations[home][0] == "Our yard"


def test_a_company_that_works_already_is_not_asked(live):
    t, tag = live
    c = client(f"{tag}-logistics_admin")
    add(c, "vehicles", id="AB-1001", type="van_diesel", home_depot=yard(c))
    assert not t.setup_state()["finished"]
    assert c.post("/api/orders", json=ORDER).json()["ok"]
    assert t.setup_state()["finished"]


def test_a_live_company_gets_nothing_made_up(live):
    t, tag = live
    c = client(f"{tag}-logistics_admin")
    assert c.post("/api/demo/sample").status_code == 409 and not t.world.jobs
    assert not any("FleetMind" in p["name"] for p in c.get("/api/orders/board").json()["places"])


@pytest.mark.parametrize("role", ("employee", "driver"))
def test_only_the_admin_can_set_up(live, role):
    t, tag = live
    c = client(f"{tag}-{role}")
    for path, body in (("add", {"kind": "depots", "values": {"name": "X", "lat": 56, "lon": 24}}), ("finish", None),
                       ("remove", {"kind": "depots", "id": "X"}), ("skip", {"step": "users"}), ("undo-replace", None)):
        assert c.post(f"/api/setup/{path}", json=body).status_code == 403
    assert c.get("/api/setup").status_code == 403
    if role == "employee":
        s = c.get("/api/state").json()
        assert s["setup"] == {"finished": False, "ready": False} and s["me"]["admin_name"] == f"logistics_admin {tag}"


def test_a_simulation_and_the_demo_company_have_no_setup(simulated):
    t, c = simulated
    assert c.get("/api/state").json()["setup"] is None and c.get("/api/setup").json()["guide"] is None
    assert c.post("/api/setup/finish").status_code == 409 and c.post("/api/setup/skip", json={"step": "users"}).status_code == 409
    assert app_module.demo.setup_state() is None


def test_from_the_super_admin_to_the_first_order():
    """The whole way: FleetMind creates the company, its admin signs in, sets it up and plans an order."""
    support = client("super", "fleetmind-super")
    cid = support.post("/api/companies", json={"name": "Whole Way Carrier"}).json()["company"]["id"]
    t = tenants.get(cid)
    try:
        first = support.post(f"/api/companies/{cid}/admin", json={"username": "whole-boss", "name": "Boss Whole"}).json()
        temporary = first["temporary_password"]
        c = client("whole-boss", temporary)
        assert c.post("/api/auth/password", json={"current_password": temporary, "new_password": PASSWORD}).status_code == 200
        c = client("whole-boss")
        assert c.get("/api/state").json()["setup"] == {"finished": False, "ready": False}
        support.post(f"/api/companies/{cid}/view")                       # support looks, and changes nothing
        assert support.get("/api/state").json()["company"]["id"] == cid
        assert add(support, "depots", name="X", lat=56, lon=24).status_code == 403
        assert support.post("/api/setup/finish").status_code == support.post("/api/setup/undo-replace").status_code == 403
        assert add(c, "vehicles", id="WH-1", type="truck_diesel", home_depot=yard(c)).status_code == 200
        assert c.post("/api/setup/finish").json()["guide"]["finished"]
        assert c.post("/api/orders", json=ORDER).json()["ok"] and list(t.world.vehicles) == ["WH-1"]
    finally:
        tenants._t.pop(cid).world.stopped = True


# ---------------- typed in by hand ----------------
def test_mistakes_come_back_with_their_field_and_save_nothing(live):
    t, tag = live
    c = client(f"{tag}-logistics_admin")
    for values, wrong in (({"name": "", "lat": 56, "lon": 24}, {"name"}), ({"name": "X", "lat": "north", "lon": "inf"}, {"lat", "lon"})):
        r = add(c, "depots", **values)
        assert r.status_code == 422 and {e["column"] for e in r.json()["errors"]} == wrong
    r = add(c, "vehicles", id="AB-1", type="spaceship", home_depot="nowhere")
    assert r.status_code == 422 and {"type", "home_depot"} <= {e["column"] for e in r.json()["errors"]}
    assert add(c, "ships", name="x").status_code == 422
    assert not t.world.vehicles and not any(t.saved_setup()[k] for k in app_module.SETUP_KEYS.values())


def test_the_same_one_twice_is_refused_and_a_town_is_not_taken_over(live):
    t, tag = live
    c = client(f"{tag}-logistics_admin")
    town = t.world.locations["OGRE"]
    home = yard(c, "Ogre")
    assert home != "OGRE" and t.world.locations["OGRE"] == town
    assert add(c, "depots", name="ogre", lat=56, lon=24).status_code == 409
    assert add(c, "vehicles", id="AB-1", type="van_diesel", home_depot=home).status_code == 200
    assert add(c, "vehicles", id="AB-1", type="van_diesel", home_depot=home).status_code == 409


def test_remove_what_was_typed_wrong_but_not_what_is_used(live):
    t, tag = live
    c = client(f"{tag}-logistics_admin")

    def remove(kind, id):
        return c.post("/api/setup/remove", json={"kind": kind, "id": id})

    home = yard(c)
    add(c, "vehicles", id="AB-1", type="van_diesel", home_depot=home)
    add(c, "drivers", name="Ilze Test", vehicle_id="AB-1")
    assert remove("depots", home).status_code == 409 and remove("vehicles", "NOPE").status_code == 404
    assert remove("drivers", "Ilze Test").json()["ok"] and t.world.vehicles["AB-1"]["driver"] == "Driver not set"
    t.world.vehicles["AB-1"]["job_id"] = "J1"
    assert remove("vehicles", "AB-1").status_code == 409
    t.world.vehicles["AB-1"]["job_id"] = None
    t.store.set_trucks(f"{tag}-employee", [])
    assert remove("vehicles", "AB-1").json()["ok"] and remove("depots", home).json()["ok"]
    assert not t.world.vehicles and home not in t.world.locations and home not in t.world.depots
    assert not any(t.saved_setup()[k] for k in app_module.SETUP_KEYS.values()) and actions(t).count("import.remove") == 3


# ---------------- undo for "Replace the sample fleet" ----------------
def replace(c, csv=FLEET):
    r = c.post("/api/setup/import", json={"kind": "vehicles", "filename": "f.csv", "replace_sample": True,
                                          "content_b64": base64.b64encode(csv.encode()).decode()}).json()
    assert r["ok"], r
    return r


def undo(c):
    return c.post("/api/setup/undo-replace")


def test_undo_brings_the_sample_fleet_back(simulated):
    t, c = simulated
    before = {vid: (v["type"], v["driver"], v["home"], round(v["lat"], 5)) for vid, v in t.world.vehicles.items()}
    assert c.get("/api/setup").json()["undo"] is None and undo(c).status_code == 409
    replace(c, FLEET + "LV-T01,diesel truck,RIGA_DEPOT,Our Driver\n")
    u = c.get("/api/setup").json()["undo"]
    assert u["back"] == 29 and u["leave"] == ["AB-1001", "AB-1002", "LV-T01"] and u["until"] > u["replaced_at"]
    assert undo(c).json() == {"ok": True, "back": 29}
    assert {vid: (v["type"], v["driver"], v["home"], round(v["lat"], 5)) for vid, v in t.world.vehicles.items()} == before
    assert len(t.world.sample_vehicle_ids()) == 30
    s = t.saved_setup()
    assert not s[app_module.REPLACE_KEY] and not s[app_module.SETUP_KEYS["vehicles"]] and t.store.part(UNDO_PART) is None
    assert undo(c).status_code == 409 and "import.undo_replace" in actions(t)
    t.world.paused = False
    for _ in range(60):                                   # and the day goes on with it
        t.world.tick(2)
    assert any(v["job_id"] for v in t.world.vehicles.values())


def test_undo_works_after_a_restart_and_stays_undone(simulated):
    t, c = simulated
    replace(c)
    again = restart(t)
    assert len(again.world.vehicles) == 2 and again.undo_replace({"name": "A", "username": "a", "role": "logistics_admin"}) == (30, None)
    third = restart(t)
    assert len(third.world.sample_vehicle_ids()) == len(third.world.vehicles) == 30


def test_undo_ends_with_the_first_real_order(simulated):
    t, c = simulated
    replace(c)
    t.world.new_job()                                     # the simulation's own order
    assert c.post("/api/demo/sample").json()["ok"]        # and the demo tour's
    assert c.get("/api/setup").json()["undo"]
    assert c.post("/api/orders", json=ORDER).json()["ok"]
    assert c.get("/api/setup").json()["undo"] is None
    r = undo(c)
    assert r.status_code == 409 and "an order has been made" in r.json()["error"] and len(t.world.vehicles) == 2


def test_an_order_that_left_the_memory_still_counts(simulated):
    t, c = simulated
    replace(c)
    jid = c.post("/api/orders", json=ORDER).json()["job"]["id"]
    t.store.sync(t.world)
    del t.world.jobs[jid]
    assert undo(c).status_code == 409


def test_real_orders_are_found_in_both_databases(tmp_path, pg_url):
    for url in (f"sqlite:///{tmp_path / 'fm.db'}", pg_url):
        t = Tenants(Store(url)).get("default")
        seq = t.world.seq["job"]
        t.world.new_job()                                 # the simulation's own: only a live company counts it
        t.store.sync(t.world)
        assert t.store.real_order_since(seq) and not t.store.real_order_since(seq, typed=True)
        seq = t.world.seq["job"]
        t.world.add_sample_orders(by="x")
        t.store.sync(t.world, keep={UNDO_PART: "{}"})
        assert not t.store.real_order_since(seq) and t.store.part(UNDO_PART) == "{}"
        assert t.world.create_order("OGRE", "CESIS", 300, by="Anna")["ok"]
        t.store.sync(t.world, keep={UNDO_PART: None})
        assert t.store.real_order_since(seq, typed=True) and t.store.part(UNDO_PART) is None
        t.store.engine.dispose()


def test_undo_ends_after_seven_days(simulated):
    t, c = simulated
    replace(c)
    record = json.loads(t.store.part(UNDO_PART))
    for days, status in ((7.01, 409), (6.99, 200)):
        t.store.sync(t.world, keep={UNDO_PART: json.dumps(record | {"at": time.time() - days * 86400})})
        assert undo(c).status_code == status


def test_what_is_kept_for_the_undo_goes_after_seven_days(simulated):
    t, c = simulated
    replace(c)
    for days, stays in ((6.99, True), (7.01, False)):     # only this rule: the others would sign out the other tests
        retention.RULES["sample_fleets"](app_module.store, time.time() + days * 86400)
        assert bool(t.store.part(UNDO_PART)) is stays


def test_a_deleted_driver_does_not_come_back_with_the_undo(simulated):
    t, c = simulated
    name, username = "Zigrida Undoe", t.store.list_users()[0]["username"].rpartition("-")[0] + "-driver"
    t.store.change_user(username, name=name)
    v = next(v for v in t.world.vehicles.values() if v["sample"])
    v["driver"], v["driver_info"] = name, {"phone": "+371 20009999"}
    replace(c)
    assert name in t.store.part(UNDO_PART)
    z = zipfile.ZipFile(io.BytesIO(c.get(f"/api/privacy/drivers/{username}/export").content))
    assert "+371 20009999" in z.read("account.json").decode()          # their own data has it too
    r = c.post(f"/api/privacy/drivers/{username}/delete", json={"confirm": name})
    assert r.status_code == 200, r.text
    assert name not in t.store.part(UNDO_PART) and "20009999" not in t.store.part(UNDO_PART)
    assert undo(c).json()["ok"] and t.world.vehicles[v["id"]]["driver"] == "Driver not set"


def test_undo_waits_while_a_driver_has_a_vehicle_that_would_leave(simulated):
    t, c = simulated
    replace(c)
    username = next(u["username"] for u in t.store.list_users() if u["role"] == "driver")
    assert c.post(f"/api/users/{username}", json={"vehicle_id": "AB-1001"}).status_code == 200
    r = undo(c)
    assert r.status_code == 409 and username in r.json()["error"]
    assert sorted(t.world.vehicles) == ["AB-1001", "AB-1002"] and t.store.part(UNDO_PART)      # nothing half done


def test_the_undo_of_one_company_leaves_another_alone(simulated, live):
    (_, c), (other, tag) = simulated, live
    boss = client(f"{tag}-logistics_admin")
    add(boss, "vehicles", id="AB-1001", type="van_diesel", home_depot=yard(boss))
    replace(c)
    assert boss.get("/api/setup").json()["undo"] is None and undo(boss).status_code == 409
    assert undo(c).json()["ok"] and list(other.world.vehicles) == ["AB-1001"]


def test_vehicles_added_later_stay_after_the_undo(simulated):
    t, c = simulated
    replace(c)
    assert add(c, "vehicles", id="AB-2000", type="van_diesel", home_depot="RIGA_DEPOT").status_code == 200
    assert undo(c).json()["ok"]
    assert "AB-2000" in t.world.vehicles and "AB-1001" not in t.world.vehicles and len(t.world.vehicles) == 31
    assert [r["id"] for r in t.saved_setup()[app_module.SETUP_KEYS["vehicles"]]] == ["AB-2000"]
