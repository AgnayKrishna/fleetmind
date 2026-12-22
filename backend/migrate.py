"""Database migrations (Alembic). The app runs upgrade() at start-up; by hand:  python -m backend.migrate

New schema change = a new file in backend/migrations/versions with the next number. Never edit an old one.

- An empty database gets every migration.
- A database made before migrations existed (it has tables but no alembic_version) is marked as revision 0001, then
  gets the rest.
- A SQLite file with data is copied to <file>.before-<revision> first, because SQLite can't always undo a half-done
  change. PostgreSQL runs all of it in one transaction, under a lock, so two starting servers can't clash.
"""
import os
import shutil
import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

BASELINE = "0001"
_LOCK_ID = 7_316_402          # any fixed number: the PostgreSQL advisory lock for FleetMind migrations


def normal_url(url):
    """Hosts hand out postgres:// or postgresql:// addresses; SQLAlchemy needs to be told to use psycopg 3."""
    for old in ("postgres://", "postgresql://"):
        if url.startswith(old):
            return "postgresql+psycopg://" + url[len(old):]
    return url


def config():
    c = Config()
    c.set_main_option("script_location", str(Path(__file__).resolve().parent / "migrations"))
    return c


def head():
    return ScriptDirectory.from_config(config()).get_current_head()


def current(engine):
    with engine.connect() as con:
        return MigrationContext.configure(con).get_current_revision()


def _back_up_sqlite(engine, revision):
    """A consistent copy (sqlite3's own backup, so a write in progress can't spoil it). Kept once per revision."""
    path = engine.url.database
    if not path or path == ":memory:" or not Path(path).is_file():
        return None
    copy = Path(f"{path}.before-{revision}")
    if copy.exists():
        return copy
    tmp = Path(f"{copy}.part")
    src, dst = sqlite3.connect(path), sqlite3.connect(tmp)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    shutil.move(tmp, copy)
    return copy


def upgrade(engine, to="head"):
    """Bring the database to the newest version. Returns (revision before, revision after)."""
    cfg = config()
    target = head() if to == "head" else to
    before = current(engine)
    if before == target:
        return before, before
    tables = set(inspect(engine).get_table_names())
    sqlite = engine.dialect.name == "sqlite"
    if sqlite and "orders" in tables:
        _back_up_sqlite(engine, target)
    with engine.connect() as con:
        if sqlite:
            con.execute(text("PRAGMA foreign_keys=OFF"))
            con.commit()
        with con.begin():
            if not sqlite:
                con.execute(text("SELECT pg_advisory_xact_lock(:n)"), {"n": _LOCK_ID})
            cfg.attributes["connection"] = con
            now = MigrationContext.configure(con).get_current_revision()      # again: another server may have done it
            if now is None and "orders" in tables:
                have = {c["name"] for c in inspect(con).get_columns("approvals")}
                if "decided_by" not in have:              # made by a version before 30 November 2026
                    con.execute(text("ALTER TABLE approvals ADD COLUMN decided_by VARCHAR(120)"))
                command.stamp(cfg, BASELINE)
            command.upgrade(cfg, target)
    return before, current(engine)


if __name__ == "__main__":
    from sqlalchemy import create_engine

    from .db import DEFAULT_URL
    eng = create_engine(normal_url(os.getenv("DATABASE_URL") or DEFAULT_URL))
    a, b = upgrade(eng)
    print(f"database: {a or 'empty'} -> {b}")
