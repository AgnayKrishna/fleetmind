"""A company's running day as JSON, so a restart goes on where it stopped. No database here: db.Store saves and loads it.

Orders and approvals have their own tables. The rest of a World is saved in parts (pack), so only the parts that
changed are written: "main" (clock, KPIs, zones, counters, ...), "vehicles", "log", "messages", "actions", and one
"route:<vehicle>" for each vehicle on the road. Left out on purpose: weather (read again at the start) and settings,
users and company memory (they have their own tables).

Changed the meaning of something saved? Raise FORMAT and convert the older parts in restore(). A new vehicle field
needs nothing: it gets the value a new vehicle has.
"""
import json
import random

from .data import DEPOTS, LOCATIONS, PRICES
from .sim import MOVING, World, clock_str, is_task, live_now
from .words import count

FORMAT = 1
KEEP_DELIVERED_MIN = 1440        # delivered orders of the last 24 h come back; older ones stay in the database
LOG_LINES = 200
MAIN = ("mode", "_last_day", "speed", "paused", "depots", "zones", "storm", "kpi", "history", "seq", "next_job_at",
        "next_history")


def _json(x):
    return json.dumps(x, default=lambda o: sorted(o) if isinstance(o, (set, frozenset)) else str(o))


def plain(x, *tasks):
    """A copy without functions: a task that isn't data can't be saved."""
    return x | {k: x.get(k) if is_task(x.get(k)) else None for k in tasks}


def pack(w):
    """{part: JSON} of the world now, without the routes. Call under w.lock."""
    keep = [j["id"] for j in w.jobs.values() if j["status"] != "delivered" or j.get("sample")
            or (j.get("delivered_at") or 0) >= w.sim - KEEP_DELIVERED_MIN]
    main = {k: getattr(w, k) for k in MAIN} | {
        "jobs": keep, "places": {k: p for k, p in w.locations.items() if LOCATIONS.get(k) != p},
        "next_scan": getattr(w.team, "next_scan", None), "anomaly_at": getattr(w.team, "anomaly_at", None)}
    return {"main": _json(main), "log": _json(list(w.log)[-LOG_LINES:]), "messages": _json(list(w.messages)),
            "vehicles": _json([{k: x for k, x in v.items() if k not in ("route", "cum")} for v in w.vehicles.values()]),
            "actions": _json([plain(a, "undo", "redo") for a in w.actions.values()])}


def restore(run, load_orders, approvals, mode, seed=7):
    """(world, names of parts that could not be read). run: what db.Store.take_over returned. load_orders(ids) -> orders.
    Raises if the clock or the vehicles can't be read; then see start_over()."""
    if run["format"] != FORMAT:
        raise ValueError(f"saved in format {run['format']}, this version reads {FORMAT}")
    parts, bad = run["parts"], []

    def read(name, default):
        try:
            return json.loads(parts[name]) if name in parts else default
        except ValueError:
            bad.append(name)
            return default

    main, vehicles = json.loads(parts["main"]), json.loads(parts["vehicles"])
    if main["mode"] != mode:
        raise ValueError(f"saved as a {main['mode']} company")
    w = World(mode=mode, build=False, start=run["sim"])
    w.rng = random.Random(f"{seed}:{run['sim']}")
    for k in MAIN:
        setattr(w, k, getattr(w, k) | main[k] if k in ("kpi", "seq") else main[k])
    w.locations |= {k: tuple(p) for k, p in main["places"].items()}
    w.depots += [d for d in DEPOTS if d not in w.depots]
    for v in vehicles:
        route = read(f"route:{v['id']}", [])
        w.vehicles[v["id"]] = w._vehicle(v["id"], v["type"], v["home"], v["driver"], random.Random(0)) | v | {
            "avoid_zones": set(v["avoid_zones"]), "route": route, "cum": w._cum(route) if route else []}
    w.log.extend(read("log", []))
    w.messages.extend(read("messages", []))
    for a in read("actions", []):
        a = plain(a, "undo", "redo")
        w.actions[a["id"]] = a | {"reversible": bool(a["undo"])}      # honest: no Undo button without an undo
    w.jobs = load_orders(main["jobs"])
    w.approvals = {a["id"]: a for a in approvals}
    w.saved_scan = (main["next_scan"], main["anomaly_at"])      # the AgentTeam takes these over (Tenant)
    if mode == "live":
        w.catch_up(live_now())
    _loose_ends(w)
    return w, bad


def _loose_ends(w):
    """Things that were still being worked out when the app stopped."""
    tasks = [a["apply"] for a in w.approvals.values()]
    asked = {t["args"].get("jid") for t in tasks} | {t["args"]["vid"] for t in tasks if t["do"] == "apply_service"}
    for j in w.jobs.values():
        if j.pop("deciding", None) and j["id"] not in asked and j["status"] == "pending":
            j["hold"] = False
            w.add_log("Dispatch Agent", f"{j['id']}: the app restarted before there was a decision; it is back in the queue.",
                      "alert")
    for v in w.vehicles.values():
        if v.get("service_proposed") and v["id"] not in asked:
            v["service_proposed"] = False
        if v["job_id"] and v["job_id"] not in w.jobs:
            v["job_id"] = None
            if v["status"] in ("loading", "unloading"):
                v["status"] = "idle"
        if v["status"] == "routing" or (v["status"] in MOVING and not v["route"]):
            ask_route(w, v, v["after_route"] if v["status"] == "routing" else v["status"], v.get("route_pick", 0))


def ask_route(w, v, heading, pick=0):
    """Calculate the route again, from where the vehicle is. It waits (idle) if it has nowhere to go."""
    t = w.target_of(v, heading)
    if t:
        w.request_route(v, t["lat"], t["lon"], heading, alternatives=bool(pick), pick=pick)
    else:
        v["status"], v["after_route"] = "idle", None


def start_over(w, orders, approvals):
    """The saved day can't be read: put the orders and approvals back into a fresh world. The vehicles stand at their
    depots; one that had an order keeps it and goes on from there. Returns the orders whose vehicle is gone."""
    lost = []
    if orders:
        w.jobs = orders                          # instead of the sample orders of a new simulation
    w.approvals = {a["id"]: a for a in approvals}
    for j in w.jobs.values():
        if j["status"] == "delivered":
            w.kpi["delivered"] += 1
            w.kpi["revenue"] += j.get("price_eur") or 0
            w.kpi["late"] += bool(j.get("late"))
            w.kpi["penalties"] += PRICES["late_penalty_eur"] * bool(j.get("late"))
        elif j["status"] != "pending":
            v = w.vehicles.get(j["vehicle"])
            if not v or v["job_id"]:
                lost.append(j["id"])
                j["status"], j["vehicle"], j["hold"] = "pending", None, False
                continue
            v["job_id"] = j["id"]
            if j["status"] == "loading":
                v["status"], v["phase_until"] = "loading", w.sim + 20
            else:
                ask_route(w, v, "to_pickup" if j["status"] == "assigned" else "to_dropoff")
    _loose_ends(w)
    return lost


def summary(w, off_min=None):
    n = sum(j["status"] != "delivered" for j in w.jobs.values())
    text = (f"The app restarted. {count(len(w.vehicles), 'vehicle')}, {count(n, 'open order')} and "
            f"{count(len(w.approvals), 'waiting approval')} "
            f"are as they were at {clock_str(w.sim - (off_min or 0))}.")
    if off_min and off_min >= 1:
        text += f" It was off for {round(off_min)} min: nothing that happened in that time is known here."
    return text
