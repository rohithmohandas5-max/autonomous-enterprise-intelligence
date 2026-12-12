-- id: prof_profit_after_returns
-- title: Category gross profit before and after refunds
-- category: profitability
-- question: Which categories lose the most profit to returns?
-- techniques: aggregation, derived measures, ranking
SELECT category,
       ROUND(SUM(net_sales), 2) AS net_sales,
       ROUND(SUM(gross_profit), 2) AS gross_profit,
       ROUND(SUM(refund_amount), 2) AS refunds,
       ROUND(SUM(gross_profit) - SUM(refund_amount), 2) AS profit_after_refunds,
       ROUND(SUM(refund_amount) / NULLIF(SUM(gross_profit), 0), 4) AS refunds_as_share_of_profit,
       RANK() OVER (ORDER BY SUM(refund_amount) / NULLIF(SUM(gross_profit), 0) DESC) AS return_pain_rank
FROM analytics.fact_sales
WHERE is_revenue_order
GROUP BY category
ORDER BY return_pain_rank;
