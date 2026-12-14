"""Root-cause analysis: explain a change in net sales between two periods.

Quantitative decomposition is exact arithmetic on warehouse data (observations). Anything
about *why* is a hypothesis drawn from correlated signals, and is labelled as such.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.analytics.filters import AnalyticsFilters, Period, build_filter
from app.analytics.kpi_engine import resolve_period

DIMENSIONS = {
    "region": "s.region",
    "category": "s.category",
    "channel": "s.channel_code",
    "segment": "s.segment",
    "country": "s.country_code",
}


def _totals(conn, f: AnalyticsFilters, p: Period) -> dict:
    sf = build_filter(f, "s", date_col="order_date", period=p)
    row = conn.execute(text(f"""
        SELECT COALESCE(SUM(s.net_sales), 0) AS net_sales, COUNT(DISTINCT s.order_id) AS orders,
               COUNT(DISTINCT s.customer_id) AS customers, COALESCE(SUM(s.quantity), 0) AS units,
               COALESCE(SUM(s.discount_amount), 0) AS discounts, COALESCE(SUM(s.gross_sales), 0) AS gross_sales,
               COALESCE(SUM(s.gross_profit), 0) AS gross_profit, COALESCE(SUM(s.returned_quantity), 0) AS returned_units,
               COUNT(DISTINCT s.order_id) FILTER (WHERE o.customer_order_number = 1) AS first_orders,
               COALESCE(SUM(s.net_sales) FILTER (WHERE o.customer_order_number = 1), 0) AS first_order_sales
        FROM analytics.fact_sales s JOIN analytics.fact_orders o USING (order_id)
        WHERE s.is_revenue_order {sf.sql()}"""), sf.params).mappings().one()
    d = {k: float(v) for k, v in row.items()}
    d["aov"] = d["net_sales"] / d["orders"] if d["orders"] else None
    d["units_per_order"] = d["units"] / d["orders"] if d["orders"] else None
    d["discount_rate"] = d["discounts"] / d["gross_sales"] if d["gross_sales"] else None
    d["gross_margin"] = d["gross_profit"] / d["net_sales"] if d["net_sales"] else None
    d["return_rate"] = d["returned_units"] / d["units"] if d["units"] else None
    d["repeat_orders"] = d["orders"] - d["first_orders"]
    d["repeat_order_sales"] = d["net_sales"] - d["first_order_sales"]
    return d


# Breakdowns computed by analyse_change, in one scan of fact_sales (GROUPING SETS).
_BREAKDOWNS = {**DIMENSIONS, "region_category": "s.region || ' / ' || s.category", "product": "p.product_name"}
_LIMITS = {"region_category": 10, "product": 10}


def _by_dimensions(conn, f: AnalyticsFilters, cur: Period, base: Period) -> dict[str, list[dict]]:
    """Every breakdown of analyse_change from a single pass over the two periods' rows.

    Equivalent to one ``GROUP BY`` per breakdown (same members, sums and distinct order counts), but the
    fact table is read once instead of seven times.
    """
    sf = build_filter(f, "s", date_col=None, period=None)
    names = list(_BREAKDOWNS)
    exprs = [_BREAKDOWNS[n] for n in names]
    select_cols = ", ".join(f"{e} AS k{i}" for i, e in enumerate(exprs))
    sets = ", ".join(f"({e})" for e in exprs)
    rows = conn.execute(text(f"""
        SELECT GROUPING({", ".join(exprs)}) AS g, {select_cols},
               COALESCE(SUM(s.net_sales) FILTER (WHERE s.order_date BETWEEN :c0 AND :c1), 0) AS current,
               COALESCE(SUM(s.net_sales) FILTER (WHERE s.order_date BETWEEN :b0 AND :b1), 0) AS baseline,
               COUNT(DISTINCT s.order_id) FILTER (WHERE s.order_date BETWEEN :c0 AND :c1) AS current_orders,
               COUNT(DISTINCT s.order_id) FILTER (WHERE s.order_date BETWEEN :b0 AND :b1) AS baseline_orders
        FROM analytics.fact_sales s LEFT JOIN analytics.dim_product p ON p.product_id = s.product_id
        WHERE s.is_revenue_order AND (s.order_date BETWEEN :c0 AND :c1 OR s.order_date BETWEEN :b0 AND :b1) {sf.sql()}
        GROUP BY GROUPING SETS ({sets})"""),
        {**sf.params, "c0": cur.start, "c1": cur.end, "b0": base.start, "b1": base.end}).mappings().all()
    full = (1 << len(names)) - 1
    which = {full & ~(1 << (len(names) - 1 - i)): i for i in range(len(names))}  # GROUPING bit = 0 when grouped
    grouped: dict[str, list] = {n: [] for n in names}
    for r in rows:
        i = which[r["g"]]
        grouped[names[i]].append({**r, "member": r[f"k{i}"]})
    return {n: _rank(grouped[n], _LIMITS.get(n, 12)) for n in names}


def _rank(rows: list, limit: int) -> list[dict]:
    total_delta = sum(float(r["current"]) - float(r["baseline"]) for r in rows)
    out = []
    for r in rows:
        c, b = float(r["current"]), float(r["baseline"])
        delta = c - b
        out.append({
            "member": r["member"], "current": c, "baseline": b, "delta": delta,
            "change_pct": delta / b if b else None,
            "share_of_total_change": delta / total_delta if total_delta else None,
            "current_orders": int(r["current_orders"]), "baseline_orders": int(r["baseline_orders"]),
        })
    out.sort(key=lambda x: abs(x["delta"]), reverse=True)
    return out[:limit]


def _signals(conn, f: AnalyticsFilters, cur: Period, base: Period, top_categories: list[str],
             top_regions: list[str]) -> list[dict]:
    """Correlated signals that may explain the change. Each is labelled as a hypothesis."""
    out: list[dict] = []
    params = {"c0": cur.start, "c1": cur.end, "b0": base.start, "b1": base.end}
    # stock-outs in the categories that moved most
    for r in conn.execute(text("""
        SELECT category, AVG(is_stockout::int) FILTER (WHERE snapshot_date BETWEEN :c0 AND :c1) AS cur,
               AVG(is_stockout::int) FILTER (WHERE snapshot_date BETWEEN :b0 AND :b1) AS base
        FROM analytics.fact_inventory_snapshots WHERE category = ANY(:cats) GROUP BY 1"""),
            {**params, "cats": top_categories}).mappings():
        if r["cur"] is not None and r["base"] is not None and float(r["cur"]) - float(r["base"]) > 0.05:
            out.append({"type": "inventory", "signal": f"Stock-out rate in {r['category']} rose from "
                        f"{float(r['base']):.1%} to {float(r['cur']):.1%}",
                        "hypothesis": f"Lost sales from unavailable {r['category']} products may explain part of the decline"})
    # marketing spend & acquisition
    m = conn.execute(text("""
        SELECT SUM(spend_usd) FILTER (WHERE spend_date BETWEEN :c0 AND :c1) AS cur,
               SUM(spend_usd) FILTER (WHERE spend_date BETWEEN :b0 AND :b1) AS base
        FROM analytics.fact_marketing_spend
        WHERE cardinality(CAST(:regs AS text[])) = 0 OR target_region = ANY(:regs) OR target_region = 'Global'"""),
        {**params, "regs": f.regions}).mappings().one()
    n = conn.execute(text("""
        SELECT COUNT(*) FILTER (WHERE signup_date BETWEEN :c0 AND :c1) AS cur,
               COUNT(*) FILTER (WHERE signup_date BETWEEN :b0 AND :b1) AS base
        FROM analytics.dim_customer
        WHERE NOT is_legacy AND (cardinality(CAST(:regs AS text[])) = 0 OR region = ANY(:regs))"""),
        {**params, "regs": f.regions}).mappings().one()
    if m["cur"] and m["base"] and n["base"]:
        sc = float(m["cur"]) / float(m["base"]) - 1
        nc = n["cur"] / n["base"] - 1
        if abs(sc) > 0.1 or abs(nc) > 0.1:
            cac_cur = float(m["cur"]) / n["cur"] if n["cur"] else None
            cac_base = float(m["base"]) / n["base"]
            out.append({"type": "marketing", "signal": f"Marketing spend changed {sc:+.1%}, new customers {nc:+.1%}"
                        + (f"; blended CAC {cac_base:,.0f} -> {cac_cur:,.0f}" if cac_cur else ""),
                        "hypothesis": "Changes in acquisition volume or efficiency may be contributing"})
    # delivery performance for regions that moved most
    for r in conn.execute(text("""
        SELECT region, AVG(is_on_time::int) FILTER (WHERE order_date BETWEEN :c0 AND :c1) AS cur,
               AVG(is_on_time::int) FILTER (WHERE order_date BETWEEN :b0 AND :b1) AS base
        FROM analytics.fact_orders WHERE region = ANY(:regs) AND is_on_time IS NOT NULL GROUP BY 1"""),
            {**params, "regs": top_regions}).mappings():
        if r["cur"] is not None and r["base"] is not None and float(r["base"]) - float(r["cur"]) > 0.05:
            out.append({"type": "operations", "signal": f"On-time delivery in {r['region']} fell from "
                        f"{float(r['base']):.1%} to {float(r['cur']):.1%}",
                        "hypothesis": "Slower delivery may be hurting conversion or repeat purchases in this region"})
    # detected anomalies overlapping the window
    for r in conn.execute(text("""
        SELECT a.metric, a.dimension, a.dimension_value, a.period_start, a.period_end, a.severity, a.direction
        FROM ml.anomalies a JOIN ml.model_runs r USING (model_run_id)
        WHERE r.is_selected AND a.severity IN ('medium', 'high', 'critical')
          AND a.period_start <= :c1 AND a.period_end >= :c0
        ORDER BY abs(a.score) DESC LIMIT 6"""), params).mappings():
        out.append({"type": "anomaly", "signal": f"{r['severity'].title()} {r['direction']} detected in {r['metric']} "
                    f"({r['dimension']}={r['dimension_value']}) {r['period_start']}..{r['period_end']}",
                    "hypothesis": "See the anomaly's evidence for supporting signals"})
    return out


def analyse_change(engine: Engine, f: AnalyticsFilters,
                   comparison: Literal["previous_period", "year_ago"] = "previous_period",
                   baseline_start: date | None = None, baseline_end: date | None = None) -> dict:
    with engine.connect() as conn:
        cur = resolve_period(conn, f)
        if baseline_start and baseline_end:
            base = Period(baseline_start, baseline_end)
        else:
            base = cur.previous() if comparison == "previous_period" else cur.year_ago()
        c, b = _totals(conn, f, cur), _totals(conn, f, base)
        delta = c["net_sales"] - b["net_sales"]
        # orders x AOV decomposition (additive, with interaction reported separately)
        if b["orders"] and c["orders"]:
            vol = (c["orders"] - b["orders"]) * b["aov"]
            rate = (c["aov"] - b["aov"]) * b["orders"]
            inter = delta - vol - rate
        else:
            vol = rate = inter = None
        breakdowns = _by_dimensions(conn, f, cur, base)
        dims = {d: breakdowns[d] for d in DIMENSIONS}
        rc, products = breakdowns["region_category"], breakdowns["product"]
        top_cats = [r["member"] for r in dims["category"][:3]]
        top_regs = [r["member"] for r in dims["region"][:3]]
        signals = _signals(conn, f, cur, base, top_cats, top_regs)

    def chg(k):
        return {"current": c[k], "baseline": b[k],
                "change_pct": (c[k] / b[k] - 1) if (c[k] is not None and b[k]) else None}

    summary = []
    direction = "increased" if delta >= 0 else "decreased"
    summary.append(f"Net sales {direction} by {abs(delta):,.0f} ({(delta / b['net_sales']):+.1%}) from "
                   f"{b['net_sales']:,.0f} to {c['net_sales']:,.0f}." if b["net_sales"] else
                   "No baseline sales in the comparison period.")
    if vol is not None:
        summary.append(f"Order volume accounts for {vol:+,.0f} and average order value for {rate:+,.0f} "
                       f"(interaction {inter:+,.0f}).")
    for d in ("region", "category", "channel"):
        if dims[d]:
            top = dims[d][0]
            if top["share_of_total_change"] is not None:
                summary.append(f"Largest {d} contributor: {top['member']} ({top['delta']:+,.0f}, "
                               f"{top['share_of_total_change']:.0%} of the total change).")
    if rc:
        summary.append(f"Largest region/category cell: {rc[0]['member']} ({rc[0]['delta']:+,.0f}).")

    return {
        "metric": "net_sales",
        "period": {"start": cur.start, "end": cur.end},
        "baseline_period": {"start": base.start, "end": base.end},
        "comparison": "custom" if baseline_start else comparison,
        "filters": f.model_dump(),
        "totals": {"current": c, "baseline": b, "delta": delta},
        "drivers": {k: chg(k) for k in ("orders", "aov", "customers", "units_per_order", "discount_rate",
                                        "gross_margin", "return_rate", "first_orders", "repeat_orders",
                                        "first_order_sales", "repeat_order_sales")},
        "decomposition": {"order_volume_effect": vol, "aov_effect": rate, "interaction": inter,
                          "method": "delta = (orders1-orders0) x AOV0 + (AOV1-AOV0) x orders0 + interaction"},
        "contributions": dims,
        "region_category": rc,
        "products": products,
        "signals": signals,
        "summary": summary,
        "notice": "Contributions are exact arithmetic on observed data. Signals are correlations offered as "
                  "hypotheses to investigate; they are not proven causes.",
    }
