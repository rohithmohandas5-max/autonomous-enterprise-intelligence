-- id: rev_weekday_pattern
-- title: Average daily net sales by day of week
-- category: revenue
-- question: Which days of the week generate the most revenue (useful for staffing and promotion timing)?
-- techniques: CTE, join to date dimension, aggregation
WITH daily AS (
    SELECT order_date, SUM(net_sales) AS net_sales
    FROM analytics.fact_sales WHERE is_revenue_order GROUP BY 1
)
SELECT d.iso_day_of_week, d.day_name, d.is_weekend,
       COUNT(*) AS days_observed,
       ROUND(AVG(daily.net_sales), 2) AS avg_daily_net_sales,
       ROUND(AVG(daily.net_sales) / AVG(AVG(daily.net_sales)) OVER () - 1, 4) AS vs_average_day
FROM daily
JOIN analytics.dim_date d ON d.full_date = daily.order_date
GROUP BY d.iso_day_of_week, d.day_name, d.is_weekend
ORDER BY d.iso_day_of_week;
