-- depends_on: {{ ref('dim_campaign') }}
{{ config(post_hook=["{{ primary_key('campaign_id') }}", "{{ foreign_key('campaign_id', 'dim_campaign', 'campaign_id') }}"]) }}
-- Campaign scorecard. Attribution: customers whose recorded acquisition campaign is this campaign.
with acq as (
    select acquisition_campaign_id as campaign_id, count(*) as customers_acquired,
           sum(lifetime_net_revenue) as acquired_lifetime_revenue
    from {{ ref('dim_customer') }} where acquisition_campaign_id is not null group by 1
),
rev90 as (
    select c.acquisition_campaign_id as campaign_id, sum(o.net_revenue) as first_90d_net_revenue
    from {{ ref('dim_customer') }} c
    join {{ ref('fact_orders') }} o
      on o.customer_id = c.customer_id and o.is_revenue_order and o.order_date < c.signup_date + 90
    where c.acquisition_campaign_id is not null
    group by 1
),
delivery as (
    select campaign_id, sum(impressions) as impressions, sum(clicks) as clicks
    from {{ ref('fact_marketing_spend') }} group by 1
)
select
    c.campaign_id, c.campaign_name, c.marketing_channel, c.target_region, c.campaign_type, c.objective,
    c.start_date, c.end_date, c.planned_budget, c.actual_spend,
    round(c.actual_spend / nullif(c.planned_budget, 0), 4) as budget_utilisation,
    coalesce(d.impressions, 0) as impressions,
    coalesce(d.clicks, 0) as clicks,
    round(d.clicks::numeric / nullif(d.impressions, 0), 5) as ctr,
    round(c.actual_spend / nullif(d.clicks, 0), 4) as cpc,
    coalesce(a.customers_acquired, 0) as customers_acquired,
    round(c.actual_spend / nullif(a.customers_acquired, 0), 2) as cac,
    coalesce(r.first_90d_net_revenue, 0) as first_90d_net_revenue,
    round((coalesce(r.first_90d_net_revenue, 0) - c.actual_spend) / nullif(c.actual_spend, 0), 4) as first_90d_romi
from {{ ref('dim_campaign') }} c
left join acq a using (campaign_id)
left join rev90 r using (campaign_id)
left join delivery d using (campaign_id)
