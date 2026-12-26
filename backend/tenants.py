"""One Tenant per company: its world (live fleet or simulation), agent team, Telegram bot and its own view of the
database. An endpoint only ever gets the Tenant of the signed-in user (app.require_role), so an order or vehicle id
from another company simply isn't there."""
import json
import logging
import os
import re
import threading
import time

from . import ai, audit, auth, fuel_service, photos, places, quotes, setup_import, snapshot, tracking
from .agents import AgentTeam
from .data import LOCATIONS
from .db import DEFAULT_COMPANY
from .sim import World

log = logging.getLogger(__name__)
MODES = ("simulation", "live")
SETUP_KEYS = {k: f"setup_{k}" for k in setup_import.KINDS}
REPLACE_KEY = "setup_replace_sample"
UNDO_PART, UNDO_DAYS = "replaced_fleet", 7     # world_parts: what "Replace the sample fleet" took away; how long it can go back
GUIDE_KEY = "setup_guide"                      # the first-run setup: skipped steps, and when it was finished
SAMPLE_DEPOT = "RIGA_DEPOT"                    # FleetMind's made-up depot


class Tenant:
    def __init__(self, info, store):
        self.id, self.info, self.store = info["id"], info, store
        self.world = self._go_on(store.take_over())
        self.team = AgentTeam(self.world, self.id)
        scan, anomaly = getattr(self.world, "saved_scan", (None, None))
        self.team.next_scan, self.team.anomaly_at = scan or self.team.next_scan, anomaly or self.team.anomaly_at
        self.bot = None
        self.setup_lock = threading.Lock()      # one change of the company setup at a time; taken before world.lock
        self._set_up = False                    # the first-run setup is over
        self.tracking = tracking.Tracking(self.id, self.world, store) if info["mode"] == "live" else None    # never in a simulation
        self.world.ask_first_kinds = set(self.settings()["ask_first"]) & set(self.world.ACTION_KINDS)
        self.world.memory = list(reversed(store.list_memory(200)))     # oldest first, like the log
        self.world.service_plans = store.load_service_plans()
        if self.tracking and not hasattr(self.world, "saved_scan"):
            # a new live world, not the saved one: the setup file's odometers are from an unknown day, so any import is newer
            for v in self.world.vehicles.values():
                if v.get("odo_base"):
                    v["odo_base"]["at"] = 0
            fuel_service.apply_readings(self, set(self.world.vehicles))
        else:
            fuel_service.refresh_readings(self)

    def _go_on(self, run):
        """The company's world as it was when the app stopped. If that can't be read: a new one, with the orders and
        approvals from their own tables. The first time: a new one."""
        store, mode, seed = self.store, self.info["mode"], int(os.getenv("SEED", "7"))
        job_seq, appr_seq = store.next_seq()
        problem = None
        if run["format"]:
            try:
                w, bad = snapshot.restore(run, store.load_orders, store.pending_approvals(), mode, seed)
                w.seq["job"], w.seq["appr"] = max(w.seq["job"], job_seq), max(w.seq["appr"], appr_seq)
                self.finish_setup(w)
                store.go_on(run, w)
                w.add_log("Orchestrator", snapshot.summary(w, None if w.SIMULATED else w.sim - run["sim"]))
                if bad:
                    log.error("company %s: saved parts that can't be read: %s", self.id, ", ".join(bad))
                    store.set_aside(bad)
                    w.add_log("Orchestrator", f"Some saved data could not be read after the restart ({', '.join(bad)}). "
                              "It is kept in the database.", "alert")
                return w
            except Exception as e:  # noqa: BLE001 - whatever is wrong with the saved day, the app must start
                problem = f"{type(e).__name__}: {e}"
                log.exception("company %s: the saved day can't be read; it is kept, and the orders table is used", self.id)
                store.set_aside([p for p in run["parts"] if p != UNDO_PART])
        w = World(seed=seed, job_seq=job_seq, appr_seq=appr_seq, mode=mode,
                  start=run["sim"] if problem and mode == "simulation" else None)
        self.apply_saved_setup(w)
        if problem or mode == "live":     # live, first start with this version: the orders of the last run
            try:
                orders = store.run_orders(run["run"] if problem else None, w.sim - snapshot.KEEP_DELIVERED_MIN)
                lost = snapshot.start_over(w, orders, store.pending_approvals())
                if problem:
                    store.run = run["run"]
                    w.add_log("Orchestrator", "The saved day could not be read after a restart. Orders and approvals are "
                              "back, but vehicle positions, fuel, driving hours and today's figures start again: check "
                              "them." + (f" Back in the queue: {', '.join(lost)}." if lost else ""), "alert")
            except Exception:  # noqa: BLE001
                log.exception("company %s: the saved orders can't be read either", self.id)
                w.add_log("Orchestrator", "The saved orders could not be read after a restart. They are still in the "
                          "database: ask FleetMind support.", "alert")
        return w

    def start(self):
        threading.Thread(target=self.world.run_forever, daemon=True, name=f"world-{self.id}").start()     # status.py looks for it
        self.store.start(self.world)
        if self.tracking:
            self.tracking.start()

    def save(self):
        """Save now, without waiting for the next sync. False if a newer process has taken over this company. If the
        database can't be reached the change stays in memory and the next sync tries again."""
        try:
            self.store.sync(self.world)
        except Exception:  # noqa: BLE001
            log.exception("company %s: saving failed", self.id)
        return not self.store.replaced

    def stop(self):
        """The app shuts down: the last save."""
        with self.world.lock:
            self.world.stopped = True
        if self.tracking:
            self.tracking.wake.set()
        self.save()

    # ---------- settings ----------
    def settings(self):
        defaults = auth.DEFAULT_SETTINGS | quotes.DEFAULTS
        if self.id != DEFAULT_COMPANY:
            defaults["company_name"] = self.info["name"]
        return self.store.get_settings(defaults)

    def rates(self):
        s = self.settings()
        return {k: float(s[k]) for k in quotes.DEFAULTS}

    def ai_cap(self):
        """USD per day for Claude, 0 = off: the company's own choice, never more than the server allows now."""
        most, own = ai.default_cap(), self.settings()["ai_daily_cap_usd"]
        return most if own is None else min(ai.checked_cap(own), most)

    def set_ask_first(self, kinds, who, user=None):
        """user: who did it, for the audit log."""
        kinds, before = sorted(set(kinds)), sorted(self.world.ask_first_kinds)
        self.store.set_setting("ask_first", kinds, by=who, note=user and audit.setting(user, "ask_first", kinds, before))
        self.world.ask_first_kinds = set(kinds)

    def admin_name(self):
        return next((u["name"] for u in self.store.list_users() if u["role"] == "logistics_admin" and u["status"] == "active"),
                    "the company admin")

    # ---------- company setup from a file ----------
    def saved_setup(self):
        return self.store.get_settings({v: [] for v in SETUP_KEYS.values()} | {REPLACE_KEY: False})

    def guide(self):
        return {"skipped": [], "finished_at": None} | self.store.get_settings({GUIDE_KEY: {}})[GUIDE_KEY]

    def setup_state(self):
        """The first-run setup of a new live company; None for a simulation. finished: the admin said so, or they work
        with it already (a first order). ready: it has vehicles, so there is a day to run."""
        if not self.tracking or self.id == DEFAULT_COMPANY:
            return None
        if not self._set_up:
            self._set_up = bool(self.guide()["finished_at"]) or self.real_order_since(0)
        return {"finished": self._set_up, "ready": bool(self.world.vehicles)}

    def real_order_since(self, seq):
        """Did a person make an order after number seq? The demo tour's sample orders don't count."""
        typed = self.world.SIMULATED
        with self.world.lock:
            for j in self.world.jobs.values():
                if int(j["id"][1:]) > seq and not j.get("sample") and (j.get("created_by") or not typed):
                    return True
        return self.store.real_order_since(seq, typed)

    def places(self):
        """{key: (name, lat, lon)} to pick for an order. A live company doesn't get FleetMind's made-up depot, unless it
        uses it."""
        with self.world.lock:
            out = dict(self.world.locations)
            if not self.world.SIMULATED and out.get(SAMPLE_DEPOT) == LOCATIONS[SAMPLE_DEPOT] \
                    and not any(v["home"] == SAMPLE_DEPOT for v in self.world.vehicles.values()):
                del out[SAMPLE_DEPOT]
        return out

    # ---------- undo for "Replace the sample fleet" ----------
    def fleet_record(self, rows, before, by):
        """What is needed to go back, taken before the vehicles of a file (rows) replace the sample fleet; None if they
        replace nothing. before: the saved vehicles until now. Call under world.lock."""
        w, ids = self.world, {r["id"] for r in rows}
        samples = w.sample_vehicle_ids()
        gone = set(samples) - ids - {r["id"] for r in before}
        if not gone:
            return None
        back = [vid for vid in samples if vid in gone | ids]
        return snapshot._json({
            "at": time.time(), "sim": w.sim, "seq": w.seq["job"], "by": by, "file": sorted(ids), "removed": len(gone),
            "vehicles": [{k: x for k, x in w.vehicles[vid].items() if k not in ("route", "cum")} for vid in back],
            "rows": [r for r in before if r["id"] in ids],
            "plans": [p for p in w.service_plans.values() if p["vehicle_id"] in back],
            "jobs": {w.vehicles[vid]["job_id"]: vid for vid in back if w.vehicles[vid]["job_id"]}})

    def replaced_fleet(self):
        """(the fleet_record with "until", None) while it can still be undone, else (None, why not)."""
        text = self.store.part(UNDO_PART)
        if not text:
            return None, "there is nothing to undo"
        u = json.loads(text)
        u["until"] = u["at"] + UNDO_DAYS * 86400
        if time.time() >= u["until"]:
            return None, f"too late: the sample fleet was replaced more than {UNDO_DAYS} days ago"
        if self.real_order_since(u["seq"]):
            return None, "too late: an order has been made since the sample fleet was replaced"
        return u, None

    def undo_replace(self, user):
        """The sample fleet comes back and the vehicles of the file go; those added later stay. (how many sample vehicles
        came back, None) or (None, why not)."""
        w, key = self.world, SETUP_KEYS["vehicles"]
        with self.setup_lock:
            with w.lock:                         # no order can come in between
                u, why = self.replaced_fleet()
                if not u:
                    return None, why
                before, back = {r["id"] for r in u["rows"]}, {v["id"] for v in u["vehicles"]}
                leave = {vid for vid in u["file"] if vid in w.vehicles} - before - back
                for x in self.store.list_users():        # a driver must not be left with a vehicle that is gone
                    if x["vehicle_id"] in leave:
                        return None, f"{x['vehicle_id']} is the vehicle of the user {x['username']}: give them another one first"
                w.remove_vehicles([vid for vid in u["file"] if vid in back or vid not in before],
                                  said=f"{user['name']} brought the sample fleet back: {u['removed']} sample vehicles.")
                w.bring_back(u["vehicles"], u["sim"])
                w.service_plans |= {p["id"]: p for p in u["plans"]}
                for jid, vid in u["jobs"].items():             # the order may go to its old vehicle again
                    if vid in w.jobs.get(jid, {}).get("exclude", ()):
                        w.jobs[jid]["exclude"].remove(vid)
                setup_import.apply(w, "vehicles", [{k: x for k, x in r.items() if k != "odometer_km"}
                                                   for r in u["rows"] if r["id"] not in back and r["id"] in w.vehicles])
                w.audit(user, "import.undo_replace", "", f"sample vehicles back: {u['removed']}")
            rows = [r for r in self.saved_setup()[key] if r["id"] not in u["file"]] + u["rows"]
            self.store.sync(w, settings={key: rows, REPLACE_KEY: False}, by=user["name"], keep={UNDO_PART: None})
        return u["removed"], None

    def remove_sample_fleet(self, keep, by=None, world=None):
        """Take the sample vehicles off the fleet, except any whose id the company imported as its own."""
        w = world or self.world
        return w.remove_vehicles([vid for vid in w.sample_vehicle_ids() if vid not in keep], by=by)

    def apply_saved_setup(self, world=None):
        """A new world: put the company's imported depots, vehicles and drivers in (in that order) and its customer
        addresses, and take the sample fleet off if the company replaced it."""
        w, saved = world or self.world, self.saved_setup()
        places.apply(w, places.saved(self.store))
        for kind in setup_import.KINDS:
            if saved[SETUP_KEYS[kind]]:
                setup_import.apply(w, kind, saved[SETUP_KEYS[kind]])
        if saved[REPLACE_KEY] and saved[SETUP_KEYS["vehicles"]]:
            self.remove_sample_fleet({r["id"] for r in saved[SETUP_KEYS["vehicles"]]}, by="Saved company setup", world=w)

    def finish_setup(self, w):
        """A world that goes on has the setup already, except a new type or depot of a vehicle that was on a job when
        the file was imported: that applies once it is free (see setup_import)."""
        said = {r["id"] for r in self.saved_setup()[SETUP_KEYS["vehicles"]] if r.get("odometer_km") is not None}
        for v in w.vehicles.values():       # saved before the app knew which odometers are real
            if not w.SIMULATED and "odo_known" not in v:
                w.odometer_is(v, v["odometer"])
                v["odo_known"], v["odo_base"]["at"] = v["id"] in said, 0      # when it was read isn't known: any file is newer
                if not v["odo_known"]:
                    del v["odo_base"]
        rows = [{k: x for k, x in r.items() if k not in ("odometer_km", "driver")}
                for r in self.saved_setup()[SETUP_KEYS["vehicles"]] if r["id"] in w.vehicles]
        setup_import.apply(w, "vehicles", [r for r in rows if (r["type"], r["home_depot"])
                                           != (w.vehicles[r["id"]]["type"], w.vehicles[r["id"]]["home"])])


class Tenants:
    """Every active company on this server."""
    def __init__(self, store):
        self.store, self._t, self._lock = store, {}, threading.Lock()
        for info in store.companies():
            if info["status"] == "active":
                self._t[info["id"]] = self._make(info)

    def _make(self, info):
        return Tenant(info, self.store if info["id"] == self.store.company else self.store.for_company(info["id"]))

    def get(self, cid):
        return self._t.get(cid)

    def ai_cap(self, cid):
        """For ai.plug_in. A company that isn't active here gets no AI."""
        t = self.get(cid)
        return t.ai_cap() if t else 0.0

    def all(self):
        return list(self._t.values())

    def of_device(self, imei):
        """The live company a Teltonika device belongs to, or None. Only for the gateway route."""
        owner = self.store.device_owner(imei)
        t = owner and self.get(owner[0])
        return t if t and t.tracking else None

    def stop(self):
        for t in self.all():
            t.stop()

    def disable(self, cid, note=None):
        """Nobody of this company can sign in any more, and its world stops. Nothing is deleted. False if it isn't active."""
        if cid == DEFAULT_COMPANY:
            raise ValueError("the demo company can't be disabled")
        with self._lock:
            if self.store.set_company_status(cid, "disabled", note, only_if=("active",)) is None:
                return False
            if t := self._t.pop(cid, None):
                t.stop()
                t.store.replaced = True              # a request that is still running can't save anything any more
        return True

    def enable(self, cid, note=None):
        """A disabled company goes on where it stopped. False if it isn't disabled."""
        with self._lock:
            info = self.store.set_company_status(cid, "active", note, only_if=("disabled",))
            if info is None:
                return False
            t = self._t[cid] = self._make(info)
        t.start()
        return True

    def remove(self, cid, note=None):
        """Delete a disabled company for good: its photos, then every row. If that fails halfway, the company stays in the
        list as "deleting" and this can be done again. Returns (rows, photos), or None if it isn't disabled."""
        if cid == DEFAULT_COMPANY:
            raise ValueError("the demo company can't be deleted")
        with self._lock:
            if cid in self._t or not self.store.set_company_status(cid, "deleting", only_if=("disabled", "deleting")):
                return None
            files = photos.delete_company(cid)
            return self.store.delete_company(cid, note), files

    def create(self, name, mode, note=None):
        """A new company, started. The id comes from the name: "SIA Ātrais Ceļš" -> sia-atrais-cels."""
        if mode not in MODES:
            raise ValueError("mode must be simulation or live")
        base = slug(name)
        with self._lock:
            info = next(filter(None, (self.store.add_company(f"{base}-{n}" if n > 1 else base, name, mode, note)
                                      for n in range(1, 1000))))
            t = self._t[info["id"]] = self._make(info)
        t.start()
        return t


def slug(name):
    import unicodedata
    ascii_ = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", ascii_).strip("-")[:48] or "company"
