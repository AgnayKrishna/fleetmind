"""The loop that works through FINISH_PLAN.md: when it goes on and when it stops. No Claude run is started here."""
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

from scripts import finish_loop as fl

PLAN = "## Block 1: a\n- [x] one\n- [ ] two\n- [ ] three\n  Blocked: no key\n- [!] four\n## Block 6: release\n- [ ] merge\n"
LIMIT = "Working\nYou've hit your weekly limit · resets 9:30am (Asia/Kolkata) · out of usage credits\n"


def test_open_tasks_skips_ticked_blocked_and_block_6():
    assert fl.open_tasks(PLAN) == ["two"]


def test_limit_message_only_counts_at_the_end():
    assert fl.hit_limit(LIMIT) and not fl.hit_limit("I added a daily request limit.\nAll tests pass.")
    assert not fl.hit_limit(LIMIT + "a\nb\nc\nd")


def run_loop(runs, plan=lambda: PLAN, stop=lambda: None):
    """runs: (new commit?, output) per run. Returns (reason, runs done, seconds waited)."""
    st = {"n": 0, "head": 0, "waited": 0}

    def run():
        commit, out = runs[min(st["n"], len(runs) - 1)]
        st["n"] += 1
        st["head"] += commit
        return 0, out

    def sleep(s):
        st["waited"] += s
    why = fl.loop(run=run, get_head=lambda: st["head"], plan=plan, stop=stop, sleep=sleep, log=lambda t: None)
    return why, st["n"], st["waited"]


def test_stops_after_5_empty_runs_in_a_row_with_15_minutes_between():
    why, n, waited = run_loop([(0, "nothing")])
    assert "5 runs in a row" in why and n == 5 and waited == 4 * 15 * 60


def test_a_commit_or_a_limit_message_starts_the_count_again():
    assert run_loop([(0, "x")] * 4 + [(0, LIMIT)] + [(0, "x")] * 4 + [(1, "ok")] + [(0, "x")])[1] == 15


def test_stops_when_the_plan_is_done():
    why, n, _ = run_loop([(1, "ok")], plan=lambda: PLAN.replace("[ ] two", "[x] two"))
    assert "ticked" in why and n == 0


def test_stop_file_and_end_time(tmp_path, monkeypatch):
    monkeypatch.setattr(fl, "STOP_FILE", tmp_path / "STOP_FINISH")
    assert fl.END == datetime(2026, 12, 25, 18, 0, tzinfo=timezone(timedelta(hours=2)))
    before = fl.END - timedelta(minutes=1)
    assert fl.stop_reason(before) is None and "18:00" in fl.stop_reason(fl.END)
    (tmp_path / "STOP_FINISH").touch()
    assert "STOP_FINISH" in fl.stop_reason(before)


def test_never_allows_main_or_deleting():
    rules = " ".join(fl.ALLOWED)
    assert "push origin nightly)" in rules and "origin main" not in rules
    assert not any(bad in rules for bad in ("(rm", "(del", "git rm", "git reset", "git branch", "share.bat", "uvicorn"))


def test_the_deny_rules_are_all_there():
    assert {"Read(./.env)", "Edit(./.env)", "Bash(git push --force:*)", "Bash(git push -f:*)", "Bash(git push origin main:*)",
            "Bash(git commit --no-verify:*)"} <= set(fl.DENIED)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file lock")
def test_only_one_copy(tmp_path, monkeypatch):
    monkeypatch.setattr(fl, "LOGS", tmp_path)
    first = fl.take_lock()
    code = (f"import sys; sys.path.insert(0, {str(fl.ROOT)!r}); from pathlib import Path; from scripts import finish_loop as f; "
            f"f.LOGS = Path({str(tmp_path)!r}); sys.exit(0 if f.take_lock() else 3)")
    assert first and subprocess.run([sys.executable, "-c", code]).returncode == 3
    first.close()
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0
