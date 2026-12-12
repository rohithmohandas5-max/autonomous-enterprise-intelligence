"""Atomic full-refresh loading of the ``raw`` schema using PostgreSQL COPY."""

from __future__ import annotations

import io
import json
import logging
from uuid import UUID

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from data_pipeline.cleaning.cleaners import CleanResult
from data_pipeline.specs import LOAD_ORDER, SPECS

log = logging.getLogger(__name__)


def _to_csv_buffer(frame: pd.DataFrame, spec_columns: dict[str, str], run_id: UUID) -> io.StringIO:
    out = frame.copy()
    for col, kind in spec_columns.items():
        if kind == "date":
            out[col] = pd.to_datetime(out[col]).dt.strftime("%Y-%m-%d")
        elif kind == "datetime":
            out[col] = pd.to_datetime(out[col]).dt.strftime("%Y-%m-%d %H:%M:%S")
    out["_ingestion_run_id"] = str(run_id)
    buf = io.StringIO()
    out.to_csv(buf, index=False, header=False, na_rep="")
    buf.seek(0)
    return buf


def load_raw(engine: Engine, results: dict[str, CleanResult], run_id: UUID) -> dict[str, int]:
    """Truncate and reload every raw table inside one transaction (all-or-nothing)."""
    loaded: dict[str, int] = {}
    raw_conn = engine.raw_connection()
    try:
        cur = raw_conn.cursor()
        tables = ", ".join(SPECS[d].raw_table for d in LOAD_ORDER if d in results)
        cur.execute(f"TRUNCATE {tables}")
        for dataset in LOAD_ORDER:
            if dataset not in results:
                continue
            spec = SPECS[dataset]
            cols = list(spec.columns) + ["_ingestion_run_id"]
            buf = _to_csv_buffer(results[dataset].frame, spec.columns, run_id)
            with cur.copy(f"COPY {spec.raw_table} ({', '.join(cols)}) FROM STDIN WITH (FORMAT csv, NULL '')") as cp:
                while chunk := buf.read(1 << 20):
                    cp.write(chunk)
            loaded[dataset] = len(results[dataset].frame)
            log.info("Loaded %s rows into %s", loaded[dataset], spec.raw_table)
        raw_conn.commit()
    except Exception:
        raw_conn.rollback()
        raise
    finally:
        raw_conn.close()
    return loaded


def write_quarantine(engine: Engine, results: dict[str, CleanResult], run_id: UUID, max_rows_per_rule: int = 500) -> int:
    """Persist quarantined rows (capped per rule to keep the table bounded; counts stay exact)."""
    rows = []
    for res in results.values():
        for q in res.quarantined:
            sample = q.frame.head(max_rows_per_rule)
            for record in json.loads(sample.to_json(orient="records", date_format="iso")):
                rows.append({"run_id": str(run_id), "dataset": q.dataset, "rule": q.rule, "reason": q.reason,
                             "record": json.dumps(record)})
    if rows:
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO ops.quarantine_records (run_id, dataset, rule, reason, record) "
                     "VALUES (:run_id, :dataset, :rule, :reason, CAST(:record AS jsonb))"),
                rows,
            )
    return len(rows)
