-- depends_on: {{ ref('dim_supplier') }}
{{ config(post_hook=[
    "{{ primary_key('product_id') }}",
    "{{ foreign_key('supplier_id', 'dim_supplier', 'supplier_id') }}"
]) }}
-- Product attributes with the current price/cost (history lives in dim_product_price_history).
select
    p.product_id, p.sku, p.product_name, p.category, p.brand, p.supplier_id, s.supplier_name,
    p.launch_date, p.base_return_rate,
    ph.list_price as current_list_price,
    ph.unit_cost as current_unit_cost,
    round((ph.list_price - ph.unit_cost) / nullif(ph.list_price, 0), 4) as current_margin_pct
from {{ ref('stg_products') }} p
join {{ ref('stg_suppliers') }} s using (supplier_id)
left join {{ ref('stg_product_price_history') }} ph on ph.product_id = p.product_id and ph.is_current
