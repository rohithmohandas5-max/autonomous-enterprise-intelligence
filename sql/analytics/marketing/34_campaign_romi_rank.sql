-- id: mkt_campaign_romi_rank
-- title: Seasonal campaign ranking by 90-day return on marketing investment
-- category: marketing
-- question: Which seasonal campaigns paid back within 90 days of acquiring customers?
-- techniques: filtering a scorecard mart, DENSE_RANK, NTILE
SELECT campaign_name, marketing_channel, target_region, ROUND(actual_spend, 2) AS spend,
       customers_acquired, cac, ROUND(first_90d_net_revenue, 2) AS first_90d_revenue, first_90d_romi,
       DENSE_RANK() OVER (ORDER BY first_90d_romi DESC NULLS LAST) AS romi_rank,
       NTILE(4) OVER (ORDER BY first_90d_romi DESC NULLS LAST) AS romi_quartile
FROM analytics.mart_campaign_performance
WHERE campaign_type = 'Seasonal burst' AND actual_spend > 0
ORDER BY romi_rank;
