"""LV / RU / EN: one language per account, for every role, on every page and in Telegram."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import app as app_module, auth, fuel_import, report, sealed, setup_import, telegram_bot
from backend.app import app
from backend.sim import World
from backend.telegram_texts import EN, LV, RU
from backend.words import count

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


# ---------------- the texts (i18n_check.mts reads them in Node) ----------------
FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
I18N = FRONTEND / "src" / "i18n"
PARTS = re.compile(r"\{(\w+)(?::[tnw])?\}")
# what English left in a screen looks like, one of each kind: the check must find all of them
EXAMPLE = """
const TITLES = ['Orders of today']
export function X({ n, ok }: { n: number; ok: boolean }) {
  toast.error('Not saved')
  return <div aria-label="Close" className="flex flex-col">Hello<b title={ok ? 'Ready' : t.a.b}>{n} orders</b>{ok && 'late'}
    <input placeholder={`Find ${n}`} /><i>{t.common.km} km · {ok ? `${n} left` : null}</i></div>
}"""
SAY = [
    "Assigned J1005 (8,000 kg) to LV-T03 (diesel truck, 12 km away, ETA 14:05).",
    "Low risk, applied automatically: LV-T01 is no longer free, sending LV-T02 instead. LV-T02 has the best score: 5 km away, on time.",
    "Oil change: overdue by 1 200 km; 20 days left (due on 31.12.2026)",
    "Day 2 14:05", "24 Dec 14:05", "24 Nov – 30 Nov",
    "Alex Logistics messaged the driver of LV-T01: \"Stop. Break now: 45 min.\"",
    "New freight order J1 is late. J. Ozols assigned J1005 to LV-T03 (12 km away, ETA 14:05).",
    # the activity log and the AI costs
    "role: driver; vehicle: LV-T02", "Dispatch Agent: Assigned J1005 to LV-T03 (approved).", "8000 kg, Riga -> Ventspils",
    "3 new, 0 updated, replaces the sample fleet", "the answer had an unusable cargo",
    "deleted driver #01234567",
    "Jan Mar", "Something the list doesn't know. Not even this.",
]

WEEK = {"week": "2026-W49", "label": "30 Nov – 6 Dec", "from": "2026-11-30", "to": "2026-12-06"}
ERRORS = {"rows": [1], "errors": [], "warnings": [1]}
MADE = [       # made by the server's own code, so that a changed sentence there is noticed here
    next(f["basis"] for f in report.build(WEEK, [], {"assign": {"auto": 2}}, World.ACTION_KINDS, "X")["figures"] if f["id"] == "auto_decisions"),
    "Send ZK-1002 (Diesel truck). ZK-1002 is closest that fits 5,000 kg with enough driver hours and range.",
    sealed.ASK,
    f"Approved by {auth.signature({'name': 'Eva', 'username': 'eva', 'role': 'employee'})}: Order J1 -> Skip",
    fuel_import._finish({"kind": "fuel", "rows": [1], "other": [], "errors": [], "warnings": [], "duplicates": []})["summary"],
    setup_import.summary_of("vehicles", ERRORS) + f"; replaces the {count(30, 'sample vehicle')}",
    count(1, "row"), count(2, "fuel row"),
]


@pytest.fixture(scope="module")
def texts():
    if not shutil.which("node") or not (FRONTEND / "node_modules" / "vite").is_dir():
        pytest.skip("needs Node and the frontend's packages")
    r = subprocess.run(["node", "--experimental-strip-types", str(Path(__file__).with_name("i18n_check.mts")), str(FRONTEND)],
                       input=json.dumps({"example": EXAMPLE, "say": SAY + MADE}), capture_output=True, text=True, encoding="utf-8", timeout=120,
                       env=os.environ | {"TZ": "America/New_York"})           # a computer that isn't set to Riga time
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_no_english_is_left_in_a_screen(texts):
    assert texts["screens"] > 40
    assert not texts["left"], "put these in src/i18n (how: src/i18n/index.ts):\n" + "\n".join(texts["left"])


def test_the_check_finds_every_kind_of_english(texts):
    found = {x.split(": ", 1)[1] for x in texts["caught"]}
    assert found == {"Orders of today", "Not saved", "Close", "Hello", "Ready", "orders", "late", "Find", "left"}


def test_latvian_and_russian_have_every_key(texts):
    keys = {lang: set(k) for lang, k in texts["keys"].items()}
    assert len(keys["en"]) > 500
    assert keys["en"] == keys["lv"] == keys["ru"]
    assert texts["empty"] == {"lv": [], "ru": []}


def test_server_sentences_are_in_both_languages(texts):
    lv, ru = texts["server"]["lv"], texts["server"]["ru"]
    assert len(lv) > 600 and list(lv) == list(ru)
    for english in lv:
        for said in (lv[english], ru[english]):
            assert said and set(PARTS.findall(said)) <= set(PARTS.findall(english)), english
        assert not re.search("[а-яё]", lv[english], re.I), english


def test_both_languages_are_marked_for_a_native_speaker():
    for lang, title in (("lv", "Latvian"), ("ru", "Russian")):
        files = sorted((I18N / lang).glob("*.ts"))
        assert {f.name for f in files} == {f.name for f in (I18N / "en").glob("*.ts")} | {"server.ts"}
        for f in files:
            assert f.read_text(encoding="utf-8").startswith(f"// {title}: needs a native-speaker check"), f


def test_sentences_from_the_server_are_translated(texts):
    lv, ru = texts["said"]["lv"], texts["said"]["ru"]
    assert lv[0] == "J1005 (8,000 kg) piešķirts LV-T03 (dīzeļa kravas auto, 12 km attālumā, plkst. 14:05)."
    assert ru[0] == "J1005 (8,000 кг) назначен LV-T03 (дизельный грузовик, 12 км, прибытие 14:05)."
    assert lv[1] == ("Zems risks, izpildīts automātiski: LV-T01 vairs nav brīvs, tā vietā brauks LV-T02. "
                     "LV-T02 ir labākais variants: 5 km attālumā, laikā.")
    assert lv[2] == "Eļļas maiņa: nokavēts par 1 200 km; atlikušas 20 d. (jāveic 31.12.2026)"
    assert lv[3:6] == ["2. diena 14:05", "24. dec. 14:05", "24. nov. – 30. nov."]
    assert ru[3:6] == ["день 2, 14:05", "24 дек. 14:05", "24 нояб. – 30 нояб."]
    assert lv[6] == "Alex Logistics: ziņa vadītājam (LV-T01): “Stop. Break now: 45 min.”", "what a person wrote stays as it is"
    assert lv[7] == "New freight order J1 is late. J. Ozols: J1005 piešķirts LV-T03 (12 km attālumā, plkst. 14:05)."
    assert lv[8:13] == ["loma: vadītājs; auto: LV-T02", "Dispečeru aģents: J1005 piešķirts LV-T03 (apstiprināts).", "8000 kg, Riga -> Ventspils",
                        "jauni: 3, atjaunināti: 0, aizstāj parauga autoparku", "atbildē bija nederīgs lauks: krava"]
    assert ru[8] == "роль: водитель; машина: LV-T02" and ru[10] == "8000 кг, Riga -> Ventspils"
    assert (lv[13], ru[13]) == ("izdzēsts vadītājs Nr. 01234567", "удалённый водитель № 01234567")
    assert lv[14:len(SAY)] == ru[14:len(SAY)] == SAY[14:], "a name or an unknown sentence isn't touched"


def test_what_the_server_writes_now_is_translated(texts):
    lv, ru = texts["said"]["lv"][len(SAY):], texts["said"]["ru"][len(SAY):]
    assert lv[0] == ("pasūtījumu piešķiršana transportlīdzekļiem 2, maršruta maiņa satiksmes dēļ 0, "
                     "transportlīdzekļu sūtīšana uz servisu 0, klientu brīdināšana par kavējumiem 0")
    assert lv[1] == ("Sūtīt ZK-1002 (Dīzeļa kravas auto). ZK-1002 ir tuvākais, kas var vest 5,000 kg un kam pietiek "
                     "vadītāja stundu un sniedzamības.")
    assert lv[3].startswith("Apstiprināja Eva (eva, dispečers): ") and ru[3].startswith("Утверждено, Eva (eva, диспетчер): ")
    assert lv[4] == "gatavi degvielas pirkumi: 1, citi pirkumi: 0, jau bija: 0, kļūdas: 0, brīdinājumi: 0"
    assert ru[5] == "готово машин: 1, ошибок: 0, предупреждений: 1; заменит: машины-примеры (30)"
    assert (lv[6], ru[6], lv[7]) == ("rindas: 1", "строк: 1", "degvielas karšu rindas: 2")
    for i, x in enumerate(MADE):
        assert not re.search(r"[A-Za-z]{4,}", ru[i].replace("FleetMind", "").replace("Order J1", "").replace("Skip", "")), (x, ru[i])


def test_dates_look_the_same_in_every_language_and_are_riga_time(texts):
    assert texts["times"] == [["31.12.2026", "01.01.2027, 01:30", "25.06.2026, 00:05", "01.01.2027, 01:30:09"]] * 3


def test_days_until_the_weekly_rest(texts):
    assert texts["later"] == [2, 0, 0, 0], "a live company's clock has the date itself, not a number of days"


def test_plurals_dates_and_money_follow_the_language(texts):
    assert texts["plurals"]["lv"] == ["0 pasūtījumu", "1 pasūtījums", "2 pasūtījumi", "11 pasūtījumu", "21 pasūtījums"]
    assert texts["plurals"]["ru"] == ["0 заказов", "1 заказ", "2 заказа", "5 заказов", "11 заказов", "21 заказ", "22 заказа"]
    plain = [[x.replace("\u00a0", " ").replace("\u202f", " ") for x in d] for d in texts["dates"]]
    assert plain[1] == ["31.12.2026", "1 234,50 €"] and plain[2] == ["31.12.2026", "€1,234.50"]
    assert plain[0][0] == "31.12.2026" and re.fullmatch(r"1 ?234,50 €", plain[0][1])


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
