# Deployment

> **2026-12-15 update** ? The hosting/free-tier branch is under validation. See [current verification](V1_1_VERIFICATION.md) and [the free hosting procedure](FREE_HOSTING.md). Earlier cloud plans and test counts below are historical. No paid provisioning or release is approved.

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

### Windows (PowerShell): daily start and stop

The scripts below start only what is not already running, and never print secrets. They assume
PostgreSQL lives in `%USERPROFILE%\.aeip-tools` (`pgsql\bin`, `pgdata`); set `AEIP_PG_HOME` or pass
`-PgHome` otherwise.

```powershell
cd D:\autonomous-enterprise-intelligence
# Start everything (PostgreSQL, API on 127.0.0.1:8000, frontend on 127.0.0.1:5173)
powershell -ExecutionPolicy Bypass -File scripts\start-local.ps1
# Stop the frontend and API, then shut PostgreSQL down cleanly (-KeepDatabase leaves it running)
powershell -ExecutionPolicy Bypass -File scripts\stop-local.ps1
```

The same steps by hand:

```powershell
# PostgreSQL
& "$env:USERPROFILE\.aeip-tools\pgsql\bin\pg_ctl.exe" start -D "$env:USERPROFILE\.aeip-tools\pgdata" -l "$env:USERPROFILE\.aeip-tools\postgres.log"
# API (new window)
$env:PYTHONUTF8 = "1"; $env:PYTHONPATH = "backend;."
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
# Frontend (another window)
cd frontend; npm run dev -- --host 127.0.0.1 --port 5173
# Refresh the warehouse (full rebuild to today's date; about 4-5 minutes at scale 1.0)
$env:PYTHONUTF8 = "1"; .\.venv\Scripts\python.exe scripts\run_pipeline.py
# Refresh only models, KPI snapshots and reports on the existing data
.\.venv\Scripts\python.exe scripts\run_pipeline.py --steps ml_refresh kpi_snapshot reports
# Clean shutdown of PostgreSQL
& "$env:USERPROFILE\.aeip-tools\pgsql\bin\pg_ctl.exe" stop -D "$env:USERPROFILE\.aeip-tools\pgdata" -m fast
```

If the dashboard says the API "cannot reach PostgreSQL", the database server is stopped: start it;
nothing needs rebuilding. Health is re-checked every 30 seconds.

**Local cluster authentication.** Since v1.1 every `pg_hba.conf` line uses `scram-sha-256`. The
`postgres` superuser has a random password, stored only in `%APPDATA%\postgresql\pgpass.conf`, so
`psql` and the backup script work without prompting. The pre-change file is kept as
`pg_hba.conf.pre-scram-20261215`. See [DATABASE_RECOVERY.md](DATABASE_RECOVERY.md).

**First administrator.** There are no default accounts:
`python scripts/manage_users.py create --email you@example.com --role admin`.

Optional Prefect orchestration:

```bash
python -m data_pipeline.orchestration.flows                          # run once as a Prefect flow
python -m data_pipeline.orchestration.flows --serve --cron "0 2 * * *"  # nightly schedule
```

## Configuration

All settings are environment variables (see `.env.example`):

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | development | `production`: secure cookies, HSTS, API docs off |
| `ADMIN_API_KEY` | (empty) | Optional `X-API-Key` service credential with admin rights (automation only) |
| `APP_DB_USER` / `APP_DB_PASSWORD` | aeip_app | The API's least-privilege runtime role (empty user = owner role, as in v1.0) |
| `SESSION_*`, `LOGIN_*`, `PASSWORD_*`, `RATE_LIMIT_*` | see `.env.example` | Sessions, lockout, password policy, rate limits ([SECURITY.md](SECURITY.md)) |
| `AI_MAX_RETRIES`, `AI_BREAKER_*`, `AI_REQUEST_DEADLINE_S` | 2 / 5 in 300 s, open 60 s / 90 | Gemini retries and circuit breaker |
| `ANALYTICS_CACHE_TTL_S` | 900 | KPI and RCA result cache (per warehouse build) |
| `TRUSTED_PROXY_HOPS` | 0 | Proxies in front of the API (Cloud Run: 1) |
| `LOG_FORMAT` / `FRONTEND_DIST_DIR` / `PUBLIC_BASE_URL` | | JSON logs; serve the built web app; base of invitation links |
| `CORS_ORIGINS` | localhost:5173, localhost:8080 | Allowed browser origins |
| `POSTGRES_*` | | Owner connection (migrations, ingestion, dbt) |
| `READONLY_DB_USER` / `READONLY_DB_PASSWORD` | aeip_readonly | Role used by the AI analyst and SQL workbench |
| `GEMINI_API_KEY` | (empty) | Enables the AI analyst; without it the analyst reports that it is not configured |
| `GEMINI_MODEL` | gemini-3.5-flash-lite | Exact API model id (verified with `models.list`) |
| `GEMINI_TIMEOUT_SECONDS` / `GEMINI_MAX_OUTPUT_TOKENS` | 45 / 2048 | Provider request limits |
| `AI_QUERY_TIMEOUT_SECONDS` / `AI_MAX_RESULT_ROWS` | 10 / 500 | Guard limits |
| `AI_DAILY_REQUEST_BUDGET` / `AI_MAX_REQUESTS_PER_MINUTE` | 400 / 10 | AEIP's own ceilings on Gemini requests (day = midnight Pacific, like Google's RPD reset) |
| `AI_CACHE_TTL_HOURS` | 24 | Answer cache lifetime; also cleared on every warehouse rebuild. 0 disables it |
| `AI_MAX_REPAIR_ATTEMPTS` | 1 | Extra request allowed when the first SQL is rejected |
| `AI_MAX_PROMPT_CHARS` | 60000 | Refuse oversized prompts before calling the provider |
| `DATA_SEED` / `DATA_SCALE` | 42 / 1.0 | Synthetic data generation |
| `DATA_END_DATE` / `DATA_HISTORY_YEARS` | (today) / 4 | Last day and length of the synthetic history; pin the date for reproducible builds |
| `USE_HOLIDAY_API` | true | Fetch holidays from Nager.Date (falls back to the seed file) |
| `RUN_PIPELINE_ON_START` | true | Docker only: build the warehouse on first start |

## Production checklist

- [ ] Set `APP_ENV=production` and unique database passwords; store secrets in the platform's
      secret manager, not in `.env`. For Google Cloud follow [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md).
- [ ] Put the web app behind TLS (a reverse proxy or load balancer); restrict `CORS_ORIGINS`.
- [ ] Create the first administrator with `scripts/manage_users.py`; invite the others from **Admin**.
- [ ] Do not publish PostgreSQL's port; remove the `ports:` mapping on `db`.
- [ ] Schedule the pipeline (Prefect serve or cron) and back up the `pgdata` volume.
- [ ] Review [AI_SECURITY.md](AI_SECURITY.md) before enabling `GEMINI_API_KEY`: questions,
      the schema and result rows are sent to the provider.
- [ ] Replace the synthetic data with real extracts before using any figure for decisions.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Health `status: unavailable`, reason `database_unreachable` | PostgreSQL is not running or not reachable. Start it; the warehouse is unaffected. |
| Health `status: degraded`, reason `warehouse_not_built` / `warehouse_empty` | The pipeline has not run or has not finished. Check `docker compose logs backend` or run `scripts/run_pipeline.py`. |
| Health `status: degraded`, reason `last_pipeline_run_failed` | The last run failed; the previous build is still served. See the run in `GET /api/v1/pipeline/runs`. |
| AI analyst returns 429 | AEIP's per-minute or daily budget, or a Gemini rate limit. The response gives `retry_at`; dashboards and the SQL workbench keep working. |
| `permission denied to create role` | The owner role lacks `CREATEROLE` on first bootstrap. Grant it once, or create `aeip_readonly` manually. |
| AI analyst says it is not configured | Set `GEMINI_API_KEY` and restart the backend. |
| Holiday API timeout | Set `USE_HOLIDAY_API=false`; the seed file is used. |
| Port 5432 in use | Compose maps the database to 5433 by default (`POSTGRES_EXPOSED_PORT`). |
