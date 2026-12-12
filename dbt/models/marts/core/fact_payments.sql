-- depends_on: {{ ref('dim_date') }}
-- depends_on: {{ ref('fact_orders') }}
{{ config(post_hook=[
    "{{ primary_key('payment_id') }}",
    "{{ foreign_key('order_id', 'fact_orders', 'order_id') }}",
    "{{ foreign_key('date_key', 'dim_date', 'date_key') }}"
]) }}
-- Grain: one row per payment attempt (failed attempts, captures, voids and split tenders).
-- Payments for orders that have no valid lines (all lines quarantined at ingestion) are excluded here;
-- the ingestion quality check 'consistency.orders.without_items' reports them.
select payment_id, order_id, to_char(payment_date, 'YYYYMMDD')::int as date_key, payment_date,
       payment_method, amount_usd, payment_status
from {{ ref('stg_payments') }}
where order_id in (select order_id from {{ ref('fact_orders') }})
