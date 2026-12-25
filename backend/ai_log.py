"""What Claude costs, in the database: the ledger behind the daily caps (ai.plug_in) and the pages that show it.

The cap holds after a restart and with two processes: reserve() adds the highest possible cost to the company's day in
one UPDATE that only succeeds if it still fits. A call that was running when the app stopped keeps that highest cost.

Calls through Claude Code run on FleetMind's own subscription. They count at the price Claude Code reports for them, so a
cap means the same for every call, but nobody is billed for them: the page shows them apart.
"""
import re
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from . import ai
from .db import AiCall, AiDay

router = APIRouter()
STAFF_NAME = "FleetMind (sales drafts)"
FAILED = ("rejected", "refused", "timeout", "error")


class DbLedger:
    """ai.MemoryLedger's three methods, for every company of this server."""
    def __init__(self, store):
        self.engine, self.wlock = store.engine, store.wlock

    def reserve(self, company, reason, model, worst_usd, cap_usd, now=None):
        day, at = ai.riga_day(now), time.time() if now is None else now
        insert = (sqlite if self.engine.dialect.name == "sqlite" else postgresql).insert
        with self.wlock, Session(self.engine) as s, s.begin():
            s.execute(insert(AiDay.__table__).values(company=company, day=day, spent_usd=0.0).on_conflict_do_nothing())
            fits = cap_usd > 0 and s.execute(
                update(AiDay).where(AiDay.company == company, AiDay.day == day, AiDay.spent_usd + worst_usd <= cap_usd + 1e-9)
                .values(spent_usd=AiDay.spent_usd + worst_usd)).rowcount == 1
            row = AiCall(company=company, day=day, at=at, reason=reason, model=model, input_tokens=0, output_tokens=0,
                         cost_usd=worst_usd if fits else 0.0, ms=0, outcome="open" if fits else "cap",
                         why=None if fits else "the daily AI budget is used up")
            s.add(row)
            s.flush()
            return row.id if fits else None

    def settle(self, rid, outcome, input_tokens=0, output_tokens=0, cost_usd=None, ms=0, why=None):
        with self.wlock, Session(self.engine) as s, s.begin():
            row = s.scalars(select(AiCall).where(AiCall.id == rid, AiCall.outcome == "open").with_for_update()).first()
            if row is None:
                return
            if cost_usd is not None:
                s.execute(update(AiDay).where(AiDay.company == row.company, AiDay.day == row.day)
                          .values(spent_usd=AiDay.spent_usd + (cost_usd - row.cost_usd)))
                row.cost_usd = cost_usd
            row.outcome, row.input_tokens, row.output_tokens, row.ms, row.why = outcome, input_tokens, output_tokens, ms, why

    def today(self, company, now=None):
        day = ai.riga_day(now)
        with Session(self.engine) as s:
            spent = s.scalar(select(AiDay.spent_usd).where(AiDay.company == company, AiDay.day == day)) or 0.0
            rows = s.scalars(select(AiCall).where(AiCall.company == company, AiCall.day == day).order_by(AiCall.id.desc()))
            return {"day": day, "spent_usd": round(max(0.0, spent), 6),
                    "calls": [{c.name: getattr(r, c.name) for c in AiCall.__table__.columns} for r in rows]}


# ---------------- the pages ----------------
def _add(d, n, tin, tout, cost, model, outcome):
    d["calls"] += n if outcome != "cap" else 0          # those were never made
    d["failed"] += n if outcome in FAILED else 0
    d["over_limit"] += n if outcome == "cap" else 0
    d["tokens"] += tin + tout
    d["cost_usd"] += cost
    d["subscription_usd"] += cost if model.endswith("via Claude Code") else 0.0


def _sums(**names):
    return names | {"calls": 0, "failed": 0, "over_limit": 0, "tokens": 0, "cost_usd": 0.0, "subscription_usd": 0.0}


def _listed(groups, key):
    out = sorted(groups.values(), key=key)
    for d in out:
        d["cost_usd"], d["subscription_usd"] = round(d["cost_usd"], 6), round(d["subscription_usd"], 6)
    return out


def usage(store, month):
    """Every company's calls of one month ("2026-12"): per company, per company and day, per company and reason, and why
    calls failed. subscription_usd is the part of cost_usd that nobody is billed for."""
    names = {c["id"]: c["name"] for c in store.companies()} | {ai.PLATFORM: STAFF_NAME}
    c = AiCall
    keys = (c.company, c.day, c.reason, c.model, c.outcome, c.why)
    with Session(store.engine) as s:
        rows = s.execute(select(*keys, func.count(), func.sum(c.input_tokens), func.sum(c.output_tokens), func.sum(c.cost_usd))
                         .where(c.day >= f"{month}-01", c.day <= f"{month}-31").group_by(*keys)).all()
        months = set(s.scalars(select(func.substr(c.day, 1, 7)).distinct()))
    companies, days, reasons, failures = {}, {}, {}, {}
    for company, day, reason, model, outcome, why, *n in rows:
        who = {"company": company, "name": names.get(company, company)}
        for groups, k, more in ((companies, company, {}), (days, (company, day), {"day": day}),
                                (reasons, (company, reason), {"reason": reason})):
            _add(groups.setdefault(k, _sums(**who, **more)), *n, model, outcome)
        if outcome != "used":
            f = failures.setdefault((company, outcome, why), who | {"outcome": outcome, "why": why, "calls": 0})
            f["calls"] += n[0]
    return {"month": month, "months": sorted(months | {month, ai.riga_day()[:7]}, reverse=True),
            "companies": _listed(companies, lambda d: (-d["cost_usd"], d["name"])),
            "days": sorted(_listed(days, lambda d: (-d["cost_usd"], d["name"])), key=lambda d: d["day"], reverse=True),
            "reasons": _listed(reasons, lambda d: (d["name"], -d["cost_usd"], d["reason"])),
            "failures": sorted(failures.values(), key=lambda f: (-f["calls"], f["name"]))}


@router.get("/api/ai/usage")
def ai_usage(request: Request, month: str | None = None):
    """FleetMind staff: what every company's AI use cost."""
    month = month or ai.riga_day()[:7]
    if not re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", month):
        return JSONResponse({"ok": False, "error": "month must be like 2026-12"}, status_code=422)
    return {"ok": True} | usage(request.state.tenant.store, month)


@router.get("/api/ai/today")
def ai_today(request: Request):
    """The company admin: what their own company used today, next to its limit."""
    t = request.state.tenant
    now = ai.LEDGER.today(t.id)
    outcomes = [r["outcome"] for r in now["calls"]]
    return {"ok": True, "day": now["day"], "spent_usd": now["spent_usd"], "cap_usd": t.ai_cap(),
            "calls": len(outcomes) - outcomes.count("cap"), "failed": sum(o in FAILED for o in outcomes),
            "over_limit": outcomes.count("cap")}
