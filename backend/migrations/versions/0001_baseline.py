"""The tables as they were before migrations existed (December 2026). A database made by that version is marked as
being here without running this (see backend/migrate.py)."""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = depends_on = None


def S(n):
    return sa.String(n)


def upgrade():
    op.create_table(
        "orders",
        sa.Column("id", S(16), primary_key=True), sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("run", S(32), nullable=False), sa.Column("pickup", S(80), nullable=False),
        sa.Column("dropoff", S(80), nullable=False), sa.Column("weight", sa.Integer, nullable=False),
        sa.Column("cargo", S(80), nullable=False), sa.Column("priority", S(16), nullable=False),
        sa.Column("status", S(16), nullable=False), sa.Column("vehicle", S(16)),
        sa.Column("late", sa.Boolean, nullable=False), sa.Column("created_sim", sa.Float, nullable=False),
        sa.Column("delivered_sim", sa.Float), sa.Column("data", sa.JSON, nullable=False),
        sa.Column("updated_at", S(32), nullable=False))
    op.create_index("ix_orders_seq", "orders", ["seq"])
    op.create_index("ix_orders_status", "orders", ["status"])
    op.create_table(
        "approvals",
        sa.Column("id", S(16), primary_key=True), sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("run", S(32), nullable=False), sa.Column("event", S(32), nullable=False),
        sa.Column("title", sa.Text, nullable=False), sa.Column("summary", sa.Text, nullable=False),
        sa.Column("state", S(16), nullable=False), sa.Column("recommended", S(64)), sa.Column("decision", S(64)),
        sa.Column("created_sim", S(16), nullable=False), sa.Column("decided_sim", S(16)),
        sa.Column("decided_by", S(120)), sa.Column("data", sa.JSON, nullable=False),
        sa.Column("updated_at", S(32), nullable=False))
    op.create_index("ix_approvals_seq", "approvals", ["seq"])
    op.create_index("ix_approvals_state", "approvals", ["state"])
    op.create_table(
        "decisions",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True), sa.Column("run", S(32), nullable=False),
        sa.Column("log_id", sa.Integer, nullable=False), sa.Column("sim_time", S(16), nullable=False),
        sa.Column("agent", S(40), nullable=False), sa.Column("kind", S(16), nullable=False),
        sa.Column("text", sa.Text, nullable=False), sa.Column("model", S(80)),
        sa.Column("created_at", S(32), nullable=False))
    op.create_index("ix_decisions_run", "decisions", ["run"])
    op.create_index("ix_decisions_agent", "decisions", ["agent"])
    op.create_table(
        "gtm_leads",
        sa.Column("id", S(64), primary_key=True), sa.Column("position", sa.Integer, nullable=False),
        sa.Column("info", sa.JSON, nullable=False), sa.Column("status", S(16), nullable=False),
        sa.Column("draft", sa.JSON), sa.Column("opens", sa.JSON, nullable=False),
        sa.Column("updated_at", S(32), nullable=False))
    op.create_table(
        "users",
        sa.Column("username", S(64), primary_key=True), sa.Column("name", S(120), nullable=False),
        sa.Column("role", S(32), nullable=False), sa.Column("password_hash", S(256), nullable=False),
        sa.Column("vehicle_id", S(16)), sa.Column("created_at", S(32), nullable=False))
    op.create_table(
        "settings",
        sa.Column("key", S(64), primary_key=True), sa.Column("value", sa.JSON, nullable=False),
        sa.Column("updated_by", S(120)), sa.Column("updated_at", S(32), nullable=False))
    op.create_table(
        "company_memory",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True), sa.Column("kind", S(32)),
        sa.Column("agent", S(64), nullable=False), sa.Column("action", sa.Text, nullable=False),
        sa.Column("reason", sa.Text, nullable=False), sa.Column("ask_first", sa.Boolean, nullable=False),
        sa.Column("by", S(120)), sa.Column("created_at", S(32), nullable=False))
    op.create_table(
        "autonomy_events",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True), sa.Column("run", S(32), nullable=False),
        sa.Column("week", S(10), nullable=False), sa.Column("kind", S(32), nullable=False),
        sa.Column("outcome", S(16), nullable=False), sa.Column("ref", S(16)),
        sa.Column("sim_time", S(16), nullable=False), sa.Column("created_at", S(32), nullable=False))
    op.create_index("ix_autonomy_events_week", "autonomy_events", ["week"])
    op.create_table(
        "report_events",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True), sa.Column("run", S(32), nullable=False),
        sa.Column("week", S(10), nullable=False), sa.Column("metric", S(32), nullable=False),
        sa.Column("value", sa.Float, nullable=False), sa.Column("detail", sa.JSON, nullable=False),
        sa.Column("sample", sa.Boolean, nullable=False), sa.Column("sim_time", S(16), nullable=False),
        sa.Column("created_at", S(32), nullable=False))
    op.create_index("ix_report_events_week", "report_events", ["week"])
    op.create_table(
        "invoices",
        sa.Column("number", S(32), primary_key=True), sa.Column("company", S(64), nullable=False),
        sa.Column("seq", sa.Integer, nullable=False), sa.Column("order_id", S(16), nullable=False, unique=True),
        sa.Column("data", sa.JSON, nullable=False), sa.Column("created_by", S(120)),
        sa.Column("created_at", S(32), nullable=False))
    op.create_index("ix_invoices_company", "invoices", ["company"])
    op.create_table(
        "truck_assignments",
        sa.Column("username", S(64), primary_key=True), sa.Column("vehicle_id", S(16), primary_key=True))
