"""Publish only to a NEW empty candidate database. Never run against a serving database.

Use --init to create the local ignored credential template. Supply --expect-target HOST/DB
and --dry-run first. The source must be migrated and verified before export.
Keep the previous deployment serving until reconciliation AND smoke tests pass.
See docs/FREE_HOSTING.md for cutover and recovery. No automatic in-place refresh.
What is published:
- ``analytics``, ``ml`` and ``ops`` with data
- ``raw``, ``staging`` and ``intermediate`` as structure only (so migrations and dbt views stay valid)

What is NOT published, because it is local or personal data:
- the ``raw`` rows (≈ 150 MB; the web app never reads them)
- local accounts, sessions, account tokens and the audit log
- AI usage, the AI cache and the query log
- report rows (their files exist only on this machine)

Local accounts and report history are excluded. A replacement for a live installation
requires a separately verified transfer of hosted state before switching traffic.
"""

from __future__ import annotations

import argparse
import os
import secrets
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "cloud"))
from reconcile_databases import compare  # noqa: E402

ENV_FILE = ROOT / ".env.hosted"
WAREHOUSE_SCHEMAS = ("analytics", "ml", "raw", "staging", "intermediate")
STRUCTURE_ONLY = ("raw",)  # restored without rows
LOCAL_ONLY_OPS = ("app_users", "auth_sessions", "account_tokens", "quarantine_records", "audit_events", "ai_usage",
                  "ai_response_cache", "ai_query_log", "report_runs")
LIMIT_BYTES = 1_000_000_000  # Neon Free: 1 GB per project
TEMPLATE = """# Hosted database for AEIP (Neon Free). NEVER COMMIT THIS FILE (.env.* is git-ignored).
# Paste the owner connection string from the Neon console (Connection details, "direct", not "pooled"):
HOSTED_DATABASE_URL=
# TLS: verify the server certificate against the system trust store.
HOSTED_SSLMODE=verify-full
HOSTED_SSLROOTCERT=system
# Passwords for the roles the bootstrap creates. Generated here; copy them into Render's environment
# settings as APP_DB_PASSWORD and READONLY_DB_PASSWORD.
HOSTED_APP_DB_PASSWORD={app}
HOSTED_READONLY_DB_PASSWORD={ro}
"""


def _env() -> dict[str, str]:
    if not ENV_FILE.exists():
        raise SystemExit(f"{ENV_FILE.name} not found: run with --init first.")
    out = {}
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    if not out.get("HOSTED_DATABASE_URL"):
        raise SystemExit(f"Set HOSTED_DATABASE_URL in {ENV_FILE.name} (the Neon owner connection string).")
    return out


def _target(env: dict) -> dict:
    info = conninfo_to_dict(env["HOSTED_DATABASE_URL"])
    info["sslmode"] = env.get("HOSTED_SSLMODE") or info.get("sslmode") or "require"
    if env.get("HOSTED_SSLROOTCERT"):
        info["sslrootcert"] = env["HOSTED_SSLROOTCERT"]
    return info


def _libpq_env(info: dict) -> dict[str, str]:
    """Connection settings for pg_restore/psql children, through the environment (no password in argv)."""
    keys = {"host": "PGHOST", "port": "PGPORT", "dbname": "PGDATABASE", "user": "PGUSER", "password": "PGPASSWORD",
            "sslmode": "PGSSLMODE", "sslrootcert": "PGSSLROOTCERT", "channel_binding": "PGCHANNELBINDING"}
    env = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    env.update({keys[k]: str(v) for k, v in info.items() if k in keys and v})
    return env


def _bin(a, name: str) -> str:
    exe = name + (".exe" if os.name == "nt" else "")
    return str(Path(a.pg_bin) / exe) if a.pg_bin else exe


def _run(args: list[str], env: dict | None = None) -> None:
    subprocess.run(args, check=True, env=env)  # noqa: S603 - fixed binaries, argument list, no shell


def _source(a) -> dict:
    return {"host": a.source_host, "port": a.source_port, "dbname": a.source_db, "user": a.source_user}


def _sizes(conn) -> tuple[int, list[tuple[str, int]]]:
    total = conn.execute("SELECT pg_database_size(current_database())").fetchone()[0]
    rows = conn.execute("""SELECT n.nspname, sum(pg_total_relation_size(c.oid))::bigint FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind IN ('r', 'p', 'm')
        AND n.nspname IN ('raw', 'staging', 'intermediate', 'analytics', 'ml', 'ops') GROUP BY 1 ORDER BY 2 DESC""").fetchall()
    return total, rows


def _published_estimate(conn) -> int:
    return conn.execute("""SELECT coalesce(sum(pg_total_relation_size(c.oid)), 0)::bigint FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind IN ('r', 'p', 'm')
        AND (n.nspname IN ('analytics', 'ml') OR (n.nspname = 'ops' AND NOT c.relname = ANY(%s)))""",
                        (list(LOCAL_ONLY_OPS),)).fetchone()[0]


def check_target(source: dict, target: dict, expected: str | None, allow_local: bool) -> None:
    host, db = target.get("host"), target.get("dbname")
    if not host or not db or not target.get("user") or expected != f"{host}/{db}":
        raise SystemExit("Supply --expect-target HOST/DB matching an explicit target host, user and database")
    if not db.replace("_", "").isalnum() or not target["user"].replace("_", "").isalnum():
        raise SystemExit("Use simple role and database identifiers")
    if set(target) - {"host", "port", "dbname", "user", "password", "sslmode", "sslrootcert", "channel_binding"}:
        raise SystemExit("Unexpected connection options")
    if host in ("127.0.0.1", "localhost", "::1"):
        if not allow_local or db == source["dbname"]:
            raise SystemExit("Local rehearsal requires a different database and --allow-local-target")
    elif not (host.endswith(".neon.tech") and "-pooler" not in host and "," not in host
              and target.get("sslmode") == "verify-full"):
        raise SystemExit("Use a direct Neon host with certificate verification")


def check_source(conn) -> None:
    revision = conn.execute("SELECT version_num FROM ops.alembic_version").fetchall()
    if revision != [("0005",)]:
        raise SystemExit("Publication requires verified source migration 0005. No automatic source upgrade.")
    required = ["analytics.fact_orders", "analytics.fact_sales", "analytics.mart_monthly_kpis",
                "ml.model_runs", "ops.app_users", "ops.report_runs", "ops.pipeline_runs"]
    for table in required:
        if not conn.execute("SELECT to_regclass(%s)", (table,)).fetchone()[0]:
            raise SystemExit(f"Missing required source table {table}")
    conn.execute("SELECT content, size_bytes FROM ops.report_runs LIMIT 0")
    if not conn.execute("SELECT EXISTS (SELECT FROM analytics.fact_sales WHERE is_revenue_order)").fetchone()[0]:
        raise SystemExit("Source contains no eligible sales")


def _mb(n: int) -> str:
    return f"{n / 2**20:,.0f} MiB"


def init() -> int:
    if ENV_FILE.exists():
        print(f"{ENV_FILE.name} already exists; not overwritten.")
        return 0
    ENV_FILE.write_text(TEMPLATE.format(app=secrets.token_urlsafe(32), ro=secrets.token_urlsafe(32)), encoding="utf-8")
    print(f"Wrote {ENV_FILE} with generated role passwords. Paste the Neon connection string into it.")
    return 0


def main() -> int:
    global ENV_FILE
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--init", action="store_true", help="create .env.hosted with generated role passwords")
    p.add_argument("--dry-run", action="store_true", help="measure and print the plan; write nothing")
    p.add_argument("--expect-target", help="explicit intended direct HOST/DB")
    p.add_argument("--source-host", default="127.0.0.1")
    p.add_argument("--source-port", default="5432")
    p.add_argument("--source-db", default="aeip")
    p.add_argument("--source-user", default="aeip")
    p.add_argument("--pg-bin", default=os.environ.get("PG_BIN"))
    p.add_argument("--dump-dir", default=os.environ.get("AEIP_BACKUP_DIR", str(Path(tempfile.gettempdir()))))
    p.add_argument("--allow-local-target", action="store_true", help="rehearsal into a local disposable database")
    p.add_argument("--env-file", type=Path, default=None, help="default: .env.hosted")
    a = p.parse_args()
    ENV_FILE = a.env_file or ENV_FILE
    if a.init:
        return init()

    env = _env()
    target = _target(env)
    check_target(_source(a), target, a.expect_target, a.allow_local_target)
    if not all(env.get(k) for k in ("HOSTED_APP_DB_PASSWORD", "HOSTED_READONLY_DB_PASSWORD")):
        raise SystemExit("Missing runtime credentials")
    with psycopg.connect(**_source(a)) as src:
        src.read_only = True
        check_source(src)
        if src.execute("SELECT EXISTS(SELECT FROM ops.pipeline_runs WHERE status='running')").fetchone()[0]:
            raise SystemExit("Do not publish during a pipeline run")
        identity = src.execute("SELECT inet_server_addr(), inet_server_port(), current_database()").fetchone()
        total, by_schema = _sizes(src)
        estimate = _published_estimate(src)
        version = src.execute("SELECT version_num FROM ops.alembic_version").fetchone()[0]
    print(f"Source {a.source_db}: {_mb(total)} in total; migration {version}")
    for schema, n in by_schema:
        print(f"  {schema:13} {_mb(n)}")
    print(f"Published (analytics + ml + ops pipeline tables, indexes included): about {_mb(estimate)} "
          f"of {_mb(LIMIT_BYTES)} ({estimate / LIMIT_BYTES:.0%}); raw/staging/intermediate as structure only")
    if estimate > 0.8 * LIMIT_BYTES:
        raise SystemExit("Too close to the 1 GB free limit: build a smaller demo dataset (DATA_SCALE) instead.")

    with psycopg.connect(**target, connect_timeout=30) as conn:
        remote = conn.execute("SELECT inet_server_addr(), inet_server_port(), current_database()").fetchone()
        if identity == remote or remote[2] != target["dbname"]:
            raise SystemExit("Unsafe database identity")
        if conn.execute("""SELECT EXISTS (SELECT FROM pg_namespace WHERE nspname NOT LIKE 'pg_%'
            AND nspname NOT IN ('public','information_schema')) OR EXISTS
            (SELECT FROM pg_class WHERE relnamespace='public'::regnamespace)""").fetchone()[0]:
            raise SystemExit("Destination must be a new empty database. Existing objects will not be replaced.")
        if target["host"] not in ("127.0.0.1", "localhost", "::1") and conn.execute(
            "SELECT EXISTS(SELECT FROM pg_roles WHERE rolname IN ('aeip_app','aeip_readonly'))"
        ).fetchone()[0]:
            raise SystemExit("Existing cluster roles could be changed. Use a fresh isolated candidate.")
        for role, key in [("aeip_app", "HOSTED_APP_DB_PASSWORD"), ("aeip_readonly", "HOSTED_READONLY_DB_PASSWORD")]:
            if conn.execute("SELECT EXISTS(SELECT FROM pg_roles WHERE rolname=%s)", (role,)).fetchone()[0]:
                # Local rehearsals may share cluster roles. Never rotate the source credentials.
                with psycopg.connect(**{**target, "user": role, "password": env[key]}, connect_timeout=10):
                    pass
    if a.dry_run:
        print("Dry run: nothing written.")
        return 0

    ts = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    dump = Path(a.dump_dir) / f"aeip-hosted-publish-{ts}.dump"
    src_env = os.environ.copy()
    print(f"1/5 Dumping the source (read only) to {dump}")
    args = [_bin(a, "pg_dump"), "-h", a.source_host, "-p", str(a.source_port), "-U", a.source_user, "-d", a.source_db,
            "-Fc", "-Z6", "--no-owner", "--no-acl", "-f", str(dump)]
    args += [f"--schema={s}" for s in (*WAREHOUSE_SCHEMAS, "ops")]
    args += [f"--exclude-table-data={s}.*" for s in STRUCTURE_ONLY]
    args += [f"--exclude-table-data=ops.{t}" for t in LOCAL_ONLY_OPS]
    _run(args, src_env)

    tenv = _libpq_env(target)
    restore = [_bin(a, "pg_restore"), "--no-owner", "--no-acl", "--exit-on-error", "-d", target["dbname"]]
    print("2/5 Restoring isolated candidate in one transaction. Do not serve it yet.")
    _run(restore + ["--single-transaction", str(dump)], tenv)

    print("3/5 Bootstrap on the target: migrations, read-only role, runtime role aeip_app")
    boot = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    boot.update({"REUSE_DATABASE_ROLES": "true", "POSTGRES_HOST": target["host"], "POSTGRES_PORT": str(target.get("port") or 5432),
                 "POSTGRES_DB": target["dbname"], "POSTGRES_USER": target["user"],
                 "POSTGRES_PASSWORD": target.get("password", ""), "POSTGRES_SSLMODE": target.get("sslmode", ""),
                 "POSTGRES_SSLROOTCERT": target.get("sslrootcert", ""), "APP_DB_USER": "aeip_app",
                 "APP_DB_PASSWORD": env["HOSTED_APP_DB_PASSWORD"], "READONLY_DB_USER": "aeip_readonly",
                 "READONLY_DB_PASSWORD": env["HOSTED_READONLY_DB_PASSWORD"], "PYTHONUTF8": "1"})
    _run([sys.executable, str(ROOT / "scripts" / "run_pipeline.py"), "--bootstrap-only"], boot)

    print("4/5 Refreshing statistics")
    with psycopg.connect(**target, autocommit=True) as conn:
        for s in ("analytics", "ml", "ops"):
            for (t,) in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = %s", (s,)).fetchall():
                conn.execute(sql.SQL("ANALYZE {}.{}").format(sql.Identifier(s), sql.Identifier(t)))
        size = conn.execute("SELECT pg_database_size(current_database())").fetchone()[0]

    if size > 0.8 * LIMIT_BYTES:
        raise SystemExit("Candidate exceeds storage budget. Do not cut over.")
    print("5/5 Reconciling with the source")
    with psycopg.connect(**_source(a)) as src:
        raw_tables = {r[0] for r in src.execute("""SELECT schemaname || '.' || tablename FROM pg_tables
                                                   WHERE schemaname = ANY(%s)""", (list(STRUCTURE_ONLY),))}
    skip = raw_tables | {f"ops.{t}" for t in LOCAL_ONLY_OPS}
    problems, s_tot, t_tot = compare(_source(a), target, skip)
    for k in s_tot:
        print(f"  {k:18} source={s_tot[k]}  target={t_tot[k]}")
    print(f"  hosted database size {_mb(size)} of {_mb(LIMIT_BYTES)} ({size / LIMIT_BYTES:.0%})")
    if problems:
        print("RECONCILIATION FAILED:")
        for line in problems:
            print("  " + line)
        return 1
    with psycopg.connect(**target) as conn:
        check_source(conn)
        for table in LOCAL_ONLY_OPS:
            if conn.execute(sql.SQL("SELECT EXISTS(SELECT FROM ops.{})").format(sql.Identifier(table))).fetchone()[0]:
                raise SystemExit(f"Unexpected local rows in {table}")
        for role, key in [("aeip_app", "HOSTED_APP_DB_PASSWORD"), ("aeip_readonly", "HOSTED_READONLY_DB_PASSWORD")]:
            with psycopg.connect(**{**target, "user": role, "password": env[key]}, connect_timeout=10) as runtime:
                runtime.execute("SELECT 1 FROM analytics.fact_sales LIMIT 1")
                if role == "aeip_app":
                    runtime.execute("SELECT content FROM ops.report_runs LIMIT 0")
        conn.execute("COMMENT ON SCHEMA analytics IS 'AEIP reconciled 0005'")
    print(f"RECONCILIATION PASSED: every published table and total matches. Dump kept at {dump}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
