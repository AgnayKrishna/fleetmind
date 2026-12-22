"""Security before a merge into main: demo passwords from the environment, no passwords on the public login
page, a login rate limit and the secret scanner. Run: AGENT_MODE=rules python -m pytest tests"""
import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import scan_secrets  # noqa: E402
from backend import app as app_module, auth  # noqa: E402
from backend.app import app  # noqa: E402
from backend.db import Store  # noqa: E402

# Built at run time so this file itself never contains anything that looks like a real key.
FAKE_KEY = "sk-" + "ant-" + "api03-" + "Q7x9" * 10
FAKE_TELEGRAM = "123456789:" + "AAH" + "k3Zp" * 8


# ---------------- passwords from the environment ----------------
def test_password_env_names():
    assert auth.password_env("admin") == "FLEETMIND_PW_ADMIN"
    assert auth.password_env("driver2") == "FLEETMIND_PW_DRIVER2"


def test_environment_password_wins_and_the_default_stays_local():
    admin = next(u for u in auth.DEMO_USERS if u["username"] == "admin")
    assert auth.demo_password(admin, env={}) == ("fleetmind-admin", False)
    assert auth.demo_password(admin, env={"FLEETMIND_PW_ADMIN": "  Long-Real-Pass-42 "}) == ("Long-Real-Pass-42", True)
    assert auth.demo_password(admin, env={"FLEETMIND_PW_ADMIN": "   "}) == ("fleetmind-admin", False)


def test_changing_the_environment_password_changes_the_saved_one():
    st = Store(f"sqlite:///{Path(tempfile.mkdtemp(prefix='fm-sec-')) / 't.db'}")
    assert app_module.seed_demo_users(st, env={}) == []
    hashed = st.get_user("admin")["password_hash"]
    assert auth.verify_password("fleetmind-admin", hashed)
    assert app_module.seed_demo_users(st, env={"FLEETMIND_PW_ADMIN": "New-Pass-2026"}) == ["admin"]
    hashed = st.get_user("admin")["password_hash"]
    assert auth.verify_password("New-Pass-2026", hashed) and not auth.verify_password("fleetmind-admin", hashed)
    assert app_module.seed_demo_users(st, env={"FLEETMIND_PW_ADMIN": "New-Pass-2026"}) == []     # no change, no rehash
    assert auth.verify_password("fleetmind-employee", st.get_user("employee")["password_hash"])  # others untouched


# ---------------- login page ----------------
def test_login_page_shows_local_default_passwords_only_when_not_public(monkeypatch):
    monkeypatch.delenv("PUBLIC_DEMO", raising=False)
    d = TestClient(app).get("/api/auth/demo-accounts").json()
    assert d["passwords_shown"] and all(a.get("password") for a in d["accounts"])


@pytest.mark.parametrize("value", ["1", "true", "YES", "on"])
def test_public_demo_hides_every_password(monkeypatch, value):
    monkeypatch.setenv("PUBLIC_DEMO", value)
    d = TestClient(app).get("/api/auth/demo-accounts").json()
    assert d["accounts"] and d["guest"] and not d["passwords_shown"]
    assert all("password" not in a for a in d["accounts"])
    assert "fleetmind-" not in str(d)


def test_a_password_set_in_the_environment_is_never_shown(monkeypatch):
    monkeypatch.delenv("PUBLIC_DEMO", raising=False)
    monkeypatch.setenv("FLEETMIND_PW_ADMIN", "Real-Secret-Pass-9")
    d = TestClient(app).get("/api/auth/demo-accounts").json()
    by = {a["username"]: a for a in d["accounts"]}
    assert "password" not in by["admin"] and by["employee"]["password"] == "fleetmind-employee"
    assert "Real-Secret-Pass-9" not in str(d)


def test_login_page_handles_missing_passwords():
    from tests.test_frontend import bundle
    _, js = bundle()
    assert "type the password you were given" in js


# ---------------- login rate limit ----------------
@pytest.fixture
def limiter(monkeypatch):
    lim = auth.LoginLimiter(max_fails=3, window_s=60)
    monkeypatch.setattr(app_module, "login_limiter", lim)
    return lim


def login(c, user, pw, ip):
    return c.post("/api/auth/login", json={"username": user, "password": pw}, headers={"X-Forwarded-For": ip})


def test_too_many_failed_logins_from_one_ip_are_refused(limiter):
    c = TestClient(app)
    for _ in range(3):
        assert login(c, "admin", "wrong", "203.0.113.5").status_code == 401
    r = login(c, "admin", "fleetmind-admin", "203.0.113.5")          # even the right password waits
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0 and "try again" in r.json()["error"]
    assert login(c, "employee", "fleetmind-employee", "203.0.113.5").status_code == 429   # the IP is blocked
    assert login(c, "employee", "fleetmind-employee", "198.51.100.7").status_code == 200  # another IP is fine


def test_guessing_one_account_from_many_ips_is_refused(limiter):
    c = TestClient(app)
    for i in range(3):
        assert login(c, "admin", "wrong", f"192.0.2.{i}").status_code == 401
    assert login(c, "ADMIN", "fleetmind-admin", "192.0.2.99").status_code == 429   # per username, any case
    assert login(c, "employee", "fleetmind-employee", "192.0.2.99").status_code == 200


def test_good_logins_never_count(limiter):
    c = TestClient(app)
    for _ in range(10):
        assert login(c, "admin", "fleetmind-admin", "203.0.113.9").status_code == 200


def test_the_window_slides():
    lim = auth.LoginLimiter(max_fails=2, window_s=60)
    lim.failed("1.1.1.1", "admin", now=1000)
    lim.failed("1.1.1.1", "admin", now=1010)
    assert lim.retry_after("1.1.1.1", "x", now=1020) == 41
    assert lim.retry_after("2.2.2.2", "admin", now=1020) == 41
    assert lim.retry_after("1.1.1.1", "admin", now=1061) == 0


# ---------------- secret scanner ----------------
def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


def make_repo(files_by_commit):
    repo = Path(tempfile.mkdtemp(prefix="fm-scan-"))
    git(repo, "init", "-q")
    for files in files_by_commit:
        for name, text in files.items():
            p = repo / name
            if text is None:
                git(repo, "rm", "-q", name)
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
            git(repo, "add", name)
        git(repo, "commit", "-q", "-m", "c", "--allow-empty")
    return repo


def run_scan(repo):
    out = io.StringIO()
    code = scan_secrets.report(scan_secrets.scan_repo(str(repo)), out=out)
    return code, out.getvalue()


def test_scanner_finds_a_key_deleted_from_history_without_printing_it():
    repo = make_repo([{"config.py": f'ANTHROPIC = "{FAKE_KEY}"\n', "bot.txt": f"token {FAKE_TELEGRAM}\n"},
                      {"config.py": 'ANTHROPIC = os.getenv("ANTHROPIC_API_KEY")\n', "bot.txt": None}])
    code, text = run_scan(repo)
    assert code == 1
    assert "Anthropic API key" in text and "Telegram bot token" in text and "old version" in text
    assert FAKE_KEY not in text and FAKE_TELEGRAM not in text and FAKE_KEY[:12] not in text
    assert scan_secrets.fingerprint(FAKE_KEY) in text


def test_every_kind_of_secret_is_found():
    """One made-up value per kind, built here so this file holds nothing that looks real."""
    a = "aB3dE5gH7" * 5
    values = {"Anthropic API key": FAKE_KEY, "OpenAI-style API key": "sk-" + a[:36], "AWS access key id": "AKIA" + "Q7X9" * 4,
              "GitHub token": "gh" + "p_" + a[:36], "Slack token": "xox" + "b-" + a[:20], "Google API key": "AI" + "za" + a[:35],
              "Telegram bot token": FAKE_TELEGRAM, "Private key": "-----BEGIN RSA " + "PRIVATE KEY-----",
              "Database URL with a password": "postgres" + "ql://user:" + "s3cr3tpw" + "@host/db",
              "Map / routing API key": "TOMTOM_" + "API_KEY=" + a[:32],
              "Secret in an assignment": "my_pass" + "word = '" + "hunter2!x9" + "'"}
    assert set(values) == {kind for kind, _ in scan_secrets.PATTERNS}
    for kind, value in values.items():
        assert kind in {k for _, k, _ in scan_secrets.scan_text(f"first line\nx {value} y\n")}, kind


def test_scanner_reports_a_committed_env_file_without_opening_it():
    repo = make_repo([{".env": f"ANTHROPIC_API_KEY={FAKE_KEY}\n", ".env.example": "ANTHROPIC_API_KEY=\n"}])
    result = scan_secrets.scan_repo(str(repo))
    assert ".env (tracked now)" in result["env_files"]
    assert any(e.startswith(".env (in history, blob ") for e in result["env_files"])
    assert not any(".env.example" in e for e in result["env_files"])
    assert not result["findings"]                     # the .env contents were never scanned (never opened)
    code, text = run_scan(repo)
    assert code == 1 and FAKE_KEY not in text and "rotate every key" in text


def test_scanner_is_quiet_on_a_clean_repo_and_the_demo_defaults():
    repo = make_repo([{"auth.py": 'DEMO = {"password": "fleetmind-admin"}\nKEY = os.getenv("TOMTOM_API_KEY", "")\n',
                       "style.css": '.a { --token: "--ly-h1-xl"; }\n'}])
    assert run_scan(repo)[0] == 0


def test_this_repo_has_no_secrets():
    """The real check before a merge into main: nothing in the files or the history looks like a secret."""
    code, text = run_scan(ROOT)
    assert code == 0, text
