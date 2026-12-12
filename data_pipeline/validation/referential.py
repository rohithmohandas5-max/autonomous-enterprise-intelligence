"""Cross-dataset referential integrity and temporal consistency.

Checks run parents-first so that a quarantined parent (e.g. an order with an invalid
timestamp) cascades to its children (items, payments, returns) instead of leaving orphans
in the warehouse.
"""

from __future__ import annotations

import pandas as pd

from data_pipeline.cleaning.cleaners import CleanResult

# child dataset, child column, parent dataset, parent column
FOREIGN_KEYS = [
    ("products", "supplier_id", "suppliers", "supplier_id"),
    ("product_price_history", "product_id", "products", "product_id"),
    ("marketing_spend", "campaign_id", "campaigns", "campaign_id"),
    ("customers", "country_code", "geography", "country_code"),
    ("customers", "acquisition_campaign_id", "campaigns", "campaign_id"),
    ("orders", "customer_id", "customers", "customer_id"),
    ("orders", "channel_code", "sales_channels", "channel_code"),
    ("order_items", "order_id", "orders", "order_id"),
    ("order_items", "product_id", "products", "product_id"),
    ("payments", "order_id", "orders", "order_id"),
    ("returns", "order_item_id", "order_items", "order_item_id"),
    ("inventory_snapshots", "product_id", "products", "product_id"),
]


def enforce_referential_integrity(results: dict[str, CleanResult]) -> list[dict]:
    findings: list[dict] = []
    for child, ccol, parent, pcol in FOREIGN_KEYS:
        if child not in results or parent not in results:
            continue
        c = results[child]
        keys = set(results[parent].frame[pcol].dropna())
        orphan = c.frame[ccol].notna() & ~c.frame[ccol].isin(keys)
        n = int(orphan.sum())
        c.quarantine(orphan, f"fk:{ccol}->{parent}", f"'{ccol}' has no matching {parent}.{pcol}")
        findings.append({"child": child, "column": ccol, "parent": parent, "orphans": n})

    # temporal consistency: a return cannot precede its order
    if "returns" in results and "orders" in results:
        r = results["returns"]
        order_dates = results["orders"].frame.set_index("order_id")["order_ts"].dt.normalize()
        od = r.frame["order_id"].map(order_dates)
        bad = od.notna() & (r.frame["return_date"] < od)
        findings.append({"child": "returns", "column": "return_date", "parent": "orders", "orphans": int(bad.sum()),
                         "rule": "return_after_order"})
        r.quarantine(bad, "temporal:return_after_order", "return_date is earlier than the order date")
        # returns must reference the order the item belongs to
        item_orders = results["order_items"].frame.set_index("order_item_id")["order_id"] if "order_items" in results else None
        if item_orders is not None:
            mismatch = r.frame["order_item_id"].map(item_orders).ne(r.frame["order_id"]) & r.frame["order_item_id"].isin(item_orders.index)
            r.quarantine(mismatch, "consistency:return_order_mismatch", "return order_id differs from the order item's order")
    return findings


def max_event_date(result: CleanResult, column: str | None) -> pd.Timestamp | None:
    if not column or result.frame.empty:
        return None
    value = pd.to_datetime(result.frame[column]).max()
    return None if pd.isna(value) else value
