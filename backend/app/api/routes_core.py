"""Health, metadata, KPIs, descriptive analytics, data quality and the SQL library."""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.analytics import result_cache, sql_library
from app.analytics.filters import AnalyticsFilters
from app.analytics.kpi_engine import KPI_REGISTRY, compute_kpis
from app.api.deps import engine_dep, filters_dep, readonly_engine_dep, settings_dep
from app.auth.deps import SESSION_COOKIE, require_admin_role
from app.auth.service import resolve_session
from app.core.config import Settings
from app.services import analytics_service as svc

router = APIRouter()
# Liveness/readiness probes: the only routes that answer without a session.
public_router = APIRouter()


REQUIRED_RELATIONS = ("analytics.fact_sales", "analytics.fact_orders", "analytics.dim_customer",
                      "analytics.mart_monthly_kpis", "ops.pipeline_runs")


@public_router.get("/live", tags=["system"])
def live() -> dict:
    return {"status": "ok"}


@public_router.get("/health/ready", tags=["system"])
def ready(engine: Engine = Depends(engine_dep), settings: Settings = Depends(settings_dep)):
    try:
        with engine.connect() as conn:
            for relation in REQUIRED_RELATIONS:
                conn.execute(text(f"SELECT 1 FROM {relation} LIMIT 0"))
            conn.execute(text("SELECT id FROM ops.app_users LIMIT 0"))
            if conn.execute(text("SELECT version_num FROM ops.alembic_version")).scalar_one() != "0005":
                raise RuntimeError("Migration required")
            conn.execute(text("SELECT content,size_bytes FROM ops.report_runs LIMIT 0"))
            if settings.require_published_warehouse and not conn.scalar(text(
                "SELECT obj_description('analytics'::regnamespace,'pg_namespace') = 'AEIP reconciled 0005'")):
                raise RuntimeError("Unverified candidate")
            if conn.scalar(text("SELECT EXISTS(SELECT FROM analytics.fact_sales WHERE is_revenue_order)")):
                return {"ready": True}
    except Exception:  # noqa: BLE001 - never send database diagnostics to the probe
        logging.getLogger(__name__).warning("Dependency readiness check failed")
    return JSONResponse({"ready": False}, status_code=503)


@public_router.get("/health", tags=["system"])
def health(request: Request, engine: Engine = Depends(engine_dep), settings: Settings = Depends(settings_dep)) -> dict:
    """Overall status from the core dependencies only; the optional AI analyst is reported separately.

    * ``ok``          - database reachable and the warehouse is built and populated.
    * ``degraded``    - database reachable, but the warehouse is missing, empty or the last load failed.
    * ``unavailable`` - the database cannot be reached, so no analytics can be served.
    The endpoint itself always answers 200 (it is also the container liveness probe). Without a
    session it returns only the status fields, not internal details.
    """
    db_ok, missing, has_rows, last_run, data_range = False, list(REQUIRED_RELATIONS), False, None, None
    db_error = None
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
            db_ok = True
            missing = [r for r in REQUIRED_RELATIONS
                       if not conn.execute(text("SELECT to_regclass(:r) IS NOT NULL"), {"r": r}).scalar()]
            if "analytics.fact_sales" not in missing:
                has_rows = bool(conn.execute(text("SELECT EXISTS (SELECT 1 FROM analytics.fact_sales)")).scalar())
            if has_rows and "analytics.fact_orders" not in missing:
                lo, hi = conn.execute(text("SELECT min(order_date), max(order_date) FROM analytics.fact_orders")).one()
                data_range = {"min": lo, "max": hi}
            if "ops.pipeline_runs" not in missing:
                row = conn.execute(text("""SELECT run_id, status, started_at, finished_at FROM ops.pipeline_runs
                                           ORDER BY started_at DESC LIMIT 1""")).mappings().first()
                last_run = dict(row) if row else None
    except Exception as exc:  # noqa: BLE001 - health must report, not raise
        db_error = type(exc).__name__
        logging.getLogger(__name__).warning("Health check database error: %s", db_error)
    warehouse_ready = db_ok and not missing and has_rows
    reasons = []
    if not db_ok:
        reasons.append("database_unreachable")
    elif missing:
        reasons.append("warehouse_not_built")
    elif not has_rows:
        reasons.append("warehouse_empty")
    if last_run and last_run["status"] == "failed":
        reasons.append("last_pipeline_run_failed")
    if last_run and last_run["status"] == "running":
        reasons.append("pipeline_running")
    status = "unavailable" if not db_ok else ("ok" if warehouse_ready and "last_pipeline_run_failed" not in reasons
                                               else "degraded")
    summary = {"status": status, "reasons": reasons, "database": "up" if db_ok else "down",
               "warehouse_ready": warehouse_ready}
    if not _signed_in(request, engine, settings, db_ok):
        return summary
    return {
        **summary,
        "database_error": db_error,
        "missing_relations": missing if db_ok else [],
        "data_range": data_range,
        "ai_analyst_configured": settings.gemini_configured,
        "ai_analyst": {"configured": settings.gemini_configured, "affects_status": False,
                       "model": settings.gemini_model if settings.gemini_configured else None},
        "environment": settings.app_env,
        "last_pipeline_run": last_run,
    }


def _signed_in(request: Request, engine: Engine, settings: Settings, db_ok: bool) -> bool:
    if not db_ok or not request.cookies.get(SESSION_COOKIE):
        return False
    try:
        return resolve_session(engine, settings, request.cookies.get(SESSION_COOKIE)) is not None
    except Exception:  # noqa: BLE001 - e.g. migration 0004 not applied yet
        return False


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
         engine: Engine = Depends(engine_dep), settings: Settings = Depends(settings_dep)) -> dict:
    known = {k.id for k in KPI_REGISTRY}
    unknown = set(ids) - known
    if unknown:
        raise HTTPException(422, detail=f"Unknown KPI id(s): {sorted(unknown)}")
    return result_cache.cached(engine, "kpis", {"f": f.model_dump(mode="json"), "ids": sorted(ids)},
                               settings.analytics_cache_ttl_s, lambda: compute_kpis(engine, f, ids or None))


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


@router.get("/data-quality/quarantine/{dataset}", dependencies=[Depends(require_admin_role)], tags=["data quality"])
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
