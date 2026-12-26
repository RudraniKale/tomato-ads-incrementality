-- Q07: City CTR ranking
SELECT
    city,
    SUM(clicks) AS clicks,
    SUM(impressions) AS impressions,
    ROUND(SUM(clicks) * 1.0 / NULLIF(SUM(impressions), 0), 6) AS ctr_served,
    ROUND(SUM(clicks) * 1.0 / NULLIF(SUM(viewable_impressions), 0), 6) AS ctr_viewable
FROM mart.fct_campaign_daily
GROUP BY city
ORDER BY ctr_served DESC;
