-- id: rev_discount_impact
-- title: Order economics by discount level
-- category: revenue
-- question: Do discounted orders bring larger baskets, and what do discounts cost in margin?
-- techniques: aggregation, CASE bucketing, ratio of sums
SELECT CASE WHEN discount_pct = 0 THEN '0%' ELSE discount_pct::int || '%' END AS discount_level,
       COUNT(*) AS orders,
       ROUND(AVG(net_sales), 2) AS avg_order_value,
       ROUND(SUM(discount_amount), 2) AS discount_given,
       ROUND(SUM(gross_profit) / NULLIF(SUM(net_sales), 0), 4) AS gross_margin,
       ROUND(SUM(refund_amount) / NULLIF(SUM(net_sales), 0), 4) AS refund_rate
FROM analytics.fact_orders
WHERE is_revenue_order
GROUP BY discount_pct
ORDER BY discount_pct;
