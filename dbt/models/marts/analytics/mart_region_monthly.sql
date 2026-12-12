{{ config(post_hook=["{{ primary_key('month_start, region') }}"]) }}
select
    date_trunc('month', order_date)::date as month_start,
    region,
    count(*) as orders,
    count(distinct customer_id) as active_customers,
    sum(net_sales) as net_sales,
    sum(gross_profit) as gross_profit,
    round(sum(gross_profit) / nullif(sum(net_sales), 0), 4) as gross_margin,
    round(sum(net_sales) / nullif(count(*), 0), 2) as average_order_value,
    sum(refund_amount) as refunds_on_orders,
    round(avg(days_to_deliver), 2) as avg_days_to_deliver,
    round(avg(case when is_on_time then 1.0 when is_on_time is not null then 0.0 end), 4) as on_time_delivery_rate
from {{ ref('fact_orders') }}
where is_revenue_order
group by 1, 2
