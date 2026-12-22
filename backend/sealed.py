"""Encrypts a company's tracker key before it goes into the database, so a leaked database gives no usable keys.

The server secret is TRACKER_KEY_SECRET: 32 random bytes in base64. Two secrets with a comma between them: the first one
encrypts, both can read (to change the secret). Without it, or without the `cryptography` package, connecting a tracker
account is off and problem() says what to do. Docs: https://cryptography.io/en/latest/fernet/
"""
import json
import os

SETTING = "TRACKER_KEY_SECRET"
HOW = "python -c \"import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())\""


class CantOpen(Exception):
    """Sealed with another secret, damaged, or of another company. The text is safe to show."""


def _box():
    """The cipher, or ValueError with what is missing. Never says what the secret is."""
    secrets = [s.strip().replace("+", "-").replace("/", "_") for s in os.getenv(SETTING, "").split(",") if s.strip()]
    if not secrets:
        raise ValueError(f"The server has no {SETTING} yet, so a key can't be stored safely. Whoever runs the server "
                         f"makes one with: {HOW}  and adds it to the server's settings.")
    try:
        from cryptography.fernet import Fernet, MultiFernet
    except ImportError:
        raise ValueError("The server is missing the Python package \"cryptography\", so a key can't be stored safely.") from None
    try:
        return MultiFernet([Fernet(s) for s in secrets])
    except ValueError:
        raise ValueError(f"{SETTING} on the server is not a valid secret. Make a new one with: {HOW}") from None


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
