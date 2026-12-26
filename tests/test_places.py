"""Customer addresses: saved once, picked again for orders and quotes. Every company has its own list, only its admin and
dispatchers change it, and an address never becomes a depot."""
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend import app as app_module
from backend import auth, parse_order, places, services, setup_import, sim
from backend.app import app, tenants
from backend.data import LOCATIONS
from backend.tenants import Tenant
from backend.untrusted import MAX_ITEMS

PASSWORD = "places-" + "pass-1"
ROLES = ("logistics_admin", "employee", "driver")
WOOD = {"name": "Baltic Wood, Ozolu iela 5, Ogre", "lat": 56.82, "lon": 24.61}


class Now:
    """Routes are ready at once."""
    def __init__(self, max_workers=None):
        pass

    def submit(self, fn):
        fn()


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setattr(sim, "ThreadPoolExecutor", Now)
    monkeypatch.setattr(services, "get_routes", lambda a, b, alternatives=False, **kw: services._straight_routes(a, b, alternatives))


def client(username, password=PASSWORD):
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"username": username, "password": password}).status_code == 200
    return c


_n = iter(range(1, 1000))


def make(mode="live"):
    tag = f"pl{next(_n)}"
    t = tenants.create(f"Places carrier {tag}", mode)
    t.world.paused = True
    t.store.seed_users([{"username": f"{tag}-{r}", "name": f"{r} {tag}", "role": r, "password": PASSWORD, "vehicle_id": None}
                        for r in ROLES], auth.hash_password)
    return t, tag


@pytest.fixture
def firm():
    t, tag = make()
    yield t, client(f"{tag}-employee"), tag
    tenants._t.pop(t.id).world.stopped = True


@pytest.fixture
def other():
    t, tag = make()
    yield t, client(f"{tag}-logistics_admin"), tag
    tenants._t.pop(t.id).world.stopped = True


def add(c, **change):
    return c.post("/api/places", json=WOOD | change)


def remove(c, key):
    return c.post("/api/places/remove", json={"key": key})


def listed(c):
    return {p["key"]: p["name"] for p in c.get("/api/orders/board").json()["places"] if p["customer"]}


def test_saved_once_and_used_for_an_order(firm):
    t, c, _ = firm
    r = add(c, lat="56,82")                                   # a decimal comma, as typed here
    key = r.json()["place"]["key"]
    assert r.status_code == 200 and r.json()["place"] == WOOD | {"key": key} and r.json()["warnings"] == []
    assert listed(c) == {key: WOOD["name"]}
    job = t.world.jobs[c.post("/api/orders", json={"pickup": key, "dropoff": "CESIS", "weight": 300}).json()["job"]["id"]]
    assert (job["pickup"]["name"], job["pickup"]["lat"], job["pickup"]["lon"]) == (WOOD["name"], 56.82, 24.61)
    entry = next(a for a in t.store.audit(t.id, limit=50) if a["action"] == "import.add")
    assert entry["username"].endswith("-employee") and entry["details"] == "customer addresses"


def test_bad_input_saves_nothing(firm):
    t, c, _ = firm
    for change, wrong in (({"name": ""}, {"name"}), ({"name": " x "}, {"name"}), ({"name": "x" * 81}, {"name"}),
                          ({"name": "(Ogre)"}, {"name"}), ({"name": "\u200b\u202e"}, {"name"}), ({"lat": "north"}, {"lat"}),
                          ({"lat": "nan", "lon": "inf"}, {"lat", "lon"}), ({"lat": 24.61, "lon": 56.82}, {"lat"}),
                          ({"lat": ""}, {"lat"}), ({"name": "", "lat": 91, "lon": 181}, {"name", "lat", "lon"})):
        r = add(c, **change)
        assert r.status_code == 422 and {e["column"] for e in r.json()["errors"]} == wrong, (change, r.text)
    for body in ({}, {"name": "No position"}, WOOD | {"name": None}, WOOD | {"lat": [1]}):
        assert c.post("/api/places", json=body).status_code == 422
    assert places.saved(t.store) == [] and t.world.locations == LOCATIONS


def test_far_away_is_allowed_with_a_warning(firm):
    _, c, _ = firm
    assert "outside the Baltic states" in add(c, name="Hamburg port", lat=53.5, lon=9.9).json()["warnings"][0]


def test_the_same_name_twice_is_refused_and_keys_never_collide(firm):
    t, c, _ = firm
    first = add(c).json()["place"]["key"]
    assert add(c, name=WOOD["name"].upper(), lat=57).status_code == 409
    assert add(c, name=LOCATIONS["OGRE"][0]).status_code == 409                   # a town that is there already
    keys = [add(c, name=n).json()["place"]["key"] for n in (WOOD["name"] + "!", "Склад Восток", "Склад Запад")]
    assert len({first, *keys}) == 4 and all(places.is_customer(k) for k in keys)
    assert all(t.world.locations[k] == v for k, v in LOCATIONS.items())


def test_the_list_has_a_limit(firm, monkeypatch):
    _, c, _ = firm
    monkeypatch.setattr(places, "MAX_PLACES", 1)
    key = add(c).json()["place"]["key"]
    r = add(c, name="One too many")
    assert r.status_code == 409 and r.json()["error"] == "at most 1 on this list: remove some first"
    assert remove(c, key).json()["ok"] and add(c, name="One too many").status_code == 200


def test_remove_only_your_own_and_only_when_no_open_order_needs_it(firm):
    t, c, tag = firm
    boss = client(f"{tag}-logistics_admin")
    yard = boss.post("/api/setup/add", json={"kind": "depots", "values": {"name": "Our yard", "lat": 56.9, "lon": 24.1}}).json()["id"]
    for key in ("OGRE", yard, "C-NOPE", ""):
        assert remove(c, key).status_code == 404
    assert "OGRE" in t.world.locations and yard in t.world.locations
    key = add(c).json()["place"]["key"]
    jid = c.post("/api/orders", json={"pickup": "CESIS", "dropoff": key, "weight": 300}).json()["job"]["id"]
    r = remove(c, key)
    assert r.status_code == 409 and r.json()["error"] == f"{WOOD['name']} is in an open order" and key in listed(c)
    t.world.jobs[jid]["status"] = "delivered"
    assert remove(c, key).json()["ok"] and remove(c, key).status_code == 404
    assert listed(c) == {} and places.saved(t.store) == [] and key not in t.world.locations


def test_an_address_is_never_a_depot(firm):
    t, c, tag = firm
    key = add(c).json()["place"]["key"]
    boss = client(f"{tag}-logistics_admin")
    for home in (key, WOOD["name"]):
        r = boss.post("/api/setup/add", json={"kind": "vehicles", "values": {"id": "AB-1", "type": "van_diesel", "home_depot": home}})
        assert r.status_code == 422 and r.json()["errors"][0]["column"] == "home_depot"
    assert key not in t.world.depots and key not in setup_import.known_now(t.world)["depots"]
    assert not places.is_customer(setup_import._depot_key("C-Baltic"))             # no depot can get such a key
    assert boss.post("/api/setup/remove", json={"kind": "depots", "id": key}).status_code == 404


def test_addresses_survive_a_restart_and_a_lost_day(firm):
    t, c, _ = firm
    key, gone = add(c).json()["place"]["key"], add(c, name="Typed wrong").json()["place"]["key"]
    remove(c, gone)
    t.stop()                                                  # see restart() in test_company_setup.py
    again = Tenant(t.info, app_module.store.for_company(t.id))
    assert tuple(again.world.locations[key]) == tuple(WOOD.values()) and gone not in again.world.locations
    fresh = sim.World(mode="live")                            # the saved day can't be read: from the settings
    again.apply_saved_setup(fresh)
    assert tuple(fresh.locations[key]) == tuple(WOOD.values()) and gone not in fresh.locations and key not in fresh.depots


def test_roles(firm):
    t, c, tag = firm
    key = add(c).json()["place"]["key"]
    guest = TestClient(app)
    guest.post("/api/auth/guest")
    support = client("super", "fleetmind-super")
    assert support.post(f"/api/companies/{t.id}/view").json()["viewing"] == t.id
    for who, status in ((client(f"{tag}-driver"), 403), (guest, 403), (support, 403), (TestClient(app), 401)):
        assert add(who, name="Not allowed").status_code == status and remove(who, key).status_code == status
    assert listed(c) == {key: WOOD["name"]}
    assert remove(client(f"{tag}-logistics_admin"), key).json()["ok"]


def test_two_companies_never_meet(firm, other):
    (a, ca, _), (b, cb, _) = firm, other
    hidden = add(cb, name="Hidden customer").json()["place"]["key"]
    assert hidden not in listed(ca) and "Hidden customer" not in ca.get("/api/orders/board").text
    assert remove(ca, hidden).status_code == 404
    r = ca.post("/api/orders", json={"pickup": hidden, "dropoff": "CESIS", "weight": 300})
    assert not r.json()["ok"] and not a.world.jobs
    draft = ca.post("/api/orders/parse", json={"text": "500 kg from Hidden customer to Cesis"})
    assert (draft.json()["draft"]["pickup"] or {}).get("key") != hidden
    mine = add(ca, name="Hidden customer", lat=57)            # not "already on the list": that would tell A about B
    assert mine.status_code == 200 and mine.json()["place"]["key"] == hidden
    assert remove(ca, hidden).json()["ok"] and listed(cb) == {hidden: "Hidden customer"}
    assert b.world.locations[hidden][1] == WOOD["lat"] and len(places.saved(b.store)) == 1


# ---------------- pasted messages ----------------
def known(*names):
    return LOCATIONS | {f"C-{i}": (n, 56.8, 24.6) for i, n in enumerate(names)}


def test_a_pasted_message_finds_the_address_not_the_town_in_its_name():
    d = parse_order.parse("Please collect 3 t of timber from Baltic Wood, Ogre and deliver to Cesis", known("Baltic Wood, Ogre"))
    assert (d["pickup"]["key"], d["dropoff"]["key"]) == ("C-0", "CESIS")
    d = parse_order.parse("3 t timber from Baltic Wood, Ogre to Ogre", known("Baltic Wood, Ogre"))
    assert (d["pickup"]["key"], d["dropoff"]["key"]) == ("C-0", "OGRE")            # the town itself is still found
    d = parse_order.parse("3 t kokmateriālu no Kokzāģētava Rīga uz Cēsīm", known("Kokzāģētava Rīga"))
    assert d["pickup"]["key"] == "C-0"


def test_claude_gets_the_newest_addresses_that_fit(monkeypatch):
    sent = {}
    monkeypatch.setattr(parse_order.ai, "read_order",
                        lambda company, text, fields, offer: sent.update(offer) or SimpleNamespace(value={}))
    for n in (0, 3, 300):
        sent.clear()
        all_ = known(*(f"Customer {i:03d}" for i in range(n)))
        parse_order.suggest("hello", parse_order.parse("hello", all_), all_)
        own = [k for k in sent if places.is_customer(k)]
        assert set(LOCATIONS) <= set(sent) and len(sent) == min(MAX_ITEMS, len(LOCATIONS) + n)
        assert own == [f"C-{i}" for i in range(n)][n - len(own):]


def test_the_order_forms_offer_it():
    src = Path(__file__).resolve().parent.parent / "frontend/src"
    assert len(re.findall(r"<AddAddress ", (src / "pages/Orders.tsx").read_text(encoding="utf-8"))) == 3   # new, pasted, quote
    assert "'/api/places/remove'" in (src / "components/CustomerPlaces.tsx").read_text(encoding="utf-8")


def test_the_settings_do_not_carry_the_list(firm):
    _, c, tag = firm
    add(c)
    s = client(f"{tag}-logistics_admin").get("/api/settings").json()
    assert places.PLACES_KEY not in json.dumps(s)
