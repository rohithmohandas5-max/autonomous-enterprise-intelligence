-- id: ret_at_risk_high_value
-- title: High-value customers showing at-risk behaviour
-- category: retention
-- question: Which valuable customers should account managers contact first?
-- techniques: join of RFM mart and customer dimension, filtering, ranking
SELECT r.customer_id, c.segment, c.region, r.rfm_segment, r.recency_days, r.frequency,
       ROUND(r.monetary, 2) AS revenue_12m, ROUND(c.lifetime_net_revenue, 2) AS lifetime_revenue,
       RANK() OVER (ORDER BY c.lifetime_net_revenue DESC) AS value_rank
FROM analytics.mart_customer_rfm r
JOIN analytics.dim_customer c USING (customer_id)
WHERE r.rfm_segment IN ('At Risk - High Value', 'At Risk')
ORDER BY c.lifetime_net_revenue DESC
LIMIT 25;
