"""Database backups, and the restore into an empty database. The steps are in DEPLOY.md, "Backup and restore".

    python -m backend.backup create               back up the database in DATABASE_URL now
    python -m backend.backup list                 the backups there are, newest first
    python -m backend.backup check [NAME]         read a backup completely and check it (default: the newest)
    python -m backend.backup restore NAME|latest  into the EMPTY database in RESTORE_DATABASE_URL
    (check and restore also take --file PATH, for a backup file that was downloaded by hand)

A backup is one gzip file of JSON lines: a header (schema version, tables, columns), every row, and an end line with the
number of rows and a checksum per table and one for the whole file. It is made without pg_dump, from one read-only
snapshot, a few rows at a time. The tables come from the database itself, so a new table is included by itself. Not in it:
sessions (LEFT_OUT), photos (only their list, inside the orders) and the server's settings and keys, so also not
TRACKER_KEY_SECRET (sealed.py). It is not encrypted by FleetMind and holds personal data: keep the bucket private.

Where: the bucket in BACKUP_S3_ENDPOINT, ..._REGION, _BUCKET, _KEY_ID, _SECRET; without those the photos' bucket (S3_...),
under backups/; without that the folder BACKUP_DIR (default backend/backups), which is lost together with the server.

    BACKUP_ENABLED=1      the app makes one every day (start). Off by default
    BACKUP_HOUR           from this hour on, UTC (default 2)
    BACKUP_KEEP_DAILY     the newest backup of each of the last 14 days that have one ...
    BACKUP_KEEP_WEEKLY    ... and of each of the last 8 weeks. The others are deleted, but only after a new one was checked
"""
import gzip
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import uuid
import zlib
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from datetime import time as clock
from decimal import Decimal
from pathlib import Path

from alembic.script import ScriptDirectory
from sqlalchemy import JSON, Boolean, Integer, MetaData, create_engine, inspect, text

from . import migrate, storage
from .db import make_engine

log = logging.getLogger(__name__)
FORMAT = 1
LEFT_OUT = {"sessions": "everyone signs in again after a restore, so an old backup can't bring back an ended session"}
VERSION_TABLE = "alembic_version"      # in the header instead
BATCH = 200
LOCK_ID = 7_316_403                    # any fixed number, not migrate._LOCK_ID: one backup at a time on PostgreSQL
FIRST_S, LOOK_S, RETRY_S = 60, 900, 3600       # the scheduler: after a start, between two looks, after a failure
LATE = timedelta(hours=36)             # no good backup for this long is worth a warning
STATUS = "status.json"
_NAME = re.compile(r"fleetmind-(\d{8}T\d{6}Z)-[0-9A-Za-z_]{1,40}-[0-9a-f]{6}\.jsonl\.gz")
_TMP = "fleetmind-backup-"
_failed_here = None                    # the last failure in this process, for when the storage itself is what fails


class BackupError(Exception):
    """The text is safe to log and to show."""


class Damaged(BackupError):
    """The file is not a complete, unchanged backup."""


class Busy(BackupError):
    """Another process is making a backup."""


def _now():
    return datetime.now(timezone.utc)


def _why(e):
    """What went wrong. Other errors can hold an address or a row, so only their kind."""
    return str(e) if isinstance(e, (BackupError, storage.StorageError)) else type(e).__name__


# ---------- where ----------
def backup_dir():
    return Path(os.getenv("BACKUP_DIR") or Path(__file__).resolve().parent / "backups")


def store():
    return storage.open_store("backups", backup_dir(), storage.config("BACKUP_S3_"))


def place(st):
    return "the private bucket" if st.kind == "bucket" else f"the folder {st.folder}"


def _disk_warning(st):
    if st.kind == "disk":
        return "this backup is on the same disk as the app: if the server is lost, so is the backup. Set up a bucket"


def _at(name):
    m = _NAME.fullmatch(name)
    return datetime.strptime(m[1], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc) if m else None


def backups(st=None):
    """[(name, made at, bytes)], newest first. Other files are not ours, and never touched."""
    found = [(i.name, _at(i.name), i.size) for i in (st or store()).list()]
    return sorted((b for b in found if b[1]), key=lambda b: (b[1], b[0]), reverse=True)


@contextmanager
def _folder():
    """A private temporary folder. One that a killed process left behind is deleted a day later."""
    for old in Path(tempfile.gettempdir()).glob(_TMP + "*"):
        try:
            if time.time() - old.stat().st_mtime > 86400:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass
    with tempfile.TemporaryDirectory(prefix=_TMP, ignore_cleanup_errors=True) as d:
        yield Path(d)


# ---------- rows ----------
def _plain(v):
    """A database value as JSON. Dates and decimals as text, which both databases take back."""
    if v is None or isinstance(v, (str, int, float)):
        return v
    if isinstance(v, (datetime, date, clock, Decimal, uuid.UUID)):
        return str(v)
    if isinstance(v, (bytes, memoryview)):
        return {"hex": bytes(v).hex()}
    raise BackupError(f"a column holds a {type(v).__name__}, which backend/backup.py can't save yet")


def _value(v):
    return bytes.fromhex(v["hex"]) if isinstance(v, dict) else v


def _line(data):
    return json.dumps(data, separators=(",", ":")).encode() + b"\n"


class _Sum:
    """Rows and a checksum that doesn't depend on their order: two databases may sort text differently."""
    def __init__(self):
        self.rows, self.sum = 0, 0

    def add(self, line):
        self.rows += 1
        self.sum = (self.sum + int.from_bytes(hashlib.sha256(line).digest())) % (1 << 256)

    def out(self):
        return {"rows": self.rows, "sum": f"{self.sum:064x}"}


def _quoted(con, name):
    return con.dialect.identifier_preparer.quote_identifier(name)


def _tables(con):
    """The tables as they are in this database, those that others refer to first."""
    meta = MetaData()
    meta.reflect(con)
    return [t for t in meta.sorted_tables if t.name != VERSION_TABLE and t.name not in LEFT_OUT]


def _lines(con, table, names=None):
    """Every row as a line of the backup. JSON columns as the text they are, so nothing changes on the way."""
    cols = [table.c[n] for n in names or table.c.keys()]
    what = ", ".join(f"CAST({_quoted(con, c.name)} AS TEXT)" if isinstance(c.type, JSON) else _quoted(con, c.name) for c in cols)
    flags = [i for i, c in enumerate(cols) if isinstance(c.type, Boolean)]       # SQLite has 0 and 1
    rows = con.execution_options(yield_per=BATCH).exec_driver_sql(f"SELECT {what} FROM {_quoted(con, table.name)}")
    for part in rows.partitions():
        for r in part:
            r = [_plain(v) for v in r]
            for i in flags:
                r[i] = None if r[i] is None else bool(r[i])
            yield _line(r)
        time.sleep(0.001)              # in the web server: requests go first


# ---------- the dump ----------
@contextmanager
def _snapshot(engine):
    """A connection that sees the database as it is at one moment, however long the reading takes."""
    if engine.dialect.name == "sqlite":
        with engine.connect() as con:
            con.exec_driver_sql("BEGIN")
            yield con
        return
    # its own connection, so that a running migration is waited for before the snapshot is taken, not after
    with _pg_lock(engine, "SELECT pg_advisory_xact_lock_shared(:n)", migrate._LOCK_ID), engine.connect() as con:
        con = con.execution_options(isolation_level="REPEATABLE READ", postgresql_readonly=True)
        con.execute(text("SET LOCAL statement_timeout = 0"))
        yield con


@contextmanager
def _pg_lock(engine, sql, number):
    """A PostgreSQL lock for as long as the block runs. It ends by itself if this process dies."""
    with engine.connect() as con, con.begin():
        con.execute(text("SET LOCAL idle_in_transaction_session_timeout = 0"))
        if con.scalar(text(sql), {"n": number}) is False:
            raise Busy("another backup is running")
        yield


def dump(engine, path):
    """Write the database to the file `path`; returns what read() returns."""
    with _snapshot(engine) as con, gzip.open(path, "wb", compresslevel=6) as f:
        revision = con.scalar(text(f"SELECT version_num FROM {VERSION_TABLE}")) if inspect(con).has_table(VERSION_TABLE) else None
        if not revision:
            raise BackupError("this is not a FleetMind database (no schema version)")
        tables = _tables(con)
        whole, sums = hashlib.sha256(), {}

        def write(line):
            whole.update(line)
            f.write(line)

        head = {"fleetmind_backup": FORMAT, "revision": revision, "created_at": _now().isoformat(timespec="seconds"),
                "database": engine.dialect.name, "tables": {t.name: list(t.c.keys()) for t in tables}, "left_out": list(LEFT_OUT)}
        write(_line(head))
        for t in tables:
            write(_line({"table": t.name}))
            s = _Sum()
            for line in _lines(con, t):
                s.add(line)
                write(line)
            sums[t.name] = s.out()
        f.write(_line({"end": sums, "sha256": whole.hexdigest()}))
    return head, sums


def _parts(path):
    """("head", header), ("table", name) and ("row", line, values) for each row, ("end", sums). Damaged at the first thing
    that is wrong, so nothing of it counts before "end" came."""
    whole, head, sums, now = hashlib.sha256(), None, {}, None
    try:
        with gzip.open(path, "rb") as f:
            for line in f:
                data = json.loads(line)
                if isinstance(data, dict) and "end" in data:
                    if head is None or list(sums) != list(head["tables"]) or data["sha256"] != whole.hexdigest() \
                            or data["end"] != {k: s.out() for k, s in sums.items()} or f.read(1):
                        raise Damaged("the backup is damaged: the checksum is wrong")
                    yield "end", data["end"]
                    return
                whole.update(line)
                if head is None:
                    if not isinstance(data, dict) or "fleetmind_backup" not in data:
                        raise Damaged("this is not a FleetMind backup")
                    if data["fleetmind_backup"] != FORMAT:
                        raise BackupError("this backup was made by a newer FleetMind: use that version to restore it")
                    head = data
                    yield "head", head
                elif isinstance(data, dict):
                    now = data["table"]
                    if now not in head["tables"] or now in sums:
                        raise Damaged("the backup is damaged: unexpected table")
                    sums[now] = _Sum()
                    yield "table", now
                else:
                    if len(data) != len(head["tables"][now]):
                        raise Damaged("the backup is damaged: unexpected row")
                    sums[now].add(line)
                    yield "row", line, data
    except (OSError, EOFError, zlib.error, ValueError, KeyError, TypeError) as e:
        raise Damaged(f"the backup is damaged or not a backup ({type(e).__name__})") from None
    raise Damaged("the backup is damaged: the end is missing")


def read(path):
    """Read a backup file completely and check it: (header, {table: {"rows", "sum"}})."""
    head = sums = None
    for kind, *data in _parts(path):
        if kind == "head":
            head = data[0]
        elif kind == "end":
            sums = data[0]
    return head, sums


# ---------- making one ----------
@contextmanager
def _one_at_a_time(engine, lock_id=LOCK_ID, name="backup"):
    """Busy if another process is making a backup of this database. retention.py uses it too, with a lock of its own."""
    if engine.dialect.name != "sqlite":
        with _pg_lock(engine, "SELECT pg_try_advisory_xact_lock(:n)", lock_id):
            yield
        return
    con = sqlite3.connect(f"{engine.url.database}.{name}-lock", timeout=0, check_same_thread=False)
    try:
        try:
            con.execute("BEGIN EXCLUSIVE")             # the system frees it if this process dies
        except sqlite3.OperationalError:
            raise Busy("another backup is running") from None
        yield
    finally:
        con.close()


def _status(st):
    try:
        data = json.loads(st.get(STATUS) or b"{}")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _save_status(st, **new):
    st.put(STATUS, json.dumps(_status(st) | new).encode(), "application/json")


def _make(engine, st):
    """Dump, store, read back and check, then delete the old ones."""
    with _folder() as tmp:
        head, sums = dump(engine, tmp / "new")
        name = f"fleetmind-{_now():%Y%m%dT%H%M%SZ}-{head['revision']}-{secrets.token_hex(3)}.jsonl.gz"
        try:
            st.put(name, tmp / "new", "application/gzip")
            if not st.fetch(name, tmp / "back") or read(tmp / "back") != (head, sums):
                raise Damaged("the stored backup is not what was sent")
        except BaseException:
            try:
                st.delete(name)
            except storage.StorageError:
                pass
            raise
        done = {"at": _now().isoformat(timespec="seconds"), "name": name, "bytes": (tmp / "new").stat().st_size,
                "revision": head["revision"], "rows": sum(s["rows"] for s in sums.values()), "tables": len(sums)}
    _save_status(st, last_success=done)
    try:
        done["deleted"] = prune(st, name)
    except storage.StorageError as e:                  # the new backup is good: only the cleaning up has to wait
        log.warning("old backups were not deleted: %s", e)
        done["deleted"] = []
    return done


def create(engine=None, only_if=None):
    """Make a backup now; returns {"name", "at", "bytes", "revision", "rows", "tables", "deleted"}. A failure is kept for
    last_backup() and raised. only_if(store): asked once no other process is at it; None is returned if it says no."""
    global _failed_here
    own, st = engine is None, None
    engine = engine or make_engine()
    try:
        with _one_at_a_time(engine):
            st = store()
            if only_if and not only_if(st):
                return None
            done = _make(engine, st)
        if w := _disk_warning(st):
            log.warning(w)
        return done
    except Busy:
        raise
    except Exception as e:
        _failed_here = {"at": _now().isoformat(timespec="seconds"), "error": _why(e)}
        try:
            _save_status(st or store(), last_failure=_failed_here)
        except Exception as e2:  # noqa: BLE001 - the storage is what fails: _failed_here has it, and the log
            log.warning("the failed backup could not be noted in the storage: %s", _why(e2))
        raise
    finally:
        if own:
            engine.dispose()


# ---------- keeping and deleting ----------
def _number(name, default, low, high=10_000):
    raw = os.getenv(name, "").strip()
    if raw.isdecimal() and low <= int(raw) <= high:
        return int(raw)
    if raw:
        log.warning("%s is not a number from %s to %s: %s is used", name, low, high, default)
    return default


def to_keep(found, daily, weekly):
    """The names to keep of backups(): the newest of each of the last `daily` days and `weekly` weeks that have one."""
    days, weeks = {}, {}
    for name, at, _ in found:                          # newest first
        days.setdefault(at.date(), name)
        weeks.setdefault(at.isocalendar()[:2], name)
    return {*list(days.values())[:daily], *list(weeks.values())[:weekly]}


def prune(st, checked):
    """Delete the old ones. `checked`: the backup that was just read back; it always stays."""
    found = backups(st)
    if checked not in [b[0] for b in found]:
        raise storage.StorageError("the new backup is not in the list, so no old one is deleted")
    keep = to_keep(found, _number("BACKUP_KEEP_DAILY", 14, 1), _number("BACKUP_KEEP_WEEKLY", 8, 0)) | {checked}
    gone = [b[0] for b in found if b[0] not in keep]
    for name in gone:
        st.delete(name)
    return gone


# ---------- every day ----------
def enabled():
    return os.getenv("BACKUP_ENABLED", "").strip() == "1"


def _due(st, now=None):
    """No good backup since the last time it was BACKUP_HOUR?"""
    now = now or _now()
    slot = now.replace(hour=_number("BACKUP_HOUR", 2, 0, 23), minute=0, second=0, microsecond=0)
    slot -= timedelta(days=slot > now)
    try:
        return datetime.fromisoformat(_status(st)["last_success"]["at"]) < slot
    except (KeyError, TypeError, ValueError):
        return True


def run_if_due():
    """The daily backup, if it is time and no other process has made or is making it. Returns create()'s answer or None."""
    try:
        return create(only_if=_due) if _due(store()) else None
    except Busy:
        return None


def _loop(stop):
    wait = FIRST_S
    while not stop.wait(wait):
        wait = LOOK_S
        try:
            if done := run_if_due():
                log.info("daily backup: %s, %s rows, %s bytes", done["name"], done["rows"], done["bytes"])
        except Exception as e:  # noqa: BLE001 - a backup must never stop the app
            log.error("the daily backup FAILED: %s. Next try in %s minutes", _why(e), RETRY_S // 60)
            wait = RETRY_S


def start():
    """Called when the app starts: the daily backup, in its own thread, if BACKUP_ENABLED=1. Returns an Event that stops it."""
    if not enabled():
        return None
    try:
        if w := _disk_warning(store()):
            log.warning("BACKUP_ENABLED, but %s", w)
    except storage.StorageError as e:
        log.error("BACKUP_ENABLED, but backups can't be stored: %s", e)
    stop = threading.Event()
    threading.Thread(target=_loop, args=(stop,), daemon=True, name="backup").start()
    return stop


def last_backup():
    """For a status page. Asks the storage, so not on every request:
    {"enabled", "where": "bucket" | "disk" | None, "warning": text or None, "last_success": {"at", "name", "bytes",
    "revision", "rows", "tables"} or None, "last_failure": {"at", "error"} or None}. Never raises."""
    out = {"enabled": enabled(), "where": None, "warning": None, "last_success": None, "last_failure": _failed_here}
    try:
        st = store()
        out["where"], saved = st.kind, _status(st)
    except Exception as e:  # noqa: BLE001
        return out | {"warning": f"the backup storage can't be read: {_why(e)}"}
    out["last_success"] = saved.get("last_success")
    out["last_failure"] = max((f for f in (_failed_here, saved.get("last_failure")) if f), key=lambda f: f["at"], default=None)
    good = out["last_success"]
    if not good:
        out["warning"] = "there is no backup yet"
    elif _now() - datetime.fromisoformat(good["at"]) > LATE:
        out["warning"] = "the last good backup is more than 36 hours old"
    else:
        out["warning"] = _disk_warning(st)
    return out


# ---------- restoring ----------
def restore(path, url):
    """Fill the EMPTY database at `url` from a backup file. The file is checked first; the rows go in within one
    transaction, are read back and compared, and only then is the database brought to the newest version. Returns
    {"revision", "now", "rows": {table: rows}, "skipped": [tables FleetMind doesn't have], "changed": [tables with another
    number of rows after the upgrade]}."""
    head, sums = read(path)
    revision = head["revision"]
    if revision not in {r.revision for r in ScriptDirectory.from_config(migrate.config()).walk_revisions()}:
        raise BackupError(f"the backup has schema version {revision}, which this FleetMind doesn't know: use a newer one")
    engine = make_engine(url)
    try:
        if inspect(engine).get_table_names():
            raise BackupError("the target database is NOT empty, so nothing was changed. Make a new, empty database")
        try:
            migrate.upgrade(engine, revision)
            with engine.begin() as con:
                skipped = _load(con, path, head, sums)
            _, now = migrate.upgrade(engine)
            with engine.connect() as con:
                after = {t.name: con.scalar(text(f"SELECT count(*) FROM {_quoted(con, t.name)}")) for t in _tables(con)}
        except Exception as e:
            raise BackupError(f"the restore FAILED: {_why(e)}. Don't use this database: make a new, empty one and try "
                              "again") from e
    finally:
        engine.dispose()
    rows = {k: s["rows"] for k, s in sums.items() if k not in skipped}
    return {"revision": revision, "now": now, "rows": rows, "skipped": skipped,
            "changed": [k for k, n in rows.items() if after.get(k) != n]}


def _load(con, path, head, sums):
    tables = {t.name: t for t in _tables(con)}
    skipped = [k for k in head["tables"] if k not in tables]
    for name, t in tables.items():
        if set(head["tables"].get(name, ())) != set(t.c.keys()):
            raise BackupError(f"the table {name} is not the same in the backup and in schema version {head['revision']}")
    for t in reversed(tables.values()):                # what the migrations themselves put in
        con.exec_driver_sql(f"DELETE FROM {_quoted(con, t.name)}")
    insert, batch = None, []

    def flush():
        if batch and insert is not None:
            con.execute(insert, batch)
        batch.clear()

    for kind, *data in _parts(path):
        if kind in ("table", "end"):
            flush()
        if kind == "table":
            name, insert = data[0], None
            if name in tables:
                cols = head["tables"][name]
                insert = text(f"INSERT INTO {_quoted(con, name)} ({', '.join(_quoted(con, c) for c in cols)}) VALUES "
                              f"({', '.join(f':p{i}' for i in range(len(cols)))})")
        elif kind == "row" and insert is not None:
            batch.append({f"p{i}": _value(v) for i, v in enumerate(data[1])})
            if len(batch) >= BATCH:
                flush()
    for name, t in tables.items():
        s = _Sum()
        for line in _lines(con, t, head["tables"][name]):
            s.add(line)
        if s.out() != sums[name]:
            raise BackupError(f"the table {name} did not arrive as it is in the backup")
        if con.dialect.name == "postgresql":
            _reset_sequences(con, t)
    return skipped


def _reset_sequences(con, table):
    """The next new row gets a number after the highest restored one."""
    for c in table.c:
        if isinstance(c.type, Integer):
            seq = con.scalar(text("SELECT pg_get_serial_sequence(:t, :c)"), {"t": _quoted(con, table.name), "c": c.name})
            if seq:
                con.execute(text(f"SELECT setval(:s, COALESCE(max({_quoted(con, c.name)}), 1), count(*) > 0) "
                                 f"FROM {_quoted(con, table.name)}"), {"s": seq})


# ---------- by hand ----------
def _get(st, name, folder):
    if name == "latest":
        found = backups(st)
        if not found:
            raise BackupError(f"there is no backup in {place(st)}")
        name = found[0][0]
    if not _at(name):
        raise BackupError("not the name of a backup; see: python -m backend.backup list")
    if not st.fetch(name, folder / "file"):
        raise BackupError(f"there is no backup {name}")
    return name, folder / "file"


def _print_rows(rows):
    for k, n in rows.items():
        print(f"  {k}: {n}")


def main(argv):
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    cmd, rest = (argv or [""])[0], argv[1:]
    local = Path(rest[1]) if len(rest) == 2 and rest[0] == "--file" else None
    if not (cmd in ("create", "list") and not rest or cmd == "check" and (local or len(rest) < 2)
            or cmd == "restore" and (local or len(rest) == 1)):
        print("python -m backend.backup create | list | check [NAME] | restore NAME|latest   (NAME or --file PATH)")
        return 2
    try:
        if cmd == "create":
            done = create()
            print(f"backup made and checked: {done['name']}\n{done['rows']} rows in {done['tables']} tables, "
                  f"{done['bytes']} bytes, schema version {done['revision']}, in {place(store())}; "
                  f"{len(done['deleted'])} old ones deleted")
        elif cmd == "list":
            st = store()
            found = backups(st)
            for name, at, size in found:
                print(f"{at:%Y-%m-%d %H:%M} UTC  {size:>12} bytes  {name}")
            print(f"{len(found)} backups in {place(st)}")
            if w := _disk_warning(st):
                print(f"WARNING: {w}")
        else:
            url = os.getenv("RESTORE_DATABASE_URL", "").strip()
            if cmd == "restore" and not url:
                raise BackupError("set RESTORE_DATABASE_URL to the address of a new, EMPTY database (DATABASE_URL is not used)")
            with _folder() as tmp:
                name, path = (local.name, local) if local else _get(store(), (rest or ["latest"])[0], tmp)
                head, sums = read(path)
                print(f"{name}: complete, made {head['created_at']}, schema version {head['revision']}")
                if cmd == "check":
                    _print_rows({k: s["rows"] for k, s in sums.items()})
                    return 0
                target = create_engine(migrate.normal_url(url)).url.render_as_string(hide_password=True)
                print(f"restoring into {target}")
                done = restore(path, url)
            _print_rows(done["rows"])
            print(f"restored: row counts and checksums are right; schema version {done['revision']} -> {done['now']}")
            if done["changed"]:
                print(f"the upgrade changed the number of rows in: {', '.join(done['changed'])}")
            if done["skipped"]:
                print(f"WARNING: not restored, because FleetMind has no such tables: {', '.join(done['skipped'])}")
            print("Everyone has to sign in again. The server also needs the same TRACKER_KEY_SECRET as before, or every "
                  "company has to enter its tracker key again. Photos are not part of a backup.")
    except Exception as e:  # noqa: BLE001 - the text of other errors can hold the database's address
        print(f"FAILED: {_why(e)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
