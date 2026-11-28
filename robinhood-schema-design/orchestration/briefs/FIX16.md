# FIX16: copy every live raw row into `robinhood_raw`, in the archive format (decision D11)

Decision D11 (`orchestration/decisions.json`): all raw data, history and live, stays in the testing ClickHouse database
`robinhood_raw` until the decoders are proven; no Blob export, no trimming. History is already there (Blob `v1/`, `v1-tail/`,
`v1-tail2/`, blocks 0 to 123,143,117). From block 123,143,118 the live fold writes raw rows only into `robinhood.blocks`,
`robinhood.raw_transactions`, `robinhood.raw_logs`. A rebuild (`HOOD_RAW_SOURCE=clickhouse`, FIX15) reads `robinhood_raw`, so the live
range must land there too, in EXACTLY the format the rebuild reads.

## The two formats (real schemas on the test ClickHouse)
- Live: `robinhood.blocks(number UInt64, block_time DateTime, hash FixedString(32), tx_count, log_count, gas_used UInt64, base_fee_wei UInt64, l1_block_number, gas_limit, total_log_count, total_log_count_known)`;
  `robinhood.raw_transactions(block_number, tx_index UInt32, tx_hash FixedString(32), from_addr FixedString(20), to_addr FixedString(20), value_wei UInt256, nonce, gas_limit, gas_used, effective_gas_price UInt64, status, tx_type, sighash FixedString(4), contract_address FixedString(20), receipt_known, input String, input_known)`;
  `robinhood.raw_logs(block_number, log_index UInt32, tx_index UInt32, tx_hash FixedString(32), address FixedString(20), n_topics UInt8, topic0..topic3 FixedString(32), data String)`.
- Archive (`robinhood_raw`, HyperSync Parquet types, all Nullable): `blocks(number UInt64, hash String, parent_hash String, gas_used String, timestamp String, base_fee_per_gas String)`;
  `transactions(block_number, from, gas, hash, nonce, to, transaction_index UInt64, value, effective_gas_price, gas_used, contract_address, type UInt8, status UInt8, sighash)` (quantities as String);
  `logs(log_index UInt64, transaction_index UInt64, transaction_hash, block_number UInt64, address, data, topic0..topic3)`. Tables are ORDER BY block_number(, index), PARTITION BY intDiv(ifNull(block,0), 1000000), allow_nullable_key.

## Do (branch from `feat/hood-v3`)
1. Find out EXACTLY how each archive column is encoded: read the rebuild's readers (`crates/st-indexerd-evm/src/foldv3/backfill.rs`, `scripts/hood/*.sh`, anything parsing `timestamp`, `gas_used`, `value`, `nonce`, `effective_gas_price`, `base_fee_per_gas`) and sample real rows read-only (`SELECT hex(timestamp), hex(value) ... FROM robinhood_raw.blocks/transactions LIMIT 5`). Quantities are HyperSync big-endian byte strings (minimal length? leading zeros? zero as empty or 0x00?). Missing topics are NULL, `to` is NULL on contract creation, contract_address NULL when none. Write the mapping table into the doc.
2. Migration `migrations/clickhouse-robinhood/0012_raw_live_to_archive.sql`:
   - `ALTER TABLE robinhood_raw.transactions ADD COLUMN IF NOT EXISTS input Nullable(String)` (full calldata; NULL for archive rows) and `input_known Nullable(UInt8)`.
   - `ALTER TABLE robinhood_raw.blocks ADD COLUMN IF NOT EXISTS ...` only if needed; live `robinhood.blocks` has no parent hash: decide (fill parent_hash from the previous block's hash in the view is impossible per row; leave NULL and document, or add parent_hash to the live raw capture in the fold if the rebuild needs it; check whether any reader uses parent_hash).
   - Three materialized views `robinhood.raw_blocks_to_archive_mv`, `raw_transactions_to_archive_mv`, `raw_logs_to_archive_mv` TO the robinhood_raw tables, converting byte-exactly (topics beyond n_topics -> NULL, zero address -> NULL where the archive uses NULL, quantities to the archive byte encoding).
   - Live inserts carry `insert_deduplication_token`; the MV targets must deduplicate retries too (`deduplicate_blocks_in_dependent_materialized_views`, dedup window on the targets, see playbook and X02). A retried window must not double rows in robinhood_raw.
   - Reorg corrections delete/replace rows in `robinhood.raw_*`: say what happens in robinhood_raw (views do not propagate deletes). Add the needed delete in the correction path (`correct.rs` / reorg repair) for robinhood_raw rows of the replaced range, or document why not needed.
3. A one-time backfill statement (in the doc and as `scripts/hood/raw_live_to_archive.sh <from> <to>`) that copies an existing range of robinhood.raw_* into robinhood_raw with the same conversion, idempotent (refuses if the range already has rows).
4. Proof: a test (ClickHouse CI job) that takes archive rows, maps them to the live shape, back through the view, and gets byte-identical archive rows; and that the rebuild reading a converted range decodes the same trades as reading the live tables. At minimum: round-trip unit tests of every column conversion.
5. Doc: `docs/architecture/robinhood-v3/14-raw-live-to-archive.md` and update `07-archive-replay.md` (D11: no export, no trim).
6. cargo fmt if Rust changed; push; task CI `hood-fix16` (crates st-indexerd-evm, plus the ClickHouse job); wait green; clean. PR into `feat/hood-v3`.

Do NOT apply the migration to the test cluster and do not write to `robinhood_raw`; the master applies it after review.
