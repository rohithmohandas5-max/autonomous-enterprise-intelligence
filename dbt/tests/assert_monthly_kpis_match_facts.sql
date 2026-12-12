-- Business assertion: the monthly KPI mart agrees with the fact table for total revenue-order net sales.
with mart as (select round(sum(net_sales), 2) as v from {{ ref('mart_monthly_kpis') }}),
     fact as (select round(sum(net_sales), 2) as v from {{ ref('fact_sales') }} where is_revenue_order)
select * from mart, fact where abs(mart.v - fact.v) > 0.05
