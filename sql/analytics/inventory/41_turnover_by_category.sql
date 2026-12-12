-- id: inv_turnover_by_category
-- title: Inventory turnover and cover by category
-- category: inventory
-- question: Which categories tie up capital in slow-moving stock?
-- techniques: aggregation over an inventory mart, weighted ratios
SELECT category,
       COUNT(*) AS products,
       ROUND(SUM(on_hand_value), 2) AS on_hand_value,
       ROUND(AVG(inventory_turnover_52w), 2) AS avg_turnover_52w,
       ROUND(SUM(on_hand_units) / NULLIF(SUM(avg_weekly_demand_8w), 0), 1) AS weeks_of_cover,
       COUNT(*) FILTER (WHERE stock_status = 'Overstock') AS overstocked_products
FROM analytics.mart_inventory_health
GROUP BY category
ORDER BY avg_turnover_52w;
