"""Shared pytest setup: rules mode and a throwaway SQLite database, so tests never touch backend/fleetmind.db."""
import os
import tempfile
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
for _k in ("TOMTOM_API_KEY", "HERE_API_KEY", "ANTHROPIC_API_KEY", "ROUTING_PROVIDER", "TELEGRAM_ENABLED",
           "TELEGRAM_BOT_TOKEN", "TELEGRAM_WEBHOOK_SECRET", "TELEGRAM_BOT_USERNAME", "TRACKER_KEY_SECRET",
           "TRACKER_GATEWAY_SECRET"):
    os.environ.pop(_k, None)          # tests never call paid APIs; they mock them
os.environ.setdefault("LOGIN_FAILS_PER_WINDOW", "1000")   # tests sign in a lot; test_security checks the limit
os.environ.setdefault("GUEST_LOGINS_PER_MIN", "100000")
for _k in ("PUBLIC_DEMO", "DEMO_KEY", "RENDER", "RAILWAY_PROJECT_ID", "CLIENT_IP_HEADER"):
    os.environ.pop(_k, None)
for _k in [k for k in os.environ if k.startswith("FLEETMIND_PW_")]:
    os.environ.pop(_k)            # tests use the local default demo passwords
# Always a throwaway database and GTM state file, even if the shell sets DATABASE_URL or GTM_STATE.
# Each test run gets its own temporary folder, so backend/fleetmind.db and backend/gtm_state.json
# (the saved local state, and a running local server's files) can never affect the tests.
_TMP = Path(tempfile.mkdtemp(prefix="fleetmind-test-"))
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP / 'test.db'}"
os.environ["GTM_STATE"] = str(_TMP / "gtm_state.json")
os.environ["GTM_LEADS"] = str(_TMP / "gtm_leads.json")          # not there: tests use the made-up companies
os.environ["GTM_DRAFTS"] = str(_TMP / "gtm_drafts.json")
os.environ["ROUTE_CACHE"] = str(_TMP / "route_cache.json")      # saved OSRM routes: never the real file
os.environ["PHOTO_DIR"] = str(_TMP / "photos")                    # delivery photos: never the real folder

import pytest  # noqa: E402

from backend import auth  # noqa: E402

auth._ITER = 1000                     # tests sign in a lot; test_auth checks the real number in the source


@pytest.fixture(autouse=True, scope="session")
def _never_the_real_database():
    """Fail loudly if the app's store opened anything but the throwaway database."""
    from backend import db
    from backend.app import store
    path = Path(store.engine.url.database).resolve()
    assert path.parent == _TMP.resolve(), path
    assert path != Path(db.DEFAULT_URL.removeprefix("sqlite:///")).resolve(), path
    yield


@pytest.fixture(autouse=True)
def _the_background_simulation_stands_still():
    """The app's own thread moves the shared world every 0.5 s. If it runs during a test it can dispatch the order
    a test has just freed, or load a truck between two checks (that made two tests fail now and then). So it is
    paused for every test: time only moves when the test calls world.tick() or team.periodic() itself."""
    from backend.app import world
    with world.lock:
        world.paused = True
    yield


@pytest.fixture(scope="session")
def pg_server():
    """A real PostgreSQL in a temporary folder (requirements-dev.txt), or the one in TEST_POSTGRES_URL."""
    given = os.getenv("TEST_POSTGRES_URL")
    if given:
        yield given
        return
    pgserver = pytest.importorskip("pixeltable_pgserver")
    server = pgserver.get_server(tempfile.mkdtemp(prefix="fm-pg-"))
    yield server.get_uri()
    server.cleanup()


@pytest.fixture
def pg_url(pg_server):
    """A new, empty PostgreSQL database for one test."""
    import uuid

    from sqlalchemy import create_engine, make_url, text

    from backend.migrate import normal_url
    base, name = make_url(normal_url(pg_server)), f"fm_{uuid.uuid4().hex[:12]}"
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    with admin.connect() as con:
        con.execute(text(f"CREATE DATABASE {name}"))
    yield base.set(database=name).render_as_string(hide_password=False)
    with admin.connect() as con:
        con.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    admin.dispose()
