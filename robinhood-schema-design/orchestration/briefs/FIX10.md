# FIX10: the daily export of finished folders from ClickHouse to Blob (decision D1)

Decision D1 (`orchestration/decisions.json`): ClickHouse first; a daily job exports each finished 1,000,000-block folder of raw data to Blob, verifies it, then the ClickHouse copy may be trimmed. Archive format to match exactly: container `hood-backfill`, prefix `v1/`, `v1/raw/<dataset>/<start10>-<end10>/*.parquet`, zstd, plus `v1/manifest.json` (`meta.end_block`, `parts[]` with dataset, path, rows). Read how the backfill reads it: `scripts/hood/_common.sh`, `backfill_parallel.sh`, and `docs/architecture/robinhood-v3/07-archive-replay.md`. Raw tables: `raw_logs`, `raw_transactions`, `blocks` in `migrations/clickhouse-robinhood/`.

## Do (branch from `feat/hood-v3`)
1. `scripts/hood/export_folder.sh <ns> <folder-start>`: refuses unless the folder is fully below the ingest checkpoint minus commit depth; writes the three datasets with ClickHouse `INSERT INTO FUNCTION azureBlobStorage(...)` in the same column names/types the backfill reads; verifies row counts by reading back; updates the manifest atomically (write new, then replace); records the folder in `checkpoints` lane `bf_export`. SAS handling exactly like `_common.sh` (stdin only, redacted, never printed). Needs a WRITE SAS from `HOOD_BLOB_WRITE_SAS_FILE`; the read SAS cannot write.
2. `scripts/hood/export_daily.sh <ns>`: every finished folder not yet in `bf_export`. A k8s CronJob manifest in `k8s/testing/evm/` at replicas off/suspended by default.
3. Trimming is NOT built; write what it would be in the doc.
4. Doc section in `07-archive-replay.md`. Shellcheck clean.
5. **Do not run it against the real container.** If you test, test against a local file path with ClickHouse `file()`, not Blob. PR into `feat/hood-v3`. No CI needed (scripts and docs); run `bash -n` and shellcheck.
