"""Service reminders by km or date: ok, due soon, overdue or unknown, and an estimated date. Pure functions."""
from datetime import date, timedelta

import pytest

from backend import service_due as sd

TODAY = date(2026, 12, 20)
OIL = {"name": "Oil change", "every_km": 40_000, "last_km": 100_000}
CHECK = {"name": "Technical inspection", "every_months": 12, "last_date": "2026-03-01"}


@pytest.mark.parametrize("start,months,expected", [
    ("2026-01-31", 1, "2026-02-28"), ("2028-01-31", 1, "2028-02-29"), ("2028-02-29", 12, "2029-02-28"),
    ("2028-02-29", 48, "2032-02-29"), ("2026-12-31", 2, "2027-02-28"), ("2026-11-30", 1, "2026-12-30"),
    ("2026-12-15", 12, "2027-12-15"), ("2026-08-31", 1, "2026-09-30")])
def test_add_months(start, months, expected):
    assert sd.add_months(date.fromisoformat(start), months).isoformat() == expected


@pytest.mark.parametrize("odometer,status,left,text", [
    (120_000, "ok", 20_000, "Oil change: 20 000 km left"), (139_000, "due soon", 1000, "Oil change: due in 1 000 km"),
    (140_000, "due soon", 0, "Oil change: due in 0 km"), (140_001, "overdue", -1, "Oil change: overdue by 1 km"),
    (None, "unknown", None, "Oil change: due at 140 000 km, but the odometer isn't known"),
    (99_000, "unknown", None, "Oil change: the odometer (99 000 km) is lower than at the last time: check both numbers")])
def test_by_km(odometer, status, left, text):
    r = sd.check(OIL, TODAY, odometer)
    assert (r["status"], r["km_left"], r["text"]) == (status, left, text)
    assert r["due_km"] == 140_000 and r["estimated_date"] is None


@pytest.mark.parametrize("today,status,left,text", [
    ("2026-12-20", "ok", 71, "71 days left (due on 01.03.2027)"), ("2027-01-30", "due soon", 30, "due in 30 days (01.03.2027)"),
    ("2027-02-28", "due soon", 1, "due in 1 day (01.03.2027)"), ("2027-03-01", "due soon", 0, "due today (01.03.2027)"),
    ("2027-03-02", "overdue", -1, "overdue by 1 day (it was due on 01.03.2027)")])
def test_by_months(today, status, left, text):
    r = sd.check(CHECK, today)
    assert (r["status"], r["days_left"], r["text"]) == (status, left, "Technical inspection: " + text)


def test_one_fixed_date_and_own_warning():
    rule = {"name": "Insurance", "due_date": "2027-01-10", "warn_days": 20}
    assert sd.check(rule, TODAY)["status"] == "ok"
    assert sd.check(rule, "2026-12-21")["status"] == "due soon"
    assert sd.check({"name": "x", "every_km": 40_000, "last_km": 0, "warn_km": 5000}, TODAY, 35_000)["status"] == "due soon"


def test_km_and_months_together_take_the_most_urgent():
    rule = OIL | {"every_months": 12, "last_date": "2025-12-01"}
    r = sd.check(rule, TODAY, 110_000)
    assert r["status"] == "overdue" and r["km_left"] == 30_000 and r["days_left"] == -19
    assert r["text"] == "Oil change: overdue by 19 days (it was due on 01.12.2026); 30 000 km left"
    r = sd.check(rule | {"last_date": "2026-12-01"}, TODAY)                # the date is fine, but nobody knows the km
    assert r["status"] == "unknown" and r["days_left"] == 346
    r = sd.check(OIL | {"every_months": 12}, TODAY, 150_000)               # overdue by km is enough
    assert r["status"] == "overdue" and "the date of the last time isn't known" in r["text"]


def test_never_done_or_wrong_last_date_is_unknown():
    assert sd.check({"name": "x", "every_km": 1000}, TODAY, 5)["status"] == "unknown"
    r = sd.check(CHECK | {"last_date": "2027-01-01"}, TODAY)
    assert r["status"] == "unknown" and "in the future" in r["text"]


def days_ago(n):
    return TODAY - timedelta(days=n)


def test_average_km_per_day_needs_enough_readings():
    pts = [(days_ago(40), 100_000), (days_ago(20), 104_000), (days_ago(0), 108_000)]
    assert sd.daily_km(pts, TODAY) == 200
    assert sd.daily_km([(d.isoformat(), k) for d, k in reversed(pts)], TODAY) == 200
    assert sd.daily_km(pts[:2], TODAY) is None                                                # two readings
    assert sd.daily_km([(days_ago(n), 100 - n) for n in (5, 3, 1)], TODAY) is None            # too close together
    assert sd.daily_km([(days_ago(200), 1)] + pts[1:], TODAY) is None                         # too old
    assert sd.daily_km(pts + [(days_ago(1), 5)], TODAY) is None                               # goes backwards
    assert sd.daily_km(pts + [(TODAY + timedelta(days=5), 5)], TODAY) == 200                  # a future one is ignored


def test_estimated_date_is_labelled():
    pts = [(days_ago(40), 100_000), (days_ago(20), 104_000), (days_ago(0), 108_000)]
    r = sd.check(OIL, TODAY, readings=pts)                                  # the odometer comes from the newest reading
    assert r["km_left"] == 32_000 and r["estimated_date"] == TODAY + timedelta(days=160) and r["due_date"] is None
    assert r["text"] == "Oil change: 32 000 km left (about 29.05.2027, an estimate from 200 km a day)"
    parked = [(days_ago(n), 100_000) for n in (40, 20, 0)]
    assert sd.check(OIL, TODAY, readings=parked)["estimated_date"] is None


def test_an_old_odometer():
    r = sd.check(OIL, TODAY, 120_000, days_ago(60))
    assert r["status"] == "unknown" and r["odometer_old"] and "60 days old" in r["text"] and r["km_left"] == 20_000
    assert sd.check(OIL, TODAY, 141_000, days_ago(60))["status"] == "overdue"                  # it can only be worse now
    assert sd.check(OIL, TODAY, 120_000, days_ago(10))["status"] == "ok"
    assert sd.check(OIL, TODAY, 120_000, days_ago(-3))["status"] == "unknown"                  # dated in the future
    pts = [(days_ago(80), 130_000), (days_ago(60), 134_000), (days_ago(40), 138_000)]          # 200 km a day
    r = sd.check(OIL, TODAY, readings=pts)
    assert r["status"] == "due soon" and "probably due soon" in r["text"] and "estimate" in r["text"]
    assert r["km_left"] == 2000 and r["estimated_date"] == TODAY


@pytest.mark.parametrize("rule,words", [
    ({"every_km": 5}, "needs a name"), ({"name": "x"}, "give either"), ({"name": "x", "every_km": 5, "due_date": "2027-01-01"}, "give either"),
    ({"name": "x", "every_km": 0}, "every_km"), ({"name": "x", "every_km": float("nan")}, "every_km"),
    ({"name": "x", "every_km": True}, "every_km"), ({"name": "x", "every_km": "5"}, "every_km"),
    ({"name": "x", "every_months": 1.5}, "every_months"), ({"name": "x", "every_months": 9999}, "every_months"),
    ({"name": "x", "due_date": "31.12.2026"}, "due_date must be a date"),
    ({"name": "x", "every_km": 500, "warn_km": 500}, "less than the interval"),
    ({"name": "x", "every_months": 1, "warn_days": 30}, "less than the interval")])
def test_wrong_rules(rule, words):
    with pytest.raises(ValueError, match=words):
        sd.clean_rule(rule)


def test_a_short_interval_is_not_always_due_soon():
    assert sd.check({"name": "x", "every_km": 1000, "last_km": 0}, TODAY, 10)["status"] == "ok"
    assert sd.check({"name": "x", "every_months": 1, "last_date": TODAY}, TODAY)["status"] == "ok"


def test_for_fleet():
    rules = [OIL | {"id": 1, "last_km": None}, CHECK | {"id": 2}, CHECK | {"id": 3, "vehicle_id": "B", "last_date": "2025-01-01"}]
    fleet = [{"id": "A", "odometer": 50_000}, {"id": "B", "odometer": 50_000}]
    rows = sd.for_fleet(rules, fleet, TODAY, {(1, "A"): {"km": 49_000, "date": None}})
    assert [(r["vehicle_id"], r["rule_id"], r["status"]) for r in rows] == [
        ("B", 3, "overdue"), ("B", 1, "unknown"), ("A", 2, "ok"), ("A", 1, "ok")]       # B's own rule replaces rule 2
    assert rules[0]["last_km"] is None and sd.for_fleet([], fleet, TODAY) == []
