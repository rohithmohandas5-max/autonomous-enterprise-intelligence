# AEIP v1.1 implementation plan

> **2026-12-15 update** ? The hosting/free-tier branch is under validation. See [current verification](V1_1_VERIFICATION.md) and [the free hosting procedure](FREE_HOSTING.md). Earlier cloud plans and test counts below are historical. No paid provisioning or release is approved.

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

## Revision 2026-12-15: strict ₹0 hosting budget

The owner's hosting budget is **₹0/month**. The paid Google Cloud plan (Cloud Run + Cloud SQL, about
₹3,700/month) is **cancelled as the deployment target**. Its scripts stay in `scripts/cloud/` as optional
future infrastructure. They are never executed, and `provision.sh --apply` must not be run.

New target, verified against the providers' pages on 2026-12-15:

| Component | Service | Free-plan facts that matter |
|---|---|---|
| App (API + built React app, one origin) | **Render Free web service**, Docker | 512 MB RAM, 0.1 CPU; spins down after 15 min idle, about 1 min to wake; 750 instance-hours/month; ephemeral disk; no jobs or shell. Bandwidth (5 GB) and build-minute (500) overages are billed **only if a card is on file**, otherwise the service is suspended |
| Database | **Neon Free** PostgreSQL | 1 GB storage per project, 100 CU-hours/month, scale to zero after 5 min, 5 GB egress. Over a limit the project is **suspended, never billed**. No card required |
| AI | Existing Gemini AI Studio key, free tier | AEIP's own budget (10/min, 400/day) stays below the free quota |
| CI/CD | GitHub Actions (free for public repositories) | Deploy through a Render deploy hook, only after CI passes on `main` |

Rules: no card on Render or Neon, no upgrades, no trials that convert, no keep-alive pings, no custom
domain, no paid e-mail.

| Work | Depends on owner? |
|---|---|
| Measure the database: 382 MB total. The hosted app needs `analytics` + `ml` + `ops` (≈ 237 MB) plus the empty `raw`/`staging` structure | No |
| Reports stored in the database (ephemeral disk); a memory bound for Argon2 (512 MB) | No |
| Production Dockerfile for Render (`$PORT`), `render.yaml`, health check | No |
| Publish script: dump the local warehouse → restore to Neon → roles → reconcile. Rehearsed locally on a disposable database | No |
| CI: build and smoke-test the production image; deploy workflow calling the Render deploy hook after CI | No |
| Memory and cold-start measurements against 512 MB | No |
| Create the Neon project and the Render service, add the deploy-hook secret | **Yes**: account sign-up (no card) |
| Docker Desktop install; Power BI Desktop and the `.pbix` | **Yes**: UAC and GUI |
