select order_item_id, order_id, product_id, quantity, unit_list_price, unit_price, unit_cost
from {{ source('raw', 'order_items') }}
