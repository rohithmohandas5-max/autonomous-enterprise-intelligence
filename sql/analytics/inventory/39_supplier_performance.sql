-- id: inv_supplier_performance
-- title: Supplier stock-out rate by quarter
-- category: inventory
-- question: Is any supplier's reliability deteriorating?
-- techniques: multi-join aggregation, LAG for quarter-over-quarter change
WITH q AS (
    SELECT p.supplier_id, s.supplier_name, date_trunc('quarter', f.snapshot_date)::date AS quarter_start,
           AVG(CASE WHEN f.is_stockout THEN 1.0 ELSE 0.0 END) AS stockout_rate,
           SUM(f.units_backordered) AS units_backordered
    FROM analytics.fact_inventory_snapshots f
    JOIN analytics.dim_product p USING (product_id)
    JOIN analytics.dim_supplier s ON s.supplier_id = p.supplier_id
    GROUP BY 1, 2, 3
)
SELECT supplier_name, quarter_start, ROUND(stockout_rate, 4) AS stockout_rate, units_backordered,
       ROUND(stockout_rate - LAG(stockout_rate) OVER (PARTITION BY supplier_id ORDER BY quarter_start), 4) AS change_pts
FROM q
ORDER BY supplier_name, quarter_start;
