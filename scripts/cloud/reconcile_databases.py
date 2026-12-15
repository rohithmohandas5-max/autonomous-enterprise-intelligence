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
    "net_sales": "SELECT round(coalesce(sum(net_sales), 0), 2) FROM analytics.fact_sales WHERE is_revenue_order",
    "orders": "SELECT count(DISTINCT order_id) FROM analytics.fact_sales WHERE is_revenue_order",
    "refunds": "SELECT round(coalesce(sum(refund_amount),0),2) FROM analytics.fact_sales WHERE is_revenue_order",
    "net_revenue": "SELECT round(coalesce(sum(net_sales-refund_amount),0),2) FROM analytics.fact_sales WHERE is_revenue_order",
    "cancelled_orders": "SELECT count(*) FROM analytics.fact_orders WHERE status='cancelled'",
    "forecast": """SELECT round(coalesce(sum(predicted),0)::numeric,2) FROM ml.forecast_points
        JOIN ml.model_runs USING(model_run_id) WHERE is_selected AND metric='net_sales' AND point_type='forecast'""",
    "churn_scores": "SELECT count(*) FROM ml.churn_scores JOIN ml.model_runs USING(model_run_id) WHERE is_selected",
    "anomalies": "SELECT count(*) FROM ml.anomalies JOIN ml.model_runs USING(model_run_id) WHERE is_selected",
    "customers": "SELECT count(*) FROM analytics.dim_customer",
    "alembic_revision": "SELECT version_num FROM ops.alembic_version",
}


def _tables(conn) -> list[str]:
    rows = conn.execute("""SELECT n.nspname || '.' || c.relname FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p') AND n.nspname = ANY(%s) ORDER BY 1""", (list(SCHEMAS),)).fetchall()
    return [r[0] for r in rows]


def _snapshot(dsn: str, **conninfo) -> tuple[dict[str, int], dict[str, str]]:
    with psycopg.connect(dsn, connect_timeout=30, **conninfo) as conn:
        conn.read_only = True
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        counts = {}
        for t in _tables(conn):
            schema, name = t.split(".", 1)
            q = sql.SQL("SELECT count(*) FROM {}.{}").format(
                sql.Identifier(schema), sql.Identifier(name))
            counts[t] = conn.execute(q).fetchone()[0]
        totals = {}
        for k, q in TOTALS.items():
            value = conn.execute(q).fetchone()
            if not value or value[0] is None:
                raise ValueError(f"Missing reconciliation value: {k}")
            totals[k] = str(value[0])
    return counts, totals


def compare(source: dict, target: dict, skip: set[str] | frozenset = frozenset()) -> tuple[list[str], dict, dict]:
    """Compare two databases. ``source``/``target`` are psycopg.connect keyword arguments (a password may be
    passed here programmatically; it is never printed). Tables in ``skip`` (or in VOLATILE) are not compared.
    Returns (problems, source totals, target totals)."""
    src_counts, src_totals = _snapshot("", **source)
    dst_counts, dst_totals = _snapshot("", **target)
    ignore = VOLATILE | set(skip)
    problems = [f"{t}: source={src_counts.get(t)} target={dst_counts.get(t)}"
                for t in sorted(set(src_counts) | set(dst_counts))
                if t not in ignore and src_counts.get(t) != dst_counts.get(t)]
    problems += [f"{k}: source={src_totals[k]} target={dst_totals[k]}" for k in TOTALS if src_totals[k] != dst_totals[k]]
    return problems, src_totals, dst_totals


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
