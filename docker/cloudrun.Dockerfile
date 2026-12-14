# Single-container image for Google Cloud Run: the API also serves the built web app (FRONTEND_DIST_DIR).
#
#   Service (API + web app):  default CMD. Runtime role only (APP_DB_*, READONLY_DB_*); no owner password.
#   Job (migrations, pipeline): same image, command overridden, e.g.
#       python scripts/run_pipeline.py --bootstrap-only
#       python scripts/run_pipeline.py --steps ml_refresh kpi_snapshot
#
# Nothing runs at start-up except the web server: no migrations, no pipeline, no model calls.

FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npx vite build

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/backend:/app \
    MPLCONFIGDIR=/tmp/matplotlib \
    APP_ENV=production \
    LOG_FORMAT=json \
    FRONTEND_DIST_DIR=/app/web \
    TRUSTED_PROXY_HOPS=1 \
    PORT=8080

# git is needed by dbt deps; nothing else is installed.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY pyproject.toml alembic.ini ./
COPY backend/app ./backend/app
COPY data_pipeline ./data_pipeline
COPY dbt ./dbt
COPY sql ./sql
COPY scripts ./scripts
COPY data/seeds ./data/seeds
COPY --from=web /web/dist ./web

RUN mkdir -p data/generated data/reports models/churn \
    && useradd --create-home --uid 10001 aeip \
    && chown -R aeip:aeip /app/data /app/models /app/dbt
USER aeip

EXPOSE 8080
# Cloud Run sends SIGTERM and allows 10 s; uvicorn finishes in-flight requests within that window.
CMD ["sh", "-c", "exec uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port ${PORT} --timeout-graceful-shutdown 8 --no-server-header"]
