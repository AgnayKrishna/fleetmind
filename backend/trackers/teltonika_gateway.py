"""The Teltonika gateway: devices connect to it over TCP, it forwards their readings to FleetMind over HTTPS.

    python -m backend.trackers.teltonika_gateway

It runs on a small server of its own, because web hosts like Render only accept HTTP. See README.md for the settings.
Docs: https://wiki.teltonika-gps.com/view/Codec . NOT VERIFIED WITH A REAL DEVICE.

A device is told "received" only after FleetMind accepted the batch; otherwise the connection is closed and the device
keeps its records and sends them again. So nothing is stored here, and a restart loses nothing.
"""
import asyncio
import logging
import os
import re
import sys
import time
from collections import Counter
from urllib.parse import urlsplit

import httpx

from . import inbox
from .teltonika import FAMILIES, PacketError, data_length, decode, read_imei, to_reading

log = logging.getLogger("teltonika_gateway")
PING = b"\xff"              # keep-alive byte: https://wiki.teltonika-gps.com/view/FMB920_GPRS_settings


class HttpSender:
    """Sends a signed batch to FleetMind. True only when FleetMind accepted it."""

    def __init__(self, url, secret, client=None, timeout=20, clock=time.time):
        parts = urlsplit(url)
        if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1")):
            raise ValueError("FLEETMIND_URL must start with https://")
        if not inbox.good_secret(secret):
            raise ValueError(f"TRACKER_GATEWAY_SECRET needs at least {inbox.MIN_SECRET} characters")
        self.url, self._secret, self._clock = url, secret, clock
        self._http = client or httpx.AsyncClient(timeout=timeout)

    def __repr__(self):
        return f"HttpSender({self.url}, secret hidden)"

    async def __call__(self, body):
        try:
            r = await self._http.post(self.url, content=body, headers=inbox.headers(self._secret, body, self._clock()))
        except httpx.HTTPError as e:
            log.warning("FleetMind can't be reached (%s)", type(e).__name__)
            return False
        if not r.is_success:                    # a redirect is not a yes either
            log.warning("FleetMind answered %s", r.status_code)
        return r.is_success

    async def close(self):
        await self._http.aclose()


class Gateway:
    """send: async function(body bytes) -> bool. allowed: {imei: family} or None for every device."""

    def __init__(self, send, allowed=None, family="basic", max_connections=500, max_per_ip=50, idle_s=900,
                 read_s=30, hello_s=15):
        self.send, self.allowed, self.family = send, allowed, family
        self.max_connections, self.max_per_ip = max_connections, max_per_ip
        self.idle_s, self.read_s, self.hello_s = idle_s, read_s, hello_s
        self._server, self._tasks, self._ips = None, set(), Counter()

    async def start(self, host="0.0.0.0", port=5027):
        """Listen; returns the port (useful with port 0)."""
        self._server = await asyncio.start_server(self._connection, host, port)
        return self._server.sockets[0].getsockname()[1]

    async def stop(self):
        self._server.close()
        for t in list(self._tasks):
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _connection(self, reader, writer):
        ip, task = (writer.get_extra_info("peername") or ("?",))[0], asyncio.current_task()
        if len(self._tasks) >= self.max_connections or self._ips[ip] >= self.max_per_ip:
            log.warning("too many connections, one from %s refused", ip)
            writer.close()
            return
        self._tasks.add(task)
        self._ips[ip] += 1
        try:
            await self._talk(reader, writer, ip)
        except PacketError as e:
            log.warning("%s: %s", ip, e)
        except (TimeoutError, asyncio.IncompleteReadError, OSError):
            pass                                # gone or silent: the device connects again by itself
        except asyncio.CancelledError:
            pass                                # the gateway stops
        except Exception:
            log.exception("%s: unexpected problem", ip)
        finally:
            self._tasks.discard(task)
            self._ips[ip] -= 1
            if not self._ips[ip]:
                del self._ips[ip]
            writer.close()

    async def _talk(self, reader, writer, ip):
        imei = read_imei(await asyncio.wait_for(reader.readexactly(17), self.hello_s))
        if self.allowed is not None and imei not in self.allowed:
            log.warning("%s: device %s is not on the list", ip, imei)
            await self._write(writer, b"\x00")
            return
        family = (self.allowed or {}).get(imei) or self.family
        await self._write(writer, b"\x01")
        log.info("device %s connected", imei)
        while True:
            first = await asyncio.wait_for(reader.readexactly(1), self.idle_s)
            if first == PING:
                continue
            packet = await asyncio.wait_for(self._packet(reader, first), self.read_s)
            records = decode(packet)
            readings = [r for r in (to_reading(imei, rec, family) for rec in records) if r]
            if readings and not await self.send(inbox.pack(imei, readings)):
                log.warning("device %s: %d records not accepted, it will send them again", imei, len(records))
                return
            await self._write(writer, len(records).to_bytes(4, "big"))

    async def _packet(self, reader, first):
        header = first + await reader.readexactly(7)
        return header + await reader.readexactly(data_length(header) + 4)

    async def _write(self, writer, data):
        writer.write(data)
        await asyncio.wait_for(writer.drain(), self.read_s)


def parse_allowed(text, family="basic"):
    """"356307042441013, 356307042441014:fmx6" -> {imei: family}; empty -> None (every device)."""
    out = {}
    for item in re.split(r"[,\s]+", (text or "").strip()):
        if not item:
            continue
        imei, _, fam = item.partition(":")
        if not re.fullmatch(r"[0-9]{15}", imei) or (fam or family) not in FAMILIES:
            raise ValueError(f"ALLOWED_IMEIS: {item!r} is not IMEI or IMEI:family ({', '.join(FAMILIES)})")
        out[imei] = fam or family
    return out or None


def from_env(env):
    """(Gateway, host, port) from the settings, or ValueError with what is wrong."""
    family = env.get("DEVICE_FAMILY") or "basic"
    if family not in FAMILIES:
        raise ValueError(f"DEVICE_FAMILY must be one of {', '.join(FAMILIES)}")
    sender = HttpSender(env.get("FLEETMIND_URL", ""), env.get("TRACKER_GATEWAY_SECRET", ""))
    gateway = Gateway(sender, parse_allowed(env.get("ALLOWED_IMEIS"), family), family,
                      max_connections=int(env.get("GATEWAY_MAX_CONNECTIONS") or 500),
                      max_per_ip=int(env.get("GATEWAY_MAX_PER_IP") or 50), idle_s=int(env.get("GATEWAY_IDLE_S") or 900))
    return gateway, env.get("GATEWAY_HOST") or "0.0.0.0", int(env.get("GATEWAY_PORT") or 5027)


async def _run(gateway, host, port):
    log.info("listening on %s:%s, %s", host, await gateway.start(host, port),
             f"{len(gateway.allowed)} devices allowed" if gateway.allowed else "EVERY device allowed")
    try:
        await asyncio.Event().wait()
    finally:
        await gateway.stop()
        await gateway.send.close()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        gateway, host, port = from_env(os.environ)
    except ValueError as e:
        sys.exit(f"Settings: {e}")
    try:
        asyncio.run(_run(gateway, host, port))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
