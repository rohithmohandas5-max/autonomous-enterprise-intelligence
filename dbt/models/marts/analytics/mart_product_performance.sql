-- depends_on: {{ ref('dim_product') }}
{{ config(post_hook=["{{ primary_key('product_id') }}", "{{ foreign_key('product_id', 'dim_product', 'product_id') }}"]) }}
-- Product scorecard: lifetime and trailing-12-month (T12M) performance as of the data as-of date.
with as_of as (select max(order_date) as d from {{ ref('fact_sales') }}),
sales as (
    select s.product_id,
           sum(s.quantity) as units_sold,
           sum(s.net_sales) as net_sales,
           sum(s.gross_profit) as gross_profit,
           sum(s.net_sales) filter (where s.order_date > a.d - 365) as net_sales_t12m,
           sum(s.net_sales) filter (where s.order_date <= a.d - 365 and s.order_date > a.d - 730) as net_sales_prior_12m,
           sum(s.gross_profit) filter (where s.order_date > a.d - 365) as gross_profit_t12m,
           sum(s.quantity) filter (where s.order_date > a.d - 365) as units_t12m,
           count(distinct s.order_id) as orders
    from {{ ref('fact_sales') }} s cross join as_of a
    where s.is_revenue_order
    group by 1
),
rets as (
    select product_id, sum(quantity_returned) as units_returned, sum(refund_amount_usd) as refunds
    from {{ ref('fact_returns') }} group by 1
)
select
    p.product_id, p.product_name, p.category, p.brand, p.supplier_name,
    coalesce(s.units_sold, 0) as units_sold,
    coalesce(s.orders, 0) as orders,
    coalesce(s.net_sales, 0) as net_sales,
    coalesce(s.gross_profit, 0) as gross_profit,
    round(s.gross_profit / nullif(s.net_sales, 0), 4) as gross_margin,
    coalesce(r.units_returned, 0) as units_returned,
    coalesce(r.refunds, 0) as refunds,
    round(coalesce(r.units_returned, 0)::numeric / nullif(s.units_sold, 0), 4) as return_rate,
    coalesce(s.net_sales_t12m, 0) as net_sales_t12m,
    coalesce(s.gross_profit_t12m, 0) as gross_profit_t12m,
    coalesce(s.units_t12m, 0) as units_t12m,
    round(s.net_sales_t12m / nullif(s.net_sales_prior_12m, 0) - 1, 4) as net_sales_yoy_growth,
    rank() over (partition by p.category order by coalesce(s.net_sales_t12m, 0) desc) as category_rank_t12m
from {{ ref('dim_product') }} p
left join sales s using (product_id)
left join rets r using (product_id)
