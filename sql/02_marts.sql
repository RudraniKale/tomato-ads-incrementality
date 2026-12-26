CREATE SCHEMA IF NOT EXISTS mart;

CREATE OR REPLACE TABLE mart.dim_city AS
SELECT
    city,
    CASE
        WHEN city IN ('Bengaluru', 'Hyderabad', 'Pune', 'Chennai') THEN 'early'
        ELSE 'late'
    END AS rollout_cohort,
    CASE
        WHEN city IN ('Bengaluru', 'Hyderabad', 'Pune', 'Chennai') THEN DATE '2026-06-01'
        ELSE DATE '2026-07-27'
    END AS boost_launch_date
FROM (SELECT DISTINCT city FROM stg.restaurants);

CREATE OR REPLACE TABLE mart.dim_date AS
SELECT
    d::DATE AS date,
    CAST(FLOOR(CAST(DATEDIFF('day', DATE '2026-04-06', d::DATE) AS DOUBLE) / 7.0) + 1 AS INT) AS week_num,
    EXTRACT(isodow FROM d::DATE)             AS day_of_week,
    STRFTIME(d::DATE, '%a')                  AS day_name,
    (EXTRACT(isodow FROM d::DATE) IN (6, 7)) AS is_weekend,
    (d::DATE >= DATE '2026-06-01')           AS is_post_early_launch,
    (d::DATE >= DATE '2026-07-27')           AS is_post_late_launch
FROM generate_series(DATE '2026-04-06', DATE '2026-10-04', INTERVAL 1 DAY) t(d);

CREATE OR REPLACE TABLE mart.dim_calendar AS
SELECT
    c.date,
    d.week_num,
    c.city,
    dc.rollout_cohort,
    dc.boost_launch_date,
    (c.date >= dc.boost_launch_date) AS is_city_post_launch,
    c.rain_mm,
    (c.rain_mm > 20.0) AS is_heavy_rain,
    c.is_festival,
    c.festival_name
FROM stg.calendar c
JOIN mart.dim_date d  ON c.date = d.date
JOIN mart.dim_city dc ON c.city = dc.city;

CREATE OR REPLACE TABLE mart.dim_restaurant AS
SELECT
    r.restaurant_id,
    r.name,
    r.city,
    dc.rollout_cohort,
    r.cuisine,
    r.rating,
    r.avg_item_price,
    r.onboarded_at,
    (c.campaign_id IS NOT NULL) AS ever_ran_boost,
    c.campaign_id,
    c.start_date AS campaign_start_date,
    c.end_date   AS campaign_end_date,
    c.objective  AS campaign_objective
FROM stg.restaurants r
JOIN mart.dim_city dc     ON r.city = dc.city
LEFT JOIN stg.campaigns c ON r.restaurant_id = c.restaurant_id;

CREATE OR REPLACE TABLE mart.dim_campaign AS
SELECT
    c.campaign_id,
    c.restaurant_id,
    c.city,
    r.cuisine,
    dc.rollout_cohort,
    c.start_date,
    c.end_date,
    DATEDIFF('day', c.start_date, c.end_date) + 1 AS duration_days,
    c.cpc_bid_inr,
    c.daily_budget_inr,
    c.objective
FROM stg.campaigns c
JOIN stg.restaurants r ON c.restaurant_id = r.restaurant_id
JOIN mart.dim_city dc  ON c.city = dc.city;

-- Single-pass last-click attribution up to 72h; any latest click within 24h is also the 24h winner
CREATE OR REPLACE TABLE mart.fct_orders AS
WITH matched AS (
    SELECT
        o.order_id,
        k.click_id,
        k.campaign_id,
        CAST(DATEDIFF('minute', k.click_ts, o.order_ts) AS INT) AS mins_click_to_order,
        ROW_NUMBER() OVER (
            PARTITION BY o.order_id
            ORDER BY k.click_ts DESC, k.click_id DESC
        ) AS rn
    FROM stg.orders o
    JOIN stg.ad_clicks k
      ON o.customer_id = k.customer_id
     AND o.restaurant_id = k.restaurant_id
     AND o.customer_id IS NOT NULL
     AND k.click_ts <= o.order_ts
     AND o.order_ts <= k.click_ts + INTERVAL 72 HOUR
)
SELECT
    o.order_id,
    o.order_date,
    d.week_num,
    o.order_ts,
    o.city,
    o.restaurant_id,
    o.customer_id,
    o.platform,
    o.app_version,
    o.payment_method,
    o.items_value_inr,
    o.delivery_fee_inr,
    o.discount_inr,
    o.net_items_value_inr,
    o.status,
    (o.status = 'delivered') AS is_delivered,
    (m.click_id IS NOT NULL AND m.mins_click_to_order <= 1440) AS is_attributed_24h,
    CASE WHEN m.mins_click_to_order <= 1440 THEN m.click_id END    AS attr_click_id,
    CASE WHEN m.mins_click_to_order <= 1440 THEN m.campaign_id END AS attr_campaign_id,
    (m.click_id IS NOT NULL) AS is_attributed_72h,
    m.click_id               AS attr_click_id_72h,
    m.campaign_id            AS attr_campaign_id_72h,
    m.mins_click_to_order
FROM stg.orders o
JOIN mart.dim_date d ON o.order_date = d.date
LEFT JOIN matched m  ON o.order_id = m.order_id AND m.rn = 1;

-- Campaign x Day rollup (zero fan-out: clicks and attributed orders aggregated separately)
CREATE OR REPLACE TABLE mart.fct_campaign_daily AS
WITH clk_agg AS (
    SELECT
        campaign_id,
        click_date AS date,
        COUNT(*) AS clicks,
        SUM(cost_inr) AS ad_spend_inr
    FROM stg.ad_clicks
    GROUP BY 1, 2
),
ord_agg_24h AS (
    SELECT
        attr_campaign_id AS campaign_id,
        order_date AS date,
        COUNT(*) FILTER (WHERE is_delivered) AS attr_delivered_orders,
        SUM(items_value_inr) FILTER (WHERE is_delivered) AS attr_delivered_gmv_inr
    FROM mart.fct_orders
    WHERE is_attributed_24h
    GROUP BY 1, 2
),
ord_agg_72h AS (
    SELECT
        attr_campaign_id_72h AS campaign_id,
        order_date AS date,
        COUNT(*) FILTER (WHERE is_delivered) AS attr_delivered_orders_72h,
        SUM(items_value_inr) FILTER (WHERE is_delivered) AS attr_delivered_gmv_inr_72h
    FROM mart.fct_orders
    WHERE is_attributed_72h
    GROUP BY 1, 2
)
SELECT
    i.campaign_id,
    c.restaurant_id,
    c.city,
    c.cuisine,
    c.rollout_cohort,
    c.objective,
    i.date,
    d.week_num,
    i.impressions,
    i.viewable_impressions,
    i.is_within_campaign_dates,
    COALESCE(k.clicks, 0)                      AS clicks,
    COALESCE(k.ad_spend_inr, 0.0)              AS ad_spend_inr,
    COALESCE(o24.attr_delivered_orders, 0)     AS attr_delivered_orders,
    COALESCE(o24.attr_delivered_gmv_inr, 0.0)  AS attr_delivered_gmv_inr,
    COALESCE(o72.attr_delivered_orders_72h, 0) AS attr_delivered_orders_72h,
    COALESCE(o72.attr_delivered_gmv_inr_72h, 0.0) AS attr_delivered_gmv_inr_72h
FROM stg.ad_impressions i
JOIN mart.dim_campaign c ON i.campaign_id = c.campaign_id
JOIN mart.dim_date d     ON i.date = d.date
LEFT JOIN clk_agg k      ON i.campaign_id = k.campaign_id AND i.date = k.date
LEFT JOIN ord_agg_24h o24 ON i.campaign_id = o24.campaign_id AND i.date = o24.date
LEFT JOIN ord_agg_72h o72 ON i.campaign_id = o72.campaign_id AND i.date = o72.date;

-- City x Day panel (for DiD, Week-21 decomposition, dashboards & fast API queries)
CREATE OR REPLACE TABLE mart.fct_city_daily AS
WITH sess_agg AS (
    SELECT city, date, SUM(sessions) AS sessions
    FROM stg.sessions
    GROUP BY 1, 2
),
ord_agg AS (
    SELECT
        city,
        order_date AS date,
        COUNT(*)                                          AS total_order_attempts,
        COUNT(*) FILTER (WHERE status = 'delivered')      AS delivered_orders,
        COUNT(*) FILTER (WHERE status = 'cancelled')      AS cancelled_orders,
        COUNT(*) FILTER (WHERE status = 'payment_failed') AS payment_failed_orders,
        SUM(items_value_inr) FILTER (WHERE status = 'delivered') AS delivered_gmv_inr,
        SUM(items_value_inr) FILTER (WHERE status = 'delivered' AND is_attributed_24h) AS attr_gmv_inr,
        SUM(items_value_inr) FILTER (WHERE status = 'delivered' AND is_attributed_72h) AS attr_gmv_72h_inr
    FROM mart.fct_orders
    GROUP BY 1, 2
),
ad_agg AS (
    SELECT
        city,
        date,
        SUM(impressions)          AS impressions,
        SUM(viewable_impressions) AS viewable_impressions,
        SUM(clicks)               AS clicks,
        SUM(ad_spend_inr)         AS ad_spend_inr
    FROM mart.fct_campaign_daily
    GROUP BY 1, 2
)
SELECT
    cal.date,
    cal.week_num,
    cal.city,
    cal.rollout_cohort,
    cal.is_city_post_launch,
    cal.rain_mm,
    cal.is_festival,
    cal.festival_name,
    COALESCE(s.sessions, 0)              AS sessions,
    COALESCE(o.total_order_attempts, 0)  AS total_order_attempts,
    COALESCE(o.delivered_orders, 0)      AS delivered_orders,
    COALESCE(o.cancelled_orders, 0)      AS cancelled_orders,
    COALESCE(o.payment_failed_orders, 0) AS payment_failed_orders,
    COALESCE(o.delivered_gmv_inr, 0.0)   AS delivered_gmv_inr,
    COALESCE(o.attr_gmv_inr, 0.0)        AS attr_gmv_inr,
    COALESCE(o.attr_gmv_72h_inr, 0.0)    AS attr_gmv_72h_inr,
    COALESCE(a.impressions, 0)           AS impressions,
    COALESCE(a.viewable_impressions, 0)  AS viewable_impressions,
    COALESCE(a.clicks, 0)                AS clicks,
    COALESCE(a.ad_spend_inr, 0.0)        AS ad_spend_inr
FROM mart.dim_calendar cal
LEFT JOIN sess_agg s ON cal.city = s.city AND cal.date = s.date
LEFT JOIN ord_agg o  ON cal.city = o.city AND cal.date = o.date
LEFT JOIN ad_agg a   ON cal.city = a.city AND cal.date = a.date;
