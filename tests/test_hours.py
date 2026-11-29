"""Driving-time co-pilot: EU Regulation 561/2006 rules (backend/hours.py) and how the sim, the dashboard
state and the driver's phone use them. Run: AGENT_MODE=rules python -m pytest tests"""
import os
import sys
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import hours  # noqa: E402
from backend.hours import DriverHours, status  # noqa: E402
from backend.sim import World  # noqa: E402

H = 60


def fresh(**kw):
    return DriverHours(**kw)


# ---------------- Art. 7: breaks ----------------
def test_break_due_after_four_and_a_half_hours():
    h = fresh()
    hours.drive(h, 4 * H)
    s = status(h, 4 * H)
    assert s["next_break"] == {"in_min": 30, "length_min": 45} and s["level"] == "soon"
    assert s["warning"]["code"] == "break_soon"
    hours.drive(h, 30)
    s = status(h, 4.5 * H)
    assert s["level"] == "now" and s["warning"]["code"] == "break_now" and s["stop_in_min"] == 0
    hours.drive(h, 10)
    assert status(h, 4.7 * H)["warning"]["code"] == "break_over"


def test_45_minute_break_resets_the_count():
    h = fresh()
    hours.drive(h, 4.5 * H)
    hours.take_break(h, 44)                      # one minute short: not a break
    assert h.drive_since_break == 4.5 * H
    hours.take_break(h, 45)
    assert h.drive_since_break == 0 and h.drive_today == 4.5 * H   # the day's total keeps counting


def test_split_break_15_then_30():
    h = fresh()
    hours.drive(h, 2 * H)
    hours.take_break(h, 15)
    assert h.split_break_done and h.drive_since_break == 2 * H
    assert status(h, 0)["next_break"]["length_min"] == 30          # only the 30 min part is left
    hours.drive(h, 2 * H)
    hours.take_break(h, 30)
    assert h.drive_since_break == 0 and not h.split_break_done


def test_30_then_15_is_not_a_split_break():
    h = fresh()
    hours.drive(h, 2 * H)
    hours.take_break(h, 30)                      # counts only as a first part
    hours.take_break(h, 14)
    assert h.drive_since_break == 2 * H


# ---------------- Art. 6: daily and weekly driving ----------------
def drive_no_break(h, minutes):
    hours.drive(h, minutes)
    h.drive_since_break = 0       # these tests are about the daily total, not breaks


def test_nine_hours_a_day_ten_twice_a_week():
    h = fresh(extended_days=0)
    s = status(h, 0)
    assert s["daily_limit_min"] == 540 and s["extensions_left"] == 2 and s["can_extend_today"]
    drive_no_break(h, 8.5 * H)
    s = status(h, 8.5 * H)
    assert s["drive_left_today_min"] == 30 and s["warning"]["code"] == "day_soon"
    drive_no_break(h, 30)
    s = status(h, 9 * H)                                    # 9 h: may extend, so a warning, not a stop
    assert s["level"] == "soon" and s["warning"]["code"] == "day_extend" and "2 of 2" in s["warning"]["text"]
    drive_no_break(h, 1)
    s = status(h, 9 * H + 1)                                # now it is a 10 h day
    assert s["daily_limit_min"] == 600 and s["drive_left_today_min"] == 59 and s["extended_today"]
    assert s["extensions_left"] == 1 and s["warning"]["code"] == "day_soon"
    drive_no_break(h, 59)
    assert status(h, 10 * H)["warning"]["code"] == "day_now"


def test_no_extension_left_means_nine_hours():
    h = fresh(extended_days=2)
    drive_no_break(h, 9 * H)
    s = status(h, 9 * H)
    assert s["level"] == "now" and s["warning"]["code"] == "day_now" and s["next_stop"] == "daily_rest"
    assert not s["can_extend_today"]
    drive_no_break(h, 15)
    s = status(h, 9.25 * H)
    assert s["level"] == "over" and s["warning"]["code"] == "day_over"


def test_extension_is_counted_at_the_daily_rest():
    h = fresh()
    for day in range(3):
        hours.drive(h, 9.5 * H)                  # over 9 h: an extended day
        assert hours.daily_rest(h, (day + 1) * 1440, hours.DAILY_REST)
    assert h.extended_days == 3
    s = status(h, 3 * 1440)
    assert s["daily_limit_min"] == 540 and s["extensions_left"] == 0   # both extensions used


def test_56_hours_a_week():
    h = fresh(drive_week=54 * H)
    s = status(h, 0)
    assert s["drive_left_week_min"] == 120 and s["drive_left_today_min"] == 120
    assert s["warning"]["code"] == "week_soon" and s["next_stop"] == "weekly_rest"
    assert hours.plan_left(h) == 120


def test_90_hours_in_two_weeks():
    h = fresh(drive_week=40 * H, drive_prev_week=48 * H)
    s = status(h, 0)
    assert s["drive_left_week_min"] == 120 and s["fortnight_binds"]
    assert s["warning"]["code"] == "fortnight_soon"
    hours.drive(h, 2 * H)
    h.drive_since_break = 0
    assert status(h, 2 * H)["warning"]["code"] == "fortnight_now"


def test_weekly_rest_starts_a_new_week():
    h = fresh(drive_week=50 * H, extended_days=2, reduced_rests=3)
    assert not hours.weekly_rest(h, 100, 23 * H)        # under 24 h isn't a weekly rest
    assert hours.weekly_rest(h, 2000, 45 * H)
    assert (h.drive_week, h.drive_prev_week, h.extended_days, h.reduced_rests, h.week_start) == (0, 50 * H, 0, 0, 2000)


# ---------------- Art. 8: daily and weekly rest ----------------
def test_daily_rest_must_fit_in_24_hours():
    h = fresh(day_start=0, reduced_rests=3)              # no reduced rest left: 11 h, so start by 13:00
    hours.drive(h, 3 * H)
    h.drive_since_break = 0
    s = status(h, 12.5 * H)
    assert s["daily_rest"]["length_min"] == 660 and s["daily_rest"]["latest_start"] == 13 * H
    assert s["warning"]["code"] == "rest_soon"
    assert status(h, 13.5 * H)["warning"]["code"] == "rest_over"
    assert status(h, 13.5 * H, resting_since=12 * H)["level"] == "ok"   # parked: the rest is under way


def test_reduced_daily_rest_three_times():
    h = fresh(day_start=0)
    assert status(h, 0)["daily_rest"] == {"length_min": 540, "latest_start": 15 * H, "reduced_left": 3}
    assert not hours.daily_rest(h, 100, 8 * H)           # under 9 h isn't a daily rest
    for i in range(3):
        assert hours.daily_rest(h, 1440 * (i + 1), 9 * H)
    assert h.reduced_rests == 3 and status(h, 3 * 1440)["daily_rest"]["length_min"] == 660


def test_weekly_rest_due_after_six_days():
    h = fresh(week_start=0, day_start=5.5 * 1440)
    s = status(h, 5.5 * 1440)
    assert s["weekly_rest"]["due_by"] == 6 * 1440 and s["warning"]["code"] == "weekly_rest_soon"
    h.day_start = 6.2 * 1440
    assert status(h, 6.2 * 1440)["warning"]["code"] == "weekly_rest_over"


def test_worst_warning_first():
    h = fresh(drive_week=51.6 * H)
    hours.drive(h, 4.4 * H)               # break due in 6 min, but the 56 h week has just run out
    s = status(h, 4.4 * H)
    assert s["level"] == "now" and s["warning"]["code"] == "week_now"
    assert [w["code"] for w in s["warnings"]][:2] == ["week_now", "break_soon"]


def test_fresh_driver_is_ok():
    s = status(fresh(), 0)
    assert s["level"] == "ok" and s["warning"] is None and s["drive_left_today_min"] == 540


# ---------------- simulation, dashboard and driver phone ----------------
def make_world():
    w = World(seed=7)
    w.request_route = lambda v, lat, lon, after: None     # no routing calls
    return w


def test_sim_counts_the_week_and_dispatch_respects_it():
    w = make_world()
    v = w.vehicles["LV-T03"]                                # starts near the weekly limit
    s = w.hours_status(v)
    assert s["drive_left_week_min"] == 210 and s["level"] in ("soon", "now")
    before = v["h_drive_week"]
    v["status"], v["route"], v["route_km"], v["pos_km"] = "to_pickup", [[56.95, 24.1], [57.0, 24.2]], 1000.0, 0.0
    v["cum"] = [0.0, 1000.0]
    w._move(v, 10)
    assert v["h_drive_week"] == before + 10
    v["h_drive_week"] = 56 * H                              # no weekly hours left: never picked
    v["status"], v["job_id"] = "idle", None
    for job in list(w.jobs.values())[:5]:
        assert all(c["vehicle"] != "LV-T03" for c in w.dispatch_candidates(job, limit=30))


def test_new_day_counts_extension_and_rolls_the_week():
    w = make_world()
    v = w.vehicles["LV-V02"]                                # 5 days into the week
    v["drive_today"] = 9.5 * H
    week = v["h_drive_week"]
    w._reset_driver_hours(24 * 60 + 1)                      # a new sim day
    assert v["h_drive_week"] == 0 and v["h_drive_prev_week"] == week and v["h_extended_days"] == 0
    other = w.vehicles["LV-T01"]
    assert other["h_day_start"] == 24 * 60 + 1


def test_warning_logged_once_for_a_working_driver():
    w = make_world()
    v = w.vehicles["LV-T05"]
    v["job_id"], v["drive_since_break"] = "J999", 4.2 * H
    w._check_hours()
    w._check_hours()
    lines = [e for e in w.log if "Driving time: LV-T05" in e["text"]]
    assert len(lines) == 1 and "Break due" in lines[0]["text"] and lines[0]["extra"]["hours_code"] == "break_soon"


def test_state_and_driver_phone_show_the_co_pilot():
    from fastapi.testclient import TestClient
    from backend.app import app
    c = TestClient(app)
    c.post("/api/auth/login", json={"username": "admin", "password": "fleetmind-admin"})
    v = c.get("/api/state").json()["vehicles"][0]
    hrs = v["hours"]
    assert {"level", "warning", "drive_left_today_min", "drive_left_week_min", "next_break", "daily_rest",
            "weekly_rest"} <= hrs.keys()
    assert hrs["weekly_rest"]["due_by_str"].startswith("Day ")
    d = TestClient(app)
    d.post("/api/auth/login", json={"username": "driver", "password": "fleetmind-driver"})
    me = d.get("/api/driver/me").json()
    assert me["hours"]["daily_limit_min"] in (540, 600) and "latest_start_str" in me["hours"]["daily_rest"]
