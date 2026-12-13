-- id: prof_category_margin_trend
-- title: Gross margin by category and year
-- category: profitability
-- question: Is margin eroding in any category as costs rise?
-- techniques: CTE, conditional aggregation pivot by year relative to the latest year, ratio of sums
WITH latest AS (SELECT EXTRACT(year FROM MAX(order_date))::int AS y FROM analytics.fact_sales),
s AS (
    SELECT f.category, EXTRACT(year FROM f.order_date)::int - l.y AS rel_year, f.gross_profit, f.net_sales
    FROM analytics.fact_sales f CROSS JOIN latest l
    WHERE f.is_revenue_order
)
SELECT category,
       ROUND(SUM(gross_profit) FILTER (WHERE rel_year = -3) / NULLIF(SUM(net_sales) FILTER (WHERE rel_year = -3), 0), 4) AS margin_latest_minus_3,
       ROUND(SUM(gross_profit) FILTER (WHERE rel_year = -2) / NULLIF(SUM(net_sales) FILTER (WHERE rel_year = -2), 0), 4) AS margin_latest_minus_2,
       ROUND(SUM(gross_profit) FILTER (WHERE rel_year = -1) / NULLIF(SUM(net_sales) FILTER (WHERE rel_year = -1), 0), 4) AS margin_previous_year,
       ROUND(SUM(gross_profit) FILTER (WHERE rel_year = 0) / NULLIF(SUM(net_sales) FILTER (WHERE rel_year = 0), 0), 4) AS margin_latest_year
FROM s
GROUP BY category
ORDER BY margin_latest_year;
