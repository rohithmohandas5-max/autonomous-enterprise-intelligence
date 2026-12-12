-- id: anom_region_category_declines
-- title: Largest year-over-year revenue declines by region and category
-- category: anomaly
-- question: Which region-category combinations lost the most revenue against the same month last year (seasonality-controlled)?
-- techniques: CTE, LAG(12) partitioned by two dimensions, absolute-change ranking
WITH m AS (
    SELECT date_trunc('month', order_date)::date AS month_start, region, category, SUM(net_sales) AS net_sales
    FROM analytics.fact_sales WHERE is_revenue_order GROUP BY 1, 2, 3
),
c AS (
    SELECT m.*, LAG(net_sales, 12) OVER (PARTITION BY region, category ORDER BY month_start) AS last_year
    FROM m
)
SELECT month_start, region, category, ROUND(last_year, 2) AS same_month_last_year, ROUND(net_sales, 2) AS this_month,
       ROUND(net_sales - last_year, 2) AS change,
       ROUND(net_sales / NULLIF(last_year, 0) - 1, 4) AS pct_change
FROM c
WHERE last_year IS NOT NULL AND net_sales < last_year
ORDER BY net_sales - last_year
LIMIT 20;
