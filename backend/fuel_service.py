"""Fuel card and mileage files, service plans, and "Back in use": the routes, and what an imported reading changes.
Reading a file is fuel_import.py, the reminders are service_due.py, the tables are in db.py.

How an odometer reading and GPS live together (live companies only):
  odometer now = the newest reading + the km the GPS measured after it.
- The newest reading decides, whether it comes from a file or a person typed it (company setup, "service done"). A file
  with older readings only adds history: it never turns the odometer back.
- A reading without a time counts as the evening of its day. GPS km of that same day are then not added: the odometer
  can be one day's driving too low, never too high.
- A newer reading also corrects the odometer downwards: the dashboard of the truck is right, a GPS estimate isn't.
- Undo of an import takes its readings away and the next newest one counts again.
The service countdown has no number of its own: it is always the plan's due km minus this odometer.

A simulation keeps its made-up odometers. It can import files too; they are marked "sample" everywhere.

Money (prices, costs) is only for the company admin. Everyone else gets fuel_import.hide_money.
"""
import secrets
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import audit, auth, fuel_import, service_due
from .services import haversine
from .setup_import import decode_upload
from .sim import LIVE_BASE, LOCAL_TZ, local_time
from .words import count

router = APIRouter()
SHOW_ROWS = 200                # rows of a file shown before importing it (all of them are checked and counted)
MAX_LIST = 500
DEFAULT_DAYS = 90
MAX_PLANS = 20                 # per vehicle
CATEGORIES = ("fuel", "adblue", "wash", "toll", "other")


# ---------------- readings -> the odometer of a live vehicle ----------------
def _minute(stamp, now):
    """"2026-12-01T14:05:00" or "2026-12-01" (the evening) as a World minute, never later than now."""
    day, _, clock = stamp.partition("T")
    at = datetime.fromisoformat(f"{day}T{clock or '23:59:59'}").replace(tzinfo=LOCAL_TZ)
    return min(LIVE_BASE + at.timestamp() / 60, now)


def _km_rest_of_day(t, vid, stamp, at):
    """Km between the stored positions after a reading, until the end of its day."""
    midnight = datetime.combine(date.fromisoformat(stamp[:10]) + timedelta(days=1), datetime.min.time(), LOCAL_TZ)
    p = t.store.locations(vid, (at - LIVE_BASE) * 60, midnight.timestamp())
    return sum(haversine(a["lat"], a["lon"], b["lat"], b["lon"]) for a, b in zip(p, p[1:]))


def apply_readings(t, vehicles):
    """After an import or its undo: put these vehicles' odometers on their newest reading. Returns those that changed."""
    w, changed = t.world, []
    refresh_readings(t)
    if w.SIMULATED:
        return changed
    readings = t.store.odometer_readings(vehicles=vehicles)
    for vid in sorted(vehicles):
        stamp, km = readings[vid][-1] if readings.get(vid) else (None, None)
        at = stamp and _minute(stamp, w.sim)
        same_day = _km_rest_of_day(t, vid, stamp, at) if stamp and "T" in stamp else 0.0
        with w.lock:
            v = w.vehicles.get(vid)
            if not v:
                continue
            before = (v.get("odo_known"), round(v["odometer"]))
            w.reading_is(v, stamp and {"at": at, "km": km, "since": gps_km_since(v, stamp[:10], same_day)})
            if before != (v["odo_known"], round(v["odometer"])):
                changed.append(vid)
    return changed


def gps_km_since(v, day, same_day=0.0):
    """Km the GPS measured after that day, plus same_day (at most what it measured on the day itself)."""
    marks, total = v.get("km_marks") or {}, v.get("gps_km", 0.0)
    end = marks[min(later)] if (later := [d for d in marks if d > day]) else total
    return total - end + (min(same_day, end - marks[day]) if day in marks else 0.0)


def refresh_readings(t):
    """The readings that the km-per-day estimate of the reminders uses. A simulation's odometers are made up, so its
    imported readings don't belong to them."""
    w = t.world
    start = (w.today() - timedelta(days=service_due.AVG_WINDOW)).isoformat()
    w.readings = {} if w.SIMULATED else {
        vid: [(stamp[:10], km) for stamp, km in points] for vid, points in t.store.odometer_readings(start).items()}


# ---------------- small helpers ----------------
def _no(status, text, **more):
    return JSONResponse({"ok": False, "error": text} | more, status_code=status)


def _for_role(request, answer):
    return answer if request.state.user["role"] in auth.ADMIN_VIEW else fuel_import.hide_money(answer)


def _refuse_vehicle(t, user, vid):
    """A refusal, or None if this user may change this vehicle."""
    if vid not in t.world.vehicles:
        return _no(404, "unknown vehicle")
    if user["role"] == "employee" and vid not in t.store.trucks_for(user["username"]):
        return _no(403, f"{vid} isn't one of your trucks")


def _day(text, name):
    """A date typed by a person, or None. ValueError with a clear text."""
    if text in (None, ""):
        return None
    try:
        return date.fromisoformat(str(text))
    except ValueError:
        raise ValueError(f"{name} must be a date like 2026-12-31")


# ---------------- fuel cards and mileage ----------------
class FuelFileIn(BaseModel):
    kind: str                        # fuel | mileage
    filename: str = ""
    content_b64: str
    date_order: str | None = None    # dmy | mdy, and "," | ".": only asked when the file can be read both ways
    decimal: str | None = None


def _read(t, f):
    """The checked file. Raises ValueError if it can't be read at all."""
    data = decode_upload(f.content_b64)
    with t.world.lock:
        vehicles = [{"id": v["id"], "tank": v["tank"], "unit": v["unit"]} for v in t.world.vehicles.values()]
    if f.kind not in fuel_import.KINDS:
        raise ValueError("kind must be fuel or mileage")
    return fuel_import.preview(f.kind, f.filename[:200], data, vehicles, datetime.now(LOCAL_TZ),
                               readings=t.store.odometer_readings(), existing_keys=t.store.import_keys(f.kind),
                               date_order=f.date_order or None, decimal=f.decimal or None)


@router.post("/api/fuel/preview")
def fuel_preview(f: FuelFileIn, request: Request):
    """Read and check the file. Saves nothing: the admin sees the rows, the duplicates and every refused row first."""
    t = request.state.tenant
    try:
        r = _read(t, f)
    except ValueError as e:
        return _no(422, str(e))
    return {"ok": True, "sample": t.world.SIMULATED} | r | {"rows": r["rows"][:SHOW_ROWS], "other": r["other"][:SHOW_ROWS]}


@router.post("/api/fuel/import")
def fuel_save(f: FuelFileIn, request: Request):
    """Save the good rows. Refused rows and rows that are there already are left out, so a corrected file can simply be
    imported again."""
    t, who = request.state.tenant, request.state.user["name"]
    try:
        r = _read(t, f)
    except ValueError as e:
        return _no(422, str(e))
    counts, rows = r["counts"], r["rows"] + r["other"]
    if not rows:
        return _no(409 if counts["duplicates"] and not counts["errors"] else 422,
                   "everything in this file is already imported" if counts["duplicates"] and not counts["errors"]
                   else "no row of this file can be imported", errors=r["errors"])
    readings = [{"key": x["key"], "vehicle": x["vehicle_id"], "date": x["date"], "time": x["time"], "km": x["odometer_km"]}
                for x in rows if x["odometer_km"] is not None]
    fuel = [{"vehicle": x["vehicle_id"]} | {k: v for k, v in x.items() if k not in ("_row", "vehicle_id")}
            for x in rows] if f.kind == "fuel" else []
    name = fuel_import.safe_text(f.filename, 120) or "a file"
    done = t.store.save_import(secrets.token_hex(6), f.kind, name, fuel, readings, counts["duplicates"], r["refused"],
                               t.world.SIMULATED, by=who, note=lambda x: audit.note(
                                   request.state.user, f"import.{x['kind']}", x["filename"], count(x["rows"], "row")))
    if not done:
        return _no(409, "everything in this file is already imported")
    changed = apply_readings(t, {x["vehicle"] for x in readings})
    what = "fuel card row" if f.kind == "fuel" else "odometer reading"
    t.world.add_log("Fleet manager", f"{who} imported {count(done['rows'], what)} from {name[:60]}"
                    + (f"; new odometer for {count(len(changed), 'vehicle')}" if changed else "")
                    + (" [Sample data]" if done["sample"] else "") + ".", "approval")
    return {"ok": True, "import": done, "odometers": changed, "errors": r["errors"]}


@router.get("/api/fuel/imports")
def fuel_imports(request: Request):
    """Every imported file, newest first, also the undone ones."""
    return {"ok": True, "imports": request.state.tenant.store.imports()}


@router.post("/api/fuel/imports/{iid}/undo")
def fuel_undo(iid: str, request: Request):
    """Take the rows of this one file out again."""
    t, who = request.state.tenant, request.state.user["name"]
    undone = t.store.undo_import(iid[:16], by=who, note=lambda x: audit.note(
        request.state.user, "import.undo", x["filename"], count(x["rows"], f"{x['kind']} row")))
    if undone is None:
        return _no(404, "there is no such import, or it is undone already")
    done, vehicles = undone
    changed = apply_readings(t, vehicles)
    t.world.add_log("Fleet manager", f"{who} undid the import of {done['filename'][:60]}: {count(done['rows'], 'row is', 'rows are')} gone.", "approval")
    return {"ok": True, "import": done, "odometers": changed}


@router.get("/api/fuel")
def fuel_list(request: Request, start: str | None = None, end: str | None = None, vehicle: str | None = None,
              category: str | None = None, import_id: str | None = None, limit: int = 100, offset: int = 0):
    """Fuel card rows of a period (default: the last 90 days), and the totals per vehicle and the newest odometer readings
    of the same period. category and import_id filter only the rows."""
    t = request.state.tenant
    try:
        end = _day(end, "end") or datetime.now(LOCAL_TZ).date()
        start = _day(start, "start") or end - timedelta(days=DEFAULT_DAYS)
        if category not in (None, "", *CATEGORIES):
            raise ValueError("category must be one of " + ", ".join(CATEGORIES))
        rows = t.store.fuel(start.isoformat(), end.isoformat(), vehicle or None)
        readings = t.store.odometer_readings(start.isoformat(), end.isoformat(), [vehicle] if vehicle else None)
        totals = fuel_import.summary(rows, start, end, readings, [vehicle] if vehicle else None)
    except (ValueError, OverflowError) as e:
        return _no(422, str(e))
    if category:
        rows = [r for r in rows if r["category"] == category]
    if import_id:
        rows = [r for r in rows if r["import_id"] == import_id]
    offset, limit = max(0, offset), max(1, min(limit, MAX_LIST))
    newest = sorted(((stamp, vid, km) for vid, points in readings.items() for stamp, km in points), reverse=True)[:MAX_LIST]
    return _for_role(request, {
        "ok": True, "sample": t.world.SIMULATED, "start": start.isoformat(), "end": end.isoformat(),
        "total": len(rows), "rows": rows[offset:offset + limit], "vehicles": totals,
        "readings": [{"vehicle_id": vid, "date": stamp[:10], "time": stamp[11:] or None, "km": km}
                     for stamp, vid, km in newest]})


# ---------------- service plans ----------------
class PlanIn(BaseModel):             # anything is taken and checked by service_due.clean_rule, which says clearly what is wrong
    id: str | None = None            # an existing plan; without it: a new one
    name: object = None
    every_km: object = None
    every_months: object = None
    due_date: object = None
    last_km: object = None
    last_date: object = None
    warn_km: object = None
    warn_days: object = None


class DoneIn(BaseModel):
    km: int | None = None            # what the odometer showed (needed for a plan by km)
    date: str | None = None          # default: today
    next_date: str | None = None     # for a fixed date: the new one


@router.get("/api/service")
def service_list(request: Request):
    """Every vehicle with its service plans, most urgent first within the vehicle."""
    w = request.state.tenant.world
    with w.lock:
        out = []
        for v in w.vehicles.values():
            plans = w.service_view(v)
            left = w.km_to_service(v, plans)
            out.append({"id": v["id"], "driver": v["driver"], "service_due_km": None if left is None else round(left),
                        "odometer": round(v["odometer"]) if w.SIMULATED or v.get("odo_known") else None, "plans": plans})
    return {"ok": True, "today": w.today().isoformat(), "sample": w.SIMULATED, "vehicles": out}


def _plans(w, vid):
    return {"ok": True, "vehicle": vid, "plans": w.service_view(w.vehicles[vid])}


@router.post("/api/service/{vid}")
def service_set(vid: str, body: PlanIn, request: Request):
    """A new service plan of this vehicle, or a changed one (id)."""
    t, user = request.state.tenant, request.state.user
    if no := _refuse_vehicle(t, user, vid):
        return no
    w = t.world
    try:
        rule = service_due.clean_rule(body.model_dump(exclude={"id"}))
        if rule["last_date"] and rule["last_date"] > w.today():
            raise ValueError("the last time can't be in the future")
    except ValueError as e:
        return _no(422, str(e))
    with w.lock:
        own = [p for p in w.service_plans.values() if p["vehicle_id"] == vid]
        old = next((p for p in own if p["id"] == body.id), None)
        if body.id and not old:
            return _no(404, "unknown service plan")
        if any(p["name"].lower() == rule["name"].lower() for p in own if p is not old):
            return _no(409, f"{vid} already has a plan named {rule['name']}")
        if not old and len(own) >= MAX_PLANS:
            return _no(409, f"at most {MAX_PLANS} plans per vehicle")
        pid = old["id"] if old else secrets.token_hex(6)
        given = {k: d.isoformat() if isinstance(d, date) else d for k, d in rule.items() if k != "vehicle_id"}
        w.service_plans[pid] = given | {"id": pid, "vehicle_id": vid, "updated_by": user["name"],
                                        "updated_at": service_now()}
        w.add_log("Fleet manager", f"{user['name']} {'changed' if old else 'added'} the service plan {rule['name']} of {vid}.", "approval")
        return _plans(w, vid)


def service_now():
    return datetime.now(LOCAL_TZ).isoformat(timespec="seconds")


@router.post("/api/service/{vid}/{pid}/remove")
def service_remove(vid: str, pid: str, request: Request):
    t, user = request.state.tenant, request.state.user
    if no := _refuse_vehicle(t, user, vid):
        return no
    w = t.world
    with w.lock:
        p = w.service_plans.get(pid)
        if not p or p["vehicle_id"] != vid:
            return _no(404, "unknown service plan")
        del w.service_plans[pid]
        w.add_log("Fleet manager", f"{user['name']} removed the service plan {p['name']} of {vid}.", "approval")
        return _plans(w, vid)


@router.post("/api/service/{vid}/{pid}/done")
def service_done(vid: str, pid: str, body: DoneIn, request: Request):
    """The service was done: the countdown starts again."""
    t, user = request.state.tenant, request.state.user
    if no := _refuse_vehicle(t, user, vid):
        return no
    w = t.world
    with w.lock:
        p, v = w.service_plans.get(pid), w.vehicles[vid]
        if not p or p["vehicle_id"] != vid:
            return _no(404, "unknown service plan")
        try:
            day, new = _day(body.date, "date") or w.today(), _day(body.next_date, "next_date")
            if day > w.today():
                raise ValueError("the service can't be done in the future")
            if p["last_date"] and day.isoformat() < p["last_date"]:
                raise ValueError(f"it was already done later than that ({p['last_date']}): change the plan if that is wrong")
            if p["every_km"] and body.km is None:
                raise ValueError("say what the odometer showed")
            if body.km is not None and not 0 <= body.km <= service_due.MAX_KM:
                raise ValueError(f"the odometer must be between 0 and {service_due.MAX_KM}")
            if p["due_date"] and (not new or new <= day):
                raise ValueError("this plan has a fixed date: give the next one")
        except ValueError as e:
            return _no(422, str(e))
        w.service_done(p, p["last_km"] if body.km is None else body.km, day, user["name"])
        if p["due_date"]:
            p["due_date"] = new.isoformat()
        if body.km is not None:
            _odometer_at_service(w, v, body.km, day)
            if p["every_km"]:
                v["km_since_service"] = max(0, v["odometer"] - body.km)
        w.add_log("Fleet manager", f"{user['name']}: {p['name']} of {vid} was done on {day:%d.%m.%Y}"
                  + (f" at {body.km} km" if body.km is not None else "") + ".", "approval")
        return _plans(w, vid)


def _odometer_at_service(w, v, km, day):
    """Live: what the workshop read also counts as an odometer reading, if it says something new."""
    if w.SIMULATED:
        return
    if not v.get("odo_known") or km > v["odometer"] and day >= local_time(v["odo_at"]).date():
        w.odometer_is(v, km, _minute(day.isoformat(), w.sim))


# ---------------- a live vehicle that was broken or in service ----------------
@router.post("/api/vehicles/{vid}/back-in-use")
def back_in_use(vid: str, request: Request):
    t, user = request.state.tenant, request.state.user
    if no := _refuse_vehicle(t, user, vid):
        return no
    r = t.world.back_in_use(vid, user)
    return r if r["ok"] else _no(409, r["error"])
