-- id: cohort_retention_matrix
-- title: Quarterly cohort retention at months 1, 3, 6 and 12
-- category: cohorts
-- question: Are newer customer cohorts retaining better or worse than older ones?
-- techniques: conditional aggregation pivot over a cohort mart, weighted averages
SELECT date_trunc('quarter', cohort_month)::date AS cohort_quarter,
       SUM(cohort_size) FILTER (WHERE months_since_first_order = 0) AS customers,
       ROUND(SUM(active_customers) FILTER (WHERE months_since_first_order = 1)::numeric
             / NULLIF(SUM(cohort_size) FILTER (WHERE months_since_first_order = 1), 0), 4) AS m1,
       ROUND(SUM(active_customers) FILTER (WHERE months_since_first_order = 3)::numeric
             / NULLIF(SUM(cohort_size) FILTER (WHERE months_since_first_order = 3), 0), 4) AS m3,
       ROUND(SUM(active_customers) FILTER (WHERE months_since_first_order = 6)::numeric
             / NULLIF(SUM(cohort_size) FILTER (WHERE months_since_first_order = 6), 0), 4) AS m6,
       ROUND(SUM(active_customers) FILTER (WHERE months_since_first_order = 12)::numeric
             / NULLIF(SUM(cohort_size) FILTER (WHERE months_since_first_order = 12), 0), 4) AS m12
FROM analytics.mart_cohort_retention
GROUP BY 1
ORDER BY 1;
