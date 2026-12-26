"""Demo logins and roles.

Passwords are stored as salted PBKDF2-SHA256 hashes (standard library, no extra package).
A login returns a session token, sent back as an HttpOnly cookie (same-origin dashboard) and
in the JSON body so a dashboard on another origin (GitHub Pages -> backend) can send it as
"Authorization: Bearer <token>". Sessions live in the database, so a restart logs nobody out. Only a SHA-256 hash of
the token is stored: a leaked database gives no usable logins. A session lasts 12 hours, and ends earlier on sign out,
"Log out on all devices" and a new password.

Roles (design/reference/roles.reference.html is the source of truth):
  superadmin       FleetMind staff. GTM outreach, sim controls, reads company settings and users for
                   support. Company data is read only: never approves, undoes, assigns or messages,
                   and doesn't see customer prices, revenue, profit or trip costs.
  logistics_admin  company admin: everything inside the company, approvals of any size, settings
                   (approval limit), users and their assigned trucks, prices, revenue and profit.
  employee         dispatcher: approves up to the company approval limit (bigger ones stay pending
                   for the admin), creates and assigns orders, messages drivers, undoes AI actions on
                   their own assigned trucks, sees trip costs and savings. Never sees customer prices,
                   revenue, profit, billing, settings or GTM.
  driver           only the phone view of their own vehicle (/api/driver/...)
  guest            public "View as guest": the company admin's screens, read only, no write rule at all,
                   and no money: no prices, costs, quotes, margins or "loses money" warnings (hide_money)

Rules that depend on the data (approval limit, own trucks) are checked in the endpoint itself.
Every /api route must be listed in PERMISSIONS; anything not listed is refused (deny by default).
"""
import hashlib
import hmac
import logging
import os
import re
import secrets
import threading
import time

log = logging.getLogger(__name__)
ROLES = ("superadmin", "logistics_admin", "employee", "driver", "guest")
ROLE_NAMES = {"superadmin": "super admin", "logistics_admin": "company admin", "employee": "dispatcher"}


def role_name(role):
    """The role as people call it, for the log and messages: "dispatcher", not "employee"."""
    return ROLE_NAMES.get(role, role)


def signature(user):
    """Who did it, for the log: "Eva Dispatcher (employee, dispatcher)" is name, username and role."""
    return f"{user['name']} ({user['username']}, {role_name(user['role'])})"


# guest: "View as guest" on the login page. Sees what a company admin sees, changes nothing
# (it is in no write rule below). Not in the users table: its session has no username.
OPEN = None                                   # no login needed
ANY = set(ROLES)
ADMIN = {"logistics_admin"}
OPS = {"superadmin", "logistics_admin"}          # admin + FleetMind support (read / platform things)
DISPATCH = {"logistics_admin", "employee"}       # people who run the company's day
STAFF = {"superadmin", "logistics_admin", "employee", "guest"}       # can look at the company dashboard
ADMIN_VIEW = {"logistics_admin"}                 # see prices, revenue and profit
NO_MONEY = {"guest"}          # sees no money at all: every response is filtered by hide_money()
GUEST_USER = {"username": "guest", "name": "Guest (read only)", "role": "guest", "vehicle_id": None,
              "company": "default"}          # guests only ever see the demo company
SUPER = {"superadmin"}
DRIVER = {"driver"}

# (method, path regex, roles). First match wins.
PERMISSIONS = [
    ("GET", r"/api/health", OPEN),
    ("GET", r"/api/auth/demo-accounts", OPEN),
    ("POST", r"/api/auth/login", OPEN),
    ("POST", r"/api/auth/logout", OPEN),
    ("POST", r"/api/auth/logout-all", OPEN),   # any role; the endpoint itself asks for a session
    ("POST", r"/api/auth/guest", OPEN),
    ("GET", r"/api/auth/me", ANY),
    ("POST", r"/api/auth/password", ANY - {"guest"}),     # change your own password
    ("POST", r"/api/auth/language", ANY - {"guest"}),     # your own language (a guest's stays in the browser)
    ("POST", r"/api/gtm/open", OPEN),          # prospects from an outreach email have no login
    ("GET", r"/api/map/tile/[^/]+/\d+/\d+/\d+\.png", OPEN),   # map images can't send a bearer header
    ("GET", r"/api/state", STAFF),
    ("GET", r"/api/actions", STAFF),
    ("GET", r"/api/history/[^/]+", OPS | {"guest"}),
    ("GET", r"/api/gtm", SUPER),
    ("POST", r"/api/gtm/[^/]+/status", SUPER),
    ("GET", r"/api/status", SUPER),                       # how this server is doing (backend/status.py)
    ("GET", r"/api/status/mine", ADMIN),                  # only their own trackers, Telegram and the last backup
    ("GET", r"/api/companies", SUPER),                    # every carrier on this server
    ("POST", r"/api/companies", SUPER),                   # create one
    ("POST", r"/api/companies/[^/]+/view", SUPER),        # which company support is looking at (read only)
    ("POST", r"/api/companies/[^/]+/admin", SUPER),       # a new company's first admin, or a locked-out admin's password
    ("POST", r"/api/companies/[^/]+/(?:disable|enable|delete)", SUPER),   # delete: only a disabled one, with its typed name
    ("GET", r"/api/privacy(?:/export)?", ADMIN),          # how long data is kept; the company's data as a ZIP, with prices
    ("GET", r"/api/privacy/drivers/[^/]+(?:/export)?", ADMIN),        # what deleting a driver does; their data as a ZIP
    ("POST", r"/api/privacy/drivers/[^/]+/delete", ADMIN),            # for good, with the typed name
    ("GET", r"/api/ai/usage", SUPER),                     # what every company's AI use cost
    ("GET", r"/api/audit(?:\.csv)?", OPS),                # who did what: the admin's own company; staff: read only
    ("GET", r"/api/ai/today", ADMIN),                    # their own company's use today, next to its limit
    ("GET", r"/api/settings", OPS | {"guest"}),   # superadmin: read only, for support
    ("POST", r"/api/settings", ADMIN),
    ("GET", r"/api/users", OPS),
    ("GET", r"/api/setup", ADMIN),                        # company setup from a file: what the file needs
    ("POST", r"/api/setup/preview", ADMIN),               # reads and checks a file, saves nothing
    ("POST", r"/api/setup/import", ADMIN),                # saves a file with no errors
    ("POST", r"/api/setup/(?:add|remove)", ADMIN),        # one depot, vehicle or driver, typed in
    ("POST", r"/api/setup/(?:skip|finish)", ADMIN),       # the first-run setup of a new company
    ("POST", r"/api/setup/undo-replace", ADMIN),          # back to the sample fleet
    ("POST", r"/api/users", ADMIN),                       # create one, with a temporary password
    ("POST", r"/api/users/[^/]+", ADMIN),                 # name, role, a driver's vehicle
    ("POST", r"/api/users/[^/]+/(?:disable|enable|reset-password)", ADMIN),
    ("POST", r"/api/users/[^/]+/trucks", ADMIN),
    ("POST", r"/api/event", ADMIN),
    ("POST", r"/api/approvals/[^/]+", DISPATCH),          # employee: up to the approval limit
    ("POST", r"/api/actions/[^/]+/undo", DISPATCH),       # employee: own trucks only; Ask me first: admin only
    ("POST", r"/api/actions/[^/]+/redo", DISPATCH),       # puts an undone action back (same rule as undo)
    ("GET", r"/api/memory", STAFF),                       # reasons for undos, and which kinds need approval
    ("GET", r"/api/autonomy", STAFF),                     # autonomy and Undo rates per week (no money in it)
    ("GET", r"/api/report/savings(?:\.csv|/weeks)?", ADMIN),   # weekly savings report: fuel saved (money), CSV
                                                               # export, past weeks' list
    ("GET", r"/api/invoices(?:/[A-Za-z0-9-]+(?:\.html|\.pdf)?)?", ADMIN),   # invoices: list, one, printable page, PDF
    ("POST", r"/api/invoices", ADMIN),                    # make the invoice for a delivered order (never sent)
    ("GET", r"/api/whatif", STAFF),                      # runs on a copy, changes nothing (costs stripped for super)
    ("POST", r"/api/demo/sample", ADMIN),                 # demo tour: adds orders tagged "sample"
    ("POST", r"/api/demo/sample/remove", ADMIN),          # end of the tour: takes them out again
    ("GET", r"/api/orders/board", STAFF),       # prices stripped for everyone but the company admin
    ("GET", r"/api/quote", ADMIN),              # quote calculator: prices and the company's costs
    ("POST", r"/api/orders/parse", DISPATCH),   # reads a pasted message into a draft; creates nothing
    ("POST", r"/api/orders", DISPATCH),
    ("POST", r"/api/orders/[^/]+/assign", DISPATCH),
    ("POST", r"/api/places(?:/remove)?", DISPATCH),       # customer addresses (backend/places.py), never a depot
    ("POST", r"/api/vehicles/[^/]+/message", DISPATCH),
    ("POST", r"/api/vehicles/[^/]+/energy_stop", DISPATCH),   # employee: own trucks only
    # fuel cards, mileage and service plans (backend/fuel_service.py); money in them only for the company admin
    ("GET", r"/api/fuel(?:/imports)?", STAFF),
    ("POST", r"/api/fuel/(?:preview|import)", ADMIN),     # the files are about money
    ("POST", r"/api/fuel/imports/[^/]+/undo", ADMIN),
    ("GET", r"/api/service", STAFF),
    ("POST", r"/api/service/[^/]+", DISPATCH),            # employee: own trucks only, here and in the next two
    ("POST", r"/api/service/[^/]+/[^/]+/(?:done|remove)", DISPATCH),
    ("POST", r"/api/vehicles/[^/]+/back-in-use", DISPATCH),
    ("POST", r"/api/chat", DISPATCH),          # answers include trip costs, which the superadmin doesn't get
    ("POST", r"/api/control", OPS),            # (guest is in no POST rule: read only)            # demo simulation speed, not a company decision
    ("POST", r"/api/telegram/webhook", OPEN),   # Telegram can't log in: checked by the secret header instead
    ("POST", r"/api/trackers/gateway", OPEN),   # the Teltonika gateway can't log in: checked by its signature instead
    ("GET", r"/api/trackers", OPS),             # which trackers are connected, never a key; support looks only
    ("GET", r"/api/trackers/mapon/units", ADMIN),
    ("POST", r"/api/trackers/mapon(?:/units|/disconnect)?", ADMIN),
    ("POST", r"/api/trackers/teltonika(?:/[^/]+/remove)?", ADMIN),
    ("GET", r"/api/telegram", ADMIN),
    ("POST", r"/api/telegram/link-code", ADMIN),
    ("POST", r"/api/telegram/disconnect", ADMIN),
    ("GET", r"/api/driver/me", DRIVER),
    ("GET", r"/api/driver/telegram", DRIVER),             # their own link only
    ("POST", r"/api/driver/telegram/(?:code|disconnect)", DRIVER),
    ("POST", r"/api/driver/action", DRIVER),
    ("POST", r"/api/driver/problem", DRIVER),
    ("POST", r"/api/driver/photo", DRIVER),               # delivery photo (checked, kept in the photo store)
    ("GET", r"/api/orders/[^/]+/photos/[0-9a-f]+", DISPATCH),   # the photos on an order: admin and dispatchers
]

# All a user on a temporary password can reach (besides the routes that need no login); the rest answers 403 with this code.
WITH_TEMPORARY_PASSWORD = {"/api/auth/me", "/api/auth/password"}
PASSWORD_CHANGE_REQUIRED = "password_change_required"

# What each role must not see in /api/state (stripped by the server, not only hidden in the UI).
PRICE_FIELDS = ("price_eur",)                         # customer price on each order
REVENUE_KPIS = ("revenue", "profit")
COST_KPIS = ("fuel_cost", "energy_cost", "repairs", "penalties", "total_cost", "cost_per_km", "fuel_savings")

DEFAULT_SETTINGS = {"approval_limit_eur": 300, "company_name": "Baltic Freight (demo)",
                    "ask_first": [],     # AI action kinds that need approval ("Ask me first next time")
                    # company details (Settings page; printed on invoices)
                    "company_address": "", "company_reg_no": "", "company_vat_no": "",
                    "ai_daily_cap_usd": None,     # Claude for exceptions: None = AI_DAILY_CAP_USD, 0 = off
                    "location_days": 90,      # live GPS: how long the location history is kept
                    # Telegram for this company: on/off and the admin's daily summary time (UTC). The bot itself
                    # only runs when the server has TELEGRAM_ENABLED and TELEGRAM_BOT_TOKEN.
                    "telegram_on": True,
                    "telegram_summary_at": (os.getenv("TELEGRAM_SUMMARY_AT") or "18:00").strip()}
EMPLOYEE_DEFAULT_TRUCKS = 12      # seed: the demo employee looks after 12 of the vehicles
_COMPILED = [(m, re.compile(p + r"/?"), roles) for m, p, roles in PERMISSIONS]

# Demo accounts, seeded into the database on first start and shown on the login page.
# Passwords come from environment variables (FLEETMIND_PW_ADMIN, FLEETMIND_PW_DRIVER2, ...; see
# password_env()). The values below are only local defaults for a PC or the tests. A password set in the
# environment is never shown on the login page, and with PUBLIC_DEMO=1 no password is shown at all.
DEMO_USERS = [
    # public=False: the account works but is not listed on the public login page
    {"username": "super", "password": "fleetmind-super", "name": "Sam Superadmin", "role": "superadmin",
     "public": False},
    {"username": "admin", "password": "fleetmind-admin", "name": "Alex Logistics", "role": "logistics_admin"},
    {"username": "employee", "password": "fleetmind-employee", "name": "Eva Dispatcher", "role": "employee"},
    {"username": "driver", "password": "fleetmind-driver", "name": "Driver of LV-T01", "role": "driver",
     "vehicle_id": "LV-T01"},
    {"username": "driver2", "password": "fleetmind-driver", "name": "Driver of LV-V01", "role": "driver",
     "vehicle_id": "LV-V01"},
]



def password_env(username):
    """Environment variable that holds this demo account's password: admin -> FLEETMIND_PW_ADMIN."""
    return "FLEETMIND_PW_" + re.sub(r"[^A-Z0-9]", "_", username.upper())


def demo_password(u, env=None):
    """(password, from_env). The environment wins; the value in DEMO_USERS is the local default."""
    env = os.environ if env is None else env
    given = (env.get(password_env(u["username"])) or "").strip()
    return (given, True) if given else (u["password"], False)


def demo_users(env=None):
    """DEMO_USERS with the passwords from the environment; "password_from_env" marks the ones set there."""
    out = []
    for u in DEMO_USERS:
        pw, from_env = demo_password(u, env)
        out.append(u | {"password": pw, "password_from_env": from_env})
    return out


def public_demo(env=None):
    """PUBLIC_DEMO=1 (true / yes / on), or a server at Render or Railway: the site is public, so the login page shows no
    passwords and the published default ones don't work (default_refused)."""
    env = os.environ if env is None else env
    return (env.get("PUBLIC_DEMO") or "").strip().lower() in ("1", "true", "yes", "on") \
        or bool(env.get("RENDER") or env.get("RAILWAY_PROJECT_ID"))


def default_refused(username, password, env=None):
    """The default passwords in DEMO_USERS are public on GitHub: they never open an account on a public server, nor the
    super admin while the PC is shared (share.bat sets DEMO_KEY). Set FLEETMIND_PW_... instead."""
    env = os.environ if env is None else env
    u = next((u for u in DEMO_USERS if u["username"] == username), None)
    if u is None or password != u["password"]:
        return False
    return public_demo(env) or bool(not u.get("public", True) and (env.get("DEMO_KEY") or "").strip())


def refused_defaults(env=None):
    """The demo accounts that need a password of their own on this server."""
    return [u["username"] for u in demo_users(env) if default_refused(u["username"], u["password"], env)]


# ---------- login rate limit ----------
LOGIN_FAILS_PER_WINDOW = int(os.getenv("LOGIN_FAILS_PER_WINDOW", "10"))   # failed sign-ins per IP / per username
LOGIN_WINDOW_S = int(os.getenv("LOGIN_WINDOW_S", "300"))                  # ... in this many seconds


class LoginLimiter:
    """Counts failed sign-ins per client IP and per username in a sliding window. Once either is over the
    limit, every sign-in from that IP or for that username is refused (even with the right password) until
    the window has passed. Good sign-ins don't count, so a class signing in from one university IP is fine.
    Where a user signed in before, only that IP's own mistakes count: a stranger can't lock people out by typing wrong
    passwords for their name."""
    def __init__(self, max_fails=LOGIN_FAILS_PER_WINDOW, window_s=LOGIN_WINDOW_S):
        self.max_fails, self.window_s = max_fails, window_s
        self._fails, self._lock = {}, threading.Lock()
        self._known = {}         # (ip, username) of good sign-ins, the newest last

    def _recent(self, key, now):
        hits = [t for t in self._fails.get(key, ()) if now - t < self.window_s]
        if hits:
            self._fails[key] = hits
        else:
            self._fails.pop(key, None)
        return hits

    def retry_after(self, ip, username, now=None):
        """Seconds to wait before trying again; 0 = allowed now."""
        now = time.time() if now is None else now
        with self._lock:
            wait, name = 0, (username or "").strip().lower()
            for key in (("ip", ip), ("user", name)):
                if key[0] == "user" and (ip, name) in self._known:
                    continue
                hits = self._recent(key, now)
                if len(hits) >= self.max_fails:
                    wait = max(wait, int(hits[0] + self.window_s - now) + 1)
            return wait

    def failed(self, ip, username, now=None):
        now = time.time() if now is None else now
        with self._lock:
            for key in (("ip", ip), ("user", (username or "").strip().lower())):
                self._fails.setdefault(key, []).append(now)
            if len(self._fails) > 10000:          # forget idle clients
                self._fails = {k: v for k, v in self._fails.items() if v and now - v[-1] < self.window_s}

    def succeeded(self, ip, username):
        with self._lock:
            key = (ip, (username or "").strip().lower())
            self._known.pop(key, None)
            self._known[key] = True
            if len(self._known) > 10000:
                del self._known[next(iter(self._known))]

    def reset(self):
        with self._lock:
            self._fails.clear()
            self._known.clear()


SESSION_TTL_S = 12 * 3600
SESSION_CACHE_S = 5         # how long a session check is reused; only another server process can be this much behind
SESSION_SEEN_S = 300        # "last seen" is written at most this often
SESSION_SEEN_WAIT_S = 2     # ... and this much later, together with everyone else's
COOKIE = "fm_session"
_ITER = 200_000


def hash_password(pw, salt=None):
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, _ITER)
    return f"pbkdf2_sha256${_ITER}${salt.hex()}${dk.hex()}"


def verify_password(pw, stored):
    try:
        algo, iters, salt, digest = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), int(iters))
        return hmac.compare_digest(dk.hex(), digest)
    except (ValueError, AttributeError):
        return False


NOBODY = hash_password(secrets.token_hex(16))      # checked when the username doesn't exist


# ---------- accounts made by people (User management) ----------
COMPANY_ROLES = ("logistics_admin", "employee", "driver")      # what a company admin can give
PASSWORD_MIN, PASSWORD_MAX = 10, 200
_USERNAME = re.compile(r"[a-z0-9][a-z0-9._-]*(?:@[a-z0-9-]+(?:\.[a-z0-9-]+)+)?")
_READABLE = "abcdefghjkmnpqrstuvwxyz23456789"     # no i l o 0 1


def clean_username(name):
    """(username in lower case, error)."""
    name = name.strip().lower()
    if not 3 <= len(name) <= 64 or not _USERNAME.fullmatch(name):
        return None, "username: 3-64 characters, a-z, 0-9, dot, dash or underscore, or an e-mail address"
    return name, None


def temporary_password():
    """Easy to read out or type, like abcd-efgh-jkmn: 12 random characters, about 59 bits."""
    return "-".join("".join(secrets.choice(_READABLE) for _ in range(4)) for _ in range(3))


def new_password_error(new, current, username):
    if not PASSWORD_MIN <= len(new) <= PASSWORD_MAX:
        return f"the new password needs at least {PASSWORD_MIN} characters (at most {PASSWORD_MAX})"
    if new == current:
        return "choose a password that is different from the old one"
    if new.strip().lower() == username:
        return "the password can't be your username"
    return None


# ---------- the guest view hides money ----------
# Field names that hold money: prices, costs, quotes, margins, savings, revenue, profit, rates.
_MONEY_NAMES = {"cost", "price", "prices", "revenue", "profit", "fuel_cost", "energy_cost", "repairs", "penalties",
                "total_cost", "cost_per_km", "fuel_savings", "cost_delta", "economics", "target_margin_pct",
                "margin_pct", "saving", "savings", "rates", "loses_money"}
_MONEY_SUFFIX = ("_usd", "_eur", "_eur_l", "_eur_kwh", "_eur_h", "_eur_km")
# "EUR 12.50", "€300", "EUR -4", "EUR 1.62/L", "300 EUR", "EUR {x} saved"
_NUM = r"\d+(?:[.,\s]\d{3})*(?:[.,]\d+)?"
_MONEY_TEXT = re.compile(rf"(?:EUR|€)\s?-?{_NUM}(?:\s?/\s?(?:L|kWh|km|h))?|{_NUM}\s?(?:EUR|€)")
HIDDEN = "EUR ··"


def is_money_key(k):
    k = str(k).lower()
    return k in _MONEY_NAMES or k.endswith(_MONEY_SUFFIX) or k.startswith("pricing_") or "margin" in k


def mask_money_text(s):
    return _MONEY_TEXT.sub(HIDDEN, s)


def hide_money(obj):
    """Copy of obj without money: money fields become None (the UI hides a figure that is null) and amounts
    written in text ("about EUR 42") are masked. Used for every JSON answer to the guest view."""
    if isinstance(obj, dict):
        return {k: None if is_money_key(k) else hide_money(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [hide_money(v) for v in obj]
    if isinstance(obj, str):
        return mask_money_text(obj)
    return obj


def rule_for(method, path):
    """(found, roles). found=False means the route is not in the table -> refuse."""
    for m, rx, roles in _COMPILED:
        if (m == method or (m == "GET" and method == "HEAD")) and rx.fullmatch(path):
            return True, roles
    return False, None


def _hash(token):
    return hashlib.sha256(token.encode("utf-8", "replace")).hexdigest()


class Sessions:
    """Who is signed in, kept in the database (db.Login). The account itself is read from the users table, so a new role
    or a disabled or deleted account counts at once. Every client polls, so answers are cached for a few seconds; the cache is
    dropped as soon as anything calls Store.logins_changed() in this process."""
    def __init__(self, store):
        self.store, self._cache = store, {}      # token hash -> (logins version, read at, expires at, user)
        self._seen, self._seen_lock, self._seen_writer = set(), threading.Lock(), None

    def create(self, user, note=None):
        """A new session's token, or None if the account was disabled or got another password in the meantime.
        note: for the audit log, saved together with it."""
        token, now = secrets.token_urlsafe(32), time.time()
        ok = self.store.add_login(_hash(token), None if user["role"] == "guest" else user["username"], user["company"], now,
                                  now + SESSION_TTL_S, user.get("password_hash"), note)
        return token if ok else None

    def get(self, token):
        """The signed-in user as in the users table (or GUEST_USER), or None. must_change_password is only there when set."""
        if not token:
            return None
        h, now = _hash(token), time.time()
        version = self.store.logins["version"]       # before the read, so a logout during it isn't cached away
        hit = self._cache.get(h)
        if not hit or hit[0] is not version or now - hit[1] > SESSION_CACHE_S:
            row = self.store.get_login(h)
            user = None if row is None else dict(GUEST_USER) if row["username"] is None else row["user"]
            if user is None or user.pop("status", "active") != "active":
                self._cache.pop(h, None)
                return None
            if not user.get("must_change_password"):
                user.pop("must_change_password", None)
            if user["role"] == "superadmin":
                user["company"] = row["company"]
            if now - row["seen_at"] > SESSION_SEEN_S and now < row["expires_at"]:
                self._note_seen(h)
            if len(self._cache) > 5000:
                self._cache.clear()
            hit = self._cache[h] = (version, now, row["expires_at"], user)
        return dict(hit[3]) if now < hit[2] else None

    def _note_seen(self, h):
        """"Last seen" is written in the background, for everyone at once: people who signed in together all come up for it
        in the same seconds, and no request should wait for that. Lost in a crash or a failure: the next request tries again."""
        with self._seen_lock:
            self._seen.add(h)
            if self._seen_writer is None:
                self._seen_writer = threading.Thread(target=self._write_seen, daemon=True, name="last-seen")
                self._seen_writer.start()

    def _write_seen(self):
        time.sleep(SESSION_SEEN_WAIT_S)
        with self._seen_lock:
            hashes, self._seen, self._seen_writer = self._seen, set(), None
        try:
            self.store.logins_seen(hashes, time.time())
        except Exception as e:  # noqa: BLE001 - see _note_seen
            log.warning("last seen could not be written (%s)", type(e).__name__)

    def set_company(self, token, company, note=None):
        """The company a superadmin is looking at (it changes nothing for anyone else)."""
        self.store.update_login(_hash(token), note, company=company)
        self.store.logins_changed()

    def drop(self, token, note=None):
        if token:
            self.store.end_session(_hash(token), note)

    def drop_all(self, token, note=None):
        """Log this session's user out everywhere. Guests share no account, so a guest only ends its own."""
        user = self.get(token)
        if user and user["role"] != "guest":
            self.store.end_sessions(user["username"], note)
        else:
            self.drop(token)


def token_from(request):
    h = request.headers.get("authorization", "")
    if h.lower().startswith("bearer "):
        return h[7:].strip()
    return request.cookies.get(COOKIE)
