"""Plain-Python pipeline runner with run/step tracking in ``ops.pipeline_runs``.

The same step functions are wrapped as Prefect tasks in ``flows.py``. This runner exists so
the container entrypoint and tests can execute the pipeline without a Prefect server.
"""

from __future__ import annotations

import json
import logging
import os
import time
import traceback
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.core.config import Settings
from data_pipeline.bootstrap import grant_readonly_select

log = logging.getLogger(__name__)

ALL_STEPS = ["generate", "ingest", "dbt_build", "ml_refresh", "kpi_snapshot", "reports"]


# ------------------------------------------------------------------------------ steps
def step_generate(settings: Settings, source_dir: Path, **_) -> dict:
    from data_pipeline.generation.synthetic import (
        GeneratorConfig,
        SyntheticEnterpriseGenerator,
        write_dataset,
    )

    cfg = GeneratorConfig.for_reference_date(
        settings.data_reference_date, settings.data_history_years, seed=settings.data_seed,
        scale=settings.data_scale, holidays_csv=settings.seeds_dir / "public_holidays.csv")
    result = SyntheticEnterpriseGenerator(cfg).generate()
    write_dataset(result, source_dir)
    return {"row_counts": result.manifest["row_counts"], "injected_quality_issues": result.manifest["injected_quality_issues"],
            "history": {"start_date": cfg.start_date.isoformat(), "end_date": cfg.end_date.isoformat(),
                        "event_year": cfg.event_year}}


def step_ingest(settings: Settings, engine: Engine, run_id: UUID, source_dir: Path, **_) -> dict:
    from data_pipeline.ingestion.ingest import run_ingestion

    report = run_ingestion(engine, run_id, source_dir, settings.seeds_dir, use_holiday_api=settings.use_holiday_api)
    return report.to_dict()


def dbt_env(settings: Settings) -> dict[str, str]:
    return {
        "DBT_HOST": settings.postgres_host,
        "DBT_PORT": str(settings.postgres_port),
        "DBT_USER": settings.postgres_user,
        "DBT_PASSWORD": settings.postgres_password.get_secret_value() if settings.postgres_password else "",
        "DBT_DBNAME": settings.postgres_db,
        "DBT_READONLY_ROLE": settings.readonly_db_user,
    }


def dbt_vars(source_dir: Path | None) -> list[str]:
    """``--vars`` for dbt: the history start recorded by the generator, so ``is_legacy`` and ``dim_date``
    follow the generated timeline. Without a manifest the default in dbt_project.yml applies."""
    manifest = Path(source_dir) / "generation_manifest.json" if source_dir else None
    if not manifest or not manifest.exists():
        return []
    start = json.loads(manifest.read_text())["config"]["start_date"][:10]
    return ["--vars", json.dumps({"history_start_date": start})]


def step_dbt_build(settings: Settings, engine: Engine, run_id: UUID, source_dir: Path | None = None, **_) -> dict:
    from dbt.cli.main import dbtRunner

    os.environ.update(dbt_env(settings))
    project = str(settings.dbt_dir)
    runner = dbtRunner()
    common = ["--project-dir", project, "--profiles-dir", project, "--quiet", *dbt_vars(source_dir)]
    seed = runner.invoke(["seed", *common])
    if not seed.success:
        raise RuntimeError(f"dbt seed failed: {seed.exception}")
    res = runner.invoke(["build", *common])
    summary = _record_dbt_results(engine, run_id, settings.dbt_dir / "target" / "run_results.json")
    grant_readonly_select(engine, settings)
    from app.ai.catalog import reset_catalog_cache
    from app.ai.usage import invalidate_cache

    summary["ai_cache_entries_invalidated"] = invalidate_cache(engine)
    reset_catalog_cache()
    if not res.success:
        raise RuntimeError(f"dbt build reported failures: {json.dumps(summary)}")
    return summary


def _record_dbt_results(engine: Engine, run_id: UUID, path: Path) -> dict:
    if not path.exists():
        return {"error": "run_results.json not found"}
    data = json.loads(path.read_text())
    counts: dict[str, int] = {}
    rows = []
    for r in data.get("results", []):
        uid: str = r["unique_id"]
        counts[f"{uid.split('.')[0]}:{r['status']}"] = counts.get(f"{uid.split('.')[0]}:{r['status']}", 0) + 1
        if not uid.startswith("test."):
            continue
        status = {"pass": "pass", "warn": "warn", "fail": "fail", "error": "fail"}.get(r["status"], "warn")
        name = uid.split(".")[2]
        rows.append({
            "run_id": str(run_id), "check_id": f"dbt.{name}"[:100], "check_name": name[:200],
            "dimension": _dbt_dimension(name), "dataset": _dbt_dataset(name), "status": status,
            "severity": "high" if status == "fail" else "medium", "observed_value": None,
            "threshold": "0 failing rows", "failing_rows": r.get("failures"),
            "details": (r.get("message") or "")[:500], "source": "dbt",
        })
    if rows:
        with engine.begin() as conn:
            conn.execute(text(
                """INSERT INTO ops.data_quality_results (run_id, check_id, check_name, dimension, dataset, status,
                   severity, observed_value, threshold, failing_rows, details, source)
                   VALUES (:run_id, :check_id, :check_name, :dimension, :dataset, :status, :severity, :observed_value,
                   :threshold, :failing_rows, :details, :source)"""), rows)
    return {"results": counts, "tests": len(rows), "tests_failed": sum(r["status"] == "fail" for r in rows)}


def _dbt_dimension(name: str) -> str:
    if name.startswith("not_null"):
        return "completeness"
    if name.startswith("unique"):
        return "uniqueness"
    if name.startswith("relationships"):
        return "referential_integrity"
    if name.startswith("accepted_values") or name.startswith("non_negative"):
        return "validity"
    return "business_rule"


def _dbt_dataset(name: str) -> str:
    for prefix in ("fact_", "dim_", "mart_", "stg_", "int_"):
        if prefix in name:
            tail = name[name.index(prefix):]
            return "_".join(tail.split("_")[:3])
    return "dbt"


def step_ml_refresh(settings: Settings, engine: Engine, **_) -> dict:
    from app.ml.refresh import refresh_all_models

    return refresh_all_models(engine, settings)


def step_kpi_snapshot(engine: Engine, run_id: UUID, **_) -> dict:
    from app.analytics.kpi_engine import snapshot_kpis

    return snapshot_kpis(engine, run_id)


def step_reports(settings: Settings, engine: Engine, **_) -> dict:
    from app.reporting.service import generate_scheduled_reports

    return generate_scheduled_reports(engine, settings)


STEP_FUNCS: dict[str, Callable[..., dict]] = {
    "generate": step_generate,
    "ingest": step_ingest,
    "dbt_build": step_dbt_build,
    "ml_refresh": step_ml_refresh,
    "kpi_snapshot": step_kpi_snapshot,
    "reports": step_reports,
}


# ------------------------------------------------------------------------------ runner
def _update_run(engine: Engine, run_id: UUID, **fields) -> None:
    sets = ", ".join(f"{k} = CAST(:{k} AS jsonb)" if k in ("steps", "summary") else f"{k} = :{k}" for k in fields)
    params = {k: json.dumps(v, default=str) if k in ("steps", "summary") else v for k, v in fields.items()}
    with engine.begin() as conn:
        conn.execute(text(f"UPDATE ops.pipeline_runs SET {sets} WHERE run_id = :run_id"), {**params, "run_id": str(run_id)})


def run_pipeline(engine: Engine, settings: Settings, steps: list[str] | None = None, trigger: str = "manual",
                 source_dir: Path | None = None, run_id: UUID | None = None,
                 step_wrapper: Callable[[str, Callable[..., dict]], Callable[..., dict]] | None = None) -> dict:
    steps = steps or ALL_STEPS
    unknown = set(steps) - set(STEP_FUNCS)
    if unknown:
        raise ValueError(f"Unknown pipeline steps: {sorted(unknown)}")
    run_id = run_id or uuid4()
    source_dir = Path(source_dir or settings.generated_data_dir)
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO ops.pipeline_runs (run_id, flow_name, trigger, status, steps) "
            "VALUES (:r, 'enterprise_refresh', :t, 'running', '[]'::jsonb) ON CONFLICT (run_id) DO NOTHING"),
            {"r": str(run_id), "t": trigger})
    step_log: list[dict] = []
    summary: dict[str, dict] = {}
    status = "success"
    error = None
    for name in steps:
        func = STEP_FUNCS[name]
        if step_wrapper:
            func = step_wrapper(name, func)
        started = time.perf_counter()
        entry = {"step": name, "status": "running", "started_at": datetime.now(UTC).isoformat()}
        step_log.append(entry)
        _update_run(engine, run_id, steps=step_log)
        try:
            summary[name] = func(settings=settings, engine=engine, run_id=run_id, source_dir=source_dir)
            entry["status"] = "success"
        except Exception as exc:  # noqa: BLE001 - recorded and re-raised as run failure
            log.exception("Pipeline step %s failed", name)
            entry["status"] = "failed"
            entry["error"] = f"{type(exc).__name__}: {exc}"[:2000]
            status, error = "failed", f"step {name}: {type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}"[:4000]
        entry["duration_s"] = round(time.perf_counter() - started, 2)
        _update_run(engine, run_id, steps=step_log)
        if status == "failed":
            break
    _update_run(engine, run_id, status=status, finished_at=datetime.now(UTC), summary=summary, error=error)
    return {"run_id": str(run_id), "status": status, "steps": step_log, "summary": summary, "error": error}
