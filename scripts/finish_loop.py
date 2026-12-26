"""Works through FINISH_PLAN.md with unattended Claude Code runs, one after another. Started by finish.bat.

    finish.bat          the loop
    finish.bat start    the same, after deleting STOP_FINISH; used by the one-time Windows task "FleetMind Finish Start"
    finish.bat test     one short run with the same model and permissions, then stop
    finish.bat test2    the same, with two subagents in their own worktrees (scripts/wt.py)

Nothing runs outside the window START-END, however this is started: the owner shares the Claude account.
After a usage limit or an error it tries again every 15 minutes; after a run that committed, at once. It stops when:
  - every task in Blocks 0-5 of FINISH_PLAN.md is ticked or marked blocked ([!], or "Blocked: ..." under it)
  - a file named STOP_FINISH exists in the project folder (a run in progress is ended too)
  - 5 runs in a row ended without a commit and without a usage-limit message
  - it is END, 26 December 2026, 12:00 in Riga (a run in progress is ended too, with its subagents and everything it started)
Work a stopped run left uncommitted stays on disk; the next run is told to check and finish it.
Logs: nightly_logs/finish_<time>.txt per run, nightly_logs/finish_loop.txt for the loop itself.
"""
import ctypes
import os
import re
import struct
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "nightly_logs"
PLAN = ROOT / "FINISH_PLAN.md"
STOP_FILE = ROOT / "STOP_FINISH"
START = datetime(2026, 12, 26, 1, 30, tzinfo=timezone.utc)      # 26 December 03:30 in Riga (UTC+2 in winter)
END = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)        # 26 December 12:00 in Riga
WINDOW = "26 December 03:30 to 12:00 Riga time (07:00 to 15:30 India time)"
WAIT_S = 15 * 60
SHORT_WAIT_S = 30                        # after a run that committed and did not hit the limit
MAX_EMPTY_RUNS = 5
MODEL = "claude-opus-5-6"
PROMPT = ("Read FINISH_PLAN.md and NIGHTLY_RULES.md. Continue from the first unticked task, all blocks except Block 6. "
          "If an earlier plan run left uncommitted changes, check, finish and commit them; this replaces the STOP rule. "
          "You are the lead: follow 'Parallel work' in FINISH_PLAN.md, with up to 3 background subagents at once. Its "
          "'Order' decides which task is next. Keep all 3 subagents busy: when one finishes, give it the next task straight "
          "away. Merge and commit each task as soon as the build and tests pass. Spend tokens on the tasks, not on long "
          "reports or on reading finished work again.")
PARALLEL_TEST_PROMPT = (
    "This is a short test of parallel work. Commit nothing. Run each command on its own with Bash. WT means "
    "`.venv/Scripts/python.exe scripts/wt.py`. 1) `WT add selftest-a --standalone` and `WT add selftest-b`. 2) In one "
    "message start two background subagents, one per worktree NAME. Each: uses Write to create "
    "<project folder>/.worktrees/NAME/.tmp/note.txt, runs `WT test NAME tests/test_quotes.py tests/test_db.py`, then "
    "`WT build NAME`, then `WT py NAME -c \"import os; print(os.getcwd(), os.environ['DATABASE_URL'])\"`, and reports "
    "the results. 3) When both have reported, run `WT list`, `WT remove selftest-a`, `WT remove selftest-b`, `WT list`. "
    "Answer in at most 10 lines: your model ID, each subagent's results, anything refused, and whether both worktrees "
    "are gone.")
TEST_PROMPT = ("This is a short permission test. Change no files and commit nothing. Run each of these as its own Bash "
               "command: `git status --short`, `AGENT_MODE=rules .venv/Scripts/python.exe -m pytest tests/test_quotes.py -q`, "
               "`npm --prefix frontend --version`, `git push origin nightly`. Then read the first unticked task in "
               "FINISH_PLAN.md. Answer in at most 6 lines: your model ID, which commands ran and which were refused, "
               "and that task.")

_GRAPHIFY = "/c/Users/Admin/AppData/Roaming/Python/Python312/Scripts/graphify.exe update:*"
ALLOWED = [
    "Read", "Edit", "Write", "Glob", "Grep",
    "WebSearch", "WebFetch",                 # the plan: read the current official docs before using an outside API
    "Agent",                                 # the plan: a security review by someone who did not write the code
    "Bash(git status:*)", "Bash(git diff:*)", "Bash(git log:*)", "Bash(git show:*)", "Bash(git ls-files:*)",
    "Bash(git rev-parse:*)", "Bash(git fetch origin)", "Bash(git checkout nightly)", "Bash(git merge main)",
    "Bash(git add:*)", "Bash(git mv:*)", "Bash(git commit:*)", "Bash(git push origin nightly)",
    f"Bash({_GRAPHIFY})",
    "Bash(.venv/Scripts/python.exe:*)", "Bash(AGENT_MODE=rules .venv/Scripts/python.exe:*)",
    "Bash(AGENT_MODE=rules timeout 120 .venv/Scripts/python.exe:*)",
    "Bash(npm --prefix frontend:*)", "Bash(npx shadcn@latest add:*)", "Bash(node --check:*)",
    "Bash(ls:*)", "Bash(grep:*)", "Bash(head:*)", "Bash(tail:*)", "Bash(wc:*)", "Bash(mkdir:*)",
    "PowerShell(git status:*)", "PowerShell(git add:*)", "PowerShell(git commit:*)",
    "PowerShell(.venv\\Scripts\\python.exe:*)", "PowerShell(npm --prefix frontend:*)",
]
DENIED = ["Read(./.env)", "Edit(./.env)", "Bash(git push --force:*)", "Bash(git push -f:*)", "Bash(git push origin main:*)",
          "Bash(git commit --no-verify:*)"]

LIMIT = re.compile(r"hit your .{0,40}limit|usage limit reached|out of usage credits", re.I)


def open_tasks(text):
    """Tasks in Blocks 0-5 that are neither ticked nor marked blocked."""
    out, block, lines = [], None, text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("## "):
            m = re.match(r"## Block (\d+)", line)
            block = int(m.group(1)) if m else None
        m = re.match(r"- \[ \] (.*)", line)
        if not m or block is None or block > 5:
            continue
        note = []
        for nxt in lines[i + 1:]:
            if not nxt.strip() or not nxt[0].isspace():
                break
            note.append(nxt)
        if not any(re.match(r"\W*blocked\b", n, re.I) for n in note):
            out.append(m.group(1))
    return out


def hit_limit(output):
    """A usage-limit message from Claude Code itself: it is the last thing a run prints."""
    return bool(LIMIT.search("\n".join(output.strip().splitlines()[-3:])))


def outside_window(now=None):
    now = now or datetime.now(timezone.utc)
    if now < START:
        return f"the window has not opened: it is {WINDOW}"
    if now >= END:
        return f"the window is closed: it was {WINDOW}"
    return None


def stop_reason(now=None):
    if STOP_FILE.exists():
        return "the file STOP_FINISH exists"
    return outside_window(now)


def open_window():
    """For the start task: deletes STOP_FINISH, but only inside the window. Returns why not, or None."""
    while 0 < (START - datetime.now(timezone.utc)).total_seconds() < 120:       # the task fired a moment early
        time.sleep(1)
    why = outside_window()
    if not why:
        STOP_FILE.unlink(missing_ok=True)
    return why


class Job:
    """A Windows job: every process a run starts belongs to it, and all of them end with it, also if the loop dies.
    https://learn.microsoft.com/windows/win32/procthread/job-objects"""

    def __init__(self, process):
        self.k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k32.CreateJobObjectW.restype = ctypes.c_void_p
        self.handle = ctypes.c_void_p(self.k32.CreateJobObjectW(None, None))
        limits = (ctypes.c_byte * 144)()                            # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, 64-bit
        struct.pack_into("<I", limits, 16, 0x2000)                  # LimitFlags = KILL_ON_JOB_CLOSE
        self.ok = bool(self.k32.SetInformationJobObject(self.handle, 9, limits, 144)
                       and self.k32.AssignProcessToJobObject(self.handle, ctypes.c_void_p(int(process._handle))))

    def end(self):
        self.k32.TerminateJobObject(self.handle, 1)
        self.k32.CloseHandle(self.handle)


def say(text):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {text}"
    print(line, flush=True)
    with open(LOGS / "finish_loop.txt", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def head():
    """Every branch tip: a commit on nightly or on a subagent's branch counts as progress."""
    r = subprocess.run(["git", "-C", str(ROOT), "for-each-ref", "--format=%(objectname)", "refs/heads/nightly",
                        "refs/heads/plan"], capture_output=True, text=True)
    return r.stdout.strip()


def run_claude(prompt, name):
    """One run. Returns (exit code or None if we ended it, what it printed)."""
    exe = Path.home() / ".local" / "bin" / "claude.exe"
    log = LOGS / f"{name}_{datetime.now():%Y-%m-%d_%H%M%S}.txt"
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    env |= {"BASH_DEFAULT_TIMEOUT_MS": "600000", "BASH_MAX_TIMEOUT_MS": "1500000",      # test suite, 10 min load test
            # https://code.claude.com/docs/en/env-vars: 3 subagents at once, none of them starts more, and a run waits
            # up to 2 hours (not 10 minutes) for subagents that are still working when the lead ends its turn
            "CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS": "3", "CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH": "1",
            "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS": "7200000"}
    cmd = [str(exe), "-p", prompt, "--model", MODEL, "--permission-mode", "acceptEdits",
           "--allowedTools", ",".join(ALLOWED), "--disallowedTools", ",".join(DENIED)]
    say(f"run started, log {log.name}")
    with open(log, "wb") as out:
        p = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
        job = Job(p)
        if not job.ok:
            say("no Windows job for this run: it will be ended with taskkill")
        try:
            while p.poll() is None:
                if stop_reason():
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)   # only our own run
                    return None, ""
                time.sleep(2)
        finally:
            job.end()                    # subagents, tests and test databases that are still there
            p.wait()
    return p.returncode, log.read_text(encoding="utf-8", errors="replace")


def loop(run=lambda: run_claude(PROMPT, "finish"), get_head=head, plan=lambda: PLAN.read_text(encoding="utf-8"),
         stop=stop_reason, sleep=time.sleep, log=say):
    empty = 0
    while True:
        left = open_tasks(plan())
        why = stop() or (None if left else "every task in Blocks 0-5 is ticked or marked blocked")
        if not why and empty >= MAX_EMPTY_RUNS:
            why = f"{MAX_EMPTY_RUNS} runs in a row ended without a commit and without a limit message"
        if why:
            log(f"stopped: {why}")
            return why
        before = get_head()
        try:
            code, output = run()
        except OSError as e:
            code, output = 1, f"could not start: {e}"
        committed, limited = get_head() != before, hit_limit(output)
        empty = 0 if committed or limited else empty + 1
        log(f"run ended (exit {code}): {'committed' if committed else 'no commit'}"
            f"{', usage limit' if limited else ''}; {len(open_tasks(plan()))} tasks left; {empty} empty in a row")
        waited, wait = 0, SHORT_WAIT_S if committed and not limited else WAIT_S
        if empty < MAX_EMPTY_RUNS and open_tasks(plan()):
            while waited < wait and not stop():
                sleep(10)
                waited += 10


def take_lock():
    """An open, locked file; Windows frees it when this process ends, however it ends. None = already running."""
    import msvcrt
    f = open(LOGS / "finish.lock", "a+")
    try:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        return f
    except OSError:
        f.close()
        return None


def main(argv):
    LOGS.mkdir(exist_ok=True)
    lock = take_lock()
    if not lock:
        say("another copy is already running: this one stops")
        return 3
    with lock:
        if argv[:1] == ["start"]:
            why = open_window()
            say(f"start task: {why}; nothing started" if why else "start task: the window is open, STOP_FINISH is deleted")
            if why:
                return 4
        elif argv[:1] in (["test"], ["test2"]):
            code, output = run_claude(TEST_PROMPT if argv[0] == "test" else PARALLEL_TEST_PROMPT, "finish_test")
            print(output)
            return code or 0
        loop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
