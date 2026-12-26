"""Error logging without personal data (backend/errorlog.py), the health check and the status page (backend/status.py)."""
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from backend import ai, ai_log, app as app_module, audit, backup, errorlog, services, status, storage
from backend.app import app, demo, tenants
from backend.db import Store

ROOT = Path(__file__).resolve().parent.parent
SECRET = "Janis Berzins +371 20000000 postgresql://fm:hunter2@db.example/x"
log = logging.getLogger("backend.test")


def signed_in(user):
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"username": user, "password": f"fleetmind-{user}"}).status_code == 200
    return c


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    """No errors, no answers kept from another test."""
    monkeypatch.setattr(errorlog, "ERRORS", errorlog.Errors())
    monkeypatch.setattr(errorlog, "_seen", {})
    for check in (app.state.database, app.state.backup):
        monkeypatch.setattr(check, "last", None)
    monkeypatch.setattr(app.state.database, "said_ok", True)


def last_line(capsys):
    return capsys.readouterr().out.strip().splitlines()[-1]


# ---------- the log ----------
def test_an_unhandled_error_says_what_kind_and_where_and_nothing_else(monkeypatch, capsys):
    def boom(*a, **kw):
        raise ValueError(SECRET)
    monkeypatch.setattr(demo.team, "chat", boom)
    c = signed_in("admin")
    capsys.readouterr()
    r = c.post("/api/chat?note=querysecret", json={"message": "bodysecret"})
    rid = r.headers["X-Request-Id"]
    assert r.status_code == 500 and re.fullmatch(r"[0-9a-f]{8}", rid) and r.json()["id"] == rid and rid in r.json()["error"]
    assert r.headers["X-Frame-Options"] == "DENY"
    out = capsys.readouterr()
    line = next(x for x in out.out.splitlines() if "a request failed" in x)
    assert "ValueError at backend/app.py:" in line and f"request {rid} POST /api/chat" in line
    shown = out.out + out.err + r.text + json.dumps(errorlog.ERRORS.view())
    for hidden in ("Janis", "20000000", "hunter2", "querysecret", "bodysecret", c.cookies["fm_token"] if "fm_token" in c.cookies else SECRET):
        assert hidden not in shown
    one = errorlog.ERRORS.view()
    assert one["total"] == 1 and one["kinds"] == [{"kind": "ValueError", "count": 1}]
    assert one["last"][0]["route"] == "POST /api/chat" and one["last"][0]["id"] == rid


def test_the_route_is_a_pattern_also_when_it_fails_before_the_route(monkeypatch, capsys):
    monkeypatch.setattr(app_module.sessions, "get", lambda token: 1 / 0)
    r = TestClient(app).get("/api/orders/SECRETORDER/photos/ab12?x=1")
    assert r.status_code == 500 and "ZeroDivisionError" not in r.text
    line = last_line(capsys)
    assert "GET /api/orders/{jid}/photos/{pid}" in line and "SECRETORDER" not in line


def test_every_answer_has_its_own_id_and_a_client_cannot_choose_it():
    c = TestClient(app)
    ids = [c.get(p, headers={"X-Request-Id": "mine"}).headers["X-Request-Id"] for p in ("/api/health", "/api/state", "/", "/nothing")]
    assert len(set(ids)) == 4 and "mine" not in ids


def test_an_error_in_the_middle_of_an_answer_is_counted_once(capsys):
    async def broken(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise ValueError(SECRET)
    from backend.web_security import Requests
    with pytest.raises(errorlog.CutOff):
        TestClient(Requests(broken)).get("/")
    try:
        raise errorlog.CutOff
    except errorlog.CutOff:
        logging.getLogger("uvicorn.error").error("Exception in ASGI application\n", exc_info=True)
    assert errorlog.ERRORS.view()["total"] == 1 and "Janis" not in capsys.readouterr().out


def test_what_a_log_line_may_say(capsys):
    def line(write):
        try:
            try:
                raise KeyError(SECRET)
            except KeyError as e:
                raise RuntimeError(SECRET) from e
        except RuntimeError as e:
            write(e)
        out = last_line(capsys)
        assert "Janis" not in out and "hunter2" not in out, out
        return out
    assert "RuntimeError from KeyError at" in line(lambda e: log.exception("saving failed"))
    assert "saving failed: RuntimeError from KeyError" in line(lambda e: log.warning("saving failed: %s", e))
    line(lambda e: logging.getLogger("asyncio").error(f"Task exception was never retrieved\nfuture: {e!r}", exc_info=e))
    line(lambda e: logging.getLogger("sqlalchemy.pool").error("bad row %s", SECRET))
    assert "203.0" not in line(lambda e: logging.getLogger("uvicorn.error").error('%s - "WebSocket %s" 403', "203.0.113.9", "/x?" + SECRET))
    line(lambda e: logging.getLogger("uvicorn.error").error(f"Traceback (most recent call last):\n{e!r}"))
    wrong = logging.LogRecord("backend.test", logging.ERROR, __file__, 1, "one arg %s", ("a", SECRET), None)
    assert "could not be written" in line(lambda e: errorlog.Lines().handle(wrong))
    log.error("one\nERROR forged line")
    assert last_line(capsys).endswith("one ERROR forged line")
    log.error("old backups were not deleted: %s", storage.StorageError("the bucket says 403"))
    assert "the bucket says 403" in last_line(capsys)
    log.error("company %s: reading failed (%s)", "x", "OperationalError")
    assert errorlog.ERRORS.view()["last"][0]["kind"] == "OperationalError"


def test_the_audit_log_and_the_ai_log_fail_without_personal_data(monkeypatch, tmp_path, capsys):
    """SQLAlchemy's error has the whole row in its text: names, network addresses, what was changed."""
    store = Store(f"sqlite:///{(tmp_path / 'a.db').as_posix()}")
    with store.engine.begin() as con:
        con.execute(text("DROP TABLE audit_log"))
        con.execute(text("DROP TABLE ai_calls"))
    entry = audit.note({"username": "janis.berzins", "role": "admin"}, "user.change", "Janis Berzins", SECRET, ip="203.0.113.9")
    with pytest.raises(OperationalError) as e:
        store.add_audit(entry)
    assert "janis.berzins" in str(e.value)
    log.error("a request failed", exc_info=e.value)
    monkeypatch.setattr(ai, "LEDGER", ai_log.DbLedger(store))
    monkeypatch.setattr(ai.llm, "enabled", lambda: True)
    assert ai.ask_free("default", "chat", SECRET, lambda a: a, cap_usd=1).value is None
    store.engine.dispose()
    out = capsys.readouterr().out
    assert "the audit log could not be written: user.change" in out and "AI chat not used: OperationalError" in out
    for hidden in ("janis", "Janis", "20000000", "hunter2", "203.0.113.9"):
        assert hidden not in out + json.dumps(errorlog.ERRORS.view())


def test_threads_and_pools_are_logged(capsys):
    def boom():
        raise ValueError(SECRET)
    t = threading.Thread(target=boom, name="world-x")
    hook, threading.excepthook = threading.excepthook, errorlog._thread_died       # pytest has its own
    try:
        t.start()
        t.join()
    finally:
        threading.excepthook = hook
    with pytest.raises(ValueError):
        errorlog.logged(boom)()
    demo.team._safe(boom)
    out = capsys.readouterr().out
    assert "the thread world-x stopped | ValueError" in out and "a background job failed | ValueError" in out
    assert "handling an event failed | ValueError" in out and "Janis" not in out
    assert errorlog.ERRORS.view()["kinds"] == [{"kind": "ValueError", "count": 3}]


def test_only_the_last_errors_are_kept():
    e = errorlog.Errors(keep=3, kinds=2)
    for i in range(10):
        e.add({"what": str(i), "kind": f"K{i % 5}", "place": "p", "id": None, "route": None})
    v = e.view()
    assert [x["what"] for x in v["last"]] == ["9", "8", "7"] and v["total"] == 10
    assert {k["kind"] for k in v["kinds"]} == {"K0", "K1", "Other"} and sum(k["count"] for k in v["kinds"]) == 10


def test_a_real_server_writes_no_addresses_and_dies_without_details(tmp_path):
    """uvicorn sets up its own logging first; ours must replace it."""
    code = ("import sys, uvicorn, logging\n"
            "c = uvicorn.Config('backend.app:app')\n"
            "c.load()\n"
            "logging.getLogger('uvicorn.error').info('Started server process [%d]', 1)\n"
            "print('ACCESS', logging.getLogger('uvicorn.access').hasHandlers())\n"
            "raise RuntimeError('hunter2')\n")
    env = os.environ | {"DATABASE_URL": f"sqlite:///{(tmp_path / 'x.db').as_posix()}", "ROUTE_CACHE": str(tmp_path / "r.json"),
                        "PYTHONPATH": str(ROOT)}
    p = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode and "ACCESS False" in p.stdout, p.stdout + p.stderr
    assert p.stdout.count("Started server process [1]") == 1 and "FleetMind stopped | RuntimeError" in p.stdout
    assert "hunter2" not in p.stdout + p.stderr


# ---------- the health check ----------
def test_health_says_only_yes_or_no(monkeypatch, tmp_path, capsys):
    c = TestClient(app)
    r = c.get("/api/health")
    assert (r.status_code, r.json()) == (200, {"ok": True})
    monkeypatch.setattr(app.state.database, "last", None)
    broken = create_engine(f"sqlite:///{(tmp_path / 'no' / 'such' / 'hunter2.db').as_posix()}")
    monkeypatch.setattr(app.state.database, "fn", lambda: status.ask_database(broken))
    monkeypatch.setattr(app.state.database, "fresh_s", lambda d: 0)
    for _ in range(3):
        r = c.get("/api/health")
        assert (r.status_code, r.json()) == (503, {"ok": False})
    out = capsys.readouterr().out
    assert out.count("the database doesn't answer (OperationalError") == 1 and "hunter2" not in out, "said once, not at every check"
    monkeypatch.setattr(app.state.database, "fn", lambda: status.ask_database(demo.store.engine))
    assert c.get("/api/health").status_code == 200 and "answers again" in capsys.readouterr().out


def test_a_hanging_database_is_a_quick_no_and_one_question(monkeypatch):
    """The database answers only when the test lets it, so a slow PC changes nothing here."""
    asked, begun, go, database = [], threading.Semaphore(0), threading.Event(), app.state.database

    def hang():
        asked.append(1)
        begun.release()
        go.wait()
        return {"ok": True, "ms": 1, "version": "x", "error": None}
    monkeypatch.setattr(database, "fn", hang)
    monkeypatch.setattr(status, "HEALTH_S", 0.1)
    monkeypatch.setattr(status, "STUCK_S", 3600)
    c, took = TestClient(app), []
    try:
        for _ in range(5):
            began = time.monotonic()
            assert c.get("/api/health").status_code == 503
            took.append(time.monotonic() - began)
        assert min(took) < 2, "it waits HEALTH_S and no longer"    # the quickest: a busy PC can hold up some of them
        assert begun.acquire(timeout=60) and len(database._running) == len(asked) == 1
        monkeypatch.setattr(status, "STUCK_S", 0)                 # asked again later, but never by more than a few threads
        for _ in range(6):
            c.get("/api/health")
        for _ in range(status.MOST_STUCK - 1):
            assert begun.acquire(timeout=60)                      # a thread may start late
        assert len(database._running) == len(asked) == status.MOST_STUCK
    finally:
        go.set()
    monkeypatch.setattr(status, "HEALTH_S", 60)
    assert c.get("/api/health").status_code == 200


def test_the_database_is_asked_rarely_and_outside_services_never(monkeypatch):
    asked, real = [], app.state.database.fn
    monkeypatch.setattr(app.state.database, "fn", lambda: asked.append(1) or real())
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: pytest.fail("a real call"))
    errorlog.note("tomtom", ConnectionError("x"))
    monkeypatch.setattr(demo.store, "replaced", True)            # during a deploy the old process still says yes
    c = TestClient(app)
    assert {c.get("/api/health").status_code for _ in range(20)} == {200} and len(asked) == 1


def test_health_on_postgresql(pg_url):
    s = Store(pg_url)
    assert status.ask_database(s.engine) | {"ms": 0} == {"ok": True, "ms": 0, "version": status._newest(), "error": None}
    s.engine.dispose()
    gone = create_engine("postgresql+psycopg://fm:hunter2@127.0.0.1:1/x", connect_args={"connect_timeout": 2})
    d = status.ask_database(gone)
    assert d["ok"] is False and "hunter2" not in str(d) and "OperationalError" in d["error"]


# ---------- the status page ----------
def test_only_fleetmind_staff_see_the_page():
    for user in ("admin", "employee", "driver"):
        assert signed_in(user).get("/api/status").status_code == 403
    guest = TestClient(app)
    guest.post("/api/auth/guest")
    assert guest.get("/api/status").status_code == 403 and guest.get("/api/status/mine").status_code == 403
    assert TestClient(app).get("/api/status").status_code == 401
    assert signed_in("super").get("/api/status/mine").status_code == 403


def test_the_page(monkeypatch):
    monkeypatch.setenv("TOMTOM_API_KEY", "key-" + "hunter2")
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: pytest.fail("a real call"))
    # a running world refreshes its weather now and then in its own thread: that would count as a second error
    monkeypatch.setattr("backend.sim.World._refresh_weather", lambda self: None)
    errorlog.note("osrm")
    response = httpx.Response(429, request=httpx.Request("GET", "https://x.example/?key=hunter2"))
    errorlog.note("tomtom", httpx.HTTPStatusError("hunter2", request=response.request, response=response))
    errorlog.note("claude", "error: HTTP 529")
    errorlog.note("telegram", 401)
    log.error("something")
    t = tenants.create("Status test", "live")
    try:
        r = signed_in("super").get("/api/status")
        d = r.json()
    finally:
        t.stop()
        tenants._t.pop(t.id)
    assert r.status_code == 200 and "hunter2" not in r.text
    assert d["database"]["ok"] and d["database"]["version"] == d["database"]["newest"] and d["database"]["ms"] >= 0
    assert d["database"]["kind"] == "sqlite" and d["photos"] == {"kind": "disk", "problem": None}
    s = {x["name"]: x for x in d["services"]}
    assert set(s) == {*services.SERVICES, "weather", "claude", "telegram"}
    assert s["osrm"]["last_ok"] and s["osrm"]["last_error"] is None and s["here"]["state"] == "off"
    assert s["tomtom"]["state"] == "on" and s["tomtom"]["limit"] == 600 and s["tomtom"]["last_error"]["kind"] == "HTTP 429"
    assert s["claude"]["state"] == "off" and s["claude"]["last_error"]["kind"] == "HTTP 529"
    assert s["telegram"]["last_error"]["kind"] == "HTTP 401"
    c = {x["id"]: x for x in d["companies"]}
    assert c["default"]["trackers"] is None and c["default"]["state"] in ("running", "paused")
    assert c[t.id]["state"] == "running" and c[t.id]["trackers"]["mapon"] is False and c[t.id]["trackers"]["last_seen"] is None
    assert d["server"]["uptime_s"] >= 0 and d["errors"]["total"] == 1


def test_the_page_opens_while_things_are_broken(monkeypatch):
    def boom(*a):
        raise RuntimeError(SECRET)
    c = signed_in("super")
    c.get("/api/auth/me")
    monkeypatch.setattr(demo, "settings", boom)
    monkeypatch.setattr(app.state.database, "fn", boom)
    monkeypatch.setattr(app.state.backup, "fn", boom)
    monkeypatch.setenv("S3_BUCKET", "x")
    monkeypatch.setenv("TELEGRAM_ENABLED", "1")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:x")
    r = c.get("/api/status")
    d = r.json()
    assert r.status_code == 200 and "Janis" not in r.text
    assert d["database"]["ok"] is False and d["backup"] is None and d["photos"]["kind"] is None
    assert next(x for x in d["companies"] if x["id"] == "default")["problem"] == "RuntimeError"


def test_a_stopped_company_is_seen(monkeypatch):
    monkeypatch.setattr(status.threading, "enumerate", lambda: [])
    assert {x["state"] for x in signed_in("super").get("/api/status").json()["companies"]} == {"stopped"}


def test_the_backup_storage_is_asked_once_a_minute(monkeypatch):
    asked = []
    good = {"at": "2026-12-24T02:00:00+00:00", "name": "fleetmind-secret-name", "bytes": 5, "rows": 7, "revision": "1", "tables": 3}
    monkeypatch.setattr(app.state.backup, "fn", lambda: asked.append(1) or {
        "enabled": True, "where": "bucket", "warning": None, "last_success": good, "last_failure": None})
    boss, admin = signed_in("super"), signed_in("admin")
    for _ in range(3):
        r, m = boss.get("/api/status"), admin.get("/api/status/mine")
    assert len(asked) == 1 and "secret-name" not in r.text + m.text
    assert r.json()["backup"]["last_success"] == {"at": good["at"], "bytes": 5, "rows": 7}
    assert m.json() == {"ok": True, "telegram": False, "trackers": None, "backup": {"on": True, "last": good["at"]}}
    assert app.state.backup.fresh_s(None) == 60 and backup.last_backup()["enabled"] is False


def test_a_company_admin_sees_only_their_own_trackers(monkeypatch):
    t = tenants.create("Mine only", "live")
    try:
        with t.world.lock:
            t.world.add_vehicle("LV-Q1", "van_diesel", "RIGA_DEPOT") if t.world.depots else None
            for v in t.world.vehicles.values():
                v["gps"] = {"at": 1_790_000_000, "lat": 56.9, "lon": 24.1, "heading": 0, "heard": 1_790_000_000, "speed_kmh": 0,
                            "ignition": None, "odometer_km": None, "source": "mapon"}
        got = status._trackers(t)
        assert set(got) == {"mapon", "devices", "last_seen", "last_ok", "error"}
        assert not t.world.vehicles or got["last_seen"].startswith("2026-09")
        assert "56.9" not in json.dumps(got)
    finally:
        t.stop()
        tenants._t.pop(t.id)
