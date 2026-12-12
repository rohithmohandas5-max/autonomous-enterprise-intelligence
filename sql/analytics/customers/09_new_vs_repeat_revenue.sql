-- id: cust_new_vs_repeat_revenue
-- title: Monthly revenue from first orders versus repeat orders
-- category: customers
-- question: How much of growth comes from acquiring customers versus selling to existing ones?
-- techniques: conditional aggregation (FILTER), window share
SELECT date_trunc('month', order_date)::date AS month_start,
       ROUND(SUM(net_sales) FILTER (WHERE customer_order_number = 1), 2) AS first_order_sales,
       ROUND(SUM(net_sales) FILTER (WHERE customer_order_number > 1), 2) AS repeat_order_sales,
       ROUND(SUM(net_sales) FILTER (WHERE customer_order_number > 1) / NULLIF(SUM(net_sales), 0), 4) AS repeat_share
FROM analytics.fact_orders
WHERE is_revenue_order
GROUP BY 1
ORDER BY 1;
