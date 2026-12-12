# Tasks

## Done

- [x] Deterministic synthetic data generator with injected events and counted defects
- [x] Holiday API connector with offline fallback
- [x] Cleaning, Pandera validation, referential checks, quarantine, COPY loading, lineage
- [x] Post-load data-quality checks (52, or 66 once a previous load exists) and dbt tests (104) stored in `ops.data_quality_results`
- [x] dbt star schema and 9 marts with real PK/FK constraints
- [x] KPI engine: 31 KPIs with previous-period and year-over-year comparisons, filter-aware
- [x] SQL library: 47 analyses with metadata, read-only execution, CSV export
- [x] Forecasting (4 candidates, rolling-origin backtest, per-region selection)
- [x] Churn model (label definition, out-of-time splits, leakage test, baseline)
- [x] Anomaly detection (seasonality-adjusted, episodes, binomial return-rate tests, evidence)
- [x] Root-cause analysis and hypothetical scenarios (pricing, marketing, demand, retention)
- [x] AI analyst: provider, guard, executor, grounding, audit, workbench; no fake answers without a key
- [x] Reports: 6 types × PDF/CSV; scheduled generation in the pipeline
- [x] FastAPI: 38 endpoints, safe errors, admin key for pipeline triggers
- [x] React dashboard: 13 pages, filters, drill-downs, states, chart/table toggle
- [x] Tests: 69 unit, 42 integration, 14 Vitest, 18 Playwright; Ruff clean
- [x] Prefect flow, Dockerfiles, Compose, GitHub Actions
- [x] Power BI DAX, Power Query and CSV export
- [x] Documentation set, generated KPI, data and SQL references

## Open / backlog

- [ ] Exercise the Gemini integration with a real key and record the result in TEST_REPORT
- [ ] Author a `.pbix` in Power BI Desktop from `powerbi/`
- [ ] Authentication for dashboard users (out of scope for v1)
- [ ] See [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md) for enhancements
