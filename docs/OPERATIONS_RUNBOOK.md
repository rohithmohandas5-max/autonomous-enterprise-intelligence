# Operations runbook

For the local installation (Windows) and the prepared Cloud Run deployment. Alerts link to the sections
below. Related: [DATABASE_RECOVERY.md](DATABASE_RECOVERY.md), [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md),
[SECURITY.md](SECURITY.md).

## Signals

| Signal | Where |
|---|---|
| Liveness | `GET /api/v1/health`: always 200 while the process runs; status details only to signed-in users |
| Readiness | `GET /api/v1/health/ready`: 200 only if the warehouse and the account tables are reachable, otherwise 503 |
| Request log | one JSON line per request: `http.method/path/status/latency_ms`, `request_id` (echoed as `X-Request-ID`), `user` |
| AI calls | one JSON line per Gemini call: `ai.status/attempts/latency_ms/http_status`. Also the `ops.ai_usage` table and **Analyst → usage** |
| Security events | `ops.audit_events` and **Admin → Audit log**: sign-ins, lockouts, password and role changes, invitations, pipeline runs |
| Pipeline | `ops.pipeline_runs` and **Data quality → pipeline runs** |

Logs never contain passwords, API keys, session tokens or database URLs; a redaction filter removes them.
Do not paste raw database rows containing e-mail addresses into tickets.

## Service down

The readiness check fails.

1. Find the cause in **Cloud Run → aeip → Revisions** and the logs: `severity>=ERROR`.
2. `Database unavailable` means Cloud SQL is down, in maintenance or out of connections. Check the instance
   state and `database/postgresql/num_backends`.
3. If it started after a release, roll back:
   `gcloud run services update-traffic aeip --region asia-south1 --to-revisions PREVIOUS=100`.
4. Locally: `powershell -File scripts/start-local.ps1`. The PostgreSQL log is `C:\Users\ASUS\.aeip-tools\postgres.log`.

## Server errors

1. Filter the logs with `jsonPayload.http.status>=500` and take a `request_id`.
2. Search the logs for that id to find the stack trace.
3. `Query cancelled by statement timeout` means a query ran longer than 60 s (the role limit). Find the
   path and its filters, then reproduce it locally.

## AI failures

`aeip_ai_failures` fired.

| `ai.status` | Meaning | Action |
|---|---|---|
| `rate_limited` | Gemini quota (per minute or per day) | Wait; the analyst shows when it resumes. **Do not** rotate keys or projects to get around quotas |
| `unavailable` | Gemini 5xx or timeout | Retried automatically with jittered backoff. After 5 failures in 5 minutes the circuit opens for 60 s (503 `ai_circuit_open`), then one trial call |
| `error` | Invalid request or response | Check `ops.ai_usage.error`; usually a model or schema change |

Dashboards, root-cause analysis and the SQL workbench do not use Gemini and keep working.

To switch the analyst off, remove the `GEMINI_API_KEY` secret from the service. The analyst then
answers 503 `ai_not_configured`.

## Suspicious sign-ins

1. In **Admin → Audit log**, filter `login`: look at the failures per target and per IP.
2. Accounts lock for 15 minutes after 5 failures, and sign-in is rate limited per address. Both are
   automatic.
3. If an account may be compromised:
   - disable it in **Admin**, which revokes its sessions at once
   - issue a reset link
   - check `ops.audit_events` for its actions

## Database pressure

- **CPU:**
  - The pipeline job is the usual cause; check whether one is running.
  - Slow statements over 2 s are logged by Cloud SQL (`log_min_duration_statement`).
  - Results of KPIs and RCA are cached per warehouse build (`ANALYTICS_CACHE_TTL_S`), so repeated
    dashboard views do not hit the database.
- **Connections:**
  - Each API instance uses at most 11 runtime and 5 read-only connections.
  - Raise `max_instances` only together with the database tier.
- **Disk:**
  - `ops.ai_usage`, `ops.audit_events` and `ops.pipeline_runs` grow slowly.
  - Expired sessions are deleted automatically.
  - Storage auto-increase is on, so watch the cost.

## Routine tasks

| Task | Command |
|---|---|
| Back up and prove restore (local) | `python scripts/backup_database.py --out D:/AEIP_Backups --verify-restore` |
| Create, invite, reset or disable users | `python scripts/manage_users.py create\|invite\|reset\|disable\|list ...`, or **Admin** in the app |
| Refresh models and KPI snapshot | local: `python scripts/run_pipeline.py --steps ml_refresh kpi_snapshot`. Cloud: run the `aeip-pipeline` job with those arguments |
| Rotate a database password | Add a new secret version → run the job (it sets role passwords from the secrets) → redeploy the service (new revision reads `latest`) |
| Rotate the Gemini key | Create the new key in AI Studio → add a secret version → redeploy → delete the old key |
| Load test (local, mocked Gemini) | See [LOAD_TEST_REPORT.md](LOAD_TEST_REPORT.md) |

## Retention

| Data | Retention |
|---|---|
| Cloud Logging | 30 days (free default) |
| Cloud SQL | 7 daily backups and 7 days of point-in-time recovery |
| Local backups | `D:\AEIP_Backups`, verified with SHA-256 manifests |
| Sessions | Deleted one day after they expire or are revoked |
| Audit events | Kept; append-only for the runtime role |
