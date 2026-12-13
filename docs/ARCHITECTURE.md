# Architecture

## Overview

```
              ┌────────────────────────── Data pipeline (data_pipeline/) ──────────────────────────┐
 Synthetic    │ generate ─► ingest ─────────────────────► dbt build ─► ml_refresh ─► kpi_snapshot ─► reports │
 generator ──►│  (CSV)     clean → validate (Pandera)        staging      forecasts     ops.kpi_      PDF/CSV│
 Nager.Date ─►│            → quarantine → COPY → DQ checks    marts       churn,        snapshots            │
 holiday API  │                                               tests       anomalies                         │
              └──────────────── orchestrated by scripts/run_pipeline.py or Prefect flow ─────────────────┘
                                                    │
                                          PostgreSQL 16 warehouse
             raw.* ─► staging/intermediate (views) ─► analytics.* (star schema + marts) ─► ml.* , ops.*
                                                    │
                      owner role (aeip) ◄───────────┼──────────► read-only role (aeip_readonly)
                                │                                         │
              FastAPI (backend/app) ─ KPI engine, analytics, RCA,     AI analyst / SQL workbench:
              scenarios, reports, exports, pipeline runs              SQLGlot guard → READ ONLY txn
                                │                                         │      + timeout + row cap
                                └──────────────── /api/v1 ────────────────┘            ▲
                                                    │                              Gemini (optional)
                              React + TypeScript SPA (frontend/), nginx in Docker
                              Power BI (powerbi/) via the read-only role or CSV exports
```

## Components

| Layer | Location | Responsibility |
|---|---|---|
| Generation | `data_pipeline/generation` | Deterministic, causal simulation of a fictional retailer over about four years ending at a configurable reference date (`DATA_END_DATE`, default today). Injects 6 known business events and counted data defects. |
| Ingestion | `data_pipeline/ingestion` | Connectors for the CSV extracts and the Nager.Date public holiday API (with an offline seed fallback). Records checksums, schema hashes and schema drift. |
| Cleaning | `data_pipeline/cleaning` | Type coercion, standardisation (country codes, casing, whitespace), de-duplication, missing-value handling, with counts per dataset. |
| Validation | `data_pipeline/validation` | Pandera row rules and referential-integrity checks. Failing rows go to `ops.quarantine_records` and are never silently dropped. |
| Loading | `data_pipeline/loading` | Truncate-and-load into `raw.*` with PostgreSQL `COPY`, inside one transaction per run. |
| Quality | `data_pipeline/quality` | Post-load checks for completeness, validity, uniqueness, consistency, freshness, volume and schema, stored in `ops.data_quality_results`. |
| Transformation | `dbt/` | Staging views, intermediate models, the star schema and marts, plus 104 tests (generic and custom reconciliation). dbt test results are also written to `ops.data_quality_results`. |
| Orchestration | `data_pipeline/orchestration` | `pipeline.py` runs the steps and records them in `ops.pipeline_runs`. `flows.py` wraps the same steps as Prefect tasks with retries and a cron `serve` mode. |
| Migrations | `sql/migrations` | Alembic migrations for the `raw`, `ops` and `ml` schemas. dbt owns `analytics`. |
| Bootstrap | `data_pipeline/bootstrap.py` | Runs migrations, creates the read-only role, grants SELECT on `analytics` and `ml` only, and sets role defaults (read-only transactions, statement timeout). Idempotent. |
| KPI engine | `backend/app/analytics/kpi_engine.py` | 31 documented KPIs with current, previous-period and year-ago values. Filter-aware: a KPI that cannot honour a filter returns no value and says why. |
| SQL library | `sql/analytics/**` + `sql_library.py` | 47 parameterised analyses with metadata headers, run read-only. |
| ML | `backend/app/ml` | Forecasting (rolling-origin backtest, baselines), churn (out-of-time splits), anomalies (seasonality-adjusted robust residuals; binomial tests for return rates). `refresh.py` persists results to `ml.*`. |
| Services | `backend/app/services` | Dashboard analytics, root-cause analysis (decomposition and contributions, with signals labelled as hypotheses) and hypothetical scenario models. |
| AI analyst | `backend/app/ai` | Provider abstraction (Gemini REST), catalogue from `information_schema`, SQL guard, hardened executor, deterministic result summary, grounding check, request budget/cooldown/cache and usage accounting (`usage.py`), audit log. |
| Reporting | `backend/app/reporting` | Six report types rendered to PDF (fpdf2 and matplotlib) and CSV, stored in `data/reports` and indexed in `ops.report_runs`. |
| API | `backend/app/api`, `main.py` | FastAPI under `/api/v1`. Request IDs, GZip, CORS allowlist, safe error handlers, an admin key for pipeline triggers. |
| Frontend | `frontend/` | Vite + React 19 + TypeScript + Tailwind v4 + Recharts. 13 routes, URL-synced global filters, drill-downs, loading/error/empty states, chart/table toggles and CSV export. |
| BI | `powerbi/` | DAX measures, Power Query M, a theme and a CSV export script. |

## Database schemas

| Schema | Owner | Read-only role | Contents |
|---|---|---|---|
| `raw` | migrations | no access | Cleaned source tables with lineage columns |
| `staging`, `intermediate` | dbt | no access | Views |
| `analytics` | dbt | SELECT | Dimensions, facts, marts, seed |
| `ml` | migrations | SELECT | Model registry and outputs |
| `ops` | migrations | no access | Pipeline runs, loads, quarantine, DQ results, KPI snapshots, AI audit log, AI usage and answer cache, report runs |

See [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) and the generated [DATA_DICTIONARY.md](DATA_DICTIONARY.md).

## Request flow examples

**KPI tiles.** `GET /api/v1/kpis?start_date&end_date&regions=Europe` → `filters_dep` validates
the inputs → `kpi_engine.compute_kpis` runs parameterised SQL over `analytics.*` for the current,
previous and year-ago windows → the response carries each value, its change, its unit and a
`note` when the active filters cannot be honoured.

**AI analyst question.** `POST /api/v1/ai/ask` → the response cache is checked (key: normalised
question, dashboard filters, model, prompt version and the warehouse build) and a hit is returned with
no provider call → otherwise `usage.call_provider` reserves a slot under AEIP's per-minute and daily
budgets and any provider cooldown (one PostgreSQL advisory-locked transaction) → the catalogue and the
data range are sent to Gemini, which returns a structured `SqlPlan` (**one request**) →
`sql_guard.validate_sql` parses the AST and enforces SELECT-only, the schema and table allowlist,
function denylists and a LIMIT → `executor.execute_validated` runs it on the read-only engine inside
`SET TRANSACTION READ ONLY` with `SET LOCAL statement_timeout` and a row cap → if the guard or the
database rejects it, at most one repair request is made → the answer is **computed in Python from the
returned rows** (`summarise_result`) → the response includes the SQL, the rows, a grounding check,
caveats and the number of provider requests. Token usage reported by the provider is stored in
`ops.ai_usage`, and an audit row in `ops.ai_query_log`. An AI-written interpretation is a separate,
user-triggered request (`POST /ai/explain`) that sees only the stored result. Its numbers are checked by
`grounding_check`. A 429 from Gemini sets a cooldown (from `retryDelay` / `Retry-After`, or until
midnight Pacific for a daily quota) and is never retried in a loop. With no key, the endpoint returns
503 `ai_not_configured`. Every AI error response includes AI-free suggestions from the SQL library.
The SQL workbench (`POST /ai/sql`) uses the same guard and executor without the LLM.

**Pipeline run.** `POST /api/v1/pipeline/runs` (admin key outside development) → a background
task holds a process lock (409 if a run is already active) → `run_pipeline` records each step in
`ops.pipeline_runs` → the UI polls `GET /pipeline/runs/{id}`.

## Deployment topology (Docker Compose)

`db` (postgres:16-alpine, volume `pgdata`) → `backend` (Python 3.12-slim, non-root; the
entrypoint waits for the database, bootstraps it, builds the warehouse if empty, then starts
uvicorn) → `frontend` (nginx serving the SPA and proxying `/api/` to the backend, with security
headers). See [DEPLOYMENT.md](DEPLOYMENT.md).
