{{ config(severity='warn') }}
-- Consistency (warning): captured payments should equal order net sales + shipping. Mismatches arise when
-- order lines were quarantined during ingestion; they are reported, not hidden.
with paid as (
    select order_id, sum(amount_usd) as paid from {{ ref('fact_payments') }}
    where payment_status = 'captured' group by 1
)
select o.order_id, o.net_sales + o.shipping_fee as expected, p.paid
from {{ ref('fact_orders') }} o join paid p using (order_id)
where o.is_revenue_order and abs(o.net_sales + o.shipping_fee - p.paid) > 0.05
