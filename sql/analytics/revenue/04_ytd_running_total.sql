-- id: rev_ytd_running_total
-- title: Year-to-date cumulative net sales compared across years
-- category: revenue
-- question: Is the latest year tracking ahead of the three previous years at the same point in the calendar?
-- techniques: CTE, running total (SUM OVER ORDER BY), conditional aggregation relative to the latest year
WITH latest AS (SELECT EXTRACT(year FROM MAX(order_date))::int AS y FROM analytics.fact_sales),
monthly AS (
    SELECT EXTRACT(year FROM order_date)::int AS year, EXTRACT(month FROM order_date)::int AS month,
           SUM(net_sales) AS net_sales
    FROM analytics.fact_sales WHERE is_revenue_order GROUP BY 1, 2
),
ytd AS (
    SELECT year, month, SUM(net_sales) OVER (PARTITION BY year ORDER BY month) AS ytd_net_sales FROM monthly
)
SELECT month,
       MAX(l.y) AS latest_year,
       ROUND(MAX(ytd_net_sales) FILTER (WHERE year = l.y - 3), 0) AS ytd_latest_minus_3,
       ROUND(MAX(ytd_net_sales) FILTER (WHERE year = l.y - 2), 0) AS ytd_latest_minus_2,
       ROUND(MAX(ytd_net_sales) FILTER (WHERE year = l.y - 1), 0) AS ytd_previous_year,
       ROUND(MAX(ytd_net_sales) FILTER (WHERE year = l.y), 0) AS ytd_latest_year
FROM ytd CROSS JOIN latest l
GROUP BY month
ORDER BY month;
