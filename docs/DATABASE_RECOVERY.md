# Database security and recovery

## Roles (least privilege)

| Role | Used by | Rights |
|---|---|---|
| `aeip` (owner) | Migrations, pipeline, dbt, `scripts/*` | Owns `raw`, `ops`, `ml`, `staging`, `intermediate`, `analytics`. DDL. No SUPERUSER or CREATEDB |
| `aeip_app` (runtime, `APP_DB_USER`) | The API | SELECT on `analytics`, `ml`, `ops`. INSERT/UPDATE/DELETE only on `ops.ai_usage`, `ai_response_cache`, `ai_query_log`, `app_users`, `auth_sessions`, `account_tokens`, `report_runs`. **INSERT only** on `ops.audit_events`. No DDL. No access to `raw`, `staging`, `intermediate`. `statement_timeout=60s`, `idle_in_transaction_session_timeout=60s`, 60 connections |
| `aeip_readonly` | AI analyst and SQL workbench (untrusted SQL) | SELECT on `analytics`, `ml` only. Read-only transactions. `statement_timeout = AI_QUERY_TIMEOUT_SECONDS` |
| `postgres` | Cluster administration only (local) | Superuser. Never used by AEIP code |

`data_pipeline/bootstrap.py` creates or refreshes `aeip_readonly` and `aeip_app` idempotently, and refuses
to use either if it has elevated attributes. After every dbt build the pipeline re-grants SELECT to
both, because dbt re-creates tables. `backend/tests/test_integration_db_roles.py` checks the denials:
DDL, `raw`, audit tampering and analytics writes.

When `APP_DB_USER` is set and the owner password is **not** given to the API (Cloud Run), the API cannot
run the pipeline: `POST /pipeline/runs` answers 503 `pipeline_disabled`, and data refreshes run as a
separate job with owner credentials.

## Authentication

- `password_encryption = scram-sha-256` (PostgreSQL 16 default). Every role has a SCRAM verifier.
- Local cluster `pg_hba.conf`: every line uses `scram-sha-256` (changed from `trust` on 2026-12-15; the
  previous file is kept as `pg_hba.conf.pre-scram-20261215` in the data directory). `listen_addresses =
  localhost`, so the server cannot be reached from the network. TLS is not enabled for loopback-only
  connections. In Cloud SQL, TLS is enforced (see [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md)).
- Passwords: application roles in `.env` (never committed). For command-line tools, the superuser and
  owner passwords are in `%APPDATA%\postgresql\pgpass.conf` (libpq's standard password file, ACL
  restricted to the Windows user). Rotate a role with `ALTER ROLE … PASSWORD` as `postgres`, update `.env`
  or pgpass, and restart the API.
- `POSTGRES_SSLMODE` (for example `require` or `verify-full`) is passed to every engine when set.

## Connection pooling

The API engine is a SQLAlchemy QueuePool per process: `DB_POOL_SIZE` (5) plus `DB_MAX_OVERFLOW` (5),
`DB_POOL_TIMEOUT_S` (10), `DB_POOL_RECYCLE_S` (1800) and `pool_pre_ping`. The read-only engine is 3 + 2.
Size `max_connections` (or the Cloud SQL tier limit) to at least
`max_instances × (pool + overflow + 5) + pipeline (≈10) + admin (≈5)`.

## Migrations

Alembic (`sql/migrations`, version table `ops.alembic_version`) runs as the owner from bootstrap
(`python scripts/run_pipeline.py --bootstrap-only`). Rules:

1. Take and verify a backup first (below).
2. Apply to `aeip_test` first and run the integration tests there.
3. Migrations are additive where possible. Each has a `downgrade()`.
4. Never test a migration destructively on `aeip`. Use a restored copy.

## Backup

```powershell
python scripts/backup_database.py --out D:\AEIP_Backups --pg-bin C:\Users\ASUS\.aeip-tools\pgsql\bin --verify-restore
```

This writes `aeip-full-<ts>.dump` (pg_dump custom format), its catalogue (`.list`), a SHA-256 and
`BACKUP_MANIFEST-<ts>.txt`. With `--verify-restore` it also restores into a disposable
`aeip_restore_verify_<ts>`, compares every table's row count and the net-sales total with the source,
records PASSED or FAILED, and drops the disposable database. Cluster roles are not in the dump; bootstrap
recreates them from `.env`.

**Verified on 2026-12-15:** `aeip-full-20261215-003638.dump`, 58/58 tables identical and net sales
55,521,648.81 identical including cancelled lines. This historical checksum overstated eligible sales by USD 1,262,530.35. The corrected check returns USD 54,259,118.46. A second manual restore of `aeip-full-20261215-002752.dump` also matched on 54/54
tables, forecast total, churn scores, anomalies and the monthly KPI mart.

## Restore

To a new database (never over `aeip`):

```powershell
$B = "C:\Users\ASUS\.aeip-tools\pgsql\bin"
& "$B\psql.exe" -h 127.0.0.1 -U postgres -d postgres -c "CREATE DATABASE aeip_restored OWNER aeip"
& "$B\pg_restore.exe" -h 127.0.0.1 -U postgres -d aeip_restored -j 4 --exit-on-error --no-owner --role=aeip D:\AEIP_Backups\<file>.dump
$env:POSTGRES_DB = "aeip_restored"; python scripts/run_pipeline.py --bootstrap-only   # roles and grants
```

Then check the counts (`scripts/backup_database.py` shows how), point `POSTGRES_DB` at the restored
database and restart the API. Replacing `aeip` itself is a deliberate operator decision: stop the API,
rename the databases (`ALTER DATABASE aeip RENAME TO aeip_old; ALTER DATABASE aeip_restored RENAME TO
aeip`), restart, verify, and only later drop `aeip_old`.

## Cloud SQL

Covered in [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md): automated daily backups with 7-day retention,
point-in-time recovery, import from the verified local dump through Cloud Storage, and post-import
reconciliation with the same counts.
