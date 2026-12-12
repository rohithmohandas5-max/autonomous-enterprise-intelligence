# Project specification

## Purpose

The Autonomous Enterprise Intelligence Platform (AEIP) is an end-to-end analytics and
decision-intelligence system for a multinational omnichannel retailer. It covers ingestion,
a governed warehouse, a KPI engine, predictive models, explainable diagnostics, a guarded AI
analyst and reporting. It answers four questions: *what happened, why, what will happen, and
what if*. Every number traces back to warehouse data.

The bundled data is **synthetic** (see [DATA_SOURCES.md](DATA_SOURCES.md)).

## Users

| Persona | Needs | Primary surfaces |
|---|---|---|
| Executive | Headline KPIs, trends, risks | Overview, reports (PDF) |
| Commercial / sales analyst | Sales by region, category, channel; drill-downs | Sales, Products, Insights (RCA) |
| Marketing manager | Spend, CAC, campaign ROMI, channel response | Marketing, scenarios |
| CRM / retention lead | Cohorts, churn risk, at-risk revenue | Customers, Churn |
| Operations / supply | Delivery performance, stock-outs, inventory cover | Operations, Anomalies |
| Data team | Pipeline health, data quality, SQL access | Data Quality, AI analyst & SQL, API, Power BI |

## Functional requirements and where they are met

| # | Requirement | Implementation |
|---|---|---|
| F1 | Reproducible multi-domain dataset | `data_pipeline/generation` (seeded, causal, injected events) |
| F2 | Ingestion with cleaning, validation, quarantine and lineage | `data_pipeline/{ingestion,cleaning,validation,loading}`; `ops.dataset_loads`, `ops.quarantine_records` |
| F3 | Data-quality monitoring and dashboard | `data_pipeline/quality`, dbt tests → `ops.data_quality_results`; Data Quality page |
| F4 | Star schema with tests | `dbt/` (146 tests, real PK/FK constraints) |
| F5 | Orchestration | `scripts/run_pipeline.py`; Prefect flow `data_pipeline/orchestration/flows.py` |
| F6 | More than 20 documented KPIs | 31 KPIs (`kpi_engine.py`, [KPI_DEFINITIONS.md](KPI_DEFINITIONS.md)) |
| F7 | More than 40 SQL analyses | 47 (`sql/analytics`, [SQL_ANALYTICS_CATALOG.md](SQL_ANALYTICS_CATALOG.md)) |
| F8 | Forecasting vs baselines, time-based evaluation | `ml/forecasting.py` (rolling-origin backtest) |
| F9 | Churn with clear label and no leakage | `ml/churn.py` (out-of-time splits, leakage test) |
| F10 | Seasonality-aware anomaly detection | `ml/anomaly.py` |
| F11 | Root-cause analysis | `services/rca_service.py`, Insights page |
| F12 | Scenario modelling, labelled hypothetical | `services/scenario_service.py`, Insights page |
| F13 | AI analyst: Gemini, guarded SQL, evidence, no fake answers | `backend/app/ai`, Analyst page, [AI_SECURITY.md](AI_SECURITY.md) |
| F14 | REST API | FastAPI `/api/v1` (38 endpoints; OpenAPI at `/docs`) |
| F15 | Dashboard: 10+ pages, filters, drill-downs, states | `frontend/` (13 pages) |
| F16 | Reports and exports (CSV, PDF) | `reporting/service.py`; `/export/*.csv` |
| F17 | Power BI assets | `powerbi/` |
| F18 | Containerised deployment and CI | `docker-compose.yml`, `docker/`, `.github/workflows/ci.yml` |

## Non-functional requirements

- **Correctness:** reconciliation tests between layers; KPIs are tested against independent SQL.
- **Security:** read-only role, AST validation, timeouts, row caps, no secrets in the client,
  admin key for pipeline triggers.
- **Honesty:** the synthetic classification is shown everywhere; predictions and scenarios are
  labelled; there are no hardcoded dashboard figures; AI answers carry evidence and a grounding
  status.
- **Performance:** full pipeline at scale 1.0 in about 4–5 minutes on a laptop; dashboard
  endpoints typically under 1 s.
- **Reproducibility:** seeded data and pinned dependencies; the whole stack runs with one command.
- **Accessibility:** a validated colour-blind-safe palette, icon and label with every status
  colour, a table view for charts, and keyboard-reachable controls.

## Out of scope

Authentication and per-user authorisation for dashboard users, multi-tenant data, real-time
streaming, multi-currency FX, and multi-touch attribution.
