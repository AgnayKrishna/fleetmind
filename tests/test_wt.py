"""scripts/wt.py: what may be merged into nightly, tried in a throwaway git repository with a local "origin"."""
import os
import subprocess
import sys

import pytest

from scripts import wt

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows worktree tool")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "--bare", str(tmp_path / "origin.git")], check=True)
    subprocess.run(["git", "init", "-q", "-b", "nightly", str(root)], check=True)
    for k, v in (("user.name", "t"), ("user.email", "t@example.com"), ("core.autocrlf", "false")):
        wt.git(root, "config", k, v)
    wt.git(root, "remote", "add", "origin", str(tmp_path / "origin.git"))
    for path, text in ((".gitignore", ".worktrees/\n.tmp/\nnightly_logs/\nnode_modules\n"), ("a.txt", "one\n"),
                       ("FINISH_PLAN.md", "plan\n"), ("backend/app.py", "x = 1\n"), ("docs/index.html", "old\n"),
                       ("docs/driver.html", "old\n"), ("docs/assets/main.js", "old\n"), ("frontend/package.json", "{}\n")):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    wt.git(root, "add", "-A")
    wt.git(root, "commit", "-q", "-m", "start")
    (root / "frontend" / "node_modules").mkdir()
    (root / "frontend" / "node_modules" / "shared.js").write_text("shared")
    monkeypatch.setattr(wt, "ROOT", root)
    monkeypatch.setattr(wt, "build", lambda d, quiet=False: (d / "docs" / "index.html").write_text("built\n") and 0)
    monkeypatch.setattr(wt, "test", lambda d, args=(), quiet=False: 0)
    return root


def write(name, path, text):
    p = wt.folder(name) / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def test_add_commit_merge_push_remove(repo):
    wt.add("one")
    assert os.path.isjunction(wt.folder("one") / "frontend" / "node_modules")
    write("one", "b.txt", "new\n")
    write("one", "docs/index.html", "built by the agent\n")
    wt.commit("one", "Add b")
    assert "docs/index.html" not in wt.git(wt.folder("one"), "show", "--name-only", "--format=")
    wt.merge("one")
    assert (repo / "b.txt").exists() and (repo / "docs/index.html").read_text() == "built\n"
    assert wt.git(repo, "rev-parse", "nightly") == wt.git(repo, "rev-parse", "origin/nightly")
    wt.remove("one")
    assert not wt.folder("one").exists() and "plan/one" not in wt.git(repo, "branch")
    assert (repo / "frontend/node_modules/shared.js").read_text() == "shared"       # the shared packages survive


@pytest.mark.parametrize("broken", ["build", "test"])
def test_nothing_is_merged_when_the_build_or_the_tests_fail(repo, monkeypatch, broken):
    wt.add("one")
    write("one", "b.txt", "new\n")
    wt.commit("one", "Add b")
    before = wt.git(repo, "rev-parse", "nightly")
    monkeypatch.setattr(wt, broken, lambda *a, **k: 1)
    with pytest.raises(wt.Stop, match="nothing was merged"):
        wt.merge("one")
    assert wt.git(repo, "rev-parse", "nightly") == before
    with pytest.raises(wt.Stop, match="not merged"):
        wt.remove("one")


def test_the_merge_runs_every_test_file_once_and_the_ones_that_read_the_build_after_it(repo, monkeypatch):
    for name, text in (("a", "x = 1"), ("b", "root / 'docs'"), ("c", "import scan_secrets"), ("d", "y = 2")):
        p = repo / "tests" / f"test_{name}.py"
        p.parent.mkdir(exist_ok=True)
        p.write_text(text)
    ran, built = {}, []
    monkeypatch.setattr(wt, "build", lambda d, quiet=False: built.append(1) or 0)
    monkeypatch.setattr(wt, "test", lambda d, args=(), quiet=False:
                        ran.update({a: bool(built) for a in args if a.endswith(".py")}) or 0)
    assert wt.check(repo) == ""
    assert sorted(ran) == [f"tests/test_{n}.py" for n in "abcd"]
    assert ran["tests/test_b.py"] and ran["tests/test_c.py"]
    monkeypatch.setattr(wt, "test", lambda d, args=(), quiet=False: int("tests/test_a.py" in args))
    assert wt.check(repo) == "tests failed"              # a failure beside the build counts too


def test_lead_files_and_shared_files_are_refused(repo):
    wt.add("plan-edit")
    write("plan-edit", "FINISH_PLAN.md", "mine\n")
    wt.commit("plan-edit", "x")
    with pytest.raises(wt.Stop, match="only the lead"):
        wt.merge("plan-edit")
    wt.add("module", standalone=True)
    write("module", "backend/app.py", "x = 2\n")
    wt.commit("module", "x")
    with pytest.raises(wt.Stop, match="standalone"):
        wt.merge("module")


def test_at_most_three_and_two_branches_merge_one_after_the_other(repo):
    for n in ("one", "two", "three"):
        wt.add(n)
    with pytest.raises(wt.Stop, match="3 worktrees"):
        wt.add("four")
    write("one", "b.txt", "b\n")
    write("two", "c.txt", "c\n")
    write("three", "b.txt", "other\n")
    for n in ("one", "two", "three"):
        wt.commit(n, n)
    wt.merge("one")
    wt.merge("two")
    assert (repo / "b.txt").exists() and (repo / "c.txt").exists()
    with pytest.raises(wt.Stop, match="conflicts"):
        wt.merge("three")
    assert (repo / "b.txt").read_text() == "b\n"


def test_uncommitted_work_is_never_merged_over_or_removed(repo):
    wt.add("one")
    write("one", "b.txt", "new\n")
    for act in (wt.merge, wt.remove):
        with pytest.raises(wt.Stop, match="uncommitted"):
            act("one")
    wt.commit("one", "b")
    (repo / "a.txt").write_text("the lead is editing\n")
    with pytest.raises(wt.Stop, match="project folder has uncommitted"):
        wt.merge("one")


def test_npm_install_gets_its_own_packages(repo, monkeypatch):
    """Installing in a worktree must not change the packages every other worktree uses."""
    wt.add("one")
    monkeypatch.setattr(wt, "npm", lambda d, *args, quiet=False: 0)
    assert wt.main(["npm", "one", "run", "lint"]) == 0 and os.path.isjunction(wt.folder("one") / "frontend/node_modules")
    assert wt.main(["npm", "one", "install", "x"]) == 0 and not (wt.folder("one") / "frontend/node_modules").exists()
    assert (repo / "frontend/node_modules/shared.js").exists()
