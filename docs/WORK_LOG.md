# v1.1 work log

Newest entries last. Each entry says what was done, how it was verified, and what comes next, so the
work can resume after an interruption.

## 2026-12-15

- **Audit.** `main` = `origin/main` = `1b9451e` (expected). Backups verified: the dump lists 52
  TABLE DATA entries and both bundles verify (the final bundle holds `1b9451e`). Docker, gcloud and
  Power BI Desktop are not installed. PostgreSQL was stopped; started it (clean recovery).
  Baseline: 80 unit tests pass, ruff clean. See `V1_1_INITIAL_AUDIT.md`.
- Created branch `hardening/v1.1` from `1b9451e`.
- **Backups before changes.** New dump `aeip-full-20261215-002752.dump`; restored manually into a
  disposable database, 54/54 tables and the business totals matched, then dropped.
- **Phase C: authentication.**
  - Migration `0004` (accounts, sessions, account tokens, audit events), applied to `aeip_test`, then to
    `aeip` after the backup.
  - Argon2id, sessions, CSRF, roles, lockout, rate limits, security headers, JSON logs with redaction.
  - `manage_users.py`; the web app's sign-in, account and admin pages.
  - Commit `10e7f39`.
- **Phase D: Gemini reliability.**
  - Bounded jittered retries, Retry-After, deadline, circuit breaker, single flight, cancel button.
  - Mocked tests only. Commit `4ce0ba0`.
- **Phase B: database.**
  - `pg_hba.conf` switched from trust to SCRAM; the original is kept.
  - Random `postgres` password stored in `pgpass.conf`.
  - Runtime role `aeip_app` with denial tests; pools.
  - `backup_database.py --verify-restore` passed (58/58). Commit `b8b9ab1`.
- **Frontend fix.** Sign-out kept the auth query observed; E2E locators made precise (`abd2123`).
- **Phase E: load tests.**
  - Baseline at 20 users: p95 3.8 s.
  - RCA rewritten as one GROUPING SETS scan (identical output in 10 cases), plus a build-keyed result cache.
  - Re-runs at 20/50/100 users: 0 errors, p95 ≤ 270 ms.
  - The 30% failure run exposed that an outage cooldown was reported as a rate limit; it now answers
    503 `ai_provider_cooling_down`.
  - Abuse run against the default limits.
  - Load-test rows and users removed from `aeip_test`. Commit `f9d6688`; CI run 49373414950 green on all
    3 jobs.
- **Phases G and H: preparation.**
  - Cloud Run image.
  - `TRUSTED_PROXY_HOPS` (spoof-safe client address, tested) and Unix-socket DB host.
  - `provision.sh` and `monitoring.sh` (dry run by default), deploy workflow with WIF and rollback,
    reconciliation script, structured `ai` log field.
  - Deployment guide, runbook, cost estimate (₹3,700 and ₹15,200 per month incl. GST).
  - Production configuration verified locally. Commit `531b5aa`.
- **Phase A.** Official Docker Desktop 4.99.0 installer downloaded to a new folder. SHA-256 matches
  Docker's checksums.txt; Authenticode Valid (Docker Inc). Not run: it needs UAC from the owner.
- **Phase F.** `validate_powerbi.py` passes, with a negative test; added to CI. No `.pbix` (needs Power BI
  Desktop).
- **Phase I.** pip-audit and npm audit clean (added to CI); tracked files and full history scanned for
  secrets, none found.
- **Cleanup.**
  - Temporary E2E admin and test audit rows removed from `aeip`: it now has no accounts.
  - Background servers stopped.
- **Next:**
  - Push, then CI.
  - Owner actions: Docker install, first admin, `.pbix`, cloud approval.
