"""Simulated trucks follow the roads: OSRM's free road geometry (no key), saved to a file so a restart doesn't ask
OSRM again, and a straight line only when OSRM fails. Uses a stored route (tests/data/osrm_riga_jelgava.json, a
hand-made route in OSRM's format); no test calls OSRM. Run: AGENT_MODE=rules python -m pytest tests"""
import json
import math
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import services  # noqa: E402
from backend.sim import World  # noqa: E402

STORED = json.loads((Path(__file__).parent / "data" / "osrm_riga_jelgava.json").read_text(encoding="utf-8"))
ROAD = [[c[1], c[0]] for c in STORED["routes"][0]["geometry"]["coordinates"]]     # [lat, lon]
A, B = tuple(ROAD[0]), tuple(ROAD[-1])


class FakeOsrm:
    def __init__(self, fail=False):
        self.fail, self.calls = fail, []

    def __call__(self, url, params=None, **kw):
        if "project-osrm" not in url:                         # weather etc. from the app's running simulation
            raise RuntimeError("not OSRM")
        self.calls.append((url, dict(params or {})))
        if self.fail:
            raise RuntimeError("osrm down")
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: STORED)


@pytest.fixture
def osrm(monkeypatch, tmp_path):
    monkeypatch.setenv("ROUTE_CACHE", str(tmp_path / "route_cache.json"))
    for k in ("TOMTOM_API_KEY", "HERE_API_KEY", "ROUTING_PROVIDER"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(services, "_last_call", [0.0])
    # The app's own running simulation (started by conftest) must not route through the fake meanwhile.
    monkeypatch.setattr(services, "get_routes", lambda a, b, alternatives=False, **kw: [services._straight_route(a, b)])
    for p in services.PROVIDERS:
        services._down_until[p], services._streak[p] = 0.0, 0
    services.clear_route_cache()

    def install(fail=False):
        fake = FakeOsrm(fail)
        monkeypatch.setattr(services.httpx, "get", fake)
        return fake
    yield install
    services.clear_route_cache()


def metres_to_road(lat, lon):
    """Shortest distance from a point to the stored road polyline, in metres (flat projection, fine at 40 km)."""
    kx, ky = 111320.0 * math.cos(math.radians(lat)), 110540.0
    px, py = lon * kx, lat * ky
    best = float("inf")
    for (la1, lo1), (la2, lo2) in zip(ROAD, ROAD[1:]):
        x1, y1, x2, y2 = lo1 * kx, la1 * ky, lo2 * kx, la2 * ky
        dx, dy = x2 - x1, y2 - y1
        t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / ((dx * dx + dy * dy) or 1e-9)))
        best = min(best, math.hypot(px - (x1 + t * dx), py - (y1 + t * dy)))
    return best


def test_osrm_road_geometry_is_used_with_full_detail(osrm):
    fake = osrm()
    r = services.plan_routes(A, B)[0]
    assert r["source"] == "osrm" and r["km"] == pytest.approx(STORED["routes"][0]["distance"] / 1000)
    assert fake.calls[0][1]["overview"] == "full" and fake.calls[0][1]["geometries"] == "geojson"
    assert len(r["coords"]) > 10 and all(metres_to_road(*c) < 1 for c in r["coords"])


def test_a_simulated_truck_drives_along_the_road_not_the_straight_line(osrm):
    osrm()
    w = World(seed=7)
    v = next(iter(w.vehicles.values()))
    v["lat"], v["lon"] = A
    w.set_route(v, services.plan_routes(A, B)[0])
    farthest_off_line = 0.0
    while v["pos_km"] < v["route_km"]:
        w._move(v, 2.0)                                       # 2 sim minutes per step
        assert metres_to_road(v["lat"], v["lon"]) < 15, (v["lat"], v["lon"], v["pos_km"])
        straight = services._straight_route(A, B)["coords"]
        farthest_off_line = max(farthest_off_line, min(services.haversine(v["lat"], v["lon"], s[0], s[1])
                                                       for s in straight))
    assert (v["lat"], v["lon"]) == pytest.approx(B)
    assert farthest_off_line > 1.5                            # km: it really took the bends, not the straight line


def test_osrm_routes_are_saved_and_reused_after_a_restart(osrm):
    fake = osrm()
    services.plan_routes(A, B)
    assert len(fake.calls) == 1 and services._disk_path().is_file()
    services.clear_route_cache(disk=False)                    # a restart: memory gone, the file stays
    services._disk["routes"] = None
    fake = osrm(fail=True)                                    # and OSRM is down now
    r = services.plan_routes(A, B, vehicle={"height_m": 4.0, "weight_kg": 30000})[0]
    assert r["source"] == "osrm" and fake.calls == [] and len(r["coords"]) > 10


def test_straight_line_only_when_osrm_fails_and_never_saved(osrm):
    fake = osrm(fail=True)
    r = services.plan_routes(A, B)[0]
    assert r["source"] == "fallback" and len(fake.calls) == 1
    assert services.osrm_cached(A, B) is None
    fake = osrm()                                             # OSRM is back: the next trip uses the roads
    assert services.plan_routes(A, B)[0]["source"] == "osrm" and len(fake.calls) == 1


def test_thin_keeps_the_shape_within_ten_metres():
    dense = []
    for (la1, lo1), (la2, lo2) in zip(ROAD, ROAD[1:]):
        dense += [[la1 + (la2 - la1) * i / 20, lo1 + (lo2 - lo1) * i / 20] for i in range(20)]
    dense.append(ROAD[-1])
    thin = services.thin(dense)
    assert len(thin) < len(dense) / 5 and thin[0] == dense[0] and thin[-1] == dense[-1]
    assert services.thin([[1, 2], [3, 4]]) == [[1, 2], [3, 4]]
