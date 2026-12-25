"""The one place that sets up logging: lines on stdout, which the host collects, without personal data.

Our own code logs only ids, counts and kinds of errors. What it can't control is made safe here:
- an exception is logged as its kind and the places in our code, never its text (the database puts whole rows into it);
- an exception given as an argument (log.warning("...: %s", e)) also shows only its kind, unless its text is known to be safe;
- of other packages' messages only the fixed part is kept, not what they fill in;
- uvicorn's access log is off: it has addresses of visitors and query strings.

It also keeps the last errors, and when each outside service last worked, in memory for the status page (status.py).
Only the standard library is used here, so everything can import this.
"""
import contextvars
import logging
import re
import sys
import threading
import time
import traceback
from collections import Counter, deque
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
OURS = ("backend", "fleetmind", "teltonika_gateway", "__main__")
SAFE_TEXT = {"BackupError", "StorageError", "PacketError"}       # their docstrings promise it
STARTED = time.time()
request = contextvars.ContextVar("request", default=None)        # (request id, ASGI scope) of the request being answered
log = logging.getLogger(__name__)


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


# ---------- what may be said about an error ----------
class CutOff(Exception):
    """An error in the middle of an answer. It was logged already; this only makes the server close the connection."""


def kind_of(e):
    cause = getattr(e, "orig", None) or e.__cause__            # orig: SQLAlchemy's. A group only comes from the middleware
    known = isinstance(cause, BaseException) and not isinstance(cause, BaseExceptionGroup)
    return type(e).__name__ + (f" from {type(cause).__name__}" if known else "")


def places(tb, most=3):
    """Where it happened in our code, the innermost place first: "backend/db.py:790 sync"."""
    frames = [(Path(f.f_code.co_filename), line, f.f_code.co_name, f.f_globals.get("__name__", "?"))
              for f, line in traceback.walk_tb(tb)]
    own = [f"backend/{p.relative_to(HERE).as_posix()}:{line} {name}" for p, line, name, _ in frames if p.is_relative_to(HERE)]
    return own[::-1][:most] or [f"{module}:{line}" for _, line, _, module in frames[-1:]]


def route_of(scope):
    """The route's pattern ("/api/orders/{jid}/assign"), never the address itself."""
    route = scope.get("route")
    if route is None:                       # it failed before a route was chosen
        for r in getattr(scope.get("app"), "routes", ()):
            if getattr(r, "path", "") and hasattr(r, "methods") and r.matches(scope)[0].value == 2:
                route = r
                break
    return f"{scope.get('method', '')} {getattr(route, 'path', None) or '(no route)'}"


def _is(name, package):
    return name == package or name.startswith(package + ".")


def _arg(a):
    if not isinstance(a, BaseException):
        return a
    return str(a) if SAFE_TEXT & {c.__name__ for c in type(a).__mro__} else kind_of(a)


def message_of(record):
    text = str(record.msg)
    ours = any(_is(record.name, p) for p in OURS)
    # uvicorn says useful things at the start and the end, but a WebSocket line has the visitor's address and query
    if record.args and (ours or _is(record.name, "uvicorn") and "WebSocket" not in text):
        args = record.args
        text = text % ({k: _arg(v) for k, v in args.items()} if isinstance(args, dict) else tuple(map(_arg, args)))
    if not ours:
        text = text.strip().split("\n")[0]        # the lines below it can be a whole traceback
    return re.sub(r"://[^\s/@]*@", "://***@", re.sub(r"\s*[\r\n]+\s*", " ", text))


def describe(record):
    """{"what", "kind", "place", "id", "route"} of a log record: everything that is ever shown of it."""
    e = record.exc_info[1] if isinstance(record.exc_info, tuple) else None
    if e is not None:
        kind, place = kind_of(e), " < ".join(places(e.__traceback__))
    else:                                          # "saving failed (OperationalError)": the kind is an argument
        args = record.args if isinstance(record.args, tuple) else ()
        kind = next((a for a in args if isinstance(a, str) and re.fullmatch(r"[A-Z]\w*(Error|Exception|Timeout)", a)), None)
        path = Path(record.pathname)
        place = f"backend/{path.relative_to(HERE).as_posix()}:{record.lineno}" if path.is_relative_to(HERE) else record.name
    rid, scope = request.get() or (None, None)
    return {"what": message_of(record)[:500], "kind": kind, "place": place, "id": rid, "route": route_of(scope) if scope else None}


class Lines(logging.Handler):
    """One line per record on stdout; errors are also counted."""
    def emit(self, record):
        try:
            if record.exc_info and record.exc_info[0] is CutOff:
                return
            d = describe(record)
            if record.levelno >= logging.ERROR:
                ERRORS.add(d)
            error = f" | {d['kind']} at {d['place']}" if record.exc_info and d["kind"] else ""
            where = f" | request {d['id']} {d['route']}" if d["id"] else ""
            line = f"{datetime.fromtimestamp(record.created, UTC):%Y-%m-%dT%H:%M:%SZ} {record.levelname} {record.name}: {d['what']}{error}{where}"
            out = sys.stdout                       # looked up each time: tests replace it
            code = getattr(out, "encoding", None) or "utf-8"
            out.write(line.encode(code, "backslashreplace").decode(code) + "\n")
            out.flush()
        except Exception as e:  # noqa: BLE001 - logging's own report would print the arguments
            try:
                sys.stdout.write(f"a log line could not be written ({type(e).__name__})\n")
            except Exception:  # noqa: BLE001 - there is no output at all
                pass


# ---------- for the status page ----------
class Errors:
    """The last errors, and how often each kind happened since the start."""
    def __init__(self, keep=50, kinds=100):
        self._lock, self._last, self._counts, self._kinds, self._total = threading.Lock(), deque(maxlen=keep), Counter(), kinds, 0

    def add(self, d):
        kind = d["kind"] or "Other"
        with self._lock:
            self._total += 1
            self._counts[kind if kind in self._counts or len(self._counts) < self._kinds else "Other"] += 1
            self._last.appendleft(d | {"at": now(), "kind": kind})

    def view(self):
        with self._lock:
            return {"total": self._total, "kinds": [{"kind": k, "count": n} for k, n in self._counts.most_common()],
                    "last": [dict(d) for d in self._last]}


ERRORS = Errors()
_seen, _seen_lock = {}, threading.Lock()


def note(service, error=None):
    """An outside service just answered, or failed with `error` (an exception, a status code or a short reason)."""
    if isinstance(error, BaseException):
        error = getattr(getattr(error, "response", None), "status_code", None) or type(error).__name__
    if error is not None:
        found = re.search(r"HTTP \d{3}", str(error))
        error = f"HTTP {error}" if isinstance(error, int) else found[0] if found else str(error).split(":")[0][:40]
    with _seen_lock:
        s = _seen.setdefault(service, {"last_ok": None, "last_error": None})
        s.update({"last_ok": now()} if error is None else {"last_error": {"at": now(), "kind": error}})


def seen(service):
    """{"last_ok", "last_error": {"at", "kind"}} since the start."""
    with _seen_lock:
        return dict(_seen.get(service) or {"last_ok": None, "last_error": None})


# ---------- setting it up ----------
def logged(fn):
    """For a thread pool, which keeps the error of a job to itself."""
    def run(*args):
        try:
            return fn(*args)
        except Exception:
            log.exception("a background job failed")
            raise
    return run


def _thread_died(a):
    if a.exc_type is not SystemExit:
        log.error("the thread %s stopped", a.thread.name if a.thread else "?", exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


def _program_died(kind, e, tb):
    if issubclass(kind, KeyboardInterrupt):
        return sys.__excepthook__(kind, e, tb)
    log.critical("FleetMind stopped", exc_info=(kind, e, tb))


def setup():
    """Before anything else in the program that runs. Twice does no harm. uvicorn sets up its own logging before it loads
    the app, so this replaces that."""
    root = logging.getLogger()
    if not any(isinstance(h, Lines) for h in root.handlers):
        root.addHandler(Lines())
    for name in OURS[:3]:
        logging.getLogger(name).setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).handlers.clear()
    logging.getLogger("uvicorn").propagate = True
    logging.getLogger("uvicorn.access").propagate = False        # no handler at all: uvicorn then doesn't write it
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)        # at INFO they write every address, also those with keys
    threading.excepthook, sys.excepthook = _thread_died, _program_died
