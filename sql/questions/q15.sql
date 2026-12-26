-- Q15: Distinct customers who clicked an ad and then ordered from that restaurant
WITH first_click AS (
    SELECT customer_id, restaurant_id, MIN(click_ts) AS first_click_ts
    FROM stg.ad_clicks
    WHERE customer_id IS NOT NULL
    GROUP BY 1, 2
),
anytime AS (
    SELECT
        COUNT(DISTINCT f.customer_id) FILTER (WHERE f.is_delivered) AS cust_anytime_delivered,
        COUNT(DISTINCT f.customer_id) AS cust_anytime_all_status
    FROM mart.fct_orders f
    JOIN first_click fc
      ON f.customer_id = fc.customer_id
     AND f.restaurant_id = fc.restaurant_id
     AND f.order_ts >= fc.first_click_ts
)
SELECT
    COUNT(DISTINCT f.customer_id) FILTER (WHERE f.is_delivered AND f.is_attributed_24h) AS cust_24h_delivered,
    COUNT(DISTINCT f.customer_id) FILTER (WHERE f.is_delivered AND f.is_attributed_72h) AS cust_72h_delivered,
    a.cust_anytime_delivered,
    a.cust_anytime_all_status
FROM mart.fct_orders f
CROSS JOIN anytime a
GROUP BY a.cust_anytime_delivered, a.cust_anytime_all_status;
