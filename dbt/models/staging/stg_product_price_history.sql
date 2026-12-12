select product_id, effective_from,
       coalesce(effective_to, date '9999-12-31') as effective_to,
       effective_to is null as is_current,
       list_price, unit_cost
from {{ source('raw', 'product_price_history') }}
