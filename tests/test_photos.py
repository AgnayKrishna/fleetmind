"""Delivery photos: the driver page uploads the real photos, the server keeps them on disk after a size limit and an
image-type check, and the company admin and dispatchers can view them on the order.
Run: AGENT_MODE=rules python -m pytest tests"""
import base64
import json
import os
import shutil
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import app as app_module, auth, photos, services, storage  # noqa: E402
from backend.sim import World  # noqa: E402
from tests.fake_s3 import ENV, FakeS3  # noqa: E402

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


@pytest.fixture
def s3(monkeypatch, tmp_path):
    """A bucket (in memory, tests/fake_s3.py) and an empty photo folder."""
    fake = FakeS3()
    monkeypatch.setattr(storage, "TRANSPORT", fake)
    monkeypatch.setattr(storage, "WAIT_S", 0)
    monkeypatch.setenv("PHOTO_DIR", str(tmp_path / "photos"))
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    return fake


def test_with_a_bucket_nothing_stays_on_the_disk(fresh, s3):
    w, jid = fresh
    r = client_for("driver").post("/api/driver/photo", json={"content_b64": b64(JPEG)})
    assert r.status_code == 200
    pid = r.json()["id"]
    assert s3.files == {f"photos/default/{jid}/{pid}.jpg": JPEG} and not photos.photo_dir().exists()
    img = client_for("admin").get(f"/api/orders/{jid}/photos/{pid}")
    assert img.content == JPEG and img.headers["content-type"] == "image/jpeg"
    assert httpx.Client(transport=s3).get(photos.link("default", jid, pid, "jpg")).content == JPEG
    assert photos.link("default", "../x", pid, "jpg") is None and photos.load("acme", jid, pid, "jpg") is None


def test_the_page_gets_a_short_lived_link(fresh, s3, caplog):
    caplog.set_level("INFO")
    _, jid = fresh
    pid = client_for("driver").post("/api/driver/photo", json={"content_b64": b64(JPEG)}).json()["id"]
    path, web = f"/api/orders/{jid}/photos/{pid}?link=1", httpx.Client(transport=s3)
    for user in ("admin", "employee"):
        r = client_for(user).get(path)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        url = r.json()["url"]
        assert url.startswith(ENV["S3_ENDPOINT"]) and "X-Amz-Expires=300&" in url and web.get(url).content == JPEG
    s3.later = timedelta(seconds=301)
    assert web.get(url).status_code == 403
    for user in ("guest", "super", "driver"):
        r = client_for(user).get(path)
        assert r.status_code == 403 and "url" not in r.json(), user
    assert TestClient(app_module.app).get(path).status_code == 401
    r = client_for("admin").get(f"/api/orders/{jid}/photos/0123456789abcdef?link=1")
    assert r.status_code == 404 and "url" not in r.json() and "Render" not in r.text
    assert "X-Amz" not in caplog.text and ENV["S3_KEY_ID"] not in caplog.text


def test_a_link_never_opens_another_companys_photo(s3):
    from tests.test_separation import client, make_company
    made = [make_company(tag, tag.upper()) for tag in ("link-a", "link-b")]
    try:
        (a, ids_a), (b, ids_b) = made
        assert ids_a["done"] == ids_b["done"]                       # the same order number in both
        admin = client("link-a-logistics_admin")
        url = admin.get(f"/api/orders/{ids_a['done']}/photos/{ids_a['photo']}?link=1").json()["url"]
        assert f"/photos/{a.id}/" in url and b.id not in url
        for user in ("logistics_admin", "employee", "driver"):
            r = client(f"link-a-{user}").get(f"/api/orders/{ids_b['done']}/photos/{ids_b['photo']}?link=1")
            assert r.status_code == (403 if user == "driver" else 404) and "url" not in r.json(), user
        web = httpx.Client(transport=s3)
        assert web.get(url).status_code == 200
        assert web.get(url.replace(a.id, b.id).replace(ids_a["photo"], ids_b["photo"])).status_code == 403
    finally:
        for t, _ in made:
            app_module.tenants._t.pop(t.id)


def test_photos_on_the_disk_are_sent_as_before(fresh, s3, monkeypatch):
    """Also with ?link=1: no bucket, or a photo that isn't moved to it yet."""
    _, jid = fresh
    with monkeypatch.context() as m:
        for k in ENV:
            m.delenv(k)
        pid = client_for("driver").post("/api/driver/photo", json={"content_b64": b64(JPEG)}).json()["id"]
        r = client_for("admin").get(f"/api/orders/{jid}/photos/{pid}?link=1")
        assert r.content == JPEG and r.headers["content-type"] == "image/jpeg"
    r = client_for("admin").get(f"/api/orders/{jid}/photos/{pid}?link=1")          # the bucket is set now
    assert r.content == JPEG and s3.files == {}


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_unsent_photos_wait_on_the_phone(tmp_path):
    """The driver page's queue (frontend/src/driver/queue.ts), run in Node."""
    queue = Path(__file__).resolve().parent.parent / "frontend" / "src" / "driver" / "queue.ts"
    script = tmp_path / "queue.mts"
    script.write_text("import assert from 'node:assert/strict'\nconst Q = await import(" + json.dumps(queue.as_uri()) + ")\n" + r"""
    const log = []
    let answers = {}
    const photo = async (b, job) => {
      log.push(`${b}@${job}`)
      if (answers[b] === 'no signal') throw new Error('fetch')
      return answers[b] ?? 'sent'
    }
    const act = async p => { log.push(p.action); if (answers[p.action]) throw new Error('fetch') }
    const run = async (q, now, force) => { log.length = 0; return Q.sendQueue(q, photo, act, now, force) }
    const delivered = { action: 'delivered', at: 1, job: 'J1', photos: ['a', 'b', 'c'] }

    answers = { a: 'later', b: 'refused' }                    // the store is down for a: Delivered still goes through
    let left = await run([delivered], 1000)
    assert.deepEqual(log, ['a@J1', 'b@J1', 'c@J1', 'delivered'])
    assert.deepEqual(left, [{ action: 'photos', at: 1, job: 'J1', photos: ['a'], tryAt: 61000 }])
    assert.equal(Q.unsentPhotos(left), 1)
    assert.deepEqual(await run(left, 2000), left)             // not every 3 seconds
    assert.deepEqual(log, [])
    assert.equal((await run(left, 2000, true))[0].photos[0], 'a')      // "Try again" tries now, and it stays
    answers = {}
    assert.deepEqual(await run(left, 61000), [])
    assert.deepEqual(log, ['a@J1'])

    answers = { a: 'later', b: 'no signal' }                  // nothing is lost, the action waits as well
    left = await run([delivered], 1000)
    assert.deepEqual(left[0].photos, ['a', 'b', 'c'])
    assert.equal(left[0].action, 'delivered')
    answers = { delivered: 'no signal' }                      // sent photos aren't sent twice
    assert.deepEqual((await run([delivered], 1000))[0].photos, [])

    let kept = '', room = 170
    globalThis.localStorage = { getItem: () => kept, setItem: (_, v) => { if (v.length > room) throw new Error('full'); kept = v } }
    const big = [{ action: 'delivered', at: 1 }, { action: 'photos', at: 2, job: 'J1', photos: ['x'.repeat(60), 'y'.repeat(60)] }]
    assert.equal(Q.writeQueue(big), 1)                        // a full phone: the driver is told, the rest stays
    assert.deepEqual(Q.readQueue().map(p => p.action), ['delivered', 'photos'])
    assert.equal(Q.unsentPhotos(Q.readQueue()), 1)
    room = 1000
    assert.equal(Q.writeQueue(big), 0)
    """, encoding="utf-8")
    r = subprocess.run(["node", "--experimental-strip-types", str(script)], capture_output=True, text=True, encoding="utf-8",
                       timeout=60)
    assert r.returncode == 0, r.stderr


def test_without_a_bucket_there_is_no_link():
    assert photos.link("default", "J1", photos.save("default", "J1", JPEG, "jpg"), "jpg") is None


@pytest.mark.parametrize("broken", ["down", "half set up", "disk"])
def test_a_failed_upload_is_reported_as_not_saved(fresh, s3, monkeypatch, broken, tmp_path):
    w, jid = fresh
    if broken == "down":
        s3.fail = [503] * 3
    elif broken == "half set up":
        monkeypatch.delenv("S3_REGION")
    else:
        for k in ENV:
            monkeypatch.delenv(k)
        (tmp_path / "photos").write_text("a file where the folder should be")
    r = client_for("driver").post("/api/driver/photo", json={"content_b64": b64(JPEG)})
    assert r.status_code == 502 and "not saved" in r.json()["error"]           # the driver page: "Photo not sent"
    assert not w.jobs[jid].get("photos") and s3.files == {}


def test_a_bucket_that_is_down_does_not_look_like_a_missing_photo(fresh, s3):
    _, jid = fresh
    pid = client_for("driver").post("/api/driver/photo", json={"content_b64": b64(JPEG)}).json()["id"]
    admin = client_for("admin")
    s3.fail = [503] * 3
    assert admin.get(f"/api/orders/{jid}/photos/{pid}").status_code == 502
    assert admin.get(f"/api/orders/{jid}/photos/{pid}").status_code == 200


def test_old_photos_are_found_and_moved(s3, capsys):
    root, a, b, c = photos.photo_dir(), "a" * 16, "b" * 16, "c" * 16
    for path, data in ((f"acme/J1/{a}.jpg", JPEG), (f"J2/{b}.png", PNG), (f"acme/J1/{c}.jpg", b"<html>"), ("notes.txt", b"x")):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)
    assert photos.load("acme", "J1", a, "jpg")[0] == JPEG and photos.load("default", "J2", b, "png")[0] == PNG
    assert photos.link("acme", "J1", a, "jpg") is None                       # not in the bucket yet
    assert photos.main(["move"]) == 0 and "to move: 2" in capsys.readouterr().out
    assert s3.files == {} and (root / "J2" / f"{b}.png").exists()             # the check changed nothing

    s3.ignore_put = True                                                    # says "saved", but it isn't
    assert photos.main(["move", "--yes"]) == 1 and "failed: 2" in capsys.readouterr().out
    assert photos.load("acme", "J1", a, "jpg")[0] == JPEG
    s3.ignore_put, s3.files[f"photos/default/J2/{b}.png"] = False, b"something else"
    assert photos.move(go=True) == {"moved": 1, "bytes": len(JPEG), "skipped": 2, "failed": 1}
    assert (root / "J2" / f"{b}.png").exists() and s3.files[f"photos/default/J2/{b}.png"] == b"something else"
    del s3.files[f"photos/default/J2/{b}.png"]
    assert photos.move(go=True)["moved"] == 1 and photos.move(go=True)["moved"] == 0
    assert sorted(p.name for p in root.rglob("*") if p.is_file()) == [f"{c}.jpg", "notes.txt"]
    assert photos.load("acme", "J1", a, "jpg")[0] == JPEG and photos.load("default", "J2", b, "png")[0] == PNG


def test_move_needs_a_bucket(capsys):
    assert photos.main(["move", "--yes"]) == 1 and "no bucket is set" in capsys.readouterr().out


def test_photos_in_bundles():
    from tests.test_frontend import bundle
    _, js = bundle()
    for needle in ("Delivery photos", "/photos/", "no longer on the server"):
        assert needle in js, needle
    root = Path(__file__).resolve().parent.parent / "docs" / "assets"
    driver_js = "".join(p.read_text(encoding="utf-8") for p in root.glob("driver-*.js"))
    for needle in ("/api/driver/photo", "image/jpeg", "Photo waits for signal", "Photo not sent", "Photos not sent yet"):
        assert needle in driver_js or needle in js, needle
