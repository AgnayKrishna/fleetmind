"""Export and delete, for a driver and for a company: roles, nothing secret and nothing of another company in the ZIP, and
after a deletion the other company is exactly as it was."""
import io
import json
import time
import zipfile

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend import app as app_module, audit, auth, db, photos, privacy, storage, telegram_bot
from backend.app import tenants
from backend.db import AuditEntry, GpsDevice, Location, Tracker
from tests.test_separation import JPEG, MARK, client, everything_of, make_company

DRIVER = "Zigurds Testovskis"
SEALED = "SEALED-tracker-value"
CHAT = "7770011223344"


@pytest.fixture
def two():
    tag = f"p{time.time_ns() % 10 ** 9}"
    a, ids_a = make_company(f"{tag}a", "AOWN")
    b, ids_b = make_company(f"{tag}b", MARK)
    for t, ids, name in ((a, ids_a, DRIVER), (b, ids_b, f"{MARK} person")):
        me = f"{t.id.split('-')[-1]}-driver"
        t.store.change_user(me, name=name)
        with t.world.lock:
            v = t.world.vehicles["LV-T01"]
            v["driver"], v["job_id"], v["status"] = name, None, "idle"
            j = t.world.jobs[ids["done"]]
            j["photos"][0]["by"] = name
            j["proof"] = {"receiver": "Some Receiver", "signed": True, "note": "ok"}
            t.world.add_log("Fleet manager", f"Driver {name} reported a problem on LV-T01: \"my back hurts\"", "alert")
        t.store._final.pop(ids["done"], None)
        t.store.set_setting("setup_drivers", [{"name": name, "phone": "+371 20000001", "licence": "C", "vehicle_id": "LV-T01"}])
        t.store.set_setting("telegram_links", {CHAT: me})
        t.store.set_setting("telegram_langs", {me: "lv"})
        with Session(t.store.engine) as s, s.begin():
            s.add_all([Location(company=t.id, vehicle="LV-T01", at=time.time() + 0.5, lat=56.91234, lon=24.1),
                       Location(company=t.id, vehicle="LV-T02", at=time.time() + 0.5, lat=55.55555, lon=24.1),
                       Tracker(company=t.id, provider="mapon", sealed_key=SEALED, units={}, connected_at="x"),
                       GpsDevice(imei=str(350000000000000 + (hash(t.id) % 10 ** 9)), company=t.id, vehicle="LV-T02", added_at="x")])
            s.add(AuditEntry(**audit.note({"username": f"{me[:-6]}logistics_admin", "role": "logistics_admin"}, "user.create", me,
                                          f"{name}, driver; vehicle: LV-T01", company=t.id)))
        t.store.sync(t.world)
    yield a, b, ids_a, ids_b
    for t in (a, b):
        if x := tenants._t.pop(t.id, None):
            x.world.stopped = True


def who(t, role):
    return f"{t.id.split('-')[-1]}-{role}"


def unzip(r):
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip", r.text[:300]
    assert r.headers["cache-control"] == "no-store" and "attachment" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.testzip() is None
    return {n: z.read(n) for n in z.namelist()}


def no_secrets(files, t):
    everything = b"\n".join(files.values()).decode("utf-8", "replace")
    assert MARK not in everything and "pbkdf2" not in everything and SEALED not in everything
    assert "password_hash" not in everything and "sealed_key" not in everything and "token_hash" not in everything
    with Session(t.store.engine) as s:
        for h in s.scalars(select(db.Login.token_hash)):
            assert h not in everything
    return everything


def test_everything_of_the_company_and_nothing_else(two):
    a, _, ids, _ = two
    c = client(who(a, "logistics_admin"))
    files = unzip(c.get("/api/privacy/export"))
    text = no_secrets(files, a)
    assert DRIVER in text and "AOWN customer" in text and "56.91234" in text
    tables = {t.name for t in db.Base.metadata.sorted_tables if "company" in t.c} - {"sessions"}
    assert {n[5:-5] for n in files if n.startswith("data/") and n.endswith(".json")} == tables
    assert len(json.loads(files["data/users.json"])) == 3 and json.loads(files["data/invoices.json"])[0]["number"] == ids["invoice"]
    assert files[f"photos/{ids['done']}/{ids['photo']}.jpg"] == JPEG
    assert not [n for n in unzip(c.get("/api/privacy/export?photos=false")) if n.startswith("photos/")]
    assert a.store.audit(a.id, kind="export")[0]["action"] == "export.company"


def test_what_a_driver_gets(two):
    a, _, ids, _ = two
    files = unzip(client(who(a, "logistics_admin")).get(f"/api/privacy/drivers/{who(a, 'driver')}/export"))
    text = no_secrets(files, a)
    account = json.loads(files["account.json"])
    assert account["name"] == DRIVER and account["contact"][0]["phone"] == "+371 20000001" and account["telegram"]["chats"] == [CHAT]
    assert [p["lat"] for p in json.loads(files["locations.json"])] == [56.91234], "not the other vehicle"
    assert ids["done"] in {o["order_id"] for o in json.loads(files["orders.json"])}
    assert "my back hurts" in text and "Some Receiver" not in text and "price" not in files["orders.csv"].decode()


def test_only_the_company_admin_and_only_their_own(two):
    a, b, _, _ = two
    boss, d = client(who(a, "logistics_admin")), who(a, "driver")
    staff, others = client("super", "fleetmind-super"), {r: client(who(a, r)) for r in ("employee", "driver")}
    before = everything_of(a, but="audit_log")
    for role, c in others.items():
        for path in ("/api/privacy", "/api/privacy/export", f"/api/privacy/drivers/{d}", f"/api/privacy/drivers/{d}/export"):
            assert c.get(path).status_code == 403, (role, path)
        assert c.post(f"/api/privacy/drivers/{d}/delete", json={"confirm": DRIVER}).status_code == 403
    assert staff.get("/api/privacy/export").status_code == 403 and staff.get(f"/api/privacy/drivers/{d}/export").status_code == 403
    for what in ("disable", "enable", "delete"):
        assert boss.post(f"/api/companies/{a.id}/{what}", json={"confirm": a.info["name"]}).status_code == 403
    other = who(b, "driver")
    assert boss.get(f"/api/privacy/drivers/{other}").status_code == 404
    assert boss.post(f"/api/privacy/drivers/{other}/delete", json={"confirm": f"{MARK} person"}).status_code == 404
    assert boss.post(f"/api/privacy/drivers/{who(a, 'logistics_admin')}/delete", json={"confirm": "x"}).status_code == 404, "no admin"
    for typed in ("", DRIVER.lower(), DRIVER[:-1]):
        assert boss.post(f"/api/privacy/drivers/{d}/delete", json={"confirm": typed}).status_code == 422
    assert everything_of(a, but="audit_log") == before
    p = boss.get("/api/privacy").json()
    assert p["location_days"] == 90 and {x["what"] for x in p["periods"]} >= {"locations", "photos", "audit_log"}
    boss.post("/api/settings", json={"location_days": 30})
    assert next(x for x in boss.get("/api/privacy").json()["periods"] if x["what"] == "locations")["days"] == 30


def test_deleting_a_driver_leaves_no_trace_of_them_and_keeps_the_business_records(two):
    a, b, ids, _ = two
    d = who(a, "driver")
    boss, phone = client(who(a, "logistics_admin")), client(d)
    other, invoice = everything_of(b), a.store.invoice(ids["invoice"])
    r = boss.post(f"/api/privacy/drivers/{d}/delete", json={"confirm": f" {DRIVER} "})
    assert r.status_code == 200 and r.json()["locations"] == 1, r.text
    assert phone.get("/api/driver/me").status_code == 401 and a.store.get_user(d) is None
    left = everything_of(a)
    for trace in (DRIVER, d, "+371 20000001", "56.91234", "my back hurts", CHAT):
        assert trace not in left, trace
    assert "55.55555" in left and a.world.vehicles["LV-T01"]["driver"] == privacy.NOBODY_DRIVES
    order = a.store.get_order(ids["done"])
    assert order["data"]["proof"]["receiver"] == "Some Receiver" and order["data"]["photos"][0]["by"] == privacy.DELETED
    assert photos.load(a.id, ids["done"], ids["photo"], "jpg"), "the proof of delivery stays"
    assert a.store.invoice(ids["invoice"]) == invoice
    said = next(e for e in a.store.audit(a.id, kind="user") if e["action"] == "user.delete")
    assert said["username"] == who(a, "logistics_admin") and said["target"].startswith("deleted driver #") and "LV-T01" not in said["details"]
    assert everything_of(b) == other
    assert boss.post(f"/api/privacy/drivers/{d}/delete", json={"confirm": DRIVER}).status_code == 404
    again = tenants._make(a.info)                            # after a restart the name isn't back
    assert DRIVER not in everything_of(again) and again.world.vehicles["LV-T01"]["driver"] != DRIVER


def test_not_while_on_an_order_and_not_a_demo_account(two):
    a, _, _, _ = two
    boss, d = client(who(a, "logistics_admin")), who(a, "driver")
    with a.world.lock:
        a.world.vehicles["LV-T01"]["job_id"] = "J999"
    r = boss.post(f"/api/privacy/drivers/{d}/delete", json={"confirm": DRIVER})
    assert r.status_code == 409 and "J999" in r.json()["error"] and a.store.get_user(d)["status"] == "active"
    r = client("admin", "fleetmind-admin").post("/api/privacy/drivers/driver/delete", json={"confirm": "Driver of LV-T01"})
    assert r.status_code == 409 and "demo" in r.json()["error"] and app_module.demo.store.get_user("driver")["status"] == "active"


def test_a_name_inside_another_name_stays():
    e = privacy.Eraser(["Anna"], "anna1", protect=["Anna Ozola", "Annas ceļš"])
    assert e.sub("Anna told Anna Ozola (anna1, driver) about Annas ceļš and Annabel") == \
        "Deleted driver told Anna Ozola (deleted driver, driver) about Annas ceļš and Annabel"
    assert e.walk({"driver": "Anna", "customer": "Anna"}) == {"driver": privacy.DELETED, "customer": "Anna"}


def test_deleting_a_company(two, monkeypatch):
    a, b, ids, _ = two
    staff, boss, name = client("super", "fleetmind-super"), client(who(a, "logistics_admin")), a.info["name"]
    other, url = everything_of(b), f"/api/companies/{a.id}"
    assert staff.post(f"{url}/delete", json={"confirm": name}).status_code == 409, "disable it first"
    staff.post(f"{url}/view")
    assert staff.post(f"{url}/disable").status_code == 409, "not the one you look at"
    staff.post("/api/companies/default/view")
    a.store.sync(a.world)
    assert staff.post(f"{url}/disable").status_code == 200 and boss.get("/api/state").status_code == 401
    assert client_fails(who(a, "logistics_admin")) == 403 and a.world.stopped and a.store.sync(a.world) == 0
    assert staff.post(f"{url}/enable").status_code == 200                     # nothing is lost
    boss = client(who(a, "logistics_admin"))
    assert boss.get(f"/api/invoices/{ids['invoice']}").status_code == 200
    staff.post(f"{url}/disable")
    for typed in ("", name.lower(), b.info["name"]):
        assert staff.post(f"{url}/delete", json={"confirm": typed}).status_code == 422

    def down(_):
        raise storage.StorageError("no answer")
    with monkeypatch.context() as m:
        m.setattr(photos, "delete_company", down)
        assert staff.post(f"{url}/delete", json={"confirm": name}).status_code == 502
    assert staff.post(f"{url}/enable").status_code == 409, "half deleted: it can only be deleted again"
    r = staff.post(f"{url}/delete", json={"confirm": name})
    assert r.status_code == 200 and r.json()["rows"] > 20 and r.json()["photos"] == 1
    with Session(a.store.engine) as s:
        for t in db.Base.metadata.sorted_tables:
            if "company" in t.c:
                assert not s.execute(select(t).where(t.c.company == a.id)).first(), t.name
    assert a.id not in {c["id"] for c in staff.get("/api/companies").json()["companies"]}
    assert not (photos.photo_dir() / a.id).exists()
    said = a.store.audit(None, kind="company")[0]
    assert (said["action"], said["target"], said["username"]) == ("company.delete", a.id, "super")
    assert everything_of(b) == other and staff.get("/api/state").status_code == 200


def client_fails(username):
    from fastapi.testclient import TestClient
    from tests.test_separation import PASSWORD
    return TestClient(app_module.app).post("/api/auth/login", json={"username": username, "password": PASSWORD}).status_code


def test_never_the_demo_company():
    staff = client("super", "fleetmind-super")
    for what in ("disable", "enable", "delete"):
        assert staff.post(f"/api/companies/default/{what}", json={"confirm": "default"}).status_code == 409
        assert staff.post(f"/api/companies/nope/{what}", json={"confirm": "nope"}).status_code == 404
    for refuse in (tenants.disable, tenants.remove, tenants.store.delete_company, photos.delete_company):
        with pytest.raises(ValueError):
            refuse("default")
    with pytest.raises(ValueError):
        tenants.store.delete_company("nope")


def test_company_rows_on_postgres(pg_url):
    """The same deletion in PostgreSQL, with its real locks."""
    st = db.Store(pg_url)
    for cid in ("one", "two"):
        st.add_company(cid, cid, "live")
        c = st.for_company(cid)
        c.seed_users([{"username": f"{cid}-boss", "name": cid, "role": "logistics_admin", "password": "x"}], auth.hash_password)
        c.set_setting("k", 1)
    with Session(st.engine) as s, s.begin():
        s.add_all([Location(company=c, vehicle="V", at=float(i), lat=1, lon=1) for c in ("one", "two") for i in range(20)])
    with pytest.raises(ValueError):
        st.delete_company("one")
    with st.engine.begin() as con:
        con.execute(update(db.Company).where(db.Company.id == "one").values(status="deleting"))
    assert st.delete_company("one") == 22
    assert [c["id"] for c in st.companies()] == ["default", "two"] and st.get_user("one-boss") is None and st.get_user("two-boss")
    with Session(st.engine) as s:
        assert len(s.scalars(select(Location.at)).all()) == 20
    st.engine.dispose()


def test_the_link_is_forgotten_by_a_running_bot(two):
    a, _, _, _ = two
    code = a.bot.make_code(who(a, "driver"))
    client(who(a, "logistics_admin")).post(f"/api/privacy/drivers/{who(a, 'driver')}/delete", json={"confirm": DRIVER})
    assert not a.bot.has_code(code) and not a.bot.links() and telegram_bot.linked(a.store) == []
