-- Q09: Pre vs post-launch AOV at Boost vs non-Boost restaurants
SELECT
    cal.is_city_post_launch,
    r.ever_ran_boost,
    COUNT(*) AS delivered_orders,
    ROUND(AVG(f.items_value_inr), 2) AS avg_order_value_inr,
    ROUND(MEDIAN(f.items_value_inr), 2) AS median_order_value_inr
FROM mart.fct_orders f
JOIN mart.dim_restaurant r ON f.restaurant_id = r.restaurant_id
JOIN mart.dim_calendar cal ON f.city = cal.city AND f.order_date = cal.date
WHERE f.is_delivered
GROUP BY 1, 2
ORDER BY 1, 2;
