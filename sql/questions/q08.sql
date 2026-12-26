-- Q08: Click-to-order conversion rate by cuisine
WITH clk AS (
    SELECT r.cuisine, COUNT(*) AS clicks
    FROM stg.ad_clicks k
    JOIN mart.dim_restaurant r ON k.restaurant_id = r.restaurant_id
    GROUP BY r.cuisine
),
ord AS (
    SELECT
        r.cuisine,
        COUNT(DISTINCT f.attr_click_id) FILTER (WHERE f.is_delivered) AS conv_clicks_24h,
        COUNT(*) FILTER (WHERE f.is_delivered AND f.is_attributed_24h) AS attr_orders_24h,
        COUNT(DISTINCT f.attr_click_id_72h) FILTER (WHERE f.is_delivered) AS conv_clicks_72h
    FROM mart.fct_orders f
    JOIN mart.dim_restaurant r ON f.restaurant_id = r.restaurant_id
    GROUP BY r.cuisine
)
SELECT
    c.cuisine,
    c.clicks,
    o.conv_clicks_24h,
    o.attr_orders_24h,
    ROUND(o.conv_clicks_24h * 1.0 / NULLIF(c.clicks, 0), 6) AS cvr_24h_click_level,
    ROUND(o.attr_orders_24h * 1.0 / NULLIF(c.clicks, 0), 6) AS orders_per_click_24h,
    ROUND(o.conv_clicks_72h * 1.0 / NULLIF(c.clicks, 0), 6) AS cvr_72h_click_level
FROM clk c
JOIN ord o ON c.cuisine = o.cuisine
ORDER BY cvr_24h_click_level DESC;
