from pathlib import Path
import csv
import duckdb

ROOT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = ROOT_DIR / "data" / "tomato_ads.duckdb"
SQL_OUT_DIR = ROOT_DIR / "sql" / "questions"
DOCS_OUT = ROOT_DIR / "docs" / "answers_table.md"
CSV_OUT = ROOT_DIR / "analysis" / "answers_15.csv"

QUESTIONS = [
    (
        "Q01",
        "What was total GMV over the six months?",
        "Primary: delivered items_value_inr (excludes cancelled/payment_failed and delivery fees).",
        """-- Q01: Total GMV over six months (Apr 6 – Oct 4, 2026)
SELECT
    ROUND(SUM(items_value_inr), 2) AS delivered_gmv_inr,
    ROUND(SUM(net_items_value_inr), 2) AS net_delivered_gmv_inr,
    ROUND(SUM(items_value_inr + delivery_fee_inr), 2) AS delivered_incl_delivery_inr,
    COUNT(*) AS delivered_orders
FROM mart.fct_orders
WHERE is_delivered;""",
    ),
    (
        "Q02",
        "How many restaurants ran Boost at least once?",
        "Verified identically across campaigns and ad_clicks.",
        """-- Q02: Distinct restaurants that ran Boost at least once
SELECT
    (SELECT COUNT(DISTINCT restaurant_id) FROM mart.dim_campaign) AS restaurants_in_campaigns,
    (SELECT COUNT(DISTINCT restaurant_id) FROM stg.ad_clicks) AS restaurants_with_clicks;""",
    ),
    (
        "Q03",
        "What is the overall CTR of Boost?",
        "Primary: clicks / served impressions; viewable CTR shown alongside.",
        """-- Q03: Overall CTR of Boost (served vs viewable)
SELECT
    SUM(clicks) AS total_clicks,
    SUM(impressions) AS served_impressions,
    SUM(viewable_impressions) AS viewable_impressions,
    ROUND(SUM(clicks) * 1.0 / NULLIF(SUM(impressions), 0), 6) AS ctr_served,
    ROUND(SUM(clicks) * 1.0 / NULLIF(SUM(viewable_impressions), 0), 6) AS ctr_viewable
FROM mart.fct_campaign_daily;""",
    ),
    (
        "Q04",
        "What share of Boost clicks led to an order?",
        "Primary: distinct last-click winners leading to a delivered order within 24h; 72h & all-status included.",
        """-- Q04: Share of Boost clicks leading to an order
WITH tot AS (SELECT COUNT(*) AS total_clicks FROM stg.ad_clicks)
SELECT
    COUNT(DISTINCT f.attr_click_id) FILTER (WHERE f.is_delivered) AS conv_clicks_24h_delivered,
    ROUND(COUNT(DISTINCT f.attr_click_id) FILTER (WHERE f.is_delivered) * 1.0 / t.total_clicks, 6) AS cvr_24h_delivered,
    ROUND(COUNT(DISTINCT f.attr_click_id) * 1.0 / t.total_clicks, 6) AS cvr_24h_all_status,
    ROUND(COUNT(DISTINCT f.attr_click_id_72h) FILTER (WHERE f.is_delivered) * 1.0 / t.total_clicks, 6) AS cvr_72h_delivered,
    ROUND(COUNT(DISTINCT f.attr_click_id_72h) * 1.0 / t.total_clicks, 6) AS cvr_72h_all_status
FROM mart.fct_orders f
CROSS JOIN tot t
GROUP BY t.total_clicks;""",
    ),
    (
        "Q05",
        "What was total ad spend?",
        "Sum of cost_inr across all billed Boost clicks (all 368 pre-start-date clicks match orders within 72h).",
        """-- Q05: Total ad spend (INR)
SELECT
    ROUND(SUM(cost_inr), 2) AS total_ad_spend_inr,
    COUNT(*) AS total_clicks,
    ROUND(SUM(cost_inr) / NULLIF(COUNT(*), 0), 2) AS avg_cpc_inr
FROM stg.ad_clicks;""",
    ),
    (
        "Q06",
        "What is the ROAS of Boost the way sales measures it?",
        "Naive last-click attributed delivered GMV / spend (24h aligns with spec's 3x claim; 72h shown too).",
        """-- Q06: Sales-style (naive) ROAS
SELECT
    ROUND(SUM(attr_delivered_gmv_inr), 2) AS attr_gmv_24h_inr,
    ROUND(SUM(ad_spend_inr), 2) AS total_ad_spend_inr,
    ROUND(SUM(attr_delivered_gmv_inr) / NULLIF(SUM(ad_spend_inr), 0), 4) AS naive_roas_24h,
    ROUND(SUM(attr_delivered_gmv_inr_72h) / NULLIF(SUM(ad_spend_inr), 0), 4) AS naive_roas_72h
FROM mart.fct_campaign_daily;""",
    ),
    (
        "Q07",
        "Which city has the highest CTR?",
        "Ranked by clicks / served impressions (viewable CTR included).",
        """-- Q07: City CTR ranking
SELECT
    city,
    SUM(clicks) AS clicks,
    SUM(impressions) AS impressions,
    ROUND(SUM(clicks) * 1.0 / NULLIF(SUM(impressions), 0), 6) AS ctr_served,
    ROUND(SUM(clicks) * 1.0 / NULLIF(SUM(viewable_impressions), 0), 6) AS ctr_viewable
FROM mart.fct_campaign_daily
GROUP BY city
ORDER BY ctr_served DESC;""",
    ),
    (
        "Q08",
        "Which cuisine converts clicks to orders best?",
        "Clicks and attributed delivered orders aggregated separately (zero fan-out).",
        """-- Q08: Click-to-order conversion rate by cuisine
WITH clk AS (
    SELECT r.cuisine, COUNT(*) AS clicks
    FROM stg.ad_clicks k
    JOIN mart.dim_restaurant r ON k.restaurant_id = r.restaurant_id
    GROUP BY r.cuisine
),
ord AS (
    SELECT
        r.cuisine,
        COUNT(DISTINCT f.attr_click_id) FILTER (WHERE f.is_delivered) AS conv_clicks_24h,
        COUNT(*) FILTER (WHERE f.is_delivered AND f.is_attributed_24h) AS attr_orders_24h,
        COUNT(DISTINCT f.attr_click_id_72h) FILTER (WHERE f.is_delivered) AS conv_clicks_72h
    FROM mart.fct_orders f
    JOIN mart.dim_restaurant r ON f.restaurant_id = r.restaurant_id
    GROUP BY r.cuisine
)
SELECT
    c.cuisine,
    c.clicks,
    o.conv_clicks_24h,
    o.attr_orders_24h,
    ROUND(o.conv_clicks_24h * 1.0 / NULLIF(c.clicks, 0), 6) AS cvr_24h_click_level,
    ROUND(o.attr_orders_24h * 1.0 / NULLIF(c.clicks, 0), 6) AS orders_per_click_24h,
    ROUND(o.conv_clicks_72h * 1.0 / NULLIF(c.clicks, 0), 6) AS cvr_72h_click_level
FROM clk c
JOIN ord o ON c.cuisine = o.cuisine
ORDER BY cvr_24h_click_level DESC;""",
    ),
    (
        "Q09",
        "After launch, is the average order value different at restaurants that ran Boost?",
        "Delivered orders split by city post-launch vs pre-launch and ever_ran_boost (shows selection bias).",
        """-- Q09: Pre vs post-launch AOV at Boost vs non-Boost restaurants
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
ORDER BY 1, 2;""",
    ),
    (
        "Q10",
        "Which week had the lowest GMV in Kolkata, and by how much did it fall?",
        "Dataset weeks 1–26 anchored on Mon 2026-04-06; compares against Week 20 and W17–W20 average.",
        """-- Q10: Lowest GMV week in Kolkata and WoW / baseline drop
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
LIMIT 5;""",
    ),
    (
        "Q11",
        "What share of orders were cancelled, and what share failed at payment?",
        "Evaluated across all 811,935 deduplicated order attempts.",
        """-- Q11: Order status shares (delivered, cancelled, payment_failed)
SELECT
    status,
    COUNT(*) AS orders,
    ROUND(COUNT(*) * 1.0 / SUM(COUNT(*)) OVER (), 6) AS share
FROM mart.fct_orders
GROUP BY status
ORDER BY orders DESC;""",
    ),
    (
        "Q12",
        "Which restaurant spent the most on Boost, and how much?",
        "Total cost_inr across all billed clicks.",
        """-- Q12: Top spending restaurants on Boost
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
LIMIT 5;""",
    ),
    (
        "Q13",
        "What share of all ad spend comes from the top 10% of advertisers?",
        "Reports both floor (41/411) and ceil (42/411) top-decile cutoffs.",
        """-- Q13: Share of total ad spend from top 10% of advertisers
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
FROM spend_by_rest;""",
    ),
    (
        "Q14",
        "How did all-India GMV change in week 21 compared with week 20?",
        "Delivered GMV across all 9 cities; note Raksha Bandhan (2026-08-28) boosted 5 cities in Week 21, masking Kolkata's drop.",
        """-- Q14: All-India GMV change in Week 21 vs Week 20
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
FROM wk;""",
    ),
    (
        "Q15",
        "How many distinct customers clicked an ad and then ordered from that restaurant?",
        "Reports 24h delivered (primary), 72h delivered, and anytime-after-click (delivered & all-status).",
        """-- Q15: Distinct customers who clicked an ad and then ordered from that restaurant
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
GROUP BY a.cust_anytime_delivered, a.cust_anytime_all_status;""",
    ),
]


def fmt_val(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, float):
        return f"{v:,.6f}".rstrip("0").rstrip(".")
    return str(v)


def main() -> None:
    SQL_OUT_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_OUT.parent.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect(str(DB_PATH), read_only=True)
    md_lines = [
        "# 15 Business Questions — Verified Answers",
        "",
        "| Q# | Question | Top Result | SQL File | Note |",
        "|---|---|---|---|---|",
    ]
    csv_rows = []

    try:
        for qid, qtext, note, sql in QUESTIONS:
            sql_file = SQL_OUT_DIR / f"{qid.lower()}.sql"
            sql_file.write_text(sql + "\n", encoding="utf-8")

            cur = con.execute(sql)
            cols = [d[0] for d in cur.description]
            rows = cur.fetchall()
            top = {c: fmt_val(v) for c, v in zip(cols, rows[0])} if rows else {}
            top_str = ", ".join(f"{k}={v}" for k, v in top.items())

            print(f"\n=== {qid}: {qtext} ===")
            print("  " + " | ".join(cols))
            for r in rows[:5]:
                print("  " + " | ".join(fmt_val(x) for x in r))

            md_lines.append(f"| {qid} | {qtext} | `{top_str}` | `sql/questions/{qid.lower()}.sql` | {note} |")
            csv_rows.append({"q_id": qid, "question": qtext, "top_result": top_str, "sql_file": f"sql/questions/{qid.lower()}.sql", "note": note})
    finally:
        con.close()

    DOCS_OUT.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    with CSV_OUT.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["q_id", "question", "top_result", "sql_file", "note"])
        writer.writeheader()
        writer.writerows(csv_rows)

    print(f"\nSaved 15 SQL files in sql/questions/, {DOCS_OUT.name}, and {CSV_OUT.name}")


if __name__ == "__main__":
    main()
