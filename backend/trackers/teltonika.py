"""Decoder for what Teltonika devices send over TCP: Codec 8 (0x08) and Codec 8 Extended (0x8E).

Docs, read 2026-12-22: https://wiki.teltonika-gps.com/view/Codec (packets, CRC-16/IBM, sample packets) and the
"Data Sending Parameters ID" pages listed at FAMILIES. Checked with the wiki's sample packets, NOT VERIFIED WITH A
REAL DEVICE. The bytes come from the open internet: every read is bounds-checked and anything odd is a PacketError.

A packet: 4 zero bytes, 4-byte length, codec id, number of records, records, the same number again, 4-byte CRC.
"""
import re
import struct
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from .base import Reading, good_position

CODEC8, CODEC8E = 0x08, 0x8E
MAX_DATA = 4096             # the docs allow packets up to 1280 bytes, 3000 on some models
_IMEI = re.compile(r"[0-9]{15}")
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

# The same IO id means different things on different devices (87 is total mileage in metres on an FMB120, but the
# fuel level in % on an FMC650), and a packet doesn't say which model sent it. So "basic" reads only the ids that mean
# the same on both, and the others need the right family. Each list: (id, multiplier), the first id present counts.
# fmb:  https://wiki.teltonika-gps.com/view/FMB120_Teltonika_Data_Sending_Parameters_ID, .../FMB003_Teltonika_...
#       (some older pages give id 89 a multiplier of 0.1; the FMB9xx/1xx pages have none)
# fmx6: https://wiki.teltonika-gps.com/view/FMC650_Teltonika_Data_Sending_Parameters_ID
# LLS probes (201, 203...) are left out: the unit is "kvants or ltr", depending on how the probe is set up.
FAMILIES = {
    "basic": {"odometer_km": [(16, 0.001)], "fuel_l": [], "fuel_pct": []},
    "fmb": {"odometer_km": [(87, 0.001), (389, 1), (16, 0.001)], "fuel_l": [(84, 0.1), (390, 0.1)],
            "fuel_pct": [(89, 1), (48, 1)]},
    "fmx6": {"odometer_km": [(192, 0.001), (36, 0.001), (216, 0.001), (16, 0.001)], "fuel_l": [(34, 0.1)],
             "fuel_pct": [(87, 1), (37, 1)]},
}
IGNITION = 239
MOST = {"odometer_km": 5_000_000, "fuel_l": 5000, "fuel_pct": 100}


class PacketError(ValueError):
    """Not a valid packet. The device gets no confirmation, so it keeps its data."""


@dataclass(frozen=True)
class Record:
    at: datetime | None     # None: the device sent an impossible time
    priority: int
    lat: float
    lon: float
    altitude: int
    heading: int
    satellites: int
    speed_kmh: int
    event_id: int
    io: dict                # id -> whole number (unsigned), or bytes for the variable-length ones


def crc16(data):
    """CRC-16/IBM (reflected polynomial 0xA001, start 0)."""
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def read_imei(data):
    """The hello of a device: 2-byte length (15) and the IMEI as text. Returns the IMEI."""
    if len(data) != 17 or data[:2] != b"\x00\x0f" or not _IMEI.fullmatch(data[2:].decode("latin-1")):
        raise PacketError("not an IMEI")
    return data[2:].decode("ascii")


def data_length(header):
    """Length of the data part, from the first 8 bytes. The whole packet is 8 + this + 4 bytes."""
    if len(header) != 8 or header[:4] != bytes(4):
        raise PacketError("no packet start")
    n = int.from_bytes(header[4:], "big")
    if not 3 <= n <= MAX_DATA:
        raise PacketError(f"impossible packet length {n}")
    return n


def decode(packet):
    """A whole TCP packet -> [Record, ...] or PacketError."""
    n = data_length(packet[:8])
    if len(packet) != n + 12:
        raise PacketError("the packet is cut off or too long")
    data = packet[8:8 + n]
    if int.from_bytes(packet[-4:], "big") != crc16(data):
        raise PacketError("wrong checksum")
    if data[0] not in (CODEC8, CODEC8E):
        raise PacketError(f"unknown codec 0x{data[0]:02X}")
    if data[1] == 0 or data[1] != data[-1]:
        raise PacketError("the two record counts are zero or differ")
    r = _Reader(data[2:-1])
    records = [_record(r, extended=data[0] == CODEC8E) for _ in range(data[1])]
    if r.left():
        raise PacketError("bytes left over after the last record")
    return records


class _Reader:
    def __init__(self, data):
        self.data, self.pos = data, 0

    def left(self):
        return len(self.data) - self.pos

    def take(self, n):
        if n > self.left():
            raise PacketError("a record is cut off")
        self.pos += n
        return self.data[self.pos - n:self.pos]

    def uint(self, n):
        return int.from_bytes(self.take(n), "big")


def _record(r, extended):
    ms, priority, lon, lat, alt, angle, sats, speed = struct.unpack(">QBiihHBH", r.take(24))
    size = 2 if extended else 1                     # ids and counts are twice as long in Codec 8 Extended
    event, total, io, seen = r.uint(size), r.uint(size), {}, 0
    for width in (1, 2, 4, 8):
        for _ in range(count := r.uint(size)):
            key = r.uint(size)
            io[key] = r.uint(width)
        seen += count
    if extended:
        for _ in range(count := r.uint(2)):
            key = r.uint(2)
            io[key] = r.take(r.uint(2))
        seen += count
    if seen != total:
        raise PacketError("the number of IO values doesn't add up")
    try:
        at = _EPOCH + timedelta(milliseconds=ms)
    except OverflowError:
        at = None
    return Record(at, priority, lat / 1e7, lon / 1e7, alt, angle, sats, speed, event, io)


def to_reading(imei, rec, family="basic"):
    """A Record as a Reading, or None when its time is impossible. Without a fix the device repeats its last position
    with 0 satellites, so that position and speed are not used."""
    if rec.at is None:
        return None
    fix = rec.satellites > 0 and good_position(rec.lat, rec.lon)
    values = {}
    for name, ids in FAMILIES[family].items():
        found = next(((rec.io[i], k, i) for i, k in ids if isinstance(rec.io.get(i), int)), None)
        value = found and round(found[0] * found[1], 3)
        # 0 from the vehicle's own bus means "no data" (engine off), so only the device's own counters may be 0
        ok = found and value <= MOST[name] and (value > 0 or found[2] in (16, 216))
        values[name] = value if ok else None
    return Reading(imei, rec.at, rec.lat if fix else None, rec.lon if fix else None, rec.speed_kmh if fix else None,
                   rec.heading if fix and rec.heading <= 360 else None,
                   ignition={0: False, 1: True}.get(rec.io.get(IGNITION)) if isinstance(rec.io.get(IGNITION), int) else None,
                   fix=fix, **values)
