{{ config(post_hook=["{{ primary_key('cohort_month, months_since_first_order') }}"]) }}
-- Monthly acquisition cohorts (first purchase month) for non-legacy customers.
-- retention_rate = customers active in month N / cohort size. Month 0 is always 1.0.
with as_of as (select max(activity_month) as last_month from {{ ref('fact_customer_activity') }}),
cohorts as (
    select cohort_month, count(*) as cohort_size
    from {{ ref('dim_customer') }}
    where not is_legacy and cohort_month is not null
    group by 1
),
activity as (
    select c.cohort_month, a.months_since_first_order, count(distinct a.customer_id) as active_customers,
           sum(a.net_revenue) as net_revenue
    from {{ ref('fact_customer_activity') }} a
    join {{ ref('dim_customer') }} c using (customer_id)
    where not c.is_legacy
    group by 1, 2
)
select
    a.cohort_month,
    a.months_since_first_order,
    co.cohort_size,
    a.active_customers,
    round(a.active_customers::numeric / co.cohort_size, 4) as retention_rate,
    round(a.net_revenue, 2) as net_revenue,
    round(sum(a.net_revenue) over (partition by a.cohort_month order by a.months_since_first_order)
          / co.cohort_size, 2) as cumulative_revenue_per_customer
from activity a
join cohorts co using (cohort_month)
cross join as_of
where (a.cohort_month + (a.months_since_first_order || ' months')::interval)::date <= as_of.last_month
