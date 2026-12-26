"""Companies are separate: for every route, a user of company A can't read or change anything of company B, also when
they guess B's ids. Both companies have an order J101 and a truck LV-T01, so ids alone prove nothing: everything of B
carries the marker BSECRET, which must never show up in an answer to A, and B must be unchanged after every call."""
import ast
import base64
import json
import re
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend import app as app_module, auth, db, photos, places, telegram_bot
from backend.app import app, tenants

MARK = "BSECRET"
JPEG = b"\xff\xd8\xff\xe0" + b"x" * 60
ROLES = ("logistics_admin", "employee", "driver")
PASSWORD = "separate-" + "pass-1"


def make_company(tag, mark):
    t = tenants.create(f"{mark} carrier {tag}", "simulation")
    w = t.world
    with w.lock:
        w.paused = True
    t.store.seed_users([{"username": f"{tag}-{r}", "name": f"{mark} {r} {tag}", "role": r, "password": PASSWORD,
                         "vehicle_id": "LV-T01" if r == "driver" else None} for r in ROLES], auth.hash_password)
    t.store.set_trucks(f"{tag}-employee", ["LV-T01", "LV-T02"])
    t.store.set_setting("company_address", f"{mark} street 1")
    t.store.set_setting("company_reg_no", "40003012345")
    t.store.set_setting("company_vat_no", "LV40003012345")
    with w.lock:
        w.locations[f"{mark}_YARD"] = (f"{mark} yard", 56.9, 24.1)
        for v in w.vehicles.values():
            v["driver"] = f"{mark} driver"
        w.add_vehicle(f"{mark}-1", "van_diesel", "RIGA_DEPOT", driver=f"{mark} driver")
        open_job, done = w.new_job(), w.new_job()
        for j in w.jobs.values():
            j["customer"], j["cargo"] = f"{mark} customer", f"{mark} cargo"
        done["status"], done["delivered_at"], done["vehicle"] = "delivered", w.sim, "LV-T01"
        pid = photos.save(t.id, done["id"], JPEG, "jpg")
        done["photos"] = [{"id": pid, "kind": "jpg", "bytes": len(JPEG), "at": "x", "by": f"{mark} driver"}]
        w.approvals["A1"] = {"id": "A1", "event": "breakdown", "title": f"{mark} approval", "summary": mark,
                             "options": [{"id": "x", "label": mark}], "recommended": "x", "state": "pending",
                             "created": "Day 1 06:00", "notes": {}, "apply": lambda o: w.add_log("x", "applied"),
                             "fallback": None, "cost_eur": 1}
        aid = w.record_action("Dispatch Agent", f"{mark} action", ["LV-T01"], undo=lambda w: "undone", kind="assign",
                              redo=lambda w: (True, "redone"))
        w.send_message("LV-T01", f"{mark} message")
    t.store.add_memory("assign", "Dispatch Agent", f"{mark} action", f"{mark} reason")
    w.service_plans[f"plan-{tag}"] = {
        "id": f"plan-{tag}", "vehicle_id": "LV-T01", "name": f"{mark} oil", "every_km": 30000, "every_months": None,
        "due_date": None, "last_km": 1000, "last_date": "2026-06-01", "warn_km": None, "warn_days": None,
        "updated_by": f"{mark} person", "updated_at": "2026-06-01T10:00:00"}
    t.store.sync(w)
    t.store.save_import(f"imp-{tag}", "fuel", f"{mark}.csv", [{
        "key": f"key-{tag}", "vehicle": "LV-T01", "date": date.today().isoformat(), "time": None, "category": "fuel",
        "product": f"{mark} diesel", "quantity": 50.0, "unit": "l", "amount": 80.0, "currency": "EUR", "vat": None,
        "vat_rate": None, "refund": False, "station": f"{mark} station", "card_last4": "1234", "receipt": f"{mark} 1",
        "odometer_km": 5000}], [{"key": f"key-{tag}", "vehicle": "LV-T01", "date": date.today().isoformat(), "time": None,
                                 "km": 5000}], 0, 0, True, by=f"{mark} person")
    inv, _ = t.store.create_invoice(done["id"], t.id, lambda seq: {
        "number": f"FM-2026-{seq:04d}", "seq": seq, "order_id": done["id"], "issued": "2026-12-22", "due": "2027-01-05",
        "seller": {"name": mark, "address": mark, "reg_no": "1", "vat_no": "1"}, "buyer": {"name": f"{mark} customer"},
        "lines": [{"description": mark, "quantity": 1, "unit_price": 1.0, "net": 1.0}], "net": 1.0, "vat_rate": 0.21,
        "vat": 0.21, "total": 1.21, "currency": "EUR"})
    place = {"key": "C-SHARED", "name": f"{mark} customer address", "lat": 56.8, "lon": 24.6}       # the same key in both
    t.store.set_setting(places.PLACES_KEY, [place])
    places.apply(w, [place])
    t.bot = telegram_bot.Bot(w, t.store, telegram_bot.FakeTransport(), users=t.store.company_user)
    return t, {"open": open_job["id"], "done": done["id"], "photo": pid, "action": aid, "invoice": inv["number"],
               "plan": f"plan-{tag}", "import": f"imp-{tag}"}


@pytest.fixture(scope="module")
def two():
    a, ids_a = make_company("a", "AOWN")
    b, ids_b = make_company("b", MARK)
    client("b-logistics_admin")                 # someone of B is signed in, and must stay signed in
    yield a, b, ids_a, ids_b
    for t in (a, b):
        tenants._t.pop(t.id)


def client(username, password=PASSWORD):
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return c


def everything_of(t, but=None):
    """All of a company, in memory and in the database, as one string. Saved first, so the 2 s sync can't make a
    difference; its sign of life (saved_at) isn't data. but: a table to leave out."""
    w = t.world
    t.store.sync(w)
    with w.lock:
        live = {"vehicles": w.vehicles, "jobs": w.jobs, "approvals": {k: a["state"] for k, a in w.approvals.items()},
                "actions": {k: a["state"] for k, a in w.actions.items()}, "messages": list(w.messages), "kpi": w.kpi,
                "log": list(w.log), "places": w.locations, "depots": w.depots, "ask": sorted(w.ask_first_kinds),
                "plans": w.service_plans, "speed": w.speed, "paused": w.paused, "zones": w.zones, "storm": w.storm}
        out = json.dumps(live, default=str, sort_keys=True)
    with Session(t.store.engine) as s:
        for table in db.Base.metadata.sorted_tables:
            if "company" in table.columns and table.name != but:
                cols = [c for c in table.c if c.name != "saved_at"]
                rows = [str(tuple(r)) for r in s.execute(select(*cols).where(table.c.company == t.id))]
                out += table.name + "\n".join(sorted(rows))
    return out


def csv_b64(text):
    return base64.b64encode(text.encode()).decode()


def calls(b, ids):
    """(route template, method, path with B's ids, body). Every /api route must be here."""
    order = {"pickup": f"{MARK}_YARD", "dropoff": "OGRE", "weight": 500}
    depot = {"kind": "depots", "filename": "d.csv", "content_b64": csv_b64("name,lat,lon\nNew yard,56.9,24.2\n")}
    photo = {"content_b64": base64.b64encode(JPEG).decode(), "job_id": ids["done"]}
    km = {"kind": "mileage", "filename": "km.csv", "content_b64": csv_b64("vehicle,date,odometer_km\nLV-T01,2026-12-01,900\n")}
    return [
        ("GET /api/fuel?import_id=" + ids["import"], None), ("GET /api/fuel?vehicle=LV-T01", None),
        ("GET /api/fuel/imports", None), ("GET /api/service", None),
        ("POST /api/fuel/preview", km), ("POST /api/fuel/import", km),
        ("POST /api/fuel/imports/{iid}/undo", {}, {"iid": ids["import"]}),
        ("POST /api/service/{vid}", {"id": ids["plan"], "name": "Mine", "every_km": 5000, "last_km": 1}, {"vid": "LV-T01"}),
        ("POST /api/service/{vid}", {"name": "Mine", "every_km": 5000, "last_km": 1}, {"vid": f"{MARK}-1"}),
        ("POST /api/service/{vid}/{pid}/done", {"km": 9000}, {"vid": "LV-T01", "pid": ids["plan"]}),
        ("POST /api/service/{vid}/{pid}/remove", {}, {"vid": "LV-T01", "pid": ids["plan"]}),
        ("POST /api/vehicles/{vid}/back-in-use", {}, {"vid": f"{MARK}-1"}),
        ("GET /api/status", None), ("GET /api/status/mine", None),
        ("GET /api/ai/usage", None), ("GET /api/ai/today", None),
        ("GET /api/privacy", None), ("GET /api/privacy/export", None),      # what is inside the ZIPs: test_privacy.py
        ("GET /api/privacy/drivers/{username}", None, {"username": "b-driver"}),
        ("GET /api/privacy/drivers/{username}/export", None, {"username": "b-driver"}),
        ("POST /api/privacy/drivers/{username}/delete", {"confirm": f"{MARK} driver b"}, {"username": "b-driver"}),
        ("POST /api/companies/{cid}/disable", {}, {"cid": b.id}), ("POST /api/companies/{cid}/enable", {}, {"cid": b.id}),
        ("POST /api/companies/{cid}/delete", {"confirm": f"{MARK} carrier b"}, {"cid": b.id}),
        ("GET /api/audit", None), ("GET /api/audit?person=b-employee", None), ("GET /api/audit?company=" + b.id, None),
        ("GET /api/audit.csv", None), ("GET /api/audit.csv?company=" + b.id, None),
        ("GET /api/health", None), ("GET /api/auth/demo-accounts", None), ("GET /api/auth/me", None),
        ("GET /api/state", None), ("GET /api/actions", None), ("GET /api/orders/board", None), ("GET /api/memory", None),
        ("GET /api/autonomy", None), ("GET /api/settings", None), ("GET /api/users", None), ("GET /api/setup", None),
        ("GET /api/gtm", None), ("GET /api/telegram", None), ("GET /api/driver/me", None), ("GET /api/companies", None),
        ("GET /api/invoices", None), ("GET /api/report/savings", None), ("GET /api/report/savings.csv", None),
        ("GET /api/report/savings/weeks", None),
        ("GET /api/history/{what}", None, {"what": "orders"}), ("GET /api/history/{what}", None, {"what": "approvals"}),
        ("GET /api/history/{what}", None, {"what": "decisions"}),
        ("GET /api/orders/{jid}/photos/{pid}", None, {"jid": ids["done"], "pid": ids["photo"]}),
        ("GET /api/invoices/{number}", None, {"number": ids["invoice"]}),
        ("GET /api/invoices/{number}.html", None, {"number": ids["invoice"]}),
        ("GET /api/invoices/{number}.pdf", None, {"number": ids["invoice"]}),
        ("GET /api/whatif?kind=breakdown&vehicle=" + f"{MARK}-1", None),
        ("GET /api/quote?weight=500&dropoff=OGRE&pickup=" + f"{MARK}_YARD", None),
        ("GET /api/map/tile/{layer}/{z}/{x}/{y}.png", None, {"layer": "basic", "z": 1, "x": 0, "y": 0}),
        ("POST /api/auth/login", {"username": "b-logistics_admin", "password": "guess"}),
        ("POST /api/driver/action", {"action": "arrived"}), ("POST /api/driver/problem", {"note": "x"}),
        ("POST /api/driver/photo", photo),
        ("POST /api/actions/{aid}/undo", {"reason": "x"}, {"aid": ids["action"]}),
        ("POST /api/actions/{aid}/redo", {}, {"aid": ids["action"]}),
        ("POST /api/approvals/{aid}", {"approve": True}, {"aid": "A1"}),
        ("POST /api/orders", order), ("POST /api/orders/parse", {"text": f"500 kg from {MARK} yard to Ogre"}),
        ("POST /api/orders/{jid}/assign", {"vehicle_id": f"{MARK}-1"}, {"jid": ids["open"]}),
        ("POST /api/vehicles/{vid}/message", {"text": "hi"}, {"vid": f"{MARK}-1"}),
        ("POST /api/vehicles/{vid}/energy_stop", {}, {"vid": f"{MARK}-1"}),
        ("POST /api/invoices", {"order_id": ids["done"]}), ("POST /api/settings", {"company_name": "Changed by A"}),
        ("POST /api/setup/preview", depot), ("POST /api/setup/import", depot),
        ("POST /api/setup/add", {"kind": "vehicles", "values": {"id": "NEW-1", "type": "van_diesel", "home_depot": f"{MARK}_YARD"}}),
        ("POST /api/setup/remove", {"kind": "vehicles", "id": f"{MARK}-1"}), ("POST /api/setup/skip", {"step": "users"}),
        ("POST /api/places", {"name": "Quay 5", "lat": 56.9, "lon": 24.1}), ("POST /api/places/remove", {"key": "C-SHARED"}),
        ("POST /api/setup/finish", None), ("POST /api/setup/undo-replace", None),
        ("POST /api/users/{username}/trucks", {"vehicle_ids": ["LV-T03"]}, {"username": "b-employee"}),
        ("POST /api/users", {"username": "b-employee", "name": "Taken over", "role": "employee"}),
        ("POST /api/users/{username}", {"name": "Changed by A", "role": "logistics_admin"}, {"username": "b-employee"}),
        ("POST /api/users/{username}/disable", None, {"username": "b-driver"}),
        ("POST /api/users/{username}/enable", None, {"username": "b-driver"}),
        ("POST /api/users/{username}/reset-password", None, {"username": "b-logistics_admin"}),
        ("POST /api/companies/{cid}/admin", {"username": "b-logistics_admin"}, {"cid": b.id}),
        ("POST /api/auth/password", {"current_password": "guess", "new_password": "a-longer-one"}),
        ("POST /api/auth/language", {"lang": "ru", "username": "b-driver"}),
        ("POST /api/telegram/disconnect", {"username": "b-driver"}), ("GET /api/driver/telegram", None),
        ("POST /api/driver/telegram/code", {"lang": "lv", "username": "b-driver"}),
        ("POST /api/driver/telegram/disconnect", {"username": "b-driver"}),
        ("POST /api/telegram/link-code", {"username": "b-driver"}), ("POST /api/telegram/webhook", {}),
        ("POST /api/demo/sample", {}), ("POST /api/demo/sample/remove", {}), ("POST /api/event", {"type": "weather"}),
        ("POST /api/chat", {"message": f"{MARK}-1"}), ("POST /api/control", {"action": "speed", "value": 5}),
        ("POST /api/companies", {"name": "Mine now"}), ("POST /api/companies/{cid}/view", {}, {"cid": b.id}),
        ("POST /api/gtm/open", {"ref": "x"}), ("POST /api/gtm/{lead_id}/status", {"status": "sent"}, {"lead_id": "x"}),
        # live companies' trackers are in test_tracking.py; these two are simulations
        ("GET /api/trackers", None), ("GET /api/trackers/mapon/units", None), ("POST /api/trackers/mapon", {"key": "guess"}),
        ("POST /api/trackers/mapon/units", {"units": {"1": f"{MARK}-1"}}), ("POST /api/trackers/mapon/disconnect", {}),
        ("POST /api/trackers/teltonika", {"imei": "356307042441013", "vehicle_id": f"{MARK}-1"}),
        ("POST /api/trackers/teltonika/{imei}/remove", {}, {"imei": "356307042441013"}), ("POST /api/trackers/gateway", {}),
        ("POST /api/auth/guest", None), ("POST /api/auth/logout", None),
        ("POST /api/auth/logout-all", None),
    ]


def test_every_route_is_covered(two):
    covered = {c[0].split("?")[0] for c in calls(two[1], two[3])}
    have = {f"{m} {r.path}" for r in app.routes if getattr(r, "path", "").startswith("/api/")
            for m in r.methods - {"HEAD", "OPTIONS"}}
    assert have - covered == set(), "add these routes to calls() so their separation is tested"


@pytest.mark.parametrize("role", ROLES + ("guest",))
def test_no_route_reads_or_changes_the_other_company(two, role):
    a, b, _, ids_b = two
    before, me = everything_of(b), "guest" if role == "guest" else f"a-{role}"
    calm, entries = everything_of(b, but="audit_log"), b.store.audit(b.id, limit=10 ** 6)
    assert MARK in before
    c = None
    for call in calls(b, ids_b):
        method, path = call[0].split(" ", 1)
        path = path.format(**(call[2] if len(call) > 2 else {}))
        if c is None or c.get("/api/auth/me").json().get("user", {}).get("username") != me:     # signed out by a call
            c = client(f"a-{role}") if role != "guest" else TestClient(app)
            if role == "guest":
                c.post("/api/auth/guest")
        r = c.request(method, path, json=call[1])
        sent = json.dumps(call[1] or {}) + path
        body = r.content.decode("utf-8", "replace")
        if MARK in sent:                      # an answer may repeat what A typed ("unknown vehicle BSECRET-1"), no more
            for own in {x for x in re.findall(r"BSECRET[\w-]*", sent)} | {f"{MARK} yard"}:
                body = body.replace(own, "")
        assert MARK not in body, f"{role} {method} {path}: {r.text[:300]}"
        if path == "/api/auth/login":         # B must see that somebody tried its account, and nothing else may change
            new, *old = b.store.audit(b.id, limit=10 ** 6)
            assert (new["action"], new["username"], new["details"]) == ("login.failed", "b-logistics_admin", "wrong password")
            assert old == entries and everything_of(b, but="audit_log") == calm
            before, entries = everything_of(b), [new] + old
            continue
        assert everything_of(b) == before, f"{role} {method} {path} changed company B"


def test_the_same_ids_open_your_own_things(two):
    """The guessed ids exist in A as well, and A then gets its own, not B's."""
    a, b, ids_a, ids_b = two
    c = client("a-logistics_admin")
    assert ids_a["done"] == ids_b["done"] and ids_a["invoice"] == ids_b["invoice"]
    assert "AOWN" in c.get(f"/api/invoices/{ids_a['invoice']}.html").text
    assert c.get(f"/api/orders/{ids_a['done']}/photos/{ids_a['photo']}").status_code == 200
    assert c.get(f"/api/orders/{ids_a['done']}/photos/{ids_b['photo']}").status_code == 404
    assert {u["username"] for u in c.get("/api/users").json()["users"]} == {f"a-{r}" for r in ROLES}
    assert all(v["driver"].startswith("AOWN") for v in c.get("/api/state").json()["vehicles"])


def test_support_can_look_at_one_company_at_a_time_but_not_change_it(two):
    a, b, _, ids_b = two
    c = client("super", "fleetmind-super")
    assert {x["id"] for x in c.get("/api/companies").json()["companies"]} >= {a.id, b.id, "default"}
    assert c.post(f"/api/companies/{b.id}/view").json()["viewing"] == b.id
    before = everything_of(b)
    assert MARK in c.get("/api/state").text and "AOWN" not in c.get("/api/state").text
    assert "price_eur" not in c.get("/api/state").text
    for path, body in ((f"/api/orders/{ids_b['open']}/assign", {}), ("/api/settings", {"company_name": "x"}),
                       ("/api/approvals/A1", {}), ("/api/orders", {"pickup": "OGRE", "dropoff": "CESIS", "weight": 5})):
        assert c.post(path, json=body).status_code == 403
    assert everything_of(b) == before
    assert c.post("/api/companies/nope/view").status_code == 404


def test_telegram_chats_stay_with_their_company(two):
    a, b, _, _ = two
    bots = {a.id: a.bot, b.id: b.bot}

    def say(chat, text):
        return telegram_bot.route(bots, {"message": {"chat": {"id": chat}, "text": text}})

    assert say(901, "/job") == telegram_bot.HELP_NEW and "isn't valid" in say(901, "/start 000000")
    assert "AOWN" in say(901, "/start " + a.bot.make_code("a-driver"))
    assert MARK in say(902, "/start " + b.bot.make_code("b-driver"))
    assert MARK not in say(901, "/job") and "AOWN" not in say(902, "/job")
    say(901, "/start " + b.bot.make_code("b-driver"))              # the phone moves to the other company
    assert "901" not in a.bot.links() and "901" in b.bot.links()
    code, c = b.bot.make_code("b-driver"), client("a-driver")      # the same vehicle id, but only their own link
    for path in ("code", "disconnect"):
        assert c.post(f"/api/driver/telegram/{path}", json={"username": "b-driver"}).status_code == 200
    assert "901" in b.bot.links() and b.bot.has_code(code)


def test_a_live_company_starts_empty_and_makes_nothing_up():
    c = client("super", "fleetmind-super")
    cid = c.post("/api/companies", json={"name": "SIA Ātrais Ceļš"}).json()["company"]["id"]
    try:
        assert cid.startswith("sia-atrais-cels")
        w = tenants.get(cid).world
        assert not w.vehicles and not w.jobs and w.mode == "live"
        for _ in range(100):
            w.tick(5)
        assert not w.jobs and w.kpi["km"] == 0
        assert not tenants.get(cid).team.trigger("breakdown")["ok"]
        c.post(f"/api/companies/{cid}/view")
        s = c.get("/api/state").json()
        assert s["company"] == {"id": cid, "name": "SIA Ātrais Ceļš", "mode": "live"}
        assert c.post("/api/companies", json={"name": "x"}).status_code == 422
        assert c.post("/api/companies", json={"name": "Good name", "mode": "both"}).status_code == 422
    finally:
        tenants._t.pop(cid)


def test_no_endpoint_uses_a_global_world_or_store():
    """app.py keeps world / store / team for the tests; an endpoint that used them would mix companies."""
    tree = ast.parse(Path(app_module.__file__).read_text(encoding="utf-8"))
    for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        local = {a.arg for a in fn.args.args} | {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        used = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)} - local
        assert not used & {"world", "store", "team"}, fn.name
        if fn.name not in ("login", "companies", "company_create"):          # sign-in and the list of companies
            assert "demo" not in used, fn.name


def test_every_table_belongs_to_a_company():
    without = {t.name for t in db.Base.metadata.sorted_tables if "company" not in t.columns}
    assert without == {"companies", "gtm_leads"}
