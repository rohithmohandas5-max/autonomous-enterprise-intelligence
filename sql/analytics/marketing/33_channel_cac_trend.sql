-- id: mkt_channel_cac_trend
-- title: Quarterly customer acquisition cost by paid channel
-- category: marketing
-- question: Is it getting more expensive to acquire customers in any paid channel?
-- techniques: aggregation of a monthly mart to quarters, LAG for change
WITH q AS (
    SELECT date_trunc('quarter', month_start)::date AS quarter_start, marketing_channel,
           SUM(spend) AS spend, SUM(new_customers) AS new_customers
    FROM analytics.mart_marketing_channel_monthly
    WHERE is_paid
    GROUP BY 1, 2
)
SELECT quarter_start, marketing_channel, ROUND(spend, 2) AS spend, new_customers,
       ROUND(spend / NULLIF(new_customers, 0), 2) AS cac,
       ROUND((spend / NULLIF(new_customers, 0))
             / NULLIF(LAG(spend / NULLIF(new_customers, 0)) OVER (PARTITION BY marketing_channel ORDER BY quarter_start), 0) - 1, 4) AS cac_change_qoq
FROM q
ORDER BY marketing_channel, quarter_start;
