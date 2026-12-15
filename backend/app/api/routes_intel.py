"""Predictive outputs, AI analyst, root-cause analysis, scenarios, reports, exports and pipeline runs."""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import threading
from datetime import UTC, date, datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.ai import analyst, usage
from app.ai.catalog import load_catalog
from app.ai.provider import (
    ProviderError,
    ProviderNotConfiguredError,
    ProviderRateLimitedError,
    ProviderUnavailableError,
    get_provider,
)
from app.ai.usage import BudgetExceededError
from app.analytics import result_cache, sql_library
from app.analytics.filters import AnalyticsFilters
from app.api.deps import engine_dep, filters_dep, readonly_engine_dep, settings_dep
from app.auth import service as auth
from app.auth.deps import client_ip, require_admin_role, require_analyst
from app.auth.service import CurrentUser
from app.core.config import Settings
from app.reporting import service as reports
from app.services import analytics_service as svc
from app.services import rca_service, scenario_service

log = logging.getLogger(__name__)
router = APIRouter()


# ------------------------------------------------------------------ predictive
@router.get("/forecasts", tags=["predictive"])
def forecasts(region: str | None = None, engine: Engine = Depends(engine_dep)) -> dict:
    return svc.forecast(engine, region)


@router.get("/churn", tags=["predictive"])
def churn(risk_tier: Literal["high", "medium", "low"] | None = None, limit: int = Query(100, ge=1, le=1000),
          engine: Engine = Depends(engine_dep)) -> dict:
    return svc.churn_overview(engine, risk_tier, limit)


@router.get("/anomalies", tags=["predictive"])
def anomalies(min_severity: Literal["low", "medium", "high", "critical"] = "medium", metric: str | None = None,
              limit: int = Query(200, ge=1, le=1000), engine: Engine = Depends(engine_dep)) -> dict:
    return svc.anomalies(engine, min_severity, metric, limit)


# ------------------------------------------------------------------ AI analyst
class AskContext(BaseModel):
    """Optional dashboard filters; they are passed to the model and are part of the cache key."""

    start_date: date | None = None
    end_date: date | None = None
    regions: list[str] = Field(default_factory=list, max_length=50)
    categories: list[str] = Field(default_factory=list, max_length=50)
    segments: list[str] = Field(default_factory=list, max_length=50)
    channels: list[str] = Field(default_factory=list, max_length=50)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=analyst.MAX_QUESTION_LENGTH)
    context: AskContext | None = None
    use_cache: bool = True


class ExplainRequest(BaseModel):
    response_id: str = Field(min_length=64, max_length=64, pattern="^[0-9a-f]{64}$")


class SqlRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=20_000)
    max_rows: int | None = Field(default=None, ge=1, le=5000)


@router.get("/ai/status", tags=["ai analyst"])
def ai_status(settings: Settings = Depends(settings_dep)) -> dict:
    return {
        "configured": settings.gemini_configured,
        "provider": "gemini",
        "model": settings.gemini_model if settings.gemini_configured else None,
        "message": None if settings.gemini_configured else
        "Natural-language questions need GEMINI_API_KEY in the backend environment. The SQL workbench works without it.",
        "limits": {"timeout_seconds": settings.ai_query_timeout_seconds, "max_rows": settings.ai_max_result_rows,
                   "daily_request_budget": settings.ai_daily_request_budget,
                   "max_requests_per_minute": settings.ai_max_requests_per_minute},
    }


@router.get("/ai/usage", tags=["ai analyst"], dependencies=[Depends(require_analyst)])
def ai_usage(engine: Engine = Depends(engine_dep), settings: Settings = Depends(settings_dep)) -> dict:
    """AEIP's own accounting of AI requests and tokens (not Google's remaining quota)."""
    return usage.usage_summary(engine, settings)


@router.get("/ai/schema", tags=["ai analyst"], dependencies=[Depends(require_analyst)])
def ai_schema(ro: Engine = Depends(readonly_engine_dep)) -> dict:
    cat = load_catalog(ro)
    return {"tables": [{"schema": s, "table": t, "columns": [{"name": c, "type": d} for c, d in cols]}
                       for s, ts in sorted(cat.tables.items()) for t, cols in sorted(ts.items())]}


def _ai_error(status_code: int, code: str, message: str, question: str | None = None,
              retry_at: datetime | None = None) -> HTTPException:
    detail: dict = {"code": code, "message": message}
    headers = None
    if retry_at is not None:
        detail["retry_at"] = retry_at.isoformat()
        wait = max(1, int((retry_at - datetime.now(UTC)).total_seconds()) + 1)
        headers = {"Retry-After": str(wait)}
    if question is not None:
        detail["fallback"] = {"suggested_queries": analyst.suggest_library_queries(question),
                              "message": "Related analyses from the SQL library run without the AI model."}
    return HTTPException(status_code, detail=detail, headers=headers)


def _run_ai(fn, question: str | None):
    try:
        return fn()
    except BudgetExceededError as exc:
        code = 503 if exc.code in ("ai_circuit_open", "ai_provider_cooling_down") else 429
        raise _ai_error(code, exc.code, exc.message, question, exc.retry_at) from exc
    except ProviderRateLimitedError as exc:
        raise _ai_error(429, "ai_rate_limited", "The Gemini API rate limit or quota was reached. "
                        "AEIP will not call it again before the time shown.", question,
                        getattr(exc, "retry_at", None)) from exc
    except ProviderUnavailableError as exc:
        raise _ai_error(503, "ai_provider_unavailable", str(exc), question, getattr(exc, "retry_at", None)) from exc
    except ProviderError as exc:
        raise _ai_error(502, "ai_provider_error", str(exc), question) from exc


@router.post("/ai/ask", tags=["ai analyst"], dependencies=[Depends(require_analyst)])
async def ai_ask(request: Request, req: AskRequest, engine: Engine = Depends(engine_dep), ro: Engine = Depends(readonly_engine_dep),
           settings: Settings = Depends(settings_dep)) -> dict:
    try:
        provider = get_provider(settings)
    except ProviderNotConfiguredError as exc:
        raise _ai_error(503, "ai_not_configured", str(exc), req.question) from exc
    context = req.context.model_dump(mode="json") if req.context else None
    cancelled = threading.Event()
    task = asyncio.create_task(asyncio.to_thread(
        _run_ai, lambda: analyst.ask(engine, ro, settings, provider, req.question, context, req.use_cache, cancelled),
        req.question))
    deadline = asyncio.get_running_loop().time() + settings.ai_request_deadline_s
    try:
        while not task.done():
            left = deadline - asyncio.get_running_loop().time()
            if left <= 0:
                raise _ai_error(504, "ai_deadline", "AI request timed out.")
            await asyncio.wait({task}, timeout=min(left, 0.1))
            if not task.done() and await request.is_disconnected():
                raise _ai_error(499, "cancelled", "Request cancelled.")
        return task.result()
    finally:
        cancelled.set()
        if not task.done():
            task.cancel()


@router.post("/ai/explain", tags=["ai analyst"], dependencies=[Depends(require_analyst)])
def ai_explain(req: ExplainRequest, engine: Engine = Depends(engine_dep),
               settings: Settings = Depends(settings_dep)) -> dict:
    """Optional AI-written interpretation of an answer already shown (one extra provider request)."""
    try:
        provider = get_provider(settings)
    except ProviderNotConfiguredError as exc:
        raise _ai_error(503, "ai_not_configured", str(exc)) from exc
    try:
        return _run_ai(lambda: analyst.explain(engine, settings, provider, req.response_id), None)
    except LookupError as exc:
        raise HTTPException(404, detail={"code": "answer_not_found", "message": str(exc)}) from exc


@router.post("/ai/sql", tags=["ai analyst"], dependencies=[Depends(require_analyst)])
def ai_sql(req: SqlRequest, engine: Engine = Depends(engine_dep), ro: Engine = Depends(readonly_engine_dep),
           settings: Settings = Depends(settings_dep)) -> dict:
    """SQL workbench: the same guard and read-only execution path as the AI analyst, no LLM involved."""
    return analyst.run_user_sql(engine, ro, settings, req.sql, req.max_rows)


# ------------------------------------------------------------------ root-cause analysis
class RcaRequest(BaseModel):
    start_date: date | None = None
    end_date: date | None = None
    regions: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    segments: list[str] = Field(default_factory=list)
    channels: list[str] = Field(default_factory=list)
    comparison: Literal["previous_period", "year_ago"] = "previous_period"
    baseline_start: date | None = None
    baseline_end: date | None = None


@router.post("/rca", tags=["insights"])
def rca(req: RcaRequest, engine: Engine = Depends(engine_dep), settings: Settings = Depends(settings_dep)) -> dict:
    try:
        f = AnalyticsFilters(**req.model_dump(include={"start_date", "end_date", "regions", "categories",
                                                        "segments", "channels"}))
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    if (req.baseline_start is None) != (req.baseline_end is None):
        raise HTTPException(422, detail="Provide both baseline_start and baseline_end, or neither")
    if req.baseline_start and req.baseline_end and req.baseline_start > req.baseline_end:
        raise HTTPException(422, detail="baseline_start must be on or before baseline_end")
    return result_cache.cached(
        engine, "rca", req.model_dump(mode="json"), settings.analytics_cache_ttl_s,
        lambda: rca_service.analyse_change(engine, f, req.comparison, req.baseline_start, req.baseline_end))


# ------------------------------------------------------------------ scenarios (hypothetical)
class PricingScenario(BaseModel):
    price_change_pct: float = Field(ge=-0.5, le=0.5)
    elasticity: float = Field(default=-1.2, ge=-5, le=0)
    category: str | None = None


class MarketingScenario(BaseModel):
    spend_change_pct: float = Field(ge=-0.9, le=2.0)
    channel: str | None = None


class DemandScenario(BaseModel):
    growth_pct: float = Field(ge=-0.5, le=1.0)


class RetentionScenario(BaseModel):
    churn_reduction_pct: float = Field(gt=0, le=1)
    tier: Literal["high", "medium", "low", "all"] = "high"


def _scenario(fn, *args):
    try:
        return fn(*args)
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@router.post("/scenarios/pricing", tags=["scenarios"])
def scenario_pricing(req: PricingScenario, engine: Engine = Depends(engine_dep)) -> dict:
    return _scenario(scenario_service.pricing, engine, req.price_change_pct, req.elasticity, req.category)


@router.post("/scenarios/marketing", tags=["scenarios"])
def scenario_marketing(req: MarketingScenario, engine: Engine = Depends(engine_dep)) -> dict:
    return _scenario(scenario_service.marketing, engine, req.spend_change_pct, req.channel)


@router.post("/scenarios/demand", tags=["scenarios"])
def scenario_demand(req: DemandScenario, engine: Engine = Depends(engine_dep)) -> dict:
    return _scenario(scenario_service.demand, engine, req.growth_pct)


@router.post("/scenarios/retention", tags=["scenarios"])
def scenario_retention(req: RetentionScenario, engine: Engine = Depends(engine_dep)) -> dict:
    return _scenario(scenario_service.retention, engine, req.churn_reduction_pct, req.tier)


# ------------------------------------------------------------------ reports
class ReportRequest(BaseModel):
    report_type: Literal["executive", "monthly_sales", "retention", "forecast", "data_quality", "anomaly"]
    file_format: Literal["pdf", "csv"] = "pdf"
    start_date: date | None = None
    end_date: date | None = None
    regions: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)


@router.get("/reports/types", tags=["reports"])
def report_types() -> dict:
    return reports.REPORT_TYPES


@router.get("/reports", tags=["reports"])
def list_reports(limit: int = Query(50, ge=1, le=200), engine: Engine = Depends(engine_dep)) -> list[dict]:
    return reports.list_reports(engine, limit)


@router.post("/reports", tags=["reports"], dependencies=[Depends(require_analyst)])
def create_report(req: ReportRequest, engine: Engine = Depends(engine_dep),
                  settings: Settings = Depends(settings_dep)) -> dict:
    try:
        f = AnalyticsFilters(start_date=req.start_date, end_date=req.end_date, regions=req.regions,
                             categories=req.categories)
        return reports.generate_report(engine, settings, req.report_type, req.file_format, f)
    except reports.ReportCapacityError as exc:
        raise HTTPException(429, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc


@router.get("/reports/{report_id}/download", tags=["reports"])
def download_report(report_id: UUID, engine: Engine = Depends(engine_dep),
                    settings: Settings = Depends(settings_dep)) -> Response:
    found = reports.report_file(settings, engine, report_id)
    if not found:
        raise HTTPException(404, detail="Report not found")
    name, fmt, data = found
    return Response(data, media_type="application/pdf" if fmt == "pdf" else "text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ------------------------------------------------------------------ CSV exports
def _csv(rows: list[dict] | tuple[list[str], list[list]], filename: str) -> StreamingResponse:
    buf = io.StringIO()
    w = csv.writer(buf)
    if isinstance(rows, tuple):
        cols, data = rows
        w.writerow(cols)
        w.writerows(data)
    elif rows:
        cols = list(rows[0].keys())
        w.writerow(cols)
        for r in rows:
            w.writerow([r[c] for c in cols])
    buf.seek(0)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/export/{dataset}.csv", tags=["exports"])
def export_csv(dataset: Literal["timeseries", "breakdown", "products", "churn", "anomalies", "data-quality",
                                "forecast", "kpis"],
               metric: str = "net_sales", grain: Literal["day", "week", "month", "quarter"] = "month",
               dimension: str = "region", f: AnalyticsFilters = Depends(filters_dep),
               engine: Engine = Depends(engine_dep)) -> StreamingResponse:
    if dataset == "timeseries":
        if metric not in svc.SALES_METRICS:
            raise HTTPException(422, detail="Unsupported metric")
        rows = svc.timeseries(engine, f, metric, grain)["points"]
    elif dataset == "breakdown":
        if dimension not in svc.DIMENSIONS or metric not in svc.SALES_METRICS:
            raise HTTPException(422, detail="Unsupported dimension or metric")
        rows = svc.breakdown(engine, f, dimension, metric, 200)["rows"]
    elif dataset == "products":
        rows = svc.product_table(engine, None, "net_sales_t12m", 500)
    elif dataset == "churn":
        res = svc.churn_overview(engine, None, 1000)
        rows = [{**{k: v for k, v in c.items() if k != "top_drivers"},
                 "top_drivers": "; ".join(c["top_drivers"] or [])} for c in res.get("customers", [])]
    elif dataset == "anomalies":
        res = svc.anomalies(engine, "low", None, 1000)
        rows = [{k: v for k, v in a.items() if k not in ("evidence",)} | {
            "possible_explanations": "; ".join(a["possible_explanations"] or [])} for a in res.get("anomalies", [])]
    elif dataset == "data-quality":
        rows = [{k: v for k, v in r.items() if k != "details"} for r in svc.data_quality_summary(engine)["results"]]
    elif dataset == "forecast":
        res = svc.forecast(engine)
        rows = [{**p, "label": "prediction"} for p in res.get("forecast", [])]
    else:
        from app.analytics.kpi_engine import compute_kpis
        rows = [{k: v for k, v in r.items() if k != "definition"} for r in compute_kpis(engine, f)["kpis"]]
    return _csv(rows, f"aeip_{dataset}.csv")


@router.get("/export/sql/{query_id}.csv", tags=["exports"])
def export_sql(query_id: str, ro: Engine = Depends(readonly_engine_dep)) -> StreamingResponse:
    try:
        res = sql_library.run_query(ro, query_id, 5000)
    except KeyError as exc:
        raise HTTPException(404, detail="Unknown query") from exc
    return _csv((res["columns"], res["rows"]), f"aeip_{query_id}.csv")


# ------------------------------------------------------------------ pipeline (ingestion) runs
_pipeline_lock = threading.Lock()


class PipelineRequest(BaseModel):
    steps: list[Literal["generate", "ingest", "dbt_build", "ml_refresh", "kpi_snapshot", "reports"]] | None = None


def _run_pipeline_bg(run_id: UUID, steps: list[str] | None, settings: Settings, engine: Engine) -> None:
    try:
        from data_pipeline.orchestration.pipeline import run_pipeline
        run_pipeline(engine, settings, steps, trigger="api", run_id=run_id)
    except Exception:  # noqa: BLE001 - status is recorded in ops.pipeline_runs
        log.exception("Pipeline run %s failed", run_id)
    finally:
        _pipeline_lock.release()


@router.post("/pipeline/runs", tags=["pipeline"], status_code=202)
def start_pipeline(req: PipelineRequest, request: Request, background: BackgroundTasks,
                   settings: Settings = Depends(settings_dep),
                   admin: CurrentUser = Depends(require_admin_role)) -> dict:
    # The pipeline creates and replaces tables, so it needs the owner role. A deployment whose API runs
    # only with the runtime role (Cloud Run) refreshes data with the separate pipeline job instead.
    if not settings.owner_credentials_available:
        raise HTTPException(503, detail={"code": "pipeline_disabled", "message": "Pipeline runs are disabled in "
                                         "this deployment (no owner database credentials). Run the pipeline job."})
    from app.database.session import get_engine

    engine = get_engine()
    with engine.connect() as conn:
        running = conn.execute(text("""SELECT run_id FROM ops.pipeline_runs WHERE status = 'running'
            AND started_at > now() - INTERVAL '2 hours' LIMIT 1""")).scalar()
    if running or not _pipeline_lock.acquire(blocking=False):
        raise HTTPException(409, detail=f"A pipeline run is already in progress ({running or 'this process'})")
    run_id = uuid4()
    background.add_task(_run_pipeline_bg, run_id, req.steps, settings, engine)
    auth.audit(engine, "pipeline_run_start", actor=admin, target=str(run_id), ip=client_ip(request),
               details={"steps": req.steps or "all"})
    return {"run_id": str(run_id), "status": "queued", "steps": req.steps or "all"}


@router.get("/pipeline/runs", tags=["pipeline"], dependencies=[Depends(require_analyst)])
def pipeline_runs(limit: int = Query(20, ge=1, le=100), engine: Engine = Depends(engine_dep)) -> list[dict]:
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(text("""SELECT run_id, flow_name, trigger, status, started_at, finished_at,
            steps, error FROM ops.pipeline_runs ORDER BY started_at DESC LIMIT :l"""), {"l": limit}).mappings()]


@router.get("/pipeline/runs/{run_id}", tags=["pipeline"], dependencies=[Depends(require_analyst)])
def pipeline_run(run_id: UUID, engine: Engine = Depends(engine_dep)) -> dict:
    with engine.connect() as conn:
        row = conn.execute(text("SELECT * FROM ops.pipeline_runs WHERE run_id = :r"), {"r": str(run_id)}).mappings().first()
    if not row:
        raise HTTPException(404, detail="Run not found")
    return dict(row)
