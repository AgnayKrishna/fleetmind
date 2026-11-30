"""Driving-time co-pilot: EU Regulation (EC) No 561/2006 driving and rest rules for one driver.

Pure functions on a small record of minutes, so the rules can be tested without the simulation.
All times are minutes (sim minutes in FleetMind).

The rules used (articles of 561/2006):
- Art. 7  Break: after 4 h 30 driving, a break of at least 45 min. It may be split into 15 min then 30 min.
- Art. 6  Daily driving: at most 9 h, extended to 10 h at most twice a week.
- Art. 6  Weekly driving: at most 56 h. Any two weeks in a row: at most 90 h.
- Art. 8  Daily rest: 11 h (or a reduced 9 h, at most 3 times between two weekly rests), finished within
          24 h of the end of the previous daily or weekly rest. So a regular rest must start within 13 h
          of the start of the driving day (15 h when a reduced rest is still available).
- Art. 8  Weekly rest: 45 h (or a reduced 24 h), starting no later than 6 x 24 h after the previous one ended.

What this module does not do: tachograph data, multi-manning, ferry/train interruptions, the
compensation for reduced weekly rests, or the Art. 12 emergency exception. It is a planning aid,
not a legal record.
"""
from dataclasses import dataclass

BREAK_AFTER = 270            # 4 h 30 driving
BREAK_FULL = 45
BREAK_SPLIT_FIRST = 15       # 15 + 30
BREAK_SPLIT_SECOND = 30
DAILY_DRIVE = 540            # 9 h
DAILY_DRIVE_EXTENDED = 600   # 10 h, twice a week
EXTENSIONS_PER_WEEK = 2
WEEKLY_DRIVE = 3360          # 56 h
FORTNIGHT_DRIVE = 5400       # 90 h
DAILY_REST = 660             # 11 h
DAILY_REST_REDUCED = 540     # 9 h, at most 3 times between weekly rests
REDUCED_RESTS_ALLOWED = 3
DAY_WINDOW = 1440            # the daily rest must be finished within 24 h of the day's start
WEEKLY_REST = 2700           # 45 h
WEEKLY_REST_REDUCED = 1440   # 24 h
WEEKLY_REST_DUE = 6 * 1440   # start the weekly rest within 6 x 24 h of the last one ending

# warn before running out
WARN_BREAK = 30              # break due within 30 min of driving
WARN_DAY = 60                # under 1 h of driving left today
WARN_WEEK = 240              # under 4 h of driving left this week
WARN_DAILY_REST = 60         # daily rest must start within 1 h
WARN_WEEKLY_REST = 1440      # weekly rest due within 24 h


@dataclass
class DriverHours:
    """Minutes driven and when rests happened. One per driver (a driver drives one vehicle in FleetMind)."""
    drive_since_break: float = 0.0     # driving since the last qualifying break
    split_break_done: bool = False     # the 15 min first part of a split break was taken
    drive_today: float = 0.0           # driving since the last daily rest
    day_start: float = 0.0             # when the last daily (or weekly) rest ended
    extended_days: int = 0             # days this week already driven over 9 h (not counting today)
    reduced_rests: int = 0             # 9 h daily rests used since the last weekly rest
    drive_week: float = 0.0            # driving since the last weekly rest
    drive_prev_week: float = 0.0       # driving in the week before that
    week_start: float = 0.0            # when the last weekly rest ended


# The simulation keeps these flat on each vehicle dict: drive_today and drive_since_break under their
# own names (older code reads them), the rest with an h_ prefix.
_PLAIN = ("drive_since_break", "drive_today")
_PREFIXED = ("split_break_done", "day_start", "extended_days", "reduced_rests", "drive_week",
             "drive_prev_week", "week_start")


def load(v):
    h = DriverHours(**{k: v[k] for k in _PLAIN})
    for k in _PREFIXED:
        if f"h_{k}" in v:
            setattr(h, k, v[f"h_{k}"])
    return h


def save(v, h: DriverHours):
    for k in _PLAIN:
        v[k] = getattr(h, k)
    for k in _PREFIXED:
        v[f"h_{k}"] = getattr(h, k)


# ---------------- events ----------------
def drive(h: DriverHours, minutes):
    h.drive_since_break += minutes
    h.drive_today += minutes
    h.drive_week += minutes


def take_break(h: DriverHours, minutes):
    """A pause from driving. 45 min (or 30 min after an earlier 15 min part) resets the 4.5 h count."""
    if minutes >= BREAK_FULL or (h.split_break_done and minutes >= BREAK_SPLIT_SECOND):
        h.drive_since_break = 0.0
        h.split_break_done = False
    elif minutes >= BREAK_SPLIT_FIRST:
        h.split_break_done = True


def daily_rest(h: DriverHours, end, minutes):
    """A daily rest that ended at `end`. 11 h is regular; 9 h counts as one of the 3 reduced rests.
    Returns False (and changes nothing) when it is too short to be a daily rest."""
    if minutes < DAILY_REST_REDUCED:
        return False
    if minutes < DAILY_REST:
        h.reduced_rests += 1
    if h.drive_today > DAILY_DRIVE:
        h.extended_days += 1
    h.drive_today = 0.0
    h.drive_since_break = 0.0
    h.split_break_done = False
    h.day_start = end
    return True


def weekly_rest(h: DriverHours, end, minutes):
    """A weekly rest (24 h or more) that ended at `end` starts a new week."""
    if minutes < WEEKLY_REST_REDUCED:
        return False
    if h.drive_today > DAILY_DRIVE:
        h.extended_days += 1
    h.drive_prev_week = h.drive_week
    h.drive_week = 0.0
    h.drive_today = 0.0
    h.drive_since_break = 0.0
    h.split_break_done = False
    h.extended_days = 0
    h.reduced_rests = 0
    h.day_start = h.week_start = end
    return True


# ---------------- limits ----------------
def can_extend(h: DriverHours):
    """A 10 h day is still allowed this week (today not counted yet)."""
    return h.extended_days < EXTENSIONS_PER_WEEK


def daily_limit(h: DriverHours):
    """9 h is the normal day. Once a driver goes past 9 h, today is a 10 h day if an extension is left."""
    if h.drive_today > DAILY_DRIVE and can_extend(h):
        return DAILY_DRIVE_EXTENDED
    return DAILY_DRIVE


def week_left(h: DriverHours):
    return min(WEEKLY_DRIVE - h.drive_week, FORTNIGHT_DRIVE - h.drive_week - h.drive_prev_week)


def plan_left(h: DriverHours):
    """Driving a dispatcher may plan today without using an extension: 9 h day, weekly and 2-week limits."""
    return max(0.0, min(DAILY_DRIVE - h.drive_today, week_left(h)))


def status(h: DriverHours, now, resting_since=None):
    """Everything the co-pilot shows for one driver at sim time `now`.
    resting_since: when the driver stopped working, if they are off duty now. Then no daily-rest deadline
    warning: a parked driver isn't told to start a rest they're already on."""
    limit = daily_limit(h)
    today_left = limit - h.drive_today
    wk_left = week_left(h)
    fortnight_binds = FORTNIGHT_DRIVE - h.drive_week - h.drive_prev_week < WEEKLY_DRIVE - h.drive_week
    break_in = BREAK_AFTER - h.drive_since_break
    break_len = BREAK_SPLIT_SECOND if h.split_break_done else BREAK_FULL
    reduced_ok = h.reduced_rests < REDUCED_RESTS_ALLOWED
    rest_len = DAILY_REST_REDUCED if reduced_ok else DAILY_REST
    rest_latest = h.day_start + DAY_WINDOW - rest_len       # latest start that still fits the 24 h window
    weekly_due = h.week_start + WEEKLY_REST_DUE
    drive_left = min(today_left, wk_left)                     # until a daily or weekly rest
    stop_in = min(break_in, drive_left)                       # until the next stop of any kind

    if today_left == drive_left:
        binding = "day"
    else:
        binding = "fortnight" if fortnight_binds else "week"
    checks = []      # (level, code, minutes, text) worst first after sorting
    if h.drive_since_break > BREAK_AFTER:
        checks.append(("over", "break_over", -break_in, f"Over 4 h 30 without a break by {fmt(-break_in)}. Stop for {break_len} min."))
    elif break_in <= 0:
        checks.append(("now", "break_now", 0, f"Break now: {break_len} min."))
    elif break_in <= WARN_BREAK:
        checks.append(("soon", "break_soon", break_in, f"Break due in {fmt(break_in)} of driving ({break_len} min)."))
    if drive_left < 0:
        what = {"day": "daily", "week": "weekly 56 h", "fortnight": "two-week 90 h"}[binding]
        checks.append(("over", f"{binding}_over", -drive_left, f"Over the {what} driving limit by {fmt(-drive_left)}."))
    elif drive_left == 0 and binding == "day" and limit == DAILY_DRIVE and can_extend(h):
        left = EXTENSIONS_PER_WEEK - h.extended_days
        checks.append(("soon", "day_extend", 0, f"9 h of driving reached. A 10 h day is allowed "
                       f"({left} of {EXTENSIONS_PER_WEEK} left this week); otherwise daily rest now."))
    elif drive_left == 0:
        checks.append(("now", f"{binding}_now", 0, "No driving time left: " +
                       ("daily rest now." if binding == "day" else "weekly rest needed.")))
    elif binding == "day" and drive_left <= WARN_DAY:
        checks.append(("soon", "day_soon", drive_left, f"{fmt(drive_left)} of driving left today."))
    elif binding != "day" and drive_left <= WARN_WEEK:
        what = "this week" if binding == "week" else "in the two-week limit"
        checks.append(("soon", f"{binding}_soon", drive_left, f"{fmt(drive_left)} of driving left {what}."))
    if resting_since is not None:
        pass                       # off duty now: the daily rest is under way
    elif now > rest_latest:
        checks.append(("over", "rest_over", now - rest_latest,
                       f"Daily rest ({fmt(rest_len)}) should have started {fmt(now - rest_latest)} ago."))
    elif rest_latest - now <= WARN_DAILY_REST and h.drive_today > 0:
        checks.append(("soon", "rest_soon", rest_latest - now, f"Daily rest ({fmt(rest_len)}) must start within {fmt(rest_latest - now)}."))
    if now > weekly_due:
        checks.append(("over", "weekly_rest_over", now - weekly_due, "Weekly rest (45 h) is overdue."))
    elif weekly_due - now <= WARN_WEEKLY_REST:
        checks.append(("soon", "weekly_rest_soon", weekly_due - now, f"Weekly rest (45 h) due within {fmt(weekly_due - now)}."))
    order = {"over": 0, "now": 1, "soon": 2}
    checks.sort(key=lambda c: (order[c[0]], c[2]))
    level = checks[0][0] if checks else "ok"
    return {
        "level": level,
        "warning": None if not checks else {"code": checks[0][1], "text": checks[0][3], "min": round(checks[0][2])},
        "warnings": [{"level": c[0], "code": c[1], "text": c[3], "min": round(c[2])} for c in checks],
        "drive_today_min": round(h.drive_today),
        "drive_left_today_min": round(max(0, drive_left)),
        "daily_limit_min": limit,
        "extended_today": h.drive_today > DAILY_DRIVE,
        "extensions_left": max(0, EXTENSIONS_PER_WEEK - h.extended_days - (1 if h.drive_today > DAILY_DRIVE else 0)),
        "can_extend_today": h.drive_today <= DAILY_DRIVE and can_extend(h),
        "drive_week_min": round(h.drive_week),
        "drive_left_week_min": round(max(0, wk_left)),
        "fortnight_binds": fortnight_binds,
        "next_break": {"in_min": round(max(0, break_in)), "length_min": break_len},
        "stop_in_min": round(max(0, stop_in)),
        "next_stop": "break" if break_in <= drive_left else ("daily_rest" if binding == "day" else "weekly_rest"),
        "daily_rest": {"length_min": rest_len, "latest_start": round(rest_latest), "reduced_left": REDUCED_RESTS_ALLOWED - h.reduced_rests},
        "weekly_rest": {"due_by": round(weekly_due), "length_min": WEEKLY_REST},
    }


# ---------------- planning a trip over more than one day ----------------
DUTY_WINDOW = DAY_WINDOW - DAILY_REST     # 13 h: a regular daily rest must start this long after the day began


def plan_trip(h: DriverHours, now, legs, max_rests=1):
    """Plan legs [("drive", minutes) or ("work", minutes) (loading, unloading)] from `now` for this driver,
    within the rules: a 45 min break after 4 h 30 of driving, at most 9 h of driving a day (no extension is
    planned in), a regular 11 h daily rest that starts within 13 h of the day's start, and the 56 h / 90 h
    weekly limits. The driver's current hours are the starting point; `h` itself is not changed.

    Returns {"ok", "reason", "end", "rests", "breaks", "drive_min", "segments": [{"kind", "start", "min"}]}.
    kind is drive, work, break or rest. ok=False when the trip needs more than max_rests daily rests, or the
    weekly driving left (week_left) is too short: then the driver needs a weekly rest first."""
    t = float(now)
    since_break, today, day_start = h.drive_since_break, h.drive_today, h.day_start
    split = h.split_break_done
    week = week_left(h)
    segs, rests, breaks, driven = [], 0, 0, 0.0

    def add(kind, minutes):
        nonlocal t
        if segs and segs[-1]["kind"] == kind and kind in ("drive", "work"):
            segs[-1]["min"] += minutes
        else:
            segs.append({"kind": kind, "start": t, "min": minutes})
        t += minutes

    def rest():
        nonlocal today, since_break, day_start, rests, split
        add("rest", DAILY_REST)
        today = since_break = 0.0
        split = False
        day_start = t
        rests += 1

    def fail(reason):
        return {"ok": False, "reason": reason, "end": t, "rests": rests, "breaks": breaks, "drive_min": round(driven),
                "segments": _rounded(segs)}

    for kind, minutes in legs:
        left = float(minutes)
        if kind == "work":
            if t + left > day_start + DUTY_WINDOW:      # loading would run past the day: rest first
                if rests >= max_rests:
                    return fail("needs more than one night's rest")
                rest()
            add("work", left)
            continue
        while left > 1e-6:
            if week - driven <= 1e-6:
                return fail("not enough weekly driving time left (56 h / 90 h): a weekly rest comes first")
            step = min(left, DAILY_DRIVE - today, BREAK_AFTER - since_break, day_start + DUTY_WINDOW - t,
                       week - driven)
            if step > 1e-6:
                add("drive", step)
                left -= step
                today += step
                since_break += step
                driven += step
            if left <= 1e-6:
                break
            if today >= DAILY_DRIVE - 1e-6 or t >= day_start + DUTY_WINDOW - 1e-6:
                if rests >= max_rests:
                    return fail("needs more than one night's rest")
                rest()
            elif since_break >= BREAK_AFTER - 1e-6:
                length = BREAK_SPLIT_SECOND if split else BREAK_FULL
                add("break", length)
                since_break, split = 0.0, False
                breaks += 1
    return {"ok": True, "reason": None, "end": t, "rests": rests, "breaks": breaks, "drive_min": round(driven),
            "segments": _rounded(segs)}


def _rounded(segs):
    return [{"kind": s["kind"], "start": round(s["start"], 1), "min": round(s["min"])} for s in segs]


def fmt(minutes):
    m = max(0, round(minutes))
    return f"{m // 60} h {m % 60:02d}" if m >= 60 else f"{m} min"
