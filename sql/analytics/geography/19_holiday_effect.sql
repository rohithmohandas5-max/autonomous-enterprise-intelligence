-- id: geo_holiday_effect
-- title: Order volume on local public holidays versus normal days
-- category: geography
-- question: How much do national public holidays (real holiday calendar) depress or lift orders per country?
-- techniques: CTE, calendar scaffold via CROSS JOIN, conditional aggregation
WITH daily AS (
    SELECT country_code, order_date, COUNT(*) AS orders, BOOL_OR(is_local_holiday) AS is_holiday
    FROM analytics.fact_orders WHERE is_revenue_order GROUP BY 1, 2
)
SELECT g.country_name,
       COUNT(*) FILTER (WHERE d.is_holiday) AS holiday_days,
       ROUND(AVG(d.orders) FILTER (WHERE d.is_holiday), 2) AS avg_orders_holiday,
       ROUND(AVG(d.orders) FILTER (WHERE NOT d.is_holiday), 2) AS avg_orders_normal,
       ROUND(AVG(d.orders) FILTER (WHERE d.is_holiday) / NULLIF(AVG(d.orders) FILTER (WHERE NOT d.is_holiday), 0) - 1, 4) AS holiday_effect
FROM daily d JOIN analytics.dim_geography g USING (country_code)
GROUP BY g.country_name
HAVING COUNT(*) FILTER (WHERE d.is_holiday) >= 5
ORDER BY holiday_effect;
