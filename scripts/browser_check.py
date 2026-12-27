"""Opens FleetMind in a real browser (headless Chromium) as every role and checks each page, dialog and menu on a phone, a
tablet and a desktop, in EN, LV and RU, light and dark.

    .venv/Scripts/python.exe scripts/browser_check.py                       everything (about an hour: a second a screen)
    .venv/Scripts/python.exe scripts/browser_check.py --quick               phone, English, light
    ... --roles admin,driver --langs lv,ru --widths 390 --themes dark --states settings,orders --shots --out FOLDER

Checked: sideways overflow, text cut off or on top of other text, touch targets under 44 px (phone) or 24 px (tablet), the focus ring, focus kept in and
returned from dialogs, `lang`, prefers-reduced-motion, console errors, failed requests, and with axe-core names, labels,
contrast, headings and landmarks. Exit code 1 = something was found. All of it is in FOLDER/report.json (default:
.tmp/browser, ignored by git), with a screenshot of every state for --shots.

It starts its own server on a free port with a throwaway database and made-up data, and always stops it. No .env is read, no
keys are needed and nothing outside this PC is asked except the page's own font; map tiles are blocked. Build the frontend first.
Another script can use it too: `with Site() as site, site.browser() as b: walk = Walk(site, b, 'admin')`, see STATES.
"""
import argparse
import base64
import json
import os
import re
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from collections import defaultdict
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
AXE = FRONTEND / "node_modules" / "axe-core" / "axe.min.js"
HEIGHT = {390: 844, 768: 1024, 1280: 800}
FONTS = ("fonts.googleapis.com", "fonts.gstatic.com")
NEW_PASSWORD = "browser-check-1"          # for the accounts this script makes in its own throwaway database


# ---------------- the app ----------------
class Site:
    """The app in this process, with made-up data. Only one per process: the backend reads its settings when imported."""

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="fm-browser-", ignore_cleanup_errors=True)
        tmp = Path(self.tmp.name)
        for k in list(os.environ):          # nothing from this PC's settings: no keys, no real database, no bot
            if re.search(r"_API_KEY$|^TELEGRAM_|^TRACKER_|^FLEETMIND_PW_|^S3_|^BACKUP_|^AWS_|^RAILWAY_", k) \
                    or k in ("ROUTING_PROVIDER", "PUBLIC_DEMO", "DEMO_KEY", "RENDER", "CLIENT_IP_HEADER"):
                del os.environ[k]
        os.environ |= {"AGENT_MODE": "rules", "FLEETMIND_NO_DOTENV": "1", "DATABASE_URL": f"sqlite:///{(tmp / 'b.db').as_posix()}",
                       "PHOTO_DIR": str(tmp / "photos"), "ROUTE_CACHE": str(tmp / "routes.json"), "GTM_STATE": str(tmp / "gtm.json"),
                       "GTM_LEADS": str(tmp / "leads.json"), "GTM_DRAFTS": str(tmp / "drafts.json"),
                       "LOGIN_FAILS_PER_WINDOW": "1000", "GUEST_LOGINS_PER_MIN": "1000"}
        sys.path.insert(0, str(ROOT))
        import httpx
        import uvicorn

        from backend import services

        def no_outside(*_a, **_k):
            raise httpx.ConnectError("browser_check never leaves this PC")
        httpx.get = httpx.post = no_outside
        services._osrm = self.routes
        services.get_weather = lambda *_a, **_k: {"temp_c": 4.0, "precip_mm": 0, "snow_cm": 0, "wind_kmh": 12, "code": 3,
                                                  "text": "Overcast", "source": "Open-Meteo (live)"}
        from backend import app as backend
        self.backend = backend
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}/"
        self.server = uvicorn.Server(uvicorn.Config(backend.app, host="127.0.0.1", port=port, log_level="error"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        try:
            end = time.time() + 30
            while not self.server.started:
                if time.time() > end or not self.thread.is_alive():
                    raise RuntimeError("the server didn't start")
                time.sleep(0.05)
            self.texts = _texts()
            self.tokens = {}
            self._sample_data()
        except BaseException:
            self.__exit__()
            raise
        return self

    def routes(self, a, b, alternatives):
        """Instead of asking the OSRM server: straight lines."""
        from backend import services
        return [r | {"source": "osrm"} for r in services._straight_routes(a, b, alternatives)]

    def __exit__(self, *_):
        self.server.should_exit = True
        self.thread.join(15)
        self.backend.demo.store.engine.dispose()
        self.tmp.cleanup()

    def call(self, role, path, body=None):
        """One request as this role, without a browser."""
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen
        headers = {"Content-Type": "application/json"} | ({"Authorization": f"Bearer {self.tokens[role]}"} if role else {})
        r = Request(self.url + path.lstrip("/"), headers=headers, data=None if body is None else json.dumps(body).encode())
        try:
            with urlopen(r, timeout=60) as a:
                return json.load(a)
        except HTTPError as e:
            raise RuntimeError(f"{path}: {e.code} {e.read().decode(errors='replace')[:200]}") from None

    def sign_in(self, role, username, password):
        self.tokens[role] = self.call(None, "/api/auth/login", {"username": username, "password": password})["token"]

    def _sample_data(self):
        """Something to see on every page: decisions, problems, purchases, AI costs, a photo, a second company."""
        from backend import ai_log, auth
        demo = {u["username"]: u["password"] for u in auth.DEMO_USERS}
        for role, name in (("superadmin", "super"), ("admin", "admin"), ("dispatcher", "employee"), ("driver", "driver")):
            self.sign_in(role, name, demo[name])
        self.tokens["guest"] = self.call(None, "/api/auth/guest", {})["token"]
        self.call("admin", "/api/control", {"action": "speed", "value": 5})
        time.sleep(4)
        self.call("admin", "/api/demo/sample", {})
        self.call("admin", "/api/event", {"type": "breakdown"})
        time.sleep(3)
        self.call("admin", "/api/control", {"action": "pause"})
        day = lambda ago: (date.today() - timedelta(days=ago)).isoformat()      # noqa: E731
        fuel = "date,plate,litres,amount,currency,product,odometer,station,card number\n" + "".join(
            f"{day(ago)} 10:00,{vid},{litres},{amount},EUR,Diesel,{km},Circle K Jurmalas gatve,7000123412341234\n" for ago, vid, litres, amount, km in
            [(20, "LV-T01", 300, 451.23, 100000), (10, "LV-T01", 280, 420.55, 101000), (5, "LV-T02", 200, 300.75, 50000)])
        self.fuel_csv = fuel
        self.call("admin", "/api/fuel/import", {"kind": "fuel", "filename": "fuel-cards-december-2026.csv",
                                                "content_b64": base64.b64encode(fuel.encode()).decode()})
        self.call("admin", "/api/service/LV-T02", {"id": None, "name": "Technical inspection", "last_date": day(360), "warn_days": 14,
                                                   "due_date": (date.today() + timedelta(days=5)).isoformat(), "last_km": None})
        ledger = ai_log.DbLedger(self.backend.demo.store)
        for company, outcome in (("default", "ok"), ("default", "timeout"), ("default", "ok")):
            rid = ledger.reserve(company, "chat", "claude-haiku", 0.01, 5.0)
            ledger.settle(rid, outcome, 1200, 300, 0.0042, 900)
        # LV-T01 stands at its customer, so its driver can hand over the load
        w = self.backend.world
        with w.lock:
            v = w.vehicles["LV-T01"]
            job = w.jobs.get(v.get("job_id") or "")
        if not job:
            jid = self.call("admin", "/api/orders", {"pickup": "FREEPORT", "dropoff": "VALMIERA", "weight": 900})["job"]["id"]
            with w.lock:
                v["status"], v["job_id"] = "idle", None
                w.assign("LV-T01", jid)
                job = w.jobs[jid]
        with w.lock:
            v["status"], v["job_id"] = "unloading", job["id"]
            job["status"], job["vehicle"] = "in_transit", "LV-T01"
        for grey in (90, 170):
            self.call("driver", "/api/driver/photo", {"content_b64": base64.b64encode(_png(grey)).decode()})
        self.call("admin", "/api/vehicles/LV-T01/message",{"text": "Use gate 4 at the Freeport, ramp 3 is closed."})
        # a live company halfway through its setup; "new" is its dispatcher, who still has the temporary password
        self._company("live", "Ziemeļvidzemes Kravu Pārvadājumi", "live", "Kristīne Bērziņa-Kalniņa")
        for kind, values in (("depots", {"name": "Valmieras noliktava un autostāvvieta", "lat": "57.54", "lon": "25.42"}),
                             ("vehicles", {"id": "ZV-1234", "type": "truck_diesel", "home_depot": "Valmieras noliktava un autostāvvieta"}),
                             ("vehicles", {"id": "ZV-5678", "type": "van_ev", "home_depot": "Valmieras noliktava un autostāvvieta"}),
                             ("drivers", {"name": "Aleksandrs Konstantinovs-Bērziņš", "vehicle_id": "ZV-1234", "phone": "+371 20000000", "licence": "CE"})):
            self.call("live", "/api/setup/add", {"kind": kind, "values": values})
        b = self.call("live", "/api/users", {"username": "new.dispatcher", "name": "Jānis Ozols", "role": "employee"})
        self.sign_in("new", "new.dispatcher", b["temporary_password"])
        self._trouble()
        # a brand new one with nothing in it, and its dispatcher who has to wait
        self._company("fresh", "Jaunais Pārvadātājs", "live", "Anna Liepa")
        b = self.call("fresh", "/api/users", {"username": "wait.dispatcher", "name": "Pēteris Kalns", "role": "employee"})
        self._own_password("waiting", "wait.dispatcher", b["temporary_password"])
        # a simulation whose sample fleet was replaced, which can still be undone
        self._company("swapped", "Paraugs un Partneri", "simulation", "Ilze Ozola")
        fleet = "id,type,home depot,driver,capacity kg\nAB-1234,diesel truck,FREEPORT,Ilze Ozola,18000\n"
        self.call("swapped", "/api/setup/import", {"kind": "vehicles", "filename": "fleet.csv", "replace_sample": True,
                                                   "content_b64": base64.b64encode(fleet.encode()).decode()})
        self.call("superadmin", "/api/companies", {"name": "Empty Haulage", "mode": "live"})        # still without an admin
        gone = self.call("superadmin", "/api/companies", {"name": "Slēgtais Pārvadātājs", "mode": "live"})["company"]["id"]
        self.call("superadmin", f"/api/companies/{gone}/disable", {})

    def _trouble(self):
        """A live company that is set up: saved customer addresses, an order on them, and its truck broke down with the load on
        board. It never sent a position, so the cost is unknown and only the admin ("trouble") decides, not the dispatcher."""
        self._company("trouble", "Kurzemes Kravas", "live", "Līga Zariņa")
        home = "Liepājas noliktava"
        add = lambda kind, **values: self.call("trouble", "/api/setup/add", {"kind": kind, "values": values})      # noqa: E731
        add("depots", name=home, lat="56.51", lon="21.01")
        add("vehicles", id="KK-1001", type="truck_diesel", home_depot=home)
        add("drivers", name="Aleksandrs Konstantinovs-Bērziņš", vehicle_id="KK-1001", phone="+371 20000000", licence="CE")
        self.call("trouble", "/api/setup/finish", {})
        keys = [self.call("trouble", "/api/places", {"name": name, "lat": lat, "lon": lon})["place"]["key"] for name, lat, lon in
                (("Ziemeļkurzemes Kokapstrādes Uzņēmums SIA, Rūpniecības iela 125, Ventspils", 57.39, 21.57), ("Baltic Wood, Ozolu iela 5, Ogre", 56.82, 24.6))]
        u = self.call("trouble", "/api/users", {"username": "trouble.dispatcher", "name": "Mārtiņš Krūmiņš", "role": "employee"})
        self._own_password("trouble-dispatcher", "trouble.dispatcher", u["temporary_password"])
        u = self.call("trouble", "/api/users", {"username": "trouble.driver", "name": "Aleksandrs", "role": "driver", "vehicle_id": "KK-1001"})
        self._own_password("trouble-driver", "trouble.driver", u["temporary_password"])
        order = self.call("trouble", "/api/orders", {"pickup": keys[0], "dropoff": keys[1], "weight": 9000, "deadline": "23:30",
                                                     "customer": "Ziemeļkurzemes Kokapstrādes Uzņēmums SIA"})["job"]
        try:
            self.call("trouble", f"/api/orders/{order['id']}/assign", {"vehicle_id": "KK-1001"})
        except RuntimeError as e:           # the company's own loop was first: it has only this truck
            if "409" not in str(e):
                raise
        for step in ("arrived", "loaded"):
            self.call("trouble-driver", "/api/driver/action", {"action": step})
        add("vehicles", id="KK-1002", type="truck_diesel", home_depot=home)
        self.call("trouble-driver", "/api/driver/problem", {"note": "Smoke from the engine", "id": "check-1", "vehicle": "KK-1001"})
        end = time.time() + 30
        while not self.call("trouble", "/api/state")["approvals"]:
            if time.time() > end:
                raise RuntimeError("no decision after the breakdown")
            time.sleep(0.3)

    def _own_password(self, role, username, temporary):
        self.sign_in(role, username, temporary)
        self.tokens[role] = self.call(role, "/api/auth/password", {"current_password": temporary, "new_password": NEW_PASSWORD})["token"]

    def _company(self, role, name, mode, admin):
        cid = self.call("superadmin", "/api/companies", {"name": name, "mode": mode})["company"]["id"]
        a = self.call("superadmin", f"/api/companies/{cid}/admin", {"username": f"{role}.admin", "name": admin})
        self._own_password(role, f"{role}.admin", a["temporary_password"])

    @contextmanager
    def browser(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch()
            try:
                yield b
            finally:
                b.close()


def _png(grey, w=80, h=60):
    """A one-colour picture, as a delivery photo."""
    def part(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)) \
        + part(b"IDAT", zlib.compress((b"\0" + bytes([grey]) * w) * h)) + part(b"IEND", b"")


def _texts():
    """{lang: {"shell.newOrder": text}} from the app's own translations. A text with a name in it becomes a pattern."""
    code = """
const HOLE = '\\u0001', out = {}
const flat = (o, at, to) => { for (const [k, v] of Object.entries(o)) {
  const key = at ? at + '.' + k : k
  if (typeof v === 'string') to[key] = v
  else if (typeof v === 'function') { try { const s = v(...Array(8).fill(HOLE)); if (typeof s === 'string') to[key] = s } catch { /* not a button */ } }
  else if (v && typeof v === 'object') flat(v, key, to)
} }
flat((await import('./src/i18n/en/index.ts')).EN, '', out.en = {})
for (const l of ['lv', 'ru']) flat((await import(`./src/i18n/${l}/index.ts`)).texts, '', out[l] = {})
console.log(JSON.stringify(out))"""
    r = subprocess.run(["node", "--experimental-strip-types", "--input-type=module", "-e", code], cwd=FRONTEND,
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode:
        raise RuntimeError(f"can't read the texts: {r.stderr[-600:]}")
    return json.loads(r.stdout)


# ---------------- one signed-in browser window ----------------
class Walk:
    """A window of one role, language, width and theme. `go` opens a page, `press` a button by the key of its text."""

    def __init__(self, site, browser, role, lang="en", width=390, theme="light", motion="no-preference", scale=1):
        self.site, self.role, self.lang, self.width, self.theme = site, role, lang, width, theme
        self.problems, self.dirty, self.stays_open, self.offline = [], True, False, False
        self.ctx = browser.new_context(viewport={"width": width, "height": HEIGHT.get(width, 844)}, reduced_motion=motion,
                                       has_touch=width < 1024, locale="en-GB", device_scale_factor=scale)
        self.ctx.route(lambda url: not url.startswith(site.url) and not url.startswith(("blob:", "data:")), self._outside)
        if role and role not in ("guest", "new"):
            site.call(role, "/api/auth/language", {"lang": lang})
        self.ctx.add_init_script("(([token, lang, theme]) => { if (location.protocol === 'about:') return; if (token) sessionStorage.setItem('fmToken', token);"
                                 "localStorage.setItem('fmLang', lang); localStorage.setItem('fmTheme', theme) })"
                                 f"({json.dumps([site.tokens.get(role, ''), lang, theme])})")
        self.page = p = self.ctx.new_page()
        p.set_default_timeout(20000)       # a busy PC is no problem of the page
        # one or two letters: MapLibre's own (shortened) error name for the map tiles that are blocked here
        p.on("console", lambda m: self._note("console", m.text) if m.type == "error" and "ERR_BLOCKED_BY_CLIENT" not in m.text
             and not re.fullmatch(r"\s*\w{1,3}\s*", m.text) else None)
        p.on("pageerror", lambda e: self._note("console", str(e)))
        p.on("requestfailed", lambda r: self._note("request", f"{r.url} {r.failure}")
             if r.url.startswith(site.url) and "ERR_ABORTED" not in (r.failure or "") else None)
        p.on("response", lambda r: self._note("request", f"{r.status} {r.url}") if r.status >= 400 and r.url.startswith(site.url) else None)

    def close(self):
        self.ctx.close()

    def _note(self, check, what):
        if self.offline and "ERR_INTERNET_DISCONNECTED" in what:
            return
        if not self.role and "401" in what:          # "who am I?" before signing in
            return
        self.problems.append({"check": check, "what": what.replace(self.site.url, "/")[:240], "cls": ""})

    @staticmethod
    def _outside(route):
        if any(f"//{h}/" in route.request.url for h in FONTS):
            return route.continue_()
        if "/planet" in route.request.url:       # the map's list of tiles: an answer without tiles keeps the console quiet
            return route.fulfill(json={"tilejson": "3.0.0", "tiles": ["https://tiles.invalid/{z}/{x}/{y}.pbf"], "minzoom": 0, "maxzoom": 14})
        return route.fulfill(status=204, body="")

    def text(self, key):
        """A button's text as a pattern: "." stands for the names and numbers in it."""
        parts = self.site.texts[self.lang][key].split("\u0001")
        return re.compile(r"^\s*" + ".*".join(re.escape(x.strip()) for x in parts))

    def no_signal(self):
        """Until the next `go`, which also forgets what waits on the phone, so nothing of it is sent."""
        self.offline = True
        self.ctx.set_offline(True)

    def go(self, page="", file=""):
        if self.offline:
            self.dirty = True
            try:
                self.page.evaluate("localStorage.removeItem('fmDriverQueue')")
                self.page.goto("about:blank")
            finally:
                self.ctx.set_offline(False)
                self.offline = False
        url = f"{self.site.url}{file}{f'#/{page}' if page else ''}"
        if self.dirty or file:
            self.page.goto("about:blank")
            self.page.goto(url)
            self.page.wait_for_selector("#root > :not(svg)", timeout=30000)   # the first one is the hidden svg with the icons
            self.dirty = bool(file)
        else:
            self.page.evaluate("h => { location.hash = h }", f"#/{page}")
        self.settle()

    def settle(self, ms=350):
        try:
            self.page.wait_for_load_state("networkidle", timeout=1500)
        except Exception:  # noqa: BLE001 - the page polls, so it may never be idle
            pass
        self.page.wait_for_timeout(ms)

    def press(self, key, role="button", nth=0, within=None):
        (within or self.page).get_by_role(role, name=self.text(key), disabled=False).nth(nth).click()
        self.settle()

    def click(self, css, nth=0):
        self.page.locator(css).nth(nth).click()
        self.settle()

    def dialog(self):
        return self.page.locator("[role=dialog]").last


# ---------------- what is opened: name, roles, how ----------------
STAFF = ("superadmin", "admin", "dispatcher", "guest")
WRITE = ("admin", "dispatcher")
MAIL = "Hello! We need 9 t of timber picked up at the Freeport of Riga and delivered to Valmiera by 15:30. It's urgent."


def page(name):
    return lambda w: w.go(name)


def after(name, *steps):
    """Open a page, then do each step: a key of a text = press that button, or a function."""
    def run(w):
        w.go(name)
        for s in steps:
            w.press(s) if isinstance(s, str) else s(w)
    return run


def menu(key, item=None):
    def run(w):
        w.press(key)
        if item:
            w.press(item, role="menuitem")
    return run


def vehicle(w):
    w.go("fleet")
    w.click("[role=rowgroup] [role=row], tbody tr")


def simulate(w):
    w.press("shell.simulateMenu")


def ask(w):
    w.page.fill("#cmd", "How many trucks are late today?")
    w.page.press("#cmd", "Enter")
    w.settle(900)


def attach(csv):
    def run(w):
        w.dialog().locator("input[type=file]").set_input_files({"name": "fuel-cards-january-2027.csv", "mimeType": "text/csv", "buffer": csv(w).encode()})
        w.settle(500)
    return run


def paste(w):
    w.dialog().locator("textarea").fill(MAIL)
    w.press("orders.read", within=w.dialog())


def what_if_result(w):
    w.dialog().locator("select").first.select_option(index=1)
    w.dialog().locator("button[type=submit]").click()
    w.settle(1200)


def new_order_filled(w):
    """With a customer, and a deadline that isn't a time."""
    d = w.dialog()
    for i in (0, 1):
        d.locator("select").nth(i).select_option(index=1)
    d.locator("input").nth(-2).fill("Ziemeļkurzemes Kokapstrādes Uzņēmums SIA")
    d.locator("input").last.fill("9 pm")
    w.settle()


def quote_result(w):
    d = w.dialog()
    if not d.locator("select").nth(1).input_value():
        d.locator("select").nth(1).select_option(index=1)
    w.page.wait_for_selector("[role=dialog] section span.font-extrabold")
    w.settle()


def saved_addresses(w):
    w.dialog().locator("summary:not(.maplibregl-map *)").click()
    w.settle()


def edit_user(username):
    def run(w):
        row = w.page.locator("main li").filter(has=w.page.get_by_text(username, exact=True))
        w.press("settings.user.editOf", within=row)
        w.page.wait_for_selector("[role=dialog] fieldset")
    return run


def problem_waits(w):
    """A problem reported without a signal: it waits on the phone."""
    driver("article ~ div.flex.gap-2 button")(w)
    w.no_signal()
    w.page.fill("form textarea", "Flat tyre, front left")
    w.click("form button[type=submit]")
    w.page.wait_for_selector("main > p[role=status]")
    w.page.wait_for_selector("header + div[role=status]")      # the page asks every 3 s and notices
    w.settle()


def delete_driver(w):
    w.page.get_by_label(w.text("privacy.driver")).last.select_option("driver")
    w.press("privacy.deleteDriver")


def step(n, *then):
    """Step n (1 to 7) of the setup of a new company."""
    return after("setup", lambda w: w.click("nav ol button", n - 1), *then)


def driver(*css):
    def run(w):
        w.go(file="driver.html")
        w.page.wait_for_selector("article")
        for c in css:
            w.click(c)
    return run


def delivery(w):
    world = w.site.backend.world
    with world.lock:                # each visit sends a photo, and an order takes ten
        job = world.jobs[world.vehicles["LV-T01"]["job_id"]]
        job["photos"] = (job.get("photos") or [])[:2]
    driver("article button")(w)
    box = w.page.locator("canvas").bounding_box()
    w.page.mouse.move(box["x"] + 20, box["y"] + 40)
    w.page.mouse.down()
    w.page.mouse.move(box["x"] + 120, box["y"] + 90, steps=4)
    w.page.mouse.up()
    w.click("input[type=checkbox]")
    w.page.locator("input[type=file]").set_input_files({"name": "p.jpg", "mimeType": "image/jpeg", "buffer": w.page.screenshot(type="jpeg", quality=30)})
    w.settle(900)


STATES = [
    ("login", ("",), page("")),
    ("password-first", ("new",), page("")),
    ("overview", ("superadmin",), page("overview")),
    ("companies", ("superadmin",), page("companies")),
    ("company-new", ("superadmin",), after("companies", "platform.newCompany")),
    ("company-first-admin", ("superadmin",), after("companies", "platform.firstAdmin")),
    ("company-reset", ("superadmin",), after("companies", "platform.resetOf")),
    ("company-disable", ("superadmin",), after("companies", "privacy.disableOf")),
    ("company-delete", ("superadmin",), after("companies", "privacy.deleteOf")),
    ("gtm", ("superadmin",), page("gtm")),
    ("gtm-lead", ("superadmin",), after("gtm", "gtm.view")),
    ("shift", ("dispatcher",), page("shift")),
    ("map", STAFF + ("live", "trouble"), page("map")),
    ("simulate-menu", ("admin",), after("map", simulate)),
    ("account-menu", STAFF, after("map", menu("shell.account"))),
    ("vehicle", STAFF, vehicle),
    ("message", WRITE, lambda w: (vehicle(w), w.press("map.message"))),
    ("what-if", ("admin",), after("map", menu("shell.simulateMenu", "shell.whatIf"))),
    ("what-if-result", ("admin",), after("map", menu("shell.simulateMenu", "shell.whatIf"), what_if_result)),
    ("decision", ("admin",), lambda w: (w.go("map"), w.press("map.review"))),
    ("decision-unknown", ("trouble",), lambda w: (w.go("map"), w.press("map.review"))),
    ("decision-not-mine", ("trouble-dispatcher",), lambda w: (w.go("map"), w.press("map.view"))),
    ("chat", ("admin",), after("map", ask)),
    ("password", ("admin",), after("map", menu("shell.account", "shell.changePassword"))),
    ("logout-all", ("admin",), after("map", menu("shell.account", "shell.logoutAll"))),
    ("fleet", STAFF + ("live",), page("fleet")),
    ("fleet-import", ("admin",), after("fleet", "fleet.importFile")),
    ("orders", STAFF + ("live", "trouble", "trouble-dispatcher"), page("orders")),
    ("order-new", WRITE + ("trouble", "trouble-dispatcher"), after("orders", "shell.newOrder")),
    ("order-filled", ("admin", "trouble-dispatcher"), after("orders", "shell.newOrder", new_order_filled)),
    ("address-new", WRITE + ("live",), after("orders", "shell.newOrder", "orders.address.add")),
    ("address-saved", ("trouble", "trouble-dispatcher"), after("orders", "shell.newOrder", "orders.address.add", saved_addresses)),
    ("address-paste", ("admin",), after("orders", "orders.fromMessage", paste, "orders.address.add")),
    ("address-quote", ("trouble",), after("orders", "orders.quote", "orders.address.add")),
    ("order-paste", ("admin",), after("orders", "orders.fromMessage", paste)),
    ("quote", ("admin", "live", "trouble"), after("orders", "orders.quote", quote_result)),
    ("photos", WRITE, after("orders", "orders.photosN")),
    ("fuel", STAFF + ("live",), page("fuel")),
    ("fuel-purchases", ("admin",), after("fuel", "fuel.tab.purchases")),
    ("fuel-files", ("admin",), after("fuel", "fuel.tab.files")),
    ("fuel-import", ("admin",), after("fuel", "fuel.importButton", attach(lambda w: w.site.fuel_csv + "2026-13-45,LV-T99,x,1,EUR,Diesel,1,,\n"))),
    ("service-all", ("admin",), after("fuel", "fuel.allOf")),
    ("service-add", WRITE, after("fuel", "fuel.addReminder")),
    ("service-done", ("admin",), after("fuel", "fuel.allOf", "fuel.isDone")),
    ("activity", STAFF, page("activity")),
    ("autonomy", ("admin",), after("activity", lambda w: w.click("section button[aria-expanded]"))),
    ("undo", ("admin",), after("activity", "common.undo")),
    ("reports", STAFF + ("trouble",), page("reports")),
    ("settings", ("admin", "live"), page("settings")),
    ("user-new", ("admin",), after("settings", "settings.user.add")),
    ("user-edit", ("admin",), after("settings", "settings.user.editOf")),
    ("user-trucks", ("admin",), after("settings", edit_user("employee"))),
    ("user-no-trucks", ("trouble",), after("settings", edit_user("trouble.dispatcher"))),
    ("user-no-fleet", ("fresh",), after("settings", edit_user("wait.dispatcher"))),
    ("user-reset", ("admin",), after("settings", "settings.user.resetOf")),
    ("user-disable", ("admin",), after("settings", "settings.user.disableOf")),
    ("user-password", ("live",), after("settings", "settings.user.resetOf", lambda w: w.click("[role=dialog] button[type=submit]"))),
    ("driver-delete", ("admin",), after("settings", delete_driver)),
    ("tour", ("admin",), after("map", menu("shell.account", "shell.tour"))),
    ("setup-home", ("fresh",), page("")),
    ("setup-waiting", ("waiting",), page("shift")),
    ("setup-empty-map", ("fresh", "waiting"), page("map")),
    ("setup-banner", ("fresh",), page("fleet")),
    ("setup-company", ("fresh", "live"), step(1)),
    ("setup-depots", ("fresh", "live"), step(2)),
    ("setup-add-depot", ("fresh",), step(2, "setup.addDepot")),
    ("setup-vehicles", ("fresh", "live"), step(3)),
    ("setup-add-vehicle", ("live",), step(3, "setup.addVehicle", lambda w: w.click("[role=dialog] summary"))),
    ("setup-remove", ("live",), step(3, lambda w: w.click("main li button.size-11"))),
    ("setup-import", ("live",), step(3, "setup.fromFile")),
    ("setup-drivers", ("fresh", "live"), step(4)),
    ("setup-add-driver", ("live",), step(4, "setup.addDriver")),
    ("setup-users", ("fresh",), step(5)),
    ("setup-tracker", ("fresh",), step(6)),
    ("setup-done", ("fresh", "live"), step(7)),
    ("setup-again", ("swapped",), page("settings")),
    ("setup-undo-import", ("swapped",), after("fleet", "fleet.importFile")),
    ("setup-undo", ("swapped",), after("settings", "setup.undo")),
    ("today", ("driver",), driver()),
    ("problem", ("driver",), driver("article ~ div.flex.gap-2 button")),
    ("problem-waits", ("driver",), problem_waits),
    ("problem-reported", ("trouble-driver",), driver()),
    ("telegram", ("driver",), driver("div.flex-wrap.justify-center button")),
    ("driver-password", ("driver",), lambda w: (driver()(w), w.click("div.flex-wrap.justify-center button", 2))),
    ("driver-logout-all", ("driver",), lambda w: (driver()(w), w.click("div.flex-wrap.justify-center button", 3))),
    ("delivery", ("driver",), delivery),
]
ROLES = ["", "new", "superadmin", "admin", "dispatcher", "guest", "driver", "live", "trouble", "trouble-dispatcher", "trouble-driver",
         "fresh", "waiting", "swapped"]
RELOAD_AFTER = {"tour", "user-password", "chat", "what-if-result", "problem-waits"}
KNOWN_MISSING = {("dispatcher", "message")}


# ---------------- the checks ----------------
GEOMETRY = r"""(touch) => {
  const out = [], W = document.documentElement.clientWidth
  const say = (check, el, what) => out.push({ check, what: String(what).replace(/\s+/g, ' ').slice(0, 200), cls: `${el.tagName.toLowerCase()} ${(el.getAttribute('class') || '').slice(0, 150)}` })
  const words = el => (el.getAttribute('aria-label') || el.innerText || el.getAttribute('placeholder') || el.value || '').trim().slice(0, 60)
  const open = [...document.querySelectorAll('[role=dialog],[role=menu]')].filter(e => e.getClientRects().length).at(-1)
  const root = open || document.body
  const all = [...root.querySelectorAll('*')].filter(e => !(e instanceof SVGElement) && !e.closest('.fm-map') && !e.closest('.sr-only') && e.checkVisibility({ visibilityProperty: true, opacityProperty: true }))
  // 1. sideways overflow
  if (document.documentElement.scrollWidth > W + 1) say('overflow', document.body, `the page is ${document.documentElement.scrollWidth} px wide`)
  const css = new Map(all.map(e => [e, getComputedStyle(e)]))
  const styleOf = e => css.get(e) || getComputedStyle(e)
  const wide = /overflow-(x-)?auto/
  const scroller = e => { for (let p = e.parentElement; p; p = p.parentElement) if (wide.test(p.getAttribute('class') || '')) return true; return false }
  for (const e of all) {
    const r = e.getBoundingClientRect(), c = e.getAttribute('class') || ''
    if (/overflow-y-auto/.test(c) && !wide.test(c) && e.scrollWidth > e.clientWidth + 1) say('overflow', e, `scrolls sideways: ${e.scrollWidth} px in ${e.clientWidth}: ${words(e)}`)
    if (r.width && (r.right > W + 1 || r.left < -1) && !scroller(e) && styleOf(e).position !== 'fixed' && !e.querySelector(':scope > *')) say('overflow', e, `off the screen (${Math.round(r.left)} to ${Math.round(r.right)}): ${words(e)}`)
    const card = e.parentElement?.closest('[class*="rounded-["]'), q = card && root.contains(card) && card.getBoundingClientRect()
    if (q && r.width && r.right > q.right + 1 && !scroller(e) && !e.querySelector(':scope > *') && !/absolute|fixed/.test(styleOf(e).position)
        && !/hidden|clip/.test(styleOf(card).overflowX)) say('overflow', e, `sticks out of its card by ${Math.round(r.right - q.right)} px: ${words(e)}`)
  }
  // 2. text cut off, or outside its button
  const texts = []
  for (const e of all) {
    const own = [...e.childNodes].filter(n => n.nodeType === 3 && n.textContent.trim())
    if (!own.length || e.tagName === 'OPTION') continue
    const s = styleOf(e)
    if (/hidden|clip/.test(s.overflowX + s.overflowY) && e.clientWidth > 1 && (e.scrollWidth > e.clientWidth + 1 || e.scrollHeight > e.clientHeight + 3)) {
      const soft = s.textOverflow === 'ellipsis' || s.webkitLineClamp !== 'none'
      if (!soft) say('cut', e, words(e))
      else if (touch && !e.closest('button,[role=row]') && !e.title) say('shortened', e, words(e))
    }
    const range = document.createRange()
    for (const n of own) {
      range.selectNodeContents(n)
      const edge = s.overflowX === 'visible' ? Infinity : e.getBoundingClientRect().right      // the rest of a shortened text isn't there
      for (const q of range.getClientRects()) { const r = new DOMRect(q.x, q.y, Math.min(q.right, edge) - q.x, q.height); if (r.width > 2 && r.height > 2) texts.push({ e, r }) }
      const b = e.closest('button,a,[role=tab],span.rounded-full'), box = b && b.getBoundingClientRect()
      if (b) { const r = range.getBoundingClientRect(); if (r.width && (r.right > box.right + 1 || r.left < box.left - 1 || r.bottom > box.bottom + 2) && s.overflow === 'visible' && !b.querySelector('.truncate')) say('cut', b, `text sticks out: ${words(b)}`) }
    }
  }
  // 3. text on top of other text in the same layer
  const layers = new Map()
  const layer = e => { for (let p = e; p; p = p.parentElement) { if (layers.has(p)) return layers.get(p); if (p === root || /absolute|fixed|sticky/.test(styleOf(p).position)) { layers.set(p, p); return p } } return root }
  const groups = Map.groupBy(texts, t => layer(t.e))
  const told = new Set()
  for (const g of groups.values()) for (let i = 0; i < g.length; i++) for (let k = i + 1; k < g.length; k++) {
    const a = g[i], b = g[k]
    if (a.e === b.e || a.e.contains(b.e) || b.e.contains(a.e) || told.has(b.e)) continue
    const x = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left), y = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top)
    if (x > 3 && y > 5 && !scrolledAway(a.e, a.r) && !scrolledAway(b.e, b.r)) { told.add(b.e); say('overlap', b.e, `"${words(a.e)}" and "${words(b.e)}"`) }
  }
  function scrolledAway(e, r) { for (let p = e.parentElement; p && p !== root; p = p.parentElement) if (/auto|scroll|hidden/.test(styleOf(p).overflowY)) { const q = p.getBoundingClientRect(); if (r.bottom <= q.top + 2 || r.top >= q.bottom - 2 || r.right <= q.left || r.left >= q.right) return true } return false }
  // 4. touch targets
  if (touch) for (const e of root.querySelectorAll('button,a[href],select,textarea,input:not([type=hidden]),summary,[role=button],[role=menuitem],[role=menuitemradio],[role=option],[role=switch],[tabindex="0"][role=row]')) {
    if (!e.checkVisibility({ visibilityProperty: true, opacityProperty: true }) || e.disabled || e.closest('[data-radix-focus-guard],.maplibregl-ctrl-attrib-inner')) continue
    if (e.tagName === 'A' && getComputedStyle(e).display === 'inline') continue
    if (e.closest('[inert]') || e.matches('.maplibregl-ctrl-attrib-button')) continue      // the map credits: 24 px, MapLibre's own
    let r = e.getBoundingClientRect()
    const label = e.closest('label')
    if (e.matches('.fm-veh')) { const s = getComputedStyle(e, '::before'); r = s.content === 'none' ? e.querySelector('.halo').getBoundingClientRect() : { width: parseFloat(s.width), height: parseFloat(s.height) } }
    else if (label && (e.matches('[type=checkbox],[type=radio],[type=file],[role=switch]') || label.getBoundingClientRect().height < 60)) r = label.getBoundingClientRect()
    else if (e.matches('input') && e.parentElement.matches('.fm-field')) r = e.parentElement.getBoundingClientRect()
    const min = W < 600 ? 43.5 : 23.5
    if (r.width < min || r.height < min) say('touch', e, `${Math.round(r.width)} x ${Math.round(r.height)}: ${words(e)}`)
  }
  return out
}"""

FOCUSABLE = "a[href],button:not([disabled]),input:not([disabled]):not([type=hidden]),select:not([disabled]),textarea:not([disabled]),summary,[tabindex='0']"
RING_BEFORE = """(sel) => { window.__ring = new Map(); const look = e => { const s = getComputedStyle(e); return [s.outlineStyle === 'none' ? '' : s.outlineStyle + s.outlineWidth + s.outlineColor, s.boxShadow, s.borderTopColor, s.backgroundColor].join('|') }
  window.__look = e => { const h = e.matches('.fm-veh') && e.querySelector('.halo:not(.pulse)'); let out = look(e) + (h ? look(h) : ''); for (let p = e.parentElement, i = 0; p && i < 2; p = p.parentElement, i++) out += look(p); return out }
  document.activeElement?.blur(); for (const e of document.querySelectorAll(sel)) window.__ring.set(e, window.__look(e)) }"""
RING_AFTER = """() => { const e = document.activeElement; if (!e || e === document.body) return null
  const was = window.__ring.get(e), seen = e.dataset.fmSeen; e.dataset.fmSeen = '1'
  return { seen: !!seen, ok: was === undefined || was !== window.__look(e), what: (e.getAttribute('aria-label') || e.innerText || e.placeholder || e.type || '').trim().slice(0, 60),
    cls: e.tagName.toLowerCase() + ' ' + (e.getAttribute('class') || '').slice(0, 150), inside: e.closest('[role=dialog],[role=menu]') === [...document.querySelectorAll('[role=dialog],[role=menu]')].at(-1) || !!e.closest('[data-radix-focus-guard]') } }"""
MOVING = """() => document.getAnimations().filter(a => a.playState === 'running' && a.effect?.getComputedTiming().duration > 50)
  .map(a => ({ check: 'motion', what: a.animationName || a.transitionProperty || 'script', cls: (a.effect.target?.tagName || '').toLowerCase() + ' ' + (a.effect.target?.getAttribute?.('class') || '').slice(0, 120) }))"""
# a dialog that is still fading in has pale colours; what moves for ever (the pulse on the map) isn't waited for
STILL = """() => Promise.race([new Promise(r => setTimeout(r, 3000)), Promise.allSettled(document.getAnimations()
  .filter(a => a.effect?.getComputedTiming().endTime !== Infinity).map(a => a.finished))]).then(() => null)"""
AXE_RUN = """async () => { const r = await axe.run(document, { preload: false, resultTypes: ['violations'],runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'best-practice'] })
  return r.violations.flatMap(v => v.nodes.map(n => ({ check: 'axe ' + v.id, cls: n.html.slice(0, 220),
    what: v.id === 'color-contrast' ? n.any[0]?.message?.replace(/^Element has insufficient color /, '').slice(0, 120) : v.help }))) }"""


def check(w, keyboard=False):
    """Everything about what is on the screen now."""
    p, found = w.page, []
    p.evaluate(STILL)
    found += p.evaluate(GEOMETRY, w.width < 1024)
    if AXE.exists():
        if not p.evaluate("!!window.axe"):
            p.evaluate(AXE.read_text(encoding="utf-8"))
        axe = p.evaluate(AXE_RUN)
        if p.locator("[role=menu]").count():      # Radix hides the page behind an open menu and keeps the focus in the menu
            axe = [f for f in axe if f["check"] not in ("axe aria-hidden-focus", "axe region", "axe landmark-one-main", "axe page-has-heading-one")]
        # the initials on the account button are decoration (aria-hidden); axe counts them as its visible text
        found += [f for f in axe if not (f["check"] == "axe label-content-name-mismatch" and 'aria-haspopup="menu"' in f["cls"])]
    if (got := p.evaluate("document.documentElement.lang")) != w.lang:
        found.append({"check": "lang", "what": f"the page says {got!r}, not {w.lang!r}", "cls": "html"})
    if keyboard:
        found += keys(w)
    return found


def keys(w):
    """With the keyboard: every control shows where the focus is; a dialog keeps the focus and gives it back."""
    p, found = w.page, []
    layers = p.locator("[role=dialog][data-slot], [role=menu]").count()          # 2 = a dialog on top of another
    is_open = layers > 0
    if is_open:
        if not p.evaluate("!!document.activeElement?.closest('[role=dialog],[role=menu]')"):
            found.append({"check": "focus", "what": "the focus isn't in the dialog when it opens", "cls": ""})
    is_menu = p.locator("[role=menu]").count() > 0
    if not is_menu:
        if not is_open:
            p.evaluate("(document.activeElement || document.body).blur?.()")
        p.evaluate(RING_BEFORE, FOCUSABLE)
        for _ in range(70):
            p.keyboard.press("Tab")
            a = p.evaluate(RING_AFTER)
            if not a:
                if is_open:
                    found.append({"check": "focus", "what": "Tab leaves the dialog", "cls": ""})
                break
            if is_open and not a["inside"]:
                found.append({"check": "focus", "what": f"Tab leaves the dialog, to {a['what']}", "cls": a["cls"]})
                break
            if a["seen"]:
                break
            if not a["ok"]:
                found.append({"check": "ring", "what": a["what"], "cls": a["cls"]})
        p.evaluate("document.querySelectorAll('[data-fm-seen]').forEach(e => delete e.dataset.fmSeen)")
    if is_open:
        p.keyboard.press("Escape")
        p.wait_for_timeout(350)
        left = p.locator("[role=dialog][data-slot], [role=menu]").count()
        if left and left < layers:
            if not p.evaluate("document.activeElement?.tagName === 'BUTTON' && !!document.activeElement.closest('[role=dialog]')"):
                found.append({"check": "focus", "what": "the focus isn't back on the button in the dialog below", "cls": ""})
        elif left:
            if not w.stays_open:
                found.append({"check": "focus", "what": "Escape doesn't close it", "cls": ""})
        elif p.evaluate("!document.activeElement || document.activeElement === document.body"):
            found.append({"check": "focus", "what": "the focus is lost when it closes", "cls": ""})
    return found


def passes(args):
    """(lang, width, theme) windows: every language on every width in light, and dark in English."""
    for lang in args.langs:
        for width in args.widths:
            for theme in args.themes:
                if theme == "light" or args.all_dark or (lang == args.langs[0] and width != 768):
                    yield lang, width, theme


def run(args):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    found, opened, failed = [], 0, []
    with Site() as site, site.browser() as browser:
        for role in args.roles:
            states = [s for s in STATES if role in s[1] and (not args.states or s[0] in args.states)]
            if not states:
                continue
            for lang, width, theme in passes(args):
                w = Walk(site, browser, role, lang, width, theme)
                for name, _, open_it in states:
                    where = {"state": name, "role": role or "nobody", "lang": lang, "width": width, "theme": theme}
                    w.problems.clear()
                    w.stays_open = name == "user-password"       # shown once, so only its button closes it
                    try:
                        open_it(w)
                        opened += 1
                        if args.shots:
                            shoot(w, out / f"{name}-{role or 'nobody'}-{width}-{lang}-{theme}")
                        got = check(w, keyboard=lang == args.langs[0] and theme == "light" and width != 768)
                        found += [f | where for f in got + w.problems]
                    except Exception as e:  # noqa: BLE001 - go on with the next one, and say so at the end
                        failed.append(where | {"check": "not opened", "what": str(e).split("Call log")[0].strip()[:200], "cls": ""})
                        try:
                            w.page.screenshot(path=str(out / f"FAILED-{name}-{role or 'nobody'}-{width}-{lang}.png"))
                        except Exception:  # noqa: BLE001 - a page that hangs: go on in a new window
                            w.close()
                            w = Walk(site, browser, role, lang, width, theme)
                        w.dirty = True
                    if name in RELOAD_AFTER:
                        w.dirty = True
                    elif not w.dirty:
                        close_all(w)
                w.close()
            if args.motion:
                w = Walk(site, browser, role, motion="reduce")
                for name, _, open_it in states:
                    try:
                        open_it(w)
                        found += [f | {"state": name, "role": role or "nobody", "lang": "en", "width": 390, "theme": "light"} for f in w.page.evaluate(MOVING)]
                    except Exception:  # noqa: BLE001 - reported above already
                        pass
                    w.dirty = True
                w.close()
            (out / "report.json").write_text(json.dumps(found + failed, ensure_ascii=False, indent=1), encoding="utf-8")     # so far
            print(f"{role or 'nobody'}: {len(states)} pages and dialogs", flush=True)
    return found + failed, opened


def close_all(w):
    for _ in range(3):
        if not w.page.locator("[role=dialog][data-slot], [role=menu]").count():
            return
        w.page.keyboard.press("Escape")
        w.page.wait_for_timeout(200)
    w.dirty = True


def shoot(w, path):
    """What fits on the screen, and the same page on a very tall one, so all of it is visible."""
    size = w.page.viewport_size
    w.page.screenshot(path=f"{path}.png")
    if w.page.locator("[role=menu]").count():
        return
    w.page.set_viewport_size({"width": size["width"], "height": 2600})
    w.page.wait_for_timeout(250)
    w.page.screenshot(path=f"{path}-tall.png")
    w.page.set_viewport_size(size)
    w.page.wait_for_timeout(150)


def report(found, opened, out):
    (Path(out) / "report.json").write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
    same = defaultdict(list)
    for f in found:
        same[f["check"], f["cls"] or f["what"]].append(f)
    for (name, _), fs in sorted(same.items(), key=lambda x: (x[0][0], -len(x[1]))):
        at = sorted({f"{f['state']}/{f['role']}" for f in fs})
        how = sorted({f"{f['width']} {f['lang']}{' dark' if f['theme'] == 'dark' else ''}" for f in fs})
        print(f"{name} x{len(fs)}: {fs[0]['what']}\n    {fs[0]['cls']}\n    in {', '.join(at[:5])}{' ...' if len(at) > 5 else ''} at {', '.join(how[:9])}")
    print(f"\n{opened} screens opened, {len(same)} different problems ({len(found)} in all). {Path(out) / 'report.json'}")


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    listed = lambda s: [x for x in s.split(",") if x]          # noqa: E731
    a.add_argument("--roles", type=lambda s: ["" if x == "nobody" else x for x in listed(s)], default=ROLES)
    a.add_argument("--langs", type=listed, default=["en", "lv", "ru"])
    a.add_argument("--widths", type=lambda s: [int(x) for x in listed(s)], default=[390, 768, 1280])
    a.add_argument("--themes", type=listed, default=["light", "dark"])
    a.add_argument("--states", type=listed, default=[])
    a.add_argument("--all-dark", action="store_true", help="dark in every language and width")
    a.add_argument("--motion", action="store_true", help="also with prefers-reduced-motion")
    a.add_argument("--quick", action="store_true", help="phone, English, light")
    a.add_argument("--shots", action="store_true")
    a.add_argument("--out", default=str(ROOT / ".tmp" / "browser"))
    args = a.parse_args(argv)
    if args.quick:
        args.langs, args.widths, args.themes = ["en"], [390], ["light"]
    if not list((ROOT / "docs" / "assets").glob("main-*.js")):
        sys.exit("build the frontend first: npm --prefix frontend run build")
    if not AXE.exists():
        print("axe-core isn't installed (npm --prefix frontend ci): names, labels, contrast and headings are NOT checked")
    found, opened = run(args)
    report(found, opened, args.out)
    return 1 if found or not opened else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
