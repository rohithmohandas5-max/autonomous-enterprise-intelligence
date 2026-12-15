select order_id, customer_id, order_ts, order_ts::date as order_date, channel_code, status,
       discount_pct, shipping_fee, ship_date, delivered_date, promised_delivery_date,
       coalesce(status in ('completed', 'processing', 'shipped'), false) as is_revenue_order
from {{ source('raw', 'orders') }}
