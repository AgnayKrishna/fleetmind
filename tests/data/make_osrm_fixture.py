"""Writes tests/data/osrm_riga_jelgava.json: a hand-made route in OSRM's response format (Riga to Jelgava, bent
like a road so it is clearly not the straight line). Not a real OSRM answer; tests never call OSRM.
Run: .venv/Scripts/python.exe tests/data/make_osrm_fixture.py"""
import json
import math
from pathlib import Path

A, B = (56.9496, 24.1052), (56.6511, 23.7194)
N = 60


def km_between(p, q):              # p, q = [lon, lat]
    p1, p2 = math.radians(p[1]), math.radians(q[1])
    dp, dl = p2 - p1, math.radians(q[0] - p[0])
    return 2 * 6371.0 * math.asin(math.sqrt(math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2))


def main():
    pts = []
    for i in range(N + 1):
        t = i / N
        lat, lon = A[0] + (B[0] - A[0]) * t, A[1] + (B[1] - A[1]) * t
        bend = 0.045 * math.sin(math.pi * t) + 0.012 * math.sin(5 * math.pi * t)   # up to ~3 km off the line
        pts.append([round(lon + bend, 6), round(lat - bend * 0.3, 6)])
    km = sum(km_between(p, q) for p, q in zip(pts, pts[1:]))
    doc = {"_note": "Hand-made route in OSRM response format for tests (Riga to Jelgava, bent like a road). "
                    "Not a real OSRM answer.",
           "code": "Ok", "routes": [{"geometry": {"type": "LineString", "coordinates": pts},
                                     "distance": round(km * 1000, 1), "duration": round(km / 70 * 3600, 1)}]}
    out = Path(__file__).with_name("osrm_riga_jelgava.json")
    out.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    print(out, len(pts), "points", round(km, 1), "km")


if __name__ == "__main__":
    main()
