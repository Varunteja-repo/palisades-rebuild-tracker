"""Publish dbt marts for the dashboard (docs/data/*.json) and for BI tools such as Tableau or Power BI (exports/*.csv)."""
import pathlib

import duckdb

ROOT = pathlib.Path(__file__).resolve().parents[1]
MARTS = ["mart_rebuild_monthly", "mart_rebuild_funnel", "mart_rebuild_map", "mart_group_summary", "mart_data_quality"]

con = duckdb.connect(str(ROOT / "data" / "warehouse.duckdb"), read_only=True)
(ROOT / "docs" / "data").mkdir(parents=True, exist_ok=True)
(ROOT / "exports").mkdir(exist_ok=True)
for m in MARTS:
    con.sql(f"COPY main.{m} TO '{ROOT / 'exports' / m}.csv' (HEADER)")
    con.sql(f"COPY main.{m} TO '{ROOT / 'docs' / 'data' / m}.json' (FORMAT json, ARRAY true)")
    print(f"exported {m}")
