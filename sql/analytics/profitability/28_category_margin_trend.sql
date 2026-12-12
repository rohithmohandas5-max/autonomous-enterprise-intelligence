-- id: prof_category_margin_trend
-- title: Gross margin by category and year
-- category: profitability
-- question: Is margin eroding in any category as costs rise?
-- techniques: conditional aggregation pivot by year, ratio of sums
SELECT category,
       ROUND(SUM(gross_profit) FILTER (WHERE EXTRACT(year FROM order_date) = 2022) / NULLIF(SUM(net_sales) FILTER (WHERE EXTRACT(year FROM order_date) = 2022), 0), 4) AS margin_2022,
       ROUND(SUM(gross_profit) FILTER (WHERE EXTRACT(year FROM order_date) = 2023) / NULLIF(SUM(net_sales) FILTER (WHERE EXTRACT(year FROM order_date) = 2023), 0), 4) AS margin_2023,
       ROUND(SUM(gross_profit) FILTER (WHERE EXTRACT(year FROM order_date) = 2024) / NULLIF(SUM(net_sales) FILTER (WHERE EXTRACT(year FROM order_date) = 2024), 0), 4) AS margin_2024,
       ROUND(SUM(gross_profit) FILTER (WHERE EXTRACT(year FROM order_date) = 2025) / NULLIF(SUM(net_sales) FILTER (WHERE EXTRACT(year FROM order_date) = 2025), 0), 4) AS margin_2025
FROM analytics.fact_sales
WHERE is_revenue_order
GROUP BY category
ORDER BY margin_2025;
