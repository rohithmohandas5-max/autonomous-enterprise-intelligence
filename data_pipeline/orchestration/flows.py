"""Prefect orchestration for the enterprise refresh.

Each pipeline step runs as a Prefect task with retries; run state is also recorded in
``ops.pipeline_runs`` (the same record the API and dashboards read), so Prefect is optional:
``scripts/run_pipeline.py`` executes the identical steps without it.

Run once:            python -m data_pipeline.orchestration.flows
Serve on a schedule: python -m data_pipeline.orchestration.flows --serve --cron "0 2 * * *"
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "backend") not in sys.path:
    sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from prefect import flow, get_run_logger, task  # noqa: E402
from prefect.cache_policies import NO_CACHE  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.database.session import get_engine  # noqa: E402
from data_pipeline.bootstrap import bootstrap  # noqa: E402
from data_pipeline.orchestration.pipeline import ALL_STEPS, run_pipeline  # noqa: E402

# Steps that touch external systems get retries; deterministic computation does not.
RETRIES = {"generate": 0, "ingest": 2, "dbt_build": 1, "ml_refresh": 0, "kpi_snapshot": 1, "reports": 1}


def _as_task(name: str, func: Callable[..., dict]) -> Callable[..., dict]:
    t = task(name=f"aeip-{name}", retries=RETRIES.get(name, 0), retry_delay_seconds=30, log_prints=True,
             cache_policy=NO_CACHE)(func)

    def run(**kwargs) -> dict:
        return t(**kwargs)

    return run


@flow(name="aeip-enterprise-refresh", log_prints=True)
def enterprise_refresh(steps: list[str] | None = None, run_bootstrap: bool = True) -> dict:
    logger = get_run_logger()
    settings = get_settings()
    engine = get_engine()
    if run_bootstrap:
        bootstrap(engine, settings)
    result = run_pipeline(engine, settings, steps=steps or ALL_STEPS, trigger="prefect", step_wrapper=_as_task)
    logger.info("Pipeline run %s finished with status %s", result["run_id"], result["status"])
    if result["status"] != "success":
        raise RuntimeError(result["error"] or "pipeline failed")
    return {"run_id": result["run_id"], "status": result["status"]}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--steps", nargs="+", choices=ALL_STEPS)
    parser.add_argument("--serve", action="store_true", help="serve the flow with a cron schedule")
    parser.add_argument("--cron", default="0 2 * * *")
    args = parser.parse_args()
    if args.serve:
        enterprise_refresh.serve(name="nightly-refresh", cron=args.cron, parameters={"steps": args.steps})
    else:
        enterprise_refresh(steps=args.steps)


if __name__ == "__main__":
    main()
