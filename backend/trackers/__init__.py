"""GPS trackers: adapters (mapon), the per-vehicle Track, and Teltonika devices through a small gateway.

base.py                Reading, Unit, the adapter base and its errors
track.py               where a vehicle is, from late, repeated, wrong or missing readings
mapon.py               Mapon accounts (polled)
teltonika.py           decoder for Teltonika's Codec 8 and Codec 8 Extended
teltonika_gateway.py   runs on a small server of its own; devices connect to it, it forwards to FleetMind
inbox.py               the signed batches between the gateway and FleetMind (both sides)
"""
