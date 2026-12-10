"""Compare public table metadata with the existing DuckDB profile. Only public aggregates are requested.

Optional dependency: google-cloud-bigquery and authorized application-default credentials.
Run from the repository root after scripts/profile_ga4.py.
"""
import argparse
import csv
from collections import Counter
from datetime import datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from google.cloud import bigquery

from profile_ga4 import write_csv

SOURCE = "bigquery-public-data.ga4_obfuscated_sample_ecommerce"
OUT = Path("outputs/assessment")


def source_paths(fields, prefix=""):
    for f in fields:
        path = prefix + f.name
        yield path, (f.field_type, f.mode == "REPEATED")
        yield from source_paths(f.fields, path + ".")


def local_paths(fields, prefix=""):
    types = {pa.string(): "STRING", pa.int64(): "INTEGER", pa.float64(): "FLOAT"}
    for f in fields:
        path = prefix + f.name
        t = f.type
        repeated = pa.types.is_list(t) or pa.types.is_large_list(t)
        if repeated:
            t = t.value_type
        struct = pa.types.is_struct(t)
        yield path, ("RECORD" if struct else types.get(t, str(t)), repeated)
        if struct:
            yield from local_paths(t, path + ".")


def compare_event_counts(client):
    sql = """
        SELECT _TABLE_SUFFIX AS shard, event_name, COUNT(*) AS events
        FROM `bigquery-public-data.ga4_obfuscated_sample_ecommerce.events_*`
        WHERE _TABLE_SUFFIX BETWEEN '20201101' AND '20210131'
        GROUP BY shard, event_name
    """
    cap = 1024**3
    dry = client.query(sql, job_config=bigquery.QueryJobConfig(dry_run=True, use_query_cache=False))
    if dry.total_bytes_processed > cap:
        raise RuntimeError(f"Dry-run estimate {dry.total_bytes_processed} exceeds the 1 GiB cap")
    job = client.query(sql, job_config=bigquery.QueryJobConfig(maximum_bytes_billed=cap))
    public = {(datetime.strptime(r.shard, "%Y%m%d").date().isoformat(), r.event_name): r.events
              for r in job.result()}
    with open("outputs/data_profile/daily_events.csv") as f:
        local = {(r["day"], r["name"]): int(r["events"]) for r in csv.DictReader(f)}
    rows = []
    for day, event in sorted(public.keys() | local.keys()):
        bq, extract = public.get((day, event), 0), local.get((day, event), 0)
        rows.append((day, event, bq, extract, extract - bq))
    write_csv(OUT, "public_event_reconciliation",
              ["date", "event_name", "public_events", "local_events", "local_minus_public"], rows)
    print(f"{len(rows)} date/event cells, {sum(r[-1] != 0 for r in rows)} differences, "
          f"{job.total_bytes_billed} bytes billed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event-counts", action="store_true",
                        help="Also run a public aggregate query capped at 1 GiB billed")
    args = parser.parse_args()
    client = bigquery.Client()
    with open("outputs/data_profile/daily.csv") as f:
        local_counts = {r["day"]: int(r["events"]) for r in csv.DictReader(f)}
    local_schema = dict(local_paths(pq.read_schema("data/ga4_events.parquet")))
    source_counts = {}
    variants = Counter()
    tables = sorted(t.table_id for t in client.list_tables(SOURCE))
    for name in tables:
        if not (name.startswith("events_") and name[7:].isdigit() and len(name) == 15):
            continue
        day = datetime.strptime(name[7:], "%Y%m%d").date().isoformat()
        table = client.get_table(f"{SOURCE}.{name}")
        source_counts[day] = table.num_rows
        public = dict(source_paths(table.schema))
        for path in public.keys() | local_schema.keys():
            variants[(path, *public.get(path, ("ABSENT", False)))] += 1
    if not source_counts:
        raise RuntimeError("No public daily table metadata returned")
    rows = []
    for day in sorted(source_counts.keys() | local_counts.keys()):
        bq, local = source_counts.get(day), local_counts.get(day)
        delta = local - bq if local is not None and bq is not None else None
        rows.append((day, bq, local, delta))
    schema = []
    for (path, bq, repeated), days in sorted(variants.items()):
        local, local_repeated = local_schema.get(path, ("ABSENT", False))
        schema.append((path, bq, repeated, days, local, local_repeated,
                       bq == local and repeated == local_repeated))
    write_csv(OUT, "public_daily_reconciliation",
              ["date", "public_table_rows", "local_event_date_rows", "local_minus_public"], rows)
    write_csv(OUT, "public_schema_reconciliation",
              ["field_path", "public_type", "public_repeated", "table_days", "local_type",
               "local_repeated", "same_type_and_repetition"], schema)
    print(f"{len(source_counts)} public daily tables, {sum(source_counts.values())} rows, "
          f"{sum(r[-1] != 0 for r in rows)} daily count differences, "
          f"{sum(not r[-1] for r in schema)} schema differences")
    if args.event_counts:
        compare_event_counts(client)


if __name__ == "__main__":
    main()
