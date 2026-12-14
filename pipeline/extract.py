"""Extract LADBS building permits from the LA Open Data portal (Socrata SODA API) into raw Parquet.

Two datasets, both refreshed weekly by the City:
  submitted  gwh9-jnip  Building Permits Submitted from 2020 to Present
  issued     pi9x-tg5x  Building Permits Issued from 2020 to Present

Usage: python pipeline/extract.py [--limit N]   (--limit caps rows per dataset, for quick tests)
Set SOCRATA_APP_TOKEN to avoid anonymous throttling (optional).
"""
import argparse
import os
import pathlib
import sys
import time

import duckdb
import requests

BASE = "https://data.lacity.org/resource/{id}.csv"
DATASETS = {"submitted": "gwh9-jnip", "issued": "pi9x-tg5x"}
PAGE = 50_000
RAW = pathlib.Path(__file__).resolve().parents[1] / "data" / "raw"


def fetch(name: str, dataset_id: str, limit: int | None) -> int:
    """Page through the dataset in stable :id order and write one Parquet file of raw strings."""
    pages_dir = RAW / f"_{name}_pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    for old in pages_dir.glob("*.csv"):
        old.unlink()
    headers = {"X-App-Token": os.environ["SOCRATA_APP_TOKEN"]} if os.environ.get("SOCRATA_APP_TOKEN") else {}
    offset, rows = 0, 0
    while True:
        size = min(PAGE, limit - offset) if limit else PAGE
        params = {"$limit": size, "$offset": offset, "$order": ":id"}
        for attempt in range(5):
            try:
                r = requests.get(BASE.format(id=dataset_id), params=params, headers=headers, timeout=180)
                if r.status_code == 200:
                    break
            except requests.RequestException:  # timeout or dropped connection: retry like a throttle
                if attempt == 4:
                    raise
            time.sleep(2 ** attempt)  # Socrata throttles anonymous clients; back off and retry
        r.raise_for_status()
        n = r.text.count("\n") - 1  # rough count, header line excluded; quoted newlines are rare in this data
        if n <= 0:
            break
        (pages_dir / f"{offset:09d}.csv").write_text(r.text, encoding="utf-8")
        offset += size
        rows += n
        print(f"  {name}: {offset:,} rows requested", flush=True)
        if n < size or (limit and offset >= limit):
            break
    out = RAW / f"permits_{name}.parquet"
    # all_varchar: keep the raw layer untyped; typing and cleaning happen in dbt staging models
    duckdb.sql(
        f"COPY (SELECT * FROM read_csv('{pages_dir}/*.csv', all_varchar=true, header=true)) "
        f"TO '{out}' (FORMAT parquet)"
    )
    exact = duckdb.sql(f"SELECT count(*) FROM '{out}'").fetchall()[0][0]
    print(f"  {name}: wrote {exact:,} rows -> {out.relative_to(RAW.parents[1])}")
    return exact


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    args = ap.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    for name, dataset_id in DATASETS.items():
        if fetch(name, dataset_id, args.limit) == 0:
            print(f"ERROR: {name} returned no rows", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
