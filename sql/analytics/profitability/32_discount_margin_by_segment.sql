-- id: prof_discount_margin_by_segment
-- title: Margin by discount depth and customer segment
-- category: profitability
-- question: Which segments' margins are most exposed to discounting?
-- techniques: CASE banding, multi-level GROUP BY, ratio of sums
SELECT segment,
       CASE WHEN discount_pct = 0 THEN 'none' WHEN discount_pct <= 10 THEN '5-10%' ELSE '15%+' END AS discount_band,
       COUNT(*) AS orders,
       ROUND(SUM(gross_profit) / NULLIF(SUM(net_sales), 0), 4) AS gross_margin,
       ROUND(AVG(net_sales), 2) AS avg_order_value
FROM analytics.fact_orders
WHERE is_revenue_order
GROUP BY segment, 2
ORDER BY segment, MIN(discount_pct);
