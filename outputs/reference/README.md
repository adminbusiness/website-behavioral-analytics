# Source reference checks

The reference tables `file_metadata.csv`, `schema.csv`, and `daily_events.csv` were preserved from the original data audit. They provide fixed comparisons for the physical file metadata, logical schema, and daily event counts of the supplied GA4 export. The `source_verification.csv` file records the SHA-256 checksum of the original Parquet and the earlier audit snapshot identifier for provenance; the latter is not a version identifier issued by Google or ATG.

Local profiling and landmark construction compare against these reference files. Public BigQuery comparison tables are preserved in `outputs/assessment/public_*.csv`. These source checks do not establish true customer identity, correct tracking, or settled order amounts. The local workflow uses no BigQuery connection.
