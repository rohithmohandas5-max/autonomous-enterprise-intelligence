-- id: mkt_customer_quality_by_channel
-- title: Customer quality by acquisition channel (12-month value vs CAC)
-- category: marketing
-- question: Which channels bring customers whose first-year value justifies their acquisition cost?
-- techniques: CTEs, LEFT JOIN with date-bounded join condition, value-to-cost ratio
WITH as_of AS (SELECT MAX(order_date) AS d FROM analytics.fact_orders),
eligible AS (
    SELECT c.customer_id, c.acquisition_channel, c.signup_date
    FROM analytics.dim_customer c, as_of a
    WHERE NOT c.is_legacy AND c.signup_date <= a.d - 365
),
value AS (
    SELECT e.acquisition_channel, e.customer_id, COALESCE(SUM(o.net_revenue), 0) AS value_12m
    FROM eligible e
    LEFT JOIN analytics.fact_orders o
      ON o.customer_id = e.customer_id AND o.is_revenue_order AND o.order_date < e.signup_date + 365
    GROUP BY 1, 2
),
cac AS (
    SELECT marketing_channel, SUM(spend) / NULLIF(SUM(new_customers), 0) AS cac
    FROM analytics.mart_marketing_channel_monthly GROUP BY 1
)
SELECT v.acquisition_channel, COUNT(*) AS customers,
       ROUND(AVG(v.value_12m), 2) AS avg_value_12m,
       ROUND(c.cac, 2) AS cac,
       ROUND(AVG(v.value_12m) / NULLIF(c.cac, 0), 2) AS value_to_cac_ratio
FROM value v LEFT JOIN cac c ON c.marketing_channel = v.acquisition_channel
GROUP BY v.acquisition_channel, c.cac
ORDER BY avg_value_12m DESC;
