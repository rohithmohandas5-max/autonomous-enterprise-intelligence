# Project status

> **2026-12-15 update** ? The hosting/free-tier branch is under validation. See [current verification](V1_1_VERIFICATION.md) and [the free hosting procedure](FREE_HOSTING.md). Earlier cloud plans and test counts below are historical. No paid provisioning or release is approved.

**Last updated:** 2026-12-15 · **Version:** 1.1.0 (branch `hardening/v1.1`) · v1.0.0 = `1b9451e`.
Plan: [V1_1_IMPLEMENTATION_PLAN.md](V1_1_IMPLEMENTATION_PLAN.md). Audit: [V1_1_INITIAL_AUDIT.md](V1_1_INITIAL_AUDIT.md).
Readiness: [PRODUCTION_READINESS_REPORT.md](PRODUCTION_READINESS_REPORT.md).

Status values: Not started · In progress · Implemented · Locally verified · CI verified · Cloud verified ·
Blocked — requires owner action.

## v1.1 hardening

| Phase / task | Status | Evidence |
|---|---|---|
| **A** Docker Desktop (WSL 2) | **Blocked — requires owner action** | Official 4.99.0 installer downloaded and verified: SHA-256 equals Docker's `checksums.txt`; Authenticode Valid (Docker Inc / DigiCert). Installing needs UAC: [DOCKER_SETUP.md](DOCKER_SETUP.md). The Compose stack is CI verified |
| **B** PostgreSQL: SCRAM on every `pg_hba` line | Locally verified | Connections without a password or with a wrong one are refused. Original saved as `pg_hba.conf.pre-scram-20261215` |
| **B** Least-privilege runtime role `aeip_app` | CI verified | `test_integration_db_roles.py`: denied raw, DDL, analytics writes, audit update/delete; 60 s statement timeout |
| **B** Connection pooling | Locally verified | Bounded pools (runtime 5+5, read-only 3+2); load test peak 10+5, no pool errors |
| **B** Backup and restore drill | Locally verified | `scripts/backup_database.py --verify-restore`: 58/58 tables identical in a disposable database, then dropped |
| **C** Sign-in, sessions, roles (viewer/analyst/admin) | CI verified | 30+ auth integration tests; E2E sign-in, sign-out and admin pages |
| **C** CSRF, secure cookies, security headers, CORS | CI verified | CI smoke: 401 without session, 403 without CSRF; CSP header on the web app |
| **C** Rate limiting and account lockout | Locally verified | Unit and integration tests. Abuse run: 400-request burst gave 101 × 429 with `Retry-After`, sign-in brute force refused |
| **C** Audit events, account provisioning, no default admin | CI verified | `manage_users.py`; invite and reset links; the CI admin is created with a random password per run |
| **D** Gemini retries, backoff, jitter, Retry-After, deadline | CI verified | Mocked-provider tests (no real quota used) |
| **D** Circuit breaker, single flight, cancellation, outage cooldown | CI verified | Integration tests. Load test with 30% injected failures: dashboards unaffected |
| **D** Gemini key in Secret Manager | Implemented | `provision.sh` creates `aeip-gemini-api-key`, readable by the API's service account only. Not cloud verified |
| **E** Load testing (Locust) | Locally verified | [LOAD_TEST_REPORT.md](LOAD_TEST_REPORT.md): 100 users, 0 errors, p95 210 ms |
| **E** RCA single scan and result cache | CI verified | Output identical in 10 cases; RCA 2–3× faster cold, ~10 ms cached |
| **F** Power BI assets validated | CI verified (new CI step) | `scripts/validate_powerbi.py`: 17 queries, 223 columns, 41 measures, 31 column references. Faults are detected (negative test) |
| **F** `.pbix` report | **Blocked — requires owner action** | Needs Power BI Desktop: [POWER_BI_GUIDE.md](POWER_BI_GUIDE.md). No fake `.pbix` was created |
| **G** Cloud Run image, production config | Locally verified (config); image build CI pending | Production settings run locally: runtime role only, SPA served, docs off, HSTS/CSP, secure cookies, proxy-hop client address |
| **G** Provisioning, deploy workflow (WIF), reconciliation | Implemented | Dry runs verified; `reconcile_databases.py` positive and negative tests |
| **G** Cost estimate (INR, 2 configurations) | Implemented | [COST_ESTIMATE.md](COST_ESTIMATE.md): ≈ ₹3,700/month lowest, ≈ ₹15,200/month resilient, both incl. GST |
| **G** Deployment to Google Cloud | **Blocked — requires owner action** | Needs project ID, billing approval, gcloud sign-in. Nothing created, nothing billed |
| **H** Monitoring, alerts, runbook | Implemented | `monitoring.sh`, `ops/monitoring/*`, structured `ai` log field (tested), [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md) |
| **I** Dependency and secret audit | Locally verified | pip-audit and npm audit clean; full Git history scan clean. Both audits added to CI |

## v1.0 capabilities (unchanged, regression-tested)

Data pipeline, dbt warehouse (104 tests), 31 KPIs, 47 SQL analyses, forecasting, churn, anomalies, RCA,
scenarios, AI analyst, reports, 13-page dashboard. All pass the unit, integration and E2E suites.
Every data route now requires sign-in.

## Known limitations

- The data is synthetic; model metrics are optimistic compared with real data.
- Nothing is deployed; cloud items are prepared, not cloud verified.
- Rate-limit windows are per instance (the lockout and AI limits are shared through the database).
- No MFA and no e-mail delivery: admins hand out one-time links.
- AI usage figures are AEIP's own accounting. Google's remaining quota is visible only in AI Studio.
