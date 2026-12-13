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
- [x] FastAPI: 40 endpoints, safe errors, admin key for pipeline triggers
- [x] React dashboard: 13 pages, filters, drill-downs, states, chart/table toggle
- [x] Tests: 80 unit, 53 integration, 19 Vitest, 18 Playwright; Ruff clean
- [x] Prefect flow, Dockerfiles, Compose, GitHub Actions
- [x] Power BI DAX, Power Query and CSV export
- [x] Documentation set, generated KPI, data and SQL references
- [x] v1.0 audit (docs/FINAL_PROJECT_AUDIT.md) and verified database backup before changes
- [x] Three-state health with reasons; UI banner by cause, polled
- [x] Synthetic timeline anchored to `DATA_END_DATE`; data rebuilt to 2026-12-14; forecasts future-dated
- [x] Gemini: verified model id, one request per question, explicit explain, budget/cooldown/cache, usage panel, one live request
- [x] SQL library: cross-sell analysis made 5× faster; statement timeouts reported as 504
- [x] Windows start/stop scripts; model evaluation script

## Open / backlog

- [ ] Author a `.pbix` in Power BI Desktop from `powerbi/`
- [ ] Authentication for dashboard users (out of scope for v1)
- [ ] Verify the Docker stack on a machine with Docker (CI covers it today)
- [ ] Optionally switch the local dev cluster from `trust` to `scram-sha-256` (needs a `postgres` password)
- [ ] See [IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md) for enhancements
