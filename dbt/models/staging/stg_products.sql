select product_id, sku, product_name, category, brand, supplier_id, launch_date,
       base_return_rate::numeric(6, 4) as base_return_rate
from {{ source('raw', 'products') }}
