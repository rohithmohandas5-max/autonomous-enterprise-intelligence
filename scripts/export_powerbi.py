"""Export the star schema and model outputs to CSV for Power BI (or any BI tool) without a live connection.

    python scripts/export_powerbi.py [--out powerbi/exports]

Reads through the read-only role. Files are git-ignored: business data is synthetic and regenerable.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from sqlalchemy import text  # noqa: E402

from app.database.session import get_readonly_engine  # noqa: E402

TABLES = ["fact_sales", "fact_orders", "fact_returns", "fact_marketing_spend", "fact_inventory_snapshots", "dim_date",
          "dim_customer", "dim_product", "dim_geography", "dim_channel", "dim_campaign", "dim_supplier",
          "mart_monthly_kpis", "mart_cohort_retention"]
QUERIES = {
    "forecast": """SELECT f.metric, f.forecast_date, f.point_type, f.actual, f.predicted, f.lower_80, f.upper_80,
                          f.lower_95, f.upper_95, r.model_name
                   FROM ml.forecast_points f JOIN ml.model_runs r USING (model_run_id) WHERE r.is_selected""",
    "churn_scores": """SELECT s.customer_id, s.as_of_date, s.churn_probability, s.risk_tier, s.recency_days, s.orders_365d,
                              s.revenue_365d FROM ml.churn_scores s JOIN ml.model_runs r USING (model_run_id) WHERE r.is_selected""",
    "anomalies": """SELECT a.metric, a.grain, a.dimension, a.dimension_value, a.period_start, a.period_end, a.observed,
                           a.expected, a.score, a.direction, a.severity
                    FROM ml.anomalies a JOIN ml.model_runs r USING (model_run_id) WHERE r.is_selected""",
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "powerbi" / "exports"))
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    engine = get_readonly_engine()
    jobs = {t: f"SELECT * FROM analytics.{t}" for t in TABLES} | QUERIES
    with engine.connect() as conn:
        raw = conn.connection.driver_connection
        for name, sql in jobs.items():
            path = out / f"{name}.csv"
            with raw.cursor() as cur, path.open("wb") as fh, cur.copy(f"COPY ({sql}) TO STDOUT WITH (FORMAT csv, HEADER)") as cp:
                for chunk in cp:
                    fh.write(chunk)
            rows = conn.execute(text(f"SELECT count(*) FROM ({sql}) q")).scalar()
            print(f"{name:28s} {rows:>9,} rows -> {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
