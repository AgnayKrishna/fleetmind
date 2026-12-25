"""Delivery photos from the driver's phone, kept in the private bucket, or on the server's disk when none is set.

The bucket is set with S3_ENDPOINT, S3_REGION, S3_BUCKET, S3_KEY_ID and S3_SECRET (see storage.py). There a photo is
photos/<company>/<order>/<photo id>.<jpg|png|webp>; on the disk the same under PHOTO_DIR (default backend/photos, not in
git). Each upload is checked: at most MAX_BYTES, and the bytes must really be a JPEG, PNG or WebP image (the file's own
signature is read; the name or the browser's type are not trusted). At most MAX_PER_ORDER photos per order. The driver
page shrinks photos to about 1600 px JPEG before sending, so a photo is usually 150-400 kB.

Photos from before the bucket are still found on the disk. To move them:

    python -m backend.photos move          shows what would move, changes nothing
    python -m backend.photos move --yes    moves them; a local file is deleted only after its copy was read back

Note: on Render's free plan the disk is wiped on every redeploy or restart, so real use needs the bucket.
"""
import base64
import logging
import os
import re
import secrets
import shutil
import sys
from pathlib import Path

from starlette.exceptions import HTTPException

from . import storage
from .db import DEFAULT_COMPANY

log = logging.getLogger(__name__)
MAX_BYTES = 5_000_000
MAX_PER_ORDER = 10
TYPES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}
_ORDER = re.compile(r"[A-Za-z0-9-]{1,16}")
_PHOTO = re.compile(r"[0-9a-f]{16}")
_COMPANY = re.compile(r"[a-z0-9-]{1,64}")


class PhotoStoreError(HTTPException):
    """The photo store doesn't work now. As an HTTP error, so a route that doesn't catch it still answers "not saved":
    the driver page then shows "Photo not sent"."""

    def __init__(self, text):
        super().__init__(502, text)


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


def _store():
    return storage.open_store("photos", photo_dir())


def _name(company, order_id, photo_id, kind):
    """The file's name in the store, or None if any part is not what we make ourselves."""
    if not _ORDER.fullmatch(order_id or "") or not _PHOTO.fullmatch(photo_id or "") or kind not in TYPES \
            or not _COMPANY.fullmatch(company or ""):
        return None
    return f"{company}/{order_id}/{photo_id}.{kind}"


def _on_disk(company, name):
    """The local file, also one from before companies existed (without the company's folder), or None."""
    places = [photo_dir() / name] + ([photo_dir() / name.split("/", 1)[1]] if company == DEFAULT_COMPANY else [])
    for path in places:
        try:
            return path.read_bytes()
        except OSError:
            continue
    return None


def save(company, order_id, data, kind):
    """Save the photo; returns its id. PhotoStoreError: it was NOT saved."""
    pid = secrets.token_hex(8)
    name = _name(company, order_id, pid, kind)
    if not name:
        raise ValueError("bad order id")
    try:
        _store().put(name, data, TYPES[kind])
    except storage.StorageError as e:
        log.error("a delivery photo was not saved: %s", e)
        raise PhotoStoreError("the photo was not saved, try again in a moment") from None
    return pid


def save_for(store, order_id, data, kind):
    """save() for a company of which the photo may arrive too late: disabled or deleted in the meantime, it is deleted
    again. Checked after the file is there: a deletion that starts later finds it."""
    pid = save(store.company, order_id, data, kind)
    if not store.is_active():
        try:
            delete(store.company, order_id, pid, kind)
        except storage.StorageError as e:
            log.error("a photo of a company that isn't active could not be deleted: %s", e)
        raise PhotoStoreError("the photo was not saved, try again in a moment")
    return pid


def load(company, order_id, photo_id, kind):
    """(bytes, media type) or None. Ids are checked, so a path can't leave the photo store. PhotoStoreError: the bucket
    doesn't answer, so nobody knows whether the photo is there."""
    name = _name(company, order_id, photo_id, kind)
    if not name:
        return None
    try:
        store = _store()
        data = _on_disk(company, name)          # first: a photo leaves the disk only once it is in the bucket
        if data is None and store.kind == "bucket":
            data = store.get(name)
    except storage.StorageError as e:
        log.error("a delivery photo could not be read: %s", e)
        raise PhotoStoreError("the photo can't be opened now, try again in a moment") from None
    return None if data is None else (data, TYPES[kind])


def link(company, order_id, photo_id, kind, seconds=storage.LINK_S):
    """An address that opens this photo for a few minutes, or None when load() has to send it (no bucket, or the photo is
    still on the disk). It doesn't check that the photo exists. Only for someone who may see the order; never log it."""
    name = _name(company, order_id, photo_id, kind)
    if not name:
        return None
    try:
        store = _store()
        return None if store.kind == "disk" or _on_disk(company, name) is not None else store.link(name, seconds)
    except storage.StorageError as e:
        log.error("no link to a delivery photo: %s", e)
        raise PhotoStoreError("the photo can't be opened now, try again in a moment") from None


def delete(company, order_id, photo_id, kind):
    """Delete one photo, in the bucket and on the disk. storage.StorageError: it may still be there."""
    name = _name(company, order_id, photo_id, kind)
    if not name:
        return
    disk = storage.Disk(photo_dir())
    for path in [name] + ([name.split("/", 1)[1]] if company == DEFAULT_COMPANY else []):
        disk.delete(path)
    store = _store()
    if store.kind == "bucket":
        store.delete(name)


def delete_company(company):
    """Delete every photo of a company that is being deleted; returns how many files. Never of the first company, whose old
    photos have no folder of their own. storage.StorageError: some may still be there."""
    if not _COMPANY.fullmatch(company or "") or company == DEFAULT_COMPANY:
        raise ValueError("not a company whose photos can be deleted")
    store, folder, n = _store(), photo_dir() / company, 0
    if store.kind == "bucket":
        n = store.delete_all(f"{company}/")
    if folder.is_dir():
        n += sum(p.is_file() for p in folder.rglob("*"))
        try:
            shutil.rmtree(folder)                     # also a half-written file, which a list leaves out
        except OSError as e:
            raise storage.StorageError(f"the server's disk: could not delete ({type(e).__name__})") from None
    return n


def move(go=False):
    """Move the photos on the disk to the bucket: {"moved" or "to move", "bytes", "skipped", "failed"}. Safe to repeat
    and to stop halfway. skipped: files that are no delivery photo; they stay where they are."""
    store = _store()
    if store.kind != "bucket":
        raise storage.NotConfigured("no bucket is set (S3_ENDPOINT, S3_REGION, S3_BUCKET, S3_KEY_ID, S3_SECRET)")
    root, n = photo_dir(), {"moved" if go else "to move": 0, "bytes": 0, "skipped": 0, "failed": 0}
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        parts = path.relative_to(root).parts
        if len(parts) == 2:
            parts = (DEFAULT_COMPANY, *parts)             # from before companies existed
        name = _name(parts[0], parts[1], path.stem, path.suffix[1:]) if len(parts) == 3 else None
        try:
            data = path.read_bytes() if name else b""
            if not name or kind_of(data) != path.suffix[1:]:
                n["skipped"] += 1
                continue
            if go:
                there = store.get(name)
                if there is None:
                    store.put(name, data, TYPES[path.suffix[1:]])
                    there = store.get(name)
                if there != data:                        # another photo has this name, or it came back damaged
                    n["failed"] += 1
                    continue
                path.unlink()
        except (storage.StorageError, OSError) as e:
            log.error("a photo stays on the disk: %s", e if isinstance(e, storage.StorageError) else type(e).__name__)
            n["failed"] += 1
            continue
        n["moved" if go else "to move"] += 1
        n["bytes"] += len(data)
    return n


def main(argv):
    if argv not in (["move"], ["move", "--yes"]):
        print("python -m backend.photos move [--yes]")
        return 2
    try:
        n = move(go="--yes" in argv)
    except storage.StorageError as e:
        print(f"nothing was moved: {e}")
        return 1
    print(", ".join(f"{k}: {v}" for k, v in n.items()))
    if "to move" in n:
        print("this was only a check; to move them: python -m backend.photos move --yes")
    return 1 if n["failed"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
