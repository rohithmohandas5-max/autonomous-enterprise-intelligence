"""Pandera row-level business rules, applied after type coercion.

Rows that violate a rule are quarantined (with the failing check named); the rest load.
"""

from __future__ import annotations

import pandas as pd
import pandera.pandas as pa
from pandera.errors import SchemaErrors

from data_pipeline.cleaning.cleaners import CleanResult

REGIONS = ["North America", "Europe", "Asia Pacific", "Latin America"]
ORDER_STATUSES = ["completed", "shipped", "processing", "cancelled"]
PAYMENT_STATUSES = ["captured", "voided", "failed", "refunded"]
SEGMENTS = ["Consumer", "Small Business", "Corporate", "Unknown"]

C = pa.Column


def _nonneg(nullable: bool = False) -> pa.Column:
    return C(nullable=nullable, checks=pa.Check.ge(0))


SCHEMAS: dict[str, pa.DataFrameSchema] = {
    "geography": pa.DataFrameSchema(
        {"country_code": C(str, pa.Check.str_matches(r"^[A-Z]{2}$")), "region": C(str, pa.Check.isin(REGIONS)),
         "standard_delivery_days": C(checks=pa.Check.in_range(1, 60))}
    ),
    "products": pa.DataFrameSchema(
        {"base_return_rate": C(checks=pa.Check.in_range(0, 1)), "sku": C(str, unique=True)}
    ),
    "product_price_history": pa.DataFrameSchema(
        {"list_price": C(checks=pa.Check.gt(0)), "unit_cost": C(checks=pa.Check.gt(0))},
        checks=[pa.Check(lambda d: d.effective_to.isna() | (d.effective_to >= d.effective_from),
                         name="effective_range_valid", element_wise=False)],
    ),
    "campaigns": pa.DataFrameSchema(
        {"planned_budget": _nonneg()},
        checks=[pa.Check(lambda d: d.end_date >= d.start_date, name="campaign_dates_ordered")],
    ),
    "marketing_spend": pa.DataFrameSchema(
        {"spend_usd": _nonneg(), "impressions": _nonneg(), "clicks": _nonneg()},
        checks=[pa.Check(lambda d: d.clicks <= d.impressions, name="clicks_le_impressions")],
    ),
    "customers": pa.DataFrameSchema({"segment": C(str, pa.Check.isin(SEGMENTS))}),
    "orders": pa.DataFrameSchema(
        {
            "status": C(str, pa.Check.isin(ORDER_STATUSES)),
            "discount_pct": C(checks=pa.Check.in_range(0, 100)),
            "shipping_fee": _nonneg(),
        },
        checks=[
            pa.Check(lambda d: d.ship_date.isna() | (d.ship_date >= d.order_ts.dt.normalize()),
                     name="ship_after_order"),
            pa.Check(lambda d: d.delivered_date.isna() | (d.ship_date.notna() & (d.delivered_date >= d.ship_date)),
                     name="delivery_after_ship"),
        ],
    ),
    "order_items": pa.DataFrameSchema(
        {
            "quantity": C(checks=[pa.Check.gt(0), pa.Check.le(1000)]),
            "unit_price": _nonneg(),
            "unit_cost": _nonneg(),
            "unit_list_price": _nonneg(),
        },
        checks=[pa.Check(lambda d: d.unit_price <= d.unit_list_price + 0.01, name="price_not_above_list")],
    ),
    "payments": pa.DataFrameSchema(
        {"amount_usd": _nonneg(), "payment_status": C(str, pa.Check.isin(PAYMENT_STATUSES))}
    ),
    "returns": pa.DataFrameSchema({"quantity_returned": C(checks=pa.Check.gt(0)), "refund_amount_usd": _nonneg()}),
    "inventory_snapshots": pa.DataFrameSchema(
        {c: _nonneg() for c in ["opening_units", "units_received", "units_demanded", "units_backordered",
                                "closing_units", "reorder_point", "units_on_order"]}
    ),
}


def validate_rows(result: CleanResult) -> list[dict]:
    """Validate a cleaned dataset in place. Returns a summary of failed checks."""
    schema = SCHEMAS.get(result.dataset)
    if schema is None or result.frame.empty:
        return []
    try:
        schema.validate(result.frame, lazy=True)
        return []
    except SchemaErrors as exc:
        cases = exc.failure_cases
    summary: list[dict] = []
    row_cases = cases[cases["index"].notna()]
    for (column, check), group in row_cases.groupby(["column", "check"], dropna=False):
        idx = pd.Index(group["index"].astype(int).unique())
        idx = idx.intersection(result.frame.index)
        label = column if isinstance(column, str) else "row"
        mask = result.frame.index.isin(idx)
        result.quarantine(pd.Series(mask, index=result.frame.index), f"rule:{check}",
                          f"failed validation '{check}' on {label}")
        summary.append({"check": str(check), "column": label, "rows": int(len(idx))})
    table_level = cases[cases["index"].isna()]
    for _, row in table_level.iterrows():
        summary.append({"check": str(row["check"]), "column": str(row["column"]), "rows": None,
                        "table_level": True})
    return summary
