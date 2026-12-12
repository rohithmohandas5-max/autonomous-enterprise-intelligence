-- id: anom_daily_revenue_zscore
-- title: Days with unusual net sales versus a same-weekday baseline
-- category: anomaly
-- question: Which days deviated most from the expected level for that weekday?
-- techniques: window frames over same-weekday partitions, z-score, ranking
WITH daily AS (
    SELECT order_date, EXTRACT(isodow FROM order_date) AS dow, SUM(net_sales) AS net_sales
    FROM analytics.fact_sales WHERE is_revenue_order GROUP BY 1
),
baseline AS (
    SELECT order_date, net_sales,
           AVG(net_sales) OVER w AS baseline_mean,
           STDDEV_SAMP(net_sales) OVER w AS baseline_sd
    FROM daily
    WINDOW w AS (PARTITION BY dow ORDER BY order_date ROWS BETWEEN 8 PRECEDING AND 1 PRECEDING)
)
SELECT b.order_date, ROUND(b.net_sales, 2) AS net_sales, ROUND(b.baseline_mean, 2) AS baseline,
       ROUND((b.net_sales - b.baseline_mean) / NULLIF(b.baseline_sd, 0), 2) AS z_score,
       d.is_black_friday_weekend, d.holidays
FROM baseline b JOIN analytics.dim_date d ON d.full_date = b.order_date
WHERE b.baseline_sd IS NOT NULL
ORDER BY ABS((b.net_sales - b.baseline_mean) / NULLIF(b.baseline_sd, 0)) DESC NULLS LAST
LIMIT 20;
