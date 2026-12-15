# Production readiness report (v1.1)

> **2026-12-15 update** ? The hosting/free-tier branch is under validation. See [current verification](V1_1_VERIFICATION.md) and [the free hosting procedure](FREE_HOSTING.md). Earlier cloud plans and test counts below are historical. No paid provisioning or release is approved.

**Date:** 2026-12-15 · **Branch:** `hardening/v1.1`.

**Verdict:** ready to deploy **once the owner completes three actions**:
1. Install Docker.
2. Approve the cloud cost and provide a project.
3. Sign in to gcloud.

Everything that can be verified without them has been verified locally and in CI. Nothing has been
deployed, so nothing is *cloud verified*.

## Checklist

| Area | Requirement | State | Evidence |
|---|---|---|---|
| Identity | No anonymous data access | ✅ | Every data router requires `viewer`; CI smoke and integration tests return 401 |
| | No default or shared admin password | ✅ | First admin created by the owner; CI generates one per run |
| | Strong password storage | ✅ | Argon2id with rehash; policy; constant-time unknown-user path |
| | Session security | ✅ | Hashed opaque tokens, idle and absolute expiry, revocation, HttpOnly/Secure/SameSite=Strict |
| | CSRF | ✅ | Synchroniser token on unsafe methods (tests) |
| | Brute force | ✅ | Lockout in the database and per-address limit (tests, abuse run) |
| | Least privilege in the app | ✅ | viewer/analyst/admin enforced server-side (tests); last-admin protection |
| Data | Least-privilege DB role for the API | ✅ | `aeip_app` (tests); owner credentials absent from the API in cloud |
| | Encrypted, authenticated DB access | ✅ local SCRAM / ⏳ cloud | Cloud SQL `ENCRYPTED_ONLY` and connector, not yet created |
| | Backups and tested restore | ✅ local / ⏳ cloud | Restore drill 58/58 tables. Cloud: 7 backups + 7-day PITR configured in `provision.sh` |
| | Migration verified | ⏳ | `reconcile_databases.py` ready and tested; run after the Cloud SQL import |
| AI | Never fabricates; bounded cost | ✅ | 503 `ai_not_configured` without a key; budget, retries, breaker, cache (tests) |
| | Key handling | ✅ local / ⏳ cloud | Redacted logs; Secret Manager in `provision.sh` |
| Reliability | Health and readiness probes | ✅ | `/health` (liveness), `/health/ready` (warehouse + accounts) |
| | Safe releases | ✅ designed / ⏳ run | Deploy without traffic → checks → release → automatic rollback |
| | Performance | ✅ | 100 users, 0 errors, p95 210 ms on one process ([LOAD_TEST_REPORT.md](LOAD_TEST_REPORT.md)) |
| Operations | Structured logs, metrics, alerts | ✅ defined / ⏳ created | JSON logs with `http`/`ai` fields; 4 log metrics; 6 alert policies; uptime check |
| | Runbook | ✅ | [OPERATIONS_RUNBOOK.md](OPERATIONS_RUNBOOK.md) |
| Supply chain | Known vulnerabilities | ✅ | pip-audit, npm audit clean (now in CI) |
| | Secrets in Git | ✅ | Full history scanned; ignores for `.env`, dumps, data, auth state |
| | Verified installers | ✅ | Docker installer: checksum and Authenticode |
| Cost | Estimate and budget alerts | ✅ | [COST_ESTIMATE.md](COST_ESTIMATE.md). Budget alerts notify only; they do not cap spending |

## Residual risks

| Risk | Mitigation | Owner decision |
|---|---|---|
| Shared-core Cloud SQL has no SLA | Use the resilient configuration if uptime matters | Configuration choice |
| Per-instance rate-limit windows | Max 3 instances; lockout is global; Cloud Armor could be added later | Accept |
| Admin-delivered invite links (no e-mail) | Links are single-use, expire, live in the URL fragment, and are audited | Accept, or integrate an e-mail provider later (with a delivery test) |
| Public service URL | The app has its own sign-in; IAP could be added in front | Accept |
| dbt through the Cloud SQL socket not yet exercised | Run the job once after provisioning; fallback: Auth Proxy sidecar | None |

## Blocked items (owner)

1. **Docker Desktop:** run the verified installer (UAC). See [DOCKER_SETUP.md](DOCKER_SETUP.md).
2. **Power BI `.pbix`:** install Power BI Desktop and build the report. See [POWER_BI_GUIDE.md](POWER_BI_GUIDE.md).
3. **Google Cloud:**
   - project ID
   - approval of one configuration and a budget
   - `gcloud auth login`
   - alert e-mail

   See [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md).
