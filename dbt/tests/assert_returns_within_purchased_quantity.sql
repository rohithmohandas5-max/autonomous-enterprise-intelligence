-- Business assertion: returned quantity never exceeds purchased quantity on the line.
select s.order_item_id from {{ ref('fact_sales') }} s where s.returned_quantity > s.quantity
