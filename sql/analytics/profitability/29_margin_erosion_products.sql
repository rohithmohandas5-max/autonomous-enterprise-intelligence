-- id: prof_margin_erosion_products
-- title: Products whose list-price margin fell the most since the first price list
-- category: profitability
-- question: Where have cost increases outpaced price increases?
-- techniques: FIRST_VALUE / LAST_VALUE windows over price history (SCD-style dimension)
WITH h AS (
    SELECT product_id, effective_from, margin_pct,
           FIRST_VALUE(margin_pct) OVER w AS first_margin,
           LAST_VALUE(margin_pct) OVER w AS latest_margin
    FROM analytics.dim_product_price_history
    WINDOW w AS (PARTITION BY product_id ORDER BY effective_from ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
)
SELECT DISTINCT p.product_name, p.category, h.first_margin, h.latest_margin,
       ROUND(h.latest_margin - h.first_margin, 4) AS margin_change_pts
FROM h JOIN analytics.dim_product p USING (product_id)
ORDER BY margin_change_pts
LIMIT 15;
