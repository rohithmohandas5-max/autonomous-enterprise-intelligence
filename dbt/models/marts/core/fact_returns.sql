-- depends_on: {{ ref('dim_customer') }}
-- depends_on: {{ ref('dim_date') }}
-- depends_on: {{ ref('dim_product') }}
-- depends_on: {{ ref('fact_sales') }}
{{ config(
    post_hook=[
        "{{ primary_key('return_id') }}",
        "{{ foreign_key('order_item_id', 'fact_sales', 'order_item_id') }}",
        "{{ foreign_key('product_id', 'dim_product', 'product_id') }}",
        "{{ foreign_key('customer_id', 'dim_customer', 'customer_id') }}",
        "{{ foreign_key('date_key', 'dim_date', 'date_key') }}"
    ],
    indexes=[{'columns': ['return_date']}, {'columns': ['product_id']}]
) }}
-- Grain: one row per return of an order line.
select
    r.return_id,
    r.order_item_id,
    r.order_id,
    r.product_id,
    s.category,
    s.customer_id,
    s.country_code,
    s.region,
    to_char(r.return_date, 'YYYYMMDD')::int as date_key,
    r.return_date,
    s.order_date,
    (r.return_date - s.order_date) as days_after_order,
    r.quantity_returned,
    r.refund_amount_usd,
    r.return_reason,
    r.restocked
from {{ ref('stg_returns') }} r
join {{ ref('fact_sales') }} s using (order_item_id)
