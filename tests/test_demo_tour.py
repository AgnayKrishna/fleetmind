"""Demo tour: sample orders tagged "sample" (one loses money), admin only, added once; and the tour itself is
in the built dashboard. Run: AGENT_MODE=rules python -m pytest tests"""
import os
import sys
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from backend import auth  # noqa: E402
from backend.app import app, world  # noqa: E402

PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}


def client_for(username):
    c = TestClient(app)
    if username == "guest":
        assert c.post("/api/auth/guest", json={}).status_code == 200
    else:
        assert c.post("/api/auth/login", json={"username": username, "password": PW[username]}).status_code == 200
    return c


def test_sample_orders_are_tagged_and_added_once():
    admin = client_for("admin")
    r = admin.post("/api/demo/sample").json()
    assert r["ok"] and len(r["orders"]) == 3
    jobs = [world.jobs[j] for j in r["orders"]]
    assert all(j["sample"] and "(sample customer)" in j["customer"] for j in jobs)
    again = admin.post("/api/demo/sample").json()
    assert again["orders"] == r["orders"] and not again["added"]          # no duplicates while still open
    state_jobs = {j["id"]: j for j in admin.get("/api/state").json()["jobs"]}
    assert all(state_jobs[j]["sample"] for j in r["orders"] if j in state_jobs)
    assert any("[Sample data]" in e["text"] for e in world.log)


def test_one_sample_order_loses_money():
    admin = client_for("admin")
    ids = admin.post("/api/demo/sample").json()["orders"]
    econ = admin.get("/api/orders/board").json()["economics"]
    baltic = next(j for j in ids if world.jobs[j]["customer"].startswith("Baltic Wood"))
    assert econ[baltic]["loses_money"]


def test_only_the_company_admin_adds_sample_orders():
    for user in ("employee", "guest", "super", "driver"):
        assert client_for(user).post("/api/demo/sample").status_code == 403, user


def test_tour_in_bundle():
    from tests.test_frontend import bundle
    _, js = bundle()
    for needle in ("Demo tour", "Demo tour (5 min)", "/api/demo/sample", "What is real and what is sample",
                   "Driving-time co-pilot", "tour", "SIA Baltic Wood (sample)"):
        assert needle in js, needle
