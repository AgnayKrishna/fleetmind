"""A brand new company from its first minute to a PDF invoice, clicked through in a real browser (headless Chromium) by the
super admin, the company admin, a dispatcher, a driver and a guest.

    .venv/Scripts/python.exe scripts/walkthrough.py            about 3 minutes; build the frontend first
    ... --shots      also a screenshot after every step
    ... --lang lv    the same story in Latvian (or ru)

Every step goes through the real screens. Only the GPS positions come from outside, as the signed messages of a tracker
gateway. After each step the script writes down what the app said (toasts, red texts), console errors and failed requests. Exit code 1 = a
step didn't work or something was found. FOLDER/walk.json (default: .tmp/walkthrough, ignored by git) has all of it, with
the text of every screen, to read what a person reads.

The server, the browser window and the rules (throwaway database, nothing leaves this PC) are those of browser_check.py.
"""
import argparse
import json
import os
import re
import secrets
import sys
import time
import zlib
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_check import NEW_PASSWORD, ROOT, Site, Walk  # noqa: E402

COMPANY = "Ziemeļu Kravas SIA"
CUSTOMER = "Ķekavas Būvnieks SIA"
VEHICLE, SECOND = "ZK-1001", "ZK-1002"
YARD, PICKUP, DROPOFF = (56.95, 24.11), (56.9712, 24.1604), (56.8155, 24.6142)     # Riga, Riga, Ogre
AWAY = {"en": ("Baltic Wood, Ogre", "Yard in Riga"), "lv": ("Baltic Wood, Ogre", "Noliktava Rīgā"), "ru": ("Baltic Wood, Огре", "База в Риге")}


class NewSite(Site):
    """The app without the made-up companies: only what the server itself starts with."""

    def _sample_data(self):
        self.gateway = os.environ["TRACKER_GATEWAY_SECRET"] = secrets.token_urlsafe(48)

    def gps(self, imei, at, speed=0):
        """One signed reading, as the Teltonika gateway sends it."""
        from urllib.request import Request, urlopen

        from backend.trackers import inbox
        from backend.trackers.base import Reading
        body = inbox.pack(imei, [Reading(imei, datetime.now(UTC), *at, speed_kmh=speed, heading=90, ignition=speed > 0)])
        with urlopen(Request(self.url + "api/trackers/gateway", data=body, headers=inbox.headers(self.gateway, body, time.time())), timeout=30) as r:
            assert r.status == 200


def pdf_text(data):
    """The words in a PDF made by fpdf2: its fonts number their letters, and carry a list of which number is which letter."""
    parts = {}
    for n, body in re.findall(rb"(?s)(\d+) 0 obj\s(.*?)\sendobj", data):
        m = re.search(rb"(?s)stream\r?\n(.*?)\r?\nendstream", body)
        raw = m and m.group(1)
        if raw and b"FlateDecode" in body:
            raw = zlib.decompress(raw)
        parts[int(n)] = body, raw
    letters = {}
    for n, (body, _) in parts.items():
        if m := re.search(rb"/ToUnicode (\d+) 0 R", body):
            cmap = parts[int(m.group(1))][1]
            letters[n] = {int(a, 16): bytes.fromhex(b.decode()).decode("utf-16-be")
                          for a, b in re.findall(rb"<([0-9A-Fa-f]+)> <([0-9A-Fa-f]+)>\n", cmap) if len(b) >= 4}
    fonts = {name: letters.get(int(n), {}) for body, _ in parts.values() for name, n in re.findall(rb"/(F\d+) (\d+) 0 R", body)}
    out, now = [], {}
    escapes = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}
    for _, raw in parts.values():
        if not raw or b" Tf" not in raw:
            continue
        for font, text in re.findall(rb"(?s)/(F\d+) [\d.]+ Tf|\(((?:\\.|[^\\()])*)\) ?Tj", raw):
            if font:
                now = fonts.get(font, {})
                continue
            b = re.sub(rb"(?s)\\(.)", lambda m: escapes.get(m.group(1), m.group(1)), text)
            out.append("".join(now.get(int.from_bytes(b[i:i + 2], "big"), "?") for i in range(0, len(b), 2)))
    return "\n".join(out)


class Story:
    def __init__(self, site, browser, args):
        self.site, self.browser, self.args, self.out = site, browser, args, Path(args.out)
        self.steps, self.windows, self.passwords, self.know = [], {}, {}, {}

    # ---------------- windows ----------------
    def window(self, who, width=1280, file=""):
        """A new window at the sign-in page. Its errors count from the start, but nobody is signed in yet (role "")."""
        w = self.windows[who] = Walk(self.site, self.browser, "", self.args.lang, width)
        w.page.set_default_timeout(15000)         # a small PC with other work is slow the first time
        w.go(file=file)
        return w

    def sign_in(self, who, username, password):
        w = self.windows[who]
        self.fill(w.page, w, "shell.username", username)
        self.fill(w.page, w, "shell.password", password)
        w.press("shell.signIn")
        w.role = who                              # from now on a 401 is a problem

    def own_password(self, who):
        w, given = self.windows[who], self.passwords[who]
        self.fill(w.page, w, "password.temporary", given)
        self.fill(w.page, w, "password.next", NEW_PASSWORD)
        self.fill(w.page, w, "password.repeat", NEW_PASSWORD)
        w.press("password.save")

    def close(self, who):
        self.windows.pop(who).close()

    # ---------------- on a page ----------------
    @staticmethod
    def field(where, w, key, nth=0):
        controls = where.locator("input, select, textarea")      # not a map whose name starts the same way
        return where.get_by_label(w.text(key)).and_(controls).nth(nth)

    def fill(self, where, w, key, value, nth=0):
        self.field(where, w, key, nth).fill(value)

    def pick(self, where, w, key, label, nth=0):
        self.field(where, w, key, nth).select_option(label=label)

    @staticmethod
    def see(w, text, where=None, timeout=8000):
        """This text (or pattern) is on the screen."""
        (where or w.page).get_by_text(text).first.wait_for(timeout=timeout)

    def click_map(self, w, dialog):
        """The place is clicked, not typed: both numbers must fill themselves."""
        dialog.locator("canvas.maplibregl-canvas").wait_for()
        w.page.wait_for_timeout(600)
        dialog.locator("canvas.maplibregl-canvas").click(position={"x": 200, "y": 90})
        got = [self.field(dialog, w, f"setup.{k}").input_value() for k in ("lat", "lon")]
        assert all(got), f"a click on the map filled in {got}"

    def temporary(self, who, w):
        self.passwords[who] = w.dialog().locator("dd.font-mono").inner_text()
        w.press("common.done", within=w.dialog())

    def state(self, w):
        """What this person's own page last got from the server (their sign-in, no extra rights)."""
        return w.page.evaluate("async () => (await fetch('/api/state', { headers: { Authorization: 'Bearer ' + sessionStorage.getItem('fmToken') } })).json()")

    def until(self, w, test, what, seconds=20):
        end = time.time() + seconds
        while not (got := test(self.state(w))):
            if time.time() > end:
                raise AssertionError(f"not within {seconds} s: {what}")
            w.page.wait_for_timeout(500)
        return got

    # ---------------- one step ----------------
    def step(self, who, name, do):
        w = self.windows.get(who)
        if w:
            w.problems.clear()
        s = {"who": who, "step": name, "ok": True}
        try:
            do()
        except Exception as e:  # noqa: BLE001 - written down; the next steps still show what works without it
            s |= {"ok": False, "error": type(e).__name__ + ": " + re.sub(r"\s+", " ", str(e))[:600]}
        w = self.windows.get(who)
        if w:
            s["said"] = w.page.evaluate("[...document.querySelectorAll('[data-sonner-toast], [role=alert]')].map(e => e.innerText.trim()).filter(Boolean)")
            s["problems"] = [p["what"] for p in w.problems]
            s["screen"] = w.page.evaluate("[...document.querySelectorAll('[role=dialog][data-slot], main, #root > div')].at(-1)?.innerText ?? ''")[:6000]
            if self.args.shots or not s["ok"]:
                w.page.screenshot(path=str(self.out / f"{len(self.steps) + 1:02d}-{who}{'' if s['ok'] else '-FAILED'}.png"))
        self.steps.append(s)
        print(f"{'ok  ' if s['ok'] else 'FAIL'} {len(self.steps):2} {who}: {name}" + "".join(
            f"\n        {k}: {x}" for k, v in (("error", [s.get("error")]), ("said", s.get("said", [])), ("problem", s.get("problems", []))) for x in v if x), flush=True)
        if self.args.stop and not s["ok"]:
            raise SystemExit("stopped at the first step that failed")


# ==================== the story ====================
def super_admin_starts(s):
    from backend import auth
    demo = {u["username"]: u["password"] for u in auth.DEMO_USERS}
    w = s.window("super")

    def sign_in():
        s.sign_in("super", "super", demo["super"])
        w.press("shell.nav.companies")
        s.see(w, w.text("platform.onServer"))

    def company():
        w.press("platform.newCompany")
        s.fill(w.dialog(), w, "platform.companyName", COMPANY)
        w.press("platform.create", within=w.dialog())
        s.see(w, w.text("platform.firstAdminOf"), w.dialog())

    def admin():
        s.fill(w.dialog(), w, "platform.name", "Anna Liepa")
        s.fill(w.dialog(), w, "platform.username", "anna.liepa")
        w.press("platform.createAdmin", within=w.dialog())
        s.temporary("admin", w)
        s.see(w, COMPANY)
    s.step("super", "signs in and opens Companies", sign_in)
    s.step("super", "creates a live company", company)
    s.step("super", "makes its first admin and gets the temporary password", admin)


def admin_sets_up(s):
    w = s.window("admin")

    def first():
        s.sign_in("admin", "anna.liepa", s.passwords["admin"])
        s.see(w, w.text("password.forcedTitle"))
        s.own_password("admin")
        s.see(w, w.text("setup.title"))

    def details():
        s.fill(w.page, w, "settings.companyName", COMPANY)
        s.fill(w.page, w, "settings.regNo", "40003012345")
        s.fill(w.page, w, "settings.address", "Brīvības iela 1, Rīga")
        s.fill(w.page, w, "settings.vatNo", "LV40003012345")
        w.press("setup.saveNext")
        s.see(w, w.text("setup.noDepots"))

    def depot():
        w.press("setup.addDepot")
        s.fill(w.dialog(), w, "setup.depotName", AWAY[w.lang][1])
        s.click_map(w, w.dialog())
        for k, v in zip(("lat", "lon"), YARD, strict=True):
            s.fill(w.dialog(), w, f"setup.{k}", str(v))
        w.press("setup.add", within=w.dialog())
        s.see(w, "56.95, 24.11")
        w.press("setup.addDepot")                 # the second vehicle lives far away, so the first one gets the orders
        for k, v in (("depotName", "Valmiera"), ("lat", "57.54"), ("lon", "25.42")):
            s.fill(w.dialog(), w, f"setup.{k}", v)
        w.press("setup.add", within=w.dialog())
        s.see(w, "57.54, 25.42")
        w.press("setup.next")

    def vehicle():
        w.press("setup.addVehicle")
        s.fill(w.dialog(), w, "setup.plate", VEHICLE)
        w.press("setup.add", within=w.dialog())
        s.see(w, VEHICLE, w.page.locator("main li"))

    def file():
        w.press("setup.fromFile")
        csv = f"id,type,home depot,driver,capacity kg\n{SECOND},diesel truck,Valmiera,Pēteris Kalns,18000\n"
        w.dialog().locator("input[type=file]").set_input_files({"name": "fleet.csv", "mimeType": "text/csv", "buffer": csv.encode()})
        w.settle(500)
        w.dialog().locator("div.justify-end button").last.click()          # "Save 1 vehicle"
        s.see(w, SECOND, w.page.locator("main li"))
        w.press("setup.next")

    def driver():
        w.press("setup.addDriver")
        s.fill(w.dialog(), w, "setup.driverName", "Jānis Ozols")
        s.fill(w.dialog(), w, "setup.phone", "+371 20000000")
        s.fill(w.dialog(), w, "setup.licence", "CE")
        w.press("setup.add", within=w.dialog())
        s.see(w, "Jānis Ozols", w.page.locator("main li"))
        w.press("setup.next")

    def user(who, name, username, role):
        def run():
            w.press("settings.user.add")
            d = w.dialog()
            s.fill(d, w, "settings.user.name", name)
            s.fill(d, w, "settings.user.username", username)
            s.pick(d, w, "settings.user.role", s.site.texts[w.lang][f"common.role.{role}"])
            if role == "driver":
                s.pick(d, w, "settings.user.vehicle", VEHICLE)
            else:
                w.press("settings.user.assignAll", within=d)
            w.press("settings.user.addNow", within=d)
            s.temporary(who, w)
            s.see(w, username)
        return run

    def tracker():
        w.press("setup.next")
        from load_test import imei
        s.know["imei"] = imei(77)
        s.fill(w.page, w, "settings.tracker.imei", s.know["imei"])
        s.field(w.page, w, "settings.tracker.vehicle").select_option(VEHICLE)
        w.press("settings.tracker.add")
        s.see(w, s.know["imei"])

    def finish():
        w.page.locator("nav ol button").last.click()
        w.settle()
        s.see(w, w.text("setup.readyTitle"))
        w.press("setup.finish")
        s.see(w, w.text("map.needsYou"))
    s.step("admin", "signs in, chooses an own password and lands in the setup", first)
    s.step("admin", "types the company details", details)
    s.step("admin", "adds a depot on the map", depot)
    s.step("admin", "adds a vehicle", vehicle)
    s.step("admin", "imports a second vehicle from a file", file)
    s.step("admin", "adds a driver", driver)
    s.step("admin", "adds a dispatcher with trucks", user("dispatcher", "Mārtiņš Krūmiņš", "martins", "employee"))
    s.step("admin", "adds a driver account", user("driver", "Jānis Ozols", "janis", "driver"))
    s.step("admin", "puts a tracker in the vehicle", tracker)
    s.step("admin", "finishes and sees the map", finish)

    def on_the_map():
        s.site.gps(s.know["imei"], YARD)
        s.until(w, lambda x: next(v for v in x["vehicles"] if v["id"] == VEHICLE)["lat"], "the vehicle has a position")
        w.settle(1800)
        assert w.page.locator(".fm-veh").count() == 1, f"{w.page.locator('.fm-veh').count()} vehicles on the map"
    s.step("admin", "sees the vehicle on the map after its tracker reports", on_the_map)


def new_order(s, w, customer, deadline=""):
    """In the open New order dialog: both addresses are made there, by hand."""
    for key, at, name in (("orders.pickup", PICKUP, CUSTOMER), ("orders.dropoff", DROPOFF, AWAY[w.lang][0])):
        form = w.dialog()
        if any(name == x for x in s.field(form, w, key).locator("option").all_inner_texts()):
            s.pick(form, w, key, name)
            continue
        w.press("orders.address.add", within=form)
        d = w.dialog()
        s.fill(d, w, "orders.address.name", name)
        s.click_map(w, d)
        for k, v in zip(("lat", "lon"), at, strict=True):
            s.fill(d, w, f"setup.{k}", str(v))
        w.press("orders.address.save", within=d)
        w.page.wait_for_function("document.querySelectorAll('[role=dialog][data-slot]').length === 1")
        chosen = s.field(w.dialog(), w, key).evaluate("e => e.selectedOptions[0]?.text")
        assert chosen == name, f"{key} is {chosen!r} after saving the address"
    d = w.dialog()
    s.fill(d, w, "orders.weightKg", "5000")
    s.fill(d, w, "orders.cargoOptional", "12 pallets of timber")
    s.fill(d, w, "orders.customerOptional", customer)
    s.fill(d, w, "orders.deadlineHm", deadline)
    before = {j["id"] for j in s.state(w)["jobs"]}
    w.press("orders.create", within=d)
    return s.until(w, lambda x: next((j["id"] for j in x["jobs"] if j["id"] not in before), None), "the new order")


def dispatcher_plans(s):
    w = s.window("dispatcher")

    def first():
        s.sign_in("dispatcher", "martins", s.passwords["dispatcher"])
        s.own_password("dispatcher")
        s.see(w, w.text("activity.myTrucks"))
        s.see(w, VEHICLE)

    def order():
        w.press("shell.nav.orders")
        w.press("shell.newOrder")
        soon = (datetime.now(UTC) + timedelta(hours=6)).astimezone(ZoneInfo("Europe/Riga"))
        s.know["order"] = new_order(s, w, CUSTOMER, soon.strftime("%H:%M"))
        s.see(w, s.know["order"])
        assert "€" not in w.page.locator("main").inner_text(), "a dispatcher sees a price"

    def assigned():
        def got(x):
            return next((j for j in x["jobs"] if j["id"] == s.know["order"] and j["vehicle"]), None)
        try:
            j = s.until(w, got, "a vehicle", 8)
        except AssertionError:                    # the rules left it to the dispatcher
            w.press("orders.assignTo")
            j = s.until(w, got, "a vehicle after Assign")
        s.know["vehicle"] = j["vehicle"]
        w.settle(5200)
        s.see(w, j["vehicle"])
        assert j["vehicle"] == VEHICLE, f"the order went to {j['vehicle']}, which has no driver account"

    def message():
        w.press("shell.nav.shift")
        w.page.get_by_role("button", name=re.compile(re.escape(f"({VEHICLE})"))).click()
        w.dialog().locator("textarea").fill("Use gate 4, please.")
        w.dialog().locator("button[type=submit]").click()
        s.see(w, "Use gate 4", w.page.locator("main"))
    s.step("dispatcher", "signs in and sees My shift", first)
    s.step("dispatcher", "makes an order with two new customer addresses", order)
    s.step("dispatcher", "gets a vehicle for it", assigned)
    s.step("dispatcher", "writes to the driver", message)


def driver_button(s, w, key):
    """The amber button of the driver page. Its texts are in src/driver/i18n.ts."""
    b = w.page.get_by_role("button", name=re.compile("^" + re.escape(DRIVER[w.lang][key])))
    b.click()
    w.settle(700)


DRIVER = {
    "en": {"arrived": "I've arrived", "loaded": "Loaded, leave now", "handOver": "Hand over the load", "delivered": "Delivered", "report": "Report a problem", "send": "Send"},
    "lv": {"arrived": "Esmu ieradies", "loaded": "Iekrauts, braucu", "handOver": "Nodot kravu", "delivered": "Piegādāts", "report": "Ziņot par problēmu", "send": "Sūtīt"},
    "ru": {"arrived": "Я на месте", "loaded": "Загружено, еду", "handOver": "Сдать груз", "delivered": "Доставлено", "report": "Сообщить о проблеме", "send": "Отправить"},
}


def driver_drives(s):
    w = s.window("driver", 390, "driver.html")

    def first():
        s.sign_in("driver", "janis", s.passwords["driver"])
        s.own_password("driver")
        w.page.wait_for_selector("article")
        s.see(w, s.know["order"])
        s.see(w, "Use gate 4")
        assert "(+" not in w.page.locator("main").inner_text(), "days until the weekly rest, counted from a real date"

    def pickup():
        s.site.gps(s.know["imei"], PICKUP)
        driver_button(s, w, "arrived")
        driver_button(s, w, "loaded")
        w.page.get_by_role("button", name=DRIVER[w.lang]["arrived"]).wait_for()

    def deliver():
        s.site.gps(s.know["imei"], DROPOFF)
        driver_button(s, w, "arrived")
        driver_button(s, w, "handOver")
        w.page.locator("input[type=file]").set_input_files({"name": "p.jpg", "mimeType": "image/jpeg", "buffer": w.page.screenshot(type="jpeg", quality=30)})
        w.page.locator("figcaption.bg-good-tint").wait_for()
        w.page.locator("input[autocomplete=name]").fill("Ilze Zariņa")
        box = w.page.locator("canvas").bounding_box()
        w.page.mouse.move(box["x"] + 20, box["y"] + 40)
        w.page.mouse.down()
        w.page.mouse.move(box["x"] + 120, box["y"] + 90, steps=4)
        w.page.mouse.up()
        driver_button(s, w, "delivered")
        s.see(w, re.compile(".*"), w.page.locator("article h2"))
    s.step("driver", "signs in on the phone and sees the job and the message", first)
    s.step("driver", "arrives at the pickup and loads", pickup)
    s.step("driver", "arrives, takes a photo, gets a signature and delivers", deliver)


def a_truck_breaks_down(s):
    w, d, a = s.windows["dispatcher"], s.windows["driver"], s.windows["admin"]

    def order():
        w.press("shell.nav.orders")
        w.press("shell.newOrder")
        s.know["second"] = new_order(s, w, "Otrais Klients SIA")
        got = lambda x: next((j["vehicle"] for j in x["jobs"] if j["id"] == s.know["second"]), None)      # noqa: E731
        try:
            v = s.until(w, got, "a vehicle", 8)
        except AssertionError:
            w.press("orders.assignTo")
            v = s.until(w, got, "a vehicle after Assign")
        assert v == VEHICLE, f"the second order went to {v}"

    def problem():
        d.page.get_by_role("button", name=DRIVER[d.lang]["arrived"]).wait_for()
        driver_button(s, d, "arrived")
        driver_button(s, d, "loaded")
        driver_button(s, d, "report")
        d.page.locator("form textarea").fill("Smoke from the engine")
        driver_button(s, d, "send")
        d.page.wait_for_timeout(3500)

    def office():
        w.press("shell.nav.shift")
        s.see(w, "Smoke from the engine")
        s.until(w, lambda x: x["approvals"], "a decision for a person")
        w.settle(2000)

    def decide():
        who = a if not s.state(w)["approvals"][0]["can_decide"] else w
        s.know["decided_by"] = "admin" if who is a else "dispatcher"
        who.press("shell.nav.map")
        who.press("map.review")
        s.know["options"] = who.dialog().inner_text()
        who.press("shell.approve", within=who.dialog())
        s.until(a, lambda x: not x["approvals"], "the decision is taken")

    def back():
        w.press("shell.nav.fleet")
        w.page.locator("main").get_by_text(VEHICLE, exact=True).first.click()
        w.settle(800)
        w.press("map.backInUse")
        s.until(w, lambda x: next(v for v in x["vehicles"] if v["id"] == VEHICLE)["status"] != "broken", "the vehicle works again")
    s.step("dispatcher", "makes a second order for a saved address", order)
    s.step("driver", "loads it and reports a problem", problem)
    s.step("dispatcher", "sees the report and the decision", office)
    decider = "dispatcher" if s.state(w)["approvals"][0]["can_decide"] else "admin"
    s.step(decider, "decides about the broken down truck", decide)
    s.step("dispatcher", "presses Back in use", back)


def admin_invoices(s):
    w = s.windows["admin"]

    def invoice():
        w.press("shell.nav.reports")
        row = w.page.locator("li").filter(has=w.page.get_by_text(s.know["order"], exact=True))
        s.see(w, CUSTOMER, row)
        w.press("orders.makeInvoice", within=row)
        with w.page.expect_download() as got:
            w.press("orders.downloadAsPdf")
        data = Path(got.value.path()).read_bytes()
        (s.out / "invoice.pdf").write_bytes(data)
        assert data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF"), "not a PDF"
        assert re.fullmatch(rf"invoice-FM-{date.today().year}-0001\.pdf", got.value.suggested_filename), got.value.suggested_filename
        text = s.know["pdf"] = pdf_text(data)
        x = w.page.evaluate("async () => (await fetch('/api/invoices', { headers: { Authorization: 'Bearer ' + sessionStorage.getItem('fmToken') } })).json()")["invoices"][0]
        money = lambda v: f"{v:,.2f} EUR".replace(",", " ")      # noqa: E731
        assert x["net"] > 0 and round(x["net"] * 0.21, 2) == x["vat"] and round(x["net"] + x["vat"], 2) == x["total"], x
        for needle in (f"FM-{date.today().year}-0001", CUSTOMER, COMPANY, "LV40003012345", "40003012345", "21%", money(x["net"]), money(x["vat"]),
                       money(x["total"]), s.know["order"]):
            assert re.sub(r"\s", "", needle) in re.sub(r"\s", "", text), f"{needle!r} isn't in the PDF: {text!r}"

    def printed():
        with w.ctx.expect_page() as got:
            w.press("orders.printInvoice")
        got.value.wait_for_load_state()
        text = got.value.locator("body").inner_text()
        got.value.close()
        assert CUSTOMER in text and "21%" in text, text[:300]

    def quote():
        w.press("shell.nav.orders")
        w.press("orders.quote")
        s.pick(w.dialog(), w, "orders.dropoff", AWAY[w.lang][0])
        w.dialog().locator("section span.font-extrabold").first.wait_for()
        assert "€" in w.dialog().inner_text()
        w.page.keyboard.press("Escape")
    s.step("admin", "makes the invoice and downloads a real PDF", invoice)
    s.step("admin", "prints the invoice", printed)
    s.step("admin", "gets a quote", quote)


def admin_looks_after(s):
    w = s.windows["admin"]

    def fuel():
        w.press("shell.nav.fuel")
        w.press("fuel.importButton")
        day = date.today() - timedelta(days=2)
        csv = f"date,plate,litres,amount,currency,product,odometer,station\n{day} 10:00,{VEHICLE},300,451.23,EUR,Diesel,100000,Circle K\n{day} 11:00,XX-9999,30,45,EUR,Diesel,1,\n"
        w.dialog().locator("input[type=file]").set_input_files({"name": "cards.csv", "mimeType": "text/csv", "buffer": csv.encode()})
        w.settle(600)
        s.know["fuel"] = w.dialog().inner_text()
        w.dialog().locator("div.justify-end button").last.click()          # "Save 1 row, leave out 1"
        w.settle()
        w.press("fuel.tab.purchases", role="tab" if w.page.get_by_role("tab", name=w.text("fuel.tab.purchases")).count() else "button")
        s.see(w, "Circle K")

    def report():
        w.press("shell.nav.reports")
        s.see(w, w.text("reports.savings"))
        unknown = w.page.locator("main").inner_text().count(s.site.texts[w.lang]["map.notKnown"])
        assert unknown >= 5, f"only {unknown} of fuel, saved, per km, profit and CO2 say that a live company's costs aren't known"
        with w.page.expect_download() as got:
            w.press("reports.exportCsv")
        assert COMPANY in Path(got.value.path()).read_text(encoding="utf-8-sig"), "the company isn't in the CSV"

    def activity():
        w.press("shell.nav.activity")
        s.see(w, w.text("activity.title"))

    def settings():
        w.press("shell.nav.settings")
        s.see(w, w.text("settings.title"))
        limit = s.field(w.page, w, "settings.limit")
        limit.fill("250")
        w.press("settings.savePricing")
        w.settle(500)
        assert limit.input_value() == "250"
        w.page.locator("main li").filter(has_text="Jānis Ozols").first.wait_for()

    def reset():
        w.press("settings.user.resetOf", nth=0)
        w.press("settings.user.reset", within=w.dialog())
        s.temporary("again", w)
    s.step("admin", "imports a fuel card file", fuel)
    s.step("admin", "exports the savings report", report)
    s.step("admin", "opens AI activity", activity)
    s.step("admin", "changes the approval limit in Settings", settings)
    s.step("admin", "resets a password", reset)


def super_admin_looks(s):
    w = s.windows["super"]

    def status():
        w.go("overview")
        w.go("companies")
        w.settle(1500)

    def look():
        w.page.locator("li").filter(has=w.page.get_by_text(COMPANY)).get_by_role("button", name=w.text("platform.viewOf")).click()
        w.page.wait_for_load_state()
        w.settle(1500)
        w.press("shell.nav.orders")
        s.see(w, s.know["order"])
        text = w.page.locator("main").inner_text()
        assert "€" not in text, "the super admin sees a price"
        assert not w.page.get_by_role("button", name=w.text("shell.newOrder")).count(), "the super admin can make an order"
    s.step("super", "reads the status page", status)
    s.step("super", "looks into the company, without prices or buttons", look)


def guest_looks(s):
    w = s.window("guest")

    def look():
        w.press("shell.asGuest")
        w.role = "guest"
        for page in ("map", "fleet", "orders", "fuel", "activity", "reports"):
            if w.page.get_by_role("button", name=w.text(f"shell.nav.{page}")).count():
                w.press(f"shell.nav.{page}")
                w.settle(500)
                text = w.page.locator("body").inner_text()
                assert "€" not in text, f"a guest sees a price on {page}"
        for key in ("shell.newOrder", "orders.assignTo", "common.undo", "fuel.importButton", "orders.quote", "map.message"):
            assert not w.page.get_by_role("button", name=w.text(key), disabled=False).count(), f"a guest has the button {key}"

    def refused():
        got = w.page.evaluate("""async () => { const h = { Authorization: 'Bearer ' + sessionStorage.getItem('fmToken'), 'Content-Type': 'application/json' }
          return Promise.all(['/api/orders', '/api/settings', '/api/users', '/api/control'].map(async p => (await fetch(p, { method: 'POST', headers: h, body: '{}' })).status)) }""")
        w.problems.clear()                       # these four refusals are the test
        assert got == [403] * 4, got
    s.step("guest", "looks at every page", look)
    s.step("guest", "is refused by the server", refused)


CHAPTERS = (super_admin_starts, admin_sets_up, dispatcher_plans, driver_drives, a_truck_breaks_down, admin_invoices, admin_looks_after, super_admin_looks,
            guest_looks)


def run(args):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with NewSite() as site, site.browser() as browser:
        s = Story(site, browser, args)
        for chapter in CHAPTERS:
            try:
                chapter(s)
            except Exception as e:  # noqa: BLE001 - e.g. a window that never opened because an earlier chapter failed
                s.steps.append({"who": "", "step": chapter.__name__, "ok": False, "error": repr(e)[:300]})
                print(f"FAIL {chapter.__name__}: {e!r}"[:300], flush=True)
        for w in s.windows.values():
            w.close()
        (out / "walk.json").write_text(json.dumps({"steps": s.steps, "know": s.know}, ensure_ascii=False, indent=1), encoding="utf-8")
    failed, found = [x for x in s.steps if not x["ok"]], sum(len(x.get("problems", [])) for x in s.steps)
    print(f"\n{len(s.steps)} steps, {len(failed)} failed, {found} errors in the browser. {out / 'walk.json'}")
    return 1 if failed or found else 0


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--lang", choices=("en", "lv", "ru"), default="en")
    a.add_argument("--shots", action="store_true")
    a.add_argument("--stop", action="store_true", help="stop at the first step that fails")
    a.add_argument("--out", default=str(ROOT / ".tmp" / "walkthrough"))
    args = a.parse_args(argv)
    if not list((ROOT / "docs" / "assets").glob("main-*.js")):
        sys.exit("build the frontend first: npm --prefix frontend run build")
    return run(args)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
