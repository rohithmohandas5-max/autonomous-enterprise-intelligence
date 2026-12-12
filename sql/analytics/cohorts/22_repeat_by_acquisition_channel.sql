-- id: cohort_repeat_by_acquisition_channel
-- title: 180-day repeat purchase rate by acquisition channel
-- category: cohorts
-- question: Which acquisition channels bring customers who come back?
-- techniques: CTE, correlated EXISTS subquery, eligibility window
WITH as_of AS (SELECT MAX(order_date) AS d FROM analytics.fact_orders),
eligible AS (
    SELECT c.customer_id, c.acquisition_channel, c.first_order_date
    FROM analytics.dim_customer c, as_of a
    WHERE NOT c.is_legacy AND c.first_order_date <= a.d - 180
)
SELECT e.acquisition_channel,
       COUNT(*) AS customers,
       ROUND(AVG(CASE WHEN EXISTS (
           SELECT 1 FROM analytics.fact_orders o
           WHERE o.customer_id = e.customer_id AND o.is_revenue_order
             AND o.order_date > e.first_order_date AND o.order_date <= e.first_order_date + 180
       ) THEN 1.0 ELSE 0.0 END), 4) AS repeat_rate_180d
FROM eligible e
GROUP BY e.acquisition_channel
ORDER BY repeat_rate_180d DESC;
