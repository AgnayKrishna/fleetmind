"""Claude inside the app: the company's daily limit, who may change it, and the order screen's suggestions. The client is
the fake of test_llm_api.py, so nothing is ever sent. Run: AGENT_MODE=rules python -m pytest tests"""
import os
import subprocess
import sys
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from backend import ai, app as app_module, llm  # noqa: E402
from tests.test_llm_api import fake  # noqa: E402,F401
from tests.test_settings_page import client_for  # noqa: E402

MESSAGE = {"text": "From Jelgava to Cesis twelve tonnes of timber"}
WEIGHT = {"suggestions": [{"field": "weight", "quote": "twelve tonnes", "value": "12000"}]}
demo = app_module.demo


@pytest.fixture
def claude(fake, monkeypatch):  # noqa: F811
    """The app with a key set, and the company on the server's default limit."""
    monkeypatch.setenv("AI_DAILY_CAP_USD", "2")
    ai.plug_in(cap_of=app_module.tenants.ai_cap)
    demo.store.set_setting("ai_daily_cap_usd", None)
    fake.replies = [WEIGHT]
    yield fake
    demo.store.set_setting("ai_daily_cap_usd", None)


def read(user="employee"):
    r = client_for(user).post("/api/orders/parse", json=MESSAGE)
    assert r.status_code == 200
    return r.json()["draft"]["suggestions"]


def limit(usd, user="admin"):
    return client_for(user).post("/api/settings", json={"ai_daily_cap_usd": usd})


def test_the_app_uses_the_companies_limits_from_the_start(tmp_path):
    code = ("from backend import ai, app; t = app.tenants; assert ai._cap_of == t.ai_cap and not ai.on(); "
            "assert all(x.team.company == x.id for x in t.all())")
    env = os.environ | {"AGENT_MODE": "api", "ANTHROPIC_API_KEY": "", "DATABASE_URL": f"sqlite:///{(tmp_path / 'x.db').as_posix()}"}
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]


def test_a_suggestion_comes_with_its_quote_and_is_paid_by_the_company(claude):
    assert read() == [{"field": "weight", "value": 12000, "label": "12,000 kg", "quote": "twelve tonnes"}]
    assert ai.LEDGER.today(demo.id)["calls"][0]["outcome"] == "used" and claude.calls[0]["model"] == "claude-haiku-5-5"


def test_the_limit_counts_at_once_and_zero_is_off(claude):
    s = limit(0).json()["settings"]
    assert s["ai_daily_cap_usd"] == 0 and s["ai_max_cap_usd"] == 2 and s["ai_on"] is True
    assert read() == [] and not claude.calls and not ai.LEDGER.today(demo.id)["calls"]
    assert limit(0.000001).status_code == 200                       # too little for one question
    assert read() == [] and not claude.calls and ai.LEDGER.today(demo.id)["calls"][0]["outcome"] == "cap"
    assert limit(1.5).json()["settings"]["ai_daily_cap_usd"] == 1.5 and read()


def test_the_server_limit_is_the_highest(claude, monkeypatch):
    for bad in (2.01, -1, 1e300):
        assert limit(bad).status_code == 422, bad
    r = client_for("admin").post("/api/settings", content='{"ai_daily_cap_usd": NaN}', headers={"content-type": "application/json"})
    assert r.status_code == 422 and demo.ai_cap() == 2
    assert limit(2).status_code == 200
    monkeypatch.setenv("AI_DAILY_CAP_USD", "0.5")                   # lowered later: that counts, not the saved 2
    assert demo.ai_cap() == 0.5
    assert app_module.tenants.ai_cap("nobody") == 0


def test_only_the_company_admin_changes_it_and_guests_see_no_amount(claude):
    for user in ("employee", "driver", "guest", "super"):
        assert limit(1, user).status_code == 403, user
    s = client_for("guest").get("/api/settings").json()["settings"]
    assert s["ai_daily_cap_usd"] is None and s["ai_max_cap_usd"] is None
    assert client_for("super").get("/api/settings").json()["settings"]["ai_daily_cap_usd"] == 2


def test_a_failing_api_leaves_the_draft_of_the_rules(claude):
    claude.replies = [RuntimeError("down")]
    d = client_for("employee").post("/api/orders/parse", json=MESSAGE).json()["draft"]
    assert d["suggestions"] == [] and d["pickup"]["key"] == "JELGAVA" and d["dropoff"]["key"] == "CESIS"


def test_a_company_that_turned_claude_off_has_no_claude_in_the_chat(claude, monkeypatch):
    asked = []
    monkeypatch.setattr(llm, "enabled", lambda: True)
    monkeypatch.setattr(llm, "ask", lambda *a, **k: asked.append(1) or "Two trucks are late.")
    assert demo.team.chat("late?")["answer"] == "Two trucks are late."
    limit(0)
    assert demo.team.chat("late?")["model"] == "rules engine" and len(asked) == 1


def test_the_screens_are_in_the_bundle():
    from tests.test_frontend import bundle
    _, js = bundle()
    for needle in ("AI suggestions. Check each one against the message.", "Claude for exceptions", "ai_daily_cap_usd"):
        assert needle in js, needle
