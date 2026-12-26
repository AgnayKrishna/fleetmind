"""The audit log (backend/audit.py): every kind of action writes exactly one entry, together with the change; no password,
code, token or key is ever in one; and who may read what."""
import base64
import csv
import io
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_ai_log import url  # noqa: F401 - fixture: SQLite and PostgreSQL
from test_tracking import IMEI, KEY, SEAL, Mapon

from backend import app as app_module, audit, auth, telegram_bot
from backend.app import app, tenants
from backend.db import Store
from backend.sim import World, task

PASSWORD = "audit-" + "pass-word-1"
ROLES = ("logistics_admin", "employee", "driver")
DETAILS = {"company_name": "Audit SIA", "company_address": "Brivibas 1", "company_reg_no": "40003012345",
           "company_vat_no": "LV40003012345"}


def make(tag, mode="simulation"):
    t = tenants.create(f"{tag} carrier", mode)
    with t.world.lock:
        t.world.paused = True
        if mode == "live":
            t.world.add_vehicle("LV-T01", "truck_diesel", "RIGA_DEPOT", driver="D")
    t.store.seed_users([{"username": f"{tag}-{r}", "name": f"{tag} {r}", "role": r, "password": PASSWORD,
                         "vehicle_id": "LV-T01" if r == "driver" else None} for r in ROLES], auth.hash_password)
    return t


def remove(*companies):
    for t in companies:
        t.world.stopped = True
        tenants._t.pop(t.id)
        with t.store.engine.begin() as con:                # the names are free for the next test
            con.execute(text("DELETE FROM users WHERE company = :c"), {"c": t.id})
            con.execute(text("DELETE FROM gps_devices WHERE company = :c"), {"c": t.id})


@pytest.fixture
def two():
    a, b = make("auda"), make("audb")
    yield a, b
    remove(a, b)


def client(username, password=PASSWORD):
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return c


def staff():
    return client("super", "fleetmind-super")


def newest(t):
    return max([e["id"] for e in app_module.demo.store.audit(None, limit=1) + t.store.audit(t.id, limit=1)] or [0])


def since(t, last, company=None):
    """Entries of a company added after `last`, oldest first, without what the AI did meanwhile."""
    return [e for e in reversed(t.store.audit(company or t.id, limit=500)) if e["id"] > last and e["kind"] != "ai"]


def did(t, call, *actions, status=200):
    """call() writes exactly these entries. Returns the answer and the entries."""
    t.save()
    last = newest(t)
    r = call()
    assert r.status_code == status, r.text
    new = since(t, last)
    assert [e["action"] for e in new] == list(actions), new
    return r, new[0] if len(new) == 1 else new


def b64(content):
    return base64.b64encode(content.encode()).decode()


# ---------------- each kind writes one entry ----------------
def test_signing_in_and_out(two):
    a, _ = two
    c, name = TestClient(app), "auda-employee"

    def post(path, **body):
        return lambda: c.post(f"/api/auth/{path}", json=body)
    _, e = did(a, post("login", username=name, password=PASSWORD), "login.ok")
    assert (e["username"], e["role"], e["company"], e["kind"]) == (name, "employee", a.id, "login") and e["ip"]
    did(a, post("logout"), "login.out")
    did(a, post("logout"))                                                     # nobody was signed in any more
    _, e = did(a, post("login", username=name, password="not-the-password"), "login.failed", status=401)
    assert e["details"] == "wrong password" and e["username"] == name
    c.post("/api/auth/login", json={"username": name, "password": PASSWORD})
    did(a, post("logout-all"), "login.out_everywhere")
    c.post("/api/auth/login", json={"username": name, "password": PASSWORD})
    did(a, post("password", current_password="not-it", new_password="another-long-one"), "login.failed", status=403)
    did(a, post("password", current_password=PASSWORD, new_password="another-long-one"), "user.own_password")


def test_a_username_that_does_not_exist_is_not_kept():
    """People type their password into the wrong field."""
    typed, store = "my-secret-" + "typed-here", app_module.demo.store
    assert TestClient(app).post("/api/auth/login", json={"username": typed, "password": "x"}).status_code == 401
    e = store.audit(None, limit=1)[0]
    assert (e["action"], e["username"], e["role"], e["details"]) == ("login.failed", None, "unknown", "unknown username")
    assert typed not in str(e)


def test_users(two):
    a, _ = two
    c = client("auda-logistics_admin")
    new = {"username": "auda-new", "name": "New Person", "role": "employee"}
    _, e = did(a, lambda: c.post("/api/users", json=new), "user.create", status=201)
    assert (e["username"], e["target"], e["details"]) == ("auda-logistics_admin", "auda-new", "role: dispatcher")
    _, e = did(a, lambda: c.post("/api/users/auda-new/trucks", json={"vehicle_ids": ["LV-T02"]}), "user.trucks")
    assert e["details"] == "trucks: nothing -> LV-T02"
    _, e = did(a, lambda: c.post("/api/users/auda-new", json={"role": "driver", "vehicle_id": "LV-T02"}), "user.change")
    assert e["details"] == "role: dispatcher -> driver; vehicle_id: nothing -> LV-T02"
    did(a, lambda: c.post("/api/users/auda-new", json={"role": "driver"}))      # nothing changed
    did(a, lambda: c.post("/api/users/auda-new/disable"), "user.disable")
    did(a, lambda: c.post("/api/users/auda-new/disable"))
    did(a, lambda: c.post("/api/users/auda-new/enable"), "user.enable")
    did(a, lambda: c.post("/api/users/auda-new/reset-password"), "user.temporary_password")
    did(a, lambda: c.post("/api/users", json=new), status=409)


def test_settings_and_prices(two):
    a, _ = two
    c = client("auda-logistics_admin")

    def save(**body):
        return lambda: c.post("/api/settings", json=body)
    _, e = did(a, save(approval_limit_eur=450), "settings.change")
    assert (e["target"], e["details"], e["money"]) == ("approval_limit_eur", "EUR 300 -> EUR 450", False)
    did(a, save(approval_limit_eur=450))
    _, e = did(a, save(pricing_margin_pct=17.5), "money.rates")
    assert e["money"] and e["target"] == "pricing_margin_pct" and e["details"].endswith("-> 17.5")
    _, e = did(a, save(ask_first=["reroute"]), "settings.change")
    assert e["details"] == "nothing -> reroute"
    _, both = did(a, save(telegram_on=False, location_days=30), "settings.change", "settings.change")
    assert {x["target"] for x in both} == {"telegram_on", "location_days"}
    did(a, save(approval_limit_eur=-1), status=422)


def test_orders_prices_invoices_and_downloads(two):
    a, _ = two
    c = client("auda-logistics_admin")
    c.post("/api/settings", json=DETAILS)
    order = {"pickup": "OGRE", "dropoff": "CESIS", "weight": 500, "customer": "Private Person"}
    r, e = did(a, lambda: c.post("/api/orders", json=order), "order.create")
    assert e["target"] == r.json()["job"]["id"] and "Private Person" not in str(e) and "500 kg" in e["details"]
    r, new = did(a, lambda: c.post("/api/orders", json=order | {"price_eur": 777}), "order.create", "money.price")
    assert "777" not in str(new[0]) and new[1]["money"] and new[1]["details"] == "EUR 777"
    jid = r.json()["job"]["id"]
    r, e = did(a, lambda: c.post(f"/api/orders/{jid}/assign", json={}), "order.assign")
    assert e["target"] == jid and r.json()["vehicle"] in e["details"]
    did(a, lambda: c.post(f"/api/orders/{jid}/assign", json={}), status=409)
    with a.world.lock:
        a.world.jobs[jid].update(status="delivered", delivered_at=a.world.sim)
    r, e = did(a, lambda: c.post("/api/invoices", json={"order_id": jid}), "money.invoice")
    number = r.json()["invoice"]["number"]
    assert e["target"] == number and e["money"] and jid in e["details"] and "EUR" in e["details"]
    did(a, lambda: c.post("/api/invoices", json={"order_id": jid}))             # the same invoice again
    for path in (f"/api/invoices/{number}.pdf", f"/api/invoices/{number}.html?download=1", f"/api/invoices/{number}.html"):
        assert did(a, lambda: c.get(path), "export.invoice")[1]["target"] == number
    did(a, lambda: c.get("/api/report/savings.csv"), "export.savings")
    _, e = did(a, lambda: c.get("/api/audit.csv?kind=money"), "export.audit")
    assert e["details"] == "kind: money"
    did(a, lambda: c.post("/api/demo/sample"), "order.sample_add")
    did(a, lambda: c.post("/api/demo/sample"))
    did(a, lambda: c.post("/api/demo/sample/remove"), "order.sample_remove")


def test_a_drivers_steps_on_an_order(two):
    a, _ = two
    with a.world.lock:
        job = a.world.new_job(pickup="OGRE", dropoff="CESIS", weight=500)
        a.world.assign("LV-T01", job["id"])
        a.world.vehicles["LV-T01"]["status"] = "loading"
    c = client("auda-driver")
    _, e = did(a, lambda: c.post("/api/driver/action", json={"action": "loaded"}), "order.loaded")
    assert (e["username"], e["target"], e["details"]) == ("auda-driver", job["id"], "LV-T01")


def test_approvals_undo_redo_and_what_the_ai_did(two):
    a, _ = two
    c, w = client("auda-logistics_admin"), a.world
    for aid in ("A1", "A2"):
        w.approvals[aid] = {"id": aid, "event": "x", "title": "Send LV-T01 for service?", "summary": "", "state": "pending",
                            "options": [{"id": "later", "label": "Not now"}], "recommended": "later", "created": "", "notes": {},
                            "apply": task("apply_service", vid="LV-T01"), "fallback": "later", "cost_eur": 0, "kind": "service_trip"}
    _, e = did(a, lambda: c.post("/api/approvals/A1", json={}), "approval.approved")
    assert (e["username"], e["target"]) == ("auda-logistics_admin", "A1")
    did(a, lambda: c.post("/api/approvals/A2", json={"approve": False}), "approval.rejected")
    did(a, lambda: c.post("/api/approvals/A2", json={}))                        # decided already
    a.save()
    last = newest(a)
    aid = w.record_action("Dispatch Agent", "J1 to LV-T01", ["LV-T01"], undo=task("undo_service_trip", vid="LV-T01"),
                          redo=task("redo_service_trip", vid="LV-T01"), kind="service_trip")
    a.save()
    ai = [e for e in a.store.audit(a.id, kind="ai") if e["id"] > last]
    assert [(e["action"], e["target"], e["username"], e["role"]) for e in ai] == [("ai.service_trip", aid, None, "ai")]
    with w.lock:
        w.vehicles["LV-T01"].update(status="to_depot", service_pending=True, job_id=None)
    r = c.post(f"/api/actions/{aid}/undo", json={"reason": "Anna is ill", "ask_first": True})
    assert r.status_code == 200, r.text
    new = since(a, ai[0]["id"])
    assert {e["action"] for e in new} == {"approval.undo", "settings.change"} and len(new) == 2 and "ill" not in str(new)
    did(a, lambda: c.post(f"/api/actions/{aid}/redo"), "approval.redo")


def test_imports(two):
    a, _ = two
    c, day = client("auda-logistics_admin"), (datetime.now(UTC) - timedelta(days=2)).date().isoformat()

    def send(path, kind, content):
        return lambda: c.post(path, json={"kind": kind, "filename": f"{kind}.csv", "content_b64": b64(content)})
    depot, km = "name,lat,lon\nNew yard,56.9,24.2\n", f"vehicle,date,odometer_km\nLV-T01,{day},900\n"
    did(a, send("/api/setup/preview", "depots", depot))
    _, e = did(a, send("/api/setup/import", "depots", depot), "import.depots")
    assert (e["target"], e["details"]) == ("depots.csv", "1 new, 0 updated")
    r, e = did(a, send("/api/fuel/import", "mileage", km), "import.mileage")
    assert (e["target"], e["details"]) == ("mileage.csv", "1 row")
    did(a, send("/api/fuel/import", "mileage", km), status=409)
    did(a, lambda: c.post(f"/api/fuel/imports/{r.json()['import']['id']}/undo"), "import.undo")
    did(a, lambda: c.post(f"/api/fuel/imports/{r.json()['import']['id']}/undo"), status=404)


def test_telegram(two, monkeypatch):
    a, b = two
    for t in (a, b):
        t.bot = telegram_bot.Bot(t.world, t.store, telegram_bot.FakeTransport(), users=t.store.company_user)
    monkeypatch.setattr(telegram_bot, "CODES", auth.LoginLimiter(max_fails=6, window_s=900))
    c, who, ids = client("auda-logistics_admin"), {"username": "auda-driver"}, iter(range(1, 99))

    def start(code):
        return telegram_bot.route({a.id: a.bot, b.id: b.bot}, {"update_id": next(ids), "message": {
            "message_id": 1, "chat": {"id": 555, "type": "private"}, "from": {"id": 555}, "text": f"/start {code}"}})
    r, e = did(a, lambda: c.post("/api/telegram/link-code", json=who), "telegram.code")
    assert e["target"] == "auda-driver" and r.json()["code"] not in str(e)
    last = newest(a)
    start(r.json()["code"])
    new = since(a, last)
    assert [(e["action"], e["username"]) for e in new] == [("telegram.connect", "auda-driver")] and "555" not in str(new)
    did(a, lambda: c.post("/api/telegram/disconnect", json=who), "telegram.disconnect")
    did(a, lambda: c.post("/api/telegram/disconnect", json=who))
    start(a.bot.make_code("auda-driver"))
    last = newest(a)
    start(b.bot.make_code("audb-driver"))                                       # the phone moves to the other company
    assert [e["action"] for e in since(a, last)] == ["telegram.disconnect"]
    assert [e["action"] for e in since(b, last)] == ["telegram.connect"]


def test_trackers(monkeypatch):
    monkeypatch.setenv("TRACKER_KEY_SECRET", SEAL)
    t = make("audl", "live")
    try:
        m = Mapon(lambda: datetime.now(UTC))
        m.units, t.tracking.transport = {"7": (0, 56.95, 24.1, {})}, m.transport
        c = client("audl-logistics_admin")

        def post(path, **body):
            return lambda: c.post(f"/api/trackers/{path}", json=body)
        did(t, post("mapon", key="WRONG-" + KEY), status=422)
        _, e = did(t, post("mapon", key=KEY), "tracker.connect")
        assert KEY not in str(e) and e["target"] == "Mapon"
        did(t, post("mapon/units", units={"7": "NOPE"}), status=422)
        assert did(t, post("mapon/units", units={"7": "LV-T01"}), "tracker.match")[1]["details"] == "LV-T01"
        did(t, post("mapon/disconnect"), "tracker.disconnect")
        _, e = did(t, post("teltonika", imei=IMEI, vehicle_id="LV-T01"), "tracker.device_add")
        assert e["target"] == "LV-T01" and IMEI not in str(e)
        did(t, post("teltonika", imei=IMEI, vehicle_id="LV-T01"), status=422)
        assert did(t, post(f"teltonika/{IMEI}/remove"), "tracker.device_remove")[1]["target"] == "LV-T01"
        did(t, post(f"teltonika/{IMEI}/remove"), status=422)
    finally:
        remove(t)


def test_what_support_does_is_in_the_companys_log():
    s = staff()
    cid = s.post("/api/companies", json={"name": "Audit New Firm", "mode": "simulation"}).json()["company"]["id"]
    t = tenants.get(cid)
    try:
        assert [(e["action"], e["role"]) for e in t.store.audit(cid)] == [("company.create", "superadmin")]
        did(t, lambda: s.post(f"/api/companies/{cid}/view"), "company.view")
        r, e = did(t, lambda: s.post(f"/api/companies/{cid}/admin", json={"username": "audn-boss", "name": "Boss"}), "user.create", status=201)
        assert e["username"] == "super" and e["target"] == "audn-boss"
        r, e = did(t, lambda: s.post(f"/api/companies/{cid}/admin", json={"username": "audn-boss"}), "user.temporary_password")
        t.store.set_password("audn-boss", auth.hash_password(PASSWORD))
        seen = client("audn-boss").get("/api/audit?person=@staff").json()["entries"]
        assert len(seen) == 4 and {(e["username"], e["ip"], e["role"]) for e in seen} == {(None, None, "superadmin")}
        assert client("audn-boss").get("/api/audit?person=super").json()["entries"] == [], "which person it was stays out"
    finally:
        remove(t)


# ---------------- nothing secret, nothing half done ----------------
def test_no_secret_is_ever_in_an_entry(two):
    a, _ = two
    c = client("auda-logistics_admin")
    token = c.cookies.get(auth.COOKIE)
    pw = c.post("/api/users", json={"username": "auda-s", "name": "S", "role": "employee"}).json()["temporary_password"]
    pw2 = c.post("/api/users/auda-s/reset-password").json()["temporary_password"]
    u, own = client("auda-s", pw2), "my-own-" + "words-99"
    u.post("/api/auth/password", json={"current_password": "wrong-" + pw, "new_password": own})
    assert u.post("/api/auth/password", json={"current_password": pw2, "new_password": own}).status_code == 200
    TestClient(app).post("/api/auth/login", json={"username": "auda-s", "password": "typed-" + pw})
    c.post("/api/auth/logout-all")
    said = str(a.store.audit(a.id, limit=1000)) + str(a.store.audit(None, limit=1000))
    assert "user.own_password" in said and "login.out_everywhere" in said
    for secret in (pw, pw2, own, PASSWORD, token, u.cookies.get(auth.COOKIE), a.store.get_user("auda-s")["password_hash"], "pbkdf2"):
        assert secret and secret not in said


def test_a_setting_that_sounds_secret_never_shows_its_value():
    e = audit.setting({"username": "x", "role": "logistics_admin"}, "some_api_key", "abc-value")("old-value")
    assert e["details"] == "changed"


def test_a_change_that_is_rolled_back_leaves_no_entry(two, monkeypatch):
    a, _ = two
    boss, n = {"username": "auda-logistics_admin", "role": "logistics_admin"}, len(a.store.audit(a.id, limit=1000))
    with pytest.raises(ValueError):                                             # the last admin
        a.store.change_user("auda-logistics_admin", audit.note(boss, "user.disable"), status="disabled")
    assert not a.store.set_password("auda-driver", "h", instead_of="another hash", note=audit.note(boss, "user.temporary_password"))
    assert not a.store.add_user("auda-driver", "X", "driver", "h", note=audit.note(boss, "user.create"))

    def broken(seq):
        raise RuntimeError("no invoice")
    with pytest.raises(RuntimeError):
        a.store.create_invoice("J1", a.id, broken, note=lambda x: audit.note(boss, "money.invoice"))
    assert len(a.store.audit(a.id, limit=1000)) == n


def test_the_running_day_and_its_entries_are_saved_together_or_not_at_all(tmp_path, monkeypatch):
    st, w = Store(f"sqlite:///{tmp_path / 'a.db'}"), World(seed=7)
    user = {"username": "eva", "role": "employee"}
    jid = w.create_order("OGRE", "CESIS", 500, user=user)["job"]["id"]
    real = Store._note

    def fails(self, s, entry):
        real(self, s, entry)
        s.flush()
        raise OSError("the disk is full")
    monkeypatch.setattr(Store, "_note", fails)
    with pytest.raises(OSError):
        st.sync(w)
    monkeypatch.setattr(Store, "_note", real)
    assert st.get_order(jid) is None and st.audit(st.company) == [], "neither the order nor its entry"
    st.sync(w)                                                                  # the next save tries both again
    st.sync(w)
    assert st.get_order(jid) and [e["action"] for e in st.audit(st.company)] == ["order.create"]


def test_a_download_that_cannot_be_logged_is_refused(two, monkeypatch):
    c = client("auda-logistics_admin")

    def broken(*a):
        raise OSError("database away")
    monkeypatch.setattr(two[0].store, "add_audit", broken)
    r = TestClient(app, raise_server_exceptions=False, cookies=c.cookies).get("/api/report/savings.csv")
    assert r.status_code == 500 and set(r.json()) == {"ok", "id", "error"} and "Content-Disposition" not in r.headers
    assert "database away" not in r.text


# ---------------- who may read what ----------------
def test_an_admin_never_sees_another_company(two):
    a, b = two
    client("audb-employee")
    assert b.store.audit(b.id)
    c = client("auda-logistics_admin")
    d = c.get("/api/audit").json()
    assert d["company"] == a.id and d["entries"] and {e["company"] for e in d["entries"]} == {a.id}
    assert {p["username"] for p in d["people"]} == {f"auda-{r}" for r in ROLES}
    for path in ("/api/audit", "/api/audit.csv"):
        for other in (b.id, "default", "@fleetmind"):
            r = c.get(f"{path}?company={other}")
            assert r.status_code == 403 and "audb" not in r.text
    assert c.get("/api/audit?person=audb-employee").json()["entries"] == []
    assert "audb" not in c.get("/api/audit.csv").text


@pytest.mark.parametrize("role", ["employee", "driver", "guest", None])
def test_nobody_else_reads_it(two, role):
    c = TestClient(app) if role in ("guest", None) else client(f"auda-{role}")
    if role == "guest":
        c.post("/api/auth/guest")
    for path in ("/api/audit", "/api/audit.csv"):
        r = c.get(path)
        assert r.status_code == (403 if role else 401) and "entries" not in r.text


def test_nobody_can_change_it(two):
    for c in (client("auda-logistics_admin"), staff()):
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            assert c.request(method, "/api/audit").status_code == 403


def test_the_super_admin_sees_no_money(two):
    a, _ = two
    c = client("auda-logistics_admin")
    c.post("/api/settings", json={"pricing_diesel_eur_l": 1.987, "approval_limit_eur": 456})
    c.post("/api/orders", json={"pickup": "OGRE", "dropoff": "CESIS", "weight": 500, "price_eur": 7654})
    a.world.record_action("Fuel & Cost Agent", "Saved EUR 43.21 on fuel", [], kind="reroute")
    a.save()
    mine, s = c.get("/api/audit").text, staff()
    assert all(x in mine for x in ("1.987", "EUR 7654", "43.21"))
    d = s.get(f"/api/audit?company={a.id}").json()
    assert {"money.rates", "money.price", "ai.reroute"} <= {e["action"] for e in d["entries"]}, "that it happened isn't hidden"
    assert all(e["details"] == auth.HIDDEN for e in d["entries"] if e["money"])
    rows = csv.reader(io.StringIO(s.get(f"/api/audit.csv?company={a.id}").text))
    for out in (str([e["details"] for e in d["entries"]]), str([r[6] for r in rows])):
        assert not any(x in out for x in ("1.987", "7654", "43.21", "456"))
    assert did(a, lambda: s.get(f"/api/audit.csv?company={a.id}"), "export.audit")[1]["username"] == "super"
    assert s.get("/api/audit?company=nope").status_code == 404
    own = s.get("/api/audit").json()
    assert own["company"] is None and own["entries"] and all(e["role"] == "superadmin" or e["company"] == "@fleetmind" for e in own["entries"])


def test_filters_and_pages(two):
    a, _ = two
    boss, day = {"username": "auda-logistics_admin", "role": "logistics_admin"}, 86400
    base = datetime(2026, 7, 10, 12, tzinfo=audit.RIGA).timestamp()
    a.store.add_audit(*[audit.note(boss, "settings.change", f"n{i}") | {"at": base + i * day} for i in range(5)])
    c = client("auda-logistics_admin")

    def targets(query):
        return [e["target"] for e in c.get(f"/api/audit?{query}").json()["entries"]]
    assert targets("start=2026-07-11&end=2026-07-12") == ["n2", "n1"]
    assert targets("kind=settings&person=auda-logistics_admin") == ["n4", "n3", "n2", "n1", "n0"]
    assert targets("kind=money") == targets("kind=settings&person=auda-employee") == targets("person=@ai") == []
    seen, before = [], ""
    while True:
        d = c.get(f"/api/audit?kind=settings&limit=2{before}").json()
        seen += [e["target"] for e in d["entries"]]
        if not d["next"]:
            break
        before = f"&before={d['next']}"
    assert seen == ["n4", "n3", "n2", "n1", "n0"]
    for bad in ("kind=x", "start=yesterday", "end=9999-12-31", "before=0", "before=99999999999999999999", "limit=x"):
        assert c.get(f"/api/audit?{bad}").status_code == 422, bad
    assert c.get("/api/audit?person=%00").status_code == 200


def test_the_table_on_both_databases(url):  # noqa: F811
    st, eva = Store(url), {"username": "eva", "role": "employee"}
    st.add_audit(audit.note(eva, "import.fuel", "t" * 999, "d" * 9999) | {"at": 100.0}, audit.note(audit.AI, "ai.assign") | {"at": 200.0},
                 audit.login(None, "login.failed", "1.2.3.4") | {"at": 300.0})
    st.set_setting("approval_limit_eur", 5, note=audit.setting(eva, "approval_limit_eur", 5, 300))
    assert st.add_device(IMEI, "V1", note=audit.note(eva, "tracker.device_add")) and not st.add_device(IMEI, "V2", note=audit.note(eva, "tracker.device_add"))

    def found(company=st.company, **filters):
        return [e["action"] for e in st.audit(company, **filters)]
    assert found() == ["tracker.device_add", "settings.change", "ai.assign", "import.fuel"]
    assert found(role="ai") == found(since=150, until=250) == ["ai.assign"] and found(username="eva", kind="import") == ["import.fuel"]
    assert found(None) == ["login.failed"] and found(before=st.audit(st.company, role="ai")[0]["id"]) == ["import.fuel"]


def test_the_csv_file_is_safe_to_open(two):
    a, _ = two
    a.store.add_audit(audit.note({"username": "auda-employee", "role": "employee"}, "import.fuel", "=HYPERLINK(1)", "+cmd|' /C calc'!A0"))
    r = client("auda-logistics_admin").get("/api/audit.csv?kind=import")
    assert r.headers["cache-control"] == "no-store" and "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.text.lstrip("\ufeff"))))
    assert len(rows) == 2 and rows[1][5].startswith("'=") and rows[1][6].startswith("'+") and rows[1][1] == a.id


def test_every_action_is_of_a_known_kind():
    import re
    from pathlib import Path
    found = set()
    for f in Path(audit.__file__).parent.glob("*.py"):
        found |= set(re.findall(r"""audit(?:\.note|\.login)?\([^\n]*?"([a-z]+\.[a-z_]+)\"""", f.read_text(encoding="utf-8")))
    assert len(found) > 20 and {x.split(".")[0] for x in found} <= set(audit.KINDS) and max(map(len, found)) <= 40
