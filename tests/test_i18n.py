"""LV / RU / EN: one language per account, for every role, on every page and in Telegram."""
import pytest
from fastapi.testclient import TestClient

from backend import app as app_module, auth, telegram_bot
from backend.app import app
from backend.telegram_texts import EN, LV, RU

PW = {u["username"]: u["password"] for u in auth.DEMO_USERS}


def signed_in(username):
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": username, "password": PW[username]})
    assert r.status_code == 200, r.text
    return c, r.json()["user"]


@pytest.fixture(autouse=True)
def _no_languages():
    yield
    app_module.demo.store.set_setting(telegram_bot.LANGS_KEY, {})


# ---------------- the language of an account ----------------
@pytest.mark.parametrize("username", ["super", "admin", "employee", "driver"])
def test_every_role_keeps_its_language(username):
    c, user = signed_in(username)
    assert user["lang"] is None, "nobody chose one yet: the page decides"
    assert c.post("/api/auth/language", json={"lang": "lv"}).json() == {"ok": True, "lang": "lv"}
    assert c.get("/api/auth/me").json()["user"]["lang"] == "lv"
    assert signed_in(username)[1]["lang"] == "lv", "also on another device"
    for bad in ("de", "", "LV", "lv-LV"):
        assert c.post("/api/auth/language", json={"lang": bad}).status_code == 422
    assert c.get("/api/auth/me").json()["user"]["lang"] == "lv"


def test_languages_of_two_people_dont_mix():
    (a, _), (b, _) = signed_in("admin"), signed_in("employee")
    a.post("/api/auth/language", json={"lang": "ru"})
    b.post("/api/auth/language", json={"lang": "lv"})
    assert a.get("/api/auth/me").json()["user"]["lang"] == "ru" and b.get("/api/auth/me").json()["user"]["lang"] == "lv"


def test_a_guest_has_no_language_on_the_server():
    c = TestClient(app)
    assert c.post("/api/auth/guest").json()["user"]["lang"] is None
    assert c.post("/api/auth/language", json={"lang": "lv"}).status_code == 403
    assert TestClient(app).post("/api/auth/language", json={"lang": "lv"}).status_code == 401


def test_staff_keep_their_language_when_they_look_at_another_company():
    c, _ = signed_in("super")
    c.post("/api/auth/language", json={"lang": "ru"})
    other = c.post("/api/companies", json={"name": "Language Test", "mode": "live"}).json()["company"]["id"]
    assert c.post(f"/api/companies/{other}/view").status_code == 200
    assert c.get("/api/auth/me").json()["user"]["lang"] == "ru"
    c.post("/api/auth/language", json={"lang": "lv"})
    c.post("/api/companies/default/view")
    assert c.get("/api/auth/me").json()["user"]["lang"] == "lv"
    app_module.tenants._t.pop(other)


# ---------------- and in Telegram ----------------
@pytest.fixture
def bot(monkeypatch):
    t = app_module.demo
    b = telegram_bot.Bot(t.world, t.store, telegram_bot.FakeTransport(), users=t.store.company_user)
    monkeypatch.setattr(t, "bot", b)
    yield b
    for key in ("telegram_links", telegram_bot.CHATS_KEY):
        t.store.set_setting(key, {})


def start(bot, code, telegram_lang, update=[90_000]):
    update[0] += 1
    return bot.handle({"update_id": update[0], "message": {"message_id": 1, "chat": {"id": 901, "type": "private"},
                       "from": {"id": 901, "is_bot": False, "language_code": telegram_lang}, "text": f"/start {code}"}})


@pytest.mark.parametrize("account, page, telegram, expected", [
    ("ru", "lv", "en", RU),              # chosen on the account: always wins
    (None, "lv", "ru", LV),              # else the page the code came from
    (None, None, "ru", RU),              # else Telegram's
    (None, None, "de", EN),
])
def test_a_new_telegram_link_starts_in_the_right_language(bot, account, page, telegram, expected):
    c, user = signed_in("driver")
    if account:
        c.post("/api/auth/language", json={"lang": account})
    code = c.post("/api/driver/telegram/code", json={"lang": page}).json()["code"]
    assert expected["connected"].format(name=user["name"]) in start(bot, code, telegram)


def test_a_choice_on_the_page_changes_the_bot_and_the_other_way(bot):
    c, _ = signed_in("driver")
    start(bot, bot.make_code("driver", "lv"), "lv")
    c.post("/api/auth/language", json={"lang": "ru"})
    assert telegram_bot.account_lang(bot.store, "driver") == "ru"
    bot._set_lang("driver", "en")
    assert c.get("/api/auth/me").json()["user"]["lang"] == "en"
