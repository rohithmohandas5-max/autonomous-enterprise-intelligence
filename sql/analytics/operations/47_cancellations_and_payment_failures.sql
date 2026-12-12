-- id: ops_cancellations_payment_failures
-- title: Cancellations and failed payment attempts by sales channel
-- category: operations
-- question: Which channels have the most order friction (cancellations, failed payments)?
-- techniques: CTEs, EXISTS semi-join, conditional aggregation
WITH failed AS (SELECT DISTINCT order_id FROM analytics.fact_payments WHERE payment_status = 'failed')
SELECT ch.channel_name,
       COUNT(*) AS orders,
       ROUND(AVG(CASE WHEN o.status = 'cancelled' THEN 1.0 ELSE 0.0 END), 4) AS cancellation_rate,
       ROUND(AVG(CASE WHEN EXISTS (SELECT 1 FROM failed f WHERE f.order_id = o.order_id) THEN 1.0 ELSE 0.0 END), 4) AS failed_payment_rate
FROM analytics.fact_orders o
JOIN analytics.dim_channel ch USING (channel_code)
GROUP BY ch.channel_name
ORDER BY cancellation_rate DESC;
