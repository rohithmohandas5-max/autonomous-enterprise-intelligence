-- id: mkt_funnel_by_channel
-- title: Paid media funnel: impressions to clicks to customers
-- category: marketing
-- question: Where does each paid channel lose people in the acquisition funnel?
-- techniques: aggregation, chained ratios
SELECT marketing_channel,
       SUM(impressions) AS impressions,
       SUM(clicks) AS clicks,
       SUM(new_customers) AS customers,
       ROUND(SUM(clicks)::numeric / NULLIF(SUM(impressions), 0), 5) AS click_through_rate,
       ROUND(SUM(new_customers)::numeric / NULLIF(SUM(clicks), 0), 5) AS click_to_customer_rate,
       ROUND(SUM(spend) / NULLIF(SUM(clicks), 0), 3) AS cost_per_click
FROM analytics.mart_marketing_channel_monthly
WHERE is_paid
GROUP BY marketing_channel
ORDER BY click_to_customer_rate DESC;
