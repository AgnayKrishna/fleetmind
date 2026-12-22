"""Company setup from a file: vehicles, drivers and depots from CSV or Excel, with a preview and an error list
before anything is saved. Run: AGENT_MODE=rules python -m pytest tests"""
import base64
import io
import os
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import app as app_module, auth, setup_import  # noqa: E402
from backend.app import app, store, world  # noqa: E402

PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}


def client_for(username):
    c = TestClient(app)
    if username == "guest":
        assert c.post("/api/auth/guest").status_code == 200
    else:
        assert c.post("/api/auth/login", json={"username": username, "password": PW[username]}).status_code == 200
    return c


@pytest.fixture(autouse=True)
def clean():
    """Each test starts with the demo's places and fleet, and no saved company setup."""
    places, depots, vehicles = dict(world.locations), list(world.depots), set(world.vehicles)
    drivers = {vid: v["driver"] for vid, v in world.vehicles.items()}
    yield
    world.locations, world.depots = places, depots
    with world.lock:
        for vid in set(world.vehicles) - vehicles:
            for j in world.jobs.values():          # the live dispatcher may have given it an order meanwhile
                if j.get("vehicle") == vid and j["status"] != "delivered":
                    j["status"], j["vehicle"] = "pending", None
            del world.vehicles[vid]
        for vid, name in drivers.items():
            world.vehicles[vid]["driver"] = name
            world.vehicles[vid].pop("driver_info", None)
    for key in app_module.SETUP_KEYS.values():
        store.set_setting(key, [])


def csv_file(text):
    return base64.b64encode(text.encode("utf-8")).decode()


def xlsx_file(rows):
    """A minimal real .xlsx (shared strings for text, numbers as numbers), like Excel writes."""
    strings, sheet_rows = [], []
    for r, row in enumerate(rows, 1):
        cells = []
        for c, value in enumerate(row):
            ref = f"{chr(65 + c)}{r}"
            if isinstance(value, (int, float)):
                cells.append(f'<c r="{ref}"><v>{float(value)}</v></c>')
            else:
                strings.append(str(value))
                cells.append(f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>')
        sheet_rows.append(f'<row r="{r}">{"".join(cells)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("xl/workbook.xml", f'<workbook {ns} {rel}><sheets><sheet name="Fleet" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/sharedStrings.xml", f'<sst {ns}>' + "".join(f"<si><t>{escape(s)}</t></si>" for s in strings) + "</sst>")
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet {ns}><sheetData>{"".join(sheet_rows)}</sheetData></worksheet>')
    return base64.b64encode(buf.getvalue()).decode()


DEPOTS_CSV = "Name;Latitude;Longitude\nRezekne Test Yard;56,51;27,33\nSmiltene Test Yard;57.42;25.90\n"
VEHICLES_ROWS = [["Plate", "Type", "Depot", "Driver", "Capacity kg", "Height m"],
                 ["AB-1234", "Diesel truck", "Smiltene Test Yard", "Ilze Test", 18000, 3.9],
                 ["AB-5678", "electric van", "RIGA_DEPOT", "", 900, ""]]


def test_preview_saves_nothing():
    admin = client_for("admin")
    r = admin.post("/api/setup/preview", json={"kind": "depots", "filename": "depots.csv", "content_b64": csv_file(DEPOTS_CSV)})
    body = r.json()
    assert r.status_code == 200 and body["ok"] and not body["errors"]
    assert [x["key"] for x in body["rows"]] == ["REZEKNE_TEST_YARD", "SMILTENE_TEST_YARD"]
    assert body["rows"][0]["lat"] == 56.51 and body["rows"][0]["lon"] == 27.33           # decimal commas read
    assert "2 depots ready" in body["summary"]
    assert "REZEKNE_TEST_YARD" not in world.locations and admin.get("/api/setup").json()["kinds"]["depots"]["saved"] == 0


def test_depots_then_vehicles_then_drivers_from_csv_and_excel():
    admin = client_for("admin")
    r = admin.post("/api/setup/import", json={"kind": "depots", "filename": "depots.csv", "content_b64": csv_file(DEPOTS_CSV)})
    assert r.status_code == 200 and r.json()["added"] == ["REZEKNE_TEST_YARD", "SMILTENE_TEST_YARD"]
    assert "SMILTENE_TEST_YARD" in world.depots
    assert any(p["key"] == "SMILTENE_TEST_YARD" for p in admin.get("/api/orders/board").json()["places"])

    r = admin.post("/api/setup/import", json={"kind": "vehicles", "filename": "fleet.xlsx", "content_b64": xlsx_file(VEHICLES_ROWS)})
    assert r.status_code == 200, r.json()
    assert sorted(r.json()["added"]) == ["AB-1234", "AB-5678"]
    v = world.vehicles["AB-1234"]
    assert v["type"] == "truck_diesel" and v["home"] == "SMILTENE_TEST_YARD" and v["driver"] == "Ilze Test"
    assert v["capacity"] == 18000 and v["height_m"] == 3.9 and v["status"] == "idle" and v["energy"] == v["tank"]
    assert abs(v["lat"] - 57.42) < 0.01
    assert world.vehicles["AB-5678"]["type"] == "van_ev" and world.vehicles["AB-5678"]["driver"] == "Driver not set"
    assert any(x["id"] == "AB-1234" for x in admin.get("/api/state").json()["vehicles"])

    drivers = "name,vehicle,phone,licence\nPeteris Test,AB-5678,+371 2000 0001,c\nAnna Test,LV-T01,,CE\n"
    r = admin.post("/api/setup/import", json={"kind": "drivers", "filename": "drivers.csv", "content_b64": csv_file(drivers)})
    assert r.status_code == 200 and sorted(r.json()["updated"]) == ["AB-5678", "LV-T01"]
    assert world.vehicles["AB-5678"]["driver"] == "Peteris Test"
    assert world.vehicles["AB-5678"]["driver_info"] == {"phone": "+37120000001", "licence": "C"}
    assert world.vehicles["LV-T01"]["driver"] == "Anna Test"
    info = admin.get("/api/setup").json()["kinds"]
    assert (info["depots"]["saved"], info["vehicles"]["saved"], info["drivers"]["saved"]) == (2, 2, 2)


def test_error_list_with_row_and_column_and_nothing_saved():
    admin = client_for("admin")
    bad = ("id,type,home depot,capacity kg,axles\n"
           "LV-NEW1,diesel truck,RIGA_DEPOT,12000,5\n"
           "LV-NEW1,diesel truck,RIGA_DEPOT,,\n"             # same id twice
           "x,tractor,Nowhere,lots,1\n"                     # bad id, type, depot, number and axles
           ",van,RIGA_DEPOT,,\n")                           # id empty
    r = admin.post("/api/setup/preview", json={"kind": "vehicles", "filename": "v.csv", "content_b64": csv_file(bad)})
    errs = r.json()["errors"]
    where = {(e["row"], e["column"]) for e in errs}
    assert {(3, "id"), (4, "id"), (4, "type"), (4, "home_depot"), (4, "capacity_kg"), (4, "axles"), (5, "id")} <= where
    assert [x["id"] for x in r.json()["rows"]] == ["LV-NEW1"]          # the good row is shown in the preview
    r = admin.post("/api/setup/import", json={"kind": "vehicles", "filename": "v.csv", "content_b64": csv_file(bad)})
    assert r.status_code == 422 and "nothing was saved" in r.json()["error"] and len(r.json()["errors"]) == len(errs)
    assert "LV-NEW1" not in world.vehicles and admin.get("/api/setup").json()["kinds"]["vehicles"]["saved"] == 0


def test_missing_columns_and_bad_files():
    admin = client_for("admin")
    r = admin.post("/api/setup/preview", json={"kind": "depots", "filename": "d.csv", "content_b64": csv_file("name,city\nX,Riga\n")})
    assert "missing columns: lat, lon" in r.json()["errors"][0]["message"] and r.json()["ignored"] == ["city"]
    for body, msg in [({"filename": "old.xls", "content_b64": csv_file("a")}, "save the file as .xlsx or .csv"),
                      ({"filename": "x.xlsx", "content_b64": base64.b64encode(b"PK not a zip").decode()}, "Excel .xlsx"),
                      ({"filename": "x.csv", "content_b64": "%%%"}, "choose it again"),
                      ({"filename": "x.csv", "content_b64": ""}, "empty")]:
        r = admin.post("/api/setup/preview", json={"kind": "vehicles"} | body)
        assert r.status_code == 422 and msg in r.json()["error"], (body["filename"], r.json())
    big = base64.b64encode(b"a" * (setup_import.MAX_BYTES + 1)).decode()
    assert "too big" in admin.post("/api/setup/preview", json={"kind": "depots", "content_b64": big}).json()["error"]
    assert admin.post("/api/setup/preview", json={"kind": "orders", "content_b64": csv_file("a")}).status_code == 422


def test_drivers_need_a_known_vehicle_and_a_real_phone():
    rows = setup_import.check("drivers", [["Name", "Vehicle", "Phone"], ["A", "NOPE-1", ""], ["B", "LV-T01", "12"],
                                          ["C", "LV-T01", ""], ["D", "", ""]],
                              {"depots": {}, "vehicles": {"LV-T01"}})
    where = {(e["row"], e["column"]) for e in rows["errors"]}
    assert {(2, "vehicle_id"), (3, "phone"), (4, "vehicle_id")} <= where
    assert [r["name"] for r in rows["rows"]] == ["D"] and rows["warnings"][0]["row"] == 5


def test_swapped_coordinates_are_a_warning():
    r = setup_import.check("depots", [["name", "lat", "lon"], ["Swapped", "24.1", "56.9"]])
    assert not r["errors"] and "swapped" in r["warnings"][0]["message"]


def test_updating_a_vehicle_on_a_job_keeps_its_type_until_it_is_free():
    from backend.sim import World
    w = World(seed=3)             # its own world: in the shared one no truck may be on a job at this moment
    v = next(x for x in w.vehicles.values() if x["type"] == "truck_diesel")
    v["job_id"], v["status"] = next(iter(w.jobs)), "to_pickup"
    rows = [{"id": v["id"], "type": "van_diesel", "home_depot": "JELGAVA", "driver": "New Name"}]
    setup_import.apply(w, "vehicles", rows)
    assert v["type"] == "truck_diesel" and v["driver"] == "New Name" and v["job_id"]


def test_saved_setup_comes_back_after_a_restart():
    admin = client_for("admin")
    admin.post("/api/setup/import", json={"kind": "depots", "filename": "d.csv", "content_b64": csv_file(DEPOTS_CSV)})
    admin.post("/api/setup/import", json={"kind": "vehicles", "filename": "v.xlsx", "content_b64": xlsx_file(VEHICLES_ROWS)})
    with world.lock:                      # what a restart loses: the live fleet and the places
        del world.vehicles["AB-1234"], world.vehicles["AB-5678"]
    del world.locations["SMILTENE_TEST_YARD"]
    app_module.demo.apply_saved_setup()
    assert "SMILTENE_TEST_YARD" in world.locations and world.vehicles["AB-1234"]["home"] == "SMILTENE_TEST_YARD"


def test_imported_depots_do_not_change_the_sample_simulation():
    from backend.sim import World
    before = [(j["pickup"]["key"], j["dropoff"]["key"]) for j in World(seed=3).jobs.values()]
    setup_import.apply(world, "depots", [{"key": "ZZ_TEST", "name": "Test yard", "lat": 57.0, "lon": 24.0}])
    after = [(j["pickup"]["key"], j["dropoff"]["key"]) for j in World(seed=3).jobs.values()]
    assert before == after


@pytest.mark.parametrize("user", ["employee", "guest", "super", "driver"])
def test_only_the_company_admin_imports(user):
    c = client_for(user)
    body = {"kind": "depots", "filename": "d.csv", "content_b64": csv_file(DEPOTS_CSV)}
    assert c.post("/api/setup/preview", json=body).status_code == 403
    assert c.post("/api/setup/import", json=body).status_code == 403
    assert c.get("/api/setup").status_code == 403


def test_setup_dialog_in_bundle():
    from tests.test_frontend import bundle
    _, js = bundle()
    for needle in ("/api/setup/preview", "/api/setup/import", "Company setup"):
        assert needle in js, needle
