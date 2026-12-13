# Working notes for this repository

Read `docs/HANDOFF.md` and `docs/PROJECT_STATUS.md` first. They hold the current state and the
next steps.

## Layout

- `data_pipeline/`: generation, ingestion, cleaning, validation, loading, quality,
  orchestration (`pipeline.py` runner, Prefect `flows.py`), `bootstrap.py` (migrations + roles)
- `dbt/`: staging → intermediate → `analytics` star schema and marts; tests in `dbt/tests`
- `sql/migrations` (Alembic: `raw`, `ops`, `ml`); `sql/analytics` (47 analyses with metadata headers)
- `backend/app/`: `analytics` (KPI engine, SQL library), `ml`, `services` (analytics, RCA,
  scenarios), `ai` (provider, guard, executor, analyst), `reporting`, `api`
- `frontend/`: Vite + React + TS + Tailwind + Recharts; `src/pages`, `src/components`, `e2e/`
- `powerbi/`, `docker/`, `docs/`, `scripts/`

## Commands

```bash
python scripts/run_pipeline.py [--steps generate ingest dbt_build ml_refresh kpi_snapshot reports] [--if-empty] [--bootstrap-only]
PYTHONPATH=backend:. uvicorn app.main:app --app-dir backend --port 8000
pytest -m "not integration" -q          # unit
pytest -m integration -q                # needs a built warehouse (POSTGRES_DB=aeip_test recommended)
ruff check backend data_pipeline scripts sql tests
cd frontend && npx tsc -b && npm test && npx vite build && npx playwright test
python scripts/generate_docs.py         # regenerates KPI_DEFINITIONS, DATA_DICTIONARY, SQL_ANALYTICS_CATALOG
python scripts/model_report.py          # latest model metrics + recovery of injected events
powershell -File scripts/start-local.ps1   # Windows: start PostgreSQL, API, frontend (stop-local.ps1 to stop)
```

## Rules

- Business data is synthetic: keep the SYNTHETIC classification visible. Label predictions and
  scenarios as such. Never hardcode dashboard figures.
- Untrusted SQL goes only through `ai/sql_guard.validate_sql` and then `ai/executor.execute_validated`
  on the read-only engine. Any change to these needs new malicious-case tests.
- Without `GEMINI_API_KEY`, the analyst must return 503 `ai_not_configured`, never a fabricated answer.
- Every Gemini call goes through `ai/usage.call_provider` (budget, cooldown, accounting). Never call the
  model on page load, in the background or in automated tests; tests use mocked providers and clean up
  `ops.ai_usage` rows. Never print or log the key.
- Dates come from `DATA_END_DATE` / the data (`max(order_date)`); do not hardcode years in code or SQL.
- Never commit `.env`, credentials, generated data (`data/generated`, `data/reports`),
  model artifacts or `powerbi/exports/*.csv`.
- After changing KPIs, SQL analyses or tables, run `scripts/generate_docs.py`.
- Update `docs/PROJECT_STATUS.md`, `docs/TASKS.md`, `docs/HANDOFF.md` and `docs/TEST_REPORT.md`
  at each milestone.
