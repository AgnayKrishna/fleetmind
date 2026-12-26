"""Company setup from a file: the company admin imports their own vehicles, drivers and depots from a CSV or
Excel (.xlsx) file. preview() reads and checks the file and saves nothing; the app saves only a file with no
errors (see app.py /api/setup/...). After a restart the saved rows finish what had to wait (see
Tenant.finish_setup).

What each import does:
  depots    adds the places (or renames / moves a depot with the same key). New vehicles can be based there.
  vehicles  adds new vehicles at their home depot, or updates one with the same id (type, driver, size).
            A vehicle on a job keeps its job; a new type or depot applies when it is free.
  drivers   puts each driver's name on their vehicle (vehicle_id), with phone and licence for the office.

Excel files are read with the standard library (an .xlsx is a zip of XML files), so no extra package.
"""
import base64
import csv
import io
import math
import re
import zipfile
import zlib
from xml.etree import ElementTree as ET

from .data import DEPOTS, LOCATIONS, VEHICLE_DIMENSIONS, VEHICLE_TYPES
from .untrusted import plain
from .words import count

KINDS = ("depots", "vehicles", "drivers")
MAX_BYTES = 1_000_000
MAX_ROWS = 500
MAX_COLS = 100
MAX_SHEET_ROWS = 10_000     # of an Excel file, with empty ones: a small file can hold rows that fill the memory
MAX_PART = 10_000_000       # bytes of one unpacked part of an Excel file: a tiny zip can unpack to gigabytes

# column -> other names people use in their spreadsheets (compared lower case, spaces/_/- ignored)
COLUMNS = {
    "depots": {
        "name": ("name", "depot", "depotname", "place", "address"),
        "key": ("key", "code", "id", "depotid", "depotcode"),
        "lat": ("lat", "latitude", "platums"),
        "lon": ("lon", "lng", "long", "longitude", "garums"),
    },
    "vehicles": {
        "id": ("id", "vehicle", "vehicleid", "plate", "registration", "reg", "regno", "numurs"),
        "type": ("type", "vehicletype", "kind", "tips"),
        "home_depot": ("homedepot", "depot", "home", "base", "baze"),
        "driver": ("driver", "drivername", "vaditajs"),
        "capacity_kg": ("capacitykg", "capacity", "payload", "payloadkg", "maxloadkg"),
        "height_m": ("heightm", "height"),
        "width_m": ("widthm", "width"),
        "length_m": ("lengthm", "length"),
        "weight_kg": ("weightkg", "grossweightkg", "maxweightkg", "gvw"),
        "axles": ("axles", "axlecount"),
        "odometer_km": ("odometerkm", "odometer", "km", "mileage"),
    },
    "drivers": {
        "name": ("name", "driver", "drivername", "fullname", "vardsuzvards"),
        "vehicle_id": ("vehicleid", "vehicle", "plate", "truck", "registration"),
        "phone": ("phone", "mobile", "tel", "telephone", "talrunis"),
        "licence": ("licence", "license", "licenceclass", "licenseclass", "category", "kategorija"),
    },
}
REQUIRED = {"depots": ("name", "lat", "lon"), "vehicles": ("id", "type", "home_depot"), "drivers": ("name",)}

TYPE_NAMES = {k: k for k in VEHICLE_TYPES} | {
    "diesel truck": "truck_diesel", "truck": "truck_diesel", "lorry": "truck_diesel", "kravas auto": "truck_diesel",
    "diesel van": "van_diesel", "van": "van_diesel", "busiņš": "van_diesel", "busins": "van_diesel",
    "electric truck": "truck_ev", "ev truck": "truck_ev", "e-truck": "truck_ev",
    "electric van": "van_ev", "ev van": "van_ev", "e-van": "van_ev",
}
VEHICLE_ID = re.compile(r"[A-Z0-9][A-Z0-9-]{1,15}")
DIM_LIMITS = {"capacity_kg": (50, 40000), "height_m": (1.5, 4.5), "width_m": (1.5, 2.6), "length_m": (3.0, 25.25),
              "weight_kg": (1000, 44000), "axles": (2, 9), "odometer_km": (0, 3_000_000)}
BALTICS = (53.5, 60.0, 20.0, 28.5)     # lat min/max, lon min/max: outside = a warning (still allowed)


def _norm(s):
    return re.sub(r"[\s_\-./()]+", "", str(s or "").strip().lower())


# ---------------- reading the file ----------------
def decode_upload(content_b64):
    try:
        data = base64.b64decode(content_b64 or "", validate=True)
    except (ValueError, TypeError):
        raise ValueError("the file didn't arrive in one piece; choose it again")
    if not data:
        raise ValueError("the file is empty")
    if len(data) > MAX_BYTES:
        raise ValueError(f"the file is too big (at most {MAX_BYTES // 1000} kB)")
    return data


def read_table(filename, data):
    """[[cell, ...], ...] from a .csv or .xlsx file (first sheet). Cells are strings."""
    name = (filename or "").lower()
    if name.endswith(".xlsx") or data[:2] == b"PK":
        return read_xlsx(data)
    if name.endswith((".xls", ".ods", ".numbers")):
        raise ValueError("save the file as .xlsx or .csv first (old .xls and other formats can't be read)")
    return read_csv(data)


def read_csv(data):
    for enc in ("utf-8-sig", "cp1257", "latin-1"):      # cp1257: Baltic Windows Excel
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    sample = text[:4000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:          # one column, or the sniffer can't tell: Latvian Excel uses ";"
        dialect = _Semicolon if sample.count(";") > sample.count(",") else csv.excel
    try:
        return [row[:MAX_COLS] for row in csv.reader(io.StringIO(text), dialect)]
    except csv.Error:
        raise ValueError("the file can't be read as CSV: check the quotes (\") in it")


class _Semicolon(csv.excel):
    delimiter = ";"


_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"


def _col_index(ref):
    letters = re.match(r"[A-Z]+", ref or "A")
    n = 0
    for ch in letters.group(0) if letters else "A":
        n = n * 26 + ord(ch) - 64
    return n - 1


def _xml(z, name):
    """One part of the Excel file. Never one that is huge or defines its own entities: Excel doesn't write those."""
    if z.getinfo(name).file_size > MAX_PART:
        raise ValueError("the Excel file is too big when unpacked; keep only the sheet with the list")
    raw = z.read(name)
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw or b"\0" in raw[:100]:        # \0: UTF-16, which could hide them
        raise ET.ParseError("not an Excel part")
    return ET.fromstring(raw)


def read_xlsx(data):
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        names = set(z.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in _xml(z, "xl/sharedStrings.xml").findall("m:si", _NS):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{_NS['m']}}}t")))
        sheet = _first_sheet(z, names)
        root = _xml(z, sheet)
    except (zipfile.BadZipFile, KeyError, ET.ParseError, RuntimeError, EOFError, zlib.error):    # damaged or locked
        raise ValueError("this doesn't look like an Excel .xlsx file; save it as .xlsx or .csv and try again")
    rows = []
    for r in root.iter(f"{{{_NS['m']}}}row"):
        cells = {}
        for c in r.findall("m:c", _NS):
            t, v = c.get("t"), c.find("m:v", _NS)
            if t == "s" and v is not None:
                n = int(v.text) if re.fullmatch(r"[0-9]{1,9}", v.text or "") else len(shared)
                val = shared[n] if n < len(shared) else ""
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{{{_NS['m']}}}t"))
            elif t == "b" and v is not None:
                val = "TRUE" if v.text == "1" else "FALSE"
            else:
                val = v.text if v is not None and v.text is not None else ""
                if re.fullmatch(r"-?\d+\.0+", val):
                    val = val.split(".")[0]           # Excel stores 12000 as 12000.0
            if (i := _col_index((c.get("r") or "")[:10])) < MAX_COLS:       # a cell in column ZZZZZZ would fill the memory
                cells[i] = val
        if cells:
            rows.append([cells.get(i, "") for i in range(max(cells) + 1)])
            if len(rows) > MAX_SHEET_ROWS:
                raise ValueError(f"the sheet has more than {MAX_SHEET_ROWS} rows; keep only the list")
    return rows


def _first_sheet(z, names):
    """Path of the workbook's first sheet (workbook.xml order), falling back to sheet1.xml."""
    try:
        wb = _xml(z, "xl/workbook.xml")
        first = wb.find("m:sheets/m:sheet", _NS)
        rels = _xml(z, "xl/_rels/workbook.xml.rels")
        target = next(r.get("Target") for r in rels if r.get("Id") == first.get(_REL))
        path = target.lstrip("/") if target.startswith("/") else "xl/" + target
        if path in names:
            return path
    except (KeyError, AttributeError, StopIteration, ET.ParseError):
        pass
    return "xl/worksheets/sheet1.xml"


# ---------------- checking the rows ----------------
def _num(raw, kind=float):
    s = str(raw).strip().replace(" ", "").replace(" ", "")
    if s.count(",") == 1 and "." not in s:
        s = s.replace(",", ".")                 # 2,55 (Latvian decimal comma)
    elif "," in s and "." in s:
        s = s.replace(",", "")                  # 12,000.5
    v = float(s)
    if not math.isfinite(v):                    # "inf" and "nan" are numbers for Python
        raise ValueError
    if kind is int:
        if v != int(v):
            raise ValueError
        return int(v)
    return v


def _depot_key(name):
    key = re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_")[:24]
    return key or "DEPOT"


def check(kind, table, known=None):
    """Read the table's header and rows. Returns {"rows", "errors", "warnings", "columns", "ignored"}.
    errors / warnings: {"row": spreadsheet row number (1 = header), "column", "message"}.
    known: {"depots": {key: name}, "vehicles": set(ids)} as they are now, to check references."""
    if kind not in KINDS:
        raise ValueError("kind must be depots, vehicles or drivers")
    known = known or {"depots": {k: LOCATIONS[k][0] for k in LOCATIONS}, "vehicles": set()}
    errors, warnings, rows = [], [], []
    numbered = [(n, r) for n, r in enumerate(table, 1) if any(str(c).strip() for c in r)]   # n = the sheet's row
    table = [r for _, r in numbered]
    if not table:
        return {"rows": [], "errors": [{"row": 1, "column": None, "message": "the file has no rows"}],
                "warnings": [], "columns": {}, "ignored": []}
    header = [_norm(h) for h in table[0]]
    names = COLUMNS[kind]
    columns, ignored = {}, []
    for i, h in enumerate(header):
        col = next((c for c, aliases in names.items() if h in aliases), None)
        if col and col not in columns:
            columns[col] = i
        elif str(table[0][i]).strip():
            ignored.append(plain(table[0][i], 60))
    missing = [c for c in REQUIRED[kind] if c not in columns]
    if missing:
        errors.append({"row": 1, "column": None, "message": "missing column" + ("s" if len(missing) > 1 else "")
                       + ": " + ", ".join(missing) + f". The first row must name the columns ({', '.join(names)})."})
        return {"rows": [], "errors": errors, "warnings": warnings, "columns": columns, "ignored": ignored}
    body = numbered[1:]
    if len(body) > MAX_ROWS:
        errors.append({"row": body[MAX_ROWS][0], "column": None, "message": f"at most {MAX_ROWS} rows per file"})
        body = body[:MAX_ROWS]
    seen = {}
    depot_keys = dict(known["depots"])
    for n, raw in body:
        cell = {c: plain(raw[i], 200) if i < len(raw) else "" for c, i in columns.items()}
        errs_before = len(errors)

        def err(col, msg):
            errors.append({"row": n, "column": col, "message": msg})

        def warn(col, msg):
            warnings.append({"row": n, "column": col, "message": msg})

        for c in REQUIRED[kind]:
            if not cell.get(c):
                err(c, f"{c} is empty")
        if len(errors) > errs_before:
            continue
        row = {}
        if kind == "depots":
            row["name"] = cell["name"][:80]
            row["key"] = _depot_key(cell.get("key") or cell["name"])
            for c, lo, hi in (("lat", -90, 90), ("lon", -180, 180)):
                try:
                    row[c] = round(_num(cell[c]), 6)
                    if not lo <= row[c] <= hi:
                        err(c, f"{c} must be between {lo} and {hi}")
                except ValueError:
                    err(c, f"{c} must be a number like 56.95")
            if "lat" in row and "lon" in row and len(errors) == errs_before:
                if not (BALTICS[0] <= row["lat"] <= BALTICS[1] and BALTICS[2] <= row["lon"] <= BALTICS[3]):
                    warn("lat", "outside the Baltic states: check that latitude and longitude aren't swapped")
            dup = seen.get(row["key"])
            if dup:
                err("key", f"same depot as row {dup}")
            seen[row["key"]] = n
            if row["key"] in known["depots"] and row["key"] not in known.get("own", DEPOTS):
                warn("key", f"{row['key']} is a known place; it becomes a depot with this name and position")
            depot_keys[row["key"]] = row["name"]
        elif kind == "vehicles":
            vid = re.sub(r"\s+", "-", cell["id"].upper())
            if not VEHICLE_ID.fullmatch(vid):
                err("id", "id must be 2-16 letters, digits or dashes, like LV-T15 or AB-1234")
            row["id"] = vid
            vtype = TYPE_NAMES.get(cell["type"].strip().lower())
            if not vtype:
                err("type", "type must be one of: diesel truck, diesel van, electric truck, electric van")
            row["type"] = vtype
            home = _find_depot(cell["home_depot"], depot_keys)
            if not home:
                err("home_depot", f"unknown depot \"{cell['home_depot'][:40]}\": import it under Depots first, "
                                  "or use a known place")
            row["home_depot"] = home
            if cell.get("driver"):
                row["driver"] = cell["driver"][:60]
            for c, (lo, hi) in DIM_LIMITS.items():
                if not cell.get(c):
                    continue
                try:
                    row[c] = _num(cell[c], int if c in ("capacity_kg", "weight_kg", "axles", "odometer_km") else float)
                    if not lo <= row[c] <= hi:
                        err(c, f"{c} must be between {lo:g} and {hi:g}")
                except ValueError:
                    err(c, f"{c} must be a number")
            if vtype and row.get("capacity_kg") and row.get("weight_kg") and row["capacity_kg"] >= row["weight_kg"]:
                err("capacity_kg", "capacity must be less than the gross weight")
            dup = seen.get(vid)
            if dup:
                err("id", f"same vehicle as row {dup}")
            seen[vid] = n
            if vid in known["vehicles"]:
                warn("id", f"{vid} already exists: it will be updated")
        else:   # drivers
            row["name"] = cell["name"][:60]
            vid = re.sub(r"\s+", "-", cell.get("vehicle_id", "").upper())
            if vid:
                if vid not in known["vehicles"]:
                    err("vehicle_id", f"unknown vehicle {vid[:20]}: import it under Vehicles first")
                dup = seen.get(vid)
                if dup:
                    err("vehicle_id", f"{vid} is already given to the driver in row {dup}")
                seen[vid] = n
                row["vehicle_id"] = vid
            else:
                warn("vehicle_id", "no vehicle: the driver is saved but not shown on the map")
            if cell.get("phone"):
                phone = re.sub(r"[^\d+]", "", cell["phone"])
                if not re.fullmatch(r"\+?\d{7,15}", phone):
                    err("phone", "phone must be 7-15 digits, like +371 2000 0000")
                row["phone"] = phone
            if cell.get("licence"):
                row["licence"] = cell["licence"][:20].upper()
        if len(errors) == errs_before:
            rows.append(row | {"_row": n})
    return {"rows": rows, "errors": errors, "warnings": warnings, "columns": columns, "ignored": ignored}


def _find_depot(text, depot_keys):
    t = text.strip()
    key = _depot_key(t)
    if key in depot_keys:
        return key
    low = t.lower()
    return next((k for k, name in depot_keys.items() if name.lower() == low), None)


# ---------------- applying saved rows to the live fleet ----------------
def apply(world, kind, rows):
    """Put checked rows into the live world. Returns a short summary of what changed."""
    added, updated = [], []
    with world.lock:
        if kind == "depots":
            for r in rows:
                (updated if r["key"] in world.locations else added).append(r["key"])
                world.locations[r["key"]] = (r["name"], r["lat"], r["lon"])
                if r["key"] not in world.depots:
                    world.depots.append(r["key"])
        elif kind == "vehicles":
            for r in rows:
                if r["id"] in world.vehicles:
                    _update_vehicle(world, world.vehicles[r["id"]], r)
                    updated.append(r["id"])
                else:
                    v = world.add_vehicle(r["id"], r["type"], r["home_depot"], driver=r.get("driver"),
                                          odometer=r.get("odometer_km"), dims=_dims(r))
                    if r.get("capacity_kg"):
                        v["capacity"] = r["capacity_kg"]
                    added.append(r["id"])
        else:
            for r in rows:
                v = world.vehicles.get(r.get("vehicle_id") or "")
                if v:
                    v["driver"] = r["name"]
                    v["driver_info"] = {k: r[k] for k in ("phone", "licence") if r.get(k)}
                    updated.append(v["id"])
    return {"added": added, "updated": updated}


def _dims(r):
    d = dict(VEHICLE_DIMENSIONS[r["type"]])
    d |= {k: r[k] for k in ("height_m", "width_m", "length_m", "weight_kg", "axles") if r.get(k) is not None}
    return d


def _update_vehicle(world, v, r):
    free = v["status"] == "idle" and not v.get("job_id")
    if r.get("driver"):
        v["driver"] = r["driver"]
    if r.get("odometer_km") is not None:
        world.odometer_is(v, r["odometer_km"])
    if free:       # a vehicle on a job keeps its type and depot until it is free (next import or restart)
        if r["type"] != v["type"]:
            spec = VEHICLE_TYPES[r["type"]]
            v.update(type=r["type"], label=spec["label"], energy_type=spec["energy"], base_speed=spec["speed"],
                     capacity=spec["capacity"], tank=spec["tank"], unit=spec["unit"], service_km=spec["service_km"])
            v["energy"] = min(v["energy"], v["tank"])
        v["home"] = r["home_depot"]
        v.update(_dims(r))
    if r.get("capacity_kg"):
        v["capacity"] = r["capacity_kg"]


def known_now(world):
    """Customer addresses (places.py, keys with "C-") are left out: a vehicle can't have its home at one."""
    with world.lock:
        return {"depots": {k: p[0] for k, p in world.locations.items() if not k.startswith("C-")}, "own": list(world.depots),
                "vehicles": set(world.vehicles)}


def summary_of(kind, result):
    n = len(result["rows"])
    what = {"depots": "depot", "vehicles": "vehicle", "drivers": "driver"}[kind]
    return f"{count(n, what)} ready, {count(len(result['errors']), 'error')}, {count(len(result['warnings']), 'warning')}"
