# Test report

Date: 2026-12-13. Commit under test: `6c5ca09` (CI run 49041184880) and the local working tree
at the same state.

## Summary

| Suite | Where | Result |
|---|---|---|
| Ruff lint (`backend data_pipeline scripts sql tests`) | local + CI | **Pass**, 0 findings |
| Pytest unit (`-m "not integration"`) | local + CI | **69 passed** |
| Pytest integration (`-m integration`, live PostgreSQL) | local (full scale) + CI (scale 0.1) | **42 passed** |
| dbt build (`dbt build` inside the pipeline) | local + CI | 42 models, 1 seed, **104 tests: 103 pass, 1 warn, 0 fail** |
| Pipeline data-quality checks | local + CI | First load (fresh database): 52 checks, 43 pass, 9 warn, 0 fail. Re-load at full scale: 66 checks (adds 14 volume-change checks), 57 pass, 9 warn, 0 fail. Warnings reflect the injected defects (see below). |
| Frontend type check (`tsc -b`) | local + CI | **Pass** |
| Vitest (component and unit) | local + CI | **14 passed** |
| Vite production build | local + CI | **Pass** |
| Playwright E2E, local dev stack (Vite + uvicorn, Chrome) | local | **18 passed** (28 s) |
| Playwright E2E, **Docker Compose stack** (nginx + API + Postgres, Chromium) | CI | **18 passed** (17.6 s) |
| Docker images build + stack health + API smoke test | CI | **Pass**. Backend healthy after the first-start pipeline (scale 0.1, about 46 s); frontend healthy; `DROP TABLE` via `/ai/sql` through nginx → `rejected` |
| Full pipeline, scale 0.1, fresh database (`aeip_test`) | local | **Success** in 57 s (generate 5.4 s, ingest 3.8 s, dbt 18.7 s, ML 23.6 s, KPI 0.2 s, reports 2.6 s) |
| Full pipeline, **scale 1.0**, re-run on the main database | local | **Success**: generate 32.5 s, ingest 26.3 s, dbt 34.7 s, ML 78.7 s, KPI 1.1 s, reports 5.2 s (about 3 min); 899,720 rows loaded, 484 quarantined, 874 duplicates removed; 60 anomalies (6 critical) |
| Prefect flow (`python -m data_pipeline.orchestration.flows --steps kpi_snapshot`) | local | **Completed** (bootstrap re-run is idempotent) |

CI: GitHub Actions workflow `CI`, run 49041184880: all three jobs succeeded (backend 2 m 0 s,
frontend 11 s, stack + E2E 4 m 14 s).

## What the suites cover

### Pipeline (`tests/`, 8 tests)
- Generation is deterministic for a seed, and a different seed changes the data.
- All expected tables and the manifest are produced; the counted quality defects are injected.
- Cleaning quarantines the injected defects (counts checked against the manifest), primary keys
  are unique, referential integrity holds, and country-name variants are standardised.

### Backend unit (`backend/tests/`, 61 tests)
- **SQL guard (46 cases):** 36 malicious statements are rejected with the exact error code;
  oversized input is rejected; 7 safe analytical queries are accepted; the LIMIT is capped and
  unqualified names are resolved; comments are stripped. See [AI_SECURITY.md](AI_SECURITY.md).
- **Grounding (3):** numbers present in the result are grounded; invented numbers are flagged;
  small integers and k/M scaling are handled.
- **Forecasting (3):** metric calculations; backtest folds are strictly time-ordered (train end
  < test start); calendar regression beats the naive baseline on a seasonal series.
- **Churn leakage (5):** features ignore post-cutoff data; eligibility and point-in-time values;
  labels use only (T, T+90]; split cutoffs are out of time; no feature uses dates after the
  cutoff.
- **Anomalies (3):** an injected drop is detected but ordinary weekly seasonality is not;
  weekly aggregation keeps complete weeks only; episodes merge and severity levels map correctly.

### Backend integration (`backend/tests/test_integration_*.py`, 42 tests)
- **API (`test_integration_api.py`):** all GET endpoints return 200; health reports a ready
  warehouse; the dataset is labelled synthetic; the KPI registry has at least 20 fully
  documented KPIs; invalid inputs return 422; a SQL library query runs; `/ai/ask` without a key
  returns 503 with configuration guidance; RCA and scenarios (HYPOTHETICAL label); report
  generation and download; the pipeline trigger requires the admin key outside development.
- **Security (`test_integration_security.py`):** the read-only role cannot write and cannot
  read `raw` or `ops`; the executor's timeout and read-only transaction hold even when the guard
  is bypassed; workbench rejections are returned and logged; the analyst (scripted provider)
  repairs after a guard rejection and grounds its answer, flags invented numbers, and reports
  unanswerable questions and repeated failures honestly.
- **KPIs (`test_integration_kpis.py`):** net sales matches independent SQL; region filters
  partition net sales exactly; unsupported filters return no value with a note; rates stay
  within [0, 1].

### Frontend
- **Vitest (14):** money, percentage and missing-value formatting; numeric parsing; colour
  assigned by entity (not rank) and folding into "Other"; query-string building; KPI tile value,
  change, YoY, lower-is-better colouring and notes; table sorting with nulls last; empty state;
  badges always carry an icon and label; error state shows the API message and retries; analyst
  "not configured" state (no fake answers); workbench rejections shown.
- **Playwright (18):** each of the 13 pages renders without errors; synthetic labelling is
  visible; clicking a region bar drills down and filters KPIs; the SQL workbench runs safe SQL
  and rejects unsafe SQL; RCA explains the injected Europe decline; scenarios show the
  HYPOTHETICAL label.

## Model evaluation (full scale, latest refresh)

See [ANALYTICS_METHODOLOGY.md](ANALYTICS_METHODOLOGY.md) for the method.

- **Forecast (company):** calendar regression has MAPE 0.119 (80% coverage 0.80, 95% coverage
  0.94), vs Holt-Winters 0.159, seasonal-naive-364 0.168 and seasonal-naive-7 0.174.
- **Churn (out-of-time test, n = 12,873):** gradient boosting has ROC-AUC 0.836, PR-AUC 0.840
  and Brier 0.166, vs logistic regression 0.834 and the recency rule 0.726.
- **Anomalies:** 60 detected (6 critical). All four injected events that are visible in the
  series are recovered; the two that are not are explained in the methodology.

## Known warnings (expected)

- `dbt.assert_payments_cover_orders` (severity warn): orders whose payments were quarantined
  with invalid parent orders. This is the intended downstream signal of the injected defects.
- Pipeline DQ warnings: duplicate orders removed (0.4%); quarantined rows in orders, order lines,
  payments, returns and holidays (each < 1%, under the fail threshold); payment/order total
  mismatches (0.07%); orders without lines (0.02%). All trace to injected defects.

## Not tested

- **Live Gemini API calls.** No API key was available. The provider's request and response
  handling is covered only through the scripted provider and interface contract.
- Cloud deployment: none was performed.
- Docker was not available on the development machine. The Docker images and stack are
  verified only in CI (above).
- Load and performance testing beyond the timings above.
