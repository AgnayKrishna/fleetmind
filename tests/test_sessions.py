"""Sessions live in the database: a restart logs nobody out, only a hash of the token is stored, and a changed account,
a new password or "log out on all devices" takes effect at once. The session tests run on SQLite and PostgreSQL."""
import hashlib
import sqlite3
import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from backend import app as app_module, auth
from backend.app import app
from backend.db import Login, Store, User

PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}


@pytest.fixture(params=["sqlite", "postgresql"])
def url(request, tmp_path):
    if request.param == "sqlite":
        return f"sqlite:///{tmp_path / 'fm.db'}"
    return request.getfixturevalue("pg_url")


def make(url):
    st = Store(url)
    st.seed_users(auth.DEMO_USERS, lambda pw: "h")
    return st, auth.Sessions(st)


def sign_in(st, sessions, username):
    return sessions.create(st.get_user(username) | {"company": "default"})


def count(st):
    with Session(st.engine) as s:
        return s.scalar(select(func.count()).select_from(Login))


def edit_user(st, username, **fields):
    """Change the account behind the app's back, then say that logins changed (Store.change_user does both)."""
    with st.wlock, Session(st.engine) as s, s.begin():
        u = s.get(User, username)
        for k, v in fields.items():
            setattr(u, k, v)
    st.logins_changed()


# ---------- the session itself ----------
def test_a_session_survives_a_restart(url):
    st, sessions = make(url)
    driver, guest = sign_in(st, sessions, "driver"), sessions.create(auth.GUEST_USER)
    before = sessions.get(driver)
    assert before == {"username": "driver", "name": "Driver of LV-T01", "role": "driver", "vehicle_id": "LV-T01",
                      "company": "default"}
    st.engine.dispose()
    again = auth.Sessions(Store(url))
    assert again.get(driver) == before and again.get(guest) == auth.GUEST_USER
    assert again.get("made-up") is None and again.get("") is None and again.get(None) is None


def test_only_a_hash_of_the_token_is_stored(tmp_path):
    st, sessions = make(f"sqlite:///{tmp_path / 'fm.db'}")
    token = sign_in(st, sessions, "admin")
    sessions.get(token)
    src, dst = sqlite3.connect(tmp_path / "fm.db"), sqlite3.connect(tmp_path / "copy.db")
    src.backup(dst)
    src.close()
    dst.close()
    copy = (tmp_path / "copy.db").read_bytes()
    stored = hashlib.sha256(token.encode()).hexdigest()
    assert token.encode() not in copy and stored.encode() in copy
    assert sessions.get(stored) is None, "the stored hash is not a login"


def test_a_changed_or_deleted_account_takes_effect_at_once(url):
    st, sessions = make(url)
    token = sign_in(st, sessions, "driver")
    assert sessions.get(token)["role"] == "driver"
    edit_user(st, "driver", role="employee", vehicle_id=None, name="New Name", company="other")
    assert sessions.get(token) == {"username": "driver", "name": "New Name", "role": "employee", "vehicle_id": None,
                                   "company": "other"}
    with st.wlock, Session(st.engine) as s, s.begin():
        s.delete(s.get(User, "driver"))
    st.logins_changed()
    assert sessions.get(token) is None


def test_only_the_superadmin_can_look_at_another_company(url):
    st, sessions = make(url)
    boss, admin = sign_in(st, sessions, "super"), sign_in(st, sessions, "admin")
    assert sessions.get(boss)["company"] == "default"
    for t in (boss, admin):
        sessions.set_company(t, "other")
    assert sessions.get(boss)["company"] == "other" and sessions.get(admin)["company"] == "default"
    assert auth.Sessions(Store(url)).get(boss)["company"] == "other", "kept over a restart"


def test_a_session_ends_after_its_lifetime(url, monkeypatch):
    st, sessions = make(url)
    old = sign_in(st, sessions, "admin")
    assert sessions.get(old)
    now = auth.time.time()
    monkeypatch.setattr(auth.time, "time", lambda: now + 12 * 3600 - 60)
    assert sessions.get(old), "using it doesn't make it shorter"
    monkeypatch.setattr(auth.time, "time", lambda: now + 12 * 3600 + 60)
    assert sessions.get(old) is None, "and using it doesn't make it longer"
    sign_in(st, sessions, "employee")
    assert count(st) == 1, "a sign-in clears the expired ones"


# ---------- ending sessions ----------
def test_ending_sessions(url):
    st, sessions = make(url)
    a1, a2, e = sign_in(st, sessions, "admin"), sign_in(st, sessions, "admin"), sign_in(st, sessions, "employee")
    g1, g2 = sessions.create(auth.GUEST_USER), sessions.create(auth.GUEST_USER)
    everyone = (a1, a2, e, g1, g2)
    assert all(sessions.get(t) for t in everyone)                          # all of them are in the cache now
    sessions.drop(a1)
    assert [bool(sessions.get(t)) for t in everyone] == [False, True, True, True, True]
    a1 = sign_in(st, sessions, "admin")
    sessions.drop_all(a1)
    assert not sessions.get(a1) and not sessions.get(a2) and sessions.get(e)
    sessions.drop_all(g1)
    assert not sessions.get(g1) and sessions.get(g2), "a guest only ends its own session"
    sessions.drop_all("made-up")
    sessions.drop(None)
    assert sessions.get(e) and count(st) == 2


def test_a_new_password_ends_the_sessions(url):
    st, sessions = make(url)
    admin, employee = sign_in(st, sessions, "admin"), sign_in(st, sessions, "employee")
    assert sessions.get(admin) and sessions.get(employee)
    st.for_company("other").set_password("admin", "new-hash")               # any company's Store clears the same cache
    assert sessions.get(admin) is None and sessions.get(employee)


def test_a_changed_environment_password_ends_the_sessions(tmp_path):
    st = Store(f"sqlite:///{tmp_path / 'fm.db'}")
    app_module.seed_demo_users(st, env={})
    sessions = auth.Sessions(st)
    admin, employee = sign_in(st, sessions, "admin"), sign_in(st, sessions, "employee")
    app_module.seed_demo_users(st, env={})
    assert sessions.get(admin), "an ordinary restart leaves it alone"
    app_module.seed_demo_users(st, env={"FLEETMIND_PW_ADMIN": "Another-" + "Pass-1"})
    assert sessions.get(admin) is None and sessions.get(employee)


def test_a_logout_during_a_read_is_not_undone_by_the_cache(url, monkeypatch):
    """The read saw the session just before it was ended: it must not be cached as signed in."""
    st, sessions = make(url)
    token, read = sign_in(st, sessions, "admin"), st.get_login

    def slow(*a):
        row = read(*a)
        t = threading.Thread(target=st.end_sessions, args=("admin",))
        t.start()
        t.join()
        return row

    monkeypatch.setattr(st, "get_login", slow)
    sessions.get(token)
    monkeypatch.setattr(st, "get_login", read)
    assert sessions.get(token) is None


# ---------- speed ----------
def test_polling_does_not_write_and_hardly_reads(tmp_path, monkeypatch):
    st, sessions = make(f"sqlite:///{tmp_path / 'fm.db'}")
    token, seen = sign_in(st, sessions, "admin"), []
    event.listen(st.engine, "before_cursor_execute", lambda c, cur, sql, *a: seen.append(sql.split()[0]))
    for _ in range(50):
        assert sessions.get(token)
    assert seen == ["SELECT"]
    now = auth.time.time()
    monkeypatch.setattr(auth.time, "time", lambda: now + auth.SESSION_CACHE_S + 1)
    sessions.get(token)
    assert seen == ["SELECT"] * 2, "another process's logout is noticed after a few seconds"
    monkeypatch.setattr(auth.time, "time", lambda: now + auth.SESSION_SEEN_S + 60)
    monkeypatch.setattr(auth, "SESSION_SEEN_WAIT_S", 0.2)
    sessions.get(token)
    writer = sessions._seen_writer
    sessions.get(token)
    assert seen == ["SELECT"] * 3, "the request itself doesn't write"
    writer.join(10)
    assert seen == ["SELECT"] * 3 + ["UPDATE"], "last seen is written once in a while"


def test_last_seen_is_written_together_and_brings_no_ended_session_back(url, monkeypatch):
    st, sessions = make(url)
    tokens = [sign_in(st, sessions, "admin") for _ in range(5)] + [sign_in(st, sessions, "employee")]
    updates, later = [], auth.time.time() + auth.SESSION_SEEN_S + 60
    event.listen(st.engine, "before_cursor_execute", lambda c, cur, sql, *a: sql.startswith("UPDATE") and updates.append(sql))
    monkeypatch.setattr(auth.time, "time", lambda: later)
    monkeypatch.setattr(auth, "SESSION_SEEN_WAIT_S", 0.5)
    with st.wlock:                                     # someone is saving: nobody waits for that
        assert all(sessions.get(t) for t in tokens)
        writer = sessions._seen_writer
    sessions.drop_all(tokens[-1])                      # logged out everywhere before last seen is written
    assert sessions.get(tokens[-1]) is None
    writer.join(10)
    assert len(updates) == 1 and sessions.get(tokens[-1]) is None and count(st) == 5
    with Session(st.engine) as s:
        assert set(s.scalars(select(Login.seen_at))) == {later}


def test_last_seen_that_can_not_be_written_is_tried_again(tmp_path, monkeypatch):
    st, sessions = make(f"sqlite:///{tmp_path / 'fm.db'}")
    token, write, now = sign_in(st, sessions, "admin"), st.logins_seen, auth.time.time()
    monkeypatch.setattr(auth, "SESSION_SEEN_WAIT_S", 0.1)
    for wait, broken in ((60, True), (120, False)):
        monkeypatch.setattr(auth.time, "time", lambda t=now + auth.SESSION_SEEN_S + wait: t)
        monkeypatch.setattr(st, "logins_seen", (lambda *a: 1 / 0) if broken else write)
        assert sessions.get(token)
        sessions._seen_writer.join(10)
    assert st.get_login(auth._hash(token))["seen_at"] == now + auth.SESSION_SEEN_S + 120


# ---------- over HTTP ----------
def post_login(username, c=None):
    c = c or TestClient(app)
    r = c.post("/api/auth/login", json={"username": username, "password": PW[username]})
    assert r.status_code == 200
    return c, {"Authorization": f"Bearer {r.json()['token']}"}


def test_the_cookie_and_the_bearer_token_still_work_after_a_restart(tmp_path, monkeypatch):
    db = f"sqlite:///{tmp_path / 'fm.db'}"
    st, sessions = make(db)
    st.set_password("admin", app_module.store.get_user("admin")["password_hash"])      # the same account in both
    monkeypatch.setattr(app_module, "sessions", sessions)
    cookie, bearer = post_login("admin")
    monkeypatch.setattr(app_module, "sessions", auth.Sessions(Store(db)))
    assert cookie.get("/api/state").json()["user"]["username"] == "admin"
    assert TestClient(app).get("/api/auth/me", headers=bearer).json()["user"]["username"] == "admin"


def test_log_out_on_all_devices():
    here, _ = post_login("driver2")
    _, phone = post_login("driver2")
    other, _ = post_login("employee")
    fresh = TestClient(app)
    assert fresh.get("/api/auth/me", headers=phone).status_code == 200
    r = here.post("/api/auth/logout-all")
    assert r.status_code == 200 and auth.COOKIE not in here.cookies
    assert here.get("/api/auth/me").status_code == 401 and fresh.get("/api/auth/me", headers=phone).status_code == 401
    assert other.get("/api/auth/me").status_code == 200
    assert here.post("/api/auth/logout-all").status_code == 401, "you must be signed in"
    post_login("driver2", here)                                             # signing in again works


def test_a_guest_only_ends_its_own_session():
    a, b = TestClient(app), TestClient(app)
    for c in (a, b):
        c.post("/api/auth/guest")
    assert a.post("/api/auth/logout-all").status_code == 200
    assert a.get("/api/auth/me").status_code == 401 and b.get("/api/auth/me").status_code == 200


def test_both_apps_have_the_button():
    from tests.test_frontend import bundle
    assert "Log out on all devices" in bundle()[1] and "/api/auth/logout-all" in bundle()[1]
    driver = bundle("/driver.html")[1]
    for label in ("Log out on all devices", "Iziet visās ierīcēs", "Выйти на всех устройствах"):
        assert label in driver
