# Autonomous Enterprise Intelligence Platform

> **2026-12-15 update** ? The hosting/free-tier branch is under validation. See [current verification](docs/V1_1_VERIFICATION.md) and [the free hosting procedure](docs/FREE_HOSTING.md). Earlier cloud plans and test counts below are historical. No paid provisioning or release is approved.

An end-to-end analytics and decision-intelligence platform for a multinational omnichannel
retailer. It answers **what happened, why it happened, what will happen and what if**, and
every number traces back to a governed warehouse.

> **Data notice:** all business data in this repository is **synthetic**, generated
> deterministically by `data_pipeline/generation`. Public-holiday calendars are real
> (Nager.Date). No figure describes a real company. See [docs/DATA_SOURCES.md](docs/DATA_SOURCES.md).
> The history covers about four years ending at a reference date (`DATA_END_DATE`, by default the day
> the pipeline runs). The current build covers 2023-01-01 → 2026-12-14, with forecasts to 2027-03-14.

![Executive overview](docs/screenshots/overview.png)

## What it does

| Capability | Highlights |
|---|---|
| **Data pipeline** | Ingestion from CSV extracts and a public-holiday API → cleaning → Pandera validation → quarantine (never silent drops) → PostgreSQL `COPY` → 52 data-quality checks (66 once a previous load exists, adding volume-change checks). Lineage and schema-drift tracking per load. |
| **Warehouse** | dbt star schema (7 facts, 9 dimensions, 9 marts) with real PK/FK constraints and 104 tests, including cross-layer reconciliation. |
| **KPI engine** | 31 documented KPIs with previous-period and year-over-year comparison. Filter-aware: a KPI never silently ignores a filter. |
| **SQL analytics** | 47 documented analyses (cohorts, RFM, retention, Pareto, basket, funnel, inventory, geography, …), run read-only and exportable. |
| **Forecasting** | Four candidates, two of them seasonal-naive baselines, evaluated with a rolling-origin backtest. The selected model has MAPE 0.109 vs 0.152 for the best baseline, with 80%/95% interval coverage of 0.82/0.97. The 90-day forecast starts the day after the latest data. |
| **Churn** | Explicit 90-day inactivity label, point-in-time features, out-of-time test. ROC-AUC 0.836 vs 0.725 for a recency baseline; leakage is tested. |
| **Anomalies** | Seasonality-adjusted robust residuals merged into episodes, plus binomial tests for return rates. Each anomaly carries evidence and hypotheses. All four injected events that are visible in the data are recovered. |
| **Root-cause analysis** | Volume × AOV decomposition, contributions across 7 dimensions, and supporting signals labelled as hypotheses. |
| **Scenarios** | Pricing elasticity, marketing response curves, demand stress and retention, all labelled **HYPOTHETICAL** with assumptions. |
| **AI analyst** | Gemini (`gemini-3.5-flash-lite`) behind a provider interface. **One request per question**: the model writes SQL, and the answer is computed from the rows by the application. An AI explanation is an explicit, optional second request. SQLGlot AST guard, a read-only role and transaction, a timeout and a row cap. AEIP-side request budget (10/min, 400/day), 429 cooldowns, an answer cache per warehouse build, and a usage panel with provider-reported tokens. Without a key it says it is not configured; it never fabricates. |
| **Reports** | Six report types as PDF and CSV, plus CSV export for every dataset and SQL analysis. |
| **Dashboard** | React + TypeScript, 13 pages, URL-synced filters, drill-downs, loading/error/empty states, chart/table toggle, colour-blind-safe palette. |
| **BI** | Power BI DAX measures, Power Query M and a CSV export script. |
| **Security (v1.1)** | Sign-in with Argon2id, server-side sessions, CSRF tokens, viewer/analyst/admin roles, lockout and rate limits, security headers, an audit log and admin-issued invitation links. No default accounts. PostgreSQL SCRAM and a least-privilege runtime role. See [docs/SECURITY.md](docs/SECURITY.md). |
| **Reliability (v1.1)** | Gemini calls with bounded jittered retries, Retry-After, a deadline, a circuit breaker and request de-duplication. Readiness probe; structured JSON logs; KPI and root-cause results cached per warehouse build. Load-tested at 100 users with 0 errors ([report](docs/LOAD_TEST_REPORT.md)). |
| **Engineering** | FastAPI (three-state health plus readiness), Prefect flow, Docker Compose, GitHub Actions (lint, unit, pipeline, integration, Power BI validation, dependency audits, frontend, stack + E2E). Cloud Run deployment prepared ([guide](docs/DEPLOYMENT_GUIDE.md)). |

## Screenshots

| | |
|---|---|
| ![Sales](docs/screenshots/sales.png) Sales with drill-down | ![Customers](docs/screenshots/customers.png) Cohorts and customer flows |
| ![Forecasts](docs/screenshots/forecasts.png) Forecast vs backtest and baselines | ![Churn](docs/screenshots/churn.png) Churn risk and model comparison |
| ![Anomalies](docs/screenshots/anomalies.png) Anomalies with evidence | ![Operations](docs/screenshots/operations.png) Delivery and inventory |
| ![Data quality](docs/screenshots/data-quality.png) Data-quality monitoring | ![AI analyst](docs/screenshots/analyst.png) AI analyst and SQL workbench |

## Quick start (Docker)

```bash
cp .env.example .env      # set POSTGRES_PASSWORD, READONLY_DB_PASSWORD, APP_DB_PASSWORD; GEMINI_API_KEY is optional
docker compose up -d --build
docker compose exec backend python scripts/manage_users.py create --email you@example.com --role admin
```

There are no default accounts: the last command creates the first administrator, with the password
typed twice and hidden. Admins invite other users from the **Admin** page. Open http://localhost:8080. The API is at http://localhost:8000/docs. The first start builds
the warehouse, which takes about 3 minutes at full scale; set `DATA_SCALE=0.1` in `.env` for
a 1-minute demo. For local development without Docker, see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
On Windows, `scripts\start-local.ps1` and `scripts\stop-local.ps1` start and stop PostgreSQL, the API
and the frontend.

## Architecture

```
generator / holiday API → ingest (clean · validate · quarantine · COPY · DQ) → raw
   → dbt (staging → intermediate → analytics star schema + marts, 104 tests)
   → ML refresh (forecasts · churn · anomalies → ml.*) → KPI snapshots → reports
                     ↓                                         ↓
   FastAPI /api/v1 (KPIs, analytics, RCA, scenarios, AI analyst*, exports)   Power BI
                     ↓                         * read-only role + AST guard
   React dashboard (13 pages)
```

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Repository layout

```
data_pipeline/   generation, ingestion, cleaning, validation, loading, quality, orchestration
dbt/             models (staging, intermediate, marts), tests, macros, seeds
sql/             migrations (Alembic) and analytics library (47 .sql files)
backend/app/     analytics, ml, services, ai, reporting, api
frontend/        React app, unit tests, Playwright e2e
powerbi/         DAX, Power Query M, theme, export instructions
docker/          Dockerfiles, nginx config, entrypoint
scripts/         pipeline CLI, doc generator, Power BI export
docs/            documentation (below)
```

## Documentation

| Document | Contents |
|---|---|
| [PROJECT_SPEC](docs/PROJECT_SPEC.md) | Users, requirements and where each is met |
| [ARCHITECTURE](docs/ARCHITECTURE.md) | Components, data flow, request flows |
| [DATABASE_SCHEMA](docs/DATABASE_SCHEMA.md) | Schemas, star schema, constraints |
| [DATA_DICTIONARY](docs/DATA_DICTIONARY.md) | Every table and column (generated) |
| [DATA_SOURCES](docs/DATA_SOURCES.md) | Synthetic design, injected events, public datasets considered |
| [KPI_DEFINITIONS](docs/KPI_DEFINITIONS.md) | 31 KPIs (generated) |
| [SQL_ANALYTICS_CATALOG](docs/SQL_ANALYTICS_CATALOG.md) | 47 analyses (generated) |
| [ANALYTICS_METHODOLOGY](docs/ANALYTICS_METHODOLOGY.md) | Forecasting, churn, anomalies, RCA, scenarios, with results |
| [AI_SECURITY](docs/AI_SECURITY.md) | Threat model and defence in depth for the AI analyst |
| [TECHNICAL_DECISIONS](docs/TECHNICAL_DECISIONS.md) | Decision records |
| [TEST_REPORT](docs/TEST_REPORT.md) | Test inventory and latest results |
| [DEPLOYMENT](docs/DEPLOYMENT.md) | Docker, local setup, configuration |
| [SECURITY](docs/SECURITY.md) · [DATABASE_RECOVERY](docs/DATABASE_RECOVERY.md) | Authentication, roles, secrets; database roles, backups and restore |
| [DEPLOYMENT_GUIDE](docs/DEPLOYMENT_GUIDE.md) · [COST_ESTIMATE](docs/COST_ESTIMATE.md) · [OPERATIONS_RUNBOOK](docs/OPERATIONS_RUNBOOK.md) | Google Cloud Run deployment (prepared), costs in INR, operations |
| [PRODUCTION_READINESS_REPORT](docs/PRODUCTION_READINESS_REPORT.md) · [LOAD_TEST_REPORT](docs/LOAD_TEST_REPORT.md) | Readiness checklist, performance |
| [DOCKER_SETUP](docs/DOCKER_SETUP.md) · [POWER_BI_GUIDE](docs/POWER_BI_GUIDE.md) | Verified Docker Desktop install; building the Power BI report |
| [CONTRIBUTING](docs/CONTRIBUTING.md) | Workflow and conventions |
| [PROJECT_STATUS](docs/PROJECT_STATUS.md) · [TASKS](docs/TASKS.md) · [IMPLEMENTATION_ROADMAP](docs/IMPLEMENTATION_ROADMAP.md) · [HANDOFF](docs/HANDOFF.md) · [WORK_LOG](docs/WORK_LOG.md) | Status and continuity |
| [docs/FINAL_PROJECT_AUDIT.md](docs/FINAL_PROJECT_AUDIT.md) | Audit findings and remediation for the v1.0 release |
| [powerbi/README](powerbi/README.md) | Rebuilding the dashboards in Power BI |

## Limitations

- The data is synthetic. Model metrics are optimistic compared with real data.
- No multi-factor authentication and no e-mail delivery: admins pass on one-time invitation links.
- The Gemini integration was verified with one controlled live request (see
  [docs/TEST_REPORT.md](docs/TEST_REPORT.md)); automated tests use mocked providers. The usage figures
  are AEIP's own accounting, not Google's remaining quota.
- Docker was not available on the development machine; the Compose stack is verified in CI only.
- The Cloud Run deployment is prepared and tested locally, but not deployed. There is no `.pbix`:
  the Power BI assets are validated, and the report must be built in Power BI Desktop.

## Licence

MIT. See [LICENSE](LICENSE).
