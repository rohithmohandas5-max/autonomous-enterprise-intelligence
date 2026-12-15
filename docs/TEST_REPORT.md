# Test report

> **2026-12-15 update** ? The hosting/free-tier branch is under validation. See [current verification](V1_1_VERIFICATION.md) and [the free hosting procedure](FREE_HOSTING.md). Earlier cloud plans and test counts below are historical. No paid provisioning or release is approved.

Updated 2026-12-15 (v1.1). Local results are for the working tree committed on `hardening/v1.1`. The latest CI run is
recorded in [PROJECT_STATUS.md](PROJECT_STATUS.md). Business data is synthetic (history 2023-01-01 →
2026-12-14).

## v1.1 results (2026-12-15, branch `hardening/v1.1`)

| Suite | Where | Result |
|---|---|---|
| Ruff (`backend data_pipeline scripts sql tests loadtest`) | local | **Pass**, 0 findings |
| Pytest unit | local | **108 passed** (was 80) |
| Pytest integration (`POSTGRES_DB=aeip_test`, full scale) | local | **113 passed** (was 53). Includes auth/RBAC/CSRF/lockout, DB-role denial and SCRAM, AI retry/breaker/single-flight with mocked providers |
| Vitest | local | **26 passed** |
| `tsc -b`, Vite production build | local | **Pass** |
| Playwright E2E (Vite + API, Chrome, main database, temporary admin removed afterwards) | local | **22 passed** |
| CI run 49373414950 on `f9d6688` | GitHub Actions | **All 3 jobs green**: backend + pipeline + integration, frontend, Docker stack + E2E |
| Power BI asset validation | local | **Pass**: 17 queries, 223 columns, 41 measures. Negative test: 9 planted faults detected |
| RCA single-scan equivalence | local, `aeip_test` | **Identical** to the previous implementation in 10 filter × comparison cases |
| Restore drill (`backup_database.py --verify-restore`) | local | **58/58 tables identical**, net sales equal; disposable DB dropped |
| Load tests (Locust, mocked Gemini) | local | 20/50/100 users, **0 errors**; 100 users p95 210 ms. 30% provider failure run: dashboards unaffected. See [LOAD_TEST_REPORT.md](LOAD_TEST_REPORT.md) |
| Abuse run (default limits) | local | 400-request burst: 299 × 200, 101 × 429 with Retry-After; sign-in brute force refused; health 200 |
| Production-config run (no owner password, runtime role, SPA, proxy hops) | local | Readiness 200; secure cookies; HSTS/CSP; docs hidden; pipeline 503 `pipeline_disabled`; forged XFF ignored |
| `reconcile_databases.py` | local | Passes on identical DBs; fails with the differing tables listed; refuses passwords in arguments |
| pip-audit (installed environment) and npm audit | local | **No known vulnerabilities** |
| Secret scan: tracked files and full Git history | local | **None found** |
| Gemini | none | **No real Gemini calls were made in v1.1 testing.** All reliability tests use mocked providers or the local mock server |

Not run, because they need the owner: the Docker image build on this machine (CI builds the Compose
images), anything on Google Cloud, and the Power BI Desktop report.

## v1.0 results (2026-12-14)


| Suite | Where | Result |
|---|---|---|
| Ruff lint (`backend data_pipeline scripts sql tests`) | local | **Pass**, 0 findings |
| Pytest unit (`-m "not integration"`) | local | **80 passed** (1 third-party deprecation warning from `starlette.testclient`) |
| Pytest integration (`-m integration`, live PostgreSQL, `aeip_test` at full scale) | local | **53 passed** |
| dbt build (inside the pipeline) | local, both databases | 42 models, 1 seed, **104 tests: 103 pass, 1 warn (expected), 0 fail** |
| Pipeline data-quality checks (main database, full scale, re-load) | local | 66 checks: **57 pass, 9 warn, 0 fail**. The warnings trace to the injected defects (see below). |
| SQL library: all 47 analyses run through the API as the read-only role | local, main database | **47/47 return rows**. The slowest takes 2.6 s (after a fix; it was 13.8 s and hit the 10 s timeout). |
| Frontend type check (`tsc -b`) | local | **Pass** |
| Vitest (component and unit) | local | **19 passed** |
| Vite production build | local | **Pass** |
| Playwright E2E, local dev stack (Vite + uvicorn, Chrome), main database | local | **18 passed** (1.8 min) |
| Full pipeline, scale 1.0, **fresh timeline**, on `aeip_test` (validation run) | local | **Success**: generate 63.8 s, ingest 64.2 s, dbt 97.3 s, ML 210.6 s, KPI 2.4 s, reports 11.3 s |
| Full pipeline, scale 1.0, on the main database `aeip` | local | **Success**: generate 59.9 s, ingest 52.9 s, dbt 79.2 s, ML 161.2 s, KPI 2.6 s, reports 11.4 s. 886,282 rows loaded, 453 quarantined, 862 duplicates removed. Results identical to the validation run (deterministic). |
| Live API smoke (health, 31 KPIs, forecasts, churn, anomalies, DQ, reports, dataset, AI status/usage) | local | **Pass**. Health `ok`; default period 2026-09-16 → 2026-12-14; forecast 2026-12-15 → 2027-03-14 |
| **Live Gemini request** (one controlled call) | local | **Pass**, see below |
| Docker images, Compose stack, E2E in the stack | CI only | **Pass**, run 49179224316 (all 3 jobs green: backend 2m21s, frontend 13s, stack + E2E 4m3s). Docker is not installed on the development machine. |

## Live Gemini validation (2026-12-14)

- Model `gemini-3.5-flash-lite`. The identifier was verified with the `models.list` API for the configured
  key, which supports `generateContent` on `v1beta`. The key was read from `.env` by the backend only and
  was never printed.
- Question: *"Which region had the highest net sales growth in 2025 compared with 2024?"* sent through
  `POST /api/v1/ai/ask` on the running API.
- Result: HTTP 200, `status: success`, **1 provider request**, no repair needed. The guard accepted the SQL,
  which ran on the read-only role. Answer: Latin America, net sales 1,461,231.14 → 1,913,902.58, **+30.98%**.
  An independent query on `analytics.fact_sales` gave the same values for all four regions (Latin America
  30.98%, Asia Pacific 24.75%, North America 20.48%, Europe 19.12%). Grounding check: 8 numbers, all grounded.
  Latency 3.4 s.
- Usage recorded from the provider's `usageMetadata`: 2,969 input tokens, 556 output tokens.
- The same question re-asked with different case and punctuation was served **from the cache, 0 provider
  requests**. AEIP budget after the test: 1 of 400 used today.
- Not exercised live: the optional *Explain with AI* request, and real 429/503 responses. These are covered
  by mocked tests only.

## What the suites cover

### Pipeline (`tests/`, 11 tests)
- Generation is deterministic for a seed, and a different seed changes the data.
- All expected tables and the manifest are produced; the counted quality defects are injected.
- Cleaning quarantines the injected defects (counts checked against the manifest), primary keys
  are unique, referential integrity holds, and country-name variants are standardised.
- **Timeline:** the reference date sets a four-year window; event windows always fall inside the
  history (including for a mid-year reference date); events are injected in the event year; an empty
  `DATA_END_DATE` means today, and a pinned date is honoured.

### Backend unit (`backend/tests/`, 69 tests)
- **SQL guard (46 cases):** 36 malicious statements are rejected with the exact error code;
  oversized input is rejected; 7 safe analytical queries are accepted; the LIMIT is capped and
  unqualified names are resolved; comments are stripped. See [AI_SECURITY.md](AI_SECURITY.md).
- **Gemini provider (8, mocked HTTP):** request shape (key only in the header; no temperature
  override); usage metadata parsed; thought parts skipped; 429 with `RetryInfo` or `Retry-After`
  parsed; daily quota detected; 5xx and timeouts typed as unavailable; bad requests and non-JSON output
  are errors; the deterministic summary uses only result values; the SQL-library fallback suggests
  related analyses.
- **Grounding (3), forecasting (3), churn leakage (5), anomalies (3):** as before (time-ordered
  backtest folds, point-in-time features, no post-cutoff data, episodes and severities).

### Backend integration (`backend/tests/test_integration_*.py`, 53 tests)
- **API:** all GET endpoints return 200; health reports a ready warehouse; the dataset is labelled
  synthetic; KPI documentation; invalid inputs return 422; SQL library; `/ai/ask` without a key returns
  503; RCA and scenarios; reports; the admin key for pipeline triggers; a statement timeout is reported
  as 504 "time limit", not as a database outage.
- **Security:** the read-only role cannot write or read `raw`/`ops`; the timeout and read-only
  transaction hold even if the guard is bypassed; workbench rejections are logged. The analyst makes one
  repair after a guard rejection with no separate answer request; a normal question costs exactly one
  request; the optional explanation is a separate, stored request whose invented numbers are flagged;
  unanswerable questions are handled; the repair limit is respected.
- **AI usage (9):** per-minute and daily limits block before the provider is called; a 429 sets a
  cooldown and is not retried; a daily-quota 429 waits until midnight Pacific; a 503 is recorded with a
  short cooldown; the cache serves repeats, separates filter contexts and data versions, and is
  invalidated; tokens are recorded (or estimated and flagged when missing); the HTTP 429 response carries
  `Retry-After`, `retry_at` and library fallbacks, and never the key; the usage and explain endpoints
  validate input.
- **KPIs:** net sales match independent SQL; region filters partition net sales; unsupported filters
  return a note; rates stay within [0, 1].

AI integration tests delete the `ops.ai_usage` and `ops.ai_response_cache` rows they create, so they
never consume the real budget.

### Frontend
- **Vitest (19):** formatting, colours, query strings, KPI tiles, tables, badges, error and empty
  states; analyst "not configured" state; workbench rejections. **New:** the health banner separates
  an unreachable database from an unbuilt warehouse, a failed run and an unreachable API. Opening the
  analyst page never calls `/ai/ask`; an answer costs one request; *Explain with AI* is the only
  trigger of `/ai/explain`. A 429 shows when questions resume and offers SQL-library fallbacks.
- **Playwright (18):** each of the 13 pages renders without errors; synthetic labelling; region
  drill-down; SQL workbench safe and unsafe SQL; RCA explains the injected Europe decline (dates read
  from `/api/v1/dataset`); scenarios show the HYPOTHETICAL label.

## Model evaluation (full scale, build of 2026-12-14)

Reproduce with `python scripts/model_report.py`. Method in
[ANALYTICS_METHODOLOGY.md](ANALYTICS_METHODOLOGY.md).

- **Forecast (company):** calendar regression MAPE **0.109** (80% coverage 0.82, 95% coverage 0.97),
  vs seasonal-naive-364 0.152, Holt-Winters 0.168 and seasonal-naive-7 0.211. The horizon is
  2026-12-15 → 2027-03-14.
- **Churn (out-of-time test, n = 12,870):** gradient boosting ROC-AUC **0.836**, PR-AUC 0.849,
  Brier 0.164, vs logistic regression 0.835 and the recency rule 0.725. Threshold 0.37: precision
  0.675, recall 0.846, F1 0.751.
- **Anomalies:** 75 detected (7 critical). All four injected events visible in the series are
  recovered (Europe Electronics z −8.0, site outage z −10.9, headphone returns z 8.6, APAC delivery
  z 10.2); the two not modelled are explained in the methodology.

The earlier figures (MAPE 0.119 vs 0.168; ROC-AUC 0.836 vs 0.726; 4/4 events) were for the 2022–2025
data. The method is unchanged; the data was regenerated for the current timeline.

## Known warnings (expected)

- `dbt.assert_payments_cover_orders` (severity warn): orders whose payments were quarantined
  with invalid parent orders. This is the intended downstream signal of the injected defects.
- Pipeline DQ warnings: duplicate orders removed (0.4%); quarantined rows in orders, order lines,
  payments, returns and holidays (each < 1%, under the fail threshold); payment/order total
  mismatches (0.06%); orders without lines (0.03%); duplicate holidays. All trace to injected defects.

## Not tested

- Docker locally (not installed). The images and stack are verified in CI only.
- Real Gemini 429/503 responses and the live *Explain with AI* request (mocked tests only).
- Cloud deployment: none was performed.
- Load and performance testing beyond the timings above.
