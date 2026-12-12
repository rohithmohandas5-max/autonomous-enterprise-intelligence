-- depends_on: {{ ref('dim_channel') }}
-- depends_on: {{ ref('dim_customer') }}
-- depends_on: {{ ref('dim_date') }}
-- depends_on: {{ ref('dim_geography') }}
{{ config(
    post_hook=[
        "{{ primary_key('order_id') }}",
        "{{ foreign_key('date_key', 'dim_date', 'date_key') }}",
        "{{ foreign_key('customer_id', 'dim_customer', 'customer_id') }}",
        "{{ foreign_key('country_code', 'dim_geography', 'country_code') }}",
        "{{ foreign_key('channel_code', 'dim_channel', 'channel_code') }}"
    ],
    indexes=[{'columns': ['order_date']}, {'columns': ['customer_id', 'order_date']}]
) }}
-- Grain: one row per order. Includes order-level financials and fulfilment performance.
select
    o.order_id,
    to_char(o.order_date, 'YYYYMMDD')::int as date_key,
    o.order_date,
    o.order_ts,
    o.customer_id,
    c.country_code,
    c.region,
    c.segment,
    o.channel_code,
    o.status,
    o.is_revenue_order,
    o.discount_pct,
    t.line_count,
    t.units,
    t.gross_sales,
    t.discount_amount,
    t.net_sales,
    t.cogs,
    round(t.net_sales - t.cogs, 2) as gross_profit,
    t.refund_amount,
    t.returned_units,
    round(t.net_sales - t.refund_amount, 2) as net_revenue,
    o.shipping_fee,
    o.ship_date,
    o.delivered_date,
    o.promised_delivery_date,
    (o.ship_date - o.order_date) as days_to_ship,
    (o.delivered_date - o.order_date) as days_to_deliver,
    case when o.delivered_date is not null then o.delivered_date <= o.promised_delivery_date end as is_on_time,
    case when o.is_revenue_order
         then row_number() over (partition by o.customer_id, o.is_revenue_order order by o.order_ts, o.order_id)
    end as customer_order_number,
    exists (
        select 1 from {{ ref('stg_public_holidays') }} h
        where h.holiday_date = o.order_date and h.country_code = c.country_code
    ) as is_local_holiday
from {{ ref('stg_orders') }} o
join {{ ref('int_order_totals') }} t using (order_id)
join {{ ref('dim_customer') }} c using (customer_id)
