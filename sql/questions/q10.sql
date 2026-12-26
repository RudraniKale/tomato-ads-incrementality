-- Q10: Lowest GMV week in Kolkata and WoW / baseline drop
WITH kol AS (
    SELECT
        week_num,
        MIN(date) AS week_start,
        MAX(date) AS week_end,
        SUM(delivered_orders) AS delivered_orders,
        ROUND(SUM(delivered_gmv_inr), 2) AS gmv_inr
    FROM mart.fct_city_daily
    WHERE city = 'Kolkata'
    GROUP BY week_num
),
with_lag AS (
    SELECT
        *,
        LAG(gmv_inr) OVER (ORDER BY week_num) AS prev_week_gmv_inr,
        (SELECT AVG(gmv_inr) FROM kol WHERE week_num BETWEEN 17 AND 20) AS avg_w17_w20_gmv_inr
    FROM kol
)
SELECT
    week_num,
    week_start,
    week_end,
    delivered_orders,
    gmv_inr,
    prev_week_gmv_inr,
    ROUND(gmv_inr - prev_week_gmv_inr, 2) AS wow_change_inr,
    ROUND((gmv_inr - prev_week_gmv_inr) / NULLIF(prev_week_gmv_inr, 0), 4) AS wow_change_pct,
    ROUND(gmv_inr - avg_w17_w20_gmv_inr, 2) AS vs_w17_w20_avg_inr,
    ROUND((gmv_inr - avg_w17_w20_gmv_inr) / NULLIF(avg_w17_w20_gmv_inr, 0), 4) AS vs_w17_w20_avg_pct
FROM with_lag
ORDER BY gmv_inr ASC
LIMIT 5;
