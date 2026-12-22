"""Fuel card and mileage files, odometer readings, and service plans."""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "file_imports",
        sa.Column("company", sa.String(64), primary_key=True), sa.Column("id", sa.String(16), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False), sa.Column("filename", sa.String(120), nullable=False),
        sa.Column("rows", sa.Integer, nullable=False), sa.Column("duplicates", sa.Integer, nullable=False),
        sa.Column("refused", sa.Integer, nullable=False), sa.Column("sample", sa.Boolean, nullable=False),
        sa.Column("created_by", sa.String(120)), sa.Column("created_at", sa.String(32), nullable=False),
        sa.Column("undone_by", sa.String(120)), sa.Column("undone_at", sa.String(32)))
    op.create_table(
        "fuel_transactions",         # the key is made from the row, so the same purchase can't be there twice
        sa.Column("company", sa.String(64), primary_key=True), sa.Column("key", sa.String(32), primary_key=True),
        sa.Column("import_id", sa.String(16), nullable=False), sa.Column("vehicle", sa.String(16), nullable=False),
        sa.Column("date", sa.String(10), nullable=False), sa.Column("time", sa.String(8)),
        sa.Column("category", sa.String(16), nullable=False), sa.Column("product", sa.String(80)),
        sa.Column("quantity", sa.Float), sa.Column("unit", sa.String(8)), sa.Column("amount", sa.Float),
        sa.Column("currency", sa.String(8)), sa.Column("vat", sa.Float), sa.Column("vat_rate", sa.Float),
        sa.Column("refund", sa.Boolean, nullable=False), sa.Column("station", sa.String(100)),
        sa.Column("card_last4", sa.String(4)), sa.Column("receipt", sa.String(60)), sa.Column("odometer_km", sa.Integer))
    op.create_index("ix_fuel_transactions_company_date", "fuel_transactions", ["company", "date"])
    op.create_index("ix_fuel_transactions_company_import", "fuel_transactions", ["company", "import_id"])
    op.create_table(
        "odometer_readings",
        sa.Column("company", sa.String(64), primary_key=True), sa.Column("key", sa.String(32), primary_key=True),
        sa.Column("import_id", sa.String(16), nullable=False), sa.Column("vehicle", sa.String(16), nullable=False),
        sa.Column("date", sa.String(10), nullable=False), sa.Column("time", sa.String(8)),
        sa.Column("km", sa.Integer, nullable=False))
    op.create_index("ix_odometer_readings_company_vehicle", "odometer_readings", ["company", "vehicle", "date"])
    op.create_index("ix_odometer_readings_company_import", "odometer_readings", ["company", "import_id"])
    op.create_table(
        "service_plans",
        sa.Column("company", sa.String(64), primary_key=True), sa.Column("id", sa.String(16), primary_key=True),
        sa.Column("vehicle", sa.String(16), nullable=False), sa.Column("name", sa.String(60), nullable=False),
        sa.Column("every_km", sa.Integer), sa.Column("every_months", sa.Integer), sa.Column("due_date", sa.String(10)),
        sa.Column("last_km", sa.Integer), sa.Column("last_date", sa.String(10)), sa.Column("warn_km", sa.Integer),
        sa.Column("warn_days", sa.Integer), sa.Column("updated_by", sa.String(120)),
        sa.Column("updated_at", sa.String(32), nullable=False))
