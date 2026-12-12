-- id: anom_delivery_delay_weeks
-- title: Weeks where regional delivery times deviated from their 8-week norm
-- category: anomaly
-- question: When and where did fulfilment slow down abnormally?
-- techniques: weekly aggregation, trailing window baseline, deviation ranking
WITH wk AS (
    SELECT date_trunc('week', order_date)::date AS week_start, region,
           AVG(days_to_deliver) AS avg_days, COUNT(*) AS delivered_orders
    FROM analytics.fact_orders WHERE delivered_date IS NOT NULL GROUP BY 1, 2
),
b AS (
    SELECT wk.*, AVG(avg_days) OVER (PARTITION BY region ORDER BY week_start ROWS BETWEEN 8 PRECEDING AND 1 PRECEDING) AS baseline
    FROM wk
)
SELECT week_start, region, delivered_orders, ROUND(avg_days, 2) AS avg_days_to_deliver,
       ROUND(baseline, 2) AS baseline_8w, ROUND(avg_days - baseline, 2) AS deviation_days
FROM b
WHERE baseline IS NOT NULL
ORDER BY deviation_days DESC
LIMIT 15;
