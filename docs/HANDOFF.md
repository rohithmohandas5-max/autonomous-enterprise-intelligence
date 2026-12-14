# Handoff

Everything needed to pick up this project.

## State

- **v1.1 hardening** on branch `hardening/v1.1` (v1.0.0 = `1b9451e` on `main`). Status per task:
  [PROJECT_STATUS.md](PROJECT_STATUS.md); readiness: [PRODUCTION_READINESS_REPORT.md](PRODUCTION_READINESS_REPORT.md);
  chronological log: [WORK_LOG.md](WORK_LOG.md).
- **Sign-in is required.** The main database `aeip` has **no accounts**. Create the first administrator:
  `python scripts/manage_users.py create --email you@example.com --role admin` (password typed hidden).
- **PostgreSQL uses SCRAM.** The `postgres` superuser has a random password stored only in
  `%APPDATA%\postgresql\pgpass.conf` (ACL: your Windows user). `.env` holds `APP_DB_USER/APP_DB_PASSWORD`
  for the API's runtime role `aeip_app`. The original `pg_hba.conf` is kept as `pg_hba.conf.pre-scram-20261215`.
- Warehouse `aeip`: history 2023-01-01 → 2026-12-14, migration head `0004`. Verified backups (with restore drill)
  in `D:\AEIP_Backups`.
- **Blocked on the owner:**
  - Docker install: [DOCKER_SETUP.md](DOCKER_SETUP.md)
  - `.pbix`: [POWER_BI_GUIDE.md](POWER_BI_GUIDE.md)
  - Cloud approval and sign-in: [COST_ESTIMATE.md](COST_ESTIMATE.md), [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md)

## Run it

- **Windows, daily use:** `powershell -ExecutionPolicy Bypass -File scripts\start-local.ps1`, then open
  http://127.0.0.1:5173 (API docs at http://127.0.0.1:8000/docs). Stop with `scripts\stop-local.ps1`.
  Exact manual commands: [DEPLOYMENT.md](DEPLOYMENT.md#windows-powershell-daily-start-and-stop).
- **Docker:** `cp .env.example .env` (set the two passwords), then `docker compose up -d --build`,
  then `docker compose exec backend python scripts/manage_users.py create --email … --role admin`,
  then open http://localhost:8080.
- **Refresh data to today:** `python scripts/run_pipeline.py` (about 6 minutes at scale 1.0). Pin
  `DATA_END_DATE` in `.env` for a fixed timeline.
- **Model figures:** `python scripts/model_report.py`.

## Where things live

| You want to… | Go to |
|---|---|
| Change the data or add an event | `data_pipeline/generation/synthetic.py` (`SCENARIO_EVENT_TEMPLATES`, placed by `GeneratorConfig.event_year`) |
| Change AI limits, cache or usage accounting | `backend/app/ai/usage.py`; settings `AI_*` in `.env` |
| Add a source dataset | `data_pipeline/specs.py`, `validation/schemas.py`, a migration in `sql/migrations`, a staging model in dbt |
| Add a KPI | `backend/app/analytics/kpi_engine.py` → test → `scripts/generate_docs.py` → `powerbi/measures.dax` |
| Add a SQL analysis | `sql/analytics/<category>/NN_name.sql` with a metadata header |
| Tune models | `backend/app/ml/*.py`; persisted by `refresh.py`; refresh with `--steps ml_refresh` |
| Change AI analyst prompts or provider | `backend/app/ai/analyst.py`, `provider.py` (implement `LLMProvider` for another vendor) |
| Change SQL safety rules | `backend/app/ai/sql_guard.py` plus tests in `backend/tests/test_sql_guard.py` |
| Add a page | `frontend/src/pages`, route in `App.tsx`, nav in `components/Layout.tsx`, Playwright smoke path |

## Gotchas

- At first bootstrap the owner role needs `CREATEROLE`, to create `aeip_readonly`. Later runs only
  refresh its password and verify its attributes. PostgreSQL 16 forbids a non-superuser from
  even mentioning `SUPERUSER`/`CREATEDB` in `ALTER ROLE`.
- dbt rebuilds tables with `DROP … CASCADE`, so PK/FK constraints are re-created by post-hooks
  (`dbt/macros/constraints.sql`). Declare FK parents with `-- depends_on:` comments.
- The two pytest folders are not packages; pytest uses `--import-mode=importlib` (pyproject).
- On Windows, export `PYTHONUTF8=1`. Playwright can use installed Chrome with `PW_CHANNEL=chrome`.
- `data/generated` holds whatever scale was generated last. Integration tests and docs assume
  the warehouse was built by the pipeline, not partially.
- The model refresh tags candidates with `params.refresh_id`. The API reads only the latest
  batch, so failed partial refreshes never mix with good ones.

- The AI budget counts rows in `ops.ai_usage`. Tests that touch it must delete their own rows (see the
  `isolation` fixture), or they consume the real daily budget or leave a cooldown behind.
- `/health` always returns HTTP 200 (it is the container liveness probe); read `status` and `reasons`.
- Run integration tests against `POSTGRES_DB=aeip_test` (build it first with the same command plus that
  variable) so the main database's logs stay clean.

- Every data route needs a session (or `X-API-Key` for automation). Tests use the session fixtures in
  `backend/tests/conftest.py` (`client` = admin, `role_client`, `login_as`); test accounts live under
  `@aeip-tests.invalid` and are removed afterwards.
- KPI and RCA responses are cached in-process per warehouse build (`ANALYTICS_CACHE_TTL_S`). A pipeline run
  makes earlier entries unreachable.
- Behind a proxy set `TRUSTED_PROXY_HOPS` to the exact number of proxies (Cloud Run: 1), never more.

## Next steps

1. Owner actions above, then [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) step by step.
2. After the first deploy, record cloud verification in PROJECT_STATUS.md and tag a release if all checks pass.
3. Backlog in [TASKS.md](TASKS.md).
