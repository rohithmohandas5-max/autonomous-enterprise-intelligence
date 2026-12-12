-- id: ops_fulfilment_by_region_month
-- title: Monthly on-time delivery rate by region
-- category: operations
-- question: Is each region meeting its delivery promise consistently?
-- techniques: aggregation over a regional mart, MIN/MAX windows for range
SELECT region, month_start, on_time_delivery_rate, avg_days_to_deliver,
       MIN(on_time_delivery_rate) OVER (PARTITION BY region) AS worst_month_rate,
       MAX(on_time_delivery_rate) OVER (PARTITION BY region) AS best_month_rate
FROM analytics.mart_region_monthly
ORDER BY region, month_start;
