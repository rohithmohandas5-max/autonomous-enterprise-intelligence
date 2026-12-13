"""Ingestion step: extract -> clean -> validate -> referential checks -> load -> quality checks."""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Engine

from data_pipeline.cleaning.cleaners import CleanResult, clean_dataset
from data_pipeline.ingestion.connectors import CsvConnector, PublicHolidayApiConnector, SourceExtract
from data_pipeline.loading.loader import load_raw, write_quarantine
from data_pipeline.quality.checks import persist_results, run_quality_checks
from data_pipeline.specs import LOAD_ORDER, SPECS
from data_pipeline.validation.referential import enforce_referential_integrity, max_event_date
from data_pipeline.validation.schemas import validate_rows

log = logging.getLogger(__name__)


@dataclass
class IngestionReport:
    run_id: UUID
    datasets: dict[str, dict] = field(default_factory=dict)
    referential_findings: list[dict] = field(default_factory=list)
    validation_findings: dict[str, list] = field(default_factory=dict)
    quality_summary: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "run_id": str(self.run_id),
            "datasets": self.datasets,
            "referential_findings": self.referential_findings,
            "validation_findings": self.validation_findings,
            "quality_summary": self.quality_summary,
            "totals": {
                "rows_read": sum(d["rows_read"] for d in self.datasets.values()),
                "rows_loaded": sum(d["rows_loaded"] for d in self.datasets.values()),
                "rows_quarantined": sum(d["rows_quarantined"] for d in self.datasets.values()),
                "duplicates_removed": sum(d["duplicates_removed"] for d in self.datasets.values()),
            },
        }


def _schema_hash(columns: list[str]) -> str:
    return hashlib.sha256(json.dumps(columns).encode()).hexdigest()


def extract_all(source_dir: Path, seeds_dir: Path, use_holiday_api: bool, countries: list[str],
                years: list[int]) -> dict[str, SourceExtract]:
    csv = CsvConnector(source_dir)
    extracts = {name: csv.extract(name) for name in LOAD_ORDER if name != "public_holidays"}
    holidays = PublicHolidayApiConnector(seeds_dir / "public_holidays.csv")
    extracts["public_holidays"] = holidays.extract(countries, years, use_api=use_holiday_api)
    return extracts


def run_ingestion(engine: Engine, run_id: UUID, source_dir: Path, seeds_dir: Path,
                  use_holiday_api: bool = True) -> IngestionReport:
    source_dir = Path(source_dir)
    geo_extract = CsvConnector(source_dir).extract("geography")
    countries = sorted(geo_extract.frame["country_code"].str.strip().str.upper().unique())
    manifest_path = source_dir / "generation_manifest.json"
    years = list(range(date.today().year - 3, date.today().year + 1))  # without a manifest
    if manifest_path.exists():
        cfg = json.loads(manifest_path.read_text())["config"]
        years = list(range(int(cfg["start_date"][:4]), int(cfg["end_date"][:4]) + 1))
    extracts = extract_all(source_dir, seeds_dir, use_holiday_api, countries, years)

    report = IngestionReport(run_id)
    results: dict[str, CleanResult] = {}
    for name in LOAD_ORDER:
        ext = extracts[name]
        res = clean_dataset(ext.frame, SPECS[name], context={"geography": results.get("geography") and results["geography"].frame})
        res.notes.extend(ext.notes)
        report.validation_findings[name] = validate_rows(res)
        results[name] = res
    report.referential_findings = enforce_referential_integrity(results)

    with engine.connect() as conn:
        previous = {
            row.dataset: row.schema_hash
            for row in conn.execute(text(
                """SELECT DISTINCT ON (dataset) dataset, schema_hash FROM ops.dataset_loads
                   ORDER BY dataset, loaded_at DESC"""))
        }
    loaded = load_raw(engine, results, run_id)
    write_quarantine(engine, results, run_id)

    load_rows = []
    for name in LOAD_ORDER:
        ext, res = extracts[name], results[name]
        source_cols = list(ext.frame.columns)
        shash = _schema_hash(source_cols)
        stats = {
            "source_type": ext.source_type,
            "rows_read": res.rows_read,
            "duplicates_removed": res.duplicates_removed,
            "rows_quarantined": res.rows_quarantined,
            "rows_loaded": loaded.get(name, 0),
            "values_standardised": res.values_standardised,
            "missing_values_filled": res.missing_values_filled,
            "schema_changed": bool(previous.get(name) and previous[name] != shash),
            "quarantine_rules": {q.rule: len(q.frame) for q in res.quarantined},
            "notes": res.notes,
        }
        evt = max_event_date(res, SPECS[name].event_date)
        report.datasets[name] = stats
        load_rows.append({
            "run_id": str(run_id), "dataset": name, "source_type": ext.source_type, "source_uri": ext.source_uri,
            "checksum": ext.checksum, "source_modified_at": ext.source_modified_at, "rows_read": res.rows_read,
            "duplicates_removed": res.duplicates_removed, "rows_quarantined": res.rows_quarantined,
            "rows_loaded": loaded.get(name, 0), "values_standardised": res.values_standardised,
            "missing_values_filled": res.missing_values_filled,
            "null_counts": json.dumps({c: int(v) for c, v in res.frame.isna().sum().items() if v}),
            "columns": json.dumps(source_cols), "schema_hash": shash, "schema_changed": stats["schema_changed"],
            "max_event_date": evt.date() if evt is not None else None, "notes": json.dumps(res.notes),
        })

    checks = run_quality_checks(engine, run_id, report.datasets)
    with engine.begin() as conn:
        conn.execute(text(
            """INSERT INTO ops.dataset_loads (run_id, dataset, source_type, source_uri, checksum, source_modified_at,
               rows_read, duplicates_removed, rows_quarantined, rows_loaded, values_standardised, missing_values_filled,
               null_counts, columns, schema_hash, schema_changed, max_event_date, notes)
               VALUES (:run_id, :dataset, :source_type, :source_uri, :checksum, :source_modified_at, :rows_read,
               :duplicates_removed, :rows_quarantined, :rows_loaded, :values_standardised, :missing_values_filled,
               CAST(:null_counts AS jsonb), CAST(:columns AS jsonb), :schema_hash, :schema_changed, :max_event_date,
               CAST(:notes AS jsonb))"""), load_rows)
    persist_results(engine, run_id, checks)
    for c in checks:
        report.quality_summary[c.status] = report.quality_summary.get(c.status, 0) + 1
    log.info("Ingestion complete: %s", report.to_dict()["totals"])
    return report
