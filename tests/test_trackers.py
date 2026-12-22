"""Tracker basics: the normalised reading, a vehicle's track, and the Mapon adapter (made-up replies, no network)."""
import logging
from datetime import UTC, datetime, timedelta, timezone

import httpx
import pytest

from backend.trackers.base import (AccountProblem, BadReply, RateLimited, Reading, Unreachable, WrongKey,
                                   good_position, number, retry_seconds)
from backend.trackers.mapon import MaponAdapter
from backend.trackers.track import Track

T0 = datetime(2026, 5, 4, 8, 0, tzinfo=UTC)
RIGA, JELGAVA, TALLINN = (56.95, 24.11), (56.65, 23.71), (59.44, 24.75)


def at(minutes, place=RIGA, **kw):
    return Reading("d1", T0 + timedelta(minutes=minutes), *place, **kw)


def now(minutes):
    return T0 + timedelta(minutes=minutes)


# ---------- readings ----------
def test_a_reading_is_in_utc_and_needs_a_time_zone():
    r = Reading("d", datetime(2026, 5, 4, 11, tzinfo=timezone(timedelta(hours=3))), *RIGA)
    assert r.at == T0 and r.at.utcoffset() == timedelta(0)
    with pytest.raises(ValueError):
        Reading("d", datetime(2026, 5, 4, 11))


def test_positions_and_numbers():
    assert good_position(*RIGA) and good_position(0, 24)
    for bad in ((0, 0), (None, 24), (91, 0), (10, 181), (float("nan"), 1), (float("inf"), 1)):
        assert not good_position(*bad), bad
    assert number("12.5") == 12.5 and number(0) == 0
    for bad in (True, None, "x", "nan", [], 10 ** 400, "inf"):
        assert number(bad) is None, bad
    assert number(101, 0, 100) is None


def test_retry_after_as_seconds_date_or_nothing():
    assert retry_seconds("7", T0) == 7
    assert retry_seconds("Mon, 04 May 2026 08:02:00 GMT", T0) == 120
    assert retry_seconds(None, T0) == retry_seconds("soon", T0) == 60
    assert retry_seconds("999999", T0) == 3600 and retry_seconds("-5", T0) == 1


# ---------- track ----------
def test_normal_driving_counts_distance():
    t = Track()
    assert t.status(now(0)) == "never" and t.no_signal_since(now(0)) is None
    first = t.add(at(0), now(0))
    assert (first.kind, first.km, len(first.store)) == ("ok", 0, 1)
    second = t.add(at(40, JELGAVA), now(40))
    assert second.kind == "ok" and 40 < second.km < 43
    assert t.last.at == now(40) and t.status(now(41)) == "ok"


def test_silence_is_no_signal_since_the_last_point():
    t = Track(gap_min=15)
    t.add(at(0), now(0))
    assert t.status(now(14)) == "ok"
    assert t.status(now(15)) == "no_signal" and t.no_signal_since(now(15)) == T0
    t.add(at(60), now(60))
    assert t.status(now(60)) == "ok"


def test_late_points_are_kept_but_never_move_the_vehicle_back():
    t = Track()
    t.add(at(0), now(0))
    t.add(at(40, JELGAVA), now(40))
    late = t.add(at(20, (56.8, 23.9)), now(41))
    assert late.kind == "late" and late.store and late.km == 0
    assert (t.last.lat, t.last.lon) == JELGAVA
    assert t.add(at(20, (56.8, 23.9)), now(42)).kind == "repeat"
    assert t.add(at(21, TALLINN), now(42)).store == []             # a late point that can't be true


def test_repeated_points_are_ignored():
    t = Track()
    t.add(at(0), now(0))
    again = t.add(at(0), now(1))
    assert again.kind == "repeat" and again.store == []
    t = Track(last=at(0))                                          # also after a restart
    assert t.add(at(0), now(1)).kind == "repeat"


def test_one_wild_point_is_never_shown():
    t = Track()
    t.add(at(0), now(0))
    assert t.add(at(1, TALLINN), now(1)).kind == "jump"
    assert (t.last.lat, t.last.lon) == RIGA
    back = t.add(at(2), now(2))
    assert back.kind == "ok" and back.store == [at(2)] and back.km < 0.1


def test_a_jump_is_accepted_when_the_next_points_confirm_it():
    t = Track(confirm=2)
    t.add(at(0), now(0))
    assert [t.add(at(m, TALLINN), now(m)).kind for m in (1, 2)] == ["jump", "jump"]
    assert t.add(at(2, TALLINN), now(3)).kind == "repeat"          # the same point again confirms nothing
    done = t.add(at(3, TALLINN), now(3))
    assert done.kind == "ok" and done.jumped and [r.at for r in done.store] == [now(1), now(2), now(3)]
    assert (t.last.lat, t.last.lon) == TALLINN and done.km > 250


def test_wild_points_that_disagree_confirm_nothing():
    t = Track()
    t.add(at(0), now(0))
    for m, place in enumerate([TALLINN, (48.1, 11.5), TALLINN, (48.1, 11.5), TALLINN], 1):
        assert t.add(at(m, place), now(m)).kind == "jump"
    assert (t.last.lat, t.last.lon) == RIGA


def test_gps_noise_while_standing_is_not_a_jump():
    t = Track()
    t.add(at(0), now(0))
    assert t.add(Reading("d1", T0 + timedelta(seconds=1), 56.9505, 24.11), now(1)).kind == "ok"      # 55 m in 1 s


@pytest.mark.parametrize("bad", [dict(place=(0, 0)), dict(place=(None, None)), dict(place=(95, 24)), dict(fix=False)])
def test_no_position_doesnt_move_the_vehicle_and_is_still_silence(bad):
    t = Track(gap_min=15)
    t.add(at(0), now(0))
    got = t.add(at(20, **bad, fuel_l=80), now(20))
    assert got.kind == "no_fix" and got.store == []
    assert t.last.at == T0 and t.status(now(20)) == "no_signal"
    assert t.heard.fuel_l == 80                                    # but the fuel level did arrive


def test_wrong_clocks_are_refused():
    t = Track(future_s=120)
    assert t.add(at(3), now(0)).kind == "bad_time"
    assert t.add(at(2), now(0)).kind == "ok"
    assert t.add(at(-60 * 24 * 365), now(0)).kind == "bad_time"    # a year ago: the device's clock was reset
    assert t.last.at == now(2)


def test_a_batch_is_taken_in_time_order():
    t = Track()
    points, km = t.add_all([at(40, JELGAVA), at(0), at(20, (56.8, 23.9)), at(0)], now(40))
    assert [p.at for p in points] == [now(0), now(20), now(40)] and 40 < km < 45


# ---------- Mapon ----------
KEY = "made-up-key-123"
UNIT = {"unit_id": 7, "number": "AB1234", "label": "VOLVO FH", "lat": 56.95, "lng": 24.11, "direction": 90, "speed": 62,
        "mileage": 113746523, "last_update": "2026-05-04T08:00:00Z", "state": {"name": "driving"},
        "fuel": [{"type": "CAN", "metrics": "L", "value": 205, "last_update": "2026-05-04T07:59:00Z"}]}


def mapon(answer):
    """An adapter whose server is a function(request) -> (status, body) or Response. Also returns the requests seen."""
    seen = []

    def handler(request):
        seen.append(request)
        got = answer(request)
        return got if isinstance(got, httpx.Response) else httpx.Response(got[0], json=got[1])
    return MaponAdapter(KEY, transport=httpx.MockTransport(handler)), seen


def units(*items):
    return 200, {"data": {"units": list(items)}}


def test_mapon_units_and_check():
    a, seen = mapon(lambda r: units(UNIT, {"no": "id"}))
    assert a.check() == 1 and not a.verified
    assert [(u.id, u.plate, u.name) for u in a.units()] == [("7", "AB1234", "VOLVO FH")]
    assert seen[0].headers["key"] == KEY and KEY not in str(seen[0].url)
    assert seen[0].url.path == "/api/v1/unit/list.json"


def test_mapon_current_reading():
    a, seen = mapon(lambda r: units(UNIT))
    [r] = a.readings(T0 - timedelta(minutes=1), ["7"])
    assert (r.device_id, r.at, r.lat, r.lon, r.speed_kmh, r.heading) == ("7", T0, 56.95, 24.11, 62, 90)
    assert (r.fuel_l, r.fuel_pct, r.odometer_km, r.ignition) == (205, None, 113746.523, True)
    assert seen[0].url.params.get_list("include[]") == ["fuel", "ignition"]
    assert seen[0].url.params.get_list("unit_id[]") == ["7"]
    assert a.readings(T0) == []                                    # nothing newer


@pytest.mark.parametrize("said, want", [("on", True), ("off", False), (1, True), ({"value": "0"}, False), (None, None),
                                        ({"odd": 1}, None)])
def test_mapon_ignition_in_any_form(said, want):
    a, _ = mapon(lambda r: units(UNIT | {"ignition": said, "state": {"name": "standing"}}))
    assert a.readings(T0 - timedelta(minutes=1))[0].ignition is want


def test_mapon_odd_values_are_not_said():
    a, _ = mapon(lambda r: units(UNIT | {"lat": None, "speed": "fast", "mileage": None, "fuel": {"x": 1}, "state": None},
                                 UNIT | {"state": {"name": "nogps"}}, UNIT | {"last_update": None}))
    odd, nogps = a.readings(T0 - timedelta(minutes=1))
    assert not odd.has_position and odd.speed_kmh is odd.odometer_km is odd.fuel_l is odd.ignition is None
    assert not nogps.has_position


def test_mapon_fills_a_gap_from_the_stored_route():
    route = {"unit_id": 7, "routes": [
        {"type": "stop", "start": {"time": "2026-05-04T07:00:00Z", "lat": 56.65, "lng": 23.71}, "end": {"time": "x"}},
        {"type": "route", "decoded_route": {"points": [
            {"gmt": "2026-05-04T07:30:00Z", "lat": 56.8, "lng": 23.9, "speed": 80}, {"gmt": "bad"}]}}]}
    a, seen = mapon(lambda r: units(UNIT) if "unit/list" in r.url.path else units(route))
    got = a.readings(T0 - timedelta(hours=2))
    assert [(r.at.hour, r.at.minute, r.speed_kmh) for r in got] == [(7, 0, None), (7, 30, 80), (8, 0, 62)]
    p = seen[1].url.params
    assert (p["unit_id"], p["from"], p["till"]) == ("7", "2026-05-04T06:00:00Z", "2026-05-04T08:00:00Z")


def test_mapon_history_asks_at_most_31_days_at_a_time():
    a, seen = mapon(lambda r: units())
    assert a.history("7", T0 - timedelta(days=70), T0) == [] and len(seen) == 3


def problem(code):
    return 200, {"error": {"code": code, "msg": f"bad key {KEY}"}}


@pytest.mark.parametrize("answer, error", [
    (problem(1004), WrongKey), (problem(1005), WrongKey), ((401, {}), WrongKey), ((403, {}), WrongKey),
    (problem(1011), RateLimited), (problem(1012), AccountProblem), (problem(1008), AccountProblem),
    (problem(1001), Unreachable), ((503, {}), Unreachable), (problem(1002), BadReply), ((200, {"data": []}), BadReply),
    ((200, {"data": {}}), BadReply), ((302, {"data": {"units": []}}), BadReply), ((200, [1]), BadReply)])
def test_mapon_errors_are_clear_and_never_show_the_key(answer, error):
    a, _ = mapon(lambda r: answer)
    with pytest.raises(error) as e:
        a.check()
    assert KEY not in repr(e.value) and e.value.__context__ is None


def test_mapon_not_json_timeouts_and_rate_limit():
    a, _ = mapon(lambda r: httpx.Response(200, text="<html>"))
    with pytest.raises(BadReply):
        a.check()
    a, _ = mapon(lambda r: httpx.Response(429, headers={"Retry-After": "12"}))
    with pytest.raises(RateLimited) as e:
        a.check()
    assert e.value.retry_after == 12
    for exc in (httpx.ConnectError, httpx.ReadTimeout):
        def fail(request, exc=exc):
            raise exc(KEY)
        a, _ = mapon(fail)
        with pytest.raises(Unreachable) as e:
            a.check()
        assert KEY not in str(e.value) and e.value.__context__ is None and e.value.__cause__ is None


def test_mapon_key_is_not_in_repr_or_logs(caplog):
    caplog.set_level(logging.DEBUG)
    a, _ = mapon(lambda r: units(UNIT))
    a.readings(T0 - timedelta(hours=1))
    assert KEY not in repr(a) and KEY not in caplog.text
    for bad in ("", None, "two words", "line\nbreak", "kļūda"):
        with pytest.raises(WrongKey) as e:
            MaponAdapter(bad)
        assert not bad or bad not in str(e.value)
