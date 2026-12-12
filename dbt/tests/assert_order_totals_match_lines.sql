-- Business assertion: order-level net sales equal the sum of their lines.
select o.order_id
from {{ ref('fact_orders') }} o
join (select order_id, sum(net_sales) as v from {{ ref('fact_sales') }} group by 1) s using (order_id)
where abs(o.net_sales - s.v) > 0.01
