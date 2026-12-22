"""Mapon (fleet tracking): positions, speed, mileage, fuel and ignition through its web API.

Docs: https://mapon.com/api/ (read 2026-12-22). NOT VERIFIED WITH A REAL ACCOUNT. What the docs leave open:
- unit/list gives no unit for mileage. Its example (113746523 beside a CAN odometer of 115224.965) only fits metres.
- the format of include=ignition is not shown, so the usual forms are read and anything else counts as "not said".
- requests: only "5 concurrent requests" is stated, so tracking.py asks one at a time, once a minute.
- speed has no unit; km/h is assumed. No waiting time is given for "Request limit reached" either.
The key goes in the "key" request header, which the docs allow, so it never appears in a URL or a log.
"""
from datetime import UTC, datetime, timedelta

import httpx

from .base import (AccountProblem, BadReply, RateLimited, Reading, TrackerAdapter, Unit, Unreachable, WrongKey, number,
                   retry_seconds)

API = "https://mapon.com/api/v1/"
MAX_PERIOD = timedelta(days=31)               # route/list: "period can't exceed 31 days"
HISTORY_FROM = timedelta(minutes=5)           # a longer gap than this is filled from the stored route
ACCOUNT = {1008: "this key has no vehicles", 1012: "the account is suspended",
           1013: 'this needs an "unlimited" API key', 1015: "this needs a paid Mapon add-on"}


class MaponAdapter(TrackerAdapter):
    name = "mapon"
    verified = False                          # not verified with a real account

    def __init__(self, key, transport=None, timeout=15):
        key = (key or "").strip()
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            raise WrongKey("The Mapon key is empty or has characters a key can't have.")
        self._http = httpx.Client(headers={"key": key}, timeout=timeout, transport=transport)

    def __repr__(self):
        return "MaponAdapter(key hidden)"

    def close(self):
        self._http.close()

    def units(self):
        return [Unit(str(u["unit_id"]), str(u.get("number") or ""), str(u.get("label") or u.get("vehicle_title") or ""))
                for u in self._units({})]

    def latest(self, unit_ids=None):
        params = {"include[]": ["fuel", "ignition"]}
        if unit_ids:
            params["unit_id[]"] = [str(i) for i in unit_ids]
        return [r for r in map(_current, self._units(params)) if r]

    def readings(self, since, unit_ids=None):
        """The newest reading of every vehicle, plus its stored route when it was heard again after a longer gap."""
        out = []
        for r in self.latest(unit_ids):
            if r.at <= since:
                continue
            if r.at - since > HISTORY_FROM:
                out += [p for p in self.history(r.device_id, since, r.at) if since < p.at < r.at]
            out.append(r)
        return sorted(out, key=lambda r: r.at)

    def history(self, unit_id, start, end):
        out = {}
        while start < end:
            stop = min(end, start + MAX_PERIOD)
            data = self._get("route/list", {"unit_id": str(unit_id), "from": _stamp(start), "till": _stamp(stop),
                                            "include[]": ["decoded_route"]})
            for u in _dicts(data, "units"):
                for route in _dicts(u, "routes"):
                    points = _dicts(route.get("decoded_route"), "points")
                    if not points:                        # a stop, or a route without points: at least its ends
                        points = [dict(e, gmt=e.get("time")) for e in (route.get("start"), route.get("end"))
                                  if isinstance(e, dict)]
                    for p in points:
                        at, lat, lon = _time(p.get("gmt")), number(p.get("lat")), number(p.get("lng"))
                        if at and lat is not None and lon is not None:
                            out[at] = Reading(str(unit_id), at, lat, lon, number(p.get("speed"), 0, 400))
            start = stop
        return [out[at] for at in sorted(out)]

    def _units(self, params):
        data = self._get("unit/list", params)
        if not isinstance(data.get("units"), list):
            raise BadReply("Mapon's reply has no list of vehicles.")
        return [u for u in _dicts(data, "units") if u.get("unit_id") is not None]

    def _get(self, action, params):
        """The "data" part of a reply. Errors are raised outside "except", so no request (with the key) hangs on them."""
        r = None
        try:
            r = self._http.get(f"{API}{action}.json", params=params)
        except httpx.TimeoutException:
            problem = "Mapon did not answer in time."
        except httpx.HTTPError:
            problem = "Mapon can't be reached."
        if r is None:
            raise Unreachable(problem)
        try:
            body = r.json()
        except (ValueError, RecursionError):
            body = None
        body = body if isinstance(body, dict) else {}
        error = body.get("error")
        code = error.get("code") if isinstance(error, dict) else None
        if code in (1004, 1005) or r.status_code == 401 or (r.status_code == 403 and code is None):
            raise WrongKey("Mapon does not accept this key.")
        if code == 1011 or r.status_code == 429:
            raise RateLimited("Mapon asks us to slow down.", retry_seconds(r.headers.get("retry-after"), datetime.now(UTC)))
        if code in ACCOUNT:
            raise AccountProblem(f"Mapon: {ACCOUNT[code]}.")
        if code in (1000, 1001) or r.status_code >= 500:
            raise Unreachable("Mapon has a problem on its side.")
        if error:
            raise BadReply(f"Mapon refused the question (error {code if isinstance(code, int) else 'unknown'}).")
        if r.status_code != 200 or not isinstance(body.get("data"), dict):
            raise BadReply(f"Mapon sent a reply we can't read (HTTP {r.status_code}).")
        return body["data"]


def _dicts(data, name):
    items = data.get(name) if isinstance(data, dict) else None
    return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []


def _stamp(at):
    return at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _time(s):
    """"2017-05-22T12:23:46Z" or "2019-04-15 06:05:19" (both UTC in the docs), or None."""
    try:
        at = datetime.fromisoformat(s)
        return at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)
    except (TypeError, ValueError, OverflowError):
        return None


def _current(u):
    """One vehicle of unit/list as a Reading, or None without a time."""
    at = _time(u.get("last_update"))
    if at is None:
        return None
    metres = number(u.get("mileage"), 0)
    state = u["state"].get("name") if isinstance(u.get("state"), dict) else None
    ignition = _on(u.get("ignition"))
    return Reading(str(u["unit_id"]), at, number(u.get("lat")), number(u.get("lng")), number(u.get("speed"), 0, 400),
                   number(u.get("direction"), 0, 360), _fuel(u, "L"), _fuel(u, "%", 100),
                   None if metres is None else metres / 1000,
                   True if ignition is None and state == "driving" else ignition, fix=state != "nogps")


def _fuel(u, metrics, high=5000):
    """The first fuel value in this measure. Not a sum: the CAN bus and a tank sensor can report the same fuel."""
    for f in _dicts(u, "fuel"):
        if str(f.get("metrics")).upper() == metrics and (v := number(f.get("value"), 0, high)) is not None:
            return v
    return None


def _on(x):
    if isinstance(x, dict):
        x = x.get("value")
    return {"on": True, "1": True, "true": True, "off": False, "0": False, "false": False}.get(str(x).lower())
