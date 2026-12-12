-- depends_on: {{ ref('dim_product') }}
{{ config(post_hook=[
    "{{ primary_key('product_id, effective_from') }}",
    "{{ foreign_key('product_id', 'dim_product', 'product_id') }}"
]) }}
-- Type-2 style price history: one row per product per price validity window.
select product_id, effective_from, effective_to, is_current, list_price, unit_cost,
       round((list_price - unit_cost) / nullif(list_price, 0), 4) as margin_pct
from {{ ref('stg_product_price_history') }}
