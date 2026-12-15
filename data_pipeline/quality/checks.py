"""Post-load data-quality checks across seven dimensions.

Each check returns a structured result (pass / warn / fail) that is stored in
``ops.data_quality_results`` and surfaced on the Data Quality dashboard. Thresholds are
explicit so a reviewer can see exactly why a check failed.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine


@dataclass
class CheckResult:
    check_id: str
    check_name: str
    dimension: str
    dataset: str
    status: str
    severity: str
    observed_value: float | None
    threshold: str | None
    failing_rows: int | None
    details: str | None
    source: str = "pipeline"


def _rate_check(conn: Connection, check_id: str, name: str, dimension: str, dataset: str, failing_sql: str,
                total_sql: str, warn: float, fail: float, severity: str = "medium", unit: str = "rate") -> CheckResult:
    failing = int(conn.execute(text(failing_sql)).scalar() or 0)
    total = int(conn.execute(text(total_sql)).scalar() or 0)
    rate = failing / total if total else 0.0
    status = "fail" if rate > fail else "warn" if rate > warn else "pass"
    return CheckResult(check_id, name, dimension, dataset, status, severity, round(rate, 6),
                       f"warn>{warn:g}, fail>{fail:g} ({unit})", failing,
                       f"{failing:,} of {total:,} rows")


COMPLETENESS = [
    ("customers", "segment", "segment = 'Unknown'", 0.01, 0.05),
    ("customers", "acquisition_channel", "acquisition_channel IS NULL", 0.0, 0.01),
    ("orders", "promised_delivery_date", "promised_delivery_date IS NULL", 0.0, 0.01),
    ("orders", "delivered_date", "status = 'completed' AND delivered_date IS NULL", 0.0, 0.0),
    ("products", "supplier_id", "supplier_id IS NULL", 0.0, 0.0),
    ("order_items", "unit_cost", "unit_cost IS NULL", 0.0, 0.0),
]


def run_quality_checks(engine: Engine, run_id: UUID, load_stats: dict[str, dict]) -> list[CheckResult]:
    results: list[CheckResult] = []
    with engine.connect() as conn:
        # completeness ----------------------------------------------------------------
        for dataset, column, predicate, warn, fail in COMPLETENESS:
            results.append(_rate_check(
                conn, f"completeness.{dataset}.{column}", f"{dataset}.{column} populated", "completeness", dataset,
                f"SELECT count(*) FROM raw.{dataset} WHERE {predicate}", f"SELECT count(*) FROM raw.{dataset}", warn, fail,
            ))
        # validity ----------------------------------------------------------------------
        results.append(_rate_check(
            conn, "validity.orders.discount_range", "Order discount between 0% and 50%", "validity", "orders",
            "SELECT count(*) FROM raw.orders WHERE discount_pct > 50", "SELECT count(*) FROM raw.orders", 0.0, 0.001,
        ))
        results.append(_rate_check(
            conn, "validity.order_items.margin", "Unit price not below unit cost by more than 60%", "validity",
            "order_items", "SELECT count(*) FROM raw.order_items WHERE unit_price < unit_cost * 0.4",
            "SELECT count(*) FROM raw.order_items", 0.001, 0.01, "low",
        ))
        results.append(_rate_check(
            conn, "validity.orders.future_dates", "No orders dated after the latest spend/snapshot period",
            "validity", "orders",
            "SELECT count(*) FROM raw.orders WHERE order_ts::date > (SELECT max(spend_date) FROM raw.marketing_spend)",
            "SELECT count(*) FROM raw.orders", 0.0, 0.0, "high",
        ))
        # uniqueness (natural keys beyond the enforced primary keys) ---------------------
        results.append(_rate_check(
            conn, "uniqueness.products.sku", "Product SKU unique", "uniqueness", "products",
            "SELECT count(*) - count(DISTINCT sku) FROM raw.products", "SELECT count(*) FROM raw.products", 0.0, 0.0,
            "high",
        ))
        results.append(_rate_check(
            conn, "uniqueness.returns.order_item", "At most one return per order line", "uniqueness", "returns",
            "SELECT count(*) - count(DISTINCT order_item_id) FROM raw.returns", "SELECT count(*) FROM raw.returns",
            0.0, 0.001,
        ))
        # consistency --------------------------------------------------------------------
        results.append(_rate_check(
            conn, "consistency.payments.order_totals", "Captured payments reconcile to order value (+shipping)",
            "consistency", "payments",
            """
            WITH items AS (SELECT order_id, sum(quantity * unit_price) AS v FROM raw.order_items GROUP BY 1),
                 pays AS (SELECT order_id, sum(amount_usd) AS paid FROM raw.payments
                          WHERE payment_status = 'captured' GROUP BY 1)
            SELECT count(*) FROM raw.orders o JOIN items i USING (order_id) JOIN pays p USING (order_id)
            WHERE o.status in ('completed', 'processing', 'shipped') AND abs(p.paid - (i.v + o.shipping_fee)) > 0.05
            """,
            "SELECT count(*) FROM raw.orders WHERE status in ('completed', 'processing', 'shipped')", 0.0, 0.005,
        ))
        results.append(_rate_check(
            conn, "consistency.returns.refund_le_line", "Refund does not exceed the purchased line value",
            "consistency", "returns",
            """SELECT count(*) FROM raw.returns r JOIN raw.order_items i USING (order_item_id)
               WHERE r.refund_amount_usd > i.unit_price * i.quantity + 0.01
                  OR r.quantity_returned > i.quantity""",
            "SELECT count(*) FROM raw.returns", 0.0, 0.0, "high",
        ))
        results.append(_rate_check(
            conn, "consistency.orders.without_items", "Every order has at least one line", "consistency", "orders",
            "SELECT count(*) FROM raw.orders o WHERE NOT EXISTS (SELECT 1 FROM raw.order_items i WHERE i.order_id = o.order_id)",
            "SELECT count(*) FROM raw.orders", 0.0, 0.001,
        ))
        results.append(_rate_check(
            conn, "consistency.inventory.balance", "Inventory balance: opening + received - demand = closing - backorder",
            "consistency", "inventory_snapshots",
            """SELECT count(*) FROM raw.inventory_snapshots
               WHERE opening_units + units_received - units_demanded <> closing_units - units_backordered""",
            "SELECT count(*) FROM raw.inventory_snapshots", 0.0, 0.0, "high",
        ))
        # referential integrity (after quarantine these must be zero) ---------------------
        for child, col, parent, pcol in [
            ("orders", "customer_id", "customers", "customer_id"),
            ("order_items", "order_id", "orders", "order_id"),
            ("order_items", "product_id", "products", "product_id"),
            ("payments", "order_id", "orders", "order_id"),
            ("returns", "order_item_id", "order_items", "order_item_id"),
        ]:
            results.append(_rate_check(
                conn, f"referential.{child}.{col}", f"{child}.{col} references {parent}", "referential_integrity", child,
                f"SELECT count(*) FROM raw.{child} c WHERE NOT EXISTS (SELECT 1 FROM raw.{parent} p WHERE p.{pcol} = c.{col})",
                f"SELECT count(*) FROM raw.{child}", 0.0, 0.0, "high",
            ))
        # freshness -------------------------------------------------------------------
        latest = conn.execute(text("SELECT max(order_ts)::date FROM raw.orders")).scalar()
        spend_latest = conn.execute(text("SELECT max(spend_date) FROM raw.marketing_spend")).scalar()
        lag_days = (spend_latest - latest).days if latest and spend_latest else None
        results.append(CheckResult(
            "freshness.orders.vs_marketing", "Orders are as fresh as marketing data", "freshness", "orders",
            "pass" if lag_days is not None and lag_days <= 1 else "warn", "medium",
            float(lag_days) if lag_days is not None else None, "warn>1 day",
            None, f"latest order date {latest}, latest spend date {spend_latest}",
        ))
        prev = conn.execute(text(
            "SELECT max(finished_at) FROM ops.pipeline_runs WHERE status = 'success' AND run_id <> :r"
        ), {"r": str(run_id)}).scalar()
        hours = (datetime.now(UTC) - prev).total_seconds() / 3600 if prev else None
        results.append(CheckResult(
            "freshness.pipeline.last_success", "Hours since previous successful pipeline run", "freshness", "pipeline",
            "pass" if hours is None or hours <= 24 * 7 else "warn", "low",
            round(hours, 2) if hours is not None else None, "warn>168h", None,
            "first successful run" if prev is None else f"previous success at {prev:%Y-%m-%d %H:%M} UTC",
        ))
        # volume anomalies vs previous load --------------------------------------------
        for dataset, stats in load_stats.items():
            prev_rows = conn.execute(text(
                """SELECT rows_loaded FROM ops.dataset_loads WHERE dataset = :d AND run_id <> :r
                   ORDER BY loaded_at DESC LIMIT 1"""), {"d": dataset, "r": str(run_id)}).scalar()
            if prev_rows:
                change = (stats["rows_loaded"] - prev_rows) / prev_rows
                status = "fail" if abs(change) > 0.5 else "warn" if abs(change) > 0.2 else "pass"
                results.append(CheckResult(
                    f"volume.{dataset}", f"{dataset} row count stable vs previous load", "volume", dataset, status,
                    "medium", round(change, 4), "warn>20%, fail>50% change", None,
                    f"{prev_rows:,} -> {stats['rows_loaded']:,} rows",
                ))
    # schema drift & quarantine rates from the load stats --------------------------------
    for dataset, stats in load_stats.items():
        results.append(CheckResult(
            f"schema.{dataset}", f"{dataset} schema matches previous load", "schema", dataset,
            "warn" if stats.get("schema_changed") else "pass", "medium", None, "column list unchanged", None,
            "columns changed since previous load" if stats.get("schema_changed") else "no change detected",
        ))
        read = stats["rows_read"] or 1
        q = stats["rows_quarantined"]
        rate = q / read
        results.append(CheckResult(
            f"validity.quarantine.{dataset}", f"{dataset} quarantine rate", "validity", dataset,
            "fail" if rate > 0.01 else "warn" if q > 0 else "pass", "medium", round(rate, 6),
            "warn>0 rows, fail>1%", q, f"{q:,} of {stats['rows_read']:,} rows quarantined",
        ))
        if stats.get("duplicates_removed"):
            results.append(CheckResult(
                f"uniqueness.duplicates.{dataset}", f"{dataset} exact duplicate rows in source", "uniqueness", dataset,
                "warn", "low", round(stats["duplicates_removed"] / read, 6), "warn>0 rows",
                stats["duplicates_removed"], f"{stats['duplicates_removed']:,} exact duplicates removed",
            ))
    return results


def persist_results(engine: Engine, run_id: UUID, results: list[CheckResult]) -> None:
    if not results:
        return
    rows = [{**asdict(r), "run_id": str(run_id)} for r in results]
    with engine.begin() as conn:
        conn.execute(
            text("""INSERT INTO ops.data_quality_results
                (run_id, check_id, check_name, dimension, dataset, status, severity, observed_value, threshold,
                 failing_rows, details, source)
                VALUES (:run_id, :check_id, :check_name, :dimension, :dataset, :status, :severity, :observed_value,
                        :threshold, :failing_rows, :details, :source)"""),
            rows,
        )
