"""Least-privilege database roles: the API runtime role and the read-only analyst role."""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def settings():
    from app.core.config import get_settings

    return get_settings()


@pytest.fixture(scope="module")
def app_conn(settings):
    if not settings.uses_runtime_role:
        pytest.skip("APP_DB_USER is not configured; the API uses the owner role")
    eng = create_engine(settings.app_database_url)
    with eng.connect() as conn:
        yield conn
    eng.dispose()


def _denied(conn, sql: str) -> bool:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except DBAPIError as exc:
        return getattr(exc.orig, "sqlstate", "") == "42501"  # insufficient_privilege
    return False


def test_runtime_role_has_no_elevated_attributes(app_conn):
    row = app_conn.execute(text("""SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls, rolreplication
                                   FROM pg_roles WHERE rolname = current_user""")).one()
    assert not any(row)


def test_runtime_role_reads_what_the_api_needs(app_conn):
    for table in ("analytics.fact_sales", "ml.forecast_points", "ops.pipeline_runs", "ops.app_users"):
        app_conn.execute(text(f"SELECT 1 FROM {table} LIMIT 1"))


@pytest.mark.parametrize("sql", [
    "SELECT 1 FROM raw.orders LIMIT 1",
    "CREATE TABLE ops.not_allowed (i int)",
    "CREATE TABLE analytics.not_allowed (i int)",
    "DELETE FROM analytics.fact_sales WHERE false",
    "UPDATE ops.audit_events SET action = action WHERE false",
    "DELETE FROM ops.audit_events WHERE false",
    "TRUNCATE ops.app_users",
    "DROP TABLE ops.app_users",
    "INSERT INTO ops.pipeline_runs (run_id) SELECT gen_random_uuid() WHERE false",
    "ALTER TABLE ops.app_users ADD COLUMN x int",
])
def test_runtime_role_is_denied(app_conn, sql):
    assert _denied(app_conn, sql), sql


def test_runtime_role_has_timeouts(app_conn):
    assert app_conn.execute(text("SHOW statement_timeout")).scalar() != "0"
    assert app_conn.execute(text("SHOW idle_in_transaction_session_timeout")).scalar() != "0"


def test_api_engine_is_the_runtime_role(settings):
    from app.database.session import get_app_engine

    if not settings.uses_runtime_role:
        pytest.skip("APP_DB_USER is not configured")
    with get_app_engine().connect() as conn:
        assert conn.execute(text("SELECT current_user")).scalar() == settings.app_db_user


def test_password_authentication_is_enforced(settings):
    """A wrong password is refused (fails if the server still uses `trust` for TCP connections)."""
    import psycopg

    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(host=settings.postgres_host, port=settings.postgres_port, dbname=settings.postgres_db,
                        user=settings.readonly_db_user, password="definitely-wrong-password", passfile="",
                        connect_timeout=5).close()


def test_bootstrap_detects_unexpected_grant(settings):
    from app.database.session import get_engine
    from data_pipeline.bootstrap import verify_permissions

    if not settings.uses_runtime_role:
        pytest.skip("No distinct application role")
    with get_engine().connect() as conn:
        # Never commit this test transaction.
        role = settings.app_db_user
        identifier = conn.dialect.identifier_preparer.quote(role)
        conn.execute(text(f"GRANT DELETE ON analytics.fact_sales TO {identifier}"))
        with pytest.raises(RuntimeError, match="Unexpected effective privileges"):
            verify_permissions(conn, role, True)
        conn.rollback()
