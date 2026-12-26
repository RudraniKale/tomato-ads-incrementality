from pathlib import Path
import duckdb

db_path = Path("data/tomato_ads.duckdb")
out_dir = Path("data/cloud_parquet")
out_dir.mkdir(parents=True, exist_ok=True)

con = duckdb.connect(str(db_path), read_only=True)
try:
    tables = [
        r[0]
        for r in con.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'mart' ORDER BY table_name"
        ).fetchall()
    ]
    for t in tables:
        out_file = out_dir / f"{t}.parquet"
        con.execute(
            f"COPY (SELECT * FROM mart.{t}) TO '{out_file.as_posix()}' "
            "(FORMAT parquet, COMPRESSION zstd)"
        )
        mb = out_file.stat().st_size / (1024 * 1024)
        print(f"{t}.parquet -> {mb:.2f} MB")
finally:
    con.close()
