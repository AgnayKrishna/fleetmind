"""The agent team.

Orchestrator (Claude Sonnet) receives every event, calls the specialists it needs
(Claude Haiku), merges their advice and applies the risk policy:
  low risk  -> action applied automatically
  high risk -> sent to the manager's approval queue on the dashboard

Specialists can only choose from options the rules engine has already checked
(capacity, driver hours, EV range, health), so an LLM can never pick an
impossible action. In rules mode the same pipeline runs without the LLM.

What a decision does is a named function at the end of this file (sim.a_task), so an approval, an Undo or a Redo
still works after a restart.
"""
import json
import random
import threading
from concurrent.futures import ThreadPoolExecutor

from . import llm, services
from .data import PRICES
from .sim import LOAD_MIN, MOVING, a_task, clock_str, run_task, task

AGENTS = {
    "Orchestrator": "Coordinates all agents, applies the risk policy, talks to the fleet manager.",
    "Route Agent": "Truck routes, live traffic, weather impact, ETAs (TomTom, HERE backup, OSRM; Open-Meteo).",
    "Dispatch Agent": "Matches jobs to vehicles: capacity, driver hours (EU 561/2006), time windows, EV range.",
    "Maintenance Agent": "Vehicle health, service intervals, breakdown diagnosis and repair planning.",
    "Fuel & Cost Agent": "Fuel and charging, cost per km, CO2, consumption anomalies.",
    "GTM Agent": "Finds and scores pilot customers, drafts outreach emails for manager approval (never sends).",
}

FAULTS_DIESEL = [("Engine overheating", 120, 450), ("Flat tyre", 45, 120), ("AdBlue system fault", 90, 300),
                 ("Brake pressure warning", 150, 520)]
FAULTS_EV = [("Battery cooling fault", 180, 600), ("Flat tyre", 45, 120), ("Inverter warning", 140, 480)]


def model_label(role):
    return llm.model_label(role)


class AgentTeam:
    def __init__(self, world):
        self.w = world
        self.pool = ThreadPoolExecutor(max_workers=4)       # event handlers
        self.llm_pool = ThreadPoolExecutor(max_workers=8)   # parallel specialist calls
        self.next_scan = world.sim + 60
        self.anomaly_at = world.sim + 150
        self.busy = threading.Lock()
        world.periodic_hook = self.periodic
        world.event_hook = self.trigger
        world.team = self

    # ================= public =================
    def trigger(self, kind, vehicle_id=None, source="dashboard", note=None):
        """note: what the driver wrote (a reported breakdown)."""
        if source == "dashboard" and not self.w.SIMULATED:
            return {"ok": False, "error": "test events are only for the simulation"}
        handlers = {"traffic": self._traffic, "weather": self._weather,
                    "breakdown": self._breakdown, "urgent_order": self._urgent}
        if kind not in handlers:
            return {"ok": False, "error": f"unknown event {kind}"}
        more = (note,) if kind == "breakdown" and note else ()
        self.pool.submit(self._safe, handlers[kind], vehicle_id, source, *more)
        return {"ok": True, "event": kind}

    def resolve(self, appr_id, option_id, approved=True, by=None):
        """by: the logged-in user who decided ({"name", "username", "role"}), stored and logged. All under one lock, so
        a save never has the decision without what it did."""
        with self.w.lock:
            return self._resolve(appr_id, option_id, approved, by)

    def _resolve(self, appr_id, option_id, approved, by):
        w = self.w
        who = f"{by['name']} ({by['username']}, {by['role']})" if by else "Fleet manager"
        a = w.approvals.get(appr_id)
        if not a or a["state"] != "pending":
            return {"ok": False, "error": "approval not found or already handled"}
        if not approved:
            a["state"] = "rejected"
            option_id = a.get("fallback")
        else:
            if option_id not in [o["id"] for o in a["options"]]:
                option_id = a["recommended"]
            a["state"] = "approved"
        a["decision"], a["decided_at"], a["decided_by"] = option_id, clock_str(w.sim), who
        w.kpi["approvals_done"] += 1
        label = next((o["label"] for o in a["options"] if o["id"] == option_id), option_id)
        w.add_log("Fleet manager", f"{'Approved' if approved else 'Rejected'} by {who}: {a['title']} -> {label}",
                  "approval")
        if option_id:
            w.apply_approved(appr_id, run_task, w, a["apply"], option_id)     # actions it records count as approved
        return {"ok": True, "decided_by": who}

    # ================= pipeline =================
    def _safe(self, fn, *args):
        try:
            fn(*args)
        except Exception as e:  # noqa: BLE001
            self.w.add_log("Orchestrator", f"Error while handling event: {e}", "alert")

    def _decide(self, event, title, situation, decider, options, rule_choice, advisors, risk_of, apply,
                fallback=None, kind=None):
        """Shared flow: specialists -> orchestrator -> risk policy -> apply (a task(world, option id)) or approval.
        kind: the action kind (World.ACTION_KINDS). If the company set "Ask me first" for it, it is never
        applied automatically. What people said when they undid this kind before goes to the LLM too."""
        w = self.w
        lessons = [m["reason"] for m in w.memory if m.get("kind") == kind and m.get("reason")][-5:] if kind else []
        if lessons:
            situation = dict(situation, company_memory=lessons)
        names = [decider] + [a[0] for a in advisors]
        w.add_log("Orchestrator", f"{title}. Calling: {', '.join(names)}.", "info",
                  model=model_label("orchestrator") if llm.enabled() else "rules engine")
        option_ids = [o["id"] for o in options]
        choice, reasoning, notes = rule_choice["id"], rule_choice["why"], {}
        for name, rule_note in advisors:
            notes[name] = rule_note

        if llm.enabled():
            futs = {}
            futs[decider] = self.llm_pool.submit(llm.ask_json, self._prompt_decider(decider, situation, options))
            for name, rule_note in advisors:
                futs[name] = self.llm_pool.submit(llm.ask_json, self._prompt_advisor(name, situation, options, rule_note))
            res = {n: f.result() for n, f in futs.items()}
            d = res.get(decider)
            if d and d.get("choice") in option_ids:
                choice, reasoning = d["choice"], d.get("reasoning", reasoning)
                w.add_log(decider, f"Recommends '{self._label(options, choice)}': {reasoning}", "llm",
                          model=model_label("specialist"))
            else:
                w.add_log(decider, f"LLM answer unusable, rules fallback: {reasoning}", "decision")
            for name, _ in advisors:
                r = res.get(name)
                if r and r.get("note"):
                    notes[name] = r["note"]
                    w.add_log(name, r["note"], "llm", model=model_label("specialist"))
                else:
                    w.add_log(name, notes[name], "decision")
            o = llm.ask_json(self._prompt_orchestrator(situation, options, choice, reasoning, notes, risk_of(choice)),
                             role="orchestrator")
            summary = f"{self._label(options, choice)}. {reasoning}"
            llm_risk = None
            if o:
                if o.get("final_choice") in option_ids:
                    choice = o["final_choice"]
                summary = o.get("summary") or summary
                llm_risk = o.get("risk")
                w.kpi["llm_decisions"] += 1
        else:
            w.add_log(decider, f"Recommends '{self._label(options, choice)}': {reasoning}", "decision")
            for name, _ in advisors:
                w.add_log(name, notes[name], "decision")
            summary = f"{self._label(options, choice)}. {reasoning}"
            llm_risk = None

        # Risk policy: the LLM can raise the risk level but never lower it.
        risk = risk_of(choice)
        if llm_risk == "high":
            risk = "high"
        asked = bool(kind and w.ask_first(kind))
        if asked:
            risk = "high"
            summary = f"{summary} (Ask me first is on for {w.ACTION_KINDS[kind].lower()}.)"
        if risk == "low":
            run_task(w, apply, choice)
            w.kpi["auto_decisions"] += 1
            w.add_log("Orchestrator", f"Low risk, applied automatically: {summary}", "decision",
                      model=model_label("orchestrator") if llm.enabled() else "rules engine")
        else:
            # Cost impact = the most expensive option on the card. Dispatchers may only decide
            # approvals up to the company's approval limit (see app.approve).
            cost = round(max([o.get("cost_eur", 0) for o in options] or [0]), 2)
            with w.lock:
                w.seq["appr"] += 1
                aid = f"A{w.seq['appr']}"
                w.approvals[aid] = {"id": aid, "event": event, "title": title, "summary": summary,
                                    "options": options, "recommended": choice, "state": "pending",
                                    "created": clock_str(w.sim), "notes": notes, "apply": apply,
                                    "fallback": fallback, "cost_eur": cost, "ask_first": kind if asked else None,
                                    "kind": kind}
            w.count_autonomy(kind, "approval", aid)
            w.add_log("Orchestrator", f"{'Ask me first' if asked else 'High risk'}, needs manager approval ({aid}): {summary}", "approval",
                      model=model_label("orchestrator") if llm.enabled() else "rules engine")

    @staticmethod
    def _label(options, oid):
        return next((o["label"] for o in options if o["id"] == oid), oid)

    # ================= prompts =================
    def _prompt_decider(self, name, situation, options):
        return (f"You are the {name} in FleetMind, a multi-agent control system for a mixed freight fleet "
                f"(diesel trucks, diesel vans, electric trucks and vans) operating in Latvia.\n"
                f"Your job: {AGENTS[name]}\n\nSituation:\n{json.dumps(situation, default=str)}\n\n"
                f"Options (already checked as feasible by the rules engine):\n{json.dumps(options, default=str)}\n\n"
                'Pick the best option. Answer as {"choice": "<option id>", "reasoning": "<max 2 short sentences>"}')

    def _prompt_advisor(self, name, situation, options, rule_note):
        return (f"You are the {name} in FleetMind, a multi-agent fleet control system in Latvia.\n"
                f"Your job: {AGENTS[name]}\n\nSituation:\n{json.dumps(situation, default=str)}\n\n"
                f"Options being considered:\n{json.dumps(options, default=str)}\n\n"
                f"Facts from the rules engine: {rule_note}\n\n"
                'Give your specialist advice. Answer as {"note": "<max 2 short sentences, concrete numbers>"}')

    def _prompt_orchestrator(self, situation, options, choice, reasoning, notes, policy_risk):
        return ("You are the Orchestrator of FleetMind, a multi-agent fleet control system in Latvia. "
                "Merge the specialists' advice into one decision.\n"
                f"Situation: {json.dumps(situation, default=str)}\nOptions: {json.dumps(options, default=str)}\n"
                f"Lead specialist picked: {choice} because {reasoning}\nOther specialists: {json.dumps(notes)}\n"
                f"Company risk policy rates the picked option as: {policy_risk}. Reroutes and customer notices are "
                "low risk; moving cargo between trucks, bumping jobs, pausing operations or costs above EUR 300 "
                "are high risk.\n"
                'Answer as {"final_choice": "<option id>", "risk": "low" or "high", '
                '"summary": "<one sentence for the fleet manager>"}')

    def _still_free(self, vid, job, origin=None, bump=None):
        """Approvals can wait a while: the chosen vehicle if it can still take the job (from order `bump`, if that was
        the plan), otherwise the next best free one, or None. Returns a dispatch candidate."""
        w = self.w
        cands = w.dispatch_candidates(job, allow_bump=bool(bump), origin=origin, limit=100)
        best = next((c for c in cands if c["vehicle"] == vid and c["bumps_job"] in (None, bump)), None)
        if not best and (best := next((c for c in cands if not c["bumps_job"]), None)):
            w.add_log("Dispatch Agent", f"{vid} is no longer free, sending {best['vehicle']} instead.", "decision")
        return best

    # ================= events =================
    @staticmethod
    def _heads_into(x, zone):
        """The vehicle's road ahead goes through the incident."""
        if x["status"] not in MOVING or not x["route"]:
            return False
        pts = [p for p, c in zip(x["route"], x["cum"]) if c >= x["pos_km"]]
        return any(services.haversine(p[0], p[1], zone["lat"], zone["lon"]) < zone["radius_km"] for p in pts[::2])

    def _traffic(self, vehicle_id, source):
        w = self.w
        with w.lock:
            moving = [v for v in w.vehicles.values() if v["status"] in MOVING and v["route_km"] - v["pos_km"] > 12]
            if not moving:
                w.add_log("Route Agent", "No vehicles on the road to simulate traffic for yet.", "info")
                return
            v = w.vehicles.get(vehicle_id) if vehicle_id in w.vehicles else random.choice(moving)
            ahead = min(v["pos_km"] + random.uniform(4, 9), v["route_km"] - 2)
            lat, lon = w._point_at(v, ahead)
            w.seq["zone"] += 1
            place = min(w.locations.values(), key=lambda L: services.haversine(lat, lon, L[1], L[2]))[0]
            zone = {"id": f"Z{w.seq['zone']}", "lat": lat, "lon": lon, "radius_km": 5, "factor": 0.3,
                    "until": w.sim + 90, "label": f"Multi-vehicle accident near {place}"}
            w.zones.append(zone)
            affected = []
            for x in w.vehicles.values():
                if self._heads_into(x, zone):
                    rem = x["route_km"] - x["pos_km"]
                    job = w.jobs.get(x["job_id"]) if x["job_id"] else None
                    affected.append({"vehicle": x["id"], "remaining_km": round(rem, 1),
                                     "job": job["id"] if job else None,
                                     "urgent": bool(job and job["priority"] == "urgent"),
                                     "delay_min_if_wait": 22, "extra_km_if_reroute": round(rem * 0.12, 1)})
        w.add_log("Route Agent", f"Traffic incident: {zone['label']} (speed -70% for 90 min). "
                  f"{len(affected)} vehicle(s) heading into it.", "alert")
        if not affected:
            return
        extra_km = sum(a["extra_km_if_reroute"] for a in affected)
        extra_cost = round(extra_km * 0.32 * PRICES["diesel_eur_l"], 2)
        options = [
            {"id": "reroute_all", "label": "Reroute all affected vehicles", "detail": f"+{extra_km:.0f} km, about EUR {extra_cost}"},
            {"id": "reroute_urgent", "label": "Reroute urgent jobs only", "detail": "others wait about 22 min"},
            {"id": "wait", "label": "Keep routes and wait", "detail": f"about {22 * len(affected)} vehicle-minutes of delay"},
        ]
        situation = {"incident": zone["label"], "affected": affected, "sim_time": clock_str(w.sim)}
        rule = {"id": "reroute_all", "why": f"A 22 min delay per vehicle risks time windows; detour costs only about EUR {extra_cost}."}

        for o in options:
            o["cost_eur"] = extra_cost if o["id"] == "reroute_all" else 0
        self._decide("traffic", f"Traffic incident near {place}", situation, "Route Agent", options, rule,
                     [("Fuel & Cost Agent", f"Detour adds {extra_km:.0f} km (about EUR {extra_cost} fuel); a late delivery costs EUR {PRICES['late_penalty_eur']}.")],
                     lambda c: "low", task("apply_reroute", affected=affected, zone_id=zone["id"], labels=labels_of(options)),
                     kind="reroute")

    def _count_late_avoided(self, x, a):
        """Savings report: a reroute "avoided a late delivery" when the order would have missed its deadline
        waiting in the jam (+delay_min_if_wait) but makes it with the detour (+extra km). Both are the Route
        Agent's own estimates at the moment of rerouting, at the vehicle's current speed."""
        w = self.w
        job = w.jobs.get(x["job_id"]) if x.get("job_id") else None
        if not job:
            return
        spd = max(25.0, x["base_speed"] * w.speed_factor(x))
        rest = (LOAD_MIN + job["est_km"] / spd * 60 if x["status"] == "to_pickup" else 0) + LOAD_MIN
        eta_wait = w.sim + a["remaining_km"] / spd * 60 + a["delay_min_if_wait"] + rest
        eta_detour = w.sim + (a["remaining_km"] + a["extra_km_if_reroute"]) / spd * 60 + rest
        if eta_detour <= job["window_end"] < eta_wait:
            w.count_report("late_avoided", 1, {"job": job["id"], "vehicle": x["id"], "deadline": clock_str(job["window_end"]),
                                               "eta_wait": clock_str(eta_wait), "eta_detour": clock_str(eta_detour)})

    def _weather(self, vehicle_id, source):
        w = self.w
        real = services.get_weather()
        with w.lock:
            w.weather = real
            w.storm = {"factor": 0.65, "until": w.sim + 180,
                       "label": "Heavy snow and black ice warning (simulated escalation)"}
            at_risk = []
            for j in w.jobs.values():
                if j["status"] in ("assigned", "loading", "in_transit") and j["vehicle"]:
                    v = w.vehicles[j["vehicle"]]
                    rem = max(0, v["route_km"] - v["pos_km"]) + (j["est_km"] if j["status"] != "in_transit" else 0)
                    eta = w.sim + rem / (v["base_speed"] * 0.65) * 60 + 20
                    if eta > j["window_end"]:
                        at_risk.append({"job": j["id"], "vehicle": v["id"], "late_by_min": int(eta - j["window_end"])})
            long_haul = [j["id"] for j in w.jobs.values() if j["status"] == "pending" and j["est_km"] > 150]
            evs = [v["id"] for v in w.vehicles.values() if v["energy_type"] == "electric"]
        w.add_log("Route Agent", f"Live Riga weather: {real['text']}, {real['temp_c']}°C, wind {real['wind_kmh']} km/h "
                  f"({real['source']}). Storm escalation simulated: speeds -35% for 3 h. {len(at_risk)} job(s) at risk.", "alert")
        options = [
            {"id": "notify_extend", "label": "Notify customers and extend time windows", "detail": f"{len(at_risk)} jobs, +60 min each"},
            {"id": "hold_long_haul", "label": "Also hold long-haul jobs until the storm passes", "detail": f"{len(long_haul)} pending jobs over 150 km"},
            {"id": "continue", "label": "Continue as planned", "detail": "accept possible late penalties"},
        ]
        pen = PRICES["late_penalty_eur"]
        for o in options:   # cost impact: penalties at stake
            o["cost_eur"] = {"notify_extend": 0, "hold_long_haul": pen * len(long_haul),
                             "continue": pen * len(at_risk)}[o["id"]]
        situation = {"weather_live": real, "storm": w.storm["label"], "jobs_at_risk": at_risk,
                     "pending_long_haul": long_haul, "electric_vehicles": evs}
        rule = {"id": "notify_extend" if at_risk else "continue",
                "why": f"{len(at_risk)} deliveries would miss their window; telling customers early avoids penalties."}

        self._decide("weather", "Severe weather warning for Latvia", situation, "Route Agent", options, rule,
                     [("Maintenance Agent", f"Cold weather: check tyres and brakes on trucks; {len(evs)} EVs lose about 20% range below 0°C."),
                      ("Fuel & Cost Agent", f"Slower speeds raise fuel use per hour; late penalty is EUR {PRICES['late_penalty_eur']} per job.")],
                     lambda c: "high" if c == "hold_long_haul" else "low",
                     task("apply_weather", at_risk=at_risk, long_haul=long_haul, labels=labels_of(options)),
                     kind="customer_notice")

    def _breakdown(self, vehicle_id, source, note=None):
        """A simulation makes up the fault, the repair time and the cost. A live company only ever sees what the driver
        wrote; the vehicle stays broken until a person presses "Back in use" (World.back_in_use)."""
        w = self.w
        live = not w.SIMULATED
        if live and vehicle_id not in w.vehicles:
            return
        with w.lock:
            if vehicle_id in w.vehicles:
                v = w.vehicles[vehicle_id]
            else:
                cands = [x for x in w.vehicles.values() if x["status"] in MOVING and x["job_id"]]
                if not cands:
                    w.add_log("Maintenance Agent", "No loaded vehicles on the road to break down yet.")
                    return
                v = random.choice(cands)
            if v["status"] == "broken":
                return
            v["status"], v["route"], v["cum"] = "broken", [], []
            v["route_token"] += 1                     # a route still being calculated must not make it drive again
            if live:
                v["fault"], v["phase_until"] = note or "The driver gave no details", w.sim
            else:
                fault, repair_min, cost = random.choice(FAULTS_EV if v["energy_type"] == "electric" else FAULTS_DIESEL)
                v["fault"], v["phase_until"] = fault, w.sim + repair_min + 30
                v["health"] = max(10, v["health"] - 30)
                total_cost = cost + PRICES["tow_eur"]
                w.kpi["repairs"] += total_cost
            job = w.jobs.get(v["job_id"]) if v["job_id"] else None
            if job:
                job["prev_status"] = job["status"]
                job["affected_by"] = v["id"]          # "Needs you" problem card (World.problems)
                if job["status"] in ("in_transit", "loading"):
                    job["transfer_from"] = {"key": "BREAKDOWN", "name": f"breakdown site of {v['id']}",
                                            "lat": v["lat"], "lon": v["lon"]}
                job["status"], job["vehicle"], job["hold"] = "pending", None, True
                job["deciding"] = True                # until there is a decision or an approval (see snapshot.py)
                cands = w.dispatch_candidates(job, origin=job.get("transfer_from"), limit=3)
            else:
                cands = []
        src = {"sensor": "Telematics sensor", "driver": "Driver report"}.get(source, "Dashboard")
        if live:
            w.add_log("Maintenance Agent", f"{src}: {v['id']} ({v['label']}) broke down: \"{v['fault']}\". How long the repair "
                      "takes and what it costs isn't known. Press Back in use when it drives again.", "alert")
            if job:
                self._live_breakdown(v, job, cands)
            return
        w.add_log("Maintenance Agent", f"{src}: {v['id']} ({v['label']}) broke down: {fault}. "
                  f"Estimated repair {repair_min} min + tow, about EUR {total_cost}.", "alert")
        if not job:
            return
        options = [{"id": f"assign:{c['vehicle']}", "label": f"Send {c['vehicle']} ({c['type']})",
                    "detail": f"{c['deadhead_km']} km away, ETA {c['eta'][-5:]}, {'on time' if c['on_time'] else 'LATE'}, "
                              f"EUR {c['energy_cost_eur']}",
                    "cost_eur": round(c["energy_cost_eur"] + (0 if c["on_time"] else PRICES["late_penalty_eur"]), 2)}
                   for c in cands]
        options.append({"id": "wait_repair", "label": f"Wait for {v['id']} to be repaired",
                        "detail": f"about {repair_min + 30} min delay",
                        "cost_eur": PRICES["late_penalty_eur"] if job and job["priority"] == "urgent" else 0})
        situation = {"broken_vehicle": v["id"], "fault": fault, "repair_min": repair_min, "repair_cost_eur": total_cost,
                     "job": {k: job[k] for k in ("id", "weight", "cargo", "priority")} | {
                         "window_end": clock_str(job["window_end"]), "cargo_on_board": bool(job.get("transfer_from"))},
                     "candidates": cands}
        if cands:
            best = cands[0]
            rule = {"id": f"assign:{best['vehicle']}",
                    "why": f"{best['vehicle']} is closest that fits {job['weight']:,} kg with enough driver hours and range."}
        else:
            rule = {"id": "wait_repair", "why": "No feasible replacement vehicle right now."}
        self._decide("breakdown", f"Breakdown of {v['id']} carrying {job['id']}", situation, "Dispatch Agent",
                     options, rule,
                     [("Maintenance Agent", f"Fault '{fault}': repair about {repair_min} min plus tow, EUR {total_cost}. Health now {v['health']}%."),
                      ("Fuel & Cost Agent", f"Late penalty EUR {PRICES['late_penalty_eur']} vs replacement fuel cost "
                       f"EUR {cands[0]['energy_cost_eur'] if cands else 'n/a'}.")],
                     lambda c: "high", task("apply_breakdown", jid=job["id"], broken_id=v["id"], labels=labels_of(options)),
                     fallback=None)
        job.pop("deciding", None)

    def _live_breakdown(self, v, job, cands):
        """Who takes over the order of a real broken vehicle: distances and times, no invented repair or cost."""
        vid, never = v["id"], self.w.signal(v) == "never"
        far = " by its depot, it has no position yet" if never else ""
        options = [{"id": f"assign:{c['vehicle']}", "label": f"Send {c['vehicle']} ({c['type']})", "detail":
                    f"{c['deadhead_km']} km away{far}, ETA {c['eta'][-5:]}, {'on time' if c['on_time'] else 'LATE'}"} for c in cands]
        options.append({"id": "wait_repair", "label": f"Wait for {vid} to be repaired", "detail": "the repair time isn't known"})
        best = cands[0] if cands else None
        rule = {"id": f"assign:{best['vehicle']}", "why": f"{best['vehicle']} is closest that fits {job['weight']:,} kg with "
                "enough driver hours and range."} if best else \
               {"id": "wait_repair", "why": "No feasible replacement vehicle right now."}
        situation = {"broken_vehicle": vid, "driver_note": v["fault"], "repair_time_and_cost": "not known",
                     "job": {k: job[k] for k in ("id", "weight", "cargo", "priority")} | {
                         "window_end": clock_str(job["window_end"]), "cargo_on_board": bool(job.get("transfer_from"))},
                     "candidates": [{k: x for k, x in c.items() if k != "energy_cost_eur"} for c in cands]}
        self._decide("breakdown", f"Breakdown of {vid} carrying {job['id']}", situation, "Dispatch Agent", options, rule,
                     [("Maintenance Agent", f"The driver says: \"{v['fault']}\". The repair time and cost aren't known: call "
                       f"{v['driver']}.")],
                     lambda c: "high", task("apply_breakdown", jid=job["id"], broken_id=vid, labels=labels_of(options)))
        job.pop("deciding", None)

    def _urgent(self, vehicle_id, source):
        w = self.w
        with w.lock:
            pickup = random.choice(["FREEPORT", "RIX_CARGO", "SALASPILS"])
            drop = random.choice(["VALMIERA", "JELGAVA", "OGRE", "SIGULDA", "TUKUMS", "BAUSKA", "CESIS"])
            job = w.new_job(urgent=True, pickup=pickup, dropoff=drop, weight=random.randint(800, 9000))
            job["cargo"] = random.choice(["medical supplies", "spare parts for a stopped factory line", "frozen food"])
            job["hold"] = job["deciding"] = True
            cands = w.dispatch_candidates(job, allow_bump=True, limit=3)
        w.add_log("Orchestrator", f"URGENT order {job['id']}: {job['weight']:,} kg {job['cargo']}, "
                  f"{job['pickup']['name']} -> {job['dropoff']['name']}, deadline {clock_str(job['window_end'])[-5:]}.", "alert")
        if not cands:
            with w.lock:
                job["hold"] = job["deciding"] = False
            w.add_log("Dispatch Agent", "No feasible vehicle right now; the order stays in the queue.", "alert")
            return
        options = [{"id": f"assign:{c['vehicle']}", "label": f"Send {c['vehicle']} ({c['type']})",
                    "detail": f"{c['deadhead_km']} km away, ETA {c['eta'][-5:]}, {'on time' if c['on_time'] else 'LATE'}"
                              + (f", bumps {c['bumps_job']}" if c['bumps_job'] else ""),
                    "cost_eur": round(c["energy_cost_eur"] + (0 if c["on_time"] else PRICES["late_penalty_eur"])
                                      + (PRICES["late_penalty_eur"] if c["bumps_job"] else 0), 2)} for c in cands]
        situation = {"urgent_job": {k: job[k] for k in ("id", "weight", "cargo")} | {
            "from": job["pickup"]["name"], "to": job["dropoff"]["name"], "deadline": clock_str(job["window_end"])},
            "candidates": cands}
        best = cands[0]
        rule = {"id": f"assign:{best['vehicle']}", "why": f"{best['vehicle']} has the best score: "
                f"{best['deadhead_km']} km away, {'on time' if best['on_time'] else 'late'}."}
        by_id = {f"assign:{c['vehicle']}": c for c in cands}
        jid = job["id"]

        def risk(choice):
            c = by_id.get(choice)
            return "high" if (not c or c["bumps_job"] or not c["on_time"]) else "low"

        self._decide("urgent_order", f"Urgent order {jid}", situation, "Dispatch Agent", options, rule,
                     [("Route Agent", f"Best ETA {best['eta'][-5:]} vs deadline {clock_str(job['window_end'])[-5:]}."),
                      ("Fuel & Cost Agent", f"Trip energy cost about EUR {best['energy_cost_eur']}.")],
                     risk, task("apply_urgent", jid=jid, bumps={c["vehicle"]: c["bumps_job"] for c in cands}), kind="assign")
        job.pop("deciding", None)

    def _km_left(self, v):
        left = self.w.km_to_service(v)
        return v["service_km"] - v["km_since_service"] if left is None else left

    def _send_for_service(self, v, due, approved=False):
        w = self.w
        v["service_pending"] = True
        d = w.loc(v["home"])
        w.request_route(v, d["lat"], d["lon"], "to_depot")
        if not approved:
            w.kpi["auto_decisions"] += 1
        text = (f"{v['id']} due for service ({max(0, due)} km left, health "
                f"{v['health']}%). Sent to {d['name']}{' (approved)' if approved else ' while idle'}.")
        w.add_log("Maintenance Agent", text, "decision")
        w.record_action("Maintenance Agent", text, [v["id"]], undo=task("undo_service_trip", vid=v["id"]),
                        kind="service_trip", redo=task("redo_service_trip", vid=v["id"]))

    def _propose_service(self, v, due):
        """Ask me first (service trips): an approval; Not now snoozes the vehicle for 3 sim hours."""
        w, vid = self.w, v["id"]
        v["service_proposed"] = True
        w.propose("service_trip", "Maintenance Agent", f"Send {vid} for service?",
                  f"{vid} has {max(0, round(due))} km to its service and {v['health']}% health. It is idle now; "
                  f"sending it to {w.loc(v['home'])['name']} keeps it off the road for a while.",
                  [{"id": "send", "label": f"Send {vid} now", "cost_eur": 0},
                   {"id": "later", "label": "Not now (ask again in 3 h)", "cost_eur": 0}], "send",
                  task("apply_service", vid=vid), fallback="later")

    # ================= periodic background checks (rules, no LLM) =================
    def periodic(self, w, now):
        with w.lock:
            for j in w.jobs.values():
                if j.get("hold") and j.get("hold_until") and now >= j["hold_until"]:
                    j["hold"] = False
                    j.pop("hold_until", None)
            if now >= self.anomaly_at:
                self.anomaly_at = float("inf")
                trucks = [v for v in w.vehicles.values() if v["type"] == "truck_diesel"]
                if w.SIMULATED and trucks:
                    random.choice(trucks)["use_mult"] = 1.45  # hidden fuel leak for the Fuel agent to find
            if now < self.next_scan:
                return
            self.next_scan = now + 90
            if not w.SIMULATED:              # a real vehicle goes to service when a person sends it: only say what is due
                self._remind(w)
                return
            sent = 0
            for v in w.vehicles.values():
                if v["status"] != "idle" or sent >= 2 or now < v.get("service_snooze_until", 0):
                    continue
                due = self._km_left(v)
                if w.needs_service(v) or v["health"] < 45:
                    sent += 1
                    if w.ask_first("service_trip"):
                        if not v.get("service_proposed"):
                            self._propose_service(v, due)
                        continue
                    self._send_for_service(v, due)
            for v in w.vehicles.values():
                if v["use_mult"] > 1.2 and not v.get("anomaly_flagged") and v["trip_km"] > 20:
                    v["anomaly_flagged"] = True
                    v["service_pending"] = True
                    w.add_log("Fuel & Cost Agent", f"Anomaly: {v['id']} uses {int((v['use_mult'] - 1) * 100)}% more "
                              f"fuel than other {v['label'].lower()}s. Possible leak or fuel theft; inspection "
                              f"booked after its current job.", "alert")

    @staticmethod
    def _remind(w):
        """One log line when a service plan becomes due soon, and one when it is overdue."""
        for v in w.vehicles.values():
            told, now = v.get("service_told") or {}, {}
            for p in w.service_view(v):
                if p["status"] in ("due soon", "overdue"):
                    now[p["id"]] = p["status"]
                    if told.get(p["id"]) != p["status"]:
                        w.add_log("Maintenance Agent", f"{v['id']}, {p['name']}: {p['text']}.", "alert")
            if now != told:
                v["service_told"] = now

    # ================= chat =================
    def chat(self, message):
        w = self.w
        snap = w.snapshot(log_after=10**9)
        if llm.enabled():
            fleet = [f"{v['id']} {v['label']} {v['status']} job={v['job_id']} energy={v['energy_pct']}% "
                     f"health={v['health']} drive_today={v['drive_today_h']}h service_due={service_text(v)}"
                     + (f" fault={v['fault']}" if v['fault'] else "") for v in snap["vehicles"]]
            jobs = [f"{j['id']} {j['status']} {j['priority']} {j['weight']}kg {j['pickup']['name']}->"
                    f"{j['dropoff']['name']} due {j['window_end_str']} vehicle={j['vehicle']}" for j in snap["jobs"]]
            recent = [f"[{e['t']}] {e['agent']}: {e['text']}" for e in list(w.log)[-20:]]
            prompt = ("You are the Orchestrator agent of FleetMind, a multi-agent fleet control system for a mixed "
                      "freight fleet in Latvia. Answer the fleet manager briefly (max 120 words), using the live data "
                      f"below. Time now: {snap['clock']}.\nKPIs: {json.dumps(snap['kpi'])}\nWeather: {json.dumps(snap['weather'])}\n"
                      f"Vehicles:\n" + "\n".join(fleet) + "\nOpen jobs:\n" + "\n".join(jobs) +
                      f"\nPending approvals: {[a['title'] for a in snap['approvals']]}\nRecent agent log:\n" +
                      "\n".join(recent) + f"\n\nManager asks: {message}")
            ans = llm.ask(prompt, role="orchestrator")
            if ans:
                return {"answer": ans, "model": model_label("orchestrator")}
        return {"answer": self._rule_chat(message, snap), "model": "rules engine"}

    def _rule_chat(self, msg, snap):
        m = msg.lower()
        k = snap["kpi"]
        vs = {v["id"].lower(): v for v in snap["vehicles"]}
        for vid, v in vs.items():
            if vid in m or vid.replace("lv-", "") in m.split():
                return (f"{v['id']} ({v['label']}, driver {v['driver']}): {v['status']}, job {v['job_id'] or '-'}, "
                        f"energy {v['energy_pct']}% (~{v['range_km']} km), health {v['health']}%, "
                        f"driven {v['drive_today_h']} h today, service: {service_text(v)}"
                        + (f", fault: {v['fault']}" if v["fault"] else "") + ".")
        if any(x in m for x in ("cost", "fuel", "money", "spend", "co2")):
            return (f"Fuel EUR {k['fuel_cost']} ({k['diesel_l']} L diesel, average EUR {snap['prices']['diesel_eur_l']}/L; "
                    f"EUR {k['fuel_savings']} saved by refuelling at cheaper stations), "
                    f"electricity EUR {k['energy_cost']} ({k['kwh']} kWh), repairs EUR {k['repairs']}, penalties "
                    f"EUR {k['penalties']}. Cost per km EUR {k['cost_per_km']}, CO2 {k['co2_kg']} kg.")
        if any(x in m for x in ("late", "risk", "delay")):
            risky = [j for j in snap["jobs"] if j["priority"] == "urgent" or j.get("customer_notified")]
            return (f"On-time rate {k['on_time_pct']}% ({k['late']} late of {k['delivered']}). "
                    f"Jobs to watch: {', '.join(j['id'] for j in risky) or 'none'}.")
        if any(x in m for x in ("ev", "electric", "battery")):
            evs = [v for v in snap["vehicles"] if v["unit"] == "kWh"]
            return "EVs: " + "; ".join(f"{v['id']} {v['energy_pct']}% ({v['range_km']} km) {v['status']}" for v in evs)
        if any(x in m for x in ("broken", "maint", "service", "repair")):
            due = lambda v: any(p["status"] in ("due soon", "overdue") for p in v["service_plans"]) \
                or v["service_due_km"] is not None and v["service_due_km"] < 2000                      # noqa: E731
            b = [v for v in snap["vehicles"] if v["status"] in ("broken", "service") or due(v)]
            return "Maintenance: " + ("; ".join(f"{v['id']} {v['status']}, service: {service_text(v)}" for v in b)
                                      or "nothing broken and no service due that I know of.")
        c = snap["status_counts"]
        return (f"{snap['clock']}: {len(snap['vehicles'])} vehicles ({', '.join(f'{n} {s}' for s, n in c.items())}). "
                f"{k['delivered']} delivered, on-time {k['on_time_pct']}%, {len(snap['jobs'])} open jobs, "
                f"{len(snap['approvals'])} approvals waiting. Ask about a vehicle (e.g. LV-T03), costs, late jobs, EVs or maintenance.")


def service_text(v):
    """A vehicle of the snapshot: its most urgent service plan in words, or the km left."""
    if v["service_plans"]:
        return f"{v['service_plans'][0]['name']}, {v['service_plans'][0]['text']}"
    return "no plan" if v["service_due_km"] is None else f"in {v['service_due_km']} km"


def labels_of(options):
    return {o["id"]: o["label"] for o in options}


# ================= what the decisions do (choice: the option id) =================
@a_task
def apply_reroute(w, choice, affected, zone_id, labels):
    with w.lock:
        zone = next((z for z in w.zones if z["id"] == zone_id and z["until"] > w.sim), None)
        if not zone:
            w.add_log("Route Agent", "The traffic incident is over, so nobody was rerouted.", "decision")
            return
        moved = []
        for a in affected:
            x = w.vehicles.get(a["vehicle"])
            if choice == "wait" or (choice == "reroute_urgent" and not a["urgent"]) \
                    or not x or x["job_id"] != a["job"] or not w.team._heads_into(x, zone):
                continue
            x["avoid_zones"].add(zone_id)
            t = w.target_of(x) or w.loc(x["home"])
            w.team._count_late_avoided(x, a)
            w.request_route(x, t["lat"], t["lon"], x["status"], alternatives=True, pick=1)
            moved.append(x["id"])
        w.add_log("Route Agent", f"Applied '{labels.get(choice, choice)}' for "
                  f"{len(affected) if choice == 'wait' else len(moved)} vehicle(s).", "decision")
        if moved:
            w.record_action("Route Agent", f"Rerouted {', '.join(moved)} around {zone['label']}.", moved, kind="reroute",
                            undo=task("undo_reroute", vids=moved, zone_id=zone_id),
                            redo=task("redo_reroute", vids=moved, zone_id=zone_id))


@a_task
def undo_reroute(w, vids, zone_id):
    """Back to the fastest route, straight through the incident."""
    done = []
    for vid in vids:
        x = w.vehicles.get(vid)
        if not x or zone_id not in x["avoid_zones"]:
            continue
        x["avoid_zones"].discard(zone_id)
        st = x["after_route"] if x["status"] == "routing" else x["status"]
        t = w.target_of(x, st)
        if st in MOVING and t:
            w.request_route(x, t["lat"], t["lon"], st)
        done.append(vid)
    if not done:
        return None
    return f"{', '.join(done)} take the fastest route again and drive through the incident (slower there)."


@a_task
def redo_reroute(w, vids, zone_id):
    """Drive around the incident again, if it is still there and the vehicles are still on the road."""
    zone = next((z for z in w.zones if z["id"] == zone_id and z.get("until", w.sim + 1) > w.sim), None)
    if not zone:
        return False, "the incident is over, so there is nothing to drive around any more."
    done = []
    for vid in vids:
        x = w.vehicles.get(vid)
        st = x and (x["after_route"] if x["status"] == "routing" else x["status"])
        t = x and w.target_of(x, st)
        if not x or st not in MOVING or not t:
            continue
        x["avoid_zones"].add(zone_id)
        w.request_route(x, t["lat"], t["lon"], st, alternatives=True, pick=1)
        done.append(vid)
    if not done:
        return False, f"{', '.join(vids)} {'is' if len(vids) == 1 else 'are'} no longer driving to that stop."
    return True, f"{', '.join(done)} drive around {zone['label']} again."


@a_task
def apply_weather(w, choice, at_risk, long_haul, labels):
    with w.lock:
        told, held = [], 0
        if choice in ("notify_extend", "hold_long_haul"):
            for r in at_risk:
                j = w.jobs.get(r["job"])
                if j and j["status"] != "delivered":
                    j["window_end"] += 60
                    j["customer_notified"] = True
                    told.append(r)
        if choice == "hold_long_haul" and w.storm:
            for j in filter(None, map(w.jobs.get, long_haul)):
                if j["status"] == "pending":
                    j["hold"], j["hold_until"] = True, w.storm["until"]
                    held += 1
        note = " The storm is over, so no order was held." if choice == "hold_long_haul" and not w.storm else ""
        w.add_log("Dispatch Agent", f"Applied '{labels.get(choice, choice)}'.{note}", "decision")
        if told:         # a message already sent can't be taken back: no undo
            w.record_action("Dispatch Agent", f"Told {len(told)} customer(s) about weather delays and "
                            "extended their time windows by 60 min.", sorted({r["vehicle"] for r in told}),
                            kind="customer_notice")


@a_task
def apply_breakdown(w, choice, jid, broken_id, labels):
    with w.lock:
        j, v = w.still_waiting(jid), w.vehicles.get(broken_id)
        if not j:
            return
        j["hold"] = False
        repairing = bool(v) and v["status"] == "broken" and v["job_id"] == jid
        if choice == "wait_repair" and repairing:
            j["status"], j["vehicle"] = j.get("prev_status", "assigned"), broken_id
            j.pop("transfer_from", None)
        else:                     # another vehicle, or the same one if it was repaired while this waited
            if repairing:
                v["job_id"] = None
            c = w.team._still_free(broken_id if choice == "wait_repair" else choice.split(":", 1)[1], j,
                                   origin=j.get("transfer_from"))
            if not c:
                w.add_log("Dispatch Agent", f"No vehicle free any more for {jid}; it goes back to the queue.", "alert")
                return
            w.assign(c["vehicle"], jid)
        w.add_log("Dispatch Agent", f"{jid}: {labels.get(choice, choice)}.", "decision")


@a_task
def apply_urgent(w, choice, jid, bumps):
    """bumps: {vehicle: the order it would give up, or None}."""
    vid = choice.split(":", 1)[1]
    with w.lock:
        j = w.still_waiting(jid)
        if not j:
            return
        j["hold"] = False
        c = w.team._still_free(vid, j, bump=bumps.get(vid))
        if not c:
            w.add_log("Dispatch Agent", f"No vehicle free any more for {jid}; it stays first in the queue.", "alert")
            return
        w.assign(c["vehicle"], jid, bump=c["bumps_job"])
        text = f"{jid} assigned to {c['vehicle']}" + (f"; {c['bumps_job']} returned to the queue." if c["bumps_job"] else ".")
        w.add_log("Dispatch Agent", text, "decision")
        w.record_assignment(f"Urgent order {text}", c["vehicle"], jid)


@a_task
def apply_service(w, choice, vid):
    with w.lock:
        x = w.vehicles.get(vid)
        if not x:
            w.add_log("Maintenance Agent", f"{vid} is no longer in the fleet, so this decision changed nothing.", "alert")
            return
        x["service_proposed"] = False
        if choice != "send":
            x["service_snooze_until"] = w.sim + 180
        elif x["status"] != "idle":
            w.add_log("Maintenance Agent", f"{vid} is busy now; it goes for service when it is free again.", "info")
        else:
            w.team._send_for_service(x, w.team._km_left(x), approved=True)


@a_task
def undo_service_trip(w, vid):
    v = w.vehicles.get(vid)
    heading = v and (v["status"] == "to_depot" or (v["status"] == "routing" and v["after_route"] == "to_depot"))
    if not heading or not v.get("service_pending") or v["job_id"]:
        return None
    v["service_pending"] = False
    v["status"], v["after_route"] = "idle", None
    v["route"], v["cum"], v["route_km"], v["pos_km"] = [], [], 0.0, 0.0
    v["route_token"] += 1
    v["service_snooze_until"] = w.sim + 240
    return f"{vid} stays available for jobs; the Maintenance Agent asks again in 4 hours."


@a_task
def redo_service_trip(w, vid):
    """Send the vehicle for service again, if it is free."""
    v = w.vehicles.get(vid)
    if not v:
        return False, f"{vid} is no longer in the fleet."
    if v["status"] == "to_depot" or v.get("service_pending"):
        return False, f"{vid} is already on its way for service."
    if v["status"] != "idle" or v.get("job_id"):
        return False, (f"{vid} is busy now ({v['status'].replace('_', ' ')}"
                       f"{', ' + v['job_id'] if v.get('job_id') else ''}). The Maintenance Agent asks again when "
                       "it is free.")
    v["service_pending"], v["service_snooze_until"] = True, 0
    d = w.loc(v["home"])
    w.request_route(v, d["lat"], d["lon"], "to_depot")
    return True, f"{vid} goes to {d['name']} for service again."
