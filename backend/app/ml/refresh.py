"""Pipeline step: retrain/evaluate all models and persist results to the ``ml`` schema.

Every run writes new ``ml.model_runs`` rows (one per candidate model, with metrics) and marks
the selected model. Previous runs' outputs are kept for audit; the API reads the latest
selected run per family.
"""

from __future__ import annotations

import json
import logging
import math
import time
from datetime import date
from uuid import UUID, uuid4

import joblib
import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.core.config import Settings
from app.ml import anomaly, churn, forecasting
from app.ml.timeseries import load_daily_series, load_holiday_counts

log = logging.getLogger(__name__)


def _clean(obj):
    """Make nested results JSON-safe (NaN -> None, numpy -> python, dates -> ISO)."""
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_clean(v) for v in obj]
    if isinstance(obj, float | np.floating):
        f = float(obj)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, date | pd.Timestamp):
        return obj.isoformat()
    return obj


def _insert_run(conn, family: str, name: str, cutoff, params: dict, metrics: dict, evaluation: dict | None,
                selected: bool, artifact: str | None = None, notes: str | None = None) -> UUID:
    run_id = uuid4()
    conn.execute(text("""
        INSERT INTO ml.model_runs (model_run_id, model_family, model_name, data_cutoff, params, metrics, evaluation,
                                   is_selected, artifact_path, notes)
        VALUES (:id, :f, :n, :c, CAST(:p AS jsonb), CAST(:m AS jsonb), CAST(:e AS jsonb), :s, :a, :notes)"""),
        {"id": str(run_id), "f": family, "n": name, "c": cutoff, "p": json.dumps(_clean(params)),
         "m": json.dumps(_clean(metrics)), "e": json.dumps(_clean(evaluation)) if evaluation is not None else None,
         "s": selected, "a": artifact, "notes": notes})
    return run_id


def refresh_forecasts(engine: Engine, settings: Settings) -> dict:
    batch = str(uuid4())
    holidays = load_holiday_counts(engine)
    out = {}
    targets = [("overall", load_daily_series(engine, "net_sales"))]
    targets.append(("region", load_daily_series(engine, "net_sales", "region")))
    with engine.begin() as conn:
        conn.execute(text("UPDATE ml.model_runs SET is_selected = false WHERE model_family = 'forecasting'"))
        for dim, df in targets:
            for key, g in df.groupby("key"):
                series = g.set_index("ds")["y"].asfreq("D").fillna(0.0)
                res = forecasting.select_and_forecast(series, holidays)
                metric = "net_sales" if dim == "overall" else f"net_sales:{key}"
                selected_id = None
                for name, summ in res["summary"].items():
                    rid = _insert_run(
                        conn, "forecasting", name, series.index[-1].date(),
                        {"series": metric, "horizon_days": forecasting.HORIZON, "folds": forecasting.N_FOLDS,
                         "refresh_id": batch},
                        {k: v for k, v in summ.items() if k != "folds"}, {"folds": summ["folds"]},
                        selected=name == res["selected"],
                        notes=f"best baseline: {res['best_baseline']}; MAPE improvement of selected vs best baseline: "
                              f"{res['mape_improvement_vs_baseline']:.1%}" if name == res["selected"] else None)
                    if name == res["selected"]:
                        selected_id = rid
                pts = res["backtest_points"].assign(point_type="backtest")
                fc = res["forecast"].assign(point_type="forecast", actual=np.nan)
                rows = pd.concat([pts, fc], ignore_index=True)
                conn.execute(text("""
                    INSERT INTO ml.forecast_points (model_run_id, metric, forecast_date, point_type, actual, predicted,
                                                    lower_80, upper_80, lower_95, upper_95)
                    VALUES (:r, :m, :d, :t, :a, :p, :l80, :u80, :l95, :u95)"""),
                    [{"r": str(selected_id), "m": metric, "d": row.ds.date(), "t": row.point_type,
                      "a": None if pd.isna(row.actual) else float(row.actual), "p": float(row.predicted),
                      "l80": None if pd.isna(row.lower_80) else float(row.lower_80),
                      "u80": None if pd.isna(row.upper_80) else float(row.upper_80),
                      "l95": None if pd.isna(row.lower_95) else float(row.lower_95),
                      "u95": None if pd.isna(row.upper_95) else float(row.upper_95)} for row in rows.itertuples()])
                out[metric] = {"selected": res["selected"], "mape": res["summary"][res["selected"]]["mean_mape"],
                               "improvement_vs_baseline": res["mape_improvement_vs_baseline"]}
    return out


def refresh_churn(engine: Engine, settings: Settings) -> dict:
    data = churn.load_churn_data(engine)
    res = churn.train_and_evaluate(data)
    settings.model_dir.joinpath("churn").mkdir(parents=True, exist_ok=True)
    artifact = settings.model_dir / "churn" / "churn_model.joblib"
    joblib.dump({"model": res["model"], "threshold": res["threshold"], "features": churn.FEATURES}, artifact)
    scores = churn.score_customers(data, res["model"], res["threshold"])
    batch = str(uuid4())
    with engine.begin() as conn:
        conn.execute(text("UPDATE ml.model_runs SET is_selected = false WHERE model_family = 'churn'"))
        selected_id = None
        for name, r in res["results"].items():
            is_sel = name == res["selected"]
            rid = _insert_run(
                conn, "churn", name, data.as_of.date(),
                {"definition": res["definition"], "cutoffs": res["cutoffs"], "rows": res["rows"],
                 "label_window_days": churn.LABEL_WINDOW_DAYS, "refresh_id": batch},
                r["test"], {"validation": r["validation"], "test": r["test"],
                            "feature_importance": res["feature_importance"] if is_sel else None},
                selected=is_sel, artifact=str(artifact.relative_to(settings.model_dir.parent)) if is_sel else None)
            if is_sel:
                selected_id = rid
        conn.execute(text("""
            INSERT INTO ml.churn_scores (model_run_id, customer_id, as_of_date, churn_probability, risk_tier, recency_days,
                                         orders_365d, revenue_365d, top_drivers)
            VALUES (:r, :c, :d, :p, :t, :rec, :o, :rev, CAST(:drv AS jsonb))"""),
            [{"r": str(selected_id), "c": cid, "d": row.as_of_date, "p": float(row.churn_probability),
              "t": row.risk_tier, "rec": int(row.recency_days), "o": int(row.orders_365d),
              "rev": float(row.revenue_365d), "drv": json.dumps(row.top_drivers)} for cid, row in scores.iterrows()])
    return {"selected": res["selected"], "test": _clean(res["results"][res["selected"]]["test"]),
            "scored_customers": len(scores), "risk_tiers": scores.risk_tier.value_counts().to_dict()}


def refresh_anomalies(engine: Engine, settings: Settings) -> dict:
    found = anomaly.detect_all(engine)
    with engine.begin() as conn:
        conn.execute(text("UPDATE ml.model_runs SET is_selected = false WHERE model_family = 'anomaly'"))
        rid = _insert_run(conn, "anomaly", "calendar_regression_mad+binomial_bh", None,
                          {"z_threshold": anomaly.Z_THRESHOLD, "delivery_maturity_days": anomaly.DELIVERY_MATURITY_DAYS},
                          {"anomalies": len(found),
                           "by_severity": pd.Series([a["severity"] for a in found]).value_counts().to_dict() if found else {}},
                          None, selected=True)
        if found:
            conn.execute(text("""
                INSERT INTO ml.anomalies (model_run_id, metric, grain, dimension, dimension_value, period_start, period_end,
                    observed, expected, lower_bound, upper_bound, score, direction, severity, method, evidence,
                    possible_explanations)
                VALUES (:r, :metric, :grain, :dimension, :dimension_value, :period_start, :period_end, :observed, :expected,
                    :lower_bound, :upper_bound, :score, :direction, :severity, :method, CAST(:evidence AS jsonb),
                    CAST(:possible_explanations AS jsonb))"""),
                [{**a, "r": str(rid), "evidence": json.dumps(_clean(a["evidence"])),
                  "possible_explanations": json.dumps(a["possible_explanations"])} for a in found])
    return {"anomalies": len(found)}


def refresh_all_models(engine: Engine, settings: Settings) -> dict:
    out = {}
    for name, fn in (("forecasting", refresh_forecasts), ("churn", refresh_churn), ("anomaly", refresh_anomalies)):
        t = time.perf_counter()
        out[name] = fn(engine, settings)
        out[name]["duration_s"] = round(time.perf_counter() - t, 1)
        log.info("Model family %s refreshed in %.1fs", name, out[name]["duration_s"])
    return out
