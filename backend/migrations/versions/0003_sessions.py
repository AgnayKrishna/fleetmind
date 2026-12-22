"""Sessions: who is signed in, so a restart does not log people out. Only a hash of each token is kept."""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True), sa.Column("username", sa.String(64)),
        sa.Column("company", sa.String(64), nullable=False), sa.Column("created_at", sa.Float, nullable=False),
        sa.Column("seen_at", sa.Float, nullable=False), sa.Column("expires_at", sa.Float, nullable=False))
    op.create_index("ix_sessions_username", "sessions", ["username"])
