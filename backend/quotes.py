"""Profit-aware quotes: what a trip costs the company (fuel or electricity, driver time, road tolls) and
the price that keeps the company's margin. Pure functions; the rates are company settings (pricing_*),
which only the company admin can see and change.

Cost of one order with one vehicle:
    km           = empty drive to the pickup + the loaded trip
    energy       = km x vehicle use per km x fuel or electricity price
    driver       = (km / average speed + loading and unloading time) x driver cost per hour
    tolls        = km x toll rate (trucks; vans under 3.5 t pay none in the defaults)
    cost         = energy + driver + tolls
    quote        = cost / (1 - margin)        (margin = share of the price that is profit)
An order "loses money" when its agreed price is below its cost, and is "under margin" when it makes
money but less than the company's target margin.
"""
from .data import VEHICLE_TYPES

AVG_SPEED_KMH = 62          # same planning speed as dispatch
HANDLING_MIN = 40           # loading + unloading

# Company settings and their defaults. The numbers are estimates for a Latvian carrier in 2026, for the
# admin to replace: diesel = national average used elsewhere in the app; driver = gross wage plus
# employer taxes; tolls = Latvian HGV road charge spread over the km driven.
DEFAULTS = {
    "pricing_diesel_eur_l": 2.08,
    "pricing_electricity_eur_kwh": 0.40,
    "pricing_driver_eur_h": 16.0,
    "pricing_toll_truck_eur_km": 0.06,
    "pricing_toll_van_eur_km": 0.0,
    "pricing_margin_pct": 15.0,
}
LIMITS = {   # accepted range for each setting
    "pricing_diesel_eur_l": (0.5, 5.0),
    "pricing_electricity_eur_kwh": (0.0, 2.0),
    "pricing_driver_eur_h": (0.0, 200.0),
    "pricing_toll_truck_eur_km": (0.0, 2.0),
    "pricing_toll_van_eur_km": (0.0, 2.0),
    "pricing_margin_pct": (0.0, 80.0),
}


def check(name, value):
    """None if the setting value is fine, else an error message."""
    if name not in LIMITS:
        return f"unknown pricing setting {name}"
    lo, hi = LIMITS[name]
    if not isinstance(value, (int, float)) or not lo <= value <= hi:
        return f"{name} must be {lo:g} to {hi:g}"
    return None


def pick_type(weight_kg, electric=False):
    """Smallest vehicle type that can carry the load (what a quote assumes when no vehicle is chosen)."""
    fits = [(k, t) for k, t in VEHICLE_TYPES.items() if t["capacity"] >= weight_kg
            and (t["energy"] == "electric") == electric]
    if not fits:
        fits = [(k, t) for k, t in VEHICLE_TYPES.items() if t["capacity"] >= weight_kg]
    return min(fits, key=lambda kt: kt[1]["capacity"])[0] if fits else "truck_diesel"


def trip_cost(rates, vehicle_type, trip_km, empty_km=0.0):
    """Cost breakdown in EUR for driving trip_km loaded plus empty_km to get to the pickup."""
    t = VEHICLE_TYPES[vehicle_type]
    km = max(0.0, trip_km) + max(0.0, empty_km)
    price = rates["pricing_diesel_eur_l"] if t["energy"] == "diesel" else rates["pricing_electricity_eur_kwh"]
    energy = km * t["use_per_km"] * price
    hours = km / AVG_SPEED_KMH + HANDLING_MIN / 60
    driver = hours * rates["pricing_driver_eur_h"]
    toll_rate = rates["pricing_toll_truck_eur_km"] if vehicle_type.startswith("truck") else rates["pricing_toll_van_eur_km"]
    tolls = km * toll_rate
    cost = energy + driver + tolls
    return {"vehicle_type": vehicle_type, "vehicle_label": t["label"], "km": round(km, 1),
            "empty_km": round(max(0.0, empty_km), 1), "driver_hours": round(hours, 2),
            "energy_eur": round(energy, 2), "energy_unit": t["unit"], "driver_eur": round(driver, 2),
            "tolls_eur": round(tolls, 2), "cost_eur": round(cost, 2)}


def quote(rates, vehicle_type, trip_km, empty_km=0.0, urgent=False):
    """Cost plus the price that gives the target margin. Urgent orders add 20 % (a common rush surcharge)."""
    c = trip_cost(rates, vehicle_type, trip_km, empty_km)
    m = min(max(rates["pricing_margin_pct"], 0.0), 80.0) / 100
    price = c["cost_eur"] / (1 - m) * (1.2 if urgent else 1.0)
    return c | {"margin_pct": round(m * 100, 1), "urgent_surcharge_pct": 20 if urgent else 0,
                "price_eur": round(price), "profit_eur": round(round(price) - c["cost_eur"], 2)}


def economics(rates, price_eur, cost):
    """How an agreed price compares with the cost: profit, margin and the two warnings."""
    profit = price_eur - cost["cost_eur"]
    margin = 100 * profit / price_eur if price_eur else -100.0
    target = rates["pricing_margin_pct"]
    return {"price_eur": price_eur, "cost_eur": cost["cost_eur"], "profit_eur": round(profit, 2),
            "margin_pct": round(margin, 1), "target_margin_pct": target,
            "loses_money": profit < 0, "under_margin": profit >= 0 and margin < target,
            "breakdown": cost}
