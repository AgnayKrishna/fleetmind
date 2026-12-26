"""Customer addresses of a company: a name and a position that a dispatcher or the admin saves once and picks again for
orders and quotes. Kept in the company settings (PLACES_KEY) like the typed-in depots, and in World.locations while running.

They are never depots: their keys start with "C-", which a depot key can't (setup_import._depot_key makes only A-Z, 0-9
and _), they never enter World.depots, and setup_import.known_now leaves them out, so no vehicle can live at one.
"""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import setup_import
from .untrusted import plain

router = APIRouter()
PLACES_KEY = "customer_places"      # setting: [{"key", "name", "lat", "lon"}]
PREFIX = "C-"
MAX_PLACES = 2000                   # per company, like company_setup.MAX_TYPED: every new one saves the whole list again
EUROPE = {"lat": (34, 72), "lon": (-25, 60)}        # where a truck from here can drive


def is_customer(key):
    return str(key).startswith(PREFIX)


def _no(status, text, **more):
    return JSONResponse({"ok": False, "error": text} | more, status_code=status)


def check(name, lat, lon):
    """(clean place without a key, errors [{"column", "message"}])."""
    row, errors = {"name": plain(name, 200)}, []
    short = row["name"].split("(")[0].strip()            # cards and invoices leave out what is in brackets at the end
    if len(short) < 2 or len(row["name"]) > 80:
        errors.append({"column": "name", "message": "name: 2 to 80 characters"})
    for col, raw in (("lat", lat), ("lon", lon)):
        lo, hi = EUROPE[col]
        try:
            row[col] = round(setup_import._num(plain(raw, 40)), 6)         # also 56,95; not "nan" or "inf"
        except ValueError:
            errors.append({"column": col, "message": f"{col} must be a number like 56.95"})
            continue
        if not lo <= row[col] <= hi:
            errors.append({"column": col, "message": f"{col} must be between {lo} and {hi}"})
    return row, errors


def apply(world, rows):
    with world.lock:
        for r in rows:
            world.locations[r["key"]] = (r["name"], r["lat"], r["lon"])


def saved(store):
    return store.get_settings({PLACES_KEY: []})[PLACES_KEY]


def _new_key(world, name):
    first = key = PREFIX + setup_import._depot_key(name)
    n = 1
    while key in world.locations:
        n += 1
        key = f"{first}_{n}"
    return key


class PlaceIn(BaseModel):
    name: str
    lat: str | float
    lon: str | float


@router.post("/api/places")
def add(body: PlaceIn, request: Request):
    """Save a customer address of this company."""
    t, user, w = request.state.tenant, request.state.user, request.state.tenant.world
    row, errors = check(body.name, body.lat, body.lon)
    if errors:
        return _no(422, "; ".join(e["message"] for e in errors), errors=errors)
    with t.setup_lock:
        rows = saved(t.store)
        if len(rows) >= MAX_PLACES:
            return _no(409, f"at most {MAX_PLACES} on this list: remove some first")
        with w.lock:
            if row["name"].lower() in {p[0].lower() for p in t.places().values()}:
                return _no(409, f"{row['name']} is already on the list")
            row = {"key": _new_key(w, row["name"])} | row
            apply(w, [row])
            w.audit(user, "import.add", row["name"], "customer addresses")
            w.add_log("Fleet manager", f"{user['name']} added {row['name']} to the customer addresses.", "approval")
        t.store.sync(w, settings={PLACES_KEY: [*rows, row]}, by=user["name"])
    lat0, lat1, lon0, lon1 = setup_import.BALTICS
    near = lat0 <= row["lat"] <= lat1 and lon0 <= row["lon"] <= lon1
    return {"ok": True, "place": row, "warnings": [] if near else [
        "outside the Baltic states: check that latitude and longitude aren't swapped"]}


class PlaceKeyIn(BaseModel):
    key: str


@router.post("/api/places/remove")
def remove(body: PlaceKeyIn, request: Request):
    """Only a customer address (never a depot or a built-in place), and only while no open order needs it."""
    t, user, w = request.state.tenant, request.state.user, request.state.tenant.world
    with t.setup_lock:
        rows = saved(t.store)
        row = next((r for r in rows if r["key"] == body.key and is_customer(body.key)), None)
        if not row:
            return _no(404, "that isn't on your list")
        with w.lock:
            if any(row["key"] in (j["pickup"]["key"], j["dropoff"]["key"]) for j in w.jobs.values() if j["status"] != "delivered"):
                return _no(409, f"{row['name']} is in an open order")
            w.locations.pop(row["key"], None)
            w.audit(user, "import.remove", row["name"], "customer addresses")
            w.add_log("Fleet manager", f"{user['name']} removed {row['name']} from the customer addresses.", "approval")
        t.store.sync(w, settings={PLACES_KEY: [r for r in rows if r is not row]}, by=user["name"])
    return {"ok": True}
