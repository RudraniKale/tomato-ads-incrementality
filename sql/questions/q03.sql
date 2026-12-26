-- Q03: Overall CTR of Boost (served vs viewable)
SELECT
    SUM(clicks) AS total_clicks,
    SUM(impressions) AS served_impressions,
    SUM(viewable_impressions) AS viewable_impressions,
    ROUND(SUM(clicks) * 1.0 / NULLIF(SUM(impressions), 0), 6) AS ctr_served,
    ROUND(SUM(clicks) * 1.0 / NULLIF(SUM(viewable_impressions), 0), 6) AS ctr_viewable
FROM mart.fct_campaign_daily;
