-- Q01: Total GMV over six months (Apr 6 – Oct 4, 2026)
SELECT
    ROUND(SUM(items_value_inr), 2) AS delivered_gmv_inr,
    ROUND(SUM(net_items_value_inr), 2) AS net_delivered_gmv_inr,
    ROUND(SUM(items_value_inr + delivery_fee_inr), 2) AS delivered_incl_delivery_inr,
    COUNT(*) AS delivered_orders
FROM mart.fct_orders
WHERE is_delivered;
