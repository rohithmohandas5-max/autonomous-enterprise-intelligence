-- Business assertion: warehouse net sales equal the validated source order lines (no rows lost or duplicated).
with wh as (select round(sum(net_sales), 2) as v, count(*) as n from {{ ref('fact_sales') }}),
     src as (select round(sum(quantity * unit_price), 2) as v, count(*) as n from {{ source('raw', 'order_items') }})
select * from wh, src where wh.v <> src.v or wh.n <> src.n
