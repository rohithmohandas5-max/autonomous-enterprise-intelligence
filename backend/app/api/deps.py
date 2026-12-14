"""Shared FastAPI dependencies."""

from __future__ import annotations

from datetime import date

from fastapi import HTTPException, Query, status
from pydantic import ValidationError
from sqlalchemy.engine import Engine

from app.analytics.filters import AnalyticsFilters
from app.core.config import Settings, get_settings
from app.database.session import get_app_engine, get_readonly_engine


def engine_dep() -> Engine:
    return get_app_engine()


def readonly_engine_dep() -> Engine:
    return get_readonly_engine()


def settings_dep() -> Settings:
    return get_settings()


def filters_dep(
    start_date: date | None = Query(None, description="Inclusive start date (YYYY-MM-DD)"),
    end_date: date | None = Query(None, description="Inclusive end date (YYYY-MM-DD)"),
    regions: list[str] = Query(default=[], description="Repeat to select several regions"),
    categories: list[str] = Query(default=[]),
    segments: list[str] = Query(default=[]),
    channels: list[str] = Query(default=[], description="Sales channel codes, e.g. WEB, APP"),
) -> AnalyticsFilters:
    try:
        return AnalyticsFilters(start_date=start_date, end_date=end_date, regions=regions, categories=categories,
                                segments=segments, channels=channels)
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            detail=[e["msg"] for e in exc.errors()]) from exc
