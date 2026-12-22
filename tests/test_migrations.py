"""Migrations: an empty database and an upgrade of an older one both end up at the newest version, on SQLite and on a
real PostgreSQL (see conftest.pg_url), with the old rows still there."""
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

from backend import migrate
from backend.db import Base, Store
from backend.sim import World


class SyncRouter:
    def submit(self, fn):
        fn()


@pytest.fixture(params=["sqlite", "postgresql"])
def url(request, tmp_path):
    if request.param == "sqlite":
        return f"sqlite:///{tmp_path / 'fm.db'}"
    return request.getfixturevalue("pg_url")


def old_database(url):
    """A database as the version before migrations left it: the 0001 tables, some rows, no alembic_version."""
    eng = create_engine(migrate.normal_url(url))
    migrate.upgrade(eng, "0001")
    with eng.begin() as con:
        con.execute(text("DROP TABLE alembic_version"))
        con.execute(text("INSERT INTO orders (id, seq, run, pickup, dropoff, weight, cargo, priority, status, late, "
                         "created_sim, data, updated_at) VALUES ('J101', 101, 'r', 'Riga', 'Ogre', 500, 'timber', "
                         "'normal', 'delivered', false, 360, '{\"id\": \"J101\", \"price_eur\": 90}', 'x')"))
        con.execute(text("INSERT INTO approvals (id, seq, run, event, title, summary, state, created_sim, data, "
                         "updated_at) VALUES ('A5', 5, 'r', 'breakdown', 't', 's', 'approved', 'Day 1', '{}', 'x')"))
        con.execute(text("INSERT INTO decisions (run, log_id, sim_time, agent, kind, text, created_at) "
                         "VALUES ('r', 1, 'Day 1', 'Dispatch Agent', 'decision', 'did it', 'x')"))
        con.execute(text("INSERT INTO users (username, name, role, password_hash, created_at) VALUES "
                         "('admin', 'Alex', 'logistics_admin', 'h', 'x'), ('super', 'Sam', 'superadmin', 'h', 'x')"))
        con.execute(text("INSERT INTO settings (key, value, updated_at) VALUES ('company_name', '{\"v\": \"Mine\"}', 'x')"))
        con.execute(text("INSERT INTO truck_assignments (username, vehicle_id) VALUES ('employee', 'LV-T01')"))
        con.execute(text("INSERT INTO invoices (number, company, seq, order_id, data, created_at) VALUES "
                         "('FM-2026-0001', 'default', 1, 'J101', '{\"number\": \"FM-2026-0001\"}', 'x')"))
    return eng


def assert_matches_models(engine):
    insp = inspect(engine)
    for table in Base.metadata.sorted_tables:
        have = {c["name"]: c for c in insp.get_columns(table.name)}
        assert set(have) == {c.name for c in table.columns}, table.name
        assert set(insp.get_pk_constraint(table.name)["constrained_columns"]) == {c.name for c in table.primary_key}, table.name
        for c in table.columns:
            assert have[c.name]["nullable"] == c.nullable, f"{table.name}.{c.name}"


def test_a_fresh_database_gets_every_table(url):
    s = Store(url)
    assert migrate.current(s.engine) == migrate.head()
    assert_matches_models(s.engine)
    assert migrate.upgrade(s.engine) == (migrate.head(), migrate.head()), "starting again changes nothing"


def test_an_older_database_is_upgraded_and_keeps_its_rows(url):
    old_database(url).dispose()
    s = Store(url)
    assert migrate.current(s.engine) == migrate.head()
    assert_matches_models(s.engine)
    assert s.get_order("J101")["data"]["price_eur"] == 90
    assert s.next_seq() == (101, 5)
    assert s.get_user("admin")["name"] == "Alex"
    assert all((u["status"], u["must_change_password"]) == ("active", False) for u in map(s.get_user, ("admin", "super")))
    assert s.get_settings({"company_name": "?"})["company_name"] == "Mine"
    assert s.trucks_for("employee") == ["LV-T01"]
    assert [i["number"] for i in s.invoices("default")] == ["FM-2026-0001"]
    assert s.history("decisions")[0]["text"] == "did it"
    s.add_memory("assign", "Dispatch Agent", "x", "y")             # numbering of new rows still works
    assert s.create_invoice("J102", "default", lambda seq: {"number": f"FM-2026-{seq:04d}"})[0]["number"] == "FM-2026-0002"


def test_a_sqlite_file_is_copied_before_it_is_changed(tmp_path):
    url = f"sqlite:///{tmp_path / 'fm.db'}"
    old_database(url).dispose()
    Store(url)
    copy = tmp_path / f"fm.db.before-{migrate.head()}"
    con = sqlite3.connect(copy)
    assert con.execute("SELECT count(*) FROM orders").fetchone() == (1,)
    con.close()


def test_the_store_works_the_same_on_both(url):
    s = Store(url)
    w = World(seed=7)
    w.router = SyncRouter()
    for _ in range(60):
        w.tick(2.0)
    jid = next(iter(w.jobs))
    w.jobs[jid]["customer"], w.jobs[jid]["cargo"] = "Bad\x00name", "x" * 200     # PostgreSQL refuses both as they are
    s.sync(w)
    assert len(s.history("orders", limit=1000)) == len(w.jobs)
    row = s.get_order(jid)
    assert row["data"]["customer"] == "Badname" and row["cargo"] == "x" * 80
    assert s.history("decisions") and s.sync(w) == 0


def test_host_style_addresses_use_psycopg():
    for given in ("postgres://u:p@h/db", "postgresql://u:p@h/db"):
        assert migrate.normal_url(given) == "postgresql+psycopg://u:p@h/db"
    assert migrate.normal_url("sqlite:///x.db") == "sqlite:///x.db"
    assert Path(migrate.config().get_main_option("script_location")).is_dir()
