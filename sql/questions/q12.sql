-- Q12: Top spending restaurants on Boost
SELECT
    k.restaurant_id,
    r.name,
    r.city,
    r.cuisine,
    COUNT(*) AS clicks,
    ROUND(SUM(k.cost_inr), 2) AS total_spend_inr
FROM stg.ad_clicks k
JOIN mart.dim_restaurant r ON k.restaurant_id = r.restaurant_id
GROUP BY 1, 2, 3, 4
ORDER BY total_spend_inr DESC
LIMIT 5;
