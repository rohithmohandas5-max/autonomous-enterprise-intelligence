# Contributing

## Setup

See [DEPLOYMENT.md](DEPLOYMENT.md#option-2-local-development). Use a separate test database
(`aeip_test`) for integration tests.

## Workflow

1. Branch from `main`: `feature/<topic>` or `fix/<topic>`.
2. Keep changes focused. Update the documentation affected by the change in the same branch.
3. Run the checks below locally and open a pull request. CI must be green before merging.

## Checks

```bash
ruff check backend data_pipeline scripts sql tests       # lint (rules in pyproject.toml)
pytest -m "not integration" -q                           # unit tests
POSTGRES_DB=aeip_test DATA_SCALE=0.1 python scripts/run_pipeline.py   # build the test warehouse
POSTGRES_DB=aeip_test pytest -m integration -q           # API, security and KPI integration tests
cd dbt && dbt build                                      # models + 146 tests (the pipeline also does this)
cd frontend && npx tsc -b && npm test && npx vite build  # type check, Vitest, build
cd frontend && npx playwright test                       # E2E against a running stack (E2E_BASE_URL)
```

## Conventions

- **Python:** 3.11+, type hints, Ruff-clean, and no `print` in library code (use `logging`).
  SQL must use bound parameters; identifiers come only from allowlists.
- **SQL analyses:** one file per analysis in `sql/analytics/<category>/`, with the metadata
  header (`-- id:`, `-- title:`, `-- category:`, `-- question:`, `-- techniques:`). Run
  `python scripts/generate_docs.py` to refresh the catalogue.
- **KPIs:** add a `KpiDefinition` to `KPI_REGISTRY` with formula, meaning, fields, aggregation,
  missing-data rule and limitations; add a test in `test_integration_kpis.py`; regenerate the
  documentation; add the DAX measure in `powerbi/measures.dax`.
- **dbt:** every model has a primary-key test; facts declare foreign keys through the
  constraint macros; add a reconciliation test for any new fact.
- **ML:** time-based evaluation only, always against a baseline, with metrics persisted to
  `ml.model_runs`. Document label definitions and leakage controls.
- **Frontend:** no hardcoded figures; every chart gets loading, error and empty states and a
  table alternative; colours come from `src/lib/palette.ts` and are assigned by entity.
- **AI analyst:** any change to `sql_guard.py` or `executor.py` needs new malicious-case tests.
- **Commits:** imperative, scoped messages (`feat(api): …`, `fix(dbt): …`, `docs: …`).
  Never commit `.env`, credentials, generated data or model artifacts.

## Documentation map

Session-continuity documents to update at each milestone: `docs/PROJECT_STATUS.md`,
`docs/TASKS.md`, `docs/HANDOFF.md`, `docs/TEST_REPORT.md`. Generated documents (do not edit by
hand): `KPI_DEFINITIONS.md`, `DATA_DICTIONARY.md`, `SQL_ANALYTICS_CATALOG.md`.
