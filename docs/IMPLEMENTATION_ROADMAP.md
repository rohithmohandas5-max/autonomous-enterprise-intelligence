# Implementation roadmap

| Milestone | Scope | Status |
|---|---|---|
| M1 Data foundation | Synthetic generator, ingestion (CSV + holiday API), cleaning, Pandera validation, quarantine, COPY loader, DQ checks, Alembic migrations, bootstrap and read-only role | Done |
| M2 Warehouse | dbt staging, intermediate and marts; star schema with PK/FK constraints; 104 tests including reconciliation | Done |
| M3 Analytics | KPI engine (31 KPIs), SQL library (47 analyses), cohorts, RFM, customer flows | Done |
| M4 Models | Forecasting with backtest and baselines; churn with out-of-time evaluation; anomaly detection with episodes and evidence; model registry | Done |
| M5 Services and API | FastAPI with 40 endpoints: RCA, scenarios, reports (PDF/CSV), exports, pipeline runs | Done |
| M6 AI analyst | Provider abstraction (Gemini), catalogue, SQL guard, hardened executor, grounding, audit log, workbench | Done; verified with one live Gemini request |
| M7 Frontend | 13 pages, global filters, drill-downs, states, accessibility, screenshots | Done |
| M8 Quality | Pytest (unit, integration, security), Vitest, Playwright, Ruff | Done |
| M9 Operations | Prefect flow, Dockerfiles, Compose, GitHub Actions (lint, tests, pipeline, stack + E2E) | Done |
| M10 BI and docs | Power BI assets, generated reference docs, full documentation set | Done |
| M11 v1.0 hardening | Audit and backup; three-state health; reference-date timeline and rebuilt data; Gemini budget, cooldown, cache, usage and one-request flow; SQL library performance; Windows scripts | Done |

## Possible next steps (not started)

1. User authentication (OIDC) and role-based access to pages and exports.
2. Incremental ingestion keyed on `max_event_date`, and dbt incremental models for facts.
3. SKU-level demand forecasting feeding the inventory reorder suggestions.
4. Uplift modelling for retention offers (needs experiment data).
5. Multi-touch attribution once session or click data exists.
6. Alerting: push critical anomalies and DQ failures to email or chat.
7. A Power BI `.pbix` authored in Power BI Desktop from the provided assets.
