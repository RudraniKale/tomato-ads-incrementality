from pathlib import Path
import json
import duckdb
import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = ROOT_DIR / "data" / "tomato_ads.duckdb"
OUT_DIR = ROOT_DIR / "analysis" / "outputs"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def decompose(base: dict, curr: dict) -> dict:
    """Exact log-additive multiplicative GMV decomposition."""
    g0, g1 = base["gmv"], curr["gmv"]
    drop_inr = g1 - g0
    l_tot = np.log(g1 / g0)

    factors = [
        ("Traffic (Sessions)", base["sessions"], curr["sessions"]),
        ("Attempt CVR (Attempts / Sessions)", base["attempt_cvr"], curr["attempt_cvr"]),
        ("Payment Success Rate", base["pay_success"], curr["pay_success"]),
        ("Non-Cancel Rate", base["cancel_keep"], curr["cancel_keep"]),
        ("Delivered AOV", base["aov"], curr["aov"]),
    ]
    rows = []
    for name, v0, v1 in factors:
        lv = float(np.log(v1 / v0))
        share = lv / l_tot
        rows.append({
            "factor": name,
            "baseline": round(float(v0), 6),
            "week_21": round(float(v1), 6),
            "pct_change": round((v1 / v0 - 1.0) * 100.0, 2),
            "share_of_drop_pct": round(share * 100.0, 1),
            "attributed_inr": round(share * drop_inr, 2),
        })
    return {
        "baseline_gmv_inr": round(float(g0), 2),
        "week21_gmv_inr": round(float(g1), 2),
        "drop_inr": round(float(drop_inr), 2),
        "drop_pct": round((g1 / g0 - 1.0) * 100.0, 2),
        "factors": rows,
    }


def main() -> None:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        wk = con.execute("""
            SELECT
                week_num,
                SUM(sessions) AS sessions,
                SUM(total_order_attempts) AS attempts,
                SUM(delivered_orders) AS delivered,
                SUM(cancelled_orders) AS cancelled,
                SUM(payment_failed_orders) AS pay_fail,
                SUM(delivered_gmv_inr) AS gmv,
                AVG(rain_mm) AS avg_rain_mm
            FROM mart.fct_city_daily
            WHERE city = 'Kolkata'
            GROUP BY week_num
            ORDER BY week_num
        """).df()

        seg_w21 = con.execute("""
            WITH s AS (
                SELECT s.platform, s.app_version, SUM(s.sessions) AS sessions
                FROM stg.sessions s
                JOIN mart.dim_date d ON s.date = d.date
                WHERE s.city = 'Kolkata' AND d.week_num = 21
                GROUP BY 1, 2
            ),
            o AS (
                SELECT
                    platform, app_version,
                    COUNT(*) AS attempts,
                    COUNT(*) FILTER (WHERE status = 'delivered') AS delivered,
                    COUNT(*) FILTER (WHERE status = 'cancelled') AS cancelled,
                    COUNT(*) FILTER (WHERE status = 'payment_failed') AS pay_fail,
                    COALESCE(SUM(items_value_inr) FILTER (WHERE status = 'delivered'), 0) AS gmv
                FROM mart.fct_orders
                WHERE city = 'Kolkata' AND week_num = 21
                GROUP BY 1, 2
            )
            SELECT
                s.platform, s.app_version, s.sessions,
                COALESCE(o.attempts, 0) AS attempts,
                COALESCE(o.delivered, 0) AS delivered,
                COALESCE(o.cancelled, 0) AS cancelled,
                COALESCE(o.pay_fail, 0) AS pay_fail,
                COALESCE(o.gmv, 0.0) AS gmv,
                ROUND(COALESCE(o.pay_fail, 0) * 1.0 / NULLIF(o.attempts, 0), 4) AS pay_fail_rate,
                ROUND(COALESCE(o.cancelled, 0) * 1.0 / NULLIF(o.attempts, 0), 4) AS cancel_rate,
                ROUND(COALESCE(o.delivered, 0) * 1.0 / NULLIF(s.sessions, 0), 4) AS deliv_cvr
            FROM s
            LEFT JOIN o ON s.platform = o.platform AND s.app_version = o.app_version
            ORDER BY s.platform, s.app_version
        """).df()

        pay_mix = con.execute("""
            SELECT
                app_version, payment_method,
                COUNT(*) AS attempts,
                COUNT(*) FILTER (WHERE status = 'payment_failed') AS pay_fail,
                ROUND(COUNT(*) FILTER (WHERE status = 'payment_failed') * 1.0 / COUNT(*), 4) AS fail_rate
            FROM mart.fct_orders
            WHERE city = 'Kolkata' AND week_num = 21 AND platform = 'android'
            GROUP BY 1, 2
            ORDER BY 1, 2
        """).df()

        daily_kol = con.execute("""
            SELECT
                o.order_date AS date,
                c.rain_mm,
                o.app_version,
                COUNT(*) AS attempts,
                COUNT(*) FILTER (WHERE o.status = 'payment_failed') AS pay_fail,
                ROUND(COUNT(*) FILTER (WHERE o.status = 'payment_failed') * 1.0 / COUNT(*), 4) AS fail_rate
            FROM mart.fct_orders o
            JOIN mart.dim_calendar c ON o.city = c.city AND o.order_date = c.date
            WHERE o.city = 'Kolkata' AND o.order_date BETWEEN DATE '2026-08-22' AND DATE '2026-09-01'
            GROUP BY 1, 2, 3
            ORDER BY 1, 3
        """).df()

        fest_w21 = con.execute("""
            SELECT city, date, festival_name, rain_mm
            FROM mart.dim_calendar
            WHERE week_num = 21 AND is_festival
            ORDER BY city
        """).df()

        city_wow = con.execute("""
            SELECT
                city,
                SUM(delivered_gmv_inr) FILTER (WHERE week_num = 20) AS w20_gmv,
                SUM(delivered_gmv_inr) FILTER (WHERE week_num = 21) AS w21_gmv,
                ROUND(SUM(delivered_gmv_inr) FILTER (WHERE week_num = 21) - SUM(delivered_gmv_inr) FILTER (WHERE week_num = 20), 2) AS wow_diff_inr,
                ROUND((SUM(delivered_gmv_inr) FILTER (WHERE week_num = 21) - SUM(delivered_gmv_inr) FILTER (WHERE week_num = 20))
                      / NULLIF(SUM(delivered_gmv_inr) FILTER (WHERE week_num = 20), 0) * 100, 2) AS wow_pct
            FROM mart.fct_city_daily
            GROUP BY city
            ORDER BY wow_diff_inr ASC
        """).df()

        other_rain_days = con.execute("""
            SELECT
                city, date, rain_mm,
                ROUND(payment_failed_orders * 1.0 / NULLIF(total_order_attempts, 0), 4) AS fail_rate
            FROM mart.fct_city_daily
            WHERE city != 'Kolkata' AND rain_mm >= 30
        """).df()

        # Baseline average item value of delivered orders in Kolkata W17-W20 (for counterfactual sizing)
        kol_base_aov = float(con.execute("""
            SELECT AVG(items_value_inr)
            FROM mart.fct_orders
            WHERE city = 'Kolkata' AND week_num BETWEEN 17 AND 20 AND is_delivered
        """).fetchone()[0])

        kol_base_pay_fail = float(con.execute("""
            SELECT COUNT(*) FILTER (WHERE status = 'payment_failed') * 1.0 / COUNT(*)
            FROM mart.fct_orders
            WHERE city = 'Kolkata' AND week_num BETWEEN 17 AND 20
        """).fetchone()[0])

        kol_base_cancel = float(con.execute("""
            SELECT COUNT(*) FILTER (WHERE status = 'cancelled') * 1.0 / COUNT(*) FILTER (WHERE status != 'payment_failed')
            FROM mart.fct_orders
            WHERE city = 'Kolkata' AND week_num BETWEEN 17 AND 20
        """).fetchone()[0])
    finally:
        con.close()

    def build_metrics(row_s):
        att = float(row_s["attempts"])
        deliv = float(row_s["delivered"])
        canc = float(row_s["cancelled"])
        pf = float(row_s["pay_fail"])
        sess = float(row_s["sessions"])
        gmv = float(row_s["gmv"])
        return {
            "sessions": sess,
            "attempt_cvr": att / sess,
            "pay_success": 1.0 - pf / att,
            "cancel_keep": 1.0 - canc / (att - pf),
            "aov": gmv / deliv,
            "gmv": gmv,
        }

    w20_m = build_metrics(wk.loc[wk["week_num"] == 20].iloc[0])
    w17_20_m = build_metrics(wk.loc[wk["week_num"].between(17, 20)].sum())
    w21_m = build_metrics(wk.loc[wk["week_num"] == 21].iloc[0])

    decomp_w20 = decompose(w20_m, w21_m)
    decomp_avg = decompose(w17_20_m, w21_m)

    # Counterfactual sizing for Android 7.4.0 bug
    r740 = seg_w21.loc[seg_w21["app_version"] == "7.4.0"].iloc[0]
    att_740 = int(r740["attempts"])
    pf_740 = int(r740["pay_fail"])
    expected_pf_740 = att_740 * kol_base_pay_fail
    excess_pf_740 = pf_740 - expected_pf_740
    # Adjust for normal cancel rate on orders that would have passed payment
    est_lost_delivered_orders = excess_pf_740 * (1.0 - kol_base_cancel)
    est_lost_gmv_inr = est_lost_delivered_orders * kol_base_aov

    # Same-week non-7.4.0 control inside Kolkata (rainy week!)
    ctrl = seg_w21.loc[seg_w21["app_version"] != "7.4.0"]
    ctrl_fail_rate = float(ctrl["pay_fail"].sum() / ctrl["attempts"].sum())

    # Other cities heavy-rain (>=30mm) fail rate control
    other_rain_fail_mean = float(other_rain_days["fail_rate"].mean()) if len(other_rain_days) else 0.0

    results = {
        "decomp_vs_w20": decomp_w20,
        "decomp_vs_w17_w20_avg": decomp_avg,
        "w21_segments": seg_w21.to_dict(orient="records"),
        "android_payment_mix_w21": pay_mix.to_dict(orient="records"),
        "daily_kolkata_aug22_sep01": daily_kol.assign(date=daily_kol["date"].astype(str)).to_dict(orient="records"),
        "city_wow_w20_w21": city_wow.to_dict(orient="records"),
        "festivals_in_w21": fest_w21.assign(date=fest_w21["date"].astype(str)).to_dict(orient="records"),
        "sizing": {
            "android_740_attempts": att_740,
            "android_740_pay_failed": pf_740,
            "android_740_fail_rate": round(pf_740 / att_740, 4),
            "kolkata_w21_other_versions_fail_rate": round(ctrl_fail_rate, 4),
            "kolkata_w17_20_baseline_fail_rate": round(kol_base_pay_fail, 4),
            "other_cities_heavy_rain_fail_rate": round(other_rain_fail_mean, 4),
            "excess_failed_orders": round(excess_pf_740, 1),
            "est_lost_delivered_orders": round(est_lost_delivered_orders, 1),
            "est_lost_gmv_inr": round(est_lost_gmv_inr, 2),
            "share_of_wow_drop_pct": round((est_lost_gmv_inr / abs(decomp_w20["drop_inr"])) * 100.0, 1),
            "share_of_w17_20_drop_pct": round((est_lost_gmv_inr / abs(decomp_avg["drop_inr"])) * 100.0, 1),
            "unexplained_residual_vs_w20_inr": round(decomp_w20["drop_inr"] + est_lost_gmv_inr, 2),
        },
    }

    out_path = OUT_DIR / "week21_results.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")

    sz = results["sizing"]
    print("=== M4 KOLKATA WEEK-21 ROOT CAUSE SUMMARY ===")
    print(f"W21 vs W20 drop      : INR {decomp_w20['drop_inr']:,.2f} ({decomp_w20['drop_pct']}%)")
    for f in decomp_w20["factors"]:
        print(f"  {f['factor']:34s}: {f['pct_change']:+6.2f}% | share={f['share_of_drop_pct']:5.1f}% | INR {f['attributed_inr']:+10,.0f}")
    print(f"\nW21 vs W17-W20 avg   : INR {decomp_avg['drop_inr']:,.2f} ({decomp_avg['drop_pct']}%)")
    print(f"\nCorrelation vs Causation (Same rainy week Aug 24-30):")
    print(f"  Android 7.4.0 fail rate          : {sz['android_740_fail_rate']*100:.2f}% ({pf_740}/{att_740})")
    print(f"  Kolkata non-7.4.0 same week      : {sz['kolkata_w21_other_versions_fail_rate']*100:.2f}%")
    print(f"  Kolkata W17-W20 baseline         : {sz['kolkata_w17_20_baseline_fail_rate']*100:.2f}%")
    print(f"  Other cities >=30mm rain days    : {sz['other_cities_heavy_rain_fail_rate']*100:.2f}% ({len(other_rain_days)} city-days)")
    print(f"\nAndroid 7.4.0 Impact Sizing:")
    print(f"  Excess payment-failed orders     : {sz['excess_failed_orders']:,.1f}")
    print(f"  Est. lost delivered orders       : {sz['est_lost_delivered_orders']:,.1f}")
    print(f"  Est. GMV lost from 7.4.0 bug     : INR {sz['est_lost_gmv_inr']:,.0f}")
    print(f"  Explains % of W21 vs W20 drop    : {sz['share_of_wow_drop_pct']}% (residual = INR {sz['unexplained_residual_vs_w20_inr']:+,.0f})")
    print(f"  Explains % of W21 vs W17-20 drop : {sz['share_of_w17_20_drop_pct']}%")
    print("\nW21 Segments (Kolkata):")
    print(seg_w21.to_string(index=False))
    print("\nAndroid W21 payment_method failure rates:")
    print(pay_mix.to_string(index=False))
    print("\nAll-India WoW GMV (W21 vs W20):")
    print(city_wow.to_string(index=False))
    print(f"\nSaved {out_path.relative_to(ROOT_DIR)}")


if __name__ == "__main__":
    main()
