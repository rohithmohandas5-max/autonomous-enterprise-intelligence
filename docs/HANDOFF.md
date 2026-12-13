# Handoff

Everything needed to pick up this project.

## State

- Version 1.0.0 on `main`. CI run 49179224316 (code commit `ac6ae19`) is green on all 3 jobs. All v1 scope is implemented and verified locally (see
  [TEST_REPORT.md](TEST_REPORT.md)). Audit and remediation: [FINAL_PROJECT_AUDIT.md](FINAL_PROJECT_AUDIT.md).
- Warehouse `aeip` rebuilt on 2026-12-14 (history 2023-01-01 → 2026-12-14, forecast to 2027-03-14).
  A verified pre-change backup is in `D:\AEIP_Backups` (see `BACKUP_MANIFEST.txt` there).
- Gemini `gemini-3.5-flash-lite` verified with one live request; AEIP budget 10/min, 400/day.
- Status per area: [PROJECT_STATUS.md](PROJECT_STATUS.md). Backlog: [TASKS.md](TASKS.md).

## Run it

- **Windows, daily use:** `powershell -ExecutionPolicy Bypass -File scripts\start-local.ps1`, then open
  http://127.0.0.1:5173 (API docs at http://127.0.0.1:8000/docs). Stop with `scripts\stop-local.ps1`.
  Exact manual commands: [DEPLOYMENT.md](DEPLOYMENT.md#windows-powershell-daily-start-and-stop).
- **Docker:** `cp .env.example .env` (set the two passwords), then `docker compose up -d --build`,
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

## Next steps (suggested)

1. Put the app behind an authenticating reverse proxy before any shared deployment.
2. Verify the Docker stack on a machine with Docker (CI already does).
3. Items in [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md) "Possible next steps".
