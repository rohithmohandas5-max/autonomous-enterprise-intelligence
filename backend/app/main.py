"""FastAPI application entry point."""

from __future__ import annotations

import logging
import re
import time
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.exc import OperationalError, ProgrammingError

from app import __version__
from app.api.routes_auth import router as auth_router
from app.api.routes_core import public_router
from app.api.routes_core import router as core_router
from app.api.routes_intel import router as intel_router
from app.auth.deps import CSRF_HEADER, client_ip, require_viewer
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.security import enforce, security_headers

settings = get_settings()
settings.validate_web_runtime()
configure_logging(settings.log_level, settings.log_format or ("json" if settings.is_production else "text"))
log = logging.getLogger("aeip.api")
_REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

app = FastAPI(
    title="Autonomous Enterprise Intelligence Platform API",
    version=__version__,
    description="Analytics, KPIs, forecasting, churn, anomaly detection, root-cause analysis, scenarios, reports "
                "and a guarded AI analyst over a PostgreSQL warehouse. Business data is synthetic. "
                "Every route except /health needs a signed-in session (cookie) with a suitable role.",
    # Interactive docs are a development aid; production exposes no schema browser.
    docs_url=None if settings.is_production else "/docs",
    redoc_url=None if settings.is_production else "/redoc",
    openapi_url=None if settings.is_production else "/openapi.json",
)
app.add_middleware(GZipMiddleware, minimum_size=2048)
if settings.cors_origin_list:
    # Only needed when the web app is served from another origin (e.g. the Vite dev server without
    # its proxy). Credentials are allowed for the listed origins only; never use "*".
    app.add_middleware(CORSMiddleware, allow_origins=[o for o in settings.cors_origin_list if o != "*"],
                       allow_credentials=True, allow_methods=["GET", "POST", "PATCH"],
                       allow_headers=["Content-Type", "X-API-Key", CSRF_HEADER])


@app.middleware("http")
async def request_context(request: Request, call_next):
    supplied = request.headers.get("x-request-id", "")
    request_id = supplied if _REQUEST_ID.match(supplied) else uuid.uuid4().hex[:12]
    started = time.perf_counter()
    path = request.url.path
    if path.startswith("/api/") and path not in {"/api/v1/health", "/api/v1/health/ready", "/api/v1/live"}:
        try:
            enforce("api", client_ip(request), settings.rate_limit_per_minute)
        except HTTPException as exc:
            response = JSONResponse(status_code=429, content={"detail": exc.detail}, headers=exc.headers)
        else:
            response = await call_next(request)
    else:
        response = await call_next(request)
    elapsed = (time.perf_counter() - started) * 1000
    response.headers["X-Request-ID"] = request_id
    for name, value in security_headers(path, settings.is_production).items():
        response.headers.setdefault(name, value)
    user = getattr(request.state, "user", None)
    log.info("%s %s %s %.0fms id=%s", request.method, path, response.status_code, elapsed, request_id,
             extra={"request_id": request_id, "user": user.email if user else None,
                    "http": {"method": request.method, "path": path, "status": response.status_code,
                             "latency_ms": round(elapsed, 1)}})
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


app.include_router(public_router, prefix="/api/v1")
app.include_router(auth_router, prefix="/api/v1")
# Every data route needs at least the viewer role; stricter routes add analyst/admin checks.
app.include_router(core_router, prefix="/api/v1", dependencies=[Depends(require_viewer)])
app.include_router(intel_router, prefix="/api/v1", dependencies=[Depends(require_viewer)])

_dist = Path(settings.frontend_dist_dir).resolve() if settings.frontend_dist_dir else None
if _dist and (_dist / "index.html").is_file():
    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        """Serve the built web app (single-container deployment). Unknown paths get index.html."""
        if path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "Not Found"})
        candidate = (_dist / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(_dist):
            cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            return FileResponse(candidate, headers={"Cache-Control": cache})
        return FileResponse(_dist / "index.html", headers={"Cache-Control": "no-cache"})
else:
    @app.get("/", include_in_schema=False)
    def root() -> dict:
        return {"name": app.title, "version": __version__, "health": "/api/v1/health"}
