"""Health, metadata, KPIs, descriptive analytics, data quality and the SQL library."""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.analytics import sql_library
from app.analytics.filters import AnalyticsFilters
from app.analytics.kpi_engine import KPI_REGISTRY, compute_kpis
from app.api.deps import engine_dep, filters_dep, readonly_engine_dep, settings_dep
from app.core.config import Settings
from app.services import analytics_service as svc

router = APIRouter()


@router.get("/health", tags=["system"])
def health(engine: Engine = Depends(engine_dep), settings: Settings = Depends(settings_dep)) -> dict:
    db_ok, warehouse_ready, last_run = False, False, None
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            db_ok = True
            warehouse_ready = bool(conn.execute(text(
                "SELECT to_regclass('analytics.fact_sales') IS NOT NULL")).scalar())
            row = conn.execute(text("""SELECT run_id, status, started_at, finished_at FROM ops.pipeline_runs
                                       ORDER BY started_at DESC LIMIT 1""")).mappings().first()
            last_run = dict(row) if row else None
    except Exception as exc:  # noqa: BLE001 - health must report, not raise
        logging.getLogger(__name__).warning("Health check database error: %s", type(exc).__name__)
    return {
        "status": "ok" if db_ok and warehouse_ready else "degraded",
        "database": "up" if db_ok else "down",
        "warehouse_ready": warehouse_ready,
        "ai_analyst_configured": settings.gemini_configured,
        "environment": settings.app_env,
        "last_pipeline_run": last_run,
    }


@router.get("/meta/filters", tags=["system"])
def filter_options(engine: Engine = Depends(engine_dep)) -> dict:
    return svc.filter_options(engine)


@router.get("/dataset", tags=["system"])
def dataset(engine: Engine = Depends(engine_dep)) -> dict:
    return svc.dataset_overview(engine)


# ------------------------------------------------------------------ KPIs
@router.get("/kpis/definitions", tags=["kpis"])
def kpi_definitions() -> list[dict]:
    return [{"id": k.id, "name": k.name, "domain": k.domain, "unit": k.unit, "formula": k.formula,
             "meaning": k.meaning, "required_fields": k.required_fields, "aggregation": k.aggregation,
             "missing_data": k.missing_data, "limitations": k.limitations, "higher_is_better": k.higher_is_better,
             "supported_filters": sorted(k.supported_filters)} for k in KPI_REGISTRY]


@router.get("/kpis", tags=["kpis"])
def kpis(ids: list[str] = Query(default=[]), f: AnalyticsFilters = Depends(filters_dep),
         engine: Engine = Depends(engine_dep)) -> dict:
    known = {k.id for k in KPI_REGISTRY}
    unknown = set(ids) - known
    if unknown:
        raise HTTPException(422, detail=f"Unknown KPI id(s): {sorted(unknown)}")
    return compute_kpis(engine, f, ids or None)


# ------------------------------------------------------------------ analytics
@router.get("/analytics/timeseries", tags=["analytics"])
def timeseries(metric: str = "net_sales", grain: Literal["day", "week", "month", "quarter"] = "month",
               f: AnalyticsFilters = Depends(filters_dep), engine: Engine = Depends(engine_dep)) -> dict:
    if metric not in svc.SALES_METRICS:
        raise HTTPException(422, detail=f"metric must be one of {sorted(svc.SALES_METRICS)}")
    return svc.timeseries(engine, f, metric, grain)


@router.get("/analytics/breakdown", tags=["analytics"])
def breakdown(dimension: str = "region", metric: str = "net_sales", limit: int = Query(25, ge=1, le=200),
              f: AnalyticsFilters = Depends(filters_dep), engine: Engine = Depends(engine_dep)) -> dict:
    if dimension not in svc.DIMENSIONS or metric not in svc.SALES_METRICS:
        raise HTTPException(422, detail={"dimensions": sorted(svc.DIMENSIONS), "metrics": sorted(svc.SALES_METRICS)})
    return svc.breakdown(engine, f, dimension, metric, limit)


@router.get("/analytics/customers", tags=["analytics"])
def customers(f: AnalyticsFilters = Depends(filters_dep), engine: Engine = Depends(engine_dep)) -> dict:
    return svc.customer_overview(engine, f)


@router.get("/analytics/cohorts", tags=["analytics"])
def cohorts(max_months: int = Query(12, ge=1, le=36), engine: Engine = Depends(engine_dep)) -> dict:
    return svc.cohort_matrix(engine, max_months)


@router.get("/analytics/customer-flows", tags=["analytics"])
def customer_flows(engine: Engine = Depends(engine_dep)) -> list[dict]:
    return svc.customer_flows(engine)


@router.get("/analytics/products", tags=["analytics"])
def products(category: str | None = None, sort: str = "net_sales_t12m", limit: int = Query(200, ge=1, le=500),
             engine: Engine = Depends(engine_dep)) -> list[dict]:
    try:
        return svc.product_table(engine, category, sort, limit)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@router.get("/analytics/marketing", tags=["analytics"])
def marketing(f: AnalyticsFilters = Depends(filters_dep), engine: Engine = Depends(engine_dep)) -> dict:
    return svc.marketing_overview(engine, f)


@router.get("/analytics/operations", tags=["analytics"])
def operations(f: AnalyticsFilters = Depends(filters_dep), engine: Engine = Depends(engine_dep)) -> dict:
    return svc.operations_overview(engine, f)


# ------------------------------------------------------------------ data quality
@router.get("/data-quality", tags=["data quality"])
def data_quality(engine: Engine = Depends(engine_dep)) -> dict:
    return svc.data_quality_summary(engine)


@router.get("/data-quality/quarantine/{dataset}", tags=["data quality"])
def quarantine(dataset: str, limit: int = Query(50, ge=1, le=500), engine: Engine = Depends(engine_dep)) -> list[dict]:
    return svc.quarantine_samples(engine, dataset, limit)


# ------------------------------------------------------------------ SQL analytics library
@router.get("/sql/queries", tags=["sql library"])
def sql_queries() -> list[dict]:
    return sql_library.list_queries()


@router.post("/sql/queries/{query_id}/run", tags=["sql library"])
def run_sql_query(query_id: str, max_rows: int = Query(1000, ge=1, le=5000),
                  ro: Engine = Depends(readonly_engine_dep)) -> dict:
    try:
        return sql_library.run_query(ro, query_id, max_rows)
    except KeyError as exc:
        raise HTTPException(404, detail=f"Unknown query '{query_id}'") from exc
