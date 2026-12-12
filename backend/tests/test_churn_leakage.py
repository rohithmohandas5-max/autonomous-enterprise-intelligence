"""Point-in-time correctness: features at a cutoff must not change when future data is added."""

import pandas as pd
import pytest

from app.ml.churn import ChurnData, build_features, build_labels, split_cutoffs

CUTOFF = pd.Timestamp("2024-06-30")


def _data(extra_future: bool) -> ChurnData:
    orders = pd.DataFrame({
        "order_id": ["o1", "o2", "o3", "o4"],
        "customer_id": ["A", "A", "B", "C"],
        "order_date": pd.to_datetime(["2024-01-10", "2024-05-01", "2024-03-15", "2023-01-05"]),
        "net_sales": [100.0, 50.0, 80.0, 60.0],
        "discount_pct": [0.0, 0.1, 0.0, 0.0],
        "delivered_date": pd.to_datetime(["2024-01-14", "2024-07-05", "2024-03-20", "2023-01-09"]),  # o2 delivered after cutoff
        "is_on_time": [True, False, True, True],
    })
    returns = pd.DataFrame({"customer_id": ["A"], "return_date": pd.to_datetime(["2024-07-15"]), "refund_amount_usd": [50.0]})
    lines = orders[["customer_id", "order_date"]].assign(category=["Toys", "Books", "Toys", "Toys"])
    if extra_future:
        future = pd.DataFrame({
            "order_id": ["o5", "o6"], "customer_id": ["A", "B"],
            "order_date": pd.to_datetime(["2024-07-20", "2024-12-01"]), "net_sales": [999.0, 10.0],
            "discount_pct": [0.5, 0.0], "delivered_date": pd.to_datetime(["2024-07-25", "2024-12-04"]), "is_on_time": [False, True],
        })
        orders = pd.concat([orders, future], ignore_index=True)
        lines = pd.concat([lines, future[["customer_id", "order_date"]].assign(category="Electronics")], ignore_index=True)
        returns = pd.concat([returns, pd.DataFrame({"customer_id": ["B"], "return_date": pd.to_datetime(["2024-12-10"]),
                                                    "refund_amount_usd": [10.0]})], ignore_index=True)
    customers = pd.DataFrame({
        "customer_id": ["A", "B", "C", "D"], "signup_date": pd.to_datetime(["2023-12-01", "2024-03-01", "2022-12-01", "2024-08-01"]),
        "segment": ["Consumer"] * 4, "region": ["Europe"] * 4, "acquisition_channel": ["Email"] * 4, "email_opt_in": [True] * 4,
    })
    return ChurnData(orders, returns, lines, customers, orders.order_date.max())


def test_features_ignore_future_data():
    base = build_features(_data(False), CUTOFF)
    with_future = build_features(_data(True), CUTOFF)
    pd.testing.assert_frame_equal(base.sort_index(), with_future.sort_index())


def test_eligibility_and_point_in_time_values():
    f = build_features(_data(True), CUTOFF)
    assert set(f.index) == {"A", "B"}  # C last ordered > 365 days before; D signed up after the cutoff
    assert f.loc["A", "recency_days"] == (CUTOFF - pd.Timestamp("2024-05-01")).days
    assert f.loc["A", "return_rate_365d"] == 0  # the return happened after the cutoff
    assert f.loc["A", "late_delivery_rate_365d"] == 0  # o2 was not yet delivered at the cutoff
    assert f.loc["A", "categories_365d"] == 2


def test_labels_use_only_the_following_window():
    data = _data(True)
    y = build_labels(data, CUTOFF, pd.Index(["A", "B"]))
    assert y["A"] == 0  # ordered on 2024-07-20, within 90 days
    assert y["B"] == 1  # next order 2024-12-01 is outside the 90-day window


def test_split_cutoffs_are_out_of_time():
    cuts = split_cutoffs(pd.Timestamp("2025-12-31"))
    assert max(cuts["train"]) < min(cuts["validation"]) <= max(cuts["validation"]) < min(cuts["test"])
    # the test label window must be fully observed
    assert max(cuts["test"]) + pd.Timedelta(days=90) <= pd.Timestamp("2025-12-31")
    # training label windows end before validation features start
    assert max(cuts["train"]) + pd.Timedelta(days=90) <= min(cuts["validation"])


@pytest.mark.parametrize("cutoff", [pd.Timestamp("2024-04-01"), pd.Timestamp("2024-06-30")])
def test_no_feature_uses_dates_after_cutoff(cutoff):
    f = build_features(_data(True), cutoff)
    assert (f["recency_days"] >= 0).all()
    assert (f["cutoff"] == cutoff).all()
