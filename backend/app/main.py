"""FastAPI application entry point."""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError, ProgrammingError

from app import __version__
from app.api.routes_core import router as core_router
from app.api.routes_intel import router as intel_router
from app.core.config import get_settings
from app.core.logging import configure_logging

settings = get_settings()
configure_logging(settings.log_level)
log = logging.getLogger("aeip.api")

app = FastAPI(
    title="Autonomous Enterprise Intelligence Platform API",
    version=__version__,
    description="Analytics, KPIs, forecasting, churn, anomaly detection, root-cause analysis, scenarios, reports "
                "and a guarded AI analyst over a PostgreSQL warehouse. Business data is synthetic.",
)
app.add_middleware(GZipMiddleware, minimum_size=2048)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=False,
                   allow_methods=["GET", "POST"], allow_headers=["Content-Type", "X-API-Key"])


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
    started = time.perf_counter()
    response = await call_next(request)
    elapsed = (time.perf_counter() - started) * 1000
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    log.info("%s %s %s %.0fms id=%s", request.method, request.url.path, response.status_code, elapsed, request_id)
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": [
        {"loc": e.get("loc"), "msg": e.get("msg")} for e in exc.errors()]})


@app.exception_handler(OperationalError)
async def db_unavailable(_: Request, exc: OperationalError):
    if getattr(exc.orig, "sqlstate", None) == "57014":  # statement_timeout: the query, not the database
        log.warning("Query cancelled by statement timeout")
        return JSONResponse(status_code=504, content={"detail": "The query exceeded the database time limit and was "
                                                                "cancelled. Narrow the filters or date range."})
    log.error("Database unavailable: %s", type(exc.orig).__name__ if exc.orig else exc)
    return JSONResponse(status_code=503, content={"detail": "The database is unavailable. Check that PostgreSQL is "
                                                            "running and the pipeline has been executed."})


@app.exception_handler(ProgrammingError)
async def db_not_ready(_: Request, exc: ProgrammingError):
    log.error("Database query error: %s", str(exc.orig).splitlines()[0] if exc.orig else exc)
    return JSONResponse(status_code=503, content={"detail": "The warehouse is not ready (missing tables or columns). "
                                                            "Run the data pipeline: python scripts/run_pipeline.py"})


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):
    log.exception("Unhandled error")
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


app.include_router(core_router, prefix="/api/v1")
app.include_router(intel_router, prefix="/api/v1")


@app.get("/", include_in_schema=False)
def root() -> dict:
    return {"name": app.title, "version": __version__, "docs": "/docs", "health": "/api/v1/health"}
