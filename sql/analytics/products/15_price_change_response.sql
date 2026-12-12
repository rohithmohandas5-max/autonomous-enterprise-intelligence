-- id: prod_price_change_response
-- title: Annual list-price changes versus unit demand by category
-- category: products
-- question: How did unit demand move when list prices were raised at each annual price update?
-- techniques: join to SCD-style price history, LAG, aggregation (descriptive, not causal)
WITH yearly AS (
    SELECT s.category, EXTRACT(year FROM s.order_date)::int AS year,
           SUM(s.quantity) AS units, AVG(s.unit_list_price) AS avg_list_price
    FROM analytics.fact_sales s
    WHERE s.is_revenue_order
    GROUP BY 1, 2
)
SELECT category, year, units,
       ROUND(avg_list_price, 2) AS avg_list_price,
       ROUND(avg_list_price / NULLIF(LAG(avg_list_price) OVER w, 0) - 1, 4) AS price_change,
       ROUND(units::numeric / NULLIF(LAG(units) OVER w, 0) - 1, 4) AS unit_change
FROM yearly
WINDOW w AS (PARTITION BY category ORDER BY year)
ORDER BY category, year;
