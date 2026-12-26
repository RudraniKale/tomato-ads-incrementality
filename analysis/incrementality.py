from pathlib import Path
import itertools
import json
import duckdb
import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf
from scipy.optimize import minimize

ROOT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = ROOT_DIR / "data" / "tomato_ads.duckdb"
OUT_DIR = ROOT_DIR / "analysis" / "outputs"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def twfe_within(df: pd.DataFrame, ycol: str, xcols: list[str], entity: str, time: str, cluster: str):
    """Exact two-way fixed effects via alternating demeaning with clustered SEs."""
    cols = [ycol] + xcols
    keep = list(dict.fromkeys([entity, time, cluster] + cols))
    d = df[keep].copy()
    for c in cols:
        d[c] = d[c].astype(float)
    for _ in range(15):
        for c in cols:
            d[c] = d[c] - d.groupby(entity)[c].transform("mean")
        for c in cols:
            d[c] = d[c] - d.groupby(time)[c].transform("mean")
    return sm.OLS(d[ycol], d[xcols]).fit(cov_type="cluster", cov_kwds={"groups": d[cluster]})


def fit_synthetic_control(panel: pd.DataFrame):
    """Match Early cohort average pre-period (W1-W8) weekly GMV using simplex-weighted Late cities."""
    wk = (
        panel.groupby(["city", "rollout_cohort", "week_num"], as_index=False)["delivered_gmv_inr"]
        .sum()
    )
    piv = wk.pivot(index="week_num", columns="city", values="delivered_gmv_inr")
    early_cols = sorted(panel.loc[panel["rollout_cohort"] == "early", "city"].unique())
    late_cols = sorted(panel.loc[panel["rollout_cohort"] == "late", "city"].unique())

    y_early = piv[early_cols].mean(axis=1)
    X_late = piv[late_cols]

    pre_mask = piv.index <= 8
    y_pre = y_early.loc[pre_mask].values
    X_pre = X_late.loc[pre_mask].values

    k = len(late_cols)
    init_w = np.ones(k) / k

    def loss(w):
        diff = y_pre - X_pre @ w
        return float(np.mean(diff ** 2))

    cons = {"type": "eq", "fun": lambda w: np.sum(w) - 1.0}
    bounds = [(0.0, 1.0)] * k
    opt = minimize(loss, init_w, method="SLSQP", bounds=bounds, constraints=cons)
    w = opt.x
    synth = pd.Series(X_late.values @ w, index=piv.index)
    gap = y_early - synth

    # Post W9-W16 total lift across 4 early cities (8 weeks)
    gap_post_sum = float(gap.loc[9:16].sum() * len(early_cols))
    pre_rmse = float(np.sqrt(np.mean(gap.loc[1:8].values ** 2)))
    spend_w9_16 = float(
        panel.loc[(panel["rollout_cohort"] == "early") & (panel["week_num"].between(9, 16)), "ad_spend_inr"].sum()
    )
    return {
        "weights": {c: round(float(wt), 4) for c, wt in zip(late_cols, w)},
        "pre_rmse_inr_per_city_wk": round(pre_rmse, 2),
        "incr_gmv_w9_16_inr": round(gap_post_sum, 2),
        "spend_w9_16_inr": round(spend_w9_16, 2),
        "synth_iroas_w9_16": round(gap_post_sum / spend_w9_16, 4),
        "series": [
            {
                "week_num": int(wk_i),
                "early_avg_gmv": round(float(y_early.loc[wk_i]), 2),
                "synth_gmv": round(float(synth.loc[wk_i]), 2),
                "gap_gmv": round(float(gap.loc[wk_i]), 2),
            }
            for wk_i in piv.index
            if wk_i <= 16
        ],
    }


def main() -> None:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        panel = con.execute("SELECT * FROM mart.fct_city_daily ORDER BY city, date").df()
        rw = con.execute("""
            WITH grid AS (
                SELECT
                    r.restaurant_id, r.city, r.rollout_cohort, r.cuisine, r.rating,
                    r.ever_ran_boost, r.campaign_start_date, r.campaign_end_date, r.campaign_objective,
                    w.week_num,
                    DATE '2026-04-06' + CAST((w.week_num - 1) * 7 AS INT) AS week_start,
                    DATE '2026-04-06' + CAST((w.week_num - 1) * 7 + 6 AS INT) AS week_end
                FROM mart.dim_restaurant r
                CROSS JOIN (SELECT DISTINCT week_num FROM mart.dim_date) w
            ),
            ord AS (
                SELECT
                    restaurant_id, week_num,
                    COUNT(*) FILTER (WHERE is_delivered) AS orders,
                    SUM(items_value_inr) FILTER (WHERE is_delivered) AS gmv
                FROM mart.fct_orders
                GROUP BY 1, 2
            ),
            clk AS (
                SELECT restaurant_id, week_num, SUM(clicks) AS clicks, SUM(ad_spend_inr) AS spend
                FROM mart.fct_campaign_daily
                GROUP BY 1, 2
            ),
            cw AS (
                SELECT city, week_num, AVG(rain_mm) AS rain_mm, SUM(CASE WHEN is_festival THEN 1 ELSE 0 END) AS fest_days
                FROM mart.dim_calendar
                GROUP BY 1, 2
            )
            SELECT
                g.restaurant_id, g.city, g.rollout_cohort, g.cuisine, g.rating,
                CAST(g.ever_ran_boost AS INT) AS ever_boost,
                g.campaign_objective,
                g.week_num,
                CASE
                    WHEN g.ever_ran_boost THEN
                        GREATEST(0, LEAST(7,
                            DATEDIFF('day',
                                GREATEST(g.week_start, g.campaign_start_date),
                                LEAST(g.week_end, g.campaign_end_date)
                            ) + 1
                        )) / 7.0
                    ELSE 0.0
                END AS frac_active,
                COALESCE(o.orders, 0) AS orders,
                COALESCE(o.gmv, 0.0) AS gmv,
                COALESCE(c.clicks, 0) AS clicks,
                COALESCE(c.spend, 0.0) AS spend,
                cw.rain_mm,
                cw.fest_days
            FROM grid g
            LEFT JOIN ord o ON g.restaurant_id = o.restaurant_id AND g.week_num = o.week_num
            LEFT JOIN clk c ON g.restaurant_id = c.restaurant_id AND g.week_num = c.week_num
            LEFT JOIN cw ON g.city = cw.city AND g.week_num = cw.week_num
            ORDER BY g.restaurant_id, g.week_num
        """).df()

        totals = con.execute("""
            SELECT
                SUM(ad_spend_inr) AS spend,
                SUM(attr_gmv_inr) AS attr_gmv_24h,
                SUM(attr_gmv_72h_inr) AS attr_gmv_72h
            FROM mart.fct_city_daily
        """).fetchone()
    finally:
        con.close()

    total_spend, attr_gmv_24h, attr_gmv_72h = float(totals[0]), float(totals[1]), float(totals[2])
    naive_roas_24h = attr_gmv_24h / total_spend
    naive_roas_72h = attr_gmv_72h / total_spend

    panel["date"] = pd.to_datetime(panel["date"])
    panel["early"] = (panel["rollout_cohort"] == "early").astype(int)
    panel["is_fest"] = panel["is_festival"].astype(int)
    panel["post_early"] = (panel["date"] >= "2026-06-01").astype(int)
    panel["is_post"] = panel["is_city_post_launch"].astype(int)

    # 1. Pre-launch selection bias check (W1-W8)
    rw_pre = rw[rw["week_num"] <= 8].groupby(["restaurant_id", "rollout_cohort", "ever_boost", "rating"], as_index=False).agg(
        pre_orders=("orders", "sum"), pre_gmv=("gmv", "sum")
    )
    sel_table = rw_pre.groupby(["rollout_cohort", "ever_boost"], as_index=False)[["rating", "pre_orders", "pre_gmv"]].mean()

    # Check the W9-W16 Late_Boost vs Late_NoBoost trend BEFORE Late launch (W17)!
    rw["grp"] = rw["rollout_cohort"] + "_" + np.where(rw["ever_boost"] == 1, "boost", "noboost")
    idx_raw = rw.groupby(["week_num", "grp"])["gmv"].mean().unstack()
    idx_norm = (idx_raw / idx_raw.loc[1:8].mean()) * 100.0
    late_boost_pre_jump = float(idx_norm.loc[9:16, "late_boost"].mean() - 100.0)
    late_noboost_pre_jump = float(idx_norm.loc[9:16, "late_noboost"].mean() - 100.0)

    # 2. Clean City-Day Staggered DiD (W1-W16: Early treated, Late not yet treated)
    p_clean = panel[panel["week_num"] <= 16].copy()
    p_clean["did"] = p_clean["early"] * p_clean["post_early"]
    m_gmv = smf.ols("delivered_gmv_inr ~ did + rain_mm + is_fest + C(city) + C(date)", data=p_clean).fit(
        cov_type="cluster", cov_kwds={"groups": p_clean["city"]}
    )
    m_ord = smf.ols("delivered_orders ~ did + rain_mm + is_fest + C(city) + C(date)", data=p_clean).fit(
        cov_type="cluster", cov_kwds={"groups": p_clean["city"]}
    )
    n_td = int((p_clean["did"] == 1).sum())
    spend_clean = float(p_clean.loc[p_clean["did"] == 1, "ad_spend_inr"].sum())
    inc_gmv = float(m_gmv.params["did"] * n_td)
    inc_gmv_ci = [float(x * n_td) for x in m_gmv.conf_int().loc["did"].tolist()]
    inc_ord = float(m_ord.params["did"] * n_td)
    inc_ord_ci = [float(x * n_td) for x in m_ord.conf_int().loc["did"].tolist()]
    iroas_clean = inc_gmv / spend_clean
    iroas_clean_ci = [inc_gmv_ci[0] / spend_clean, inc_gmv_ci[1] / spend_clean]

    # Exact Fisher randomization / permutation inference (all C(9,4)=126 combinations)
    obs_beta = float(m_gmv.params["did"])
    cities = sorted(panel["city"].unique())
    perm_betas = []
    for combo in itertools.combinations(cities, 4):
        s = set(combo)
        tmp = p_clean[["city", "date", "post_early", "delivered_gmv_inr", "rain_mm", "is_fest"]].copy()
        tmp["p_did"] = tmp["city"].isin(s).astype(int) * tmp["post_early"]
        b_p = smf.ols("delivered_gmv_inr ~ p_did + rain_mm + is_fest + C(city) + C(date)", data=tmp).fit().params["p_did"]
        perm_betas.append(float(b_p))
    perm_arr = np.array(perm_betas)
    perm_p_two = float(np.mean(np.abs(perm_arr) >= abs(obs_beta)))
    perm_rank = int((perm_arr >= obs_beta).sum())

    # 3. Pre-trend slope test & Event study (W1-W16, ref = rel_wk -1 / W8)
    p_pre = panel[panel["week_num"] <= 8].copy()
    p_pre["early_x_week"] = p_pre["early"] * p_pre["week_num"]
    m_slope = smf.ols("delivered_gmv_inr ~ early_x_week + rain_mm + is_fest + C(city) + C(date)", data=p_pre).fit(
        cov_type="cluster", cov_kwds={"groups": p_pre["city"]}
    )

    p_pre["placebo_did"] = p_pre["early"] * (p_pre["date"] >= "2026-05-04").astype(int)
    m_plac = smf.ols("delivered_gmv_inr ~ placebo_did + rain_mm + is_fest + C(city) + C(date)", data=p_pre).fit(
        cov_type="cluster", cov_kwds={"groups": p_pre["city"]}
    )

    p_es = p_clean.copy()
    p_es["rel_wk"] = p_es["week_num"] - 9
    es_cols = []
    for w in range(-8, 8):
        if w != -1:
            col = f"es_{'m' if w < 0 else 'p'}{abs(w)}"
            p_es[col] = ((p_es["early"] == 1) & (p_es["rel_wk"] == w)).astype(int)
            es_cols.append(col)
    m_es = smf.ols(
        "delivered_gmv_inr ~ " + " + ".join(es_cols) + " + rain_mm + is_fest + C(city) + C(date)", data=p_es
    ).fit(cov_type="cluster", cov_kwds={"groups": p_es["city"]})
    event_study = []
    for w in range(-8, 8):
        if w == -1:
            event_study.append({"rel_wk": w, "week_num": w + 9, "coef": 0.0, "lo": 0.0, "hi": 0.0, "p": 1.0})
        else:
            col = f"es_{'m' if w < 0 else 'p'}{abs(w)}"
            ci = m_es.conf_int().loc[col]
            event_study.append({
                "rel_wk": int(w),
                "week_num": int(w + 9),
                "coef": round(float(m_es.params[col]), 2),
                "lo": round(float(ci[0]), 2),
                "hi": round(float(ci[1]), 2),
                "p": round(float(m_es.pvalues[col]), 4),
            })

    # 4. Full 26-week city-day TWFE & spend dose-response (with & without Kolkata W21)
    p_nok21 = panel[~((panel["city"] == "Kolkata") & (panel["week_num"] == 21))].copy()
    m_full_sp = smf.ols("delivered_gmv_inr ~ ad_spend_inr + rain_mm + is_fest + C(city) + C(date)", data=panel).fit(
        cov_type="cluster", cov_kwds={"groups": panel["city"]}
    )
    m_nok21_sp = smf.ols("delivered_gmv_inr ~ ad_spend_inr + rain_mm + is_fest + C(city) + C(date)", data=p_nok21).fit(
        cov_type="cluster", cov_kwds={"groups": p_nok21["city"]}
    )

    # 5. Synthetic Control robustness check
    synth = fit_synthetic_control(panel)

    # 6. Restaurant-week checks (adopters-only vs all 1080 + non-Boost spillover!)
    rw_nok21 = rw[~((rw["city"] == "Kolkata") & (rw["week_num"] == 21))].copy()
    r_all_sp = twfe_within(rw_nok21, "gmv", ["spend", "rain_mm", "fest_days"], "restaurant_id", "week_num", "restaurant_id")
    r_adp_sp = twfe_within(rw_nok21[rw_nok21["ever_boost"] == 1], "gmv", ["spend", "rain_mm", "fest_days"], "restaurant_id", "week_num", "restaurant_id")
    r_adp_clean = rw[(rw["ever_boost"] == 1) & (rw["week_num"] <= 16)].copy()
    r_adp_cl_sp = twfe_within(r_adp_clean, "gmv", ["spend", "rain_mm", "fest_days"], "restaurant_id", "week_num", "restaurant_id")

    nb_clean = rw[(rw["ever_boost"] == 0) & (rw["week_num"] <= 16)].copy()
    nb_clean["did"] = (nb_clean["rollout_cohort"] == "early").astype(int) * (nb_clean["week_num"] >= 9).astype(int)
    r_spill_g = twfe_within(nb_clean, "gmv", ["did", "rain_mm", "fest_days"], "restaurant_id", "week_num", "restaurant_id")
    r_spill_o = twfe_within(nb_clean, "orders", ["did", "rain_mm", "fest_days"], "restaurant_id", "week_num", "restaurant_id")

    # 7. Heterogeneity using adopters-only panel (avoids non-adopter W9 trend bias!)
    adp = rw_nok21[rw_nok21["ever_boost"] == 1].copy()
    adp["sp_orders"] = np.where(adp["campaign_objective"] == "orders", adp["spend"], 0.0)
    adp["sp_vis"] = np.where(adp["campaign_objective"] == "visibility", adp["spend"], 0.0)
    r_obj = twfe_within(adp, "gmv", ["sp_orders", "sp_vis", "rain_mm", "fest_days"], "restaurant_id", "week_num", "restaurant_id")

    adp["r_low"] = np.where(adp["rating"] < 3.8, adp["spend"], 0.0)
    adp["r_mid"] = np.where((adp["rating"] >= 3.8) & (adp["rating"] <= 4.2), adp["spend"], 0.0)
    adp["r_hi"] = np.where(adp["rating"] > 4.2, adp["spend"], 0.0)
    r_rat = twfe_within(adp, "gmv", ["r_low", "r_mid", "r_hi", "rain_mm", "fest_days"], "restaurant_id", "week_num", "restaurant_id")

    # City-level adopters-only TWFE (with city-specific week FE inside each city!)
    city_het = []
    for c in cities:
        sub = adp[adp["city"] == c].copy()
        rc = twfe_within(sub, "gmv", ["spend", "rain_mm", "fest_days"], "restaurant_id", "week_num", "restaurant_id")
        ci = rc.conf_int().loc["spend"]
        city_het.append({
            "city": c,
            "spend_inr": round(float(sub["spend"].sum()), 2),
            "iroas": round(float(rc.params["spend"]), 3),
            "lo": round(float(ci[0]), 3),
            "hi": round(float(ci[1]), 3),
            "p": round(float(rc.pvalues["spend"]), 4),
        })
    city_het = sorted(city_het, key=lambda x: x["iroas"], reverse=True)

    cuisines = sorted(adp["cuisine"].unique())
    cu_cols = []
    for cu in cuisines:
        col = f"sp_{cu.replace(' ', '_')}"
        adp[col] = np.where(adp["cuisine"] == cu, adp["spend"], 0.0)
        cu_cols.append(col)
    r_cu = twfe_within(adp, "gmv", cu_cols + ["rain_mm", "fest_days"], "restaurant_id", "week_num", "restaurant_id")
    cuisine_het = []
    for cu, col in zip(cuisines, cu_cols):
        ci = r_cu.conf_int().loc[col]
        cuisine_het.append({
            "cuisine": cu,
            "spend_inr": round(float(adp[col].sum()), 2),
            "iroas": round(float(r_cu.params[col]), 3),
            "lo": round(float(ci[0]), 3),
            "hi": round(float(ci[1]), 3),
            "p": round(float(r_cu.pvalues[col]), 4),
        })
    cuisine_het = sorted(cuisine_het, key=lambda x: x["iroas"], reverse=True)

    # Also compute city-level Naive ROAS for dashboard comparison
    con = duckdb.connect(str(DB_PATH), read_only=True)
    naive_by_city = con.execute("""
        SELECT
            city,
            ROUND(SUM(ad_spend_inr), 2) AS spend_inr,
            ROUND(SUM(attr_delivered_gmv_inr), 2) AS attr_gmv_24h,
            ROUND(SUM(attr_delivered_gmv_inr) / NULLIF(SUM(ad_spend_inr), 0), 3) AS naive_roas_24h
        FROM mart.fct_campaign_daily
        GROUP BY city
    """).df().set_index("city")["naive_roas_24h"].to_dict()
    con.close()
    for row in city_het:
        row["naive_roas_24h"] = float(naive_by_city.get(row["city"], 0.0))

    results = {
        "headline": {
            "total_spend_inr": round(total_spend, 2),
            "naive_roas_24h": round(naive_roas_24h, 3),
            "naive_roas_72h": round(naive_roas_72h, 3),
            "clean_city_did_iroas_w9_16": round(iroas_clean, 3),
            "clean_city_did_iroas_ci": [round(iroas_clean_ci[0], 3), round(iroas_clean_ci[1], 3)],
            "clean_city_did_inc_gmv_w9_16": round(inc_gmv, 2),
            "clean_city_did_inc_orders_w9_16": round(inc_ord, 1),
            "clean_city_did_inc_orders_ci": [round(inc_ord_ci[0], 1), round(inc_ord_ci[1], 1)],
            "clean_city_did_p_cluster": round(float(m_gmv.pvalues["did"]), 5),
            "clean_city_did_p_perm_126": round(perm_p_two, 4),
            "clean_city_did_perm_rank": f"{perm_rank}/126",
            "full_26w_dose_iroas_all": round(float(m_full_sp.params["ad_spend_inr"]), 3),
            "full_26w_dose_iroas_all_ci": [round(float(x), 3) for x in m_full_sp.conf_int().loc["ad_spend_inr"]],
            "full_26w_dose_iroas_excl_kol21": round(float(m_nok21_sp.params["ad_spend_inr"]), 3),
            "full_26w_dose_iroas_excl_kol21_ci": [round(float(x), 3) for x in m_nok21_sp.conf_int().loc["ad_spend_inr"]],
            "pct_attributed_incremental_approx": round((iroas_clean / naive_roas_24h) * 100.0, 1),
            "adopters_only_full_iroas": round(float(r_adp_sp.params["spend"]), 3),
            "adopters_only_full_ci": [round(float(x), 3) for x in r_adp_sp.conf_int().loc["spend"]],
            "adopters_only_clean_w16_iroas": round(float(r_adp_cl_sp.params["spend"]), 3),
            "adopters_only_clean_w16_ci": [round(float(x), 3) for x in r_adp_cl_sp.conf_int().loc["spend"]],
            "biased_all1080_rw_iroas": round(float(r_all_sp.params["spend"]), 3),
        },
        "diagnostics": {
            "selection_w1_8": sel_table.round(2).to_dict(orient="records"),
            "late_boost_prelaunch_w9_16_index_jump_pct": round(late_boost_pre_jump, 2),
            "late_noboost_prelaunch_w9_16_index_jump_pct": round(late_noboost_pre_jump, 2),
            "pre_trend_slope_gmv_per_wk": round(float(m_slope.params["early_x_week"]), 2),
            "pre_trend_slope_p": round(float(m_slope.pvalues["early_x_week"]), 4),
            "placebo_w5_gmv_per_city_day": round(float(m_plac.params["placebo_did"]), 2),
            "placebo_w5_p": round(float(m_plac.pvalues["placebo_did"]), 4),
            "nonboost_spillover_gmv_per_rw": round(float(r_spill_g.params["did"]), 2),
            "nonboost_spillover_gmv_p": round(float(r_spill_g.pvalues["did"]), 4),
            "nonboost_spillover_orders_per_rw": round(float(r_spill_o.params["did"]), 3),
            "nonboost_spillover_orders_p": round(float(r_spill_o.pvalues["did"]), 4),
        },
        "group_index_weekly": [
            {
                "week_num": int(w),
                "early_boost": round(float(idx_norm.loc[w, "early_boost"]), 2),
                "early_noboost": round(float(idx_norm.loc[w, "early_noboost"]), 2),
                "late_boost": round(float(idx_norm.loc[w, "late_boost"]), 2),
                "late_noboost": round(float(idx_norm.loc[w, "late_noboost"]), 2),
            }
            for w in idx_norm.index
        ],
        "event_study": event_study,
        "synthetic_control": synth,
        "heterogeneity": {
            "by_objective": {
                "orders": {"iroas": round(float(r_obj.params["sp_orders"]), 3), "ci": [round(float(x), 3) for x in r_obj.conf_int().loc["sp_orders"]]},
                "visibility": {"iroas": round(float(r_obj.params["sp_vis"]), 3), "ci": [round(float(x), 3) for x in r_obj.conf_int().loc["sp_vis"]]},
            },
            "by_rating": {
                "lt_3_8": {"iroas": round(float(r_rat.params["r_low"]), 3), "ci": [round(float(x), 3) for x in r_rat.conf_int().loc["r_low"]]},
                "3_8_to_4_2": {"iroas": round(float(r_rat.params["r_mid"]), 3), "ci": [round(float(x), 3) for x in r_rat.conf_int().loc["r_mid"]]},
                "gt_4_2": {"iroas": round(float(r_rat.params["r_hi"]), 3), "ci": [round(float(x), 3) for x in r_rat.conf_int().loc["r_hi"]]},
            },
            "by_city": city_het,
            "by_cuisine": cuisine_het,
        },
    }

    out_path = OUT_DIR / "incrementality_results.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")

    h = results["headline"]
    d = results["diagnostics"]
    print("=== M3 INCREMENTALITY SUMMARY ===")
    print(f"Naive ROAS (24h / 72h)             : {h['naive_roas_24h']}x / {h['naive_roas_72h']}x (Spec claim: 3.0x)")
    print(f"Clean City-Day DiD (W1-W16) iROAS  : {h['clean_city_did_iroas_w9_16']}x  95%CI={h['clean_city_did_iroas_ci']}  p_cluster={h['clean_city_did_p_cluster']}  p_perm126={h['clean_city_did_p_perm_126']} (rank {h['clean_city_did_perm_rank']})")
    print(f"  Incremental Orders (W9-W16)      : {h['clean_city_did_inc_orders_w9_16']:,.1f}  95%CI={h['clean_city_did_inc_orders_ci']}")
    print(f"  % of 24h Naive GMV Incremental   : ~{h['pct_attributed_incremental_approx']}%")
    print(f"Full 26w Dose-Resp iROAS (excl K21): {h['full_26w_dose_iroas_excl_kol21']}x  95%CI={h['full_26w_dose_iroas_excl_kol21_ci']}")
    print(f"Synthetic Control (W9-W16) iROAS   : {synth['synth_iroas_w9_16']}x (pre-RMSE={synth['pre_rmse_inr_per_city_wk']:,.0f}, weights={synth['weights']})")
    print(f"Adopters-only TWFE (excl K21)      : {h['adopters_only_full_iroas']}x  95%CI={h['adopters_only_full_ci']} | Clean W1-16: {h['adopters_only_clean_w16_iroas']}x")
    print(f"Biased All-1080 Rest TWFE          : {h['biased_all1080_rw_iroas']}x  <-- upward biased! Late Boost jumped +{d['late_boost_prelaunch_w9_16_index_jump_pct']}% in W9-16 BEFORE launch vs +{d['late_noboost_prelaunch_w9_16_index_jump_pct']}% NoBoost")
    print(f"Pre-trend linear slope (W1-W8)     : {d['pre_trend_slope_gmv_per_wk']:+,.2f} INR/wk (p={d['pre_trend_slope_p']})")
    print(f"Placebo DiD (fake W5 launch)       : {d['placebo_w5_gmv_per_city_day']:+,.2f} INR/city-day (p={d['placebo_w5_p']})")
    print(f"Non-Boost spillover (W1-W16)       : {d['nonboost_spillover_gmv_per_rw']:+,.2f} INR/rest-wk (p={d['nonboost_spillover_gmv_p']}), {d['nonboost_spillover_orders_per_rw']:+.3f} ord/rw (p={d['nonboost_spillover_orders_p']})")
    print("\nAdopters-only Heterogeneity — Objective:", results["heterogeneity"]["by_objective"])
    print("Adopters-only Heterogeneity — Rating   :", results["heterogeneity"]["by_rating"])
    print("\nBy City (adopters-only iROAS vs Naive 24h):")
    for r in city_het:
        print(f"  {r['city']:10s} | iROAS={r['iroas']:5.3f}x [{r['lo']:5.3f}, {r['hi']:5.3f}] | Naive={r['naive_roas_24h']:5.3f}x | spend={r['spend_inr']:10,.0f}")
    print("\nBy Cuisine (adopters-only iROAS):")
    for r in cuisine_het:
        print(f"  {r['cuisine']:13s} | iROAS={r['iroas']:5.3f}x [{r['lo']:5.3f}, {r['hi']:5.3f}] | spend={r['spend_inr']:10,.0f}")
    print(f"\nSaved {out_path.relative_to(ROOT_DIR)}")


if __name__ == "__main__":
    main()
