-- id: ret_monthly_customer_flows
-- title: Monthly active customers split into new, retained and reactivated
-- category: retention
-- question: Is the active base growing through retention or through new and returning customers?
-- techniques: LAG over customer activity, CASE classification, aggregation
WITH act AS (
    SELECT customer_id, activity_month, months_since_first_order,
           LAG(activity_month) OVER (PARTITION BY customer_id ORDER BY activity_month) AS previous_active_month
    FROM analytics.fact_customer_activity
)
SELECT activity_month,
       COUNT(*) AS active_customers,
       COUNT(*) FILTER (WHERE previous_active_month IS NULL) AS new_or_first_seen,
       COUNT(*) FILTER (WHERE previous_active_month = activity_month - INTERVAL '1 month') AS retained_from_last_month,
       COUNT(*) FILTER (WHERE previous_active_month < activity_month - INTERVAL '1 month') AS reactivated
FROM act
GROUP BY activity_month
ORDER BY activity_month;
