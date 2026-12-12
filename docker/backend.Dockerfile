# Backend API + data pipeline image (FastAPI, dbt, Prefect, ML).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/backend:/app \
    MPLCONFIGDIR=/tmp/matplotlib

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl git \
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
COPY docker/backend-entrypoint.sh /usr/local/bin/entrypoint.sh

RUN mkdir -p data/generated data/reports models/churn \
    && useradd --create-home --uid 10001 aeip \
    && chown -R aeip:aeip /app \
    && chmod +x /usr/local/bin/entrypoint.sh
USER aeip

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=5 \
  CMD curl -fsS http://localhost:8000/api/v1/health || exit 1
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--app-dir", "backend", "--proxy-headers"]
