"""Small helpers for tests that use the shared, live app world (its trucks may all be busy by then)."""


def free_vehicle(world, energy_type=None):
    """An idle vehicle (of this energy type), freeing one if needed: a vehicle still driving empty to a pickup
    puts its order back in the queue (on hold, so dispatch doesn't take it straight back) and stops.
    Call with world.lock held."""
    ok = [v for v in world.vehicles.values() if energy_type in (None, v["energy_type"]) and v["health"] >= 25]
    idle = next((v for v in ok if v["status"] == "idle" and not v.get("job_id")), None)
    if idle:
        return idle
    v = next((v for v in ok if v["status"] in ("to_pickup", "routing") and not v.get("fuel_stop")), None) \
        or next(v for v in ok if v["status"] not in ("broken", "service"))
    job = world.jobs.get(v.get("job_id") or "")
    if job and job["status"] in ("assigned", "loading", "in_transit"):
        job["status"], job["vehicle"], job["hold"] = "pending", None, True
    v.pop("fuel_stop", None)
    v["job_id"], v["status"], v["after_route"], v["resume"] = None, "idle", None, None
    v["route"], v["cum"], v["route_km"], v["pos_km"] = [], [], 0.0, 0.0
    v["route_token"] += 1
    v["drive_today"] = v["drive_since_break"] = 0.0
    return v
