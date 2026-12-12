-- id: geo_region_scorecard
-- title: Regional scorecard (trailing 12 months vs prior 12 months)
-- category: geography
-- question: Which regions are growing, profitable and delivering on time?
-- techniques: CTE, conditional aggregation, ratio of sums
WITH as_of AS (SELECT MAX(order_date) AS d FROM analytics.fact_orders)
SELECT o.region,
       ROUND(SUM(o.net_sales) FILTER (WHERE o.order_date > a.d - 365), 2) AS net_sales_12m,
       ROUND(SUM(o.net_sales) FILTER (WHERE o.order_date > a.d - 365)
             / NULLIF(SUM(o.net_sales) FILTER (WHERE o.order_date <= a.d - 365 AND o.order_date > a.d - 730), 0) - 1, 4) AS yoy_growth,
       ROUND(SUM(o.gross_profit) FILTER (WHERE o.order_date > a.d - 365)
             / NULLIF(SUM(o.net_sales) FILTER (WHERE o.order_date > a.d - 365), 0), 4) AS gross_margin,
       ROUND(AVG(o.net_sales) FILTER (WHERE o.order_date > a.d - 365), 2) AS average_order_value,
       ROUND(AVG(CASE WHEN o.is_on_time THEN 1.0 WHEN o.is_on_time IS NOT NULL THEN 0.0 END)
             FILTER (WHERE o.order_date > a.d - 365), 4) AS on_time_rate,
       COUNT(DISTINCT o.customer_id) FILTER (WHERE o.order_date > a.d - 365) AS active_customers
FROM analytics.fact_orders o, as_of a
WHERE o.is_revenue_order
GROUP BY o.region
ORDER BY net_sales_12m DESC;
