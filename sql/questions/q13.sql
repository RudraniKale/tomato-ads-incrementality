-- Q13: Share of total ad spend from top 10% of advertisers
WITH spend_by_rest AS (
    SELECT
        restaurant_id,
        SUM(cost_inr) AS spend_inr,
        ROW_NUMBER() OVER (ORDER BY SUM(cost_inr) DESC) AS rk,
        COUNT(*) OVER () AS n_adv,
        SUM(SUM(cost_inr)) OVER () AS total_spend_inr
    FROM stg.ad_clicks
    GROUP BY restaurant_id
)
SELECT
    ROUND(SUM(spend_inr) FILTER (WHERE rk <= FLOOR(n_adv * 0.10)) / MAX(total_spend_inr), 6) AS share_top_41_floor,
    ROUND(SUM(spend_inr) FILTER (WHERE rk <= CEIL(n_adv * 0.10)) / MAX(total_spend_inr), 6) AS share_top_42_ceil,
    ROUND(SUM(spend_inr) FILTER (WHERE rk <= FLOOR(n_adv * 0.10)), 2) AS spend_top_41_inr,
    ROUND(SUM(spend_inr) FILTER (WHERE rk <= CEIL(n_adv * 0.10)), 2) AS spend_top_42_inr,
    ROUND(MAX(total_spend_inr), 2) AS total_spend_inr
FROM spend_by_rest;
