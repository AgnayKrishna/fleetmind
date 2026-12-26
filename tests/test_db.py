"""SQLite storage: orders, approvals, agent decisions and GTM leads survive a restart.
Run: AGENT_MODE=rules python -m pytest tests
Routing is replaced by straight lines so no test calls OSRM."""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, event  # noqa: E402

from backend import db, services  # noqa: E402

services.get_routes = lambda a, b, alternatives=False, **kw: [services._straight_route(a, b)] * (2 if alternatives else 1)

from backend.db import Store  # noqa: E402
from backend.gtm import GtmAgent  # noqa: E402
from backend.sim import World  # noqa: E402


class SyncRouter:
    def submit(self, fn):
        fn()


def fresh_url():
    return f"sqlite:///{Path(tempfile.mkdtemp(prefix='fleetmind-db-')) / 'fm.db'}"


def make_world(store=None):
    js, aps = store.next_seq() if store else (100, 0)
    w = World(seed=7, job_seq=js, appr_seq=aps)
    w.router = SyncRouter()
    return w


def test_orders_and_decisions_survive_restart():
    url = fresh_url()
    s1 = Store(url)
    w = make_world(s1)
    for _ in range(240):
        w.tick(2.0)
    s1.sync(w)
    orders = s1.history("orders", limit=1000)
    assert len(orders) == len(w.jobs)
    assert {o["id"] for o in orders} == set(w.jobs)
    assert any(o["status"] != "pending" for o in orders)
    decisions = s1.history("decisions", limit=1000)
    assert any(d["agent"] == "Dispatch Agent" and d["kind"] == "decision" for d in decisions)
    assert s1.sync(w) == 0                                   # nothing changed, nothing written

    # restart: new store on the same file, new world continues the numbering
    s2 = Store(url)
    assert len(s2.history("orders", limit=1000)) == len(orders)
    w2 = make_world(s2)
    assert not set(w2.jobs) & set(w.jobs)
    s2.sync(w2)
    assert len(s2.history("orders", limit=1000)) == len(orders) + len(w2.jobs)


def test_reading_goes_on_while_someone_saves():
    """SQLite's default mode makes every reader wait for each commit: the slowest thing in the load test."""
    s = Store(fresh_url())
    engines = [s.engine, Store(s.engine.url.render_as_string()).engine]            # also after a restart
    for engine in engines:
        with engine.connect() as a, engine.connect() as b:
            for con in (a, b):
                assert con.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
                assert con.exec_driver_sql("PRAGMA synchronous").scalar() == 2, "FULL: on the disk before the app says ok"
    with sqlite3.connect(s.engine.url.database, timeout=0) as other:
        other.execute("BEGIN EXCLUSIVE")                       # as strong as the lock of a commit
        assert s.next_seq() == (0, 0) and s.is_active()
        other.rollback()
    other.close()


def test_the_app_starts_when_wal_can_not_be_switched_on(caplog):
    s = Store(fresh_url())
    path = s.engine.url.database
    s.engine.dispose()
    con = sqlite3.connect(path)
    assert con.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",)
    con.execute("BEGIN")
    con.execute("SELECT * FROM companies").fetchall()          # another program is reading the file
    engine = create_engine(f"sqlite:///{path}", connect_args={"timeout": 0})
    db._use_wal(engine)
    assert "WAL mode could not be switched on" in caplog.text
    con.close()
    db._use_wal(engine)
    with engine.connect() as c:
        assert c.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"
    engine.dispose()


def test_the_saved_day_is_written_without_reading_it_back(request):
    for url in (fresh_url(), request.getfixturevalue("pg_url")):
        s = Store(url)
        s.take_over()
        w, seen = make_world(s), []
        s.sync(w)
        event.listen(s.engine, "before_cursor_execute", lambda c, cur, sql, *a: seen.append(sql))
        w.send_message("LV-T01", "hello")
        s.sync(w)
        assert any("INTO world_parts" in q for q in seen)
        assert not any(q.startswith("SELECT") and "world_parts" in q for q in seen)
        assert "hello" in s.part("messages"), "the row that was there is replaced"
        s.engine.dispose()


def test_order_status_changes_are_saved():
    s = Store(fresh_url())
    w = make_world(s)
    s.sync(w)
    jid = next(iter(w.jobs))
    w.jobs[jid]["status"], w.jobs[jid]["vehicle"] = "assigned", "LV-T01"
    assert s.sync(w) >= 1
    row = next(o for o in s.history("orders", limit=1000) if o["id"] == jid)
    assert row["status"] == "assigned" and row["vehicle"] == "LV-T01" and row["data"]["id"] == jid


def test_pending_approvals_expire_on_restart_and_decisions_are_kept():
    url = fresh_url()
    s1 = Store(url)
    w = make_world(s1)
    for aid, state in (("A1", "pending"), ("A2", "approved")):
        w.approvals[aid] = {"id": aid, "event": "breakdown", "title": f"Test {aid}", "summary": "s",
                            "options": [{"id": "x", "label": "X"}], "recommended": "x", "state": state,
                            "created": "Day 1 06:10", "notes": {}, "apply": lambda o: None, "fallback": None,
                            "decision": "x" if state == "approved" else None}
    s1.sync(w)
    assert {a["id"]: a["state"] for a in s1.history("approvals")} == {"A1": "pending", "A2": "approved"}
    s2 = Store(url)
    assert {a["id"]: a["state"] for a in s2.history("approvals")} == {"A1": "expired", "A2": "approved"}
    assert s2.next_seq()[1] == 2
    assert make_world(s2).seq["appr"] == 2                   # the next approval will be A3


def test_gtm_leads_seeded_and_status_survives_restart():
    url = fresh_url()
    w = make_world()
    g1 = GtmAgent(w, Store(url))
    assert g1.leads and g1.sample, "without the real list, the made-up companies are used"
    assert all(lead["email"].endswith("@example.com") for lead in g1.leads)
    lid = g1.leads[0]["id"]
    assert g1.set_status(lid, "sent")["ok"]
    assert g1.demo_opened(lid)["counted"]
    g2 = GtmAgent(w, Store(url))
    assert [lead["id"] for lead in g2.leads] == [lead["id"] for lead in g1.leads]
    row = next(r for r in g2.snapshot()["leads"] if r["id"] == lid)
    assert row["status"] == "sent" and row["opens"] == 1


def test_the_real_leads_file_wins_and_hides_the_sample(tmp_path, monkeypatch):
    from backend import gtm
    url = fresh_url()
    assert GtmAgent(make_world(), Store(url)).sample
    real = tmp_path / "leads.json"
    real.write_text('{"leads": [{"id": "real-one", "name": "Real One", "city": "Riga", "website": "https://example.org",'
                    ' "email": "a@example.org", "source_url": "", "focus": "Own fleet"}]}', encoding="utf-8")
    monkeypatch.setattr(gtm, "LEADS_FILE", real)
    g = GtmAgent(make_world(), Store(url))
    assert not g.sample and [lead["id"] for lead in g.leads] == ["real-one"]


def test_real_sales_data_is_not_in_git():
    import subprocess
    root = Path(__file__).resolve().parent.parent
    tracked = subprocess.run(["git", "-C", str(root), "ls-files", "docs/leads.json", "backend/gtm_leads.local.json",
                              "backend/gtm_drafts.json", "backend/gtm_drafts.local.json", "backend/gtm_state.json"], capture_output=True, text=True)
    assert tracked.stdout.strip() == ""


def test_history_endpoint():
    from backend.app import app
    client = TestClient(app)
    client.post("/api/auth/login", json={"username": "admin", "password": "fleetmind-admin"})
    r = client.get("/api/history/orders?limit=5")
    assert r.status_code == 200 and r.json()["ok"] and 0 < len(r.json()["orders"]) <= 5
    assert client.get("/api/history/decisions").status_code == 200
    assert client.get("/api/history/approvals?status=pending").status_code == 200
    assert client.get("/api/history/nope").status_code == 404


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
