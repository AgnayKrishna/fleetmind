"""How long data is kept, and the daily job that deletes what is older. Export and deletion on request: privacy.py.

PERIODS is the one place where a period is set. None of them is legal advice: every one marked "lawyer" NEEDS A LAWYER'S
CHECK before real drivers are tracked (legal/README.md, DEPLOY.md "Data retention"). Deleted data stays in the backups
until those are deleted too, about 8 weeks (backup.py).

The job runs in its own thread, once a day from 03:00 UTC, a small batch at a time, so requests go first. Two processes
during a deploy: one at a time (the same kind of lock as a backup), and doing it twice changes nothing. A rule that fails
is logged and doesn't stop the others. RETENTION_ENABLED=0 turns the job off.
"""
import json
import logging
import os
import threading
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from . import backup, photos
from .db import (DEFAULT_COMPANY, AiCall, AiDay, Approval, AuditEntry, AutonomyEvent, Company, Decision, Login, Order, ReportEvent, Setting,
                 User, WorldPart, _now)
from .tenants import UNDO_DAYS, UNDO_PART

log = logging.getLogger(__name__)
NO_LIMIT = None

# what: (days, needs a lawyer's check). NO_LIMIT: the job never deletes it.
PERIODS = {
    "locations": (90, True),            # live GPS history; each company sets its own (setting location_days, 1 to 365)
    "photos": (365, True),              # delivery photos, and with them the receiver's name and the driver's delivery note,
                                        # counted from the delivery. "signed: yes" stays: a drawn signature is never stored
    "login_addresses": (90, True),      # the network address in the audit log
    "audit_log": (365, True),           # except that a company was deleted
    "ai_calls": (365, True),            # which calls to Claude were made and what they cost; never what was said
    "decisions": (365, True),           # the decision log, decided approvals, and the figures of the weekly reports
    "sessions": (0, False),             # signed-out ones go at once, expired ones (12 h) with the next job
    "telegram": (0, False),             # the link goes when it is cut or the account is disabled; the job takes leftovers
    "invoices": (NO_LIMIT, True),       # accounting law sets a minimum: never deleted by the job ...
    "orders": (NO_LIMIT, True),         # ... nor what an invoice is based on: orders, fuel card rows, odometer readings
    "accounts": (NO_LIMIT, True),       # until the company admin deletes a driver, or FleetMind the company
}

BATCH, PAUSE_S = 500, 0.02
LOCK_ID = 7_316_404                     # any fixed number, not migrate's or backup's
HOUR = 3                                # UTC, after the daily backup (02:00)
FIRST_S, LOOK_S, RETRY_S = 300, 900, 3600


def days(what):
    return PERIODS[what][0]


def _before(what, now):
    return now - days(what) * 86400


def _iso(ts):
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")


# ---------------- small batches ----------------
def _pages(store, model, *where):
    """Lists of ids of the rows that fit, a batch at a time."""
    last = None
    while True:
        q = select(model.id).where(*where, *([] if last is None else [model.id > last]))
        with Session(store.engine) as s:
            ids = list(s.scalars(q.order_by(model.id).limit(BATCH)))
        if not ids:
            return
        yield ids
        last = ids[-1]
        time.sleep(PAUSE_S)


def _do(store, statement):
    with store.wlock, store.engine.begin() as con:
        return con.execute(statement).rowcount


def _delete(store, model, *where):
    return sum(_do(store, delete(model).where(model.id.in_(ids))) for ids in _pages(store, model, *where))


# ---------------- the rules ----------------
def _locations(store, now):
    n = 0
    with Session(store.engine) as s:
        companies = list(s.scalars(select(Company.id)))
        own = {r.company: (r.value or {}).get("v") for r in s.scalars(select(Setting).where(Setting.key == "location_days"))}
    for cid in companies:
        keep = own.get(cid)
        if isinstance(keep, bool) or not isinstance(keep, int) or not 1 <= keep <= 365:
            keep = days("locations")
        n += store.delete_locations_before(now - keep * 86400, company=cid)
    return n


def _photos(store, now):
    """The files first, then their list on the order: after a crash in between, the next job does it again. An order that
    old isn't in a running world any more (snapshot.KEEP_DELIVERED_MIN)."""
    before, last, n = _iso(_before("photos", now)), ("", ""), 0
    while True:
        with Session(store.engine) as s:
            rows = s.execute(select(Order.company, Order.id, Order.data).where(
                (Order.company > last[0]) | ((Order.company == last[0]) & (Order.id > last[1])),
                Order.status == "delivered", Order.updated_at < before).order_by(Order.company, Order.id).limit(BATCH)).all()
        if not rows:
            return n
        for cid, jid, data in rows:
            metas, proof = data.get("photos") or [], data.get("proof") or {}
            if not metas and not proof.get("receiver") and not proof.get("note"):
                continue
            for m in metas:
                photos.delete(cid, jid, m.get("id"), m.get("kind"))
            new = data | {"photos": []} | ({"proof": proof | {"receiver": None, "note": None}} if proof else {})
            _do(store, update(Order).where(Order.company == cid, Order.id == jid).values(data=new))
            n += len(metas)
        last = rows[-1][:2]
        time.sleep(PAUSE_S)


def _addresses(store, now):
    a = AuditEntry
    return sum(_do(store, update(a).where(a.id.in_(ids)).values(ip=None))
               for ids in _pages(store, a, a.at < _before("login_addresses", now), a.ip.is_not(None)))


def _audit(store, now):
    a = AuditEntry
    return _delete(store, a, a.at < _before("audit_log", now), a.action != "company.delete")


def _ai_calls(store, now):
    before = _before("ai_calls", now)
    _do(store, delete(AiDay).where(AiDay.day < _iso(before)[:10]))
    return _delete(store, AiCall, AiCall.at < before)


def _decisions(store, now):
    before = _iso(_before("decisions", now))
    n = sum(_delete(store, m, m.created_at < before) for m in (Decision, AutonomyEvent, ReportEvent))
    # the newest approval of a company stays: the numbering goes on from it (Store.next_seq)
    ap, newest = Approval, select(Approval.company, func.max(Approval.seq).label("seq")).group_by(Approval.company).subquery()
    with Session(store.engine) as s:
        old = s.execute(select(ap.company, ap.id).join(newest, newest.c.company == ap.company).where(
            ap.state != "pending", ap.updated_at < before, ap.seq < newest.c.seq)).all()
    by_company = {}
    for cid, aid in old:
        by_company.setdefault(cid, []).append(aid)
    for cid, ids in by_company.items():
        for i in range(0, len(ids), BATCH):
            n += _do(store, delete(ap).where(ap.company == cid, ap.id.in_(ids[i:i + BATCH])))
            time.sleep(PAUSE_S)
    return n


def _sessions(store, now):
    return _do(store, delete(Login).where(Login.expires_at <= now))


def _telegram(store, now):
    """Links, languages and chat states whose account is gone or disabled."""
    n = 0
    with Session(store.engine) as s:
        linked = list(s.scalars(select(Setting.company).where(Setting.key.in_(("telegram_links", "telegram_langs"))).distinct()))
    for cid in linked:
        with store.wlock, Session(store.engine) as s, s.begin():
            people = set(s.scalars(select(User.username).where(User.company == cid, User.status == "active")))
            # FleetMind's staff belong to no company: their language is kept in the first one (app._lang_home)
            speak = people | set(s.scalars(select(User.username).where(User.company.is_(None), User.status == "active"))
                                 if cid == DEFAULT_COMPANY else ())
            rows = {k: s.get(Setting, (cid, k), with_for_update=True) for k in ("telegram_links", "telegram_langs", "telegram_chats")}
            saved = {k: (r.value or {}).get("v") or {} for k, r in rows.items() if r}
            links = {c: u for c, u in saved.get("telegram_links", {}).items() if u in people}
            good = {"telegram_links": links, "telegram_langs": {u: x for u, x in saved.get("telegram_langs", {}).items() if u in speak},
                    "telegram_chats": {c: x for c, x in saved.get("telegram_chats", {}).items() if c in links}}
            for k, v in saved.items():
                if good[k] != v:
                    n += len(v) - len(good[k])
                    rows[k].value, rows[k].updated_at = {"v": good[k]}, _now()
    return n


def _sample_fleets(store, now):
    """What "Replace the sample fleet" kept for its undo, once that is over (it can hold drivers' names)."""
    n = 0
    with Session(store.engine) as s:
        saved = s.execute(select(WorldPart.company, WorldPart.data).where(WorldPart.part == UNDO_PART)).all()
    for cid, text in saved:
        if json.loads(text)["at"] <= now - UNDO_DAYS * 86400:
            n += _do(store, delete(WorldPart).where(WorldPart.company == cid, WorldPart.part == UNDO_PART, WorldPart.data == text))
    return n


RULES = {"locations": _locations, "photos": _photos, "login_addresses": _addresses, "audit_log": _audit, "ai_calls": _ai_calls,
         "decisions": _decisions, "sessions": _sessions, "telegram": _telegram, "sample_fleets": _sample_fleets}


# ---------------- every day ----------------
def run(store, now=None):
    """Every rule once: {rule: rows deleted or changed, None if it failed}. backup.Busy if another process is at it.
    now: seconds since 1970, for the tests."""
    now, done = time.time() if now is None else now, {}
    with backup._one_at_a_time(store.engine, LOCK_ID, "retention"):
        for what, rule in RULES.items():
            try:
                done[what] = rule(store, now)
            except Exception as e:  # noqa: BLE001 - the others still run; its text could hold a row
                log.error("data retention: %s FAILED (%s); tried again later", what, type(e).__name__)
                done[what] = None
    return done


def enabled():
    return os.getenv("RETENTION_ENABLED", "").strip().lower() not in ("0", "false", "no", "off")


def _loop(store, stop, now=lambda: datetime.now(UTC)):
    wait, last = FIRST_S, None
    while not stop.wait(wait):
        wait, day = LOOK_S, (now() - timedelta(hours=HOUR)).date()
        if day == last:
            continue
        try:
            done = run(store)
            if None in done.values():
                wait = RETRY_S
                continue
            last = day
            log.info("data retention: %s", ", ".join(f"{k} {n}" for k, n in done.items() if n) or "nothing was too old")
        except backup.Busy:
            last = day                                   # the other process does it
        except Exception as e:  # noqa: BLE001 - it must never stop the app
            log.error("data retention FAILED (%s); tried again in %s minutes", type(e).__name__, RETRY_S // 60)
            wait = RETRY_S


def start(store):
    """Called when the app starts. Returns an Event that stops it, or None if it is turned off."""
    if not enabled():
        log.warning("RETENTION_ENABLED=0: old data is not deleted")
        return None
    stop = threading.Event()
    threading.Thread(target=_loop, args=(store, stop), daemon=True, name="retention").start()
    return stop
