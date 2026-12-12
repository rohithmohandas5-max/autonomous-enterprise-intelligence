-- id: prof_channel_profitability
-- title: Profitability by sales channel (trailing 12 months)
-- category: profitability
-- question: Which sales channels are most profitable after refunds?
-- techniques: dimension join, CTE, ratio of sums
WITH as_of AS (SELECT MAX(order_date) AS d FROM analytics.fact_orders)
SELECT ch.channel_name, ch.channel_type,
       COUNT(*) AS orders,
       ROUND(SUM(o.net_sales), 2) AS net_sales,
       ROUND(SUM(o.gross_profit) / NULLIF(SUM(o.net_sales), 0), 4) AS gross_margin,
       ROUND(SUM(o.refund_amount) / NULLIF(SUM(o.net_sales), 0), 4) AS refund_rate,
       ROUND((SUM(o.gross_profit) - SUM(o.refund_amount)) / NULLIF(COUNT(*), 0), 2) AS profit_after_refunds_per_order
FROM analytics.fact_orders o
JOIN analytics.dim_channel ch USING (channel_code), as_of a
WHERE o.is_revenue_order AND o.order_date > a.d - 365
GROUP BY ch.channel_name, ch.channel_type
ORDER BY profit_after_refunds_per_order DESC;
