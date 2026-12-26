"""The first-run setup of a new live company, and its depots, vehicles and drivers typed in by hand.

A step is done when the data is there (progress); only skipped steps and "finished" are saved (tenants.GUIDE_KEY). What
is typed goes through the same checks as a file (setup_import.check) and is saved in the same place.

Without a depot no vehicle has a home, and without a vehicle no order can be given to anyone: these two can't be skipped.
"""
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import audit, setup_import
from .data import LOCATIONS
from .invoices import NEEDED
from .tenants import GUIDE_KEY, REPLACE_KEY, SETUP_KEYS, UNDO_PART
from .untrusted import plain
from .words import count

router = APIRouter()
ID = {"depots": "key", "vehicles": "id", "drivers": "name"}
STEPS = ("company", "depots", "vehicles", "drivers", "users", "tracker")
REQUIRED = ("depots", "vehicles")
NO_DRIVER = "Driver not set"
MAX_TYPED = 2000        # of one kind, with those from files: every one typed in saves the whole list again


def _no(status, text, **more):
    return JSONResponse({"ok": False, "error": text} | more, status_code=status)


def _iso(ts):
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")


# ---------------- saving rows (a file, or one typed in) ----------------
def save_file(t, user, kind, rows, filename, replace):
    """Checked rows of a file. replace: they replace the sample fleet, which undo_replace can bring back."""
    key, idf, who = SETUP_KEYS[kind], ID[kind], user["name"]
    with t.setup_lock:
        before = t.saved_setup()[key]
        merged = {r[idf]: r for r in before} | {r[idf]: r for r in rows}           # same id = updated
        removed, saved, keep = [], {key: list(merged.values())}, {}
        with t.world.lock:                       # a save in between would have the vehicles without the entry
            if replace and (record := t.fleet_record(rows, before, who)):
                keep[UNDO_PART] = record
            changed = setup_import.apply(t.world, kind, rows)
            t.world.audit(user, f"import.{kind}", filename[:120], f"{len(changed['added'])} new, "
                          f"{len(changed['updated'])} updated" + (", replaces the sample fleet" if replace else ""))
            t.world.add_log("Fleet manager", f"{who} imported {count(len(rows), kind[:-1])} from {filename[:60] or 'a file'}: "
                            f"{len(changed['added'])} new, {len(changed['updated'])} updated.", "approval")
            if replace:
                removed = t.remove_sample_fleet(set(merged), by=who)
                saved[REPLACE_KEY] = True
        t.store.sync(t.world, settings=saved, by=who, keep=keep)      # the rows, the fleet they made and the way back, together
    return changed | {"removed": removed}


class AddIn(BaseModel):
    kind: str                                    # depots | vehicles | drivers
    values: dict[str, str | int | float | None]      # setup_import.COLUMNS of that kind


def _free_key(world, name):
    """A depot typed in never takes over a known place that is called the same."""
    first = key = setup_import._depot_key(name)
    n = 1
    while key in world.locations:
        n += 1
        key = f"{first[:20]}_{n}"
    return key


@router.post("/api/setup/add")
def add(body: AddIn, request: Request):
    """One depot, vehicle or driver, typed in. Every mistake comes back with its field."""
    t, user, kind = request.state.tenant, request.state.user, body.kind
    if kind not in setup_import.KINDS:
        return _no(422, "kind must be depots, vehicles or drivers")
    values = {c: plain(body.values.get(c), 200) for c in setup_import.COLUMNS[kind]}
    key, idf, w = SETUP_KEYS[kind], ID[kind], t.world
    with t.setup_lock:
        saved = t.saved_setup()[key]
        if len(saved) >= MAX_TYPED:
            return _no(409, f"at most {MAX_TYPED} on this list: remove some first")
        with w.lock:
            if kind == "depots":
                values["key"] = _free_key(w, values["name"])
            r = setup_import.check(kind, [list(values), list(values.values())], setup_import.known_now(w))
            if r["errors"]:
                errors = [{"column": e["column"], "message": e["message"]} for e in r["errors"]]
                return _no(422, "; ".join(e["message"] for e in errors), errors=errors)
            row = {k: v for k, v in r["rows"][0].items() if k != "_row"}
            name = row["name"] if kind != "vehicles" else row["id"]
            taken = {x["name"].lower() for x in saved} if kind != "vehicles" else {vid.lower() for vid in w.vehicles}
            if name.lower() in taken:
                return _no(409, f"{name} is already on the list")
            setup_import.apply(w, kind, [row])
            w.audit(user, "import.add", name, kind)
            w.add_log("Fleet manager", f"{user['name']} added {name} to the {kind}.", "approval")
        t.store.sync(w, settings={key: [*saved, row]}, by=user["name"])
    # the row number means nothing here, and "no vehicle" is said by the form itself
    return {"ok": True, "id": row[idf], "warnings": [x["message"] for x in r["warnings"] if x["column"] in ("lat", "lon")]}


class RemoveIn(BaseModel):
    kind: str
    id: str


@router.post("/api/setup/remove")
def remove(body: RemoveIn, request: Request):
    """Take out one that was typed wrong. Only while nothing uses it."""
    t, user, kind = request.state.tenant, request.state.user, body.kind
    if kind not in setup_import.KINDS:
        return _no(422, "kind must be depots, vehicles or drivers")
    w = t.world
    with t.setup_lock:
        saved = t.saved_setup()
        rows = saved[SETUP_KEYS[kind]]
        row = next((r for r in rows if r[ID[kind]] == body.id), None)
        if not row:
            return _no(404, "that isn't on your list")
        name = row["id"] if kind == "vehicles" else row["name"]
        new = {SETUP_KEYS[kind]: [r for r in rows if r is not row]}
        with w.lock:
            if kind == "depots":
                if based := sorted(v["id"] for v in w.vehicles.values() if v["home"] == row["key"]):
                    return _no(409, f"{name} is the home of {', '.join(based[:5])}: remove or move the vehicles first")
                if any(row["key"] in (j["pickup"]["key"], j["dropoff"]["key"]) for j in w.jobs.values() if j["status"] != "delivered"):
                    return _no(409, f"{name} is in an open order")
                w.depots[:] = [k for k in w.depots if k != row["key"]]
                w.locations.pop(row["key"], None)
                if row["key"] in LOCATIONS:
                    w.locations[row["key"]] = LOCATIONS[row["key"]]
            elif kind == "vehicles":
                if why := _in_use(t, name):
                    return _no(409, why)
                w.remove_vehicles([name], said=f"{user['name']} removed {name} from the vehicles.")
                new[SETUP_KEYS["drivers"]] = [{k: x for k, x in r.items() if (k, x) != ("vehicle_id", name)}
                                              for r in saved[SETUP_KEYS["drivers"]]]
            else:
                v = w.vehicles.get(row.get("vehicle_id") or "")
                if v and v["driver"] == name:
                    v["driver"] = NO_DRIVER
                    v.pop("driver_info", None)
                    new[SETUP_KEYS["vehicles"]] = [r if r["id"] != v["id"] else {k: x for k, x in r.items() if k != "driver"}
                                                   for r in saved[SETUP_KEYS["vehicles"]]]
            if kind != "vehicles":
                w.add_log("Fleet manager", f"{user['name']} removed {name} from the {kind}.", "approval")
            w.audit(user, "import.remove", name, kind)
        t.store.sync(w, settings=new, by=user["name"])
    return {"ok": True}


def _trackers(t):
    """The vehicles that have a tracker."""
    if not t.tracking:
        return set()
    units = (t.store.tracker("mapon") or {}).get("units") or {}
    return (set(units.values()) | set(t.store.devices().values())) & set(t.world.vehicles)


def _in_use(t, vid):
    v = t.world.vehicles.get(vid)
    if v and (v["job_id"] or v["status"] != "idle"):
        return f"{vid} is on the road or has an order: try again when it is free"
    if vid in _trackers(t):
        return f"{vid} has a tracker: disconnect it first"
    if who := [u["username"] for u in t.store.list_users() if u["vehicle_id"] == vid]:
        return f"{vid} is the vehicle of the user {who[0]}: give them another one first"
    return None


# ---------------- the first-run setup ----------------
def progress(t):
    """The steps as the real data has them, and what was entered so far. None for a company that has no first-run setup."""
    state = t.setup_state()
    if not state:
        return None
    w, saved, guide, settings = t.world, t.saved_setup(), t.guide(), t.settings()
    own = {k: saved[SETUP_KEYS[k]] for k in setup_import.KINDS}
    with w.lock:
        names = {k: p[0] for k, p in w.locations.items()}
        homes = {v["home"] for v in w.vehicles.values()}
        typed = {r["id"] for r in own["vehicles"]}
        vehicles = [{"id": v["id"], "type": v["type"], "home": names.get(v["home"], v["home"]), "driver": None if v["driver"] == NO_DRIVER
                     else v["driver"], "capacity_kg": v["capacity"], "own": v["id"] in typed} for v in w.vehicles.values()]
    depots = [{k: r[k] for k in ("key", "name", "lat", "lon")} | {"own": True} for r in own["depots"]]
    depots += [{"key": k, "name": names[k], "lat": None, "lon": None, "own": False}
               for k in sorted(homes - {d["key"] for d in depots}) if k in names]
    missing = [k for k in NEEDED if not str(settings.get(k) or "").strip()]
    drivers = {r["name"] for r in own["drivers"]} | {v["driver"] for v in vehicles if v["driver"]}
    counts = {"company": len(NEEDED) - len(missing), "depots": len(depots), "vehicles": len(vehicles), "drivers": len(drivers),
              "users": sum(u["status"] == "active" for u in t.store.list_users()) - 1, "tracker": len(_trackers(t))}
    done = {k: n > 0 for k, n in counts.items()} | {"company": not missing}
    return {"finished": state["finished"], "company_missing": missing, "missing": [k for k in REQUIRED if not done[k]],
            "steps": [{"id": k, "count": max(0, counts[k]), "done": done[k], "required": k in REQUIRED,
                       "skipped": k in guide["skipped"] and not done[k]} for k in STEPS],
            "depots": depots, "vehicles": vehicles,
            "drivers": [{k: r.get(k) for k in ("name", "vehicle_id", "phone", "licence")} for r in own["drivers"]]}


class SkipIn(BaseModel):
    step: str
    skip: bool = True


@router.post("/api/setup/skip")
def skip(body: SkipIn, request: Request):
    """Later: leave a step out, or (skip false) take it up again."""
    t, user = request.state.tenant, request.state.user
    if not t.setup_state():
        return _no(409, "this company is a simulation: it has no first setup")
    if body.step not in STEPS:
        return _no(422, "unknown step")
    if body.step in REQUIRED and body.skip:
        return _no(422, "this step can't be skipped: without a depot and a vehicle no order can be planned")
    with t.setup_lock:
        guide = t.guide()
        skipped = [s for s in STEPS if (s in guide["skipped"] and s != body.step) or (s == body.step and body.skip)]
        if skipped != guide["skipped"]:
            t.store.set_setting(GUIDE_KEY, guide | {"skipped": skipped}, by=user["name"], note=lambda old: audit.note(
                user, "settings.setup_skip", details=f"{'skipped' if body.skip else 'taken up again'}: {body.step}"))
    return {"ok": True, "guide": progress(t)}


@router.post("/api/setup/finish")
def finish(request: Request):
    t, user = request.state.tenant, request.state.user
    p = progress(t)
    if not p:
        return _no(409, "this company is a simulation: it has no first setup")
    if p["missing"]:
        return _no(409, "still missing: " + " and ".join({"depots": "a depot", "vehicles": "a vehicle"}[k] for k in p["missing"]),
                   missing=p["missing"])
    with t.setup_lock:
        guide = t.guide()
        if not guide["finished_at"]:
            t.store.set_setting(GUIDE_KEY, guide | {"finished_at": datetime.now(UTC).isoformat(timespec="seconds")}, by=user["name"],
                                note=lambda old: audit.note(user, "settings.setup_finish", details=f"vehicles: {len(p['vehicles'])}"))
            t.world.add_log("Fleet manager", f"{user['name']} finished the company setup.", "approval")
    return {"ok": True, "guide": progress(t)}


# ---------------- undo for "Replace the sample fleet" ----------------
def undo_view(t):
    """For the screen: until when, and what happens. None if there is nothing (more) to undo."""
    u, _ = t.replaced_fleet()
    if not u:
        return None
    with t.world.lock:
        leave = [vid for vid in u["file"] if vid in t.world.vehicles and vid not in {r["id"] for r in u["rows"]}]
    return {"until": _iso(u["until"]), "replaced_at": _iso(u["at"]), "by": u["by"], "back": u["removed"], "leave": leave}


@router.post("/api/setup/undo-replace")
def undo_replace(request: Request):
    n, why = request.state.tenant.undo_replace(request.state.user)
    return {"ok": True, "back": n} if n else _no(409, why)
