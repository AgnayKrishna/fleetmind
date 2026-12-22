"""The running day of each company (backend/snapshot.py), so a restart goes on where it stopped."""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "world_runs",
        sa.Column("company", sa.String(64), primary_key=True), sa.Column("epoch", sa.Integer, nullable=False),
        sa.Column("run", sa.String(32), nullable=False), sa.Column("format", sa.Integer, nullable=False),
        sa.Column("sim", sa.Float, nullable=False), sa.Column("saved_at", sa.String(32), nullable=False))
    op.create_table(
        "world_parts",
        sa.Column("company", sa.String(64), primary_key=True), sa.Column("part", sa.String(64), primary_key=True),
        sa.Column("data", sa.Text, nullable=False))
