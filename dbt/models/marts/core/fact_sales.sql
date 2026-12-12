-- depends_on: {{ ref('dim_channel') }}
-- depends_on: {{ ref('dim_customer') }}
-- depends_on: {{ ref('dim_date') }}
-- depends_on: {{ ref('dim_geography') }}
-- depends_on: {{ ref('dim_product') }}
-- depends_on: {{ ref('fact_orders') }}
{{ config(
    post_hook=[
        "{{ primary_key('order_item_id') }}",
        "{{ foreign_key('order_id', 'fact_orders', 'order_id') }}",
        "{{ foreign_key('date_key', 'dim_date', 'date_key') }}",
        "{{ foreign_key('customer_id', 'dim_customer', 'customer_id') }}",
        "{{ foreign_key('product_id', 'dim_product', 'product_id') }}",
        "{{ foreign_key('country_code', 'dim_geography', 'country_code') }}",
        "{{ foreign_key('channel_code', 'dim_channel', 'channel_code') }}"
    ],
    indexes=[{'columns': ['order_date']}, {'columns': ['product_id']}, {'columns': ['customer_id']}]
) }}
-- Grain: one row per order line. Cancelled orders are kept (is_revenue_order = false) so that
-- cancellation analysis is possible; every revenue KPI filters on is_revenue_order.
select
    l.order_item_id,
    l.order_id,
    to_char(l.order_date, 'YYYYMMDD')::int as date_key,
    l.order_date,
    l.customer_id,
    l.product_id,
    p.category,
    c.country_code,
    c.region,
    c.segment,
    l.channel_code,
    l.order_status,
    l.is_revenue_order,
    l.quantity,
    l.unit_list_price,
    l.unit_price,
    l.unit_cost,
    l.gross_sales,
    l.discount_amount,
    l.net_sales,
    l.cogs,
    round(l.net_sales - l.cogs, 2) as gross_profit,
    l.returned_quantity,
    l.refund_amount,
    round(l.net_sales - l.refund_amount, 2) as net_revenue
from {{ ref('int_order_lines') }} l
join {{ ref('dim_customer') }} c using (customer_id)
join {{ ref('dim_product') }} p using (product_id)
