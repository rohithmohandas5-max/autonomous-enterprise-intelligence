"""Shared FastAPI dependencies."""

from __future__ import annotations

import hmac
from datetime import date

from fastapi import Depends, Header, HTTPException, Query, status
from pydantic import ValidationError
from sqlalchemy.engine import Engine

from app.analytics.filters import AnalyticsFilters
from app.core.config import Settings, get_settings
from app.database.session import get_engine, get_readonly_engine


def engine_dep() -> Engine:
    return get_engine()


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


def require_admin(x_api_key: str | None = Header(default=None), settings: Settings = Depends(settings_dep)) -> None:
    """Operational endpoints (pipeline runs) need ADMIN_API_KEY, except in local development without a key."""
    configured = settings.admin_api_key.get_secret_value() if settings.admin_api_key else ""
    if not configured:
        if settings.app_env == "development":
            return
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="ADMIN_API_KEY is not configured; operational endpoints are disabled.")
    if not x_api_key or not hmac.compare_digest(x_api_key, configured):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="A valid X-API-Key header is required.")
