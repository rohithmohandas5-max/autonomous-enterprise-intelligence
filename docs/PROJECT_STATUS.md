# Project status

**Last updated:** 2026-12-13 · **Version:** 1.0.0 · **Overall:** feature-complete for v1;
all test suites pass locally and in CI.

| Area | Status | Evidence |
|---|---|---|
| Synthetic data and ingestion | ✅ Complete | `tests/` (8 pass); latest full run loaded 14 datasets, quarantine counts match the injected defects |
| Warehouse (dbt) | ✅ Complete | 104 tests: 103 pass, 1 expected warn |
| Data quality monitoring | ✅ Complete | 52 pipeline checks on a first load, 66 on later loads (volume-change checks), plus dbt results, on the Data Quality page |
| KPI engine (31) and SQL library (47) | ✅ Complete | KPI integration tests; generated catalogues |
| Forecasting | ✅ Complete | MAPE 0.119 vs best baseline 0.168 |
| Churn | ✅ Complete | ROC-AUC 0.836 vs baseline 0.726; leakage tests |
| Anomaly detection | ✅ Complete | 4 of the 4 detectable injected events recovered |
| RCA and scenarios | ✅ Complete | Integration and E2E tests |
| AI analyst | ✅ Complete, ⚠️ not exercised against the live Gemini API (no key) | 46 guard tests + 8 security integration tests |
| Reports and exports | ✅ Complete | 6 types × PDF/CSV generated and reviewed |
| API (38 endpoints) | ✅ Complete | API integration tests |
| Frontend (13 pages) | ✅ Complete | Vitest 14, Playwright 18, screenshots in `docs/screenshots` |
| Orchestration (CLI + Prefect) | ✅ Complete | Prefect flow run completed locally |
| Docker / Compose | ✅ Verified in CI | Stack job builds, starts, smoke-tests and runs E2E. Docker was not available locally. |
| CI (GitHub Actions) | ✅ Green | Run 49041184880 |
| Power BI | ✅ Assets complete | DAX column references validated against exports; no `.pbix` (requires Power BI Desktop) |
| Documentation | ✅ Complete | `docs/` |

## Known limitations

See README "Limitations" and TEST_REPORT "Not tested". In short: the data is synthetic,
there is no user authentication, live Gemini calls have not been exercised, and nothing is
deployed to the cloud.
