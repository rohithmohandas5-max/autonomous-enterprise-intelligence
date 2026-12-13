"""Reusable KPI engine.

``KPI_REGISTRY`` is the single source of truth for every KPI's definition. The API serves it,
the frontend shows it in tooltips and ``scripts/generate_kpi_docs.py`` renders it into
KPI_DEFINITIONS.md. ``compute_kpis`` evaluates all KPIs for a period and its comparison
periods with the same filters, using parameterised SQL against the dbt star schema.

Filter support is explicit per KPI: when a filter cannot be applied correctly to a KPI (for
example a product-category filter on marketing spend), the KPI is returned with
``value = None`` and a note instead of a silently unfiltered number.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from app.analytics.filters import AnalyticsFilters, Period, build_filter

log = logging.getLogger(__name__)

ALL_DIMS = frozenset({"regions", "categories", "segments", "channels"})


@dataclass(frozen=True)
class KpiDefinition:
    id: str
    name: str
    domain: str  # financial | customer | operations | marketing
    unit: str  # currency | percent | count | ratio | days
    formula: str
    meaning: str
    required_fields: tuple[str, ...]
    aggregation: str
    missing_data: str
    limitations: str
    higher_is_better: bool | None = True
    supported_filters: frozenset[str] = ALL_DIMS
    tests: str = "backend/tests/test_kpi_engine.py"


R = "analytics.fact_sales (is_revenue_order)"
KPI_REGISTRY: list[KpiDefinition] = [
    # ---------------------------------------------------------------- financial
    KpiDefinition("gross_sales", "Gross sales", "financial", "currency",
                  "SUM(quantity × unit_list_price)", "Sales value at list price before discounts.",
                  ("fact_sales.quantity", "fact_sales.unit_list_price"), f"Sum over order lines of {R} with order_date in period.",
                  "Lines quarantined at ingestion are excluded (see Data Quality).",
                  "List price is the price in force for the order year (annual price list)."),
    KpiDefinition("discounts", "Discounts", "financial", "currency",
                  "SUM(quantity × (unit_list_price − unit_price))", "Value given away through order-level discounts.",
                  ("fact_sales.discount_amount",), f"Sum over {R}.", "None expected; discount_amount is derived.",
                  "Promotion attribution to specific campaigns is not recorded.", higher_is_better=None),
    KpiDefinition("net_sales", "Net sales", "financial", "currency",
                  "SUM(quantity × unit_price)", "Revenue after discounts, before returns. Excludes shipping fees and cancelled orders.",
                  ("fact_sales.net_sales",), f"Sum over {R}.", "Cancelled orders excluded by design.",
                  "Recognised at order date (not delivery date); no tax component is modelled."),
    KpiDefinition("refunds", "Refunds", "financial", "currency",
                  "SUM(refund_amount) for lines ordered in the period", "Money returned to customers for returned items.",
                  ("fact_sales.refund_amount",), "Refunds are attributed to the original order date (order-date basis).",
                  "Returns not yet processed are not visible.",
                  "Recent periods are incomplete because returns arrive up to ~4 weeks after delivery.", higher_is_better=False),
    KpiDefinition("net_revenue", "Net revenue", "financial", "currency",
                  "net_sales − refunds", "Revenue retained after discounts and returns.",
                  ("fact_sales.net_sales", "fact_sales.refund_amount"), "Order-date basis for both terms.",
                  "As for refunds.", "Recent periods are overstated until returns arrive."),
    KpiDefinition("cogs", "Cost of goods sold", "financial", "currency",
                  "SUM(quantity × unit_cost)", "Product cost of the goods sold.",
                  ("fact_sales.cogs",), f"Sum over {R}.", "None expected.",
                  "Returned and restocked items are not netted out of COGS.", higher_is_better=None),
    KpiDefinition("gross_profit", "Gross profit", "financial", "currency",
                  "net_sales − cogs", "Profit after product costs, before marketing, fulfilment and overheads.",
                  ("fact_sales.net_sales", "fact_sales.cogs"), "Difference of sums.", "None expected.",
                  "Excludes refunds, shipping, marketing and operating costs (not modelled)."),
    KpiDefinition("gross_margin", "Gross margin", "financial", "percent",
                  "gross_profit ÷ net_sales", "Share of net sales retained after product costs.",
                  ("fact_sales.net_sales", "fact_sales.cogs"), "Ratio of sums (not an average of ratios).",
                  "Undefined (null) when net sales are zero.", "As for gross profit."),
    KpiDefinition("average_order_value", "Average order value", "financial", "currency",
                  "net_sales ÷ COUNT(DISTINCT order_id)", "Average net sales per revenue order.",
                  ("fact_sales.net_sales", "fact_sales.order_id"),
                  "Ratio of sums. With a category filter it is category net sales per order containing that category.",
                  "Null when there are no orders.", "Sensitive to large B2B baskets."),
    KpiDefinition("net_sales_growth", "Net sales growth vs previous period", "financial", "percent",
                  "net_sales(period) ÷ net_sales(previous equal-length period) − 1",
                  "Momentum relative to the immediately preceding period.", ("fact_sales.net_sales",),
                  "Previous period has the same number of days and ends the day before the period starts.",
                  "Null when the previous period has no sales (e.g. before history starts).",
                  "Seasonality is not removed: compare with year-over-year growth."),
    KpiDefinition("net_sales_yoy_growth", "Net sales growth year over year", "financial", "percent",
                  "net_sales(period) ÷ net_sales(same dates one year earlier) − 1",
                  "Growth with seasonality controlled by comparing the same calendar dates.", ("fact_sales.net_sales",),
                  "Same filters applied to both periods.", "Null when the year-ago period is outside the history.",
                  "Null until one full year of history exists (history starts on 1 January of the first data year)."),
    KpiDefinition("return_rate", "Return rate (units)", "financial", "percent",
                  "SUM(returned_quantity) ÷ SUM(quantity)", "Share of sold units that were returned.",
                  ("fact_sales.returned_quantity", "fact_sales.quantity"), "Order-date basis.",
                  "Null when no units were sold.", "Recent periods understate returns (late-arriving returns).",
                  higher_is_better=False),
    # ---------------------------------------------------------------- customer
    KpiDefinition("active_customers", "Active customers", "customer", "count",
                  "COUNT(DISTINCT customer_id) with ≥1 revenue order in the period", "Customers who bought in the period.",
                  ("fact_sales.customer_id",), "Distinct count over filtered order lines.", "None.",
                  "A customer buying in two categories counts once."),
    KpiDefinition("new_customers", "New customers (acquired)", "customer", "count",
                  "COUNT(customers with signup_date in period), legacy customers excluded",
                  "Customers acquired (registered) in the period.", ("dim_customer.signup_date", "dim_customer.is_legacy"),
                  "Count over dim_customer.", "Customers that signed up before the history start are legacy and never 'new'.",
                  "Registration, not first purchase; ~10% of sign-ups never purchase.",
                  supported_filters=frozenset({"regions", "segments"})),
    KpiDefinition("first_time_buyers", "First-time buyers", "customer", "count",
                  "COUNT(orders with customer_order_number = 1 in period)", "Customers whose first purchase fell in the period.",
                  ("fact_orders.customer_order_number",), "Count over fact_orders.",
                  "Legacy customers' first observed order is not their true first order and is excluded.",
                  "Category filter applies to orders containing the category.",
                  supported_filters=ALL_DIMS),
    KpiDefinition("returning_customers", "Returning customers", "customer", "count",
                  "Active customers whose first purchase was before the period",
                  "Existing customers who bought again.", ("dim_customer.first_order_date", "fact_sales.customer_id"),
                  "Distinct count.", "None.", "First purchase is evaluated across all categories/channels."),
    KpiDefinition("repeat_purchase_rate", "Repeat purchase rate", "customer", "percent",
                  "customers with ≥2 orders in period ÷ active customers", "Share of buyers who bought more than once in the period.",
                  ("fact_sales.order_id", "fact_sales.customer_id"), "Ratio of distinct counts.",
                  "Null when there are no active customers.", "Strongly dependent on period length."),
    KpiDefinition("customer_retention_rate", "Customer retention rate (period over period)", "customer", "percent",
                  "customers active in previous period AND current period ÷ customers active in previous period",
                  "Share of last period's buyers who bought again this period.", ("fact_sales.customer_id",),
                  "Both periods use the same filters and equal length.", "Null when the previous period has no buyers.",
                  "For short periods, normal purchase gaps look like churn; prefer ≥ 90-day periods."),
    KpiDefinition("customer_churn_rate", "Customer churn rate (period over period)", "customer", "percent",
                  "1 − customer_retention_rate", "Share of last period's buyers who did not buy this period (observed inactivity).",
                  ("fact_sales.customer_id",), "Complement of retention.", "As for retention.",
                  "Observed behavioural churn, not contract cancellation; see the churn model for predictions.",
                  higher_is_better=False),
    KpiDefinition("revenue_per_customer", "Average revenue per customer", "customer", "currency",
                  "net_revenue ÷ active_customers", "Average net revenue per buying customer in the period.",
                  ("fact_sales.net_revenue", "fact_sales.customer_id"), "Ratio of sums.", "Null when no buyers.",
                  "Not a lifetime value."),
    KpiDefinition("clv_12m", "12-month realised customer value", "customer", "currency",
                  "AVG(net revenue in the 365 days after first order) for customers whose first order is in the period",
                  "Realised first-year value of customers acquired in the period.",
                  ("dim_customer.first_order_date", "fact_orders.net_revenue"),
                  "Average over customers with a full 365-day observation window.",
                  "Customers without a full year of history are excluded; null if none qualify.",
                  "Historical (realised), not predicted; recent cohorts cannot be measured yet.",
                  supported_filters=frozenset({"regions", "segments"})),
    # ---------------------------------------------------------------- operations
    KpiDefinition("orders", "Orders", "operations", "count",
                  "COUNT(DISTINCT order_id) of revenue orders", "Number of non-cancelled orders.",
                  ("fact_sales.order_id",), "Distinct count.", "None.",
                  "With a category filter: orders containing that category."),
    KpiDefinition("units_sold", "Units sold", "operations", "count", "SUM(quantity)", "Product demand in units.",
                  ("fact_sales.quantity",), "Sum.", "None.", "Includes units later returned."),
    KpiDefinition("cancellation_rate", "Order cancellation rate", "operations", "percent",
                  "cancelled orders ÷ all orders", "Share of orders cancelled before fulfilment.",
                  ("fact_orders.status",), "Ratio of counts over fact_orders.", "None.", "Cancellation reasons are not recorded.",
                  higher_is_better=False),
    KpiDefinition("on_time_delivery_rate", "On-time delivery rate", "operations", "percent",
                  "delivered orders with delivered_date ≤ promised_delivery_date ÷ delivered orders",
                  "Share of deliveries arriving within the promised window.",
                  ("fact_orders.delivered_date", "fact_orders.promised_delivery_date"),
                  "Only delivered orders are evaluated.", "Orders still in transit are excluded.",
                  "Promise is a country-level standard, not a per-order quote."),
    KpiDefinition("avg_days_to_deliver", "Average days to deliver", "operations", "days",
                  "AVG(delivered_date − order_date)", "Average order-to-door time.",
                  ("fact_orders.delivered_date", "fact_orders.order_date"), "Mean over delivered orders.",
                  "Orders in transit excluded.", "Calendar days, not business days.", higher_is_better=False),
    KpiDefinition("stockout_rate", "Stock-out rate", "operations", "percent",
                  "product-weeks with backorders ÷ product-weeks", "How often products could not meet weekly demand from stock.",
                  ("fact_inventory_snapshots.is_stockout",), "Ratio over weekly snapshots ending in the period.",
                  "None.", "Weekly granularity; demand is not lost in the simulation (it is backordered).",
                  higher_is_better=False, supported_filters=frozenset({"categories"})),
    KpiDefinition("inventory_turnover", "Inventory turnover (annualised)", "operations", "ratio",
                  "COGS(period) ÷ average closing inventory value × (365 ÷ days in period)",
                  "How many times inventory is sold through per year.",
                  ("fact_sales.cogs", "fact_inventory_snapshots.closing_inventory_value"),
                  "Inventory value averaged over weekly snapshots in the period.", "Null without snapshots.",
                  "Inventory valued at standard unit cost for the snapshot year.",
                  supported_filters=frozenset({"categories"})),
    # ---------------------------------------------------------------- marketing
    KpiDefinition("marketing_spend", "Marketing spend", "marketing", "currency", "SUM(spend_usd)",
                  "Media and campaign spend in the period.", ("fact_marketing_spend.spend_usd",), "Sum by spend date.",
                  "None.", "With a region filter, global campaigns (not attributable to one region) are excluded.",
                  higher_is_better=None, supported_filters=frozenset({"regions"})),
    KpiDefinition("customer_acquisition_cost", "Customer acquisition cost (paid)", "marketing", "currency",
                  "paid marketing spend ÷ customers acquired through paid channels",
                  "Average media cost to acquire one customer via paid channels.",
                  ("fact_marketing_spend.spend_usd", "dim_customer.acquisition_channel"),
                  "Ratio of sums over the same period.", "Null when no paid acquisitions.",
                  "Last-touch acquisition channel recorded at sign-up; ignores organic halo effects.",
                  higher_is_better=False, supported_filters=frozenset()),
    KpiDefinition("marketing_efficiency_ratio", "Marketing efficiency ratio", "marketing", "ratio",
                  "net_sales ÷ marketing_spend", "Net sales generated per dollar of marketing (all customers).",
                  ("fact_sales.net_sales", "fact_marketing_spend.spend_usd"), "Ratio of sums.",
                  "Null when spend is zero.", "Not causal attribution; includes sales from existing customers.",
                  supported_filters=frozenset()),
]
KPI_BY_ID = {k.id: k for k in KPI_REGISTRY}


@dataclass
class KpiValue:
    id: str
    name: str
    domain: str
    unit: str
    value: float | None
    previous_value: float | None
    change: float | None
    year_ago_value: float | None = None
    higher_is_better: bool | None = True
    note: str | None = None
    definition: dict = field(default_factory=dict)


def _f(v) -> float | None:
    return None if v is None else float(v)


def _ratio(a, b) -> float | None:
    a, b = _f(a), _f(b)
    return None if a is None or not b else a / b


def _base_values(conn: Connection, f: AnalyticsFilters, p: Period) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    sf = build_filter(f, "s", date_col="order_date", period=p)
    row = conn.execute(text(f"""
        SELECT sum(gross_sales) gs, sum(discount_amount) disc, sum(net_sales) ns, sum(refund_amount) ref,
               sum(cogs) cogs, sum(quantity) units, sum(returned_quantity) ret_units,
               count(DISTINCT order_id) orders, count(DISTINCT customer_id) customers
        FROM analytics.fact_sales s WHERE s.is_revenue_order {sf.sql()}"""), sf.params).mappings().one()
    ns, cogs, ref = _f(row["ns"]) or 0.0, _f(row["cogs"]) or 0.0, _f(row["ref"]) or 0.0
    has_sales = row["orders"] > 0
    out.update(
        gross_sales=_f(row["gs"]) if has_sales else 0.0, discounts=_f(row["disc"]) if has_sales else 0.0,
        net_sales=ns, refunds=ref, net_revenue=ns - ref, cogs=cogs, gross_profit=ns - cogs,
        gross_margin=_ratio(ns - cogs, ns), average_order_value=_ratio(ns, row["orders"]),
        return_rate=_ratio(row["ret_units"], row["units"]), active_customers=float(row["customers"]),
        orders=float(row["orders"]), units_sold=_f(row["units"]) or 0.0,
        revenue_per_customer=_ratio(ns - ref, row["customers"]),
    )
    # customers: repeat & returning
    row = conn.execute(text(f"""
        WITH c AS (SELECT s.customer_id, count(DISTINCT s.order_id) n FROM analytics.fact_sales s
                   WHERE s.is_revenue_order {sf.sql()} GROUP BY 1)
        SELECT count(*) FILTER (WHERE c.n >= 2) repeaters,
               count(*) FILTER (WHERE d.first_order_date < :p_start) returning_n
        FROM c JOIN analytics.dim_customer d USING (customer_id)"""), sf.params).mappings().one()
    out["repeat_purchase_rate"] = _ratio(row["repeaters"], out["active_customers"])
    out["returning_customers"] = float(row["returning_n"])
    # retention vs previous period
    prev = p.previous()
    sfp = build_filter(f, "s", date_col="order_date", period=prev)
    params = {**sf.params, "q_start": prev.start, "q_end": prev.end}
    row = conn.execute(text(f"""
        WITH prev AS (SELECT DISTINCT s.customer_id FROM analytics.fact_sales s
                      WHERE s.is_revenue_order {sfp.sql().replace(':p_start', ':q_start').replace(':p_end', ':q_end')}),
             cur AS (SELECT DISTINCT s.customer_id FROM analytics.fact_sales s WHERE s.is_revenue_order {sf.sql()})
        SELECT (SELECT count(*) FROM prev) prev_n,
               (SELECT count(*) FROM prev JOIN cur USING (customer_id)) kept"""), params).mappings().one()
    retention = _ratio(row["kept"], row["prev_n"])
    out["customer_retention_rate"] = retention
    out["customer_churn_rate"] = None if retention is None else 1 - retention
    # orders-level (cancellations, fulfilment, first-time buyers)
    of = build_filter(f, "o", date_col="order_date", period=p, category_col=None, category_via_sales=True)
    row = conn.execute(text(f"""
        SELECT count(*) all_orders, count(*) FILTER (WHERE o.status = 'cancelled') cancelled,
               avg(CASE WHEN o.is_on_time THEN 1.0 WHEN o.is_on_time IS NOT NULL THEN 0.0 END) on_time,
               avg(o.days_to_deliver) days_deliver,
               count(*) FILTER (WHERE o.customer_order_number = 1 AND NOT d.is_legacy) first_buyers
        FROM analytics.fact_orders o JOIN analytics.dim_customer d USING (customer_id)
        WHERE TRUE {of.sql()}"""), of.params).mappings().one()
    out.update(cancellation_rate=_ratio(row["cancelled"], row["all_orders"]), on_time_delivery_rate=_f(row["on_time"]),
               avg_days_to_deliver=_f(row["days_deliver"]), first_time_buyers=float(row["first_buyers"]))
    # new customers (registration)
    cf = build_filter(f, "c", date_col="signup_date", period=p, category_col=None, channel_col=None)
    out["new_customers"] = float(conn.execute(text(
        f"SELECT count(*) FROM analytics.dim_customer c WHERE NOT c.is_legacy {cf.sql()}"), cf.params).scalar())
    # 12-month realised CLV
    cf2 = build_filter(f, "c", date_col="first_order_date", period=p, category_col=None, channel_col=None)
    row = conn.execute(text(f"""
        WITH as_of AS (SELECT max(order_date) d FROM analytics.fact_orders),
        eligible AS (SELECT c.customer_id, c.first_order_date FROM analytics.dim_customer c, as_of
                     WHERE NOT c.is_legacy AND c.first_order_date <= as_of.d - 365 {cf2.sql()})
        SELECT count(*) n, avg(v) clv FROM (
            SELECT e.customer_id, coalesce(sum(o.net_revenue), 0) v FROM eligible e
            LEFT JOIN analytics.fact_orders o ON o.customer_id = e.customer_id AND o.is_revenue_order
                 AND o.order_date < e.first_order_date + 365
            GROUP BY 1) t"""), cf2.params).mappings().one()
    out["clv_12m"] = _f(row["clv"]) if row["n"] else None
    # inventory
    inv = build_filter(f, "i", date_col="snapshot_date", period=p, region_col=None, segment_col=None, channel_col=None)
    row = conn.execute(text(f"""
        SELECT count(*) n, count(*) FILTER (WHERE i.is_stockout) so, avg(inv_value) avg_value FROM (
            SELECT i.snapshot_date, i.is_stockout, i.category,
                   sum(i.closing_inventory_value) OVER (PARTITION BY i.snapshot_date) inv_value
            FROM analytics.fact_inventory_snapshots i WHERE TRUE {inv.sql()}) i"""), inv.params).mappings().one()
    out["stockout_rate"] = _ratio(row["so"], row["n"])
    weekly_value = conn.execute(text(f"""
        SELECT avg(v) FROM (SELECT i.snapshot_date, sum(i.closing_inventory_value) v
                            FROM analytics.fact_inventory_snapshots i WHERE TRUE {inv.sql()} GROUP BY 1) t"""),
        inv.params).scalar()
    out["inventory_turnover"] = (cogs / float(weekly_value) * 365 / p.days) if weekly_value else None
    # marketing
    mf = build_filter(f, "m", date_col="spend_date", period=p, region_col="target_region", category_col=None,
                      segment_col=None, channel_col=None)
    spend = _f(conn.execute(text(f"SELECT sum(m.spend_usd) FROM analytics.fact_marketing_spend m WHERE TRUE {mf.sql()}"),
                            mf.params).scalar()) or 0.0
    out["marketing_spend"] = spend
    pf = build_filter(AnalyticsFilters(), "m", date_col="spend_date", period=p)
    paid_spend = _f(conn.execute(text(f"""SELECT sum(m.spend_usd) FROM analytics.fact_marketing_spend m
        JOIN analytics.dim_marketing_channel mc USING (marketing_channel) WHERE mc.is_paid {pf.sql()}"""),
        pf.params).scalar()) or 0.0
    paid_customers = conn.execute(text("""SELECT count(*) FROM analytics.dim_customer c
        JOIN analytics.dim_marketing_channel mc ON mc.marketing_channel = c.acquisition_channel
        WHERE mc.is_paid AND NOT c.is_legacy AND c.signup_date BETWEEN :s AND :e"""),
        {"s": p.start, "e": p.end}).scalar()
    out["customer_acquisition_cost"] = _ratio(paid_spend, paid_customers)
    total_ns = _f(conn.execute(text("""SELECT sum(net_sales) FROM analytics.fact_sales
        WHERE is_revenue_order AND order_date BETWEEN :s AND :e"""), {"s": p.start, "e": p.end}).scalar())
    total_spend = _f(conn.execute(text("SELECT sum(spend_usd) FROM analytics.fact_marketing_spend WHERE spend_date BETWEEN :s AND :e"),
                                  {"s": p.start, "e": p.end}).scalar())
    out["marketing_efficiency_ratio"] = _ratio(total_ns, total_spend)
    return out


def data_bounds(conn: Connection) -> tuple[date, date]:
    row = conn.execute(text("SELECT min(order_date), max(order_date) FROM analytics.fact_orders")).one()
    return row[0], row[1]


def resolve_period(conn: Connection, f: AnalyticsFilters) -> Period:
    """Default period: the last 90 days of available data."""
    lo, hi = data_bounds(conn)
    end = min(f.end_date or hi, hi)
    start = f.start_date or end - timedelta(days=89)
    return Period(max(start, lo), end)


def compute_kpis(engine: Engine, f: AnalyticsFilters, kpi_ids: list[str] | None = None) -> dict:
    with engine.connect() as conn:
        period = resolve_period(conn, f)
        current = _base_values(conn, f, period)
        previous = _base_values(conn, f, period.previous())
        yago = _base_values(conn, f, period.year_ago())
        lo, _ = data_bounds(conn)
    current["net_sales_growth"] = _growth(current["net_sales"], previous["net_sales"]) if period.previous().start >= lo else None
    current["net_sales_yoy_growth"] = _growth(current["net_sales"], yago["net_sales"]) if period.year_ago().start >= lo else None
    previous["net_sales_growth"] = previous["net_sales_yoy_growth"] = None
    yago["net_sales_growth"] = yago["net_sales_yoy_growth"] = None
    prev_valid = period.previous().start >= lo
    yago_valid = period.year_ago().start >= lo
    results = []
    for k in KPI_REGISTRY:
        if kpi_ids and k.id not in kpi_ids:
            continue
        unsupported = f.active_dimensions - k.supported_filters
        note = None
        value, prev_v, ya_v = current.get(k.id), previous.get(k.id), yago.get(k.id)
        if not prev_valid:
            prev_v = None
        if not yago_valid:
            ya_v = None
        if unsupported:
            value = prev_v = ya_v = None
            note = f"Not available with filter(s): {', '.join(sorted(unsupported))}"
        change = None
        if value is not None and prev_v is not None and k.unit not in ("percent",):
            change = _growth(value, prev_v)
        elif value is not None and prev_v is not None:
            change = value - prev_v  # percentage-point change for rates
        results.append(asdict(KpiValue(
            k.id, k.name, k.domain, k.unit, value, prev_v, change, ya_v, k.higher_is_better, note,
            {"formula": k.formula, "meaning": k.meaning, "limitations": k.limitations},
        )))
    return {
        "period": {"start": period.start, "end": period.end, "days": period.days},
        "comparison_period": {"start": period.previous().start, "end": period.previous().end},
        "year_ago_period": {"start": period.year_ago().start, "end": period.year_ago().end},
        "filters": f.model_dump(),
        "kpis": results,
    }


def _growth(cur: float | None, prev: float | None) -> float | None:
    if cur is None or not prev:
        return None
    return cur / prev - 1


def snapshot_kpis(engine: Engine, run_id: UUID | None) -> dict:
    """Pipeline step: persist the last-90-day KPI values for historical trend tracking."""
    result = compute_kpis(engine, AnalyticsFilters())
    rows = [
        {"run_id": str(run_id) if run_id else None, "kpi_id": k["id"], "period_start": result["period"]["start"],
         "period_end": result["period"]["end"], "value": k["value"]}
        for k in result["kpis"]
    ]
    with engine.begin() as conn:
        conn.execute(text("""INSERT INTO ops.kpi_snapshots (run_id, kpi_id, period_start, period_end, value)
                             VALUES (:run_id, :kpi_id, :period_start, :period_end, :value)"""), rows)
    return {"kpis_captured": len(rows), "period": {k: str(v) for k, v in result["period"].items()}}
