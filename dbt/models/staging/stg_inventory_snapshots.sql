select snapshot_date, product_id, opening_units, units_received, units_demanded, units_backordered,
       closing_units, reorder_point, units_on_order
from {{ source('raw', 'inventory_snapshots') }}
