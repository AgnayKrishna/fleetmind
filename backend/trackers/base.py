"""What every GPS tracker gives us, whatever its make: one normalised Reading, the adapter to ask for them, and
clear errors. An error text never contains a key: it says what to do, not what was sent.
"""
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime


@dataclass(frozen=True)
class Reading:
    """One moment of one device. None = the device does not say. fix=False: alive, but it doesn't know where it is."""
    device_id: str
    at: datetime                       # aware, UTC
    lat: float | None = None
    lon: float | None = None
    speed_kmh: float | None = None
    heading: float | None = None       # degrees, 0 = north
    fuel_l: float | None = None
    fuel_pct: float | None = None
    odometer_km: float | None = None
    ignition: bool | None = None
    fix: bool = True

    def __post_init__(self):
        if self.at.tzinfo is None:
            raise ValueError("a reading needs a time with a time zone")
        object.__setattr__(self, "at", self.at.astimezone(UTC))

    @property
    def has_position(self):
        return self.fix and good_position(self.lat, self.lon)


@dataclass(frozen=True)
class Unit:
    """A vehicle as the tracker company knows it, so a user can match it to a FleetMind vehicle."""
    id: str
    plate: str = ""
    name: str = ""


def good_position(lat, lon):
    """In range and not 0,0 (what trackers send when they have no position)."""
    if lat is None or lon is None or not (math.isfinite(lat) and math.isfinite(lon)):
        return False
    return -90 <= lat <= 90 and -180 <= lon <= 180 and not (abs(lat) < 0.001 and abs(lon) < 0.001)


def number(x, low=-math.inf, high=math.inf):
    """x as a float within low..high, or None. Accepts "12.5", refuses True, NaN and text."""
    if isinstance(x, bool) or not isinstance(x, (int, float, str)):
        return None
    try:
        v = float(x)
    except (ValueError, OverflowError):
        return None
    return v if math.isfinite(v) and low <= v <= high else None


class TrackerError(Exception):
    """Something is wrong with the tracker account or its reply. The text is safe to show."""


class WrongKey(TrackerError):
    """The key is missing, mistyped or withdrawn: asking again doesn't help."""


class AccountProblem(TrackerError):
    """The key is right, but the account may not do this (suspended, no vehicles, not in the plan)."""


class RateLimited(TrackerError):
    """Too many questions. Ask again after retry_after seconds."""
    def __init__(self, message, retry_after=60):
        super().__init__(message)
        self.retry_after = retry_after


class Unreachable(TrackerError):
    """No answer, a timeout, or the service itself is down: try again later."""


class BadReply(TrackerError):
    """An answer we can't read."""


def retry_seconds(value, now, default=60):
    """A Retry-After header (seconds or a date) as seconds, 1 s to 1 hour."""
    s = number(value)
    if s is None and value:
        try:
            s = (parsedate_to_datetime(value) - now).total_seconds()
        except (ValueError, TypeError):
            s = None
    return int(min(3600, max(1, default if s is None else s)))


class TrackerAdapter:
    """One tracker account of one company. Subclasses fill in units, readings and history."""
    name = ""
    verified = False                   # True only after a test with a real account

    def check(self):
        """Is the key good? Returns the number of vehicles; raises a TrackerError with the reason if not."""
        return len(self.units())

    def units(self):
        """[Unit, ...]"""
        raise NotImplementedError

    def latest(self, unit_ids=None):
        """The newest reading of every vehicle, whatever its age (a parked vehicle's can be old)."""
        raise NotImplementedError

    def readings(self, since, unit_ids=None):
        """Readings newer than since (aware datetime), oldest first; all vehicles unless unit_ids is given."""
        raise NotImplementedError

    def history(self, unit_id, start, end):
        """Stored points of one vehicle, oldest first. Empty when the service has none."""
        return []

    def close(self):
        pass
