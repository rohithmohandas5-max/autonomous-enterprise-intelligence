-- id: cohort_cumulative_value
-- title: Cumulative net revenue per customer by cohort at 3, 6 and 12 months
-- category: cohorts
-- question: How quickly do customer cohorts pay back, and is early value improving?
-- techniques: conditional aggregation over a cumulative window-derived mart
SELECT cohort_month,
       MAX(cohort_size) AS cohort_size,
       MAX(cumulative_revenue_per_customer) FILTER (WHERE months_since_first_order = 2) AS value_3m,
       MAX(cumulative_revenue_per_customer) FILTER (WHERE months_since_first_order = 5) AS value_6m,
       MAX(cumulative_revenue_per_customer) FILTER (WHERE months_since_first_order = 11) AS value_12m
FROM analytics.mart_cohort_retention
GROUP BY cohort_month
ORDER BY cohort_month;
