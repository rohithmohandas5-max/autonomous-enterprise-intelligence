-- id: prod_pareto
-- title: Product revenue Pareto (80/20) analysis
-- category: products
-- question: What share of products generates 80% of revenue?
-- techniques: running sum window, CASE classification
WITH p AS (
    SELECT product_id, SUM(net_sales) AS net_sales
    FROM analytics.fact_sales WHERE is_revenue_order GROUP BY 1
),
cum AS (
    SELECT product_id, net_sales,
           SUM(net_sales) OVER (ORDER BY net_sales DESC, product_id) / SUM(net_sales) OVER () AS cumulative_share,
           ROW_NUMBER() OVER (ORDER BY net_sales DESC, product_id) AS product_rank,
           COUNT(*) OVER () AS product_count
    FROM p
)
SELECT CASE WHEN cumulative_share <= 0.8 THEN 'A (top 80% of revenue)'
            WHEN cumulative_share <= 0.95 THEN 'B (next 15%)' ELSE 'C (last 5%)' END AS abc_class,
       COUNT(*) AS products,
       ROUND(COUNT(*)::numeric / MAX(product_count), 4) AS share_of_products,
       ROUND(SUM(net_sales), 2) AS net_sales
FROM cum
GROUP BY 1
ORDER BY 1;
