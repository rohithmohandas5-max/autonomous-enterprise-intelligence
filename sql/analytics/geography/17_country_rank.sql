-- id: geo_country_rank
-- title: Country ranking within region (trailing 12 months)
-- category: geography
-- question: Which countries carry each region and how concentrated is regional revenue?
-- techniques: RANK and SUM windows partitioned by region, dimension join
WITH as_of AS (SELECT MAX(order_date) AS d FROM analytics.fact_orders),
c AS (
    SELECT o.country_code, o.region, SUM(o.net_sales) AS net_sales, COUNT(*) AS orders
    FROM analytics.fact_orders o, as_of a
    WHERE o.is_revenue_order AND o.order_date > a.d - 365
    GROUP BY 1, 2
)
SELECT c.region, g.country_name, ROUND(c.net_sales, 2) AS net_sales, c.orders,
       RANK() OVER (PARTITION BY c.region ORDER BY c.net_sales DESC) AS rank_in_region,
       ROUND(c.net_sales / SUM(c.net_sales) OVER (PARTITION BY c.region), 4) AS share_of_region,
       ROUND(c.net_sales / SUM(c.net_sales) OVER (), 4) AS share_of_company
FROM c JOIN analytics.dim_geography g USING (country_code)
ORDER BY c.region, rank_in_region;
