# Final project audit (2026-12-14)

A full read-only audit was done before any change. Its findings, ranked by severity, and the remediation
applied in this release are below. "Fixed" means the change was made and verified by the tests in
[TEST_REPORT.md](TEST_REPORT.md).

## Starting state

| Item | Observation |
|---|---|
| Git | `main` at `c45149f`, clean, in sync with `origin/main`; last CI run 49042357846 green (3 jobs). |
| Remote | `origin` = `github.com/rohithmohandas5-max/autonomous-enterprise-intelligence` |
| PostgreSQL 16.6 | **Stopped.** The log shows a fast shutdown at 03:58 local time; the data directory was intact (clean shutdown, no recovery needed on start). |
| Database `aeip` (383 MB) | Fully built: 14 raw tables, 14 staging, 3 intermediate, 26 analytics tables/marts (fact_sales 344,201 rows; fact_orders 218,205), ml (2,700 forecast points, 39,930 churn scores, 120 anomalies, 71 model runs), ops (6 pipeline runs, last `success`; 222 DQ results; 968 quarantined records). Alembic revision 0002. |
| Data timeline | 2022-01-01 → 2025-12-31; forecast 2026-01-01 → 2026-03-31, already in the past on 2026-12-14. |
| Backend / frontend | Running on 127.0.0.1:8000 and :5173. |
| Gemini | `GEMINI_API_KEY` present in `.env` and read by settings (`configured: true`). No live request had ever been made (`ops.ai_query_log` only had test-fake rows). |
| Docker | Not installed locally. |

## Root causes of the reported dashboard warnings

1. **"API degraded"**: `/health` returned `database: down`, because PostgreSQL was not running. After
   starting it, health returned `ok` with no other change. The API was right to report a problem.
2. **"The warehouse has not been built yet"**: a **false message**. The frontend showed it whenever
   `warehouse_ready` was false, and the API also reports false when the database cannot be reached at all.
   The warehouse was complete. The banner was also fetched only once, so it stayed stale after recovery.

## Defects and gaps, by severity

| # | Severity | Area | Finding | Remediation |
|---|---|---|---|---|
| 1 | High | Health / UX | Database outage shown as "warehouse not built"; status was binary (ok/degraded); no polling. | Fixed: `/health` has three states (`ok`/`degraded`/`unavailable`) plus `reasons`, missing relations, data range and a failed-last-run check. The AI analyst is reported separately and never changes the status. The UI banner names the actual cause and health is polled every 30 s. |
| 2 | High | Data timeline | History ended 2025-12-31, so the "future" forecast (Jan–Mar 2026) was in the past. Event dates, holiday years, dbt `history_start_date`, two SQL analyses and several texts hardcoded 2022–2025. | Fixed: `DATA_END_DATE` (default: date of generation) and `DATA_HISTORY_YEARS` (default 4). Events are month-day templates placed in the last complete event year. dbt receives the history start from the generation manifest. SQL 04/28 are relative to the latest year. Data regenerated to 2023-01-01 → 2026-12-14. |
| 3 | High | AI cost control | Up to 3 Gemini calls per question (plan, repair, answer). No rate limit, daily budget, cache, usage tracking, 429/503 handling or cooldown. | Fixed: one request per normal question; the answer is computed from the result in Python. AI explanation is a separate, explicit action. DB-backed limits (10/min, 400/day, Pacific day), cooldown after 429 (honours `retryDelay`/`Retry-After`), response cache keyed by question, filters, model, prompt version and warehouse version, invalidated on refresh. Token usage from `usageMetadata`. `GET /ai/usage` and a usage panel. |
| 4 | High | AI model | Default `gemini-2.5-flash` is not one of the AEIP project's usable free-tier models. | Fixed: `gemini-3.5-flash-lite`, verified with `models.list` (supports `generateContent` on v1beta). Temperature is no longer overridden (Gemini 3 guidance). |
| 5 | Medium | Security (local) | `pg_hba.conf` of the local dev cluster uses `trust` for all local connections, so passwords are not enforced locally. | Documented, not changed: switching to `scram-sha-256` needs a known `postgres` superuser password and could lock the user out. Steps in DEPLOYMENT.md. The Docker stack uses password auth. |
| 6 | Medium | Security | No user authentication (known v1 limitation). | Unchanged and documented. The API binds to 127.0.0.1 locally; put an authenticating proxy in front of any shared deployment. |
| 7 | Low | Provider errors | 429 and 503 were reported as a generic 502. | Fixed: 429 → HTTP 429 `ai_rate_limited` / `ai_daily_budget_exhausted` / `ai_minute_limit` with `retry_at` and `Retry-After`; 5xx/timeout → 503 `ai_provider_unavailable`; plus a local fallback that suggests related SQL-library analyses. |
| 8 | Low | Docs | Old forecast dates, history years, event dates, endpoint and test counts, model name. | Fixed in this release (README, DATA_SOURCES, ARCHITECTURE, DATABASE_SCHEMA, ANALYTICS_METHODOLOGY, AI_SECURITY, DEPLOYMENT, status docs). |
| 9 | Medium | SQL library | `prod_cross_sell_pairs` took 13.8 s (locale-aware merge join on text keys over ~314k rows) and was cancelled by the 10 s read-only timeout. | Fixed: pairs only multi-category baskets and joins on `C`-collation keys; identical result in 2.5 s. All 47 analyses verified on the live warehouse. |
| 10 | Medium | Error handling | A statement timeout (SQLSTATE 57014) was reported as "The database is unavailable" (HTTP 503). | Fixed: HTTP 504 "query exceeded the database time limit", with a regression test. |
| 11 | Low | Performance | `GET /dataset` ran exact `count(*)` on 14 tables on every call (about 2 s). | Fixed: counts cached per successful pipeline run (16 ms after the first call). |
| 12 | Info | Tests | A deprecation warning from `starlette.testclient` (third-party). | Left as is: harmless, upstream. |

## Module-by-module status (verified after remediation)

| Module | Status | How it was verified |
|---|---|---|
| Executive overview, Sales, Customers, Products, Marketing, Operations | Working | API integration tests on every GET endpoint; Playwright smoke per page against the rebuilt warehouse |
| Forecasts | Working; horizon now 2026-12-15 → 2027-03-14; MAPE 0.109 vs 0.152 baseline | ML refresh on the new data; `/forecasts` checked |
| Churn, Anomalies | Working; ROC-AUC 0.836 vs 0.725; 4/4 detectable events recovered | ML refresh, `scripts/model_report.py`, integration tests |
| Root cause and scenarios | Working; injected event dates come from `/dataset` | Integration + E2E |
| AI analyst and SQL workbench | Working; one live Gemini request verified (Latin America +30.98%, matches independent SQL) | Unit (mocked HTTP), integration (budget, cache, cooldown, security), one live call |
| Data quality | Working | Pipeline checks + dbt tests recorded per run |
| Reports and exports | Working | Pipeline `reports` step generates the scheduled reports; export endpoints tested |

## Architecture notes (no change needed)

- Pipeline: generate → ingest (clean, Pandera validation, referential integrity, quarantine, load to `raw`
  with TRUNCATE + COPY, quality checks) → dbt build (seed, models, 100+ tests, PK/FK post-hooks, grants) → ML
  refresh (batch-tagged runs; the API reads only the latest complete batch) → KPI snapshots → reports.
- Untrusted SQL: `sql_guard.validate_sql` (sqlglot AST allowlist) → `executor.execute_validated`
  (read-only role, `SET TRANSACTION READ ONLY`, statement timeout, row cap). Unchanged by this release.
- No broken imports, unused modules or duplicated logic of significance were found.

## Backup taken before any change

See `D:\AEIP_Backups\BACKUP_MANIFEST.txt` (outside the repository): a custom-format `pg_dump` of `aeip`
(35.5 MB), with its catalogue checked by `pg_restore --list` and a full restore into a throwaway
database. All 52 tables matched row for row, and the net-sales total matched. A `git bundle` of the
repository is stored there as well.
