"""Load test: the real app under a realistic day's work, on a throwaway database. Give it 5 minutes more than --minutes.

    python scripts/load_test.py --minutes 10

It starts uvicorn in a child process on a free localhost port, makes companies through the API (all live with GPS, the last
one a simulation) and then plays, per company:
  3 dashboards       /api/state every 1.5 s, as useFleet.ts does (the app has no WebSocket: this poll is its live feed); one
                     has the orders board open (every 5 s), one the AI activity page (every 15 and 20 s)
  20 driver phones   /api/driver/me every 3 s, and the buttons Arrived, Loaded, Delivered now and then
  every vehicle      a signed GPS reading about every 30 s, along the route the app gave it
  the office         new orders, assigning by hand, approvals, messages, savings report, invoices with PDF

Nothing leaves this PC: a local stand-in answers for the map and weather services, and the child refuses every other address.
The child gets a clean environment, so no .env, key or real database can reach it. It stops when this script stops, also when
that is killed: it watches a pipe to it.
Exit code 0: no failed request, no error in the server log, and the test itself did not fail. Speed and memory are for you to judge.
"""
import argparse
import asyncio
import base64
import json
import math
import os
import random
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / ".tmp" / "load"                 # not in git
KEEP_ENV = ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "HOME", "USERPROFILE", "LANG", "LC_ALL", "TZ")
TYPES = ["truck_diesel"] * 5 + ["van_diesel"] * 3 + ["truck_ev", "van_ev"]       # about the mix of the sample fleet
GPS_S, STATE_S, BOARD_S, DRIVER_S = 30, 1.5, 5, 3
GPS_KMH = 70
TICK_S = 0.5             # the pause in sim.World.run_forever


# ==================== the child: the real app, with the outside world replaced ====================
def serve(port, fake, probe):
    """The app as in production, plus three things: map and weather addresses point to the stand-in, other addresses are
    refused, and how long each tick and each save takes is written to a file."""
    real_connect = socket.socket.connect

    def connect(sock, address):
        if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1", "localhost"):
            raise OSError("load test: no outside connections")
        return real_connect(sock, address)
    socket.socket.connect = connect
    real_lookup = socket.getaddrinfo

    def lookup(host, *args, **kw):               # not even the name of an outside service is looked up
        if host not in (None, "127.0.0.1", "::1", "localhost", b"127.0.0.1", b"localhost"):
            raise socket.gaierror("load test: no outside connections")
        return real_lookup(host, *args, **kw)
    socket.getaddrinfo = lookup

    import uvicorn

    from backend import db, services, sim
    services.TOMTOM_URL = fake + "/route/{a}:{b}/json"
    services.METEO_URL = fake + "/weather"
    services.HERE_URL = services.OSRM_URL = fake + "/none"

    out = open(probe, "a", encoding="utf-8", buffering=1)

    def timed(cls, name, kind, who):
        inner = getattr(cls, name)

        def outer(self, *args, **kw):
            began = time.perf_counter()
            try:
                return inner(self, *args, **kw)
            finally:
                if not getattr(self, "projection", False):         # a what-if copy of a company is not its clock
                    out.write(json.dumps([kind, time.time(), who(self), (time.perf_counter() - began) * 1000, id(self)]) + "\n")
        setattr(cls, name, outer)
    timed(sim.World, "tick", "tick", lambda w: w.mode)
    timed(db.Store, "_sync", "save", lambda s: s.company)

    server = uvicorn.Server(uvicorn.Config("backend.app:app", host="127.0.0.1", port=port))

    def watch():
        sys.stdin.buffer.read()                 # ends when the parent closes the pipe, or is gone
        server.should_exit = True
    threading.Thread(target=watch, daemon=True).start()
    if os.getenv("LOAD_PROFILE"):
        threading.Thread(target=sample_stacks, args=(os.environ["LOAD_PROFILE"],), daemon=True).start()
    if os.getenv("LOAD_MEMORY"):
        threading.Thread(target=sample_memory, args=(os.environ["LOAD_MEMORY"],), daemon=True).start()
    out.write(json.dumps(["pid", time.time(), "", os.getpid()]) + "\n")
    server.run()


def sample_stacks(path):
    """A small sampling profiler: which functions of ours are on a thread's stack, waiting ones included."""
    seen, own, rounds, me = defaultdict(int), defaultdict(int), 0, threading.get_ident()
    ours = str(ROOT / "backend")
    while not Path(path + ".go").exists():        # made when playing starts: setting up is not what is measured
        time.sleep(0.2)
    while True:
        time.sleep(0.01)
        rounds += 1
        for tid, frame in sys._current_frames().items():
            names, top = set(), None
            while frame and tid != me:
                c = frame.f_code
                if c.co_filename.startswith(ours) or "json" in c.co_filename or "fastapi" in c.co_filename:
                    name = f"{Path(c.co_filename).name}:{c.co_name}"
                    top = top or f"{name}:{frame.f_lineno}"
                    names.add(name)
                frame = frame.f_back
            for n in names:
                seen[n] += 1
            if top:
                own[top] += 1
        if rounds % 200 == 0:
            Path(path).write_text(json.dumps({"rounds": rounds, "in": sorted(seen.items(), key=lambda x: -x[1])[:60],
                                              "at": sorted(own.items(), key=lambda x: -x[1])[:60]}), encoding="utf-8")


def sample_memory(path):
    """Every 30 s a line of JSON: what the app keeps. python_blocks: pieces of memory that Python has in use; if they stay the
    same while the process grows, it is memory Python did not give back, not something the app keeps. (tracemalloc would
    name the lines of code, but makes the app too slow for this load.)"""
    import psutil
    while not hasattr(sys.modules.get("backend.app"), "tenants"):
        time.sleep(0.5)
    from backend import services
    me, began = psutil.Process(), time.time()
    point = sys.getsizeof([0.1, 0.1]) + 2 * sys.getsizeof(0.1) + 8         # one [lat, lon] in a list
    with open(path, "w", encoding="utf-8", buffering=1) as out:
        while True:
            with services._route_lock:
                routes = list(services._route_cache.values())
            worlds, now = [t.world for t in sys.modules["backend.app"].tenants.all()], time.time()
            points = [sum(len(x["coords"]) for x in r[1]) for r in routes]
            out.write(json.dumps({
                "s": round(now - began), "process_mb": round(me.memory_info().rss / 1e6, 1), "python_blocks": sys.getallocatedblocks(),
                "cached_routes": len(routes), "cached_routes_mb": round(sum(points) * point / 1e6, 1),
                "expired_routes": sum(r[0] < now for r in routes),
                "expired_routes_mb": round(sum(n for n, r in zip(points, routes) if r[0] < now) * point / 1e6, 1),
                "driving_points": sum(len(v["route"]) for w in worlds for v in list(w.vehicles.values())),
                "orders": sum(len(w.jobs) for w in worlds), "approvals": sum(len(w.approvals) for w in worlds),
                "log_lines": sum(len(w.log) for w in worlds), "actions": sum(len(w.actions) for w in worlds),
                "events": sum(len(w.autonomy_events) + len(w.report_events) + len(w.audit_events) for w in worlds)}) + "\n")
            del routes, worlds
            time.sleep(30)


# ==================== the stand-in for TomTom and Open-Meteo ====================
class Fake(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    delay = (0.15, 0.5)

    def do_GET(self):
        time.sleep(random.uniform(*self.delay))
        path = urlsplit(self.path).path
        if path == "/weather":
            body = {"current": {"temperature_2m": 2.0, "precipitation": 0, "snowfall": 0, "wind_speed_10m": 12, "weather_code": 3}}
        elif path.startswith("/route/"):
            body = self.route(*(tuple(map(float, p.split(","))) for p in path.split("/")[2].split(":")))
        else:
            return self.send_error(404)
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    @staticmethod
    def route(a, b):
        """A winding road with about 10 points per km, like the real answers."""
        km = distance(a, b) * 1.25
        n = max(2, min(4000, int(km * 10)))
        pts = [{"latitude": a[0] + (b[0] - a[0]) * i / n + 0.01 * math.sin(i / 17) * math.sin(math.pi * i / n),
                "longitude": a[1] + (b[1] - a[1]) * i / n} for i in range(n + 1)]
        return {"routes": [{"summary": {"lengthInMeters": km * 1000, "travelTimeInSeconds": km / 65 * 3600,
                                        "trafficDelayInSeconds": 60}, "legs": [{"points": pts}]}]}

    def log_message(self, *args):
        pass


def distance(a, b):
    """km, good enough for a country."""
    return math.hypot((a[0] - b[0]) * 110.57, (a[1] - b[1]) * 111.32 * math.cos(math.radians(a[0])))


def along(at, route, km):
    """The point km further along the route from `at`."""
    for p in route:
        d = distance(at, p)
        if d >= km:
            f = km / d
            return at[0] + (p[0] - at[0]) * f, at[1] + (p[1] - at[1]) * f
        at, km = (p[0], p[1]), km - d
    return at


def imei(n):
    """A valid device number: 14 digits and the check digit."""
    digits = f"35{n:012d}"
    total = sum(sum(divmod(int(d) * (2 if i % 2 else 1), 10)) for i, d in enumerate(digits))
    return digits + str(-total % 10)


# ==================== what is measured ====================
def percentile(values, p):
    s = sorted(values)
    return round(s[min(len(s) - 1, math.ceil(len(s) * p / 100) - 1)], 1) if s else None


def spread(values):
    return {"n": len(values), "p50": percentile(values, 50), "p95": percentile(values, 95), "p99": percentile(values, 99),
            "max": percentile(values, 100)}


def lateness(probes):
    """How late each company's clock ran, in ms: a tick should end TICK_S after the one before it."""
    last, late = {}, []
    for x in probes:
        if x[0] == "tick":
            if x[4] in last:
                late.append(max(0.0, (x[1] - last[x[4]] - TICK_S) * 1000))
            last[x[4]] = x[1]
    return late


def growth(points):
    """MB per minute that memory grows after the first quarter (the start fills caches): the slope of a straight line."""
    rest = points[len(points) // 4:]
    if len(rest) < 3:
        return None
    mx, my = (sum(p[k] for p in rest) / len(rest) for k in (0, 1))
    return round(60 * sum((p[0] - mx) * (p[1] - my) for p in rest) / sum((p[0] - mx) ** 2 for p in rest), 2)


class Numbers:
    def __init__(self):
        self.on = False                      # only while playing, not while setting up
        self.ms, self.bytes = defaultdict(list), defaultdict(int)
        self.errors, self.refused, self.examples = defaultdict(int), defaultdict(int), {}
        self.feed, self.memory, self.failures = [], [], []

    def routes(self, seconds):
        return [{"route": r, "per_s": round(len(ms) / seconds, 2), "errors": self.errors[r], "refused": self.refused[r],
                 "kb": round(self.bytes[r] / len(ms) / 1024, 1)} | spread(ms)
                for r, ms in sorted(self.ms.items(), key=lambda x: -sum(x[1]))]


class Client:
    """One signed-in person or device."""
    def __init__(self, http, numbers, token=None):
        self.http, self.numbers, self.token = http, numbers, token

    async def ask(self, method, path, route=None, body=None, ok=(200, 201), refused=(), **kw):
        """The answer (JSON, or bytes), or None. refused: statuses that are a normal "not now", not an error."""
        n, name = self.numbers, f"{method} {route or path.split('?')[0]}"
        headers = kw.pop("headers", {}) | ({"Authorization": f"Bearer {self.token}"} if self.token else {})
        began, counts, status, r = time.perf_counter(), n.on, None, None
        try:
            r = await self.http.request(method, path, json=body, headers=headers, **kw)
            status = r.status_code
        except Exception as e:  # noqa: BLE001 - a timeout or a closed connection is a result here
            status = type(e).__name__
        if counts:
            n.ms[name].append((time.perf_counter() - began) * 1000)
            n.bytes[name] += len(r.content) if r is not None else 0
            if status in refused:
                n.refused[name] += 1
            elif status not in ok:
                n.errors[name] += 1
                n.examples.setdefault(f"{name}: {status}", r.text[:200] if r is not None else "")
        elif status not in ok and status not in refused:
            raise RuntimeError(f"{name} failed while setting up: {status} {r.text[:300] if r is not None else ''}")
        if status not in ok:
            return None
        return r.json() if r.headers.get("content-type", "").startswith("application/json") else r.content


# ==================== setting up ====================
class Company:
    def __init__(self, cid, live):
        self.id, self.live = cid, live
        self.admin, self.people, self.drivers = None, [], []         # people: the three with a dashboard
        self.devices, self.at, self.state = {}, {}, None             # vehicle -> imei, vehicle -> position, newest /api/state
        self.sent = {}                                               # vehicle -> (when, position) not seen on a dashboard yet


async def sign_in(http, numbers, username, temporary):
    """First sign-in: with the temporary password, then an own one."""
    c = Client(http, numbers)
    c.token = (await c.ask("POST", "/api/auth/login", body={"username": username, "password": temporary}))["token"]
    c.token = (await c.ask("POST", "/api/auth/password", body={"current_password": temporary,
                                                              "new_password": secrets.token_urlsafe(12)}))["token"]
    return c


async def make_company(http, numbers, staff, i, a):
    from backend.data import DEPOTS, LOCATIONS
    live = i < a.companies - 1 or a.companies == 1
    made = await staff.ask("POST", "/api/companies", body={"name": f"Load {i + 1}", "mode": "live" if live else "simulation"})
    c = Company(made["company"]["id"], live)
    admin = f"admin.{c.id}"
    pw = await staff.ask("POST", f"/api/companies/{c.id}/admin", "/api/companies/{id}/admin", {"username": admin, "name": "Load Admin"})
    c.admin = await sign_in(http, numbers, admin, pw["temporary_password"])
    vehicles = [f"L{i + 1}-{n + 1:03d}" for n in range(a.vehicles)]
    rows = [f"{vid},{TYPES[n % len(TYPES)]},{DEPOTS[n % 3]},Driver {n + 1},{50000 + n * 1000}" for n, vid in enumerate(vehicles)]
    csv = "\n".join(["id,type,home_depot,driver,odometer_km", *rows])
    await c.admin.ask("POST", "/api/setup/import", body={"kind": "vehicles", "filename": "fleet.csv", "replace_sample": not live,
                                                         "content_b64": base64.b64encode(csv.encode()).decode()})
    await c.admin.ask("POST", "/api/settings", body={
        "company_name": f"Load {i + 1}", "company_address": "Brivibas iela 1, Riga", "company_reg_no": "40003012345",
        "company_vat_no": "LV40003012345", "ask_first": ["assign"] if i == 1 else []})     # one company approves every assignment

    async def person(username, role, **more):
        p = await c.admin.ask("POST", "/api/users", body={"username": username, "name": username, "role": role, **more})
        return await sign_in(http, numbers, username, p["temporary_password"])
    c.people = [c.admin]
    for k in (1, 2):
        c.people.append(await person(f"d{k}.{c.id}", "employee"))
        await c.admin.ask("POST", f"/api/users/d{k}.{c.id}/trucks", "/api/users/{name}/trucks", {"vehicle_ids": vehicles[k - 1::2]})
    c.drivers = [await person(f"v{k}.{c.id}", "driver", vehicle_id=vid) for k, vid in enumerate(vehicles[:a.drivers], 1)]
    if live:
        for n, vid in enumerate(vehicles):
            c.devices[vid] = imei(i * 100_000 + n)
            await c.admin.ask("POST", "/api/trackers/teltonika", body={"imei": c.devices[vid], "vehicle_id": vid})
            _, lat, lon = LOCATIONS[DEPOTS[n % 3]]
            c.at[vid] = lat + random.uniform(-0.004, 0.004), lon + random.uniform(-0.004, 0.004)
    for _ in range(a.vehicles * 6 // 10):          # a working day: about 60% of the fleet has an order
        await new_order(c, c.admin)
    return c


async def new_order(c, who):
    from backend.data import SAMPLE_PLACES
    a, b = random.sample(SAMPLE_PLACES, 2)
    await who.ask("POST", "/api/orders", body={"pickup": a, "dropoff": b, "weight": random.choice((400, 900, 6000, 14000)),
                                               "cargo": "pallets of groceries", "customer": "Load customer"})


# ==================== playing ====================
async def every(seconds, end, step):
    """step() again and again until end, starting at a random moment. Like the browser: the next one never starts while one
    is running."""
    at = time.monotonic() + random.uniform(0, seconds)
    while at < end:
        await asyncio.sleep(max(0, at - time.monotonic()))
        await step()
        at = max(at + seconds, time.monotonic())


def dashboard(c, who, first, numbers):
    last = 0

    async def poll():
        nonlocal last
        s = await who.ask("GET", f"/api/state?since={last}")
        if s is None:
            return
        now = time.time()
        last = s["log"][-1]["id"] if s["log"] else last
        if first:                             # one dashboard per company measures how old what it shows is
            c.state = s
            for v in s["vehicles"]:
                sent = c.sent.get(v["id"])
                if sent and v["lat"] is not None and distance((v["lat"], v["lon"]), sent[1]) < 0.005:
                    del c.sent[v["id"]]
                    if numbers.on:
                        numbers.feed.append((now - sent[0]) * 1000)
    return poll


def phone(who):
    """A driver looks every 3 s and presses the button that fits about every 40 s."""
    async def look():
        me = await who.ask("GET", "/api/driver/me")
        if me and random.random() < DRIVER_S / 40:
            action = next((x for x in ("delivered", "loaded", "arrived") if me["allowed"][x] and me["job"]), None)
            if action:
                proof = {"receiver": "J. Berzins", "signed": True} if action == "delivered" else None
                await who.ask("POST", "/api/driver/action", body={"action": action, "proof": proof}, refused=(409,))
    return look


def tracker(c, vid, number, gateway, secret):
    from backend.trackers import inbox
    from backend.trackers.base import Reading

    async def push():
        v = next((v for v in (c.state or {"vehicles": []})["vehicles"] if v["id"] == vid), None)
        driving = bool(v and v["route"])
        before = c.at[vid]
        if driving:
            c.at[vid] = along(before, v["route"], GPS_KMH * GPS_S / 3600)
        at = c.at[vid]
        body = inbox.pack(number, [Reading(number, datetime.now(UTC), round(at[0], 6), round(at[1], 6),
                                         speed_kmh=GPS_KMH if driving else 0, heading=90, ignition=driving)])
        if distance(before, at) > 0.05:
            c.sent[vid] = time.time(), at
        await gateway.ask("POST", "/api/trackers/gateway", content=body, headers=inbox.headers(secret, body, time.time()))
    return push


def office(c):
    """What people do now and then."""
    admin, dispatcher = c.people[0], c.people[1]

    async def order():
        await new_order(c, dispatcher)

    async def decide():
        for a in ((c.state or {}).get("approvals") or [])[:2]:
            await admin.ask("POST", f"/api/approvals/{a['id']}", "/api/approvals/{id}", {"approve": True})
        waiting = [j["id"] for j in (c.state or {}).get("jobs", []) if j["status"] == "pending"]
        if waiting:                          # the app itself is often faster: that is a normal 409
            await dispatcher.ask("POST", f"/api/orders/{waiting[-1]}/assign", "/api/orders/{id}/assign", {}, refused=(409,))

    async def message():
        if c.state:
            vid = random.choice(c.state["vehicles"])["id"]
            await dispatcher.ask("POST", f"/api/vehicles/{vid}/message", "/api/vehicles/{id}/message", {"text": "Call me when you are there"})

    async def papers():
        await admin.ask("GET", "/api/report/savings")
        found = await admin.ask("GET", "/api/invoices")
        if found and found["ready"]:
            made = await admin.ask("POST", "/api/invoices", body={"order_id": found["ready"][0]["order_id"]})
            if made:
                await admin.ask("GET", f"/api/invoices/{made['invoice']['number']}.pdf", "/api/invoices/{number}.pdf")
    return [(20, order), (15, decide), (45, message), (60, papers)]


async def play(companies, http, numbers, secret, seconds):
    end, jobs = time.monotonic() + seconds, []
    scale = min(1, seconds / 60)              # a very short run still does everything once

    def add(period, step):
        jobs.append(asyncio.create_task(every(period, end, step)))
    for c in companies:
        for k, who in enumerate(c.people):
            add(STATE_S, dashboard(c, who, k == 0, numbers))
        add(BOARD_S * scale, lambda who=c.people[1]: who.ask("GET", "/api/orders/board"))
        add(15 * scale, lambda who=c.people[2]: who.ask("GET", "/api/memory"))
        add(20 * scale, lambda who=c.people[2]: who.ask("GET", "/api/autonomy?weeks=6"))
        for who in c.drivers:
            add(DRIVER_S, phone(who))
        for vid, number in c.devices.items():
            add(GPS_S * scale, tracker(c, vid, number, Client(http, numbers), secret))
        for period, step in office(c):
            add(period * scale, step)
    done = await asyncio.gather(*jobs, return_exceptions=True)
    numbers.failures += [repr(e) for e in done if isinstance(e, Exception)]


# ==================== the run ====================
def check_database(url):
    """Only an empty database: this must never run on a real one."""
    from sqlalchemy import create_engine, inspect

    from backend.migrate import normal_url
    engine = create_engine(normal_url(url))
    try:
        if inspect(engine).get_table_names():
            raise SystemExit("--database-url: this database is not empty. Make a new, empty one for the load test.")
    finally:
        engine.dispose()


def database_mb(url, folder):
    if url.startswith("sqlite"):
        path = Path(url.split("///", 1)[1])
        return round(sum(f.stat().st_size for f in path.parent.glob(path.name + "*")) / 1e6, 2)
    from sqlalchemy import create_engine, text

    from backend.migrate import normal_url
    engine = create_engine(normal_url(url))
    try:
        with engine.connect() as con:
            return round(con.scalar(text("SELECT pg_database_size(current_database())")) / 1e6, 2)
    finally:
        engine.dispose()


def probe_lines(path):
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass                              # the last line may be half written
    return out


async def watch(process, numbers, seconds):
    """(second, MB, CPU % of one core since the point before) about 60 times."""
    began = time.monotonic()
    process.cpu_percent()
    while True:
        numbers.memory.append((round(time.monotonic() - began, 1), round(process.memory_info().rss / 1e6, 1),
                               round(process.cpu_percent())))
        await asyncio.sleep(max(1, seconds / 60))


async def measure(a, base, secret, folder, url, proc):
    import httpx
    import psutil
    numbers = Numbers()
    # uvicorn closes a connection that was quiet for 5 s: never reuse one in that very moment (a browser would just ask again)
    limits = httpx.Limits(max_connections=None, max_keepalive_connections=None, keepalive_expiry=2)
    async with httpx.AsyncClient(base_url=base, timeout=30, limits=limits, trust_env=False) as http:
        for _ in range(240):
            if proc.poll() is not None:
                raise RuntimeError("the server stopped while starting")
            try:
                if (await http.get("/api/health")).status_code == 200:
                    break
            except httpx.TransportError:
                pass
            await asyncio.sleep(0.25)
        else:
            raise RuntimeError("the server did not start within 60 seconds")
        pid = next(x[3] for x in probe_lines(folder / "probe.jsonl") if x[0] == "pid")      # not proc.pid: a venv's python starts another
        process = psutil.Process(pid)
        staff = Client(http, numbers)
        staff.token = (await staff.ask("POST", "/api/auth/login", body={"username": "super", "password": "fleetmind-super"}))["token"]
        began = time.monotonic()
        companies = await asyncio.gather(*(make_company(http, numbers, staff, i, a) for i in range(a.companies)))
        print(f"set up in {time.monotonic() - began:.0f} s; playing for {a.minutes:g} min ...", flush=True)

        seconds, before = a.minutes * 60, database_mb(url, folder)
        psutil.cpu_percent()
        if a.profile:
            Path(f"{OUT / 'profile.json'}.go").touch()
        own = time.process_time()
        numbers.on, start, cpu, clock = True, time.time(), process.cpu_times(), time.monotonic()
        watching = asyncio.create_task(watch(process, numbers, seconds))
        await play(companies, http, numbers, secret, seconds)
        took, used = time.monotonic() - clock, process.cpu_times()
        numbers.on, own, pc = False, time.process_time() - own, psutil.cpu_percent()
        watching.cancel()
        memory = [x[1] for x in numbers.memory] + [round(process.memory_info().rss / 1e6, 1)]
        probes = [x for x in probe_lines(folder / "probe.jsonl") if x[1] >= start]
        routes = numbers.routes(took)
        return {
            "at": datetime.now(UTC).isoformat(timespec="seconds"), "minutes": a.minutes, "companies": a.companies,
            "vehicles": a.vehicles, "drivers": a.drivers, "database": url.split(":")[0], "seconds": round(took, 1),
            "requests": sum(r["n"] for r in routes), "per_s": round(sum(r["n"] for r in routes) / took, 1),
            "errors": sum(r["errors"] for r in routes), "routes": routes, "feed_ms": spread(numbers.feed),
            "tick_ms": {k: spread([x[3] for x in probes if x[0] == "tick" and x[2] == k]) for k in ("live", "simulation")},
            "save_ms": spread([x[3] for x in probes if x[0] == "save"]),
            "cpu_pct": round(100 * (used.user + used.system - cpu.user - cpu.system) / took),
            "clock_late_ms": spread(lateness(probes)), "test_cpu_pct": round(100 * own / took), "pc_cpu_pct": round(pc),
            "memory_mb": {"start": memory[0], "end": memory[-1], "max": max(memory), "per_min": growth(numbers.memory)},
            "over_time": numbers.memory,
            "database_mb": {"start": before, "end": database_mb(url, folder)},
            "error_examples": numbers.examples, "failures": numbers.failures}


def show(r):
    print(f"\n{'route':44}{'n':>7}{'/s':>7}{'p50':>8}{'p95':>8}{'p99':>8}{'max':>8}{'kB':>7}{'err':>5}{'409':>5}")
    for x in r["routes"]:
        print(f"{x['route']:44}{x['n']:>7}{x['per_s']:>7}{x['p50']:>8}{x['p95']:>8}{x['p99']:>8}{x['max']:>8}{x['kb']:>7}"
              f"{x['errors']:>5}{x['refused']:>5}")
    print(f"\n{r['requests']} requests in {r['seconds']} s = {r['per_s']}/s, {r['errors']} errors")
    for name, s in (("live feed delay (GPS sent -> on a dashboard)", r["feed_ms"]), ("tick, live company", r["tick_ms"]["live"]),
                    ("tick, simulation", r["tick_ms"]["simulation"]), ("clock late (0 = a tick every 0.5 s)", r["clock_late_ms"]),
                    ("save to the database", r["save_ms"])):
        print(f"{name:46} p50 {s['p50']}  p95 {s['p95']}  max {s['max']} ms  (n {s['n']})")
    m, points = r["memory_mb"], r["over_time"][1:]
    print(f"server CPU {r['cpu_pct']}% of one core; this test {r['test_cpu_pct']}%; the whole PC {r['pc_cpu_pct']}% of all cores"
          + ("\n  NOTE: this test itself was busy, so the answer times look longer than they are" if r["test_cpu_pct"] > 80 else ""))
    print(f"memory {m['start']} -> {m['end']} MB (most {m['max']}, growing {m['per_min']} MB/min); database "
          f"{r['database_mb']['start']} -> {r['database_mb']['end']} MB")
    print("over time: " + ", ".join(f"{t:.0f}s {mb:.0f}MB {c}%" for t, mb, c in points[::max(1, len(points) // 10)]))
    for k, v in list(r["error_examples"].items())[:10]:
        print(f"  {k} {v}")
    for f in r["failures"][:5]:
        print(f"  the test itself failed: {f}")


def stop(proc):
    """Ask the child to stop, then make sure. Never leaves it running."""
    import psutil
    try:
        proc.stdin.close()                    # it saves everything and ends, as on a normal shutdown
    except OSError:
        pass
    try:
        proc.wait(20)
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        try:
            tree = [*psutil.Process(proc.pid).children(recursive=True), psutil.Process(proc.pid)]
        except psutil.NoSuchProcess:
            tree = []
        for p in tree:
            try:
                p.kill()
            except psutil.NoSuchProcess:
                pass
        proc.wait(10)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def run(a):
    if a.database_url:
        check_database(a.database_url)
    if a.out:                                # a path that can't be written fails now, not after the run
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        open(a.out, "a", encoding="utf-8").close()
    folder = Path(tempfile.mkdtemp(prefix="fleetmind-load-"))
    url = a.database_url or f"sqlite:///{(folder / 'load.db').as_posix()}"
    secret, port = secrets.token_urlsafe(48), free_port()
    fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    fake.daemon_threads = True
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    env = {k: v for k, v in os.environ.items() if k.upper() in KEEP_ENV} | {
        "FLEETMIND_NO_DOTENV": "1", "AGENT_MODE": "rules", "DATABASE_URL": url, "PYTHONIOENCODING": "utf-8",
        "TMP": str(folder), "TEMP": str(folder), "TMPDIR": str(folder), "BACKUP_DIR": str(folder / "backups"),
        "PHOTO_DIR": str(folder / "photos"), "ROUTE_CACHE": str(folder / "routes.json"), "GTM_STATE": str(folder / "gtm.json"),
        "GTM_LEADS": str(folder / "leads.json"), "GTM_DRAFTS": str(folder / "drafts.json"), "RETENTION_ENABLED": "0",
        "ROUTING_PROVIDER": "tomtom", "TOMTOM_API_KEY": "load-test", "TOMTOM_DAILY_LIMIT": "10000000",
        "TRACKER_GATEWAY_SECRET": secret}
    profile = OUT / "profile.json"
    OUT.mkdir(parents=True, exist_ok=True)
    Path(f"{profile}.go").unlink(missing_ok=True)
    if a.profile:
        env["LOAD_PROFILE"] = str(profile)
    if a.memory:
        env["LOAD_MEMORY"] = str(OUT / "memory.jsonl")
    proc, log = None, open(folder / "server.log", "w+", encoding="utf-8", errors="replace")
    try:
        proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--serve", str(port), "--fake",
                                 f"http://127.0.0.1:{fake.server_port}", "--probe", str(folder / "probe.jsonl")], cwd=ROOT, env=env,
                                stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        try:
            result = asyncio.run(measure(a, f"http://127.0.0.1:{port}", secret, folder, url, proc))
        except Exception:
            log.flush()
            print((folder / "server.log").read_text(encoding="utf-8", errors="replace")[-3000:])
            raise
        lines = (folder / "server.log").read_text(encoding="utf-8", errors="replace").splitlines()
        result["server_errors"] = [x for x in lines if " ERROR " in x][:50]
        out = Path(a.out) if a.out else OUT / f"load-{datetime.now():%Y%m%d-%H%M%S}.json"
        out.write_text(json.dumps(result, indent=1), encoding="utf-8")
        show(result)
        if result["server_errors"]:
            print("the server logged errors, the first:", result["server_errors"][0])
        print(f"saved: {out}" + (f"\nprofile: {profile}" if a.profile else "") + (f"\nmemory: {OUT / 'memory.jsonl'}" if a.memory else ""))
        return result
    finally:
        if proc:
            stop(proc)
        log.close()
        fake.shutdown()
        shutil.rmtree(folder, ignore_errors=True)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--minutes", type=float, default=2)
    p.add_argument("--companies", type=int, default=5, help="the last one is a simulation")
    p.add_argument("--vehicles", type=int, default=100, help="per company")
    p.add_argument("--drivers", type=int, default=20, help="driver phones per company")
    p.add_argument("--database-url", help="an EMPTY PostgreSQL database; default: a temporary SQLite file")
    p.add_argument("--out", help="where to write the JSON file; default: .tmp/load/")
    p.add_argument("--profile", action="store_true", help="also write where the server spends its time (makes it a little slower)")
    p.add_argument("--memory", action="store_true", help="also write what the server keeps in memory, to .tmp/load/memory.jsonl")
    for hidden in ("--fake", "--probe"):
        p.add_argument(hidden, help=argparse.SUPPRESS)
    p.add_argument("--serve", type=int, help=argparse.SUPPRESS)
    a = p.parse_args(argv)
    if a.serve:
        return serve(a.serve, a.fake, a.probe)
    a.drivers = min(a.drivers, a.vehicles)
    result = run(a)
    return 1 if result["errors"] or result["failures"] or result["server_errors"] else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("stopped")
