"""Company settings page (company admin only): company details, pricing rates, Ask me first, Telegram on/off and the
daily summary time, users and roles. Permission tests for every role. Run: AGENT_MODE=rules python -m pytest tests"""
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import app as app_module, auth, telegram_bot  # noqa: E402
from backend.app import app, store, world  # noqa: E402

PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}
KEYS = ("company_address", "company_reg_no", "company_vat_no", "telegram_on", "telegram_summary_at", "company_name")


def client_for(username):
    c = TestClient(app)
    if username == "guest":
        assert c.post("/api/auth/guest").status_code == 200
    else:
        assert c.post("/api/auth/login", json={"username": username, "password": PW[username]}).status_code == 200
    return c


@pytest.fixture(autouse=True)
def restore():
    before = app_module.company_settings()
    ask = set(world.ask_first_kinds)
    yield
    for k in KEYS + ("approval_limit_eur",):
        store.set_setting(k, before[k])
    app_module.set_ask_first(ask, "test")


DETAILS = {"company_name": "Test Freight SIA", "company_address": "Brivibas iela 1, Riga, LV-1010",
           "company_reg_no": "40003 012345", "company_vat_no": "lv 40003012345"}


def test_admin_saves_company_details_cleaned():
    r = client_for("admin").post("/api/settings", json=DETAILS)
    assert r.status_code == 200
    s = r.json()["settings"]
    assert s["company_name"] == "Test Freight SIA" and s["company_address"] == "Brivibas iela 1, Riga, LV-1010"
    assert s["company_reg_no"] == "40003012345" and s["company_vat_no"] == "LV40003012345"
    assert client_for("admin").get("/api/state").json()["company"]["name"] == "Test Freight SIA"


@pytest.mark.parametrize("body,needle", [
    ({"company_vat_no": "LV123"}, "Latvian VAT"),
    ({"company_vat_no": "12345"}, "VAT number"),
    ({"company_reg_no": "!!"}, "registration number"),
    ({"company_address": "x" * 201}, "address"),
    ({"telegram_summary_at": "25:00"}, "HH:MM"),
    ({"approval_limit_eur": -1}, "approval limit"),
    ({"pricing_margin_pct": 95}, ""),
])
def test_bad_values_are_refused_and_nothing_is_saved(body, needle):
    admin = client_for("admin")
    before = admin.get("/api/settings").json()["settings"]
    r = admin.post("/api/settings", json=body | {"company_address": body.get("company_address", "Should not save")})
    assert r.status_code == 422 and needle in r.json()["error"]
    assert admin.get("/api/settings").json()["settings"]["company_address"] == before["company_address"]


def test_empty_text_clears_a_detail():
    admin = client_for("admin")
    admin.post("/api/settings", json=DETAILS)
    s = admin.post("/api/settings", json={"company_vat_no": "", "company_reg_no": " "}).json()["settings"]
    assert s["company_vat_no"] == "" and s["company_reg_no"] == "" and s["company_name"] == "Test Freight SIA"


def test_telegram_switch_and_summary_time():
    admin = client_for("admin")
    s = admin.post("/api/settings", json={"telegram_on": False, "telegram_summary_at": "7:30"}).json()["settings"]
    assert s["telegram_on"] is False and s["telegram_summary_at"] == "07:30"
    t = admin.get("/api/telegram").json()
    assert t["company_on"] is False and t["summary_at"] == "07:30"


def test_the_bot_follows_the_company_settings():
    bot = telegram_bot.Bot(world, store, telegram_bot.FakeTransport(), users=lambda u: None)
    store.set_setting("telegram_on", False)
    store.set_setting("telegram_summary_at", "07:30")
    assert bot.handle({"message": {"chat": {"id": 5}, "text": "/start"}}) == telegram_bot.OFF_TEXT
    assert bot.send_daily_summary() == 0
    store.set_setting("telegram_on", True)
    assert bot.handle({"message": {"chat": {"id": 5}, "text": "/start"}}) == telegram_bot.HELP_NEW
    early = datetime(2026, 12, 2, 7, 0, tzinfo=timezone.utc)
    late = datetime(2026, 12, 2, 7, 31, tzinfo=timezone.utc)
    assert not bot.summary_due(now=early) and bot.summary_due(now=late) and not bot.summary_due(now=late)


def test_ask_me_first_from_the_settings_page():
    admin = client_for("admin")
    s = admin.post("/api/settings", json={"ask_first": ["reroute"]}).json()["settings"]
    assert s["ask_first"] == ["reroute"] and world.ask_first_kinds == {"reroute"}


def test_users_and_roles_list():
    users = client_for("admin").get("/api/users").json()["users"]
    roles = {u["username"]: u["role"] for u in users}
    assert roles["admin"] == "logistics_admin" and roles["employee"] == "employee" and roles["driver"] == "driver"
    assert all("password" not in str(k) for u in users for k in u)
    emp = next(u for u in users if u["username"] == "employee")
    assert isinstance(emp["trucks"], list)


@pytest.mark.parametrize("user", ["employee", "guest", "super", "driver"])
def test_only_the_company_admin_changes_settings(user):
    c = client_for(user)
    for body in (DETAILS, {"telegram_on": False}, {"ask_first": ["reroute"]}, {"pricing_margin_pct": 30},
                 {"approval_limit_eur": 5000}):
        assert c.post("/api/settings", json=body).status_code == 403, (user, body)
    assert app_module.company_settings()["company_name"] != "Test Freight SIA"


@pytest.mark.parametrize("user,code", [("employee", 403), ("driver", 403), ("guest", 403), ("super", 200)])
def test_who_reads_the_users_list(user, code):
    assert client_for(user).get("/api/users").status_code == code


def test_support_and_guest_read_settings_without_pricing():
    for user in ("super", "guest"):
        s = client_for(user).get("/api/settings").json()["settings"]
        assert all(v is None for k, v in s.items() if k.startswith("pricing_")), user
    assert client_for("employee").get("/api/settings").status_code == 403
    assert client_for("driver").get("/api/settings").status_code == 403


def test_settings_page_in_bundle_for_the_admin_only():
    from tests.test_frontend import bundle
    _, js = bundle()
    for needle in ("Company settings", "Registration number", "VAT number", "Daily summary at (UTC)", "Users and roles",
                   "Ask me first"):
        assert needle in js, needle
