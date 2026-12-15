"""Database bootstrap: run migrations, create dbt-owned schemas, the read-only analyst role and the
API runtime role.

* The read-only role can SELECT from the curated ``analytics`` and ``ml`` schemas only. It has no
  access to ``raw``, ``ops``, ``staging`` or ``intermediate``, cannot create objects and defaults to
  read-only transactions with a statement timeout.
* The runtime role (``APP_DB_USER``, optional) is what the API connects as in a hardened deployment:
  SELECT on ``analytics``, ``ml`` and ``ops``; INSERT/UPDATE/DELETE only on the ``ops`` tables the API
  writes; INSERT-only on the audit log; no DDL, no access to ``raw``/``staging``/``intermediate``.
* The owner role keeps DDL (migrations, pipeline, dbt).

Idempotent.
"""

from __future__ import annotations

import logging
import re

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.core.config import PROJECT_ROOT, Settings

log = logging.getLogger(__name__)

DBT_SCHEMAS = ("staging", "intermediate", "analytics")
READABLE_SCHEMAS = ("analytics", "ml")
APP_READ_SCHEMAS = ("analytics", "ml", "ops")
# ops tables the API changes at runtime (everything else in ops is written by the pipeline).
APP_WRITE_TABLES = ("ops.ai_usage", "ops.ai_response_cache", "ops.ai_query_log", "ops.app_users",
                    "ops.auth_sessions", "ops.account_tokens", "ops.report_runs")
APP_APPEND_ONLY_TABLES = ("ops.audit_events",)


def run_migrations(settings: Settings) -> None:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "sql" / "migrations"))
    cfg.attributes["url"] = settings.database_url
    command.upgrade(cfg, "head")


def _scram(conn, role: str, password: str) -> str:
    # Generate the verifier locally. Never put plaintext credentials in role DDL or exceptions.
    pgconn = conn.connection.driver_connection.pgconn
    return pgconn.encrypt_password(password.encode(), role.encode(), b"scram-sha-256").decode()


def _login_ddl(conn, statement: str) -> None:
    try:
        conn.exec_driver_sql(statement)
    except Exception:
        raise RuntimeError("Credential provisioning failed. Check role ownership and CREATEROLE.") from None


def ensure_roles_and_grants(engine: Engine, settings: Settings) -> None:
    ro = _role_name(settings.readonly_db_user, "READONLY_DB_USER")
    if not ro.replace("_", "").isalnum():
        raise ValueError("READONLY_DB_USER must be alphanumeric/underscore")
    owner = _role_name(settings.postgres_user, "POSTGRES_USER")
    if ro == owner:
        raise ValueError("Read-only role must differ from owner")
    with engine.begin() as conn:
        for schema in DBT_SCHEMAS:
            conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {schema}"))
        exists = conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": ro}).scalar()
        pw = _scram(conn, ro, settings.readonly_db_password.get_secret_value())
        if exists:
            # A non-superuser owner may not mention privileged attributes in ALTER ROLE (PostgreSQL 16+),
            # so only refresh login/password and verify the attributes instead.
            if not settings.reuse_database_roles:
                _login_ddl(conn, f"ALTER ROLE {ro} WITH LOGIN PASSWORD '{pw}'")
            if conn.execute(text("""SELECT rolsuper OR rolcreatedb OR rolcreaterole OR rolbypassrls OR rolreplication
                                    FROM pg_roles WHERE rolname = :r"""), {"r": ro}).scalar():
                raise RuntimeError(f"Role {ro} has elevated attributes; refusing to use it as the read-only role")
        else:
            _login_ddl(conn, f"CREATE ROLE {ro} WITH LOGIN PASSWORD '{pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT")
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


def _role_name(name: str, setting: str) -> str:
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", name):
        raise ValueError(f"{setting} must be alphanumeric/underscore")
    return name


def ensure_app_role(engine: Engine, settings: Settings) -> None:
    """Create or refresh the least-privilege API runtime role (only when APP_DB_USER is set)."""
    if not settings.uses_runtime_role:
        return
    app = _role_name(settings.app_db_user, "APP_DB_USER")
    if app in (settings.postgres_user, settings.readonly_db_user):
        raise ValueError("APP_DB_USER must differ from POSTGRES_USER and READONLY_DB_USER")
    if not settings.app_db_password or not settings.app_db_password.get_secret_value():
        raise ValueError("APP_DB_PASSWORD is required when APP_DB_USER is set")
    owner, db = settings.postgres_user, settings.postgres_db
    with engine.begin() as conn:
        pw = _scram(conn, app, settings.app_db_password.get_secret_value())
        if conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": app}).scalar():
            if not settings.reuse_database_roles:
                _login_ddl(conn, f"ALTER ROLE {app} WITH LOGIN PASSWORD '{pw}'")
            if conn.execute(text("""SELECT rolsuper OR rolcreatedb OR rolcreaterole OR rolbypassrls OR rolreplication
                                    FROM pg_roles WHERE rolname = :r"""), {"r": app}).scalar():
                raise RuntimeError(f"Role {app} has elevated attributes; refusing to use it as the runtime role")
        else:
            _login_ddl(conn, f"CREATE ROLE {app} WITH LOGIN PASSWORD '{pw}' NOSUPERUSER NOCREATEDB NOCREATEROLE "
                              "NOINHERIT")
        conn.execute(text(f'GRANT CONNECT ON DATABASE "{db}" TO {app}'))
        for schema in ("raw", "staging", "intermediate", "public"):
            conn.execute(text(f"REVOKE ALL ON SCHEMA {schema} FROM {app}"))
            conn.execute(text(f"REVOKE ALL ON ALL TABLES IN SCHEMA {schema} FROM {app}"))
        for schema in APP_READ_SCHEMAS:
            conn.execute(text(f"REVOKE CREATE ON SCHEMA {schema} FROM {app}"))
            conn.execute(text(f"GRANT USAGE ON SCHEMA {schema} TO {app}"))
            conn.execute(text(f"REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA {schema} FROM {app}"))
            conn.execute(text(f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO {app}"))
            conn.execute(text(f"ALTER DEFAULT PRIVILEGES FOR ROLE {owner} IN SCHEMA {schema} GRANT SELECT ON TABLES TO {app}"))
        for table in APP_WRITE_TABLES:
            conn.execute(text(f"GRANT INSERT, UPDATE, DELETE ON {table} TO {app}"))
        for table in APP_APPEND_ONLY_TABLES:
            conn.execute(text(f"GRANT INSERT ON {table} TO {app}"))
        conn.execute(text(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA ops TO {app}"))
        conn.execute(text(f"ALTER ROLE {app} SET statement_timeout = '60s'"))
        conn.execute(text(f"ALTER ROLE {app} SET idle_in_transaction_session_timeout = '60s'"))
        conn.execute(text(f"ALTER ROLE {app} SET search_path = analytics, ml, ops"))
        conn.execute(text(f"ALTER ROLE {app} CONNECTION LIMIT 60"))
    log.info("Runtime role '%s' configured (SELECT on %s; DML on %d ops tables; no DDL)", app,
             ", ".join(APP_READ_SCHEMAS), len(APP_WRITE_TABLES) + len(APP_APPEND_ONLY_TABLES))


def grant_readonly_select(engine: Engine, settings: Settings) -> None:
    """Re-grant SELECT after dbt rebuilds tables (dbt itself grants only the read-only role)."""
    with engine.begin() as conn:
        for schema in READABLE_SCHEMAS:
            conn.execute(text(f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO {settings.readonly_db_user}"))
            if settings.uses_runtime_role:
                conn.execute(text(f"GRANT SELECT ON ALL TABLES IN SCHEMA {schema} TO {settings.app_db_user}"))


def bootstrap(engine: Engine, settings: Settings) -> None:
    _role_name(settings.postgres_db, "POSTGRES_DB")
    _role_name(settings.postgres_user, "POSTGRES_USER")
    run_migrations(settings)
    ensure_roles_and_grants(engine, settings)
    ensure_app_role(engine, settings)
    with engine.connect() as conn:
        verify_permissions(conn, settings.readonly_db_user, False)
        if settings.uses_runtime_role:
            verify_permissions(conn, settings.app_db_user, True)


def verify_permissions(conn, role: str, runtime: bool) -> None:
    """Reject inherited authority, object ownership, schema writes and unexpected effective DML."""
    if conn.execute(text("""SELECT rolsuper OR rolcreatedb OR rolcreaterole OR rolbypassrls OR rolreplication
        OR EXISTS (SELECT FROM pg_auth_members WHERE member=r.oid)
        OR has_database_privilege(r.oid,current_database(),'CREATE,TEMP')
        OR EXISTS (SELECT FROM pg_namespace n WHERE n.nspowner=r.oid
                    OR has_schema_privilege(r.oid,n.oid,'CREATE'))
        FROM pg_roles r WHERE rolname=:role"""), {"role": role}).scalar_one():
        raise RuntimeError(f"Unsafe effective authority for {role}")
    rows = conn.execute(text("""SELECT n.nspname, c.relname,
        has_table_privilege(:role,c.oid,'SELECT'), has_table_privilege(:role,c.oid,'INSERT'),
        has_table_privilege(:role,c.oid,'UPDATE'), has_table_privilege(:role,c.oid,'DELETE'), has_table_privilege(:role,c.oid,'TRUNCATE,TRIGGER,REFERENCES'),
        pg_get_userbyid(c.relowner)=:role
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE c.relkind IN ('r','p','v','m') AND n.nspname IN
        ('raw','staging','intermediate','analytics','ops','ml')"""), {"role": role})
    for schema, name, select, insert, update, delete, other, owned in rows:
        table = f"{schema}.{name}"
        readable = schema in (APP_READ_SCHEMAS if runtime else READABLE_SCHEMAS)
        writable = runtime and table in APP_WRITE_TABLES
        append = runtime and table in APP_APPEND_ONLY_TABLES
        if owned or other or select != readable or update != writable or delete != writable or insert != (writable or append):
            raise RuntimeError(f"Unexpected effective privileges for {role} on {table}")
