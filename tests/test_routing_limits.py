"""Limits around TomTom, HERE and OSRM: daily request limits, pauses (429, bad key), timeouts, bounded caches, and
trips that don't wait for each other. Every HTTP call is faked; nothing calls a provider.
Run: AGENT_MODE=rules python -m pytest tests"""
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest

from backend import services
from backend.sim import World
from test_routing import A, B, HERE_OK, OSRM_OK, PROFILE, TOMTOM_OK

C = (56.51, 21.01)                    # Liepaja
KEY = "tt-secret-key"


def provider_of(url):
    return "tiles" if "/tile/" in url else "tomtom" if "tomtom" in url else "here" if "hereapi" in url else "osrm"


class Net:
    """Fake providers with real httpx responses. status / headers per provider; hook runs before each answer."""
    def __init__(self):
        self.calls, self.status, self.headers, self.timeouts, self.params = [], {}, {}, [], []
        self.hook = lambda provider, url: None
        self.bodies = {"tomtom": TOMTOM_OK, "here": HERE_OK, "osrm": OSRM_OK, "tiles": {}}

    def __call__(self, url, params=None, timeout=None, **kw):
        if "open-meteo" in url:                               # the app's own weather request in the background
            raise RuntimeError("no weather in tests")
        p = provider_of(url)
        self.calls.append(p)
        self.timeouts.append(timeout)
        self.params.append(params)
        self.hook(p, url)
        return httpx.Response(self.status.get(p, 200), json=self.bodies[p], headers=self.headers.get(p),
                              request=httpx.Request("GET", url, params=params))


@pytest.fixture
def net(monkeypatch, tmp_path):
    monkeypatch.setenv("ROUTE_CACHE", str(tmp_path / "route_cache.json"))
    monkeypatch.setenv("TOMTOM_API_KEY", KEY)
    monkeypatch.setenv("HERE_API_KEY", "here-secret-key")
    for k in ("ROUTING_PROVIDER", "TOMTOM_DAILY_LIMIT", "TOMTOM_TILES_DAILY_LIMIT", "HERE_DAILY_LIMIT"):
        monkeypatch.delenv(k, raising=False)
    for name in ("_down_until", "_streak", "_why"):          # fresh pauses, and none left for the other tests
        monkeypatch.setattr(services, name, dict.fromkeys(getattr(services, name), 0))
    monkeypatch.setattr(services, "_last_call", [0.0])
    monkeypatch.setattr(services, "_tile_cache", {})
    monkeypatch.setattr(services, "get_routes", lambda a, b, alternatives=False, **kw: [services._straight_route(a, b)])
    services.clear_route_cache()
    fake = Net()
    monkeypatch.setattr(services.httpx, "get", fake)
    yield fake
    services.clear_route_cache()


def source(a=A, b=B, **kw):
    return services.plan_routes(a, b, vehicle=PROFILE, **kw)[0]["source"]


def info(name):
    return services.routing_info()["providers"][name]


def forget_routes():
    services.clear_route_cache()


# ---------- daily limits ----------
def test_daily_limit_moves_on_to_the_next_provider(net, monkeypatch):
    monkeypatch.setenv("TOMTOM_DAILY_LIMIT", "2")
    monkeypatch.setenv("HERE_DAILY_LIMIT", "1")
    got = []
    for _ in range(4):
        forget_routes()
        got.append(source())
    assert got == ["tomtom", "tomtom", "here", "osrm"]
    assert info("tomtom") == {"state": "limit reached", "reason": "2 of 2 requests used today (UTC)", "used": 2, "limit": 2}
    assert info("here")["state"] == "limit reached" and info("osrm") == {"state": "ok", "reason": "", "used": 1, "limit": None}


def test_failed_requests_count_and_the_count_survives_a_restart(net, monkeypatch):
    monkeypatch.setenv("TOMTOM_DAILY_LIMIT", "2")
    net.status["tomtom"] = 500
    assert source() == "here"
    assert info("tomtom")["used"] == 1
    monkeypatch.setattr(services, "_usage", {"path": None, "day": "", "used": {}})      # a restart
    net.status.clear()
    forget_routes()
    assert info("tomtom")["used"] == 1 and source() == "tomtom"
    forget_routes()
    assert source() == "here" and net.calls.count("tomtom") == 2


def test_the_count_starts_again_on_a_new_utc_day(net, monkeypatch):
    monkeypatch.setenv("TOMTOM_DAILY_LIMIT", "1")
    now = [1_800_057_599.0]                                   # one second before midnight UTC
    monkeypatch.setattr(services.time, "time", lambda: now[0])
    assert source() == "tomtom" and info("tomtom")["state"] == "limit reached"
    now[0] += 1
    assert info("tomtom") == {"state": "ok", "reason": "", "used": 0, "limit": 1}


def test_tiles_have_their_own_limit(net, monkeypatch):
    monkeypatch.setenv("TOMTOM_TILES_DAILY_LIMIT", "1")
    assert services.tomtom_tile("traffic", 8, 145, 78) and services.tomtom_tile("traffic", 8, 145, 78)   # second: cached
    assert services.tomtom_tile("traffic", 8, 146, 78) is None and net.calls == ["tiles"]
    assert info("tomtom_tiles")["state"] == "limit reached" and not services.routing_info()["tomtom_tiles"]
    assert info("tomtom") == {"state": "ok", "reason": "", "used": 0, "limit": services.DAILY_LIMITS["tomtom"][1]}


def test_default_limits_stay_below_the_free_plans():
    free_per_month = {"tomtom": 20_000, "tomtom_tiles": 200_000, "here": 5_000}
    for name, (_, limit) in services.DAILY_LIMITS.items():
        assert limit * 31 < free_per_month[name]


def test_a_broken_limit_or_file_or_a_read_only_disk_changes_nothing(net, monkeypatch, tmp_path):
    monkeypatch.setenv("TOMTOM_DAILY_LIMIT", "lots")
    (tmp_path / "route_usage.tmp").write_text('{"day": 5, "used": [', encoding="utf-8")
    assert info("tomtom")["limit"] == services.DAILY_LIMITS["tomtom"][1] and info("tomtom")["used"] == 0
    monkeypatch.setenv("ROUTE_CACHE", str(tmp_path / "missing" / "folder" / "route_cache.json"))
    assert source() == "tomtom" and info("tomtom")["used"] == 1


# ---------- pauses ----------
@pytest.mark.parametrize("header, seconds", [("120", 120), (None, 60), ("soon", 60),
                                             ("Fri, 15 Jan 2027 00:02:00 GMT", 120)])
def test_429_pauses_for_retry_after(net, monkeypatch, header, seconds):
    now = [1_799_971_200.0]                                   # Fri, 15 Jan 2027 00:00:00 UTC
    monkeypatch.setattr(services.time, "time", lambda: now[0])
    net.status["tomtom"] = 429
    net.headers["tomtom"] = {"Retry-After": header} if header else {}
    assert source() == "here"
    assert info("tomtom")["state"] == "paused" and "429" in info("tomtom")["reason"]
    now[0] += seconds - 1
    source(A, C)
    assert net.calls.count("tomtom") == 1
    now[0] += 2
    net.status.clear()
    assert source(C, A) == "tomtom" and info("tomtom")["state"] == "ok"


@pytest.mark.parametrize("code", [401, 403])
def test_a_refused_key_pauses_much_longer_and_says_so(net, code):
    net.status["tomtom"] = code
    assert source() == "here" and source(A, C) == "here" and net.calls.count("tomtom") == 1
    assert info("tomtom")["state"] == "paused" and info("tomtom")["reason"] == f"API key refused (HTTP {code})"
    assert services._down_until["tomtom"] - time.time() > 10 * services.FAIL_PAUSE_S
    assert services.routing_info()["attribution"] == "Routing and traffic: HERE"       # what routes really use now
    assert info("tomtom_tiles")["state"] == "ok"


@pytest.mark.parametrize("answer", ["400", "empty"])
def test_a_trip_without_a_route_does_not_pause_the_provider(net, answer):
    if answer == "400":
        net.status["tomtom"] = 400                            # TomTom: a point too far from a road, for example
    else:
        net.bodies["tomtom"] = {"routes": []}
    for end in (B, C, (57.31, 25.27), (56.5, 27.33)):
        assert source(A, end) == "here"
    assert net.calls.count("tomtom") == 4 and info("tomtom")["state"] == "ok"


def test_three_timeouts_in_a_row_pause_the_provider(net):
    def slow(provider, url):
        if provider == "tomtom":
            raise httpx.ReadTimeout("too slow")
    net.hook = slow
    for end in (B, C, (57.31, 25.27), (56.5, 27.33)):
        assert source(A, end) == "here"
    assert net.calls.count("tomtom") == 3 and info("tomtom")["state"] == "paused"


def test_no_key_and_the_key_is_never_shown(net, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    net.status["tomtom"] = net.status["tiles"] = 403
    source()
    services.tomtom_tile("traffic", 8, 145, 78)
    shown = json.dumps([services.routing_info(), services.stats]) + caplog.text
    assert KEY not in shown and "refused" in shown
    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)      # httpx logs whole URLs at INFO
    monkeypatch.delenv("TOMTOM_API_KEY")
    assert info("tomtom")["state"] == info("tomtom_tiles")["state"] == "no key"


# ---------- timeouts and waiting ----------
def test_every_provider_has_connect_and_read_timeouts(net):
    net.status |= {"tomtom": 500, "here": 500}
    assert source() == "osrm" and services.tomtom_tile("traffic", 8, 145, 78)
    assert net.calls == ["tomtom", "here", "osrm", "tiles"]
    assert all(t.connect and t.read and t.connect <= 3 and t.read <= 6 for t in net.timeouts)


def test_a_slow_trip_does_not_hold_up_another_one(net):
    release = threading.Event()
    net.hook = lambda p, url: release.wait(10) if str(C[0]) in url else None
    with ThreadPoolExecutor(2) as pool:
        slow = pool.submit(source, A, C)
        try:
            assert pool.submit(source, A, B).result(timeout=5) == "tomtom" and not slow.done()
        finally:
            release.set()
        assert slow.result(timeout=5) == "tomtom"


@pytest.mark.parametrize("keys", [True, False])
def test_the_same_trip_at_the_same_time_makes_one_call(net, monkeypatch, keys):
    if not keys:                                              # OSRM ignores truck size: one call for every vehicle
        monkeypatch.delenv("TOMTOM_API_KEY")
        monkeypatch.delenv("HERE_API_KEY")
    net.hook = lambda p, url: time.sleep(0.3)
    profiles = [PROFILE] * 4 if keys else [PROFILE | {"weight_kg": 20000 + i} for i in range(4)]
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(lambda prof: services.plan_routes(A, B, vehicle=prof)[0]["source"], profiles))
    assert got == ["tomtom" if keys else "osrm"] * 4 and len(net.calls) == 1
    assert services._inflight == {}


def test_osrm_gets_at_most_one_request_per_second(net, monkeypatch):
    monkeypatch.setenv("ROUTING_PROVIDER", "osrm")
    sent = []
    net.hook = lambda p, url: sent.append(time.monotonic())
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(lambda end: source(A, end), [B, C, (57.31, 25.27)]))
    sent.sort()
    assert len(sent) == 3 and all(b - a >= 1.0 for a, b in zip(sent, sent[1:]))


# ---------- caches ----------
def test_full_caches_drop_only_the_oldest(net, monkeypatch):
    monkeypatch.setattr(services, "ROUTE_CACHE_MAX", 2)
    monkeypatch.setattr(services, "TILE_CACHE_MAX", 2)
    ends = [B, C, (57.31, 25.27)]
    for end in ends:
        source(A, end)
    assert len(services._route_cache) == 2
    source(A, ends[1]), source(A, ends[2])
    assert net.calls.count("tomtom") == 3                     # the two newest are still there
    source(A, ends[0])
    assert net.calls.count("tomtom") == 4
    for x in (1, 2, 3, 3, 2):
        services.tomtom_tile("traffic", 8, x, 78)
    assert net.calls.count("tiles") == 3 and [k[2] for k in services._tile_cache] == [2, 3]


def test_what_ran_out_leaves_memory(net, monkeypatch):
    """A route takes about 0.1 MB and the next one is from another place, so an old one is never asked for again."""
    now = [1_800_000_000.0]
    monkeypatch.setattr(services.time, "time", lambda: now[0])
    for i in range(5):
        source((A[0] + i / 100, A[1]), B)
        services.tomtom_tile("traffic", 8, i, 78)
    now[0] += services.LIVE_ROUTE_S - 1
    source(A, C)
    assert len(services._route_cache) == 6                    # still good, so still there
    now[0] += 2
    source(C, B)
    assert len(services._route_cache) == 2
    now[0] += services.TILE_CACHE_S
    services.tomtom_tile("traffic", 8, 9, 78)
    assert [k[2] for k in services._tile_cache] == [9]


def test_roads_without_traffic_do_not_run_out(net, monkeypatch):
    monkeypatch.setenv("ROUTING_PROVIDER", "osrm")
    now = [1_800_000_000.0]
    monkeypatch.setattr(services.time, "time", lambda: now[0])
    source(A, B)
    now[0] += 86400
    source(A, C)
    assert len(services._route_cache) == 2


def test_a_fallback_route_is_replaced_when_live_traffic_is_back(net, monkeypatch):
    now = [1_800_000_000.0]
    monkeypatch.setattr(services.time, "time", lambda: now[0])
    net.status |= {"tomtom": 500, "here": 500}
    assert source() == "osrm"
    net.status.clear()
    now[0] += 301
    assert source() == "tomtom"


# ---------- what is sent and shown ----------
def test_here_gets_the_current_and_the_maximum_weight():
    v = {"height_m": 4.0, "width_m": 2.55, "length_m": 16.5, "weight_kg": 40000, "empty_kg": 15000, "axles": 5}
    p = services.here_params(A, B, services.vehicle_profile(v, cargo_kg=5000))
    assert p["vehicle[currentWeight]"] == 20000 and p["vehicle[grossWeight]"] == 40000


def test_the_screen_has_a_plain_label_for_every_source():
    src = Path(__file__).resolve().parent.parent / "frontend/src"
    assert "m.route[v.route_source]" in (src / "components/VehicleSheet.tsx").read_text(encoding="utf-8")
    english = (src / "i18n/en/map.ts").read_text(encoding="utf-8")
    for label in ("tomtom: 'TomTom, live traffic'", "here: 'HERE, live traffic'", "osrm: 'OpenStreetMap roads (no traffic)'",
                  "fallback: 'straight-line estimate'"):
        assert label in english, label


def test_the_vehicle_shows_where_its_route_came_from():
    w = World(seed=7)
    v = next(iter(w.vehicles.values()))
    for src in ("tomtom", "here", "osrm", "fallback"):
        w.set_route(v, services._straight_route(A, B) | {"source": src})
        v["status"] = "to_dropoff"
        assert next(x for x in w.snapshot()["vehicles"] if x["id"] == v["id"])["route_source"] == src
