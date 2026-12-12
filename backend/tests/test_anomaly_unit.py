import numpy as np
import pandas as pd

from app.ml.anomaly import episodes, robust_residual_scores, severity, to_weekly


def _daily(seed=1, days=730):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2023-01-02", periods=days, freq="D")
    weekly = np.array([1.0, 0.95, 0.9, 0.95, 1.1, 1.3, 1.2])[idx.dayofweek]
    return pd.Series(1000 * weekly * rng.lognormal(0, 0.04, days), index=idx)


def test_detects_injected_drop_but_not_weekly_seasonality():
    s = _daily()
    s.iloc[400] *= 0.3
    sc = robust_residual_scores(s, None, True, "day")
    eps = episodes(sc)
    assert any(e["period_start"] == s.index[400] and e["direction"] == "drop" for e in eps)
    assert len(eps) <= 3  # routine weekend peaks are modelled, not flagged


def test_weekly_aggregation_uses_complete_weeks_only():
    s = _daily(days=20)  # starts on a Monday
    w = to_weekly(s)
    assert len(w) == 2
    assert np.isclose(w.iloc[0], s.iloc[:7].sum())


def test_episode_merging_and_severity_levels():
    idx = pd.date_range("2024-01-01", periods=10, freq="D")
    sc = pd.DataFrame({"observed": 1.0, "expected": 1.0, "lower": 0.5, "upper": 1.5,
                       "z": [0, 5, 6, 0, 0, -4, 0, 0, 0, 0]}, index=idx)
    eps = episodes(sc, threshold=3.5)
    assert len(eps) == 2
    assert eps[0]["days"] == 2 and eps[0]["direction"] == "spike"
    assert severity(3.6) == "low" and severity(12) == "critical"
