"""Customer churn prediction.

Definition (documented in ANALYTICS_METHODOLOGY.md)
    At a cutoff date T, an *eligible* customer (signed up on/before T with at least one revenue
    order in (T-365, T]) is labelled **churned** if they place **no revenue order in (T, T+90]**.
    This is an inactivity-based proxy: the business has no subscription to cancel.

Leakage prevention
    * Features use only information knowable at T: orders dated <= T, returns dated <= T,
      deliveries completed <= T. Signup attributes are static.
    * Splits are out-of-time: training cutoffs precede validation cutoffs, which precede the
      test cutoff; label windows never overlap the next split's feature window ordering.
    * ``backend/tests/test_churn_leakage.py`` checks that features are unchanged when post-cutoff data change.

Models: logistic regression (scaled, one-hot) and histogram gradient boosting, compared with a
rule baseline (recency only). Selection by validation ROC-AUC; the decision threshold maximises
validation F1; final metrics are reported on the untouched test cutoff.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sqlalchemy import text
from sqlalchemy.engine import Engine

log = logging.getLogger(__name__)

LABEL_WINDOW_DAYS = 90
ELIGIBILITY_DAYS = 365
NUMERIC = [
    "recency_days", "tenure_days", "orders_90d", "orders_180d", "orders_365d", "orders_lifetime",
    "revenue_365d", "aov_365d", "order_trend_90d", "avg_gap_days", "days_since_first_order",
    "return_rate_365d", "discount_order_share_365d", "late_delivery_rate_365d", "categories_365d",
]
CATEGORICAL = ["segment", "region", "acquisition_channel"]
FEATURES = NUMERIC + CATEGORICAL + ["email_opt_in"]


@dataclass
class ChurnData:
    orders: pd.DataFrame
    returns: pd.DataFrame
    lines: pd.DataFrame
    customers: pd.DataFrame
    as_of: pd.Timestamp


def load_churn_data(engine: Engine) -> ChurnData:
    with engine.connect() as conn:
        orders = pd.read_sql(text("""
            SELECT order_id, customer_id, order_date, net_sales, discount_pct, delivered_date, is_on_time
            FROM analytics.fact_orders WHERE is_revenue_order"""), conn,
            parse_dates=["order_date", "delivered_date"])
        returns = pd.read_sql(text("SELECT customer_id, return_date, refund_amount_usd FROM analytics.fact_returns"),
                              conn, parse_dates=["return_date"])
        lines = pd.read_sql(text("SELECT customer_id, order_date, category FROM analytics.fact_sales WHERE is_revenue_order"),
                            conn, parse_dates=["order_date"])
        customers = pd.read_sql(text("""SELECT customer_id, signup_date, segment, region, acquisition_channel,
                                         email_opt_in FROM analytics.dim_customer"""), conn, parse_dates=["signup_date"])
    return ChurnData(orders, returns, lines, customers, orders.order_date.max())


def build_features(data: ChurnData, cutoff: pd.Timestamp) -> pd.DataFrame:
    """Point-in-time features for customers eligible at ``cutoff`` (uses only data <= cutoff)."""
    o = data.orders[data.orders.order_date <= cutoff]
    recent = o[o.order_date > cutoff - pd.Timedelta(days=ELIGIBILITY_DAYS)]
    eligible = data.customers[
        data.customers.customer_id.isin(recent.customer_id.unique()) & (data.customers.signup_date <= cutoff)
    ].set_index("customer_id")
    g = o[o.customer_id.isin(eligible.index)].sort_values("order_date").groupby("customer_id")

    def window(days: int) -> pd.DataFrame:
        return o[o.order_date > cutoff - pd.Timedelta(days=days)]

    f = pd.DataFrame(index=eligible.index)
    last = g.order_date.max()
    first = g.order_date.min()
    f["recency_days"] = (cutoff - last).dt.days
    f["days_since_first_order"] = (cutoff - first).dt.days
    f["tenure_days"] = (cutoff - eligible.signup_date).dt.days
    f["orders_lifetime"] = g.size()
    for d in (90, 180, 365):
        f[f"orders_{d}d"] = window(d).groupby("customer_id").size()
    w365 = window(365)
    f["revenue_365d"] = w365.groupby("customer_id").net_sales.sum()
    f["aov_365d"] = f["revenue_365d"] / f["orders_365d"]
    prev90 = o[(o.order_date > cutoff - pd.Timedelta(days=180)) & (o.order_date <= cutoff - pd.Timedelta(days=90))]
    f["order_trend_90d"] = f["orders_90d"].fillna(0) - prev90.groupby("customer_id").size().reindex(f.index).fillna(0)
    gaps = g.order_date.apply(lambda s: s.diff().dt.days.mean())
    f["avg_gap_days"] = gaps
    r = data.returns[(data.returns.return_date <= cutoff) & (data.returns.return_date > cutoff - pd.Timedelta(days=365))]
    f["return_rate_365d"] = r.groupby("customer_id").refund_amount_usd.sum() / f["revenue_365d"]
    f["discount_order_share_365d"] = (w365.assign(d=w365.discount_pct > 0).groupby("customer_id").d.mean())
    delivered = w365[w365.delivered_date.notna() & (w365.delivered_date <= cutoff)]
    f["late_delivery_rate_365d"] = 1 - delivered.groupby("customer_id").is_on_time.mean()
    lines = data.lines[(data.lines.order_date <= cutoff) & (data.lines.order_date > cutoff - pd.Timedelta(days=365))]
    f["categories_365d"] = lines.groupby("customer_id").category.nunique()
    count_cols = ["orders_90d", "orders_180d", "orders_365d", "revenue_365d", "return_rate_365d", "categories_365d"]
    f[count_cols] = f[count_cols].fillna(0)
    f["avg_gap_days"] = f["avg_gap_days"].fillna(f["days_since_first_order"])  # single-order customers
    f["late_delivery_rate_365d"] = f["late_delivery_rate_365d"].fillna(0)
    f["discount_order_share_365d"] = f["discount_order_share_365d"].fillna(0)
    for c in CATEGORICAL:
        f[c] = eligible[c].astype(str)
    f["email_opt_in"] = eligible["email_opt_in"].astype(int)
    f["cutoff"] = cutoff
    return f


def build_labels(data: ChurnData, cutoff: pd.Timestamp, customer_ids: pd.Index) -> pd.Series:
    future = data.orders[(data.orders.order_date > cutoff)
                         & (data.orders.order_date <= cutoff + pd.Timedelta(days=LABEL_WINDOW_DAYS))]
    active = set(future.customer_id)
    return pd.Series([0 if c in active else 1 for c in customer_ids], index=customer_ids, name="churned")


def _snapshots(data: ChurnData, cutoffs: list[pd.Timestamp]) -> pd.DataFrame:
    frames = []
    for c in cutoffs:
        f = build_features(data, c)
        f["churned"] = build_labels(data, c, f.index)
        frames.append(f.reset_index())
    return pd.concat(frames, ignore_index=True)


def split_cutoffs(as_of: pd.Timestamp) -> dict[str, list[pd.Timestamp]]:
    """Out-of-time cutoffs. The test label window ends on/before the as-of date."""
    test = (as_of - pd.Timedelta(days=LABEL_WINDOW_DAYS + 1)).normalize()
    val = [test - pd.Timedelta(days=d) for d in (180, 120)]
    train = [val[0] - pd.Timedelta(days=d) for d in range(120, 120 + 60 * 9, 60)][::-1]
    return {"train": train, "validation": val, "test": [test]}


def _make_models() -> dict[str, Pipeline]:
    pre_lr = ColumnTransformer([
        ("num", StandardScaler(), NUMERIC + ["email_opt_in"]),
        ("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL),
    ])
    pre_gb = ColumnTransformer([
        ("num", "passthrough", NUMERIC + ["email_opt_in"]),
        ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), CATEGORICAL),
    ])
    return {
        "logistic_regression": Pipeline([("pre", pre_lr), ("clf", LogisticRegression(max_iter=2000))]),
        "gradient_boosting": Pipeline([("pre", pre_gb), ("clf", HistGradientBoostingClassifier(
            max_iter=300, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=50, l2_regularization=1.0,
            random_state=42))]),
    }


def _metrics(y: np.ndarray, p: np.ndarray, threshold: float) -> dict:
    pred = (p >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y, pred, labels=[0, 1]).ravel()
    return {
        "roc_auc": float(roc_auc_score(y, p)),
        "pr_auc": float(average_precision_score(y, p)),
        "precision": float(precision_score(y, pred, zero_division=0)),
        "recall": float(recall_score(y, pred, zero_division=0)),
        "f1": float(f1_score(y, pred, zero_division=0)),
        "brier": float(brier_score_loss(y, p)),
        "threshold": float(threshold),
        "base_rate": float(y.mean()),
        "n": int(len(y)),
        "confusion_matrix": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
    }


def _best_threshold(y: np.ndarray, p: np.ndarray) -> float:
    grid = np.linspace(0.05, 0.95, 91)
    scores = [f1_score(y, (p >= t).astype(int), zero_division=0) for t in grid]
    return float(grid[int(np.argmax(scores))])


def train_and_evaluate(data: ChurnData) -> dict:
    cuts = split_cutoffs(data.as_of)
    sets = {k: _snapshots(data, v) for k, v in cuts.items()}
    X = {k: v[FEATURES] for k, v in sets.items()}
    y = {k: v["churned"].to_numpy() for k, v in sets.items()}
    results: dict[str, dict] = {}
    fitted = {}
    for name, model in _make_models().items():
        model.fit(X["train"], y["train"])
        pv = model.predict_proba(X["validation"])[:, 1]
        thr = _best_threshold(y["validation"], pv)
        pt = model.predict_proba(X["test"])[:, 1]
        results[name] = {"validation": _metrics(y["validation"], pv, thr), "test": _metrics(y["test"], pt, thr)}
        fitted[name] = model
    # rule baseline: score = recency relative to the customer's own purchase rhythm
    def rule(df: pd.DataFrame) -> np.ndarray:
        r = df["recency_days"] / df["avg_gap_days"].clip(lower=7)
        return (r / (1 + r)).to_numpy()

    thr = _best_threshold(y["validation"], rule(X["validation"]))
    results["recency_rule_baseline"] = {"validation": _metrics(y["validation"], rule(X["validation"]), thr),
                                        "test": _metrics(y["test"], rule(X["test"]), thr)}
    selected = max(fitted, key=lambda m: results[m]["validation"]["roc_auc"])
    model = fitted[selected]
    imp = permutation_importance(model, X["test"], y["test"], scoring="roc_auc", n_repeats=5, random_state=42,
                                 n_jobs=1)
    importance = sorted(
        ({"feature": f, "importance": float(m), "std": float(s)}
         for f, m, s in zip(FEATURES, imp.importances_mean, imp.importances_std, strict=True)),
        key=lambda d: -d["importance"],
    )
    return {
        "definition": f"No revenue order in the {LABEL_WINDOW_DAYS} days after the cutoff, among customers "
                      f"with >=1 order in the {ELIGIBILITY_DAYS} days before it.",
        "cutoffs": {k: [str(c.date()) for c in v] for k, v in cuts.items()},
        "rows": {k: int(len(v)) for k, v in sets.items()},
        "results": results,
        "selected": selected,
        "threshold": results[selected]["validation"]["threshold"],
        "feature_importance": importance,
        "model": model,
        "train_frames": sets,
    }


def score_customers(data: ChurnData, model: Pipeline, threshold: float) -> pd.DataFrame:
    """Score customers eligible at the as-of date (future label unknown: these are predictions)."""
    feats = build_features(data, data.as_of)
    proba = model.predict_proba(feats[FEATURES])[:, 1]
    out = feats[["recency_days", "orders_365d", "revenue_365d", "order_trend_90d", "late_delivery_rate_365d",
                 "avg_gap_days", "return_rate_365d"]].copy()
    out["churn_probability"] = proba
    high = max(threshold, 0.5)
    out["risk_tier"] = np.where(proba >= high, "high", np.where(proba >= threshold * 0.6, "medium", "low"))
    out["top_drivers"] = [_signals(row) for _, row in out.iterrows()]
    out["as_of_date"] = data.as_of.date()
    return out


def _signals(row: pd.Series) -> list[str]:
    """Observable risk signals (descriptive, not model attributions)."""
    s = []
    if row.recency_days > 2 * max(row.avg_gap_days, 14):
        s.append(f"No order for {int(row.recency_days)} days (~{row.recency_days / max(row.avg_gap_days, 1):.1f}x usual gap)")
    if row.order_trend_90d < 0:
        s.append(f"Fewer orders in last 90 days than the prior 90 ({int(row.order_trend_90d):+d})")
    if row.late_delivery_rate_365d >= 0.25:
        s.append(f"{row.late_delivery_rate_365d:.0%} of deliveries late in last year")
    if row.return_rate_365d >= 0.2:
        s.append(f"High returns: {row.return_rate_365d:.0%} of spend refunded")
    if row.orders_365d <= 1:
        s.append("Only one order in the last year")
    return s[:4]
