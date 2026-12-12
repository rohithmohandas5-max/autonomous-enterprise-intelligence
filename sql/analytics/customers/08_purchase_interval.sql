-- id: cust_purchase_interval
-- title: Time between repeat purchases by segment
-- category: customers
-- question: How long do customers typically wait between orders (informs the churn window)?
-- techniques: LAG window function, PERCENTILE_CONT
WITH gaps AS (
    SELECT customer_id, segment,
           order_date - LAG(order_date) OVER (PARTITION BY customer_id ORDER BY order_ts) AS days_since_previous
    FROM analytics.fact_orders
    WHERE is_revenue_order
)
SELECT segment,
       COUNT(days_since_previous) AS repeat_orders,
       PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY days_since_previous) AS median_days,
       PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY days_since_previous) AS p75_days,
       PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY days_since_previous) AS p90_days
FROM gaps
WHERE days_since_previous IS NOT NULL
GROUP BY segment
ORDER BY median_days;
