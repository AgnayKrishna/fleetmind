"""Export and deletion on request: everything of one company, or of one driver. What is deleted by itself: retention.py.

Who may do what:
  company admin   downloads all data of their own company (a ZIP), or of one driver (for a request to see their data), and
                  deletes a driver
  super admin     disables, enables and deletes a company. No export: support never gets prices
Every export and deletion is in the audit log. Deleted data stays in the backups for about 8 weeks (backup.py).

Deleting a driver (delete_driver) is for good and keeps the history without the person: the account, name, phone, licence,
Telegram link, sessions, messages and location history go; orders, their delivery photos and invoices stay. The name is replaced
only where a person or free text stands (CLEAN, PERSON, TEXT), never in an id, a status, a kind or an amount. What it can't
find: a nickname, a misspelled name or another grammatical form that somebody typed. And if another account or a vehicle is
called exactly the same, the name stays in shared texts, and the admin is told.

In the audit log the account becomes "deleted driver #12345678", the same in all its entries, so what one person did still
belongs together. What they did in another role, before they were a driver, stays under their username.

A vehicle's driver name belongs to the account that is linked to the vehicle, unless more accounts are linked to it.
"""
import csv
import hashlib
import io
import json
import re
import threading
import time
import zipfile
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import delete, func, select, tuple_, update
from sqlalchemy.orm import Session

from . import audit, auth, db, photos, retention, storage, telegram_bot
from .db import AuditEntry, Base, Login, Setting, TruckAssignment, User
from .tenants import UNDO_PART
from .untrusted import csv_cell

router = APIRouter()
PAGE = 300
NOBODY_DRIVES, DELETED, DELETED_USER = "Driver not set", "Deleted driver", "deleted driver"     # a username has no space
DRIVERS, VEHICLES = "setup_drivers", "setup_vehicles"       # settings with the rows of the imported files


class Refused(Exception):
    """The text is safe to show."""


# ---------------- reading a table in small pages ----------------
def _key(table):
    """The primary key without the company: what a page is sorted by."""
    return [c for c in table.primary_key if c.name != "company"]


def _page(con, table, company, last, *where, lock=False):
    """The next rows (as mappings) after the key `last`. No long transaction: a slow download must not block anybody."""
    key = _key(table)
    q = select(table).where(table.c.company == company, *where).order_by(*key).limit(PAGE)
    if last is not None:
        q = q.where(tuple_(*key) > tuple_(*last) if len(key) > 1 else key[0] > last[0])
    return con.execute(q.with_for_update() if lock else q).mappings().all()


def _rows(store, table, company, *where):
    key, last = _key(table), None
    while True:
        with store.engine.connect() as con:
            rows = _page(con, table, company, last, *where)
        yield from rows
        if len(rows) < PAGE or not key:
            return
        last = [rows[-1][c.name] for c in key]


# ---------------- a ZIP that is sent while it is made ----------------
class _Out(io.RawIOBase):
    """What zipfile has written and nobody has sent yet."""
    def __init__(self):
        super().__init__()
        self.parts, self.size = [], 0

    def writable(self):
        return True

    def write(self, data):
        self.parts.append(bytes(data))
        self.size += len(data)
        return len(data)

    def take(self):
        data, self.parts, self.size = b"".join(self.parts), [], 0
        return data


class _Zip:
    """Every method is a generator of bytes to send."""
    def __init__(self):
        self.out = _Out()
        self.zip = zipfile.ZipFile(self.out, "w", zipfile.ZIP_DEFLATED)
        self.counts = {}

    def _ready(self, least=1):
        if self.out.size >= least:
            yield self.out.take()

    def file(self, name, data, packed=False):
        """packed: an image is compressed already."""
        self.zip.writestr(name, data, zipfile.ZIP_STORED if packed else None)
        yield from self._ready()

    def json(self, name, data):
        yield from self.file(name, json.dumps(data, ensure_ascii=False, indent=1, default=str))

    def table(self, name, columns, rows, as_csv=True):
        """name.json and name.csv. rows: a function that gives the rows (dicts); it is called once for each file."""
        n = 0
        with self.zip.open(f"{name}.json", "w", force_zip64=True) as f:
            f.write(b"[")
            for n, r in enumerate(rows(), 1):
                f.write((",\n" if n > 1 else "\n").encode() + json.dumps({c: r[c] for c in columns}, ensure_ascii=False,
                                                                         default=str).encode("utf-8", "replace"))
                yield from self._ready(1 << 16)
            f.write(b"\n]\n")
        self.counts[name] = n
        if as_csv:
            with self.zip.open(f"{name}.csv", "w", force_zip64=True) as f:
                f.write("\ufeff".encode() + _csv(columns))
                for r in rows():
                    f.write(_csv([json.dumps(r[c], ensure_ascii=False, default=str) if isinstance(r[c], (dict, list)) else r[c]
                                  for c in columns]))
                    yield from self._ready(1 << 16)
        yield from self._ready()

    def end(self):
        self.zip.close()
        yield from self._ready()


def _csv(cells):
    s = io.StringIO()
    csv.writer(s, lineterminator="\r\n").writerow([csv_cell(c) for c in cells])
    return s.getvalue().encode("utf-8", "replace")


# An export reads everything a company has, so there is one at a time for a company and a few on the server.
MAX_EXPORTS, EXPORT_S = 3, 1800             # one that takes longer (nobody reads it any more?) doesn't count
_exports, _exports_lock = {}, threading.Lock()                # {company: when it began}


def _begin_export(cid):
    """A function to call when the export is over. Refused: not now."""
    with _exports_lock:
        now = time.monotonic()
        for c in [c for c, began in _exports.items() if now - began > EXPORT_S]:
            del _exports[c]
        if cid in _exports:
            raise Refused("an export of your company is already being made: wait until it is finished")
        if len(_exports) >= MAX_EXPORTS:
            raise Refused("the server is busy with other exports: try again in a few minutes")
        _exports[cid] = now

    def over():
        with _exports_lock:
            if _exports.get(cid) == now:
                del _exports[cid]
    return over


class _Download(StreamingResponse):
    def __init__(self, parts, name, over):
        super().__init__(parts, media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="{name}-{datetime.now(UTC):%Y-%m-%d}.zip"', "Cache-Control": "no-store"})
        self.over = over

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:                                              # also when it broke off, or nobody waited for it
            self.over()


def _export(request, parts, name, note):
    """parts: a function that gives the bytes. note: for the audit log; without it no export."""
    t = request.state.tenant
    try:
        over = _begin_export(t.id)
    except Refused as e:
        return _no(429, str(e))
    try:
        t.store.sync(t.world)
        t.store.add_audit(note)
        return _Download(parts(), name, over)
    except BaseException:
        over()
        raise


# ---------------- all data of one company ----------------
LEFT_OUT = {"sessions": "who is signed in now: only hashes of session keys; sign-ins are in audit_log"}
SECRET = {"users": {"password_hash"}, "trackers": {"sealed_key"}}          # columns
SECRET_SETTINGS = {"telegram_chats", "telegram_seen"}                       # the bot's own bookkeeping, with button keys
_INSIDE = {"token", "apply", "undo", "redo"}                                # keys inside JSON: secrets, and the app's own tasks
SALES = "GTM Agent"                                                         # FleetMind's own sales work, in the first company


def _clean(x):
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items() if k not in _INSIDE}
    if isinstance(x, list):
        return [_clean(v) for v in x if not (isinstance(v, dict) and v.get("agent") == SALES)]
    return x


def _people(store, company):
    return {u["username"] for u in store.people().get(company, [])}


def _own_row(table, row, user, people):
    """What the company admin gets of a row, or None. people: the usernames of the company."""
    r = {k: _clean(v) for k, v in row.items() if k not in SECRET.get(table, ())}
    if table == "settings" and r["key"] == telegram_bot.LANGS_KEY:         # the first company's has FleetMind's staff in it
        r |= {"value": {"v": {u: x for u, x in ((r["value"] or {}).get("v") or {}).items() if u in people}}, "updated_by": None}
    if table == "settings" and (r["key"] in SECRET_SETTINGS or audit._SECRET.search(r["key"])) or r.get("agent") == SALES:
        return None
    if table == "audit_log":
        return audit._view(r, user)
    if table == "world_parts":
        try:
            r["data"] = _clean(json.loads(r["data"]))
        except ValueError:
            r["data"] = "(damaged, can't be read)"
    return r


def _orders_with_photos(store, company):
    t = Base.metadata.tables["orders"]
    for r in _rows(store, t, company):
        for m in (r["data"] or {}).get("photos") or []:
            yield r, m


PHOTO_COLUMNS = ("order_id", "photo_id", "kind", "bytes", "at", "by", "file")


def company_zip(store, company, user, with_photos=True):
    """The bytes of the ZIP, a bit at a time."""
    z, people = _Zip(), _people(store, company)
    with Session(store.engine) as s:
        yield from z.json("company.json", store._company_dict(s.get(db.Company, company)))
    for t in Base.metadata.sorted_tables:
        if "company" not in t.c or t.name in LEFT_OUT:
            continue

        def rows(t=t):
            return filter(None, (_own_row(t.name, r, user, people) for r in _rows(store, t, company)))
        yield from z.table(f"data/{t.name}", [c.name for c in t.c if c.name not in SECRET.get(t.name, ())], rows,
                           as_csv=t.name != "world_parts")
    found, broken = [], 0
    for r, m in _orders_with_photos(store, company):
        name, hit = "", None
        if with_photos and broken < 3:                    # a bucket that doesn't answer: don't ask it a thousand times
            try:
                hit = photos.load(company, r["id"], m.get("id"), m.get("kind"))
                broken = 0
                name = "missing" if hit is None else f"photos/{r['id']}/{m['id']}.{m['kind']}"
            except photos.PhotoStoreError:
                broken += 1
        if with_photos and not name:
            name = "could not be read now: download again later"
        if hit:
            yield from z.file(name, hit[0], packed=True)
        found.append(dict(zip(PHOTO_COLUMNS, (r["id"], m.get("id"), m.get("kind"), m.get("bytes"), m.get("at"), m.get("by"), name))))
    yield from z.table("photos", PHOTO_COLUMNS, lambda: found)
    yield from z.file("README.txt", _readme(f"All data of the company {company} in FleetMind.", z.counts, [
        "One table per file, as JSON and as CSV (for a spreadsheet). data/world_parts.json is the running day.",
        "Not included: passwords, session keys and tracker keys, not even encrypted.",
        "Photos: photos.csv has the list" + ("; the files are in photos/." if with_photos else "; the files were not asked for.")]))
    yield from z.end()


def _readme(title, counts, lines):
    made = f"Made on {datetime.now(UTC):%Y-%m-%d %H:%M} UTC."
    return "\r\n".join([title, made, "", *lines, "", "Rows:", *(f"  {k}: {n}" for k, n in counts.items()), ""])


# ---------------- which vehicle a driver had, and when ----------------
def linked_periods(store, u, alias=None):
    """alias: what a deletion that stopped halfway already wrote for the username. [(vehicle, from, until, sure)] in seconds since 1970, from the audit log. Before the log begins nobody knows: then
    the first vehicle we know of, sure=False."""
    a, now = AuditEntry, time.time()
    with Session(store.engine) as s:
        begin = s.scalar(select(func.min(a.at)).where(a.company == store.company))
        said = s.execute(select(a.at, a.action, a.details).where(
            a.company == store.company, a.target.in_((u["username"], alias or u["username"])),
            a.action.in_(("user.create", "user.change", "user.disable", "user.enable"))).order_by(a.id)).all()
        made = datetime.fromisoformat(s.get(User, u["username"]).created_at).timestamp()
    steps, first, on = [], None, True                     # (at, vehicle or None, is the account active)
    vehicle = None
    for at, action, details in said:
        if action == "user.create":
            m = re.search(r"; vehicle: (\S+)$", details)
            vehicle = m and m[1]
            first = first or (made, vehicle)
        elif action == "user.change":
            m = re.search(r"(?:^|; )vehicle_id: (\S+) -> (\S+)$", details)
            if not m:
                continue
            first = first or (made, m[1])
            vehicle = m[2]
        else:
            on = action == "user.enable"
            if first is None:                              # no change of vehicle before this
                later = next((x for _, act, d in said if act == "user.change"
                              and (x := re.search(r"(?:^|; )vehicle_id: (\S+) -> ", d))), None)
                first = (made, later[1] if later else u["vehicle_id"])
                vehicle = first[1]
        steps.append((at, vehicle if on and vehicle != "nothing" else None))
    first = first or (made, u["vehicle_id"])
    steps = [(min(first[0], steps[0][0]) if steps else first[0], None if first[1] == "nothing" else first[1]), *steps]
    out = []
    for (start, vid), end in zip(steps, [at for at, _ in steps[1:]] + [now + 1]):
        if not vid or end <= start:
            continue
        cut = end if begin is None else max(start, min(end, begin))
        out += [(vid, a, b, sure) for a, b, sure in ((start, cut, False), (cut, end, True)) if b > a]
    return out


# ---------------- who is this driver ----------------
def _setting(store, key, default):
    return store.get_settings({key: default})[key] or default


def driver_names(t, u):
    """(names that are theirs, names on their vehicle that are not certainly theirs)."""
    vid, others = u["vehicle_id"], [x for x in t.store.list_users() if x["username"] != u["username"]]
    shared = any(x["role"] == "driver" and x["vehicle_id"] == vid for x in others)
    with t.world.lock:
        on_it = [(t.world.vehicles.get(vid) or {}).get("driver")]
    on_it += [r.get("name") for r in _setting(t.store, DRIVERS, []) if vid and r.get("vehicle_id") == vid]
    on_it += [r.get("driver") for r in _setting(t.store, VEHICLES, []) if vid and r.get("id") == vid]
    mine, unsure = [u["name"]], []
    for name in on_it:
        if not name or name == NOBODY_DRIVES or any(_same(name, x) for x in mine + unsure):
            continue
        if any(_same(name, x["name"]) for x in others):
            continue                                       # somebody else's, by name
        (unsure if shared else mine).append(name)
    return mine, unsure


def _driver(t, username):
    u = t.store.company_user(username)
    if not u:
        raise Refused("no such user in your company")
    if u["role"] != "driver":
        raise Refused("this is only for driver accounts")
    return {k: v for k, v in u.items() if k != "password_hash"}


# ---------------- all data of one driver ----------------
ORDER_COLUMNS = ("order_id", "vehicle", "pickup", "dropoff", "cargo", "weight_kg", "priority", "status", "late", "saved_at",
                 "signed", "damaged", "delivery_note", "photos_by_driver")       # no customer, receiver or price: not about them
PLACE_COLUMNS = ("time_utc", "vehicle", "lat", "lon", "speed_kmh", "heading", "odometer_km")


def _utc(ts):
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")


def driver_zip(t, u, user):
    """A driver's data, for their request to see it (GDPR, Article 15). u: from _driver."""
    st, w, vid, z = t.store, t.world, u["vehicle_id"], _Zip()
    names, _ = driver_names(t, u)
    who, periods = Eraser(names, u["username"]), linked_periods(st, u)
    sure = [p[:3] for p in periods if p[3]]
    langs, links = _setting(st, telegram_bot.LANGS_KEY, {}), _setting(st, "telegram_links", {})
    contact = [{k: r.get(k) for k in ("name", "vehicle_id", "phone", "licence")} for r in _setting(st, DRIVERS, [])
               if _is_theirs(r, names)]
    kept = json.loads(st.part(UNDO_PART) or "{}").get("vehicles", [])       # what the undo of "Replace the sample fleet" has of them
    contact += [{"name": v["driver"], "vehicle_id": v["id"], **(v.get("driver_info") or {}), "kept_for": "undo of the replaced sample fleet"}
                for v in kept if who.is_name(v.get("driver"))]
    with Session(st.engine) as s:
        created = s.get(User, u["username"]).created_at
        logins = [{"signed_in": _utc(x.created_at), "last_seen": _utc(x.seen_at), "ends": _utc(x.expires_at)}
                  for x in s.scalars(select(Login).where(Login.username == u["username"]).order_by(Login.created_at))]
        a = AuditEntry
        did = set(s.scalars(select(a.target).where(a.company == st.company, a.username == u["username"], a.kind == "order")))
    yield from z.json("account.json", {
        **{k: u[k] for k in ("username", "name", "role", "status", "vehicle_id")}, "created_at": created, "contact": contact,
        "telegram": {"chats": [c for c, x in links.items() if x == u["username"]], "language": langs.get(u["username"])},
        "signed_in_now": logins,
        "vehicles": [{"vehicle": v, "from": _utc(a), "until": _utc(min(b, time.time())), "certain": s} for v, a, b, s in periods]})
    with w.lock:
        hours = json.loads(json.dumps(w.hours_view(w.vehicles[vid]), default=str)) if vid in w.vehicles else None
        messages = [dict(m) for m in w.messages if m["vehicle"] == vid]
    yield from z.json("driving_hours.json", hours)
    yield from z.table("messages", ("t", "vehicle", "from", "text"), lambda: messages)

    def orders():
        for r in _rows(st, Base.metadata.tables["orders"], st.company):
            j = r["data"] or {}
            own = [m for m in j.get("photos") or [] if who.sub(str(m.get("by"))) != str(m.get("by"))]
            at = datetime.fromisoformat(r["updated_at"]).timestamp()
            if own or r["id"] in did or r["status"] == "delivered" and any(
                    r["vehicle"] == v and a <= at < b for v, a, b in sure):
                p = j.get("proof") or {}
                yield dict(zip(ORDER_COLUMNS, (
                    r["id"], r["vehicle"], r["pickup"], r["dropoff"], r["cargo"], r["weight"], r["priority"], r["status"],
                    r["late"], r["updated_at"], p.get("signed"), p.get("damaged"), p.get("note"),
                    [{k: m.get(k) for k in ("id", "at", "bytes")} for m in own])))
    yield from z.table("orders", ORDER_COLUMNS, orders)

    def places():
        t_ = Base.metadata.tables["locations"]
        for v, a, b in sure:
            for r in _rows(st, t_, st.company, t_.c.vehicle == v, t_.c.at >= a, t_.c.at < b):
                yield {"time_utc": _utc(r["at"])} | {k: r[k] for k in PLACE_COLUMNS[1:]}
    yield from z.table("locations", PLACE_COLUMNS, places)

    def decisions():
        for r in _rows(st, Base.metadata.tables["decisions"], st.company):
            if r["agent"] != SALES and who.sub(r["text"]) != r["text"]:
                yield r
    yield from z.table("decision_log", ("created_at", "sim_time", "agent", "text"), decisions)

    def entries():
        t_ = Base.metadata.tables["audit_log"]
        for r in _rows(st, t_, st.company, (t_.c.username == u["username"]) | (t_.c.target == u["username"])):
            yield audit._view(dict(r), user) | {"time_utc": _utc(r["at"])}
    yield from z.table("activity_log", ("time_utc", "username", "role", "action", "target", "details", "ip"), entries)
    unsure = sorted({p[0] for p in periods if not p[3]})
    yield from z.file("README.txt", _readme(f"All data of the driver {u['name']} ({u['username']}) in FleetMind.", z.counts, [
        "Check it before you pass it on: messages and logs can also name other people.",
        "locations: the vehicle's positions while this account was linked to it, as far as they are still kept.",
        *([f"Not certain, so not included: positions of {', '.join(unsure)} from before the activity log begins."] if unsure else []),
        "messages: the last messages to the vehicle; if more drivers use it, they may have been for somebody else.",
        "orders: without the customer, the receiver and prices, because those are not about the driver.",
        "driving_hours: FleetMind's planning figures of now, not tachograph data.",
        "Photos are listed with their order. The company can open them on the order."]))
    yield from z.end()


# ---------------- taking a person out of the history ----------------
_GENERIC = {"driver", "admin", "dispatcher", "employee", "user", "test", "vaditajs", "vadītājs", "водитель"}
# The fields a person can be in, inside JSON and in the running world. Nothing else is ever changed: a driver called "idle"
# or "LV-T02" must not change a status or an id. A person and nothing else:
PERSON = {"by", "from", "driver", "created_by", "undone_by", "redone_by", "updated_by", "decided_by"}
# what somebody, or an agent, wrote:
TEXT = {"text", "title", "summary", "label", "detail", "notes", "note", "cargo", "instead", "undo_reason", "redone", "redo_blocked"}
_SKIP = {"customer", "receiver", "pickup", "dropoff", "transfer_from", "apply", "undo", "redo"}      # other people, places, the app's tasks

# The same for the columns of every table: a test asks for a decision about each new one.
CLEAN = {
    "orders": {"cargo", "data"}, "approvals": {"title", "summary", "decided_by", "data"}, "decisions": {"text"},
    "company_memory": {"action", "reason", "by"}, "invoices": {"created_by"}, "settings": {"updated_by"},
    "service_plans": {"name", "updated_by"}, "trackers": {"connected_by"}, "gps_devices": {"added_by"},
    "file_imports": {"filename", "created_by", "undone_by"}, "world_parts": {"data"},
    "audit_log": {"username", "target", "details", "ip"}}                                              # see _erase_entry
KEEP = {
    "orders": {"id", "run", "pickup", "dropoff", "priority", "status", "vehicle", "updated_at"},
    "approvals": {"id", "run", "event", "state", "recommended", "decision", "created_sim", "decided_sim", "updated_at"},
    "decisions": {"run", "sim_time", "agent", "kind", "model", "created_at"},
    "company_memory": {"kind", "agent", "created_at"},
    "invoices": {"number", "order_id", "data", "created_at"},                                          # as it was issued
    "settings": {"key", "value", "updated_at"},                                # delete_driver does the values that matter
    "service_plans": {"id", "vehicle", "due_date", "last_date", "updated_at"},
    "trackers": {"provider", "sealed_key", "units", "connected_at"}, "gps_devices": {"imei", "vehicle", "added_at"},
    "file_imports": {"id", "kind", "created_at", "undone_at"}, "world_parts": {"part"}, "world_runs": {"run", "saved_at"},
    "audit_log": {"role", "kind", "action"},
    "autonomy_events": {"run", "week", "kind", "outcome", "ref", "sim_time", "created_at"},
    "report_events": {"run", "week", "metric", "detail", "sim_time", "created_at"},                    # figures
    "fuel_transactions": {"key", "import_id", "vehicle", "date", "time", "category", "product", "unit", "currency", "station",
                          "card_last4", "receipt"},
    "odometer_readings": {"key", "import_id", "vehicle", "date", "time"}, "locations": {"vehicle"},
    "ai_calls": {"day", "reason", "model", "outcome", "why"}, "ai_days": {"day"}}
OWN_STEP = {"users", "sessions", "truck_assignments"}           # their rows are deleted, or belong to other people


def _same(a, b):
    return " ".join(str(a or "").split()).casefold() == " ".join(str(b or "").split()).casefold()


class Eraser:
    """Replaces a driver's names and username in texts. protect: other people's names, customers and places. A longer one
    of those that has the driver's name in it stays as it is ("Anna" the driver, "Anna Ozola" the dispatcher).
    shared: those of the names that somebody or something else has too: they stay, except where it is certainly this account.
    alias: what stands for the username. owns(vehicle): could a driver of this name on that vehicle be this one?"""
    def __init__(self, names, username, protect=(), shared=(), alias=DELETED_USER, owns=lambda vid: True):
        def norm(n):
            return " ".join(str(n).split())
        self.names, self.username, self.alias, self.owns = {norm(n).casefold() for n in names if n and n.strip()}, username, alias, owns
        self.shared = {norm(n).casefold() for n in shared}
        real = {norm(n) for n in names if n and norm(n).casefold() not in _GENERIC and len(norm(n)) > 1}    # "Driver" is in every sentence

        def part(n):
            words = r"\s+".join(map(re.escape, n.split()))
            return rf"(?i:{words})" if " " in n else words       # one word: "Max" the driver, not "max"

        def either(some):
            return "|".join(map(part, sorted(some, key=len, reverse=True)))
        mine = either(n for n in real if n.casefold() not in self.shared)
        text = mine and re.compile(rf"(?<!\w)(?:{mine})(?!\w)")
        keep = either({norm(p) for p in protect if p and mine and text.search(str(p)) and norm(p).casefold() not in self.names})
        self.text = mine and re.compile(rf"(?<!\w)(?:(?P<keep>{keep or '(?!)'})|(?:{mine}))(?!\w)")
        self.any = re.compile(rf"(?<!\w)(?:{either(real) or '(?!)'})(?!\w)")
        un = re.escape(username)
        self.pair = re.compile(rf"(?<!\w)(?:{either(real | set(names)) or '(?!)'})(?= \({un}[,)])")          # "Name (username, role)"
        # a username like "driver" only where it can't be the word: "Name (driver, role)", "person: driver"
        self.user = re.compile(rf"(?<![\w.@-]){un}(?![\w@-]|\.\w)" if re.search(r"[^a-z]", username) and username not in self.shared
                               else rf"(?<=\(){un}(?=[,)])|(?<=person: ){un}(?!\w)")

    def is_name(self, x):
        return isinstance(x, str) and " ".join(x.split()).casefold() in self.names

    def drives(self, vid, name):
        """Is this name on this vehicle theirs?"""
        return self.is_name(name) and self.owns(vid)

    def sub(self, s, field=None):
        """A text, or a field with a person in it (PERSON)."""
        if field in PERSON or field and field.endswith("_by"):
            if self.is_name(s) and " ".join(s.split()).casefold() not in self.shared:
                return DELETED
            if s == self.username:
                return self.alias
        s = self.pair.sub(DELETED, s)
        if self.text:
            s = self.text.sub(lambda m: m[0] if m["keep"] else DELETED, s)
        return self.user.sub(self.alias, s)

    def about(self, s):
        """A text that is about them and nobody else: also a shared name goes."""
        return self.user.sub(self.alias, self.any.sub(DELETED, s))

    def walk(self, x, field=None, texts=TEXT):
        """x without the person in its fields of PERSON and texts; the same object if they aren't in it."""
        if field in _SKIP:
            return x
        if isinstance(x, str):
            new = self.sub(x, field) if field in PERSON or field in texts else x
            return x if new == x else new
        if isinstance(x, dict):                     # the keys of "notes" are the names of the agents
            new = {k: self.walk(v, field if field == "notes" else k, texts) for k, v in x.items()}
            return x if all(new[k] is x[k] for k in x) else new
        if isinstance(x, (list, tuple)):
            new = [self.walk(v, field, texts) for v in x]
            return x if all(a is b for a, b in zip(new, x)) else type(x)(new)
        return x


def _is_theirs(row, names):
    """A row of the drivers' file. names has the name on their vehicle only if it is theirs."""
    return any(_same(row.get("name"), n) for n in names)


def _quotes(text, eraser, vid):
    """A line of the log without what a dispatcher wrote to the driver, and what the driver wrote about a problem."""
    if vid:
        text = re.sub(rf'(messaged the driver of {re.escape(vid)}): ".*"', r"\1.", text)
        text = re.sub(rf'(Driver {eraser.any.pattern} reported a problem on {re.escape(vid)}(?: \(Telegram\))?): ".*"', r"\1.", text)
    return re.sub(rf'(Driver {re.escape(DELETED)} reported a problem on \S+(?: \(Telegram\))?): ".*"', r"\1.", text)


def _erase_plan(p, eraser):
    """A service plan: only here "name" is something a person typed."""
    return p | {"name": eraser.sub(p["name"]), "updated_by": p["updated_by"] and eraser.sub(p["updated_by"], "updated_by")}


def _erase_entry(e, eraser):
    """What changes in an entry of the audit log. It has to stay true: only what this account did as a driver, what was done to
    it, and what an agent or a person wrote. Never the money, the settings, or what somebody did in another role."""
    kind, new = e["action"].split(".")[0], {}
    if e["username"] == eraser.username:
        if e["role"] != "driver":
            return new
        new |= {"username": eraser.alias, "ip": None}
    if e["target"] == eraser.username and (kind in ("user", "telegram") or e["action"] == "export.driver"):
        said = re.sub(r"(^|; )name: .* -> .*?(?=; role: |; vehicle_id: |$)", rf"\1name: {DELETED} -> {DELETED}", e["details"])
        new |= {"target": eraser.alias, "details": eraser.about(said)}
    elif kind in ("ai", "approval"):
        new["details"] = eraser.sub(e["details"])
    elif e["action"] in ("import.add", "import.remove"):
        if e["details"] == "drivers":
            new["target"] = eraser.sub(e["target"], "driver")
    elif kind == "import":                                          # the name of a file
        new["target"] = eraser.sub(e["target"])
    return {k: x for k, x in new.items() if x != e[k]}


def _erase_from_world(t, eraser, vid):
    """The running world, under its lock. vid: the vehicle they have now."""
    w = t.world
    with w.lock:
        for v in w.vehicles.values():
            if eraser.drives(v["id"], v["driver"]):
                v["driver"] = NOBODY_DRIVES
                v.pop("driver_info", None)
            if v["fault"]:                                          # in the driver's own words
                v["fault"] = eraser.sub(v["fault"])
        for d in [*w.jobs.values(), *w.approvals.values(), *w.actions.values(), *w.log]:
            for k, x in d.items():
                d[k] = eraser.walk(x, k)
        for p in w.service_plans.values():
            p.update(_erase_plan(p, eraser))
        for m in w.memory:
            m.update({k: m[k] and eraser.sub(m[k], k) for k in ("action", "reason", "by") if k in m})
        for e in w.audit_events:
            e.update(_erase_entry(e, eraser))
        for e in w.log:
            e["text"] = _quotes(e["text"], eraser, vid)
        for m in [m for m in w.messages if m["vehicle"] == vid]:
            w.messages.remove(m)
        for m in w.messages:
            m["text"], m["from"] = eraser.sub(m["text"]), eraser.sub(m["from"], "from")


def _erase_row(table, row, eraser, vid):
    """{column: new value} of what changes."""
    if table.name == "audit_log":
        return _erase_entry(row, eraser)
    new = {}
    for c in CLEAN[table.name]:
        old = row[c]
        if table.name == "world_parts":
            x = _erase_part(row["part"], old, eraser, vid)
        elif isinstance(old, str):
            x = eraser.sub(old, c)
        else:
            x = eraser.walk(old)
        if table.name == "decisions":
            x = _quotes(x, eraser, vid)
        if x != old:
            new[c] = x
    return new


def _erase_part(part, text, eraser, vid):
    """A saved part of the running day that the app doesn't write any more ("unread..."), or not yet again."""
    name = part.rpartition(":")[2] if part.startswith("unread") else part
    try:
        data = json.loads(text)
    except ValueError:                                           # damaged: nobody can tell what is in it
        return "" if eraser.sub(text) != text or any(json.dumps(n)[1:-1].casefold() in text.casefold() for n in eraser.names) else text

    def vehicles(them):
        them = [v | {"fault": eraser.sub(v["fault"])} if v.get("fault") else v for v in them]
        return [{k: x for k, x in v.items() if k != "driver_info"} | {"driver": NOBODY_DRIVES} if eraser.drives(v.get("id"), v.get("driver"))
                else v for v in them]
    if name == "vehicles" and isinstance(data, list):
        data = vehicles(data)
    elif name == UNDO_PART and isinstance(data, dict):            # what "Replace the sample fleet" can still bring back
        data |= {"by": data.get("by") and eraser.sub(data["by"], "by"), "vehicles": vehicles(data["vehicles"]),
                 "plans": [_erase_plan(p, eraser) for p in data["plans"]], "rows": [
            {k: x for k, x in r.items() if k != "driver"} if eraser.drives(r.get("id"), r.get("driver")) else r for r in data["rows"]]}
    elif name == "messages" and isinstance(data, list):
        data = eraser.walk([m for m in data if m.get("vehicle") != vid])
    elif name == "log" and isinstance(data, list):
        data = [e | {"text": _quotes(e.get("text", ""), eraser, vid)} for e in eraser.walk(data)]
    elif name == "actions":
        data = eraser.walk(data)
    return text if data == json.loads(text) else json.dumps(data)


def _erase_from_tables(store, eraser, vid, own_part=False):
    """Every company table, a page at a time. own_part: also the parts of the running day that Store.sync writes."""
    for t in Base.metadata.sorted_tables:
        if t.name not in CLEAN:
            continue
        key, last = _key(t), None
        while True:
            with store.wlock, store.engine.begin() as con:
                rows = _page(con, t, store.company, last, lock=True)
                for r in rows:
                    if t.name == "world_parts" and (r["part"].startswith("route:") or not own_part and not r["part"].startswith("unread")):
                        continue
                    if new := _erase_row(t, r, eraser, vid):
                        con.execute(update(t).where(*(c == r[c.name] for c in t.primary_key)).values(new))
            if len(rows) < PAGE or not key:
                break
            last = [rows[-1][c.name] for c in key]
            time.sleep(0.005)                                    # others write in between


def _shared(t, u, names):
    """Those of the names that another account or a vehicle has too, and the username if a vehicle is called like that."""
    with t.world.lock:
        taken = list(t.world.vehicles)
    taken += [x["name"] for x in t.store.list_users() if x["username"] != u["username"]]
    return [n for n in [*names, u["username"]] if any(_same(n, x) for x in taken)]


def driver_check(t, u):
    """What deleting would do, for the screen: {"names", "other_names" (they stay), "on_job"}."""
    mine, unsure = driver_names(t, u)
    stay = [n for n in _shared(t, u, mine) if n in mine]
    with t.world.lock:
        v = t.world.vehicles.get(u["vehicle_id"])
        return {"names": [n for n in mine if n not in stay], "other_names": unsure + stay, "vehicle": u["vehicle_id"],
                "on_job": v["job_id"] if v else None}


def _alias(user):
    """What stands for a deleted account in the audit log. The same when the deletion is tried again; nobody can work out the
    username from it, because the password's hash, which has a random part, is deleted with the account."""
    return f"{DELETED_USER} #{int(hashlib.sha256(user['password_hash'].encode()).hexdigest(), 16) % 10 ** 8:08d}"


def delete_driver(t, u, by):
    """Take a driver out for good. by: the company admin. Every step can be repeated: if one fails, the account is still
    there (disabled), and deleting it again finishes the work. Returns {"locations": rows deleted}, and "warning" if the name
    stays somewhere."""
    if t.id == db.DEFAULT_COMPANY and u["username"] in {x["username"] for x in auth.DEMO_USERS}:
        raise Refused("this is a demo account: it can't be deleted")          # the next start would make it again
    with t.setup_lock:                         # a file or a driver typed in at this moment would save the old list again
        return _delete_driver(t, u, by)


def _delete_driver(t, u, by):
    st, w, username, vid = t.store, t.world, u["username"], u["vehicle_id"]
    account = st.company_user(username)
    if not account:
        raise Refused("no such user in your company")                         # somebody else was faster
    alias = _alias(account)
    with w.lock:                                                # nobody gives them a job in between
        v = w.vehicles.get(vid)
        if v and v["job_id"]:
            raise Refused(f"{vid} is on order {v['job_id']}: wait until it is delivered, or link the driver to no running vehicle first")
        if u["status"] == "active":
            st.change_user(username, status="disabled")          # signed out everywhere, and nothing new comes in
    telegram_bot.forget(st, t.bot, username)
    if t.bot:
        t.bot._phones.pop(vid, None)
    names, _ = driver_names(t, u)
    others, shared = [x for x in st.list_users() if x["username"] != username], _shared(t, u, names)
    n = sum(st.delete_locations_before(b, vehicle=v, since=a) for v, a, b, _ in linked_periods(st, u, alias))    # needs the audit log
    with w.lock:
        protect = [x["name"] for x in others] + [v["driver"] for v in w.vehicles.values()] + [p[0] for p in w.locations.values()] \
            + [j.get("customer") for j in w.jobs.values()] + [t.settings()["company_name"]]
    # vehicles of other drivers with the same name. If there are any, only their own vehicle is certainly theirs
    theirs = {x["vehicle_id"] for x in others if x["role"] == "driver" and any(_same(x["name"], n) for n in names)}
    eraser = Eraser(names, username, protect, shared, alias, owns=lambda x: x not in theirs and (not theirs or x == vid))
    _erase_from_tables(st, eraser, vid)
    _erase_from_world(t, eraser, vid)
    st.sync(w)
    if st.replaced:
        raise Refused("FleetMind is being updated: try again in a moment")
    _erase_from_tables(st, eraser, vid, own_part=True)           # what was written in the meantime
    with st.wlock, Session(st.engine) as s, s.begin():
        for key in (DRIVERS, VEHICLES, telegram_bot.LANGS_KEY):
            row = s.get(Setting, (st.company, key), with_for_update=True)
            old = row and (row.value or {}).get("v")
            if not old:
                continue
            if key == DRIVERS:
                new = [r for r in old if not eraser.drives(r.get("vehicle_id"), r.get("name"))]
            elif key == VEHICLES:
                new = [{k: x for k, x in r.items() if k != "driver"} if eraser.drives(r.get("id"), r.get("driver")) else r for r in old]
            else:
                new = {k: x for k, x in old.items() if k != username}
            if new != old:
                row.value = {"v": new}
        s.execute(delete(Login).where(Login.username == username))
        s.execute(delete(TruckAssignment).where(TruckAssignment.company == st.company, TruckAssignment.username == username))
        s.execute(delete(User).where(User.company == st.company, User.username == username))
        st._note(s, audit.note(by, "user.delete", alias, f"{n} positions deleted"))
    st.logins_changed()
    w.add_log("Fleet manager", f"{by['name']} deleted a driver's account and personal data.", "approval")
    stay = next((x for x in names if x in shared), None)
    return {"locations": n} | ({} if stay is None else {"warning": f"The account and its own data are deleted, but the name \"{stay}\" stays in "
                               "older texts: another account or a vehicle is called the same"})


# ---------------- the routes ----------------
def _no(status, text):
    return JSONResponse({"ok": False, "error": text}, status_code=status)


@router.get("/api/privacy")
def periods(request: Request):
    """How long data is kept (retention.PERIODS), with the company's own number for the location history."""
    own = request.state.tenant.settings()["location_days"]
    return {"ok": True, "location_days": own, "periods": [
        {"what": k, "days": own if k == "locations" else d, "lawyer": check} for k, (d, check) in retention.PERIODS.items()]}


@router.get("/api/privacy/export")
def company_export(request: Request, photos: bool = True):
    """All data of the admin's own company, as a ZIP."""
    t, user = request.state.tenant, request.state.user
    return _export(request, lambda: company_zip(t.store, t.id, user, photos), f"fleetmind-{t.id}",
                   audit.note(user, "export.company", t.id, "all data" + (", with photos" if photos else "")))


@router.get("/api/privacy/drivers/{username}/export")
def driver_export(username: str, request: Request):
    """All data of one driver, as a ZIP."""
    t = request.state.tenant
    try:
        u = _driver(t, username)
    except Refused as e:
        return _no(404, str(e))
    return _export(request, lambda: driver_zip(t, u, request.state.user), "fleetmind-driver",
                   audit.note(request.state.user, "export.driver", u["username"], "all data of this driver"))


@router.get("/api/privacy/drivers/{username}")
def driver_look(username: str, request: Request):
    t = request.state.tenant
    try:
        return {"ok": True} | driver_check(t, _driver(t, username))
    except Refused as e:
        return _no(404, str(e))


class ConfirmIn(BaseModel):
    confirm: str = ""                 # the name, typed by hand


def _typed(typed, name):
    return " ".join(typed.split()) == " ".join(name.split())


@router.post("/api/privacy/drivers/{username}/delete")
def driver_delete(username: str, body: ConfirmIn, request: Request):
    t = request.state.tenant
    try:
        u = _driver(t, username)
    except Refused as e:
        return _no(404, str(e))
    if not _typed(body.confirm, u["name"]):
        return _no(422, "type the driver's name exactly as it is shown")
    try:
        return {"ok": True} | delete_driver(t, u, request.state.user)
    except Refused as e:
        return _no(409, str(e))


# ---------- a company (FleetMind staff) ----------
def _company(request, cid):
    """(company, refusal)."""
    c = next((c for c in request.state.tenant.store.companies() if c["id"] == cid), None)
    if c is None:
        return None, _no(404, "unknown company")
    if cid == db.DEFAULT_COMPANY:
        return None, _no(409, "the demo company can't be disabled or deleted")
    if request.state.tenant.id == cid:
        return None, _no(409, "you are viewing this company: view another one first")
    return c, None


@router.post("/api/companies/{cid}/disable")
def company_disable(cid: str, request: Request):
    """Its people are signed out and can't sign in, and its world stops. Nothing is deleted."""
    c, no = _company(request, cid)
    if no:
        return no
    if not request.app.state.tenants.disable(cid, audit.note(request.state.user, "company.disable", cid, company=cid)):
        return _no(409, "this company isn't active")
    return {"ok": True}


@router.post("/api/companies/{cid}/enable")
def company_enable(cid: str, request: Request):
    c, no = _company(request, cid)
    if no:
        return no
    if not request.app.state.tenants.enable(cid, audit.note(request.state.user, "company.enable", cid, company=cid)):
        return _no(409, "only a disabled company can be enabled")
    return {"ok": True}


@router.post("/api/companies/{cid}/delete")
def company_delete(cid: str, body: ConfirmIn, request: Request):
    """Everything of a disabled company, for good. confirm: its name, typed by hand."""
    c, no = _company(request, cid)
    if no:
        return no
    if c["status"] not in ("disabled", "deleting"):
        return _no(409, "disable the company first")
    if not _typed(body.confirm, c["name"]):
        return _no(422, "type the company's name exactly as it is shown")
    note = audit.note(request.state.user, "company.delete", cid, "all rows and photos", company=audit.PLATFORM)
    try:
        done = request.app.state.tenants.remove(cid, note)
    except storage.StorageError as e:
        return _no(502, f"not everything is deleted yet ({e}). Try again")
    if done is None:
        return _no(409, "disable the company first")
    return {"ok": True, "rows": done[0], "photos": done[1]}
