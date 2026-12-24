"""What protects every request and answer, whatever the route: security headers, a limit on the size of a request, and
who the client is for the rate limits.

https://owasp.org/www-project-secure-headers/ , https://developer.mozilla.org/docs/Web/HTTP/Guides/CSP
"""
import base64
import hashlib
import logging
import os
import re
import secrets

from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse

from . import auth, errorlog, storage

log = logging.getLogger(__name__)
MAX_BODY_OPEN = 250_000          # routes without a login: sign-in, Telegram, the GPS gateway (it has its own limit too)
MAX_BODY = 8_000_000             # signed in: a 5 MB photo as base64 is 6.7 MB


# ---------- who is asking ----------
def client_ip(request, env=None):
    """The visitor's address, from a header the host's own proxy sets. The start of X-Forwarded-For is whatever the
    client sent, so only its end is used. CLIENT_IP_HEADER names another header, for another host.
    Render is behind Cloudflare: https://developers.cloudflare.com/fundamentals/reference/http-headers/
    Railway: https://docs.railway.com/networking/public-networking/specs-and-limits"""
    env = os.environ if env is None else env
    header = env.get("CLIENT_IP_HEADER") or ("cf-connecting-ip" if env.get("RENDER") else
                                             "x-real-ip" if env.get("RAILWAY_PROJECT_ID") else "")
    given = (request.headers.get(header) if header else None) or request.headers.get("x-forwarded-for", "")
    return given.split(",")[-1].strip()[:64] or (request.client.host if request.client else "?")


# ---------- request size ----------
class BodyLimit:
    """413 for a request that is too big, before all of it is in memory. Sits behind the role check."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        found, roles = auth.rule_for(scope["method"], scope["path"])
        limit = MAX_BODY if found and roles is not auth.OPEN else MAX_BODY_OPEN
        said = next((v for k, v in scope["headers"] if k == b"content-length"), b"")
        if said.isdigit() and int(said) > limit:
            return await JSONResponse({"ok": False, "error": "too big"}, status_code=413)(scope, receive, send)
        got = 0

        async def counted():
            nonlocal got
            message = await receive()
            got += len(message.get("body") or b"")
            if got > limit:                      # sent in chunks, without saying how much
                raise HTTPException(413, "too big")
            return message
        await self.app(scope, counted, send)


# ---------- request ids and unexpected errors ----------
class Requests:
    """Every answer has a random id (X-Request-Id), which the log lines of that request have too. An error nobody caught is
    logged by errorlog.py (kind and place, never its text), and the user gets a plain message with the id."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        rid, started = secrets.token_hex(4), False

        async def with_id(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                MutableHeaders(scope=message)["X-Request-Id"] = rid
            await send(message)
        mine = errorlog.request.set((rid, scope))
        try:
            await self.app(scope, receive, with_id)
        except ClientDisconnect:
            pass                                 # the visitor is gone: nobody to answer, nothing to repair
        except Exception:
            log.exception("a request failed")
            if started:
                raise errorlog.CutOff from None
            await JSONResponse({"ok": False, "id": rid, "error": "Something went wrong in FleetMind. Try again. If it happens "
                                f"again, give FleetMind support this number: {rid}"}, status_code=500,
                               headers={"Access-Control-Allow-Origin": "*"})(scope, receive, with_id)
        finally:
            errorlog.request.reset(mine)


# ---------- headers ----------
def _inline_scripts(docs):
    """The hashes of the pages' own small inline scripts, so any other inline script is refused."""
    found = set()
    for page in ("index.html", "driver.html"):
        path = docs / page
        if path.is_file():                       # read_text turns CRLF into LF, as a browser does before it hashes
            for script in re.findall(r"<script>(.*?)</script>", path.read_text(encoding="utf-8"), re.S):
                found.add("'sha256-" + base64.b64encode(hashlib.sha256(script.encode()).digest()).decode() + "'")
    return sorted(found)


def content_policy(docs):
    """Only our own scripts; the map (OpenFreeMap), the font (Google) and the photo bucket are the only others."""
    try:
        bucket = storage.config()
    except storage.NotConfigured:
        bucket = None
    tiles = "https://tiles.openfreemap.org"
    return "; ".join([
        "default-src 'self'", " ".join(["script-src 'self'", *_inline_scripts(docs)]),
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com", "font-src 'self' https://fonts.gstatic.com",
        f"img-src 'self' data: blob: {tiles}" + (f" {bucket.endpoint}" if bucket else ""),
        f"connect-src 'self' {tiles}", "worker-src 'self' blob:", "object-src 'none'", "base-uri 'self'",
        "form-action 'self'", "frame-ancestors 'none'"])


class SecurityHeaders:
    """On every answer, also refusals and files. A header that a route sets itself stays."""
    def __init__(self, app, policy):
        self.app = app
        self.headers = {"Content-Security-Policy": policy, "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
                        "Referrer-Policy": "strict-origin-when-cross-origin"}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        extra = dict(self.headers)
        if scope["path"].startswith("/api/"):
            extra["Cache-Control"] = "no-store"          # nothing of a company stays in a shared browser
        if scope["scheme"] == "https" or (b"x-forwarded-proto", b"https") in scope["headers"]:
            extra["Strict-Transport-Security"] = "max-age=31536000"

        async def with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for k, v in extra.items():
                    headers.setdefault(k, v)
            await send(message)
        await self.app(scope, receive, with_headers)
