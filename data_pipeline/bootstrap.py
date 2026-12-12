"""Database bootstrap: run migrations, create dbt-owned schemas and the read-only analyst role.

The read-only role can SELECT from the curated ``analytics`` and ``ml`` schemas only. It has
no access to ``raw``, ``ops``, ``staging`` or ``intermediate``, cannot create objects and
defaults to read-only transactions with a statement timeout. Idempotent.
"""

from __future__ import annotations

import logging

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.core.config import PROJECT_ROOT, Settings

log = logging.getLogger(__name__)

DBT_SCHEMAS = ("staging", "intermediate", "analytics")
READABLE_SCHEMAS = ("analytics", "ml")


def run_migrations(settings: Settings) -> None:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "sql" / "migrations"))
    cfg.attributes["url"] = settings.database_url
    command.upgrade(cfg, "head")


def ensure_roles_and_grants(engine: Engine, settings: Settings) -> None:
    ro = settings.readonly_db_user
    if not ro.replace("_", "").isalnum():
        raise ValueError("READONLY_DB_USER must be alphanumeric/underscore")
    owner = settings.postgres_user
    with engine.begin() as conn:
        for schema in DBT_SCHEMAS:
            conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {schema}"))
        exists = conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": ro}).scalar()
        pw = settings.readonly_db_password.get_secret_value().replace("'", "''")
        if exists:
            # A non-superuser owner may not mention privileged attributes in ALTER ROLE (PostgreSQL 16+),
            # so only refresh login/password and verify the attributes instead.
            conn.execute(text(f"ALTER ROLE {ro} WITH LOGIN PASSWORD '{pw}'"))
            if conn.execute(text("""SELECT rolsuper OR rolcreatedb OR rolcreaterole OR rolbypassrls OR rolreplication
                                    FROM pg_roles WHERE rolname = :r"""), {"r": ro}).scalar():
                raise RuntimeError(f"Role {ro} has elevated attributes; refusing to use it as the read-only role")
        else:
            conn.execute(text(f"CREATE ROLE {ro} WITH LOGIN PASSWORD '{pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT"))
        db = settings.postgres_db
        conn.execute(text(f'REVOKE ALL ON DATABASE "{db}" FROM PUBLIC'))
        conn.execute(text(f'GRANT CONNECT ON DATABASE "{db}" TO {ro}'))
        conn.execute(text(f'GRANT CONNECT, TEMPORARY ON DATABASE "{db}" TO {owner}'))
        conn.execute(text("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
        for schema in ("raw", "ops", "staging", "intermediate", "public"):
            conn.execute(text(f"REVOKE ALL ON SCHEMA {schema} FROM {ro}"))
            conn.execute(text(f"REVOKE ALL ON ALL TABLES IN SCHEMA {schema} FROM {ro}"))
        for schema in READABLE_SCHEMAS:
            conn.execute(text(f"GRANT USAGE ON SCHEMA {schema} TO {ro}"))
            conn.execute(text(f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO {ro}"))
            conn.execute(text(f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {schema} GRANT SELECT ON TABLES TO {ro}"))
        timeout_ms = settings.ai_query_timeout_seconds * 1000
        conn.execute(text(f"ALTER ROLE {ro} SET default_transaction_read_only = on"))
        conn.execute(text(f"ALTER ROLE {ro} SET statement_timeout = {timeout_ms}"))
        conn.execute(text(f"ALTER ROLE {ro} SET search_path = analytics, ml"))
        conn.execute(text(f"ALTER ROLE {ro} CONNECTION LIMIT 20"))
    log.info("Read-only role '%s' configured with SELECT on %s", ro, ", ".join(READABLE_SCHEMAS))


def grant_readonly_select(engine: Engine, settings: Settings) -> None:
    """Re-grant SELECT after dbt rebuilds tables (dbt also applies grants via model config)."""
    with engine.begin() as conn:
        for schema in READABLE_SCHEMAS:
            conn.execute(text(f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO {settings.readonly_db_user}"))


def bootstrap(engine: Engine, settings: Settings) -> None:
    run_migrations(settings)
    ensure_roles_and_grants(engine, settings)
