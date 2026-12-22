"""Weekly savings report for the company admin: fuel saved, late deliveries avoided, decisions handled
automatically and planning time saved, each with how it was worked out. Anything that comes from the
simulation is marked sample (shown as "Sample data"). Exported as CSV and as a printable page (the dashboard).

Sources (all saved per ISO week by backend/db.py, so a restart doesn't lose the week):
  fuel saved          report_events fuel_saved_eur: at each refuel at the chosen station, litres x (national
                      average - station price) - fuel for the detour (World._count_refuel_saving)
  late avoided        report_events late_avoided: a reroute where the order would have been late waiting in the
                      jam but is on time with the detour, by the Route Agent's estimates (AgentTeam._count_late_avoided)
  automatic decisions autonomy_events "auto" per kind (see /api/autonomy)
  planning time       automatic decisions x the minutes a dispatcher typically spends on that kind by hand
                      (MINUTES_BY_HAND, an estimate)
"""
import csv
import io

from .untrusted import csv_cell

# Minutes a dispatcher typically spends doing one of these by hand (FleetMind's estimate, said in the report):
# finding a free, right-sized truck and calling the driver; checking traffic and sending a new route;
# booking a service slot; writing to a customer about a delay.
MINUTES_BY_HAND = {"assign": 4, "reroute": 6, "service_trip": 5, "customer_notice": 3}


def build(week, events, autonomy, kinds, company, simulated=True):
    """week: {"week", "label", "from", "to"}; events: report_events for the week; autonomy: {kind: {auto, ...}}."""
    fuel = [e for e in events if e["metric"] == "fuel_saved_eur"]
    late = [e for e in events if e["metric"] == "late_avoided"]
    fuel_eur = round(sum(e["value"] for e in fuel), 2)
    litres = sum((e.get("detail") or {}).get("litres", 0) for e in fuel)
    auto = {k: int((autonomy.get(k) or {}).get("auto", 0)) for k in kinds}
    n_auto = sum(auto.values())
    minutes = {k: auto[k] * MINUTES_BY_HAND.get(k, 0) for k in kinds}
    total_min = sum(minutes.values())
    per_kind = ", ".join(f"{kinds[k].lower()} {auto[k]}" for k in kinds)
    figures = [
        {"id": "fuel_saved", "label": "Fuel saved", "value": fuel_eur, "unit": "EUR",
         "sample": simulated or any(e.get("sample") for e in fuel),
         "basis": f"{len(fuel)} refuel stop{'s' if len(fuel) != 1 else ''} at a cheaper station, {litres} L",
         "how": "For each refuel at the station the Fuel & Cost Agent chose: litres bought × (Latvian average diesel "
                "price − the station's price), minus the fuel used for the detour to the station. A dearer station "
                "counts as a negative saving."},
        {"id": "late_avoided", "label": "Late deliveries avoided", "value": len(late), "unit": "deliveries",
         "sample": simulated or any(e.get("sample") for e in late),
         "basis": f"{len(late)} rerouted order{'s' if len(late) != 1 else ''}",
         "how": "A reroute around a traffic incident counts when, by the Route Agent's estimate at the time, the order "
                "would have missed its deadline waiting in the jam but makes it with the detour."},
        {"id": "auto_decisions", "label": "Decisions handled automatically", "value": n_auto, "unit": "decisions",
         "sample": simulated, "basis": per_kind,
         "how": "AI decisions applied without a person (assigning orders, reroutes, service trips, customer notices). "
                "Decisions a person approved first are not counted."},
        {"id": "planning_time", "label": "Planning time saved", "value": round(total_min / 60, 1), "unit": "hours",
         "sample": simulated,
         "basis": ", ".join(f"{auto[k]} × {MINUTES_BY_HAND.get(k, 0)} min" for k in kinds),
         "how": "Each automatic decision × the minutes a dispatcher typically spends on it by hand: "
                + ", ".join(f"{kinds[k].lower()} {MINUTES_BY_HAND.get(k, 0)} min" for k in kinds)
                + ". These minutes are FleetMind's estimate, not a measurement."},
    ]
    return {"ok": True, "company": company, "week": week["week"], "label": week["label"], "from": week["from"],
            "to": week["to"], "sample": any(f["sample"] for f in figures), "figures": figures,
            "by_kind": [{"kind": k, "label": kinds[k], "auto": auto[k], "minutes_each": MINUTES_BY_HAND.get(k, 0),
                         "minutes": minutes[k]} for k in kinds],
            "note": ("Sample data: these figures come from FleetMind's simulated fleet, prices and fuel stations, not "
                     "from your own vehicles." if simulated else None)}


def to_csv(r):
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")

    def row(*cells):
        w.writerow([csv_cell(c) for c in cells])        # a name can't become a formula
    row(f"FleetMind savings report: {r['company']}", f"week {r['week']} ({r['from']} to {r['to']})")
    if r.get("note"):
        row(r["note"])
    row()
    row("Figure", "Value", "Unit", "Sample data", "Based on", "How it was worked out")
    for f in r["figures"]:
        row(f["label"], f["value"], f["unit"], "yes" if f["sample"] else "no", f["basis"], f["how"])
    row()
    row("Kind of decision", "Handled automatically", "Minutes each by hand", "Minutes saved")
    for k in r["by_kind"]:
        row(k["label"], k["auto"], k["minutes_each"], k["minutes"])
    return "﻿" + out.getvalue()          # BOM: Excel opens it as UTF-8
