"""Shared pytest setup: rules mode and a throwaway SQLite database, so tests never touch backend/fleetmind.db."""
import os
import tempfile
from pathlib import Path

os.environ["AGENT_MODE"] = "rules"
os.environ["FLEETMIND_NO_DOTENV"] = "1"
for _k in ("TOMTOM_API_KEY", "HERE_API_KEY", "ANTHROPIC_API_KEY", "ROUTING_PROVIDER", "TELEGRAM_ENABLED",
           "TELEGRAM_BOT_TOKEN", "TELEGRAM_WEBHOOK_SECRET"):
    os.environ.pop(_k, None)          # tests never call paid APIs; they mock them
os.environ.setdefault("LOGIN_FAILS_PER_WINDOW", "1000")   # tests sign in a lot; test_security checks the limit
os.environ.pop("PUBLIC_DEMO", None)
for _k in [k for k in os.environ if k.startswith("FLEETMIND_PW_")]:
    os.environ.pop(_k)            # tests use the local default demo passwords
os.environ.setdefault("DATABASE_URL", f"sqlite:///{Path(tempfile.mkdtemp(prefix='fleetmind-test-')) / 'test.db'}")
