"""Orders from pasted text (backend/parse_order.py): simple rules turn an email or chat message into a draft
order. Reading a message never creates an order; only Create order (POST /api/orders) does.
Run: AGENT_MODE=rules python -m pytest tests"""
import os
import sys
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from backend import auth  # noqa: E402
from backend.parse_order import parse  # noqa: E402

PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}


def keys(d):
    return (d["pickup"] and d["pickup"]["key"], d["dropoff"] and d["dropoff"]["key"])


def test_english_email():
    d = parse("""From: Anna Berzina <anna@balticwood.lv>
Subject: Transport request

Hello, we need 12,5 t of timber picked up at the Freeport of Riga and delivered to Valmiera
by 15:30 tomorrow. It's urgent.

Best regards,
Anna Berzina
SIA Baltic Wood""")
    assert keys(d) == ("FREEPORT", "VALMIERA")
    assert d["weight"] == 12500 and d["cargo"] == "timber" and d["urgent"] and d["deadline"] == "15:30"
    assert d["customer"] == "SIA Baltic Wood" and d["ready"] and not d["missing"]


def test_latvian_message_with_case_endings():
    d = parse("Labdien! Steidzami jāpārved 8 000 kg mēbeļu no Jelgavas uz Liepāju, līdz 14:00. Ar cieņu, SIA Koks")
    assert keys(d) == ("JELGAVA", "LIEPAJA")
    assert d["weight"] == 8000 and d["cargo"] == "furniture" and d["urgent"] and d["deadline"] == "14:00"
    assert d["customer"] == "SIA Koks"


def test_russian_message():
    d = parse("Добрый день! Нужно забрать 5 т запчастей из Даугавпилса и доставить в Ригу до 18:00. Срочно.")
    assert keys(d) == ("DAUGAVPILS", "RIGA_DEPOT")
    assert d["weight"] == 5000 and d["cargo"] == "auto parts" and d["urgent"] and d["deadline"] == "18:00"
    assert d["check"] == ["dropoff"]                      # only "Riga": the depot is a guess, flagged


def test_cue_words_beat_order_of_mention():
    d = parse("Please deliver to Ogre. Load at Salaspils industrial park, 3200 kg paper rolls.")
    assert keys(d) == ("SALASPILS", "OGRE") and d["weight"] == 3200 and d["cargo"] == "paper rolls"


def test_no_cue_words_first_place_is_pickup():
    d = parse("Tukums -> Ventspils, 2 tonnes beverages")
    assert keys(d) == ("TUKUMS", "VENTSPILS") and d["weight"] == 2000 and d["cargo"] == "beverages"


def test_port_of_riga_is_not_plain_riga():
    d = parse("From the port of Riga to Riga airport, 900 kg electronics")
    assert keys(d) == ("FREEPORT", "RIX_CARGO") and d["check"] == []


def test_pallets_give_an_estimated_weight():
    d = parse("Can you take 10 pallets from Kekava to Cesis?")
    assert keys(d) == ("KEKAVA", "CESIS")
    assert d["weight"] == 4000 and d["weight_estimated"] and d["cargo"] == "10 pallets" and "weight" in d["check"]


def test_missing_things_are_listed():
    d = parse("Hi, can you move something for us next week? Thanks")
    assert not d["ready"] and set(d["missing"]) >= {"pickup place", "drop-off place", "weight", "what the cargo is"}
    d = parse("Fertiliser from Olaine")
    assert d["pickup"]["key"] == "OLAINE" and d["dropoff"] is None and d["cargo"] == "fertiliser bags"
    assert "drop-off place" in d["missing"] and "weight" in d["missing"]


def test_too_heavy_for_one_truck():
    d = parse("60 t of steel from Liepaja to Riga airport")
    assert d["weight"] is None and "weight" in d["missing"] and any("40 t" in f for f in d["found"])


def test_european_thousands_and_decimals():
    assert parse("1.200 kg from Bauska to Dobele")["weight"] == 1200
    assert parse("1,5 t from Bauska to Dobele")["weight"] == 1500
    assert parse("7500kg from Bauska to Dobele")["weight"] == 7500


# ---------------- API: reading never creates; Create order does, after a person checks it ----------------
def client_for(username):
    from backend.app import app
    c = TestClient(app)
    if username == "guest":
        assert c.post("/api/auth/guest", json={}).status_code == 200
    else:
        assert c.post("/api/auth/login", json={"username": username, "password": PW[username]}).status_code == 200
    return c


MSG = "Urgent: 4 t of frozen food from Marupe to Sigulda by 16:00. SIA Ledus"


def test_reading_never_creates_an_order():
    from backend.app import world
    c = client_for("employee")
    with world.lock:              # the background sim can't add its own orders meanwhile
        before = (len(world.jobs), world.seq["job"])
        r = c.post("/api/orders/parse", json={"text": MSG})
        after = (len(world.jobs), world.seq["job"])
    assert r.status_code == 200 and r.json()["draft"]["ready"]
    assert after == before


def test_approving_the_draft_creates_it_with_deadline_and_customer():
    from backend.app import world
    c = client_for("admin")
    d = c.post("/api/orders/parse", json={"text": MSG}).json()["draft"]
    r = c.post("/api/orders", json={"pickup": d["pickup"]["key"], "dropoff": d["dropoff"]["key"], "weight": d["weight"],
                                    "cargo": d["cargo"], "priority": "urgent" if d["urgent"] else "normal",
                                    "deadline": d["deadline"], "customer": d["customer"]}).json()
    job = world.jobs[r["job"]["id"]]
    assert job["customer"] == "SIA Ledus" and job["cargo"] == "frozen food" and job["priority"] == "urgent"
    assert job["window_end"] % 1440 == 16 * 60                   # 16:00 (today, or tomorrow if already past)
    assert job["window_end"] > world.sim - 1
    assert c.post("/api/orders", json={"pickup": "MARUPE", "dropoff": "SIGULDA", "weight": 100,
                                       "deadline": "25:99"}).status_code == 422


def test_parse_permissions():
    assert client_for("guest").post("/api/orders/parse", json={"text": MSG}).status_code == 403
    assert client_for("driver").post("/api/orders/parse", json={"text": MSG}).status_code == 403
    assert client_for("super").post("/api/orders/parse", json={"text": MSG}).status_code == 403
    assert client_for("admin").post("/api/orders/parse", json={"text": "x" * 6000}).status_code == 422
