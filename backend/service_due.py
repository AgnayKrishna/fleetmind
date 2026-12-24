"""Service reminders by km or by date: "Oil change every 40 000 km or 12 months", "Insurance ends on 31.03.2027".
Pure functions: a rule, the odometer and today's date in; ok / due soon / overdue / unknown out.

A rule: {"name", "vehicle_id" (None = every vehicle), "every_km", "every_months", "due_date" (one fixed date instead
of every ...), "last_km", "last_date" (when it was last done), "warn_km", "warn_days"}. For a rule for every vehicle,
the last time it was done differs per vehicle: pass it as `last` (or `done` in for_fleet).

Whatever isn't known is said, never guessed: "ok" needs every part of the rule to be known. The date of a km rule is
only an estimate from the recent km per day, and the text says so.
"""
from calendar import monthrange
from datetime import date, datetime, timedelta

from .untrusted import plain

STATUSES = ("overdue", "due soon", "unknown", "ok")        # most urgent first
WARN_KM, WARN_DAYS = 1000, 30
OLD_DAYS = 30                    # an odometer reading older than this no longer proves "ok"
AVG_WINDOW, AVG_MIN_DAYS, AVG_MIN_READINGS = 90, 14, 3
MAX_EVERY_KM, MAX_MONTHS, MAX_KM = 1_000_000, 240, 3_000_000


def _day(x):
    if x is None or x == "":
        return None
    if isinstance(x, datetime):
        return x.date()
    return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


def _show(d):
    return d.strftime("%d.%m.%Y")


def _km(n):
    return f"{n:,} km".replace(",", " ")


def _days(n):
    return f"{n} day{'' if n == 1 else 's'}"


def add_months(day, months):
    """The same day some months later, or the month's last day: 31 Jan + 1 month = 28 (or 29) Feb."""
    y, m = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(y, m + 1, min(day.day, monthrange(y, m + 1)[1]))


def clean_rule(rule):
    """The checked rule with dates as dates and the warning limits filled in. Raises ValueError with a clear text."""
    def whole(name, lo, hi):
        v = rule.get(name)
        if v is None or v == "":
            return None
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not lo <= v <= hi or v != int(v):
            raise ValueError(f"{name} must be a whole number between {lo} and {hi}")
        return int(v)

    def day(name):
        try:
            return _day(rule.get(name))
        except ValueError:
            raise ValueError(f"{name} must be a date like 2026-12-31")

    name = plain(rule.get("name") or "", 60)
    if not name:
        raise ValueError("the reminder needs a name, like Oil change")
    out = {"name": name, "vehicle_id": rule.get("vehicle_id") or None, "every_km": whole("every_km", 1, MAX_EVERY_KM),
           "every_months": whole("every_months", 1, MAX_MONTHS), "due_date": day("due_date"),
           "last_km": whole("last_km", 0, MAX_KM), "last_date": day("last_date"),
           "warn_km": whole("warn_km", 0, MAX_EVERY_KM), "warn_days": whole("warn_days", 0, 3650)}
    if rule.get("id") is not None:
        out["id"] = rule["id"]
    every = out["every_km"] or out["every_months"]
    if bool(every) == bool(out["due_date"]):
        raise ValueError("give either every N km and/or every N months, or one fixed date")
    if out["every_km"] and out["warn_km"] is not None and out["warn_km"] >= out["every_km"]:
        raise ValueError("the warning in km must be less than the interval")
    if out["every_months"] and out["warn_days"] is not None and out["warn_days"] >= out["every_months"] * 28:
        raise ValueError("the warning in days must be less than the interval")
    if out["warn_km"] is None:             # a short interval gets a short warning, or it would always be "due soon"
        out["warn_km"] = min(WARN_KM, (out["every_km"] or 10 * WARN_KM) // 10)
    if out["warn_days"] is None:
        out["warn_days"] = min(WARN_DAYS, (out["every_months"] or 12) * 7)
    return out


def _points(readings, today):
    return sorted((_day(d), km) for d, km in readings or () if km is not None and _day(d) <= today)


def daily_km(readings, today):
    """Average km per day over the last 90 days, or None: it needs readings on 3 days, at least 14 days apart, that
    never go backwards. readings: [(date, km), ...]"""
    today = _day(today)
    pts = [p for p in _points(readings, today) if p[0] >= today - timedelta(days=AVG_WINDOW)]
    if len({d for d, _ in pts}) < AVG_MIN_READINGS or any(b[1] < a[1] for a, b in zip(pts, pts[1:])):
        return None
    days = (pts[-1][0] - pts[0][0]).days
    return round((pts[-1][1] - pts[0][1]) / days, 1) if days >= AVG_MIN_DAYS else None


def check(rule, today, odometer=None, odometer_date=None, readings=(), last=None, vehicle_id=None):
    """The state of one reminder for one vehicle.

    odometer       km now, or None: then the newest of `readings` [(date, km), ...] is used
    odometer_date  when it was read; None = it is the current value
    last           {"km", "date"}: when it was last done on this vehicle (instead of the rule's last_km / last_date)

    Returns {"name", "vehicle_id", "status", "km_left", "days_left", "due_km", "due_date", "estimated_date",
    "km_per_day", "odometer_old", "text"}. km_left and days_left are negative when overdue."""
    rule, today = clean_rule(rule), _day(today)
    if last:
        rule = clean_rule({**rule, "last_km": last.get("km"), "last_date": last.get("date")})
    pts = _points(readings, today)
    read_on = _day(odometer_date)
    if read_on and read_on > today:        # a reading from the future proves nothing
        read_on = odometer = None
    if odometer is None and pts:
        read_on, odometer = pts[-1]
    age = max(0, (today - read_on).days) if read_on and odometer is not None else 0
    out = {"name": rule["name"], "vehicle_id": vehicle_id or rule["vehicle_id"], "status": "ok", "km_left": None,
           "days_left": None, "due_km": None, "due_date": None, "estimated_date": None,
           "km_per_day": daily_km(readings, today), "odometer_old": age > OLD_DAYS}
    parts = []
    if rule["every_km"]:
        parts.append(_by_km(rule, today, odometer, read_on, age, out))
    if rule["every_months"] or rule["due_date"]:
        parts.append(_by_date(rule, today, out))
    parts.sort(key=lambda p: STATUSES.index(p[0]))
    out["status"] = parts[0][0]
    out["text"] = f"{rule['name']}: " + "; ".join(text for _, text in parts)
    return out


def _by_km(rule, today, odometer, read_on, age, out):
    """(status, text) of the km part; fills in the km fields and the estimated date."""
    if rule["last_km"] is None:
        return "unknown", "the km of the last time isn't known"
    out["due_km"] = rule["last_km"] + rule["every_km"]
    if odometer is None:
        return "unknown", f"due at {_km(out['due_km'])}, but the odometer isn't known"
    if odometer < rule["last_km"]:
        return "unknown", f"the odometer ({_km(round(odometer))}) is lower than at the last time: check both numbers"
    left = out["km_left"] = round(out["due_km"] - odometer)
    if left < 0:
        return "overdue", f"overdue by {_km(-left)}"
    per_day, guess = out["km_per_day"], ""
    now_left = left - (per_day or 0) * age               # what is probably left today, when the reading is some days old
    if per_day and now_left / per_day < 3650:
        out["estimated_date"] = today + timedelta(days=max(0, int(now_left / per_day)))
        guess = f" (about {_show(out['estimated_date'])}, an estimate from {per_day:g} km a day)"
    old = f", by a reading from {_show(read_on)}" if out["odometer_old"] else ""
    if left <= rule["warn_km"]:
        return "due soon", f"due in {_km(left)}{old}{guess}"
    if per_day and now_left <= rule["warn_km"]:
        return "due soon", f"probably due soon: {_km(left)} left on {_show(read_on)}{guess}"
    if out["odometer_old"] and not per_day:
        return "unknown", f"{_km(left)} left on {_show(read_on)}, but that odometer reading is {_days(age)} old"
    return "ok", f"{_km(left)} left{old}{guess}"


def _by_date(rule, today, out):
    """(status, text) of the date part; fills in the date fields."""
    due = rule["due_date"]
    if not due:
        if rule["last_date"] is None:
            return "unknown", "the date of the last time isn't known"
        if rule["last_date"] > today:
            return "unknown", f"the date of the last time ({_show(rule['last_date'])}) is in the future"
        due = add_months(rule["last_date"], rule["every_months"])
    left = (due - today).days
    out["due_date"], out["days_left"] = due, left
    if left < 0:
        return "overdue", f"overdue by {_days(-left)} (it was due on {_show(due)})"
    if left <= rule["warn_days"]:
        return "due soon", f"due {'today' if not left else 'in ' + _days(left)} ({_show(due)})"
    return "ok", f"{_days(left)} left (due on {_show(due)})"


def for_fleet(rules, vehicles, today, done=None):
    """All reminders of all vehicles, most urgent first. vehicles: [{"id", "odometer"?, "odometer_date"?, "readings"?}].
    done: {(rule id or name, vehicle id): {"km", "date"}}. A vehicle's own rule replaces the general one of that name."""
    out, done = [], done or {}
    rules = [clean_rule(r) for r in rules]
    own = {(r["name"].lower(), r["vehicle_id"]) for r in rules if r["vehicle_id"]}
    for v in vehicles:
        for r in rules:
            if r["vehicle_id"] not in (None, v["id"]) or not r["vehicle_id"] and (r["name"].lower(), v["id"]) in own:
                continue
            last = done.get((r.get("id", r["name"]), v["id"]))
            out.append(check(r, today, v.get("odometer"), v.get("odometer_date"), v.get("readings") or (), last,
                             v["id"]) | {"rule_id": r.get("id")})
    far = 10 ** 9
    return sorted(out, key=lambda x: (STATUSES.index(x["status"]), far if x["days_left"] is None else x["days_left"],
                                      far if x["km_left"] is None else x["km_left"], x["vehicle_id"], x["name"]))
