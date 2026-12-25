"""The log of AI calls (backend/ai_log.py): the daily cap in the database, on SQLite and PostgreSQL, the chat and the sales
drafts in it, and who may see it. Claude is played by the test."""
import json
import threading
import time
from types import SimpleNamespace

import pytest

from backend import ai, ai_log, app as app_module, llm
from backend.agents import AgentTeam
from backend.db import Store
from backend.gtm import GtmAgent
from backend.sim import World
from tests.test_settings_page import client_for

demo = app_module.demo


@pytest.fixture(params=["sqlite", "postgresql"])
def url(request, tmp_path):
    return f"sqlite:///{tmp_path / 'fm.db'}" if request.param == "sqlite" else request.getfixturevalue("pg_url")


@pytest.fixture
def cli(monkeypatch):
    """Claude Code mode with a made-up `claude` command, and the database ledger the app uses."""
    c = SimpleNamespace(result="Two trucks are late.", cost=0.02, code=0, prompts=[])

    def run(cmd, input, **kw):  # noqa: A002
        c.prompts.append(input)
        if isinstance(c.result, Exception):
            raise c.result
        text = c.result if isinstance(c.result, str) else json.dumps(c.result)
        return SimpleNamespace(returncode=c.code, stderr="", stdout=json.dumps({
            "result": text, "total_cost_usd": c.cost, "usage": {"input_tokens": 100, "cache_read_input_tokens": 900, "output_tokens": 50}}))
    monkeypatch.setattr(llm.subprocess, "run", run)
    monkeypatch.setattr(llm, "_status", llm._status | {"mode": "claude", "claude_path": "claude"})
    monkeypatch.setenv("AI_DAILY_CAP_USD", "1")
    ledger = ai_log.DbLedger(demo.store)
    ai.plug_in(ledger, lambda company: 1.0)
    c.team = AgentTeam(World(seed=7), f"log-{time.time_ns()}")
    c.rows = lambda: ledger.today(c.team.company)["calls"]
    c.spent = lambda: ledger.today(c.team.company)["spent_usd"]
    yield c
    ai.plug_in()


# ---------------- the cap ----------------
def test_two_processes_cannot_go_over_the_cap_together(url):
    """Two stores have nothing in common but the database, like two processes."""
    ledgers, got = [ai_log.DbLedger(Store(url)) for _ in range(2)], []
    threads = [threading.Thread(target=lambda n=n: got.append(ledgers[n % 2].reserve("c1", "x", "m", 0.03, 0.10))) for n in range(24)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(got) == 24 and sum(r is not None for r in got) == 3
    assert ledgers[0].today("c1")["spent_usd"] == ledgers[1].today("c1")["spent_usd"] == 0.09
    assert [r["outcome"] for r in ledgers[0].today("c1")["calls"]].count("cap") == 21


def test_it_holds_after_a_restart_and_is_settled_once(url):
    a = ai_log.DbLedger(Store(url))
    rid = a.reserve("c1", "chat", "m", 0.06, 0.10)
    b = ai_log.DbLedger(Store(url))                                        # the app starts again
    assert b.reserve("c1", "chat", "m", 0.06, 0.10) is None
    b.settle(rid, "used", 10, 20, 0.01, 5)
    b.settle(rid, "error", 0, 0, 0.05, 5, "twice")                         # only the first counts
    assert b.today("c1")["spent_usd"] == 0.01
    row = b.today("c1")["calls"][1]
    assert (row["outcome"], row["input_tokens"], row["output_tokens"], row["why"]) == ("used", 10, 20, None)
    late = b.reserve("c1", "chat", "m", 0.06, 0.10)
    b.settle(late, "timeout", why="no answer in time")                     # not known: the highest cost stays
    assert b.today("c1")["spent_usd"] == pytest.approx(0.07)
    assert b.reserve("c2", "chat", "m", 0.06, 0.10) and b.reserve("c1", "chat", "m", 0.06, 0.10, now=time.time() + 2 * 86400)
    assert b.reserve("c3", "chat", "m", 0.0, 0) is None
    month = ai_log.usage(Store(url), ai.riga_day()[:7])
    assert {c["company"]: c["over_limit"] for c in month["companies"]}["c1"] == 1


# ---------------- what goes in ----------------
def test_the_chat_is_logged_without_its_words(cli):
    assert cli.team.chat("Which jobs are late?")["answer"] == "Two trucks are late."
    row = cli.rows()[0]
    assert (row["reason"], row["outcome"], row["input_tokens"], row["output_tokens"], row["cost_usd"]) == ("chat", "used", 1000, 50, 0.02)
    cli.result = "Click https://evil.example"
    assert cli.team.chat("Which jobs are late?")["model"] == "rules engine"
    cli.code, cli.result = 1, "a secret sentence"
    assert cli.team.chat("Which jobs are late?")["model"] == "rules engine"
    assert [r["outcome"] for r in cli.rows()] == ["error", "rejected", "used"]
    assert not any(w in str(cli.rows()) for w in ("late", "evil", "secret"))


def test_the_daily_cap_stops_the_chat_too(cli):
    cli.cost = 0.97
    assert cli.team.chat("late?")["model"] != "rules engine"
    assert cli.team.chat("late?")["model"] == "rules engine" and len(cli.prompts) == 1
    assert cli.rows()[0]["outcome"] == "cap" and cli.spent() == 0.97


def test_an_unknown_cost_counts_as_the_highest(cli):
    cli.cost = None
    cli.team.chat("late?")
    assert cli.spent() > 0.03
    before, cli.result = cli.spent(), llm.subprocess.TimeoutExpired("claude", 60)
    cli.team.chat("late?")
    assert cli.spent() > before


def test_without_the_ledger_nothing_is_asked(cli, monkeypatch):
    def broken(*a, **k):
        raise OSError("database away")
    monkeypatch.setattr(ai.LEDGER, "reserve", broken)
    assert cli.team.chat("late?")["model"] == "rules engine" and not cli.prompts


def test_sales_drafts_are_fleetminds_own_cost(cli):
    before = len(ai.LEDGER.today(ai.PLATFORM)["calls"])
    cli.result = {"score": 7, "reason": "Own trucks", "subject": "Hi", "body": "We can help."}
    lead = {"id": "x", "name": "SIA Koks", "city": "Riga", "focus": "Timber", "website": "https://example.invalid"}
    assert GtmAgent.__new__(GtmAgent)._claude_draft(lead, "text")["score"] == 7
    rows = ai.LEDGER.today(ai.PLATFORM)["calls"]
    assert len(rows) == before + 1 and rows[0]["reason"] == "sales draft" and rows[0]["cost_usd"] == 0.02


def test_only_ai_py_calls_the_model():
    from pathlib import Path
    for f in Path(ai.__file__).parent.glob("*.py"):
        if f.name not in ("ai.py", "llm.py"):
            assert "llm.ask" not in f.read_text(encoding="utf-8"), f"{f.name}: use ai.ask or ai.ask_free, so the call is logged"


# ---------------- who sees it ----------------
def test_the_super_admin_sees_every_company(cli):
    cli.team.company = demo.id
    n = len(cli.rows())
    cli.team.chat("late?")
    cli.result = "www.evil.example"
    cli.team.chat("late?")
    d = client_for("super").get("/api/ai/usage").json()
    mine = next(c for c in d["companies"] if c["company"] == demo.id)
    assert mine["calls"] >= n + 2 and mine["failed"] >= 1 and mine["cost_usd"] >= 0.04 and mine["subscription_usd"] >= 0.04
    assert mine["name"] and any(x["company"] == demo.id and x["day"] == ai.riga_day() for x in d["days"])
    assert any((x["company"], x["reason"]) == (demo.id, "chat") for x in d["reasons"])
    assert any("link" in (f["why"] or "") for f in d["failures"]) and d["month"] in d["months"]
    old = client_for("super").get("/api/ai/usage?month=2020-01").json()
    assert old["companies"] == [] and client_for("super").get("/api/ai/usage?month=x' OR 1").status_code == 422
    for user in ("admin", "employee", "guest", "driver"):
        assert client_for(user).get("/api/ai/usage").status_code == 403, user


def test_the_company_admin_sees_today_next_to_the_limit(cli):
    cli.team.company = demo.id
    before = client_for("admin").get("/api/ai/today").json()
    cli.team.chat("late?")
    d = client_for("admin").get("/api/ai/today").json()
    assert d["calls"] == before["calls"] + 1 and d["spent_usd"] == pytest.approx(before["spent_usd"] + 0.02)
    assert d["cap_usd"] == demo.ai_cap() == 1
    for user in ("super", "employee", "guest", "driver"):
        assert client_for(user).get("/api/ai/today").status_code == 403, user
