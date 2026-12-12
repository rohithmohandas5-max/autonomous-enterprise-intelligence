-- id: prod_top_by_category
-- title: Top 3 products per category (trailing 12 months)
-- category: products
-- question: Which products lead each category, and how much of the category do they represent?
-- techniques: CTE, RANK/ROW_NUMBER partitioned windows, window share
WITH as_of AS (SELECT MAX(order_date) AS d FROM analytics.fact_sales),
p AS (
    SELECT s.category, s.product_id, SUM(s.net_sales) AS net_sales, SUM(s.gross_profit) AS gross_profit
    FROM analytics.fact_sales s, as_of
    WHERE s.is_revenue_order AND s.order_date > as_of.d - 365
    GROUP BY 1, 2
),
ranked AS (
    SELECT p.*, ROW_NUMBER() OVER (PARTITION BY category ORDER BY net_sales DESC) AS rn,
           net_sales / SUM(net_sales) OVER (PARTITION BY category) AS share_of_category
    FROM p
)
SELECT r.category, r.rn AS rank, dp.product_name, ROUND(r.net_sales, 2) AS net_sales,
       ROUND(r.share_of_category, 4) AS share_of_category,
       ROUND(r.gross_profit / NULLIF(r.net_sales, 0), 4) AS gross_margin
FROM ranked r JOIN analytics.dim_product dp USING (product_id)
WHERE r.rn <= 3
ORDER BY r.category, r.rn;
