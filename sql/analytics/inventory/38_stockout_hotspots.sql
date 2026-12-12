-- id: inv_stockout_hotspots
-- title: Products with the most stock-out weeks in the last year
-- category: inventory
-- question: Which products and suppliers cause the most stock-outs?
-- techniques: CTE, conditional counts, dimension joins, ranking
WITH as_of AS (SELECT MAX(snapshot_date) AS d FROM analytics.fact_inventory_snapshots)
SELECT p.product_name, p.category, p.supplier_name,
       COUNT(*) FILTER (WHERE f.is_stockout) AS stockout_weeks,
       SUM(f.units_backordered) AS units_backordered,
       RANK() OVER (ORDER BY COUNT(*) FILTER (WHERE f.is_stockout) DESC) AS rank
FROM analytics.fact_inventory_snapshots f
JOIN analytics.dim_product p USING (product_id), as_of a
WHERE f.snapshot_date > a.d - 364
GROUP BY p.product_name, p.category, p.supplier_name
HAVING COUNT(*) FILTER (WHERE f.is_stockout) > 0
ORDER BY rank
LIMIT 20;
