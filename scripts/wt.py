"""Worktrees for parallel work on FINISH_PLAN.md. Each subagent gets its own folder .worktrees/NAME and branch plan/NAME.

    .venv/Scripts/python.exe scripts/wt.py COMMAND

For a subagent, in its own worktree:
    test NAME [tests/test_x.py ...]   the given tests; without any, the full suite (one full suite at a time on this PC)
    build NAME                        the frontend build
    py NAME script.py [args]          run Python there (also: py NAME -c "...", py NAME -m module)
    npm NAME args...                  npm in its frontend folder ("npm NAME install x" gives it its own node_modules)
    pip NAME                          install what its requirements files list (shared by every worktree)
    git NAME status|diff|log|show ... look at it
    commit NAME "message"             commit everything except the built files in docs/ (the merge builds those)
    sync NAME                         merge nightly into its branch
For the lead only:
    add NAME [--standalone]           new worktree and branch from nightly, at most 3. --standalone: the merge refuses it
                                      if it touches routes, database models or migrations
    list                              every worktree: commits ahead, uncommitted files
    merge NAME                        sync, build, full tests, then merge into nightly and push. Stops at the first problem
    remove NAME                       delete a merged, clean worktree and its branch
NAME "main" is the project folder itself (test, build, py, git only).

Every worktree has its own temporary folder and test databases, so tests in two worktrees never meet.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path


def _main_checkout():
    out = subprocess.run(["git", "-C", str(Path(__file__).resolve().parent), "rev-parse", "--path-format=absolute",
                          "--git-common-dir"], capture_output=True, text=True).stdout.strip()
    return Path(out).parent


ROOT = _main_checkout()
MAX_WORKTREES = 3
HANG_S = 180           # one test never takes this long, also with other work on this PC (the slowest: 45 s)
TRAILER = "Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>"
BUILT = ["docs/index.html", "docs/driver.html", "docs/assets"]
LEAD_ONLY = {"FINISH_PLAN.md", "NIGHTLY_REPORT.md", "NIGHTLY_RULES.md", "finish.bat", "night.bat", "day.bat",
             "scripts/finish_loop.py", "scripts/wt.py"}
READS_BUILD = re.compile(r"docs|scan_secrets|bundle|\.html|assets|test_frontend|get\(.[/]?.\)")   # tests of the built files
SHARED = re.compile(r"backend/(app|db|auth|tenants|migrate)\.py|backend/migrations/.*")      # not for --standalone


class Stop(Exception):
    """A clear reason why a command did nothing (more)."""


def folder(name):
    if name == "main":
        return ROOT
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,30}", name or ""):
        raise Stop("NAME: 2-31 lower-case letters, digits or dashes")
    return ROOT / ".worktrees" / name


def existing(name):
    d = folder(name)
    if not (d / ".git").exists():
        raise Stop(f"no worktree {name}; see: list")
    return d


def git(where, *args, check=True):
    r = subprocess.run(["git", "-C", str(where), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and r.returncode:
        raise Stop(f"git {args[0]} failed: {(r.stderr or r.stdout).strip()[-1500:]}")
    return r.stdout.strip()


def ok(where, *args):
    return subprocess.run(["git", "-C", str(where), *args], capture_output=True).returncode == 0


@contextmanager
def lock(name, wait_s=1500):
    """Only one at a time on this PC. Windows frees the lock if the process dies."""
    import msvcrt
    (ROOT / "nightly_logs").mkdir(exist_ok=True)
    with open(ROOT / "nightly_logs" / f"{name}.lock", "a+") as f:
        end = time.time() + wait_s
        while True:
            try:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.time() > end:
                    raise Stop(f"another {name} is still running; try again later") from None
                time.sleep(1)
        yield


def run(where, cmd, quiet=False):
    """Run in a worktree with its own temporary folder and databases. Returns the exit code."""
    tmp = where / ".tmp"
    tmp.mkdir(exist_ok=True)
    own = tempfile.mkdtemp(prefix="run-", dir=tmp)
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "TEST_POSTGRES_URL")}
    env |= {"TMP": own, "TEMP": own, "TMPDIR": own, "DATABASE_URL": f"sqlite:///{(tmp / 'dev.db').as_posix()}",
            "AGENT_MODE": "rules", "FLEETMIND_NO_DOTENV": "1", "PYTHONIOENCODING": "utf-8"}
    try:
        r = subprocess.run(cmd, cwd=where, env=env, stdin=subprocess.DEVNULL, capture_output=quiet, text=quiet,
                           encoding="utf-8" if quiet else None, errors="replace" if quiet else None)
        if quiet:
            print("\n".join((r.stdout + r.stderr).strip().splitlines()[-40 if r.returncode else -2:]), flush=True)
        return r.returncode
    finally:
        shutil.rmtree(own, ignore_errors=True)


def test(where, args=(), quiet=False):
    # a test that hangs shows where every thread is and fails, instead of blocking the full-suite lock for everybody
    base = [sys.executable, "-m", "pytest", "-q", "-o", f"faulthandler_timeout={HANG_S}",
            "-o", "faulthandler_exit_on_timeout=true"]
    if args:
        return run(where, base + list(args), quiet)
    with lock("full-suite"):
        return run(where, base + ["tests", "-n", "4", "--dist", "loadfile"], quiet)


def npm(where, *args, quiet=False):
    return run(where, [shutil.which("npm") or "npm", "--prefix", "frontend", *args], quiet)


def build(where, quiet=False):
    return npm(where, "run", "build", quiet=quiet)


def check(where):
    """The build and every test, as fast as is safe: tests that read the built files wait for the build, the others run
    beside it. Returns what failed ("" = all good)."""
    files = sorted((where / "tests").rglob("test_*.py"))
    late = [f for f in files if READS_BUILD.search(f.read_text(encoding="utf-8"))]
    names = [[f.relative_to(where).as_posix() for f in group] for group in ([f for f in files if f not in late], late)]
    with lock("full-suite"), ThreadPoolExecutor(1) as pool:
        beside = pool.submit(test, where, [*(names[0] or ["tests"]), "-n", "4", "--dist", "loadfile"], True)
        if build(where, quiet=True):
            return "the frontend build failed"
        after = test(where, [*names[1], "-n", "2", "--dist", "loadfile"], quiet=True) if names[1] else 0
        return "tests failed" if after or beside.result() else ""


def drop_built(where):
    """Put docs/ back as committed: only the merge commits built files, so branches never conflict in them."""
    git(where, "checkout", "--", *[p for p in BUILT if ok(where, "cat-file", "-e", f"HEAD:{p}")])
    if (where / "docs" / "assets").exists():
        git(where, "clean", "-fdq", "docs/assets")


def dirty(where):
    return git(where, "status", "--porcelain")


def worktrees():
    d = ROOT / ".worktrees"
    return sorted(p.name for p in d.iterdir() if (p / ".git").exists()) if d.exists() else []


# ---------- commands ----------
def add(name, standalone=False):
    d, branch = folder(name), f"plan/{name}"
    if name == "main" or d.exists():
        raise Stop(f"{name} already exists; continue there")
    if len(worktrees()) >= MAX_WORKTREES:
        raise Stop(f"{MAX_WORKTREES} worktrees are in use: merge and remove one first ({', '.join(worktrees())})")
    if ok(ROOT, "rev-parse", "--verify", "-q", f"refs/heads/{branch}"):
        git(ROOT, "worktree", "add", str(d), branch)
    else:
        git(ROOT, "worktree", "add", "-b", branch, str(d), "nightly")
    git(ROOT, "config", f"branch.{branch}.standalone", "true" if standalone else "false")
    link_modules(d)
    print(f"{d.relative_to(ROOT).as_posix()} on {branch}{' (standalone)' if standalone else ''}")


def link_modules(d):
    """The project's node_modules, shared through a directory junction."""
    src, dst = ROOT / "frontend" / "node_modules", d / "frontend" / "node_modules"
    if src.exists() and dst.parent.exists() and not dst.exists():
        import _winapi
        _winapi.CreateJunction(str(src), str(dst))


def unlink_modules(d):
    """Remove the junction itself. Must happen before the folder is deleted, or the shared packages could go too."""
    dst = d / "frontend" / "node_modules"
    if os.path.isjunction(dst):
        os.rmdir(dst)


def show():
    for name in worktrees():
        d, b = folder(name), f"plan/{name}"
        n = len(dirty(d).splitlines())
        print(f"{name}: {git(ROOT, 'rev-list', '--count', f'nightly..{b}')} commits not in nightly, {n} uncommitted files; "
              f"last: {git(d, 'log', '-1', '--format=%h %s')}")
    if not worktrees():
        print("no worktrees")


def commit(name, message):
    d = existing(name)
    if name == "main":
        raise Stop("commit in the project folder with git itself")
    drop_built(d)
    git(d, "add", "-A")
    if not dirty(d):
        raise Stop("nothing to commit")
    git(d, "commit", "-q", "-m", message, "-m", TRAILER)
    print(git(d, "log", "-1", "--format=%h %s"))


def sync(name):
    d = existing(name)
    if ok(d, "rev-parse", "-q", "--verify", "MERGE_HEAD"):
        raise Stop("a merge is waiting: fix the conflicts in the worktree, then use commit")
    drop_built(d)
    if dirty(d):
        raise Stop(f"{name} has uncommitted files: commit them first")
    if ok(d, "merge-base", "--is-ancestor", "nightly", "HEAD"):
        return
    if not ok(d, "merge", "--no-edit", "-q", "nightly"):
        files = git(d, "diff", "--name-only", "--diff-filter=U")
        raise Stop(f"nightly conflicts with {name}. Fix these files in the worktree, then commit:\n{files}")
    print(f"merged nightly into {name}")


def merge(name):
    d, branch = existing(name), f"plan/{name}"
    if name == "main":
        raise Stop("merge a worktree, not main")
    with lock("merge", wait_s=5):
        if git(ROOT, "branch", "--show-current") != "nightly":
            raise Stop("the project folder is not on nightly")
        if dirty(ROOT):
            raise Stop("the project folder has uncommitted files: commit them first")
        sync(name)
        changed = git(ROOT, "diff", "--name-only", f"nightly...{branch}").splitlines()
        if not changed:
            raise Stop("nothing to merge")
        if bad := sorted(set(changed) & LEAD_ONLY):
            raise Stop(f"only the lead edits these, take them out of the branch: {', '.join(bad)}")
        if git(ROOT, "config", f"branch.{branch}.standalone", check=False) == "true":
            if bad := [f for f in changed if SHARED.fullmatch(f)]:
                raise Stop(f"a standalone branch must not touch routes, models or migrations: {', '.join(bad)}")
        before = git(ROOT, "rev-parse", "nightly")
        if failed := check(d):
            raise Stop(f"{failed}: nothing was merged")
        git(d, "add", "-A", "--", *BUILT)
        if git(d, "diff", "--cached", "--name-only"):
            git(d, "commit", "-q", "-m", "Rebuild the dashboard", "-m", TRAILER)
        if dirty(d):
            raise Stop(f"the tests or the build left files behind: nothing was merged\n{dirty(d)}")
        if git(ROOT, "rev-parse", "nightly") != before or dirty(ROOT):
            raise Stop("nightly changed during the tests: run merge again")
        git(ROOT, "merge", "--no-ff", "-q", "-m", f"Merge {branch}", "-m", TRAILER, branch)
        if git(ROOT, "rev-parse", "nightly^{tree}") != git(ROOT, "rev-parse", f"{branch}^{{tree}}"):
            raise Stop("nightly differs from what was tested: NOT pushed, look at it first")
        if "frontend/package-lock.json" in changed and npm(ROOT, "ci", quiet=True):
            raise Stop("merged, but npm ci failed in the project folder: NOT pushed")
        git(ROOT, "push", "-q", "origin", "nightly")
    print(f"{branch} is in nightly and pushed ({len(changed)} files)")


def remove(name):
    d, branch = existing(name), f"plan/{name}"
    if name == "main":
        raise Stop("not the project folder")
    drop_built(d)
    if dirty(d):
        raise Stop(f"{name} has uncommitted files: nothing was removed")
    if not ok(ROOT, "merge-base", "--is-ancestor", branch, "nightly"):
        raise Stop(f"{branch} is not merged into nightly: nothing was removed")
    unlink_modules(d)
    git(ROOT, "worktree", "remove", str(d))
    git(ROOT, "branch", "-d", branch)
    print(f"removed {name}")


def main(argv):
    cmd, name, rest = (argv + ["", ""])[0], (argv + ["", ""])[1], argv[2:]
    try:
        if cmd == "list":
            show()
        elif cmd == "add":
            add(name, "--standalone" in rest)
        elif cmd == "test":
            return test(existing(name), rest)
        elif cmd == "build":
            return build(existing(name))
        elif cmd == "py" and rest:
            return run(existing(name), [sys.executable, *rest])
        elif cmd == "npm" and rest and name != "main":
            d = existing(name)
            if rest[0] in ("install", "i", "ci", "uninstall", "update") and os.path.isjunction(d / "frontend" / "node_modules"):
                unlink_modules(d)                      # its own copy, so the shared packages stay as they are
            return npm(d, *rest)
        elif cmd == "pip":
            files = [x for f in ("requirements.txt", "requirements-dev.txt") for x in ("-r", f)]
            with lock("full-suite"):
                return run(existing(name), [sys.executable, "-m", "pip", "install", "-q", *files])
        elif cmd == "git" and rest and rest[0] in ("status", "diff", "log", "show"):
            print(git(existing(name), *rest))
        elif cmd == "commit" and rest:
            commit(name, rest[0])
        elif cmd == "sync" and name != "main":
            sync(name)
        elif cmd == "merge":
            merge(name)
        elif cmd == "remove":
            remove(name)
        else:
            print(__doc__)
            return 2
    except Stop as e:
        print(f"STOP: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
