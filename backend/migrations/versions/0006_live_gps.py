"""Live GPS: stored positions, the tracker account of a company, and which vehicle a Teltonika device is in."""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "locations",         # the primary key also answers "the latest" and "one vehicle, one day"
        sa.Column("company", sa.String(64), primary_key=True), sa.Column("vehicle", sa.String(16), primary_key=True),
        sa.Column("at", sa.Float, primary_key=True), sa.Column("lat", sa.Float, nullable=False),
        sa.Column("lon", sa.Float, nullable=False), sa.Column("speed_kmh", sa.Float), sa.Column("heading", sa.Float),
        sa.Column("odometer_km", sa.Float))
    op.create_index("ix_locations_company_at", "locations", ["company", "at"])        # for deleting the old ones
    op.create_table(
        "trackers",
        sa.Column("company", sa.String(64), primary_key=True), sa.Column("provider", sa.String(16), primary_key=True),
        sa.Column("sealed_key", sa.Text, nullable=False), sa.Column("units", sa.JSON, nullable=False),
        sa.Column("connected_by", sa.String(120)), sa.Column("connected_at", sa.String(32), nullable=False))
    op.create_table(
        "gps_devices",       # the device id alone is the key: a device is in one company at most
        sa.Column("imei", sa.String(15), primary_key=True), sa.Column("company", sa.String(64), nullable=False),
        sa.Column("vehicle", sa.String(16), nullable=False), sa.Column("added_by", sa.String(120)),
        sa.Column("added_at", sa.String(32), nullable=False))
    op.create_index("ix_gps_devices_company", "gps_devices", ["company"])
