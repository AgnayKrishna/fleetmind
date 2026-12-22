"""Teltonika: the decoder with the wiki's own sample packets, hostile input, the signed batches, and the gateway on
localhost with a fake FleetMind in the same process."""
import asyncio
import json
import random
import struct
from datetime import UTC, datetime

import httpx
import pytest

from backend.trackers import inbox
from backend.trackers.base import Reading
from backend.trackers.teltonika import PacketError, crc16, data_length, decode, read_imei, to_reading
from backend.trackers.teltonika_gateway import Gateway, HttpSender, from_env, parse_allowed

# From https://wiki.teltonika-gps.com/view/Codec
IMEI = "356307042441013"
HELLO = bytes.fromhex("000F333536333037303432343431303133")
C8_1 = bytes.fromhex("000000000000003608010000016B40D8EA30010000000000000000000000000000000105021503010101425E0F01F1"
                     "0000601A014E0000000000000000010000C7CF")
C8_2 = bytes.fromhex("000000000000002808010000016B40D9AD80010000000000000000000000000000000103021503010101425E100000"
                     "010000F22A")
C8_3 = bytes.fromhex("000000000000004308020000016B40D57B480100000000000000000000000000000001010101000000000000016B40D5"
                     "C198010000000000000000000000000000000101010101000000020000252C")
C8E = bytes.fromhex("000000000000004A8E010000016B412CEE000100000000000000000000000000000000010005000100010100010011001D"
                    "00010010015E2C880002000B000000003544C87A000E000000001DD7E06A00000100002994")
SECRET = "s" * 40
NOW = 1_780_000_000


def packet(data):
    return bytes(4) + len(data).to_bytes(4, "big") + data + crc16(data).to_bytes(4, "big")


def record(ms=1_780_000_000_000, lat=56.95, lon=24.11, sats=9, speed=62, io=(), variable=()):
    """One Codec 8 Extended record. io: (id, bytes wide, value)."""
    out = struct.pack(">QBiihHBH", ms, 0, round(lon * 1e7), round(lat * 1e7), 10, 90, sats, speed)
    out += struct.pack(">HH", 0, len(io) + len(variable))
    for width in (1, 2, 4, 8):
        some = [(i, v) for i, w, v in io if w == width]
        out += len(some).to_bytes(2, "big") + b"".join(i.to_bytes(2, "big") + v.to_bytes(width, "big") for i, v in some)
    out += len(variable).to_bytes(2, "big")
    return out + b"".join(struct.pack(">HH", i, len(v)) + v for i, v in variable)


def c8e(*records):
    return packet(bytes([0x8E, len(records)]) + b"".join(records) + bytes([len(records)]))


# ---------- decoder ----------
def test_the_wiki_samples_codec_8():
    [r] = decode(C8_1)
    assert r.at == datetime(2019, 6, 10, 10, 4, 46, tzinfo=UTC) and r.priority == 1 and r.event_id == 1
    assert r.io == {21: 3, 1: 1, 66: 24079, 241: 0x601A, 78: 0}
    [r] = decode(C8_2)
    assert r.io == {21: 3, 1: 1, 66: 24080}
    a, b = decode(C8_3)
    assert (a.io, b.io) == ({1: 0}, {1: 1}) and a.at < b.at


def test_the_wiki_sample_codec_8_extended():
    [r] = decode(C8E)
    assert r.io == {1: 1, 17: 0x1D, 16: 22949000, 11: 0x3544C87A, 14: 0x1DD7E06A}
    got = to_reading(IMEI, r)
    assert got.odometer_km == 22949 and not got.fix and got.speed_kmh is None        # 0 satellites: no position


def test_the_wiki_hello():
    assert read_imei(HELLO) == IMEI
    for bad in (HELLO[:-1], b"\x00\x10" + HELLO[2:], HELLO[:-1] + b"x", b"\x00\x0f" + b"\xff" * 15, b""):
        with pytest.raises(PacketError):
            read_imei(bad)


def test_positions_south_and_west_and_variable_values():
    [r] = decode(c8e(record(lat=-33.86, lon=-70.5, variable=[(256, b"VIN123"), (300, b"")])))
    assert (r.lat, r.lon) == (-33.86, -70.5) and r.io == {256: b"VIN123", 300: b""}


def test_fuel_and_mileage_depend_on_the_device_family():
    io = [(239, 1, 1), (16, 4, 5_000), (87, 4, 88), (84, 2, 1234), (34, 2, 4000)]
    [r] = decode(c8e(record(io=io)))
    basic, fmb, truck = (to_reading(IMEI, r, f) for f in ("basic", "fmb", "fmx6"))
    assert (basic.odometer_km, basic.fuel_l, basic.fuel_pct, basic.ignition) == (5, None, None, True)
    assert (fmb.odometer_km, fmb.fuel_l) == (0.088, 123.4)                # 87 = metres here ...
    assert (truck.fuel_pct, truck.fuel_l, truck.odometer_km) == (88, 400, 5)      # ... and % here
    assert (basic.lat, basic.lon, basic.speed_kmh, basic.heading) == (56.95, 24.11, 62, 90)


def test_values_that_mean_nothing_are_not_said():
    [r] = decode(c8e(record(io=[(239, 1, 7), (87, 4, 0), (89, 1, 200), (84, 2, 0)])))
    got = to_reading(IMEI, r, "fmb")
    assert got.ignition is got.odometer_km is got.fuel_pct is got.fuel_l is None
    [r] = decode(c8e(record(ms=2 ** 64 - 1)))
    assert r.at is None and to_reading(IMEI, r) is None


def test_every_cut_and_every_flipped_byte_is_refused():
    for good in (C8_1, C8_3, C8E):
        for n in range(len(good)):
            with pytest.raises(PacketError):
                decode(good[:n])
        for n in range(len(good)):
            with pytest.raises(PacketError):
                decode(good[:n] + bytes([good[n] ^ 0x40]) + good[n + 1:])
        with pytest.raises(PacketError):
            decode(good + b"\x00")


def test_lies_inside_a_packet_with_a_right_checksum():
    data = C8E[8:-4]
    for lie in (data[:1] + b"\x02" + data[2:-1] + b"\x02",        # says 2 records, has 1
                data[:-1] + b"\x02",                              # the two counts differ
                b"\x8e\x00\x00",                                  # no records
                b"\x0c" + data[1:],                               # another codec
                data[:28] + b"\xff\xff" + data[30:],              # wrong total of IO values
                data[:30] + b"\xff\xff" + data[32:],              # 65535 values that aren't there
                data[:-1] + b"\x00" + data[-1:]):                 # bytes left over
        with pytest.raises(PacketError):
            decode(packet(lie))
    for header in (b"\x00\x00\x00\x01" + b"\x00\x00\x00\x40", bytes(4) + b"\xff" * 4, bytes(8), b""):
        with pytest.raises(PacketError):
            data_length(header)


def test_random_bytes_only_ever_give_a_packet_error():
    rnd = random.Random(1)
    for _ in range(3000):
        data = bytearray(C8E[8:-4])
        for _ in range(rnd.randint(1, 6)):
            data[rnd.randrange(1, len(data))] = rnd.randrange(256)
        try:
            for r in decode(packet(bytes(data))):
                to_reading(IMEI, r, rnd.choice(["basic", "fmb", "fmx6"]))
        except PacketError:
            pass


# ---------- signed batches ----------
def signed(body, now=NOW, secret=SECRET):
    h = inbox.headers(secret, body, now)
    return h[inbox.TIME_HEADER], h[inbox.SIGN_HEADER], body


def test_a_signed_batch_comes_back_the_same():
    readings = [Reading(IMEI, datetime(2026, 5, 4, 8, tzinfo=UTC), 56.95, 24.11, 62, 90, 120.5, 40, 5000.1, True),
                Reading(IMEI, datetime(2026, 5, 4, 8, 1, tzinfo=UTC), fix=False)]
    ts, sig, body = signed(inbox.pack(IMEI, readings))
    inbox.verify(SECRET, ts, sig, body, NOW + 299)
    assert inbox.parse_batch(body) == inbox.Batch(IMEI, readings, 0)


def test_wrong_signatures_and_old_messages_are_refused():
    ts, sig, body = signed(b"{}")
    for args in ((SECRET, ts, sig, body + b" ", NOW), (SECRET, str(NOW + 1), sig, body, NOW), ("x" * 40, ts, sig, body, NOW),
                 (SECRET, ts, sig, body, NOW + 301), (SECRET, ts, sig, body, NOW - 301), (SECRET, ts, None, body, NOW),
                 (SECRET, None, sig, body, NOW), (SECRET, "1e9", sig, body, NOW), (SECRET, ts, "ķ", body, NOW)):
        with pytest.raises(inbox.BadSignature):
            inbox.verify(*args)
    for weak in ("", None, "short"):                      # no secret set: nobody gets in
        with pytest.raises(inbox.BadSignature):
            inbox.verify(weak, *signed(b"{}", secret=weak or ""), NOW)
    with pytest.raises(inbox.BadSignature):
        inbox.verify(SECRET, *signed(b"x" * (inbox.MAX_BODY + 1)), NOW)


@pytest.mark.parametrize("body", [b"", b"\xff\xfe", b"[]", b"[" * 100_000, b'{"v":2}', b'{"v":1,"device":"1","readings":[]}',
                                  b'{"v":1,"device":"356307042441013","readings":{}}',
                                  b'{"v":1,"device":"356307042441013","readings":[' + b"1," * 255 + b"1]}"])
def test_not_a_batch(body):
    with pytest.raises(inbox.BadBatch):
        inbox.parse_batch(body)


def test_one_bad_reading_doesnt_block_the_others():
    good = {"at": "2026-05-04T08:00:00+00:00", "fix": True, "lat": 56.95, "lon": 24.11}
    rows = [good, 5, {}, good | {"at": "2026-05-04T08:00:00"}, good | {"at": 5}, good | {"at": "0001-01-01T00:00:00+14:00"},
            good | {"lat": 95, "speed_kmh": True, "fuel_l": float("nan"), "ignition": 1}]
    batch = inbox.parse_batch(json.dumps({"v": 1, "device": IMEI, "readings": rows}).encode())
    assert batch.skipped == 5 and len(batch.readings) == 2
    odd = batch.readings[1]
    assert not odd.has_position and odd.speed_kmh is odd.fuel_l is odd.ignition is None


# ---------- gateway ----------
def gateway_run(talk, answer=lambda request: httpx.Response(200), **options):
    """Run talk(port, gateway) against a gateway on localhost whose FleetMind is answer(request)."""
    async def go():
        client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
        sender = HttpSender("https://fleetmind.test/api/x", SECRET, client=client, clock=lambda: NOW)
        g = Gateway(sender, **options)
        port = await g.start("127.0.0.1", 0)
        try:
            return await asyncio.wait_for(talk(port, g), 20)
        finally:
            await g.stop()
            await sender.close()
            assert not g._tasks
    return asyncio.run(go())


async def hello(port, data=HELLO):
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(data)
    return reader, writer


async def rest(reader):
    """Everything until the gateway closes the connection."""
    try:
        return await reader.read()
    except ConnectionError:
        return b""


def test_round_trip_and_the_confirmation_comes_after_fleetmind():
    got, confirmed_early = [], []

    def fleetmind(request):
        body = request.read()
        inbox.verify(SECRET, request.headers[inbox.TIME_HEADER], request.headers[inbox.SIGN_HEADER], body, NOW)
        got.append(inbox.parse_batch(body))
        return httpx.Response(200)

    async def talk(port, g):
        reader, writer = await hello(port)
        assert await reader.readexactly(1) == b"\x01"
        writer.write(b"\xff" + C8_3)                                      # a keep-alive byte first
        assert await reader.readexactly(4) == b"\x00\x00\x00\x02"
        moving = c8e(record(io=[(239, 1, 1), (37, 1, 55)]))
        writer.write(moving[:20])                                         # arrives in two parts
        await writer.drain()
        await asyncio.sleep(0.05)
        confirmed_early.append(len(got) > 1)
        writer.write(moving[20:])
        assert await reader.readexactly(4) == b"\x00\x00\x00\x01"
        writer.close()

    gateway_run(talk, fleetmind, allowed={IMEI: "fmx6"})
    assert confirmed_early == [False] and [b.device_id for b in got] == [IMEI, IMEI]
    assert len(got[0].readings) == 2 and not got[0].readings[0].fix
    [r] = got[1].readings
    assert r.has_position and r.ignition is True and r.fuel_pct == 55


@pytest.mark.parametrize("status", [500, 401, 302])
def test_no_confirmation_when_fleetmind_says_no(status):
    async def talk(port, g):
        reader, writer = await hello(port)
        writer.write(C8_1)
        assert await rest(reader) == b"\x01"                              # accepted the device, never the data
        writer.close()
    gateway_run(talk, lambda r: httpx.Response(status, headers={"Location": "https://other.test/"}))


def test_no_confirmation_when_fleetmind_is_away_then_the_device_sends_again():
    calls = []

    def fleetmind(request):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("away")
        return httpx.Response(200)

    async def talk(port, g):
        reader, writer = await hello(port)
        writer.write(C8_1)
        assert await rest(reader) == b"\x01"
        writer.close()
        reader, writer = await hello(port)
        writer.write(C8_1)
        assert await reader.readexactly(5) == b"\x01\x00\x00\x00\x01"
        writer.close()
    gateway_run(talk, fleetmind)
    assert len(calls) == 2


def test_unknown_devices_and_bad_packets_are_refused():
    sent = []

    async def talk(port, g):
        reader, writer = await hello(port)
        assert await rest(reader) == b"\x00"                              # not on the list
        writer.close()
        reader, writer = await hello(port, b"GET / HTTP/1.1\r\n\r\n")
        assert await rest(reader) == b""
        writer.close()
        g.allowed = None
        for bad in (C8_1[:-1] + b"\x00", bytes(4) + b"\x7f\xff\xff\xff", b"junkjunkjunk"):
            reader, writer = await hello(port)
            writer.write(bad)
            assert await rest(reader) == b"\x01"
            writer.close()
    gateway_run(talk, lambda r: sent.append(r) or httpx.Response(200), allowed={"1" * 15: "basic"})
    assert sent == []


def test_silent_and_slow_connections_are_closed():
    async def talk(port, g):
        reader, writer = await asyncio.open_connection("127.0.0.1", port)      # says nothing
        assert await rest(reader) == b""
        writer.close()
        reader, writer = await hello(port)                                       # hello, then nothing
        assert await rest(reader) == b"\x01"
        writer.close()
        reader, writer = await hello(port)                                       # half a packet
        writer.write(C8_1[:30])
        assert await rest(reader) == b"\x01"
        writer.close()
    gateway_run(talk, hello_s=0.2, idle_s=0.2, read_s=0.2)


@pytest.mark.parametrize("limit", ["max_connections", "max_per_ip"])
def test_connection_limits(limit):
    async def talk(port, g):
        first, w1 = await hello(port)
        assert await first.readexactly(1) == b"\x01"
        second, w2 = await asyncio.open_connection("127.0.0.1", port)
        assert await rest(second) == b""
        w1.close()
        w2.close()
        while g._tasks:
            await asyncio.sleep(0.01)
        third, w3 = await hello(port)                                            # room again
        assert await third.readexactly(1) == b"\x01"
        w3.close()
    gateway_run(talk, **{limit: 1})


def test_settings():
    assert parse_allowed("") is None
    assert parse_allowed(f"{IMEI}, {'1' * 15}:fmx6", "fmb") == {IMEI: "fmb", "1" * 15: "fmx6"}
    for bad in ("123", f"{IMEI}:tesla"):
        with pytest.raises(ValueError):
            parse_allowed(bad)
    env = {"FLEETMIND_URL": "https://x.test/api", "TRACKER_GATEWAY_SECRET": SECRET}
    g, host, port = from_env(env | {"GATEWAY_PORT": "6000"})
    assert (host, port, g.allowed, g.family) == ("0.0.0.0", 6000, None, "basic")
    assert SECRET not in repr(g.send)
    for change in ({"FLEETMIND_URL": "http://x.test"}, {"FLEETMIND_URL": ""}, {"TRACKER_GATEWAY_SECRET": "short"},
                   {"DEVICE_FAMILY": "x"}):
        with pytest.raises(ValueError) as e:
            from_env(env | change)
        assert SECRET not in str(e.value)
