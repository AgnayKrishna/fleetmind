"""Storage (SQLAlchemy: PostgreSQL, or SQLite locally and in tests) so orders, approvals, agent decisions and GTM leads survive restarts.

The simulation itself is unchanged: it keeps running in memory. A background thread copies
new and changed orders, approvals and decision log lines into the database every couple of
seconds (Store.sync). After a restart the live sim starts fresh as before, but the history is
kept, order / approval numbers carry on where they stopped, and approvals that were still
pending are marked "expired" (their actions belonged to the old run and can't be applied).

DATABASE_URL picks the database (postgresql://... on the live site). Default: the SQLite file backend/fleetmind.db,
not in git. The tables are made and changed by migrations: see backend/migrate.py.
"""
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import JSON, Boolean, Float, Integer, TypeDecorator, create_engine, delete, func, select, update
from sqlalchemy import String as _String
from sqlalchemy import Text as _Text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from . import migrate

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
    return json.dumps(value).replace("\\u0000", "")


class Base(DeclarativeBase):
    pass


def make_engine(url=None):
    url = migrate.normal_url(url or os.getenv("DATABASE_URL") or DEFAULT_URL)
    if url.startswith("sqlite"):
        return create_engine(url, json_serializer=_to_json, connect_args={"check_same_thread": False, "timeout": 15})
    # pre_ping and recycle: hosts close idle connections, and a database restart must not break the app
    return create_engine(url, json_serializer=_to_json, pool_pre_ping=True, pool_recycle=300, pool_size=10,
                         max_overflow=10, connect_args={"connect_timeout": 10})


class Company(Base):
    """One carrier. Every other table has a company column, except gtm_leads (FleetMind's own sales list)."""
    __tablename__ = "companies"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    mode: Mapped[str] = mapped_column(String(16))         # simulation (sample fleet) | live (its own fleet)
    status: Mapped[str] = mapped_column(String(16))       # active | disabled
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
    data: Mapped[dict] = mapped_column(JSON)          # options, notes, fallback
    updated_at: Mapped[str] = mapped_column(String(32))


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


def _seq(id_str):
    m = re.search(r"\d+", id_str or "")
    return int(m.group()) if m else 0


def _fingerprint(d):
    return json.dumps(d, sort_keys=True, default=str)


class Store:
    """One company's data. Everything here reads and writes only rows of self.company, except the methods under
    "platform" (companies, logins by username, FleetMind's sales list), which app.py uses with care."""

    def __init__(self, url=None, company=DEFAULT_COMPANY, shared=None):
        self.company = company
        if shared is None:
            self.engine = make_engine(url)
            migrate.upgrade(self.engine)
            self.wlock = threading.Lock()    # one writer at a time
            self.logins = {"version": object()}    # see logins_changed()
        else:
            self.engine, self.wlock, self.logins = shared.engine, shared.wlock, shared.logins
        self.run = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        self.slock = threading.Lock()    # one sync at a time (background thread + API)
        self._seen_orders, self._seen_appr, self._final = {}, {}, set()
        self._last_log = 0
        self._last_aut = 0
        self._last_rep = 0
        self._thread = None
        with Session(self.engine) as s, s.begin():
            # approvals left pending by the previous run can't be applied any more
            for a in s.scalars(select(Approval).where(Approval.company == company, Approval.state == "pending")):
                a.state, a.updated_at = "expired", _now()

    def for_company(self, company):
        """The same database, another company's data."""
        return Store(company=company, shared=self)

    # ---------- platform: companies ----------
    @staticmethod
    def _company_dict(c):
        return {"id": c.id, "name": c.name, "mode": c.mode, "status": c.status, "created_at": c.created_at}

    def companies(self):
        with Session(self.engine) as s:
            return [self._company_dict(c) for c in s.scalars(select(Company).order_by(Company.created_at, Company.id))]

    def add_company(self, cid, name, mode):
        """The new company, or None if the id is taken."""
        with self.wlock, Session(self.engine) as s, s.begin():
            if s.get(Company, cid) is not None:
                return None
            c = Company(id=cid, name=name, mode=mode, status="active", created_at=_now())
            s.add(c)
            return self._company_dict(c)

    def update_company(self, cid, **fields):
        with self.wlock, Session(self.engine) as s, s.begin():
            c = s.get(Company, cid)
            if c is None:
                return None
            for k, v in fields.items():
                setattr(c, k, v)
            return self._company_dict(c)

    # ---------- users ----------
    def seed_users(self, users, hasher):
        """First start: create the demo accounts (passwords hashed). Existing accounts are left alone."""
        with self.wlock, Session(self.engine) as s, s.begin():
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

    def add_user(self, username, name, role, password_hash, vehicle_id=None, first=False):
        """A new account of this company, on a temporary password. False if the username is taken (in any company), or,
        with first=True, if the company already has an account."""
        with self.wlock, Session(self.engine) as s, s.begin():
            if s.get(User, username) is not None:
                return False
            if first and s.scalars(select(User.username).where(User.company == self.company).limit(1)).first():
                return False
            s.add(User(company=self.company, username=username, name=name, role=role, password_hash=password_hash,
                       vehicle_id=vehicle_id if role == "driver" else None, created_at=_now(), must_change_password=True))
            return True

    def change_user(self, username, **fields):
        """Change name, role, vehicle_id or status of an account of this company; returns it, or None if there is none.
        ValueError if the company would be left without an active admin. A new status ends every session of the user."""
        with self.wlock, Session(self.engine) as s, s.begin():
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

    def set_password(self, username, password_hash, temporary=False, instead_of=None):
        """Also ends every session of that user. temporary: they must choose their own at the next sign-in.
        instead_of: only if this is still the saved hash (someone else may just have reset it). True if saved."""
        with self.wlock, Session(self.engine) as s, s.begin():
            u = s.get(User, username, with_for_update=True)
            if u is None or (instead_of and u.password_hash != instead_of):
                return False
            u.password_hash, u.must_change_password = password_hash, temporary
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

    def add_login(self, token_hash, username, company, now, expires, password_hash=None):
        """False if the account was disabled, or its password (hash) changed, since the sign-in was checked."""
        with self.wlock, Session(self.engine) as s, s.begin():
            if username is not None:
                u = s.get(User, username, with_for_update=True)
                if u is None or u.status != "active" or (password_hash and u.password_hash != password_hash):
                    return False
            s.execute(delete(Login).where(Login.expires_at <= now))          # clean up the expired ones
            s.add(Login(token_hash=token_hash, username=username, company=company, created_at=now, seen_at=now,
                        expires_at=expires))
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

    def update_login(self, token_hash, **fields):
        with self.wlock, Session(self.engine) as s, s.begin():
            s.execute(update(Login).where(Login.token_hash == token_hash).values(**fields))

    def end_session(self, token_hash):
        with self.wlock, Session(self.engine) as s, s.begin():
            s.execute(delete(Login).where(Login.token_hash == token_hash))
        self.logins_changed()

    def end_sessions(self, username):
        """Every session of one user, on all devices."""
        with self.wlock, Session(self.engine) as s, s.begin():
            s.execute(delete(Login).where(Login.username == username))
        self.logins_changed()

    # ---------- company settings ----------
    def get_settings(self, defaults):
        """defaults with any saved values on top."""
        with Session(self.engine) as s:
            saved = {r.key: r.value.get("v") for r in s.scalars(select(Setting).where(Setting.company == self.company))}
        return {k: saved.get(k, v) for k, v in defaults.items()}

    def set_setting(self, key, value, by=None):
        with self.wlock, Session(self.engine) as s, s.begin():
            row = s.get(Setting, (self.company, key)) or Setting(company=self.company, key=key)
            row.value, row.updated_by, row.updated_at = {"v": value}, by, _now()
            s.merge(row)

    # ---------- company memory ----------
    def add_memory(self, kind, agent, action, reason, ask_first=False, by=None):
        with self.wlock, Session(self.engine) as s, s.begin():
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

    def set_trucks(self, username, vehicle_ids):
        with self.wlock, Session(self.engine) as s, s.begin():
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

    # ---------- world sync ----------
    def sync(self, world):
        """Copy new / changed orders, approvals and decision log lines from the live world."""
        with self.slock:
            return self._sync(world)

    def _sync(self, world):
        with world.lock:
            orders = []
            for jid, j in world.jobs.items():
                if jid in self._final:
                    continue
                fp = _fingerprint(j)
                if self._seen_orders.get(jid) != fp:
                    orders.append((jid, dict(j), fp))
            apprs = []
            for aid, a in world.approvals.items():
                clean = {k: v for k, v in a.items() if k != "apply"}
                fp = _fingerprint(clean)
                if self._seen_appr.get(aid) != fp:
                    apprs.append((aid, clean, fp))
            logs = [dict(e) for e in world.log if e["id"] > self._last_log]
            auton = [dict(e) for e in getattr(world, "autonomy_events", ()) if e["id"] > self._last_aut]
            reps = [dict(e) for e in getattr(world, "report_events", ()) if e["id"] > self._last_rep]
        if not (orders or apprs or logs or auton or reps):
            return 0
        now = _now()
        with self.wlock, Session(self.engine) as s, s.begin():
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
                row.data = json.loads(_fingerprint({k: a.get(k) for k in ("options", "notes", "fallback")}))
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
        if auton:
            self._last_aut = auton[-1]["id"]
        if reps:
            self._last_rep = reps[-1]["id"]
        for jid, j, fp in orders:
            self._seen_orders[jid] = fp
            if j["status"] == "delivered":
                self._final.add(jid)
                self._seen_orders.pop(jid, None)
        for aid, _, fp in apprs:
            self._seen_appr[aid] = fp
        if logs:
            self._last_log = logs[-1]["id"]
        return len(orders) + len(apprs) + len(logs)

    def delete_orders(self, ids):
        """Forget orders completely (the demo tour's sample orders when the tour ends). Call after they are
        gone from the world; holding the sync lock means a sync that already read them can't write them back."""
        ids = list(ids)
        if not ids:
            return
        with self.slock, self.wlock, Session(self.engine) as s, s.begin():
            for row in s.scalars(select(Order).where(Order.company == self.company, Order.id.in_(ids))):
                s.delete(row)
            for jid in ids:
                self._seen_orders.pop(jid, None)
                self._final.discard(jid)

    def start(self, world, every_s=2.0):
        def loop():
            while True:
                time.sleep(every_s)
                try:
                    self.sync(world)
                except Exception as e:  # noqa: BLE001 - never let storage stop the sim
                    world.add_log("Orchestrator", f"Database sync failed: {e}", "alert")
                    time.sleep(10)
        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()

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

    def create_invoice(self, order_id, company, build, by=None):
        """(invoice, created). The order's invoice if it already has one (same number every time); otherwise the
        company's next number: build(seq) -> invoice dict with "number"."""
        with self.wlock, Session(self.engine) as s, s.begin():
            old = s.scalars(select(Invoice).where(Invoice.company == company, Invoice.order_id == order_id)).first()
            if old is not None:
                return old.data, False
            seq = (s.scalar(select(func.max(Invoice.seq)).where(Invoice.company == company)) or 0) + 1
            inv = build(seq)
            s.add(Invoice(number=inv["number"], company=company, seq=seq, order_id=order_id, data=inv,
                          created_by=by, created_at=_now()))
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

    # ---------- history for the API ----------
    def history(self, what, limit=100, status=None):
        limit = max(1, min(int(limit), 1000))
        model = {"orders": Order, "approvals": Approval, "decisions": Decision}[what]
        q = select(model).where(model.company == self.company)
        if status and what != "decisions":
            q = q.where(model.status == status if what == "orders" else model.state == status)
        q = q.order_by((model.id if what == "decisions" else model.seq).desc()).limit(limit)
        with Session(self.engine) as s:
            return [{c.name: getattr(r, c.name) for c in model.__table__.columns} for r in s.scalars(q)]
