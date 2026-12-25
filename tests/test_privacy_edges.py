"""Export and delete at the edges: a driver's name that is also something else, an account that had another role before,
changes at the same moment, more exports at once, FleetMind's staff in the demo company, and late writes to a company that is gone."""
import json
import threading
import time

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import app as app_module, audit, company_setup, db, photos, privacy, retention, setup_import, storage, telegram_bot
from backend.app import tenants
from backend.db import AuditEntry
from tests.test_privacy import DRIVER, two, unzip, who  # noqa: F401 - two is a fixture
from tests.test_separation import JPEG, client, everything_of


def rename(t, name):
    """The driver of LV-T01 has this name, everywhere the fixture put the old one."""
    t.store.change_user(who(t, "driver"), name=name)
    with t.world.lock:
        t.world.vehicles["LV-T01"]["driver"] = name
    t.store.set_setting("setup_drivers", [{"name": name, "phone": "+371 20000001", "licence": "C", "vehicle_id": "LV-T01"}])


def remove_driver(t, name=DRIVER):
    r = client(who(t, "logistics_admin")).post(f"/api/privacy/drivers/{who(t, 'driver')}/delete", json={"confirm": name})
    assert r.status_code == 200, r.text
    assert t.store.get_user(who(t, "driver")) is None and not t.saved_setup()["setup_drivers"]
    return r.json()


def entries(t):
    return t.store.audit(t.id, limit=10 ** 6)


# ---------------- a name that is also something else ----------------
@pytest.mark.parametrize("name", ["idle", "delivered", "assign", "normal", "van_diesel", "import"])
def test_a_name_that_is_also_a_status_changes_no_status(two, name):  # noqa: F811
    a, _, ids, _ = two
    rename(a, name)
    a.store.add_audit(audit.note({"username": who(a, "logistics_admin"), "role": "logistics_admin"}, "money.rates", name, f"{name} -> 5", money=True))
    a.store.sync(a.world)

    def state():
        w = a.world
        fixed, rows = {"status", "state", "kind", "priority", "event", "agent", "action", "vehicle", "category"}, []
        with Session(a.store.engine) as s:
            for t in db.Base.metadata.sorted_tables:
                cols = [c for c in t.c if c.name in fixed and (t.name, c.name) != ("company_memory", "action")]
                if not cols or "company" not in t.c or t.name in ("users", "sessions", "locations", "decisions"):
                    continue
                new = [t.c.action != "user.delete", t.c.kind != "login"] if t.name == "audit_log" else []
                rows += [(t.name, *r) for r in s.execute(select(*cols).where(t.c.company == a.id, *new))]
        return (sorted(map(str, rows)), {k: (v["id"], v["status"], v["type"], v["energy_type"]) for k, v in w.vehicles.items()},
                {k: (j["id"], j["status"], j["priority"], j["vehicle"]) for k, j in w.jobs.items()},
                {k: (x["state"], x["kind"]) for k, x in w.actions.items()})
    before = state()
    remove_driver(a, name)
    assert state() == before
    money = next(e for e in entries(a) if e["kind"] == "money")
    assert (money["target"], money["details"]) == (name, f"{name} -> 5")
    assert a.world.vehicles["LV-T01"]["driver"] == privacy.NOBODY_DRIVES
    assert a.store.get_order(ids["done"])["status"] == "delivered"


def test_the_name_of_a_vehicle_stays_a_vehicle(two):  # noqa: F811
    a = two[0]
    rename(a, "LV-T02")
    with a.world.lock:
        a.world.add_log("Dispatch Agent", "J7 assigned to LV-T02", "decision")
    a.store.sync(a.world)
    vehicles = list(a.world.vehicles)
    boss = client(who(a, "logistics_admin"))
    assert "LV-T02" in boss.get(f"/api/privacy/drivers/{who(a, 'driver')}").json()["other_names"], "said before it is done"
    said = remove_driver(a, "LV-T02")
    assert "LV-T02" in said["warning"]
    assert [v["id"] for v in a.world.vehicles.values()] == vehicles and a.world.vehicles["LV-T01"]["driver"] == privacy.NOBODY_DRIVES
    assert "J7 assigned to LV-T02" in everything_of(a)


def test_a_namesake_keeps_their_name(two):  # noqa: F811
    a, _, ids, _ = two
    a.store.change_user(who(a, "employee"), name=DRIVER)
    with a.world.lock:
        a.world.add_log("Fleet manager", f"{DRIVER} created order J8", "approval")
        a.world.jobs[ids["open"]]["created_by"] = DRIVER
        a.world.approvals["A1"]["decided_by"] = f"{DRIVER} ({who(a, 'driver')}, driver)"
    a.store.sync(a.world)
    said = remove_driver(a)
    assert DRIVER in said["warning"] and a.store.get_user(who(a, "employee"))["name"] == DRIVER
    left = everything_of(a)
    assert f"{DRIVER} created order J8" in left and a.world.jobs[ids["open"]]["created_by"] == DRIVER
    assert a.world.vehicles["LV-T01"]["driver"] == privacy.NOBODY_DRIVES
    for own in (who(a, "driver"), "+371 20000001", "my back hurts"):
        assert own not in left, own
    assert a.world.approvals["A1"]["decided_by"].startswith(privacy.DELETED), "with the username it is certain who it was"


def test_two_drivers_with_one_name(two):  # noqa: F811
    a = two[0]
    boss = client(who(a, "logistics_admin"))
    other = f"{who(a, 'driver')}2"
    assert boss.post("/api/users", json={"username": other, "name": DRIVER, "role": "driver", "vehicle_id": "LV-T02"}).status_code == 201
    with a.world.lock:
        a.world.vehicles["LV-T02"]["driver"] = DRIVER
    remove_driver(a)
    assert a.world.vehicles["LV-T01"]["driver"] == privacy.NOBODY_DRIVES and a.world.vehicles["LV-T02"]["driver"] == DRIVER


def test_no_warning_for_a_name_of_their_own(two):  # noqa: F811
    assert "warning" not in remove_driver(two[0])


def test_every_text_column_is_either_cleaned_or_kept_on_purpose():
    """A new table or column: say in privacy.py which of the two it is."""
    for t in db.Base.metadata.sorted_tables:
        if "company" not in t.c or t.name in privacy.OWN_STEP:
            continue
        texts = {c.name for c in t.c if isinstance(c.type, (db.String, db.Text, db.JSON)) and c.name != "company"}
        clean, keep = privacy.CLEAN.get(t.name, set()), privacy.KEEP.get(t.name, set())
        assert not clean & keep and texts == clean | keep, (t.name, texts ^ (clean | keep))


# ---------------- the audit log ----------------
def test_what_someone_did_in_another_role_stays_theirs(two):  # noqa: F811
    a = two[0]
    d, boss = who(a, "driver"), {"username": who(a, "logistics_admin"), "role": "logistics_admin"}
    was, now = {"username": d, "role": "logistics_admin"}, {"username": d, "role": "driver"}
    a.store.add_audit(audit.note(was, "money.invoice", "F-1", "EUR 100", money=True, ip="192.0.2.7"),
                      audit.note(boss, "user.change", d, "role: logistics_admin -> driver"),
                      audit.note(now, "order.loaded", "J1", "LV-T01", ip="192.0.2.8"),
                      audit.note(now, "login.ok", ip="192.0.2.9"),
                      audit.note(boss, "settings.change", "company_name", f"{DRIVER} -> New name"))
    before = {e["id"]: e for e in entries(a)}
    remove_driver(a)
    after = {e["id"]: e for e in entries(a) if e["id"] in before}
    assert after.keys() == before.keys()
    by = {e["action"]: e for e in after.values()}
    assert by["money.invoice"] == next(e for e in before.values() if e["action"] == "money.invoice"), "done as an admin"
    assert by["settings.change"]["details"] == f"{DRIVER} -> New name"
    alias = by["order.loaded"]["username"]
    assert alias.startswith("deleted driver #") and by["login.ok"]["username"] == by["user.change"]["target"] == alias
    assert by["order.loaded"]["ip"] is by["login.ok"]["ip"] is None and by["order.loaded"]["target"] == "J1"
    assert next(e for e in entries(a) if e["action"] == "user.delete")["target"] == alias, "the trail goes on to the deletion"


def test_two_deleted_accounts_are_two_people(two):  # noqa: F811
    a, b, _, _ = two
    remove_driver(a)
    remove_driver(b, b.store.get_user(who(b, "driver"))["name"])
    names = {next(e for e in entries(t) if e["action"] == "user.delete")["target"] for t in (a, b)}
    assert len(names) == 2


def test_the_same_name_after_a_second_try(two, monkeypatch):  # noqa: F811
    a = two[0]
    a.store.add_audit(audit.note({"username": who(a, "driver"), "role": "driver"}, "order.loaded", "J1"))
    real = privacy._erase_from_world

    def broken(*_):
        raise privacy.Refused("not now")
    monkeypatch.setattr(privacy, "_erase_from_world", broken)
    boss = client(who(a, "logistics_admin"))
    assert boss.post(f"/api/privacy/drivers/{who(a, 'driver')}/delete", json={"confirm": DRIVER}).status_code == 409
    monkeypatch.setattr(privacy, "_erase_from_world", real)
    remove_driver(a)
    said = {e["action"]: e for e in entries(a)}
    assert said["order.loaded"]["username"] == said["user.delete"]["target"]


# ---------------- at the same moment ----------------
def test_a_change_of_the_setup_does_not_bring_the_driver_back(two):  # noqa: F811
    a = two[0]
    has_read, go_on = threading.Event(), threading.Event()

    def add_one():                                               # what company_setup.add does, slowly
        with a.setup_lock:
            rows = a.saved_setup()["setup_drivers"]
            has_read.set()
            go_on.wait(10)
            a.store.set_setting("setup_drivers", [*rows, {"name": "Newcomer", "vehicle_id": None}])
    boss, answer = client(who(a, "logistics_admin")), []
    adding = threading.Thread(target=add_one)
    adding.start()
    has_read.wait(10)
    deleting = threading.Thread(target=lambda: answer.append(
        boss.post(f"/api/privacy/drivers/{who(a, 'driver')}/delete", json={"confirm": DRIVER})))
    deleting.start()
    deleting.join(3)
    go_on.set()
    adding.join(10)
    deleting.join(20)
    assert answer[0].status_code == 200 and [r["name"] for r in a.saved_setup()["setup_drivers"]] == ["Newcomer"]


def test_two_languages_saved_at_once_are_both_there(two, monkeypatch):  # noqa: F811
    st = two[0].store
    st.set_setting(telegram_bot.LANGS_KEY, {})
    real, inside = st.get_settings, []

    def slow(defaults):
        out = real(defaults)
        if not inside:
            inside.append(1)
            telegram_bot.save_lang(st, None, "second", "ru", by="x")
        return out
    monkeypatch.setattr(st, "get_settings", slow)
    telegram_bot.save_lang(st, None, "first", "lv", by="x")
    if not inside:                                           # it doesn't read and write in two steps any more
        telegram_bot.save_lang(st, None, "second", "ru", by="x")
    assert real({telegram_bot.LANGS_KEY: {}})[telegram_bot.LANGS_KEY] == {"first": "lv", "second": "ru"}


# ---------------- exports ----------------
def test_one_export_at_a_time(two, monkeypatch):  # noqa: F811
    a, b, _, _ = two
    boss, other = client(who(a, "logistics_admin")), client(who(b, "logistics_admin"))
    real, said, started = privacy.company_zip, {}, []

    def meanwhile(store, company, *rest):
        if company == a.id and not started:
            started.append(1)
            said["again"] = boss.get("/api/privacy/export")
            said["driver"] = boss.get(f"/api/privacy/drivers/{who(a, 'driver')}/export")
            said["other"] = other.get("/api/privacy/export")
        yield from real(store, company, *rest)
    monkeypatch.setattr(privacy, "company_zip", meanwhile)
    unzip(boss.get("/api/privacy/export"))
    assert said["again"].status_code == said["driver"].status_code == 429 and "already" in said["again"].json()["error"]
    unzip(said["other"])
    unzip(boss.get("/api/privacy/export"))
    assert [e["action"] for e in entries(a) if e["kind"] == "export"] == ["export.company"] * 2, "a refused one isn't an export"


def test_an_export_that_breaks_off_leaves_the_place_free(two, monkeypatch):  # noqa: F811
    boss = client(who(two[0], "logistics_admin"))

    def broken(*_):
        yield b"x"
        raise RuntimeError("gone")
    with monkeypatch.context() as m:
        m.setattr(privacy, "company_zip", broken)
        with pytest.raises(Exception):  # noqa: B017 - the server cuts the download off
            boss.get("/api/privacy/export")
    unzip(boss.get("/api/privacy/export"))


def test_only_a_few_exports_on_the_server(two, monkeypatch):  # noqa: F811
    boss, now = client(who(two[0], "logistics_admin")), time.monotonic()
    monkeypatch.setattr(privacy, "_exports", {f"c{i}": now for i in range(privacy.MAX_EXPORTS)})
    assert boss.get("/api/privacy/export").status_code == 429
    monkeypatch.setattr(privacy, "_exports", {f"c{i}": now - privacy.EXPORT_S - 1 for i in range(privacy.MAX_EXPORTS)})
    unzip(boss.get("/api/privacy/export"))                  # somebody who never finishes doesn't block the others for good


# ---------------- FleetMind's staff in the demo company ----------------
@pytest.fixture
def staff_language():
    st = app_module.demo.store
    client("super", "fleetmind-super").post("/api/auth/language", json={"lang": "ru"})
    client("employee", "fleetmind-employee").post("/api/auth/language", json={"lang": "lv"})
    yield st
    st.set_setting(telegram_bot.LANGS_KEY, {})


def test_the_demo_export_does_not_name_the_staff(staff_language):
    client("super", "fleetmind-super").post("/api/auth/language", json={"lang": "ru"})             # the last one to change it
    st, staff = staff_language, app_module.demo.store.staff()
    rows = [privacy._own_row("settings", r, {"username": "admin", "role": "logistics_admin"}, privacy._people(st, "default"))
            for r in privacy._rows(st, db.Base.metadata.tables["settings"], "default")]
    langs = next(r for r in rows if r and r["key"] == telegram_bot.LANGS_KEY)
    assert langs["value"]["v"] == {"employee": "lv"} and langs["updated_by"] not in {s["name"] for s in staff}


def test_the_staff_keep_their_language_after_the_daily_job(staff_language):
    retention.RULES["telegram"](staff_language, time.time())
    assert telegram_bot.account_lang(staff_language, "super") == "ru" and telegram_bot.account_lang(staff_language, "employee") == "lv"


# ---------------- a company that is gone ----------------
def gone(t):
    assert tenants.disable(t.id) and tenants.remove(t.id, audit.note({"username": "super", "role": "superadmin"}, "company.delete", t.id,
                                                                     company=audit.PLATFORM))


def rows_of(t):
    with Session(t.store.engine) as s:
        return [x.name for x in db.Base.metadata.sorted_tables if "company" in x.c and s.execute(select(x).where(x.c.company == t.id)).first()]


@pytest.mark.parametrize("when", ["disabled", "deleted"])
def test_nothing_is_written_to_a_company_that_is_not_active(two, when):  # noqa: F811
    a, st = two[0], two[0].store
    if when == "deleted":
        gone(a)
    else:
        assert tenants.disable(a.id)
    before = everything_of(a)
    note = audit.note({"username": "x", "role": "employee"}, "order.create")
    for write in (lambda: st.add_user("late-one", "Late", "employee", "h"), lambda: st.set_setting("k", 1), lambda: st.add_audit(note),
                  lambda: st.add_memory("assign", "a", "b", "c"), lambda: st.set_trucks("late-one", ["LV-T01"]),
                  lambda: st.create_invoice("J9", a.id, lambda n: {"number": f"X{n}"}), lambda: st.add_device("350000000000001", "LV-T01"),
                  lambda: st.save_tracker("mapon", "sealed", {}, "x"), lambda: st.change_setting("k", lambda old: 1)):
        with pytest.raises(db.NotActive):
            write()
    app_module.demo.store.add_audit(note | {"company": a.id} if when == "deleted" else audit.note(None, "login.failed", company=audit.PLATFORM))
    assert everything_of(a) == before and (when == "disabled" or rows_of(a) == [])


def test_a_request_that_comes_too_late_is_refused_politely(two, monkeypatch):  # noqa: F811
    a = two[0]
    boss, real = client(who(a, "logistics_admin")), a.store.add_user

    def late(*args, **kw):
        gone(a)
        return real(*args, **kw)
    monkeypatch.setattr(a.store, "add_user", late)
    r = boss.post("/api/users", json={"username": "late-two", "name": "Late", "role": "employee"})
    assert r.status_code in (403, 503) and not r.json()["ok"] and rows_of(a) == []


def test_a_photo_that_comes_too_late_is_deleted_again(two, monkeypatch):  # noqa: F811
    a, _, ids, _ = two
    monkeypatch.setattr(a.world, "photo_order", lambda *_, **__: (ids["done"], None))
    phone, real = client(who(a, "driver")), storage.Disk.put

    def late(self, name, *rest):
        if a.id in name:
            gone(a)
        return real(self, name, *rest)
    monkeypatch.setattr(storage.Disk, "put", late)
    import base64
    r = phone.post("/api/driver/photo", json={"content_b64": base64.b64encode(JPEG).decode()})
    assert not r.json()["ok"] and not [p for p in (photos.photo_dir() / a.id).rglob("*") if p.is_file()]


def test_the_id_of_a_deleted_company_is_never_used_again(two):  # noqa: F811
    a = two[0]
    gone(a)
    new = tenants.create(a.info["name"], "simulation")
    try:
        assert new.id != a.id and new.id.startswith(a.id)
        retention.RULES["audit_log"](a.store, time.time() + 5000 * 86400)
        assert a.store.add_company(a.id, "x", "live") is None, "also years later"
    finally:
        tenants._t.pop(new.id).world.stopped = True


# ---------------- limits ----------------
def test_the_typed_in_list_has_an_end(two, monkeypatch):  # noqa: F811
    a = two[0]
    boss = client(who(a, "logistics_admin"))
    monkeypatch.setattr(company_setup, "MAX_TYPED", 1)
    r = boss.post("/api/setup/add", json={"kind": "drivers", "values": {"name": "One Too Many"}})
    assert r.status_code == 409 and "at most 1" in r.json()["error"] and "One Too Many" not in json.dumps(a.saved_setup())
    assert setup_import.MAX_ROWS <= 2000
