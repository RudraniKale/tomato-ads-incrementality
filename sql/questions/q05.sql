-- Q05: Total ad spend (INR)
SELECT
    ROUND(SUM(cost_inr), 2) AS total_ad_spend_inr,
    COUNT(*) AS total_clicks,
    ROUND(SUM(cost_inr) / NULLIF(COUNT(*), 0), 2) AS avg_cpc_inr
FROM stg.ad_clicks;
