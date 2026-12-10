# Frozen source checks

`file_metadata.csv`, `schema.csv` and `daily_events.csv` come from the pinned ATG source reference commit `e0f5220765b9b5e1343e91f6279e0a41d79ef0cd`. The SHA-256 in `source_verification.csv` was recorded from the verified local Parquet. The reference commit is source provenance, not this submission's Git history.

Local profiling and landmark construction compare against these files. The historical public BigQuery comparison tables remain in `outputs/assessment/public_*.csv`. The local workflow uses no BigQuery connection.
