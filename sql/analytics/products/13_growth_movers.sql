-- id: prod_growth_movers
-- title: Biggest product gainers and decliners (last 12 months vs prior 12)
-- category: products
-- question: Which products are gaining or losing the most revenue year over year?
-- techniques: conditional aggregation, ranking in both directions, UNION ALL
WITH as_of AS (SELECT MAX(order_date) AS d FROM analytics.fact_sales),
p AS (
    SELECT s.product_id,
           SUM(s.net_sales) FILTER (WHERE s.order_date > a.d - 365) AS last_12m,
           SUM(s.net_sales) FILTER (WHERE s.order_date <= a.d - 365 AND s.order_date > a.d - 730) AS prior_12m
    FROM analytics.fact_sales s, as_of a
    WHERE s.is_revenue_order
    GROUP BY 1
),
d AS (
    SELECT p.*, COALESCE(last_12m, 0) - COALESCE(prior_12m, 0) AS change,
           RANK() OVER (ORDER BY COALESCE(last_12m, 0) - COALESCE(prior_12m, 0) DESC) AS up_rank,
           RANK() OVER (ORDER BY COALESCE(last_12m, 0) - COALESCE(prior_12m, 0)) AS down_rank
    FROM p
)
SELECT 'gainer' AS direction, dp.product_name, dp.category, ROUND(d.prior_12m, 2) AS prior_12m,
       ROUND(d.last_12m, 2) AS last_12m, ROUND(d.change, 2) AS change
FROM d JOIN analytics.dim_product dp USING (product_id) WHERE d.up_rank <= 5
UNION ALL
SELECT 'decliner', dp.product_name, dp.category, ROUND(d.prior_12m, 2), ROUND(d.last_12m, 2), ROUND(d.change, 2)
FROM d JOIN analytics.dim_product dp USING (product_id) WHERE d.down_rank <= 5
ORDER BY direction, change DESC;
