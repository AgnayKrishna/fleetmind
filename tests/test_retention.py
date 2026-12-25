"""The daily retention job: each company's own period, what is never deleted, twice and with two processes, SQLite and
PostgreSQL."""
import time
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from backend import backup, photos, retention, storage
from backend.db import (AiCall, Approval, AuditEntry, Company, Decision, Invoice, Location, Login, Order, Setting, Store, User)

DAY = 86400
NOW = time.time()
JPEG = b"\xff\xd8\xff\xe0" + b"x" * 60


def iso(days_ago):
    return datetime.fromtimestamp(NOW - days_ago * DAY, UTC).isoformat(timespec="seconds")


@pytest.fixture(params=["sqlite", "postgres"])
def store(request, tmp_path):
    url = f"sqlite:///{(tmp_path / 'r.db').as_posix()}" if request.param == "sqlite" else request.getfixturevalue("pg_url")
    st = Store(url)
    for cid in ("short", "long"):
        st.add_company(cid, cid, "live")
    yield st
    st.engine.dispose()


def add(st, *rows):
    with Session(st.engine) as s, s.begin():
        s.add_all(rows)


def count(st, model, *where):
    with Session(st.engine) as s:
        return s.scalar(select(func.count()).select_from(model).where(*where))


def places(st, cid):
    with Session(st.engine) as s:
        return sorted(round((NOW - at) / DAY) for at in s.scalars(select(Location.at).where(Location.company == cid)))


def order(cid, jid, days_ago, status="delivered", **data):
    return Order(company=cid, id=jid, seq=1, run="r", pickup="A", dropoff="B", weight=1, cargo="c", priority="normal",
                 status=status, vehicle="V1", late=False, created_sim=0, delivered_sim=1, data=data, updated_at=iso(days_ago))


def test_every_company_has_its_own_location_period(store, monkeypatch):
    real = store.delete_locations_before
    monkeypatch.setattr(store, "delete_locations_before", lambda *a, **k: real(*a, **k, batch=3))      # more than one batch
    ages = (1, 20, 40, 89, 91, 200, 300, 400)
    for cid in ("default", "short", "long"):
        add(store, *[Location(company=cid, vehicle="V1", at=NOW - d * DAY, lat=56.9, lon=24.1) for d in ages])
    store.for_company("short").set_setting("location_days", 30)
    store.for_company("long").set_setting("location_days", 365)
    done = retention.run(store, NOW)
    assert done["locations"] == 4 + 6 + 1
    assert (places(store, "default"), places(store, "short"), places(store, "long")) == (
        [1, 20, 40, 89], [1, 20], [1, 20, 40, 89, 91, 200, 300])
    assert not any(retention.run(store, NOW).values()), "a second time changes nothing"


@pytest.mark.parametrize("saved", [0, -5, 9999, True, "30", None])
def test_a_damaged_period_means_the_default(tmp_path, saved):
    st = Store(f"sqlite:///{(tmp_path / 'd.db').as_posix()}")
    add(st, *[Location(company="default", vehicle="V1", at=NOW - d * DAY, lat=1, lon=1) for d in (1, 89, 91)])
    st.set_setting("location_days", saved)
    retention.run(st, NOW)
    assert places(st, "default") == [1, 89]
    st.engine.dispose()


def test_what_goes_and_what_stays(store):
    old, new = NOW - 400 * DAY, NOW - 10 * DAY

    def entry(at, action="user.change", ip=None):
        return AuditEntry(at=at, company="short", username="u", role="driver", kind="user", action=action, target="", details="",
                          money=False, ip=ip)

    def call(at):
        return AiCall(company="short", day=datetime.fromtimestamp(at, UTC).date().isoformat(), at=at, reason="x", model="m",
                      input_tokens=1, output_tokens=1, cost_usd=0, ms=1, outcome="used")

    def said(days_ago):
        return Decision(company="short", run="r", log_id=1, sim_time="", agent="a", kind="decision", text="t", created_at=iso(days_ago))

    def approval(seq, state, days_ago):
        return Approval(company="short", id=f"A{seq}", seq=seq, run="r", event="", title="", summary="", state=state, created_sim="",
                        data={}, updated_at=iso(days_ago))
    add(store, entry(old), entry(old, "company.delete"), entry(NOW - 100 * DAY, ip="192.0.2.1"), entry(new, ip="192.0.2.2"),
        call(old), call(new), said(400), said(10), approval(1, "approved", 400), approval(2, "pending", 400),
        approval(3, "rejected", 400), order("short", "J1", 4000),
        Invoice(company="short", number="F1", seq=1, order_id="J1", data={}, created_at=iso(4000)),
        Login(token_hash="old", username=None, company="short", created_at=old, seen_at=old, expires_at=old + 1),
        Login(token_hash="new", username=None, company="short", created_at=NOW, seen_at=NOW, expires_at=NOW + 999),
        *[User(company="short", username=n, name=n, role="driver", password_hash="x", status=s, created_at=iso(4000),
               must_change_password=False) for n, s in (("here", "active"), ("off", "disabled"))])
    st = store.for_company("short")
    st.set_setting("telegram_links", {"1": "here", "2": "off", "3": "gone"})
    st.set_setting("telegram_langs", {"here": "lv", "gone": "ru"})
    st.set_setting("telegram_chats", {"1": {"a": 1}, "3": {"a": 1}})
    done = retention.run(store, NOW)
    assert None not in done.values()
    with Session(store.engine) as s:
        assert [(a.action, a.ip) for a in s.scalars(select(AuditEntry).order_by(AuditEntry.id))] == [
            ("company.delete", None), ("user.change", None), ("user.change", "192.0.2.2")]
        assert {a.id for a in s.scalars(select(Approval))} == {"A2", "A3"}, "an open one, and the last number"
        assert [x.token_hash for x in s.scalars(select(Login))] == ["new"]
    assert (count(store, AiCall), count(store, Decision), count(store, Order), count(store, Invoice), count(store, User)) == (1, 1, 1, 1, 2)
    assert st.get_settings({"telegram_links": 0, "telegram_langs": 0, "telegram_chats": 0}) == {
        "telegram_links": {"1": "here"}, "telegram_langs": {"here": "lv"}, "telegram_chats": {"1": {"a": 1}}}


def test_old_photos_and_receivers_go_the_order_stays(store):
    pid = photos.save("short", "J1", JPEG, "jpg")
    kept = photos.save("short", "J2", JPEG, "jpg")
    proof = {"receiver": "Some One", "note": "left at the door", "signed": True}
    add(store, order("short", "J1", 366, photos=[{"id": pid, "kind": "jpg"}], proof=proof, price_eur=5),
        order("short", "J2", 300, photos=[{"id": kept, "kind": "jpg"}], proof=proof))
    assert retention.run(store, NOW)["photos"] == 1
    st = store.for_company("short")
    assert st.get_order("J1")["data"] == {"photos": [], "proof": {"receiver": None, "note": None, "signed": True}, "price_eur": 5}
    assert st.get_order("J2")["data"]["proof"] == proof
    assert photos.load("short", "J1", pid, "jpg") is None and photos.load("short", "J2", kept, "jpg")


def test_a_rule_that_fails_does_not_stop_the_others(store, monkeypatch, caplog):
    pid = photos.save("short", "J1", JPEG, "jpg")
    add(store, order("short", "J1", 400, photos=[{"id": pid, "kind": "jpg"}]),
        Location(company="short", vehicle="V1", at=NOW - 100 * DAY, lat=1, lon=1))

    def down(*_):
        raise storage.StorageError("SECRET-ADDRESS")
    with monkeypatch.context() as m:
        m.setattr(photos, "delete", down)
        done = retention.run(store, NOW)
    assert done["photos"] is None and done["locations"] == 1 and "SECRET-ADDRESS" not in caplog.text
    assert store.for_company("short").get_order("J1")["data"]["photos"], "still in the list, so the next run finds it"
    assert retention.run(store, NOW)["photos"] == 1


def test_two_processes_one_at_a_time(store):
    other = Store(store.engine.url.render_as_string(hide_password=False))           # its own connections, like another process
    try:
        with backup._one_at_a_time(other.engine, retention.LOCK_ID, "retention"):
            with pytest.raises(backup.Busy):
                retention.run(store, NOW)
            with backup._one_at_a_time(store.engine):
                pass                                                                 # a backup has a lock of its own
        assert None not in retention.run(store, NOW).values(), "free again"
    finally:
        other.engine.dispose()


class Stop:
    """Counts the waits instead of waiting."""
    def __init__(self, rounds):
        self.rounds, self.waits = rounds, []

    def wait(self, s):
        self.waits.append(s)
        return len(self.waits) > self.rounds


def test_the_loop_runs_once_a_day_and_tries_again_after_a_failure(monkeypatch):
    results = [{"a": None}, RuntimeError("x"), {"a": 1}, {"a": 1}]
    ran = []

    def run(_store):
        ran.append(1)
        r = results[len(ran) - 1]
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(retention, "run", run)
    clock = iter([datetime(2026, 5, 1, 12, tzinfo=UTC)] * 4 + [datetime(2026, 5, 2, 2, 59, tzinfo=UTC), datetime(2026, 5, 2, 3, tzinfo=UTC)])
    stop = Stop(6)
    retention._loop(None, stop, now=lambda: next(clock))
    assert len(ran) == 4                      # failed, failed, done; not again at 12:00 or 02:59, but at 03:00
    assert stop.waits[1:3] == [retention.RETRY_S] * 2


def test_it_can_be_turned_off(monkeypatch):
    monkeypatch.setenv("RETENTION_ENABLED", "0")
    assert retention.start(None) is None


def test_the_database_needs_no_change_for_it(store):
    """The status "deleting" and the period fit the columns there are, so this feature has no migration."""
    with Session(store.engine) as s, s.begin():
        s.execute(update(Company).where(Company.id == "short").values(status="deleting"))
    assert {c["id"]: c["status"] for c in store.companies()}["short"] == "deleting"
    store.for_company("long").set_setting("location_days", 365)
    assert count(store, Setting, Setting.key == "location_days") == 1
