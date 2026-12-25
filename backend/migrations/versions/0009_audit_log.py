"""The audit log: who did what."""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "audit_log",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True), sa.Column("at", sa.Float, nullable=False),
        sa.Column("company", sa.String(64), nullable=False), sa.Column("username", sa.String(64)),
        sa.Column("role", sa.String(32), nullable=False), sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("action", sa.String(40), nullable=False), sa.Column("target", sa.String(120), nullable=False),
        sa.Column("details", sa.String(500), nullable=False), sa.Column("money", sa.Boolean, nullable=False),
        sa.Column("ip", sa.String(64)))
    op.create_index("ix_audit_log_company_id", "audit_log", ["company", "id"])
    op.create_index("ix_audit_log_company_at", "audit_log", ["company", "at"])       # dates, and deleting old entries later
    op.create_index("ix_audit_log_role_id", "audit_log", ["role", "id"])             # what FleetMind staff did
