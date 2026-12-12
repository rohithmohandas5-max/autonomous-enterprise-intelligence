-- id: cust_revenue_concentration
-- title: Revenue concentration by customer decile
-- category: customers
-- question: How dependent is the business on its top customers?
-- techniques: CTE, NTILE, window running share
WITH cust AS (
    SELECT customer_id, SUM(net_revenue) AS revenue
    FROM analytics.fact_orders WHERE is_revenue_order
    GROUP BY 1
),
deciles AS (SELECT customer_id, revenue, NTILE(10) OVER (ORDER BY revenue DESC) AS decile FROM cust)
SELECT decile,
       COUNT(*) AS customers,
       ROUND(SUM(revenue), 2) AS revenue,
       ROUND(SUM(revenue) / SUM(SUM(revenue)) OVER (), 4) AS share_of_revenue,
       ROUND(SUM(SUM(revenue)) OVER (ORDER BY decile) / SUM(SUM(revenue)) OVER (), 4) AS cumulative_share
FROM deciles
GROUP BY decile
ORDER BY decile;
