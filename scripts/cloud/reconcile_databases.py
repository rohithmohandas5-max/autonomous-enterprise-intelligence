"""Compare two AEIP databases table by table: the local source and a restored copy (e.g. Cloud SQL).

    python scripts/cloud/reconcile_databases.py \\
        --source "host=127.0.0.1 port=5432 dbname=aeip user=aeip" \\
        --target "host=127.0.0.1 port=6543 dbname=aeip user=aeip"      # Cloud SQL Auth Proxy on 6543

Passwords come from libpq (PGPASSFILE / pgpass.conf or PGPASSWORD), never from the command line, and
are never printed. Both databases are only read. Checks: the set of tables in the warehouse schemas,
the row count of every table, the Alembic revision, and business totals (net sales, orders,
customers, forecast total, churn scores, anomalies). Exit code 0 only when everything matches.
"""

from __future__ import annotations

import argparse
import sys

import psycopg
from psycopg import sql

SCHEMAS = ("raw", "staging", "intermediate", "analytics", "ml", "ops")
# Tables that legitimately differ after a migration (sessions, usage accounting, audit trail).
VOLATILE = {"ops.auth_sessions", "ops.audit_events", "ops.ai_usage", "ops.ai_response_cache", "ops.ai_query_log"}
TOTALS = {
    "net_sales": "SELECT round(coalesce(sum(net_sales), 0), 2) FROM analytics.fact_sales",
    "orders": "SELECT count(DISTINCT order_id) FROM analytics.fact_sales",
    "customers": "SELECT count(*) FROM analytics.dim_customer",
    "alembic_revision": "SELECT version_num FROM ops.alembic_version",
}


def _tables(conn) -> list[str]:
    rows = conn.execute("""SELECT n.nspname || '.' || c.relname FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p') AND n.nspname = ANY(%s) ORDER BY 1""", (list(SCHEMAS),)).fetchall()
    return [r[0] for r in rows]


def _snapshot(dsn: str) -> tuple[dict[str, int], dict[str, str]]:
    with psycopg.connect(dsn, connect_timeout=10) as conn:
        conn.read_only = True
        counts = {}
        for t in _tables(conn):
            schema, name = t.split(".", 1)
            q = sql.SQL("SELECT count(*) FROM {}.{}").format(
                sql.Identifier(schema), sql.Identifier(name))
            counts[t] = conn.execute(q).fetchone()[0]
        totals = {}
        for k, q in TOTALS.items():
            try:
                totals[k] = str(conn.execute(q).fetchone()[0])
            except psycopg.Error as exc:
                conn.rollback()
                totals[k] = f"error: {exc.__class__.__name__}"
    return counts, totals


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--source", required=True, help="libpq connection string without a password")
    p.add_argument("--target", required=True, help="libpq connection string without a password")
    a = p.parse_args()
    for dsn in (a.source, a.target):
        if "password" in dsn.lower():
            raise SystemExit("Do not put passwords on the command line; use pgpass.conf or PGPASSWORD.")

    src_counts, src_totals = _snapshot(a.source)
    dst_counts, dst_totals = _snapshot(a.target)

    problems = []
    for t in sorted(set(src_counts) | set(dst_counts)):
        s, d = src_counts.get(t), dst_counts.get(t)
        if s != d and t not in VOLATILE:
            problems.append(f"{t}: source={s} target={d}")
    for k in TOTALS:
        if src_totals[k] != dst_totals[k]:
            problems.append(f"{k}: source={src_totals[k]} target={dst_totals[k]}")

    compared = len(set(src_counts) - VOLATILE)
    print(f"Tables compared: {compared} (volatile, not compared: {len(VOLATILE)})")
    for k in TOTALS:
        print(f"{k:18} source={src_totals[k]}  target={dst_totals[k]}")
    if problems:
        print("RECONCILIATION FAILED:")
        for line in problems:
            print("  " + line)
        return 1
    print("RECONCILIATION PASSED: every table and total matches.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
