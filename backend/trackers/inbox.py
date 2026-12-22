"""Signed batches of readings between the Teltonika gateway and FleetMind. Pure functions, used by both sides.

The gateway sends JSON {"v": 1, "device": "<imei>", "readings": [...]} with two headers: the time in seconds, and
"sha256=" + HMAC-SHA256 over "<time>." + body with the shared secret. A copy of an old request is refused after
MAX_SKEW_S; within that time it can do no harm, because a Track and the table ignore the same (device, time) twice.
"""
import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from datetime import datetime

from .base import Reading, number

TIME_HEADER = "X-FleetMind-Timestamp"
SIGN_HEADER = "X-FleetMind-Signature"
MAX_SKEW_S = 300
MAX_BODY = 200_000          # a full packet of 255 records is about 60 kB
MAX_READINGS = 255          # what one Teltonika packet can hold
MIN_SECRET = 32
_LIMITS = {"lat": (-90, 90), "lon": (-180, 180), "speed_kmh": (0, 1000), "heading": (0, 360), "fuel_l": (0, 5000),
           "fuel_pct": (0, 100), "odometer_km": (0, 5_000_000)}


class BadSignature(Exception):
    """Not from our gateway, or too old: answer 401."""


class BadBatch(ValueError):
    """Signed, but not a batch: answer 422."""


@dataclass(frozen=True)
class Batch:
    device_id: str
    readings: list
    skipped: int            # readings that made no sense; the rest is used, or the device would resend forever


def good_secret(secret):
    return isinstance(secret, str) and len(secret) >= MIN_SECRET


def sign(secret, timestamp, body):
    return "sha256=" + hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def headers(secret, body, now_s):
    ts = str(int(now_s))
    return {TIME_HEADER: ts, SIGN_HEADER: sign(secret, ts, body), "Content-Type": "application/json"}


def verify(secret, timestamp, signature, body, now_s):
    """Raises BadSignature unless body was signed with secret within the last MAX_SKEW_S. Call it on the raw body
    before reading it. now_s: seconds since 1970."""
    if not good_secret(secret):
        raise BadSignature(f"the gateway secret is not set, or shorter than {MIN_SECRET} characters")
    if len(body) > MAX_BODY:
        raise BadSignature("too big")
    if not re.fullmatch(r"[0-9]{1,12}", timestamp or "") or abs(now_s - int(timestamp)) > MAX_SKEW_S:
        raise BadSignature("too old, or a clock is wrong")
    if not hmac.compare_digest(sign(secret, timestamp, body).encode(), (signature or "").encode("utf-8", "replace")):
        raise BadSignature("wrong signature")


def pack(device_id, readings):
    """The JSON body for a batch. Values the device doesn't give are left out."""
    rows = []
    for r in readings:
        row = {k: getattr(r, k) for k in _LIMITS if getattr(r, k) is not None}
        if r.ignition is not None:
            row["ignition"] = r.ignition
        rows.append({"at": r.at.isoformat(), "fix": r.fix, **row})
    return json.dumps({"v": 1, "device": device_id, "readings": rows}, separators=(",", ":")).encode()


def parse_batch(body):
    """Body bytes -> Batch, or BadBatch. Call verify first."""
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict) or data.get("v") != 1:
        raise BadBatch("not a batch of readings")
    device, rows = data.get("device"), data.get("readings")
    if not isinstance(device, str) or not re.fullmatch(r"[0-9]{15}", device):
        raise BadBatch("no device id")
    if not isinstance(rows, list) or len(rows) > MAX_READINGS:
        raise BadBatch(f"readings must be a list of at most {MAX_READINGS}")
    good = [r for r in (_reading(device, row) for row in rows) if r]
    return Batch(device, good, len(rows) - len(good))


def _reading(device, row):
    """One row as a Reading, or None. A value out of range becomes "not said"; without a time the row is useless."""
    if not isinstance(row, dict):
        return None
    values = {k: number(row.get(k), *lim) for k, lim in _LIMITS.items()}
    try:
        return Reading(device, datetime.fromisoformat(row.get("at")), **values, fix=row.get("fix") is True,
                       ignition=row["ignition"] if isinstance(row.get("ignition"), bool) else None)
    except (TypeError, ValueError, OverflowError):
        return None
