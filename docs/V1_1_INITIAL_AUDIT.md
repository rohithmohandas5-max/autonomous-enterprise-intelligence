# AEIP v1.1: initial audit of v1.0

**Audit date:** 2026-12-15 · **Branch audited:** `main` at `1b9451eea23abe19871e4b60e75351de51eda4af`
**Method:** I read the code and ran the commands myself. I checked each claim in the earlier reports
against the code and test runs, and did not take any report on trust.

## 1. Repository and GitHub

| Check | Result |
|---|---|
| Remote | `origin` = `github.com/rohithmohandas5-max/autonomous-enterprise-intelligence` (fetch and push) |
| Default branch | `main` (`origin/HEAD -> origin/main`) |
| Local `main` vs `origin/main` | Both at `1b9451e`, the expected commit. Working tree clean before v1.1 work |
| Branches | Only `main`, locally and remotely |
| Tags and releases | None |
| Workflows | `.github/workflows/ci.yml`: backend, frontend, Docker Compose stack and E2E. Push to main, PRs and manual dispatch. `permissions: contents: read` |
| Recent runs | Last 4 runs on main are green (latest 49179939828 on `1b9451e`, 6m18s). Run 49040443726 (`f2d1cef`) failed. The next commit fixed it (frontend healthcheck IPv4) |
| Tracked files | 309 |
| GitHub CLI | Logged in as `rohithmohandas5-max` (keyring token) |

## 2. Backups (`D:\AEIP_Backups`)

| File | Check | Result |
|---|---|---|
| `aeip-full-20261214-041425.dump` | `pg_restore --list` | Readable: 52 TABLE DATA entries, as the manifest records. SHA-256 `cf88212a…3cf3e8` |
| `aeip-source-20261214-041425.bundle` | `git bundle verify` (inside the repo) | Valid, heads at `c45149f` |
| `aeip-source-final-20261214-214248.bundle` | `git bundle verify` | Valid, heads at `1b9451e`: it contains the v1.0 commit |
| `BACKUP_MANIFEST.txt` | Read | Records the disposable-database restore test (52 tables, net sales 57,126,093.12) |

The old backups were not modified.

## 3. Local environment

| Component | State |
|---|---|
| OS | Windows 11 Home (AMD64), 103 GB free on C:, 516 GB on D: |
| Python | System 3.14.2. Project `.venv` is 3.12.4, matching CI and the Docker image |
| Node / npm | Node 26.14.0 |
| PostgreSQL | 16.6, user-local install (`C:\Users\ASUS\.aeip-tools`). It was stopped. Restarted with clean crash recovery. Databases `aeip` and `aeip_test` |
| `pg_hba.conf` | `trust` for every local and host line, so passwords are not checked. Must be fixed (Phase B) |
| WSL | WSL 2. Ubuntu distribution installed (stopped when checked) |
| Docker Desktop | **Not installed** (`docker` not on PATH, no `Docker Desktop.exe`) |
| Google Cloud CLI | **Not installed** |
| Power BI Desktop | **Not installed** (no MSI install, no Store package) |
| k6 / Locust | Not installed |
| `.env` | Defines APP_ENV, POSTGRES_* and READONLY_DB_*, and GEMINI_API_KEY (all set). Values were not read or printed |

## 4. Baseline test run (2026-12-15, before any change)

- `pytest -m "not integration"`: **80 passed**, 53 deselected (integration, run later against `aeip_test`).
- `ruff check backend data_pipeline scripts sql tests`: **clean**.

## 5. Feature inventory

| Area | Implementation | Verdict |
|---|---|---|
| Synthetic data, ingestion, cleaning, validation, quarantine | `data_pipeline/` | Works. Keep |
| Warehouse | dbt staging → intermediate → analytics star schema and marts. 104 dbt tests | Works. Keep |
| KPI engine (31) and SQL library (47) | `backend/app/analytics`, `sql/analytics` | Works. Keep |
| ML: forecast, churn, anomaly | `backend/app/ml` | Works. Keep |
| RCA, scenarios, reports (PDF/CSV), exports | `backend/app/services`, `reporting` | Works. Keep |
| AI analyst | Gemini REST, SQL guard plus read-only executor, budget, cooldown, cache, usage accounting | Works. Hardening needed (Phase D): **no retries, no backoff or jitter, no circuit breaker, no single-flight** |
| API | FastAPI, 40 endpoints | **No user authentication. Every endpoint is anonymous**, except `POST /pipeline/runs` (`X-API-Key`, bypassed in development when the key is empty) |
| Frontend | React, 13 pages | Works. **No login, no roles** |
| Security headers | API sets only `X-Content-Type-Options`. nginx adds XFO and Referrer-Policy | Partial: no CSP, HSTS, Permissions-Policy or `Cache-Control: no-store` on API responses |
| Rate limiting | Only the AI budget | **Missing for login and the API in general** |
| CORS | Allow-list, credentials off | Must change once cookie sessions exist |
| Logging | Plain text to stdout. Secrets are not logged by design | Needs structured JSON for Cloud Logging and a redaction filter |
| DB roles | Owner `aeip` (runtime and migrations) and `aeip_readonly` (SELECT on analytics and ml) | Partial: **the runtime API uses the owner role** (DDL rights). No separate app role |
| DB auth | `trust` | **Insecure locally** (Phase B) |
| Docker | Compose (db, backend, nginx frontend), healthchecks, non-root backend | Verified in CI only. Not run locally |
| CI | 3 jobs | Green. No security scans, no deploy |
| Power BI | 19 M queries, `measures.dax`, theme, CSV export script | Assets only. **No .pbix** |
| Cloud | None | Not started |
| Docs | 18 files in `docs/` | Accurate for v1.0. I checked the status table against the test runs |

## 6. What must be preserved

All v1.0 behaviour: SQL guard and read-only execution, `ai_not_configured` 503 without a key, budget
and cooldown accounting in `ops.ai_usage`, the three-state `/health`, data anchored to
`DATA_END_DATE`, SYNTHETIC labelling, every page and endpoint, and the CI jobs.

## 7. What genuinely needs to be built

1. Authentication (sessions, Argon2id, CSRF, lockout, RBAC admin/analyst/viewer, audit log, controlled
   provisioning, admin-issued password reset), rate limiting, security headers, a login and admin UI.
2. Gemini reliability: bounded retries with exponential backoff, jitter and Retry-After, a circuit
   breaker, an overall deadline, single-flight de-duplication, frontend cancel and messages.
3. PostgreSQL: SCRAM-SHA-256, a separate runtime role with DML only, migration owner kept apart, pool
   settings, a recovery procedure proven by a disposable restore.
4. Structured JSON logs with redaction, request metrics, and a readiness endpoint.
5. Load tests with evidence.
6. Cloud Run, Cloud SQL, Artifact Registry, Secret Manager and WIF deployment files, a cost estimate,
   and **an approval gate before anything billable**.
7. Environment: Docker Desktop, gcloud and Power BI Desktop need installing (administrator or GUI
   steps).
