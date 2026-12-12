-- depends_on: {{ ref('dim_date') }}
-- depends_on: {{ ref('dim_product') }}
{{ config(post_hook=[
    "{{ primary_key('snapshot_date, product_id') }}",
    "{{ foreign_key('product_id', 'dim_product', 'product_id') }}",
    "{{ foreign_key('date_key', 'dim_date', 'date_key') }}"
]) }}
-- Grain: one row per product per week (snapshot taken at week end).
select
    s.snapshot_date,
    to_char(s.snapshot_date, 'YYYYMMDD')::int as date_key,
    s.product_id,
    p.category,
    s.opening_units,
    s.units_received,
    s.units_demanded,
    s.units_backordered,
    s.closing_units,
    s.reorder_point,
    s.units_on_order,
    s.units_backordered > 0 as is_stockout,
    s.closing_units < s.reorder_point as is_below_reorder_point,
    round(s.closing_units * ph.unit_cost, 2) as closing_inventory_value
from {{ ref('stg_inventory_snapshots') }} s
join {{ ref('stg_products') }} p using (product_id)
left join {{ ref('stg_product_price_history') }} ph
    on ph.product_id = s.product_id and s.snapshot_date between ph.effective_from and ph.effective_to
where s.snapshot_date <= (select max(full_date) from {{ ref('dim_date') }})
