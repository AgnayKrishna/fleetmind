"""Alembic environment. backend/migrate.py opens the connection and passes it in; there is no alembic.ini."""
from alembic import context

context.configure(connection=context.config.attributes["connection"], target_metadata=None,
                  render_as_batch=True, transactional_ddl=True)
with context.begin_transaction():
    context.run_migrations()
