CREATE SCHEMA IF NOT EXISTS stg;

CREATE OR REPLACE TABLE stg.restaurants AS
SELECT
    TRIM(restaurant_id)            AS restaurant_id,
    TRIM(name)                     AS name,
    TRIM(city)                     AS city,
    TRIM(cuisine)                  AS cuisine,
    CAST(rating AS DOUBLE)         AS rating,
    CAST(avg_item_price AS DOUBLE) AS avg_item_price,
    CAST(onboarded_at AS DATE)     AS onboarded_at
FROM read_csv_auto('data/raw/restaurants.csv', header=true);

CREATE OR REPLACE TABLE stg.campaigns AS
SELECT
    TRIM(c.campaign_id)                AS campaign_id,
    TRIM(c.restaurant_id)              AS restaurant_id,
    r.city                             AS city,
    CAST(c.start_date AS DATE)         AS start_date,
    CAST(c.end_date AS DATE)           AS end_date,
    CAST(c.cpc_bid_inr AS DOUBLE)      AS cpc_bid_inr,
    CAST(c.daily_budget_inr AS DOUBLE) AS daily_budget_inr,
    LOWER(TRIM(c.objective))           AS objective
FROM read_csv_auto('data/raw/campaigns.csv', header=true) c
LEFT JOIN stg.restaurants r
  ON TRIM(c.restaurant_id) = r.restaurant_id;

CREATE OR REPLACE TABLE stg.calendar AS
SELECT
    CAST(date AS DATE)              AS date,
    TRIM(city)                      AS city,
    CAST(rain_mm AS DOUBLE)         AS rain_mm,
    CAST(is_festival AS BOOLEAN)    AS is_festival,
    NULLIF(TRIM(festival_name), '') AS festival_name
FROM read_csv_auto('data/raw/calendar.csv', header=true);

CREATE OR REPLACE TABLE stg.sessions AS
SELECT
    TRIM(city)               AS city,
    CAST(date AS DATE)       AS date,
    LOWER(TRIM(platform))    AS platform,
    TRIM(app_version)        AS app_version,
    CAST(sessions AS BIGINT) AS sessions
FROM read_csv_auto('data/raw/sessions.csv', header=true);

CREATE OR REPLACE TABLE stg.ad_impressions AS
SELECT
    TRIM(i.campaign_id)                    AS campaign_id,
    CAST(i.date AS DATE)                   AS date,
    CAST(i.impressions AS BIGINT)          AS impressions,
    CAST(i.viewable_impressions AS BIGINT) AS viewable_impressions,
    (CAST(i.date AS DATE) BETWEEN c.start_date AND c.end_date) AS is_within_campaign_dates
FROM read_csv_auto('data/raw/ad_impressions.csv', header=true) i
LEFT JOIN stg.campaigns c
  ON TRIM(i.campaign_id) = c.campaign_id;

CREATE OR REPLACE TABLE stg.ad_clicks AS
SELECT
    TRIM(k.click_id)                                  AS click_id,
    TRIM(k.restaurant_id)                             AS restaurant_id,
    NULLIF(TRIM(k.customer_id), '')                   AS customer_id,
    CAST(k.click_ts AS TIMESTAMP)                     AS click_ts,
    CAST(k.click_ts AS DATE)                          AS click_date,
    EXTRACT(hour FROM CAST(k.click_ts AS TIMESTAMP))  AS click_hour,
    TRIM(k.campaign_id)                               AS campaign_id,
    CAST(k.cost_inr AS DOUBLE)                        AS cost_inr,
    LOWER(TRIM(k.platform))                           AS platform,
    (CAST(k.click_ts AS DATE) BETWEEN c.start_date AND c.end_date) AS is_within_campaign_dates,
    (EXTRACT(hour FROM CAST(k.click_ts AS TIMESTAMP)) < 8)         AS is_off_hours_click
FROM read_csv_auto('data/raw/ad_clicks.csv', header=true) k
LEFT JOIN stg.campaigns c
  ON TRIM(k.campaign_id) = c.campaign_id;

-- Deduplicate orders: prioritize non-null customer_id and canonical city from restaurants
CREATE OR REPLACE TABLE stg.orders AS
WITH raw_orders AS (
    SELECT
        TRIM(o.order_id)                   AS order_id,
        TRIM(o.restaurant_id)              AS restaurant_id,
        NULLIF(TRIM(o.customer_id), '')    AS customer_id,
        TRIM(o.city)                       AS raw_city,
        r.city                             AS city,
        CAST(o.order_ts AS TIMESTAMP)      AS order_ts,
        CAST(o.order_ts AS DATE)           AS order_date,
        LOWER(TRIM(o.platform))            AS platform,
        TRIM(o.app_version)                AS app_version,
        TRIM(o.payment_method)             AS payment_method,
        CAST(o.items_value_inr AS DOUBLE)  AS items_value_inr,
        CAST(o.delivery_fee_inr AS DOUBLE) AS delivery_fee_inr,
        CAST(o.discount_inr AS DOUBLE)     AS discount_inr,
        LOWER(TRIM(o.status))              AS status
    FROM read_csv_auto('data/raw/orders.csv', header=true) o
    LEFT JOIN stg.restaurants r
      ON TRIM(o.restaurant_id) = r.restaurant_id
),
ranked AS (
    SELECT
        *,
        ROW_NUMBER() OVER (
            PARTITION BY order_id
            ORDER BY
                (customer_id IS NOT NULL) DESC,
                (raw_city = city) DESC,
                order_ts ASC
        ) AS rn
    FROM raw_orders
)
SELECT
    order_id,
    restaurant_id,
    customer_id,
    city,
    raw_city,
    order_ts,
    order_date,
    platform,
    app_version,
    payment_method,
    items_value_inr,
    delivery_fee_inr,
    discount_inr,
    (items_value_inr - discount_inr)                    AS net_items_value_inr,
    (items_value_inr + delivery_fee_inr - discount_inr) AS total_paid_inr,
    status
FROM ranked
WHERE rn = 1;
