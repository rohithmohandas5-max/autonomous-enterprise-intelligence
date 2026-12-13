-- id: prod_cross_sell_pairs
-- title: Category pairs most often bought together
-- category: products
-- question: Which categories are purchased in the same basket (cross-sell and bundling opportunities)?
-- techniques: self-join restricted to multi-category baskets, DISTINCT pairs, lift calculation, C-collation keys for fast joins
WITH order_cats AS (
    SELECT DISTINCT order_id COLLATE "C" AS order_id, category COLLATE "C" AS category
    FROM analytics.fact_sales WHERE is_revenue_order
),
totals AS (SELECT COUNT(DISTINCT order_id)::numeric AS n FROM order_cats),
cat_freq AS (SELECT category, COUNT(*) AS orders FROM order_cats GROUP BY 1),
multi AS (SELECT order_id FROM order_cats GROUP BY order_id HAVING COUNT(*) > 1),
basket AS (SELECT o.order_id, o.category FROM order_cats o JOIN multi m USING (order_id)),
pairs AS (
    SELECT a.category AS category_a, b.category AS category_b, COUNT(*) AS orders_with_both
    FROM basket a JOIN basket b ON a.order_id = b.order_id AND a.category < b.category
    GROUP BY 1, 2
)
SELECT p.category_a, p.category_b, p.orders_with_both,
       ROUND(p.orders_with_both / t.n, 5) AS support,
       ROUND((p.orders_with_both / t.n) / ((fa.orders / t.n) * (fb.orders / t.n)), 3) AS lift
FROM pairs p
CROSS JOIN totals t
JOIN cat_freq fa ON fa.category = p.category_a
JOIN cat_freq fb ON fb.category = p.category_b
ORDER BY p.orders_with_both DESC
LIMIT 15;
