from pathlib import Path
import os
import sys
import time
import duckdb

ROOT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = ROOT_DIR / "data" / "tomato_ads.duckdb"
SQL_FILES = [
    ROOT_DIR / "sql" / "01_staging.sql",
    ROOT_DIR / "sql" / "02_marts.sql",
]
TEST_FILE = ROOT_DIR / "sql" / "03_tests.sql"


def main() -> None:
    os.chdir(ROOT_DIR)
    t0 = time.time()

    if DB_PATH.exists():
        DB_PATH.unlink()

    con = duckdb.connect(str(DB_PATH))
    try:
        for sql_path in SQL_FILES:
            print(f"Running {sql_path.relative_to(ROOT_DIR)} ...")
            con.execute(sql_path.read_text(encoding="utf-8"))

        print("\nRow counts:")
        tables = [
            "stg.restaurants",
            "stg.campaigns",
            "stg.calendar",
            "stg.sessions",
            "stg.ad_impressions",
            "stg.ad_clicks",
            "stg.orders",
            "mart.dim_city",
            "mart.dim_date",
            "mart.dim_calendar",
            "mart.dim_restaurant",
            "mart.dim_campaign",
            "mart.fct_orders",
            "mart.fct_campaign_daily",
            "mart.fct_city_daily",
        ]
        for tbl in tables:
            cnt = con.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            print(f"  {tbl:28s}: {cnt:,}")

        print("\nRunning 15 data quality tests ...")
        failures = con.execute(TEST_FILE.read_text(encoding="utf-8")).fetchall()
        if failures:
            print("FAIL:")
            for name, count in failures:
                print(f"  - {name}: {count} failing row(s)")
            sys.exit(1)
        print("PASS: All 15 data quality tests returned 0 failures.")

        summary = con.execute("""
            SELECT
                SUM(delivered_gmv_inr) AS gmv_delivered,
                SUM(ad_spend_inr) AS spend,
                SUM(attr_gmv_inr) / NULLIF(SUM(ad_spend_inr), 0) AS naive_roas_24h,
                SUM(attr_gmv_72h_inr) / NULLIF(SUM(ad_spend_inr), 0) AS naive_roas_72h
            FROM mart.fct_city_daily
        """).fetchone()
        print("\nQuick sanity check:")
        print(f"  Delivered GMV (INR) : {summary[0]:,.2f}")
        print(f"  Total Ad Spend (INR): {summary[1]:,.2f}")
        print(f"  Naive ROAS (24h)    : {summary[2]:.3f}x")
        print(f"  Naive ROAS (72h)    : {summary[3]:.3f}x")
    finally:
        con.close()

    size_mb = DB_PATH.stat().st_size / (1024 * 1024)
    print(f"\nBuilt {DB_PATH.relative_to(ROOT_DIR)} in {time.time() - t0:.1f}s ({size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
