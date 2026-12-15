# Production image: one container in which the API also serves the built web app (FRONTEND_DIST_DIR).
#
# Current target: Render Free web service (512 MB RAM, 0.1 CPU), with Neon Free PostgreSQL. See
# docs/DEPLOYMENT_GUIDE.md. Measured locally with the web-only dependencies and the production settings:
# about 100 MB at start, 255 MB peak over the full smoke test (all routes, 47 analyses, 6 PDF reports).
#
#   REQUIREMENTS=requirements-web.txt (default): web service only; the pipeline runs on the owner's machine.
#   REQUIREMENTS=requirements.txt: adds pandas/ML/dbt/Prefect, for running the pipeline in a container
#                                  (the optional Google Cloud job in scripts/cloud/).
#
# Nothing runs at start-up except the web server: no migrations, no pipeline, no model calls.

FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npx vite build

FROM python:3.12-slim
ARG REQUIREMENTS=requirements-web.txt

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/backend:/app \
    MPLCONFIGDIR=/tmp/matplotlib \
    MALLOC_ARENA_MAX=2 \
    APP_ENV=production \
    LOG_FORMAT=json \
    FRONTEND_DIST_DIR=/app/web \
    REPORTS_WRITE_FILES=false \
    TRUSTED_PROXY_HOPS=1 \
    PORT=10000

# ca-certificates: verify-full TLS to the database (sslrootcert=system). git only for dbt deps (full image).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && if [ "$REQUIREMENTS" = "requirements.txt" ]; then apt-get install -y --no-install-recommends git; fi \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt requirements-web.txt ./
RUN pip install -r "$REQUIREMENTS"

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

EXPOSE 10000
# One worker (memory). Hosts send SIGTERM before stopping; in-flight requests get 8 s to finish.
CMD ["sh", "-c", "exec uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port ${PORT} --workers 1 --timeout-graceful-shutdown 8 --no-server-header"]
