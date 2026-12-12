"""Run the enterprise data pipeline without Prefect.

Examples:
    python scripts/run_pipeline.py                       # bootstrap + every step
    python scripts/run_pipeline.py --steps ingest dbt_build
    python scripts/run_pipeline.py --if-empty            # only run when the warehouse is empty (container start)
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from sqlalchemy import inspect, text  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.database.session import get_engine  # noqa: E402
from data_pipeline.bootstrap import bootstrap  # noqa: E402
from data_pipeline.orchestration.pipeline import ALL_STEPS, run_pipeline  # noqa: E402


def warehouse_populated(engine) -> bool:
    if not inspect(engine).has_table("fact_sales", schema="analytics"):
        return False
    with engine.connect() as conn:
        return bool(conn.execute(text("SELECT EXISTS (SELECT 1 FROM analytics.fact_sales)")).scalar())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--steps", nargs="+", choices=ALL_STEPS, default=None)
    parser.add_argument("--if-empty", action="store_true", help="skip when the warehouse already has data")
    parser.add_argument("--skip-bootstrap", action="store_true")
    parser.add_argument("--bootstrap-only", action="store_true", help="apply migrations and roles, then exit")
    parser.add_argument("--trigger", default="cli")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = get_settings()
    engine = get_engine()
    if not args.skip_bootstrap:
        bootstrap(engine, settings)
    if args.bootstrap_only:
        print("Bootstrap complete.")
        return 0
    if args.if_empty and warehouse_populated(engine):
        print("Warehouse already populated; skipping pipeline run.")
        return 0
    result = run_pipeline(engine, settings, steps=args.steps, trigger=args.trigger)
    print(json.dumps({"run_id": result["run_id"], "status": result["status"], "steps": result["steps"]}, indent=2))
    if result["error"]:
        print(result["error"], file=sys.stderr)
    return 0 if result["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
