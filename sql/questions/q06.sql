-- Q06: Sales-style (naive) ROAS
SELECT
    ROUND(SUM(attr_delivered_gmv_inr), 2) AS attr_gmv_24h_inr,
    ROUND(SUM(ad_spend_inr), 2) AS total_ad_spend_inr,
    ROUND(SUM(attr_delivered_gmv_inr) / NULLIF(SUM(ad_spend_inr), 0), 4) AS naive_roas_24h,
    ROUND(SUM(attr_delivered_gmv_inr_72h) / NULLIF(SUM(ad_spend_inr), 0), 4) AS naive_roas_72h
FROM mart.fct_campaign_daily;
