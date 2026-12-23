"""A small private file store: an S3-compatible bucket (Cloudflare R2, Backblaze B2, Scaleway, AWS, ...), or a folder on
the server's disk when no bucket is set.

    S3_ENDPOINT   https://<account>.eu.r2.cloudflarestorage.com | https://s3.<region>.backblazeb2.com |
                  https://s3.fr-par.scw.cloud | https://s3.eu-north-1.amazonaws.com
    S3_REGION     "auto" for R2, otherwise the region in the address
    S3_BUCKET, S3_KEY_ID, S3_SECRET

All five or none: a half-filled set is an error, never a silent fall back to the disk. The bucket itself must be private;
"python -m backend.storage check" tries everything out, also that a stranger can't read a file.

Each user of this module opens its own area (open_store("photos", ...)) and can't name a file outside it. Requests are
signed here (AWS Signature Version 4, about 25 lines, tested with Amazon's own examples) and sent with httpx, instead of
adding boto3 for five simple calls. Errors never hold a key, a signature or a file name.

Docs: https://docs.aws.amazon.com/AmazonS3/latest/API/sig-v4-header-based-auth.html (signature)
      https://docs.aws.amazon.com/AmazonS3/latest/API/sigv4-query-string-auth.html (signed links)
      https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectsV2.html
      https://developers.cloudflare.com/r2/api/s3/api/
      https://www.backblaze.com/docs/cloud-storage-call-the-s3-compatible-api
"""
import hashlib
import hmac
import logging
import os
import re
import secrets
import sys
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx

logging.getLogger("httpx").setLevel(logging.WARNING)       # at INFO it writes every address, so also signed links
TIMEOUT = httpx.Timeout(20, connect=5)
TRIES = 3
WAIT_S = 0.5               # before the second try; twice as long before the third
LINK_S, LINK_MAX_S = 300, 3600
FIELDS = ("ENDPOINT", "REGION", "BUCKET", "KEY_ID", "SECRET")
TRANSPORT = None           # tests: an httpx transport instead of the network
_PART = r"[A-Za-z0-9_-](?:[A-Za-z0-9._-]{0,126}[A-Za-z0-9_-])?"      # no "..", hidden files or dot at the end
_NAME = re.compile(rf"{_PART}(?:/{_PART}){{0,7}}")


class StorageError(Exception):
    """A file could not be saved, read or deleted. The text is safe to log and to show."""


class NotConfigured(StorageError):
    """The bucket settings are incomplete or wrong."""


class BadName(StorageError, ValueError):
    """Not a file name this store accepts."""


@dataclass(frozen=True)
class Item:
    name: str
    size: int


@dataclass(frozen=True)
class Config:
    endpoint: str
    region: str
    bucket: str
    key_id: str = field(repr=False)
    secret: str = field(repr=False)


def config(start="S3_"):
    """The bucket settings, None if there are none at all, NotConfigured if some are missing or wrong."""
    got = {f: os.getenv(start + f, "").strip() for f in FIELDS}
    if not any(got.values()):
        return None
    if missing := [start + f for f in FIELDS if not got[f]]:
        raise NotConfigured(f"the file bucket is only half set up: {', '.join(missing)} missing")
    url = urlsplit(got["ENDPOINT"])
    local = url.hostname in ("localhost", "127.0.0.1")
    if not url.hostname or url.scheme != "https" and not (local and url.scheme == "http") or url.path.strip("/") \
            or url.query or url.username:
        raise NotConfigured(f"{start}ENDPOINT must look like https://s3.example.com, without the bucket name")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", got["BUCKET"]):
        raise NotConfigured(f"{start}BUCKET is not a bucket name")
    if not re.fullmatch(r"[a-z0-9-]{1,40}", got["REGION"]):
        raise NotConfigured(f"{start}REGION is not a region name")
    return Config(f"{url.scheme}://{url.netloc}", got["REGION"], got["BUCKET"], got["KEY_ID"], got["SECRET"])


def open_store(area, folder, conf=None):
    """The files of one area: "<area>/..." in the bucket, or `folder` on the disk when no bucket is set."""
    conf = conf or config()
    return Bucket(conf, area) if conf else Disk(folder)


def _name(name):
    if not isinstance(name, str) or len(name) > 512 or not _NAME.fullmatch(name):
        raise BadName("bad file name")
    return name


def _prefix(prefix, empty=False):
    """A folder: "a/" or "a/b/". Everything ("") only for listing."""
    if empty and prefix == "":
        return prefix
    if not isinstance(prefix, str) or not prefix.endswith("/"):
        raise BadName("bad folder name")
    return _name(prefix[:-1]) + "/"


# ---------- the disk ----------
class Disk:
    kind = "disk"

    def __init__(self, folder):
        self.folder = Path(folder)

    def _error(self, what, e):
        return StorageError(f"the server's disk: could not {what} ({type(e).__name__}, {e.errno})")

    def put(self, name, data, content_type=None):
        """data: bytes, or the Path of a file. The file appears under its name only when all of it is written."""
        path = self.folder / _name(name)
        tmp = path.with_name(f".{secrets.token_hex(8)}.part")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                with open(tmp, "xb") as out:
                    if isinstance(data, Path):
                        with open(data, "rb") as f:
                            while block := f.read(1 << 20):
                                out.write(block)
                    else:
                        out.write(data)
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(tmp, path)
            finally:
                tmp.unlink(missing_ok=True)
        except OSError as e:
            raise self._error("save", e) from None

    def get(self, name):
        """The bytes, or None if there is no such file."""
        try:
            return (self.folder / _name(name)).read_bytes()
        except (FileNotFoundError, NotADirectoryError):
            return None
        except OSError as e:
            raise self._error("read", e) from None

    def fetch(self, name, to):
        """Like get, for big files: written to the Path `to`. False if there is no such file."""
        try:
            with open(self.folder / _name(name), "rb") as f, open(to, "wb") as out:
                while block := f.read(1 << 20):
                    out.write(block)
            return True
        except (FileNotFoundError, NotADirectoryError):
            return False
        except OSError as e:
            raise self._error("read", e) from None

    def delete(self, name):
        """Deleting a file that isn't there is fine."""
        path = self.folder / _name(name)
        try:
            path.unlink(missing_ok=True)
        except NotADirectoryError:
            return
        except OSError as e:
            raise self._error("delete", e) from None
        for d in list(path.parents)[:name.count("/")]:       # folders that are empty now
            try:
                d.rmdir()
            except OSError:
                break

    def list(self, prefix=""):
        root, out = self.folder / _prefix(prefix, empty=True), []
        try:
            for p in sorted(root.rglob("*")) if root.is_dir() else ():
                name = p.relative_to(self.folder).as_posix()
                if _NAME.fullmatch(name) and p.is_file():
                    out.append(Item(name, p.stat().st_size))
        except OSError as e:
            raise self._error("list", e) from None
        return out

    def delete_all(self, prefix):
        """Delete everything in a folder; returns how many files."""
        items = self.list(_prefix(prefix))
        for i in items:
            self.delete(i.name)
        return len(items)

    def link(self, name, seconds=LINK_S):
        """There is no link to a file on the disk: the app has to send it."""
        _name(name)


# ---------- the bucket ----------
def _quote(text, safe=""):
    return quote(text, safe=safe + "-_.~")


def signature(secret, region, stamp, method, path, query, headers, payload):
    """AWS Signature Version 4: (signed header names, signature). headers: lower-case names; path and query already
    encoded, the query sorted."""
    names = ";".join(sorted(headers))
    canonical = "\n".join([method, path, query, *(f"{k}:{headers[k].strip()}" for k in sorted(headers)), "", names, payload])
    scope = f"{stamp[:8]}/{region}/s3/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    key = ("AWS4" + secret).encode()
    for part in scope.split("/"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    return names, hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()


def _sha256(data):
    if isinstance(data, Path):
        with open(data, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    return hashlib.sha256(data).hexdigest()


def _query(pairs):
    return "&".join(sorted(f"{_quote(k)}={_quote(v)}" for k, v in pairs.items()))


_clients, _clients_lock = {}, threading.Lock()


def _client():
    """One set of connections for the whole process."""
    with _clients_lock:
        if TRANSPORT not in _clients:
            _clients.clear()
            _clients[TRANSPORT] = httpx.Client(timeout=TIMEOUT, transport=TRANSPORT, follow_redirects=False)
        return _clients[TRANSPORT]


class Bucket:
    kind = "bucket"

    def __init__(self, conf, area):
        self.conf, self.area = conf, _prefix(area + "/")
        self.host = urlsplit(conf.endpoint).netloc

    def _path(self, key=""):
        return _quote(f"/{self.conf.bucket}" + (f"/{key}" if key else ""), safe="/")

    def _send(self, what, method, key="", query=None, data=b"", content_type=None, to=None):
        """One signed request, tried again when the store or the network has a hiccup. Returns (status, body): 200 or 404.
        Every call here can safely be repeated."""
        path, query, payload = self._path(key), _query(query or {}), _sha256(data)
        error = None
        for n in range(TRIES):
            if n:
                time.sleep(WAIT_S * 2 ** (n - 1))
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            headers = {"host": self.host, "x-amz-content-sha256": payload, "x-amz-date": stamp}
            if content_type:
                headers["content-type"] = content_type
            names, sig = signature(self.conf.secret, self.conf.region, stamp, method, path, query, headers, payload)
            headers |= {"accept-encoding": "identity", "authorization":
                        f"AWS4-HMAC-SHA256 Credential={self.conf.key_id}/{stamp[:8]}/{self.conf.region}/s3/aws4_request,"
                        f"SignedHeaders={names},Signature={sig}"}
            body = open(data, "rb") if isinstance(data, Path) else data
            try:
                with _client().stream(method, f"{self.conf.endpoint}{path}{'?' + query if query else ''}", headers=headers,
                                      content=body if method == "PUT" else None) as r:
                    if r.status_code == 200 and to:
                        with open(to, "wb") as out:
                            for block in r.iter_bytes(1 << 20):
                                out.write(block)
                        return 200, b""
                    answer = r.read()
                    if r.status_code in (200, 204):
                        return 200, answer
                    code = re.search(rb"<Code>([A-Za-z0-9]{1,60})</Code>", answer)
                    code = code[1].decode() if code else ""
                    if r.status_code == 404 and code != "NoSuchBucket":
                        return 404, b""
                    error = f"{r.status_code} {code}".strip()
                    if r.status_code < 500 and r.status_code not in (408, 429):
                        break
            except httpx.HTTPError as e:                  # its text and request can hold the address and the key id
                error = type(e).__name__
            except OSError as e:
                error = f"{type(e).__name__} on the server's disk"
                break
            finally:
                if body is not data:
                    body.close()
        raise StorageError(f"the file bucket: could not {what} ({error})")

    def put(self, name, data, content_type="application/octet-stream"):
        """data: bytes, or the Path of a file. The signature holds the SHA-256, so the store refuses a damaged upload."""
        if self._send("save", "PUT", self.area + _name(name), data=data, content_type=content_type)[0] != 200:
            raise StorageError("the file bucket: could not save (404)")

    def get(self, name):
        status, body = self._send("read", "GET", self.area + _name(name))
        return body if status == 200 else None

    def fetch(self, name, to):
        return self._send("read", "GET", self.area + _name(name), to=to)[0] == 200

    def delete(self, name):
        self._send("delete", "DELETE", self.area + _name(name))

    def _keys(self, prefix):
        """Every full key and its size, 1000 per request."""
        token = None
        while True:
            q = {"list-type": "2", "prefix": self.area + prefix} | ({"continuation-token": token} if token else {})
            status, body = self._send("list", "GET", query=q)
            try:
                root = ET.fromstring(body) if status == 200 else None
            except ET.ParseError:
                root = None
            if root is None or not root.tag.endswith("ListBucketResult"):
                raise StorageError("the file bucket: could not list (unreadable answer)")
            for e in root.iterfind("{*}Contents"):
                yield e.findtext("{*}Key"), int(e.findtext("{*}Size") or 0)
            last, token = token, root.findtext("{*}NextContinuationToken")
            if root.findtext("{*}IsTruncated") != "true":
                return
            if not token or token == last:
                raise StorageError("the file bucket: could not list all files")

    def list(self, prefix=""):
        names = ((k[len(self.area):], size) for k, size in self._keys(_prefix(prefix, empty=True)))
        return [Item(n, size) for n, size in names if _NAME.fullmatch(n)]

    def delete_all(self, prefix):
        keys = [k for k, _ in self._keys(_prefix(prefix))]      # also names this store wouldn't make itself
        for k in keys:
            self._send("delete", "DELETE", k)
        return len(keys)

    def link(self, name, seconds=LINK_S):
        """An address that opens this one file, without a login, for a few minutes. Give it only to someone who may see
        the file, and never log it."""
        path = self._path(self.area + _name(name))
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        q = _query({"X-Amz-Algorithm": "AWS4-HMAC-SHA256", "X-Amz-Date": stamp, "X-Amz-SignedHeaders": "host",
                    "X-Amz-Credential": f"{self.conf.key_id}/{stamp[:8]}/{self.conf.region}/s3/aws4_request",
                    "X-Amz-Expires": str(max(1, min(int(seconds), LINK_MAX_S)))})
        _, sig = signature(self.conf.secret, self.conf.region, stamp, "GET", path, q, {"host": self.host}, "UNSIGNED-PAYLOAD")
        return f"{self.conf.endpoint}{path}?{q}&X-Amz-Signature={sig}"


def check(store):
    """Try a store out with a small test file. Raises StorageError at the first thing that is wrong."""
    name, data = f"check/{secrets.token_hex(8)}.txt", b"FleetMind test file"
    store.put(name, data, "text/plain")
    try:
        if store.get(name) != data or name not in [i.name for i in store.list("check/")]:
            raise StorageError("the test file did not come back")
        if store.kind == "bucket":
            link = store.link(name, 60)
            try:
                if _client().get(link).content != data:
                    raise StorageError("a signed link does not open the file")
                if _client().get(link.split("?")[0]).is_success:
                    raise StorageError("the bucket is PUBLIC: anyone can read the files. Make it private")
            except httpx.HTTPError as e:
                raise StorageError(f"a signed link does not open ({type(e).__name__})") from None
    finally:
        store.delete(name)
    if store.get(name) is not None:
        raise StorageError("the test file could not be deleted")


def main(argv):
    if argv != ["check"]:
        print("python -m backend.storage check")
        return 2
    try:
        if not (c := config()):
            print("NOT OK: no S3_ variables are set here, so files stay on the disk")
            return 1
        check(Bucket(c, "check"))
    except StorageError as e:
        print(f"NOT OK: {e}")
        return 1
    print("the bucket works: save, read, list, signed link, delete; a stranger can't read it")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
