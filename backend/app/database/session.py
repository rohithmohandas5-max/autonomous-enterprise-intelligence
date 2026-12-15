"""Database engines.

Three engines exist on purpose:
* the owner engine (migrations, ingestion, dbt-adjacent work, model refresh): scripts and pipeline;
* the app engine used by the API: the least-privilege runtime role ``APP_DB_USER`` (SELECT on the
  curated schemas, DML only on its own ``ops`` tables, no DDL), or the owner when none is configured;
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
    """Owner engine (scripts, pipeline, migrations)."""
    settings = get_settings()
    return create_engine(settings.database_url, pool_pre_ping=True, pool_size=5, max_overflow=5)


@lru_cache
def get_app_engine() -> Engine:
    """Engine of the API: the runtime role when configured, else the owner engine."""
    settings = get_settings()
    settings.validate_web_runtime()
    if not settings.uses_runtime_role:
        return get_engine()
    return create_engine(settings.app_database_url, pool_pre_ping=True, pool_size=settings.db_pool_size,
                         max_overflow=settings.db_max_overflow, pool_timeout=settings.db_pool_timeout_s,
                         pool_recycle=settings.db_pool_recycle_s)


@lru_cache
def get_readonly_engine() -> Engine:
    settings = get_settings()
    return create_engine(
        settings.readonly_database_url,
        pool_pre_ping=True,
        pool_size=min(3, settings.db_pool_size),
        max_overflow=min(2, settings.db_max_overflow),
        pool_timeout=settings.db_pool_timeout_s,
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
