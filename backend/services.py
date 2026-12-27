"""Real data: truck routing with live traffic (TomTom, HERE backup, OSRM last), Open-Meteo weather.
Everything has an offline fallback so the demo never breaks.

ROUTING_PROVIDER = tomtom | here | osrm picks the first provider to try (default: tomtom when
TOMTOM_API_KEY is set, else here when HERE_API_KEY is set, else osrm). The chain after it is
always TomTom -> HERE -> OSRM -> straight line, skipping providers without a key. Keys come
from the environment (.env on your machine) and never leave the server: map tiles are proxied.

With no key, the simulated trucks drive on OSRM's free road geometry (no key needed). OSRM routes are kept in
memory and in a small file (ROUTE_CACHE, default backend/route_cache.json, not in git), because road geometry
doesn't change with traffic, so a restart doesn't ask the public OSRM server again. A straight line is used only
when every provider fails, and is never cached, so the next request tries the roads again.

Limits: every provider has connect and read timeouts and a pause after errors; TomTom and HERE also have a daily
request limit (UTC day, DAILY_LIMITS below), OSRM at most one request per second. A provider at its limit or paused is skipped, so the next one in the chain answers. The count is
kept in route_usage.tmp beside ROUTE_CACHE, so a restart doesn't reset it.

Docs (read December 2026):
  TomTom Calculate Route   https://docs.tomtom.com/routing-api/documentation/tomtom-maps/calculate-route
  TomTom map tiles         https://docs.tomtom.com/map-display-api/documentation/tomtom-maps/v1/raster/map-tile
  TomTom traffic tiles     https://docs.tomtom.com/traffic-api/documentation/tomtom-maps/traffic-flow/raster-flow-tiles
  TomTom free plan, QPS    https://docs.tomtom.com/pricing
                           https://docs.tomtom.com/platform/documentation/api-best-practices/qps-limits
  HERE Routing v8          https://docs.here.com/routing/reference/routing-api-v8-calculateroutes
  HERE truck parameters    https://docs.here.com/routing/docs/routing-v8-truck-routing
  HERE 429 / Retry-After   https://docs.here.com/geocoding-and-search/docs/limits-and-performance
"""
import json
import logging
import math
import os
import threading
import time
from concurrent.futures import Future
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx

from .errorlog import note

OSRM_URL = "https://router.project-osrm.org/route/v1/driving/{a};{b}"
TOMTOM_URL = "https://api.tomtom.com/routing/1/calculateRoute/{a}:{b}/json"
HERE_URL = "https://router.hereapi.com/v8/routes"
METEO_URL = "https://api.open-meteo.com/v1/forecast"
TOMTOM_TILES = {"basic": "https://api.tomtom.com/map/1/tile/basic/{style}/{z}/{x}/{y}.png",
                "traffic": "https://api.tomtom.com/traffic/map/4/tile/flow/relative0/{z}/{x}/{y}.png"}
PROVIDERS = ("tomtom", "here", "osrm")

# Our own daily limits: env variable and default. The free plans count per month: TomTom 20,000 routes and 200,000
# raster tiles (its pricing page), HERE 5,000 truck routes (not on HERE's public pages, only quoted by others).
# The defaults stay below that even in a month of 31 days. 0 = don't use this provider.
DAILY_LIMITS = {"tomtom": ("TOMTOM_DAILY_LIMIT", 600), "tomtom_tiles": ("TOMTOM_TILES_DAILY_LIMIT", 6000),
                "here": ("HERE_DAILY_LIMIT", 150)}
SERVICES = ("tomtom", "tomtom_tiles", "here", "osrm")       # counted and paused one by one
TIMEOUT = httpx.Timeout(connect=3, read=6, write=3, pool=3)
TLS = httpx.create_ssl_context()     # made once: httpx.get reads every root certificate again without it, 0.3 s of CPU a call
FAIL_PAUSE_S = 120          # after 3 failures in a row (timeouts, server errors)
BUSY_PAUSE_S = 60           # after a 429 without a Retry-After
KEY_PAUSE_S = 3600          # after a 401 / 403: a refused key doesn't fix itself
KEY_REFUSED = "API key refused"
ROUTE_CACHE_MAX = 5000
LIVE_ROUTE_S = 300          # traffic changes, so live routes are only reused for 5 minutes

# httpx logs every request's full URL at INFO, and the URL holds the key.
logging.getLogger("httpx").setLevel(logging.WARNING)

_route_cache = {}
_route_lock = threading.Lock()      # the caches and _inflight; never held during a network call
_inflight = {}                      # work going on now: key -> Future
_last_call = [0.0]                  # OSRM: when its last request starts (time.monotonic)
stats = {"osrm_ok": 0, "osrm_fail": 0, "tomtom_ok": 0, "tomtom_fail": 0, "here_ok": 0, "here_fail": 0,
         "weather_ok": 0, "weather_fail": 0}
_state_lock = threading.Lock()      # stats, pauses, the OSRM queue and the request counts
_down_until = dict.fromkeys(SERVICES, 0.0)    # paused until
_streak = dict.fromkeys(SERVICES, 0)          # failures in a row
_why = dict.fromkeys(SERVICES, "")            # reason for the pause; never an exception's text (it can hold the key)


def _key(name):
    return os.getenv(name, "").strip()


def routing_chain():
    """Providers to try in order, only those that can work (have a key)."""
    have = {"tomtom": bool(_key("TOMTOM_API_KEY")), "here": bool(_key("HERE_API_KEY")), "osrm": True}
    want = os.getenv("ROUTING_PROVIDER", "").strip().lower()
    if want not in PROVIDERS:
        want = "tomtom" if have["tomtom"] else "here" if have["here"] else "osrm"
    chain = [want] + [p for p in PROVIDERS if p != want and PROVIDERS.index(p) > PROVIDERS.index(want)]
    return [p for p in chain if have[p]]


def routing_info():
    """For the dashboard: which provider routes, whether TomTom map tiles and traffic are available, and today's
    requests, limit and state (ok | paused | limit reached | no key) per provider."""
    chain = routing_chain()
    with _state_lock:
        providers = {name: _status(name) for name in SERVICES}
    now = next((p for p in chain if providers[p]["state"] == "ok"), "osrm")      # who answers at the moment
    tiles = providers["tomtom_tiles"]
    return {"provider": chain[0], "chain": chain, "providers": providers,
            "tomtom_tiles": tiles["state"] not in ("no key", "limit reached") and not tiles["reason"].startswith(KEY_REFUSED),
            "attribution": "Routing and traffic: TomTom" if now == "tomtom" else
                           "Routing and traffic: HERE" if now == "here" else "Routing: OSRM / OpenStreetMap"}


# ---------- request counts and pauses per provider ----------
_usage = {"path": None, "day": "", "used": {}}


def _limit(name):
    if name not in DAILY_LIMITS:
        return None
    env, default = DAILY_LIMITS[name]
    try:
        return max(0, int(os.getenv(env, "").strip() or default))
    except ValueError:
        return default


def _used_today():
    """Today's request counts {provider: n}, read from the file after a restart. Call with _state_lock held."""
    path, day = _disk_path().with_name("route_usage.tmp"), time.strftime("%Y-%m-%d", time.gmtime(time.time()))
    if _usage["path"] != path:
        _usage.update(path=path, day="", used={})
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            _usage.update(day=data["day"], used={k: int(data["used"].get(k, 0)) for k in SERVICES})
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass
    if _usage["day"] != day:
        _usage.update(day=day, used={})
    return _usage["used"]


def _status(name):
    used, limit, wait = _used_today().get(name, 0), _limit(name), _down_until[name] - time.time()
    if name != "osrm" and not _key("HERE_API_KEY" if name == "here" else "TOMTOM_API_KEY"):
        state, why = "no key", ""
    elif limit is not None and used >= limit:
        state, why = "limit reached", f"{used} of {limit} requests used today (UTC)"
    elif wait > 0:
        state, why = "paused", _why[name] or ""
    else:
        state, why = "ok", ""
    return {"state": state, "reason": why, "used": used, "limit": limit}


def _take(name):
    """Count one request before it is sent (so failed ones count too). False: paused or at the daily limit."""
    with _state_lock:
        if _status(name)["state"] != "ok":
            return False
        used = _used_today()
        used[name] = used.get(name, 0) + 1
        try:
            tmp = _usage["path"].with_name("route_usage_new.tmp")
            tmp.write_text(json.dumps({"day": _usage["day"], "used": used}), encoding="utf-8")
            os.replace(tmp, _usage["path"])
        except OSError:
            pass                                              # read-only disk: counted in memory only
        return True


def _pause(name, seconds, why):
    if time.time() + seconds > _down_until[name]:             # a short pause never shortens a long one
        _down_until[name], _why[name] = time.time() + seconds, why


def _retry_after(response):
    """Seconds from a Retry-After header (a number or a date), at most a day."""
    value = response.headers.get("retry-after", "").strip()
    try:
        s = int(value) if value.isdigit() else parsedate_to_datetime(value).timestamp() - time.time()
    except (ValueError, TypeError, OverflowError):
        s = BUSY_PAUSE_S
    return min(max(s, 1), 86400)


def _succeeded(name):
    note(name)
    with _state_lock:
        _streak[name] = 0
        stats[f"{name}_ok"] = stats.get(f"{name}_ok", 0) + 1


class NoRoute(Exception):
    """The provider answered, but knows no route for this trip."""


def _failed(name, error):
    """Decide how long to leave a provider alone after this error."""
    response = error.response if isinstance(error, httpx.HTTPStatusError) else None
    code = response.status_code if response is not None else None
    note(name, None if isinstance(error, NoRoute) else error)
    with _state_lock:
        stats[f"{name}_fail"] = stats.get(f"{name}_fail", 0) + 1
        if code == 429:
            _pause(name, _retry_after(response), "too many requests (HTTP 429)")
        elif code in (401, 403):
            _pause(name, KEY_PAUSE_S, f"{KEY_REFUSED} (HTTP {code})")
        elif code != 400 and not isinstance(error, NoRoute):  # these two are about the trip: the provider is fine
            _streak[name] += 1
            if _streak[name] >= 3:
                _pause(name, FAIL_PAUSE_S, "3 failed requests in a row")
                _streak[name] = 0


def _shared(key, cached, work):
    """cached() if it has something, else work(). Callers with the same key at the same time share one work()."""
    with _route_lock:
        hit = cached()
        if hit is not None:
            return hit
        future = _inflight.get(key)
        mine = future is None
        if mine:
            future = _inflight[key] = Future()
    if not mine:
        return future.result()
    try:
        future.set_result(work())
    except BaseException as e:
        future.set_exception(e)
        raise
    finally:
        with _route_lock:
            del _inflight[key]
    return future.result()


def _put(cache, key, value, size):
    """Add to a cache of at most size entries; the oldest go first (dicts keep insertion order)."""
    cache.pop(key, None)
    cache[key] = value
    while len(cache) > size:
        del cache[next(iter(cache))]


def _put_until(cache, key, until, value, size):
    """Like _put, for answers that are good until a moment: those that ran out go now. A live route is about 0.1 MB and is
    asked from where a vehicle is, so hardly ever again; waiting for `size` newer ones would keep 0.5 GB of them."""
    now = time.time()
    for k in [k for k, (end, _) in cache.items() if end <= now]:
        del cache[k]
    _put(cache, key, (until, value), size)


def vehicle_profile(v, cargo_kg=0, hazmat=False):
    """Truck routing parameters for one vehicle (dimensions in m, weight in kg: now, and the most it may weigh)."""
    return {"height_m": v["height_m"], "width_m": v["width_m"], "length_m": v["length_m"],
            "weight_kg": int(min(v["weight_kg"], v["empty_kg"] + cargo_kg)), "axles": v["axles"],
            "max_weight_kg": int(v["weight_kg"]),
            "hazmat": bool(hazmat or v.get("hazmat"))}


def tomtom_params(profile, alternatives=False):
    p = {"key": _key("TOMTOM_API_KEY"), "travelMode": "truck", "traffic": "true", "routeType": "fastest",
         "routeRepresentation": "polyline", "computeTravelTimeFor": "all", "vehicleCommercial": "true",
         "maxAlternatives": 1 if alternatives else 0}
    if profile:
        p |= {"vehicleHeight": profile["height_m"], "vehicleWidth": profile["width_m"],
              "vehicleLength": profile["length_m"], "vehicleWeight": profile["weight_kg"],
              "vehicleNumberOfAxles": profile["axles"],
              "vehicleAxleWeight": int(profile["weight_kg"] / max(1, profile["axles"]))}
        if profile["hazmat"]:
            p["vehicleLoadType"] = "otherHazmatGeneral"
    return p


def parse_tomtom(data):
    out = []
    for rt in data.get("routes", []):
        s = rt["summary"]
        coords = [[pt["latitude"], pt["longitude"]] for leg in rt.get("legs", []) for pt in leg.get("points", [])]
        out.append({"coords": coords, "km": s["lengthInMeters"] / 1000, "minutes": s["travelTimeInSeconds"] / 60,
                    "traffic_delay_min": round(s.get("trafficDelayInSeconds", 0) / 60, 1), "source": "tomtom"})
    return out


def here_params(a, b, profile, alternatives=False):
    p = {"apikey": _key("HERE_API_KEY"), "transportMode": "truck", "origin": f"{a[0]},{a[1]}",
         "destination": f"{b[0]},{b[1]}", "return": "polyline,summary", "alternatives": 1 if alternatives else 0}
    if profile:
        # kg and cm. grossWeight is the maximum permitted weight, currentWeight what it weighs on this trip.
        p |= {"vehicle[currentWeight]": profile["weight_kg"],
              "vehicle[grossWeight]": profile.get("max_weight_kg", profile["weight_kg"]), "vehicle[height]": round(profile["height_m"] * 100),
              "vehicle[width]": round(profile["width_m"] * 100), "vehicle[length]": round(profile["length_m"] * 100),
              "vehicle[axleCount]": profile["axles"]}
        if profile["hazmat"]:
            p["vehicle[shippedHazardousGoods]"] = "other"
    return p


_FP_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
_FP_INDEX = {c: i for i, c in enumerate(_FP_CHARS)}


def decode_flexible_polyline(s):
    """HERE flexible polyline -> [[lat, lon], ...] (third dimension, if any, is dropped)."""
    vals, cur, shift = [], 0, 0
    for ch in s:
        v = _FP_INDEX[ch]
        cur |= (v & 0x1F) << shift
        if v & 0x20:
            shift += 5
        else:
            vals.append(cur)
            cur, shift = 0, 0
    if len(vals) < 2 or vals[0] != 1:
        raise ValueError("unsupported flexible polyline")
    header = vals[1]
    prec, third = header & 15, (header >> 4) & 7
    dims = 3 if third else 2
    factor = 10 ** prec
    out, last = [], [0] * dims
    nums = [(x >> 1) ^ -(x & 1) for x in vals[2:]]        # zig-zag signed
    for i in range(0, len(nums) - dims + 1, dims):
        for d in range(dims):
            last[d] += nums[i + d]
        out.append([last[0] / factor, last[1] / factor])
    return out


def parse_here(data):
    out = []
    for rt in data.get("routes", []):
        coords, km, mins, base = [], 0.0, 0.0, 0.0
        for sec in rt.get("sections", []):
            coords += decode_flexible_polyline(sec["polyline"])
            s = sec.get("summary", {})
            km += s.get("length", 0) / 1000
            mins += s.get("duration", 0) / 60
            base += s.get("baseDuration", s.get("duration", 0)) / 60
        out.append({"coords": coords, "km": km, "minutes": mins, "traffic_delay_min": round(max(0.0, mins - base), 1),
                    "source": "here"})
    return out


def _fetch(provider, a, b, alternatives, profile):
    if provider == "tomtom":
        r = httpx.get(TOMTOM_URL.format(a=f"{a[0]},{a[1]}", b=f"{b[0]},{b[1]}"),
                      params=tomtom_params(profile, alternatives), timeout=TIMEOUT, verify=TLS)
        r.raise_for_status()
        return parse_tomtom(r.json())
    if provider == "here":
        r = httpx.get(HERE_URL, params=here_params(a, b, profile, alternatives), timeout=TIMEOUT, verify=TLS)
        r.raise_for_status()
        return parse_here(r.json())
    # The public OSRM demo server allows about 1 request per second: take the next free second, then wait for it.
    with _state_lock:
        now = time.monotonic()
        start = _last_call[0] = max(now, _last_call[0] + 1.05)
    if start > now:
        time.sleep(start - now)
    url = OSRM_URL.format(a=f"{a[1]},{a[0]}", b=f"{b[1]},{b[0]}")
    # overview=full: every bend of the road, so a truck on the map stays on the road; thinned to ~10 m below.
    params = {"overview": "full", "geometries": "geojson", "alternatives": "true" if alternatives else "false"}
    r = httpx.get(url, params=params, timeout=TIMEOUT, verify=TLS, headers={"User-Agent": "FleetMind-student-demo"})
    r.raise_for_status()
    return parse_osrm(r.json())


def parse_osrm(data):
    return [{"coords": thin([[c[1], c[0]] for c in rt["geometry"]["coordinates"]]), "km": rt["distance"] / 1000,
             "minutes": rt["duration"] / 60, "source": "osrm"} for rt in data.get("routes", [])]


def thin(coords, tol_m=10.0):
    """Douglas-Peucker: drop points that lie within tol_m of the line between their neighbours. Keeps the shape
    of the road (a truck never drifts more than tol_m off it) with far fewer points than OSRM's full geometry."""
    if len(coords) < 3:
        return coords
    lat0 = math.radians(sum(c[0] for c in coords) / len(coords))
    kx, ky = 111320.0 * math.cos(lat0), 110540.0           # metres per degree here
    xy = [((c[1]) * kx, c[0] * ky) for c in coords]
    keep = [False] * len(coords)
    keep[0] = keep[-1] = True
    stack = [(0, len(coords) - 1)]
    while stack:
        i, j = stack.pop()
        (x1, y1), (x2, y2) = xy[i], xy[j]
        dx, dy = x2 - x1, y2 - y1
        seg = math.hypot(dx, dy) or 1e-9
        best, at = 0.0, None
        for k in range(i + 1, j):
            d = abs(dy * (xy[k][0] - x1) - dx * (xy[k][1] - y1)) / seg
            if d > best:
                best, at = d, k
        if at is not None and best > tol_m:
            keep[at] = True
            stack += [(i, at), (at, j)]
    return [c for c, k in zip(coords, keep) if k]


# ---------- OSRM routes kept on disk (road geometry doesn't change with traffic) ----------
_disk = {"path": None, "routes": None}
_disk_lock = threading.Lock()       # _disk
_save_lock = threading.Lock()       # writing the file, one at a time
DISK_CACHE_MAX = 3000


def _disk_path():
    return Path(os.getenv("ROUTE_CACHE") or Path(__file__).resolve().parent / "route_cache.json")


def _disk_routes():
    """The saved routes, read from the file the first time. Call with _disk_lock held."""
    path = _disk_path()
    if _disk["path"] != path or _disk["routes"] is None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            _disk["routes"] = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            _disk["routes"] = {}
        _disk["path"] = path
    return _disk["routes"]


def _osrm_key(a, b, alternatives):
    # OSRM's car profile ignores truck size, so one entry serves every vehicle on the same trip
    return f"{a[0]:.3f},{a[1]:.3f};{b[0]:.3f},{b[1]:.3f};{int(bool(alternatives))}"


def osrm_cached(a, b, alternatives=False):
    """Saved OSRM routes for this trip, or None."""
    with _disk_lock:
        hit = _disk_routes().get(_osrm_key(a, b, alternatives))
    if hit and len(hit[0].get("coords", [])) >= 2:
        return [dict(r) for r in hit]
    return None


def clear_route_cache(disk=True):
    """Forget saved routes (memory, and the file too when disk=True). For tests."""
    with _route_lock, _disk_lock:
        _route_cache.clear()
        if disk:
            _disk["routes"] = {}
            _disk["path"] = _disk_path()
            try:
                _disk_path().unlink()
            except OSError:
                pass


def _save_osrm(a, b, alternatives, routes):
    with _save_lock:
        with _disk_lock:
            _put(_disk_routes(), _osrm_key(a, b, alternatives), routes, DISK_CACHE_MAX)
            path, cache = _disk["path"], dict(_disk["routes"])
        try:
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(cache, separators=(",", ":")), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            pass                                              # read-only disk: the memory cache still works


def haversine(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _straight_route(a, b, speed_kmh=65):
    """Fallback when no provider answers: straight line with a road factor."""
    km = haversine(a[0], a[1], b[0], b[1]) * 1.25
    steps = max(2, int(km / 2))
    coords = [[a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps] for i in range(steps + 1)]
    return {"coords": coords, "km": km, "minutes": km / speed_kmh * 60, "source": "fallback"}


def _straight_routes(a, b, alternatives):
    routes = [_straight_route(a, b)]
    if alternatives:
        alt = _straight_route(a, b)
        alt["km"] *= 1.12
        alt["minutes"] *= 1.05
        routes.append(alt)
    return routes


def plan_routes(a, b, alternatives=False, vehicle=None):
    """Return a list of routes from a=(lat,lon) to b=(lat,lon). First item is the main route.
    vehicle: a vehicle_profile() dict, so TomTom / HERE plan a legal truck route."""
    prof_key = tuple(sorted(vehicle.items())) if vehicle else None
    key = (round(a[0], 3), round(a[1], 3), round(b[0], 3), round(b[1], 3), alternatives, prof_key)

    def cached():
        hit = _route_cache.get(key)
        return hit[1] if hit and time.time() < hit[0] else None
    return _shared(key, cached, lambda: _plan(key, a, b, alternatives, vehicle))


def _plan(key, a, b, alternatives, vehicle):
    """Ask the providers in order; keep the answer unless it is a straight line."""
    chain = routing_chain()
    for provider in chain:
        routes = _osrm(a, b, alternatives) if provider == "osrm" else _ask(provider, a, b, alternatives, vehicle)
        if routes:
            break
    else:
        return _straight_routes(a, b, alternatives)           # not cached, so the next call retries
    if alternatives and len(routes) < 2:
        routes = routes + [dict(routes[0], km=routes[0]["km"] * 1.12, minutes=routes[0]["minutes"] * 1.05)]
    # OSRM standing in for TomTom / HERE is also only kept for 5 minutes, so live traffic comes back after an outage
    until = float("inf") if chain[0] == "osrm" else time.time() + LIVE_ROUTE_S
    with _route_lock:
        _put_until(_route_cache, key, until, routes, ROUTE_CACHE_MAX)
    return routes


def _osrm(a, b, alternatives):
    """OSRM's route from the file, else from the server (one call per trip, whatever the vehicle)."""
    routes = osrm_cached(a, b, alternatives)
    if routes:
        with _state_lock:
            stats["osrm_disk"] = stats.get("osrm_disk", 0) + 1
        return routes
    return _shared(("osrm", _osrm_key(a, b, alternatives)), lambda: osrm_cached(a, b, alternatives),
                   lambda: _ask("osrm", a, b, alternatives, None))


def _ask(provider, a, b, alternatives, vehicle):
    """One request to a provider. None when it is paused, at its limit, fails or knows no route."""
    if not _take(provider):
        return None
    try:
        routes = _fetch(provider, a, b, alternatives, vehicle)
        if not routes or len(routes[0]["coords"]) < 2:
            raise NoRoute
    except Exception as e:  # noqa: BLE001 - the next provider is tried
        _failed(provider, e)
        return None
    _succeeded(provider)
    if provider == "osrm":
        _save_osrm(a, b, alternatives, routes)
    return routes


get_routes = plan_routes      # the sim calls get_routes; tests may swap it for straight lines

_tile_cache = {}
TILE_CACHE_S = 600          # tiles are kept in memory for 10 minutes
TILE_CACHE_MAX = 3000


def tomtom_tile(layer, z, x, y):
    """Fetch one TomTom map tile with the server-side key (cached 10 min). Returns PNG bytes or None."""
    if layer not in TOMTOM_TILES or not _key("TOMTOM_API_KEY") or not (0 <= z <= 20):
        return None
    if not (0 <= x < 2 ** z and 0 <= y < 2 ** z):
        return None
    k = (layer, z, x, y)

    def cached():
        hit = _tile_cache.get(k)
        return hit[1] if hit and time.time() < hit[0] else None
    return _shared(("tile", *k), cached, lambda: _fetch_tile(k))


def _fetch_tile(k):
    layer, z, x, y = k
    if not _take("tomtom_tiles"):
        return None
    try:
        r = httpx.get(TOMTOM_TILES[layer].format(style="main", z=z, x=x, y=y), verify=TLS,
                      params={"key": _key("TOMTOM_API_KEY")}, timeout=TIMEOUT)
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001 - the map works without this tile
        _failed("tomtom_tiles", e)
        return None
    _succeeded("tomtom_tiles")
    with _route_lock:
        _put_until(_tile_cache, k, time.time() + TILE_CACHE_S, r.content, TILE_CACHE_MAX)
    return r.content


WEATHER_CODES = {0: "Clear", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Fog",
                 51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle", 61: "Light rain", 63: "Rain",
                 65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain", 71: "Light snow", 73: "Snow",
                 75: "Heavy snow", 77: "Snow grains", 80: "Showers", 81: "Showers", 82: "Heavy showers",
                 85: "Snow showers", 86: "Heavy snow showers", 95: "Thunderstorm"}


def get_weather(lat=56.95, lon=24.11):
    """Current Riga weather from Open-Meteo (free, no key)."""
    try:
        r = httpx.get(METEO_URL, timeout=8, verify=TLS, params={
            "latitude": lat, "longitude": lon,
            "current": "temperature_2m,precipitation,snowfall,wind_speed_10m,weather_code",
            "timezone": "Europe/Riga"})
        r.raise_for_status()
        c = r.json()["current"]
        stats["weather_ok"] += 1
        note("weather")
        code = int(c.get("weather_code", 0))
        return {"temp_c": c.get("temperature_2m"), "precip_mm": c.get("precipitation", 0),
                "snow_cm": c.get("snowfall", 0), "wind_kmh": c.get("wind_speed_10m", 0),
                "code": code, "text": WEATHER_CODES.get(code, "Unknown"), "source": "Open-Meteo (live)"}
    except Exception as e:  # noqa: BLE001
        note("weather", e)
        stats["weather_fail"] += 1
        return {"temp_c": 1.0, "precip_mm": 0.2, "snow_cm": 0, "wind_kmh": 14, "code": 3,
                "text": "Overcast", "source": "offline default"}


def weather_speed_factor(w):
    f = 1.0
    if (w.get("snow_cm") or 0) > 0 or w.get("code") in (66, 67, 71, 73, 75, 77, 85, 86):
        f = min(f, 0.75)
    elif (w.get("precip_mm") or 0) > 2 or w.get("code") in (65, 82, 95):
        f = min(f, 0.85)
    if (w.get("temp_c") or 5) < -2 and (w.get("precip_mm") or 0) > 0:
        f = min(f, 0.7)  # black ice risk
    if (w.get("wind_kmh") or 0) > 55:
        f = min(f, 0.85)
    return f
