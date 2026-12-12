-- depends_on: {{ ref('dim_campaign') }}
-- depends_on: {{ ref('dim_geography') }}
-- depends_on: {{ ref('dim_marketing_channel') }}
{{ config(
    post_hook=[
        "{{ primary_key('customer_id') }}",
        "{{ foreign_key('country_code', 'dim_geography', 'country_code') }}",
        "{{ foreign_key('acquisition_channel', 'dim_marketing_channel', 'marketing_channel') }}",
        "{{ foreign_key('acquisition_campaign_id', 'dim_campaign', 'campaign_id') }}"
    ],
    indexes=[{'columns': ['country_code']}, {'columns': ['segment']}]
) }}
-- Customer dimension. Lifecycle status is evaluated at the data as-of date (latest order date):
--   active  : ordered within the churn window (default 90 days)
--   lapsed  : last order 91-180 days ago
--   churned : last order more than 180 days ago (observed inactivity, not a prediction)
--   never_purchased : signed up but has no revenue orders
with as_of as (select max(order_date) as as_of_date from {{ ref('stg_orders') }})
select
    c.customer_id,
    c.signup_date,
    date_trunc('month', c.signup_date)::date as signup_month,
    c.country_code,
    g.country_name,
    g.region,
    c.segment,
    c.acquisition_channel,
    c.acquisition_campaign_id,
    c.email_opt_in,
    c.is_legacy,
    h.first_order_date,
    date_trunc('month', h.first_order_date)::date as cohort_month,
    h.last_order_date,
    coalesce(h.lifetime_orders, 0) as lifetime_orders,
    coalesce(h.lifetime_net_revenue, 0) as lifetime_net_revenue,
    (a.as_of_date - h.last_order_date) as days_since_last_order,
    case
        when h.last_order_date is null then 'never_purchased'
        when a.as_of_date - h.last_order_date <= {{ var('churn_inactivity_days') }} then 'active'
        when a.as_of_date - h.last_order_date <= 180 then 'lapsed'
        else 'churned'
    end as lifecycle_status,
    a.as_of_date
from {{ ref('stg_customers') }} c
join {{ ref('stg_geography') }} g using (country_code)
left join {{ ref('int_customer_order_history') }} h using (customer_id)
cross join as_of a
