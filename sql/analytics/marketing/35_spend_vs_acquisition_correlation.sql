-- id: mkt_spend_acquisition_correlation
-- title: Weekly spend versus paid sign-ups: correlation by channel
-- category: marketing
-- question: How strongly does weekly spend move with customer acquisition in each paid channel?
-- techniques: CTEs, FULL OUTER JOIN, statistical aggregates (CORR, REGR_SLOPE)
WITH spend AS (
    SELECT date_trunc('week', spend_date)::date AS week, marketing_channel, SUM(spend_usd) AS spend
    FROM analytics.fact_marketing_spend GROUP BY 1, 2
),
acq AS (
    SELECT date_trunc('week', signup_date)::date AS week, acquisition_channel AS marketing_channel, COUNT(*) AS signups
    FROM analytics.dim_customer WHERE NOT is_legacy GROUP BY 1, 2
)
SELECT s.marketing_channel,
       COUNT(*) AS weeks,
       ROUND(CORR(s.spend, COALESCE(a.signups, 0))::numeric, 3) AS correlation,
       ROUND(REGR_SLOPE(COALESCE(a.signups, 0), s.spend)::numeric * 1000, 3) AS signups_per_1000_usd
FROM spend s
LEFT JOIN acq a USING (week, marketing_channel)
GROUP BY s.marketing_channel
ORDER BY correlation DESC;
