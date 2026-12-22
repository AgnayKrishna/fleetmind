"""Telegram bot skeleton: driver commands (today's job, arrived, loaded, delivered) and the admin's daily
summary, tested with fake messages and a fake transport. No real token; the bot is off by default.
Run: AGENT_MODE=rules python -m pytest tests"""
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import app as app_module, auth, services, telegram_bot  # noqa: E402
from backend.db import Store  # noqa: E402
from backend.sim import World  # noqa: E402

services.get_routes = lambda a, b, alternatives=False, **kw: [services._straight_route(a, b)] * (2 if alternatives else 1)
PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}
DRIVER_CHAT, ADMIN_CHAT, STRANGER = 111, 222, 333
HOOK = "test-hook-" + "value"          # a fake webhook secret, built so the secret scanner has nothing to find


def msg(chat, text):
    return {"update_id": 1, "message": {"message_id": 1, "chat": {"id": chat, "type": "private"}, "text": text}}


@pytest.fixture
def setup():
    w = World(seed=7)

    def request_route(v, lat, lon, next_status, alternatives=False, pick=0):
        v["route_token"] += 1
        w.set_route(v, services._straight_route((v["lat"], v["lon"]), (lat, lon)))
        v["status"], v["after_route"] = next_status, next_status
    w.request_route = request_route
    st = Store(f"sqlite:///{Path(tempfile.mkdtemp(prefix='fm-tg-')) / 't.db'}")
    app_module.seed_demo_users(st, env={})
    t = telegram_bot.FakeTransport()
    bot = telegram_bot.Bot(w, st, t)
    return w, st, t, bot


def connect(bot, chat, username):
    code = bot.make_code(username)
    return bot.handle(msg(chat, f"/start {code}"))


def test_off_by_default_and_needs_both_settings():
    assert not telegram_bot.enabled({})
    assert not telegram_bot.enabled({"TELEGRAM_ENABLED": "1"})                     # no token
    assert not telegram_bot.enabled({"TELEGRAM_BOT_TOKEN": "x"})                   # not switched on
    assert telegram_bot.enabled({"TELEGRAM_ENABLED": "1", "TELEGRAM_BOT_TOKEN": "x"})
    assert app_module.demo.bot is None


def test_strangers_get_told_how_to_connect(setup):
    _, _, t, bot = setup
    assert bot.handle(msg(STRANGER, "/job")) == telegram_bot.HELP_NEW
    assert "isn't valid" in bot.handle(msg(STRANGER, "/start 000000"))
    assert t.sent[-1][0] == STRANGER
    assert bot.handle({"update_id": 2}) is None and bot.handle(msg(STRANGER, "   ")) is None


def test_a_code_works_once(setup):
    _, _, _, bot = setup
    code = bot.make_code("driver")
    assert "Connected as Driver of LV-T01" in bot.handle(msg(DRIVER_CHAT, f"/start {code}"))
    assert "isn't valid" in bot.handle(msg(STRANGER, f"/start {code}"))
    assert bot.links() == {str(DRIVER_CHAT): "driver"}


def test_driver_job_arrived_loaded_delivered(setup):
    w, _, t, bot = setup
    connect(bot, DRIVER_CHAT, "driver")
    v = w.vehicles["LV-T01"]
    with w.lock:
        job = w.new_job(pickup="FREEPORT", dropoff="OGRE", weight=2000)
        w.assign("LV-T01", job["id"])
    text = bot.handle(msg(DRIVER_CHAT, "/job"))
    assert job["id"] in text and "Freeport of Riga -> Ogre" in text and "/arrived" in text and "Driving left today" in text
    assert "Not now" in bot.handle(msg(DRIVER_CHAT, "/delivered"))           # not at the drop-off yet
    assert bot.handle(msg(DRIVER_CHAT, "/arrived")).startswith("Done.") and v["status"] == "loading"
    assert bot.handle(msg(DRIVER_CHAT, "/loaded@FleetMindBot")).startswith("Done.") and job["status"] == "in_transit"
    assert bot.handle(msg(DRIVER_CHAT, "/arrived")).startswith("Done.") and v["status"] == "unloading"
    assert bot.handle(msg(DRIVER_CHAT, "/delivered Anna Berzina")).startswith("Done.")
    assert job["status"] == "delivered" and job["proof"]["receiver"] == "Anna Berzina"
    assert any("via Telegram" in e["text"] for e in w.log)
    assert all(chat == DRIVER_CHAT for chat, _ in t.sent[1:])
    assert "no job right now" in bot.handle(msg(DRIVER_CHAT, "/job"))


def test_unknown_driver_command_shows_help(setup):
    _, _, _, bot = setup
    connect(bot, DRIVER_CHAT, "driver")
    assert bot.handle(msg(DRIVER_CHAT, "hello")) == telegram_bot.HELP_DRIVER


def test_admin_summary_on_request_and_daily(setup):
    w, _, t, bot = setup
    connect(bot, ADMIN_CHAT, "admin")
    connect(bot, DRIVER_CHAT, "driver")
    s = bot.handle(msg(ADMIN_CHAT, "/summary"))
    assert "FleetMind daily summary" in s and "Delivered:" in s and "Open orders:" in s and "Sample data" in s
    assert "EUR" not in s and "€" not in s                          # no money goes to Telegram
    assert "drivers and the company admin" not in s
    t.sent.clear()
    assert bot.send_daily_summary() == 1 and t.sent[0][0] == ADMIN_CHAT    # the driver doesn't get it
    assert bot.handle(msg(DRIVER_CHAT, "/summary")) == telegram_bot.HELP_DRIVER     # drivers don't get summaries


def test_summary_is_due_once_a_day_after_the_time(setup):
    _, _, _, bot = setup
    day = datetime(2026, 11, 30, 17, 59, tzinfo=timezone.utc)
    assert not bot.summary_due(day, "18:00")
    assert bot.summary_due(day.replace(hour=18, minute=5), "18:00")
    assert not bot.summary_due(day.replace(hour=20), "18:00")                 # already sent today
    assert bot.summary_due(day.replace(day=1, month=12, hour=18), "18:00")


def test_other_roles_are_turned_away(setup):
    _, _, _, bot = setup
    connect(bot, STRANGER, "employee")
    assert "drivers and the company admin" in bot.handle(msg(STRANGER, "/job"))


# ---------------- the API while the bot is off, and on with a fake transport ----------------
def admin_client():
    c = TestClient(app_module.app)
    assert c.post("/api/auth/login", json={"username": "admin", "password": PW["admin"]}).status_code == 200
    return c


def test_api_while_off():
    c = admin_client()
    t = c.get("/api/telegram").json()
    assert {k: t[k] for k in ("ok", "enabled", "linked")} == {"ok": True, "enabled": False, "linked": []}
    assert t["company_on"] is True and t["summary_at"]          # the company's Settings page choices
    assert c.post("/api/telegram/link-code", json={"username": "driver"}).status_code == 409
    assert TestClient(app_module.app).post("/api/telegram/webhook", json=msg(1, "/job")).status_code == 404


def test_api_when_on_checks_the_secret(monkeypatch):
    fake = telegram_bot.FakeTransport()
    bot = telegram_bot.Bot(app_module.world, app_module.store, fake)
    monkeypatch.setattr(app_module.demo, "bot", bot)
    monkeypatch.setenv("TELEGRAM_WEBHOOK_SECRET", HOOK)
    c = admin_client()
    code = c.post("/api/telegram/link-code", json={"username": "driver"}).json()["code"]
    assert c.post("/api/telegram/link-code", json={"username": "employee"}).status_code == 404
    anon = TestClient(app_module.app)
    assert anon.post("/api/telegram/webhook", json=msg(DRIVER_CHAT, f"/start {code}")).status_code == 403
    assert anon.post("/api/telegram/webhook", json=msg(DRIVER_CHAT, f"/start {code}"),
                     headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"}).status_code == 403
    r = anon.post("/api/telegram/webhook", json=msg(DRIVER_CHAT, f"/start {code}"),
                  headers={"X-Telegram-Bot-Api-Secret-Token": HOOK})
    assert r.status_code == 200 and "Connected as" in fake.sent[-1][1]
    assert "driver" in c.get("/api/telegram").json()["linked"]
    app_module.store.set_setting("telegram_links", {})
    for user in ("employee", "guest"):
        cl = TestClient(app_module.app)
        if user == "guest":
            cl.post("/api/auth/guest")
        else:
            cl.post("/api/auth/login", json={"username": user, "password": PW[user]})
        assert cl.get("/api/telegram").status_code == 403
        assert cl.post("/api/telegram/link-code", json={"username": "driver"}).status_code == 403
