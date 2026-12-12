-- id: ret_churn_by_segment_region
-- title: Observed churn by segment and region
-- category: retention
-- question: Where is observed customer churn (no purchase for 180+ days) concentrated?
-- techniques: GROUPING SETS for subtotals, conditional aggregation
SELECT COALESCE(segment, 'All segments') AS segment,
       COALESCE(region, 'All regions') AS region,
       COUNT(*) AS buyers,
       ROUND(AVG(CASE WHEN lifecycle_status = 'churned' THEN 1.0 ELSE 0.0 END), 4) AS churned_share,
       ROUND(AVG(CASE WHEN lifecycle_status = 'lapsed' THEN 1.0 ELSE 0.0 END), 4) AS lapsed_share
FROM analytics.dim_customer
WHERE lifecycle_status <> 'never_purchased'
GROUP BY GROUPING SETS ((segment, region), (segment), ())
ORDER BY segment, region;
