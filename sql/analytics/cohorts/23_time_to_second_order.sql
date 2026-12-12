-- id: cohort_time_to_second_order
-- title: Distribution of days from first to second order
-- category: cohorts
-- question: When should a post-purchase re-engagement campaign trigger?
-- techniques: ROW_NUMBER, self-reference via window, histogram bucketing
WITH ordered AS (
    SELECT customer_id, order_date,
           ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY order_ts) AS n
    FROM analytics.fact_orders WHERE is_revenue_order
),
second AS (
    SELECT f.customer_id, s.order_date - f.order_date AS days_to_second
    FROM ordered f JOIN ordered s ON s.customer_id = f.customer_id AND f.n = 1 AND s.n = 2
)
SELECT CASE WHEN days_to_second <= 30 THEN '0-30' WHEN days_to_second <= 60 THEN '31-60'
            WHEN days_to_second <= 90 THEN '61-90' WHEN days_to_second <= 180 THEN '91-180'
            ELSE '181+' END AS days_bucket,
       COUNT(*) AS customers,
       ROUND(COUNT(*)::numeric / SUM(COUNT(*)) OVER (), 4) AS share
FROM second
GROUP BY 1
ORDER BY MIN(days_to_second);
