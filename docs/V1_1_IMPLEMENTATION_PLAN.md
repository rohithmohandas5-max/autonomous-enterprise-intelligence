# AEIP v1.1 implementation plan

Branch: `hardening/v1.1`, from `main` @ `1b9451e`. `main` is not touched until the final verified merge
(fast-forward only, no force push).

Status vocabulary: Not started · In progress · Implemented · Locally verified · CI verified ·
Cloud verified · Blocked (requires owner action). The current status of every item is in
[PROJECT_STATUS.md](PROJECT_STATUS.md).

| Phase | Work | Depends on owner? |
|---|---|---|
| C Auth & app security | Migration `0004` (users, sessions, reset tokens, audit events). Argon2id hashing. Opaque server-side session cookie (HttpOnly, SameSite=Strict, Secure in production). Double-submit CSRF. Login lockout. RBAC dependencies on every router. Admin user management and audit API. CLI for the first administrator (no default password). Rate limiter. Security headers. Login and admin UI | No |
| D Gemini reliability | Bounded retries (exponential backoff, full jitter, Retry-After cap). Each attempt goes through the budget. DB-backed circuit breaker. Overall deadline. Single-flight per cache key. Frontend cancel button and per-code messages. Tests with a mocked provider only | No |
| B PostgreSQL | New verified backup. `password_encryption=scram-sha-256`, re-hash role passwords, `pg_hba` → `scram-sha-256`. Runtime role `aeip_app` (DML on ops, SELECT on analytics/ml) separate from owner `aeip` (migrations, pipeline). Pool settings. Disposable restore test. `DATABASE_RECOVERY.md` | Changing `pg_hba` restarts the local cluster (no admin rights needed) |
| E Load tests | Locust (Python, already in the toolchain) against a local API with mocked Gemini. Report p50/p95/p99, throughput, errors and bottlenecks | No |
| H Observability | JSON logs with redaction, `/health/ready`, request latency in logs, Cloud Monitoring alert and uptime definitions, runbooks | No |
| G Cloud | Dockerfile for a single Cloud Run service (API plus built SPA, same origin). Cloud SQL import script and reconciliation. Secret Manager. WIF deploy workflow. Cost estimate in INR. **No billable resource before approval** | **Yes**: gcloud login, project and billing confirmation, cost approval |
| A Docker | Download the official installer, verify Authenticode and checksum, install, then run the Compose stack | **Yes**: UAC prompt, possibly a reboot |
| F Power BI | Validate the M and DAX assets against the warehouse. Build the `.pbix` in Power BI Desktop | **Yes**: install plus GUI authoring |
| I Final audit | pip-audit, npm audit, secret scan, full regression, docs | No |
| Release | Final commit, fast-forward main, push, CI, tag only if fully verified | No |

Order: C → D → B → H → E → G (preparation) → I. A, F and the G provisioning steps run as soon as the
owner completes the blocking actions.
