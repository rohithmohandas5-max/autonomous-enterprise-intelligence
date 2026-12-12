"""Shared time-series utilities: loading daily series and building calendar design matrices.

The design matrix encodes the structure a retail series is known to have so that both the
forecaster and the anomaly detector "explain away" expected seasonality before judging:

* piecewise-linear trend with yearly hinges (growth may accelerate/decelerate),
* day-of-week effects,
* yearly seasonality via Fourier terms,
* retail calendar events (Thanksgiving → Cyber Monday window, Christmas, New Year),
* national public holidays (count of covered countries on holiday, from real holiday data).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

FOURIER_ORDER = 6


def black_friday(year: int) -> pd.Timestamp:
    nov = pd.date_range(f"{year}-11-01", f"{year}-11-30")
    return nov[nov.dayofweek == 4][3]


@dataclass
class DesignSpec:
    origin: pd.Timestamp
    knots: list[pd.Timestamp]


def design_matrix(dates: pd.DatetimeIndex, spec: DesignSpec, holidays: pd.Series | None = None) -> pd.DataFrame:
    t = (dates - spec.origin).days.to_numpy() / 365.25
    X = pd.DataFrame(index=dates)
    X["const"] = 1.0
    X["trend"] = t
    for k in spec.knots:
        kt = (k - spec.origin).days / 365.25
        X[f"hinge_{k.year}"] = np.maximum(0.0, t - kt)
    dow = dates.dayofweek
    for d in range(1, 7):
        X[f"dow_{d}"] = (dow == d).astype(float)
    doy = dates.dayofyear.to_numpy() / 365.25
    for k in range(1, FOURIER_ORDER + 1):
        X[f"sin_{k}"] = np.sin(2 * np.pi * k * doy)
        X[f"cos_{k}"] = np.cos(2 * np.pi * k * doy)
    years = sorted(set(dates.year))
    bf = {y: black_friday(y) for y in years}
    for offset in range(-1, 6):
        X[f"bf_{offset:+d}"] = [float(d == bf[d.year] + pd.Timedelta(days=offset)) for d in dates]
    for md in ("12-24", "12-25", "12-26", "12-31", "01-01"):
        X[f"day_{md}"] = (dates.strftime("%m-%d") == md).astype(float)
    if holidays is not None:
        X["holiday_countries"] = holidays.reindex(dates).fillna(0).to_numpy()
    return X


def default_spec(first_date: pd.Timestamp, last_date: pd.Timestamp) -> DesignSpec:
    knots = [pd.Timestamp(f"{y}-01-01") for y in range(first_date.year + 1, last_date.year + 1)
             if pd.Timestamp(f"{y}-01-01") < last_date - pd.Timedelta(days=120)]
    return DesignSpec(origin=first_date, knots=knots)


def load_holiday_counts(engine: Engine) -> pd.Series:
    with engine.connect() as conn:
        df = pd.read_sql(text("SELECT full_date, holiday_country_count FROM analytics.dim_date"), conn)
    return df.set_index(pd.to_datetime(df.full_date))["holiday_country_count"].astype(float)


def load_daily_series(engine: Engine, metric: str = "net_sales", dimension: str | None = None) -> pd.DataFrame:
    """Daily metric (net_sales | orders) overall or by a dimension, zero-filled over the full calendar."""
    measure = {"net_sales": "SUM(net_sales)", "orders": "COUNT(DISTINCT order_id)"}[metric]
    dim_sql = {None: "'overall'", "region": "region", "category": "category"}[dimension]
    with engine.connect() as conn:
        df = pd.read_sql(text(f"""
            SELECT order_date AS ds, {dim_sql} AS key, {measure}::float AS y
            FROM analytics.fact_sales WHERE is_revenue_order GROUP BY 1, 2 ORDER BY 1"""), conn)
    df["ds"] = pd.to_datetime(df["ds"])
    full = pd.date_range(df.ds.min(), df.ds.max(), freq="D")
    frames = []
    for key, g in df.groupby("key"):
        s = g.set_index("ds")["y"].reindex(full, fill_value=0.0)
        frames.append(pd.DataFrame({"ds": full, "key": key, "y": s.to_numpy()}))
    return pd.concat(frames, ignore_index=True)
