# Deployment guide: Google Cloud Run + Cloud SQL (asia-south1)

> **2026-12-15 update** ? The hosting/free-tier branch is under validation. See [current verification](V1_1_VERIFICATION.md) and [the free hosting procedure](FREE_HOSTING.md). Earlier cloud plans and test counts below are historical. No paid provisioning or release is approved.

**Status:** prepared and locally verified. **Not deployed.** Creating the resources below costs money and
needs the owner's approval (see [COST_ESTIMATE.md](COST_ESTIMATE.md)).

## Architecture

```
Browser ──HTTPS──▶ Cloud Run service "aeip" (API + built web app, one container, scales 0→3)
                     │  runtime DB role aeip_app / read-only role aeip_readonly
                     │  secrets from Secret Manager; JSON logs to Cloud Logging
                     ▼
                   Cloud SQL for PostgreSQL 16 (private to the project: no authorised networks,
                   encrypted connections only, IAM-authorised Cloud SQL connector)
                     ▲
Cloud Run job "aeip-pipeline" (owner role: migrations, roles, dbt, ML refresh)
GitHub Actions ──Workload Identity Federation──▶ Artifact Registry + Cloud Run (no keys)
```

The public application **never depends on the PostgreSQL server on the Windows PC**. The local database
is the source for a one-time copy only.

| File | Purpose |
|---|---|
| `docker/production.Dockerfile` | Production image: builds the web app, runs uvicorn on `$PORT` as a non-root user |
| `scripts/cloud/provision.sh` | Creates every resource. Dry run by default; `--apply` to execute |
| `scripts/cloud/monitoring.sh` | Uptime check, log-based metrics, alert policies (`ops/monitoring/`) |
| `scripts/cloud/reconcile_databases.py` | Proves the Cloud SQL copy equals the source, table by table |
| `.github/workflows/deploy.yml` | Manual deploy: build, migrate, deploy without traffic, check, release, roll back |

## Production settings

Set by the image or the provisioning script. Everything secret comes from Secret Manager.

| Variable | Value | Why |
|---|---|---|
| `APP_ENV` | `production` | Secure cookies, HSTS, API docs off |
| `LOG_FORMAT` | `json` | Cloud Logging fields (`severity`, `http`, `ai`, `request_id`) |
| `TRUSTED_PROXY_HOPS` | `1` | Client address = the entry Google's front end appends; forged `X-Forwarded-For` prefixes are ignored |
| `POSTGRES_HOST` | `/cloudsql/PROJECT:asia-south1:aeip-pg` | Unix socket of the Cloud SQL connector |
| `APP_DB_USER` / `APP_DB_PASSWORD` | `aeip_app` / secret | The API's least-privilege role |
| `READONLY_DB_USER` / `READONLY_DB_PASSWORD` | `aeip_readonly` / secret | Validated analyst SQL only |
| `POSTGRES_PASSWORD` | **job only** | The API has no owner credentials, so `POST /pipeline/runs` answers 503 `pipeline_disabled` |
| `GEMINI_API_KEY` | secret (optional) | Without it the analyst answers 503 `ai_not_configured` |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | 4 / 2 | ≤ 11 connections per instance; 3 instances + job + admin stay under db-g1-small's 50 |
| `PUBLIC_BASE_URL` | the service URL | Used in invitation and reset links |

## Steps

### 1. Owner prerequisites

These steps are yours to run; they need your Google account and approval.

1. Choose or create a project and link billing. Note the **project ID**: it is not the AI Studio
   project's display name.
2. Install the Google Cloud CLI from <https://cloud.google.com/sdk/docs/install>, check the
   installer's signature, then run `gcloud auth login` and `gcloud config set project PROJECT_ID`.
3. Install Docker Desktop ([DOCKER_SETUP.md](DOCKER_SETUP.md)), needed for the first image only.

### 2. Review, then provision

```bash
PROJECT_ID=... PROFILE=lowest bash scripts/cloud/provision.sh            # dry run: read every command
PROJECT_ID=... PROFILE=lowest BILLING_ACCOUNT=... bash scripts/cloud/provision.sh --apply
```

### 3. Copy the data (one time)

```bash
# a) verified dump of the local database (only reads it)
python scripts/backup_database.py --out D:/AEIP_Backups --verify-restore
# b) Cloud SQL Auth Proxy v2 (download from Google, check its SHA-256 against the release page)
cloud-sql-proxy --port 6543 PROJECT:asia-south1:aeip-pg
# c) restore into the empty Cloud SQL database as the owner (password from Secret Manager, via PGPASSWORD)
pg_restore -h 127.0.0.1 -p 6543 -U aeip -d aeip --no-owner --no-acl --exit-on-error D:/AEIP_Backups/aeip-full-<ts>.dump
# d) roles and grants (the job runs migrations, which are already at head, and ensure_app_role)
gcloud run jobs execute aeip-pipeline --region asia-south1 --wait
# e) reconcile: every table, net sales, orders, customers, Alembic revision
python scripts/cloud/reconcile_databases.py --source "host=127.0.0.1 port=5432 dbname=aeip user=aeip" \
                                            --target "host=127.0.0.1 port=6543 dbname=aeip user=aeip"
```

Do not continue unless step (e) prints `RECONCILIATION PASSED`.

### 4. First administrator

There is no default administrator. Through the proxy, run:

```bash
POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=6543 python scripts/manage_users.py create --email you@example.com --role admin
```

The password is typed twice, hidden, and must meet the password policy.

### 5. Monitoring

```bash
PROJECT_ID=... SERVICE_HOST=aeip-xxxx.a.run.app ALERT_EMAIL=you@example.com bash scripts/cloud/monitoring.sh --apply
```

### 6. Continuous deployment

1. Set the repository variables listed at the top of `.github/workflows/deploy.yml`. None are secret.
2. Optionally add required reviewers to the `production` environment.
3. Run **Actions → Deploy (Cloud Run) → Run workflow** on `main`.

The workflow:
- builds the image and pushes it to Artifact Registry
- runs migrations as the job
- deploys a revision **with no traffic**
- checks readiness, the 401 on data without a session, the web app and the security headers on the revision's own URL
- only then moves traffic
- checks again, and returns traffic to the previous revision if that fails

## Rollback

| What | How |
|---|---|
| Application | `gcloud run revisions list --service aeip --region asia-south1`, then `gcloud run services update-traffic aeip --region asia-south1 --to-revisions REVISION=100` |
| Database (bad data) | Point-in-time recovery into a **new** instance (`gcloud sql instances clone aeip-pg aeip-pg-restore --point-in-time ...`), reconcile, then switch `POSTGRES_HOST` |
| Database (bad migration) | Migrations are additive. Restore as above; never run destructive downgrades on production |

## Verified locally (2026-12-15)

The production configuration was run on this machine with:
- `APP_ENV=production` and no owner password (`PGPASSFILE` pointed away)
- the runtime role, the built web app served by the API, and `TRUSTED_PROXY_HOPS=1`

| Check | Result |
|---|---|
| Readiness | 200 |
| Web app and deep links | Served |
| `/docs` | Returns the web app, not Swagger |
| Secure, HttpOnly, SameSite=Strict cookies, HSTS, CSP | Present |
| Data without a session | 401 |
| KPIs and RCA with a session (runtime role) | 200 |
| Pipeline trigger without owner credentials | 503 `pipeline_disabled` |
| Audit log address | The proxy-appended address, not the forged one |

Also checked:
- `provision.sh` and `monitoring.sh` dry runs: syntax and printed commands.
- `reconcile_databases.py`: passes on identical databases, fails on differing ones, refuses passwords
  on the command line.

**Not yet verified:**
- the image build (needs Docker)
- anything on Google Cloud
- dbt through the Cloud SQL socket in the job
