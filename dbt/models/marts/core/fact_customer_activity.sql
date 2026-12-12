-- depends_on: {{ ref('dim_customer') }}
{{ config(post_hook=[
    "{{ primary_key('customer_id, activity_month') }}",
    "{{ foreign_key('customer_id', 'dim_customer', 'customer_id') }}"
]) }}
-- Grain: one row per customer per month in which the customer placed at least one revenue order.
select
    o.customer_id,
    date_trunc('month', o.order_date)::date as activity_month,
    count(*) as orders,
    sum(o.net_sales) as net_sales,
    sum(o.net_revenue) as net_revenue,
    sum(o.gross_profit) as gross_profit,
    (extract(year from age(date_trunc('month', o.order_date), c.cohort_month)) * 12
     + extract(month from age(date_trunc('month', o.order_date), c.cohort_month)))::int as months_since_first_order
from {{ ref('fact_orders') }} o
join {{ ref('dim_customer') }} c using (customer_id)
where o.is_revenue_order
group by o.customer_id, date_trunc('month', o.order_date), c.cohort_month
