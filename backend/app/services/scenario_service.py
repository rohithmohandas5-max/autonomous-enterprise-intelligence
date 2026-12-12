"""What-if scenarios. Every output is HYPOTHETICAL: computed from observed baselines plus stated
assumptions (some user-supplied, some fitted from historical correlations). None of it is a
forecast of what will happen, and none of it is an observed result.
"""

from __future__ import annotations

import numpy as np
from sqlalchemy import text
from sqlalchemy.engine import Engine

LABEL = "HYPOTHETICAL SCENARIO - derived from assumptions, not observed results"


def _baseline_window(conn) -> tuple:
    end = conn.execute(text("SELECT MAX(order_date) FROM analytics.fact_orders")).scalar()
    return end, conn.execute(text("SELECT CAST(:e AS date) - 364"), {"e": end}).scalar()


def pricing(engine: Engine, price_change_pct: float, elasticity: float = -1.2, category: str | None = None) -> dict:
    """Constant-elasticity demand response: units1 = units0 x (1 + p) ^ elasticity."""
    if not -0.5 <= price_change_pct <= 0.5:
        raise ValueError("price_change_pct must be between -0.5 and 0.5")
    if not -5 <= elasticity <= 0:
        raise ValueError("elasticity must be between -5 and 0")
    with engine.connect() as conn:
        end, start = _baseline_window(conn)
        rows = conn.execute(text("""
            SELECT category, SUM(quantity) AS units, SUM(net_sales) AS net_sales, SUM(cogs) AS cogs,
                   SUM(refund_amount) AS refunds
            FROM analytics.fact_sales WHERE is_revenue_order AND order_date BETWEEN :s AND :e
              AND (CAST(:c AS text) IS NULL OR category = :c) GROUP BY 1 ORDER BY 3 DESC"""),
            {"s": start, "e": end, "c": category}).mappings().all()
    if not rows:
        raise ValueError("No baseline sales for the selected category")
    unit_factor = (1 + price_change_pct) ** elasticity
    out, tot = [], {"base_net_sales": 0.0, "scen_net_sales": 0.0, "base_gross_profit": 0.0, "scen_gross_profit": 0.0}
    for r in rows:
        units, ns, cogs = float(r["units"]), float(r["net_sales"]), float(r["cogs"])
        s_units = units * unit_factor
        s_ns = ns * (1 + price_change_pct) * unit_factor
        s_cogs = cogs * unit_factor
        out.append({"category": r["category"], "baseline_units": units, "scenario_units": s_units,
                    "baseline_net_sales": ns, "scenario_net_sales": s_ns,
                    "baseline_gross_profit": ns - cogs, "scenario_gross_profit": s_ns - s_cogs})
        tot["base_net_sales"] += ns
        tot["scen_net_sales"] += s_ns
        tot["base_gross_profit"] += ns - cogs
        tot["scen_gross_profit"] += s_ns - s_cogs
    # gross-profit-maximising price change within the allowed range, under the same assumptions
    margin = tot["base_gross_profit"] / tot["base_net_sales"]
    grid = np.linspace(-0.5, 0.5, 1001)
    gp_ratio = (1 + grid) ** elasticity * ((1 + grid) - (1 - margin)) / margin
    best = int(np.argmax(gp_ratio))
    return {
        "scenario": "pricing", "label": LABEL,
        "inputs": {"price_change_pct": price_change_pct, "elasticity": elasticity, "category": category},
        "baseline_window": {"start": start, "end": end},
        "assumptions": [
            f"Price elasticity of demand = {elasticity} (user assumption, constant across the price range and "
            "categories; not estimated from this data).",
            "Unit cost, discounts, mix and return rates stay at baseline levels.",
            "No competitor response, cannibalisation or stock constraints.",
        ],
        "results": {**tot, "net_sales_change": tot["scen_net_sales"] - tot["base_net_sales"],
                    "gross_profit_change": tot["scen_gross_profit"] - tot["base_gross_profit"],
                    "unit_change_pct": unit_factor - 1,
                    "profit_maximising_price_change_in_range": round(float(grid[best]), 3),
                    "profit_maximising_note": "At the range boundary the true optimum lies outside +/-50%, "
                                              "where the constant-elasticity assumption is least credible."
                                              if best in (0, len(grid) - 1) else None},
        "by_category": out,
    }


def marketing(engine: Engine, spend_change_pct: float, channel: str | None = None) -> dict:
    """Fits new_customers = a x spend^b per paid channel on monthly history (log-log OLS)."""
    if not -0.9 <= spend_change_pct <= 2.0:
        raise ValueError("spend_change_pct must be between -0.9 and 2.0")
    with engine.connect() as conn:
        hist = conn.execute(text("""
            SELECT marketing_channel, month_start, spend, new_customers, first_90d_net_revenue
            FROM analytics.mart_marketing_channel_monthly
            WHERE is_paid AND spend > 0 AND new_customers > 0
              AND month_start < date_trunc('month', (SELECT MAX(order_date) FROM analytics.fact_orders))
              AND (CAST(:c AS text) IS NULL OR marketing_channel = :c)
            ORDER BY 1, 2"""), {"c": channel}).mappings().all()
        margin = conn.execute(text("""SELECT SUM(gross_profit) / NULLIF(SUM(net_sales), 0) FROM analytics.fact_sales
            WHERE is_revenue_order AND order_date > (SELECT MAX(order_date) - 365 FROM analytics.fact_sales)""")).scalar()
    if not hist:
        raise ValueError("No paid-channel history for the selection")
    by: dict[str, list] = {}
    for r in hist:
        by.setdefault(r["marketing_channel"], []).append(r)
    results, totals = [], {"baseline_spend": 0.0, "scenario_spend": 0.0, "baseline_new": 0.0, "scenario_new": 0.0,
                           "baseline_value": 0.0, "scenario_value": 0.0}
    for ch, rs in by.items():
        x = np.log([float(r["spend"]) for r in rs])
        y = np.log([float(r["new_customers"]) for r in rs])
        if len(rs) < 12 or np.std(x) == 0:
            continue
        b, a = np.polyfit(x, y, 1)
        pred = a + b * x
        r2 = 1 - np.sum((y - pred) ** 2) / np.sum((y - y.mean()) ** 2)
        b_used = float(np.clip(b, 0.0, 1.0))
        last12 = rs[-12:]
        spend0 = sum(float(r["spend"]) for r in last12)
        new0 = sum(float(r["new_customers"]) for r in last12)
        mature = [r for r in rs[-15:-3] if r["first_90d_net_revenue"] is not None]
        v_per_cust = (sum(float(r["first_90d_net_revenue"]) for r in mature) /
                      max(sum(float(r["new_customers"]) for r in mature), 1)) if mature else 0.0
        new1 = new0 * (1 + spend_change_pct) ** b_used
        spend1 = spend0 * (1 + spend_change_pct)
        gp_value0, gp_value1 = new0 * v_per_cust * float(margin or 0), new1 * v_per_cust * float(margin or 0)
        results.append({
            "channel": ch, "fitted_elasticity": float(b), "elasticity_used": b_used, "r_squared": float(r2),
            "months": len(rs), "baseline_spend_12m": spend0, "scenario_spend_12m": spend1,
            "baseline_new_customers": new0, "scenario_new_customers": new1,
            "marginal_cac": (spend1 - spend0) / (new1 - new0) if abs(new1 - new0) > 1e-9 else None,
            "first_90d_revenue_per_customer": v_per_cust,
            "incremental_90d_gross_profit_minus_spend": (gp_value1 - gp_value0) - (spend1 - spend0),
        })
        totals["baseline_spend"] += spend0
        totals["scenario_spend"] += spend1
        totals["baseline_new"] += new0
        totals["scenario_new"] += new1
        totals["baseline_value"] += gp_value0
        totals["scenario_value"] += gp_value1
    return {
        "scenario": "marketing_spend", "label": LABEL,
        "inputs": {"spend_change_pct": spend_change_pct, "channel": channel},
        "assumptions": [
            "Acquisition response follows new_customers = a x spend^b, fitted per channel on monthly history "
            "(log-log OLS). b is clipped to [0, 1] (diminishing returns).",
            "The fit is correlational: seasonality and budget timing confound it, so R-squared is reported and low "
            "values mean low confidence.",
            "Value per customer = observed first-90-day net revenue per acquired customer x trailing gross margin; "
            "longer-term value is excluded.",
            "Spend change is applied evenly across the next 12 months.",
        ],
        "results": {**totals, "incremental_new_customers": totals["scenario_new"] - totals["baseline_new"],
                    "incremental_spend": totals["scenario_spend"] - totals["baseline_spend"],
                    "incremental_90d_gross_profit_minus_spend":
                        (totals["scenario_value"] - totals["baseline_value"])
                        - (totals["scenario_spend"] - totals["baseline_spend"])},
        "by_channel": results,
    }


def demand(engine: Engine, growth_pct: float) -> dict:
    """Applies a demand uplift to the forecast and current inventory cover."""
    if not -0.5 <= growth_pct <= 1.0:
        raise ValueError("growth_pct must be between -0.5 and 1.0")
    with engine.connect() as conn:
        fc = conn.execute(text("""SELECT SUM(predicted) AS predicted, SUM(lower_80) AS lo, SUM(upper_80) AS hi,
                   MIN(forecast_date) AS start, MAX(forecast_date) AS end
            FROM ml.forecast_points f JOIN ml.model_runs r USING (model_run_id)
            WHERE r.is_selected AND f.metric = 'net_sales' AND f.point_type = 'forecast'""")).mappings().one()
        inv = conn.execute(text("""
            SELECT h.product_id, h.product_name, h.category, h.supplier_name, h.on_hand_units, h.units_on_order,
                   h.avg_weekly_demand_8w, s.standard_lead_time_days, p.current_list_price
            FROM analytics.mart_inventory_health h JOIN analytics.dim_product p USING (product_id)
            JOIN analytics.dim_supplier s ON s.supplier_id = h.supplier_id""")).mappings().all()
    at_risk = []
    for r in inv:
        weekly = float(r["avg_weekly_demand_8w"] or 0) * (1 + growth_pct)
        if weekly <= 0:
            continue
        lead_weeks = float(r["standard_lead_time_days"]) / 7
        available = float(r["on_hand_units"] or 0) + float(r["units_on_order"] or 0)
        cover = available / weekly
        if cover < lead_weeks + 1:
            short = max(weekly * (lead_weeks + 1) - available, 0)
            at_risk.append({"product_id": r["product_id"], "product_name": r["product_name"], "category": r["category"],
                            "supplier": r["supplier_name"], "weekly_demand": weekly, "available_units": available,
                            "weeks_of_cover": cover, "lead_time_weeks": lead_weeks, "units_short": short,
                            "sales_at_risk": short * float(r["current_list_price"] or 0)})
    at_risk.sort(key=lambda x: x["sales_at_risk"], reverse=True)
    pred = float(fc["predicted"]) if fc["predicted"] is not None else None
    return {
        "scenario": "demand_change", "label": LABEL, "inputs": {"growth_pct": growth_pct},
        "assumptions": [
            "Demand uplift applies uniformly to every product and day.",
            "Baseline is the selected forecast model's 90-day point forecast (itself a prediction).",
            "Products are at risk when on-hand plus on-order stock covers less than supplier lead time + 1 week.",
            "Sales at risk = units short x current list price (before discounts).",
        ],
        "results": {
            "forecast_window": {"start": fc["start"], "end": fc["end"]},
            "baseline_forecast_net_sales": pred,
            "scenario_net_sales": pred * (1 + growth_pct) if pred is not None else None,
            "baseline_interval_80": [fc["lo"], fc["hi"]],
            "products_at_risk": len(at_risk),
            "sales_at_risk": sum(x["sales_at_risk"] for x in at_risk),
        },
        "products_at_risk": at_risk[:50],
    }


def retention(engine: Engine, churn_reduction_pct: float, tier: str = "high") -> dict:
    """Value of reducing churn probability for a risk tier by a relative percentage."""
    if not 0 < churn_reduction_pct <= 1:
        raise ValueError("churn_reduction_pct must be in (0, 1]")
    if tier not in ("high", "medium", "low", "all"):
        raise ValueError("tier must be high, medium, low or all")
    with engine.connect() as conn:
        r = conn.execute(text("""
            SELECT COUNT(*) AS customers, SUM(churn_probability) AS expected_churners,
                   SUM(churn_probability * revenue_365d) AS revenue_at_risk
            FROM ml.churn_scores s JOIN ml.model_runs m USING (model_run_id)
            WHERE m.is_selected AND (CAST(:t AS text) = 'all' OR s.risk_tier = :t)"""), {"t": tier}).mappings().one()
    if not r["customers"]:
        raise ValueError("No churn scores available; run the pipeline first")
    exp_churn, rev = float(r["expected_churners"]), float(r["revenue_at_risk"] or 0)
    return {
        "scenario": "retention", "label": LABEL, "inputs": {"churn_reduction_pct": churn_reduction_pct, "tier": tier},
        "assumptions": [
            "Churn probabilities come from the selected churn model (predictions, not outcomes).",
            "A retention action reduces each targeted customer's churn probability by the stated relative amount.",
            "A retained customer repeats their trailing 12-month net revenue; campaign cost is not included.",
        ],
        "results": {"targeted_customers": int(r["customers"]), "expected_churners": exp_churn,
                    "customers_retained": exp_churn * churn_reduction_pct,
                    "revenue_at_risk_12m": rev, "revenue_protected_12m": rev * churn_reduction_pct},
    }
