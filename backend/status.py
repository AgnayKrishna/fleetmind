"""The health check for the host, the status page for FleetMind staff, and the "System" line in a company's settings.

GET /api/health       public: does the database answer? {"ok"} with 200 or 503, and nothing else. Only the database counts:
                      a restart doesn't bring back a map provider, Claude or Telegram.
GET /api/status       super admin only: everything about this server
GET /api/status/mine  company admin: their own trackers, Telegram and the last backup

Nothing here asks an outside service: errorlog.note() remembers how the last real call went. Never a key or an address.
"""
import asyncio
import threading
import time
from concurrent.futures import Future
from concurrent.futures import TimeoutError as NotInTime
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from . import backup, errorlog, llm, migrate, services, storage, telegram_bot

router = APIRouter()
log = errorlog.logging.getLogger(__name__)
HEALTH_S = 3               # the host itself waits about 5 seconds
DB_FRESH_S, DB_BAD_S = 5, 1        # however often the check is asked, the database is asked at most this often
BACKUP_FRESH_S = 60
STUCK_S, MOST_STUCK = 15, 3        # a question without an answer is asked again after this long, a few times


class Check:
    """fn() in a thread of its own, one at a time, and its answer kept for fresh_s(answer) seconds. So a hanging database or
    storage never holds up requests, and many requests are one question."""
    def __init__(self, fn, fresh_s, name):
        self.fn, self.fresh_s, self.name = fn, fresh_s, name
        self.last, self._running, self._lock = None, [], threading.Lock()       # last: (when, answer)
        self.said_ok = True            # what the log says about it now

    def ask(self):
        """A Future of the answer."""
        with self._lock:
            now = time.monotonic()
            if self.last and now - self.last[0] < self.fresh_s(self.last[1]):
                done = Future()
                done.set_result(self.last[1])
                return done
            self._running = [r for r in self._running if not r[1].done()]
            if self._running and (now - self._running[-1][0] < STUCK_S or len(self._running) >= MOST_STUCK):
                return self._running[-1][1]
            answer = Future()
            self._running.append((now, answer))
        threading.Thread(target=self._work, args=(answer,), daemon=True, name=self.name).start()
        return answer

    def _work(self, answer):
        try:
            value = self.fn()
        except Exception:  # noqa: BLE001 - whoever asks must get an answer
            log.exception("%s failed", self.name)
            value = None
        with self._lock:
            self.last = (time.monotonic(), value)
        answer.set_result(value)

    def get(self, wait_s=HEALTH_S):
        """The answer; the one before if it takes too long; None if there is none."""
        try:
            return self.ask().result(wait_s)
        except NotInTime:
            return self.last[1] if self.last else None


def ask_database(engine):
    """A real read, from a table with one row."""
    began = time.perf_counter()
    try:
        with engine.connect() as con:
            version, error = con.scalar(text("SELECT version_num FROM alembic_version")), None
    except Exception as e:  # noqa: BLE001 - its text can hold the database's address
        version, error = None, errorlog.kind_of(e)
    return {"ok": error is None, "ms": round((time.perf_counter() - began) * 1000, 1), "version": version, "error": error}


def install(app, tenants):
    app.state.tenants = tenants
    app.state.database = Check(lambda: ask_database(tenants.store.engine), lambda d: DB_FRESH_S if d and d["ok"] else DB_BAD_S,
                               "database check")
    app.state.backup = Check(backup.last_backup, lambda _: BACKUP_FRESH_S, "backup check")
    app.include_router(router)


@router.get("/api/health")
async def health(request: Request):
    database = request.app.state.database
    asked = asyncio.wrap_future(database.ask())
    await asyncio.wait({asked}, timeout=HEALTH_S)          # doesn't stop the question: the next check may use its answer
    answer = asked.result() if asked.done() else None
    ok = bool(answer and answer["ok"])
    if ok != database.said_ok:                             # once, not at every check
        database.said_ok = ok
        if ok:
            log.info("the database answers again")
        else:
            log.error("the database doesn't answer (%s)", (answer or {}).get("error") or "Timeout")
    return JSONResponse({"ok": ok}, status_code=200 if ok else 503)


# ---------- the parts of the status page ----------
@cache
def _newest():
    return migrate.head()


def _memory():
    """(MB in use, MB allowed), where Linux says so; None otherwise."""
    def number(path, start=""):
        try:
            line = next(x for x in Path(path).read_text().splitlines() if x.startswith(start))
            return int(line.removeprefix(start).split()[0])
        except (OSError, StopIteration, ValueError, IndexError):       # "max": no limit
            return None
    used, most = number("/proc/self/status", "VmRSS:"), number("/sys/fs/cgroup/memory.max")
    return used and round(used / 1024), most and round(most / 1024 / 1024)


def _photos():
    try:
        return {"kind": "bucket" if storage.config() else "disk", "problem": None}
    except storage.NotConfigured as e:
        return {"kind": None, "problem": str(e)}           # names of settings, no values


def _services():
    routing = services.routing_info()["providers"]
    out = [{"name": k, "state": "on" if p["state"] == "ok" else "off" if p["state"] == "no key" else p["state"],
            "reason": p["reason"], "used": p["used"], "limit": p["limit"]} for k, p in routing.items()]
    out += [{"name": "weather", "state": "on"},
            {"name": "claude", "state": "off" if llm.status()["mode"] == "rules" else "on"},
            {"name": "telegram", "state": "on" if telegram_bot.enabled() else "off"}]
    return [{"reason": "", "used": None, "limit": None} | s | errorlog.seen(s["name"]) for s in out]


def _iso(ts):
    return ts and datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")


def _trackers(t):
    """None for a simulation: it never has any."""
    if not t.tracking:
        return None
    s = t.tracking.status()
    with t.world.lock:
        heard = [g["heard"] for v in t.world.vehicles.values() if (g := v.get("gps")) and g.get("heard")]
    return {"mapon": s["mapon"]["connected"], "devices": len(s["teltonika"]["devices"]), "last_seen": _iso(max(heard, default=None)),
            "last_ok": s["mapon"]["last_ok"], "error": s["mapon"]["error"]}


def _telegram_on(t):
    return telegram_bot.enabled() and bool(t.settings()["telegram_on"])


def _company(t, threads):
    out = {"id": t.id, "name": t.info["name"], "mode": t.info["mode"], "trackers": None, "telegram": None, "problem": None,
           "state": "replaced" if t.store.replaced else "stopped" if f"world-{t.id}" not in threads
           else "paused" if t.world.paused else "running"}
    try:
        return out | {"trackers": _trackers(t), "telegram": _telegram_on(t)}
    except Exception as e:  # noqa: BLE001 - the page must also open while the database is away
        return out | {"problem": errorlog.kind_of(e)}


def _backup(state):
    """Without the file's name."""
    b = state.backup.get()
    if b is None:
        return None
    good = b["last_success"]
    return b | {"last_success": good and {k: good.get(k) for k in ("at", "bytes", "rows")}}


@router.get("/api/status")
def status(request: Request):
    state = request.app.state
    db = state.database.get() or {"ok": False, "ms": None, "version": None, "error": "Timeout"}
    threads = {t.name for t in threading.enumerate()}
    used, most = _memory()
    return {"ok": True, "at": errorlog.now(),
            "database": db | {"kind": state.tenants.store.engine.dialect.name, "newest": _newest()},
            "photos": _photos(), "backup": _backup(state), "services": _services(),
            "companies": [_company(t, threads) for t in state.tenants.all()],
            "server": {"uptime_s": round(time.time() - errorlog.STARTED), "memory_mb": used, "memory_limit_mb": most},
            "errors": errorlog.ERRORS.view()}


@router.get("/api/status/mine")
def mine(request: Request):
    t, b = request.state.tenant, _backup(request.app.state)
    tr = _trackers(t)
    return {"ok": True, "telegram": _telegram_on(t),
            "trackers": tr and {"on": tr["mapon"] or tr["devices"] > 0, "last_seen": tr["last_seen"]},
            "backup": b and {"on": b["enabled"], "last": (b["last_success"] or {}).get("at")}}
