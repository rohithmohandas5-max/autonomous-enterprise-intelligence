-- id: rev_ytd_running_total
-- title: Year-to-date cumulative net sales compared across years
-- category: revenue
-- question: Is this year tracking ahead of previous years at the same point in the calendar?
-- techniques: CTE, running total (SUM OVER ORDER BY), conditional aggregation
WITH monthly AS (
    SELECT EXTRACT(year FROM order_date)::int AS year, EXTRACT(month FROM order_date)::int AS month,
           SUM(net_sales) AS net_sales
    FROM analytics.fact_sales WHERE is_revenue_order GROUP BY 1, 2
),
ytd AS (
    SELECT year, month, SUM(net_sales) OVER (PARTITION BY year ORDER BY month) AS ytd_net_sales FROM monthly
)
SELECT month,
       ROUND(MAX(ytd_net_sales) FILTER (WHERE year = 2022), 0) AS ytd_2022,
       ROUND(MAX(ytd_net_sales) FILTER (WHERE year = 2023), 0) AS ytd_2023,
       ROUND(MAX(ytd_net_sales) FILTER (WHERE year = 2024), 0) AS ytd_2024,
       ROUND(MAX(ytd_net_sales) FILTER (WHERE year = 2025), 0) AS ytd_2025
FROM ytd
GROUP BY month
ORDER BY month;
