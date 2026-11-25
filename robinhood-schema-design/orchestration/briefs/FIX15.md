# FIX15: the backfill can read raw data from ClickHouse (`robinhood_raw`) instead of Blob

The testing ClickHouse now holds a full copy of the raw archive (`v1/` + `v1-tail/`, blocks 0 to 122,923,203) in database
`robinhood_raw`, tables `blocks`, `transactions`, `logs`. Column names and types are EXACTLY the Parquet ones (all Nullable):
blocks(number, hash, parent_hash, gas_used, timestamp, base_fee_per_gas); transactions(block_number, from, gas, hash, nonce, to,
transaction_index, value, effective_gas_price, gas_used, contract_address, type, status, sighash); logs(log_index,
transaction_index, transaction_hash, block_number, address, data, topic0..topic3). Sorted by block number (and log/tx index).
`robinhood_raw.loaded` lists loaded folders (prefix, dataset, folder, rows, expected).

## Do (branch from `feat/hood-v3`, which has FIX14's HOOD_ARCHIVES folder list)
1. New setting `HOOD_RAW_SOURCE` = `blob` (default, unchanged) or `clickhouse` (+ `HOOD_RAW_DB`, default `robinhood_raw`).
2. Scripts (`scripts/hood/_common.sh` az(), and every caller): with `clickhouse`, a folder's dataset becomes
   `(SELECT * FROM robinhood_raw.<ds> WHERE <block col> >= <from> AND <block col> < <to>)` instead of `azureBlobStorage(...)`.
   The folder list still comes from the manifests (FIX14), so folder boundaries and markers are identical. No SAS is needed for
   the data in this mode (the manifest fetch still uses it).
3. Rust backfill (`foldv3/backfill.rs` and anything else that reads Blob parts): same switch; with `clickhouse` read the folder's
   rows by SQL from the raw database over the existing ClickHouse client, in block order, same row shapes as from Parquet.
   Keep memory bounded (read per sub-range, e.g. 100,000 blocks, like ST_EVM_FOLD_BF_WINDOW).
4. Job template `k8s/testing/evm/evm-fold-backfill-job.yaml`: pass HOOD_RAW_SOURCE / HOOD_RAW_DB.
5. Tests for the switch (config parsing, SQL text). Doc: `08-parallel-backfill.md` section "Reading from robinhood_raw".
6. cargo fmt; push; task CI `hood-fix15` crates `st-indexerd-evm` (and the ClickHouse job if a test needs it); wait green; clean. PR into `feat/hood-v3`.
Do not touch the real Blob container or the testing ClickHouse.
