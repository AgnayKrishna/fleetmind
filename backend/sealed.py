"""Encrypts a company's tracker key before it goes into the database, so a leaked database gives no usable keys.

The server secret is TRACKER_KEY_SECRET: 32 random bytes in base64. Two secrets with a comma between them: the first one
encrypts, both can read (to change the secret). Without it, or without the `cryptography` package, connecting a tracker
account is off: the company admin is told to ask FleetMind, and the server's log says what is missing (once). How to make
the secret: DEPLOY.md, GPS trackers. Docs: https://cryptography.io/en/latest/fernet/
"""
import json
import logging
import os

SETTING = "TRACKER_KEY_SECRET"
ASK = "The server isn't ready to keep a key safely, so a GPS account can't be connected yet. Ask FleetMind support."
log = logging.getLogger(__name__)
_logged = set()


def _not_ready(why, level=logging.ERROR):
    if why not in _logged:
        _logged.add(why)
        log.log(level, "GPS accounts can't be connected: %s (see GPS trackers in DEPLOY.md)", why)
    return ValueError(ASK)


class CantOpen(Exception):
    """Sealed with another secret, damaged, or of another company. The text is safe to show."""


def _box():
    """The cipher, or ValueError with what to tell a company admin."""
    secrets = [s.strip().replace("+", "-").replace("/", "_") for s in os.getenv(SETTING, "").split(",") if s.strip()]
    if not secrets:
        raise _not_ready(f"{SETTING} is not set", logging.WARNING)       # fine on a server without Mapon
    try:
        from cryptography.fernet import Fernet, MultiFernet
    except ImportError:
        raise _not_ready("the Python package cryptography is not installed") from None
    try:
        return MultiFernet([Fernet(s) for s in secrets])
    except ValueError:
        raise _not_ready(f"{SETTING} is not a valid secret") from None


def problem():
    """What is missing on the server, in plain words, or None."""
    try:
        _box()
    except ValueError as e:
        return str(e)


def seal(company, provider, key):
    """The company goes inside, so a row copied to another company can't be opened there."""
    return _box().encrypt(json.dumps([company, provider, key]).encode()).decode()


def unseal(company, provider, text):
    failed = "The saved key can't be read with this server's secret. Disconnect and enter the key again."
    try:
        box = _box()
    except ValueError as e:
        raise CantOpen(str(e)) from None
    try:
        c, p, key = json.loads(box.decrypt(text.encode()))
    except Exception:  # noqa: BLE001 - InvalidToken or anything else: the reason must not carry the data
        raise CantOpen(failed) from None
    if (c, p) != (company, provider):
        raise CantOpen(failed)
    return key
