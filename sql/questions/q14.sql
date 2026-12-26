-- Q14: All-India GMV change in Week 21 vs Week 20
WITH wk AS (
    SELECT
        week_num,
        SUM(delivered_gmv_inr) AS gmv_inr,
        SUM(delivered_orders) AS delivered_orders
    FROM mart.fct_city_daily
    WHERE week_num IN (20, 21)
    GROUP BY week_num
)
SELECT
    MAX(gmv_inr) FILTER (WHERE week_num = 20) AS w20_gmv_inr,
    MAX(gmv_inr) FILTER (WHERE week_num = 21) AS w21_gmv_inr,
    ROUND(MAX(gmv_inr) FILTER (WHERE week_num = 21) - MAX(gmv_inr) FILTER (WHERE week_num = 20), 2) AS change_inr,
    ROUND((MAX(gmv_inr) FILTER (WHERE week_num = 21) - MAX(gmv_inr) FILTER (WHERE week_num = 20))
          / NULLIF(MAX(gmv_inr) FILTER (WHERE week_num = 20), 0), 6) AS change_pct
FROM wk;
