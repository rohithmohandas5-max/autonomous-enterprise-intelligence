{{ config(post_hook=["{{ primary_key('month_start, marketing_channel') }}"]) }}
-- Acquisition efficiency by marketing channel and signup month.
-- CAC = paid spend / customers acquired through the channel that month (paid channels only).
-- Attributed revenue = acquired customers' net revenue in their first 90 days (last-touch, as recorded at signup).
with spend as (
    select date_trunc('month', spend_date)::date as month_start, marketing_channel,
           sum(spend_usd) as spend, sum(impressions) as impressions, sum(clicks) as clicks
    from {{ ref('fact_marketing_spend') }} group by 1, 2
),
acq as (
    select c.signup_month as month_start, c.acquisition_channel as marketing_channel,
           count(*) as new_customers,
           count(*) filter (where c.first_order_date is not null) as new_customers_purchased
    from {{ ref('dim_customer') }} c where not c.is_legacy group by 1, 2
),
rev90 as (
    select c.signup_month as month_start, c.acquisition_channel as marketing_channel,
           sum(o.net_revenue) as first_90d_net_revenue
    from {{ ref('dim_customer') }} c
    join {{ ref('fact_orders') }} o
      on o.customer_id = c.customer_id and o.is_revenue_order and o.order_date < c.signup_date + 90
    where not c.is_legacy
    group by 1, 2
),
keys as (select month_start, marketing_channel from spend union select month_start, marketing_channel from acq)
select
    k.month_start,
    k.marketing_channel,
    mc.channel_group,
    mc.is_paid,
    coalesce(s.spend, 0) as spend,
    coalesce(s.impressions, 0) as impressions,
    coalesce(s.clicks, 0) as clicks,
    coalesce(a.new_customers, 0) as new_customers,
    coalesce(a.new_customers_purchased, 0) as new_customers_purchased,
    round(s.spend / nullif(a.new_customers, 0), 2) as cac,
    coalesce(r.first_90d_net_revenue, 0) as first_90d_net_revenue,
    round(r.first_90d_net_revenue / nullif(s.spend, 0), 4) as first_90d_roas
from keys k
join {{ ref('dim_marketing_channel') }} mc using (marketing_channel)
left join spend s using (month_start, marketing_channel)
left join acq a using (month_start, marketing_channel)
left join rev90 r using (month_start, marketing_channel)
