"""What-if simulator: "what if truck X breaks down?" or "what if this order is added?".

Nothing real changes. The live world is copied (under its lock, for a moment), and the copy is run
forward twice from the same starting point: once as it is (the baseline) and once with the change.
Comparing the two shows which deliveries become late (or later) and what it costs.

How the copies run (simplifications, said in the answer too):
- straight-line routes with a road factor (no routing API calls), same in both runs, so the
  difference between the runs is fair even where the absolute times are rough;
- no new random orders, no random breakdowns, no agent decisions (approvals stay as they are);
  routine dispatch keeps assigning waiting orders, as if every proposal were approved;
- a breakdown: an order not yet loaded goes back to the queue for another vehicle; a load
  already on board waits for the repair and then carries on.
"""
import copy
import random
import threading
from collections import deque

from . import services
from .data import PRICES
from .sim import World, clock_str

HORIZON_MIN = 16 * 60          # look up to 16 h ahead
MULTI_DAY_HORIZON_MIN = 40 * 60   # an added two-day order: up to 40 h (two driving days and the night rest)
STEP_MIN = 2.0
DEFAULT_REPAIR_MIN = 150       # typical roadside repair in the sim's fault list, plus waiting for the mechanic
DEFAULT_REPAIR_EUR = 400       # typical repair (the sim's faults cost 120-600) ...
SKIP = ("lock", "router", "periodic_hook", "event_hook", "rng", "log", "actions", "approvals", "messages",
        "memory", "history", "_ctx", "autonomy_events", "report_events", "audit_events", "team")


class _SyncRouter:
    def submit(self, fn):
        fn()


def clone(world, seed=1):
    """A private copy of the world that runs on its own, with straight-line routes and no side effects."""
    with world.lock:
        state = copy.deepcopy({k: v for k, v in world.__dict__.items() if k not in SKIP})
    w = World.__new__(World)
    w.__dict__.update(state)
    w.lock = threading.RLock()
    w.router = _SyncRouter()
    w.periodic_hook = w.event_hook = w.team = None
    w.rng = random.Random(seed)
    w.log = deque(maxlen=50)
    w.actions, w.approvals, w.messages, w.memory, w.history = {}, {}, deque(maxlen=10), [], []
    w._ctx, w.autonomy_events = threading.local(), deque(maxlen=10)    # a copy's decisions are not counted
    w.report_events, w.audit_events = deque(maxlen=10), []
    w.projection = True
    if world.mode == "live":           # nobody knows when these are ready: the copy doesn't count on them
        for v in w.vehicles.values():
            if v["status"] in ("broken", "service"):
                v["phase_until"] = float("inf")
    w.SIMULATED = True                 # a copy of a live company drives by itself too, to look ahead
    w.ask_first_kinds = set()          # as if the manager approved what the AI team proposes

    def request_route(v, lat, lon, next_status, alternatives=False, pick=0):
        v["route_token"] += 1
        a, b = (v["lat"], v["lon"]), (lat, lon)
        # a road route saved earlier if there is one (no network call in a what-if), else a straight line
        w.set_route(v, (services.osrm_cached(a, b) or [services._straight_route(a, b)])[0])
        v["status"], v["after_route"] = next_status, next_status
    w.request_route = request_route
    # vehicles still waiting for a route in the real world: route them now in the copy
    for v in w.vehicles.values():
        if v["status"] == "routing":
            t = w.target_of(v, v["after_route"])
            if t:
                request_route(v, t["lat"], t["lon"], v["after_route"])
            else:
                v["status"] = "idle"
    return w


def _cost(w):
    k = w.kpi
    return {"energy": k["fuel_cost"] + k["energy_cost"], "repairs": k["repairs"]}


def advance(w, tracked, start, horizon=HORIZON_MIN):
    """Run the copy forward until every tracked order is delivered or the horizon ends."""
    while w.sim - start < horizon:
        w.tick(STEP_MIN)
        if all(w.jobs[j]["status"] == "delivered" for j in tracked if j in w.jobs):
            break


def extend(w, until):
    """Keep a copy running to the same end time as the other one, so their costs cover the same hours."""
    while w.sim < until - 1e-6:
        w.tick(min(STEP_MIN, until - w.sim))


def results(w, tracked, c0):
    """Per order: delivered when, late by how much. Costs since c0 (the moment of copying), so a scenario's
    own costs (a repair) count too."""
    out = {}
    for jid in tracked:
        j = w.jobs.get(jid)
        if not j:
            continue
        done = j["status"] == "delivered"
        at = j.get("delivered_at") if done else None
        late_min = max(0, round((at if done else w.sim) - j["window_end"])) if (done or w.sim > j["window_end"]) else 0
        out[jid] = {"id": jid, "delivered": done, "at": at, "late": late_min > 0, "late_min": late_min,
                    "vehicle": j.get("vehicle"), "deadline": clock_str(j["window_end"])[-5:],
                    "dropoff": j["dropoff"]["name"], "pickup": j["pickup"]["name"], "priority": j["priority"]}
    c1 = _cost(w)
    late = sum(o["late"] for o in out.values())
    return {"jobs": out, "until": w.sim, "energy_eur": c1["energy"] - c0["energy"],
            "repairs_eur": c1["repairs"] - c0["repairs"], "penalties_eur": late * PRICES["late_penalty_eur"]}


def _break_down(w, vid, repair_min, repair_eur):
    v = w.vehicles[vid]
    v["status"], v["fault"] = "broken", "What-if breakdown"
    v["phase_until"] = w.sim + repair_min
    v["route"], v["cum"], v["route_km"], v["pos_km"] = [], [], 0.0, 0.0
    v["resume"] = None
    v.pop("fuel_stop", None)
    w.kpi["repairs"] += repair_eur + PRICES["tow_eur"]
    job = w.jobs.get(v["job_id"]) if v["job_id"] else None
    if job and job["status"] == "assigned":          # not loaded yet: another vehicle can take it
        job["status"], job["vehicle"] = "pending", None
        job.setdefault("exclude", []).append(vid)
        v["job_id"] = None
        return job["id"], "back to the queue for another vehicle"
    if job:
        return job["id"], f"load on board waits for the repair ({repair_min} min)"
    return None, None


def suggest_fix(world, kind, scenario, late_rows, late_after, repair_min, start, horizon, tracked, scen_jobs):
    """A suggested fix for a what-if that makes deliveries late. For a breakdown with the load on board, a
    replacement vehicle takes the load over at the breakdown site; that is run on a third copy, so the answer
    says how many deliveries would still be late with the fix."""
    if kind == "breakdown":
        jid = scenario.get("job")
        if jid and scen_jobs.get(jid, {}).get("late") is False and not late_rows:
            return {"text": f"Nothing to do: {jid} is still delivered on time.", "verified": True,
                    "late_after_fix": late_after}
        fix_w = clone(world)
        _break_down(fix_w, scenario["vehicle"], repair_min, DEFAULT_REPAIR_EUR)
        vid = scenario["vehicle"]
        job = fix_w.jobs.get(jid) if jid else None
        if job and job["status"] in ("loading", "in_transit"):      # load on board: hand it over at the site
            v = fix_w.vehicles[vid]
            job["transfer_from"] = {"key": "BREAKDOWN", "name": f"breakdown site of {vid}", "lat": v["lat"], "lon": v["lon"]}
            job["status"], job["vehicle"] = "pending", None
            job.setdefault("exclude", []).append(vid)
            v["job_id"] = None
            cands = fix_w.dispatch_candidates(job, origin=job["transfer_from"], limit=5)
            best = next((c for c in cands if c["on_time"]), cands[0] if cands else None)
            if best:
                fix_w.assign(best["vehicle"], jid)
                advance(fix_w, tracked, start, horizon)
                res = results(fix_w, tracked, _cost(fix_w))
                after = sum(o["late"] for o in res["jobs"].values())
                return {"text": f"Send {best['vehicle']} to take over {jid}'s load at the breakdown site "
                                f"({best['deadhead_km']} km away).", "vehicle": best["vehicle"], "job": jid,
                        "verified": True, "late_after_fix": after,
                        "result": f"With this fix: {after} late instead of {late_after}."}
            return {"text": f"No free vehicle could take over {jid}'s load. Tell the customer about the delay early.",
                    "verified": False}
        if late_rows:
            r = late_rows[0]
            return {"text": f"{r['id']} is late even with another vehicle. Tell the customer about the delay early, "
                            f"or free a vehicle by moving a less urgent order.", "verified": False}
        return None
    if late_rows:
        n = len(late_rows)
        return {"text": f"Taking this order now makes {n} other deliver{'y' if n == 1 else 'ies'} later. Offer the "
                        "customer a later pickup or deadline, or take it on a less busy day.", "verified": False}
    return None


def what_if(world, kind, vehicle=None, repair_min=DEFAULT_REPAIR_MIN, pickup=None, dropoff=None, weight=None,
            urgent=False, horizon=HORIZON_MIN):
    """kind 'breakdown' (vehicle, repair_min) or 'order' (pickup, dropoff, weight, urgent).
    Returns {"ok": False, "error"} or the comparison. Never changes `world`."""
    if kind == "breakdown":
        if vehicle not in world.vehicles:
            return {"ok": False, "error": "unknown vehicle"}
        if world.vehicles[vehicle]["status"] in ("broken", "service"):
            return {"ok": False, "error": f"{vehicle} is already off the road"}
        repair_min = max(15, min(int(repair_min), 24 * 60))
    elif kind == "order":
        if pickup not in world.locations or dropoff not in world.locations or pickup == dropoff:
            return {"ok": False, "error": "pick two different known places"}
        if not weight or not 1 <= int(weight) <= 40000:
            return {"ok": False, "error": "weight must be 1 to 40000 kg"}
    else:
        return {"ok": False, "error": "kind must be breakdown or order"}

    base_w = clone(world)
    scen_w = clone(world)
    start, c0 = base_w.sim, _cost(base_w)
    tracked = [j["id"] for j in base_w.jobs.values() if j["status"] != "delivered"]
    scenario = {"kind": kind, "at": clock_str(start)}
    if kind == "breakdown":
        jid, what = _break_down(scen_w, vehicle, repair_min, DEFAULT_REPAIR_EUR)
        scenario |= {"vehicle": vehicle, "repair_min": repair_min, "job": jid, "job_effect": what,
                     "text": f"{vehicle} breaks down now and is repaired in {repair_min} min"}
        scen_tracked = tracked
    else:
        new = scen_w.new_job(urgent=bool(urgent), pickup=pickup, dropoff=dropoff, weight=int(weight))
        scenario |= {"order": new["id"], "pickup": new["pickup"]["name"], "dropoff": new["dropoff"]["name"],
                     "weight": new["weight"], "urgent": bool(urgent), "deadline": clock_str(new["window_end"])[-5:],
                     "est_km": round(new["est_km"], 1), "multi_day": bool(new.get("multi_day")),
                     "text": f"{'Urgent order' if urgent else 'Order'} {new['weight']:,} kg {new['pickup']['name']} -> "
                             f"{new['dropoff']['name']} is added now"}
        if new.get("multi_day"):         # two driving days with an 11 h night rest: look further ahead
            scenario["deadline"] = clock_str(new["window_end"])
            scenario["text"] += f" (about {round(new['est_km'])} km: a two-day trip with a night rest)"
            horizon = max(horizon, MULTI_DAY_HORIZON_MIN)
        scen_tracked = tracked + [new["id"]]
    advance(base_w, tracked, start, horizon)
    advance(scen_w, scen_tracked, start, horizon)
    end = max(base_w.sim, scen_w.sim)
    extend(base_w, end)
    extend(scen_w, end)
    base = results(base_w, tracked, c0)
    scen = results(scen_w, scen_tracked, c0)

    newly_late, later = [], []
    for jid, b in base["jobs"].items():
        s = scen["jobs"].get(jid)
        if not s:
            continue
        row = s | {"baseline_late_min": b["late_min"], "baseline_vehicle": b["vehicle"]}
        if s["late"] and not b["late"]:
            newly_late.append(row)
        elif s["late"] and b["late"] and s["late_min"] - b["late_min"] >= 5:
            later.append(row)
    for rows in (newly_late, later):
        rows.sort(key=lambda r: -r["late_min"])
        for r in rows:
            r["at"] = clock_str(r["at"])[-5:] if r["at"] is not None else None
    delta = {k: round(scen[k] - base[k], 2) for k in ("energy_eur", "repairs_eur", "penalties_eur")}
    out = {"ok": True, "scenario": scenario, "horizon_h": round((max(base["until"], scen["until"]) - start) / 60, 1),
           "newly_late": newly_late, "later": later,
           "late_before": sum(o["late"] for o in base["jobs"].values()),
           "late_after": sum(o["late"] for o in scen["jobs"].values() if o["id"] in base["jobs"]),
           "cost_delta": delta | {"total_eur": round(sum(delta.values()), 2)},
           "note": "Simulated on a copy of the fleet with straight-line routes and no new orders; nothing real was "
                   "changed. Compare the two runs rather than reading the times as exact."}
    if newly_late or later or (kind == "breakdown" and scenario.get("job")):
        out["fix"] = suggest_fix(world, kind, scenario, newly_late + later, out["late_after"], repair_min, start,
                                 horizon, tracked, scen["jobs"])
    if kind == "order":
        n = scen["jobs"].get(scenario["order"])
        two_day = scenario["multi_day"]
        when = (lambda m: clock_str(m)) if two_day else (lambda m: clock_str(m)[-5:])
        out["new_order"] = None if not n else n | {"at": when(n["at"]) if n["at"] is not None else None}
        if n and n["late"] and "fix" not in out:
            out["fix"] = {"text": f"The new order would be {n['late_min']} min late. Agree a later deadline with the "
                                  "customer before accepting it.", "verified": False}
        if n and two_day:
            j = scen_w.jobs[scenario["order"]]
            out["new_order"] |= {"multi_day": True, "plan": j.get("plan"), "deadline": clock_str(j["window_end"]),
                                 "night_rest_at": clock_str(j["night_rest_at"]) if j.get("night_rest_at") is not None else None}
    return out
