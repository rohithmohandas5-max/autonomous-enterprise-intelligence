-- id: geo_category_mix_by_region
-- title: Category revenue mix by region (pivot)
-- category: geography
-- question: Do regions have different category preferences that should shape assortment and marketing?
-- techniques: conditional aggregation pivot (FILTER), ratio to row total
SELECT region,
       ROUND(SUM(net_sales) FILTER (WHERE category = 'Electronics') / SUM(net_sales), 4) AS electronics,
       ROUND(SUM(net_sales) FILTER (WHERE category = 'Apparel') / SUM(net_sales), 4) AS apparel,
       ROUND(SUM(net_sales) FILTER (WHERE category = 'Home & Kitchen') / SUM(net_sales), 4) AS home_kitchen,
       ROUND(SUM(net_sales) FILTER (WHERE category = 'Sports & Outdoors') / SUM(net_sales), 4) AS sports_outdoors,
       ROUND(SUM(net_sales) FILTER (WHERE category = 'Beauty & Personal Care') / SUM(net_sales), 4) AS beauty,
       ROUND(SUM(net_sales) FILTER (WHERE category = 'Toys & Games') / SUM(net_sales), 4) AS toys_games,
       ROUND(SUM(net_sales) FILTER (WHERE category = 'Office Supplies') / SUM(net_sales), 4) AS office,
       ROUND(SUM(net_sales) FILTER (WHERE category = 'Books & Media') / SUM(net_sales), 4) AS books_media
FROM analytics.fact_sales
WHERE is_revenue_order
GROUP BY region
ORDER BY region;
