import numpy as np
import pandas as pd

from app.ml import forecasting


def _series(days=900, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2022-01-01", periods=days, freq="D")
    weekly = np.array([1.0, 0.95, 0.9, 0.92, 1.05, 1.25, 1.2])[idx.dayofweek]
    annual = 1 + 0.2 * np.sin(2 * np.pi * idx.dayofyear / 365.25)
    trend = np.linspace(1000, 1600, days)
    return pd.Series(trend * weekly * annual * rng.lognormal(0, 0.05, days), index=idx)


def test_metrics_are_correct():
    m = forecasting.metrics(np.array([100.0, 200.0]), np.array([110.0, 180.0]))
    assert np.isclose(m["mae"], 15.0)
    assert np.isclose(m["mape"], (0.1 + 0.1) / 2)
    assert np.isclose(m["rmse"], np.sqrt((100 + 400) / 2))


def test_backtest_is_time_ordered_without_leakage():
    summary, _ = forecasting.backtest(_series(), None, horizon=60, n_folds=3)
    for name, res in summary.items():
        folds = res["folds"]
        assert len(folds) == 3
        for f in folds:
            assert f["train_end"] < f["test_start"] <= f["test_end"], name
        # expanding window: each fold's test window starts after the previous one
        starts = [f["test_start"] for f in folds]
        assert starts == sorted(starts)


def test_calendar_model_beats_naive_baseline_on_seasonal_series():
    res = forecasting.select_and_forecast(_series(), None, horizon=60)
    summary = res["summary"]
    assert summary["calendar_regression"]["mean_mape"] < summary["seasonal_naive_7"]["mean_mape"]
    assert res["selected"] in summary
    fc = res["forecast"]
    assert len(fc) == 60
    assert (fc["lower_80"] <= fc["predicted"]).all() and (fc["predicted"] <= fc["upper_80"]).all()
    assert fc["ds"].min() > _series().index.max()
