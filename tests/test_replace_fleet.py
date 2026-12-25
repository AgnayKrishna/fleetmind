"""Replace the sample fleet: Import from file can swap the 30 sample vehicles for the company's own, and the choice
is kept after a restart. render.yaml lists PUBLIC_DEMO and the FLEETMIND_PW_* variables (values set in the Render
dashboard). Run: AGENT_MODE=rules python -m pytest tests"""
import base64
import os
import re
import sys
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import app as app_module, auth, services  # noqa: E402
from backend.sim import World  # noqa: E402

PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}
ROOT = Path(__file__).resolve().parent.parent
FLEET_CSV = "id,type,home depot,driver\nAB-1001,diesel truck,RIGA_DEPOT,Ilze Test\nAB-1002,electric van,RIGA_DEPOT,Juris Test\n"


def b64(text):
    return base64.b64encode(text.encode()).decode()


def make_world(minutes=60):
    w = World(seed=7)

    def request_route(v, lat, lon, next_status, alternatives=False, pick=0):
        v["route_token"] += 1
        w.set_route(v, services._straight_route((v["lat"], v["lon"]), (lat, lon)))
        v["status"], v["after_route"] = next_status, next_status
    w.request_route = request_route
    for _ in range(int(minutes / 2)):
        w.tick(2)
    return w


@pytest.fixture
def fresh(monkeypatch):
    """The endpoints work on a fresh world of their own (the shared live world keeps its sample fleet)."""
    w = make_world()
    monkeypatch.setattr(app_module.demo, "world", w)
    yield w
    for key in list(app_module.SETUP_KEYS.values()):
        app_module.store.set_setting(key, [])
    app_module.store.set_setting(app_module.REPLACE_KEY, False)


def admin():
    c = TestClient(app_module.app)
    assert c.post("/api/auth/login", json={"username": "admin", "password": PW["admin"]}).status_code == 200
    return c


def test_the_sample_fleet_is_marked():
    w = World(seed=7)
    assert len(w.sample_vehicle_ids()) == 30 and all(v["sample"] for v in w.vehicles.values())
    v = w.add_vehicle("AB-9999", "van_diesel", "RIGA_DEPOT")
    assert not v.get("sample") and "AB-9999" not in w.sample_vehicle_ids()


def test_preview_says_what_goes_and_saves_nothing(fresh):
    body = {"kind": "vehicles", "filename": "fleet.csv", "content_b64": b64(FLEET_CSV), "replace_sample": True}
    r = admin().post("/api/setup/preview", json=body).json()
    assert r["ok"] and len(r["replaces"]) == 30 and "replaces the 30 sample vehicles" in r["summary"]
    assert len(fresh.vehicles) == 30 and "AB-1001" not in fresh.vehicles
    r = admin().post("/api/setup/preview", json=body | {"replace_sample": False}).json()
    assert r["replaces"] == []


def test_import_replaces_the_sample_vehicles_and_their_orders_go_back_to_the_queue(fresh):
    loaded = next(v for v in fresh.vehicles.values() if v["status"] == "to_dropoff" and v["job_id"])
    loaded_job = loaded["job_id"]
    c = admin()
    assert c.get("/api/setup").json()["sample_vehicles"] == 30
    r = c.post("/api/setup/import", json={"kind": "vehicles", "filename": "fleet.csv", "content_b64": b64(FLEET_CSV),
                                          "replace_sample": True}).json()
    assert r["ok"] and sorted(r["added"]) == ["AB-1001", "AB-1002"] and len(r["removed"]) == 30
    assert sorted(fresh.vehicles) == ["AB-1001", "AB-1002"]
    for j in fresh.jobs.values():
        if j["status"] != "delivered":
            assert j.get("vehicle") in (None, "AB-1001", "AB-1002"), j["id"]
    j = fresh.jobs[loaded_job]
    assert j["status"] == "pending" and j["transfer_from"]["key"] == "HANDOVER"         # load handed over
    info = c.get("/api/setup").json()
    assert info["sample_vehicles"] == 0 and info["sample_replaced"]
    for _ in range(30):                                   # the sim keeps running on the new fleet
        fresh.tick(2)
    st = c.get("/api/state").json()
    assert {v["id"] for v in st["vehicles"]} == {"AB-1001", "AB-1002"}


def test_without_the_option_the_sample_fleet_stays(fresh):
    r = admin().post("/api/setup/import", json={"kind": "vehicles", "filename": "fleet.csv",
                                                "content_b64": b64(FLEET_CSV)}).json()
    assert r["ok"] and r["removed"] == [] and len(fresh.vehicles) == 32


def test_the_replacement_comes_back_after_a_restart(fresh, monkeypatch):
    admin().post("/api/setup/import", json={"kind": "vehicles", "filename": "fleet.csv", "content_b64": b64(FLEET_CSV),
                                            "replace_sample": True})
    restarted = make_world(0)                             # a restart: the sample fleet is back in memory
    monkeypatch.setattr(app_module.demo, "world", restarted)
    app_module.demo.apply_saved_setup()
    assert sorted(restarted.vehicles) == ["AB-1001", "AB-1002"]


def test_a_sample_id_in_the_file_is_kept_as_the_companys_own(fresh):
    csv = FLEET_CSV + "LV-T01,diesel truck,RIGA_DEPOT,Our Driver\n"
    r = admin().post("/api/setup/import", json={"kind": "vehicles", "filename": "f.csv", "content_b64": b64(csv),
                                                "replace_sample": True}).json()
    assert "LV-T01" in fresh.vehicles and "LV-T01" not in r["removed"] and len(r["removed"]) == 29
    assert fresh.vehicles["LV-T01"]["driver"] == "Our Driver"


def test_pending_approvals_about_removed_vehicles_are_dropped():
    w = make_world()
    vid = w.sample_vehicle_ids()[0]
    w.approvals["A99"] = {"id": "A99", "state": "pending", "title": f"Breakdown of {vid} carrying J1", "summary": ""}
    w.approvals["A98"] = {"id": "A98", "state": "pending", "title": "Something else", "summary": ""}
    assert w.remove_vehicles([vid, "NOPE"]) == [vid]
    assert "A99" not in w.approvals and "A98" in w.approvals and vid not in w.vehicles


def test_render_yaml_lists_public_demo_and_the_password_variables_without_values():
    text = (ROOT / "render.yaml").read_text(encoding="utf-8")
    assert re.search(r"key: PUBLIC_DEMO\s+value: \"1\"", text)
    for u in auth.DEMO_USERS:
        name = auth.password_env(u["username"])
        m = re.search(rf"key: {name}\s*# set in the dashboard\s+sync: false", text)
        assert m, name
    assert "fleetmind-" not in text                        # no password in the file


def test_replace_option_in_bundle():
    from tests.test_frontend import bundle
    _, js = bundle()
    for needle in ("sample vehicles", "with the vehicles in this file", "replace_sample"):
        assert needle in js, needle
