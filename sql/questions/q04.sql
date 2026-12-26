-- Q04: Share of Boost clicks leading to an order
WITH tot AS (SELECT COUNT(*) AS total_clicks FROM stg.ad_clicks)
SELECT
    COUNT(DISTINCT f.attr_click_id) FILTER (WHERE f.is_delivered) AS conv_clicks_24h_delivered,
    ROUND(COUNT(DISTINCT f.attr_click_id) FILTER (WHERE f.is_delivered) * 1.0 / t.total_clicks, 6) AS cvr_24h_delivered,
    ROUND(COUNT(DISTINCT f.attr_click_id) * 1.0 / t.total_clicks, 6) AS cvr_24h_all_status,
    ROUND(COUNT(DISTINCT f.attr_click_id_72h) FILTER (WHERE f.is_delivered) * 1.0 / t.total_clicks, 6) AS cvr_72h_delivered,
    ROUND(COUNT(DISTINCT f.attr_click_id_72h) * 1.0 / t.total_clicks, 6) AS cvr_72h_all_status
FROM mart.fct_orders f
CROSS JOIN tot t
GROUP BY t.total_clicks;
