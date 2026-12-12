-- Lifetime purchasing summary per customer (revenue orders only).
select
    o.customer_id,
    min(o.order_date) as first_order_date,
    max(o.order_date) as last_order_date,
    count(*) as lifetime_orders,
    sum(t.net_sales) as lifetime_net_sales,
    sum(t.net_sales - t.refund_amount) as lifetime_net_revenue
from {{ ref('stg_orders') }} o
join {{ ref('int_order_totals') }} t using (order_id)
where o.is_revenue_order
group by 1
