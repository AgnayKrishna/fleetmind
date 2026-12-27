"""Live GPS of one company: takes readings from its trackers, cleans them (trackers/track.py), keeps the history and puts
the vehicles where they really are. A live company is only moved by this; a simulation has no Tracking at all.

Two ways in: a Mapon account, asked once a minute by a thread per company (so one company's slow or broken tracker
delays nobody else), and Teltonika devices, whose gateway posts to /api/trackers/gateway.

When a vehicle counts as silent ("No signal since ..."), from its last good position:
  ignition on, moving, or not known          15 minutes
  standing, and the tracker doesn't say ignition   1 hour
  ignition off (parked: devices then sleep and report rarely)   25 hours
  its tracker was disconnected                at once
A vehicle that never reported has no position ("No position yet"): the map doesn't show it, and planning counts from its
home depot.

Lock order: Tracking.lock, then world.lock, never the other way round. No network call under either.
"""
import logging
import threading
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import OperationalError

from . import sealed
from .services import haversine
from .trackers.base import AccountProblem, RateLimited, Reading, TrackerError, WrongKey
from .trackers.mapon import MaponAdapter
from .trackers.track import Track
from .words import count

log = logging.getLogger(__name__)
NAMES = {"mapon": "Mapon", "teltonika": "Teltonika", "telegram": "Telegram"}
ACTIVE_S, STANDING_S, PARKED_S = 15 * 60, 3600, 25 * 3600
STANDING_KMH = 5

POLL_S = 60
MAX_WAIT_S = 900                      # after errors the time between questions doubles, up to this
WRONG_KEY_S = 3600
FILL_GAP = timedelta(minutes=5)       # silent longer than this and moved: ask for the stored route in between ...
FILL_BACK = timedelta(days=3)         # ... at most this far back
FILLS_PER_POLL = 5
SAME_PLACE_KM, SAME_PLACE_S = 0.03, 600      # a vehicle that stands still: one stored point per 10 minutes is enough
MAX_UNITS_ASKED = 50                  # more vehicles than this: ask for the whole account, or the address gets too long
DEFAULT_DAYS = 90


# ---------------- pure: a vehicle's saved GPS state (World.vehicles[id]["gps"]) ----------------
def signal(gps, now_s):
    """ok | no_signal | never. gps: see as_gps, or None."""
    if not gps or gps["at"] is None:
        return "never"
    if gps.get("cut"):
        return "no_signal"
    speed = gps["speed_kmh"]
    limit = ACTIVE_S
    if speed is None or speed < STANDING_KMH:
        if gps["ignition"] is False:
            limit = PARKED_S
        elif gps["ignition"] is None and speed is not None:
            limit = STANDING_S
    return "no_signal" if now_s - gps["at"] >= limit else "ok"


def as_gps(track, source):
    """What is saved with the vehicle: the last good position, and what the newest message of any kind said."""
    p, h = track.last, track.heard
    return {"at": p and p.at.timestamp(), "lat": p and p.lat, "lon": p and p.lon, "heading": p and p.heading,
            "heard": h.at.timestamp(), "speed_kmh": h.speed_kmh, "ignition": h.ignition, "odometer_km": h.odometer_km,
            "source": source}


def as_track(gps):
    """The Track that goes on from a saved state."""
    if not gps:
        return Track()
    last = None
    if gps["at"] is not None:
        last = Reading("", datetime.fromtimestamp(gps["at"], UTC), gps["lat"], gps["lon"], gps["speed_kmh"], gps["heading"])
    t = Track(last)
    t.heard = Reading("", datetime.fromtimestamp(gps["heard"], UTC), speed_kmh=gps["speed_kmh"], ignition=gps["ignition"],
                      odometer_km=gps["odometer_km"], fix=False)
    return t


def imei_error(imei):
    """15 digits, the last one a check digit (Luhn): catches most typing mistakes."""
    if len(imei) != 15 or not (imei.isascii() and imei.isdigit()):
        return "an IMEI has 15 digits; it is printed on the device"
    total = sum(sum(divmod(int(d) * (2 if i % 2 else 1), 10)) for i, d in enumerate(imei))
    return "this IMEI has a typing mistake: its last digit doesn't fit the others" if total % 10 else None


def _iso(ts):
    return None if ts is None else datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")


class Refused(Exception):
    """A change that can't be made. The text is safe to show."""


class Tracking:
    def __init__(self, company, world, store, clock=None, transport=None):
        """clock and transport (httpx): for tests."""
        self.company, self.world, self.store = company, world, store
        self.clock, self.transport = clock or (lambda: datetime.now(UTC)), transport
        self.lock = threading.RLock()
        self.inbox, self.inbox_lock = [], threading.Lock()      # see take_device
        self.wake = threading.Event()         # something changed: ask now
        self.tracks, self.saved = {}, {}      # per vehicle: its Track, and (time, lat, lon) of the last stored point
        self.gaps = {}                        # vehicle -> (unit, start, end): a stored route still to ask for
        self.last_ok, self.error, self.fails = None, None, 0
        self._adapter = None                  # (sealed key, MaponAdapter)
        self._restore()

    def _restore(self):
        """Normally the position is in the saved day. If that was lost, or the app was killed before the day was saved,
        the history has a newer one: a device doesn't send again what was confirmed."""
        with self.world.lock:
            saved = {vid: (v.get("gps"), v.get("gps_from", 0)) for vid, v in self.world.vehicles.items()}
        for vid, (gps, since) in saved.items():
            if gps and gps.get("cut"):
                continue
            p = self.store.latest_location(vid)
            if p and p["at"] > since and p["at"] > ((gps or {}).get("at") or 0):
                t = Track(Reading("", datetime.fromtimestamp(p["at"], UTC), p["lat"], p["lon"], p["speed_kmh"], p["heading"],
                                  odometer_km=p["odometer_km"]))
                self.world.gps_update(vid, as_gps(t, gps and gps["source"]), 0)

    # ---------------- readings in ----------------
    def take(self, by_vehicle, source):
        """{vehicle: [Reading]}: clean, store, show. Raises if storing failed; then nothing was taken, so the same
        readings can come again."""
        now = self.clock()
        with self.lock:
            points, moved, saved = [], [], dict(self.saved)
            oldest = now - timedelta(days=self.store.get_settings({"location_days": DEFAULT_DAYS})["location_days"])
            for vid, readings in by_vehicle.items():
                track = self._track(vid)
                if track is None:
                    continue
                heard = track.heard
                good, km = track.add_all(readings, now)
                points += [(vid, p) for p in good if p.at >= oldest and self._worth_storing(vid, p)]
                if track.heard is not heard or good:
                    moved.append((vid, track, km))
            try:
                self.store.save_locations(points)
            except Exception:
                for vid in by_vehicle:
                    self.tracks.pop(vid, None)      # made again from what the vehicle has
                self.saved = saved
                raise
            for vid, track, km in moved:
                self.world.gps_update(vid, as_gps(track, source), km, track.heard)

    def _track(self, vid):
        if vid not in self.tracks:
            with self.world.lock:
                v = self.world.vehicles.get(vid)
                if v is None:
                    return None
                self.tracks[vid] = as_track(v.get("gps"))
        return self.tracks[vid]

    def _worth_storing(self, vid, p):
        at, last = p.at.timestamp(), self.saved.get(vid)
        if last and 0 < at - last[0] < SAME_PLACE_S and haversine(last[1], last[2], p.lat, p.lon) < SAME_PLACE_KM:
            return False
        if not last or at > last[0]:
            self.saved[vid] = (at, p.lat, p.lon)
        return True

    def take_device(self, imei, readings):
        """From the Teltonika gateway. False if the device isn't in a vehicle of this company (any more).
        Many devices send at the same moment, each in its own request. Whoever gets the lock stores what all of them
        brought in one transaction: one save each made them wait in line until no thread was left for other requests."""
        mine = {"imei": imei, "readings": readings, "done": False, "ok": False, "error": None}
        with self.inbox_lock:
            self.inbox.append(mine)
        with self.lock:
            if not mine["done"]:
                self._take_inbox()
        if mine["error"]:
            raise mine["error"]
        return mine["ok"]

    def _take_inbox(self):
        """Call under self.lock. Every request gets its own answer. If storing them together failed, each vehicle is
        tried alone, so one device with bad data never holds up the others; not if the database itself is away."""
        with self.inbox_lock:
            waiting, self.inbox = self.inbox, []
        try:
            devices, by_vehicle = self.store.devices({m["imei"] for m in waiting}), {}
            for m in waiting:
                vid = devices.get(m["imei"])
                m["ok"] = vid is not None and vid in self.world.vehicles
                if m["ok"]:
                    by_vehicle.setdefault(vid, []).extend(m["readings"])
                    m["vid"] = vid
            try:
                if by_vehicle:
                    self.take(by_vehicle, "teltonika")
            except OperationalError:
                raise
            except Exception:  # noqa: BLE001 - see above
                for vid, readings in by_vehicle.items():
                    try:
                        self.take({vid: readings}, "teltonika")
                    except Exception as e:  # noqa: BLE001 - raised again in the requests of this vehicle
                        for m in waiting:
                            if m.get("vid") == vid:
                                m["error"] = e
        except Exception as e:  # noqa: BLE001 - raised again in each request
            for m in waiting:
                m["error"] = e
        finally:
            for m in waiting:
                m["done"] = True

    def take_phone(self, vid, reading):
        """From a driver's live location in Telegram. False if the vehicle has a real tracker: a vehicle has one source."""
        with self.lock:
            matched = ((self.store.tracker("mapon") or {}).get("units") or {}).values()
            if vid not in self.world.vehicles or vid in matched or vid in self.store.devices().values():
                return False
            self.take({vid: [reading]}, "telegram")
            return True

    # ---------------- Mapon: asking ----------------
    def start(self):
        threading.Thread(target=self._run, daemon=True, name=f"tracking-{self.company}").start()

    def _run(self):
        while not self.world.stopped:
            self.wake.clear()
            try:
                wait = self.poll()
            except Exception as e:  # noqa: BLE001 - e.g. the database is away; the text could carry data, so only its kind
                log.error("company %s: reading the tracker failed (%s)", self.company, type(e).__name__)
                wait = MAX_WAIT_S / 3
            self.wake.wait(wait)

    def _mapon(self, row):
        if not self._adapter or self._adapter[0] != row["sealed_key"]:
            if self._adapter:
                self._adapter[1].close()
            self._adapter = (row["sealed_key"], MaponAdapter(sealed.unseal(self.company, "mapon", row["sealed_key"]), self.transport))
        return self._adapter[1]

    def poll(self):
        """Ask Mapon once. Returns the seconds to wait before the next time."""
        if self.store.replaced:                # a newer process does this now
            return MAX_WAIT_S
        row = self.store.tracker("mapon")
        units = {u: vid for u, vid in (row["units"] if row else {}).items() if vid in self.world.vehicles}
        if not units:
            return MAX_WAIT_S                  # connecting or matching a vehicle wakes the thread
        try:
            adapter = self._mapon(row)
            readings = [r for r in adapter.latest(units if len(units) <= MAX_UNITS_ASKED else None) if r.device_id in units]
            with self.lock:
                if self.store.tracker("mapon") != row:       # disconnected or matched differently in the meantime
                    return 0
                self._note_gaps(readings, units)
                self.take({units[r.device_id]: [r] for r in readings}, "mapon")
                if self.fails >= 3:
                    self.world.add_log("Orchestrator", "Mapon answers again.")
                self.last_ok, self.error, self.fails = self.clock().timestamp(), None, 0
        except (TrackerError, sealed.CantOpen) as e:
            return self._failed(e)
        return self._fill_gaps(adapter, row)

    def _failed(self, e):
        lasting = isinstance(e, (WrongKey, AccountProblem, sealed.CantOpen))
        new = str(e) != self.error
        self.error, self.fails = str(e), self.fails + 1
        if (new and lasting) or (self.fails == 3 and not lasting):
            self.world.add_log("Orchestrator", f"No live positions from Mapon: {e}", "alert")
        if lasting:
            return WRONG_KEY_S if not isinstance(e, AccountProblem) else MAX_WAIT_S
        wait = min(MAX_WAIT_S, POLL_S * 2 ** min(self.fails - 1, 10))
        return max(wait, e.retry_after) if isinstance(e, RateLimited) else wait

    def _note_gaps(self, readings, units):
        for r in readings:
            vid = units[r.device_id]
            last = getattr(self._track(vid), "last", None)
            if last and r.has_position and r.at - last.at > FILL_GAP and haversine(last.lat, last.lon, r.lat, r.lon) > 0.2:
                start = min(last.at, self.gaps[vid][1]) if vid in self.gaps else last.at
                self.gaps[vid] = (r.device_id, max(start, r.at - FILL_BACK), r.at)

    def _fill_gaps(self, adapter, row):
        """The stored routes of vehicles that were heard again, for the history. A few per round."""
        for vid, gap in list(self.gaps.items())[:FILLS_PER_POLL]:
            unit, start, end = gap
            try:
                points = [p for p in adapter.history(unit, start, end) if start < p.at < end]
            except RateLimited as e:
                return max(POLL_S, e.retry_after)
            except TrackerError as e:
                log.warning("company %s: the route in a gap could not be read (%s)", self.company, type(e).__name__)
                points = []
            with self.lock:
                if self.store.tracker("mapon") != row:
                    return 0
                self.take({vid: points}, "mapon")
                if self.gaps.get(vid) == gap:
                    del self.gaps[vid]
        return POLL_S

    # ---------------- what the company admin does ----------------
    def connect(self, key, by, note=None):
        """Check a Mapon key with Mapon, then keep it (encrypted). Returns the vehicles of the account.
        note (here and below): for the audit log, saved together with the change."""
        if problem := sealed.problem():
            raise Refused(problem)
        adapter = MaponAdapter(key, self.transport)
        try:
            found = adapter.units()
        finally:
            adapter.close()
        ids = {u.id for u in found}
        with self.lock:
            row = self.store.tracker("mapon")
            old = row["units"] if row else {}
            new = {u: vid for u, vid in old.items() if u in ids}
            self.store.save_tracker("mapon", sealed.seal(self.company, "mapon", key.strip()), new, by, note)
            self._source_changed(old, new)
            self.last_ok, self.error, self.fails = self.clock().timestamp(), None, 0
        self.world.add_log("Fleet manager", f"{by} connected a Mapon account with {count(len(found), 'vehicle')}.", "approval")
        self.wake.set()
        return found

    def units(self):
        """The vehicles of the connected account, to match them with ours."""
        row = self.store.tracker("mapon")
        if row is None:
            raise Refused("no Mapon account is connected")
        adapter = MaponAdapter(sealed.unseal(self.company, "mapon", row["sealed_key"]), self.transport)
        try:
            return adapter.units()
        finally:
            adapter.close()

    def set_units(self, units, by, note=None):
        """{Mapon's vehicle id: our vehicle}, all of them."""
        with self.lock:
            row = self.store.tracker("mapon")
            if row is None:
                raise Refused("no Mapon account is connected")
            used = list(units.values())
            if bad := [vid for vid in used if vid not in self.world.vehicles]:
                raise Refused(f"unknown vehicles: {', '.join(bad[:5])}")
            if twice := sorted({vid for vid in used if used.count(vid) > 1}):
                raise Refused(f"{twice[0]} is chosen twice")
            if both := sorted(set(used) & set(self.store.devices().values())):
                raise Refused(f"{both[0]} already has a Teltonika device: a vehicle has one tracker")
            self.store.save_tracker("mapon", units=units, note=note)
            self._source_changed(row["units"], units)
        self.world.add_log("Fleet manager", f"{by} matched {count(len(units), 'vehicle')} with Mapon.", "approval")
        self.wake.set()

    def disconnect(self, by, note=None):
        with self.lock:
            row = self.store.tracker("mapon")
            if row is None:
                raise Refused("no Mapon account is connected")
            self.store.delete_tracker("mapon", note)
            self._source_changed(row["units"], {})
            self.last_ok, self.error, self.fails = None, None, 0
        self.world.add_log("Fleet manager", f"{by} disconnected Mapon. Its key is deleted.", "approval")

    def _source_changed(self, old, new):
        """Another tracker in a vehicle: its position starts again. None any more: silent from now on."""
        old, new = ({vid: u for u, vid in m.items()} for m in (old, new))
        for vid in old.keys() | new.keys():
            if old.get(vid) != new.get(vid):
                self._forget(vid, again=vid in new)

    def _forget(self, vid, again):
        for d in (self.tracks, self.saved, self.gaps):
            d.pop(vid, None)
        self.world.gps_cut(vid, again)

    def add_device(self, imei, vid, by, note=None):
        with self.lock:
            if vid not in self.world.vehicles:
                raise Refused("pick a vehicle of your fleet")
            devices = self.store.devices()
            if imei in devices:
                raise Refused(f"this device is already in {devices[imei]}")
            if vid in devices.values():
                raise Refused(f"{vid} already has a device: remove that one first")
            if vid in ((self.store.tracker("mapon") or {}).get("units") or {}).values():
                raise Refused(f"{vid} gets its position from Mapon: a vehicle has one tracker")
            if not self.store.add_device(imei, vid, by, note):       # in another company: don't say which
                raise Refused("this device can't be added: its number is already in use. If it is yours, contact FleetMind support")
            self._forget(vid, again=True)
        self.world.add_log("Fleet manager", f"{by} added a Teltonika device to {vid}.", "approval")

    def remove_device(self, imei, by, note=None):
        with self.lock:
            vid = self.store.devices().get(imei)
            if vid is None or not self.store.remove_device(imei, note and note | {"target": vid}):
                return False
            self._forget(vid, again=False)
        self.world.add_log("Fleet manager", f"{by} removed the Teltonika device from {vid}.", "approval")
        return True

    def status(self):
        """For the settings page. Never the key, not even a part of it."""
        row, devices = self.store.tracker("mapon"), self.store.devices()
        with self.world.lock:
            heard = {vid: (v.get("gps") or {}).get("heard") for vid, v in self.world.vehicles.items()}
        return {"mapon": {"connected": row is not None, "verified": MaponAdapter.verified, "problem": sealed.problem(),
                          "connected_by": row and row["connected_by"], "connected_at": row and row["connected_at"],
                          "units": row["units"] if row else {}, "last_ok": _iso(self.last_ok), "error": self.error},
                "teltonika": {"verified": False, "devices": [{"imei": i, "vehicle": vid, "last": _iso(heard.get(vid))}
                                                             for i, vid in devices.items()]}}
