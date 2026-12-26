"""FleetMind API. Run: uvicorn backend.app:app --port 8000"""
import json
import logging
import mimetypes
import os
import re
import secrets
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AfterValidator, BaseModel

from . import (ai, ai_log, audit, auth, backup, company_setup, errorlog, fuel_service, invoices, llm, parse_order, photos, places, privacy,
               quotes, report, retention, sealed, services, setup_import, status, telegram_bot, tracking, whatif)
from .agents import AGENTS, use_rates_of
from .data import DEPOTS, LOCATIONS
from .db import DEFAULT_COMPANY, NotActive, Store, iso_week
from .gtm import GtmAgent
from .sim import clock_str
from .tenants import MODES, REPLACE_KEY, SAMPLE_DEPOT, SETUP_KEYS, Tenants
from .trackers import inbox
from .trackers.base import TrackerError
from .untrusted import plain
from .web_security import BodyLimit, Requests, SecurityHeaders, client_ip, content_policy
from .words import count

log = logging.getLogger(__name__)
Text = Annotated[str, AfterValidator(plain)]      # one line that people typed: no control or invisible characters

# The map's worker is docs/assets/maplibre-gl-worker-*.mjs. Browsers refuse a module worker that isn't
# served as JavaScript, and some systems' MIME tables don't know .mjs.
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("text/javascript", ".js")      # some Windows PCs say text/plain, which "nosniff" refuses
mimetypes.add_type("text/css", ".css")

def _load_dotenv(path=Path(__file__).resolve().parent.parent / ".env"):
    """KEY=value lines from .env (TOMTOM_API_KEY, HERE_API_KEY, ...). Never overrides real env vars,
    values are never logged. Tests set FLEETMIND_NO_DOTENV=1 so they can't pick up real keys."""
    if os.getenv("FLEETMIND_NO_DOTENV") or not path.is_file():
        return
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.removeprefix("export ").split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


errorlog.setup()
_load_dotenv()
llm.init()
tenants = Tenants(Store())
demo = tenants.get(DEFAULT_COMPANY)       # the public demo company, also where guests look
ai.plug_in(ai_log.DbLedger(demo.store), tenants.ai_cap)      # before any company starts: the log and each daily AI cap
use_rates_of(lambda cid: tenants.get(cid).rates())            # estimates for a live company's breakdowns
gtm = GtmAgent(demo.world, demo.store)    # FleetMind's own sales outreach (super admin only)


def seed_demo_users(st, env=None):
    """First start: create the demo accounts. A password set in the environment also replaces the saved
    one, so changing FLEETMIND_PW_ADMIN and restarting changes the admin's password. Returns who changed."""
    users, changed = auth.demo_users(env), []
    st.seed_users(users, auth.hash_password)
    for u in users:
        if u["password_from_env"]:
            row = st.get_user(u["username"])
            if row and not auth.verify_password(u["password"], row["password_hash"]):
                st.set_password(u["username"], auth.hash_password(u["password"]))
                changed.append(u["username"])
    return changed


seed_demo_users(demo.store)
for _u in auth.DEMO_USERS:
    if (demo.store.company_user(_u["username"]) or {}).get("role") == "employee":      # still a dispatcher
        demo.store.seed_trucks(_u["username"], sorted(demo.world.vehicles)[:auth.EMPLOYEE_DEFAULT_TRUCKS])
if _open := auth.refused_defaults():
    log.warning("public server: these demo accounts can't sign in with their published default password. Set: %s",
                ", ".join(map(auth.password_env, _open)))
sessions = auth.Sessions(demo.store)
login_limiter = auth.LoginLimiter()
for _t in tenants.all():
    _t.start()
    _t.world.add_log("Orchestrator", f"FleetMind online with {count(len(_t.world.vehicles), 'vehicle')}. Agent mode: "
                     f"{ {'claude': 'Claude (subscription via Claude Code)', 'api': 'rules engine, Claude API for exceptions'}.get(llm.status()['mode'], 'rules engine')}.")
gtm.start()   # drafts only leads that have no saved draft yet


@asynccontextmanager
async def lifespan(_app):
    backup.start()                              # a daily database backup, only with BACKUP_ENABLED=1
    cleaning = retention.start(tenants.store)   # deletes what is older than its period, every day
    yield
    if cleaning:
        cleaning.set()
    await run_in_threadpool(tenants.stop)       # a clean shutdown (SIGTERM, Ctrl+C) saves everything one last time


# no /docs and /openapi.json: they would show every route to anyone
app = FastAPI(title="FleetMind", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.state.tenants = tenants                     # for privacy.py
app.add_middleware(BodyLimit)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# Optional password. When DEMO_KEY is set, anything that changes the fleet or calls Claude
# (events, approvals, chat, controls) needs it. Viewing the dashboard stays open.
DEMO_KEY = os.getenv("DEMO_KEY", "").strip()


@app.middleware("http")
async def require_key(request: Request, call_next):
    # /api/gtm/open stays open: prospects arriving from an email link don't have the key.
    if (DEMO_KEY and request.method == "POST" and request.url.path.startswith("/api/")
            and request.url.path not in ("/api/gtm/open", "/api/telegram/webhook", "/api/trackers/gateway")
            and not request.url.path.startswith("/api/auth/")):
        given = request.headers.get("x-demo-key") or request.query_params.get("key") or ""
        if not secrets.compare_digest(given.encode("utf-8", "replace"), DEMO_KEY.encode()):
            return JSONResponse({"ok": False, "error": "wrong or missing demo key"}, status_code=401)
    return await call_next(request)


@app.middleware("http")
async def require_role(request: Request, call_next):
    """Logins and roles on every /api endpoint (see auth.PERMISSIONS). Not listed = refused."""
    path = request.url.path
    if request.method == "OPTIONS" or not path.startswith("/api/"):
        return await call_next(request)        # CORS preflight and the static dashboard files
    found, roles = auth.rule_for(request.method, path)
    if not found:
        # Deny by default. The usual cause in practice is a server older than the dashboard (a process started
        # before an update, or a deploy of an older branch), so say that instead of a bare "not allowed".
        return JSONResponse({"ok": False, "error": f"not allowed: this server doesn't know {request.method} {path}. "
                             "If the dashboard was just updated, restart the server or deploy the same version."},
                            status_code=403)
    user = await run_in_threadpool(sessions.get, auth.token_from(request))      # may read the database
    request.state.user = user
    if roles is auth.OPEN:
        return await call_next(request)
    if not user:
        return JSONResponse({"ok": False, "error": "login required"}, status_code=401)
    if user.get("must_change_password") and path.rstrip("/") not in auth.WITH_TEMPORARY_PASSWORD:
        return JSONResponse({"ok": False, "error": "choose your own password first", "code": auth.PASSWORD_CHANGE_REQUIRED},
                            status_code=403)
    if user["role"] not in roles:
        return JSONResponse({"ok": False, "error": f"your role ({auth.role_name(user['role'])}) can't do this"}, status_code=403)
    request.state.tenant = tenants.get(user["company"])       # the only company this request can reach
    if request.state.tenant is None:
        return JSONResponse({"ok": False, "error": "this company isn't active"}, status_code=403)
    writes, t = request.method == "POST", request.state.tenant
    if writes and t.store.replaced:
        return _updating()
    response = await call_next(request)
    if writes and not await run_in_threadpool(t.save):      # saved before the answer: "ok" is never lost in a crash
        return _updating()
    if user["role"] in auth.NO_MONEY:
        response = await _without_money(response)
    return response


app.add_middleware(Requests)                 # around everything that can go wrong
app.add_middleware(SecurityHeaders, policy=content_policy(Path(__file__).resolve().parent.parent / "docs"))    # outermost


def _updating():
    """A newer process saves this company now (db.Store.take_over): a change made here would be lost."""
    return JSONResponse({"ok": False, "error": "FleetMind is being updated: try again in a moment"}, status_code=503,
                        headers={"Retry-After": "5"})


async def _without_money(response):
    """Guest view: every JSON answer goes through auth.hide_money, so a new endpoint can't leak money."""
    if not response.headers.get("content-type", "").startswith("application/json"):
        return response
    body = b"".join([chunk async for chunk in response.body_iterator])
    try:
        data = auth.hide_money(json.loads(body))
    except ValueError:
        return JSONResponse({"ok": False, "error": "unreadable answer"}, status_code=500)
    headers = {k: v for k, v in response.headers.items() if k.lower() not in ("content-length", "content-type")}
    return JSONResponse(data, status_code=response.status_code, headers=headers)


class LoginIn(BaseModel):
    username: Text
    password: str


@app.get("/api/auth/demo-accounts")
def demo_accounts():
    """Shown on the login page. A password is included only for a local default (not one set in the
    environment) and only while PUBLIC_DEMO is off."""
    hide = auth.public_demo()
    accounts = []
    for u in auth.demo_users():
        if not u.get("public", True):
            continue
        a = {k: u[k] for k in ("username", "name", "role")} | {"vehicle_id": u.get("vehicle_id")}
        if not hide and not u["password_from_env"]:
            a["password"] = u["password"]
        accounts.append(a)
    return {"accounts": accounts, "guest": True, "passwords_shown": any("password" in a for a in accounts)}


def _lang_home(user):
    """(store, bot) that keep this account's language: its own company's. FleetMind staff belong to no carrier and look at
    different ones, so theirs is in the default company, like their sign-in."""
    t = tenants.get(DEFAULT_COMPANY if user["role"] == "superadmin" else user["company"])
    return (t.store, t.bot) if t else (None, None)


def _with_lang(user):
    """The signed-in user plus "lang": lv, ru or en, or None if they never chose one."""
    if not user:
        return user
    store_ = None if user["role"] == "guest" else _lang_home(user)[0]
    return user | {"lang": store_ and telegram_bot.account_lang(store_, user["username"])}


def _signed_in(request, token):
    """The answer to a sign-in: the token, also as a cookie, and who you are."""
    r = JSONResponse({"ok": True, "token": token, "user": _with_lang(sessions.get(token))})
    https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    r.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_TTL_S, httponly=True, samesite="lax", secure=https)
    return r


def _too_many(wait):
    return JSONResponse({"ok": False, "error": f"too many failed sign-ins: try again in {wait} s"},
                        status_code=429, headers={"Retry-After": str(wait)})


WRONG_LOGIN = {"ok": False, "error": "wrong username or password"}       # a disabled account gets the same answer


@app.post("/api/auth/guest")
def login_guest(request: Request):
    """'View as guest': a read-only company admin view for the public demo. No password."""
    if not guest_limiter.allow(client_ip(request)):          # each one is a row in the database
        return JSONResponse({"ok": False, "error": "too many guest visits: try again in a minute"}, status_code=429,
                            headers={"Retry-After": "60"})
    return _signed_in(request, sessions.create(auth.GUEST_USER))


@app.post("/api/auth/login")
def login(body: LoginIn, request: Request):
    ip, name = client_ip(request), body.username[:64]
    wait = login_limiter.retry_after(ip, name)
    if wait:
        return _too_many(wait)
    u = demo.store.get_user(name)
    # an unknown name takes as long as a wrong password, so the time doesn't tell which accounts exist
    right = auth.verify_password(body.password[:auth.PASSWORD_MAX], u["password_hash"] if u else auth.NOBODY)
    if not u or not right or u["status"] != "active" or auth.default_refused(u["username"], body.password):
        login_limiter.failed(ip, name)
        why = ("unknown username" if not u else "wrong password" if not right else "the account is disabled"
               if u["status"] != "active" else "the published default password")
        demo.store.add_audit(audit.login(u, "login.failed", ip, why))
        return JSONResponse(WRONG_LOGIN, status_code=401)
    t = tenants.get(u["company"] or DEFAULT_COMPANY)
    if t is None:
        demo.store.add_audit(audit.login(u, "login.failed", ip, "the company isn't active"))
        return JSONResponse({"ok": False, "error": "this company isn't active"}, status_code=403)
    token = sessions.create(u | {"company": t.id}, audit.login(u, "login.ok", ip))
    if token is None:                      # disabled or reset in this very moment
        return JSONResponse(WRONG_LOGIN, status_code=401)
    login_limiter.succeeded(ip, name)
    t.world.add_log("Orchestrator", f"{u['name']} signed in ({auth.role_name(u['role'])}).", "info")
    return _signed_in(request, token)


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


@app.post("/api/auth/password")
def change_password(body: PasswordIn, request: Request):
    """Change your own password. Ends your sessions everywhere and starts a fresh one here."""
    me_, ip = request.state.user, client_ip(request)
    wait = login_limiter.retry_after(ip, me_["username"])
    if wait:
        return _too_many(wait)
    old = sessions.store.get_user(me_["username"])
    if not old or not auth.verify_password(body.current_password[:auth.PASSWORD_MAX], old["password_hash"]):
        login_limiter.failed(ip, me_["username"])
        sessions.store.add_audit(audit.login(me_, "login.failed", ip, "wrong current password when changing it"))
        return JSONResponse({"ok": False, "error": "the current password is wrong"}, status_code=403)
    if err := auth.new_password_error(body.new_password, body.current_password, me_["username"]):
        return JSONResponse({"ok": False, "error": err}, status_code=422)
    new = auth.hash_password(body.new_password)
    token = None
    if sessions.store.set_password(me_["username"], new, instead_of=old["password_hash"],
                                   note=audit.login(me_, "user.own_password", ip)):
        token = sessions.create(me_ | {"password_hash": new})
    if token is None:                      # disabled or reset in this very moment
        return JSONResponse({"ok": False, "error": "login required"}, status_code=401)
    return _signed_in(request, token)


@app.post("/api/auth/logout")
def logout(request: Request):
    who = request.state.user
    sessions.drop(auth.token_from(request), audit.login(who, "login.out", client_ip(request)) if who and who["role"] != "guest" else None)
    r = JSONResponse({"ok": True})
    r.delete_cookie(auth.COOKIE)
    return r


@app.post("/api/auth/logout-all")
def logout_all(request: Request):
    """'Log out on all devices': ends every session of this user, this one too. A guest only ends its own."""
    if not request.state.user:
        return JSONResponse({"ok": False, "error": "login required"}, status_code=401)
    sessions.drop_all(auth.token_from(request), audit.login(request.state.user, "login.out_everywhere", client_ip(request)))
    r = JSONResponse({"ok": True})
    r.delete_cookie(auth.COOKIE)
    return r


@app.get("/api/auth/me")
def me(request: Request):
    return {"ok": True, "user": _with_lang(request.state.user)}


class LanguageIn(BaseModel):
    lang: str            # lv | ru | en


@app.post("/api/auth/language")
def set_language(body: LanguageIn, request: Request):
    """Your own language, on every device and in Telegram (telegram_bot.LANGS_KEY)."""
    if body.lang not in telegram_bot.LANGS:
        return JSONResponse({"ok": False, "error": "the language must be lv, ru or en"}, status_code=422)
    user = request.state.user
    telegram_bot.save_lang(*_lang_home(user), user["username"], body.lang, by=user["name"])
    return {"ok": True, "lang": body.lang}


# ---------- driver phone view ----------
class ProofIn(BaseModel):
    receiver: Text | None = None
    signed: bool = False
    photos: int = 0          # how many photos the driver took (the images go up separately: POST /api/driver/photo)
    damaged: bool = False
    note: Text | None = None


class DriverActionIn(BaseModel):
    action: str            # arrived | loaded | delivered | break
    proof: ProofIn | None = None   # Delivered only


class ProblemIn(BaseModel):
    note: Text = ""
    id: Text | None = None         # made by the phone: a report sent again after a lost answer counts once
    vehicle: Text | None = None    # the truck it is about: the report may have waited on the phone


def _driver_vehicle(t, request):
    vid = request.state.user.get("vehicle_id")
    return vid if vid in t.world.vehicles else None


@app.get("/api/driver/me")
def driver_me(request: Request):
    t = request.state.tenant
    vid = _driver_vehicle(t, request)
    if not vid:
        return JSONResponse({"ok": False, "error": "no vehicle is linked to this driver account"}, status_code=404)
    return {"ok": True, "user": request.state.user} | t.world.driver_view(vid)


class PhotoIn(BaseModel):
    content_b64: str
    job_id: str | None = None       # default: the vehicle's current order (or one it just delivered, from the queue)


@app.exception_handler(NotActive)
def not_active(_request, _e):
    return JSONResponse({"ok": False, "error": "this company isn't active"}, status_code=403)


@app.exception_handler(photos.PhotoStoreError)
def photo_store_down(_request, e):
    return JSONResponse({"ok": False, "error": e.detail}, status_code=e.status_code)


@app.post("/api/driver/photo")
def driver_photo(p: PhotoIn, request: Request):
    """A delivery photo from the driver's phone: checked (size, really an image) and kept in the photo store."""
    t = request.state.tenant
    vid = _driver_vehicle(t, request)
    if not vid:
        return JSONResponse({"ok": False, "error": "no vehicle is linked to this driver account"}, status_code=404)
    jid, err = t.world.photo_order(vid, (p.job_id or "").strip()[:16] or None, limit=photos.MAX_PER_ORDER)
    if err:
        return JSONResponse({"ok": False, "error": err}, status_code=409)
    try:
        data, kind = photos.decode(p.content_b64)
    except ValueError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=422)
    pid = photos.save_for(t.store, jid, data, kind)
    who = request.state.user["name"]
    n = t.world.add_photo(jid, {"id": pid, "kind": kind, "bytes": len(data), "at": clock_str(t.world.sim), "by": who})
    return {"ok": True, "id": pid, "job": jid, "count": n}


@app.get("/api/orders/{jid}/photos/{pid}")
def order_photo(request: Request, jid: str, pid: str, link: bool = False):
    """One delivery photo, for the company admin and dispatchers: the image itself. With ?link=1 a photo in the bucket is
    answered with {"url"}, an address that opens it for a few minutes; a photo on the disk is still sent itself."""
    t = request.state.tenant
    with t.world.lock:
        job = t.world.jobs.get(jid)
        meta = next((m for m in (job or {}).get("photos") or [] if m["id"] == pid), None)
    if not meta:
        saved = t.store.get_order(jid)                    # delivered before yesterday: only in the database
        meta = next((m for m in ((saved or {}).get("data") or {}).get("photos") or [] if m["id"] == pid), None)
    if meta and link and (url := photos.link(t.id, jid, pid, meta["kind"])):      # only after every check above
        return JSONResponse({"ok": True, "url": url}, headers={"Cache-Control": "no-store"})
    hit = photos.load(t.id, jid, pid, meta["kind"]) if meta else None
    if not hit:
        return JSONResponse({"ok": False, "error": "photo not found"}, status_code=404)
    return Response(hit[0], media_type=hit[1], headers={"Cache-Control": "private, max-age=3600",
                                                        "X-Content-Type-Options": "nosniff"})


@app.post("/api/driver/action")
def driver_action(a: DriverActionIn, request: Request):
    t = request.state.tenant
    vid = _driver_vehicle(t, request)
    if not vid:
        return JSONResponse({"ok": False, "error": "no vehicle is linked to this driver account"}, status_code=404)
    r = t.world.driver_action(vid, a.action, by=request.state.user["name"], proof=a.proof.model_dump() if a.proof else None,
                              user=request.state.user)
    return r if r["ok"] else JSONResponse(r, status_code=409)


@app.post("/api/driver/problem")
def driver_problem(p: ProblemIn, request: Request):
    """'Report a problem': runs the same breakdown pipeline as a sensor alert or the dashboard button."""
    t = request.state.tenant
    vid = _driver_vehicle(t, request)
    if not vid:
        return JSONResponse({"ok": False, "error": "no vehicle is linked to this driver account"}, status_code=404)
    if p.vehicle and p.vehicle != vid:
        return JSONResponse({"ok": False, "error": f"this report is about {p.vehicle[:16]}, which isn't your vehicle any more: "
                                                   "call the office"}, status_code=409)
    with t.world.lock:
        v, rid = t.world.vehicles[vid], (p.id or "")[:40]
        if rid and rid in v.get("reports", ()):
            return {"ok": True, "event": "breakdown"}
        if v["status"] == "broken":
            return JSONResponse({"ok": False, "error": "already reported: the Maintenance Agent is on it"}, status_code=409)
        if rid:
            v["reports"] = [*v.get("reports", ()), rid][-10:]
    note = " ".join(p.note.split())[:300]
    t.world.add_log("Fleet manager", f"Driver {request.state.user['name']} reported a problem on {vid}"
                  + (f": \"{note}\"" if note else "."), "alert")
    return t.team.trigger("breakdown", vid, source="driver", note=note)


# ---------- companies (FleetMind staff) ----------
class CompanyIn(BaseModel):
    name: Text
    mode: str = "live"          # live (its own fleet, starts empty) | simulation (the sample fleet)


@app.get("/api/companies")
def companies(request: Request):
    """Every carrier on this server with its admins, and which one you are looking at now."""
    people = demo.store.people()
    return {"ok": True, "viewing": request.state.tenant.id, "companies": [
        c | {"users": len(people.get(c["id"], [])),
             "admins": [{k: u[k] for k in ("username", "name", "status")} for u in people.get(c["id"], [])
                        if u["role"] == "logistics_admin"]} for c in demo.store.companies()]}


@app.post("/api/companies")
def company_create(body: CompanyIn, request: Request):
    name = " ".join(body.name.split())[:120]
    if len(name) < 2:
        return JSONResponse({"ok": False, "error": "give the company's name"}, status_code=422)
    if body.mode not in MODES:
        return JSONResponse({"ok": False, "error": "mode must be live or simulation"}, status_code=422)
    return {"ok": True, "company": tenants.create(
        name, body.mode, audit.note(request.state.user, "company.create", details=f"{name}, {body.mode}")).info}


@app.post("/api/companies/{cid}/view")
def company_view(cid: str, request: Request):
    """Support: look at this company (read only) until you pick another one or sign out."""
    if tenants.get(cid) is None:
        return JSONResponse({"ok": False, "error": "unknown or inactive company"}, status_code=404)
    sessions.set_company(auth.token_from(request), cid, audit.note(request.state.user, "company.view", cid, company=cid))
    return {"ok": True, "viewing": cid}


class CompanyAdminIn(BaseModel):
    username: str
    name: str = ""           # only for a new account


@app.post("/api/companies/{cid}/admin")
def company_admin(cid: str, body: CompanyAdminIn, request: Request):
    """The only thing FleetMind staff can do to a company's accounts: create the first admin of a company that has no
    users yet, or give an admin who is locked out a new temporary password."""
    t = tenants.get(cid)
    if t is None:
        return JSONResponse({"ok": False, "error": "unknown or inactive company"}, status_code=404)
    username, err = auth.clean_username(body.username)
    if err:
        return JSONResponse({"ok": False, "error": err}, status_code=422)
    u = t.store.company_user(username)
    if u:
        if (u["role"], u["status"]) != ("logistics_admin", "active"):
            return JSONResponse({"ok": False, "error": "only an active company admin's password can be reset here"}, status_code=409)
        return _reset_password(t, u, "FleetMind support", request.state.user)
    if t.store.list_users():
        return JSONResponse({"ok": False, "error": "this company already has users: its own admin adds more"}, status_code=409)
    name = _person_name(body.name)
    if not name:
        return JSONResponse({"ok": False, "error": "give the person's name"}, status_code=422)
    return _create_user(t, "FleetMind support", request.state.user, username, name, "logistics_admin", first=True)


class EventIn(BaseModel):
    type: str
    vehicle_id: str | None = None


class ApprovalIn(BaseModel):
    option_id: str | None = None
    approve: bool = True


class ChatIn(BaseModel):
    message: str


class ControlIn(BaseModel):
    action: str            # pause | resume | speed
    value: float | None = None


# ---------- company settings, dispatcher trucks and the approval limit ----------
def job_cost(t, job, rates, suggestion=None):
    """What this order costs with its vehicle (or the suggested one, or the smallest type that fits)."""
    if job.get("vehicle_type"):
        vtype, empty = job["vehicle_type"], job.get("empty_km", 0.0)
    elif suggestion:
        vtype, empty = t.world.vehicles[suggestion["vehicle"]]["type"], suggestion["deadhead_km"]
    else:
        vtype, empty = quotes.pick_type(job["weight"]), 0.0
    return quotes.trip_cost(rates, vtype, job["est_km"], empty)


def own_trucks(t, user):
    """The vehicles an employee looks after; None = every vehicle (admins)."""
    return set(t.store.trucks_for(user["username"])) if user and user["role"] == "employee" else None


def can_decide(t, user, appr, limit):
    """(allowed, reason). Admins decide any approval, dispatchers up to the limit, nobody else. A cost nobody knows can't be
    compared with the limit: the admin decides (a company always has an active one, see Store.change_user)."""
    if user["role"] == "logistics_admin":
        return True, None
    if user["role"] == "employee":
        if appr.get("cost_eur") is None:
            return False, f"The cost isn't known: sent to {t.admin_name()} for approval."
        if appr["cost_eur"] <= limit:
            return True, None
        return False, f"Over your €{limit:g} limit: sent to {t.admin_name()} for approval."
    if user["role"] == "guest":
        return False, "Guest view is read only. Sign in to decide."
    return False, "Only the company decides its own approvals."


def can_undo(t, user, action, mine=None):
    """mine: own_trucks(t, user), if the caller has it already."""
    if user["role"] == "logistics_admin":
        return True
    if user["role"] == "employee":
        mine = own_trucks(t, user) if mine is None else mine
        return bool(action["vehicles"]) and set(action["vehicles"]) <= mine
    return False


def actions_for(t, user):
    out, mine = t.world.actions_view(), own_trucks(t, user)      # read once, not once per action
    for a in out:
        a["can_undo"] = a["reversible"] and a["state"] == "done" and can_undo(t, user, a, mine)
        a["can_redo"] = a["redoable"] and a["state"] == "undone" and can_undo(t, user, a, mine)
    return auth.hide_money(out) if user["role"] == "superadmin" else out        # guests: see the middleware


@app.get("/api/state")
def state(request: Request, since: int = 0):
    t = request.state.tenant
    s = t.world.snapshot(log_after=since)
    s["approvals"] = [{k: v for k, v in a.items() if k != "apply"} for a in s["approvals"]]
    s["agents"] = llm.status() if request.state.user["role"] == "superadmin" else llm.public_status()
    s["agent_roles"] = AGENTS
    s["key_required"] = bool(DEMO_KEY)
    user = request.state.user
    role = user["role"]
    s["user"] = user
    cfg = t.settings()
    limit = cfg["approval_limit_eur"]
    mine = own_trucks(t, user)
    s["me"] = {"role": role, "trucks": sorted(mine) if mine is not None else None,
               "approval_limit_eur": limit if role == "employee" else None,
               "can_write": role in auth.DISPATCH, "admin_name": t.admin_name()}
    s["company"] = {"id": t.id, "name": cfg["company_name"], "mode": t.world.mode}
    s["setup"] = t.setup_state()
    for a in s["approvals"]:
        a["can_decide"], a["blocked_reason"] = can_decide(t, user, a, limit)
    for v in s["vehicles"]:
        v["mine"] = mine is None or v["id"] in mine
    s["actions"] = actions_for(t, user)[:60]
    s["ask_first"] = sorted(t.world.ask_first_kinds)
    s["action_kinds"] = t.world.ACTION_KINDS
    if role not in auth.ADMIN_VIEW:        # customer prices, revenue and profit are for the company admin
        s["jobs"] = [{k: v for k, v in j.items() if k not in auth.PRICE_FIELDS} for j in s["jobs"]]
        for k in auth.REVENUE_KPIS:
            s["kpi"].pop(k, None)
    if role == "superadmin" or role in auth.NO_MONEY:    # support and guest view: no trip costs or savings
        for k in auth.COST_KPIS:
            s["kpi"][k] = None
        s["kpi"].pop("costs_known")        # hidden isn't the same as "not known"
        s["history"] = [{k: v for k, v in h.items() if k != "cost"} for h in s["history"]]
        s["approvals"], s["log"] = auth.hide_money(s["approvals"]), auth.hide_money(s["log"])
        for v in s["vehicles"]:
            if v.get("energy_stop"):
                v["energy_stop"] = None
    if role == "superadmin":
        s["gtm_kpi"] = gtm.kpi()
    else:      # sales outreach is for the superadmin only
        s["gtm_kpi"] = None
        s["log"] = [e for e in s["log"] if e["agent"] != "GTM Agent"]
    return JSONResponse(s)      # already plain data: FastAPI's own conversion takes 30 ms for 100 vehicles, on the event loop


@app.get("/api/actions")
def actions(request: Request):
    """AI actions today, newest first, with Undo where it is allowed for you."""
    t = request.state.tenant
    return {"ok": True, "actions": actions_for(t, request.state.user)}


class UndoIn(BaseModel):
    reason: Text | None = None      # why: kept as company memory
    ask_first: bool = False         # company admin: this kind of action needs approval from now on


@app.post("/api/actions/{aid}/undo")
def undo_action(aid: str, request: Request, body: UndoIn | None = None):
    t = request.state.tenant
    user = request.state.user
    body = body or UndoIn()
    a = next((x for x in t.world.actions_view() if x["id"] == aid), None)
    if not a:
        return JSONResponse({"ok": False, "error": "unknown action"}, status_code=404)
    if not can_undo(t, user, a):
        return JSONResponse({"ok": False, "error": "you can only undo AI actions on your own trucks"}, status_code=403)
    if body.ask_first and user["role"] not in auth.ADMIN:
        return JSONResponse({"ok": False, "error": f"only the company admin ({t.admin_name()}) can turn on Ask me first"},
                            status_code=403)
    if body.ask_first and a.get("kind") not in t.world.ACTION_KINDS:
        return JSONResponse({"ok": False, "error": "Ask me first isn't available for this kind of action"}, status_code=422)
    reason = (body.reason or "").strip()[:300] or None
    who = auth.signature(user)
    r = t.world.undo_action(aid, by=who, reason=reason, user=user)
    if not r["ok"]:
        return JSONResponse(r, status_code=409)
    if reason:                       # company memory: the agents see it next time (see AgentTeam._decide)
        m = t.store.add_memory(r["kind"], r["agent"], r["text"], reason, body.ask_first, by=user["name"])
        with t.world.lock:
            t.world.memory = (t.world.memory + [m])[-200:]
        r["memory"] = m
    if body.ask_first:
        t.set_ask_first(t.world.ask_first_kinds | {r["kind"]}, user["name"], user)
        t.world.add_log("Fleet manager", f"{user['name']} turned on Ask me first for "
                      f"{t.world.ACTION_KINDS[r['kind']].lower()}: the AI team will ask before doing it.", "approval")
    r["ask_first"] = sorted(t.world.ask_first_kinds)
    return r


@app.post("/api/actions/{aid}/redo")
def redo_action(aid: str, request: Request):
    """After an Undo: put the AI action back if that is still possible; otherwise the answer says why not."""
    t = request.state.tenant
    user = request.state.user
    a = next((x for x in t.world.actions_view() if x["id"] == aid), None)
    if not a:
        return JSONResponse({"ok": False, "error": "unknown action"}, status_code=404)
    if not can_undo(t, user, a):
        return JSONResponse({"ok": False, "error": "you can only redo AI actions on your own trucks"}, status_code=403)
    r = t.world.redo_action(aid, by=auth.signature(user), user=user)
    return r if r["ok"] else JSONResponse(r, status_code=409)


@app.get("/api/whatif")
def what_if(request: Request, kind: str, vehicle: str | None = None, repair_min: int = whatif.DEFAULT_REPAIR_MIN,
            pickup: str | None = None, dropoff: str | None = None, weight: int | None = None, urgent: bool = False):
    """What if a vehicle breaks down, or an order is added? Runs on a copy: nothing real changes."""
    t = request.state.tenant
    if kind == "order" and (err := _wrong_places(t, pickup, dropoff)):
        return err
    r = whatif.what_if(t.world, kind, vehicle=vehicle, repair_min=repair_min, pickup=pickup, dropoff=dropoff,
                       weight=weight, urgent=urgent)
    if not r["ok"]:
        return JSONResponse(r, status_code=422)
    role = request.state.user["role"]
    if role == "superadmin" or role in auth.NO_MONEY:     # support and guest view: no trip costs
        r["cost_delta"] = None
    if kind == "order" and role in auth.ADMIN_VIEW:      # what the customer would pay (the quote)
        rates = t.rates()
        q = quotes.quote(rates, quotes.pick_type(weight), r["scenario"]["est_km"], 0.0, urgent)
        r["revenue_eur"] = q["price_eur"]
        if r["cost_delta"]:
            r["profit_eur"] = round(q["price_eur"] - r["cost_delta"]["total_eur"], 2)
    return r


@app.post("/api/demo/sample")
def demo_sample(request: Request):
    """Demo tour: add the sample orders (tagged sample, one loses money). Company admin only."""
    t = request.state.tenant
    if not t.world.SIMULATED:
        return JSONResponse({"ok": False, "error": "a live company gets no sample orders"}, status_code=409)
    ids, added = t.world.add_sample_orders(by=request.state.user["name"], user=request.state.user)
    return {"ok": True, "orders": ids, "added": added}


@app.post("/api/demo/sample/remove")
def demo_sample_remove(request: Request):
    """End the tour: the sample orders leave the board, the vehicles and the saved history."""
    t = request.state.tenant
    ids = t.world.remove_sample_orders(by=request.state.user["name"], user=request.state.user)
    t.store.sync(t.world, forget=ids)
    return {"ok": True, "removed": ids}


# ---------- company setup from a file (vehicles, drivers, depots); by hand and the first-run setup: company_setup.py ----------
class SetupFileIn(BaseModel):
    kind: str                  # depots | vehicles | drivers
    filename: Text = ""
    content_b64: str           # the file, base64 (the dashboard reads it in the browser)
    replace_sample: bool = False   # vehicles only: the imported vehicles replace the 30 sample vehicles


def _check_upload(t, f: SetupFileIn):
    if f.kind not in setup_import.KINDS:
        return None, JSONResponse({"ok": False, "error": "kind must be depots, vehicles or drivers"}, status_code=422)
    try:
        table = setup_import.read_table(f.filename[:200], setup_import.decode_upload(f.content_b64))
    except ValueError as e:
        return None, JSONResponse({"ok": False, "error": str(e)}, status_code=422)
    return setup_import.check(f.kind, table, setup_import.known_now(t.world)), None


@app.get("/api/setup")
def setup_info(request: Request):
    """What a company setup file needs (columns per kind) and how many rows are saved."""
    t = request.state.tenant
    saved = t.saved_setup()
    return {"ok": True, "kinds": {k: {"columns": list(setup_import.COLUMNS[k]), "required": list(setup_import.REQUIRED[k]),
                                      "saved": len(saved[SETUP_KEYS[k]])} for k in setup_import.KINDS},
            "vehicle_types": list(setup_import.VEHICLE_TYPES), "max_rows": setup_import.MAX_ROWS,
            "sample_vehicles": len(t.world.sample_vehicle_ids()), "sample_replaced": bool(saved[REPLACE_KEY]),
            "guide": company_setup.progress(t), "undo": company_setup.undo_view(t)}


def _replaces(t, f, result):
    """Sample vehicles a vehicles import with replace_sample would take off (ids in the file are kept)."""
    if f.kind != "vehicles" or not f.replace_sample:
        return []
    keep = {r["id"] for r in result["rows"]}
    return [vid for vid in t.world.sample_vehicle_ids() if vid not in keep]


@app.post("/api/setup/preview")
def setup_preview(request: Request, f: SetupFileIn):
    """Read and check the file. Saves nothing: the admin sees the rows and every error first."""
    t = request.state.tenant
    result, bad = _check_upload(t, f)
    if bad:
        return bad
    gone = _replaces(t, f, result)
    summary = setup_import.summary_of(f.kind, result)
    if gone:
        summary += f"; replaces the {count(len(gone), 'sample vehicle')}"
    return {"ok": True, "kind": f.kind, "summary": summary, "replaces": gone, **result}


@app.post("/api/setup/import")
def setup_save(f: SetupFileIn, request: Request):
    """Save a checked file. A file with any error saves nothing (fix it and try again)."""
    t = request.state.tenant
    result, bad = _check_upload(t, f)
    if bad:
        return bad
    if result["errors"]:
        return JSONResponse({"ok": False, "error": f"{count(len(result['errors']), 'error')} in the file: nothing was saved",
                             "errors": result["errors"]}, status_code=422)
    if not result["rows"]:
        return JSONResponse({"ok": False, "error": "no rows to save"}, status_code=422)
    rows = [{k: v for k, v in r.items() if k != "_row"} for r in result["rows"]]
    done = company_setup.save_file(t, request.state.user, f.kind, rows, f.filename, f.kind == "vehicles" and f.replace_sample)
    return {"ok": True, "kind": f.kind, "saved": len(rows), **done}


# ---------- autonomy metrics (AI activity) ----------
def _rates(c):
    auto, appr, undone = c.get("auto", 0), c.get("approval", 0), c.get("undone", 0)
    decided = auto + appr
    return {"auto": auto, "approval": appr, "undone": undone, "decisions": decided,
            "autonomy_pct": round(100 * auto / decided, 1) if decided else None,
            "undo_pct": round(100 * undone / auto, 1) if auto else None}


def autonomy_weeks(n, today=None):
    """The last n ISO weeks, newest first, with each one's Monday-Sunday label."""
    from datetime import timedelta
    today = today or datetime.now(timezone.utc).date()
    monday = today - timedelta(days=today.weekday())
    out = []
    for i in range(n):
        start = monday - timedelta(weeks=i)
        end = start + timedelta(days=6)
        out.append({"week": iso_week(start), "from": start.isoformat(), "to": end.isoformat(),
                    "label": f"{start.day} {start:%b} – {end.day} {end:%b}"})
    return out


@app.get("/api/autonomy")
def autonomy(request: Request, weeks: int = 6):
    """Per week and per action kind: AI decisions made on its own, sent for approval, and undone.
    Autonomy rate = on its own / (on its own + needed approval). Undo rate = undone / on its own."""
    t = request.state.tenant
    t.store.sync(t.world)
    ws = autonomy_weeks(max(1, min(int(weeks), 26)))
    counts = t.store.autonomy_counts([w["week"] for w in ws])
    out = []
    for w in ws:
        per = counts.get(w["week"], {})
        kinds = {k: _rates(per.get(k, {})) for k in t.world.ACTION_KINDS}
        total = {o: sum(c[o] for c in kinds.values()) for o in ("auto", "approval", "undone")}
        out.append(w | {"kinds": kinds, "total": _rates(total)})
    return {"ok": True, "weeks": out, "kinds": t.world.ACTION_KINDS,
            "how": {"autonomy_rate": "decisions the AI team made on its own ÷ all its decisions (on its own + sent "
                                     "to a person for approval)",
                    "undo_rate": "decisions made on its own that a person undid ÷ decisions made on its own",
                    "week": "calendar week (Monday to Sunday, UTC) in which the decision was made",
                    "counted": "assigning orders, reroutes, service trips and customer notices; decisions in "
                               "what-if copies are not counted"}}


# ---------- weekly savings report (company admin) ----------
def report_weeks(t):
    """The last 12 weeks, without those before the company existed. (The first company's start isn't known: all 12.)"""
    since = (t.info["created_at"] or "")[:10]
    weeks = autonomy_weeks(12)
    return [w for w in weeks if w["to"] >= since] or weeks[:1]


def savings_report(t, week=None):
    t.store.sync(t.world)
    weeks = report_weeks(t)
    w = next((x for x in weeks if x["week"] == week), None) if week else weeks[0]
    if w is None:
        return None, weeks
    counts = t.store.autonomy_counts([w["week"]]).get(w["week"], {})
    r = report.build(w, t.store.report_events(w["week"]), counts, t.world.ACTION_KINDS, t.settings()["company_name"],
                     simulated=t.world.SIMULATED)
    r["weeks"] = [{"week": x["week"], "label": x["label"]} for x in weeks]
    return r, weeks


@app.get("/api/report/savings")
def savings(request: Request, week: str | None = None):
    """This week's (or ?week=2026-W48) savings, each figure with how it was worked out."""
    t = request.state.tenant
    r, _ = savings_report(t, week)
    if r is None:
        return JSONResponse({"ok": False, "error": "pick one of the last 12 weeks, like 2026-W48"}, status_code=422)
    return r


@app.get("/api/report/savings/weeks")
def savings_weeks(request: Request):
    """Past weeks' reports at a glance (newest first): the four figures per week, each downloadable as CSV."""
    t = request.state.tenant
    t.store.sync(t.world)
    weeks = report_weeks(t)
    counts = t.store.autonomy_counts([w["week"] for w in weeks])
    name = t.settings()["company_name"]
    out = []
    for w in weeks:
        r = report.build(w, t.store.report_events(w["week"]), counts.get(w["week"], {}), t.world.ACTION_KINDS, name,
                         simulated=t.world.SIMULATED)
        out.append({k: w[k] for k in ("week", "label", "from", "to")} | {"sample": r["sample"]}
                   | {f["id"]: f["value"] for f in r["figures"]})
    return {"ok": True, "company": name, "weeks": out}


# ---------- invoices (company admin; made on request, never sent automatically) ----------
class InvoiceIn(BaseModel):
    order_id: str


@app.get("/api/invoices")
def invoice_list(request: Request):
    """Invoices made so far (newest first) and the delivered orders that don't have one yet."""
    t = request.state.tenant
    t.store.sync(t.world)
    done = t.store.invoiced_orders(t.id)
    ready = []
    for o in t.store.history("orders", limit=200, status="delivered"):
        if o["id"] in done:
            continue
        price = (o.get("data") or {}).get("price_eur")
        ready.append({"order_id": o["id"], "pickup": o["pickup"], "dropoff": o["dropoff"], "weight": o["weight"],
                      "customer": (o.get("data") or {}).get("customer"), "price_eur": price,
                      "sample": bool((o.get("data") or {}).get("sample"))})
    return {"ok": True, "invoices": t.store.invoices(t.id), "ready": ready,
            "missing": invoices.missing_details(t.settings()), "vat_rate": invoices.VAT_RATE}


@app.post("/api/invoices")
def invoice_create(body: InvoiceIn, request: Request):
    """The invoice for a delivered order. Asking again gives the same invoice and number."""
    t = request.state.tenant
    t.store.sync(t.world)
    order = t.store.get_order(body.order_id.strip()[:16])
    if not order:
        return JSONResponse({"ok": False, "error": "unknown order"}, status_code=404)
    if order["status"] != "delivered":
        return JSONResponse({"ok": False, "error": f"{order['id']} isn't delivered yet: invoices are for delivered "
                                                   "orders"}, status_code=409)
    if (order.get("data") or {}).get("price_eur") is None:
        return JSONResponse({"ok": False, "error": f"{order['id']} has no price"}, status_code=422)
    settings = t.settings()
    if missing := invoices.missing_details(settings):
        return JSONResponse({"ok": False, "error": "add your company's " + ", ".join(missing) + " in Settings first"},
                            status_code=422)
    who = request.state.user["name"]
    inv, created = t.store.create_invoice(order["id"], t.id, lambda seq: invoices.build(order, settings, seq),
                                        by=who, note=lambda x: audit.note(
                                            request.state.user, "money.invoice", x["number"],
                                            f"{order['id']}, EUR {x['total']:.2f}", money=True))
    if created:
        t.world.add_log("Fleet manager", f"{who} made invoice {inv['number']} for {order['id']} (not sent).", "approval")
    return {"ok": True, "created": created, "invoice": inv}


@app.get("/api/invoices/{number}.html")
def invoice_html(request: Request, number: str, download: bool = False):
    t = request.state.tenant
    inv = t.store.invoice(number)
    if not inv:
        return JSONResponse({"ok": False, "error": "unknown invoice"}, status_code=404)
    t.store.add_audit(audit.note(request.state.user, "export.invoice", inv["number"], "web page" if download else "opened to print"))
    headers = {"Content-Disposition": f'attachment; filename="invoice-{inv["number"]}.html"'} if download else {}
    return Response(invoices.to_html(inv), media_type="text/html; charset=utf-8", headers=headers)


@app.get("/api/invoices/{number}.pdf")
def invoice_pdf(request: Request, number: str):
    """The same invoice as a PDF file (always a download)."""
    t = request.state.tenant
    inv = t.store.invoice(number)
    if not inv:
        return JSONResponse({"ok": False, "error": "unknown invoice"}, status_code=404)
    pdf = invoices.to_pdf(inv)
    t.store.add_audit(audit.note(request.state.user, "export.invoice", inv["number"], "PDF"))
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="invoice-{inv["number"]}.pdf"'})


@app.get("/api/invoices/{number}")
def invoice_get(request: Request, number: str):
    t = request.state.tenant
    inv = t.store.invoice(number)
    if not inv:
        return JSONResponse({"ok": False, "error": "unknown invoice"}, status_code=404)
    return {"ok": True, "invoice": inv}


@app.get("/api/report/savings.csv")
def savings_csv(request: Request, week: str | None = None):
    t = request.state.tenant
    r, _ = savings_report(t, week)
    if r is None:
        return JSONResponse({"ok": False, "error": "pick one of the last 12 weeks, like 2026-W48"}, status_code=422)
    t.store.add_audit(audit.note(request.state.user, "export.savings", r["week"], "CSV"))
    return Response(report.to_csv(r), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="fleetmind-savings-{r["week"]}.csv"'})


# ---------- Telegram bot (off by default: see backend/telegram_bot.py) ----------
_telegram = telegram_bot.HttpTransport(os.environ["TELEGRAM_BOT_TOKEN"].strip()) if telegram_bot.enabled() else None
_telegram_lock = threading.Lock()


def _telegram_bot(t):
    """The company's bot, or None while Telegram is off. A company made since the start gets its bot here."""
    with _telegram_lock:
        if t.bot is None and _telegram:
            t.bot = telegram_bot.Bot(t.world, t.store, _telegram, users=t.store.company_user, tracking=t.tracking, save=t.save)
            t.bot.start()
    return t.bot


for _t in tenants.all():
    _telegram_bot(_t)
if _telegram and telegram_bot.secret_problem(os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()):
    log.warning("Telegram: %s", telegram_bot.secret_problem(os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()))


class LinkCodeIn(BaseModel):
    username: str


@app.get("/api/telegram")
def telegram_status(request: Request):
    """Is the bot on, and who is connected (usernames only; also while it is off, so they can be disconnected)."""
    t = request.state.tenant
    s = t.settings()
    return {"ok": True, "enabled": _telegram_bot(t) is not None, "linked": telegram_bot.linked(t.store),
            "company_on": bool(s["telegram_on"]), "summary_at": s["telegram_summary_at"]}


@app.post("/api/telegram/disconnect")
def telegram_disconnect(request: Request, body: LinkCodeIn):
    """Company admin: this account's Telegram chat stops working at once, and so does an unused code."""
    t = request.state.tenant
    u = t.store.company_user(body.username[:64])
    if not u:
        return _no_such_user()
    if telegram_bot.forget(t.store, t.bot, u["username"], audit.note(request.state.user, "telegram.disconnect", u["username"])):
        t.world.add_log("Fleet manager", f"{request.state.user['name']} disconnected {u['name']} from Telegram.", "approval")
    return {"ok": True, "linked": telegram_bot.linked(t.store)}


@app.post("/api/telegram/link-code")
def telegram_link_code(request: Request, body: LinkCodeIn):
    """Company admin: a one-time code a driver (or the admin) sends the bot as /start CODE."""
    t = request.state.tenant
    if not _telegram_bot(t):
        return JSONResponse({"ok": False, "error": "the Telegram bot is off (TELEGRAM_ENABLED and TELEGRAM_BOT_TOKEN)"},
                            status_code=409)
    u = t.store.company_user(body.username[:64])
    if not u or u["role"] not in ("driver", "logistics_admin") or u["status"] != "active":
        return JSONResponse({"ok": False, "error": "codes are for driver and company admin accounts"}, status_code=404)
    return _telegram_code(t, request.state.user, u["username"])


def _telegram_code(t, user, username, lang=None):
    t.store.add_audit(audit.note(user, "telegram.code", username))
    code = t.bot.make_code(username, lang)
    return JSONResponse({"ok": True, "code": code, "valid_min": telegram_bot.LINK_TTL_S // 60, "link": telegram_bot.start_link(code)},
                        headers={"Cache-Control": "no-store"})


def _driver_telegram(t, username):
    bot = _telegram_bot(t)
    return {"ok": True, "enabled": bot is not None and bot.company_on(), "linked": username in telegram_bot.linked(t.store),
            "code_open": bot is not None and bot.code_open(username)}


@app.get("/api/driver/telegram")
def driver_telegram(request: Request):
    """The driver's own Telegram: can they use it, is a chat connected, and does a code still wait to be used."""
    return _driver_telegram(request.state.tenant, request.state.user["username"])


class DriverTelegramIn(BaseModel):
    lang: str | None = None       # the driver page's language: the bot starts in it


@app.post("/api/driver/telegram/code")
def driver_telegram_code(request: Request, body: DriverTelegramIn):
    """A one-time code for the driver's own account."""
    t, user = request.state.tenant, request.state.user
    if not _driver_telegram(t, user["username"])["enabled"]:
        return JSONResponse({"ok": False, "error": "Telegram is off for your company"}, status_code=409)
    return _telegram_code(t, user, user["username"], body.lang)


@app.post("/api/driver/telegram/disconnect")
def driver_telegram_disconnect(request: Request):
    t, user = request.state.tenant, request.state.user
    if telegram_bot.forget(t.store, t.bot, user["username"], audit.note(user, "telegram.disconnect", user["username"])):
        t.world.add_log("Fleet manager", f"{user['name']} disconnected Telegram.", "info")
    return _driver_telegram(t, user["username"])


@app.post("/api/telegram/webhook")
async def telegram_webhook(request: Request):
    """Telegram -> FleetMind. 404 while the bot is off; the secret header must match when it is on. Telegram sends an
    update again after any answer but 2xx."""
    bots = {t.id: t.bot for t in tenants.all() if t.bot}
    if not bots and not _telegram:
        return JSONResponse({"ok": False, "error": "not found"}, status_code=404)
    secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "").strip()
    given = request.headers.get("x-telegram-bot-api-secret-token", "")
    if not secret or not secrets.compare_digest(given.encode(), secret.encode()):
        return JSONResponse({"ok": False, "error": "wrong secret"}, status_code=403)
    if not await run_in_threadpool(lambda: all([t.store.still_mine() for t in tenants.all()])):
        return _updating()                     # Telegram sends it again, to the new process
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > telegram_bot.MAX_UPDATE:
            return JSONResponse({"ok": False, "error": "too big"}, status_code=413)
    try:
        update = json.loads(raw)
    except (ValueError, RecursionError):
        return JSONResponse({"ok": False, "error": "not JSON"}, status_code=400)
    if not isinstance(update, dict) or type(update.get("update_id")) is not int:       # without it, repeats can't be seen
        return {"ok": True}

    def take():
        found = {t.id: bot for t in tenants.all() if (bot := _telegram_bot(t))}
        try:
            telegram_bot.route(found, update)
        except Exception as e:  # noqa: BLE001 - its text could carry what someone wrote: only its kind is logged
            logging.getLogger("fleetmind.telegram").error("a Telegram update failed (%s)", type(e).__name__)
            return False
        return True
    if not await run_in_threadpool(take):
        return JSONResponse({"ok": False, "error": "try again"}, status_code=503)
    return {"ok": True}


# ---------- GPS trackers (live companies only; see backend/tracking.py) ----------
class MaponIn(BaseModel):
    key: object = None         # anything is taken and checked by hand: FastAPI's own error would send a wrong value back


class MaponUnitsIn(BaseModel):
    units: dict[str, str]      # Mapon's id of a vehicle -> ours; a vehicle that isn't there has no tracker


class DeviceIn(BaseModel):
    imei: str
    vehicle_id: str


def _change_tracker(request, change):
    """change(tracking, who) -> what to add to the answer. Every refusal is a plain sentence without any key."""
    t = request.state.tenant
    if not t.tracking:
        return JSONResponse({"ok": False, "error": "this company is a simulation: it doesn't use GPS"}, status_code=409)
    try:
        return {"ok": True} | (change(t.tracking, request.state.user["name"]) or {})
    except (tracking.Refused, TrackerError, sealed.CantOpen) as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=422)


def _units(found):
    return {"units": [{"id": u.id, "plate": u.plate and plain(u.plate, 40), "name": u.name and plain(u.name, 120)} for u in found]}


@app.get("/api/trackers")
def trackers(request: Request):
    """Which trackers are connected and when they last answered. A key is never in it."""
    t = request.state.tenant
    if not t.tracking:
        return {"ok": True, "mode": "simulation"}
    return {"ok": True, "mode": "live", "gateway": inbox.good_secret(os.getenv("TRACKER_GATEWAY_SECRET", "").strip()),
            "location_days": t.settings()["location_days"]} | t.tracking.status()


@app.post("/api/trackers/mapon")
def mapon_connect(body: MaponIn, request: Request):
    """Check the key with Mapon and keep it, encrypted. The answer has the account's vehicles, to match them."""
    key = body.key if isinstance(body.key, str) and len(body.key) <= 500 else ""
    return _change_tracker(request, lambda tr, who: _units(tr.connect(
        key, who, audit.note(request.state.user, "tracker.connect", "Mapon"))))


@app.get("/api/trackers/mapon/units")
def mapon_units(request: Request):
    return _change_tracker(request, lambda tr, who: _units(tr.units()))


@app.post("/api/trackers/mapon/units")
def mapon_match(body: MaponUnitsIn, request: Request):
    units = {plain(u, 40): vid for u, vid in body.units.items() if vid}
    return _change_tracker(request, lambda tr, who: tr.set_units(units, who, audit.note(
        request.state.user, "tracker.match", "Mapon", ", ".join(sorted(units.values())) or "no vehicles")))


@app.post("/api/trackers/mapon/disconnect")
def mapon_disconnect(request: Request):
    return _change_tracker(request, lambda tr, who: tr.disconnect(who, audit.note(request.state.user, "tracker.disconnect", "Mapon")))


@app.post("/api/trackers/teltonika")
def device_add(body: DeviceIn, request: Request):
    imei = re.sub(r"[\s-]+", "", body.imei)
    if err := tracking.imei_error(imei):
        return JSONResponse({"ok": False, "error": err}, status_code=422)
    return _change_tracker(request, lambda tr, who: tr.add_device(imei, body.vehicle_id, who, audit.note(
        request.state.user, "tracker.device_add", body.vehicle_id, f"Teltonika device ending in {imei[-4:]}")))


@app.post("/api/trackers/teltonika/{imei}/remove")
def device_remove(imei: str, request: Request):
    def change(tr, who):
        if not tr.remove_device(imei, who, audit.note(request.state.user, "tracker.device_remove",
                                                     details=f"Teltonika device ending in {imei[-4:]}")):
            raise tracking.Refused("no such device in your company")
    return _change_tracker(request, change)


@app.post("/api/trackers/gateway")
async def tracker_gateway(request: Request):
    """Teltonika gateway -> FleetMind: signed readings of one device (backend/trackers/inbox.py). Anything but 200 makes
    the device keep its data and send it again."""
    secret = os.getenv("TRACKER_GATEWAY_SECRET", "").strip()
    if not inbox.good_secret(secret):
        return JSONResponse({"ok": False, "error": "not found"}, status_code=404)
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > inbox.MAX_BODY:
            return JSONResponse({"ok": False, "error": "too big"}, status_code=413)
    try:
        inbox.verify(secret, request.headers.get(inbox.TIME_HEADER), request.headers.get(inbox.SIGN_HEADER), raw, time.time())
        batch = inbox.parse_batch(raw)
    except inbox.BadSignature:
        return JSONResponse({"ok": False, "error": "wrong signature, or a clock is wrong"}, status_code=401)
    except inbox.BadBatch as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=422)

    def take():
        t = tenants.of_device(batch.device_id)
        if t is None:
            return False
        return t.tracking.take_device(batch.device_id, batch.readings) if t.store.still_mine() else None
    done = await run_in_threadpool(take)
    if done is None:
        return _updating()
    return {"ok": True} if done else JSONResponse({"ok": False, "error": "unknown device"}, status_code=404)


@app.get("/api/memory")
def company_memory(request: Request):
    """What people said when they undid AI actions, newest first, and which kinds need approval."""
    t = request.state.tenant
    return {"ok": True, "memory": t.store.list_memory(), "ask_first": sorted(t.world.ask_first_kinds),
            "kinds": t.world.ACTION_KINDS}


class SettingsIn(BaseModel):
    approval_limit_eur: float | None = None
    company_name: Text | None = None
    pricing_diesel_eur_l: float | None = None
    pricing_electricity_eur_kwh: float | None = None
    pricing_driver_eur_h: float | None = None
    pricing_toll_truck_eur_km: float | None = None
    pricing_toll_van_eur_km: float | None = None
    pricing_margin_pct: float | None = None
    ask_first: list[str] | None = None     # action kinds that need approval (World.ACTION_KINDS)
    company_address: Text | None = None
    company_reg_no: str | None = None
    company_vat_no: str | None = None
    telegram_on: bool | None = None
    telegram_summary_at: str | None = None   # HH:MM, UTC
    location_days: int | None = None         # live GPS: days the location history is kept
    ai_daily_cap_usd: float | None = None    # Claude for exceptions: USD per day, 0 = off, at most AI_DAILY_CAP_USD


def check_company_details(body):
    """(clean values, error). Empty text clears a field."""
    out = {}
    if body.company_address is not None:
        a = " ".join(body.company_address.split())
        if len(a) > 200:
            return None, "address: at most 200 characters"
        out["company_address"] = a
    if body.company_reg_no is not None:
        r = re.sub(r"\s+", "", body.company_reg_no).upper()
        if r and not re.fullmatch(r"[A-Z0-9-]{4,20}", r):
            return None, "registration number: 4-20 letters or digits, like 40003012345"
        out["company_reg_no"] = r
    if body.company_vat_no is not None:
        v = re.sub(r"[\s.-]+", "", body.company_vat_no).upper()
        if v and not re.fullmatch(r"[A-Z]{2}[0-9A-Z]{2,13}", v):
            return None, "VAT number: country code and number, like LV40003012345"
        if v.startswith("LV") and not re.fullmatch(r"LV\d{11}", v):
            return None, "a Latvian VAT number is LV and 11 digits, like LV40003012345"
        out["company_vat_no"] = v
    if body.telegram_summary_at is not None:
        m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", body.telegram_summary_at.strip(), re.ASCII)
        if not m:
            return None, "daily summary time: HH:MM, like 18:00"
        out["telegram_summary_at"] = f"{int(m.group(1)):02d}:{m.group(2)}"
    if body.telegram_on is not None:
        out["telegram_on"] = bool(body.telegram_on)
    return out, None


def visible_settings(t, user):
    """Pricing rates (costs and margin) are for the company admin; FleetMind support doesn't get them."""
    s = t.settings() | {"ai_daily_cap_usd": t.ai_cap(), "ai_max_cap_usd": ai.default_cap(), "ai_on": ai.on()}
    if user["role"] not in auth.ADMIN_VIEW:
        s = {k: v for k, v in s.items() if not k.startswith("pricing_")}
    return s


@app.get("/api/settings")
def get_settings(request: Request):
    t = request.state.tenant
    return {"ok": True, "settings": visible_settings(t, request.state.user)}


@app.post("/api/settings")
def set_settings(body: SettingsIn, request: Request):
    t = request.state.tenant
    who, before = request.state.user["name"], t.settings()

    def put(k, v):
        t.store.set_setting(k, v, by=who, note=audit.setting(request.state.user, k, v, before[k]))
    pricing = {k: v for k, v in body.model_dump().items() if k.startswith("pricing_") and v is not None}
    for k, v in pricing.items():
        if err := quotes.check(k, v):
            return JSONResponse({"ok": False, "error": err}, status_code=422)
    details, err = check_company_details(body)
    if err:
        return JSONResponse({"ok": False, "error": err}, status_code=422)
    if body.approval_limit_eur is not None and not 0 <= body.approval_limit_eur <= 100000:
        return JSONResponse({"ok": False, "error": "approval limit must be 0 to 100000 EUR"}, status_code=422)
    if body.location_days is not None and not 1 <= body.location_days <= 365:
        return JSONResponse({"ok": False, "error": "location history: 1 to 365 days"}, status_code=422)
    if body.ai_daily_cap_usd is not None and not 0 <= body.ai_daily_cap_usd <= ai.default_cap():
        return JSONResponse({"ok": False, "error": f"daily AI limit: 0 (off) to {ai.default_cap():g} USD"}, status_code=422)
    if body.ask_first is not None:
        bad = [k for k in body.ask_first if k not in t.world.ACTION_KINDS]
        if bad:
            return JSONResponse({"ok": False, "error": f"unknown action kinds: {', '.join(bad[:5])}"}, status_code=422)
        asked = set(t.world.ask_first_kinds)
        t.set_ask_first(body.ask_first, who, request.state.user)
        for k in sorted(set(body.ask_first) ^ asked):
            t.world.add_log("Fleet manager", f"{who} turned {'on' if k in t.world.ask_first_kinds else 'off'} Ask me first "
                          f"for {t.world.ACTION_KINDS[k].lower()}.", "approval")
    for k, v in pricing.items():
        put(k, round(v, 4))
    if pricing:
        t.world.add_log("Fleet manager", f"{who} updated the pricing settings used for quotes.", "approval")
    if body.approval_limit_eur is not None:
        put("approval_limit_eur", round(body.approval_limit_eur, 2))
        t.world.add_log("Fleet manager", f"{who} set the dispatcher approval limit to EUR {body.approval_limit_eur:g}.",
                      "approval")
    if body.location_days is not None:
        put("location_days", body.location_days)
        t.world.add_log("Fleet manager", f"{who} set the location history to {count(body.location_days, 'day')}.", "approval")
    if body.ai_daily_cap_usd is not None:
        put("ai_daily_cap_usd", body.ai_daily_cap_usd)
        what = "changed the daily limit for Claude" if body.ai_daily_cap_usd else "turned Claude off for the company"
        t.world.add_log("Fleet manager", f"{who} {what}.", "approval")        # no amount: guests read the log too
    if body.company_name is not None and body.company_name.strip():
        put("company_name", body.company_name.strip()[:80])
    for k, v in details.items():
        put(k, v)
    if any(k.startswith("company_") for k in details):
        t.world.add_log("Fleet manager", f"{who} updated the company details.", "approval")
    if "telegram_on" in details or "telegram_summary_at" in details:
        s = t.settings()
        t.world.add_log("Fleet manager", f"{who} set Telegram {'on' if s['telegram_on'] else 'off'}, daily summary at "
                      f"{s['telegram_summary_at']} UTC.", "approval")
    return {"ok": True, "settings": visible_settings(t, request.state.user)}


def _wrong_places(t, pickup, dropoff):
    """The refusal, or None. Only what the forms offer: a live company's list hides FleetMind's made-up depot (t.places)."""
    known = t.places()
    if pickup not in known or dropoff not in known or pickup == dropoff:
        return JSONResponse({"ok": False, "error": "pick two different known places"}, status_code=422)


def own_depot(t):
    """Where a quote starts: the depot most of the company's own vehicles live at, else its first own depot. A simulation
    without either has the sample depot; a live company None, so nothing made up gets into a price."""
    known, w = t.places(), t.world
    with w.lock:
        homes = [v["home"] for v in w.vehicles.values() if not v.get("sample") and v["home"] in known]
        if homes:
            return max(sorted(set(homes)), key=homes.count)
        own = [k for k in w.depots if k in known and (k not in DEPOTS or known[k] != LOCATIONS[k])]
    return own[0] if own else SAMPLE_DEPOT if w.SIMULATED else None


@app.get("/api/quote")
def get_quote(request: Request, pickup: str, dropoff: str, weight: int, urgent: bool = False):
    """Quote calculator (company admin): cost of the trip and the price that keeps the margin."""
    t = request.state.tenant
    if err := _wrong_places(t, pickup, dropoff):
        return err
    if not 1 <= weight <= 40000:
        return JSONResponse({"ok": False, "error": "weight must be 1 to 40000 kg"}, status_code=422)
    P, D = t.world.locations[pickup], t.world.locations[dropoff]
    km = services.haversine(P[1], P[2], D[1], D[2]) * 1.25
    rates = t.rates()
    return {"ok": True, "quote": quotes.quote(rates, quotes.pick_type(weight), km, 0.0, urgent),
            "rates": rates, "note": "Empty drive to the pickup isn't known until a vehicle is chosen."}


# ---------- users (company admin) ----------
def _user_view(t, u):
    """temporary: still on a temporary password (hasn't chosen their own yet)."""
    return {k: u[k] for k in ("username", "name", "role", "vehicle_id", "company", "status")} | {
        "temporary": u["must_change_password"], "trucks": t.store.trucks_for(u["username"]) if u["role"] == "employee" else None}


def _person_name(name):
    return plain(name, 120)


def _no_such_user():
    """Also for a user of another company: the answer must not tell the difference."""
    return JSONResponse({"ok": False, "error": "no such user in your company"}, status_code=404)


def _temporary(t, username, password, status_code=200):
    """The one answer that carries the temporary password. It is saved only as a hash and never logged."""
    return JSONResponse({"ok": True, "user": _user_view(t, t.store.company_user(username)), "temporary_password": password},
                        status_code=status_code, headers={"Cache-Control": "no-store"})


def _create_user(t, by, user, username, name, role, vehicle_id=None, first=False):
    if username == auth.GUEST_USER["username"]:
        return JSONResponse({"ok": False, "error": "this username is taken"}, status_code=409)
    password = auth.temporary_password()
    if not t.store.add_user(username, name, role, auth.hash_password(password), vehicle_id, first=first, note=audit.note(
            user, "user.create", username, f"role: {auth.role_name(role)}" + (f"; vehicle: {vehicle_id}" if role == "driver" else ""))):
        return JSONResponse({"ok": False, "error": "this username is taken"}, status_code=409)
    telegram_bot.forget(t.store, t.bot, username)       # a chat of a deleted account with this name isn't theirs
    t.world.add_log("Fleet manager", f"{by} added the user {name} ({auth.role_name(role)}).", "approval")
    return _temporary(t, username, password, status_code=201)


def _reset_password(t, u, by, user):
    password = auth.temporary_password()
    t.store.set_password(u["username"], auth.hash_password(password), temporary=True,
                         note=audit.note(user, "user.temporary_password", u["username"]))
    t.world.add_log("Fleet manager", f"{by} set a temporary password for {u['name']}.", "approval")
    return _temporary(t, u["username"], password)


def _check_role(t, role, vehicle_id):
    if role not in auth.COMPANY_ROLES:
        return f"role must be one of: {', '.join(auth.COMPANY_ROLES)}"
    if role == "driver" and vehicle_id not in t.world.vehicles:
        return "a driver needs a vehicle from your fleet"
    return None


class UserIn(BaseModel):
    username: str
    name: str
    role: str
    vehicle_id: str | None = None      # drivers only


class UserEditIn(BaseModel):
    name: str | None = None
    role: str | None = None
    vehicle_id: str | None = None      # drivers only


@app.get("/api/users")
def users(request: Request):
    t = request.state.tenant
    return {"ok": True, "users": [_user_view(t, u) for u in t.store.list_users()]}


@app.post("/api/users")
def user_create(body: UserIn, request: Request):
    """A new account. The temporary password is in this answer and nowhere else."""
    t = request.state.tenant
    username, err = auth.clean_username(body.username)
    name = _person_name(body.name)
    err = err or (None if name else "give the person's name") or _check_role(t, body.role, body.vehicle_id)
    if err:
        return JSONResponse({"ok": False, "error": err}, status_code=422)
    return _create_user(t, request.state.user["name"], request.state.user, username, name, body.role, body.vehicle_id)


@app.post("/api/users/{username}")
def user_edit(username: str, body: UserEditIn, request: Request):
    """Name, role and a driver's vehicle. Another role takes the old role's trucks or vehicle away."""
    t, who = request.state.tenant, request.state.user
    u = t.store.company_user(username)
    if not u:
        return _no_such_user()
    name = u["name"] if body.name is None else _person_name(body.name)
    role = body.role or u["role"]
    vehicle = (body.vehicle_id or u["vehicle_id"]) if role == "driver" else None
    moved = (role, vehicle) != (u["role"], u["vehicle_id"])
    if not name:
        return JSONResponse({"ok": False, "error": "give the person's name"}, status_code=422)
    if moved and (err := _check_role(t, role, vehicle)):
        return JSONResponse({"ok": False, "error": err}, status_code=422)
    if u["username"] == who["username"] and role != u["role"]:
        return JSONResponse({"ok": False, "error": "you can't change your own role: ask another admin"}, status_code=409)
    try:
        said = audit.changes(u, {"name": name, "role": role, "vehicle_id": vehicle})
        t.store.change_user(u["username"], audit.note(who, "user.change", u["username"], said) if said else None,
                            name=name, role=role, vehicle_id=vehicle)
    except ValueError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=409)
    if moved:
        telegram_bot.forget(t.store, t.bot, u["username"])
        t.world.add_log("Fleet manager", f"{who['name']} changed {name} to {auth.role_name(role)}" + (f" on {vehicle}." if vehicle else "."),
                        "approval")
    return {"ok": True, "user": _user_view(t, t.store.company_user(u["username"]))}


def _set_status(request, username, status):
    t, who = request.state.tenant, request.state.user
    u = t.store.company_user(username)
    if not u:
        return _no_such_user()
    if u["username"] == who["username"]:
        return JSONResponse({"ok": False, "error": "you can't disable or enable yourself"}, status_code=409)
    if u["status"] != status:
        try:
            t.store.change_user(u["username"], audit.note(who, "user.enable" if status == "active" else "user.disable", u["username"]),
                                status=status)
        except ValueError as e:
            return JSONResponse({"ok": False, "error": str(e)}, status_code=409)
        telegram_bot.forget(t.store, t.bot, u["username"])
        t.world.add_log("Fleet manager", f"{who['name']} {'enabled' if status == 'active' else 'disabled'} the account of "
                        f"{u['name']}.", "approval")
    return {"ok": True, "user": _user_view(t, t.store.company_user(u["username"]))}


@app.post("/api/users/{username}/disable")
def user_disable(username: str, request: Request):
    """They are signed out everywhere at once and can't sign in. Nothing is deleted."""
    return _set_status(request, username, "disabled")


@app.post("/api/users/{username}/enable")
def user_enable(username: str, request: Request):
    return _set_status(request, username, "active")


@app.post("/api/users/{username}/reset-password")
def user_reset_password(username: str, request: Request):
    """A new temporary password, which they must change when they sign in. Ends their sessions."""
    t, who = request.state.tenant, request.state.user
    u = t.store.company_user(username)
    if not u:
        return _no_such_user()
    if u["username"] == who["username"]:          # that would skip the check of your current password
        return JSONResponse({"ok": False, "error": "use Change password for your own account"}, status_code=409)
    return _reset_password(t, u, who["name"], who)


class TrucksIn(BaseModel):
    vehicle_ids: list[str]


@app.post("/api/users/{username}/trucks")
def set_user_trucks(request: Request, username: str, body: TrucksIn):
    t = request.state.tenant
    u = t.store.company_user(username)
    if not u or u["role"] != "employee":
        return JSONResponse({"ok": False, "error": "only employees have assigned trucks"}, status_code=404)
    bad = [v for v in body.vehicle_ids if v not in t.world.vehicles]
    if bad:
        return JSONResponse({"ok": False, "error": f"unknown vehicles: {', '.join(bad[:5])}"}, status_code=422)
    said = audit.changes({"trucks": t.store.trucks_for(u["username"])}, {"trucks": sorted(set(body.vehicle_ids))})
    t.store.set_trucks(u["username"], body.vehicle_ids, audit.note(request.state.user, "user.trucks", u["username"], said) if said else None)
    return {"ok": True, "trucks": t.store.trucks_for(u["username"])}


class OrderIn(BaseModel):
    pickup: str
    dropoff: str
    weight: int
    cargo: Text | None = None
    priority: str = "normal"
    price_eur: float | None = None     # company admin only; default: the quote
    deadline: str | None = None        # "HH:MM"; default: the usual time window
    customer: Text | None = None


class ParseIn(BaseModel):
    text: str


class AssignIn(BaseModel):
    vehicle_id: str | None = None      # default: the best feasible vehicle


class MessageIn(BaseModel):
    text: Text


@app.post("/api/orders")
def create_order(o: OrderIn, request: Request):
    t = request.state.tenant
    user = request.state.user
    if o.price_eur is not None:
        if user["role"] not in auth.ADMIN:
            return JSONResponse({"ok": False, "error": "only the company admin sets prices"}, status_code=403)
        if not 0 < o.price_eur <= 1_000_000:
            return JSONResponse({"ok": False, "error": "price must be above 0"}, status_code=422)
    if err := _wrong_places(t, o.pickup, o.dropoff):
        return err
    rates = t.rates()

    def price_fn(job):     # the admin's price, or the quote for the smallest vehicle that fits
        if o.price_eur is not None:
            return o.price_eur
        return quotes.quote(rates, quotes.pick_type(job["weight"]), job["est_km"], 0.0, job["priority"] == "urgent")["price_eur"]

    with t.world.lock:                       # the order and its entries are saved together
        r = t.world.create_order(o.pickup, o.dropoff, o.weight, o.cargo,
                                 "urgent" if o.priority == "urgent" else "normal", by=user["name"], price_fn=price_fn,
                                 deadline=o.deadline, customer=o.customer, user=user)
        if r["ok"] and o.price_eur is not None:
            t.world.audit(user, "money.price", r["job"]["id"], f"EUR {t.world.jobs[r['job']['id']]['price_eur']}", money=True)
    if r["ok"] and user["role"] in auth.ADMIN_VIEW:
        r["job"]["price_eur"] = t.world.jobs[r["job"]["id"]]["price_eur"]
    return r if r["ok"] else JSONResponse(r, status_code=422)


@app.post("/api/orders/parse")
def parse_order_text(request: Request, p: ParseIn):
    """Read a pasted email or message into a draft order. Creates nothing: a person checks the draft and
    presses Create order (POST /api/orders)."""
    t = request.state.tenant
    if len(p.text) > 5000:
        return JSONResponse({"ok": False, "error": "paste at most 5000 characters"}, status_code=422)
    known = t.places()
    return {"ok": True, "draft": parse_order.suggest(p.text, parse_order.parse(p.text, known), known, t.id)}


@app.get("/api/orders/board")
def orders_board(request: Request):
    """Extra data for the orders board: the places you can pick in New order, the vehicle the
    rules engine suggests for each waiting order, and today's delivered orders."""
    t = request.state.tenant
    user = request.state.user
    with t.world.lock:
        suggestions = {}
        for j in t.world.jobs.values():
            if j["status"] == "pending":
                c = t.world.dispatch_candidates(j, limit=1)
                if c:
                    suggestions[j["id"]] = {k: c[0][k] for k in ("vehicle", "type", "driver", "deadhead_km", "eta",
                                                                 "on_time", "energy_cost_eur", "plan")}
        delivered = [j | {"delivered_str": clock_str(j["delivered_at"])[-5:] if j.get("delivered_at") else None}
                     for j in t.world.jobs.values() if j["status"] == "delivered"][-30:]
        # price vs cost per order: the company admin only (prices and the company's costs)
        economics = None
        if user["role"] in auth.ADMIN_VIEW:
            rates = t.rates()
            shown = [j for j in t.world.jobs.values() if j["status"] != "delivered"] + delivered   # what the board shows
            economics = {j["id"]: quotes.economics(rates, j["price_eur"], job_cost(t, j, rates, suggestions.get(j["id"])))
                         for j in shown if j.get("price_eur") is not None}
    if user["role"] not in auth.ADMIN_VIEW:
        delivered = [{k: v for k, v in j.items() if k not in auth.PRICE_FIELDS} for j in delivered]
    if user["role"] == "superadmin" or user["role"] in auth.NO_MONEY:   # no trip costs in the support / guest view
        for s in suggestions.values():
            s.pop("energy_cost_eur", None)
    listed = [{"key": k, "name": v[0], "customer": places.is_customer(k)} for k, v in t.places().items()]
    out = {"ok": True, "places": listed, "depot": own_depot(t), "suggestions": suggestions, "delivered": list(reversed(delivered))}
    if economics is not None:
        out["economics"] = economics
        out["target_margin_pct"] = rates["pricing_margin_pct"]
    return out


@app.post("/api/orders/{jid}/assign")
def assign_order(jid: str, a: AssignIn, request: Request):
    t = request.state.tenant
    r = t.world.assign_order(jid, a.vehicle_id, by=request.state.user["name"], user=request.state.user)
    return r if r["ok"] else JSONResponse(r, status_code=409)


@app.post("/api/vehicles/{vid}/message")
def message_driver(vid: str, m: MessageIn, request: Request):
    t = request.state.tenant
    r = t.world.send_message(vid, m.text, by=request.state.user["name"])
    return r if r["ok"] else JSONResponse(r, status_code=404 if r["error"] == "unknown vehicle" else 422)


class GtmStatusIn(BaseModel):
    status: str            # draft | approved | sent | replied


class GtmOpenIn(BaseModel):
    ref: str


@app.get("/api/gtm")
def gtm_state():
    return gtm.snapshot()


@app.post("/api/gtm/open")
def gtm_open(o: GtmOpenIn):
    return gtm.demo_opened(o.ref[:64])


@app.post("/api/gtm/{lead_id}/status")
def gtm_status(lead_id: str, s: GtmStatusIn):
    return gtm.set_status(lead_id, s.status)


# ---------- map tile proxy protection ----------
# The tile proxy has no login (map images can't send a bearer header), so it only answers pages
# from our own sites (Origin or Referer), limits requests per IP, and caches tiles for 10 minutes.
DEFAULT_ALLOWED_ORIGINS = "http://localhost,http://127.0.0.1,https://fleetmind-brr9.onrender.com,https://agnaykrishna.github.io"
TILE_RATE_PER_MIN = int(os.getenv("TILE_RATE_PER_MIN", "600"))   # a full-screen map at one zoom is ~30-60 tiles


def _parse_origin(value):
    """'https://host:port/any/path' -> ('https', 'host', port or None). None if it isn't a URL."""
    try:
        u = urlsplit((value or "").strip())
        if u.scheme not in ("http", "https") or not u.hostname:
            return None
        return u.scheme, u.hostname.lower(), u.port
    except ValueError:
        return None


def allowed_origins():
    raw = os.getenv("ALLOWED_ORIGINS") or DEFAULT_ALLOWED_ORIGINS
    return [o for o in (_parse_origin(x) for x in raw.split(",")) if o]


def tile_origin_ok(request):
    """Origin (or Referer) must match ALLOWED_ORIGINS. An entry without a port allows any port.
    The backend's own pages (same host) are always allowed, also when the browser sends no Referer
    (strict referrer policy or a privacy extension): it still sends Sec-Fetch-Site, which pages can't set."""
    if request.headers.get("sec-fetch-site") == "same-origin":
        return True
    src = _parse_origin(request.headers.get("origin")) or _parse_origin(request.headers.get("referer"))
    if not src:
        return False
    host = (request.headers.get("host") or "").split(":")[0].lower()
    if host and src[1] == host:
        return True
    return any(src[0] == s and src[1] == h and (p is None or p == src[2]) for s, h, p in allowed_origins())


class RateLimiter:
    """Sliding one-minute window per key (client IP)."""
    def __init__(self, per_min):
        self.per_min, self._hits, self._lock = per_min, {}, threading.Lock()

    def allow(self, key, now=None):
        now = time.time() if now is None else now
        with self._lock:
            hits = [t for t in self._hits.get(key, ()) if now - t < 60]
            ok = len(hits) < self.per_min
            if ok:
                hits.append(now)
            self._hits[key] = hits
            if len(self._hits) > 10000:      # forget idle clients
                self._hits = {k: v for k, v in self._hits.items() if v and now - v[-1] < 60}
            return ok


tile_limiter = RateLimiter(TILE_RATE_PER_MIN)
guest_limiter = RateLimiter(int(os.getenv("GUEST_LOGINS_PER_MIN", "60")))      # a whole class behind one address


@app.get("/api/map/tile/{layer}/{z}/{x}/{y}.png")
def map_tile(request: Request, layer: str, z: int, x: int, y: int):
    """TomTom map / live traffic tiles through the server, so the API key never reaches the browser."""
    if not tile_origin_ok(request):
        return Response(status_code=403)
    if not tile_limiter.allow(client_ip(request)):
        return Response(status_code=429, headers={"Retry-After": "60"})
    png = services.tomtom_tile(layer, z, x, y)
    if png is None:
        return Response(status_code=404)
    return Response(png, media_type="image/png", headers={"Cache-Control": "public, max-age=600"})


@app.get("/api/history/{what}")
def history(request: Request, what: str, limit: int = 100, status: str | None = None):
    """Saved orders, approvals or agent decisions, newest first (kept across restarts)."""
    t = request.state.tenant
    if what not in ("orders", "approvals", "decisions"):
        return JSONResponse({"ok": False, "error": "use orders, approvals or decisions"}, status_code=404)
    t.store.sync(t.world)
    rows = t.store.history(what, limit, status)
    if what == "orders" and request.state.user["role"] not in auth.ADMIN_VIEW:
        for r in rows:
            r["data"] = {k: v for k, v in (r.get("data") or {}).items() if k not in auth.PRICE_FIELDS}
    if what != "orders" and request.state.user["role"] == "superadmin":      # no trip costs in the support view
        rows = auth.hide_money(rows)
    if what == "decisions" and request.state.user["role"] != "superadmin":      # FleetMind's own sales list
        rows = [r for r in rows if r["agent"] != "GTM Agent"]
    return {"ok": True, what: rows}


@app.post("/api/event")
def event(request: Request, e: EventIn):
    t = request.state.tenant
    return t.team.trigger(e.type, e.vehicle_id)


@app.post("/api/approvals/{aid}")
def approve(aid: str, a: ApprovalIn, request: Request):
    t = request.state.tenant
    user = request.state.user
    appr = t.world.approvals.get(aid)
    if appr and appr["state"] == "pending":
        ok, why = can_decide(t, user, appr, t.settings()["approval_limit_eur"])
        if not ok:        # it stays pending for the admin
            return JSONResponse({"ok": False, "error": why, "sent_to": t.admin_name()}, status_code=403)
    return t.team.resolve(aid, a.option_id, a.approve, by=user)


class EnergyStopIn(BaseModel):
    station_id: str | None = None   # default: the station the Fuel & Cost Agent suggests


@app.post("/api/vehicles/{vid}/energy_stop")
def energy_stop(request: Request, vid: str, e: EnergyStopIn | None = None):
    t = request.state.tenant
    mine = own_trucks(t, request.state.user)
    if mine is not None and vid not in mine:
        return JSONResponse({"ok": False, "error": f"{vid} isn't one of your trucks"}, status_code=403)
    r = t.world.add_energy_stop(vid, e.station_id if e else None, by=request.state.user["name"])
    return r if r["ok"] else JSONResponse(r, status_code=409)


@app.post("/api/chat")
def chat(request: Request, c: ChatIn):
    t = request.state.tenant
    return t.team.chat(c.message[:500])


@app.post("/api/control")
def control(request: Request, c: ControlIn):
    t = request.state.tenant
    with t.world.lock:
        if c.action == "pause":
            t.world.paused = True
        elif c.action == "resume":
            t.world.paused = False
        elif c.action == "speed" and c.value:
            t.world.speed = max(0.5, min(10.0, c.value))
    return {"ok": True, "paused": t.world.paused, "speed": t.world.speed}


# Fuel cards, mileage, service plans and "Back in use" (before the dashboard: that one takes every other address).
app.include_router(fuel_service.router)
app.include_router(ai_log.router)
app.include_router(company_setup.router)
app.include_router(places.router)
app.include_router(audit.router)
app.include_router(privacy.router)
status.install(app, tenants)          # /api/health and the status page

# Serve the dashboard from /docs when running locally.
DOCS = Path(__file__).resolve().parent.parent / "docs"
if DOCS.exists():
    @app.get("/")
    def index():
        return FileResponse(DOCS / "index.html")
    app.mount("/", StaticFiles(directory=DOCS), name="static")

# For the tests and scripts/ only: the demo company's parts. Endpoints use request.state.tenant.
store, world, team = demo.store, demo.world, demo.team
