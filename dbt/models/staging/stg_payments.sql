select payment_id, order_id, payment_date, payment_method, amount_usd, payment_status
from {{ source('raw', 'payments') }}
