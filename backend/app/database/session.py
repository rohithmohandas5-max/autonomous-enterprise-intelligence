"""Database engines.

Two engines exist on purpose:
* the owner engine (migrations, ingestion, dbt-adjacent work, curated analytics queries);
* the read-only engine, connected as a role that only has SELECT on the ``analytics`` and
  ``ml`` schemas. Every user- or model-supplied SQL statement runs through it.
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    return create_engine(settings.database_url, pool_pre_ping=True, pool_size=5, max_overflow=5)


@lru_cache
def get_readonly_engine() -> Engine:
    settings = get_settings()
    return create_engine(
        settings.readonly_database_url,
        pool_pre_ping=True,
        pool_size=3,
        max_overflow=2,
        connect_args={"options": f"-c statement_timeout={settings.ai_query_timeout_seconds * 1000}"},
    )


@lru_cache
def _session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request."""
    session = _session_factory()()
    try:
        yield session
    finally:
        session.close()
