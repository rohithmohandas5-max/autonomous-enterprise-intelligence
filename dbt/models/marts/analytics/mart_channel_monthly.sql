{{ config(post_hook=["{{ primary_key('month_start, channel_code') }}"]) }}
select
    date_trunc('month', o.order_date)::date as month_start,
    o.channel_code,
    ch.channel_name,
    count(*) as orders,
    sum(o.net_sales) as net_sales,
    sum(o.gross_profit) as gross_profit,
    round(sum(o.net_sales) / nullif(count(*), 0), 2) as average_order_value,
    count(*) filter (where o.status = 'cancelled') as cancelled_orders
from {{ ref('fact_orders') }} o
join {{ ref('dim_channel') }} ch using (channel_code)
group by 1, 2, 3
