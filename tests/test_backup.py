"""Backup and restore (backend/backup.py), on SQLite and on a real PostgreSQL (see conftest.pg_server; skipped without it).
The files go to a temporary folder or the fake bucket."""
import base64
import gzip
import itertools
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fake_s3 import ENV, FakeS3
from sqlalchemy import JSON, Boolean, Float, Integer, create_engine, event, inspect, make_url, select, text

from backend import auth, backup, migrate, photos, sealed, storage
from backend.db import Base, Store
from backend.sim import World

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "backup-" + "pass-1"
JPEG = b"\xff\xd8\xff\xe0" + b"x" * 60


@pytest.fixture(autouse=True)
def place(tmp_path, monkeypatch):
    """A backup folder of this test's own, and no settings from outside."""
    for k in [k for k in os.environ if k.startswith(("BACKUP_", "S3_", "RESTORE_"))]:
        monkeypatch.delenv(k)
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setattr(backup, "_failed_here", None)
    return tmp_path / "backups"


@pytest.fixture
def new_db(request, tmp_path):
    """new_db("sqlite" | "postgresql"): the address of a new, empty database."""
    made = []

    def make(kind):
        name = f"fm_{uuid.uuid4().hex[:12]}"
        if kind == "sqlite":
            return f"sqlite:///{(tmp_path / f'{name}.db').as_posix()}"
        base = make_url(migrate.normal_url(request.getfixturevalue("pg_server")))
        admin = create_engine(base, isolation_level="AUTOCOMMIT")
        with admin.connect() as con:
            con.execute(text(f"CREATE DATABASE {name}"))
        made.append((admin, name))
        return base.set(database=name).render_as_string(hide_password=False)
    yield make
    for admin, name in made:
        with admin.connect() as con:
            con.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        admin.dispose()


@pytest.fixture(params=["sqlite", "postgresql"])
def kind(request):
    return request.param


def company(store, tag, mark):
    """A company with a bit of everything that matters most."""
    store.add_company(tag, f"{mark} carrier", "simulation")
    st = store.for_company(tag)
    st.seed_users([{"username": f"{tag}-admin", "name": f"{mark} admin", "role": "logistics_admin", "password": PASSWORD}],
                  auth.hash_password)
    st.set_setting("company_name", f"{mark} \u0100bols \"x\\u0000\" \u20ac")
    st.set_setting("nothing", None)
    w = World(seed=7)
    w.paused = True
    job = w.new_job()
    job["customer"], job["status"], job["delivered_at"] = f"{mark} customer", "delivered", w.sim
    job["photos"] = [{"id": "ab" * 8, "kind": "jpg", "bytes": 9, "at": "x", "by": mark}]
    w.add_log("Dispatch Agent", f"{mark} did it", "decision")
    st.sync(w)
    st.add_memory("assign", "Dispatch Agent", f"{mark} action", "why")
    st.create_invoice(job["id"], tag, lambda seq: {"number": f"FM-2026-{seq:04d}", "total": 1.21})
    st.save_tracker("mapon", sealed_key=sealed.seal(tag, "mapon", f"{mark}-key"), units={"1": "LV-T01"}, by=mark)
    return job["id"]


def fill_empty_tables(engine):
    """A made-up row in every table that has none, so that a new table is part of these tests by itself."""
    with engine.begin() as con:
        for t in Base.metadata.sorted_tables:
            if con.execute(select(t).limit(1)).first() is None:
                con.execute(t.insert(), {c.name: {"id": "x1", "made": ["up", 1.5]} if isinstance(c.type, JSON) else True
                                         if isinstance(c.type, Boolean) else 7 if isinstance(c.type, Integer) else 0.1 + 0.2
                                         if isinstance(c.type, Float) else "x1" for c in t.columns})


def everything(engine):
    """{table: its rows, sorted}, read without backend/backup.py."""
    with engine.connect() as con:
        return {t.name: sorted(repr(tuple(r)) for r in con.execute(select(t))) for t in Base.metadata.sorted_tables}


@pytest.fixture
def source(kind, new_db, monkeypatch):
    monkeypatch.setenv("TRACKER_KEY_SECRET", base64.urlsafe_b64encode(b"k" * 32).decode())
    url = new_db(kind)
    store = Store(url)
    jobs = company(store, "aa", "AOWN"), company(store, "bb", "BSECRET")
    assert store.add_login("f" * 64, "aa-admin", "aa", time.time(), time.time() + 9999)
    fill_empty_tables(store.engine)
    monkeypatch.setenv("DATABASE_URL", url)
    yield store, jobs
    store.engine.dispose()


def simple(new_db, monkeypatch, kind="sqlite"):
    url = new_db(kind)
    Store(url).engine.dispose()
    monkeypatch.setenv("DATABASE_URL", url)
    return url


def file_of(place):
    return place / backup.backups()[0][0]


APP = """
import json
from backend import services
services.get_routes = lambda a, b, alternatives=False, **kw: services._straight_routes(a, b, alternatives)
services.get_weather = lambda *a: {"temp_c": 1, "precip_mm": 0, "snow_cm": 0, "wind_kmh": 5, "code": 3, "text": "x", "source": "x"}
from fastapi.testclient import TestClient
from backend.app import app
out = {}
with TestClient(app) as old:
    out["old session"] = old.get("/api/auth/me", headers={"Authorization": "Bearer old"}).json().get("user")
    for who in ("aa", "bb"):
        c = TestClient(app)
        out[who] = c.post("/api/auth/login", json={"username": who + "-admin", "password": "%s"}).status_code
        out[who + " sees"] = "".join(c.get(p).text for p in ("/api/state", "/api/settings", "/api/users", "/api/invoices",
                                                              "/api/history/orders", "/api/memory"))
    c.post("/api/auth/login", json={"username": "aa-admin", "password": "%s"})
    out["order"] = c.post("/api/orders", json={"pickup": "OGRE", "dropoff": "CESIS", "weight": 500}).json()["ok"]
print("RESULT" + json.dumps(out))
""" % (PASSWORD, PASSWORD)


# ---------- there and back ----------
def test_round_trip_and_the_app_starts_on_it(source, kind, new_db, place, tmp_path, monkeypatch, capsys):
    store, jobs = source
    before, target = everything(store.engine), new_db(kind)
    assert all(before.values()), "every table has a row"
    assert backup.main(["create"]) == 0
    assert backup.main(["check"]) == 0
    monkeypatch.setenv("RESTORE_DATABASE_URL", target)
    assert backup.main(["restore", "latest"]) == 0, capsys.readouterr().out
    out = capsys.readouterr().out
    assert "checksums are right" in out and "TRACKER_KEY_SECRET" in out and "sign in again" in out

    after = Store(target)
    got = everything(after.engine)
    assert got.pop("sessions") == [] and before.pop("sessions")
    assert got == before
    b = after.for_company("bb")
    assert sealed.unseal("bb", "mapon", b.tracker("mapon")["sealed_key"]) == "BSECRET-key"
    assert b.get_order(jobs[1])["data"]["photos"][0]["by"] == "BSECRET"
    top = after.add_memory("assign", "x", "y", "z")["id"]                         # numbering goes on
    assert top > max(m["id"] for m in after.for_company("aa").list_memory() + b.list_memory())
    assert b.create_invoice("J9", "bb", lambda seq: {"number": f"FM-2026-{seq:04d}"})[0]["number"] == "FM-2026-0002"
    after.engine.dispose()

    env = os.environ | {"DATABASE_URL": target, "ROUTE_CACHE": str(tmp_path / "routes.json"), "PYTHONPATH": str(ROOT)}
    p = subprocess.run([sys.executable, "-c", APP], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120)
    assert "RESULT" in p.stdout, p.stderr[-3000:]
    seen = json.loads(p.stdout.split("RESULT")[1].splitlines()[0])        # log lines go to stdout too
    assert (seen["aa"], seen["bb"], seen["order"], seen["old session"]) == (200, 200, True, None)
    for me, mark, other in (("aa", "AOWN", "BSECRET"), ("bb", "BSECRET", "AOWN")):
        assert mark in seen[f"{me} sees"] and other not in seen[f"{me} sees"]


@pytest.mark.parametrize("way", [("sqlite", "postgresql"), ("postgresql", "sqlite")])
def test_a_backup_also_fits_the_other_kind_of_database(way, new_db, place, monkeypatch):
    """A drill on a PC: the live PostgreSQL backup into a local SQLite file."""
    monkeypatch.setenv("TRACKER_KEY_SECRET", base64.urlsafe_b64encode(b"k" * 32).decode())
    store, target = Store(new_db(way[0])), new_db(way[1])
    company(store, "aa", "AOWN")
    fill_empty_tables(store.engine)
    backup.create(store.engine)
    assert backup.restore(file_of(place), target)["changed"] == []
    after = create_engine(migrate.normal_url(target))
    a, b = everything(store.engine), everything(after)
    assert a | {"sessions": 0} == b | {"sessions": 0}
    store.engine.dispose()
    after.dispose()


def test_every_table_is_in_the_backup(kind, new_db, monkeypatch, place):
    """Tables come from the database, so one that is added later is there too. Only the ones listed here may be missing."""
    url = simple(new_db, monkeypatch, kind)
    eng = create_engine(migrate.normal_url(url))
    with eng.begin() as con:
        con.execute(text('CREATE TABLE "Added later" (id INTEGER PRIMARY KEY, "when" TIMESTAMP, n NUMERIC(9,2))'))
        con.execute(text("INSERT INTO \"Added later\" VALUES (1, '2026-12-24 10:00:00', 1.5)"))
    backup.create()
    head, sums = backup.read(file_of(place))
    assert set(head["tables"]) == set(sums) == set(inspect(eng).get_table_names()) - {"sessions", "alembic_version"}
    assert {t.name for t in Base.metadata.sorted_tables} - set(sums) == {"sessions"} == set(backup.LEFT_OUT)
    for t in Base.metadata.sorted_tables:
        assert t.name in backup.LEFT_OUT or set(head["tables"][t.name]) == set(t.columns.keys())
    assert sums["Added later"]["rows"] == 1
    eng.dispose()
    done = backup.restore(file_of(place), new_db(kind))
    assert done["skipped"] == ["Added later"], "FleetMind has no such table: said, and the rest is restored"


def test_no_key_and_no_session_in_the_file(source, place):
    backup.create()
    data = gzip.open(file_of(place)).read().decode()
    assert "BSECRET" in data and "f" * 64 not in data
    for hidden in (os.environ["TRACKER_KEY_SECRET"], "BSECRET-key", PASSWORD, os.environ["DATABASE_URL"]):
        assert hidden not in data


def test_the_backup_is_one_moment(kind, new_db, monkeypatch, tmp_path):
    """What is saved while the backup runs is in none of its tables, not in half of them."""
    if kind == "sqlite":
        pytest.skip("in SQLite a writer waits for the reader")
    url = simple(new_db, monkeypatch, kind)
    store, real, wrote = Store(url), backup._lines, []

    def lines(con, table, names=None):
        if not wrote:
            wrote.append(1)
            store.add_company("tardy", "Tardy", "live")
            store.for_company("tardy").set_setting("a", 1)
        return real(con, table, names)
    monkeypatch.setattr(backup, "_lines", lines)
    backup.dump(store.engine, tmp_path / "x")
    assert wrote and len(store.companies()) == 2
    assert b"tardy" not in gzip.open(tmp_path / "x").read()
    store.engine.dispose()


def test_a_big_table_is_read_in_small_pieces(new_db, monkeypatch, tmp_path, kind):
    store = Store(simple(new_db, monkeypatch, kind))
    with store.engine.begin() as con:
        con.execute(text("INSERT INTO settings (company, key, value, updated_at) VALUES ('c', :k, '{}', 'x')"),
                    [{"k": f"k{i}"} for i in range(1001)])
    fetched = []

    @event.listens_for(store.engine, "after_cursor_execute")
    def seen(con, cursor, statement, *a):
        if "settings" in statement and statement.startswith("SELECT"):
            fetched.append(type(cursor).__name__)
    head, sums = backup.dump(store.engine, tmp_path / "x")
    assert sums["settings"]["rows"] == 1001 and backup.read(tmp_path / "x") == (head, sums)
    assert kind == "sqlite" or any("Server" in n for n in fetched), fetched
    store.engine.dispose()


# ---------- refused ----------
def test_a_damaged_file_is_refused_before_the_target_is_touched(new_db, monkeypatch, place, tmp_path):
    simple(new_db, monkeypatch)
    backup.create()
    good = file_of(place).read_bytes()
    lines = gzip.decompress(good).splitlines(keepends=True)
    changed = b"".join(lines).replace(b'"simulation"', b'"simulatiom"')
    assert changed != b"".join(lines)
    bad = {"cut": good[:len(good) // 2], "one bit": good[:200] + bytes([good[200] ^ 1]) + good[201:], "empty": b"",
           "changed": gzip.compress(changed), "no end": gzip.compress(b"".join(lines[:-1])),
           "a row less": gzip.compress(b"".join(x for x in lines if b'"simulation"' not in x)),
           "more after the end": gzip.compress(b"".join(lines) + b"[1]\n"), "something else": gzip.compress(b'{"a": 1}\n'),
           "no gzip": b"hello"}
    for what, data in bad.items():
        path, target = tmp_path / "bad", new_db("sqlite")
        path.write_bytes(data)
        with pytest.raises(backup.Damaged):
            backup.restore(path, target)
        assert not Path(make_url(target).database).exists(), what
    (tmp_path / "newer").write_bytes(gzip.compress(b'{"fleetmind_backup": 2}\n'))
    with pytest.raises(backup.BackupError, match="newer"):
        backup.read(tmp_path / "newer")


def test_a_target_with_anything_in_it_is_refused(kind, new_db, monkeypatch, place, capsys):
    url = simple(new_db, monkeypatch, kind)
    backup.create()
    eng = create_engine(migrate.normal_url(url))
    before = everything(eng)
    monkeypatch.setenv("RESTORE_DATABASE_URL", url)
    assert backup.main(["restore", "latest"]) == 1
    assert "NOT empty" in capsys.readouterr().out and everything(eng) == before
    eng.dispose()
    other = new_db(kind)
    eng = create_engine(migrate.normal_url(other))
    with eng.begin() as con:
        con.execute(text("CREATE TABLE something (a INTEGER)"))
    with pytest.raises(backup.BackupError, match="NOT empty"):
        backup.restore(file_of(place), other)
    assert inspect(eng).get_table_names() == ["something"]
    eng.dispose()
    monkeypatch.delenv("RESTORE_DATABASE_URL")
    assert backup.main(["restore", "latest"]) == 1 and "RESTORE_DATABASE_URL" in capsys.readouterr().out
    assert backup.main(["restore", "latest", "--force"]) == 2


def test_rows_that_arrive_changed_are_noticed(new_db, monkeypatch, place):
    simple(new_db, monkeypatch)
    backup.create()
    monkeypatch.setattr(backup, "_value", lambda v: "changed" if v == "simulation" else v)
    with pytest.raises(backup.BackupError, match="companies did not arrive"):
        backup.restore(file_of(place), new_db("sqlite"))


# ---------- an older version ----------
@pytest.mark.parametrize("revision", ["0001", "0004"])
def test_an_older_backup_is_restored_and_upgraded(revision, kind, new_db, monkeypatch, place):
    eng = create_engine(migrate.normal_url(new_db(kind)))
    migrate.upgrade(eng, revision)
    with eng.begin() as con:
        con.execute(text("INSERT INTO users (username, name, role, password_hash, created_at) "
                         "VALUES ('old', 'Old', 'logistics_admin', 'h', 'x')"))
        con.execute(text("INSERT INTO decisions (run, log_id, sim_time, agent, kind, text, created_at) "
                         "VALUES ('r', 1, 'Day 1', 'A', 'decision', 'did it', 'x')"))
        if revision == "0004":
            con.execute(text("UPDATE companies SET name = 'Renamed'"))
            con.execute(text("INSERT INTO companies (id, name, mode, status, created_at) VALUES ('c2', 'Two', 'live', 'active', 'y')"))
    backup.create(eng)
    eng.dispose()
    target = new_db(kind)
    done = backup.restore(file_of(place), target)
    assert (done["revision"], done["now"]) == (revision, migrate.head())
    s = Store(target)
    assert s.get_user("old")["name"] == "Old" and [d["text"] for d in s.history("decisions")] == ["did it"]
    assert len(s.companies()) == (2 if revision == "0004" else 1)
    assert revision == "0001" or {c["name"] for c in s.companies()} == {"Renamed", "Two"}, "not what the migration put in"
    s.engine.dispose()


def test_a_backup_of_a_newer_schema_is_refused(new_db, monkeypatch, place):
    url = simple(new_db, monkeypatch)
    eng = create_engine(url)
    with eng.begin() as con:
        con.execute(text("UPDATE alembic_version SET version_num = '9999'"))
    eng.dispose()
    backup.create()
    target = new_db("sqlite")
    with pytest.raises(backup.BackupError, match="9999"):
        backup.restore(file_of(place), target)
    assert not Path(make_url(target).database).exists()


# ---------- keeping and deleting ----------
def name_at(at):
    return f"fleetmind-{at:%Y%m%dT%H%M%SZ}-0007-{uuid.uuid4().hex[:6]}.jsonl.gz"


def test_old_ones_go_only_after_a_new_one_is_checked(new_db, monkeypatch, place):
    simple(new_db, monkeypatch)
    now = datetime(2026, 12, 24, 10, tzinfo=timezone.utc)
    ticks = itertools.count()
    monkeypatch.setattr(backup, "_now", lambda: now + timedelta(seconds=next(ticks)))
    st = backup.store()
    old = [name_at(now - timedelta(days=d)) for d in range(1, 101)]
    for n in [*old, "notes.txt"]:
        st.put(n, b"x")
    with monkeypatch.context() as m:
        m.setattr(storage.Disk, "fetch", lambda self, name, to: Path(to).write_bytes(b"broken") and True)
        with pytest.raises(backup.Damaged):
            backup.create()
    assert [b[0] for b in backup.backups()] == old, "nothing deleted, and the bad one is gone"
    done = backup.create()
    left = [b[0] for b in backup.backups()]
    assert left[:14] == [done["name"], *old[:13]]
    weeks = [backup._at(n).isocalendar()[:2] for n in left]
    assert len(set(weeks)) == 8 and len(left) in range(14 + 5, 14 + 7) and st.get("notes.txt") == b"x"
    monkeypatch.setenv("BACKUP_KEEP_DAILY", "2")
    monkeypatch.setenv("BACKUP_KEEP_WEEKLY", "0")
    backup.create()                                         # the second of today: only the newest of a day stays
    assert len(backup.backups()) == 2
    monkeypatch.setenv("BACKUP_KEEP_DAILY", "0")            # not allowed: the default, never "delete everything"
    backup.create()
    assert len(backup.backups()) == 2


# ---------- where ----------
def test_in_the_bucket_under_its_own_prefix(new_db, monkeypatch, place):
    simple(new_db, monkeypatch)
    s3 = FakeS3()
    monkeypatch.setattr(storage, "TRANSPORT", s3)
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    done = backup.create()
    assert set(s3.files) == {f"backups/{done['name']}", "backups/status.json"} and not place.exists()
    assert backup.last_backup()["where"] == "bucket" and backup.last_backup()["warning"] is None
    assert backup.main(["check", done["name"]]) == 0
    assert photos.load("..", "backups", done["name"], "jpg") is None
    own = {k.replace("S3_", "BACKUP_S3_"): v for k, v in ENV.items()} | {"BACKUP_S3_BUCKET": "only-backups"}
    for k, v in own.items():
        monkeypatch.setenv(k, v)
    assert backup.store().conf.bucket == "only-backups"
    monkeypatch.delenv("BACKUP_S3_SECRET")                  # half set up: an error, not quietly somewhere else
    with pytest.raises(storage.NotConfigured, match="BACKUP_S3_SECRET"):
        backup.create()
    assert "BACKUP_S3_SECRET" in backup.last_backup()["warning"]


def test_no_route_gives_a_backup_away(place):
    from backend.app import app
    source = (ROOT / "backend" / "app.py").read_text(encoding="utf-8")
    assert source.count("backup.") == 1, "only backup.start(); a new use must not serve files"
    page = (ROOT / "backend" / "status.py").read_text(encoding="utf-8")
    assert set(re.findall(r"\bbackup\.(\w+)", page)) == {"last_backup", "get"}, "the status page only says how the last one went"
    job = (ROOT / "backend" / "retention.py").read_text(encoding="utf-8")
    assert set(re.findall(r"\bbackup\.(\w+)", job)) == {"_one_at_a_time", "Busy", "py"}, "the clean-up only borrows the lock"
    for f in (ROOT / "backend").rglob("*.py"):
        assert f.name in ("app.py", "status.py", "retention.py", "backup.py") or not re.search(r"import .*\bbackup\b", f.read_text(encoding="utf-8")), f
    assert not any("backup" in getattr(r, "path", "") for r in app.routes)


def test_the_same_disk_is_warned_about(new_db, monkeypatch, place, capsys, caplog):
    simple(new_db, monkeypatch)
    assert backup.main(["create"]) == 0
    assert "same disk" in caplog.text and "same disk" in backup.last_backup()["warning"]
    backup.main(["list"])
    assert "same disk" in capsys.readouterr().out


# ---------- every day ----------
def test_due_once_a_day(new_db, monkeypatch, place):
    simple(new_db, monkeypatch)
    monkeypatch.setenv("BACKUP_HOUR", "2")
    st = backup.store()

    def due(now, last=None):
        if last:
            backup._save_status(st, last_success={"at": last})
        return backup._due(st, datetime.fromisoformat(now))
    assert due("2026-12-24T00:30:00+00:00")
    assert not due("2026-12-24T01:59:00+00:00", "2026-12-23T02:05:00+00:00")
    assert due("2026-12-24T02:00:00+00:00")
    assert not due("2026-12-25T01:00:00+00:00", "2026-12-24T13:00:00+00:00")
    st.put("status.json", b"not json")
    assert due("2026-12-24T02:00:00+00:00")
    first = backup.run_if_due()
    assert first and backup.last_backup()["last_success"]["name"] == first["name"]


def test_two_processes_make_one_backup(kind, new_db, monkeypatch, place, tmp_path):
    simple(new_db, monkeypatch, kind)
    code = "import sys; from backend import backup; sys.stdin.readline(); print('made' if backup.run_if_due() else 'nothing')"
    two = [subprocess.Popen([sys.executable, "-c", code], cwd=ROOT, env=dict(os.environ), stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
    for p in two:
        p.stdin.write("go\n")
        p.stdin.flush()
    out = [p.communicate(timeout=90) for p in two]
    assert sorted(o[0].strip() for o in out) == ["made", "nothing"], out
    assert len(backup.backups()) == 1


def test_busy_while_another_one_is_at_it(kind, new_db, monkeypatch, place):
    url = simple(new_db, monkeypatch, kind)
    eng = create_engine(migrate.normal_url(url))
    with backup._one_at_a_time(eng):
        with pytest.raises(backup.Busy):
            backup.create()
        assert backup.run_if_due() is None and backup.main(["create"]) == 1
    assert backup.last_backup()["last_failure"] is None
    assert backup.create()["rows"] > 0
    eng.dispose()


def test_the_scheduler_is_off_by_default_and_survives_failures(new_db, monkeypatch, place, caplog):
    assert backup.start() is None and backup.last_backup()["enabled"] is False
    simple(new_db, monkeypatch)
    monkeypatch.setenv("BACKUP_ENABLED", "1")
    for k in ("FIRST_S", "LOOK_S", "RETRY_S"):
        monkeypatch.setattr(backup, k, 0.01)
    real, tries, done = backup.run_if_due, [], threading.Event()

    def run():
        tries.append(1)
        if len(tries) < 3:
            raise RuntimeError("postgresql://user:password@host")
        out = real()
        if out:
            done.set()
        return out
    monkeypatch.setattr(backup, "run_if_due", run)
    began = time.monotonic()
    stop = backup.start()
    assert time.monotonic() - began < 1, "the app doesn't wait for it"
    assert done.wait(30)
    stop.set()
    assert "FAILED: RuntimeError" in caplog.text and "password@" not in caplog.text


def test_a_failure_can_be_read_later(new_db, monkeypatch, place):
    assert backup.last_backup()["warning"] == "there is no backup yet"
    monkeypatch.setenv("DATABASE_URL", new_db("sqlite"))            # nothing in it
    with pytest.raises(backup.BackupError, match="not a FleetMind database"):
        backup.create()
    monkeypatch.setattr(backup, "_failed_here", None)               # another process reads it
    assert "not a FleetMind database" in backup.last_backup()["last_failure"]["error"]
    simple(new_db, monkeypatch)
    s3 = FakeS3()
    monkeypatch.setattr(storage, "TRANSPORT", s3)
    monkeypatch.setattr(storage, "WAIT_S", 0)
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    s3.fail = [httpx.ConnectError("secret address")] * 99           # the storage is away
    with pytest.raises(storage.StorageError):
        backup.create()
    last = backup.last_backup()
    assert "ConnectError" in last["last_failure"]["error"] and "can't be read" in last["warning"]
    s3.fail = []
    backup._save_status(backup.store(), last_success={"at": "2026-01-01T00:00:00+00:00"})
    assert "36 hours" in backup.last_backup()["warning"]
