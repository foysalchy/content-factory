"""Prepare the database and storage. Safe to run on every start."""

import time
from pathlib import Path

from alembic import command
from alembic.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from psycopg import sql
from sqlalchemy.engine import make_url

from .db import owner_engine
from .settings import get_settings
from .storage import get_storage


def ensure_app_role() -> None:
    settings = get_settings()
    role = make_url(settings.database_url).username
    owner = make_url(settings.owner_database_url).username
    if role == owner:
        raise RuntimeError("DATABASE_URL must use a different role from OWNER_DATABASE_URL")
    with owner_engine().begin() as conn:
        raw = conn.connection.driver_connection
        name, password = sql.Identifier(role), sql.Literal(settings.app_db_password)
        exists = raw.execute("select 1 from pg_roles where rolname = %s", (role,)).fetchone()
        verb = sql.SQL("alter" if exists else "create")
        raw.execute(
            sql.SQL("{} role {} login password {} nosuperuser nobypassrls").format(
                verb, name, password
            )
        )
        raw.execute(sql.SQL("grant usage on schema public to {}").format(name))
        raw.execute(
            sql.SQL(
                "alter default privileges in schema public "
                "grant select, insert, update, delete on tables to {}"
            ).format(name)
        )
        raw.execute(
            sql.SQL(
                "grant select, insert, update, delete on all tables in schema public to {}"
            ).format(name)
        )


def migrate() -> None:
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    command.upgrade(config, "head")


def ensure_storage(timeout: float = 90) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            return get_storage().ensure_bucket()
        except (BotoCoreError, ClientError):
            if time.monotonic() > deadline:
                raise
            time.sleep(2)


def main() -> None:
    ensure_app_role()
    migrate()
    ensure_storage()
    print("Database and storage are ready.")


if __name__ == "__main__":
    main()
