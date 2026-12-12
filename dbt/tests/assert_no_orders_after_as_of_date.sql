-- Business assertion: no order is dated after the latest marketing/snapshot activity (future-dated records).
select order_id from {{ ref('fact_orders') }}
where order_date > (select max(spend_date) from {{ ref('fact_marketing_spend') }})
