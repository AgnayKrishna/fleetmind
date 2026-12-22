"""An S3-compatible store in memory, as an httpx transport: no network. It checks every signature from the raw request, with
its own code (not backend.storage's), and refuses anyone without one, like a private bucket."""
import hashlib
import hmac
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, quote, unquote
from xml.sax.saxutils import escape

import httpx

ENV = {"S3_ENDPOINT": "https://s3.test-region.example.com", "S3_REGION": "test-region", "S3_BUCKET": "fm-test",
       "S3_KEY_ID": "test-key-id-1", "S3_SECRET": "test-bucket-key-1"}


class FakeS3(httpx.BaseTransport):
    page = 1000            # keys per list answer

    def __init__(self, env=ENV):
        self.env, self.files, self.types = env, {}, {}
        self.requests, self.fail, self.public, self.ignore_put = [], [], False, False
        self.later = timedelta()

    def handle_request(self, r):
        body = r.read()
        self.requests.append((r.method, r.url.raw_path.decode()))
        if self.fail:
            what = self.fail.pop(0)
            if isinstance(what, Exception):
                raise what
            return self.error(what, "InternalError" if what >= 500 else "AccessDenied")
        path, _, query = r.url.raw_path.decode().partition("?")
        if bad := self.refused(r, path, query, body):
            return self.error(403, bad)
        bucket, _, key = unquote(path)[1:].partition("/")
        if bucket != self.env["S3_BUCKET"]:
            return self.error(404, "NoSuchBucket")
        if not key:
            return self.listing(dict(parse_qsl(query, keep_blank_values=True)))
        if r.method == "PUT":
            assert int(r.headers["content-length"]) == len(body)
            if not self.ignore_put:
                self.files[key], self.types[key] = body, r.headers.get("content-type")
            return httpx.Response(200)
        if r.method == "DELETE":
            self.files.pop(key, None)
            return httpx.Response(204)
        if key not in self.files:
            return self.error(404, "NoSuchKey")
        return httpx.Response(200, content=self.files[key], headers={"content-type": self.types.get(key) or "text/plain"})

    def error(self, status, code):
        return httpx.Response(status, text=f"<Error><Code>{code}</Code><Message>{self.env['S3_KEY_ID']}</Message></Error>")

    def refused(self, r, path, query, body):
        pairs = [p.partition("=")[::2] for p in query.split("&") if p]
        q = {k: unquote(v) for k, v in pairs}
        now = datetime.now(timezone.utc) + self.later
        if "X-Amz-Signature" in q:
            cred, names, given, stamp = (q["X-Amz-" + k] for k in ("Credential", "SignedHeaders", "Signature", "Date"))
            pairs = [p for p in pairs if p[0] != "X-Amz-Signature"]
            payload, lives = "UNSIGNED-PAYLOAD", int(q["X-Amz-Expires"])
            if r.method != "GET":
                return "SignatureDoesNotMatch"
        else:
            m = re.fullmatch(r"AWS4-HMAC-SHA256 Credential=(\S+?),\s*SignedHeaders=(\S+?),\s*Signature=(\w{64})",
                             r.headers.get("authorization", ""))
            if not m:
                return None if self.public and r.method == "GET" else "AccessDenied"
            (cred, names, given), stamp, lives = m.groups(), r.headers["x-amz-date"], 900
            payload = r.headers["x-amz-content-sha256"]
            if payload != hashlib.sha256(body).hexdigest():
                return "XAmzContentSHA256Mismatch"
        at = datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        if not -900 < (now - at).total_seconds() <= lives:
            return "AccessDenied"
        scope = f"{stamp[:8]}/{self.env['S3_REGION']}/s3/aws4_request"
        if cred != f"{self.env['S3_KEY_ID']}/{scope}" or "host" not in names.split(";"):
            return "InvalidAccessKeyId"
        text = f"{r.method}\n{quote(unquote(path), safe='/-_.~')}\n" + "&".join(f"{k}={v}" for k, v in sorted(pairs)) + "\n"
        text += "".join(f"{h}:{r.headers[h].strip()}\n" for h in names.split(";")) + f"\n{names}\n{payload}"
        k = b"AWS4" + self.env["S3_SECRET"].encode()
        for part in (stamp[:8], self.env["S3_REGION"], "s3", "aws4_request"):
            k = hmac.digest(k, part.encode(), "sha256")
        text = f"AWS4-HMAC-SHA256\n{stamp}\n{scope}\n{hashlib.sha256(text.encode()).hexdigest()}"
        return None if hmac.digest(k, text.encode(), "sha256").hex() == given else "SignatureDoesNotMatch"

    def listing(self, q):
        assert q["list-type"] == "2"
        keys = sorted(k for k in self.files if k.startswith(q.get("prefix", "")))
        start = int(q["continuation-token"].split("+/=")[1]) if "continuation-token" in q else 0
        more = len(keys) > start + self.page
        rows = "".join(f"<Contents><Key>{escape(k)}</Key><Size>{len(self.files[k])}</Size></Contents>"
                       for k in keys[start:start + self.page])
        token = f"<NextContinuationToken>a+/={start + self.page}</NextContinuationToken>" if more else ""
        return httpx.Response(200, text='<?xml version="1.0" encoding="UTF-8"?><ListBucketResult xmlns='
                              f'"http://s3.amazonaws.com/doc/2006-03-01/"><IsTruncated>{str(more).lower()}</IsTruncated>'
                              f"{rows}{token}</ListBucketResult>")
