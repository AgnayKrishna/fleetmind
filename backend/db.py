"""Storage (SQLAlchemy: PostgreSQL, or SQLite locally and in tests).

Each company's World runs in memory. A background thread copies what changed (orders, approvals, decision log lines and
the rest of the running day, see snapshot.py) into the database every couple of seconds, in one transaction
(Store.sync). After a restart tenants.Tenant builds the World again from it and the day goes on.

Only one process saves a company: the one that called take_over() last. It raises the epoch in world_runs, and every
save checks that number in its own transaction, so an older process that still runs during a deploy can't overwrite
newer data (it stops saving, and app.py refuses its changes). A Store without take_over() (tests, scripts) saves the
orders, approvals and log only.

DATABASE_URL picks the database (postgresql://... on the live site). Default: the SQLite file backend/fleetmind.db,
not in git. The tables are made and changed by migrations: see backend/migrate.py.
"""
import json
import logging
import operator
import os
import re
import signal
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import JSON, Boolean, Float, Index, Integer, TypeDecorator, create_engine, delete, event, func, select, update
from sqlalchemy import String as _String
from sqlalchemy import Text as _Text
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from . import ai, migrate, snapshot
from .sim import is_task

log = logging.getLogger(__name__)
BEAT_S = 20            # a sign of life is saved this often when nothing changes
OWNER_GONE_S = 90      # a replaced process that sees no sign of life of the new one for this long stops itself
DEFAULT_URL = f"sqlite:///{Path(__file__).resolve().parent / 'fleetmind.db'}"
DEFAULT_COMPANY = "default"        # the first company (the demo): everything from before companies existed
DECISION_KINDS = ("decision", "llm", "approval", "alert", "gtm")   # log lines worth keeping


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class String(TypeDecorator):
    """Text that always fits. PostgreSQL refuses NUL characters and text longer than the column (SQLite doesn't), and
    one such value would stop every later save, so both are cut here."""
    impl, cache_ok = _String, True

    def process_bind_param(self, value, dialect):
        return value if value is None else str(value).replace("\x00", "")[:self.impl.length]


class Text(TypeDecorator):
    impl, cache_ok = _Text, True

    def process_bind_param(self, value, dialect):
        return value if value is None else str(value).replace("\x00", "")


def _to_json(value):
    """Without NUL characters. A backslash someone typed (saved as two) is not the start of one."""
    return re.sub(r"(?<!\\)((?:\\\\)*)(?:\\u0000)+", r"\1", json.dumps(value))


class Base(DeclarativeBase):
    pass


def make_engine(url=None):
    url = migrate.normal_url(url or os.getenv("DATABASE_URL") or DEFAULT_URL)
    if url.startswith("sqlite"):
        engine = create_engine(url, json_serializer=_to_json, connect_args={"check_same_thread": False, "timeout": 15})
        # every commit is on the disk before it returns, also in WAL mode, whatever this build of SQLite does by default
        event.listen(engine, "connect", lambda con, _: con.execute("PRAGMA synchronous=FULL").close())
        return engine
    # pre_ping and recycle: hosts close idle connections, and a database restart must not break the app
    return create_engine(url, json_serializer=_to_json, pool_pre_ping=True, pool_recycle=300, pool_size=10,
                         max_overflow=10, connect_args={"connect_timeout": 10})


def _use_wal(engine):
    """SQLite: reading goes on while someone saves. In its default mode every commit makes all readers wait, and they it.
    The mode stays in the file. What was saved last can be in <file>-wal: copy a running database only with sqlite3's
    backup (migrate.py, backup.py), never the file alone. Where it can't be used, everything works as before, slower."""
    if engine.dialect.name != "sqlite":
        return
    try:
        with engine.connect() as con:
            mode = con.exec_driver_sql("PRAGMA journal_mode=WAL").scalar()
    except OperationalError:              # another process is using the file right now
        mode = "locked"
    if mode not in ("wal", "memory"):
        log.warning("SQLite's WAL mode could not be switched on (%s): saving will make reading wait", mode)


class Company(Base):
    """One carrier. Every other table has a company column, except gtm_leads (FleetMind's own sales list)."""
    __tablename__ = "companies"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    mode: Mapped[str] = mapped_column(String(16))         # simulation (sample fleet) | live (its own fleet)
    status: Mapped[str] = mapped_column(String(16))       # active | disabled | deleting (Tenants.remove didn't finish)
    created_at: Mapped[str] = mapped_column(String(32))


class Order(Base):
    __tablename__ = "orders"
    company: Mapped[str] = mapped_column(String(64), primary_key=True)
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer)
    run: Mapped[str] = mapped_column(String(32))
    pickup: Mapped[str] = mapped_column(String(80))
    dropoff: Mapped[str] = mapped_column(String(80))
    weight: Mapped[int] = mapped_column(Integer)
    cargo: Mapped[str] = mapped_column(String(80))
    priority: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))
    vehicle: Mapped[str | None] = mapped_column(String(16), nullable=True)
    late: Mapped[bool] = mapped_column(Boolean, default=False)
    created_sim: Mapped[float] = mapped_column(Float)
    delivered_sim: Mapped[float | None] = mapped_column(Float, nullable=True)
    data: Mapped[dict] = mapped_column(JSON)          # the full job as the sim has it
    updated_at: Mapped[str] = mapped_column(String(32))


class Approval(Base):
    __tablename__ = "approvals"
    company: Mapped[str] = mapped_column(String(64), primary_key=True)
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer)
    run: Mapped[str] = mapped_column(String(32))
    event: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(16))   # pending | approved | rejected | expired
    recommended: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decision: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_sim: Mapped[str] = mapped_column(String(16))
    decided_sim: Mapped[str | None] = mapped_column(String(16), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(200), nullable=True)   # "name (username, role)"
    data: Mapped[dict] = mapped_column(JSON)          # options, notes, fallback, what it will do (apply), ...
    updated_at: Mapped[str] = mapped_column(String(32))


APPROVAL_DATA = ("options", "notes", "fallback", "apply", "cost_eur", "ask_first", "kind")


class WorldRun(Base):
    """A company's running day: which process saves it (epoch) and its clock. The rest is in world_parts."""
    __tablename__ = "world_runs"
    company: Mapped[str] = mapped_column(String(64), primary_key=True)
    epoch: Mapped[int] = mapped_column(Integer)          # one higher at every start of the app
    run: Mapped[str] = mapped_column(String(32))         # the same as orders.run; goes on after a restart
    format: Mapped[int] = mapped_column(Integer)         # snapshot.FORMAT; 0: nothing saved yet
    sim: Mapped[float] = mapped_column(Float)
    saved_at: Mapped[str] = mapped_column(String(32))


class WorldPart(Base):
    """See snapshot.pack. Text, not JSON: a damaged part must not stop the others from loading. A part that can't be
    read is kept as "unread<epoch>:<part>"."""
    __tablename__ = "world_parts"
    company: Mapped[str] = mapped_column(String(64), primary_key=True)
    part: Mapped[str] = mapped_column(String(64), primary_key=True)
    data: Mapped[str] = mapped_column(Text)


class Decision(Base):
    __tablename__ = "decisions"
    company: Mapped[str] = mapped_column(String(64), index=True)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run: Mapped[str] = mapped_column(String(32), index=True)
    log_id: Mapped[int] = mapped_column(Integer)
    sim_time: Mapped[str] = mapped_column(String(16))
    agent: Mapped[str] = mapped_column(String(40), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[str] = mapped_column(String(32))


class Lead(Base):
    __tablename__ = "gtm_leads"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    position: Mapped[int] = mapped_column(Integer)
    info: Mapped[dict] = mapped_column(JSON)          # name, city, website, email, focus, ...
    status: Mapped[str] = mapped_column(String(16), default="draft")
    draft: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    opens: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[str] = mapped_column(String(32))


class User(Base):
    __tablename__ = "users"
    company: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)   # None: FleetMind staff
    username: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(32))
    password_hash: Mapped[str] = mapped_column(String(256))
    vehicle_id: Mapped[str | None] = mapped_column(String(16), nullable=True)   # drivers only
    created_at: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="active")          # active | disabled (can't sign in)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)   # still on a temporary password


class Login(Base):
    """One signed-in browser or phone (auth.Sessions). Name, role and company are read from users each time, never from
    here. Times are seconds since 1970."""
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)       # SHA-256: the token itself is never saved
    username: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)   # None: a guest
    company: Mapped[str] = mapped_column(String(64))      # where they signed in; for a superadmin: the one being viewed
    created_at: Mapped[float] = mapped_column(Float)
    seen_at: Mapped[float] = mapped_column(Float)         # to within a few minutes
    expires_at: Mapped[float] = mapped_column(Float)


class Setting(Base):
    """Company settings the logistics_admin can change (e.g. the dispatcher approval limit)."""
    __tablename__ = "settings"
    company: Mapped[str] = mapped_column(String(64), primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)          # {"v": <value>}
    updated_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    updated_at: Mapped[str] = mapped_column(String(32))


class Memory(Base):
    """Company memory: what people said when they undid an AI action. Kept across restarts; the agents
    get the latest reasons for the same kind of action, and the AI activity screen lists them."""
    __tablename__ = "company_memory"
    company: Mapped[str] = mapped_column(String(64), index=True)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str | None] = mapped_column(String(32), nullable=True)      # World.ACTION_KINDS key
    agent: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(Text)            # what the AI did
    reason: Mapped[str] = mapped_column(Text)            # why a person undid it
    ask_first: Mapped[bool] = mapped_column(Boolean, default=False)
    by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[str] = mapped_column(String(32))


class AutonomyEvent(Base):
    """One AI decision for the autonomy metrics: kind (World.ACTION_KINDS) and outcome auto | approval | undone.
    week is the ISO week (real calendar, UTC) it happened in, e.g. 2026-W49."""
    __tablename__ = "autonomy_events"
    company: Mapped[str] = mapped_column(String(64), index=True)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run: Mapped[str] = mapped_column(String(32))
    week: Mapped[str] = mapped_column(String(10), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    outcome: Mapped[str] = mapped_column(String(16))
    ref: Mapped[str | None] = mapped_column(String(16), nullable=True)      # action X.. or approval A.. id
    sim_time: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[str] = mapped_column(String(32))


class ReportEvent(Base):
    """A figure for the weekly savings report (backend/report.py): metric fuel_saved_eur | late_avoided,
    its value and how it was worked out (detail). sample = it comes from the simulation."""
    __tablename__ = "report_events"
    company: Mapped[str] = mapped_column(String(64), index=True)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run: Mapped[str] = mapped_column(String(32))
    week: Mapped[str] = mapped_column(String(10), index=True)
    metric: Mapped[str] = mapped_column(String(32))
    value: Mapped[float] = mapped_column(Float)
    detail: Mapped[dict] = mapped_column(JSON)
    sample: Mapped[bool] = mapped_column(Boolean, default=True)
    sim_time: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[str] = mapped_column(String(32))


class Invoice(Base):
    """An invoice for one delivered order (backend/invoices.py). Numbers run on per company with no gaps: the next
    one is the company's highest seq + 1, taken under the write lock. Never sent anywhere automatically."""
    __tablename__ = "invoices"
    company: Mapped[str] = mapped_column(String(64), primary_key=True)
    number: Mapped[str] = mapped_column(String(32), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer)
    order_id: Mapped[str] = mapped_column(String(16))
    data: Mapped[dict] = mapped_column(JSON)          # the invoice as issued (seller, buyer, lines, VAT, totals)
    created_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[str] = mapped_column(String(32))


def iso_week(dt):
    y, w, _ = dt.isocalendar()
    return f"{y}-W{w:02d}"


class TruckAssignment(Base):
    """Which vehicles a dispatcher (employee) looks after."""
    __tablename__ = "truck_assignments"
    company: Mapped[str] = mapped_column(String(64), index=True)
    username: Mapped[str] = mapped_column(String(64), primary_key=True)
    vehicle_id: Mapped[str] = mapped_column(String(16), primary_key=True)


class Location(Base):
    """One good GPS position of a live vehicle (backend/tracking.py), only what a map and a trip need: fuel and ignition
    are not kept as history. at: seconds since 1970."""
    __tablename__ = "locations"
    company: Mapped[str] = mapped_column(String(64), primary_key=True)
    vehicle: Mapped[str] = mapped_column(String(16), primary_key=True)
    at: Mapped[float] = mapped_column(Float, primary_key=True)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    speed_kmh: Mapped[float | None] = mapped_column(Float, nullable=True)
    heading: Mapped[float | None] = mapped_column(Float, nullable=True)
    odometer_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    __table_args__ = (Index("ix_locations_company_at", "company", "at"),)


class Tracker(Base):
    """A company's account at a tracker service. The key is encrypted (backend/sealed.py) and never leaves the server."""
    __tablename__ = "trackers"
    company: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(16), primary_key=True)
    sealed_key: Mapped[str] = mapped_column(Text)
    units: Mapped[dict] = mapped_column(JSON)          # {the service's id of a vehicle: our vehicle}
    connected_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    connected_at: Mapped[str] = mapped_column(String(32))


class GpsDevice(Base):
    """A Teltonika device and the vehicle it is in. A device belongs to one company at most."""
    __tablename__ = "gps_devices"
    imei: Mapped[str] = mapped_column(String(15), primary_key=True)
    company: Mapped[str] = mapped_column(String(64), index=True)
    vehicle: Mapped[str] = mapped_column(String(16))
    added_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    added_at: Mapped[str] = mapped_column(String(32))


class FileImport(Base):
    """One imported fuel card or mileage file (backend/fuel_service.py). It stays in the list after an undo; its rows go."""
    __tablename__ = "file_imports"
    company: Mapped[str] = mapped_column(String(64), primary_key=True)
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))         # fuel | mileage
    filename: Mapped[str] = mapped_column(String(120))
    rows: Mapped[int] = mapped_column(Integer)            # really added: without duplicates and refused rows
    duplicates: Mapped[int] = mapped_column(Integer)
    refused: Mapped[int] = mapped_column(Integer)
    sample: Mapped[bool] = mapped_column(Boolean)         # imported into a simulation: not about a real fleet
    created_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[str] = mapped_column(String(32))
    undone_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    undone_at: Mapped[str | None] = mapped_column(String(32), nullable=True)


class FuelTransaction(Base):
    """One line of a fuel card file (fuel_import.preview). key is made from the row itself, so the same purchase can't be
    there twice. date and time are the local ones of the file."""
    __tablename__ = "fuel_transactions"
    company: Mapped[str] = mapped_column(String(64), primary_key=True)
    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    import_id: Mapped[str] = mapped_column(String(16))
    vehicle: Mapped[str] = mapped_column(String(16))
    date: Mapped[str] = mapped_column(String(10))
    time: Mapped[str | None] = mapped_column(String(8), nullable=True)
    category: Mapped[str] = mapped_column(String(16))     # fuel | adblue | wash | toll | other
    product: Mapped[str | None] = mapped_column(String(80), nullable=True)
    quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(8), nullable=True)
    amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    vat: Mapped[float | None] = mapped_column(Float, nullable=True)
    vat_rate: Mapped[float | None] = mapped_column(Float, nullable=True)
    refund: Mapped[bool] = mapped_column(Boolean)
    station: Mapped[str | None] = mapped_column(String(100), nullable=True)
    card_last4: Mapped[str | None] = mapped_column(String(4), nullable=True)
    receipt: Mapped[str | None] = mapped_column(String(60), nullable=True)
    odometer_km: Mapped[int | None] = mapped_column(Integer, nullable=True)
    __table_args__ = (Index("ix_fuel_transactions_company_date", "company", "date"),
                      Index("ix_fuel_transactions_company_import", "company", "import_id"))


class OdometerReading(Base):
    """What an odometer showed, from a mileage file or a fuel card file. How it changes a live vehicle: fuel_service.py."""
    __tablename__ = "odometer_readings"
    company: Mapped[str] = mapped_column(String(64), primary_key=True)
    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    import_id: Mapped[str] = mapped_column(String(16))
    vehicle: Mapped[str] = mapped_column(String(16))
    date: Mapped[str] = mapped_column(String(10))
    time: Mapped[str | None] = mapped_column(String(8), nullable=True)
    km: Mapped[int] = mapped_column(Integer)
    __table_args__ = (Index("ix_odometer_readings_company_vehicle", "company", "vehicle", "date"),
                      Index("ix_odometer_readings_company_import", "company", "import_id"))


class ServicePlan(Base):
    """A service reminder of one vehicle (a rule of backend/service_due.py) and when it was last done. World.service_plans
    has the running copy; _sync saves it together with the vehicles."""
    __tablename__ = "service_plans"
    company: Mapped[str] = mapped_column(String(64), primary_key=True)
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    vehicle: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(String(60))
    every_km: Mapped[int | None] = mapped_column(Integer, nullable=True)
    every_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    due_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    last_km: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    warn_km: Mapped[int | None] = mapped_column(Integer, nullable=True)
    warn_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    updated_at: Mapped[str] = mapped_column(String(32))


class AiCall(Base):
    """One call to Claude and what it cost (backend/ai_log.py). Never the prompt or the answer."""
    __tablename__ = "ai_calls"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company: Mapped[str] = mapped_column(String(64))
    day: Mapped[str] = mapped_column(String(10))          # in Riga: the day it counts for
    at: Mapped[float] = mapped_column(Float)              # seconds since 1970
    reason: Mapped[str] = mapped_column(String(64))       # breakdown | urgent_order | order message | chat | sales draft
    model: Mapped[str] = mapped_column(String(80))
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    cost_usd: Mapped[float] = mapped_column(Float)
    ms: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(16))      # open | used | rejected | refused | timeout | error | cap
    why: Mapped[str | None] = mapped_column(String(200), nullable=True)      # our own words, never the model's
    __table_args__ = (Index("ix_ai_calls_company_day", "company", "day"), Index("ix_ai_calls_day", "day"))


class AiDay(Base):
    """What a company's calls of one day cost, with those still running at their highest possible cost. One row, so that
    checking the daily cap and adding to it is one UPDATE, also with two processes."""
    __tablename__ = "ai_days"
    company: Mapped[str] = mapped_column(String(64), primary_key=True)
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    spent_usd: Mapped[float] = mapped_column(Float)


class AuditEntry(Base):
    """Who did what (backend/audit.py). Only added, except by retention.py and privacy.py."""
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[float] = mapped_column(Float)              # seconds since 1970
    company: Mapped[str] = mapped_column(String(64))      # ai.PLATFORM: FleetMind's own, e.g. a staff sign-in
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)      # None: the AI, or an unknown username
    role: Mapped[str] = mapped_column(String(32))         # at that moment; also "ai" and "unknown"
    kind: Mapped[str] = mapped_column(String(16))         # audit.KINDS
    action: Mapped[str] = mapped_column(String(40))
    target: Mapped[str] = mapped_column(String(120))
    details: Mapped[str] = mapped_column(String(500))
    money: Mapped[bool] = mapped_column(Boolean)          # the details are for the company admin only
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)            # sign-ins only
    __table_args__ = (Index("ix_audit_log_company_id", "company", "id"), Index("ix_audit_log_company_at", "company", "at"),
                      Index("ix_audit_log_role_id", "role", "id"))


PLAN_FIELDS = ("name", "every_km", "every_months", "due_date", "last_km", "last_date", "warn_km", "warn_days", "updated_by",
               "updated_at")


def _seq(id_str):
    m = re.search(r"\d+", id_str or "")
    return int(m.group()) if m else 0


def _fingerprint(d):
    return json.dumps(d, sort_keys=True, default=str)


class Replaced(Exception):
    """A newer process saves this company now."""


class NotActive(Exception):
    """The company was disabled or deleted in the meantime: nothing more is written to it."""


class Store:
    """One company's data. Everything here reads and writes only rows of self.company, except the methods under
    "platform" (companies, logins by username, FleetMind's sales list), which app.py uses with care."""

    def __init__(self, url=None, company=DEFAULT_COMPANY, shared=None):
        self.company = company
        if shared is None:
            self.engine = make_engine(url)
            migrate.upgrade(self.engine)
            _use_wal(self.engine)
            self.wlock = threading.Lock()    # one writer at a time
            self.logins = {"version": object()}    # see logins_changed()
        else:
            self.engine, self.wlock, self.logins = shared.engine, shared.wlock, shared.logins
        self.run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        self.slock = threading.Lock()    # one sync at a time (background thread + API)
        self._seen_orders, self._seen_appr, self._seen_plans = {}, {}, {}
        self._final = {}                 # delivered orders already saved: {id: number of photos}
        self._open_appr = set()          # approvals that are "pending" in the database
        self._last_log = 0
        self._last_aut = 0
        self._last_rep = 0
        self._thread = None
        self.epoch, self.replaced = None, False       # see take_over
        self._parts, self._routes, self._sim, self._beat = {}, {}, None, 0.0
        self._owner = None               # (epoch, saved_at) of the process that replaced this one, and since when
        with Session(self.engine) as s, s.begin():
            # no saved day to go on with: approvals left pending by an earlier run can't be applied any more
            if s.get(WorldRun, company) is None:
                for a in s.scalars(select(Approval).where(Approval.company == company, Approval.state == "pending")):
                    a.state, a.updated_at = "expired", _now()

    def for_company(self, company):
        """The same database, another company's data."""
        return Store(company=company, shared=self)

    # ---------- writing ----------
    def is_active(self):
        with Session(self.engine) as s:
            return s.scalar(select(Company.status).where(Company.id == self.company)) == "active"

    @contextmanager
    def _write(self):
        """A session in one transaction, for a change of this company's data. NotActive if the company was disabled or
        deleted: a request that was still running then must not leave rows behind. PostgreSQL: the lock makes a deletion
        by another process wait until this is saved (and then delete it too)."""
        with self.wlock, Session(self.engine) as s, s.begin():
            status = s.scalar(select(Company.status).where(Company.id == self.company).with_for_update(read=True))
            if status != "active":
                raise NotActive(self.company)
            yield s

    # ---------- the audit log (backend/audit.py) ----------
    def _note(self, s, entry):
        """Add an audit.note() to the transaction of the change it is about. None: nothing to say."""
        if entry:
            company = entry["company"] or self.company
            if company not in (self.company, ai.PLATFORM) and s.get(Company, company) is None:
                return                       # about a company that was deleted a moment ago: nothing of it may come back
            s.add(AuditEntry(**entry | {"company": company}))

    def add_audit(self, *entries):
        """Entries in their own transaction. Raises if they can't be written."""
        try:
            with self._write() as s:
                for e in entries:
                    self._note(s, e)
        except Exception:
            log.error("the audit log could not be written: %s", ", ".join(e["action"] for e in entries))
            raise

    def audit(self, company, username=None, role=None, kind=None, since=None, until=None, before=None, limit=50):
        """Platform: entries of one company, or (None) of FleetMind's staff in every company. Newest first."""
        a = AuditEntry
        q = select(a).where(a.company == company if company else (a.role == "superadmin") | (a.company == ai.PLATFORM))
        for value, column, compare in ((username, a.username, operator.eq), (role, a.role, operator.eq), (kind, a.kind, operator.eq),
                                       (since, a.at, operator.ge), (until, a.at, operator.lt), (before, a.id, operator.lt)):
            if value is not None:
                q = q.where(compare(column, value))
        with Session(self.engine) as s:
            return [{c.name: getattr(r, c.name) for c in a.__table__.columns} for r in s.scalars(q.order_by(a.id.desc()).limit(limit))]

    # ---------- platform: companies ----------
    @staticmethod
    def _company_dict(c):
        return {"id": c.id, "name": c.name, "mode": c.mode, "status": c.status, "created_at": c.created_at}

    def companies(self):
        with Session(self.engine) as s:
            return [self._company_dict(c) for c in s.scalars(select(Company).order_by(Company.created_at, Company.id))]

    def add_company(self, cid, name, mode, note=None):
        """The new company, or None if the id is taken, now or by one that was deleted: what is left of that one (a backup,
        an old link, a late request) must never belong to another. Its entry "company.delete" is kept for good.
        note (here and below): what the audit log says about it."""
        with self.wlock, Session(self.engine) as s, s.begin():
            if s.get(Company, cid) is not None or s.scalar(select(AuditEntry.id).where(
                    AuditEntry.company == ai.PLATFORM, AuditEntry.action == "company.delete", AuditEntry.target == cid).limit(1)):
                return None
            c = Company(id=cid, name=name, mode=mode, status="active", created_at=_now())
            s.add(c)
            self._note(s, note and note | {"company": cid, "target": cid})
            return self._company_dict(c)

    def update_company(self, cid, **fields):
        with self.wlock, Session(self.engine) as s, s.begin():
            c = s.get(Company, cid)
            if c is None:
                return None
            for k, v in fields.items():
                setattr(c, k, v)
            return self._company_dict(c)

    def set_company_status(self, cid, status, note=None, only_if=None):
        """The company, or None if there is none, or its status isn't one of only_if. Unless it becomes active, its people
        are signed out, and staff who were looking at it look at the first company again."""
        with self.wlock, Session(self.engine) as s, s.begin():
            c = s.get(Company, cid, with_for_update=True)
            if c is None or (only_if and c.status not in only_if):
                return None
            c.status = status
            if status != "active":
                self._close_logins(s, cid)
            self._note(s, note)
            out = self._company_dict(c)
        self.logins_changed()
        return out

    @staticmethod
    def _close_logins(s, cid):
        staff = select(User.username).where(User.company.is_(None))
        s.execute(update(Login).where(Login.company == cid, Login.username.in_(staff)).values(company=DEFAULT_COMPANY)
                  .execution_options(synchronize_session=False))
        s.execute(delete(Login).where(Login.company == cid))

    def delete_company(self, cid, note=None):
        """Every row of this company in every table that has a company column (so a new table is included by itself), and
        the company. Only one with the status "deleting", never the first one. Can be repeated after a failure. note: kept
        on FleetMind's side. Returns how many rows. Its photos and its running world: Tenants.remove."""
        if cid == DEFAULT_COMPANY:
            raise ValueError("the first company is never deleted")

        def check(s):
            c = s.get(Company, cid, with_for_update=True)
            if c is None or c.status != "deleting":
                raise ValueError("only a disabled company can be deleted")
        with Session(self.engine) as s:
            check(s)
        tables = [t for t in reversed(Base.metadata.sorted_tables) if "company" in t.c]
        n = self.delete_locations_before(float("inf"), company=cid)
        for t in tables:                                 # one by one first, so others can write in between
            if t.name not in ("users", "sessions"):
                with self.wlock, self.engine.begin() as con:
                    n += con.execute(delete(t).where(t.c.company == cid)).rowcount
        with self.wlock, Session(self.engine) as s, s.begin():
            check(s)
            self._close_logins(s, cid)
            for t in tables:                             # also what was written meanwhile
                n += s.execute(delete(t).where(t.c.company == cid)).rowcount
            s.execute(delete(Company).where(Company.id == cid))
            self._note(s, note)
        self.logins_changed()
        return n

    # ---------- users ----------
    def seed_users(self, users, hasher):
        """First start: create the demo accounts (passwords hashed). Existing accounts are left alone."""
        with self._write() as s:
            for u in users:
                if s.get(User, u["username"]) is None:
                    s.add(User(company=None if u["role"] == "superadmin" else self.company,
                               username=u["username"], name=u["name"], role=u["role"],
                               password_hash=hasher(u["password"]), vehicle_id=u.get("vehicle_id"),
                               created_at=_now()))

    @staticmethod
    def _user_dict(u):
        return {"username": u.username, "name": u.name, "role": u.role, "vehicle_id": u.vehicle_id, "company": u.company,
                "status": u.status, "must_change_password": u.must_change_password}

    def people(self):
        """Platform: {company id: its accounts}, for the super admin's list of companies."""
        out = {}
        with Session(self.engine) as s:
            for u in s.scalars(select(User).where(User.company.is_not(None)).order_by(User.username)):
                out.setdefault(u.company, []).append(self._user_dict(u))
        return out

    def staff(self):
        """Platform: FleetMind's own accounts."""
        with Session(self.engine) as s:
            return [self._user_dict(u) for u in s.scalars(select(User).where(User.company.is_(None)).order_by(User.username))]

    def add_user(self, username, name, role, password_hash, vehicle_id=None, first=False, note=None):
        """A new account of this company, on a temporary password. False if the username is taken (in any company), or,
        with first=True, if the company already has an account."""
        with self._write() as s:
            if s.get(User, username) is not None:
                return False
            if first and s.scalars(select(User.username).where(User.company == self.company).limit(1)).first():
                return False
            s.add(User(company=self.company, username=username, name=name, role=role, password_hash=password_hash,
                       vehicle_id=vehicle_id if role == "driver" else None, created_at=_now(), must_change_password=True))
            self._note(s, note)
            return True

    def change_user(self, username, note=None, **fields):
        """Change name, role, vehicle_id or status of an account of this company; returns it, or None if there is none.
        ValueError if the company would be left without an active admin. A new status ends every session of the user."""
        with self._write() as s:
            team = s.scalars(select(User).where(User.company == self.company).with_for_update()).all()
            u = next((x for x in team if x.username == username), None)
            if u is None:
                return None
            admins = [x.username for x in team if (x.role, x.status) == ("logistics_admin", "active")]
            after = (fields.get("role", u.role), fields.get("status", u.status))
            if admins == [u.username] and after != ("logistics_admin", "active"):
                raise ValueError("a company needs at least one active admin: make someone else admin first")
            for k, v in fields.items():
                setattr(u, k, v)
            if u.role != "driver":
                u.vehicle_id = None
            if u.role != "employee":
                s.execute(delete(TruckAssignment).where(TruckAssignment.company == self.company,
                                                        TruckAssignment.username == u.username))
            if "status" in fields:
                s.execute(delete(Login).where(Login.username == u.username))
            self._note(s, note)
            out = self._user_dict(u)
        self.logins_changed()
        return out

    def get_user(self, username):
        """Platform: any account by its username, with the password hash. Only for signing in."""
        with Session(self.engine) as s:
            u = s.get(User, (username or "").strip().lower())
            return None if u is None else self._user_dict(u) | {"password_hash": u.password_hash}

    def company_user(self, username):
        """An account of this company, or None (also when it exists in another company)."""
        u = self.get_user(username)
        return u if u and u["company"] == self.company else None

    def set_password(self, username, password_hash, temporary=False, instead_of=None, note=None):
        """Also ends every session of that user. temporary: they must choose their own at the next sign-in.
        instead_of: only if this is still the saved hash (someone else may just have reset it). True if saved."""
        with self.wlock, Session(self.engine) as s, s.begin():       # any company's account; one that is gone has none
            u = s.get(User, username, with_for_update=True)
            if u is None or (instead_of and u.password_hash != instead_of):
                return False
            u.password_hash, u.must_change_password = password_hash, temporary
            self._note(s, note)
            s.execute(delete(Login).where(Login.username == u.username))
        self.logins_changed()
        return True

    def list_users(self):
        with Session(self.engine) as s:
            return [self._user_dict(u) for u in
                    s.scalars(select(User).where(User.company == self.company).order_by(User.username))]

    # ---------- platform: sessions (used by auth.Sessions) ----------
    def logins_changed(self):
        """Call after saving anything that changes who is signed in or what they may do (a session ended, a role, a
        disabled account): auth.Sessions then forgets what it has cached."""
        self.logins["version"] = object()

    def add_login(self, token_hash, username, company, now, expires, password_hash=None, note=None):
        """False if the account was disabled, or its password (hash) changed, since the sign-in was checked."""
        with self.wlock, Session(self.engine) as s, s.begin():
            if username is not None:
                u = s.get(User, username, with_for_update=True)
                if u is None or u.status != "active" or (password_hash and u.password_hash != password_hash):
                    return False
            s.execute(delete(Login).where(Login.expires_at <= now))          # clean up the expired ones
            s.add(Login(token_hash=token_hash, username=username, company=company, created_at=now, seen_at=now,
                        expires_at=expires))
            self._note(s, note)
            return True

    def get_login(self, token_hash):
        """The session and its account as it is now (user None: a guest, or the account is gone), or None."""
        with Session(self.engine) as s:
            row = s.execute(select(Login, User).outerjoin(User, User.username == Login.username)
                            .where(Login.token_hash == token_hash)).first()
            if row is None:
                return None
            x, u = row
            return {"username": x.username, "company": x.company, "seen_at": x.seen_at, "expires_at": x.expires_at,
                    "user": None if u is None else self._user_dict(u)}

    def update_login(self, token_hash, note=None, **fields):
        with self.wlock, Session(self.engine) as s, s.begin():
            if s.execute(update(Login).where(Login.token_hash == token_hash).values(**fields)).rowcount:
                self._note(s, note)

    def logins_seen(self, hashes, now):
        """These sessions were just used. One that has ended meanwhile stays ended."""
        with self.wlock, Session(self.engine) as s, s.begin():
            s.execute(update(Login).where(Login.token_hash.in_(list(hashes))).values(seen_at=now)
                      .execution_options(synchronize_session=False))

    def end_session(self, token_hash, note=None):
        with self.wlock, Session(self.engine) as s, s.begin():
            if s.execute(delete(Login).where(Login.token_hash == token_hash)).rowcount:
                self._note(s, note)
        self.logins_changed()

    def end_sessions(self, username, note=None):
        """Every session of one user, on all devices."""
        with self.wlock, Session(self.engine) as s, s.begin():
            self._note(s, note)
            s.execute(delete(Login).where(Login.username == username))
        self.logins_changed()

    # ---------- company settings ----------
    def get_settings(self, defaults):
        """defaults with any saved values on top."""
        with Session(self.engine) as s:
            saved = {r.key: r.value.get("v") for r in s.scalars(select(Setting).where(Setting.company == self.company))}
        return {k: saved.get(k, v) for k, v in defaults.items()}

    def set_setting(self, key, value, by=None, note=None):
        """note(the value until now, None if it was never set) -> what the audit log says, or None."""
        with self._write() as s:
            row = s.get(Setting, (self.company, key)) or Setting(company=self.company, key=key)
            if note:
                self._note(s, note(row.value.get("v") if row.value else None))
            row.value, row.updated_by, row.updated_at = {"v": value}, by, _now()
            s.merge(row)

    def change_setting(self, key, change, by=None):
        """Save change(the value until now, or None) in one step, so two changes at once are both kept."""
        with self._write() as s:
            row = s.get(Setting, (self.company, key), with_for_update=True) or Setting(company=self.company, key=key)
            row.value, row.updated_by, row.updated_at = {"v": change(row.value.get("v") if row.value else None)}, by, _now()
            s.merge(row)

    # ---------- company memory ----------
    def add_memory(self, kind, agent, action, reason, ask_first=False, by=None):
        with self._write() as s:
            m = Memory(company=self.company, kind=kind, agent=agent, action=action, reason=reason, ask_first=ask_first, by=by,
                       created_at=_now())
            s.add(m)
            s.flush()
            return self._memory_dict(m)

    def list_memory(self, limit=200):
        with Session(self.engine) as s:
            rows = s.scalars(select(Memory).where(Memory.company == self.company).order_by(Memory.id.desc()).limit(limit))
            return [self._memory_dict(m) for m in rows]

    @staticmethod
    def _memory_dict(m):
        return {"id": m.id, "kind": m.kind, "agent": m.agent, "action": m.action, "reason": m.reason,
                "ask_first": m.ask_first, "by": m.by, "created_at": m.created_at}

    # ---------- dispatcher truck assignments ----------
    def trucks_for(self, username):
        with Session(self.engine) as s:
            return sorted(r.vehicle_id for r in s.scalars(
                select(TruckAssignment).where(TruckAssignment.company == self.company,
                                              TruckAssignment.username == username)))

    def set_trucks(self, username, vehicle_ids, note=None):
        with self._write() as s:
            self._note(s, note)
            for r in s.scalars(select(TruckAssignment).where(TruckAssignment.company == self.company,
                                              TruckAssignment.username == username)):
                s.delete(r)
            for vid in sorted(set(vehicle_ids)):
                s.add(TruckAssignment(company=self.company, username=username, vehicle_id=vid))

    def seed_trucks(self, username, vehicle_ids):
        """First start only: an employee with no assignments yet gets these."""
        if not self.trucks_for(username):
            self.set_trucks(username, vehicle_ids)

    # ---------- start-up ----------
    def next_seq(self):
        """Last order and approval numbers used, so a restarted sim continues the numbering."""
        with Session(self.engine) as s:
            return (s.scalar(select(func.max(Order.seq)).where(Order.company == self.company)) or 0,
                    s.scalar(select(func.max(Approval.seq)).where(Approval.company == self.company)) or 0)

    def seed_leads(self, leads, drafts=None, state=None):
        """First start: put the GTM leads (and any existing drafts / statuses) in the database.
        Later starts only add leads that are new in the leads file."""
        drafts, state = drafts or {}, state or {}
        with self.wlock, Session(self.engine) as s, s.begin():
            have = {r.id: r for r in s.scalars(select(Lead))}
            for i, lead in enumerate(leads):
                row = have.get(lead["id"])
                if row is None:
                    s.add(Lead(id=lead["id"], position=i, info=lead,
                               status=state.get("status", {}).get(lead["id"], "draft"),
                               draft=drafts.get(lead["id"]), opens=state.get("opens", {}).get(lead["id"], []),
                               updated_at=_now()))
                else:
                    row.position, row.info = i, lead
                    if row.draft is None and drafts.get(lead["id"]):
                        row.draft = drafts[lead["id"]]

    # ---------- GTM ----------
    def load_leads(self):
        with Session(self.engine) as s:
            rows = list(s.scalars(select(Lead).order_by(Lead.position)))
            return ([r.info for r in rows], {r.id: r.draft for r in rows if r.draft},
                    {r.id: r.status for r in rows if r.status != "draft"}, {r.id: list(r.opens) for r in rows if r.opens})

    def save_lead(self, lid, **fields):
        with self.wlock, Session(self.engine) as s, s.begin():
            row = s.get(Lead, lid)
            if row is None:
                return
            for k, v in fields.items():
                setattr(row, k, v)
            row.updated_at = _now()

    # ---------- the running day: taking over and loading (see tenants.Tenant) ----------
    def take_over(self):
        """This process saves the company from now on; an older one can't any more. Returns what was saved last:
        {"run", "format" (0: nothing), "sim", "parts"}."""
        mine = WorldRun.company == self.company
        with self.wlock, Session(self.engine) as s, s.begin():
            # one UPDATE, not read + write: waits for a save in progress, and two starting servers get two numbers
            if not s.execute(update(WorldRun).where(mine).values(epoch=WorldRun.epoch + 1)).rowcount:
                s.add(WorldRun(company=self.company, epoch=1, run=self.run, format=0, sim=0.0, saved_at=_now()))
                s.flush()
            r = s.scalars(select(WorldRun).where(mine)).one()
            parts = {p.part: p.data for p in s.scalars(select(WorldPart).where(WorldPart.company == self.company))
                     if not p.part.startswith("unread")}
            self._parts = {k: None for k in parts if k.startswith("route:")}      # so old ones are cleaned up
            self._open_appr = set(s.scalars(select(Approval.id).where(Approval.company == self.company,
                                                                      Approval.state == "pending")))
            self.epoch = r.epoch
            return {"run": r.run, "format": r.format, "sim": r.sim, "parts": parts}

    def set_aside(self, parts):
        """Keep parts that can't be read under another name, so the next save doesn't overwrite them."""
        with self.wlock, Session(self.engine) as s, s.begin():
            for p in s.scalars(select(WorldPart).where(WorldPart.company == self.company, WorldPart.part.in_(list(parts)))).all():
                s.add(WorldPart(company=self.company, part=f"unread{self.epoch}:{p.part}", data=p.data))
                s.delete(p)

    def part(self, name):
        """The text of one world part, or None."""
        with Session(self.engine) as s:
            p = s.get(WorldPart, (self.company, name))
            return p and p.data

    def real_order_since(self, seq, typed=False):
        """Is there an order after number seq that is not one of the demo tour? typed: only one a person made (a
        simulation makes its own)."""
        q = select(Order.id).where(Order.company == self.company, Order.seq > seq,
                                   Order.data["sample"].as_boolean().is_not(True))
        if typed:
            q = q.where(Order.data["created_by"].as_string().is_not(None))
        with Session(self.engine) as s:
            return s.scalar(q.limit(1)) is not None

    def load_orders(self, ids):
        """{id: the full order}, in the order they were made."""
        with Session(self.engine) as s:
            return {r.id: r.data for r in s.scalars(select(Order).where(Order.company == self.company, Order.id.in_(list(ids)))
                                                    .order_by(Order.seq))}

    def run_orders(self, run=None, since=None):
        """The open orders of a run (None: the newest one) and those delivered after `since`: the fallback when the
        saved day can't be read."""
        with Session(self.engine) as s:
            mine = Order.company == self.company
            run = run or s.scalar(select(Order.run).where(mine).order_by(Order.seq.desc()).limit(1))
            q = select(Order.id).where(mine, Order.run == run, (Order.status != "delivered") | (Order.delivered_sim >= since))
            return self.load_orders(s.scalars(q))

    def pending_approvals(self):
        """Those that can still be applied, as World.approvals has them."""
        with Session(self.engine) as s:
            rows = s.scalars(select(Approval).where(Approval.company == self.company, Approval.state == "pending")
                             .order_by(Approval.seq))
            return [{"id": r.id, "event": r.event, "title": r.title, "summary": r.summary, "state": r.state,
                     "recommended": r.recommended, "created": r.created_sim} | {k: r.data.get(k) for k in APPROVAL_DATA}
                    for r in rows if is_task(r.data.get("apply"))]

    def go_on(self, run, world):
        """`world` continues this run: what it has now is already saved."""
        self.run = run["run"]
        self._last_log, self._last_aut, self._last_rep = (world.seq.get(k, 0) for k in ("log", "aut", "rep"))
        self._final = {jid: len(j.get("photos") or []) for jid, j in world.jobs.items() if j["status"] == "delivered"}

    def still_mine(self):
        """False once a newer process has taken over this company."""
        if self.epoch and not self.replaced:
            with Session(self.engine) as s:
                self._check(s.scalar(select(WorldRun.epoch).where(WorldRun.company == self.company)) == self.epoch)
        return not self.replaced

    def _check(self, mine):
        if not mine and not self.replaced:
            self.replaced = True
            log.warning("company %s: a newer FleetMind process has taken over; this one saves nothing more and refuses "
                        "changes", self.company)

    # ---------- world sync ----------
    def sync(self, world, forget=(), settings=None, by=None, keep=None):
        """Copy what is new or changed in the live world. In the same transaction, so the saved day and they never
        disagree: forget: orders to delete; settings: {key: value}; keep: {name: text, or None to delete it} in world_parts.
        Returns how many rows; 0 if replaced."""
        with self.slock:
            try:
                return 0 if self.replaced else self._sync(world, list(forget), settings or {}, by, keep or {})
            except Replaced:
                self._check(False)
                return 0

    def _sync(self, world, forget, settings, by, keep):
        with world.lock:
            orders = []
            for jid, j in world.jobs.items():
                if jid in self._final and self._final[jid] == len(j.get("photos") or []):
                    continue
                fp = _fingerprint(j)
                if self._seen_orders.get(jid) != fp:
                    orders.append((jid, dict(j), fp))
            apprs = []
            for aid, a in world.approvals.items():
                clean = snapshot.plain(a, "apply")
                fp = _fingerprint(clean)
                if self._seen_appr.get(aid) != fp:
                    apprs.append((aid, clean, fp))
            logs = [dict(e) for e in world.log if e["id"] > self._last_log]
            auton = [dict(e) for e in getattr(world, "autonomy_events", ()) if e["id"] > self._last_aut]
            reps = [dict(e) for e in getattr(world, "report_events", ()) if e["id"] > self._last_rep]
            notes = list(getattr(world, "audit_events", ()))
            dropped = self._open_appr - world.approvals.keys()      # taken off the list with their order or vehicle
            plans = {pid: (dict(p), _fingerprint(p)) for pid, p in world.service_plans.items()}
            sim, parts, routes = world.sim, {}, {}
            if self.epoch:
                parts = {k: t for k, t in snapshot.pack(world).items() if self._parts.get(k) != t}
                routes = {f"route:{vid}": v["route"] for vid, v in world.vehicles.items() if v["route"]}
        # a route is never changed in place, so "the same list" means unchanged
        new_routes = {k: r for k, r in routes.items() if self._routes.get(k) is not r}
        old_routes = [k for k in self._parts if k.startswith("route:") and k not in routes]
        new_plans = {pid: p for pid, (p, fp) in plans.items() if self._seen_plans.get(pid) != fp}
        old_plans = [pid for pid in self._seen_plans if pid not in plans]
        moved = parts or new_routes or old_routes or (world.SIMULATED and sim != self._sim) \
            or time.monotonic() - self._beat > BEAT_S
        if not (orders or apprs or logs or auton or reps or notes or dropped or forget or settings or keep or new_plans or old_plans
                or (self.epoch and moved)):
            self.still_mine()
            return 0
        parts |= {k: json.dumps(r) for k, r in new_routes.items()}
        now = _now()
        with self.wlock, Session(self.engine) as s, s.begin():
            if self.epoch:             # first of all: is this still the process that saves this company?
                mine = (WorldRun.company == self.company, WorldRun.epoch == self.epoch)
                if not s.execute(update(WorldRun).where(*mine).values(run=self.run, format=snapshot.FORMAT, sim=sim,
                                                                      saved_at=now)).rowcount:
                    raise Replaced
                if parts:              # not merge(): it reads every long text back first, while everyone waits for wlock
                    put = (sqlite if self.engine.dialect.name == "sqlite" else postgresql).insert(WorldPart.__table__)
                    s.execute(put.on_conflict_do_update(index_elements=["company", "part"], set_={"data": put.excluded.data}),
                              [{"company": self.company, "part": k, "data": t} for k, t in parts.items()])
                if old_routes:
                    s.execute(delete(WorldPart).where(WorldPart.company == self.company, WorldPart.part.in_(old_routes)))
            if forget:
                s.execute(delete(Order).where(Order.company == self.company, Order.id.in_(forget)))
            if dropped:
                s.execute(update(Approval).where(Approval.company == self.company, Approval.id.in_(list(dropped)))
                          .values(state="expired", updated_at=now))
            for k, v in settings.items():
                s.merge(Setting(company=self.company, key=k, value={"v": v}, updated_by=by, updated_at=now))
            for k, text in keep.items():
                if text is None:
                    s.execute(delete(WorldPart).where(WorldPart.company == self.company, WorldPart.part == k))
                else:
                    s.merge(WorldPart(company=self.company, part=k, data=text))
            for pid, p in new_plans.items():
                s.merge(ServicePlan(company=self.company, id=pid, vehicle=p["vehicle_id"], **{k: p[k] for k in PLAN_FIELDS}))
            if old_plans:
                s.execute(delete(ServicePlan).where(ServicePlan.company == self.company, ServicePlan.id.in_(old_plans)))
            for jid, j, _ in orders:
                row = s.get(Order, (self.company, jid)) or Order(company=self.company, id=jid, seq=_seq(jid), run=self.run)
                row.pickup, row.dropoff = j["pickup"]["name"], j["dropoff"]["name"]
                row.weight, row.cargo, row.priority = int(j["weight"]), j["cargo"], j["priority"]
                row.status, row.vehicle, row.late = j["status"], j["vehicle"], bool(j["late"])
                row.created_sim, row.delivered_sim = j["created"], j["delivered_at"]
                row.data = json.loads(_fingerprint(j))
                row.updated_at = now
                s.merge(row)
            for aid, a, _ in apprs:
                row = s.get(Approval, (self.company, aid)) or Approval(company=self.company, id=aid, seq=_seq(aid), run=self.run)
                row.event, row.title, row.summary = a.get("event", ""), a.get("title", ""), a.get("summary", "")
                row.state, row.recommended = a.get("state", "pending"), a.get("recommended")
                row.decision, row.decided_sim = a.get("decision"), a.get("decided_at")
                row.decided_by = a.get("decided_by")
                row.created_sim = a.get("created", "")
                row.data = json.loads(_fingerprint({k: a.get(k) for k in APPROVAL_DATA}))
                row.updated_at = now
                s.merge(row)
            for e in logs:
                if e["kind"] in DECISION_KINDS:
                    s.add(Decision(company=self.company, run=self.run, log_id=e["id"], sim_time=e["t"], agent=e["agent"], kind=e["kind"],
                                   text=e["text"], model=e.get("model"), created_at=now))
            week = iso_week(datetime.now(timezone.utc))
            for e in auton:
                s.add(AutonomyEvent(company=self.company, run=self.run, week=week, kind=e["kind"], outcome=e["outcome"], ref=e.get("ref"),
                                    sim_time=e.get("sim", ""), created_at=now))
            for e in reps:
                s.add(ReportEvent(company=self.company, run=self.run, week=week, metric=e["metric"], value=float(e["value"]),
                                  detail=json.loads(_fingerprint(e.get("detail") or {})), sample=bool(e.get("sample", True)),
                                  sim_time=e.get("sim", ""), created_at=now))
            for e in notes:
                self._note(s, e)
        if notes:                            # saved: only now they leave the world, so a failed save tries them again
            with world.lock:
                del world.audit_events[:len(notes)]
        self._seen_plans = {pid: fp for pid, (_, fp) in plans.items()}
        self._parts |= parts
        for k in old_routes:
            del self._parts[k]
        self._routes, self._sim, self._beat = routes, sim, time.monotonic()
        for jid in forget:
            self._seen_orders.pop(jid, None)
            self._final.pop(jid, None)
        self._open_appr -= dropped
        if auton:
            self._last_aut = auton[-1]["id"]
        if reps:
            self._last_rep = reps[-1]["id"]
        for jid, j, fp in orders:
            self._seen_orders[jid] = fp
            if j["status"] == "delivered":
                self._final[jid] = len(j.get("photos") or [])
                self._seen_orders.pop(jid, None)
        for aid, a, fp in apprs:
            self._seen_appr[aid] = fp
            (self._open_appr.add if a.get("state", "pending") == "pending" else self._open_appr.discard)(aid)
        if logs:
            self._last_log = logs[-1]["id"]
        return len(orders) + len(apprs) + len(logs)

    def start(self, world, every_s=2.0):
        def loop():
            while not world.stopped:
                time.sleep(every_s)
                try:
                    self._watch_owner() if self.replaced else self.sync(world)
                except Exception as e:  # noqa: BLE001 - never let storage stop the sim
                    log.exception("company %s: saving failed", self.company)
                    world.add_log("Orchestrator", f"Database sync failed: {type(e).__name__}", "alert")
                    time.sleep(10)
        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()

    def _watch_owner(self):
        """Replaced, but the new process shows no sign of life (its deploy failed)? Then stop, so the host starts the app
        again and it goes on with the saved data. This one's own world may be older, so it must not just save again."""
        with Session(self.engine) as s:
            now = s.execute(select(WorldRun.epoch, WorldRun.saved_at).where(WorldRun.company == self.company)).first()
        if self._owner is None or self._owner[0] != now:
            self._owner = (now, time.monotonic())
        elif time.monotonic() - self._owner[1] > OWNER_GONE_S:
            log.error("the process that took over company %s is gone: stopping, start the app again", self.company)
            self._give_up()

    def _give_up(self):
        os.kill(os.getpid(), signal.SIGTERM)

    # ---------- autonomy metrics ----------
    def autonomy_counts(self, weeks):
        """{week: {kind: {"auto", "approval", "undone"}}} for the given ISO weeks."""
        out = {w: {} for w in weeks}
        with Session(self.engine) as s:
            q = (select(AutonomyEvent.week, AutonomyEvent.kind, AutonomyEvent.outcome, func.count())
                 .where(AutonomyEvent.company == self.company, AutonomyEvent.week.in_(list(weeks)))
                 .group_by(AutonomyEvent.week, AutonomyEvent.kind, AutonomyEvent.outcome))
            for week, kind, outcome, n in s.execute(q):
                out[week].setdefault(kind, {"auto": 0, "approval": 0, "undone": 0})[outcome] = n
        return out

    def report_events(self, week):
        """[{metric, value, detail, sample, sim_time}] saved for one ISO week, oldest first."""
        with Session(self.engine) as s:
            rows = s.scalars(select(ReportEvent).where(ReportEvent.company == self.company, ReportEvent.week == week).order_by(ReportEvent.id))
            return [{"metric": r.metric, "value": r.value, "detail": r.detail, "sample": r.sample,
                     "sim_time": r.sim_time} for r in rows]

    # ---------- invoices ----------
    def get_order(self, order_id):
        """A saved order with the full job (data), or None."""
        with Session(self.engine) as s:
            r = s.get(Order, (self.company, order_id))
            return None if r is None else {c.name: getattr(r, c.name) for c in Order.__table__.columns}

    def create_invoice(self, order_id, company, build, by=None, note=None):
        """(invoice, created). The order's invoice if it already has one (same number every time); otherwise the
        company's next number: build(seq) -> invoice dict with "number". note(invoice): for the audit log."""
        with self._write() as s:
            old = s.scalars(select(Invoice).where(Invoice.company == company, Invoice.order_id == order_id)).first()
            if old is not None:
                return old.data, False
            seq = (s.scalar(select(func.max(Invoice.seq)).where(Invoice.company == company)) or 0) + 1
            inv = build(seq)
            s.add(Invoice(number=inv["number"], company=company, seq=seq, order_id=order_id, data=inv,
                          created_by=by, created_at=_now()))
            self._note(s, note and note(inv))
            return inv, True

    def invoices(self, company, limit=200):
        with Session(self.engine) as s:
            q = select(Invoice).where(Invoice.company == company).order_by(Invoice.seq.desc()).limit(limit)
            return [r.data for r in s.scalars(q)]

    def invoice(self, number):
        with Session(self.engine) as s:
            r = s.get(Invoice, (self.company, number))
            return None if r is None else r.data

    def invoiced_orders(self, company):
        with Session(self.engine) as s:
            return set(s.scalars(select(Invoice.order_id).where(Invoice.company == company)))

    # ---------- live GPS (backend/tracking.py) ----------
    def save_locations(self, points):
        """points: [(vehicle, trackers.Reading)]. One that is already there (the same vehicle and time) is skipped."""
        if not points:
            return
        insert = (sqlite if self.engine.dialect.name == "sqlite" else postgresql).insert
        rows = [{"company": self.company, "vehicle": vid, "at": r.at.timestamp(), "lat": r.lat, "lon": r.lon,
                 "speed_kmh": r.speed_kmh, "heading": r.heading, "odometer_km": r.odometer_km} for vid, r in points]
        with self._write() as s:
            s.execute(insert(Location.__table__).on_conflict_do_nothing(), rows)

    def locations(self, vehicle, start, end):
        """One vehicle's positions from start up to end (seconds since 1970), oldest first."""
        with Session(self.engine) as s:
            q = select(Location).where(Location.company == self.company, Location.vehicle == vehicle, Location.at >= start,
                                       Location.at < end).order_by(Location.at)
            return [self._location(r) for r in s.scalars(q)]

    def latest_location(self, vehicle):
        with Session(self.engine) as s:
            r = s.scalars(select(Location).where(Location.company == self.company, Location.vehicle == vehicle)
                          .order_by(Location.at.desc()).limit(1)).first()
            return r and self._location(r)

    @staticmethod
    def _location(r):
        return {k: getattr(r, k) for k in ("at", "lat", "lon", "speed_kmh", "heading", "odometer_km")}

    def delete_locations_before(self, before, vehicle=None, since=None, company=None, batch=5000):
        """Delete positions older than `before` (seconds since 1970), and not older than `since`, of one vehicle or of all,
        a batch at a time. Returns how many. backend/retention.py does this every day, after the company's location_days.
        company: platform only."""
        where, n = [Location.company == (company or self.company)], 0
        if before != float("inf"):
            where.append(Location.at < before)
        if since is not None:
            where.append(Location.at >= since)
        if vehicle is not None:
            where.append(Location.vehicle == vehicle)
        while True:
            with self.wlock, Session(self.engine) as s, s.begin():
                last = s.scalar(select(Location.at).where(*where).order_by(Location.at).offset(batch - 1).limit(1))
                n += s.execute(delete(Location).where(*where, *([] if last is None else [Location.at <= last]))
                               .execution_options(synchronize_session=False)).rowcount
            if last is None:
                return n
            time.sleep(0.02)                             # others write in between

    def tracker(self, provider):
        """{"sealed_key", "units", "connected_by", "connected_at"} or None."""
        with Session(self.engine) as s:
            r = s.get(Tracker, (self.company, provider))
            return None if r is None else {k: getattr(r, k) for k in ("sealed_key", "units", "connected_by", "connected_at")}

    def save_tracker(self, provider, sealed_key=None, units=None, by=None, note=None):
        """A new account or key (sealed_key), or which vehicle is which (units). None = as it was."""
        with self._write() as s:
            r = s.get(Tracker, (self.company, provider))
            if r is None:
                if sealed_key is None:
                    return
                r = Tracker(company=self.company, provider=provider, units={})
                s.add(r)
            if sealed_key is not None:
                r.sealed_key, r.connected_by, r.connected_at = sealed_key, by, _now()
            if units is not None:
                r.units = dict(units)
            self._note(s, note)

    def delete_tracker(self, provider, note=None):
        with self._write() as s:
            self._note(s, note)
            s.execute(delete(Tracker).where(Tracker.company == self.company, Tracker.provider == provider))

    def devices(self, imeis=None):
        """{imei: vehicle} of this company. imeis: only these."""
        q = select(GpsDevice.imei, GpsDevice.vehicle).where(GpsDevice.company == self.company).order_by(GpsDevice.imei)
        if imeis is not None:
            q = q.where(GpsDevice.imei.in_(list(imeis)))
        with Session(self.engine) as s:
            return {imei: vehicle for imei, vehicle in s.execute(q)}

    def add_device(self, imei, vehicle, by=None, note=None):
        """False if the device is already in use, here or in another company."""
        insert = (sqlite if self.engine.dialect.name == "sqlite" else postgresql).insert
        with self._write() as s:
            t = GpsDevice.__table__                 # returning: PostgreSQL gives no usable rowcount for an insert
            done = s.execute(insert(t).values(imei=imei, company=self.company, vehicle=vehicle, added_by=by, added_at=_now())
                             .on_conflict_do_nothing().returning(t.c.imei)).first() is not None
            self._note(s, note if done else None)
            return done

    def remove_device(self, imei, note=None):
        with self._write() as s:
            done = s.execute(delete(GpsDevice).where(GpsDevice.company == self.company, GpsDevice.imei == imei)).rowcount == 1
            self._note(s, note if done else None)
            return done

    def device_owner(self, imei):
        """Platform: (company, vehicle) of a device, or None. Only for the gateway route."""
        with Session(self.engine) as s:
            d = s.get(GpsDevice, imei)
            return None if d is None else (d.company, d.vehicle)

    # ---------- fuel cards, mileage and service plans (backend/fuel_service.py) ----------
    def load_service_plans(self):
        """{id: plan} for World.service_plans. From then on _sync saves what changes there."""
        with Session(self.engine) as s:
            plans = {p.id: {"id": p.id, "vehicle_id": p.vehicle} | {k: getattr(p, k) for k in PLAN_FIELDS} for p in
                     s.scalars(select(ServicePlan).where(ServicePlan.company == self.company).order_by(ServicePlan.name))}
        self._seen_plans = {pid: _fingerprint(p) for pid, p in plans.items()}
        return plans

    def import_keys(self, kind):
        """The keys of the rows that are already there, so a file can't add them again."""
        t = FuelTransaction if kind == "fuel" else OdometerReading
        with Session(self.engine) as s:
            return set(s.scalars(select(t.key).where(t.company == self.company)))

    def save_import(self, iid, kind, filename, fuel, readings, duplicates, refused, sample, by=None, note=None):
        """One file, all in one transaction. Rows that are there already (two people import the same file at the same
        moment) are skipped. Returns the import as in imports(), or None if nothing was new. note(import): for the
        audit log, also in undo_import."""
        insert = (sqlite if self.engine.dialect.name == "sqlite" else postgresql).insert
        with self._write() as s:
            added = {}
            for model, rows in ((FuelTransaction, fuel), (OdometerReading, readings)):
                t, n = model.__table__, 0
                for i in range(0, len(rows), 500):            # a statement takes a limited number of values
                    part = [r | {"company": self.company, "import_id": iid} for r in rows[i:i + 500]]
                    n += len(s.execute(insert(t).values(part).on_conflict_do_nothing().returning(t.c.key)).all())
                added[model] = n
            wanted, n = (len(fuel), added[FuelTransaction]) if kind == "fuel" else (len(readings), added[OdometerReading])
            if not n:
                return None
            x = FileImport(company=self.company, id=iid, kind=kind, filename=filename, rows=n, refused=refused, sample=sample,
                           duplicates=duplicates + wanted - n, created_by=by, created_at=_now())
            s.add(x)
            self._note(s, note and note(self._import_dict(x)))
            return self._import_dict(x)

    @staticmethod
    def _import_dict(x):
        return {c.name: getattr(x, c.name) for c in FileImport.__table__.columns if c.name != "company"}

    def imports(self, limit=100):
        with Session(self.engine) as s:
            return [self._import_dict(x) for x in s.scalars(select(FileImport).where(FileImport.company == self.company)
                                                            .order_by(FileImport.created_at.desc(), FileImport.id).limit(limit))]

    def undo_import(self, iid, by=None, note=None):
        """Delete the rows of one import. Returns (the import, its vehicles with an odometer reading), or None if there is
        no such import or it is undone already."""
        def mine(t):
            return t.company == self.company, t.import_id == iid
        with self._write() as s:
            x = s.get(FileImport, (self.company, iid), with_for_update=True)
            if x is None or x.undone_at:
                return None
            vehicles = set(s.scalars(select(OdometerReading.vehicle).where(*mine(OdometerReading)).distinct()))
            for t in (FuelTransaction, OdometerReading):
                s.execute(delete(t).where(*mine(t)))
            x.undone_by, x.undone_at = by, _now()
            self._note(s, note and note(self._import_dict(x)))
            return self._import_dict(x), vehicles

    def fuel(self, start, end, vehicle=None):
        """Fuel card rows from start to end ("2026-12-01", both included), newest first."""
        t = FuelTransaction
        q = select(t).where(t.company == self.company, t.date >= start, t.date <= end)
        if vehicle is not None:
            q = q.where(t.vehicle == vehicle)
        names = [c.name for c in t.__table__.columns if c.name not in ("company", "vehicle")]
        with Session(self.engine) as s:
            return [{"vehicle_id": r.vehicle} | {k: getattr(r, k) for k in names} for r in
                    s.scalars(q.order_by(t.date.desc(), func.coalesce(t.time, "").desc(), t.key))]

    def odometer_readings(self, start="", end="9999", vehicles=None):
        """{vehicle: [("2026-12-01T14:05:00" or "2026-12-01", km), ...]}, oldest first. Without a time: the evening."""
        t, out = OdometerReading, {}
        q = select(t).where(t.company == self.company, t.date >= start, t.date <= end)
        if vehicles is not None:
            q = q.where(t.vehicle.in_(list(vehicles)))
        with Session(self.engine) as s:
            for r in s.scalars(q):
                out.setdefault(r.vehicle, []).append((f"{r.date}T{r.time}" if r.time else r.date, r.km))
        return {vid: sorted(p, key=lambda x: (x[0] if "T" in x[0] else x[0] + "T24", x[1])) for vid, p in out.items()}

    # ---------- history for the API ----------
    def history(self, what, limit=100, status=None):
        limit = max(1, min(int(limit), 1000))
        model = {"orders": Order, "approvals": Approval, "decisions": Decision}[what]
        q = select(model).where(model.company == self.company)
        if status and what != "decisions":
            q = q.where(model.status == status if what == "orders" else model.state == status)
        q = q.order_by((model.id if what == "decisions" else model.seq).desc()).limit(limit)
        with Session(self.engine) as s:
            rows = [{c.name: getattr(r, c.name) for c in model.__table__.columns} for r in s.scalars(q)]
        if what == "approvals":          # what it will do inside is not for the screen
            rows = [r | {"data": {k: v for k, v in r["data"].items() if k != "apply"}} for r in rows]
        return rows
