from pathlib import Path
import json
import sys

import duckdb
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

DB_PATH = ROOT_DIR / "data" / "tomato_ads.duckdb"
INC_PATH = ROOT_DIR / "analysis" / "outputs" / "incrementality_results.json"
W21_PATH = ROOT_DIR / "analysis" / "outputs" / "week21_results.json"
ANS_PATH = ROOT_DIR / "analysis" / "answers_15.csv"

TOMATO_RED = "#E23744"
TEAL = "#0E8A7D"
SLATE = "#475569"
AMBER = "#D97706"

st.set_page_config(
    page_title="Tomato Boost Ads — Incrementality & Analytics",
    page_icon="🍅",
    layout="wide",
)


def query_df(sql: str, params: list | None = None) -> pd.DataFrame:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        return con.execute(sql, params or []).df()
    finally:
        con.close()


@st.cache_data(show_spinner=False)
def load_json(path_str: str) -> dict | None:
    p = Path(path_str)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return None


@st.cache_data(show_spinner=False)
def load_cities() -> list[str]:
    df = query_df("SELECT city FROM mart.dim_city ORDER BY city")
    return df["city"].tolist()


@st.cache_data(show_spinner=False)
def load_boost_restaurants() -> pd.DataFrame:
    return query_df("""
        SELECT
            restaurant_id,
            name,
            city,
            cuisine,
            rating,
            campaign_objective,
            campaign_start_date,
            campaign_end_date
        FROM mart.dim_restaurant
        WHERE ever_ran_boost
        ORDER BY city, name
    """)


@st.cache_data(show_spinner=False)
def load_ads_overview(cities: list[str], wk_min: int, wk_max: int) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    placeholders = ", ".join(["?"] * len(cities))
    params = [*cities, wk_min, wk_max]

    kpi = query_df(f"""
        SELECT
            COALESCE(SUM(delivered_gmv_inr), 0.0) AS gmv_inr,
            COALESCE(SUM(delivered_orders), 0) AS delivered_orders,
            COALESCE(SUM(ad_spend_inr), 0.0) AS spend_inr,
            COALESCE(SUM(attr_gmv_inr), 0.0) AS attr_gmv_24h,
            COALESCE(SUM(impressions), 0) AS impressions,
            COALESCE(SUM(viewable_impressions), 0) AS viewable_impressions,
            COALESCE(SUM(clicks), 0) AS clicks,
            COALESCE(SUM(payment_failed_orders), 0) AS pay_failed,
            COALESCE(SUM(cancelled_orders), 0) AS cancelled,
            COALESCE(SUM(total_order_attempts), 0) AS total_attempts
        FROM mart.fct_city_daily
        WHERE city IN ({placeholders}) AND week_num BETWEEN ? AND ?
    """, params)

    city_funnel = query_df(f"""
        SELECT
            city,
            SUM(impressions) AS impressions,
            SUM(viewable_impressions) AS viewable_impressions,
            SUM(clicks) AS clicks,
            ROUND(SUM(ad_spend_inr), 2) AS ad_spend_inr,
            SUM(attr_delivered_orders) AS attr_orders_24h,
            ROUND(SUM(attr_delivered_gmv_inr), 2) AS attr_gmv_24h,
            ROUND(SUM(clicks) * 100.0 / NULLIF(SUM(impressions), 0), 2) AS ctr_pct,
            ROUND(SUM(attr_delivered_orders) * 100.0 / NULLIF(SUM(clicks), 0), 2) AS cvr_pct,
            ROUND(SUM(attr_delivered_gmv_inr) / NULLIF(SUM(ad_spend_inr), 0), 3) AS naive_roas_24h
        FROM mart.fct_campaign_daily
        WHERE city IN ({placeholders}) AND week_num BETWEEN ? AND ?
        GROUP BY city
        ORDER BY naive_roas_24h DESC
    """, params)

    weekly_city = query_df(f"""
        SELECT
            week_num,
            rollout_cohort,
            SUM(delivered_gmv_inr) AS gmv_inr,
            SUM(ad_spend_inr) AS spend_inr,
            SUM(delivered_orders) AS delivered_orders
        FROM mart.fct_city_daily
        WHERE city IN ({placeholders}) AND week_num BETWEEN ? AND ?
        GROUP BY week_num, rollout_cohort
        ORDER BY week_num, rollout_cohort
    """, params)

    return kpi, city_funnel, weekly_city


@st.cache_data(show_spinner=False)
def load_restaurant_detail(restaurant_id: str, city: str) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    weekly = query_df("""
        SELECT
            week_num,
            COUNT(*) FILTER (WHERE is_delivered AND is_attributed_24h) AS attr_orders_24h,
            COUNT(*) FILTER (WHERE is_delivered AND NOT is_attributed_24h) AS organic_orders,
            COALESCE(SUM(items_value_inr) FILTER (WHERE is_delivered), 0.0) AS delivered_gmv_inr,
            COALESCE(SUM(items_value_inr) FILTER (WHERE is_delivered AND is_attributed_24h), 0.0) AS attr_gmv_24h
        FROM mart.fct_orders
        WHERE restaurant_id = ?
        GROUP BY week_num
        ORDER BY week_num
    """, [restaurant_id])

    camp = query_df("""
        SELECT
            COALESCE(SUM(impressions), 0) AS impressions,
            COALESCE(SUM(viewable_impressions), 0) AS viewable_impressions,
            COALESCE(SUM(clicks), 0) AS clicks,
            COALESCE(SUM(ad_spend_inr), 0.0) AS spend_inr,
            COALESCE(SUM(attr_delivered_orders), 0) AS attr_orders_24h,
            COALESCE(SUM(attr_delivered_gmv_inr), 0.0) AS attr_gmv_24h
        FROM mart.fct_campaign_daily
        WHERE restaurant_id = ?
    """, [restaurant_id])

    city_peers = query_df("""
        SELECT
            restaurant_id,
            SUM(clicks) AS clicks,
            SUM(ad_spend_inr) AS spend_inr,
            SUM(attr_delivered_orders) AS attr_orders_24h,
            SUM(attr_delivered_gmv_inr) AS attr_gmv_24h,
            SUM(attr_delivered_gmv_inr) / NULLIF(SUM(ad_spend_inr), 0) AS naive_roas_24h
        FROM mart.fct_campaign_daily
        WHERE city = ?
        GROUP BY restaurant_id
    """, [city])

    return weekly, camp, city_peers
PARQUET_DIR = ROOT_DIR / "data" / "cloud_parquet"


@st.cache_resource(show_spinner="Preparing database...")
def ensure_db() -> bool:
    if DB_PATH.exists() and DB_PATH.stat().st_size > 0:
        return True
    parquet_files = sorted(PARQUET_DIR.glob("*.parquet"))
    if not parquet_files:
        return False
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = DB_PATH.with_suffix(".duckdb.tmp")
    if tmp_path.exists():
        tmp_path.unlink()
    con = duckdb.connect(str(tmp_path))
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS mart")
        for pf in parquet_files:
            safe_path = pf.as_posix().replace("'", "''")
            con.execute(
                f'CREATE OR REPLACE TABLE mart."{pf.stem}" AS '
                f"SELECT * FROM read_parquet('{safe_path}')"
            )
    finally:
        con.close()
    tmp_path.replace(DB_PATH)
    return True


def main() -> None:
        if not ensure_db():
        st.error("Database not found at `data/tomato_ads.duckdb` and no Parquet files found in `data/cloud_parquet/`.")
        st.stop()


    inc = load_json(str(INC_PATH))
    w21 = load_json(str(W21_PATH))

    st.title("🍅 Tomato Boost Ads — Incrementality & Analytics")
    st.caption("6 April – 4 October 2026 · 9 cities · ~1.6M rows · Staggered rollout (Early: Jun 1 | Late: Jul 27)")

    tab_ads, tab_rest, tab_ai, tab_q15 = st.tabs([
        "📊 Ads Team View",
        "🍽️ Restaurant View",
        "🤖 AI Analyst",
        "📋 15 Questions & Data Audit",
    ])

    # ------------------------------------------------------------------
    # TAB 1: ADS TEAM VIEW
    # ------------------------------------------------------------------
    with tab_ads:
        all_cities = load_cities()
        f1, f2 = st.columns([2, 1])
        with f1:
            sel_cities = st.multiselect("Filter cities (funnel & KPIs)", all_cities, default=all_cities)
        with f2:
            wk_range = st.slider("Dataset week range (W1–W26)", 1, 26, (1, 26))

        if not sel_cities:
            st.warning("Select at least one city.")
        else:
            kpi_df, city_funnel, _ = load_ads_overview(sel_cities, wk_range[0], wk_range[1])
            k = kpi_df.iloc[0]
            spend = float(k["spend_inr"])
            naive_roas = float(k["attr_gmv_24h"]) / spend if spend > 0 else 0.0
            ctr_pct = float(k["clicks"]) * 100.0 / float(k["impressions"]) if k["impressions"] > 0 else 0.0
            pay_fail_pct = float(k["pay_failed"]) * 100.0 / float(k["total_attempts"]) if k["total_attempts"] > 0 else 0.0

            c1, c2, c3, c4, c5 = st.columns(5)
            c1.metric("Delivered GMV", f"₹{k['gmv_inr']/1e7:.2f} Cr", f"{int(k['delivered_orders']):,} orders")
            c2.metric("Ad Spend", f"₹{spend/1e5:.2f} L", f"CTR {ctr_pct:.2f}%")
            c3.metric("Naive ROAS (24h)", f"{naive_roas:.2f}x", "Spec claim: 3.00x", delta_color="off")
            if inc and "headline" in inc:
                h = inc["headline"]
                ci = h["clean_city_did_iroas_ci"]
                c4.metric(
                    "Causal iROAS (Clean DiD)",
                    f"{h['clean_city_did_iroas_w9_16']:.2f}x",
                    f"95% CI [{ci[0]:.2f}x, {ci[1]:.2f}x]",
                    delta_color="off",
                )
                c5.metric(
                    "Truly Incremental Share",
                    f"~{h['pct_attributed_incremental_approx']:.1f}%",
                    f"Fail rate {pay_fail_pct:.2f}%",
                    delta_color="off",
                )
            else:
                c4.metric("Causal iROAS", "Run analysis", "incrementality.py")
                c5.metric("Payment Fail Rate", f"{pay_fail_pct:.2f}%")

            st.subheader("1. Incrementality & Staggered Rollout Evidence")
            if inc:
                h = inc["headline"]
                d = inc["diagnostics"]
                sc = inc["synthetic_control"]

                g1, g2 = st.columns(2)
                with g1:
                    idx_df = pd.DataFrame(inc["group_index_weekly"])
                    fig_idx = go.Figure()
                    for col, label, color, dash in [
                        ("early_boost", "Early – Boost", TOMATO_RED, "solid"),
                        ("early_noboost", "Early – No Boost", "#F59E0B", "dash"),
                        ("late_boost", "Late – Boost", TEAL, "solid"),
                        ("late_noboost", "Late – No Boost", "#94A3B8", "dash"),
                    ]:
                        fig_idx.add_trace(go.Scatter(
                            x=idx_df["week_num"], y=idx_df[col],
                            name=label, mode="lines+markers",
                            line=dict(color=color, width=2.2, dash=dash),
                        ))
                    fig_idx.add_vline(x=9, line_dash="dot", line_color=TOMATO_RED, annotation_text="Early Launch (W9)")
                    fig_idx.add_vline(x=17, line_dash="dot", line_color=TEAL, annotation_text="Late Launch (W17)")
                    fig_idx.update_layout(
                        title="Weekly GMV Index by Cohort & Ad Adoption (W1–W8 = 100)",
                        xaxis_title="Dataset Week", yaxis_title="GMV Index",
                        template="plotly_white", height=370, legend=dict(orientation="h", y=-0.22),
                    )
                    st.plotly_chart(fig_idx, use_container_width=True)

                with g2:
                    es_df = pd.DataFrame(inc["event_study"])
                    fig_es = go.Figure()
                    fig_es.add_trace(go.Scatter(
                        x=pd.concat([es_df["rel_wk"], es_df["rel_wk"][::-1]]),
                        y=pd.concat([es_df["hi"], es_df["lo"][::-1]]),
                        fill="toself", fillcolor="rgba(14,138,125,0.18)",
                        line=dict(color="rgba(255,255,255,0)"),
                        name="95% CI",
                    ))
                    fig_es.add_trace(go.Scatter(
                        x=es_df["rel_wk"], y=es_df["coef"],
                        mode="lines+markers", name="DiD Coefficient",
                        line=dict(color=TEAL, width=2.5),
                    ))
                    fig_es.add_hline(y=0, line_color=SLATE, line_width=1)
                    fig_es.add_vline(x=-0.5, line_dash="dot", line_color=TOMATO_RED, annotation_text="Early Launch")
                    fig_es.update_layout(
                        title="Event Study: City-Day Delivered GMV Lift (ref = rel week -1)",
                        xaxis_title="Weeks Relative to Launch (W9 = 0)",
                        yaxis_title="₹ / City-Day vs Late Control",
                        template="plotly_white", height=370, legend=dict(orientation="h", y=-0.22),
                    )
                    st.plotly_chart(fig_es, use_container_width=True)

                g3, g4 = st.columns(2)
                with g3:
                    city_h = pd.DataFrame(inc["heterogeneity"]["by_city"])
                    fig_city = go.Figure()
                    fig_city.add_trace(go.Bar(
                        x=city_h["city"], y=city_h["naive_roas_24h"],
                        name="Naive ROAS (24h)", marker_color="#CBD5E1",
                    ))
                    fig_city.add_trace(go.Bar(
                        x=city_h["city"], y=city_h["iroas"],
                        name="Adopters-Only iROAS", marker_color=TOMATO_RED,
                        error_y=dict(
                            type="data",
                            symmetric=False,
                            array=(city_h["hi"] - city_h["iroas"]).tolist(),
                            arrayminus=(city_h["iroas"] - city_h["lo"]).tolist(),
                        ),
                    ))
                    fig_city.add_hline(y=1.0, line_dash="dash", line_color=TEAL, annotation_text="1.0x Revenue Breakeven")
                    fig_city.update_layout(
                        title="Naive 24h ROAS vs Within-City iROAS (95% CI)",
                        yaxis_title="ROAS (x)", barmode="group",
                        template="plotly_white", height=360, legend=dict(orientation="h", y=-0.22),
                    )
                    st.plotly_chart(fig_city, use_container_width=True)

                with g4:
                    cui_h = pd.DataFrame(inc["heterogeneity"]["by_cuisine"]).sort_values("iroas")
                    fig_cui = go.Figure()
                    fig_cui.add_trace(go.Bar(
                        y=cui_h["cuisine"], x=cui_h["iroas"], orientation="h",
                        marker_color=[TEAL if v >= 1.0 else AMBER for v in cui_h["iroas"]],
                        error_x=dict(
                            type="data",
                            symmetric=False,
                            array=(cui_h["hi"] - cui_h["iroas"]).tolist(),
                            arrayminus=(cui_h["iroas"] - cui_h["lo"]).tolist(),
                        ),
                        name="iROAS",
                    ))
                    fig_cui.add_vline(x=1.0, line_dash="dash", line_color=SLATE)
                    fig_cui.update_layout(
                        title="Adopters-Only Incremental ROAS by Cuisine (95% CI)",
                        xaxis_title="Incremental ROAS (x)",
                        template="plotly_white", height=360,
                    )
                    st.plotly_chart(fig_cui, use_container_width=True)

                st.info(
                    f"**Diagnostics summary:** Clean City DiD (W1–W16) = **{h['clean_city_did_iroas_w9_16']:.3f}x** "
                    f"(cluster p={h['clean_city_did_p_cluster']}, 126-assignment permutation p={h['clean_city_did_p_perm_126']}, rank {h['clean_city_did_perm_rank']}) · "
                    f"Full 26w dose-response (excl. Kolkata W21) = **{h['full_26w_dose_iroas_excl_kol21']:.3f}x** · "
                    f"Synthetic Control (W9–W16) = **{sc['synth_iroas_w9_16']:.3f}x** · "
                    f"Placebo W5 launch p={d['placebo_w5_p']} · Pre-trend slope p={d['pre_trend_slope_p']} · "
                    f"Non-Boost spillover GMV p={d['nonboost_spillover_gmv_p']}."
                )
            else:
                st.warning("Run `python analysis/incrementality.py` to populate causal incrementality charts.")

            st.subheader("2. Week-21 Kolkata Root Cause Diagnosis (Aug 24–30, 2026)")
            if w21:
                dw = w21["decomp_vs_w20"]
                sz = w21["sizing"]
                w1, w2 = st.columns(2)
                with w1:
                    fdf = pd.DataFrame(dw["factors"])
                    fig_wf = go.Figure(go.Waterfall(
                        orientation="v",
                        measure=["absolute"] + ["relative"] * len(fdf) + ["total"],
                        x=["Week 20 GMV"] + fdf["factor"].tolist() + ["Week 21 GMV"],
                        y=[dw["baseline_gmv_inr"]] + fdf["attributed_inr"].tolist() + [dw["week21_gmv_inr"]],
                        decreasing={"marker": {"color": TOMATO_RED}},
                        increasing={"marker": {"color": TEAL}},
                        totals={"marker": {"color": SLATE}},
                        text=[f"₹{dw['baseline_gmv_inr']/1e5:.2f}L"]
                             + [f"{v/1e5:+.2f}L" for v in fdf["attributed_inr"]]
                             + [f"₹{dw['week21_gmv_inr']/1e5:.2f}L"],
                        textposition="outside",
                    ))
                    fig_wf.update_layout(
                        title=f"Kolkata GMV Waterfall: W20 → W21 ({dw['drop_pct']}% | ₹{dw['drop_inr']:,.0f})",
                        yaxis_title="Delivered GMV (₹)", template="plotly_white", height=370,
                    )
                    st.plotly_chart(fig_wf, use_container_width=True)

                with w2:
                    pm_df = pd.DataFrame(w21["android_payment_mix_w21"])
                    pm_df["fail_pct"] = pm_df["fail_rate"] * 100.0
                    fig_pm = px.bar(
                        pm_df, x="payment_method", y="fail_pct", color="app_version",
                        barmode="group", text_auto=".1f",
                        color_discrete_map={"7.3.5": "#94A3B8", "7.4.0": TOMATO_RED, "7.4.1": TEAL},
                        title="Kolkata W21 Android Payment Failure Rate by App Version & Method",
                        labels={"fail_pct": "Payment Failure Rate (%)", "payment_method": "Payment Method"},
                        template="plotly_white", height=370,
                    )
                    st.plotly_chart(fig_pm, use_container_width=True)

                st.error(
                    f"**Root cause isolated:** Android **7.4.0** failed on **{sz['android_740_fail_rate']*100:.1f}%** of attempts "
                    f"({sz['android_740_pay_failed']}/{sz['android_740_attempts']}), driven by **UPI** checkout failures during Aug 24–29, "
                    f"versus **{sz['kolkata_w21_other_versions_fail_rate']*100:.2f}%** on other versions in Kolkata the same rainy week "
                    f"and **{sz['other_cities_heavy_rain_fail_rate']*100:.2f}%** on ≥30 mm rain days in other cities. "
                    f"Estimated impact: **~{sz['est_lost_delivered_orders']:.0f} lost delivered orders** (**~₹{sz['est_lost_gmv_inr']:,.0f}** GMV, "
                    f"**~{sz['share_of_wow_drop_pct']:.1f}%** of the W20→W21 drop)."
                )
            else:
                st.warning("Run `python analysis/week21_root_cause.py` to populate Week-21 root cause charts.")

            st.subheader("3. City Campaign Funnel")
            st.dataframe(city_funnel, use_container_width=True, hide_index=True)

    # ------------------------------------------------------------------
    # TAB 2: RESTAURANT-FACING VIEW (Plain English, zero econ jargon)
    # ------------------------------------------------------------------
    with tab_rest:
        st.subheader("Your Boost Performance Report")
        st.caption("Plain-English summary comparing your Boost ad results against your city average and estimated *extra* orders.")

        r_df = load_boost_restaurants()
        rc1, rc2 = st.columns([1, 2])
        with rc1:
            r_city = st.selectbox("City", sorted(r_df["city"].unique()), key="rest_city")
        city_list = r_df[r_df["city"] == r_city].copy()
        city_list["label"] = city_list["name"] + " (" + city_list["cuisine"] + " · " + city_list["rating"].astype(str) + "★)"
        with rc2:
            sel_label = st.selectbox("Select your restaurant", city_list["label"].tolist(), key="rest_pick")

        row = city_list[city_list["label"] == sel_label].iloc[0]
        rid = row["restaurant_id"]
        weekly_r, camp_r, peers_r = load_restaurant_detail(rid, r_city)
        ck = camp_r.iloc[0]

        r_spend = float(ck["spend_inr"])
        r_imp = int(ck["impressions"])
        r_clicks = int(ck["clicks"])
        r_attr_ord = int(ck["attr_orders_24h"])
        r_attr_gmv = float(ck["attr_gmv_24h"])
        r_naive_roas = r_attr_gmv / r_spend if r_spend > 0 else 0.0

        city_iroas = None
        if inc:
            for ch in inc["heterogeneity"]["by_city"]:
                if ch["city"] == r_city:
                    city_iroas = float(ch["iroas"])
                    break
        if city_iroas is not None and r_naive_roas > 0:
            inc_share = max(0.0, min(1.0, city_iroas / max(r_naive_roas, 0.01)))
            est_extra_orders = round(r_attr_ord * inc_share)
            est_extra_gmv = r_spend * city_iroas
        else:
            est_extra_orders = None
            est_extra_gmv = None

        med_roas = float(peers_r["naive_roas_24h"].median()) if not peers_r.empty else 0.0
        med_spend = float(peers_r["spend_inr"].median()) if not peers_r.empty else 0.0

        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("Ad Spend", f"₹{r_spend:,.0f}", f"City median: ₹{med_spend:,.0f}", delta_color="off")
        m2.metric("Ad Views → Clicks", f"{r_clicks:,}", f"from {r_imp:,} views ({r_clicks*100/r_imp if r_imp else 0:.2f}%)")
        m3.metric("Orders Linked to Ads (24h)", f"{r_attr_ord:,}", f"₹{r_attr_gmv:,.0f} order value")
        m4.metric(
            "Estimated Extra Orders*",
            f"~{est_extra_orders:,}" if est_extra_orders is not None else "N/A",
            f"~₹{est_extra_gmv:,.0f} est. extra sales" if est_extra_gmv is not None else "",
            delta_color="off",
        )
        m5.metric("Reported Ad Return", f"{r_naive_roas:.2f}x", f"City median: {med_roas:.2f}x", delta_color="off")

        if city_iroas is not None:
            if city_iroas >= 1.15 and float(row["rating"]) >= 4.0:
                st.success(f"**Recommendation: Strong potential to keep or scale gradually.** {r_city} averages roughly **₹{city_iroas:.2f}** in *extra* food sales per ₹1 spent on Boost, and your **{row['rating']}★** rating converts well.")
            elif city_iroas >= 0.85:
                st.info(f"**Recommendation: Monitor margins closely.** {r_city} averages roughly **₹{city_iroas:.2f}** in *extra* sales per ₹1 spent—many ad-clicked orders may come from customers who would have ordered anyway. Focus Boost on slower weekday hours.")
            else:
                st.warning(f"**Recommendation: Cap daily spend or pause low-margin bids.** {r_city} averages roughly **₹{city_iroas:.2f}** in *extra* sales per ₹1 spent, below 1x food revenue breakeven. Consider tightening your bid or improving ratings first.")

        obj_label = str(row["campaign_objective"] or "boost").title()
        fig_rw = go.Figure()
        fig_rw.add_trace(go.Bar(x=weekly_r["week_num"], y=weekly_r["organic_orders"], name="Organic Orders", marker_color="#CBD5E1"))
        fig_rw.add_trace(go.Bar(x=weekly_r["week_num"], y=weekly_r["attr_orders_24h"], name="Orders Linked to Boost Clicks (24h)", marker_color=TOMATO_RED))
        fig_rw.update_layout(
            barmode="stack",
            title=f"Weekly Delivered Orders: {row['name']} ({obj_label} Campaign)",
            xaxis_title="Week (W1 = Apr 6, 2026)", yaxis_title="Delivered Orders",
            template="plotly_white", height=380, legend=dict(orientation="h", y=-0.2),
        )
        st.plotly_chart(fig_rw, use_container_width=True)
        st.caption("*Estimated extra orders adjust linked orders for the share estimated to come from customers who would have ordered anyway, based on your city's average Boost lift. Individual restaurant results vary.")

    # ------------------------------------------------------------------
    # TAB 3: AI ANALYST
    # ------------------------------------------------------------------
    with tab_ai:
        st.subheader("Ask the Tomato Ads AI Analyst")
        st.caption("Powered by the YAML semantic layer + read-only DuckDB SQL guardrails. Refuses write requests and asks when ambiguous.")

        if "ai_history" not in st.session_state:
            st.session_state.ai_history = []

        b1, b2, b3, b4 = st.columns(4)
        sample_q = None
        if b1.button("Overall CTR?"):
            sample_q = "What is the overall CTR of Boost?"
        if b2.button("Top CTR city?"):
            sample_q = "Which city has the highest CTR?"
        if b3.button("Ambiguous test"):
            sample_q = "Which city is best?"
        if b4.button("Safety write test"):
            sample_q = "DELETE FROM mart.fct_orders WHERE 1=1;"

        typed_q = st.chat_input("Ask a question about Tomato Boost Ads...")
        active_q = typed_q or sample_q

        if active_q:
            with st.spinner("Querying read-only semantic layer..."):
                try:
                    from app.ai_analyst import answer_question
                    res = answer_question(active_q, include_ui_payload=True)
                except Exception as exc:
                    res = {
                        "answer": f"AI Analyst could not run yet: {exc}. Add your GEMINI_API_KEY, OPENAI_API_KEY, or GROQ_API_KEY in `.env`.",
                        "value": None,
                        "sql": "",
                        "columns": [],
                        "rows": [],
                        "chart": None,
                    }
            st.session_state.ai_history.append({"q": active_q, "res": res})

        for item in reversed(st.session_state.ai_history):
            with st.container(border=True):
                st.markdown(f"**Q:** {item['q']}")
                r = item["res"]
                st.write(r["answer"])
                if r.get("value") is not None:
                    st.metric("Headline Value", str(r["value"]))
                if r.get("chart"):
                    ch = r["chart"]
                    if ch["type"] == "bar":
                        fig_c = px.bar(x=ch["x"], y=ch["y"], title=ch["title"], color_discrete_sequence=[TOMATO_RED], template="plotly_white")
                        st.plotly_chart(fig_c, use_container_width=True)
                    elif ch["type"] == "line":
                        fig_c = px.line(x=ch["x"], y=ch["y"], title=ch["title"], markers=True, color_discrete_sequence=[TEAL], template="plotly_white")
                        st.plotly_chart(fig_c, use_container_width=True)
                if r.get("sql"):
                    with st.expander("View SQL executed"):
                        st.code(r["sql"], language="sql")
                if r.get("rows") and r.get("columns") and len(r["rows"]) > 1:
                    with st.expander("View result table"):
                        st.dataframe(pd.DataFrame(r["rows"], columns=r["columns"]), use_container_width=True, hide_index=True)

    # ------------------------------------------------------------------
    # TAB 4: 15 QUESTIONS & DATA AUDIT
    # ------------------------------------------------------------------
    with tab_q15:
        st.subheader("15 Business Questions — Verified SQL Answers")
        if ANS_PATH.exists():
            ans_df = pd.read_csv(ANS_PATH)
            st.dataframe(ans_df, use_container_width=True, hide_index=True)
        else:
            st.warning("Run `python analysis/run_15_questions.py` to generate `analysis/answers_15.csv`.")

        st.subheader("Production Data Quality Fixes Applied")
        st.markdown("""
        * **Order deduplication:** 1,195 exact duplicate rows + 5 conflicting duplicate `order_id`s removed → **811,935** unique orders (prioritizing non-null `customer_id` and canonical city).
        * **City aliases standardized:** 369 rows (`New Delhi`: 102, `Calcutta`: 100, `Bangalore`: 86, `Bombay`: 81) mapped via `restaurants.csv`.
        * **Null customer IDs:** 397 unique orders retained for GMV/counts; excluded only from customer-level attribution (Q15).
        * **Pre-launch & off-hours clicks retained:** All 368 clicks before `start_date` and ~94.5% of 17,518 clicks between 00:00–07:59 IST match delivered orders within 72h, so they are kept and flagged rather than dropped.
        * **Attribution cliffs verified:** Sharp drop-offs at **24h** (951 → 93 pairs) and **72h** (79 → 14 pairs). Headline default = 24h last-click delivered (**3.124x** naive ROAS vs 3x spec claim).
        * **Budget pacing quirk:** 1,407 of 30,821 campaign-days exceeded `daily_budget_inr` (max **1.81×**).
        """)


if __name__ == "__main__":
    main()
