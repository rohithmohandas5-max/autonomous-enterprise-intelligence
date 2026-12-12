import pytest
from sqlalchemy import text


def _warehouse_available() -> bool:
    try:
        from app.database.session import get_engine

        with get_engine().connect() as conn:
            return bool(conn.execute(text("SELECT to_regclass('analytics.fact_sales') IS NOT NULL")).scalar())
    except Exception:  # noqa: BLE001 - any failure means "not available"
        return False


def pytest_collection_modifyitems(config, items):
    if any("integration" in item.keywords for item in items) and not _warehouse_available():
        skip = pytest.mark.skip(reason="PostgreSQL warehouse not available (run the pipeline first)")
        for item in items:
            if "integration" in item.keywords:
                item.add_marker(skip)
