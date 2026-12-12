-- id: inv_low_cover_risk
-- title: Products at risk of stock-out (low weeks of cover)
-- category: inventory
-- question: Which products will run out first at current demand if nothing arrives?
-- techniques: filtering an inventory mart, CASE prioritisation
SELECT product_name, category, supplier_name, on_hand_units, units_on_order, avg_weekly_demand_8w, weeks_of_cover,
       stock_status,
       CASE WHEN weeks_of_cover < 1 THEN 'critical' WHEN weeks_of_cover < 2 THEN 'high' ELSE 'medium' END AS priority
FROM analytics.mart_inventory_health
WHERE weeks_of_cover < 3 OR stock_status IN ('Out of stock', 'Reorder needed')
ORDER BY weeks_of_cover NULLS FIRST;
