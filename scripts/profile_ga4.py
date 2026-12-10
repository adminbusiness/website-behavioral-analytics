"""Profile the local GA4 export with DuckDB."""
import argparse
from contextlib import contextmanager
import hashlib
import csv
import re
from pathlib import Path
import tempfile

import duckdb

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "ga4_events.parquet"
PROFILE = ROOT / "outputs" / "data_profile"
REFERENCE = ROOT / "outputs" / "reference"
FINGERPRINTS = ("file_metadata", "schema", "daily_events")


@contextmanager
def scratch_database():
    with tempfile.TemporaryDirectory(prefix="ga4-") as directory:
        config = {"threads": 1, "memory_limit": "5GB", "preserve_insertion_order": False}
        with duckdb.connect(str(Path(directory) / "stage.db"), config=config) as db:
            yield db


def verify_digest(source):
    if not source.is_file():
        raise FileNotFoundError(f"GA4 export missing at {source}. Pass --source PATH.")
    with source.open("rb") as file:
        digest = hashlib.sha256()
        for chunk in iter(lambda: file.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    with (REFERENCE / "source_verification.csv").open(newline="") as file:
        expected = next(csv.DictReader(file))["sha256"]
    if digest.hexdigest() != expected:
        raise ValueError(f"{source} differs from the frozen source SHA-256 in {REFERENCE}.")
    return expected


def compare_fingerprint(db, query, params, name):
    """Compare by value and multiplicity, treating NULLs as equal."""
    db.execute("CREATE OR REPLACE TEMP TABLE fingerprint AS SELECT * FROM (" + query + ")", params)
    mismatch = db.execute("""
        WITH ref AS (SELECT * FROM read_csv_auto(?, all_varchar=true)),
             actual AS (SELECT COLUMNS(*)::VARCHAR FROM fingerprint)
        SELECT EXISTS (SELECT * FROM actual EXCEPT ALL SELECT * FROM ref)
            OR EXISTS (SELECT * FROM ref EXCEPT ALL SELECT * FROM actual)
    """, [str(REFERENCE / f"{name}.csv")]).fetchone()[0]
    if mismatch:
        raise ValueError(f"Source differs from frozen reference evidence in {name}")


def stage(db, source):
    db.execute("CREATE TABLE raw AS SELECT * FROM read_parquet(?, file_row_number=true)", [str(source)])


def prepare(db):
    # Keep one row per event. Duplicate key handling is audited separately.
    params = {
        "sid": ("ga_session_id", "int_value"),
        "snum": ("ga_session_number", "int_value"),
        "et": ("engagement_time_msec", "int_value"),
        "flag_s": ("session_engaged", "string_value"),
        "flag_i": ("session_engaged", "int_value"),
        "tx_param_s": ("transaction_id", "string_value"),
        "tx_param_i": ("transaction_id", "int_value"),
        "currency": ("currency", "string_value"),
    }
    extract = ", ".join(
        f"list_extract(list_filter(event_params, p -> p.key='{key}'), 1).value.{slot} AS {name}"
        for name, (key, slot) in params.items()
    )
    db.execute(f"""
        CREATE TABLE ev AS
        SELECT file_row_number AS rn, event_timestamp AS ts, event_name AS name,
               try_strptime(event_date, '%Y%m%d')::DATE AS day,
               nullif(trim(user_pseudo_id),'') AS uid,
               event_previous_timestamp AS prev, user_first_touch_timestamp AS ft,
               ecommerce.transaction_id AS tx, ecommerce.purchase_revenue_in_usd AS usd,
               ecommerce.purchase_revenue AS revenue, event_value_in_usd AS event_usd,
               len(items) AS item_count, device.category AS device_type,
               traffic_source.medium AS medium, geo.continent AS continent,
               list_extract(list_filter(event_params, p -> p.key='page_location'), 1).value.string_value AS location,
               {extract}
        FROM raw
    """)
    db.execute("""
        CREATE TABLE sessions AS
        SELECT uid,sid,min(ts) AS start_ts,max(ts) AS end_ts,count(*) AS events,
            count(*) FILTER (name='session_start') AS starts,
            count(*) FILTER (name='first_visit') AS firsts,
            count(*) FILTER (name='page_view') AS views,
            count(*) FILTER (name='purchase') AS buys,
            min(ts) FILTER (name='purchase') AS first_buy,
            count(*) FILTER (name='user_engagement') AS eng_events,
            count(et) AS timed,sum(et) AS ms,
            bool_or(coalesce(flag_s,flag_i::VARCHAR)='1') AS flagged,
            count(coalesce(flag_s,flag_i::VARCHAR)) AS flags,
            min(snum) AS num,max(snum) AS max_num,count(snum) AS numbered,
            min(ft) AS touch, count(DISTINCT ft) AS touches,
            count(DISTINCT day) AS days
        FROM ev WHERE uid IS NOT NULL AND sid IS NOT NULL GROUP BY uid,sid
    """)
    db.execute("""
        CREATE TABLE visits AS
        SELECT *, row_number() OVER w AS visit,
            lead(start_ts) OVER w AS next_start,lead(num) OVER w AS next_num,
            lag(end_ts) OVER w AS prior_end
        FROM sessions WINDOW w AS (PARTITION BY uid ORDER BY start_ts,sid)
    """)


def column_coverage(db):
    """Count SQL nulls and common masking tokens, also inside nullable structs."""
    fields = []

    def walk(path, dtype):
        fields.append((path, dtype))
        if dtype.id == "struct":
            for child, child_type in dtype.children:
                walk(f"{path}.{child}", child_type)

    relation = db.sql("SELECT * EXCLUDE(file_row_number) FROM raw")
    for name, dtype in zip(relation.columns, relation.types):
        walk(name, dtype)
    exprs = []
    for path, dtype in fields:
        exprs.extend([f"count(*)-count({path})",
                      f"countif(lower(trim({path})) IN ('','<other>','(not set)','(data deleted)'))"
                      if dtype.id == "varchar" else "NULL"])
    counts = db.execute("SELECT " + ", ".join(exprs) + " FROM raw").fetchone()
    return [(path, str(dtype), counts[2*i], counts[2*i+1]) for i,(path,dtype) in enumerate(fields)]


def write_csv(dest, name, columns, rows):
    with (dest / f"{name}.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def save_query(db, dest, name, query, params=None):
    cursor = db.execute(query, params or [])
    write_csv(dest, name, [col[0] for col in cursor.description], cursor.fetchall())


def summarize(db, source, dest):
    dest.mkdir(parents=True, exist_ok=True)
    save_query(db, dest, "file_metadata", """
        SELECT created_by,num_rows,num_row_groups,format_version,file_size_bytes,footer_size
        FROM parquet_file_metadata(?)
    """, [str(source)])
    save_query(db, dest, "schema", "DESCRIBE SELECT * FROM read_parquet(?)", [str(source)])
    save_query(db, dest, "parquet_schema", """
        SELECT name,type,repetition_type,num_children,converted_type,logical_type,duckdb_type
        FROM parquet_schema(?)
    """, [str(source)])
    write_csv(dest, "field_coverage", ["field","duckdb_type","null_events","placeholder_events"],
              column_coverage(db))
    db.execute("""
        CREATE OR REPLACE TEMP VIEW commerce AS
        SELECT *,CASE WHEN lower(trim(tx)) NOT IN ('','(not set)','<other>','(data deleted)')
                      THEN trim(tx) END AS clean_tx,
               coalesce(tx_param_s,tx_param_i::VARCHAR) AS tx_param FROM ev
    """)
    sql = Path(__file__).with_name("profile_queries.sql").read_text()
    sections = re.split(r"^-- @ (\w+)\s*$", sql, flags=re.MULTILINE)
    for name, query in zip(sections[1::2], sections[2::2]):
        print(f"Summarizing {name}", flush=True)
        save_query(db, dest, name, query)
    save_query(db, dest, "engine", "SELECT version() AS duckdb_version")


def profile(db, source, dest=PROFILE):
    """Regenerate the local profile, then publish only after reference checks pass."""
    with tempfile.TemporaryDirectory(prefix="ga4-profile-") as directory:
        temporary = Path(directory)
        summarize(db, source, temporary)
        for name in FINGERPRINTS:
            compare_fingerprint(db, "SELECT * FROM read_csv_auto(?, all_varchar=true)",
                                [str(temporary / f"{name}.csv")], name)
        dest.mkdir(parents=True, exist_ok=True)
        for file in temporary.glob("*.csv"):
            (dest / file.name).write_bytes(file.read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--output", type=Path, default=PROFILE)
    args = parser.parse_args()
    verify_digest(args.source)
    with scratch_database() as db:
        stage(db, args.source)
        prepare(db)
        profile(db, args.source, args.output)


if __name__ == "__main__":
    main()
