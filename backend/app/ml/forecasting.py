"""Daily net-sales forecasting with rolling-origin backtesting.

Candidates
* ``seasonal_naive_7``  - baseline: the value from the same weekday of the last observed week.
* ``seasonal_naive_364`` - baseline: same weekday 52 weeks earlier scaled by trailing YoY growth.
* ``holt_winters``      - additive-trend (damped), multiplicative weekly seasonality on daily data.
* ``calendar_regression`` - OLS on log sales with trend hinges, weekday, yearly Fourier terms,
  retail-event and public-holiday regressors; prediction intervals from the OLS predictive
  distribution on the log scale.

Evaluation uses an expanding-window, rolling-origin backtest (3 folds × 90-day horizon). The
model with the lowest mean MAPE is selected, refitted on all data and used for the forecast.
"""

from __future__ import annotations

import logging
import warnings
from dataclasses import dataclass

import numpy as np
import pandas as pd
import statsmodels.api as sm
from statsmodels.tsa.holtwinters import ExponentialSmoothing

from app.ml.timeseries import default_spec, design_matrix

log = logging.getLogger(__name__)

HORIZON = 90
N_FOLDS = 3


@dataclass
class ForecastOutput:
    mean: np.ndarray
    lower_80: np.ndarray | None = None
    upper_80: np.ndarray | None = None
    lower_95: np.ndarray | None = None
    upper_95: np.ndarray | None = None


def seasonal_naive_7(train: pd.Series, horizon: int, **_) -> ForecastOutput:
    last_week = train.iloc[-7:].to_numpy()
    return ForecastOutput(np.array([last_week[i % 7] for i in range(horizon)]))


def seasonal_naive_364(train: pd.Series, horizon: int, **_) -> ForecastOutput:
    growth = train.iloc[-91:].sum() / max(train.iloc[-364 - 91:-364].sum(), 1.0)
    base = train.iloc[-364:].to_numpy()
    return ForecastOutput(np.array([base[i % 364] for i in range(horizon)]) * growth)


def holt_winters(train: pd.Series, horizon: int, **_) -> ForecastOutput:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = ExponentialSmoothing(train.clip(lower=1.0), trend="add", damped_trend=True, seasonal="mul",
                                   seasonal_periods=7, initialization_method="estimated").fit()
    mean = np.asarray(fit.forecast(horizon))
    resid_sd = float(np.std(np.asarray(fit.resid)[-365:]))
    return ForecastOutput(mean, mean - 1.2816 * resid_sd, mean + 1.2816 * resid_sd,
                          mean - 1.96 * resid_sd, mean + 1.96 * resid_sd)


def calendar_regression(train: pd.Series, horizon: int, holidays: pd.Series | None = None, **_) -> ForecastOutput:
    spec = default_spec(train.index[0], train.index[-1])
    X = design_matrix(train.index, spec, holidays)
    y = np.log1p(train.clip(lower=0).to_numpy())
    model = sm.OLS(y, X).fit()
    future = pd.date_range(train.index[-1] + pd.Timedelta(days=1), periods=horizon, freq="D")
    Xf = design_matrix(future, spec, holidays)[X.columns]
    pred = model.get_prediction(Xf)
    frame80 = pred.summary_frame(alpha=0.2)
    frame95 = pred.summary_frame(alpha=0.05)
    # Back-transform with the log-normal mean correction exp(sigma^2 / 2)
    corr = np.exp(model.scale / 2)
    mean = np.expm1(frame80["mean"].to_numpy()) * corr
    return ForecastOutput(
        mean,
        np.expm1(frame80["obs_ci_lower"].to_numpy()), np.expm1(frame80["obs_ci_upper"].to_numpy()),
        np.expm1(frame95["obs_ci_lower"].to_numpy()), np.expm1(frame95["obs_ci_upper"].to_numpy()),
    )


MODELS = {
    "seasonal_naive_7": seasonal_naive_7,
    "seasonal_naive_364": seasonal_naive_364,
    "holt_winters": holt_winters,
    "calendar_regression": calendar_regression,
}
BASELINES = {"seasonal_naive_7", "seasonal_naive_364"}


def metrics(actual: np.ndarray, predicted: np.ndarray) -> dict[str, float]:
    err = actual - predicted
    nonzero = actual > 0
    return {
        "mae": float(np.mean(np.abs(err))),
        "rmse": float(np.sqrt(np.mean(err**2))),
        "mape": float(np.mean(np.abs(err[nonzero]) / actual[nonzero])) if nonzero.any() else float("nan"),
        "bias": float(np.mean(predicted - actual) / max(np.mean(actual), 1e-9)),
        "total_error_pct": float((predicted.sum() - actual.sum()) / max(actual.sum(), 1e-9)),
    }


def backtest(series: pd.Series, holidays: pd.Series | None = None, horizon: int = HORIZON,
             n_folds: int = N_FOLDS) -> tuple[dict[str, dict], dict[str, pd.DataFrame]]:
    """Expanding-window rolling-origin evaluation. Training data always precede test data."""
    results: dict[str, list[dict]] = {m: [] for m in MODELS}
    last_fold_points: dict[str, pd.DataFrame] = {}
    n = len(series)
    for fold in range(n_folds, 0, -1):
        cut = n - fold * horizon
        train, test = series.iloc[:cut], series.iloc[cut:cut + horizon]
        for name, fn in MODELS.items():
            out = fn(train, len(test), holidays=holidays)
            m = metrics(test.to_numpy(), out.mean)
            m.update(fold=n_folds - fold + 1, train_end=str(train.index[-1].date()), test_start=str(test.index[0].date()),
                     test_end=str(test.index[-1].date()))
            results[name].append(m)
            if fold == 1:
                last_fold_points[name] = pd.DataFrame({
                    "ds": test.index, "actual": test.to_numpy(), "predicted": out.mean,
                    "lower_80": out.lower_80, "upper_80": out.upper_80,
                    "lower_95": out.lower_95, "upper_95": out.upper_95,
                })
    summary = {}
    for name, folds in results.items():
        summary[name] = {
            "folds": folds,
            "mean_mae": float(np.mean([f["mae"] for f in folds])),
            "mean_rmse": float(np.mean([f["rmse"] for f in folds])),
            "mean_mape": float(np.mean([f["mape"] for f in folds])),
            "mean_abs_total_error_pct": float(np.mean([abs(f["total_error_pct"]) for f in folds])),
            "is_baseline": name in BASELINES,
        }
    return summary, last_fold_points


def coverage(points: pd.DataFrame) -> dict[str, float | None]:
    if points["lower_80"].isna().all():
        return {"coverage_80": None, "coverage_95": None}
    a = points["actual"]
    return {
        "coverage_80": float(((a >= points.lower_80) & (a <= points.upper_80)).mean()),
        "coverage_95": float(((a >= points.lower_95) & (a <= points.upper_95)).mean()),
    }


def select_and_forecast(series: pd.Series, holidays: pd.Series | None = None, horizon: int = HORIZON) -> dict:
    summary, points = backtest(series, holidays, horizon)
    selected = min(summary, key=lambda m: summary[m]["mean_mape"])
    best_baseline = min(BASELINES, key=lambda m: summary[m]["mean_mape"])
    for name in summary:
        summary[name].update(coverage(points[name]))
    final = MODELS[selected](series, horizon, holidays=holidays)
    future = pd.date_range(series.index[-1] + pd.Timedelta(days=1), periods=horizon, freq="D")
    forecast = pd.DataFrame({
        "ds": future, "predicted": final.mean, "lower_80": final.lower_80, "upper_80": final.upper_80,
        "lower_95": final.lower_95, "upper_95": final.upper_95,
    })
    improvement = 1 - summary[selected]["mean_mape"] / summary[best_baseline]["mean_mape"]
    return {
        "summary": summary,
        "selected": selected,
        "best_baseline": best_baseline,
        "mape_improvement_vs_baseline": float(improvement),
        "backtest_points": points[selected],
        "forecast": forecast,
    }
