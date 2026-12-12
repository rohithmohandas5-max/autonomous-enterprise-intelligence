-- id: rev_monthly_growth
-- title: Monthly net sales with MoM, YoY growth and 3-month moving average
-- category: revenue
-- question: How are net sales trending, and is growth accelerating once seasonality is controlled for?
-- techniques: CTE, window functions (LAG, moving AVG)
WITH monthly AS (
    SELECT date_trunc('month', order_date)::date AS month_start,
           SUM(net_sales) AS net_sales,
           COUNT(DISTINCT order_id) AS orders
    FROM analytics.fact_sales
    WHERE is_revenue_order
    GROUP BY 1
)
SELECT month_start,
       ROUND(net_sales, 2) AS net_sales,
       orders,
       ROUND(net_sales / NULLIF(LAG(net_sales) OVER w, 0) - 1, 4) AS mom_growth,
       ROUND(net_sales / NULLIF(LAG(net_sales, 12) OVER w, 0) - 1, 4) AS yoy_growth,
       ROUND(AVG(net_sales) OVER (ORDER BY month_start ROWS BETWEEN 2 PRECEDING AND CURRENT ROW), 2) AS moving_avg_3m
FROM monthly
WINDOW w AS (ORDER BY month_start)
ORDER BY month_start;
