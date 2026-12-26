"""One company's fleet: orders, vehicles, drivers and approvals, in memory. The database keeps a copy (db.Store.sync),
so after a restart the same day goes on (backend/snapshot.py). Anything new on World that must survive goes there too.

mode "simulation": the made-up demo fleet. Trucks drive by themselves, orders appear, time runs faster than real.
mode "live": the company's own fleet. It starts empty, runs on the real clock, and nothing is made up: vehicles only
move and orders only appear because a person, a driver or a tracker says so.
A live vehicle's "lat"/"lon" is where planning counts from (its depot until something better is known). The measured
position is v["gps"] (backend/tracking.py), and only that is shown as its position.
"""
import math
import random
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import audit, hours, service_due, services, tracking
from .data import (CARGO, CHARGERS, CO2, DEPOTS, DRIVER_NAMES, FLEET_MIX, FUEL_STATIONS, HAZMAT_CARGO, LOCATIONS,
                   PRICES, SAMPLE_ENERGY_DATA, SAMPLE_PLACES, VEHICLE_DIMENSIONS, VEHICLE_TYPES, random_pickup)
from .errorlog import logged
from .untrusted import plain

MOVING = ("to_pickup", "to_dropoff", "to_depot", "to_fuel")
TIMED = ("loading", "unloading", "break", "refuel", "service", "broken")
BREAK_AFTER_MIN = 270      # EU rule: 4.5 h driving, then a 45 min break
BREAK_MIN = 45
DAILY_DRIVE_MAX = 540      # 9 h per day
DAILY_REST_MIN = 660       # an 11 h rest gives the driver a fresh day of driving hours
RIGA = (56.95, 24.11)
LOW_ENERGY_PCT = 20        # dashboard offers "Refuel now" / "Charge now" below this; auto-refuel stays at 12%
NEAR_ROUTE_KM = 15         # a station this close to the remaining route counts as "on the way"
DIESEL_FILL_MIN = 20
EV_CHARGE_TO = 0.9
# Multi-day trips: one driving day is 9 h; at a long-haul average of 50 km/h (roads, towns, traffic) that is
# 450 km. Longer orders are planned over two days with a regular 11 h night rest (hours.plan_trip).
LONG_HAUL_KMH = 50
MULTI_DAY_KM = 450
MULTI_DAY_EMPTY_KM = 60    # a two-day order's deadline allows for a typical empty drive to the pickup
LOAD_MIN = 20              # loading or unloading
AT_STOP_KM = 0.5           # live: standing this close to the stop = "at the stop" (a hint; the driver confirms the arrival)
OFF_ROUTE_KM = 3           # live: further from its route than this = a new route, at most every REROUTE_MIN
REROUTE_MIN = 10
KM_MARK_DAYS = 62          # live: an odometer reading up to this old still gets the GPS km since then added
SERVICE_SOON_KM = 1500     # simulation, without a service plan: the Maintenance Agent sends a free vehicle below this


# the day's figures a live company doesn't have: only a simulation counts the fuel it burns
NOT_MEASURED = ("diesel_l", "kwh", "fuel_cost", "energy_cost", "co2_kg", "penalties", "repairs", "fuel_savings", "total_cost",
                "cost_per_km", "profit")

LOCAL_TZ = ZoneInfo("Europe/Riga")
# World.sim counts minutes. A simulation starts at 0; a live company counts real UTC minutes from this offset (a whole
# number of days), so the two can never be mixed up.
LIVE_BASE = 1440 * 1_000_000


def live_now(now=None):
    return LIVE_BASE + (time.time() if now is None else now) / 60


def local_time(sim_min):
    """A live company's minute as a real date and time in Latvia."""
    return datetime.fromtimestamp((sim_min - LIVE_BASE) * 60, timezone.utc).astimezone(LOCAL_TZ)


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clock_str(sim_min):
    if sim_min >= LIVE_BASE:
        return f"{local_time(sim_min):%d %b %H:%M}"
    day = int(sim_min // 1440) + 1
    m = int(sim_min % 1440)
    return f"Day {day} {m // 60:02d}:{m % 60:02d}"


# What an approval, an Undo or a Redo will do, as data: {"do": name, "args": {JSON}}. So it can be saved and still works
# after a restart. The function is looked up by name; it must check the world again, because time may have passed.
TASKS = {}


def a_task(fn):
    TASKS[fn.__name__] = fn
    return fn


STILL = {}        # undo task name -> check(world, same arguments): would this Undo still change anything?


def undo_while(check):
    """For an undo task: `check` says whether it is still in time. The Undo button and the task both use it."""
    def mark(fn):
        STILL[fn.__name__] = check
        return fn
    return mark


def task(name, **args):
    return {"do": name, "args": args}


def is_task(t):
    return isinstance(t, dict) and t.get("do") in TASKS


def run_task(w, t, *choice):
    if callable(t):                 # a plain function (tests): works, but can't be saved
        return t(*(choice or (w,)))
    return TASKS[t["do"]](w, *choice, **t["args"])


class World:
    def __init__(self, seed=7, job_seq=100, appr_seq=0, mode="simulation", build=True, start=None):
        """build=False: without the sample fleet and its first orders. start: another time than the usual one."""
        self.mode, self.SIMULATED = mode, mode == "simulation"
        self.rng = random.Random(seed)
        self.locations, self.depots = dict(LOCATIONS), list(DEPOTS)    # this company's places; imports add to them
        self.lock = threading.RLock()
        self.sim = start if start is not None else 6 * 60.0 if self.SIMULATED else live_now()    # a simulation starts 06:00
        self._last_day = int(self.sim // 1440)
        self.speed = 2.0             # sim minutes per real second
        self.paused = False
        self.vehicles, self.jobs, self.approvals = {}, {}, {}
        self.log = deque(maxlen=400)
        self.zones = []              # traffic incidents
        self.storm = None
        self.weather = {"text": "loading...", "source": "-", "temp_c": 2, "precip_mm": 0,
                        "snow_cm": 0, "wind_kmh": 10, "code": 3}
        self.weather_real_at = 0.0
        self.kpi = dict(delivered=0, late=0, km=0.0, diesel_l=0.0, kwh=0.0, fuel_cost=0.0,
                        energy_cost=0.0, co2_kg=0.0, penalties=0.0, repairs=0.0, fuel_savings=0.0,
                        auto_decisions=0, approvals_done=0, llm_decisions=0, revenue=0.0)
        self.history = []
        self.actions = {}            # AI actions that can be undone (AI activity screen)
        self.messages = deque(maxlen=300)   # dispatcher -> driver messages
        self.ask_first_kinds = set()        # company setting ask_first, kept in sync by the app
        self.memory = []                    # company memory (reasons people gave for undoing), newest last
        self.service_plans = {}             # id -> plan of one vehicle (service_due.py); its own table, saved by Store.sync
        self.readings = {}                  # vehicle -> imported odometer readings of the last 90 days (fuel_service.py)
        # Autonomy metrics: per action kind, AI decisions made on its own ("auto"), sent for approval
        # ("approval") and automatic ones a person undid ("undone"). The database keeps them by week.
        self.autonomy_events = deque(maxlen=5000)
        self.report_events = deque(maxlen=5000)   # savings report figures (count_report)
        self.audit_events = []              # for the audit log, until Store.sync has saved them
        self._ctx = threading.local()       # .approval = the approval being applied in this thread
        self.seq = {"job": max(100, job_seq), "log": 0, "appr": appr_seq, "zone": 0, "act": 0, "msg": 0, "aut": 0}
        self.next_job_at = self.sim + 20
        self.next_history = self.sim
        self.projection = False      # True on a what-if copy (backend/whatif.py): no new random orders
        self.periodic_hook = None    # set by agents: called with (world, sim) every tick
        self.event_hook = None       # set by agents: random breakdowns go through it
        self.team = None             # the AgentTeam, set by it
        self.stopped = False         # the app is shutting down: run_forever ends
        self.router = ThreadPoolExecutor(max_workers=2)
        if self.SIMULATED and build:
            self._build_fleet()
            self._seed_week_hours(seed)
            for _ in range(22):
                self.new_job()

    # ---------------- setup ----------------
    def loc(self, key):
        name, lat, lon = self.locations[key]
        return {"key": key, "name": name, "lat": lat, "lon": lon}

    def _build_fleet(self):
        names = list(DRIVER_NAMES)
        self.rng.shuffle(names)
        n = 0
        prefix = {"truck_diesel": "T", "van_diesel": "V", "truck_ev": "ET", "van_ev": "EV"}
        depots = self.depots[:3]          # the sample fleet's depots (imported depots don't move the sample fleet)
        for vtype, count in FLEET_MIX:
            for i in range(count):
                n += 1
                vid = f"LV-{prefix[vtype]}{i + 1:02d}"
                self.vehicles[vid] = self._vehicle(vid, vtype, depots[n % len(depots)], names[(n - 1) % len(names)],
                                                   self.rng)
                self.vehicles[vid]["sample"] = True    # the 30 sample vehicles (Import from file can replace them)

    def _vehicle(self, vid, vtype, depot, driver, rng):
        spec = VEHICLE_TYPES[vtype]
        d = self.loc(depot)
        return {
            "id": vid, "type": vtype, "label": spec["label"], "energy_type": spec["energy"],
            "driver": driver, "home": depot,
            "lat": d["lat"] + rng.uniform(-0.004, 0.004),
            "lon": d["lon"] + rng.uniform(-0.004, 0.004),
            "status": "idle", "job_id": None, "route": [], "cum": [], "route_km": 0.0,
            "pos_km": 0.0, "base_speed": spec["speed"], "route_token": 0, "after_route": None,
            "phase_until": 0.0, "resume": None, "capacity": spec["capacity"],
            "tank": spec["tank"], "unit": spec["unit"],
            "energy": spec["tank"] * rng.uniform(0.45, 1.0),
            "odometer": rng.randint(20000, 420000),
            "km_since_service": rng.randint(2000, int(spec["service_km"] * 0.97)),
            "service_km": spec["service_km"], "health": rng.randint(55, 100),
            "drive_since_break": rng.randint(0, 60), "drive_today": 0.0, "last_drive": self.sim,
            "use_mult": 1.0, "avoid_zones": set(), "fault": None, "trip_km": 0.0,
            "hazmat": False, "route_source": None, "traffic_delay_min": 0.0,
        } | VEHICLE_DIMENSIONS[vtype]

    def add_vehicle(self, vid, vtype, depot, driver=None, odometer=None, dims=None):
        """A company's own vehicle (company setup import): parked at its home depot, full tank, rested driver."""
        rng = random.Random(f"{vid}:{vtype}")          # its own generator: the rest of the sim is not shifted
        with self.lock:
            v = self._vehicle(vid, vtype, depot, driver or "Driver not set", rng)
            v["energy"] = v["tank"] * (1.0 if v["energy_type"] == "diesel" else EV_CHARGE_TO)
            v["drive_since_break"], v["health"] = 0, 100
            v["km_since_service"], v["odo_known"] = 0, False
            if odometer is not None:
                self.odometer_is(v, odometer)
            if dims:
                v.update(dims)
            h = hours.load(v)
            h.week_start = h.day_start = self.sim
            h.drive_week = h.drive_prev_week = 0
            hours.save(v, h)
            v["h_alert"] = None
            self.vehicles[vid] = v
        return v

    # Two drivers start the demo close to the 56 h weekly limit, so the co-pilot has something to warn about.
    NEAR_WEEKLY_LIMIT = ("LV-T03", "LV-V02")

    def _seed_week_hours(self, seed):
        """The sim starts mid-week: each driver has already driven some days since their last weekly rest.
        Uses its own random generator, so the rest of the simulation stays the same for a given seed."""
        r = random.Random(seed * 7919 + 1)
        for vid, v in self.vehicles.items():
            days = r.randint(0, 4)
            h = hours.load(v)
            h.week_start = self.sim - days * 1440
            h.day_start = self.sim                          # rested overnight, the driving day starts now
            h.drive_week = days * r.uniform(6.0, 9.0) * 60
            h.extended_days = r.choice((0, 0, 0, 1, 1, 2)) if days else 0
            h.reduced_rests = r.randint(0, min(2, days))
            if vid in self.NEAR_WEEKLY_LIMIT:
                h.week_start, h.drive_week, h.extended_days = self.sim - 5 * 1440, 52.5 * 60, 2
            h.drive_prev_week = min(r.uniform(28, 48) * 60, hours.FORTNIGHT_DRIVE - h.drive_week - 20 * 60)
            hours.save(v, h)
            v["h_alert"] = None

    def hours_status(self, v):
        """The driving-time co-pilot for this vehicle's driver (EU 561/2006, see backend/hours.py)."""
        resting = v["status"] == "idle" and not v.get("job_id")
        return hours.status(hours.load(v), self.sim, resting_since=v.get("last_drive") if resting else None)

    def hours_view(self, v):
        """hours_status plus clock strings, for the dashboard and the driver's phone."""
        s = self.hours_status(v)
        s["daily_rest"]["latest_start_str"] = clock_str(s["daily_rest"]["latest_start"])
        s["weekly_rest"]["due_by_str"] = clock_str(s["weekly_rest"]["due_by"])
        return s

    # ---------------- logging ----------------
    def add_log(self, agent, text, kind="info", model=None, extra=None):
        with self.lock:
            self.seq["log"] += 1
            self.log.append({"id": self.seq["log"], "t": clock_str(self.sim), "agent": agent,
                             "kind": kind, "text": plain(text), "model": model, "extra": extra})

    # ---------------- jobs ----------------
    def new_job(self, urgent=False, pickup=None, dropoff=None, weight=None):
        with self.lock:
            self.seq["job"] += 1
            jid = f"J{self.seq['job']}"
            p = pickup or random_pickup(self.rng)
            d = dropoff or self.rng.choice([k for k in SAMPLE_PLACES if k != p])
            if weight is None:
                weight = (self.rng.randint(300, 1400) if self.rng.random() < 0.35
                          else self.rng.randint(4000, 15500))
            P, D = self.loc(p), self.loc(d)
            km = services.haversine(P["lat"], P["lon"], D["lat"], D["lon"]) * 1.25
            est = km / 65 * 60 + 40
            slack = self.rng.randint(60, 120) if urgent else self.rng.randint(120, 300)
            self.jobs[jid] = {
                "id": jid, "pickup": P, "dropoff": D, "weight": weight, "cargo": self.rng.choice(CARGO),
                "priority": "urgent" if urgent else "normal", "status": "pending", "vehicle": None,
                "created": self.sim, "window_end": self.sim + est + slack, "est_km": km,
                "delivered_at": None, "late": False, "customer_notified": False,
                # what the customer pays (admin only: dispatchers never see customer prices)
                "price_eur": round((80 + km * 1.15 + weight / 1000 * 9) * (1.4 if urgent else 1.0)),
                "exclude": [],       # vehicles an undo took this job away from
            }
            self.jobs[jid]["hazmat"] = self.jobs[jid]["cargo"] in HAZMAT_CARGO
            if km >= MULTI_DAY_KM:      # two driving days: the deadline allows for the night rest
                job = self.jobs[jid]
                job["multi_day"] = True
                fresh = hours.DriverHours(day_start=self.sim, week_start=self.sim)
                plan = hours.plan_trip(fresh, self.sim, self.trip_legs(MULTI_DAY_EMPTY_KM, km), max_rests=2)
                job["window_end"] = plan["end"] + slack
            return self.jobs[jid]

    # ---------------- multi-day trips ----------------
    @staticmethod
    def trip_legs(dead_km, km):
        """The legs hours.plan_trip plans: empty drive to the pickup, loading, the loaded drive, unloading."""
        return [("drive", dead_km / LONG_HAUL_KMH * 60), ("work", LOAD_MIN), ("drive", km / LONG_HAUL_KMH * 60),
                ("work", LOAD_MIN)]

    def plan_for(self, v, job, dead_km=None):
        """Two-day plan for this vehicle's driver doing this order, from now, or None if it doesn't fit the rules
        (more than one night's rest, or not enough weekly driving time left)."""
        P = job.get("transfer_from") or job["pickup"]
        if dead_km is None:
            dead_km = services.haversine(v["lat"], v["lon"], P["lat"], P["lon"]) * 1.25
        p = hours.plan_trip(hours.load(v), self.sim, self.trip_legs(dead_km, job["est_km"]), max_rests=1)
        if not p["ok"]:
            return None
        rest = next((s for s in p["segments"] if s["kind"] == "rest"), None)
        drive_before = sum(s["min"] for s in p["segments"] if s["kind"] == "drive" and (not rest or s["start"] < rest["start"]))
        km_before = drive_before * LONG_HAUL_KMH / 60
        out = {"days": p["rests"] + 1, "breaks": p["breaks"], "drive_h": round(p["drive_min"] / 60, 1),
               "arrive": round(p["end"], 1), "arrive_str": clock_str(p["end"]),
               "kmh": LONG_HAUL_KMH, "rule": "EU 561/2006: 45 min break after 4 h 30, 9 h driving a day, 11 h night rest"}
        if rest:
            loaded = km_before > dead_km
            out |= {"rest_start": rest["start"], "rest_start_str": clock_str(rest["start"]),
                    "rest_end_str": clock_str(rest["start"] + rest["min"]), "rest_min": rest["min"],
                    "rest_after_drive_min": round(drive_before),
                    "rest_where": (f"about {round(km_before - dead_km)} km after {P['name']}" if loaded
                                   else f"about {round(km_before)} km on the way to {P['name']}")}
        return out

    # Demo tour: made-up orders, tagged "sample" everywhere they show. One is priced below its cost so the
    # orders board has a "this order loses money" card to point at.
    SAMPLE_ORDERS = [
        {"pickup": "FREEPORT", "dropoff": "VALMIERA", "weight": 12000, "cargo": "timber",
         "customer": "Baltic Wood (sample customer)", "price_eur": 110},     # costs about EUR 135: loses money
        {"pickup": "RIX_CARGO", "dropoff": "JELGAVA", "weight": 600, "cargo": "medical supplies",
         "customer": "Riga Pharma (sample customer)", "urgent": True},
        {"pickup": "SALASPILS", "dropoff": "LIEPAJA", "weight": 8500, "cargo": "building materials",
         "customer": "Kurzeme Build (sample customer)"},
    ]

    def add_sample_orders(self, by=None, user=None):
        """Adds the demo tour's sample orders, unless they are still open from an earlier tour. user (here and below): who
        did it, for the audit log."""
        with self.lock:
            open_ = [j for j in self.jobs.values() if j.get("sample") and j["status"] != "delivered"]
            if open_:
                return [j["id"] for j in open_], False
            ids = []
            for s in self.SAMPLE_ORDERS:
                job = self.new_job(urgent=s.get("urgent", False), pickup=s["pickup"], dropoff=s["dropoff"], weight=s["weight"])
                job.update(cargo=s["cargo"], customer=s["customer"], sample=True, created_by=by,
                           hazmat=s["cargo"] in HAZMAT_CARGO)
                if "price_eur" in s:
                    job["price_eur"] = s["price_eur"]
                ids.append(job["id"])
            if user:
                self.audit(user, "order.sample_add", ", ".join(ids))
        self.add_log("Orchestrator", f"Demo tour: added sample orders {', '.join(ids)} [Sample data].")
        return ids, True

    def remove_sample_orders(self, by=None, user=None):
        """End of the demo tour: take the sample orders out again, wherever they are. A vehicle on one stops
        and waits (a break, refuel or repair finishes first, then it waits instead of carrying on). Pending
        approvals about them are dropped. Delivered ones are taken off today's totals too (deliveries,
        revenue, late penalties); the fuel already used stays counted, it really was driven."""
        with self.lock:
            ids = [jid for jid, j in self.jobs.items() if j.get("sample")]
            if not ids:
                return []
            gone = set(ids)
            for v in self.vehicles.values():
                if v.get("job_id") not in gone:
                    continue
                v["job_id"] = None
                if v["status"] in ("routing", "to_pickup", "to_dropoff", "loading", "unloading"):
                    v["status"], v["after_route"] = "idle", None
                    v["route"], v["cum"], v["route_km"], v["pos_km"] = [], [], 0.0, 0.0
                    v["route_token"] += 1          # a route still being calculated is ignored
                if v.get("resume") in ("to_pickup", "to_dropoff"):
                    v["resume"] = None             # after the break: wait instead of driving to the job
                if v.get("fuel_stop") and v["fuel_stop"].get("resume") in ("to_pickup", "to_dropoff"):
                    v["fuel_stop"]["resume"] = None   # after refuelling: wait instead of driving to the job
            for jid in ids:
                j = self.jobs.pop(jid)
                if j["status"] == "delivered":
                    self.kpi["delivered"] -= 1
                    self.kpi["revenue"] -= j.get("price_eur", 0)
                    if j.get("late"):
                        self.kpi["late"] -= 1
                        self.kpi["penalties"] -= PRICES["late_penalty_eur"]
            mention = re.compile(r"\b(?:" + "|".join(map(re.escape, ids)) + r")\b")
            for aid, a in list(self.approvals.items()):
                if a["state"] == "pending" and mention.search(f"{a.get('title', '')} {a.get('summary', '')}"):
                    del self.approvals[aid]
            if user:
                self.audit(user, "order.sample_remove", ", ".join(ids))
        self.add_log("Orchestrator", f"Demo tour ended{f' by {by}' if by else ''}: removed sample orders "
                     f"{', '.join(ids)} [Sample data].")
        return ids

    def sample_vehicle_ids(self):
        with self.lock:
            return sorted(vid for vid, v in self.vehicles.items() if v.get("sample"))

    def remove_vehicles(self, ids, by=None, said=None):
        """Take vehicles off the fleet (Import from file: replace the sample fleet; said: the log line for another
        reason). An order not loaded yet goes back to the queue; a load on board is handed over at the vehicle's position, like after a breakdown.
        Pending approvals about the vehicles are dropped. Returns the ids removed."""
        with self.lock:
            ids = [vid for vid in ids if vid in self.vehicles]
            if not ids:
                return []
            for vid in ids:
                v = self.vehicles[vid]
                job = self.jobs.get(v["job_id"]) if v.get("job_id") else None
                if job and job["status"] != "delivered" and job.get("vehicle") in (vid, None):
                    if job["status"] in ("loading", "in_transit", "unloading"):
                        job["transfer_from"] = {"key": "HANDOVER", "name": f"hand-over point of {vid}",
                                                "lat": v["lat"], "lon": v["lon"]}
                    job["status"], job["vehicle"], job["hold"] = "pending", None, False
                    job.setdefault("exclude", []).append(vid)
                for j in self.jobs.values():                  # orders that were waiting for this vehicle's repair
                    if j.get("affected_by") == vid:
                        j.pop("affected_by")
                del self.vehicles[vid]
            self.service_plans = {k: p for k, p in self.service_plans.items() if p["vehicle_id"] not in ids}
            mention = re.compile(r"\b(?:" + "|".join(map(re.escape, ids)) + r")\b")
            for aid, a in list(self.approvals.items()):
                if a["state"] == "pending" and mention.search(f"{a.get('title', '')} {a.get('summary', '')}"):
                    del self.approvals[aid]
        self.add_log("Fleet manager", said or f"{by or 'The company admin'} replaced the sample fleet: {len(ids)} sample "
                     f"vehicle{'s' if len(ids) != 1 else ''} removed.", "approval")
        return ids

    def bring_back(self, saved, since):
        """Vehicles that were taken off the fleet at the minute since, as they were saved then: back where they were,
        without an order. A breakdown or a service goes on; their drivers rested in the meantime."""
        off = self.sim - since
        with self.lock:
            for s in saved:
                v = self._vehicle(s["id"], s["type"], s["home"], s["driver"], random.Random(0)) | s | {
                    "status": s["status"] if s["status"] in ("broken", "service") else "idle", "job_id": None, "route": [],
                    "cum": [], "route_km": 0.0, "pos_km": 0.0, "after_route": None, "resume": None, "avoid_zones": set(),
                    "route_token": s["route_token"] + 1, "service_pending": False, "service_proposed": False, "h_alert": None}
                v.pop("fuel_stop", None)
                v.pop("night_rest", None)
                h = hours.load(v)
                if off >= hours.WEEKLY_REST:
                    hours.weekly_rest(h, self.sim, off)
                else:
                    hours.daily_rest(h, self.sim, off)       # changes nothing if it was too short
                hours.save(v, h)
                self.vehicles[v["id"]] = v

    def next_time(self, hour, minute):
        """The next HH:MM on the company's clock (today, or tomorrow if it has passed)."""
        if self.SIMULATED:
            end = int(self.sim // 1440) * 1440 + hour * 60 + minute
            return end if end > self.sim else end + 1440
        now = local_time(self.sim)
        end = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if end <= now:
            end = (end.replace(tzinfo=None) + timedelta(days=1)).replace(tzinfo=LOCAL_TZ)     # right over a clock change
        return live_now(end.timestamp())

    def create_order(self, pickup, dropoff, weight, cargo=None, priority="normal", by=None, price_fn=None,
                     deadline=None, customer=None, user=None):
        """A dispatcher or admin types in a new order. It goes into the queue like any other.
        price_fn(job) -> EUR, if given, sets the customer price (the quote) instead of the demo formula.
        deadline: "HH:MM" (today, or tomorrow if that time has passed). customer: name or company."""
        if deadline is not None:
            m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(deadline).strip())
            if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
                return {"ok": False, "error": "deadline must be HH:MM"}
        if pickup not in self.locations or dropoff not in self.locations or pickup == dropoff:
            return {"ok": False, "error": "pick two different known places"}
        if not 1 <= int(weight) <= 40000:
            return {"ok": False, "error": "weight must be 1 to 40000 kg"}
        with self.lock:
            job = self.new_job(urgent=priority == "urgent", pickup=pickup, dropoff=dropoff, weight=int(weight))
            if cargo:
                job["cargo"] = str(cargo)[:80]
                job["hazmat"] = job["cargo"] in HAZMAT_CARGO
            job["created_by"] = by
            if deadline is not None:
                job["window_end"] = self.next_time(int(m.group(1)), int(m.group(2)))
            if customer and str(customer).strip():
                job["customer"] = str(customer).strip()[:80]
            if price_fn:
                job["price_eur"] = round(price_fn(job))
            if user:
                self.audit(user, "order.create", job["id"], f"{job['weight']} kg, {job['pickup']['name']} -> {job['dropoff']['name']}")
        self.add_log("Fleet manager", f"{by or 'Fleet manager'} created order {job['id']}: {job['weight']:,} kg "
                     f"{job['cargo']}, {job['pickup']['name']} -> {job['dropoff']['name']}.", "approval")
        return {"ok": True, "job": {k: job[k] for k in ("id", "status", "weight", "cargo", "priority")}}

    def assign_order(self, jid, vid=None, by=None, user=None):
        """Assign a pending order by hand. Only vehicles the rules engine finds feasible are accepted."""
        with self.lock:
            job = self.jobs.get(jid)
            if not job or job["status"] != "pending":
                return {"ok": False, "error": "order not found or not waiting for a vehicle"}
            cands = self.dispatch_candidates(job, origin=job.get("transfer_from"), limit=100)   # load at a breakdown
            c = next((c for c in cands if c["vehicle"] == vid), None) if vid else (cands[0] if cands else None)
            if not c:
                return {"ok": False, "error": f"{vid or 'no vehicle'} can't take {jid} right now "
                                              "(busy, too small, not enough driver hours or range)"}
            job["hold"] = False
            self.assign(c["vehicle"], jid)
            if user:
                self.audit(user, "order.assign", jid, f"to {c['vehicle']}")
        self.add_log("Fleet manager", f"{by or 'Fleet manager'} assigned {jid} to {c['vehicle']} "
                     f"({c['deadhead_km']} km away, ETA {c['eta'][-5:]}).", "approval")
        return {"ok": True, "job": jid, "vehicle": c["vehicle"]}

    # ---------------- AI actions that can be undone ----------------
    # Kinds of automatic AI action. "Ask me first next time" (company setting ask_first) turns a kind
    # into an approval instead of an automatic change.
    ACTION_KINDS = {"assign": "Assigning orders to vehicles", "reroute": "Rerouting around traffic",
                    "service_trip": "Sending vehicles for service", "customer_notice": "Telling customers about delays"}

    def record_action(self, agent, text, vehicles, undo=None, job=None, kind=None, redo=None):
        """undo: task(world) -> text saying what happens instead, or None if it is too late.
        redo: task(world) -> (True, what happened) or (False, why it can't be put back), after an Undo.
        No undo = can't be reversed (e.g. a customer message already sent). kind: one of ACTION_KINDS.
        "decided" is "approved" when this runs while a person's approval is being applied, else "auto"."""
        approval = self.applying_approval()
        with self.lock:
            self.seq["act"] += 1
            aid = f"X{self.seq['act']}"
            self.actions[aid] = {"id": aid, "agent": agent, "text": text, "t": clock_str(self.sim),
                                 "vehicles": list(vehicles), "job": job, "state": "done", "kind": kind,
                                 "reversible": undo is not None, "undo": undo, "redo": redo,
                                 "decided": "approved" if approval else "auto", "approval": approval}
            if len(self.actions) > 300:
                self.actions.pop(next(iter(self.actions)))
            if not approval:
                self.count_autonomy(kind, "auto", aid)
                self.audit(audit.AI, f"ai.{kind or 'action'}", aid, f"{agent}: {text}")
            return aid

    def audit(self, user, action, target="", details="", money=False):
        """An entry for the audit log (backend/audit.py), saved together with the change it is about."""
        with self.lock:
            self.audit_events.append(audit.note(user, action, target, details, money))

    # ---------------- autonomy metrics ----------------
    AUTONOMY_OUTCOMES = ("auto", "approval", "undone")

    def count_autonomy(self, kind, outcome, ref):
        """One AI decision of an ACTION_KINDS kind: made on its own, sent for approval, or (automatic) undone."""
        if kind not in self.ACTION_KINDS or outcome not in self.AUTONOMY_OUTCOMES:
            return
        with self.lock:
            self.seq["aut"] = self.seq.get("aut", 0) + 1
            self.autonomy_events.append({"id": self.seq["aut"], "kind": kind, "outcome": outcome, "ref": ref,
                                         "sim": clock_str(self.sim)})

    # Savings report (backend/report.py): figures the week's report adds up, saved by the database per week.
    # sample=True: it comes from the simulation (made-up fleet, prices or stations), shown as "Sample data".
    REPORT_METRICS = ("fuel_saved_eur", "late_avoided")

    def count_report(self, metric, value, detail=None, sample=None):
        if metric not in self.REPORT_METRICS:
            return
        with self.lock:
            self.seq["rep"] = self.seq.get("rep", 0) + 1
            if not hasattr(self, "report_events"):
                self.report_events = deque(maxlen=5000)
            self.report_events.append({"id": self.seq["rep"], "metric": metric, "value": value, "detail": detail or {},
                                       "sample": self.SIMULATED if sample is None else (sample or self.SIMULATED),
                                       "sim": clock_str(self.sim)})

    def applying_approval(self):
        ctx = getattr(self, "_ctx", None)
        return getattr(ctx, "approval", None) if ctx is not None else None

    def apply_approved(self, approval_id, fn, *args):
        """Run an approval's apply in this thread, so the actions it records count as approved, not automatic."""
        if getattr(self, "_ctx", None) is None:
            self._ctx = threading.local()
        self._ctx.approval = approval_id
        try:
            return fn(*args)
        finally:
            self._ctx.approval = None

    def ask_first(self, kind):
        """True when the company wants this kind of AI action as an approval, not done automatically."""
        return kind in self.ask_first_kinds

    def propose(self, kind, agent, title, summary, options, recommended, apply, fallback=None, cost=0.0):
        """'Ask me first': an approval card instead of an automatic action. apply: a task(world, option id).
        Returns the approval id."""
        with self.lock:
            self.seq["appr"] += 1
            aid = f"A{self.seq['appr']}"
            self.approvals[aid] = {"id": aid, "event": f"ask_first_{kind}", "title": title, "summary": summary,
                                   "options": options, "recommended": recommended, "state": "pending",
                                   "created": clock_str(self.sim), "notes": {}, "apply": apply,
                                   "fallback": fallback, "cost_eur": cost, "ask_first": kind, "kind": kind}
        self.count_autonomy(kind, "approval", aid)
        self.add_log(agent, f"Ask me first is on for {self.ACTION_KINDS[kind].lower()}: waiting for approval "
                     f"({aid}). {summary}", "approval")
        return aid

    def undo_action(self, aid, by=None, reason=None, user=None):
        with self.lock:
            a = self.actions.get(aid)
            if not a:
                return {"ok": False, "error": "unknown action"}
            if a["state"] != "done" or not a["undo"]:
                return {"ok": False, "error": "already undone" if a["state"] == "undone" else "this one can't be undone"}
            instead = run_task(self, a["undo"])
            if instead is None:
                return {"ok": False, "error": "too late to undo: the vehicle has moved on"}
            a["state"], a["undone_by"], a["instead"], a["undone_at"] = "undone", by, instead, clock_str(self.sim)
            a["undo_reason"] = reason
            if a.get("decided", "auto") == "auto":     # Undo rate: automatic decisions people took back
                self.count_autonomy(a.get("kind"), "undone", aid)
            if user:
                self.audit(user, "approval.undo", aid, f"{a['agent']}: {a['text']}")
        self.add_log("Fleet manager", f"{by or 'Fleet manager'} undid {aid} ({a['agent']}: {a['text']}). {instead}"
                     + (f" Reason: {reason}" if reason else ""), "approval")
        return {"ok": True, "id": aid, "instead": instead, "kind": a.get("kind"), "text": a["text"], "agent": a["agent"]}

    def redo_action(self, aid, by=None, user=None):
        """Put an undone AI action back, if that is still possible; otherwise say why not. After a Redo the action
        is "done" again (and can be undone again)."""
        with self.lock:
            a = self.actions.get(aid)
            if not a:
                return {"ok": False, "error": "unknown action"}
            if a["state"] != "undone":
                return {"ok": False, "error": "only an undone action can be redone"}
            if not a.get("redo"):
                return {"ok": False, "error": "this kind of action can't be put back"}
            ok, text = run_task(self, a["redo"])
            if not ok:
                a["redo_blocked"] = text
                return {"ok": False, "error": f"Can't redo: {text}"}
            a["state"], a["redone_by"], a["redone_at"], a["redone"] = "done", by, clock_str(self.sim), text
            a.pop("redo_blocked", None)
            if user:
                self.audit(user, "approval.redo", aid, f"{a['agent']}: {a['text']}")
        self.add_log("Fleet manager", f"{by or 'Fleet manager'} redid {aid} ({a['agent']}: {a['text']}). {text}",
                     "approval")
        return {"ok": True, "id": aid, "done": text}

    def in_time_to_undo(self, a):
        """False once the vehicle has moved on (e.g. the order is loaded): then no Undo is offered."""
        undo = a.get("undo")
        check = STILL.get(undo["do"]) if is_task(undo) else None
        return a["state"] != "done" or check is None or bool(check(self, **undo["args"]))

    def actions_view(self):
        with self.lock:
            return [{k: v for k, v in a.items() if k not in ("undo", "redo")}
                    | {"redoable": bool(a.get("redo")), "reversible": a["reversible"] and self.in_time_to_undo(a)}
                    for a in reversed(self.actions.values())]

    def record_assignment(self, text, vid, jid):
        self.record_action("Dispatch Agent", text, [vid], job=jid, kind="assign",
                           undo=task("undo_assignment", vid=vid, jid=jid), redo=task("redo_assignment", vid=vid, jid=jid))

    # ---------------- dispatcher -> driver messages ----------------
    def send_message(self, vid, text, by=None):
        text = " ".join(str(text).split())[:500]
        if vid not in self.vehicles:
            return {"ok": False, "error": "unknown vehicle"}
        if not text:
            return {"ok": False, "error": "empty message"}
        with self.lock:
            self.seq["msg"] += 1
            m = {"id": self.seq["msg"], "vehicle": vid, "from": by or "Dispatcher", "text": text,
                 "t": clock_str(self.sim)}
            self.messages.append(m)
        self.add_log("Fleet manager", f"{by or 'Dispatcher'} messaged the driver of {vid}: \"{text}\"", "info")
        return {"ok": True, "message": m}

    # ---------------- live GPS (written by backend/tracking.py only) ----------------
    def gps_update(self, vid, gps, km, said=None):
        """What the tracker of a live vehicle says. gps: see tracking.as_gps. km: driven since the last update.
        said: the newest reading, for the fuel level."""
        if self.SIMULATED:
            raise ValueError("a simulation takes no GPS data")
        with self.lock:
            v = self.vehicles.get(vid)
            if not v:
                return
            was = v.get("gps") or {}
            odo, before = gps["odometer_km"], was.get("odometer_km")
            if odo is not None and before is not None and 0 <= odo - before <= (gps["heard"] - was["heard"]) / 3600 * 160 + 1:
                km = odo - before        # better than straight lines; only the difference, as its total can be the device's own
            heard = LIVE_BASE + gps["heard"] / 60
            marks = v.setdefault("km_marks", {})       # {day: gps_km at its start}: how far it drove since an odometer reading
            marks.setdefault(local_time(heard).date().isoformat(), v.get("gps_km", 0.0))
            for day in sorted(marks)[:-KM_MARK_DAYS]:
                del marks[day]
            v["gps_km"] = v.get("gps_km", 0.0) + km
            v["odometer"] += km
            if v.get("odo_known"):
                v["odo_at"] = max(v["odo_at"], heard)
            v["km_since_service"] += km
            v["trip_km"] += km
            self.kpi["km"] += km
            if said and v["energy_type"] == "diesel":
                litres = said.fuel_l
                if litres is None and said.fuel_pct is not None:
                    litres = v["tank"] * said.fuel_pct / 100
                if litres is not None:
                    v["energy"], v["energy_known"] = min(float(v["tank"]), litres), True
            v["gps"] = gps
            if gps["at"] is not None and gps["at"] != was.get("at"):
                v["lat"], v["lon"] = gps["lat"], gps["lon"]
                self._follow_route(v)

    def gps_cut(self, vid, again=False):
        """The vehicle's tracker was taken away: silent from now on. again: it got another one, so it starts without a
        position (the old one could be from another vehicle)."""
        with self.lock:
            v = self.vehicles.get(vid)
            if v and again:
                old = (v.get("gps") or {}).get("at") or 0
                v["gps"], v["gps_from"], v["energy_known"] = None, max(self.now_s(), old), False
            elif v and v.get("gps"):
                v["gps"] = v["gps"] | {"cut": True}

    def now_s(self):
        """Live: the company's clock as seconds since 1970."""
        return (self.sim - LIVE_BASE) * 60

    # ---------------- the odometer and the service plans ----------------
    # A live vehicle's odometer is the newest thing anyone said about it plus the km its GPS measured since then:
    # either a person (company setup, "service done": odo_base) or an imported file (reading_is). Until one of them
    # said it, the odometer isn't known (odo_known), and the number inside is never shown.
    def odometer_is(self, v, km, at=None):
        """A person says what the odometer shows (now, or at a minute in the past)."""
        v["odometer"], v["odo_known"], v["odo_at"] = km, True, self.sim if at is None else min(at, self.sim)
        v["odo_base"] = {"at": v["odo_at"], "read_at": v["odo_at"], "km": km, "gps_km": v.get("gps_km", 0.0)}

    def reading_is(self, v, reading):
        """The newest imported reading of a live vehicle: {"at": minute, "km", "since": GPS km after it}, or None (the
        import was undone). An older one than what a person said changes nothing."""
        base = v.get("odo_base")
        if reading and (not base or reading["at"] >= base["at"]):
            km, at = reading["km"] + reading["since"], reading["at"]
        elif base:
            km, at = base["km"] + v.get("gps_km", 0.0) - base["gps_km"], base["read_at"]
        else:
            v["odo_known"] = False
            return
        gps = v.get("gps")
        if gps and gps["at"] is not None and not gps.get("cut"):       # the tracker kept counting until now
            at = max(at, LIVE_BASE + gps["heard"] / 60)
        v["odometer"], v["odo_known"], v["odo_at"] = km, True, at

    def today(self):
        """The date in Latvia. Also for the plans of a simulation: its own days have no date."""
        return (datetime.now(LOCAL_TZ) if self.SIMULATED else local_time(self.sim)).date()

    def service_view(self, v):
        """The vehicle's service plans with their state now (service_due.check), the most urgent first."""
        odometer = round(v["odometer"]) if self.SIMULATED or v.get("odo_known") else None
        read_on = None if self.SIMULATED or odometer is None else local_time(v["odo_at"]).date()
        out = []
        for p in self.service_plans.values():
            if p["vehicle_id"] != v["id"]:
                continue
            c = service_due.check(p, self.today(), odometer, read_on, self.readings.get(v["id"], ()))
            due = {k: c[k] and c[k].isoformat() for k in ("due_date", "estimated_date")}
            out.append({k: p[k] for k in ("id", "name", "every_km", "every_months", "last_km", "last_date", "warn_km", "warn_days")}
                       | {"fixed_date": p["due_date"], "status": c["status"], "text": c["text"].removeprefix(f"{p['name']}: "),
                          "km_left": c["km_left"], "days_left": c["days_left"], "due_km": c["due_km"]} | due)
        return sorted(out, key=lambda p: (service_due.STATUSES.index(p["status"]), p["name"]))

    def km_to_service(self, v, plans=None):
        """Km left until the next service, or None if that isn't known. The plans by km decide. Without one a simulated
        vehicle has its type's interval; for a live one nothing is assumed."""
        by_km = [p for p in (self.service_view(v) if plans is None else plans) if p["every_km"]]
        if by_km:
            return min((p["km_left"] for p in by_km if p["km_left"] is not None), default=None)
        return v["service_km"] - v["km_since_service"] if self.SIMULATED else None

    def needs_service(self, v):
        """Simulation: is a visit to the depot due? A fixed date (insurance, inspection) isn't a visit."""
        plans = [p for p in self.service_view(v) if not p["fixed_date"]]
        if any(p["status"] in ("overdue", "due soon") for p in plans):
            return True
        return not any(p["every_km"] for p in plans) and self.km_to_service(v, plans) < SERVICE_SOON_KM

    def service_done(self, plan, km, day, by=None):
        """The countdown of a plan starts again from here. The only place that says when a service was done."""
        plan |= {"last_km": km, "last_date": day.isoformat(), "updated_by": by, "updated_at": _utc_now()}

    def back_in_use(self, vid, by):
        """Live: a person says that a broken vehicle is repaired, or that a service is over. Nothing else ends them.
        by: the user. A breakdown nobody decided about yet is settled: the vehicle goes on with its own order."""
        with self.lock:
            v = self.vehicles.get(vid)
            if not v:
                return {"ok": False, "error": "unknown vehicle"}
            if self.SIMULATED:
                return {"ok": False, "error": "in a simulation a repair ends by itself"}
            was = v["status"]
            if was not in ("broken", "service"):
                return {"ok": False, "error": f"{vid} is not broken or in service"}
            job = self.jobs.get(v["job_id"]) if v["job_id"] else None
            v["service_pending"] = False
            text = f"{by['name']} put {vid} back in use after {'a breakdown' if was == 'broken' else 'its service'}."
            self.add_log("Fleet manager", text + (f" Reported was: \"{v['fault']}\"." if v["fault"] else ""), "approval")
            if was == "service":
                v["status"], v["fault"] = "idle", None
            else:
                if job and job["status"] == "pending" and not job.get("vehicle") and not job.get("deciding"):
                    a = next((a for a in self.approvals.values() if a["state"] == "pending" and is_task(a["apply"])
                              and a["apply"]["do"] == "apply_breakdown" and a["apply"]["args"]["broken_id"] == vid), None)
                    if a:
                        self.team.resolve(a["id"], "wait_repair", True, by)
                    else:                            # it was rejected: the order still waits for somebody
                        run_task(self, task("apply_breakdown", jid=job["id"], broken_id=vid,
                                            labels={"wait_repair": f"{vid} goes on with it"}), "wait_repair")
                self._finish_phase(v)
            return {"ok": True, "vehicle": vid, "job": v["job_id"]}

    def _follow_route(self, v):
        """Live: how far along its route the vehicle is, by the nearest point of it. Far off: a new route from here."""
        if len(v["route"]) < 2:
            return
        kx, best = 111.32 * math.cos(math.radians(v["lat"])), None
        flat = [((p[1] - v["lon"]) * kx, (p[0] - v["lat"]) * 110.57) for p in v["route"]]        # km from the vehicle
        for i, ((ax, ay), (bx, by)) in enumerate(zip(flat, flat[1:])):
            dx, dy = bx - ax, by - ay
            f = max(0.0, min(1.0, -(ax * dx + ay * dy) / ((dx * dx + dy * dy) or 1e-12)))
            d = math.hypot(ax + f * dx, ay + f * dy)
            if best is None or d < best[0]:
                best = d, v["cum"][i] + (v["cum"][i + 1] - v["cum"][i]) * f
        v["pos_km"] = best[1]
        target = self.target_of(v) if v["status"] in MOVING else None
        if best[0] > OFF_ROUTE_KM and target and self.sim - v.get("rerouted", 0) >= REROUTE_MIN:
            v["rerouted"] = self.sim
            self.request_route(v, target["lat"], target["lon"], v["status"])

    def signal(self, v):
        """ok | no_signal | never for a live vehicle, None in a simulation."""
        return None if self.SIMULATED else tracking.signal(v.get("gps"), self.now_s())

    def gps_view(self, v):
        """A live vehicle's signal for the screens, None in a simulation."""
        state, g = self.signal(v), v.get("gps")
        if state in (None, "never"):
            return state and {"state": state}
        ok, at = state == "ok", local_time(LIVE_BASE + g["at"] / 60)
        target = self.target_of(v) if ok and v["status"] in MOVING else None
        there = target and (g["speed_kmh"] or 0) < 10 \
            and services.haversine(g["lat"], g["lon"], target["lat"], target["lon"]) <= AT_STOP_KM
        return {"state": state, "since": f"{at:%H:%M}" if at.date() == local_time(self.sim).date() else f"{at:%d %b %H:%M}",
                "speed_kmh": g["speed_kmh"] if ok else None, "heading": g["heading"],
                "parked": ok and g["ignition"] is False and (g["speed_kmh"] or 0) < tracking.STANDING_KMH,
                "source": tracking.NAMES.get(g["source"]), "at_stop": target["name"] if there else None}

    def energy_view(self, v):
        """Fuel or charge left. None for a live vehicle whose tracker never said it (planning then counts with a full tank)."""
        known = self.SIMULATED or v.get("energy_known")
        return {"energy_pct": round(100 * v["energy"] / v["tank"]) if known else None,
                "range_km": round(self.range_km(v)) if known else None}

    # ---------------- geometry ----------------
    @staticmethod
    def _cum(coords):
        cum = [0.0]
        for a, b in zip(coords, coords[1:]):
            cum.append(cum[-1] + services.haversine(a[0], a[1], b[0], b[1]))
        return cum

    def set_route(self, v, route):
        coords = route["coords"] or [[v["lat"], v["lon"]]]
        v["route"], v["cum"] = coords, self._cum(coords)
        v["route_km"] = v["cum"][-1]
        v["pos_km"] = 0.0
        spec_speed = VEHICLE_TYPES[v["type"]]["speed"]
        if route["minutes"] > 0:
            v["base_speed"] = max(30, min(spec_speed, route["km"] / (route["minutes"] / 60) * 0.92))
        v["route_source"] = route["source"]
        v["traffic_delay_min"] = route.get("traffic_delay_min", 0.0)

    def _point_at(self, v, km):
        cum, rt = v["cum"], v["route"]
        if not rt:
            return v["lat"], v["lon"]
        if km >= cum[-1]:
            return rt[-1][0], rt[-1][1]
        lo, hi = 0, len(cum) - 1
        while lo < hi - 1:
            mid = (lo + hi) // 2
            if cum[mid] <= km:
                lo = mid
            else:
                hi = mid
        seg = cum[hi] - cum[lo] or 1e-9
        f = (km - cum[lo]) / seg
        return rt[lo][0] + (rt[hi][0] - rt[lo][0]) * f, rt[lo][1] + (rt[hi][1] - rt[lo][1]) * f

    def route_profile(self, v, next_status=None):
        """Truck routing profile: the vehicle's dimensions, its weight with the load on board, hazmat."""
        job = self.jobs.get(v["job_id"]) if v["job_id"] else None
        loaded = bool(job) and (next_status == "to_dropoff" or job["status"] in ("loading", "in_transit"))
        return services.vehicle_profile(v, cargo_kg=job["weight"] if loaded else 0,
                                        hazmat=bool(loaded and job.get("hazmat")))

    def request_route(self, v, lat, lon, next_status, alternatives=False, pick=0):
        """Ask the routing provider for a truck route in the background; vehicle waits in 'routing'."""
        v["route_token"] += 1
        token = v["route_token"]
        v["status"], v["after_route"], v["route_pick"] = "routing", next_status, pick    # asked again after a restart
        a, b = (v["lat"], v["lon"]), (lat, lon)
        profile = self.route_profile(v, next_status)

        def work():
            routes = services.get_routes(a, b, alternatives=alternatives, vehicle=profile)
            route = routes[min(pick, len(routes) - 1)]
            with self.lock:
                if v["route_token"] == token and v["status"] == "routing":
                    self.set_route(v, route)
                    v["status"] = next_status
        self.router.submit(logged(work))

    # ---------------- dispatch helpers ----------------
    def range_km(self, v):
        return v["energy"] / (VEHICLE_TYPES[v["type"]]["use_per_km"] * v["use_mult"])

    def dispatch_candidates(self, job, allow_bump=False, origin=None, limit=5):
        """Feasible vehicles for a job, best first. Checks capacity, driver hours, range, health."""
        P = origin or job["pickup"]
        out = []
        excluded = set(job.get("exclude") or ())
        for v in self.vehicles.values():
            bump = None
            if v["id"] in excluded:
                continue
            if v["status"] == "idle":
                pass
            elif allow_bump and v["status"] in ("to_pickup", "routing") and v["job_id"] and not v.get("fuel_stop"):
                other = self.jobs.get(v["job_id"])
                if not other or other["status"] != "assigned" or other["priority"] == "urgent":
                    continue
                bump = other["id"]
            else:
                continue
            if v["capacity"] < job["weight"] or v["health"] < 25:
                continue
            dead_km = services.haversine(v["lat"], v["lon"], P["lat"], P["lon"]) * 1.25
            trip_km = dead_km + job["est_km"]
            trip_min = trip_km / 62 * 60 + 40
            hours_left = hours.plan_left(hours.load(v))     # 9 h day, 56 h week, 90 h in two weeks
            plan = None
            if job.get("multi_day"):     # two days with a night rest, planned within the driving-time rules
                plan = self.plan_for(v, job, dead_km)
                if not plan:
                    continue
            elif trip_min > hours_left:
                continue
            rng_km = self.range_km(v)
            needs_charge = rng_km < trip_km * 1.15
            if needs_charge and v["energy_type"] == "electric":
                continue  # EVs must make the trip on current charge
            eta = plan["arrive"] if plan else self.sim + dead_km / 62 * 60 + 20 + job["est_km"] / 62 * 60 + 20
            use = VEHICLE_TYPES[v["type"]]["use_per_km"]
            price = PRICES["diesel_eur_l"] if v["energy_type"] == "diesel" else PRICES["electricity_eur_kwh"]
            cost = trip_km * use * price
            waste = (v["capacity"] - job["weight"]) / v["capacity"]  # prefer a right-sized vehicle
            score = dead_km + waste * 25 + (30 if needs_charge else 0) + (40 if bump else 0) \
                + (15 if eta > job["window_end"] else 0)
            out.append({"vehicle": v["id"], "type": v["label"], "driver": v["driver"],
                        "deadhead_km": round(dead_km, 1), "trip_km": round(trip_km, 1),
                        "energy_cost_eur": round(cost, 2), "eta": clock_str(eta),
                        "on_time": eta <= job["window_end"], "capacity_kg": v["capacity"],
                        "range_km": round(rng_km), "driver_hours_left": round(hours_left / 60, 1),
                        "health": v["health"], "bumps_job": bump, "score": round(score, 1), "plan": plan})
        out.sort(key=lambda c: c["score"])
        return out[:limit]

    def assign(self, vid, jid, bump=None):
        v, job = self.vehicles[vid], self.jobs[jid]
        if bump and bump in self.jobs:
            bj = self.jobs[bump]
            bj["status"], bj["vehicle"] = "pending", None
        if v["job_id"] and v["job_id"] != jid and v["job_id"] in self.jobs:
            oj = self.jobs[v["job_id"]]
            if oj["status"] == "assigned":
                oj["status"], oj["vehicle"] = "pending", None
        job["status"], job["vehicle"] = "assigned", vid
        v["job_id"] = jid
        if job.get("transfer_from"):
            target = job["transfer_from"]
        else:
            target = job["pickup"]
        # empty drive to the pickup, for the order's cost (quotes / "this order loses money")
        job["empty_km"] = round(services.haversine(v["lat"], v["lon"], target["lat"], target["lon"]) * 1.25, 1)
        job["vehicle_type"] = v["type"]
        v["job_drive"], v["night_rest_done"] = 0.0, False
        if job.get("multi_day"):
            job["plan"] = self.plan_for(v, job, job["empty_km"])
        self.request_route(v, target["lat"], target["lon"], "to_pickup")

    def _night_rest_due(self, v):
        """A vehicle on a two-day order stops for its 11 h night rest at the planned point, or earlier if the
        driver's daily driving (9 h) or 13 h duty window runs out first. Only one night rest per order."""
        job = self.jobs.get(v["job_id"]) if v.get("job_id") else None
        if not job or not job.get("multi_day") or v.get("night_rest_done"):
            return False
        plan = job.get("plan") or {}
        h = hours.load(v)
        planned = plan.get("rest_after_drive_min")
        return ((planned is not None and v.get("job_drive", 0) >= planned)
                or hours.plan_left(h) <= 0 or self.sim >= h.day_start + hours.DUTY_WINDOW)

    def _start_night_rest(self, v):
        v["resume"], v["status"] = v["status"], "break"
        v["phase_until"] = self.sim + hours.DAILY_REST
        v["night_rest"], v["night_rest_done"] = True, True
        self.jobs[v["job_id"]]["night_rest_at"] = self.sim
        self.add_log("Dispatch Agent", f"{v['id']} driver {v['driver']}: 11 h night rest started on the two-day "
                     f"order {v['job_id']} (EU 561/2006), back on the road at {clock_str(v['phase_until'])}.", "decision")

    def target_of(self, v, st=None):
        """Where a vehicle is heading for status st (default: its current one). None = nowhere."""
        st = st or (v["after_route"] if v["status"] == "routing" else v["status"])
        if st == "to_fuel" and v.get("fuel_stop"):
            return v["fuel_stop"]["station"]
        job = self.jobs.get(v["job_id"]) if v["job_id"] else None
        if st == "to_pickup" and job:
            return job.get("transfer_from") or job["pickup"]
        if st == "to_dropoff" and job:
            return job["dropoff"]
        if st == "to_depot":
            return self.loc(v["home"])
        return None

    # ---------------- fuel and charging stops (Fuel & Cost Agent) ----------------
    def _route_ahead(self, v, target):
        """Sample points of the road still to drive, used to find stations on the way."""
        if v["status"] in MOVING and v["route"]:
            idx = next((i for i, c in enumerate(v["cum"]) if c >= v["pos_km"]), len(v["route"]) - 1)
            pts = v["route"][idx:]
            return pts[::max(1, len(pts) // 40)] + pts[-1:]
        if target:   # no road geometry yet: straight line to the target
            return [(v["lat"] + (target["lat"] - v["lat"]) * f / 8, v["lon"] + (target["lon"] - v["lon"]) * f / 8)
                    for f in range(9)]
        return [(v["lat"], v["lon"])]

    def energy_stop_options(self, v, limit=3):
        """Best stations for a refuel (diesel: cheapest total incl. detour) or charge (EV: nearest by
        detour plus charge time). Only stations the vehicle can still reach are offered."""
        if SAMPLE_ENERGY_DATA and not self.SIMULATED:
            return []                          # the stations and prices are made up: never send a real truck there
        diesel = v["energy_type"] == "diesel"
        use = VEHICLE_TYPES[v["type"]]["use_per_km"] * v["use_mult"]
        rng_km = self.range_km(v)
        pts = self._route_ahead(v, self.target_of(v))
        out = []
        for row in (FUEL_STATIONS if diesel else CHARGERS):
            sid, name, lat, lon = row[:4]
            to_km = services.haversine(v["lat"], v["lon"], lat, lon) * 1.25
            if to_km > rng_km * 0.95:
                continue
            off_km = min(services.haversine(p[0], p[1], lat, lon) for p in pts) * 1.25
            detour_km = round(2 * off_km, 1)
            st = {"id": sid, "name": name, "lat": lat, "lon": lon, "detour_km": detour_km,
                  "near_route": off_km <= NEAR_ROUTE_KM, "sample": SAMPLE_ENERGY_DATA}
            if diesel:
                price = row[4]
                litres = v["tank"] - max(0.0, v["energy"] - to_km * use)
                detour_eur = detour_km * use * price
                st |= {"price_eur_l": price, "litres": round(litres),
                       "cost_eur": round(litres * price + detour_eur, 2),
                       "saving_eur": round(litres * (PRICES["diesel_eur_l"] - price) - detour_eur, 2),
                       "minutes": DIESEL_FILL_MIN}
                st["score"] = st["cost_eur"]
            else:
                kw, price = row[4], row[5]
                kwh = max(0.0, v["tank"] * EV_CHARGE_TO - max(0.0, v["energy"] - to_km * use))
                charge_min = round(kwh / kw * 60 * 1.15) + 5      # charge curve tapers, plus plug-in time
                st |= {"kw": kw, "price_eur_kwh": price, "kwh": round(kwh), "minutes": charge_min,
                       "cost_eur": round(kwh * price, 2)}
                st["score"] = detour_km + charge_min    # minutes lost: detour at ~60 km/h plus charging
            out.append(st)
        near = [s for s in out if s["near_route"]]
        pool = near or out
        pool.sort(key=lambda s: (s["score"], s["detour_km"]))
        return pool[:limit]

    def _suggested_stop(self, v):
        """The station the "Refuel now" / "Charge now" button would add, or None."""
        if not self.can_add_energy_stop(v):
            return None
        opts = self.energy_stop_options(v, limit=1)
        return {k: opts[0][k] for k in opts[0] if k != "score"} if opts else None

    def _count_refuel_saving(self, v, info):
        """When a diesel vehicle fills up at the chosen station: fuel_cost so far counts every litre at the
        national average, so correct it to the station's price for the litres bought, and add the net
        saving (price difference minus the detour fuel, as the agent estimated) to the savings KPI.
        A station dearer than average gives a negative saving, so the figure stays honest."""
        price = info.get("price_eur_l")
        if price is None:
            return
        litres = max(0.0, v["tank"] - v["energy"])
        use = VEHICLE_TYPES[v["type"]]["use_per_km"] * v["use_mult"]
        price_saving = litres * (PRICES["diesel_eur_l"] - price)
        detour_eur = info.get("detour_km", 0) * use * price
        self.kpi["fuel_cost"] -= price_saving
        self.kpi["fuel_savings"] += price_saving - detour_eur
        self.count_report("fuel_saved_eur", round(price_saving - detour_eur, 2),
                          {"vehicle": v["id"], "litres": round(litres), "price_eur_l": price,
                           "average_eur_l": PRICES["diesel_eur_l"], "detour_eur": round(detour_eur, 2),
                           "station": info.get("name")}, sample=bool(info.get("sample", True)))

    def can_add_energy_stop(self, v):
        return (v["energy"] / v["tank"] * 100 < LOW_ENERGY_PCT and not v.get("fuel_stop")
                and (v["status"] in MOVING or v["status"] in ("idle", "routing")))

    def add_energy_stop(self, vid, station_id=None, by=None):
        """One tap from the dashboard: add the suggested (or a chosen) station as the next stop.
        Low risk under the company policy, so it is applied straight away; the vehicle resumes its
        trip after refuelling / charging."""
        with self.lock:
            v = self.vehicles.get(vid)
            if not v:
                return {"ok": False, "error": "unknown vehicle"}
            if v.get("fuel_stop"):
                return {"ok": False, "error": f"{vid} already has a fuel or charging stop"}
            if not self.can_add_energy_stop(v):
                return {"ok": False, "error": f"{vid} can't take a stop right now ({v['status']}, "
                                              f"{round(100 * v['energy'] / v['tank'])}% {v['unit']})"}
            opts = self.energy_stop_options(v)
            st = next((s for s in opts if s["id"] == station_id), None) if station_id else (opts[0] if opts else None)
            if not st:
                return {"ok": False, "error": "no reachable station" if not station_id else "station not offered"}
            resume = v["after_route"] if v["status"] == "routing" else v["status"]
            v["fuel_stop"] = {"station": {"key": st["id"], "name": st["name"], "lat": st["lat"], "lon": st["lon"]},
                              "resume": None if resume == "idle" else resume, "minutes": st["minutes"], "info": st}
            self.request_route(v, st["lat"], st["lon"], "to_fuel")
        if v["energy_type"] == "diesel":
            more = (f"saves about EUR {st['saving_eur']} vs the national average" if st["saving_eur"] >= 0
                    else f"EUR {-st['saving_eur']} above the national average but the only station on the way")
            text = (f"{vid}: refuel stop added at {st['name']} (EUR {st['price_eur_l']}/L, about {st['litres']} L, "
                    f"+{st['detour_km']} km detour; {more}).")
        else:
            text = (f"{vid}: charging stop added at {st['name']} ({st['kw']} kW, about {st['minutes']} min for "
                    f"{st['kwh']} kWh, +{st['detour_km']} km detour).")
        self.add_log("Fleet manager", f"{by or 'Fleet manager'} tapped "
                     f"'{'Refuel' if v['energy_type'] == 'diesel' else 'Charge'} now' for {vid}.", "approval")
        if st["sample"]:
            text += " [Sample data: station and price are made up.]"
        self.add_log("Fuel & Cost Agent", text + " Low risk, applied.", "decision")
        return {"ok": True, "vehicle": vid, "stop": {k: st[k] for k in st if k != "score"}}

    # ---------------- driver phone view ----------------
    DRIVER_ACTIONS = {"arrived": "Arrived", "loaded": "Loaded", "delivered": "Delivered", "break": "Start break"}
    BREAKABLE = ("to_pickup", "to_dropoff", "to_depot", "to_fuel", "idle")   # not while a route is being planned

    def _driver_allowed(self, v):
        st = v["status"]
        return {"arrived": st in MOVING, "loaded": st == "loading", "delivered": st == "unloading",
                "break": st in self.BREAKABLE}

    def driver_view(self, vid):
        """What the driver's phone shows: their vehicle, job, next stop and which buttons work now."""
        with self.lock:
            v = self.vehicles.get(vid)
            if not v:
                return None
            job = self.jobs.get(v["job_id"]) if v["job_id"] else None
            st = v["status"]
            nxt = self.target_of(v)
            if not nxt and job and st == "loading":
                nxt = job.get("transfer_from") or job["pickup"]
            elif not nxt and job and st == "unloading":
                nxt = job["dropoff"]
            hrs = self.hours_view(v)
            what = {"to_pickup": "Pick up", "to_dropoff": "Deliver", "to_fuel": "Refuel / charge",
                    "to_depot": "Return to depot", "loading": "Loading at", "unloading": "Unloading at"}
            return {
                "vehicle": {"id": v["id"], "label": v["label"], "driver": v["driver"], "status": st,
                            "unit": v["unit"], **self.energy_view(v), "gps": self.gps_view(v), "health": v["health"], "fault": v["fault"],
                            "drive_today_h": round(v["drive_today"] / 60, 1),
                            "hours_left_h": round(hrs["drive_left_today_min"] / 60, 2),
                            "since_break_h": round(v["drive_since_break"] / 60, 1)},
                "hours": hrs,
                "job": None if not job else {
                    "id": job["id"], "cargo": job["cargo"], "weight": job["weight"], "priority": job["priority"],
                    "status": job["status"], "pickup": job["pickup"]["name"], "dropoff": job["dropoff"]["name"],
                    "deadline": clock_str(job["window_end"])[-5:], "hazmat": bool(job.get("hazmat"))},
                "next_stop": None if not nxt else {"action": what.get(st if st != "routing" else v["after_route"], "Go to"),
                                                   "name": nxt["name"], "lat": nxt["lat"], "lon": nxt["lon"]},
                "trip": self._trip_info(v),
                "allowed": self._driver_allowed(v),
                "messages": [m for m in self.messages if m["vehicle"] == vid][-10:],
                "clock": clock_str(self.sim), "mode": self.mode,
            }

    # ---------------- delivery photos (backend/photos.py keeps the files) ----------------
    def photo_order(self, vid, job_id=None, limit=10):
        """(order id, error) for a photo from this vehicle's driver: its current order, or an order it delivered."""
        with self.lock:
            v = self.vehicles.get(vid)
            if not v:
                return None, "no vehicle"
            jid = job_id or v.get("job_id")
            job = self.jobs.get(jid) if jid else None
            if not job or (jid != v.get("job_id") and job.get("vehicle") != vid):
                return None, "no order to add photos to"
            if len(job.get("photos") or []) >= limit:
                return None, f"at most {limit} photos per order"
            return jid, None

    def add_photo(self, jid, meta):
        with self.lock:
            job = self.jobs.get(jid)
            if not job:
                return 0
            job.setdefault("photos", []).append(meta)
            if job.get("proof"):
                job["proof"]["photos"] = len(job["photos"])
            return len(job["photos"])

    def driver_action(self, vid, action, by="driver", proof=None, user=None):
        """Arrived / Loaded / Delivered / Start break from the driver's phone. Only valid in the matching
        state. proof (Delivered): {"receiver", "signed", "photos", "damaged", "note"}, kept on the order."""
        damage_note = None
        with self.lock:
            v = self.vehicles.get(vid)
            if not v or action not in self.DRIVER_ACTIONS:
                return {"ok": False, "error": "unknown vehicle or action"}
            if not self._driver_allowed(v)[action]:
                return {"ok": False, "error": f"'{self.DRIVER_ACTIONS[action]}' doesn't fit right now "
                                              f"({v['status'].replace('_', ' ')})."}
            if action == "break":
                v["resume"], v["status"] = (None if v["status"] == "idle" else v["status"]), "break"
                v["phase_until"] = self.sim + BREAK_MIN
                v["drive_since_break"] = 0
                text = f"{vid}: driver {v['driver']} started a {BREAK_MIN} min break."
            elif action == "arrived":
                target = self.target_of(v)
                if self.signal(v) == "ok":
                    pass                            # measured: what the driver says doesn't move the vehicle
                elif v["route"]:
                    v["pos_km"] = v["route_km"]
                    v["lat"], v["lon"] = v["route"][-1][0], v["route"][-1][1]
                elif target:
                    v["lat"], v["lon"] = target["lat"], target["lon"]
                where = target["name"] if target else "the stop"
                self._arrive(v)
                text = f"{vid}: driver {v['driver']} confirmed arrival at {where}."
            else:
                job_id = v["job_id"]
                if action == "delivered" and proof and job_id in self.jobs:
                    p = {"receiver": " ".join(str(proof.get("receiver") or "").split())[:80] or None,
                         "signed": bool(proof.get("signed")),
                         "photos": max(len(self.jobs[job_id].get("photos") or []),
                                       min(20, max(0, int(proof.get("photos") or 0)))),
                         "damaged": bool(proof.get("damaged")),
                         "note": " ".join(str(proof.get("note") or "").split())[:300] or None}
                    self.jobs[job_id]["proof"] = p
                    if p["damaged"]:
                        damage_note = p["note"] or "no details"
                self._finish_phase(v)       # loading -> in transit, unloading -> delivered
                if user and job_id:
                    self.audit(user, f"order.{action}", job_id, vid)
                text = (f"{vid}: driver {v['driver']} confirmed {'loading' if action == 'loaded' else 'delivery'}"
                        f"{f' of {job_id}' if job_id else ''}.")
                if action == "delivered" and job_id in self.jobs and self.jobs[job_id].get("proof", {}).get("receiver"):
                    text = text[:-1] + f", received by {self.jobs[job_id]['proof']['receiver']}."
            status = v["status"]
        self.add_log("Dispatch Agent", text + f" (from the driver app, {by})", "decision")
        if damage_note:
            self.add_log("Fleet manager", f"Driver of {vid} reported something damaged or missing on delivery: "
                         f"\"{damage_note}\"", "alert")
        return {"ok": True, "status": status}

    # ---------------- per-tick update ----------------
    def speed_factor(self, v):
        f = services.weather_speed_factor(self.weather)
        if self.storm and self.sim < self.storm["until"]:
            f = min(f, self.storm["factor"])
        hour = (self.sim % 1440) / 60 if self.SIMULATED else local_time(self.sim).hour
        near_riga = services.haversine(v["lat"], v["lon"], *RIGA) < 22
        if near_riga and (7.5 <= hour <= 9.5 or 16.5 <= hour <= 18.5):
            f *= 0.8  # rush hour in Riga
        for z in self.zones:
            if z["until"] > self.sim and z["id"] not in v["avoid_zones"]:
                if services.haversine(v["lat"], v["lon"], z["lat"], z["lon"]) < z["radius_km"]:
                    f = min(f, z["factor"])
        return f

    def tick(self, dt):
        with self.lock:
            self.sim += dt
            now = self.sim
            self._reset_driver_hours(now)
            self._check_hours()
            for v in list(self.vehicles.values()):
                st = v["status"]
                if not self.SIMULATED:         # live: only a break ends by the clock; the rest is reported by people
                    if st == "break" and now >= v["phase_until"]:
                        self._finish_phase(v)
                elif st in TIMED and now >= v["phase_until"]:
                    self._finish_phase(v)
                elif st in MOVING:
                    self._move(v, dt)
            self.zones = [z for z in self.zones if z["until"] > now]
            if self.storm and now > self.storm["until"]:
                self.add_log("Route Agent", "Storm conditions cleared, normal speeds resumed.")
                self.storm = None
            if self.SIMULATED and not self.projection and (now >= self.next_job_at
                                        or sum(j["status"] == "pending" for j in self.jobs.values()) < 3):
                j = self.new_job()
                self.next_job_at = now + self.rng.randint(25, 50)
                self.add_log("Orchestrator", f"New freight order {j['id']}: {j['weight']:,} kg {j['cargo']} "
                             f"{j['pickup']['name']} -> {j['dropoff']['name']}")
            self._routine_dispatch()
            if now >= self.next_history:
                self.next_history = now + 30
                k = self.kpi
                self.history.append({"t": clock_str(now)[-5:], "cost": round(k["fuel_cost"] + k["energy_cost"], 2),
                                     "delivered": k["delivered"], "late": k["late"]})
                self.history = self.history[-60:]
        if self.periodic_hook:
            self.periodic_hook(self, now)

    def _reset_driver_hours(self, now):
        """Drivers get fresh hours when a new sim day starts, or after an 11 h rest (no driving).
        Simplification: the sim doesn't show the night's rest or the 45 h weekly rest. A new day stands for
        a daily rest, and a new day 5 or more days into a driver's week stands for their weekly rest."""
        day = int(now // 1440)
        new_day = day != self._last_day
        self._last_day = day
        for v in self.vehicles.values():
            rested = v["status"] not in MOVING and now - v.get("last_drive", now) >= DAILY_REST_MIN
            job = self.jobs.get(v["job_id"]) if v.get("job_id") else None
            if new_day and job and job.get("multi_day") and not v.get("night_rest_done"):
                new_day_here = False     # a two-day order takes its real 11 h night rest (_start_night_rest)
            else:
                new_day_here = new_day
            if new_day_here or (rested and (v["drive_today"] or v["drive_since_break"])):
                h = hours.load(v)
                if new_day_here and now - h.week_start >= 5 * 1440:
                    hours.weekly_rest(h, now, hours.WEEKLY_REST)
                else:
                    hours.daily_rest(h, now, hours.DAILY_REST)
                hours.save(v, h)
                v["drive_today"] = 0.0
                v["drive_since_break"] = 0

    def _check_hours(self):
        """Tell dispatch once when a working driver gets close to (or past) a driving-time limit."""
        for v in self.vehicles.values():
            working = v["status"] in MOVING or v["status"] == "routing" or bool(v.get("job_id"))
            st = self.hours_status(v)
            code = st["warning"]["code"] if st["level"] != "ok" and working else None
            if code and code != v.get("h_alert"):
                kind = "alert" if st["level"] in ("now", "over") else "info"
                self.add_log("Dispatch Agent", f"Driving time: {v['id']} driver {v['driver']}. {st['warning']['text']}",
                             kind, extra={"vehicle": v["id"], "hours_code": code})
            v["h_alert"] = code

    def _routine_dispatch(self):
        pending = sorted((j for j in self.jobs.values() if j["status"] == "pending" and not j.get("hold")),
                         key=lambda j: (j["priority"] != "urgent", j["window_end"]))
        done = 0
        for job in pending:
            if done >= 3:
                break
            cands = self.dispatch_candidates(job, limit=1)
            if cands and self.ask_first("assign"):
                open_ = sum(a["state"] == "pending" and a.get("ask_first") == "assign" for a in self.approvals.values())
                if open_ >= 3:          # don't flood the manager; the rest wait in the queue
                    break
                self._propose_assignment(job, cands[0])
                done += 1
            elif cands:
                c = cands[0]
                self.assign(c["vehicle"], job["id"])
                self.kpi["auto_decisions"] += 1
                done += 1
                text = (f"Assigned {job['id']} ({job['weight']:,} kg) to {c['vehicle']} "
                        f"({c['type']}, {c['deadhead_km']} km away, ETA {c['eta'][-5:]}).")
                self.add_log("Dispatch Agent", text, "decision")
                self.record_assignment(text, c["vehicle"], job["id"])

    def _propose_assignment(self, job, c):
        """Ask me first (assignments): the job waits on hold until someone approves or skips it."""
        jid, vid = job["id"], c["vehicle"]
        job["hold"] = True
        self.propose("assign", "Dispatch Agent", f"Assign {jid} to {vid}?",
                     f"{job['weight']:,} kg {job['cargo']}, {job['pickup']['name']} -> {job['dropoff']['name']}. "
                     f"{vid} ({c['type']}) is {c['deadhead_km']} km away, ETA {c['eta'][-5:]}"
                     f"{'' if c['on_time'] else ', late'}.",
                     [{"id": "assign", "label": f"Assign {vid}", "cost_eur": 0},
                      {"id": "skip", "label": "Not now (ask again in 30 min)", "cost_eur": 0}],
                     "assign", task("apply_assignment", jid=jid, vid=vid), fallback="skip")

    def still_waiting(self, jid):
        """The order an approval is about, or None (and a log line) if it no longer waits for a vehicle."""
        j = self.jobs.get(jid)
        if j and j["status"] == "pending":
            return j
        now = "no longer on the board" if not j else f"already {j['status'].replace('_', ' ')}" + (
            f" ({j['vehicle']})" if j.get("vehicle") else "")
        self.add_log("Dispatch Agent", f"{jid} is {now}, so this decision changed nothing.", "alert")

    def _move(self, v, dt):
        spec = VEHICLE_TYPES[v["type"]]
        speed = v["base_speed"] * self.speed_factor(v)
        km = min(speed * dt / 60, v["route_km"] - v["pos_km"])
        v["pos_km"] += km
        v["lat"], v["lon"] = self._point_at(v, v["pos_km"])
        # energy and cost
        mult = v["use_mult"] * (1.2 if v["energy_type"] == "electric" and (self.weather.get("temp_c") or 5) < 0 else 1)
        used = km * spec["use_per_km"] * mult
        v["energy"] = max(0.0, v["energy"] - used)
        k = self.kpi
        k["km"] += km
        if v["energy_type"] == "diesel":
            k["diesel_l"] += used
            k["fuel_cost"] += used * PRICES["diesel_eur_l"]
            k["co2_kg"] += used * CO2["diesel_kg_l"]
        else:
            k["kwh"] += used
            k["energy_cost"] += used * PRICES["electricity_eur_kwh"]
            k["co2_kg"] += used * CO2["electric_kg_kwh"]
        v["odometer"] += km
        v["km_since_service"] += km
        v["trip_km"] += km
        v["drive_since_break"] += dt
        v["drive_today"] += dt
        v["h_drive_week"] = v.get("h_drive_week", 0.0) + dt
        v["last_drive"] = self.sim
        if v.get("job_id"):
            v["job_drive"] = v.get("job_drive", 0.0) + dt
        if self.rng.random() < km * 0.004:
            v["health"] = max(0, v["health"] - 1)
        # arrival
        if v["pos_km"] >= v["route_km"] - 0.01:
            self._arrive(v)
            return
        # two-day order: the 11 h night rest (EU 561/2006)
        if v["status"] in ("to_pickup", "to_dropoff") and self._night_rest_due(v):
            self._start_night_rest(v)
            return
        # driver break (EU 561/2006)
        if v["drive_since_break"] >= BREAK_AFTER_MIN:
            v["resume"], v["status"] = v["status"], "break"
            v["phase_until"] = self.sim + BREAK_MIN
            v["drive_since_break"] = 0
            self.add_log("Dispatch Agent", f"{v['id']} driver {v['driver']} reached 4.5 h driving: "
                         f"mandatory 45 min break started.", "decision")
            return
        # low energy (not while already driving to a chosen station)
        if v["energy"] / v["tank"] < 0.12 and v["status"] != "to_fuel":
            v["resume"], v["status"] = v["status"], "refuel"
            mins = 20 if v["energy_type"] == "diesel" else 40
            v["phase_until"] = self.sim + mins
            what = "refuel stop" if v["energy_type"] == "diesel" else "fast-charge stop"
            self.kpi["auto_decisions"] += 1
            self.add_log("Fuel & Cost Agent", f"{v['id']} below 12% {v['unit']}: scheduled {mins} min {what}.",
                         "decision")
            return
        # rare random breakdown, more likely on poor-health vehicles
        if self.event_hook and self.rng.random() < km * 0.00002 * (1 + (100 - v["health"]) / 25):
            self.event_hook("breakdown", v["id"], source="sensor")

    def _arrive(self, v):
        job = self.jobs.get(v["job_id"]) if v["job_id"] else None
        st = v["status"]
        if st == "to_pickup" and job:
            v["status"], v["phase_until"] = "loading", self.sim + 20
            job["status"] = "loading"
        elif st == "to_dropoff" and job:
            v["status"], v["phase_until"] = "unloading", self.sim + 20
        elif st == "to_fuel" and v.get("fuel_stop"):
            v["status"], v["phase_until"] = "refuel", self.sim + v["fuel_stop"]["minutes"]
            v["resume"] = "fuel_stop"     # marker: _finish_phase routes back to the trip
        elif st == "to_depot":
            if v.get("service_pending"):
                v["status"], v["phase_until"] = "service", self.sim + 60
                v["service_pending"] = False
            else:
                v["status"] = "idle"
        else:
            v["status"] = "idle"
        v["route"], v["cum"] = [], []

    def _finish_phase(self, v):
        st = v["status"]
        job = self.jobs.get(v["job_id"]) if v["job_id"] else None
        if st == "loading" and job:
            job["status"] = "in_transit"
            job.pop("transfer_from", None)
            D = job["dropoff"]
            self.request_route(v, D["lat"], D["lon"], "to_dropoff")
        elif st == "unloading" and job:
            job["status"], job["delivered_at"] = "delivered", self.sim
            self.kpi["delivered"] += 1
            self.kpi["revenue"] += job.get("price_eur", 0)
            if self.sim > job["window_end"]:
                job["late"] = True
                self.kpi["late"] += 1
                self.kpi["penalties"] += PRICES["late_penalty_eur"]
                self.add_log("Dispatch Agent", f"{job['id']} delivered LATE by {v['id']} "
                             f"({int(self.sim - job['window_end'])} min over).", "alert")
            else:
                self.add_log("Dispatch Agent", f"{job['id']} delivered on time by {v['id']} at {job['dropoff']['name']}.")
            v["job_id"], v["status"] = None, "idle"
        elif st == "refuel" and v["resume"] == "fuel_stop":
            stop = v.pop("fuel_stop", None) or {}
            if v["energy_type"] == "diesel":
                self._count_refuel_saving(v, stop.get("info") or {})
            v["energy"] = v["tank"] * (1.0 if v["energy_type"] == "diesel" else EV_CHARGE_TO)
            v["resume"] = None
            name = stop.get("station", {}).get("name", "the station")
            self.add_log("Fuel & Cost Agent", f"{v['id']} {'refuelled' if v['energy_type'] == 'diesel' else 'charged'} "
                         f"at {name}, back on its way." + (" [Sample data]" if stop.get("info", {}).get("sample") else ""))
            resume = stop.get("resume")
            target = self.target_of(v, resume) if resume else None
            if target:
                self.request_route(v, target["lat"], target["lon"], resume)
            else:
                v["status"] = "idle"
        elif st == "break" and v.pop("night_rest", False):
            h = hours.load(v)
            hours.daily_rest(h, self.sim, hours.DAILY_REST)
            hours.save(v, h)
            self.add_log("Dispatch Agent", f"{v['id']} driver {v['driver']}: night rest over, fresh driving day; "
                         f"continuing {v['job_id'] or 'the trip'}.")
            v["status"] = v["resume"] or "idle"
            v["resume"] = None
        elif st in ("break", "refuel"):
            if st == "refuel":
                v["energy"] = v["tank"] * (1.0 if v["energy_type"] == "diesel" else EV_CHARGE_TO)
            v["status"] = v["resume"] or "idle"
            v["resume"] = None
        elif st == "service":
            v["status"], v["km_since_service"], v["health"] = "idle", 0, 100
            v["use_mult"], v["fault"] = 1.0, None
            for p in self.service_plans.values():
                if p["vehicle_id"] == v["id"] and not p["due_date"]:
                    self.service_done(p, round(v["odometer"]), self.today(), "Maintenance Agent")
            self.add_log("Maintenance Agent", f"{v['id']} service complete, health 100%.")
        elif st == "broken":
            v["health"], v["fault"] = max(v["health"], 80), None
            v.pop("fuel_stop", None)      # a planned fuel stop is dropped; the button comes back if still low
            v["resume"] = None
            self.add_log("Maintenance Agent", f"{v['id']} repaired and back in service.")
            if job and job["vehicle"] == v["id"]:
                t = job["pickup"] if job["status"] == "assigned" else job["dropoff"]
                if job["status"] != "assigned":
                    job["status"] = "in_transit"
                self.request_route(v, t["lat"], t["lon"], "to_pickup" if job["status"] == "assigned" else "to_dropoff")
            else:
                v["job_id"], v["status"] = None, "idle"
        else:
            v["status"] = "idle"

    # ---------------- trip summary for the vehicle popup ----------------
    def _trip_info(self, v):
        """Where the vehicle is heading, how far is left and whether its job will make the deadline.
        ETA uses the current speed (weather, traffic) plus 20 min loading / unloading, like dispatch does.
        counted_from: for a live vehicle without a fresh position, what the estimate starts from; else None."""
        st, job = v["status"], (self.jobs.get(v["job_id"]) if v["job_id"] else None)
        counted_from = {"never": "depot", "no_signal": "last position"}.get(self.signal(v))
        spd = max(25.0, v["base_speed"] * self.speed_factor(v))
        t = self.sim + (max(0.0, v["phase_until"] - self.sim) if st in TIMED else 0.0)
        leg = (v["route_km"] - v["pos_km"]) if v["route"] else None   # km left on the current route

        def km_to(p):
            return leg if leg is not None else services.haversine(v["lat"], v["lon"], p["lat"], p["lon"]) * 1.25

        if not job:
            if st == "to_depot" or v.get("after_route") == "to_depot":
                home = self.loc(v["home"])
                km = km_to(home)
                return {"destination": home["name"], "remaining_km": round(km), "eta": clock_str(t + km / spd * 60)[-5:],
                        "counted_from": counted_from}
            return None
        if job["status"] == "assigned":           # still driving to the pickup (or a breakdown hand-over)
            target = job.get("transfer_from") or job["pickup"]
            first = km_to(target)
            remaining = first + job["est_km"]
            eta = t + first / spd * 60 + 20 + job["est_km"] / spd * 60 + 20
        else:                                     # loading, in transit or unloading at the drop-off
            target = job["dropoff"]
            if st == "loading":
                remaining = job["est_km"]
            elif st == "unloading":
                remaining = 0.0
            else:
                remaining = km_to(target)
            eta = t + remaining / spd * 60 + (0 if st == "unloading" else 20)
        two_day = bool(job.get("multi_day"))
        if two_day and not v.get("night_rest_done"):
            eta += hours.DAILY_REST                # the night rest is still ahead
        when = (lambda m: clock_str(m)) if two_day else (lambda m: clock_str(m)[-5:])
        return {"destination": target["name"], "remaining_km": round(remaining),
                "eta": when(eta), "deadline": when(job["window_end"]), "multi_day": two_day,
                "night_rest": "now" if v.get("night_rest") else ("done" if v.get("night_rest_done") else
                                                                  ("ahead" if two_day else None)),
                "on_time": eta <= job["window_end"], "late_min": max(0, round(eta - job["window_end"])),
                "cargo": job["cargo"], "weight": job["weight"], "priority": job["priority"],
                "pickup": job["pickup"]["name"], "dropoff": job["dropoff"]["name"],
                "customer_notified": job["customer_notified"], "counted_from": counted_from}

    # ---------------- problems for "Needs you" ----------------
    def problems(self):
        """One card per broken-down vehicle: the deliveries it affects and a suggested fix (approve the waiting
        decision, send the best free vehicle, or wait for the repair). No money in it. Call under self.lock.
        Live: nobody knows when the repair is ready (ready_at None). late_if_wait then means: late even if it could
        leave now, and there is no number of minutes."""
        out, live = [], not self.SIMULATED
        for v in self.vehicles.values():
            if v["status"] != "broken":
                continue
            vid, ready = v["id"], self.sim if live else v.get("phase_until") or self.sim
            jobs = [j for j in self.jobs.values() if j["status"] != "delivered" and (
                j.get("vehicle") == vid or (j.get("affected_by") == vid and j.get("vehicle") is None)
                or (v.get("job_id") == j["id"] and j.get("vehicle") in (None, vid)))]
            deliveries = []
            for j in jobs:
                on_board = bool(j.get("transfer_from")) or j["status"] in ("loading", "in_transit")
                km = (services.haversine(v["lat"], v["lon"], j["dropoff"]["lat"], j["dropoff"]["lon"]) if on_board else
                      services.haversine(v["lat"], v["lon"], j["pickup"]["lat"], j["pickup"]["lon"]) + j["est_km"] / 1.25)
                eta_wait = ready + km * 1.25 / 62 * 60 + 20
                deliveries.append({
                    "id": j["id"], "pickup": j["pickup"]["name"], "dropoff": j["dropoff"]["name"],
                    "deadline": clock_str(j["window_end"])[-5:], "cargo_on_board": on_board,
                    "waiting_for_vehicle": j.get("vehicle") is None,
                    "late_if_wait": eta_wait > j["window_end"],
                    "late_min_if_wait": None if live else max(0, round(eta_wait - j["window_end"]))})
            fix = None
            appr = next((a for a in self.approvals.values() if a["state"] == "pending"
                         and a["title"].startswith(f"Breakdown of {vid} ")), None)
            if appr:
                opt = next((o for o in appr["options"] if o["id"] == appr["recommended"]), None)
                fix = {"text": f"Approve the AI team's plan: {opt['label'] if opt else 'see the options'}.",
                       "action": "approval", "id": appr["id"], "label": "Review"}
            else:
                waiting = next((self.jobs[d["id"]] for d in deliveries if d["waiting_for_vehicle"]), None)
                cands = self.dispatch_candidates(waiting, origin=waiting.get("transfer_from"), limit=3) if waiting else []
                best = next((c for c in cands if c["on_time"]), cands[0] if cands else None)
                if best:
                    fix = {"text": f"Send {best['vehicle']} for {waiting['id']}: {best['deadhead_km']} km away, ETA "
                                   f"{best['eta'][-5:]}, {'on time' if best['on_time'] else 'late'}.",
                           "action": "assign", "id": waiting["id"], "vehicle": best["vehicle"],
                           "label": f"Send {best['vehicle']}"}
                elif any(d["late_if_wait"] for d in deliveries):
                    fix = {"text": "No free vehicle can take over right now. Tell the customer about the delay, or "
                                   "free a vehicle by moving a less urgent order.", "action": None}
                elif live:
                    fix = {"text": f"Nobody knows yet how long the repair takes: call {v['driver']}. Press Back in use when "
                                   f"{vid} drives again.", "action": None}
                elif deliveries:
                    fix = {"text": f"Wait for the repair (ready about {clock_str(ready)[-5:]}); the deliveries "
                                   "are still on time.", "action": None}
                else:
                    fix = {"text": f"No delivery affected. Repair ready about {clock_str(ready)[-5:]}.", "action": None}
            out.append({"key": f"breakdown-{vid}", "kind": "breakdown", "vehicle": vid,
                        "title": f"{vid} broke down", "fault": v.get("fault"), "ready_at": None if live else clock_str(ready)[-5:],
                        "deliveries": deliveries, "fix": fix})
        return out

    # ---------------- snapshot for the dashboard ----------------
    def snapshot(self, log_after=0):
        with self.lock:
            vs = []
            for v in self.vehicles.values():
                remaining, plans = [], self.service_view(v)
                due = self.km_to_service(v, plans)
                at = v if self.SIMULATED else v.get("gps") or {"lat": None, "lon": None}     # where it is shown
                if v["status"] in MOVING and v["route"] and at["lat"] is not None:
                    idx = next((i for i, c in enumerate(v["cum"]) if c >= v["pos_km"]), len(v["route"]) - 1)
                    pts = v["route"][idx:]
                    step = max(1, len(pts) // 80)
                    remaining = [[round(p[0], 5), round(p[1], 5)] for p in pts[::step]] + ([pts[-1]] if pts else [])
                vs.append({k: v[k] for k in ("id", "type", "label", "driver", "status", "job_id", "health",
                                             "capacity", "unit", "fault")} | {
                    **{k2: None if at[k2] is None else round(at[k2], 5) for k2 in ("lat", "lon")},
                    "gps": self.gps_view(v), **self.energy_view(v),
                    "service_due_km": None if due is None else round(due), "service_plans": plans,
                    "drive_today_h": round(v["drive_today"] / 60, 1),
                    "since_break_h": round(v["drive_since_break"] / 60, 1),
                    "hours": self.hours_view(v),
                    "odometer": round(v["odometer"]) if self.SIMULATED or v.get("odo_known") else None,
                    "route": remaining, "trip": self._trip_info(v),
                    "energy_stop": self._suggested_stop(v),
                    "fuel_stop": v["fuel_stop"]["station"]["name"] if v.get("fuel_stop") else None,
                    "fuel_stop_sample": bool(v.get("fuel_stop") and v["fuel_stop"]["info"].get("sample")),
                    "route_source": v["route_source"] if remaining else None,
                    "traffic_delay_min": v["traffic_delay_min"] if remaining else 0,
                    "dims": {k2: v[k2] for k2 in ("height_m", "width_m", "length_m", "weight_kg", "axles")},
                    "speed_factor": round(self.speed_factor(v), 2) if v["status"] in MOVING else None,
                    "night_rest": bool(v.get("night_rest"))})
            k = dict(self.kpi)
            k["on_time_pct"] = round(100 * (k["delivered"] - k["late"]) / k["delivered"]) if k["delivered"] else 100
            k["total_cost"] = round(k["fuel_cost"] + k["energy_cost"] + k["penalties"] + k["repairs"], 2)
            k["cost_per_km"] = round((k["fuel_cost"] + k["energy_cost"]) / k["km"], 3) if k["km"] > 1 else 0
            k["revenue"] = round(k["revenue"], 2)
            k["profit"] = round(k["revenue"] - k["total_cost"], 2)
            for key in ("km", "diesel_l", "kwh", "fuel_cost", "energy_cost", "co2_kg", "fuel_savings"):
                k[key] = round(k[key], 1)
            k["costs_known"] = self.SIMULATED
            if not self.SIMULATED:         # nobody measures what real vehicles use: "not known", never 0, and no profit = revenue
                k |= dict.fromkeys(NOT_MEASURED)
            status_counts = {}
            for v in self.vehicles.values():
                status_counts[v["status"]] = status_counts.get(v["status"], 0) + 1
            return {
                "clock": clock_str(self.sim), "sim": self.sim, "mode": self.mode, "speed": self.speed, "paused": self.paused,
                "vehicles": vs,
                "jobs": [j | {"window_end_str": clock_str(j["window_end"]) if j.get("multi_day")
                              else clock_str(j["window_end"])[-5:]}
                         for j in self.jobs.values() if j["status"] != "delivered"],
                "kpi": k, "status_counts": status_counts,
                "weather": self.weather, "storm": self.storm,
                "zones": [{k2: z[k2] for k2 in ("id", "lat", "lon", "radius_km", "label")} for z in self.zones],
                "approvals": [a for a in self.approvals.values() if a["state"] == "pending"],
                "problems": self.problems(),
                "log": [e for e in self.log if e["id"] > log_after][-120:],
                "history": self.history if self.SIMULATED else [h | {"cost": None} for h in self.history], "prices": PRICES, "routing": dict(services.stats),
                "map": services.routing_info(),
            }

    # ---------------- background loop ----------------
    def catch_up(self, until):
        """Live, after the app was off: what the clock alone does (breaks end, rests, new days), each at its own time.
        Nobody drives and nothing is assigned in that time, because nobody told the app about it."""
        with self.lock:
            days = range(int(self.sim // 1440) + 1, int(until // 1440) + 1)
            at = {d * 1440 for d in days} | {v["phase_until"] for v in self.vehicles.values() if v["status"] == "break"} \
                | {v["last_drive"] + DAILY_REST_MIN + 0.001 for v in self.vehicles.values()}
            for t in sorted(t for t in at if self.sim < t < until) + [until]:
                self.sim = max(self.sim, t)
                self._reset_driver_hours(self.sim)
                for v in self.vehicles.values():
                    if v["status"] == "break" and self.sim >= v["phase_until"]:
                        self._finish_phase(v)

    def run_forever(self):
        last = time.time()
        while not self.stopped:
            time.sleep(0.5)
            now = time.time()
            real_dt, last = now - last, now
            if now - self.weather_real_at > 900:
                self.weather_real_at = now
                threading.Thread(target=self._refresh_weather, daemon=True).start()
            with self.lock:              # checked under the lock: once someone has paused, no tick is still on its way
                if self.stopped:         # the last save is done or on its way
                    break
                if not self.SIMULATED:
                    if (dt := live_now() - self.sim) > 0:
                        self.tick(dt)
                elif not self.paused:
                    self.tick(min(real_dt, 2.0) * self.speed)

    def _refresh_weather(self):
        w = services.get_weather()
        with self.lock:
            self.weather = w


# ---------------- what an approval, Undo or Redo of an assignment does ----------------
@a_task
def apply_assignment(w, choice, jid, vid):
    """Ask me first (assignments): assign it, or "skip"."""
    with w.lock:
        j = w.still_waiting(jid)
        if not j:
            return
        j["hold"] = False
        if choice != "assign":
            j["hold"], j["hold_until"] = True, w.sim + 30     # asked again in 30 min
            return
        cands = w.dispatch_candidates(j, limit=100)
        pick = next((x for x in cands if x["vehicle"] == vid), cands[0] if cands else None)
        if not pick:
            w.add_log("Dispatch Agent", f"No vehicle can take {jid} any more; it stays in the queue.", "alert")
            return
        w.assign(pick["vehicle"], jid)
        text = f"Assigned {jid} to {pick['vehicle']} (approved)."
        w.add_log("Dispatch Agent", text, "decision")
        w.record_assignment(text, pick["vehicle"], jid)


def before_pickup(w, vid, jid):
    v, job = w.vehicles.get(vid), w.jobs.get(jid)
    return bool(v and job and job["status"] == "assigned" and job["vehicle"] == vid and v["job_id"] == jid
                and not v.get("fuel_stop"))


@a_task
@undo_while(before_pickup)
def undo_assignment(w, vid, jid):
    """Only while the vehicle is still on its way to the pickup."""
    if not before_pickup(w, vid, jid):
        return None
    v, job = w.vehicles[vid], w.jobs[jid]
    job["status"], job["vehicle"] = "pending", None
    job.setdefault("exclude", []).append(vid)
    v["job_id"], v["status"], v["after_route"] = None, "idle", None
    v["route"], v["cum"], v["route_km"], v["pos_km"] = [], [], 0.0, 0.0
    v["route_token"] += 1           # a route still being calculated is ignored
    return f"{jid} is back in the queue and won't be given to {vid} again; {vid} stops and waits."


@a_task
def redo_assignment(w, vid, jid):
    """Give the order to the same vehicle again, if both are still free for it."""
    v, job = w.vehicles.get(vid), w.jobs.get(jid)
    if not job:
        return False, f"{jid} is no longer on the board."
    if job["status"] != "pending":
        return False, (f"{jid} has been given to {job['vehicle']} meanwhile." if job.get("vehicle")
                       else f"{jid} is {job['status'].replace('_', ' ')} now.")
    if not v:
        return False, f"{vid} is no longer in the fleet."
    if v["status"] != "idle" or v.get("job_id"):
        return False, f"{vid} is busy now ({v['status'].replace('_', ' ')}{', ' + v['job_id'] if v.get('job_id') else ''})."
    excl = job.get("exclude") or []
    job["exclude"] = [x for x in excl if x != vid]
    cands = w.dispatch_candidates(job, origin=job.get("transfer_from"), limit=100)
    if not any(c["vehicle"] == vid for c in cands):
        job["exclude"] = excl
        return False, f"{vid} can't take {jid} any more (driver hours, range, health or size)."
    job["hold"] = False
    w.assign(vid, jid)
    return True, f"{jid} is given to {vid} again."
