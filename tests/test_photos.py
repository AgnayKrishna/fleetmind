"""Delivery photos: the driver page uploads the real photos, the server keeps them on disk after a size limit and an
image-type check, and the company admin and dispatchers can view them on the order.
Run: AGENT_MODE=rules python -m pytest tests"""
import base64
import os
import sys
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import app as app_module, auth, photos, services  # noqa: E402
from backend.sim import World  # noqa: E402

PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}
JPEG = b"\xff\xd8\xff\xe0" + b"\x00\x10JFIF" + b"\x00" * 200 + b"\xff\xd9"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 100


def b64(data):
    return base64.b64encode(data).decode()


def test_type_check_reads_the_file_itself():
    assert photos.kind_of(JPEG) == "jpg" and photos.kind_of(PNG) == "png" and photos.kind_of(WEBP) == "webp"
    for bad in (b"GIF89a....", b"%PDF-1.7", b"<svg xmlns=", b"MZ\x90\x00", b"\x00\x00\x00 ftypheic"):
        assert photos.kind_of(bad) is None
        with pytest.raises(ValueError, match="only photos"):
            photos.decode(b64(bad))
    assert photos.decode("data:image/jpeg;base64," + b64(JPEG)) == (JPEG, "jpg")


def test_size_limit_and_broken_uploads(monkeypatch):
    monkeypatch.setattr(photos, "MAX_BYTES", 1000)
    with pytest.raises(ValueError, match="too big"):
        photos.decode(b64(JPEG + b"\x00" * 2000))
    with pytest.raises(ValueError, match="one piece"):
        photos.decode("not base64 at all!!")
    with pytest.raises(ValueError, match="empty"):
        photos.decode("")


def test_paths_cannot_leave_the_photo_folder():
    assert photos.load("default", "../etc", "0123456789abcdef", "jpg") is None
    assert photos.load("default", "J1", "../../secret", "jpg") is None
    assert photos.load("default", "J1", "0123456789abcdef", "exe") is None
    with pytest.raises(ValueError):
        photos.save("default", "../x", JPEG, "jpg")


@pytest.fixture
def fresh(monkeypatch):
    """A world of its own where LV-T01 (the demo driver's truck) is unloading an order."""
    w = World(seed=7)

    def request_route(v, lat, lon, next_status, alternatives=False, pick=0):
        v["route_token"] += 1
        w.set_route(v, services._straight_route((v["lat"], v["lon"]), (lat, lon)))
        v["status"], v["after_route"] = next_status, next_status
    w.request_route = request_route
    v = w.vehicles["LV-T01"]
    job = next(j for j in w.jobs.values() if j["status"] == "pending")
    w.assign("LV-T01", job["id"])
    job["status"], v["status"] = "in_transit", "unloading"
    v["phase_until"] = w.sim + 30
    monkeypatch.setattr(app_module.demo, "world", w)
    return w, job["id"]


def client_for(username):
    c = TestClient(app_module.app)
    if username == "guest":
        assert c.post("/api/auth/guest").status_code == 200
    else:
        assert c.post("/api/auth/login", json={"username": username, "password": PW[username]}).status_code == 200
    return c


def test_driver_uploads_and_the_office_views(fresh):
    w, jid = fresh
    driver = client_for("driver")
    r = driver.post("/api/driver/photo", json={"content_b64": b64(JPEG)})
    assert r.status_code == 200 and r.json()["job"] == jid and r.json()["count"] == 1
    pid = r.json()["id"]
    assert (photos.photo_dir() / "default" / jid / f"{pid}.jpg").read_bytes() == JPEG          # on the server's disk
    driver.post("/api/driver/photo", json={"content_b64": b64(PNG)})
    meta = w.jobs[jid]["photos"]
    assert [m["kind"] for m in meta] == ["jpg", "png"] and meta[0]["bytes"] == len(JPEG) and meta[0]["by"]
    for user in ("admin", "employee"):
        img = client_for(user).get(f"/api/orders/{jid}/photos/{pid}")
        assert img.status_code == 200 and img.content == JPEG and img.headers["content-type"] == "image/jpeg", user
        assert img.headers["x-content-type-options"] == "nosniff"
    for user in ("guest", "super", "driver"):
        assert client_for(user).get(f"/api/orders/{jid}/photos/{pid}").status_code == 403, user
    assert client_for("admin").get(f"/api/orders/{jid}/photos/0123456789abcdef").status_code == 404


def test_delivered_proof_counts_the_photos_on_the_server(fresh):
    w, jid = fresh
    driver = client_for("driver")
    driver.post("/api/driver/photo", json={"content_b64": b64(JPEG)})
    r = driver.post("/api/driver/action", json={"action": "delivered", "proof": {"receiver": "Ilze", "signed": True,
                                                                                   "photos": 0}})
    assert r.status_code == 200 and w.jobs[jid]["status"] == "delivered" and w.jobs[jid]["proof"]["photos"] == 1
    # a photo that waited on the phone for signal can still be added to the order it delivered
    r = driver.post("/api/driver/photo", json={"content_b64": b64(WEBP), "job_id": jid})
    assert r.status_code == 200 and w.jobs[jid]["proof"]["photos"] == 2


def test_refusals(fresh, monkeypatch):
    w, jid = fresh
    driver = client_for("driver")
    r = driver.post("/api/driver/photo", json={"content_b64": b64(b"%PDF-1.7 not a photo")})
    assert r.status_code == 422 and "only photos" in r.json()["error"]
    other = next(j for j in w.jobs.values() if j["id"] != jid)
    r = driver.post("/api/driver/photo", json={"content_b64": b64(JPEG), "job_id": other["id"]})
    assert r.status_code == 409 and "no order" in r.json()["error"]
    monkeypatch.setattr(photos, "MAX_PER_ORDER", 2)
    for _ in range(2):
        assert driver.post("/api/driver/photo", json={"content_b64": b64(JPEG)}).status_code == 200
    r = driver.post("/api/driver/photo", json={"content_b64": b64(JPEG)})
    assert r.status_code == 409 and "at most 2" in r.json()["error"]
    for user in ("admin", "employee", "guest"):
        assert client_for(user).post("/api/driver/photo", json={"content_b64": b64(JPEG)}).status_code == 403, user


def test_photos_in_bundles():
    from tests.test_frontend import bundle
    _, js = bundle()
    for needle in ("Delivery photos", "/photos/", "no longer on the server"):
        assert needle in js, needle
    root = Path(__file__).resolve().parent.parent / "docs" / "assets"
    driver_js = "".join(p.read_text(encoding="utf-8") for p in root.glob("driver-*.js"))
    for needle in ("/api/driver/photo", "image/jpeg", "Photo waits for signal"):
        assert needle in driver_js or needle in js, needle
