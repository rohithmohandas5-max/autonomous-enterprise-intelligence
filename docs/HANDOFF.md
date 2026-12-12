# Handoff

Everything needed to pick up this project.

## State

- Version 1.0.0 on `main`. All planned v1 scope is implemented. CI is green: lint, unit tests,
  full pipeline, integration tests, frontend, and the Docker stack with E2E tests.
- Status per area: [PROJECT_STATUS.md](PROJECT_STATUS.md). Results:
  [TEST_REPORT.md](TEST_REPORT.md). Backlog: [TASKS.md](TASKS.md).

## Run it

- **Docker:** `cp .env.example .env` (set the two passwords), then `docker compose up -d --build`,
  then open http://localhost:8080.
- **Local:** see [DEPLOYMENT.md](DEPLOYMENT.md#option-2-local-development). Use
  `python scripts/run_pipeline.py` to bootstrap and build everything.

## Where things live

| You want to… | Go to |
|---|---|
| Change the data or add an event | `data_pipeline/generation/synthetic.py` (`SCENARIO_EVENTS`) |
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

## Next steps (suggested)

1. Configure `GEMINI_API_KEY` in a safe environment, run a few `/ai/ask` questions, and add the
   results to TEST_REPORT.
2. Put the app behind an authenticating reverse proxy before any shared deployment.
3. Items in [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md) "Possible next steps".
