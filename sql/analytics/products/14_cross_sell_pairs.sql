-- id: prod_cross_sell_pairs
-- title: Category pairs most often bought together
-- category: products
-- question: Which categories are purchased in the same basket (cross-sell and bundling opportunities)?
-- techniques: self-join, DISTINCT pairs, lift calculation with subqueries
WITH order_cats AS (
    SELECT DISTINCT order_id, category FROM analytics.fact_sales WHERE is_revenue_order
),
totals AS (SELECT COUNT(DISTINCT order_id)::numeric AS n FROM order_cats),
cat_freq AS (SELECT category, COUNT(*) AS orders FROM order_cats GROUP BY 1)
SELECT a.category AS category_a, b.category AS category_b,
       COUNT(*) AS orders_with_both,
       ROUND(COUNT(*) / (SELECT n FROM totals), 5) AS support,
       ROUND((COUNT(*) / (SELECT n FROM totals))
             / ((fa.orders / (SELECT n FROM totals)) * (fb.orders / (SELECT n FROM totals))), 3) AS lift
FROM order_cats a
JOIN order_cats b ON a.order_id = b.order_id AND a.category < b.category
JOIN cat_freq fa ON fa.category = a.category
JOIN cat_freq fb ON fb.category = b.category
GROUP BY a.category, b.category, fa.orders, fb.orders
ORDER BY orders_with_both DESC
LIMIT 15;
