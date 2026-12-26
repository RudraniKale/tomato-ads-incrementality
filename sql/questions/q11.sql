-- Q11: Order status shares (delivered, cancelled, payment_failed)
SELECT
    status,
    COUNT(*) AS orders,
    ROUND(COUNT(*) * 1.0 / SUM(COUNT(*)) OVER (), 6) AS share
FROM mart.fct_orders
GROUP BY status
ORDER BY orders DESC;
