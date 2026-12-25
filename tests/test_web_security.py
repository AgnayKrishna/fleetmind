"""The security review: published passwords on a public server, the address of a visitor, lock-outs, request size, security
headers, the sales list, links with ?api=, and a phone shared by drivers. Run: AGENT_MODE=rules python -m pytest tests"""
import io
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from starlette.datastructures import Headers  # noqa: E402

from backend import app as app_module, auth, setup_import, web_security  # noqa: E402
from backend.app import app, demo  # noqa: E402


def login(user, pw, ip="203.0.113.1", c=None):
    return (c or TestClient(app)).post("/api/auth/login", json={"username": user, "password": pw}, headers={"X-Forwarded-For": ip})


# ---------------- published passwords ----------------
@pytest.mark.parametrize("name", ["PUBLIC_DEMO", "RENDER", "RAILWAY_PROJECT_ID"])
def test_published_passwords_do_not_work_on_a_public_server(monkeypatch, name):
    monkeypatch.setenv(name, "1")
    for u in auth.DEMO_USERS:
        assert login(u["username"], u["password"]).status_code == 401, u["username"]
    assert not TestClient(app).get("/api/auth/demo-accounts").json()["passwords_shown"]
    assert TestClient(app).post("/api/auth/guest").status_code == 200         # visitors still get in


def test_the_owners_own_password_works_on_a_public_server(monkeypatch):
    before = demo.store.get_user("super")["password_hash"]
    monkeypatch.setenv("PUBLIC_DEMO", "1")
    monkeypatch.setenv("FLEETMIND_PW_SUPER", "A-Real-Pass-2026")
    try:
        app_module.seed_demo_users(demo.store)
        assert login("super", "A-Real-Pass-2026").status_code == 200
        assert "super" not in auth.refused_defaults() and "admin" in auth.refused_defaults()
    finally:
        demo.store.set_password("super", before)


def test_the_super_admins_published_password_does_not_work_while_the_pc_is_shared(monkeypatch):
    default = {u["username"]: u["password"] for u in auth.DEMO_USERS}
    assert login("super", default["super"]).status_code == 200                # only on this PC
    monkeypatch.setenv("DEMO_KEY", "k")
    assert login("super", default["super"]).status_code == 401
    assert login("admin", default["admin"]).status_code == 200


# ---------------- sign-in limits ----------------
def request(headers, host="10.0.0.9"):
    return SimpleNamespace(headers=Headers(headers), client=SimpleNamespace(host=host))


def test_a_visitor_cannot_choose_their_own_address():
    forged = {"X-Forwarded-For": "1.1.1.1, 203.0.113.5"}
    assert web_security.client_ip(request(forged), {}) == "203.0.113.5"
    assert web_security.client_ip(request(forged | {"CF-Connecting-IP": "9.9.9.9"}), {"RENDER": "true"}) == "9.9.9.9"
    assert web_security.client_ip(request(forged | {"X-Real-IP": "8.8.8.8"}), {"RAILWAY_PROJECT_ID": "p"}) == "8.8.8.8"
    assert web_security.client_ip(request(forged | {"X-Mine": "7.7.7.7"}), {"CLIENT_IP_HEADER": "X-Mine"}) == "7.7.7.7"
    assert web_security.client_ip(request(forged | {"X-Real-IP": "8.8.8.8"}), {}) == "203.0.113.5"     # not from our proxy
    assert web_security.client_ip(request({}), {}) == "10.0.0.9"


def test_the_ip_limit_holds_when_the_header_is_forged(monkeypatch):
    monkeypatch.setattr(app_module, "login_limiter", auth.LoginLimiter(max_fails=3, window_s=60))
    codes = [login(f"nobody{i}", "wrong", f"192.0.2.{i}, 203.0.113.77").status_code for i in range(4)]
    assert codes == [401, 401, 401, 429]


def test_a_stranger_cannot_lock_somebody_out(monkeypatch):
    monkeypatch.setattr(app_module, "login_limiter", auth.LoginLimiter(max_fails=3, window_s=60))
    assert login("admin", "fleetmind-admin", "203.0.113.10").status_code == 200
    for i in range(4):
        login("admin", "wrong", f"192.0.2.{i}")
    assert login("admin", "fleetmind-admin", "192.0.2.50").status_code == 429       # still no guessing from many addresses
    assert login("admin", "fleetmind-admin", "203.0.113.10").status_code == 200     # where they signed in before
    for _ in range(3):
        login("admin", "wrong", "203.0.113.10")
    assert login("admin", "fleetmind-admin", "203.0.113.10").status_code == 429     # that address has its own limit


def test_an_unknown_name_costs_as_much_as_a_wrong_password(monkeypatch):
    checked = []
    real = auth.verify_password
    monkeypatch.setattr(auth, "verify_password", lambda pw, stored: checked.append(stored) or real(pw, stored))
    assert login("no-such-user", "wrong").status_code == 401 and login("admin", "wrong").status_code == 401
    assert len(checked) == 2 and checked[0].count("$") == checked[1].count("$")


def test_guest_visits_are_limited(monkeypatch):
    monkeypatch.setattr(app_module, "guest_limiter", app_module.RateLimiter(2))
    codes = [TestClient(app).post("/api/auth/guest", headers={"X-Forwarded-For": "203.0.113.20"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


@pytest.mark.parametrize("given", ["", "wrong", "\u00e9"])
def test_a_wrong_demo_key_is_refused(monkeypatch, given):
    monkeypatch.setattr(app_module, "DEMO_KEY", "right")
    c = TestClient(app)
    login("driver", "fleetmind-driver", c=c)
    assert c.post("/api/driver/action", params={"key": given}, json={}).json()["error"] == "wrong or missing demo key"
    assert c.post("/api/driver/action", params={"key": "right"}, json={}).status_code == 422


# ---------------- request size ----------------
def test_a_huge_request_is_refused_before_it_is_read():
    c = TestClient(app)
    big = b'{"username": "' + b"x" * web_security.MAX_BODY_OPEN + b'"}'
    assert c.post("/api/auth/login", content=big).status_code == 413
    read = []

    def chunks():                                        # no Content-Length
        for i in range(100):
            read.append(i)
            yield b"x" * 50_000
    assert c.post("/api/auth/login", content=chunks(), headers={"Content-Type": "application/json"}).status_code == 413
    login("driver", "fleetmind-driver", c=c)
    photo = b'{"content_b64": "' + b"x" * 6_700_000 + b'"}'          # a big photo still gets to its own check
    assert c.post("/api/driver/photo", content=photo, headers={"Content-Type": "application/json"}).status_code != 413
    assert c.post("/api/driver/photo", content=photo + b" " * 2_000_000).status_code == 413


def test_an_excel_file_with_endless_rows_is_refused():
    def sheet(n):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("xl/worksheets/sheet1.xml", '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                       "<sheetData>" + '<row><c r="A1"><v>1</v></c></row>' * n + "</sheetData></worksheet>")
        return buf.getvalue()
    assert len(setup_import.read_xlsx(sheet(1000))) == 1000
    with pytest.raises(ValueError, match="more than"):
        setup_import.read_xlsx(sheet(setup_import.MAX_SHEET_ROWS + 1))


# ---------------- headers ----------------
@pytest.mark.parametrize("path", ["/", "/driver.html", "/api/health", "/api/state", "/api/nothing", "/nothing"])
def test_every_answer_has_the_security_headers(path):
    r = TestClient(app).get(path)
    assert r.headers["X-Frame-Options"] == "DENY" and r.headers["X-Content-Type-Options"] == "nosniff"
    policy = r.headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in policy and "object-src 'none'" in policy
    script = re.search(r"script-src ([^;]*)", policy)[1]
    assert "unsafe" not in script and "http" not in script
    assert (r.headers.get("Cache-Control") == "no-store") == path.startswith("/api/")
    assert "Strict-Transport-Security" not in r.headers
    assert "Strict-Transport-Security" in TestClient(app, base_url="https://testserver").get(path).headers


def test_the_policy_allows_the_pages_own_inline_scripts(tmp_path):
    (tmp_path / "index.html").write_bytes(b"<script>\r\nlet a = 1\r\n</script>")
    policy = web_security.content_policy(tmp_path)
    (tmp_path / "index.html").write_bytes(b"<script>\nlet a = 1\n</script>")      # what the browser hashes
    assert "'sha256-" in policy and policy == web_security.content_policy(tmp_path)


def test_scripts_are_served_as_scripts():
    """With nosniff, a browser refuses a script that is sent as text/plain (some Windows PCs say so)."""
    page = TestClient(app).get("/").text
    src = re.search(r'src="\.?/?(assets/[^"]+\.js)"', page)[1]
    assert TestClient(app).get("/" + src).headers["Content-Type"].startswith("text/javascript")


def test_the_list_of_routes_is_not_public():
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert TestClient(app).get(path).status_code == 404


# ---------------- the sales list ----------------
def test_the_history_hides_the_sales_list_from_a_company():
    demo.world.add_log("GTM Agent", "Testfirma SIA (Riga): fit 8/10.", "decision")
    demo.save()

    def seen(c):
        return "Testfirma" in c.get("/api/history/decisions?limit=1000").text
    guest, admin, boss = TestClient(app), TestClient(app), TestClient(app)
    guest.post("/api/auth/guest")
    login("admin", "fleetmind-admin", c=admin)
    login("super", next(u["password"] for u in auth.DEMO_USERS if u["username"] == "super"), c=boss)
    assert (seen(guest), seen(admin), seen(boss)) == (False, False, True)


# ---------------- the pages ----------------
def node(tmp_path, code):
    script = tmp_path / "t.mjs"
    script.write_text("import assert from 'node:assert/strict'\n" + code, encoding="utf-8")
    r = subprocess.run(["node", "--experimental-strip-types", str(script)], capture_output=True, text=True, encoding="utf-8",
                       timeout=60)
    assert r.returncode == 0, r.stderr


def test_a_link_cannot_send_the_password_to_another_server(tmp_path):
    node(tmp_path, f"import {{ backendUrl as url }} from '{(ROOT / 'frontend/src/lib/backendUrl.ts').as_uri()}'" + """
    const real = 'https://fleet.example'
    assert.equal(url('?api=https://evil.example', 'fleet.example', real + '/'), real)
    assert.equal(url('?api=http://localhost:9', 'fleet.example', real), real)
    assert.equal(url('?api=https://evil.example', 'localhost', ''), '')
    assert.equal(url('?api=http://localhost@evil.example', 'localhost', ''), '')
    assert.equal(url('?api=http://localhost.evil.example', 'localhost', ''), '')
    assert.equal(url('?api=javascript://localhost/x', 'localhost', ''), '')
    assert.equal(url('?api=http://localhost:8000/', '127.0.0.1', real), 'http://localhost:8000')
    assert.equal(url('', 'localhost'), '')
    """)
    api = (ROOT / "frontend/src/lib/api.ts").read_text(encoding="utf-8")
    assert "params.get('api')" not in api and "backendUrl(location.search, location.hostname" in api


def test_a_driver_never_sends_what_another_driver_left_on_the_phone(tmp_path):
    node(tmp_path, f"import * as Q from '{(ROOT / 'frontend/src/driver/queue.ts').as_uri()}'" + """
    const now = 30 * 24 * 3600_000, p = (user, at = now) => ({ action: 'delivered', at, ...(user && { user }) })
    const q = [p('anna'), p('janis'), p(''), p('anna', 1)]
    assert.deepEqual(Q.splitQueue(q, 'janis', now), { mine: [p('janis'), p('')], others: [p('anna')] })
    assert.deepEqual(Q.splitQueue(q, 'anna', now).mine.length, 3)
    const left = await Q.sendQueue([{ ...p('anna'), job: 'J1', photos: ['a'] }], async () => 'later', async () => {}, now)
    assert.equal(left[0].user, 'anna')                      // a photo that waits stays hers
    """)
    page = (ROOT / "frontend/src/driver/DriverApp.tsx").read_text(encoding="utf-8")
    assert "splitQueue(q, username, Date.now())" in page and "{ ...p, user: username }" in page


def test_signing_out_without_a_connection_is_finished_later(tmp_path):
    """The cookie is HttpOnly, so the page can't delete it: the next visit signs out before it asks who is signed in."""
    api = (ROOT / "frontend/src/lib/api.ts").read_text(encoding="utf-8")
    api = api.replace("from './backendUrl'", f"from '{(ROOT / 'frontend/src/lib/backendUrl.ts').as_uri()}'")
    api = api.replace("from '@/i18n'", f"from '{(ROOT / 'frontend/src/i18n/index.ts').as_uri()}'")
    (tmp_path / "api.ts").write_text(api, encoding="utf-8")
    node(tmp_path, """
    const store = () => { const m = new Map(); return { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: k => m.delete(k) } }
    globalThis.localStorage = store(); globalThis.sessionStorage = store()
    globalThis.location = { search: '', hostname: 'fleet.example' }; globalThis.window = globalThis
    let online = false, cookie = true
    globalThis.fetch = async url => {
      if (!online) throw new TypeError('offline')
      if (url.endsWith('/logout')) cookie = false
      return new Response(JSON.stringify({ ok: true, user: { username: 'anna' } }), { status: cookie || url.endsWith('/logout') ? 200 : 401 })
    }
    const A = await import('./api.ts')
    await A.logout()
    assert.equal(await A.me(), null)
    online = true
    assert.equal(await A.me(), null)
    assert.equal(cookie, false)
    cookie = true                                          // signed in again
    A.setToken('t')
    assert.equal((await A.me()).username, 'anna')
    """)
