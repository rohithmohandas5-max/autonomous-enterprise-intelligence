# Deployment

> **Status of verification.** The local (non-Docker) setup below is what the platform was
> developed and tested on. The Docker images and Compose stack are built and exercised in
> GitHub Actions (job *Docker Compose stack + end-to-end tests*); see
> [TEST_REPORT.md](TEST_REPORT.md) for the latest result. No cloud deployment has been made.

## Option 1: Docker Compose (recommended)

Prerequisites: Docker with Compose v2. About 3 GB of disk for images and data.

```bash
cp .env.example .env
# edit .env: set POSTGRES_PASSWORD and READONLY_DB_PASSWORD (and optionally GEMINI_API_KEY)
docker compose up -d --build
```

| Service | URL | Notes |
|---|---|---|
| Web app | http://localhost:8080 | nginx serves the SPA and proxies `/api/` |
| API | http://localhost:8000/api/v1/health, OpenAPI at http://localhost:8000/docs | |
| PostgreSQL | localhost:5433 | Volume `pgdata` |

On first start, the backend applies migrations, creates the read-only role, and runs the full
pipeline (about 3 minutes at `DATA_SCALE=1.0` on a laptop; about 1 minute at `0.1`). The frontend starts
once the backend is healthy. Follow progress with `docker compose logs -f backend`.

Useful commands:

```bash
docker compose exec backend python scripts/run_pipeline.py --steps ml_refresh kpi_snapshot   # refresh models
docker compose exec backend python scripts/run_pipeline.py                                   # full rebuild
docker compose down          # stop (data kept)
docker compose down -v       # stop and delete data volumes
```

## Option 2: Local development

Prerequisites: Python 3.11–3.13, Node 20+, PostgreSQL 16.

```bash
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                                 # set passwords; POSTGRES_* must match your server

# Create the owner role and database once (as a PostgreSQL superuser):
#   CREATE ROLE aeip LOGIN PASSWORD '...' CREATEROLE;   CREATE DATABASE aeip OWNER aeip;
python scripts/run_pipeline.py                       # bootstrap + full pipeline

# API
PYTHONPATH=backend:. uvicorn app.main:app --app-dir backend --port 8000
# Frontend (proxies /api to :8000)
cd frontend && npm ci && npm run dev                 # http://localhost:5173
```

The owner role needs `CREATEROLE` the first time, to create the read-only role. Afterwards,
bootstrap only refreshes the read-only role's password and verifies its attributes.

Optional Prefect orchestration:

```bash
python -m data_pipeline.orchestration.flows                          # run once as a Prefect flow
python -m data_pipeline.orchestration.flows --serve --cron "0 2 * * *"  # nightly schedule
```

## Configuration

All settings are environment variables (see `.env.example`):

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | development | `production` requires `ADMIN_API_KEY` for pipeline triggers |
| `ADMIN_API_KEY` | (empty) | `X-API-Key` for `POST /pipeline/runs` |
| `CORS_ORIGINS` | localhost:5173, localhost:8080 | Allowed browser origins |
| `POSTGRES_*` | | Owner connection (migrations, ingestion, dbt) |
| `READONLY_DB_USER` / `READONLY_DB_PASSWORD` | aeip_readonly | Role used by the AI analyst and SQL workbench |
| `GEMINI_API_KEY` | (empty) | Enables the AI analyst; without it the analyst reports that it is not configured |
| `GEMINI_MODEL` | gemini-2.5-flash | Model name |
| `AI_QUERY_TIMEOUT_SECONDS` / `AI_MAX_RESULT_ROWS` | 10 / 500 | Guard limits |
| `DATA_SEED` / `DATA_SCALE` | 42 / 1.0 | Synthetic data generation |
| `USE_HOLIDAY_API` | true | Fetch holidays from Nager.Date (falls back to the seed file) |
| `RUN_PIPELINE_ON_START` | true | Docker only: build the warehouse on first start |

## Production checklist

- [ ] Set `APP_ENV=production`, a strong `ADMIN_API_KEY` and unique database passwords; store
      secrets in the platform's secret manager, not in `.env`.
- [ ] Put the web app behind TLS (a reverse proxy or load balancer); restrict `CORS_ORIGINS`.
- [ ] Add authentication in front of the dashboard. The app has no user login (see
      PROJECT_SPEC "Out of scope").
- [ ] Do not publish PostgreSQL's port; remove the `ports:` mapping on `db`.
- [ ] Schedule the pipeline (Prefect serve or cron) and back up the `pgdata` volume.
- [ ] Review [AI_SECURITY.md](AI_SECURITY.md) before enabling `GEMINI_API_KEY`: questions,
      the schema and result rows are sent to the provider.
- [ ] Replace the synthetic data with real extracts before using any figure for decisions.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Health shows `warehouse_ready: false` | The pipeline has not finished. Check `docker compose logs backend` or run `scripts/run_pipeline.py`. |
| `permission denied to create role` | The owner role lacks `CREATEROLE` on first bootstrap. Grant it once, or create `aeip_readonly` manually. |
| AI analyst says it is not configured | Set `GEMINI_API_KEY` and restart the backend. |
| Holiday API timeout | Set `USE_HOLIDAY_API=false`; the seed file is used. |
| Port 5432 in use | Compose maps the database to 5433 by default (`POSTGRES_EXPOSED_PORT`). |
