-- id: cust_segment_value
-- title: Customer value by segment (trailing 12 months)
-- category: customers
-- question: How do consumer, small-business and corporate customers differ in spend and frequency?
-- techniques: CTE, aggregation, ratio metrics
WITH as_of AS (SELECT MAX(order_date) AS d FROM analytics.fact_orders),
cust AS (
    SELECT o.customer_id, o.segment, COUNT(*) AS orders, SUM(o.net_revenue) AS revenue
    FROM analytics.fact_orders o, as_of
    WHERE o.is_revenue_order AND o.order_date > as_of.d - 365
    GROUP BY 1, 2
)
SELECT segment,
       COUNT(*) AS active_customers,
       ROUND(SUM(revenue), 2) AS net_revenue,
       ROUND(SUM(revenue) / SUM(SUM(revenue)) OVER (), 4) AS revenue_share,
       ROUND(AVG(orders), 2) AS orders_per_customer,
       ROUND(SUM(revenue) / SUM(orders), 2) AS average_order_value,
       ROUND(AVG(revenue), 2) AS revenue_per_customer
FROM cust
GROUP BY segment
ORDER BY net_revenue DESC;
