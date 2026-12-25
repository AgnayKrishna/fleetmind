"""Every call to Claude with its cost, and what each company spent per day."""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "ai_calls",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True), sa.Column("company", sa.String(64), nullable=False),
        sa.Column("day", sa.String(10), nullable=False), sa.Column("at", sa.Float, nullable=False),
        sa.Column("reason", sa.String(64), nullable=False), sa.Column("model", sa.String(80), nullable=False),
        sa.Column("input_tokens", sa.Integer, nullable=False), sa.Column("output_tokens", sa.Integer, nullable=False),
        sa.Column("cost_usd", sa.Float, nullable=False), sa.Column("ms", sa.Integer, nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False), sa.Column("why", sa.String(200)))
    op.create_index("ix_ai_calls_company_day", "ai_calls", ["company", "day"])
    op.create_index("ix_ai_calls_day", "ai_calls", ["day"])
    op.create_table(
        "ai_days",
        sa.Column("company", sa.String(64), primary_key=True), sa.Column("day", sa.String(10), primary_key=True),
        sa.Column("spent_usd", sa.Float, nullable=False))
