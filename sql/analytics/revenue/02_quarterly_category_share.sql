-- id: rev_quarterly_category_share
-- title: Quarterly net sales by category and share of quarter
-- category: revenue
-- question: Which categories drive each quarter's revenue, and how is the mix shifting?
-- techniques: CTE, window aggregate (SUM OVER PARTITION)
WITH q AS (
    SELECT date_trunc('quarter', order_date)::date AS quarter_start, category, SUM(net_sales) AS net_sales
    FROM analytics.fact_sales
    WHERE is_revenue_order
    GROUP BY 1, 2
)
SELECT quarter_start, category, ROUND(net_sales, 2) AS net_sales,
       ROUND(net_sales / SUM(net_sales) OVER (PARTITION BY quarter_start), 4) AS share_of_quarter,
       RANK() OVER (PARTITION BY quarter_start ORDER BY net_sales DESC) AS rank_in_quarter
FROM q
ORDER BY quarter_start, rank_in_quarter;
