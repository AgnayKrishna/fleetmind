"""User management: the company admin creates, edits, disables and resets accounts; a temporary password must be changed at
the first sign-in; FleetMind staff can only create a company's first admin or reset an admin who is locked out."""
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import app as app_module, auth, telegram_bot
from backend.app import app, tenants
from backend.db import Store

OWN = "my-own-" + "words-42"
ADMIN_PW = "boss-pass-" + "word-1"


@pytest.fixture(scope="module")
def firm():
    t = tenants.create("Users Test", "simulation")
    with t.world.lock:
        t.world.paused = True
    t.store.seed_users([{"username": f"ut-{n}", "name": n.title(), "role": "logistics_admin", "password": ADMIN_PW}
                        for n in ("boss", "second")], auth.hash_password)
    yield t
    tenants._t.pop(t.id)


def attempt(username, password, c=None):
    return (c or TestClient(app)).post("/api/auth/login", json={"username": username, "password": password})


def client(username, password=ADMIN_PW):
    c = TestClient(app)
    r = attempt(username, password, c)
    assert r.status_code == 200, r.text
    return c


@pytest.fixture
def boss(firm):
    return client("ut-boss")


def change(c, old, new):
    return c.post("/api/auth/password", json={"current_password": old, "new_password": new})


def new_user(boss, username, role="employee", vehicle=None, own=True):
    """(client signed in as the new user, their password)."""
    r = boss.post("/api/users", json={"username": username, "name": f"Person {username}", "role": role, "vehicle_id": vehicle})
    assert r.status_code == 201, r.text
    pw = r.json()["temporary_password"]
    c = client(username, pw)
    if own:
        assert change(c, pw, OWN).status_code == 200
    return c, OWN if own else pw


def row(boss, username):
    return next(u for u in boss.get("/api/users").json()["users"] if u["username"] == username)


# ---------- create ----------
def test_create_and_list(boss):
    r = boss.post("/api/users", json={"username": " Anna.Ozola@Example.LV ", "name": "  Anna   Ozola ", "role": "employee"})
    assert r.status_code == 201 and r.headers["cache-control"] == "no-store"
    assert r.json()["user"] | {"company": ""} == {"username": "anna.ozola@example.lv", "name": "Anna Ozola", "role": "employee",
                                                  "vehicle_id": None, "company": "", "status": "active", "temporary": True, "trucks": []}
    assert attempt("ANNA.ozola@example.lv", r.json()["temporary_password"]).status_code == 200
    assert "temporary_password" not in boss.get("/api/users").text and "hash" not in boss.get("/api/users").text


@pytest.mark.parametrize("body", [
    {"username": "ab"}, {"username": "a" * 65}, {"username": "has space"}, {"username": "name/x"}, {"username": "...."},
    {"username": "jānis"}, {"username": "a@b@c"}, {"name": "  "}, {"role": "superadmin"}, {"role": "guest"}, {"role": "x"},
    {"role": "driver"}, {"role": "driver", "vehicle_id": "LV-NOPE"}])
def test_bad_accounts_are_refused(boss, body):
    r = boss.post("/api/users", json={"username": "ut-fine", "name": "Fine", "role": "employee"} | body)
    assert r.status_code == 422 and r.json()["error"]


def test_a_taken_username_does_not_say_where(boss):
    answers = [boss.post("/api/users", json={"username": u, "name": "X", "role": "employee"})
               for u in ("ut-second", "ADMIN", "super", "guest")]                # own company, the demo, staff, reserved
    assert {r.status_code for r in answers} == {409} and len({r.text for r in answers}) == 1


def test_temporary_passwords():
    made = {auth.temporary_password() for _ in range(200)}
    assert len(made) == 200 and all(len(p) == 14 and not set("ilo01") & set(p) for p in made)


def test_the_temporary_password_is_shown_once_and_kept_nowhere(firm, boss, tmp_path, caplog, capfd):
    caplog.set_level("DEBUG")
    made = boss.post("/api/users", json={"username": "ut-secret", "name": "Secret", "role": "employee"}).json()["temporary_password"]
    reset = boss.post("/api/users/ut-secret/reset-password").json()["temporary_password"]
    assert made != reset and attempt("ut-secret", made).status_code == 401
    firm.store.sync(firm.world)
    src, dst = sqlite3.connect(firm.store.engine.url.database), sqlite3.connect(tmp_path / "copy.db")
    src.backup(dst)
    src.close()
    dst.close()
    out = capfd.readouterr()
    everything = (tmp_path / "copy.db").read_bytes().decode("latin-1") + str(list(firm.world.log)) + caplog.text + out.out + out.err
    assert "set a temporary password for Secret" in everything                  # it is logged that it happened
    assert made not in everything and reset not in everything


# ---------- forced change ----------
def test_a_temporary_password_only_opens_the_change_screen(boss):
    c, pw = new_user(boss, "ut-fresh", "driver", "LV-T01", own=False)
    assert c.get("/api/auth/me").json()["user"]["must_change_password"] is True
    for m, p in (("GET", "/api/driver/me"), ("GET", "/api/state"), ("POST", "/api/driver/action"), ("POST", "/api/users")):
        r = c.request(m, p, json={"action": "break"})
        assert r.status_code == 403 and r.json()["code"] == "password_change_required", p
    for new, why in (("short", "at least 10"), ("x" * 201, "at most"), (pw, "different"), ("UT-FRESH", "at least 10")):
        r = change(c, pw, new)
        assert r.status_code == 422 and why in r.json()["error"]
    r = change(c, pw, OWN)
    assert r.status_code == 200 and "must_change_password" not in r.json()["user"]
    assert c.get("/api/driver/me").json()["vehicle"]["id"] == "LV-T01"
    assert row(boss, "ut-fresh")["temporary"] is False
    assert attempt("ut-fresh", pw).status_code == 401


def test_every_route_is_closed_until_the_change(boss):
    c, _ = new_user(boss, "ut-closed", own=False)
    for m, rule, roles in auth.PERMISSIONS:
        path = {r"/api/history/[^/]+": "/api/history/orders"}.get(rule, rule.split("(?")[0].replace("[^/]+", "x").replace("[0-9a-f]+", "a"))
        if roles is auth.OPEN or rule in ("/api/auth/me", "/api/auth/password") or not auth.rule_for(m, path)[0]:
            continue
        r = c.request(m, path, json={})
        assert r.status_code == 403 and r.json().get("code") == "password_change_required", f"{m} {path}"
    assert c.post("/api/auth/logout").status_code == 200


def test_leaving_with_a_temporary_password(boss):
    c, pw = new_user(boss, "ut-leaver", own=False)
    assert c.post("/api/auth/logout-all").status_code == 200 and c.get("/api/auth/me").status_code == 401
    assert attempt("ut-leaver", pw).status_code == 200, "it keeps working until it is changed"


def test_change_password_keeps_you_and_ends_the_rest(boss):
    here, _ = new_user(boss, "ut-changer")
    phone = client("ut-changer", OWN)
    old_cookie = here.cookies[auth.COOKIE]
    r = change(here, OWN, OWN + "!")
    assert r.status_code == 200 and here.cookies[auth.COOKIE] == r.json()["token"] != old_cookie
    assert here.get("/api/state").status_code == 200 and phone.get("/api/state").status_code == 401
    assert TestClient(app).get("/api/auth/me", headers={"Authorization": f"Bearer {old_cookie}"}).status_code == 401
    assert change(here, OWN + "!", "ut-changer").status_code == 422, "not the username"
    guest = TestClient(app)
    guest.post("/api/auth/guest")
    assert change(guest, "x", OWN).status_code == 403 and change(TestClient(app), "x", OWN).status_code == 401


def test_wrong_current_passwords_count_for_the_limiter(boss, monkeypatch):
    c, _ = new_user(boss, "ut-guesser")
    monkeypatch.setattr(app_module, "login_limiter", auth.LoginLimiter(max_fails=3, window_s=60))
    for _ in range(3):
        assert change(c, "wrong", "long-enough-1").status_code == 403
    assert change(c, OWN, "long-enough-1").status_code == 429 and attempt("ut-guesser", OWN).status_code == 429


def test_a_reset_during_a_change_wins(boss, firm, monkeypatch):
    c, _ = new_user(boss, "ut-race")
    verify = auth.verify_password

    def slow(pw, stored):
        ok = verify(pw, stored)
        firm.store.set_password("ut-race", "reset-hash", temporary=True)
        return ok

    monkeypatch.setattr(auth, "verify_password", slow)
    assert change(c, OWN, "long-enough-1").status_code == 401
    assert firm.store.get_user("ut-race")["password_hash"] == "reset-hash"
    assert attempt("ut-race", OWN).status_code == 401


# ---------- disable ----------
def test_disable_while_signed_in(boss):
    c, pw = new_user(boss, "ut-off")
    phone = client("ut-off", pw)
    assert c.get("/api/state").status_code == phone.get("/api/state").status_code == 200
    assert boss.post("/api/users/ut-off/disable").json()["user"]["status"] == "disabled"
    assert c.get("/api/state").status_code == phone.get("/api/state").status_code == 401
    off, wrong = attempt("ut-off", pw), attempt("ut-off", "wrong")
    assert (off.status_code, off.text) == (wrong.status_code, wrong.text) == (401, attempt("nobody-here", "x").text)
    assert boss.post("/api/users/ut-off/enable").json()["user"]["status"] == "active"
    assert c.get("/api/state").status_code == 401, "an old session never comes back"
    assert attempt("ut-off", pw).status_code == 200


def test_sessions_refuse_a_disabled_account_by_themselves(tmp_path):
    st = Store(f"sqlite:///{tmp_path / 'fm.db'}")
    st.seed_users(auth.DEMO_USERS, lambda pw: "h")
    sessions, before = auth.Sessions(st), st.get_user("employee")
    token = sessions.create(before | {"company": "default"})
    with st.engine.begin() as con:                          # as another server process would do it, sessions left behind
        con.exec_driver_sql("UPDATE users SET status = 'disabled' WHERE username = 'employee'")
    st.logins_changed()
    assert sessions.get(token) is None
    assert sessions.create(before | {"company": "default"}) is None, "a sign-in that was checked just before"
    st.change_user("employee", status="active")
    st.set_password("employee", "h2")
    assert sessions.create(before | {"company": "default"}) is None, "checked against the old password"
    assert sessions.get(token) is None


# ---------- guard rails ----------
def test_an_admin_cannot_lock_themself_out(boss):
    for path, body in (("/disable", None), ("", {"role": "employee"}), ("/reset-password", None)):
        assert boss.post(f"/api/users/ut-boss{path}", json=body).status_code == 409, path
    assert boss.post("/api/users/ut-boss", json={"name": "Boss", "role": "logistics_admin"}).status_code == 200


def test_the_last_active_admin_stays(boss, firm):
    assert boss.post("/api/users/ut-second/disable").status_code == 200
    for fields in ({"status": "disabled"}, {"role": "employee"}):
        with pytest.raises(ValueError, match="at least one active admin"):
            firm.store.change_user("ut-boss", **fields)
    assert (row(boss, "ut-boss")["role"], row(boss, "ut-boss")["status"]) == ("logistics_admin", "active")
    assert firm.admin_name() == "Boss"
    assert boss.post("/api/users/ut-second/enable").status_code == 200
    assert boss.post("/api/users/ut-second", json={"role": "employee"}).status_code == 200
    assert boss.post("/api/users/ut-second", json={"role": "logistics_admin"}).status_code == 200


def test_two_admins_who_demote_each_other_at_once(boss, firm, monkeypatch):
    """The second one was checked while still an admin: the database has the last word."""
    look = firm.store.company_user

    def slow(username):
        u = look(username)
        if u and u["username"] == "ut-second" and u["role"] == "logistics_admin":
            monkeypatch.setattr(firm.store, "company_user", look)
            firm.store.change_user("ut-boss", role="employee")
        return u

    monkeypatch.setattr(firm.store, "company_user", slow)
    try:
        assert boss.post("/api/users/ut-second", json={"role": "employee"}).status_code == 409
    finally:
        firm.store.change_user("ut-boss", role="logistics_admin")


def test_a_new_role_takes_the_old_things_away(boss, firm):
    c, _ = new_user(boss, "ut-mover")
    boss.post("/api/users/ut-mover/trucks", json={"vehicle_ids": ["LV-T01", "LV-T02"]})
    assert boss.post("/api/users/ut-mover", json={"name": "Renamed"}).json()["user"]["trucks"] == ["LV-T01", "LV-T02"]
    for bad in ({"role": "superadmin"}, {"role": "guest"}, {"role": "driver"}, {"role": "driver", "vehicle_id": "X"}):
        assert boss.post("/api/users/ut-mover", json=bad).status_code == 422
    assert boss.post("/api/users/ut-mover", json={"role": "driver", "vehicle_id": "LV-T02"}).json()["user"]["vehicle_id"] == "LV-T02"
    assert firm.store.trucks_for("ut-mover") == []
    assert c.get("/api/state").status_code == 403 and c.get("/api/driver/me").json()["vehicle"]["id"] == "LV-T02"   # at once
    assert boss.post("/api/users/ut-mover", json={"vehicle_id": "LV-T03"}).json()["user"]["vehicle_id"] == "LV-T03"
    u = boss.post("/api/users/ut-mover", json={"role": "employee"}).json()["user"]
    assert u["vehicle_id"] is None and u["trucks"] == []


def test_a_new_dispatcher_gets_trucks_from_settings(boss):
    c, _ = new_user(boss, "ut-trucks")
    assert c.get("/api/state").json()["me"]["trucks"] == [] and row(boss, "ut-trucks")["trucks"] == []
    assert c.post("/api/vehicles/LV-T02/energy_stop", json={}).status_code == 403
    assert boss.post("/api/users/ut-trucks/trucks", json={"vehicle_ids": ["LV-T02", "LV-T01"]}).json()["trucks"] == ["LV-T01", "LV-T02"]
    s = c.get("/api/state").json()
    assert s["me"]["trucks"] == ["LV-T01", "LV-T02"] == sorted(v["id"] for v in s["vehicles"] if v["mine"])
    assert c.post("/api/vehicles/LV-T02/energy_stop", json={}).status_code != 403
    assert c.post("/api/users/ut-trucks/trucks", json={"vehicle_ids": ["LV-T03"]}).status_code == 403, "not by themselves"
    src = (Path(__file__).resolve().parent.parent / "frontend/src/components/Users.tsx").read_text(encoding="utf-8")
    assert "/trucks`, { vehicle_ids:" in src and "<TruckPicker" in src, "no screen assigns trucks"


def test_two_drivers_can_share_a_vehicle(boss):
    a, _ = new_user(boss, "ut-day", "driver", "LV-V01")
    b, _ = new_user(boss, "ut-night", "driver", "LV-V01")
    assert a.get("/api/driver/me").json()["vehicle"]["id"] == b.get("/api/driver/me").json()["vehicle"]["id"] == "LV-V01"


@pytest.mark.parametrize("path", ["", "/disable", "/enable", "/reset-password"])
def test_users_of_others_look_like_nobody(boss, path):
    answers = [boss.post(f"/api/users/{u}{path}", json={"name": "Mine"}) for u in ("employee", "super", "nobody-here")]
    assert {r.status_code for r in answers} == {404} and len({r.text for r in answers}) == 1


def test_only_the_company_admin_manages_users(boss):
    others = [new_user(boss, "ut-plain")[0], new_user(boss, "ut-wheel", "driver", "LV-T01")[0], client("super", "fleetmind-super")]
    for c in others:
        for path in ("/api/users", "/api/users/ut-second", "/api/users/ut-second/disable", "/api/users/ut-second/reset-password"):
            assert c.post(path, json={"username": "ut-x", "name": "X", "role": "employee"}).status_code == 403
    for c in others[:2] + [boss]:
        assert c.post("/api/companies/default/admin", json={"username": "admin"}).status_code == 403


# ---------- Telegram ----------
@pytest.mark.parametrize("change_to", ["disable", "vehicle", "role"])
def test_the_telegram_link_ends(boss, firm, change_to, monkeypatch):
    name = f"ut-tg-{change_to}"
    boss.post("/api/users", json={"username": name, "name": "Tele", "role": "driver", "vehicle_id": "LV-T01"})
    bot = telegram_bot.Bot(firm.world, firm.store, telegram_bot.FakeTransport(), users=firm.store.company_user)
    monkeypatch.setattr(firm, "bot", bot)

    def say(text):
        return bot.handle({"message": {"chat": {"id": 77}, "text": text}})

    assert "Connected" in say("/start " + bot.make_code(name)) and "LV-T01" in say("/job")
    assert boss.post(f"/api/users/{name}", json={"name": "Tele Phone"}).status_code == 200 and "LV-T01" in say("/job")
    code = bot.make_code(name)
    if change_to == "disable":
        boss.post(f"/api/users/{name}/disable")
        assert boss.post("/api/telegram/link-code", json={"username": name}).status_code == 404
        assert say("/start " + bot.make_code(name)) == telegram_bot.BAD_CODE
    else:
        boss.post(f"/api/users/{name}", json={"vehicle_id": "LV-T02"} if change_to == "vehicle" else {"role": "employee"})
    assert "77" not in bot.links() and say("/job") == telegram_bot.HELP_NEW and say(f"/start {code}") == telegram_bot.BAD_CODE


def test_a_link_ends_while_the_bot_is_off(boss, firm):
    new_user(boss, "ut-tg-off", "driver", "LV-T01")
    firm.store.set_setting("telegram_links", {"5": "ut-tg-off", "6": "ut-boss"})
    boss.post("/api/users/ut-tg-off/disable")
    assert firm.store.get_settings({"telegram_links": {}})["telegram_links"] == {"6": "ut-boss"}


# ---------- FleetMind staff: the first admin ----------
def test_a_new_company_from_creation_to_a_working_dispatcher():
    support = client("super", "fleetmind-super")
    cid = support.post("/api/companies", json={"name": "Brand New Freight", "mode": "simulation"}).json()["company"]["id"]
    url = f"/api/companies/{cid}/admin"
    t = tenants.get(cid)
    with t.world.lock:
        t.world.paused = True
    try:
        assert support.post(url, json={"username": "admin", "name": "X"}).status_code == 409          # taken elsewhere
        assert support.post(url, json={"username": "bn-boss"}).status_code == 422                     # no name
        first = support.post(url, json={"username": "bn-boss", "name": "Inga"})
        assert first.status_code == 201 and first.json()["user"]["role"] == "logistics_admin"
        assert support.post(url, json={"username": "bn-more", "name": "X"}).status_code == 409        # only the first one
        mine = next(c for c in support.get("/api/companies").json()["companies"] if c["id"] == cid)
        assert mine["users"] == 1 and mine["admins"] == [{"username": "bn-boss", "name": "Inga", "status": "active"}]
        inga = client("bn-boss", first.json()["temporary_password"])
        assert inga.get("/api/users").status_code == 403
        assert change(inga, first.json()["temporary_password"], OWN).status_code == 200
        eva, _ = new_user(inga, "bn-eva")
        r = eva.post("/api/orders", json={"pickup": "FREEPORT", "dropoff": "OGRE", "weight": 500})
        assert r.status_code == 200 and r.json()["job"]["id"] in t.world.jobs
        assert eva.get("/api/state").json()["company"]["id"] == cid

        # locked out: support resets that admin, and nobody else
        reset = support.post(url, json={"username": "BN-boss"})
        assert reset.status_code == 200 and inga.get("/api/state").status_code == 401
        assert client("bn-boss", reset.json()["temporary_password"]).get("/api/auth/me").json()["user"]["must_change_password"]
        assert support.post(url, json={"username": "bn-eva"}).status_code == 409
        assert eva.get("/api/state").status_code == 200
        assert any("FleetMind support set a temporary password for Inga" in e["text"] for e in t.world.log)
        assert support.post("/api/companies/nope/admin", json={"username": "bn-boss"}).status_code == 404
    finally:
        tenants._t.pop(cid)


def test_the_screens_are_in_both_apps():
    from tests.test_frontend import bundle
    for needle in ("Add a user", "reset-password","It is shown only now", "Create the first admin", "Choose your own password",
                   "/api/auth/password", "must_change_password"):
        assert needle in bundle()[1], needle
    for needle in ("Choose your own password", "Izvēlies savu paroli", "Придумайте свой пароль", "Mainīt paroli", "Сменить пароль"):
        assert needle in bundle("/driver.html")[1], needle


def test_the_demo_accounts_and_their_seeding(tmp_path):
    st = Store(f"sqlite:///{tmp_path / 'fm.db'}")
    app_module.seed_demo_users(st, env={})
    assert all((u["status"], u["must_change_password"]) == ("active", False) for u in st.list_users())
    st.change_user("driver", status="disabled")
    st.set_password("employee", "h", temporary=True)
    assert app_module.seed_demo_users(st, env={"FLEETMIND_PW_EMPLOYEE": OWN}) == ["employee"]
    assert st.get_user("driver")["status"] == "disabled", "a restart doesn't turn it on again"
    assert st.get_user("employee")["must_change_password"] is False, "the server's own password isn't a temporary one"
