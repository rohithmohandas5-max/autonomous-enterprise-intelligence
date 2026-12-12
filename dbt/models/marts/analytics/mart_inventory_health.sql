-- depends_on: {{ ref('dim_product') }}
{{ config(post_hook=["{{ primary_key('product_id') }}", "{{ foreign_key('product_id', 'dim_product', 'product_id') }}"]) }}
-- Latest inventory position per product with demand-based cover and trailing stock-out history.
-- Inventory turnover = trailing-52-week COGS / average closing inventory value over the same weeks.
with latest_date as (select max(snapshot_date) as d from {{ ref('fact_inventory_snapshots') }}),
latest as (
    select f.* from {{ ref('fact_inventory_snapshots') }} f join latest_date l on f.snapshot_date = l.d
),
trailing_stats as (
    select f.product_id,
           avg(f.units_demanded) filter (where f.snapshot_date > l.d - 56) as avg_weekly_demand_8w,
           count(*) filter (where f.is_stockout and f.snapshot_date > l.d - 91) as stockout_weeks_13w,
           count(*) filter (where f.is_stockout and f.snapshot_date > l.d - 364) as stockout_weeks_52w,
           avg(f.closing_inventory_value) filter (where f.snapshot_date > l.d - 364) as avg_inventory_value_52w
    from {{ ref('fact_inventory_snapshots') }} f cross join latest_date l
    group by f.product_id
),
cogs as (
    select s.product_id, sum(s.cogs) as cogs_52w
    from {{ ref('fact_sales') }} s cross join latest_date l
    where s.is_revenue_order and s.order_date > l.d - 364
    group by 1
)
select
    p.product_id, p.product_name, p.category, p.supplier_id, p.supplier_name,
    l.snapshot_date as as_of_week_end,
    l.closing_units as on_hand_units,
    l.units_on_order,
    l.reorder_point,
    l.closing_inventory_value as on_hand_value,
    round(t.avg_weekly_demand_8w, 2) as avg_weekly_demand_8w,
    round(l.closing_units / nullif(t.avg_weekly_demand_8w, 0), 1) as weeks_of_cover,
    t.stockout_weeks_13w,
    t.stockout_weeks_52w,
    round(c.cogs_52w / nullif(t.avg_inventory_value_52w, 0), 2) as inventory_turnover_52w,
    case
        when l.closing_units = 0 then 'Out of stock'
        when l.closing_units < l.reorder_point and l.units_on_order = 0 then 'Reorder needed'
        when l.closing_units < l.reorder_point then 'Below reorder point (on order)'
        when t.avg_weekly_demand_8w > 0 and l.closing_units / t.avg_weekly_demand_8w > 26 then 'Overstock'
        else 'Healthy'
    end as stock_status
from latest l
join {{ ref('dim_product') }} p using (product_id)
left join trailing_stats t using (product_id)
left join cogs c using (product_id)
