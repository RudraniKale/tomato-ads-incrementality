-- Q02: Distinct restaurants that ran Boost at least once
SELECT
    (SELECT COUNT(DISTINCT restaurant_id) FROM mart.dim_campaign) AS restaurants_in_campaigns,
    (SELECT COUNT(DISTINCT restaurant_id) FROM stg.ad_clicks) AS restaurants_with_clicks;
