-- Business assertion: every cohort is fully active in its first month (retention = 1 at month 0).
select cohort_month from {{ ref('mart_cohort_retention') }}
where months_since_first_order = 0 and retention_rate <> 1
