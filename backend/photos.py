"""Delivery photos from the driver's phone, kept on the server's disk.

Files go to PHOTO_DIR (default backend/photos, not in git) as <order>/<photo id>.<jpg|png|webp>. Each upload is
checked: at most MAX_BYTES, and the bytes must really be a JPEG, PNG or WebP image (the file's own signature is
read; the name or the browser's type are not trusted). At most MAX_PER_ORDER photos per order. The driver page
shrinks photos to about 1600 px JPEG before sending, so a photo is usually 150-400 kB.

Note: on Render's free plan the disk is wiped on every redeploy or restart, so photos don't last there. A paid
persistent disk (mounted at PHOTO_DIR) or object storage would be needed for real use.
"""
import base64
import os
import re
import secrets
from pathlib import Path

MAX_BYTES = 5_000_000
MAX_PER_ORDER = 10
TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
_ORDER = re.compile(r"[A-Za-z0-9-]{1,16}")
_PHOTO = re.compile(r"[0-9a-f]{16}")


def photo_dir():
    return Path(os.getenv("PHOTO_DIR") or Path(__file__).resolve().parent / "photos")


def kind_of(data):
    """'jpg' | 'png' | 'webp' from the file's first bytes, or None."""
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def decode(content_b64):
    """(bytes, kind) or raises ValueError with a message for the driver."""
    s = str(content_b64 or "")
    if s.startswith("data:"):
        s = s.split(",", 1)[-1]                       # "data:image/jpeg;base64,...."
    if len(s) > MAX_BYTES * 4 // 3 + 16:
        raise ValueError(f"the photo is too big (at most {MAX_BYTES // 1_000_000} MB)")
    try:
        data = base64.b64decode(s, validate=True)
    except (ValueError, TypeError):
        raise ValueError("the photo didn't arrive in one piece; try again")
    if not data:
        raise ValueError("the photo is empty")
    if len(data) > MAX_BYTES:
        raise ValueError(f"the photo is too big (at most {MAX_BYTES // 1_000_000} MB)")
    kind = kind_of(data)
    if not kind:
        raise ValueError("only photos (JPEG, PNG or WebP) can be sent")
    return data, kind


def save(order_id, data, kind):
    """Write the file; returns the photo id."""
    if not _ORDER.fullmatch(order_id or ""):
        raise ValueError("bad order id")
    pid = secrets.token_hex(8)
    folder = photo_dir() / order_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{pid}.{kind}").write_bytes(data)
    return pid


def load(order_id, photo_id, kind):
    """(bytes, media type) or None. Ids are checked, so a path can't leave PHOTO_DIR."""
    if not _ORDER.fullmatch(order_id or "") or not _PHOTO.fullmatch(photo_id or "") or kind not in TYPES:
        return None
    path = photo_dir() / order_id / f"{photo_id}.{kind}"
    try:
        return path.read_bytes(), TYPES[kind]
    except OSError:
        return None
