"""The audit log: who did what, in which company. No route changes or deletes an entry. After a
year retention.py deletes it, and privacy.py takes a deleted driver's name out of it.

How an entry gets in (never a password, code or key):
  note=...              of a Store method: saved in the same transaction as the change itself (users, settings, invoices, ...)
  world.audit(...)      (or user=... of a World method) changes of the running day (orders, approvals, AI actions): saved by Store.sync together with them
  store.add_audit(...)  things that change nothing else (failed sign-ins, downloads), or hand out a code. It logs an error and raises if it can't write: a download is then refused

action is "kind.what"; KINDS are the filters of the screen. money: the details have a price or cost in them, which only
the company admin sees. The network address is kept for sign-ins only.
"""
import csv
import io
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, Response

from . import auth
from .ai import PLATFORM
from .untrusted import csv_cell, plain

router = APIRouter()
RIGA = ZoneInfo("Europe/Riga")
KINDS = ("login", "user", "company", "settings", "money", "approval", "ai", "order", "export", "import", "tracker", "telegram")
AI = {"username": None, "role": "ai"}
NOBODY = {"username": None, "role": "unknown"}      # a sign-in with a username that doesn't exist
SUPPORT, BY_AI = "@staff", "@ai"                    # "persons" to filter by, besides the usernames
PAGE, MAX_PAGE, MAX_CSV = 50, 200, 20_000
_SECRET = re.compile(r"key|token|secret|passw|code", re.I)


# ---------------- making an entry ----------------
def note(user, action, target="", details="", money=False, company=None, ip=None):
    """user: {"username", "role"}. company: only if it isn't the one of the Store that saves it."""
    user = user or NOBODY
    return {"at": time.time(), "company": company, "username": user["username"], "role": user["role"],
            "kind": action.split(".")[0], "action": action, "target": plain(target, 120), "details": plain(details, 500),
            "money": money, "ip": ip and plain(ip, 64)}


def login(user, action, ip, details=""):
    """About signing in. FleetMind staff belong to no company, and what someone typed as a username that doesn't exist is
    not kept: it is often a password."""
    company = user["company"] if user and user["role"] != "superadmin" else None
    return note(user, action, details=details, company=company or PLATFORM, ip=ip)


def _value(key, v):
    if v is None or v == "" or v == []:
        return "nothing"
    if isinstance(v, bool):
        return "on" if v else "off"
    if key == "role":
        return auth.role_name(v)
    if isinstance(v, (list, tuple)):
        return ", ".join(map(str, v))
    if isinstance(v, float):
        v = f"{v:.4f}".rstrip("0").rstrip(".")
    return f"EUR {v}" if "_eur" in key else str(v)


def setting(user, key, new, default=None):
    """For Store.set_setting: old value -> the entry, or None if nothing changed. default: in force if it was never set."""
    def entry(old):
        old = default if old is None else old
        if old == new:
            return None
        said = "changed" if _SECRET.search(key) else f"{_value(key, old)} -> {_value(key, new)}"
        price = key.startswith("pricing_")
        return note(user, "money.rates" if price else "settings.change", key, said, money=price)
    return entry


def changes(before, after):
    """"role: dispatcher -> driver; vehicle: nothing -> LV-T02", or "" if nothing changed."""
    return "; ".join(f"{k}: {_value(k, before[k])} -> {_value(k, after[k])}" for k in after if before[k] != after[k])


# ---------------- reading it ----------------
def _day(text, end=False):
    """The start of that day in Riga (end: of the next one) in seconds since 1970, or None."""
    if not text:
        return None
    try:
        d = date.fromisoformat(text)
        return datetime.combine(d + timedelta(days=end), datetime.min.time(), RIGA).timestamp()
    except (ValueError, OverflowError):
        raise ValueError("dates must be like 2026-12-31") from None


def _scope(request, company):
    """(company id, or None for everything FleetMind staff did; error). A company admin only ever gets their own."""
    t = request.state.tenant
    if request.state.user["role"] != "superadmin":
        return t.id, None if company in (None, "", t.id) else "you only see your own company's log"
    if company and company not in {c["id"] for c in t.store.companies()}:
        return None, "unknown company"
    return company or None, None


def _view(row, user):
    """What this reader may see of an entry."""
    if user["role"] == "superadmin":
        if row["money"]:
            row["details"] = auth.HIDDEN
        row["details"], row["target"] = auth.mask_money_text(row["details"]), auth.mask_money_text(row["target"])
    elif row["role"] == "superadmin":                      # the company sees that support did it, not which person or from where
        row["username"], row["ip"] = None, None
    return row


def _read(request, company, person, kind, start, end, before, limit):
    """(rows, the company they are from, refusal)."""
    cid, err = _scope(request, company)
    if err:
        return None, cid, JSONResponse({"ok": False, "error": err}, status_code=404 if err == "unknown company" else 403)
    try:
        since, until = _day(start), _day(end, end=True)
        if kind and kind not in KINDS:
            raise ValueError("kind must be one of " + ", ".join(KINDS))
    except ValueError as e:
        return None, cid, JSONResponse({"ok": False, "error": str(e)}, status_code=422)
    role, store = {SUPPORT: "superadmin", BY_AI: "ai"}.get(person), request.state.tenant.store
    person = person and plain(person, 64)
    if person and request.state.user["role"] != "superadmin" and person in {u["username"] for u in store.staff()}:
        return [], cid, None                               # a filter must not confirm which support person it was
    rows = store.audit(cid, username=None if role else person or None, role=role, kind=kind or None, since=since,
                       until=until, before=before, limit=limit)
    return [_view(r, request.state.user) for r in rows], cid, None


@router.get("/api/audit")
def audit_list(request: Request, company: str | None = None, person: str | None = None, kind: str | None = None,
               start: str | None = None, end: str | None = None, before: int | None = Query(None, ge=1, lt=2**31), limit: int = PAGE):
    """Newest first. before: the id where the page before ended ("next"). Staff without a company: what staff did."""
    limit = max(1, min(limit, MAX_PAGE))
    rows, cid, no = _read(request, company, person, kind, start, end, before, limit + 1)
    if no:
        return no
    store = request.state.tenant.store
    people = store.staff() if cid is None else store.people().get(cid, [])
    return {"ok": True, "company": cid, "entries": rows[:limit], "next": rows[limit - 1]["id"] if len(rows) > limit else None,
            "people": [{"username": u["username"], "name": u["name"]} for u in people], "kinds": KINDS}


@router.get("/api/audit.csv")
def audit_csv(request: Request, company: str | None = None, person: str | None = None, kind: str | None = None,
              start: str | None = None, end: str | None = None):
    rows, cid, no = _read(request, company, person, kind, start, end, None, MAX_CSV + 1)
    if no:
        return no
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(["Time (Riga)", "Company", "User", "Role", "Action", "Target", "Details", "Network address"])
    for r in rows[:MAX_CSV]:
        when = datetime.fromtimestamp(r["at"], RIGA).strftime("%Y-%m-%d %H:%M:%S")
        w.writerow([csv_cell(x) for x in (when, r["company"], r["username"] or "", auth.role_name(r["role"]), r["action"], r["target"],
                                          r["details"], r["ip"] or "")])
    if len(rows) > MAX_CSV:
        w.writerow([f"Only the newest {MAX_CSV} entries are in this file. Choose a shorter period for the rest."])
    used = "; ".join(f"{k}: {v}" for k, v in (("person", person), ("kind", kind), ("from", start), ("to", end)) if v)
    request.state.tenant.store.add_audit(note(request.state.user, "export.audit", details=used, company=cid or PLATFORM))
    return Response("\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="fleetmind-audit-log.csv"', "Cache-Control": "no-store"})
