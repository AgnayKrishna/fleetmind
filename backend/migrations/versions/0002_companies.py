"""Companies: every row belongs to one. What was there before belongs to "default", the company this server had.

Order, approval, setting and invoice ids are only unique inside a company, so those tables get a new primary key. That
means copying them into a new table, which works the same on SQLite and PostgreSQL. gtm_leads stays without a company:
it is FleetMind's own sales list, for the super admin only."""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = depends_on = None

OLD = "default"


def S(n):
    return sa.String(n)


def _company(**kw):
    return sa.Column("company", S(64), nullable=False, **kw)


def _rebuild(name, columns, *constraints, indexes=()):
    """Copy a table into a new one that has a company, with every old row in the "default" company."""
    insp = sa.inspect(op.get_bind())
    old = [c["name"] for c in insp.get_columns(name)]
    for ix in insp.get_indexes(name):
        if not ix.get("duplicates_constraint") and ix["name"]:
            op.drop_index(ix["name"], table_name=name)
    op.create_table(f"{name}_new", *columns, *constraints)
    cols = ", ".join(f'"{c}"' for c in old if c != "company")
    op.execute(f"INSERT INTO {name}_new (company, {cols}) SELECT '{OLD}', {cols} FROM {name}")
    op.drop_table(name)
    op.rename_table(f"{name}_new", name)
    for cols in indexes:
        op.create_index(f"ix_{name}_{'_'.join(cols)}", name, list(cols))


def upgrade():
    op.create_table(
        "companies",
        sa.Column("id", S(64), primary_key=True), sa.Column("name", S(120), nullable=False),
        sa.Column("mode", S(16), nullable=False), sa.Column("status", S(16), nullable=False),
        sa.Column("created_at", S(32), nullable=False))
    op.execute(f"INSERT INTO companies (id, name, mode, status, created_at) VALUES "
               f"('{OLD}', 'Baltic Freight (demo)', 'simulation', 'active', '')")
    _rebuild("orders", [
        _company(primary_key=True), sa.Column("id", S(16), primary_key=True), sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("run", S(32), nullable=False), sa.Column("pickup", S(80), nullable=False),
        sa.Column("dropoff", S(80), nullable=False), sa.Column("weight", sa.Integer, nullable=False),
        sa.Column("cargo", S(80), nullable=False), sa.Column("priority", S(16), nullable=False),
        sa.Column("status", S(16), nullable=False), sa.Column("vehicle", S(16)),
        sa.Column("late", sa.Boolean, nullable=False), sa.Column("created_sim", sa.Float, nullable=False),
        sa.Column("delivered_sim", sa.Float), sa.Column("data", sa.JSON, nullable=False),
        sa.Column("updated_at", S(32), nullable=False)], indexes=[("company", "seq"), ("company", "status")])
    _rebuild("approvals", [
        _company(primary_key=True), sa.Column("id", S(16), primary_key=True), sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("run", S(32), nullable=False), sa.Column("event", S(32), nullable=False),
        sa.Column("title", sa.Text, nullable=False), sa.Column("summary", sa.Text, nullable=False),
        sa.Column("state", S(16), nullable=False), sa.Column("recommended", S(64)), sa.Column("decision", S(64)),
        sa.Column("created_sim", S(16), nullable=False), sa.Column("decided_sim", S(16)),
        sa.Column("decided_by", S(200)), sa.Column("data", sa.JSON, nullable=False),
        sa.Column("updated_at", S(32), nullable=False)], indexes=[("company", "seq"), ("company", "state")])
    _rebuild("settings", [
        _company(primary_key=True), sa.Column("key", S(64), primary_key=True), sa.Column("value", sa.JSON, nullable=False),
        sa.Column("updated_by", S(120)), sa.Column("updated_at", S(32), nullable=False)])
    _rebuild("invoices", [
        _company(primary_key=True), sa.Column("number", S(32), primary_key=True), sa.Column("seq", sa.Integer, nullable=False),
        sa.Column("order_id", S(16), nullable=False), sa.Column("data", sa.JSON, nullable=False),
        sa.Column("created_by", S(120)), sa.Column("created_at", S(32), nullable=False)],
        sa.UniqueConstraint("company", "order_id", name="uq_invoices_order"),
        sa.UniqueConstraint("company", "seq", name="uq_invoices_seq"))
    for table in ("decisions", "company_memory", "autonomy_events", "report_events", "truck_assignments"):
        op.add_column(table, _company(server_default=OLD))
        op.create_index(f"ix_{table}_company", table, ["company"])
    op.add_column("users", sa.Column("company", S(64)))
    op.execute(f"UPDATE users SET company = '{OLD}' WHERE role <> 'superadmin'")
    op.create_index("ix_users_company", "users", ["company"])
