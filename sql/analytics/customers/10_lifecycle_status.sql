-- id: cust_lifecycle_status
-- title: Customer base by observed lifecycle status and region
-- category: customers
-- question: How much of the customer base is active, lapsed or churned in each region?
-- techniques: conditional aggregation pivot, window percentage
SELECT region,
       COUNT(*) FILTER (WHERE lifecycle_status = 'active') AS active,
       COUNT(*) FILTER (WHERE lifecycle_status = 'lapsed') AS lapsed,
       COUNT(*) FILTER (WHERE lifecycle_status = 'churned') AS churned,
       COUNT(*) FILTER (WHERE lifecycle_status = 'never_purchased') AS never_purchased,
       ROUND(COUNT(*) FILTER (WHERE lifecycle_status = 'active')::numeric
             / NULLIF(COUNT(*) FILTER (WHERE lifecycle_status <> 'never_purchased'), 0), 4) AS active_share_of_buyers,
       ROUND(SUM(lifetime_net_revenue) FILTER (WHERE lifecycle_status = 'churned'), 2) AS lifetime_revenue_of_churned
FROM analytics.dim_customer
GROUP BY region
ORDER BY active DESC;
