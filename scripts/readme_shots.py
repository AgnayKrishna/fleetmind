"""Makes the pictures in README.md again: .github/readme/*.webp, from a throwaway database with made-up data.

    .venv/Scripts/python.exe scripts/readme_shots.py            about 3 minutes; build the frontend first
    ... --routes FILE    road routes the app saved earlier (default: backend/route_cache.json)
    ... --out FOLDER     somewhere else, to compare first

The server and the browser window are those of browser_check.py: no .env, no keys, always stopped at the end. The only
outside addresses are the page's font and the map's own tile server. No routing service is asked: routes come from the file
the app itself writes when it runs on this PC. A trip that isn't in it is a straight line, and that vehicle isn't chosen.

Look at every picture before you commit it.
"""
import argparse
import io
import json
import os
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser_check import ROOT, Site, Walk  # noqa: E402

TILES = "https://tiles.openfreemap.org/"
COMPANY = {"company_name": "Example Transport SIA", "company_address": "Example Street 1, Riga", "company_reg_no": "00000000000",
           "company_vat_no": "LV00000000000"}
CUSTOMER = "Example Timber SIA"
DRIVER = "LV-T01"                       # the vehicle of the demo driver account
# towns instead of the sample data's plants and terminals, so no real business is in a picture
TOWNS = {"RIGA_DEPOT": "Example Depot, Riga", "FREEPORT": "Riga port", "RIX_CARGO": "Riga airport", "SALASPILS": "Salaspils",
         "KEKAVA": "Kekava", "OLAINE": "Olaine", "MARUPE": "Marupe", "ADAZI": "Adazi", "JELGAVA": "Jelgava", "VALMIERA": "Valmiera",
         "LIEPAJA": "Liepaja", "VENTSPILS": "Ventspils"}


class ShotSite(Site):
    def __init__(self, routes):
        self.saved = json.loads(Path(routes).read_text(encoding="utf-8"))
        self.straight = set()           # ends of the trips that aren't in the file

    def __enter__(self):
        os.environ |= {"FLEETMIND_NO_DOTENV": "1", "AGENT_MODE": "rules"}
        sys.path.insert(0, str(ROOT))
        from backend import data
        for key, name in TOWNS.items():
            data.LOCATIONS[key] = (name, *data.LOCATIONS[key][1:])
        for i, (key, _, *rest) in enumerate(data.FUEL_STATIONS):
            data.FUEL_STATIONS[i] = (key, f"Example Fuel {key[1:]}", *rest)
        for i, (key, _, *rest) in enumerate(data.CHARGERS):
            data.CHARGERS[i] = (key, f"Example Charging {key[1:]}", *rest)
        return super().__enter__()

    def routes(self, a, b, alternatives):
        from backend import services
        if hit := self.saved.get(services._osrm_key(a, b, alternatives)):
            return [dict(r) for r in hit]
        self.straight.add((round(b[0], 3), round(b[1], 3)))
        return super().routes(a, b, alternatives)

    def _sample_data(self):
        from backend import auth
        demo = {u["username"]: u["password"] for u in auth.DEMO_USERS}
        for role in ("admin", "driver"):
            self.sign_in(role, role, demo[role])
        self.call("admin", "/api/settings", COMPANY)
        w = self.backend.world
        self.call("admin", "/api/control", {"action": "speed", "value": 5})
        self.order = self.give("RIGA_DEPOT", "SALASPILS", 9000, 140)         # a short one, delivered soon: the invoice
        self.wait(lambda: w.jobs[self.order]["status"] == "delivered", "the order for the invoice is delivered", 300)
        self.wait(lambda: self.on_the_way(w.vehicles[DRIVER]), "the driver is on the way with a load", 240)
        self.call("admin", "/api/event", {"type": "breakdown"})
        self.wait(lambda: any(a["state"] == "pending" and a["event"] == "breakdown" for a in w.approvals.values()), "a decision for a person", 30)
        self.call("admin", "/api/control", {"action": "pause"})
        self.call("admin", f"/api/vehicles/{DRIVER}/message", {"text": "Use gate 2, please."})

    def give(self, pickup, dropoff, weight, price):
        jid = self.call("admin", "/api/orders", {"pickup": pickup, "dropoff": dropoff, "weight": weight, "cargo": "timber", "priority": "urgent",
                                                 "price_eur": price, "customer": CUSTOMER})["job"]["id"]
        w = self.backend.world
        self.wait(lambda: w.jobs[jid]["vehicle"], f"a vehicle for {jid}", 60)
        return jid

    def on_the_way(self, v):
        """With a load, on a saved road route."""
        return v["status"] == "to_dropoff" and v["pos_km"] > 5 and v["route"] and tuple(round(x, 3) for x in v["route"][-1]) not in self.straight

    @staticmethod
    def wait(test, what, seconds):
        end = time.time() + seconds
        while not test():
            if time.time() > end:
                raise RuntimeError(f"not within {seconds} s: {what}")
            time.sleep(0.2)


class ShotWalk(Walk):
    """A window that may also load the map's tiles, and is twice as sharp."""

    def __init__(self, site, browser, role, width, height, theme="light"):
        super().__init__(site, browser, role, width=width, theme=theme, scale=2)
        self.page.set_viewport_size({"width": width, "height": height})
        self.ctx.add_init_script("if (location.protocol !== 'about:') localStorage.setItem('fmLite', 'off')")

    @staticmethod
    def _outside(route):
        return route.continue_() if route.request.url.startswith(TILES) else Walk._outside(route)

    def shoot(self, path, clip=None):
        from PIL import Image
        assert not self.problems, self.problems
        said = self.page.evaluate("[...document.querySelectorAll('[data-sonner-toast], [role=alert]')].map(e => e.innerText)")
        assert not said, f"a message is in the way: {said}"
        self.page.evaluate("document.activeElement?.blur()")
        image = Image.open(io.BytesIO(self.page.screenshot(clip=clip))).convert("RGB")
        image.thumbnail((2400, 2400), Image.LANCZOS)
        image.save(path, "WEBP", quality=82, method=6)
        print(f"{path.name}: {image.width} x {image.height}, {path.stat().st_size / 1000:.0f} kB", flush=True)

    def map_is_there(self):
        """All tiles loaded and drawn. Without them there is no picture."""
        got = []
        self.page.on("response", lambda r: got.append(r) if r.url.startswith(TILES) and ".pbf" in r.url and r.ok else None)
        self.go("map")
        self.page.wait_for_selector(".fm-veh", state="attached")
        end = time.time() + 60
        while time.time() < end and not got:
            self.page.wait_for_timeout(500)
        assert got, "the map's tile server didn't answer"
        self.page.wait_for_timeout(7000)


def a_vehicle(site):
    """One on a saved road route that fits in the picture: the longest."""
    world = site.backend.world
    with world.lock:
        found = [(v["route_km"] - v["pos_km"], v["id"]) for v in world.vehicles.values() if v["id"] != DRIVER and site.on_the_way(v)
                 and all(abs(lat - v["lat"]) < 0.2 and abs(lon - v["lon"]) < 0.7 for lat, lon in v["route"])]
    assert found, "no vehicle is on a saved road route that fits: try again, or run the app on this PC for a while first"
    return max(found)[1]


def run(args):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with ShotSite(args.routes) as site, site.browser() as browser:
        chosen = a_vehicle(site)
        print(f"{len(site.straight)} places reached in a straight line; chosen: {chosen}")
        for theme in ("light", "dark"):
            w = ShotWalk(site, browser, "admin", 2140, 1100, theme)
            w.map_is_there()
            w.press("map.activity")            # folded, or its last line is cut in half
            cut = w.page.evaluate("[...document.querySelectorAll(\"[class*=overflow-y-auto]\")].filter(e => e.clientHeight && e.scrollHeight > e.clientHeight + 2).length")
            assert not cut, "a panel has more in it than fits: run it again"
            w.shoot(out / f"dashboard-{theme}.webp")
            if theme == "light":
                w.page.fill("#cmd", chosen)
                w.page.keyboard.press("Enter")
                w.page.wait_for_timeout(2000)
                w.click(".maplibregl-ctrl-zoom-out")
                w.page.wait_for_timeout(7000)
                w.shoot(out / "map.webp", {"x": 390, "y": 110, "width": 1390, "height": 990})       # between the two panels
            w.close()

        w = ShotWalk(site, browser, "driver", 390, 844)
        w.go(file="driver.html")
        w.page.wait_for_selector("article")
        w.settle(1500)
        w.shoot(out / "driver.webp")
        w.close()

        number = site.call("admin", "/api/invoices", {"order_id": site.order})["invoice"]["number"]
        w = ShotWalk(site, browser, "admin", 820, 620)
        w.go("reports")
        html = w.page.evaluate("async n => (await fetch(`/api/invoices/${n}.html`, { headers: { Authorization: 'Bearer ' + sessionStorage.getItem('fmToken') } })).text()", number)
        w.page.set_content(html)            # the printable page, as the Print button opens it
        w.page.wait_for_timeout(300)
        height = w.page.evaluate("Math.ceil(document.body.getBoundingClientRect().height)")
        w.page.set_viewport_size({"width": 820, "height": height})
        w.shoot(out / "invoice.webp")
        w.close()


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--routes", default=str(ROOT / "backend" / "route_cache.json"))
    a.add_argument("--out", default=str(ROOT / ".github" / "readme"))
    args = a.parse_args(argv)
    if not list((ROOT / "docs" / "assets").glob("main-*.js")):
        sys.exit("build the frontend first: npm --prefix frontend run build")
    if not Path(args.routes).is_file():
        sys.exit(f"no saved road routes in {args.routes}: run the app on this PC for a while first, or use --routes")
    try:
        run(args)
    except Exception:  # noqa: BLE001 - the app's own error log would leave out what went wrong
        traceback.print_exc()
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
