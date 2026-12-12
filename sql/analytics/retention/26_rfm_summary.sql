-- id: ret_rfm_summary
-- title: RFM segment summary
-- category: retention
-- question: How many customers sit in each RFM segment and what revenue do they represent?
-- techniques: aggregation over RFM mart, window share
SELECT rfm_segment,
       COUNT(*) AS customers,
       ROUND(AVG(recency_days), 1) AS avg_recency_days,
       ROUND(AVG(frequency), 2) AS avg_orders_12m,
       ROUND(SUM(monetary), 2) AS revenue_12m,
       ROUND(SUM(monetary) / SUM(SUM(monetary)) OVER (), 4) AS revenue_share
FROM analytics.mart_customer_rfm
GROUP BY rfm_segment
ORDER BY revenue_12m DESC;
