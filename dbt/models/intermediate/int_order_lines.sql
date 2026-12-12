-- Order lines enriched with order context, line-level financials and returns.
with returns as (
    select order_item_id,
           sum(quantity_returned) as returned_quantity,
           sum(refund_amount_usd) as refund_amount,
           min(return_date) as first_return_date
    from {{ ref('stg_returns') }}
    group by 1
)
select
    i.order_item_id,
    i.order_id,
    o.order_date,
    o.customer_id,
    o.channel_code,
    o.status as order_status,
    o.is_revenue_order,
    i.product_id,
    i.quantity,
    i.unit_list_price,
    i.unit_price,
    i.unit_cost,
    round(i.quantity * i.unit_list_price, 2) as gross_sales,
    round(i.quantity * (i.unit_list_price - i.unit_price), 2) as discount_amount,
    round(i.quantity * i.unit_price, 2) as net_sales,
    round(i.quantity * i.unit_cost, 2) as cogs,
    coalesce(r.returned_quantity, 0) as returned_quantity,
    coalesce(r.refund_amount, 0) as refund_amount,
    r.first_return_date
from {{ ref('stg_order_items') }} i
join {{ ref('stg_orders') }} o using (order_id)
left join returns r using (order_item_id)
