"""Anomaly detection.

1. Metric series (daily net sales and orders overall, net sales by region and by category,
   daily new customers, delivery time by region): fit the calendar regression from
   ``timeseries.py`` on log values (weekday, yearly seasonality, retail events, holidays,
   trend), then score residuals with a robust z-score ``(r - median) / (1.4826 * MAD)``.
   Seasonal peaks such as Black Friday are therefore *expected* and not flagged; only
   departures from the seasonal expectation are. Consecutive flagged days form one episode.

2. Product return rates (monthly): one-sided binomial test of the month's returns against
   the product's trailing 12-month rate, with Benjamini-Hochberg FDR control across all
   product-months.

This is a retrospective scan of history (the model sees the whole series), which suits
monitoring dashboards and investigations; it is not a real-time detector.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy.stats import binomtest
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.ml.timeseries import default_spec, design_matrix, load_daily_series, load_holiday_counts

log = logging.getLogger(__name__)

Z_THRESHOLD = 3.5
MAD_SCALE = 1.4826
# Delivery times for the most recent orders are right-censored (only fast deliveries have
# completed), so the final weeks are excluded from delivery-time scoring.
DELIVERY_MATURITY_DAYS = 21


def severity(z: float) -> str:
    a = abs(z)
    return "critical" if a >= 8 else "high" if a >= 6 else "medium" if a >= 4.5 else "low"


def weekly_design(days: pd.DatetimeIndex, spec, holidays: pd.Series | None) -> pd.DataFrame:
    """Average the daily design matrix within each week (weekday dummies become constant and are dropped)."""
    daily = design_matrix(days, spec, holidays)
    daily = daily.drop(columns=[c for c in daily.columns if c.startswith("dow_")])
    # event days fall in the same week, so collapse them into single weekly regressors
    bf = [c for c in daily.columns if c.startswith("bf_")]
    xmas = [c for c in daily.columns if c.startswith("day_")]
    daily["black_friday_days"] = daily[bf].sum(axis=1)
    daily["year_end_days"] = daily[xmas].sum(axis=1)
    return daily.drop(columns=bf + xmas).resample("W-SUN").mean()


def to_weekly(series: pd.Series) -> pd.Series:
    """Sum daily values into full Monday-Sunday weeks (partial first/last weeks dropped)."""
    counts = series.resample("W-SUN").count()
    weekly = series.resample("W-SUN").sum()
    return weekly[counts == 7]


def robust_residual_scores(series: pd.Series, holidays: pd.Series | None, log_transform: bool = True,
                           grain: str = "day") -> pd.DataFrame:
    y = np.log1p(series.clip(lower=0)) if log_transform else series.astype(float)
    if grain == "week":
        days = pd.date_range(series.index[0] - pd.Timedelta(days=6), series.index[-1], freq="D")
        spec = default_spec(days[0], days[-1])
        X = weekly_design(days, spec, holidays).reindex(series.index)
    else:
        spec = default_spec(series.index[0], series.index[-1])
        X = design_matrix(series.index, spec, holidays)
    fit = sm.OLS(y.to_numpy(), X).fit()
    fitted = fit.fittedvalues
    resid = y.to_numpy() - fitted
    med = np.median(resid)
    mad = np.median(np.abs(resid - med)) * MAD_SCALE or 1e-9
    z = (resid - med) / mad
    inv = np.expm1 if log_transform else (lambda v: v)
    return pd.DataFrame({
        "observed": series.to_numpy(),
        "expected": inv(fitted + med),
        "lower": inv(fitted + med - Z_THRESHOLD * mad),
        "upper": inv(fitted + med + Z_THRESHOLD * mad),
        "z": z,
    }, index=series.index)


def episodes(scores: pd.DataFrame, threshold: float = Z_THRESHOLD, step_days: int = 1) -> list[dict]:
    flagged = scores[np.abs(scores.z) >= threshold]
    out: list[dict] = []
    for ds, row in flagged.iterrows():
        direction = "spike" if row.z > 0 else "drop"
        if out and out[-1]["direction"] == direction and (ds - out[-1]["period_end"]).days <= step_days:
            ep = out[-1]
            ep["period_end"] = ds
            ep["observed"] += row.observed
            ep["expected"] += row.expected
            ep["lower"] += row.lower
            ep["upper"] += row.upper
            ep["days"] += 1
            if abs(row.z) > abs(ep["score"]):
                ep["score"] = float(row.z)
        else:
            out.append({"period_start": ds, "period_end": ds, "observed": float(row.observed),
                        "expected": float(row.expected), "lower": float(row.lower), "upper": float(row.upper),
                        "score": float(row.z), "direction": direction, "days": 1})
    return out


def _context(engine: Engine) -> dict[str, pd.DataFrame]:
    with engine.connect() as conn:
        return {
            "dates": pd.read_sql(text("SELECT full_date, holidays, is_black_friday_weekend FROM analytics.dim_date"),
                                 conn, parse_dates=["full_date"]).set_index("full_date"),
            "geo": pd.read_sql(text("SELECT country_code, region FROM analytics.dim_geography"), conn),
            "spend": pd.read_sql(text("""SELECT spend_date, marketing_channel, target_region, SUM(spend_usd) spend
                                         FROM analytics.fact_marketing_spend GROUP BY 1, 2, 3"""), conn,
                                 parse_dates=["spend_date"]),
            "stock": pd.read_sql(text("""SELECT snapshot_date, category, AVG(is_stockout::int) stockout_rate
                                         FROM analytics.fact_inventory_snapshots GROUP BY 1, 2"""), conn,
                                 parse_dates=["snapshot_date"]),
        }


def _explanations(metric: str, dimension: str, value: str, ep: dict, ctx: dict, region_breakdown: dict | None) -> list[str]:
    """Plausible, data-backed hypotheses. They are prompts for investigation, not causal claims."""
    hyps: list[str] = []
    start, end = ep["period_start"], ep["period_end"]
    dates = ctx["dates"].loc[start:end]
    region = value.split(" / ")[0] if dimension in ("region", "region_category") else None
    countries = set(ctx["geo"].country_code if region is None else ctx["geo"][ctx["geo"].region == region].country_code)
    hol = sorted({h.strip() for day in dates.holidays.dropna() for h in day.split(";")
                  if h.strip()[:2] in countries})
    if hol and (region is not None or len(hol) >= 3 or ep["days"] <= 3):
        hyps.append(f"Public holidays in affected countries during the window: {'; '.join(hol)[:220]}")
    if dates.is_black_friday_weekend.any():
        hyps.append("Falls in the Black Friday weekend; the deviation is beyond the usual event uplift")
    if metric in ("net_sales", "orders", "new_customers"):
        sp = ctx["spend"]
        win = sp[(sp.spend_date >= start) & (sp.spend_date <= end)]
        base = sp[(sp.spend_date >= start - pd.Timedelta(days=28)) & (sp.spend_date < start)]
        if dimension == "region":
            win, base = win[win.target_region == value], base[base.target_region == value]
        days = (end - start).days + 1
        if len(base) and start - pd.Timedelta(days=28) >= sp.spend_date.min():
            ratio = (win.spend.sum() / days) / (base.spend.sum() / 28)
            if ratio > 1.3 or ratio < 0.7:
                hyps.append(f"Marketing spend per day was {ratio - 1:+.0%} vs the prior 4 weeks")
    if dimension in ("category", "region_category") and metric == "net_sales":
        category = value.split(" / ")[-1]
        st = ctx["stock"]
        w = st[(st.category == category) & (st.snapshot_date >= start) & (st.snapshot_date <= end + pd.Timedelta(days=6))]
        before = st[(st.category == category) & (st.snapshot_date < start) & (st.snapshot_date >= start - pd.Timedelta(days=182))]
        if len(w) and w.stockout_rate.mean() > max(0.05, 2 * before.stockout_rate.mean()):
            hyps.append(f"Correlated signal: {w.stockout_rate.mean():.0%} of {category} product-weeks were stocked out "
                        f"in the window (vs {before.stockout_rate.mean():.0%} in the prior 6 months)")
    if region_breakdown:
        top = region_breakdown[0]
        hyps.append(f"Largest contributor: {top['dimension']} '{top['value']}' "
                    f"({top['observed'] - top['expected']:+,.0f} vs expected)")
    if ep["days"] == 1 and ep["direction"] == "drop" and metric in ("orders", "net_sales") and dimension == "overall":
        hyps.append("Single-day company-wide drop: check platform availability / checkout incidents for that day")
    if not hyps:
        hyps.append("No supporting signal found in calendar, marketing or inventory data; investigate operations data")
    return hyps


def detect_series_anomalies(engine: Engine) -> list[dict]:
    """Daily grain for company-level series; weekly grain for lower-volume breakdowns."""
    holidays = load_holiday_counts(engine)
    ctx = _context(engine)
    with engine.connect() as conn:
        signups = pd.read_sql(text("""SELECT signup_date ds, 'overall' AS key, COUNT(*)::float y FROM analytics.dim_customer
                                      WHERE NOT is_legacy GROUP BY 1"""), conn, parse_dates=["ds"])
        delivery = pd.read_sql(text("""SELECT order_date ds, region AS key, SUM(days_to_deliver)::float y, COUNT(*)::float n
                                       FROM analytics.fact_orders WHERE delivered_date IS NOT NULL
                                         AND order_date <= (SELECT MAX(order_date) FROM analytics.fact_orders) - :m
                                       GROUP BY 1, 2"""), conn, params={"m": DELIVERY_MATURITY_DAYS},
                               parse_dates=["ds"])
        region_cat = pd.read_sql(text("""SELECT order_date ds, region || ' / ' || category AS key, SUM(net_sales)::float y
                                         FROM analytics.fact_sales WHERE is_revenue_order GROUP BY 1, 2"""),
                                 conn, parse_dates=["ds"])
    # (metric, dimension, frame, grain, aggregation)
    series_sets = [
        ("net_sales", "overall", load_daily_series(engine, "net_sales"), "day", "sum"),
        ("orders", "overall", load_daily_series(engine, "orders"), "day", "sum"),
        ("new_customers", "overall", signups, "day", "sum"),
        ("net_sales", "region", load_daily_series(engine, "net_sales", "region"), "week", "sum"),
        ("net_sales", "category", load_daily_series(engine, "net_sales", "category"), "week", "sum"),
        ("net_sales", "region_category", region_cat, "week", "sum"),
        ("avg_days_to_deliver", "region", delivery, "week", "mean"),
    ]
    scored: dict[tuple[str, str], dict[str, pd.DataFrame]] = {}
    grains: dict[tuple[str, str], str] = {}
    for metric, dimension, df, grain, agg in series_sets:
        grains[(metric, dimension)] = grain
        for key, g in df.groupby("key"):
            g = g.set_index("ds").sort_index()
            full = pd.date_range(g.index.min(), g.index.max(), freq="D")
            if agg == "mean":  # weighted weekly mean (e.g. delivery days per delivered order)
                num, den = g["y"].reindex(full, fill_value=0.0), g["n"].reindex(full, fill_value=0.0)
                s = (to_weekly(num) / to_weekly(den).replace(0, np.nan)).dropna()
            else:
                s = g["y"].reindex(full, fill_value=0.0)
                s = to_weekly(s) if grain == "week" else s
            if len(s) < 52:
                continue
            scored.setdefault((metric, dimension), {})[key] = robust_residual_scores(s, holidays, True, grain)
    results: list[dict] = []
    for (metric, dimension), by_key in scored.items():
        grain = grains[(metric, dimension)]
        for key, sc in by_key.items():
            for ep in episodes(sc, step_days=7 if grain == "week" else 1):
                if grain == "week":
                    ep["period_start"] = ep["period_start"] - pd.Timedelta(days=6)  # index is the week's Sunday
                    if metric == "avg_days_to_deliver":  # averages, not sums, across merged weeks
                        for k in ("observed", "expected", "lower", "upper"):
                            ep[k] /= ep["days"]
                breakdown = _breakdown(scored, ep) if (metric == "net_sales" and dimension in ("overall", "region")) else None
                if breakdown and dimension == "region":
                    breakdown = [b for b in breakdown if b["dimension"] == "region_category" and b["value"].startswith(key)]
                units = "weeks" if grain == "week" else "days"
                ep_out = {
                    "metric": metric, "grain": grain, "dimension": dimension, "dimension_value": key,
                    "period_start": ep["period_start"].date(), "period_end": ep["period_end"].date(),
                    "observed": ep["observed"], "expected": ep["expected"], "lower_bound": ep["lower"],
                    "upper_bound": ep["upper"], "score": ep["score"], "direction": ep["direction"],
                    "severity": severity(ep["score"]),
                    "method": f"calendar-regression residual ({'daily' if grain == 'day' else 'weekly'}), robust z-score (MAD), |z| >= {Z_THRESHOLD}",
                    "evidence": {units: ep["days"], "deviation": ep["observed"] - ep["expected"],
                                 "deviation_pct": (ep["observed"] / ep["expected"] - 1) if ep["expected"] else None,
                                 "contributors": breakdown},
                }
                ep_out["possible_explanations"] = _explanations(metric, dimension, key, ep, ctx, breakdown)
                results.append(ep_out)
    return results


def _breakdown(scored: dict, ep: dict) -> list[dict]:
    rows = []
    for dim in ("region", "category", "region_category"):
        for key, sc in scored.get(("net_sales", dim), {}).items():
            w = sc.loc[ep["period_start"]:ep["period_end"] + pd.Timedelta(days=6)]
            rows.append({"dimension": dim, "value": key, "observed": float(w.observed.sum()),
                         "expected": float(w.expected.sum())})
    rows.sort(key=lambda r: -abs(r["observed"] - r["expected"]))
    return rows[:5]


def detect_return_rate_anomalies(engine: Engine, fdr: float = 0.01) -> list[dict]:
    with engine.connect() as conn:
        pm = pd.read_sql(text("""
            SELECT s.product_id, p.product_name, p.category, date_trunc('month', s.order_date)::date AS month_start,
                   SUM(s.quantity)::int AS units, SUM(s.returned_quantity)::int AS returned
            FROM analytics.fact_sales s JOIN analytics.dim_product p USING (product_id)
            WHERE s.is_revenue_order GROUP BY 1, 2, 3, 4 ORDER BY 1, 4"""), conn, parse_dates=["month_start"])
        reasons = pd.read_sql(text("""
            SELECT product_id, date_trunc('month', order_date)::date AS month_start, return_reason, COUNT(*) n
            FROM analytics.fact_returns GROUP BY 1, 2, 3"""), conn, parse_dates=["month_start"])
    pm = pm.sort_values(["product_id", "month_start"])
    g = pm.groupby("product_id")
    pm["trail_units"] = g.units.transform(lambda s: s.shift(1).rolling(12, min_periods=3).sum())
    pm["trail_returned"] = g.returned.transform(lambda s: s.shift(1).rolling(12, min_periods=3).sum())
    pm["baseline_rate"] = (pm.trail_returned / pm.trail_units).clip(lower=0.005)
    cand = pm[(pm.units >= 10) & (pm.returned >= 5) & pm.baseline_rate.notna()].copy()
    cand["p_value"] = [binomtest(int(r), int(n), float(p), alternative="greater").pvalue
                       for r, n, p in zip(cand.returned, cand.units, cand.baseline_rate, strict=True)]
    # Benjamini-Hochberg
    m = len(cand)
    order = np.argsort(cand.p_value.to_numpy())
    ranks = np.empty(m)
    ranks[order] = np.arange(1, m + 1)
    cand["q_value"] = np.minimum.accumulate((cand.p_value.to_numpy() * m / ranks)[order][::-1])[::-1][np.argsort(order)]
    hits = cand[(cand.q_value <= fdr) & (cand.returned / cand.units > 2 * cand.baseline_rate)]
    out = []
    for _, r in hits.iterrows():
        rr = reasons[(reasons.product_id == r.product_id) & (reasons.month_start == r.month_start)].sort_values("n", ascending=False)
        top_reason = rr.iloc[0] if len(rr) else None
        rate = r.returned / r.units
        z = (r.returned - r.units * r.baseline_rate) / np.sqrt(r.units * r.baseline_rate * (1 - r.baseline_rate))
        expl = []
        if top_reason is not None:
            expl.append(f"Most common return reason: '{top_reason.return_reason}' ({int(top_reason.n)} of {int(rr.n.sum())} returns)")
            if top_reason.return_reason == "Defective":
                expl.append("Concentration of 'Defective' returns suggests a product quality or batch issue")
        out.append({
            "metric": "return_rate", "grain": "month", "dimension": "product", "dimension_value": r.product_name,
            "period_start": r.month_start.date(), "period_end": (r.month_start + pd.offsets.MonthEnd(0)).date(),
            "observed": float(rate), "expected": float(r.baseline_rate), "lower_bound": None,
            "upper_bound": None, "score": float(z), "direction": "spike", "severity": severity(z),
            "method": f"one-sided binomial test vs trailing 12-month rate, Benjamini-Hochberg FDR <= {fdr}",
            "evidence": {"units_sold": int(r.units), "units_returned": int(r.returned), "p_value": float(r.p_value),
                         "q_value": float(r.q_value), "category": r.category},
            "possible_explanations": expl or ["No dominant return reason recorded"],
        })
    return out


def detect_all(engine: Engine) -> list[dict]:
    return detect_series_anomalies(engine) + detect_return_rate_anomalies(engine)
