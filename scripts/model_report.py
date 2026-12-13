"""Print the evaluation of the latest model refresh and check anomaly recovery of the injected events.

Reads only what the pipeline stored (``ml.model_runs``, ``ml.anomalies``, ``ml.forecast_points``), so the
figures in ANALYTICS_METHODOLOGY.md can be reproduced from any built warehouse:

    python scripts/model_report.py
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT)]

from sqlalchemy import text  # noqa: E402

from app.database.session import get_engine  # noqa: E402
from app.services.analytics_service import scenario_event_list  # noqa: E402

# Which detector output counts as recovering each event (metric, dimension value or None for any).
EVENT_SIGNATURES = {
    "EU_ELECTRONICS_DISRUPTION": ("net_sales", "Europe"),
    "HEADPHONES_DEFECT_RETURNS": ("return_rate", None),
    "SITE_OUTAGE": ("orders", "overall"),
    "APAC_CARRIER_DELAYS": ("avg_days_to_deliver", "Asia Pacific"),
    # Not modelled by the anomaly detector (see ANALYTICS_METHODOLOGY): reported for completeness.
    "NA_PAID_SOCIAL_EFFICIENCY_DROP": ("paid_social", None),
    "SUPPLIER_LEAD_TIME_SHOCK": ("stockout", None),
}


def main() -> int:
    eng = get_engine()
    with eng.connect() as conn:
        runs = [dict(r) for r in conn.execute(text("""
            WITH latest AS (
                SELECT DISTINCT ON (model_family) model_family, params->>'refresh_id' AS rid
                FROM ml.model_runs ORDER BY model_family, trained_at DESC)
            SELECT m.model_family, m.model_name, m.is_selected, m.data_cutoff, m.metrics,
                   coalesce(m.params->>'series', m.params->>'region', '') AS series
            FROM ml.model_runs m JOIN latest l ON l.model_family = m.model_family
                 AND coalesce(m.params->>'refresh_id', '') = coalesce(l.rid, '')
            ORDER BY 1, series, 3 DESC, 2""")).mappings()]
        hi = conn.execute(text("SELECT max(order_date) FROM analytics.fact_orders")).scalar()
        horizon = conn.execute(text("""
            SELECT min(forecast_date), max(forecast_date) FROM ml.forecast_points f JOIN ml.model_runs m USING (model_run_id)
            WHERE f.point_type = 'forecast' AND m.is_selected AND m.trained_at = (
                SELECT max(trained_at) FROM ml.model_runs WHERE model_family = 'forecasting')""")).one()
        anomalies = [dict(r) for r in conn.execute(text("""
            SELECT a.metric, a.grain, a.dimension, a.dimension_value, a.period_start, a.period_end, a.score, a.severity
            FROM ml.anomalies a JOIN ml.model_runs m USING (model_run_id)
            WHERE m.trained_at = (SELECT max(trained_at) FROM ml.model_runs WHERE model_family = 'anomaly')""")).mappings()]
    print(f"Data history ends {hi}; forecast horizon {horizon[0]} -> {horizon[1]}")
    for r in runs:
        keep = {k: v for k, v in (r["metrics"] or {}).items() if not isinstance(v, dict | list)}
        print(f"{r['model_family']:12s} {r['series'][:22]:22s} {r['model_name']:22s} selected={r['is_selected']!s:5s} "
              f"{json.dumps(keep, default=str)[:300]}")
    print(f"\nAnomalies in the latest run: {len(anomalies)}")
    for ev in scenario_event_list(hi):
        start, end = date.fromisoformat(ev["start"]), date.fromisoformat(ev["end"])
        metric, dim = EVENT_SIGNATURES[ev["id"]]
        hits = [a for a in anomalies if a["period_start"] <= end and a["period_end"] >= start
                and (metric is None or metric in a["metric"])
                and (dim is None or dim in f"{a['dimension']} {a['dimension_value'] or ''}")]
        best = max(hits, key=lambda a: abs(a["score"]), default=None)
        print(f"{ev['id']:32s} {ev['start']}..{ev['end']}  "
              + (f"RECOVERED: {best['metric']} {best['dimension']}={best['dimension_value']} "
                 f"{best['period_start']}..{best['period_end']} z={best['score']:.1f} ({best['severity']})"
                 if best else "not detected"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
