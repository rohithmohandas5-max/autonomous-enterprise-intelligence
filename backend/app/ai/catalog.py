"""Schema catalog shown to the LLM and used as the SQL guard's table allowlist.

Read through the read-only role, so it can only ever list what that role may select.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.ai.sql_guard import ALLOWED_SCHEMAS

# Short business descriptions for the most useful tables (the rest are listed by columns only).
TABLE_NOTES = {
    "analytics.fact_sales": "One row per order line. net_sales = gross_sales - discount_amount (excludes tax/shipping). "
                            "Filter is_revenue_order = true to exclude cancelled orders. refund_amount/net_revenue "
                            "reflect returns of the line.",
    "analytics.fact_orders": "One row per order with totals, status, delivery (days_to_deliver, is_on_time) and returns.",
    "analytics.dim_customer": "One row per customer: segment, region, acquisition_channel, lifecycle_status "
                              "(active/lapsed/churned/never_purchased), lifetime metrics.",
    "analytics.dim_product": "Products with category, brand, supplier and current price/cost.",
    "analytics.dim_date": "Calendar with holiday and Black Friday flags.",
    "analytics.fact_marketing_spend": "Daily spend/impressions/clicks per campaign and marketing channel.",
    "analytics.fact_inventory_snapshots": "Weekly stock position per product; is_stockout flag.",
    "analytics.fact_returns": "One row per returned order line with reason and refund_amount.",
    "analytics.mart_monthly_kpis": "Company monthly KPIs (net_sales, orders, gross_margin, new customers ...).",
    "analytics.mart_region_monthly": "Monthly KPIs by region.",
    "analytics.mart_customer_rfm": "RFM scores/segments over the trailing 12 months.",
    "analytics.mart_cohort_retention": "Monthly first-purchase cohorts x months since first order.",
    "ml.churn_scores": "Churn probabilities per customer (model output, not observed). Join ml.model_runs on "
                       "model_run_id and use is_selected = true.",
    "ml.forecast_points": "Forecast and backtest points (model output). Join ml.model_runs where is_selected.",
    "ml.anomalies": "Detected anomalies with expected range and evidence (model output).",
}


@dataclass
class Catalog:
    tables: dict[str, dict[str, list[tuple[str, str]]]]  # schema -> table -> [(column, type)]
    loaded_at: float

    @property
    def known_tables(self) -> dict[str, set[str]]:
        return {s: set(ts) for s, ts in self.tables.items()}

    def prompt_text(self) -> str:
        lines = []
        for schema in sorted(self.tables):
            for table in sorted(self.tables[schema]):
                cols = ", ".join(f"{c} {t}" for c, t in self.tables[schema][table])
                note = TABLE_NOTES.get(f"{schema}.{table}")
                lines.append(f"- {schema}.{table}({cols})" + (f"  -- {note}" if note else ""))
        return "\n".join(lines)


_cache: Catalog | None = None


def load_catalog(readonly_engine: Engine, ttl_s: float = 600) -> Catalog:
    global _cache
    if _cache and time.time() - _cache.loaded_at < ttl_s:
        return _cache
    with readonly_engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT c.table_schema, c.table_name, c.column_name, c.data_type
            FROM information_schema.columns c
            JOIN information_schema.tables t USING (table_schema, table_name)
            WHERE c.table_schema = ANY(:s)
            ORDER BY 1, 2, c.ordinal_position"""), {"s": sorted(ALLOWED_SCHEMAS)}).all()
    tables: dict[str, dict[str, list[tuple[str, str]]]] = {}
    for schema, table, col, dtype in rows:
        if schema == "ml" and table == "alembic_version":
            continue
        tables.setdefault(schema, {}).setdefault(table, []).append((col, dtype))
    _cache = Catalog(tables, time.time())
    return _cache


def reset_catalog_cache() -> None:
    global _cache
    _cache = None
