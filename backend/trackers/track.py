"""Where one vehicle is, from readings that come late, twice, wrong or not at all.

Pure: no clock (the caller passes the current time), no database, no network. After a restart, make a new Track with
last = the newest stored point. Only the newest KEEP points are remembered to spot repeats, so the table should also
refuse the same (vehicle, time) twice.
"""
import bisect
from dataclasses import dataclass, field
from datetime import timedelta

from ..services import haversine

KEEP = 2000                 # points remembered to spot repeats and to check late ones
JITTER_KM = 0.1             # GPS noise: two points a second apart may differ this much without any driving


@dataclass
class Added:
    """What happened to one reading. store: the points to save now (none, one, or a confirmed group)."""
    kind: str               # ok | late | repeat | jump | no_fix | bad_time
    store: list = field(default_factory=list)
    km: float = 0.0         # straight-line distance since the previous accepted point (0 unless the vehicle moved on)
    jumped: bool = False    # a far new place that the following points confirmed: km then includes the jump


class Track:
    def __init__(self, last=None, gap_min=15, max_kmh=160, confirm=2, future_s=120, max_age_days=60):
        """gap_min: silent this long = no signal. confirm: how many following points must agree with a far new place.
        future_s: how far a device clock may run ahead. max_age_days: older points are a broken clock."""
        self.gap = timedelta(minutes=gap_min)
        self.max_kmh, self.confirm = max_kmh, confirm
        self.future, self.max_age = timedelta(seconds=future_s), timedelta(days=max_age_days)
        self.last = last                # last good reading: what the map shows
        self.heard = last               # newest reading of any kind (fuel, ignition), even without a position
        self._points = [last] if last else []     # accepted, by time
        self._pending = []              # a far new place, waiting for the following points

    def add(self, r, now):
        """Take one reading. Returns Added."""
        if r.at > now + self.future or r.at < now - self.max_age:
            return Added("bad_time")
        if self.heard is None or r.at > self.heard.at:
            self.heard = r
        if not r.has_position:
            return Added("no_fix")
        if self.last is None:
            return self._accept([r])
        i = bisect.bisect_left(self._points, r.at, key=lambda p: p.at)
        if i < len(self._points) and self._points[i].at == r.at:
            return Added("repeat")
        if r.at < self.last.at:         # for the history only: the vehicle never moves back
            if any(not self._possible(p, r) for p in self._points[max(0, i - 1):i + 1]):
                return Added("jump")
            self._points.insert(i, r)
            del self._points[:-KEEP]
            return Added("late", [r])
        if self._possible(self.last, r):
            self._pending = [p for p in self._pending if p.at > r.at]
            return self._accept([r])
        if self._pending and r.at <= self._pending[-1].at:
            return Added("repeat" if any(p.at == r.at for p in self._pending) else "jump")
        if self._pending and self._possible(self._pending[-1], r):
            self._pending.append(r)
        else:
            self._pending = [r]
        if len(self._pending) <= self.confirm:
            return Added("jump")
        group, self._pending = self._pending, []
        return self._accept(group, jumped=True)

    def add_all(self, readings, now):
        """Take a batch in time order. Returns (points to store, km driven)."""
        done = [self.add(r, now) for r in sorted(readings, key=lambda r: r.at)]
        return [p for a in done for p in a.store], sum(a.km for a in done)

    def no_signal_since(self, now):
        """Time of the last good position when the vehicle has been silent (or without a position) too long, else None."""
        return self.last.at if self.last and now - self.last.at >= self.gap else None

    def status(self, now):
        """ok | no_signal | never"""
        return "never" if self.last is None else "no_signal" if self.no_signal_since(now) else "ok"

    def _possible(self, a, b):
        hours = abs((b.at - a.at).total_seconds()) / 3600
        return haversine(a.lat, a.lon, b.lat, b.lon) - JITTER_KM <= self.max_kmh * hours

    def _accept(self, group, jumped=False):
        km = 0.0
        for r in group:
            if self.last:
                km += haversine(self.last.lat, self.last.lon, r.lat, r.lon)
            self.last = r
        self._points = (self._points + group)[-KEEP:]
        return Added("ok", group, km, jumped)
