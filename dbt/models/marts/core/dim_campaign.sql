-- depends_on: {{ ref('dim_marketing_channel') }}
{{ config(post_hook=[
    "{{ primary_key('campaign_id') }}",
    "{{ foreign_key('marketing_channel', 'dim_marketing_channel', 'marketing_channel') }}"
]) }}
select c.campaign_id, c.campaign_name, c.marketing_channel, c.target_region, c.objective, c.campaign_type,
       c.start_date, c.end_date, c.planned_budget,
       coalesce(s.actual_spend, 0) as actual_spend
from {{ ref('stg_campaigns') }} c
left join (select campaign_id, sum(spend_usd) as actual_spend from {{ ref('stg_marketing_spend') }} group by 1) s
    using (campaign_id)
