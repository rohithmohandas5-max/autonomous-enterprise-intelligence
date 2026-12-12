{{ config(post_hook=["{{ primary_key('month_start') }}"]) }}
-- Company-level monthly KPI table (one row per calendar month). Definitions: KPI_DEFINITIONS.md.
-- Refunds are attributed to the month of the ORIGINAL ORDER (order-date basis), consistent with
-- fact_orders.net_revenue; recent months therefore still accrue returns.
with sales as (
    select date_trunc('month', order_date)::date as month_start,
           count(*) as orders,
           count(distinct customer_id) as active_customers,
           sum(gross_sales) as gross_sales,
           sum(discount_amount) as discounts,
           sum(net_sales) as net_sales,
           sum(cogs) as cogs,
           sum(net_sales - cogs) as gross_profit,
           sum(units) as units,
           count(*) filter (where customer_order_number = 1) as first_time_buyers,
           sum(refund_amount) as refunds,
           sum(returned_units) as returned_units
    from {{ ref('fact_orders') }}
    where is_revenue_order
    group by 1
),
signups as (
    select signup_month as month_start, count(*) as new_customers
    from {{ ref('dim_customer') }} where not is_legacy group by 1
),
spend as (
    select date_trunc('month', spend_date)::date as month_start, sum(spend_usd) as marketing_spend
    from {{ ref('fact_marketing_spend') }} group by 1
)
select
    s.month_start,
    s.orders,
    s.active_customers,
    s.units,
    s.gross_sales,
    s.discounts,
    s.net_sales,
    s.refunds as refunds,
    s.net_sales - s.refunds as net_revenue,
    s.cogs,
    s.gross_profit,
    round(s.gross_profit / nullif(s.net_sales, 0), 4) as gross_margin,
    round(s.net_sales / nullif(s.orders, 0), 2) as average_order_value,
    coalesce(g.new_customers, 0) as new_customers,
    s.first_time_buyers,
    coalesce(sp.marketing_spend, 0) as marketing_spend,
    round(s.returned_units::numeric / nullif(s.units, 0), 4) as return_unit_rate,
    round(s.net_sales / nullif(lag(s.net_sales) over (order by s.month_start), 0) - 1, 4) as net_sales_mom_growth,
    round(s.net_sales / nullif(lag(s.net_sales, 12) over (order by s.month_start), 0) - 1, 4) as net_sales_yoy_growth
from sales s
left join signups g using (month_start)
left join spend sp using (month_start)
