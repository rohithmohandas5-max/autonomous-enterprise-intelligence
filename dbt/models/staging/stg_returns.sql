select return_id, order_item_id, order_id, product_id, return_date, quantity_returned,
       refund_amount_usd, return_reason, restocked
from {{ source('raw', 'returns') }}
