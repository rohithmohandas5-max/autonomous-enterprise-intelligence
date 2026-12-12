-- id: anom_return_rate_spikes
-- title: Product-months with statistically unusual return rates
-- category: anomaly
-- question: Which products suddenly started being returned much more often than their own history (possible quality issue)?
-- techniques: CTE, trailing window rate excluding the current month, binomial z-score ranking
WITH pm AS (
    SELECT product_id, date_trunc('month', order_date)::date AS month_start,
           SUM(quantity) AS units, SUM(returned_quantity) AS returned
    FROM analytics.fact_sales WHERE is_revenue_order GROUP BY 1, 2
),
w AS (
    SELECT pm.*, returned::numeric / NULLIF(units, 0) AS return_rate,
           SUM(returned) OVER t::numeric / NULLIF(SUM(units) OVER t, 0) AS trailing_rate
    FROM pm
    WINDOW t AS (PARTITION BY product_id ORDER BY month_start ROWS BETWEEN 12 PRECEDING AND 1 PRECEDING)
),
scored AS (
    -- z = (observed - expected) / sqrt(n p (1 - p)), with p floored at 1% to avoid division by ~0
    SELECT w.*, (returned - units * GREATEST(trailing_rate, 0.01))
                / SQRT(units * GREATEST(trailing_rate, 0.01) * (1 - GREATEST(trailing_rate, 0.01))) AS z_score
    FROM w WHERE trailing_rate IS NOT NULL AND units >= 10
)
SELECT p.product_name, p.category, s.month_start, s.units, s.returned,
       ROUND(s.return_rate, 4) AS return_rate, ROUND(s.trailing_rate, 4) AS trailing_12m_rate,
       ROUND(s.z_score, 2) AS z_score
FROM scored s JOIN analytics.dim_product p USING (product_id)
WHERE s.z_score > 4
ORDER BY s.z_score DESC
LIMIT 20;
