-- Returns ONLY failing checks (expected result: 0 rows)
WITH checks AS (
    SELECT 'unique_dim_city' AS test_name, COUNT(*) AS failures
    FROM (SELECT city FROM mart.dim_city GROUP BY 1 HAVING COUNT(*) > 1)
    UNION ALL
    SELECT 'exact_9_cities',
           CASE WHEN (SELECT COUNT(*) FROM mart.dim_city) != 9 THEN 1 ELSE 0 END
    UNION ALL
    SELECT 'unique_dim_restaurant', COUNT(*)
    FROM (SELECT restaurant_id FROM mart.dim_restaurant GROUP BY 1 HAVING COUNT(*) > 1)
    UNION ALL
    SELECT 'unique_dim_campaign', COUNT(*)
    FROM (SELECT campaign_id FROM mart.dim_campaign GROUP BY 1 HAVING COUNT(*) > 1)
    UNION ALL
    SELECT 'exact_411_campaigns',
           CASE WHEN (SELECT COUNT(*) FROM mart.dim_campaign) != 411 THEN 1 ELSE 0 END
    UNION ALL
    SELECT 'unique_fct_orders', COUNT(*)
    FROM (SELECT order_id FROM mart.fct_orders GROUP BY 1 HAVING COUNT(*) > 1)
    UNION ALL
    SELECT 'no_fanout_orders_vs_stg',
           CASE WHEN (SELECT COUNT(*) FROM mart.fct_orders) != (SELECT COUNT(*) FROM stg.orders) THEN 1 ELSE 0 END
    UNION ALL
    SELECT 'unique_fct_campaign_daily', COUNT(*)
    FROM (SELECT campaign_id, date FROM mart.fct_campaign_daily GROUP BY 1, 2 HAVING COUNT(*) > 1)
    UNION ALL
    SELECT 'unique_fct_city_daily', COUNT(*)
    FROM (SELECT city, date FROM mart.fct_city_daily GROUP BY 1, 2 HAVING COUNT(*) > 1)
    UNION ALL
    SELECT 'no_fanout_city_daily_1638',
           CASE WHEN (SELECT COUNT(*) FROM mart.fct_city_daily) != 1638 THEN 1 ELSE 0 END
    UNION ALL
    SELECT 'not_null_order_keys', COUNT(*)
    FROM mart.fct_orders
    WHERE order_id IS NULL OR restaurant_id IS NULL OR city IS NULL OR order_date IS NULL OR items_value_inr IS NULL
    UNION ALL
    SELECT 'fk_orders_to_restaurant', COUNT(*)
    FROM mart.fct_orders o
    LEFT JOIN mart.dim_restaurant r ON o.restaurant_id = r.restaurant_id
    WHERE r.restaurant_id IS NULL
    UNION ALL
    SELECT 'fk_clicks_to_campaign', COUNT(*)
    FROM stg.ad_clicks k
    LEFT JOIN mart.dim_campaign c ON k.campaign_id = c.campaign_id
    WHERE c.campaign_id IS NULL
    UNION ALL
    SELECT 'domain_clicks_viewable_le_impressions', COUNT(*)
    FROM mart.fct_campaign_daily
    WHERE clicks > impressions OR viewable_impressions > impressions
    UNION ALL
    SELECT 'reconcile_clicks_spend_gmv',
           CASE WHEN
               ABS((SELECT COUNT(*) FROM stg.ad_clicks) - (SELECT SUM(clicks) FROM mart.fct_campaign_daily)) > 0
               OR ABS((SELECT SUM(cost_inr) FROM stg.ad_clicks) - (SELECT SUM(ad_spend_inr) FROM mart.fct_campaign_daily)) > 0.01
               OR ABS((SELECT SUM(items_value_inr) FROM mart.fct_orders WHERE is_delivered) - (SELECT SUM(delivered_gmv_inr) FROM mart.fct_city_daily)) > 0.01
           THEN 1 ELSE 0 END
)
SELECT test_name, failures
FROM checks
WHERE failures > 0;
