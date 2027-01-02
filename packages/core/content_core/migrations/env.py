from alembic import context
from content_core.db import owner_engine
from content_core.models import Base

with owner_engine().connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()
