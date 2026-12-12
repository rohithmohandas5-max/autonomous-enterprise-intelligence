-- Business assertion: campaign actual spend equals the daily spend facts.
with a as (select round(sum(actual_spend), 2) as v from {{ ref('dim_campaign') }}),
     b as (select round(sum(spend_usd), 2) as v from {{ ref('fact_marketing_spend') }})
select * from a, b where abs(a.v - b.v) > 0.05
