-- depends_on: {{ ref('dim_campaign') }}
-- depends_on: {{ ref('dim_date') }}
{{ config(
    post_hook=[
        "{{ primary_key('campaign_id, spend_date') }}",
        "{{ foreign_key('campaign_id', 'dim_campaign', 'campaign_id') }}",
        "{{ foreign_key('date_key', 'dim_date', 'date_key') }}"
    ],
    indexes=[{'columns': ['spend_date']}]
) }}
-- Grain: one row per campaign per day.
select
    s.campaign_id,
    to_char(s.spend_date, 'YYYYMMDD')::int as date_key,
    s.spend_date,
    c.marketing_channel,
    c.target_region,
    s.spend_usd,
    s.impressions,
    s.clicks,
    round(s.clicks::numeric / nullif(s.impressions, 0), 5) as ctr,
    round(s.spend_usd / nullif(s.clicks, 0), 4) as cpc
from {{ ref('stg_marketing_spend') }} s
join {{ ref('stg_campaigns') }} c using (campaign_id)
