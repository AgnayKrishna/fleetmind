"""One Tenant per company: its world (live fleet or simulation), agent team, Telegram bot and its own view of the
database. An endpoint only ever gets the Tenant of the signed-in user (app.require_role), so an order or vehicle id
from another company simply isn't there."""
import os
import re
import threading

from . import auth, quotes, setup_import
from .agents import AgentTeam
from .db import DEFAULT_COMPANY
from .sim import World

MODES = ("simulation", "live")
SETUP_KEYS = {k: f"setup_{k}" for k in setup_import.KINDS}
REPLACE_KEY = "setup_replace_sample"


class Tenant:
    def __init__(self, info, store):
        self.id, self.info, self.store = info["id"], info, store
        job_seq, appr_seq = store.next_seq()
        self.world = World(seed=int(os.getenv("SEED", "7")), job_seq=job_seq, appr_seq=appr_seq, mode=info["mode"])
        self.team = AgentTeam(self.world)
        self.bot = None
        self.world.ask_first_kinds = set(self.settings()["ask_first"]) & set(self.world.ACTION_KINDS)
        self.world.memory = list(reversed(store.list_memory(200)))     # oldest first, like the log
        self.apply_saved_setup()

    def start(self):
        threading.Thread(target=self.world.run_forever, daemon=True).start()
        self.store.start(self.world)

    # ---------- settings ----------
    def settings(self):
        defaults = auth.DEFAULT_SETTINGS | quotes.DEFAULTS
        if self.id != DEFAULT_COMPANY:
            defaults["company_name"] = self.info["name"]
        return self.store.get_settings(defaults)

    def rates(self):
        s = self.settings()
        return {k: float(s[k]) for k in quotes.DEFAULTS}

    def set_ask_first(self, kinds, who):
        kinds = sorted(set(kinds))
        self.store.set_setting("ask_first", kinds, by=who)
        self.world.ask_first_kinds = set(kinds)

    def admin_name(self):
        return next((u["name"] for u in self.store.list_users() if u["role"] == "logistics_admin" and u["status"] == "active"),
                    "the company admin")

    # ---------- company setup from a file ----------
    def saved_setup(self):
        return self.store.get_settings({v: [] for v in SETUP_KEYS.values()} | {REPLACE_KEY: False})

    def remove_sample_fleet(self, keep, by=None):
        """Take the sample vehicles off the fleet, except any whose id the company imported as its own."""
        return self.world.remove_vehicles([vid for vid in self.world.sample_vehicle_ids() if vid not in keep], by=by)

    def apply_saved_setup(self):
        """After a restart: put the company's imported depots, vehicles and drivers back (in that order), and take
        the sample fleet off again if the company replaced it."""
        saved = self.saved_setup()
        for kind in setup_import.KINDS:
            if saved[SETUP_KEYS[kind]]:
                setup_import.apply(self.world, kind, saved[SETUP_KEYS[kind]])
        if saved[REPLACE_KEY] and saved[SETUP_KEYS["vehicles"]]:
            self.remove_sample_fleet({r["id"] for r in saved[SETUP_KEYS["vehicles"]]}, by="Saved company setup")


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

    def all(self):
        return list(self._t.values())

    def create(self, name, mode):
        """A new company, started. The id comes from the name: "SIA Ātrais Ceļš" -> sia-atrais-cels."""
        if mode not in MODES:
            raise ValueError("mode must be simulation or live")
        base = slug(name)
        with self._lock:
            info = next(filter(None, (self.store.add_company(f"{base}-{n}" if n > 1 else base, name, mode)
                                      for n in range(1, 1000))))
            t = self._t[info["id"]] = self._make(info)
        t.start()
        return t


def slug(name):
    import unicodedata
    ascii_ = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", ascii_).strip("-")[:48] or "company"
