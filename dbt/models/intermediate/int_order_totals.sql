select
    order_id,
    count(*) as line_count,
    sum(quantity) as units,
    sum(gross_sales) as gross_sales,
    sum(discount_amount) as discount_amount,
    sum(net_sales) as net_sales,
    sum(cogs) as cogs,
    sum(refund_amount) as refund_amount,
    sum(returned_quantity) as returned_units
from {{ ref('int_order_lines') }}
group by 1
