# Phase 4f: ClickHouse physical schema for Robinhood Chain

Every table of the proposed design, with every column, and the reason for each physical choice.

This file is generated from `evidence/phase4/schema/build_schema.py`, which also generates the DDL (`evidence/phase4/ddl/robinhood_v1.sql`). The two cannot drift.

**Status (2026-11-28): built and loaded on the testing cluster, not in production.** The schema is created by the migrations `0001` to `0012` under `migrations/clickhouse-robinhood/` in the code repository. This file describes their END STATE, and `check_queries_offline.py --migrations` proves the generator and the migrations agree (24 tables and 6 views, 0 differences, 2026-11-28). The migrations are applied and tested in CI on ClickHouse 25.3 (workflow `hood-fold-clickhouse.yml`), and on the testing cluster (ClickHouse 25.3.8) the database `robinhood` holds blocks 0 to 123,143,117 with 406,390,655 trades (`evidence/rebuild-tail2-2026-11-25/checks.txt`). Nothing has been created on the production server, which runs 24.8: what must be re-checked there is listed in `18-rollout-runbook.md` of the repository documents. The estimates printed in this file were made before any data was loaded and were not replaced by measurements; the measured sizes are in `18-rollout-runbook.md`. Section 4 keeps the first checks as they were made, with a dated note.

Labels: **MEASURED** (Solana production, Phases 1 to 3, or the chain's RPC), **CODE** (read in the Robinhood branch at `d45e154138`), **ESTIMATE** (my arithmetic, formula in 04i), **HYPOTHESIS** (expected, not yet tested).

---

## 1. Rules that apply to every table

| Rule | Reason | Evidence |
|---|---|---|
| One database per chain (`robinhood`). No `chain` column. | A constant column in the key costs bytes in every index entry and adds a predicate to every query. | Solana `wallet_tracker` partitions by `chain` with one value: the partition key removes nothing (MEASURED, wallet tracker audit 06) |
| Addresses are `FixedString(20)`, hashes are `FixedString(32)`. Hex exists only at the API edge. | 20 bytes against 42, 32 against 66. | Signatures as text are 605 GiB, 34% of the Solana disk (MEASURED, Phase 1) |
| Every column has an explicit codec. | Defaults were left on almost everywhere on Solana. | 1,736 of 1,903 Solana columns have no codec (MEASURED, Phase 1) |
| No Nullable columns. | A Nullable column is two files and a branch on every read. Unknown is carried by a `_known` flag or a documented zero. | Design rule |
| Amounts are raw integers (`UInt256`, `Int256`). Prices are `Float64` per raw unit. Decimals are applied once, at the API. | Decimals come from an RPC call that can lag. Storing raw means no row waits for it and no row is rewritten when it arrives. | Today rows with unknown decimals are left out of candles and trader totals (CODE) |
| Event tables are plain MergeTree and append only. No `ver`, no `is_deleted`, no FINAL. | A trade does not change. Replacing engines move the cost of deduplication to every read. | Solana tracker page reads spend their CPU merging 30 streams for FINAL (MEASURED, wallet tracker audit 06) |
| The sort key is the filter of the readers. | The largest single finding on Solana. | 92% of bytes read from block-sorted `trades` were filtered by token; a token-sorted copy read 41 to 158 times fewer rows (MEASURED, Phase 3) |
| State is written down by the fold, with the position it is valid for. It is never recomputed from history in normal operation. | Rule 10 of the brief. | Of 41.3 TB read a day on Solana, 5.5 TB served users (MEASURED, Phase 3) |
| Every stored fact has one owner (04c). A second copy exists only as a different sort order of the same rows, fed by a view from the same insert. | Rule 11 and 12 of the brief. | 13 facts held in 5 to 12 stores on Solana disagreed 3 to 9% of the time (MEASURED, Phase 3) |
| Part count is designed, not left to chance: month partitions that are merged to one part when the month closes, small granules on lookup tables, a bloom filter on the leading key. | The read floor is parts times granule. | 30 parts times 2,048 rows: a query returning one number reads 61,105 rows, 173,928 times a day (MEASURED, wallet tracker audit 06) |

## 2. The tables at a glance

| # | Table | Layer | Engine | Sort key | Partition | Rows (ESTIMATE) |
|---|---|---|---|---|---|---|

| 1 | `blocks` | 1 Raw | `MergeTree` | `number` | `toYYYYMM(block_time)` | 121 M now, +25 M a month |
| 2 | `raw_transactions` | 1 Raw (hot tail) | `MergeTree` | `(block_number, tx_index)` | `intDiv(block_number, 1000000)` | hot tail only, about 80 M |
| 3 | `raw_logs` | 1 Raw (hot tail) | `MergeTree` | `(block_number, log_index)` | `intDiv(block_number, 1000000)` | hot tail only, about 100 to 200 M |
| 4 | `tokens` | 2 Registry | `ReplacingMergeTree(ver)` | `token` | none | 0.3 to 1 M |
| 5 | `tokens_by_creator` | 2 Registry (derived) | `ReplacingMergeTree(ver)` | `(creator, launch_block, token)` | none | same as tokens |
| 6 | `token_meta` | 2 Registry | `ReplacingMergeTree(ver)` | `token` | none | same as tokens |
| 7 | `pools` | 2 Registry | `ReplacingMergeTree(ver)` | `pool_id` | none | 0.2 to 0.5 M |
| 8 | `pools_by_token` | 2 Registry (derived) | `ReplacingMergeTree(ver)` | `(token, pool_id)` | none | same as pools |
| 9 | `quote_assets` | 2 Registry | `ReplacingMergeTree(ver)` | `address` | none | 58 |
| 10 | `trades` | 3 Events | `MergeTree` | `(token, block_number, log_index)` | `toYYYYMM(block_time)` | 0.25 to 0.5 B now, +0.6 to 2 B a year |
| 11 | `token_events` | 3 Events | `MergeTree` | `(token, block_number, log_index)` | `toYear(block_time)` | a few million |
| 12 | `token_state` | 4 State | `ReplacingMergeTree(version)` | `token` | none | one per token after merges |
| 13 | `token_board` | 5 Query representation | `ReplacingMergeTree(version)` | `token` | none | 20,000 to 100,000 |
| 14 | `balances` | 4 State | `AggregatingMergeTree` | `(token, holder)` | none | 100 to 400 M after merges |
| 15 | `candles_1m` | 5 Query representation | `AggregatingMergeTree` | `(token, quote_token, bucket)` | `toYYYYMM(bucket)` | 80 to 150 M now, +0.3 to 1 M a day |
| 16 | `candles_1h` | 5 Query representation | `AggregatingMergeTree` | `(token, quote_token, bucket)` | `toYear(bucket)` | about a fifth of the 1-minute table |
| 17 | `token_trader_stats` | 5 Query representation | `AggregatingMergeTree` | `(token, trader, quote_token)` | none | 100 to 300 M after merges |
| 18 | `quote_prices_1m` | 3 Events (derived from pool swaps) | `ReplacingMergeTree(ver)` | `(quote_token, minute)` | `toYear(minute)` | up to 30 M a year |
| 19 | `checkpoints` | 6 Control | `MergeTree` | `(lane, seq)` | none | 43,200 a day, kept (no TTL) |
| 20 | `ingest_log` | 6 Control | `MergeTree` | `(window_start, table_name)` | none | about 0.5 M a day, kept (no TTL) |
| 21 | `reorg_log` | 6 Control | `MergeTree` | `detected_at` | none | expected near zero |
| 22 | `correction_log` | 6 Control | `MergeTree` | `(run_id, status)` | none | two per correction run |
| 23 | `archive_exports` | 6 Control | `ReplacingMergeTree(exported_at)` | `(folder, dataset)` | none | 3 per 1.2 days |
| 24 | `cohort_members` | 4 State | `ReplacingMergeTree(ver)` | `(token, cohort, wallet)` | none | tens of millions (tens to hundreds per token) |

24 tables and 6 materialized views. The existing dead schema has about 20 tables in two overlapping sets. The count is not the goal: each table here has exactly one writer and at least one named reader (04e).

Materialized views: `tokens_by_creator_mv`, `pools_by_token_mv`, `token_board_mv` (plain copies into another sort order) and `candles_1m_mv`, `candles_1h_mv`, `token_trader_stats_mv` (aggregates of `trades`).

Migration 0012 adds three more views in `robinhood` (`raw_blocks_to_archive_mv`, `raw_transactions_to_archive_mv`, `raw_logs_to_archive_mv`) and the raw archive database `robinhood_raw` they write to. They are not in the count above: section 3a.

---

## 3. Every table

### robinhood.blocks

**Purpose.** One row per block, whole chain. Gives every other table its time, and gives the reorg check its hash chain.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 1 Raw |
| Written by | ingest lane |
| Engine | `MergeTree` |
| PARTITION BY | `toYYYYMM(block_time)` |
| ORDER BY | `number` |
| PRIMARY KEY | `number` (same as the sort key) |
| Index granularity | 8,192 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `number` | `UInt64` | `Delta, ZSTD(1)` | no | Block number. The chain's own ordering. |
| `block_time` | `DateTime` | `DoubleDelta, ZSTD(1)` | no | Header timestamp, whole seconds. About 10 blocks share one second. |
| `hash` | `FixedString(32)` | `ZSTD(1)` | no | Block hash. Kept for 90 days, then reset to zero bytes by a column TTL (the archive keeps it for good). Needed only for the reorg check above the finalized block and for audits of recent data. |
| `tx_count` | `UInt16` | `T64, ZSTD(1)` | no | Transactions in the block, system transaction included. |
| `log_count` | `UInt32` | `T64, ZSTD(1)` | no | Logs in the block (all logs, not only the selected ones). 0 for a block loaded from the Parquet archive: the archive holds only the selected logs, so loaded history has no total and 0 there means not known. |
| `gas_used` | `UInt64` | `T64, ZSTD(1)` | no | Gas used. |
| `base_fee_wei` | `UInt64` | `T64, ZSTD(1)` | no | Base fee per gas in wei. |
| `l1_block_number` | `UInt64` | `Delta, ZSTD(1)` | no | Ethereum block the sequencer saw. Used to reason about finality. |
| `gas_limit` | `UInt64 DEFAULT 0` | `T64, ZSTD(1)` | no | `gasLimit` of the header. 0 = not known: a row written before the column existed, or loaded from the version 1 archive, which has no gas limit. A real block never has a gas limit of 0. Added by migration 0004. |
| `total_log_count` | `UInt32 DEFAULT 0` | `T64, ZSTD(1)` | no | Every log of the block, as one unfiltered `eth_getLogs` returned it. Meaningful only when `total_log_count_known` = 1. With `ST_EVM_FOLD_RAW_ALL_LOGS` on, the block has exactly this many rows in `raw_logs`; that equality is how the export proves a folder holds every log. Added by migration 0004. |
| `total_log_count_known` | `UInt8 DEFAULT 0` | `ZSTD(1)` | no | 1 when `total_log_count` was counted from the node (every block the live indexer writes from task T03 on). 0 for a row written before the column existed and for a row loaded from the version 1 archive: then `total_log_count` is 0 and means not known, never 'no logs'. Added by migration 0004, so it is the last column. |

**Decisions.**

- **Engine.** Plain MergeTree. A block row never changes. Duplicate protection comes from the insert token (see 04c), not from a replacing engine, so reads never need FINAL.
- **Partition.** By month. Twelve partitions a year, each about 26 million rows. Lets a reorg repair touch only the newest partition.
- **Order.** `number`. Every read is 'block N' or 'blocks from A to B'.
- **Granule.** 8,192 (default). Rows are about 60 bytes and reads are ranges, so a small granule would only grow the index.
- **parent_hash.** Not stored. It equals the previous row's `hash`.
- **Column TTL on `hash`.** Hashes are 32 random bytes a block: about 1 GB a month for a value nobody reads once the block is final. After 90 days the column is cleared and compresses to nothing (ESTIMATE: saves about 10 GB a year).

---

### robinhood.raw_transactions

**Purpose.** Transactions of the blocks that are not yet in the Parquet archive. Source of `tx_from` during a replay. Exported to Azure Blob, then the partition is dropped.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 1 Raw (hot tail) |
| Written by | ingest lane |
| Engine | `MergeTree` |
| PARTITION BY | `intDiv(block_number, 1000000)` |
| ORDER BY | `(block_number, tx_index)` |
| PRIMARY KEY | `(block_number, tx_index)` (same as the sort key) |
| Index granularity | 8,192 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `block_number` | `UInt64` | `Delta, ZSTD(1)` | no | Block number. |
| `tx_index` | `UInt32` | `T64, ZSTD(1)` | no | Position in the block. |
| `tx_hash` | `FixedString(32)` | `NONE` | no | Transaction hash. |
| `from_addr` | `FixedString(20)` | `ZSTD(1)` | no | Sender (`tx.from`). |
| `to_addr` | `FixedString(20)` | `ZSTD(1)` | no | Receiver. All zero bytes for a contract creation. |
| `value_wei` | `UInt256` | `ZSTD(1)` | no | Top-level ETH value. Internal transfers are not visible on this chain's RPC. |
| `nonce` | `UInt64` | `T64, ZSTD(1)` | no | Sender nonce. |
| `gas_limit` | `UInt64` | `T64, ZSTD(1)` | no | Gas limit. |
| `gas_used` | `UInt64` | `T64, ZSTD(1)` | no | Gas used (from the receipt). 0 and not known when `receipt_known` = 0. |
| `effective_gas_price` | `UInt64` | `T64, ZSTD(1)` | no | Wei per gas actually paid (from the receipt). When `receipt_known` = 0: the transaction's own `gasPrice`, which is what the sender offered. |
| `status` | `UInt8` | `ZSTD(1)` | no | 1 success, 0 reverted. A reverted transaction has no logs. Meaningful only when `receipt_known` = 1: with 0 the value is 0 and means not known, not reverted. |
| `tx_type` | `UInt8` | `ZSTD(1)` | no | 0 legacy, 2 EIP-1559, 106 Arbitrum internal, others possible. |
| `sighash` | `FixedString(4)` | `ZSTD(1)` | no | First 4 bytes of calldata. Zero when there is none. |
| `contract_address` | `FixedString(20)` | `ZSTD(1)` | no | Created contract, else zero. Zero and not known when `receipt_known` = 0. |
| `receipt_known` | `UInt8 DEFAULT 0` | `ZSTD(1)` | no | 1 when gas_used, effective_gas_price, status and contract_address came from the transaction's receipt (live with receipts on, and every row loaded from the archive). 0 when the receipt was not fetched (live with receipts off, the default) and for rows written before the column existed. Added by migration 0002. |
| `input` | `String DEFAULT ''` | `ZSTD(3)` | no | The transaction's calldata, every byte, as the node returned it (its first four bytes are `sighash`). Meaningful only when `input_known` = 1. ZSTD(3) as on `raw_logs.data`: the largest column of the table, read rarely and in bulk. Added by migration 0004. |
| `input_known` | `UInt8 DEFAULT 0` | `ZSTD(1)` | no | 1 when `input` is the calldata the node returned; an empty `input` is then a transaction with no calldata. 0 when the calldata was not kept (a row written before the column existed, or loaded from the version 1 archive, which holds only the selector): `input` is then empty and means not known. Added by migration 0004, so it is the last column. |

**Decisions.**

- **Engine.** Plain MergeTree, append only.
- **Partition.** One partition per 1,000,000 blocks. This is exactly one folder of the existing Parquet archive, so 'export this folder, verify it, drop it' is one partition operation.
- **Order.** Chain order. The only readers are the export job and a replay, and both read block ranges.
- **Retention.** No TTL. A partition is dropped by the export job only after the Parquet file is verified (`archive_exports`). A TTL cannot know whether the export succeeded.

---

### robinhood.raw_logs

**Purpose.** Logs of the blocks that are not yet in the Parquet archive: the selected logs, or EVERY log of the block when the indexer runs with `ST_EVM_FOLD_RAW_ALL_LOGS` on (task T03, owner decision D2; then `count()` per block equals `blocks.total_log_count`). Everything decoded is a pure function of this table plus `raw_transactions` and `blocks`.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 1 Raw (hot tail) |
| Written by | ingest lane |
| Engine | `MergeTree` |
| PARTITION BY | `intDiv(block_number, 1000000)` |
| ORDER BY | `(block_number, log_index)` |
| PRIMARY KEY | `(block_number, log_index)` (same as the sort key) |
| Index granularity | 8,192 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `block_number` | `UInt64` | `Delta, ZSTD(1)` | no | Block number. |
| `log_index` | `UInt32` | `T64, ZSTD(1)` | no | Position in the block. Block-wide and contiguous on this chain (measured). |
| `tx_index` | `UInt32` | `T64, ZSTD(1)` | no | Transaction position, joins to `raw_transactions`. |
| `tx_hash` | `FixedString(32)` | `ZSTD(1)` | no | Transaction hash. Kept so the export matches the archive's column set. Logs of one transaction are adjacent, so it compresses. |
| `address` | `FixedString(20)` | `ZSTD(1)` | no | Emitting contract. |
| `n_topics` | `UInt8` | `ZSTD(1)` | no | Number of topics, 0 to 4. Separates 'absent' from 'zero'. |
| `topic0` | `FixedString(32)` | `ZSTD(1)` | no | Event signature hash. |
| `topic1` | `FixedString(32)` | `ZSTD(1)` | no | Indexed argument 1, zero bytes when absent. |
| `topic2` | `FixedString(32)` | `ZSTD(1)` | no | Indexed argument 2. |
| `topic3` | `FixedString(32)` | `ZSTD(1)` | no | Indexed argument 3. Present on an ERC-721 Transfer, absent on ERC-20. |
| `data` | `String` | `ZSTD(3)` | no | Non-indexed arguments, raw bytes. |

**Decisions.**

- **Engine.** Plain MergeTree, append only.
- **Partition.** Same 1,000,000-block unit as the archive (see `raw_transactions`).
- **Order.** Chain order. No address index: the hot tail is a few partitions and a re-decode scans them whole.
- **No Nullable.** Absent topics are zero bytes plus `n_topics`. A Nullable column adds a second file per column and slows every read.
- **Retention.** Dropped per partition after a verified export. About 4 partitions are live at a time (ESTIMATE, section 04i).

---

### robinhood.tokens

**Purpose.** Identity of a token: facts fixed at launch that never change. One row per token.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 2 Registry |
| Written by | ingest lane (from the launch or first-pool log) |
| Engine | `ReplacingMergeTree(ver)` |
| PARTITION BY | none |
| ORDER BY | `token` |
| PRIMARY KEY | `token` (same as the sort key) |
| Index granularity | 256 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `token` | `FixedString(20)` | `ZSTD(1)` | no | Token contract address. |
| `launch_block` | `UInt64` | `T64, ZSTD(1)` | no | Block of the launch event (or of the first pool, see `launch_kind`). |
| `launch_log_index` | `UInt32` | `T64, ZSTD(1)` | no | Log position of that event. |
| `launch_time` | `DateTime` | `ZSTD(1)` | no | Block time of the launch. |
| `launch_tx` | `FixedString(32)` | `NONE` | no | Transaction of the launch. |
| `creator` | `FixedString(20)` | `ZSTD(1)` | no | Creator named by the launch event. Zero when the event has no creator field (Flap, Doppler). |
| `launch_tx_from` | `FixedString(20)` | `ZSTD(1)` | no | Sender of the launch transaction. Kept beside `creator` because for some venues it is a router or bundler. |
| `launchpad` | `LowCardinality(String)` | `ZSTD(1)` | no | Launchpad slug (about 63 values). |
| `asset_kind` | `Enum8('launchpad_token' = 1, 'pool_token' = 2, 'tokenized_stock' = 3)` | `ZSTD(1)` | no | What kind of page the token gets. launchpad_token: has a recognised launch event. pool_token: never launched on a launchpad, has a pool against a verified quote. tokenized_stock: a tokenized equity from the verified list; its own page type, never shown as a memecoin. |
| `launch_kind` | `Enum8('curve' = 1, 'pool' = 2, 'first_pool' = 3, 'listed' = 4)` | `ZSTD(1)` | no | How the row came to exist. curve: own bonding curve. pool: launchpad that launches straight into a pool. first_pool: no launch decoder, row made from the first pool that pairs the token with a verified quote. listed: from the verified asset list (tokenized stocks). |
| `curve` | `FixedString(20)` | `ZSTD(1)` | no | Curve or portal contract that trades the token before graduation. Zero when none. |
| `quote_token` | `FixedString(20)` | `ZSTD(1)` | no | Primary quote asset, fixed at launch. Zero address means native ETH. |
| `graduation_threshold_raw` | `UInt256` | `ZSTD(1)` | no | Threshold from the launch event, raw quote units. 0 when the venue does not state one. |
| `ver` | `UInt64` | `T64, ZSTD(1)` | no | Decoder version that wrote the row. A re-decode with a newer decoder replaces the row. |

**Decisions.**

- **Engine.** ReplacingMergeTree on `ver`. The row is written once. Replacing exists only so a replay or a newer decoder cannot leave two rows.
- **Partition.** None. About 1 million rows a year. Partitioning a lookup table only multiplies parts.
- **Order.** `token`: every read is a point lookup by token.
- **Granule.** 256. A point lookup reads one granule per part, so a small granule cuts the read 32 times against the default. Index cost is trivial at this row count.
- **Who gets a row (product decision 9).** A token with a recognised launch event, or with a pool against a verified quote asset, or a tokenized stock from the verified list. Not every ERC-20 contract. A row is never deleted: board eligibility, search ranking and page type are rules applied when reading, not conditions for keeping the row.
- **Scale.** Designed for 0.3 to 1 million rows now and several million later. A point read costs one 256-row granule per part whatever the row count; the primary index is 20 bytes per 256 rows, about 80 KB per million tokens.
- **What is not here.** Decimals, name, symbol, image (they come from RPC calls, owner is the enrichment worker: `token_meta`). Price, counts, graduation (they change: `token_state`).

---

### robinhood.tokens_by_creator

**Purpose.** The same launch facts, sorted by creator, for the 'other tokens by this dev' panel.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 2 Registry (derived) |
| Written by | materialized view on `tokens` |
| Engine | `ReplacingMergeTree(ver)` |
| PARTITION BY | none |
| ORDER BY | `(creator, launch_block, token)` |
| PRIMARY KEY | `(creator, launch_block, token)` (same as the sort key) |
| Index granularity | 256 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | `tokens_by_creator_mv` reads `tokens` and writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `creator` | `FixedString(20)` | `ZSTD(1)` | no | Creator address. |
| `launch_block` | `UInt64` | `T64, ZSTD(1)` | no | Launch block. |
| `token` | `FixedString(20)` | `ZSTD(1)` | no | Token address. |
| `launchpad` | `LowCardinality(String)` | `ZSTD(1)` | no | Launchpad slug. |
| `ver` | `UInt64` | `T64, ZSTD(1)` | no | Copied from `tokens`. |
| `launch_time` | `DateTime DEFAULT 0` | `ZSTD(1)` | no | Block time of the launch, copied from `tokens`. The dev tokens panel shows it without a second read. 0 = not known: a row copied before the column existed and not yet back-filled. Added by migration 0007, so it is the last column. |

**Decisions.**

- **Why a second table.** Today the API finds a creator's tokens by reading every token on the chain, three times per request (code). The sort key of `tokens` cannot serve both lookups.
- **Why a view and not a projection.** A projection on a ReplacingMergeTree can return replaced rows. A plain copy view is the cheapest kind (6 ms per insert measured on Solana for a copy view) and the target has its own replacing key.
- **Order.** `(creator, launch_block, token)`: one creator's tokens come back already in launch order.

**View definition.**

```sql
CREATE MATERIALIZED VIEW IF NOT EXISTS robinhood.tokens_by_creator_mv
TO robinhood.tokens_by_creator
AS
SELECT creator, launch_block, token, launchpad, ver, launch_time
FROM robinhood.tokens
WHERE creator != toFixedString('', 20)
```

---

### robinhood.token_meta

**Purpose.** Everything about a token that comes from contract calls or the web: decimals, name, symbol, supply, image, socials. One current row per token.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 2 Registry |
| Written by | enrichment worker (RPC) |
| Engine | `ReplacingMergeTree(ver)` |
| PARTITION BY | none |
| ORDER BY | `token` |
| PRIMARY KEY | `token` (same as the sort key) |
| Index granularity | 256 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `token` | `FixedString(20)` | `ZSTD(1)` | no | Token address. |
| `decimals` | `UInt8` | `ZSTD(1)` | no | Token decimals. Meaningful only when `decimals_known` = 1. |
| `decimals_known` | `UInt8` | `ZSTD(1)` | no | 1 once `decimals()` answered. Never assumed. |
| `name` | `String` | `ZSTD(1)` | no | Token name, sanitised. |
| `symbol` | `String` | `ZSTD(1)` | no | Token symbol, sanitised. |
| `symbol_lc` | `String MATERIALIZED lower(symbol)` | `ZSTD(1)` | no | Lower-case symbol for search. |
| `name_lc` | `String MATERIALIZED lower(name)` | `ZSTD(1)` | no | Lower-case name for search. |
| `total_supply_raw` | `UInt256` | `ZSTD(1)` | no | `totalSupply()` at resolve time, raw units. |
| `supply_known` | `UInt8` | `ZSTD(1)` | no | 1 once the call answered. |
| `image_uri` | `String` | `ZSTD(1)` | no | Source image address. |
| `image_key` | `String` | `ZSTD(1)` | no | Key of the mirrored image on the CDN. Empty until mirrored. |
| `description` | `String` | `ZSTD(3)` | no | Description. |
| `socials` | `Array(String)` | `ZSTD(1)` | no | Social links. |
| `curve_virtual_quote_raw` | `UInt256` | `ZSTD(1)` | no | The curve's fixed virtual quote reserve (1.68 ETH on the Pons V2 curve checked). Read once from the contract (`getReserves` minus the trade deltas so far). Displayed liquidity and price use virtual + running reserve. |
| `curve_initial_token_raw` | `UInt256` | `ZSTD(1)` | no | The curve's token reserve at launch. |
| `curve_reserves_known` | `UInt8` | `ZSTD(1)` | no | 1 once the two values above were read. |
| `complete` | `UInt8` | `ZSTD(1)` | no | 1 when nothing is left to resolve. The API caches complete rows without expiry. Always 0 while `enrich_state` is not `settled`. |
| `ver` | `UInt64` | `T64, ZSTD(1)` | no | Write sequence of the worker. Highest wins. |
| `enrich_state` | `Enum8('settled' = 0, 'retry' = 1, 'gave_up' = 2, 'curve_retry' = 3, 'curve_gave_up' = 4) DEFAULT 'settled'` | `ZSTD(1)` | no | Where the contract calls of the row stand. `settled`: every call was answered, by a value or by the contract saying it has none; final. `retry`: a standard or media call failed without an answer (node error, timeout, empty answer from a node that is behind); the facts of the row say nothing and the row is tried again at `enrich_next_try_at`. `gave_up`: the same after the retry bound; NOT an answer, selected again every 24 hours and queryable by this value. `curve_retry` and `curve_gave_up`: the facts are settled, the curve's reserve call failed without an answer. Added by migration 0009. |
| `enrich_attempts` | `UInt16 DEFAULT 0` | `ZSTD(1)` | no | Tries that ended in a failed request since the row last settled. Added by migration 0009. |
| `enrich_next_try_at` | `DateTime DEFAULT 0` | `ZSTD(1)` | no | When the next try is due: 1 minute after the first failure, doubling, at most 24 hours. 0 = no try is owed. Added by migration 0009, so it is the last column. |

**Decisions.**

- **De-duplication window (migration 0011, task X02).** The worker sends every insert with the token `token_meta:<ver>:<first token>:<row count>`. Without the window the table kept no tokens and a write sent again after an error was stored a second time (the same row, so FINAL showed one). `ver` is in the token, so a rewrite of a row is never dropped.
- **Why separate from `tokens`.** Different owner and different source. `tokens` is decoded from the chain and is reproducible. This table depends on RPC answers at a point in time. Keeping them apart means the ingest lane never has to read a row back before writing (today a media read-back gates every `tokens` write: code).
- **Engine.** ReplacingMergeTree on `ver`. The worker owns every column, holds the whole row, and rewrites it when something resolves.
- **Search.** `symbol_lc` and `name_lc` are stored once so a prefix search reads two narrow columns. See query S1 in 04g for the cost and the point at which a sorted search table becomes worth it.
- **Nullable.** None. `decimals_known` and `supply_known` carry the unknown state.
- **Retry state.** Three columns and not a second table (migration 0009). The worker holds the whole row and rewrites it under one `ver`, so the state and the facts it speaks for cannot disagree; a second table would be a second insert that can land without the first. A row with `decimals_known = 0` means 'the contract has no decimals' only when `enrich_state` is not `retry` or `gave_up`.

---

### robinhood.pools

**Purpose.** One row per liquidity pool (Uniswap v4, later v3 and v2). Facts fixed when the pool is created.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 2 Registry |
| Written by | ingest lane |
| Engine | `ReplacingMergeTree(ver)` |
| PARTITION BY | none |
| ORDER BY | `pool_id` |
| PRIMARY KEY | `pool_id` (same as the sort key) |
| Index granularity | 256 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `pool_id` | `FixedString(32)` | `NONE` | no | v4 pool id. For v2 and v3 the pool address, left-padded to 32 bytes. |
| `kind` | `Enum8('v2' = 2, 'v3' = 3, 'v4' = 4)` | `ZSTD(1)` | no | Pool family. |
| `currency0` | `FixedString(20)` | `ZSTD(1)` | no | First currency (zero address = native ETH). |
| `currency1` | `FixedString(20)` | `ZSTD(1)` | no | Second currency. |
| `fee` | `UInt32` | `ZSTD(1)` | no | Pool fee in hundredths of a basis point. |
| `tick_spacing` | `Int32` | `ZSTD(1)` | no | Tick spacing. |
| `hooks` | `FixedString(20)` | `ZSTD(1)` | no | v4 hooks contract, zero when none. |
| `token` | `FixedString(20)` | `ZSTD(1)` | no | The non-quote side when exactly one side is a verified quote asset. Zero otherwise. |
| `quote_token` | `FixedString(20)` | `ZSTD(1)` | no | The verified quote side. Zero when none or both. |
| `venue` | `LowCardinality(String)` | `ZSTD(1)` | no | Launchpad or DEX slug the pool belongs to. |
| `init_block` | `UInt64` | `T64, ZSTD(1)` | no | Creation block. |
| `init_log_index` | `UInt32` | `T64, ZSTD(1)` | no | Creation log position. |
| `init_time` | `DateTime` | `ZSTD(1)` | no | Creation time. |
| `init_tx` | `FixedString(32)` | `NONE` | no | Creation transaction. |
| `sqrt_price_x96_init` | `UInt256` | `ZSTD(1)` | no | Starting price (uint160 on chain). |
| `ver` | `UInt64` | `T64, ZSTD(1)` | no | Decoder version. |

**Decisions.**

- **Order.** `pool_id`. The trading path asks for one pool by id (code) and the decoder asks the same on a cache miss.
- **Granule.** 256, point lookups.
- **Not stored.** The pool's current price, liquidity and tick. No reader exists for them (audit). They are in every Swap log if a reader appears.

---

### robinhood.pools_by_token

**Purpose.** Pool keys sorted by token, so the trading path can find a token's pools without scanning every pool.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 2 Registry (derived) |
| Written by | materialized view on `pools` |
| Engine | `ReplacingMergeTree(ver)` |
| PARTITION BY | none |
| ORDER BY | `(token, pool_id)` |
| PRIMARY KEY | `(token, pool_id)` (same as the sort key) |
| Index granularity | 256 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | `pools_by_token_mv` reads `pools` and writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `token` | `FixedString(20)` | `ZSTD(1)` | no | Token address. |
| `pool_id` | `FixedString(32)` | `NONE` | no | Pool id. |
| `kind` | `Enum8('v2' = 2, 'v3' = 3, 'v4' = 4)` | `ZSTD(1)` | no | Pool family. |
| `currency0` | `FixedString(20)` | `ZSTD(1)` | no | First currency. |
| `currency1` | `FixedString(20)` | `ZSTD(1)` | no | Second currency. |
| `fee` | `UInt32` | `ZSTD(1)` | no | Pool fee. |
| `tick_spacing` | `Int32` | `ZSTD(1)` | no | Tick spacing. |
| `hooks` | `FixedString(20)` | `ZSTD(1)` | no | Hooks contract. |
| `quote_token` | `FixedString(20)` | `ZSTD(1)` | no | Quote side. |
| `venue` | `LowCardinality(String)` | `ZSTD(1)` | no | Venue slug. |
| `init_block` | `UInt64` | `T64, ZSTD(1)` | no | Creation block. |
| `ver` | `UInt64` | `T64, ZSTD(1)` | no | Copied from `pools`. |

**Decisions.**

- **Why.** The trading path reads 'pools of this token' before every quote and swap. Today that statement scans the chain's pools because the table is sorted by pool id (code comment in `hood/adapters.rs`).
- **Duplication.** Nine immutable columns are copied. They cannot disagree with `pools` because both rows come from the same insert.

**View definition.**

```sql
CREATE MATERIALIZED VIEW IF NOT EXISTS robinhood.pools_by_token_mv
TO robinhood.pools_by_token
AS
SELECT token, pool_id, kind, currency0, currency1, fee, tick_spacing, hooks, quote_token, venue, init_block, ver
FROM robinhood.pools
WHERE token != toFixedString('', 20)
```

---

### robinhood.quote_assets

**Purpose.** The verified quote assets (about 58): symbol, decimals and how each is priced in dollars.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 2 Registry |
| Written by | operator (verified list) |
| Engine | `ReplacingMergeTree(ver)` |
| PARTITION BY | none |
| ORDER BY | `address` |
| PRIMARY KEY | `address` (same as the sort key) |
| Index granularity | 8,192 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | none |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `address` | `FixedString(20)` | `ZSTD(1)` | no | Asset address. Zero address = native ETH. |
| `symbol` | `String` | `ZSTD(1)` | no | Symbol. |
| `name` | `String` | `ZSTD(1)` | no | Name. |
| `decimals` | `UInt8` | `ZSTD(1)` | no | Decimals. Known for every verified asset. |
| `usd_method` | `Enum8('none' = 0, 'peg' = 1, 'onchain' = 2)` | `ZSTD(1)` | no | peg: fixed at 1.00. onchain: priced from this chain's own pools. none: no dollar value. |
| `asset_class` | `Enum8('native' = 1, 'wrapped_native' = 2, 'stable' = 3, 'crypto' = 4, 'tokenized_stock' = 5)` | `ZSTD(1)` | no | What the asset is. Tokenized stocks are also given a row in `tokens` so they are searchable and have a page. |
| `quote_priority` | `UInt8` | `ZSTD(1)` | no | When both sides of a pool are verified assets, the side with the HIGHER number is the quote and the other side is the token being traded. Stable highest, then native, then crypto, then tokenized stocks. This is how a stock traded against USDG or ETH gets trades and a chart. |
| `ver` | `UInt64` | `ZSTD(1)` | no | Version of the verified list. |

**Decisions.**

- **Size.** Tens of rows. Default settings. Loaded whole into the indexer and the API.

---

### robinhood.trades

**Purpose.** One row per trade of a token against a verified quote asset, on a curve or in a pool. Immutable. The source for the tape, for bars finer than one minute, and for every aggregate below.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 3 Events |
| Written by | ingest lane |
| Engine | `MergeTree` |
| PARTITION BY | `toYYYYMM(block_time)` |
| ORDER BY | `(token, block_number, log_index)` |
| PRIMARY KEY | `(token, block_number, log_index)` (same as the sort key) |
| Index granularity | 512 |
| Secondary indexes | `bf_token` on `token`, `bloom_filter(0.01)`, GRANULARITY 1; `mm_time` on `block_time`, `minmax`, GRANULARITY 1; `bf_trader` on `trader`, `bloom_filter(0.01)`, GRANULARITY 1 |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `token` | `FixedString(20)` | `ZSTD(1)` | no | Token traded. |
| `block_number` | `UInt64` | `Delta, ZSTD(1)` | no | Block of the trade. |
| `log_index` | `UInt32` | `T64, ZSTD(1)` | no | Log position in the block. `(block_number, log_index)` identifies the trade on the chain. |
| `block_time` | `DateTime` | `Delta, ZSTD(1)` | no | Block time. |
| `tx_hash` | `FixedString(32)` | `NONE` | no | Transaction hash, for the explorer link. |
| `side` | `Enum8('buy' = 1, 'sell' = 2)` | `ZSTD(1)` | no | Direction, from the token's point of view. |
| `trader` | `FixedString(20)` | `ZSTD(1)` | no | The wallet the venue names as the beneficiary (rule per venue, 04d section 4). |
| `tx_from` | `FixedString(20)` | `ZSTD(1)` | no | Sender of the transaction. Stored beside `trader` because they differ on router and bundler trades. |
| `market` | `FixedString(32)` | `ZSTD(1)` | no | Curve or portal address (left-padded) or pool id. |
| `market_kind` | `Enum8('curve' = 1, 'portal' = 2, 'v4' = 4, 'v3' = 3, 'v2' = 5)` | `ZSTD(1)` | no | What `market` is. |
| `venue` | `LowCardinality(String)` | `ZSTD(1)` | no | Launchpad or DEX slug. |
| `quote_token` | `FixedString(20)` | `ZSTD(1)` | no | Quote asset of this trade. |
| `token_amount_raw` | `UInt256` | `ZSTD(1)` | no | Token amount, raw units. |
| `quote_amount_raw` | `UInt256` | `ZSTD(1)` | no | Quote amount, raw units, always GROSS (before fee and tax). |
| `fee_raw` | `UInt256` | `ZSTD(1)` | no | Venue fee in raw quote units. 0 with `fee_known` = 0 when the venue does not report it. |
| `tax_raw` | `UInt256` | `ZSTD(1)` | no | Creator or snipe tax in raw quote units. |
| `fee_known` | `UInt8` | `ZSTD(1)` | no | 1 when fee and tax were decoded. |
| `price_raw` | `Float64` | `ZSTD(1)` | no | Price after fees, as raw quote units per raw token unit. The decoder picks the venue's own price (post-trade price, pool price or net amount ratio). Multiply by 10^(token decimals - quote decimals) to display. |
| `usd_per_quote_raw` | `Float64` | `ZSTD(1)` | no | Dollars per one raw quote unit at the trade's minute. 0 = no rate. `quote_amount_raw * usd_per_quote_raw` is the trade's dollar value. |
| `usd_source` | `Enum8('none' = 0, 'peg' = 1, 'onchain' = 2, 'external' = 3)` | `ZSTD(1)` | no | Where the rate came from. |

**Decisions.**

- **Order.** `(token, block_number, log_index)`. Every product read of trades is 'one token, in chain order' (audit: 9 of 9 trade statements filter by token). On Solana the block-first key was read by token for 92% of bytes and a token-first copy read 41 to 158 times fewer rows (MEASURED, Phase 3). Chain order inside a token also gives the tape and the bars their order for free.
- **Engine.** Plain MergeTree. A trade never changes. No `ver`, no `is_deleted`, no FINAL on any read. Replays are stopped by the insert token. A reorg is handled by the repair procedure in 04c.
- **Partition.** By month. A month is small enough to merge into ONE part after it closes (about 6 to 10 GB, ESTIMATE), which is what keeps the per-token read floor low. Day partitions would give a token's history hundreds of parts to visit. No partition at all would rewrite the whole table on merges (Solana: 8 to 27 bytes merged per byte inserted without partitions, MEASURED).
- **Granule.** 512. The read floor is 'parts times granule'. Halving the default twice costs about 4 MB of index per 100 million rows (ESTIMATE) and cuts every small-token read 16 times.
- **Bloom index.** On `token`, one filter per granule. The sparse index can say where a token would be in a part but not that it is absent, so every part costs one granule (MEASURED on Solana, wallet tracker audit 06). The filter lets a part that does not hold the token be skipped. MEASURED on ft-1 (2026-11-24): with 13 parts in the table, reads for real tokens selected 1 part and 512 rows.
- **Min-max index on time.** Inside one token the rows are in chain order, so `block_time` rises along the key and a per-granule min and max lets a 'this token, this time window' read (bars finer than a minute, chart marks) skip the rest of the token's range. MEASURED on ft-1: a 1,000-second window of a 20-million-trade token read 47 of 39,082 granules.
- **Bloom index on trader (added after test T11 on ft-1).** For 'this token, this wallet' reads (per-trader tape filter, creator chart marks). MEASURED on a synthetic 20-million-trade token: a light wallet's read fell from 20.0 million rows and 393 MiB to 362,000 rows and 22 MiB. No gain for a wallet present in every granule. Cost: 26 MiB of index on a 1.64 GiB table (1.6%).
- **Amounts.** UInt256, not UInt128. Chain amounts are uint256. Today a value above 2^128 is rejected and the trade is lost (code). 18% of sampled transfer amounts were above 2^64 (MEASURED).
- **No decimals on the row.** Today every trade row carries both decimals and two 'known' flags, and rows with unknown decimals are skipped by the candle views (code). Here prices are stored per raw unit and scaled once at the API, so a trade is complete the moment it is decoded and nothing is rewritten when decimals resolve.
- **No `chain` column.** One database per chain. A constant leading key column adds bytes to every index entry and a predicate to every query for no selectivity (Solana `wallet_tracker` partitions by a `chain` column with one value: MEASURED).
- **Hashes as bytes.** FixedString(32) and FixedString(20), not hex text. Hex text is 66 and 42 bytes. Signatures stored as text are 34% of the Solana disk (MEASURED, Phase 1).

---

### robinhood.token_events

**Purpose.** Lifecycle events of a token that are not trades: launch, curve completed, graduation, liquidity moved, pool created.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 3 Events |
| Written by | ingest lane |
| Engine | `MergeTree` |
| PARTITION BY | `toYear(block_time)` |
| ORDER BY | `(token, block_number, log_index)` |
| PRIMARY KEY | `(token, block_number, log_index)` (same as the sort key) |
| Index granularity | 1,024 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `token` | `FixedString(20)` | `ZSTD(1)` | no | Token address. |
| `block_number` | `UInt64` | `Delta, ZSTD(1)` | no | Block. |
| `log_index` | `UInt32` | `T64, ZSTD(1)` | no | Log position. |
| `block_time` | `DateTime` | `Delta, ZSTD(1)` | no | Block time. |
| `tx_hash` | `FixedString(32)` | `NONE` | no | Transaction. |
| `kind` | `Enum8('launch' = 1, 'curve_completed' = 2, 'graduated' = 3, 'liquidity_moved' = 4, 'pool_created' = 5, 'tokens_locked' = 6, 'graduation_failed' = 7, 'liquidity_added' = 8, 'liquidity_removed' = 9)` | `ZSTD(1)` | no | Event kind. `liquidity_added` and `liquidity_removed` are stored so a market's reserves can be recounted from this table plus `trades`, without the raw archive. |
| `market` | `FixedString(32)` | `ZSTD(1)` | no | Pool or curve the event refers to, zero when none. |
| `actor` | `FixedString(20)` | `ZSTD(1)` | no | Address named by the event, zero when none. |
| `token_amount_raw` | `UInt256` | `ZSTD(1)` | no | Token amount in the event, 0 when none. |
| `quote_amount_raw` | `UInt256` | `ZSTD(1)` | no | Quote amount in the event, 0 when none. |

**Decisions.**

- **Why it exists.** Graduation block, pool and amounts are stored nowhere today (`graduated_block` is written as 0 by every writer while the trading path tests `graduated_block > 0`: VERIFIED in code).
- **Partition.** By year. A few thousand rows a day.
- **Order.** By token then chain order, like `trades`.

---

### robinhood.token_state

**Purpose.** The current state of a token: last price, lifetime counters, all-time high, progress, graduation, holder figures. One current row per token. Each row is also the token's own checkpoint.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 4 State |
| Written by | ingest lane (the fold) |
| Engine | `ReplacingMergeTree(version)` |
| PARTITION BY | none |
| ORDER BY | `token` |
| PRIMARY KEY | `token` (same as the sort key) |
| Index granularity | 256 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `token` | `FixedString(20)` | `ZSTD(1)` | no | Token address. |
| `version` | `UInt64` | `T64, ZSTD(1)` | no | as_of_block * 1,048,576 + as_of_log_index. Higher wins. |
| `as_of_block` | `UInt64` | `T64, ZSTD(1)` | no | Every event of this token up to and including this block is inside the row. Set to the last block of the commit window that wrote the row. |
| `as_of_log_index` | `UInt32` | `T64, ZSTD(1)` | no | Log position inside `as_of_block` up to which events are included. An event at or before this position is never applied again. |
| `last_activity_time` | `DateTime` | `ZSTD(1)` | no | Time of the token's last trade or lifecycle event (launch, graduation). Plain transfers do not count. The board's eligibility rules read this column; it is also the TTL column of `token_board`. |
| `launch_block` | `UInt64` | `T64, ZSTD(1)` | no | Copied from `tokens`. Needed as a ranking key on the board. Immutable, so it cannot drift. |
| `quote_token` | `FixedString(20)` | `ZSTD(1)` | no | Primary quote, copied from `tokens` for the same reason. |
| `launchpad` | `LowCardinality(String)` | `ZSTD(1)` | no | Copied from `tokens` (board pill and filter). |
| `graduated` | `UInt8` | `ZSTD(1)` | no | 1 after the graduation event. |
| `graduated_block` | `UInt64` | `T64, ZSTD(1)` | no | Block of the graduation, 0 before. |
| `graduation_market` | `FixedString(32)` | `ZSTD(1)` | no | Pool the token graduated into, zero before. |
| `progress_bps` | `UInt16` | `ZSTD(1)` | no | Bonding progress, 0 to 10,000. 65,535 = the venue has no progress. |
| `last_price_raw` | `Float64` | `ZSTD(1)` | no | Price of the last trade in the primary quote (raw units, see `trades.price_raw`). |
| `last_usd_per_quote_raw` | `Float64` | `ZSTD(1)` | no | Dollar rate of that trade. 0 = none. |
| `last_trade_block` | `UInt64` | `T64, ZSTD(1)` | no | Block of the last trade, 0 when none. |
| `last_trade_time` | `DateTime` | `ZSTD(1)` | no | Time of the last trade. |
| `ath_price_raw` | `Float64` | `ZSTD(1)` | no | Highest trade price so far, primary quote. |
| `ath_price_usd_raw` | `Float64` | `ZSTD(1)` | no | Highest dollar price per raw token unit so far. |
| `ath_block` | `UInt64` | `T64, ZSTD(1)` | no | Block of the all-time high. |
| `trades` | `UInt64` | `T64, ZSTD(1)` | no | Lifetime trade count. |
| `buys` | `UInt64` | `T64, ZSTD(1)` | no | Lifetime buys. |
| `sells` | `UInt64` | `T64, ZSTD(1)` | no | Lifetime sells. |
| `volume_quote_raw` | `UInt256` | `ZSTD(1)` | no | Lifetime gross volume in the primary quote, raw units. |
| `volume_usd` | `Float64` | `ZSTD(1)` | no | Lifetime dollar volume, all quotes. |
| `vol_hour` | `UInt32` | `T64, ZSTD(1)` | no | Unix hour (seconds / 3600) of the LAST element of `vol_usd_hourly`. |
| `vol_usd_hourly` | `Array(Float32)` | `ZSTD(1)` | no | Dollar volume of each of the 24 hours ending at `vol_hour`, oldest first. The 24-hour volume is the sum of the elements still inside the last 24 hours at read time, so it decays correctly for a token that stopped trading without any row being rewritten. |
| `fees_quote_raw` | `UInt256` | `ZSTD(1)` | no | Lifetime fees and taxes in the primary quote. |
| `fee_known_trades` | `UInt64` | `T64, ZSTD(1)` | no | Trades that reported a fee. |
| `net_quote_raw` | `Int256` | `ZSTD(1)` | no | Buys minus sells on the curve, primary quote. Basis of progress where the venue uses a quote threshold. |
| `liquidity_market` | `FixedString(32)` | `ZSTD(1)` | no | Identity of the token's main market right now: the curve or portal address (left-padded) before graduation, the pool id or pair address after. Zero when none. Every reserve figure below belongs to this market and to no other. |
| `liquidity_market_kind` | `Enum8('none' = 0, 'curve' = 1, 'portal' = 2, 'v3' = 3, 'v4' = 4, 'v2' = 5)` | `ZSTD(1)` | no | What kind of market that is. The reserve accounting rule depends on it (04k decision 8). |
| `liquidity_quote_raw` | `UInt256` | `ZSTD(1)` | no | Quote asset in that market, raw units. For a curve: the change since launch from trade events (quote in, minus fee, minus tax). The curve's fixed virtual reserve is NOT included here; it is in `token_meta`. For a v2 pair: the reserve from the last Sync event, equal to the pair's `getReserves()` (validated, test T12). For a v3 or v4 pool: the pool's VIRTUAL reserve of the quote at the current price, derived from `liquidity_active_raw` and `liquidity_sqrt_price_x96` (reserve of currency0 = floor(L * 2^96 / sqrtPriceX96), of currency1 = floor(L * sqrtPriceX96 / 2^96)). It is not the amount of the quote the pool holds. |
| `liquidity_token_raw` | `UInt256` | `ZSTD(1)` | no | Token in that market, raw units. For a curve: tokens sold out of the curve so far (the reader subtracts from the initial reserve in `token_meta`). For a v2 pair: the reserve from the last Sync event. For a v3 or v4 pool: the pool's virtual reserve of the token, as above. |
| `liquidity_as_of_block` | `UInt64` | `T64, ZSTD(1)` | no | Block of the last event that changed these reserves. Lets any figure be traced to its source event. |
| `liquidity_known` | `UInt8` | `ZSTD(1)` | no | 1 only when the accounting rule for this market kind is implemented AND validated and every event since the market began was folded. 0 = unknown: shown as unknown, never as zero. It is 1 for a Pons curve and, since task T06d, for a v2 pair from its first Sync on (the last Sync equals `getReserves()` on 6 pairs, 33 sampled blocks, 0 mismatches: `evidence/phase4/liquidity-check/pool_check_v2.txt`). It is 0 for every v3 and v4 pool: what the fold tracks of them is validated against the chain (`pool_check_v3.txt`, `pool_check_v4.txt`), but whether virtual reserves are the liquidity to show is not decided. |
| `supply_raw` | `UInt256` | `ZSTD(1)` | no | Minted minus burned, from Transfer logs. |
| `holders` | `UInt32` | `T64, ZSTD(1)` | no | Wallets with a balance above zero, pools and the curve excluded. |
| `top10_raw` | `UInt256` | `ZSTD(1)` | no | Sum of the 10 largest balances. |
| `creator_balance_raw` | `UInt256` | `ZSTD(1)` | no | The creator's balance. |
| `creator_ever_held` | `UInt8` | `ZSTD(1)` | no | 1 if the creator ever held the token. |
| `ledger_ok` | `UInt8` | `ZSTD(1)` | no | 0 when the transfer arithmetic contradicted itself for this token (rebasing or non-standard token). Holder figures are then withheld. |
| `sniper_known` | `UInt8` | `ZSTD(1)` | no | 1 when snipers could be judged for this token (launch block known). 0 = unknown, shown as unknown, never as zero. |
| `sniper_count` | `UInt32` | `T64, ZSTD(1)` | no | Wallets in the sniper cohort. |
| `sniper_raw` | `UInt256` | `ZSTD(1)` | no | What those wallets hold now. |
| `bundler_known` | `UInt8` | `ZSTD(1)` | no | 1 when bundlers could be judged. |
| `bundler_count` | `UInt32` | `T64, ZSTD(1)` | no | Wallets in the bundler cohort. |
| `bundler_raw` | `UInt256` | `ZSTD(1)` | no | What they hold now. |
| `insider_known` | `UInt8` | `ZSTD(1)` | no | 1 when insiders could be judged (needs a known creator). 0 for launchpads whose launch event names no creator. |
| `insider_count` | `UInt32` | `T64, ZSTD(1)` | no | Wallets in the insider cohort. |
| `insider_raw` | `UInt256` | `ZSTD(1)` | no | What they hold now. |
| `launch_time` | `DateTime DEFAULT 0` | `ZSTD(1)` | no | Block time of the launch, copied from `tokens` like `launch_block`. The board shows the token's age from it. 0 = not known: a row written before the column existed (until the token's next state write or the back-fill), or a token whose `tokens` row has no time. Never shown as a date. Added by migration 0007. |
| `liquidity_active_raw` | `UInt256 DEFAULT 0` | `ZSTD(1)` | no | v3 and v4 main markets only: the pool's in-range liquidity L (a `uint128` in the contract) as of `liquidity_as_of_block`. Taken from each Swap event of the pool; a v3 Mint or Burn, or a v4 ModifyLiquidity, adds or removes its amount when its range holds the current tick (tickLower <= tick < tickUpper). Equal to the contract's own figure on 6 v3 pools (29 sampled blocks) and 6 v4 pools (30 sampled blocks), 0 mismatches (test T13). Added by migration 0008. |
| `liquidity_sqrt_price_x96` | `UInt256 DEFAULT 0` | `ZSTD(1)` | no | v3 and v4 main markets only: the pool's `sqrtPriceX96` (a `uint160`) from its last Swap. 0 = NOT TRACKED: no swap of the main market has been folded since it became the main market, so this column, the two beside it and the two reserves say nothing for that pool. A real pool's price is never 0. Added by migration 0008. |
| `liquidity_tick` | `Int32 DEFAULT 0` | `ZSTD(1)` | no | v3 and v4 main markets only: the pool's current tick (an `int24`) from its last Swap. The fold needs it to decide whether a liquidity change is in range. Meaningless when `liquidity_sqrt_price_x96` is 0. Added by migration 0008, so it is the last column. |

**Decisions.**

- **Why it exists.** This is the main lesson from Solana. There, state was recomputed from history on every read or every correction: of 41.3 TB read a day only 5.5 TB served users (MEASURED). On Robinhood today one board request re-reads 7 days of every token's trades (7.7 million rows per call, authors' own measurement in the repo). Here the fold keeps the running state and writes it down.
- **Engine.** ReplacingMergeTree on `version`. A point read uses `ORDER BY version DESC LIMIT 1` and needs no FINAL.
- **The row is the checkpoint.** `as_of_block` and `as_of_log_index` say exactly which events are inside the counters. After a restart the fold skips any event at or before that position for that token. There is no separate 'did I already count this' question to ask the database (the wallet tracker's guarded write succeeded for 0.5% of 4.5 million attempts a day: MEASURED).
- **One writer.** Only the fold writes it, and it writes whole rows from memory. No field is owned by a second process, so no read-before-write.
- **Partition.** None. A replacing table must keep a key in one partition or old versions never collapse.
- **Granule.** 256, point lookups.
- **Rolling windows are not here, with one exception.** 5-minute, 1-hour and 24-hour figures of the token page are sums over `candles_1m` (query H2). A rolling window cannot be a counter. The exception is the 24-hour dollar volume shown on the board (product decision 4): the row carries 24 hourly amounts and the reader sums the ones still in range. Summing hourly bars for every board token on every refresh would instead cost one key lookup per token: about 300 tokens x 6 parts x 1,024 rows = 1.8 million rows every 2 seconds (ESTIMATE). The array costs 96 bytes a row before compression and no extra read. Measured compute for the whole board expression on synthetic rows: 10 ms for 20,000 tokens, 25 to 41 ms for 100,000 (`evidence/phase4/validation/board_24h_volume_microbench.txt`). Disk read and FINAL are not in that measurement.
- **Write rate.** At most one row per token per commit window (2 seconds), only for tokens that had an event.

---

### robinhood.token_board

**Purpose.** The same state rows, but only for tokens active in the last 7 days. The board reads this table and nothing else.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 5 Query representation |
| Written by | materialized view on `token_state` |
| Engine | `ReplacingMergeTree(version)` |
| PARTITION BY | none |
| ORDER BY | `token` |
| PRIMARY KEY | `token` (same as the sort key) |
| Index granularity | 8,192 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | `token_board_mv` reads `token_state` and writes here |
| TTL | `last_activity_time + INTERVAL 7 DAY DELETE` |
| Other settings | `merge_with_ttl_timeout = 3600`, `non_replicated_deduplication_window = 10000` |

**Columns.** Identical to `token_state` (same names, types and codecs).

**Decisions.**

- **De-duplication window on this table (migration 0010, task R03).** A view's target needs its OWN `non_replicated_deduplication_window`: with `deduplicate_blocks_in_dependent_materialized_views = 1` the server hands a retried insert to the views even when the source table dropped it. Without the window a retried `token_state` insert was stored here a second time. The copy is the same row and FINAL hid it, so no figure was wrong; it was found by a physical row count (no FINAL) in the kill test. The same setting is on `tokens_by_creator` and `pools_by_token`.
- **Why a second copy.** The board is a list read ('best 100 of each stage among active tokens'). `token_state` is sorted by token, so active tokens are scattered through every granule and a list read would touch the whole table, growing with every token ever launched. This copy holds only the active set, so its size follows activity, not history.
- **TTL.** Rows leave this table 7 days after the token's last trade or lifecycle event. 7 days is the longest eligibility window of any board column; it is a storage bound, not the product rule. The product rule is in the query (new: 24 hours; graduating and graduated: 7 days; product decision 4) and can change without touching the table.
- **Leaving the board deletes nothing.** Only the copy in this table expires. The token's row in `token_state`, its trades, bars, balances and every other fact stay for good. A token that trades again reappears here with its full lifetime counters, because the fold writes its state row again.
- **Why a view.** One write by the fold feeds both tables, so they cannot disagree.
- **FINAL.** The board query uses FINAL here. The table is small (tens of thousands of rows, ESTIMATE), so the merge at read time is cheap. This is the only FINAL in the design.

**View definition.**

```sql
CREATE MATERIALIZED VIEW IF NOT EXISTS robinhood.token_board_mv
TO robinhood.token_board
AS
SELECT *
FROM robinhood.token_state
```

---

### robinhood.balances

**Purpose.** Signed balance changes per (token, holder), summed by the engine. The sum for a pair is the holder's balance.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 4 State |
| Written by | ingest lane |
| Engine | `AggregatingMergeTree` |
| PARTITION BY | none |
| ORDER BY | `(token, holder)` |
| PRIMARY KEY | `(token, holder)` (same as the sort key) |
| Index granularity | 1,024 |
| Secondary indexes | `bf_token` on `token`, `bloom_filter(0.01)`, GRANULARITY 1 |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `token` | `FixedString(20)` | `ZSTD(1)` | no | Token address. |
| `holder` | `FixedString(20)` | `ZSTD(1)` | no | Holder address. The zero address is never written (mint and burn change `token_state.supply_raw`). |
| `delta_raw` | `SimpleAggregateFunction(sum, Int256)` | `ZSTD(1)` | no | Net change in raw units. One row per pair per commit window; merges add them up. |
| `last_block` | `SimpleAggregateFunction(max, UInt64)` | `ZSTD(1)` | no | Latest block that changed the pair. |
| `transfers` | `SimpleAggregateFunction(sum, UInt64)` | `ZSTD(1)` | no | Number of transfers folded in. |

**Decisions.**

- **Why deltas.** A delta can be written without knowing the old balance. The alternative (store the absolute balance) forces the writer either to hold every holder of every token in memory or to read before each write. Today the ledger lives only in memory, covers about 1,000 tokens, and is lost on every restart (code).
- **Why not a transfers table.** No product statement reads individual transfers (audit). About 2 billion transfer rows would be stored for one consumer, the same shape as the Solana raw archive (597 GiB, one reader: MEASURED). Transfers stay in the raw archive, and the balance is the stored fact.
- **Engine.** AggregatingMergeTree with SimpleAggregateFunction columns. Same behaviour as SummingMergeTree, but the summing is stated per column and Int256 is explicit.
- **Partition.** None. The sum must meet in one partition. Time partitions would leave one row per month per pair forever.
- **Order.** `(token, holder)`: the holders panel reads one token. A wallet-first copy is not built because no wallet page exists (04b).
- **Reads never need FINAL.** `sum(delta_raw) GROUP BY holder` is correct whether parts are merged or not.
- **Scope.** Every ERC-20 Transfer on the chain, not only tracked tokens. A token is then complete from its first mint with no catch-up job and no 'tracked set'.
- **Reorg.** A removed transfer is undone by inserting the opposite delta.

---

### robinhood.candles_1m

**Purpose.** One-minute bars per token and quote: open, high, low, close in quote units and in dollars, volumes, counts, distinct traders. Serves the chart from 1 minute to 30 minutes and the rolling windows in the header.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 5 Query representation |
| Written by | materialized view on `trades` |
| Engine | `AggregatingMergeTree` |
| PARTITION BY | `toYYYYMM(bucket)` |
| ORDER BY | `(token, quote_token, bucket)` |
| PRIMARY KEY | `(token, quote_token, bucket)` (same as the sort key) |
| Index granularity | 1,024 |
| Secondary indexes | `bf_token` on `token`, `bloom_filter(0.01)`, GRANULARITY 1 |
| Projections | none |
| Materialized view | `candles_1m_mv` reads `trades` and writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `token` | `FixedString(20)` | `ZSTD(1)` | no | Token address. |
| `quote_token` | `FixedString(20)` | `ZSTD(1)` | no | Quote asset of the trades in this bar. A token has one series per quote. |
| `bucket` | `DateTime` | `Delta, ZSTD(1)` | no | Start of the bar. |
| `open` | `AggregateFunction(argMin, Float64, UInt64)` | `ZSTD(1)` | no | First price by chain position. |
| `close` | `AggregateFunction(argMax, Float64, UInt64)` | `ZSTD(1)` | no | Last price by chain position. |
| `high` | `SimpleAggregateFunction(max, Float64)` | `ZSTD(1)` | no | Highest price. |
| `low` | `SimpleAggregateFunction(min, Float64)` | `ZSTD(1)` | no | Lowest price. |
| `open_usd` | `AggregateFunction(argMin, Float64, UInt64)` | `ZSTD(1)` | no | First dollar price per raw token unit, among trades that had a rate. |
| `close_usd` | `AggregateFunction(argMax, Float64, UInt64)` | `ZSTD(1)` | no | Last dollar price. |
| `high_usd` | `SimpleAggregateFunction(max, Float64)` | `ZSTD(1)` | no | Highest dollar price. 0 when no trade had a rate. |
| `low_usd` | `SimpleAggregateFunction(min, Float64)` | `ZSTD(1)` | no | Lowest dollar price. +inf when no trade had a rate. |
| `volume_token_raw` | `SimpleAggregateFunction(sum, UInt256)` | `ZSTD(1)` | no | Token volume, raw. |
| `volume_quote_raw` | `SimpleAggregateFunction(sum, UInt256)` | `ZSTD(1)` | no | Gross quote volume, raw. |
| `buy_volume_quote_raw` | `SimpleAggregateFunction(sum, UInt256)` | `ZSTD(1)` | no | Gross quote volume of buys. |
| `volume_usd` | `SimpleAggregateFunction(sum, Float64)` | `ZSTD(1)` | no | Dollar volume. |
| `buy_volume_usd` | `SimpleAggregateFunction(sum, Float64)` | `ZSTD(1)` | no | Dollar volume of buys. |
| `trades` | `SimpleAggregateFunction(sum, UInt64)` | `ZSTD(1)` | no | Trade count. |
| `buys` | `SimpleAggregateFunction(sum, UInt64)` | `ZSTD(1)` | no | Buy count. |
| `traders` | `AggregateFunction(uniq, FixedString(20))` | `ZSTD(1)` | no | Distinct traders, as a mergeable sketch (approximate above a few thousand). |

**Decisions.**

- **De-duplication window on this table (found by test T1 on ft-1, 2026-11-24).** A view's target needs its OWN `non_replicated_deduplication_window`. Without it a retried insert was dropped from `trades` but counted a second time here: 3 trades, 6 in the bars. With it, the retry is dropped everywhere (`evidence/phase4/ft1-tests/T1_T2_dedup*.txt`). The same setting is on `candles_1h` and `token_trader_stats`.
- **Why a stored bar at all.** A day of 1-minute bars for a busy token can be hundreds of thousands of trades. The bar table turns that into at most 1,440 rows.
- **Why not 1-second bars.** On Solana four 1-second candle views take 8,119 of the 10,171 seconds a day spent in insert-time views (MEASURED). With trades sorted by token, a 1-second chart of 1,000 bars is a read of about 17 minutes of one token's trades, straight from `trades` (query C3).
- **Dollars in the bar.** The chart has no dollar series today because dollars are never stored (code). The rate is fixed on the trade at write time, so the dollar bar is as final as the trade.
- **Key includes the quote.** A token can trade against more than one quote. Prices in different quotes cannot share a bar. The chart reads the primary quote; the dollar chart merges all quotes.
- **Engine.** AggregatingMergeTree. Open and close are argMin and argMax states keyed by chain position, so the result does not depend on insert order or on how parts merge.
- **Partition.** By month, same reasons as `trades`.
- **TTL.** None. The existing table expires after 30 days and the API then falls back to raw trades (two code paths). Keeping the bars costs an estimated 20 to 35 GB a year and leaves one path.

**View definition.**

```sql
CREATE MATERIALIZED VIEW IF NOT EXISTS robinhood.candles_1m_mv
TO robinhood.candles_1m
AS
SELECT
    token,
    quote_token,
    toStartOfMinute(block_time) AS bucket,
    argMinState(price_raw, block_number * 1048576 + log_index) AS open,
    argMaxState(price_raw, block_number * 1048576 + log_index) AS close,
    max(price_raw) AS high,
    min(price_raw) AS low,
    argMinState(price_raw * usd_per_quote_raw,
                if(usd_per_quote_raw > 0, block_number * 1048576 + log_index, 18446744073709551615)) AS open_usd,
    argMaxState(price_raw * usd_per_quote_raw,
                if(usd_per_quote_raw > 0, block_number * 1048576 + log_index, 0)) AS close_usd,
    max(price_raw * usd_per_quote_raw) AS high_usd,
    min(if(usd_per_quote_raw > 0, price_raw * usd_per_quote_raw, inf)) AS low_usd,
    sum(token_amount_raw) AS volume_token_raw,
    sum(quote_amount_raw) AS volume_quote_raw,
    sumIf(quote_amount_raw, side = 'buy') AS buy_volume_quote_raw,
    sum(toFloat64(quote_amount_raw) * usd_per_quote_raw) AS volume_usd,
    sumIf(toFloat64(quote_amount_raw) * usd_per_quote_raw, side = 'buy') AS buy_volume_usd,
    count() AS trades,
    countIf(side = 'buy') AS buys,
    uniqState(trader) AS traders
FROM robinhood.trades
GROUP BY token, quote_token, bucket
```

---

### robinhood.candles_1h

**Purpose.** One-hour bars. Serves chart resolutions from 1 hour to 1 day, so a 2,000-bar daily chart reads 48,000 rows, not 2.9 million one-minute rows.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 5 Query representation |
| Written by | materialized view on `trades` |
| Engine | `AggregatingMergeTree` |
| PARTITION BY | `toYear(bucket)` |
| ORDER BY | `(token, quote_token, bucket)` |
| PRIMARY KEY | `(token, quote_token, bucket)` (same as the sort key) |
| Index granularity | 1,024 |
| Secondary indexes | `bf_token` on `token`, `bloom_filter(0.01)`, GRANULARITY 1 |
| Projections | none |
| Materialized view | `candles_1h_mv` reads `trades` and writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `token` | `FixedString(20)` | `ZSTD(1)` | no | Token address. |
| `quote_token` | `FixedString(20)` | `ZSTD(1)` | no | Quote asset of the trades in this bar. A token has one series per quote. |
| `bucket` | `DateTime` | `Delta, ZSTD(1)` | no | Start of the bar. |
| `open` | `AggregateFunction(argMin, Float64, UInt64)` | `ZSTD(1)` | no | First price by chain position. |
| `close` | `AggregateFunction(argMax, Float64, UInt64)` | `ZSTD(1)` | no | Last price by chain position. |
| `high` | `SimpleAggregateFunction(max, Float64)` | `ZSTD(1)` | no | Highest price. |
| `low` | `SimpleAggregateFunction(min, Float64)` | `ZSTD(1)` | no | Lowest price. |
| `open_usd` | `AggregateFunction(argMin, Float64, UInt64)` | `ZSTD(1)` | no | First dollar price per raw token unit, among trades that had a rate. |
| `close_usd` | `AggregateFunction(argMax, Float64, UInt64)` | `ZSTD(1)` | no | Last dollar price. |
| `high_usd` | `SimpleAggregateFunction(max, Float64)` | `ZSTD(1)` | no | Highest dollar price. 0 when no trade had a rate. |
| `low_usd` | `SimpleAggregateFunction(min, Float64)` | `ZSTD(1)` | no | Lowest dollar price. +inf when no trade had a rate. |
| `volume_token_raw` | `SimpleAggregateFunction(sum, UInt256)` | `ZSTD(1)` | no | Token volume, raw. |
| `volume_quote_raw` | `SimpleAggregateFunction(sum, UInt256)` | `ZSTD(1)` | no | Gross quote volume, raw. |
| `buy_volume_quote_raw` | `SimpleAggregateFunction(sum, UInt256)` | `ZSTD(1)` | no | Gross quote volume of buys. |
| `volume_usd` | `SimpleAggregateFunction(sum, Float64)` | `ZSTD(1)` | no | Dollar volume. |
| `buy_volume_usd` | `SimpleAggregateFunction(sum, Float64)` | `ZSTD(1)` | no | Dollar volume of buys. |
| `trades` | `SimpleAggregateFunction(sum, UInt64)` | `ZSTD(1)` | no | Trade count. |
| `buys` | `SimpleAggregateFunction(sum, UInt64)` | `ZSTD(1)` | no | Buy count. |
| `traders` | `AggregateFunction(uniq, FixedString(20))` | `ZSTD(1)` | no | Distinct traders, as a mergeable sketch (approximate above a few thousand). |

**Decisions.**

- **Fed from `trades`, not from `candles_1m`.** A view chained on another view's target sees only inserted blocks and makes failures harder to reason about. Two independent views on one insert are simpler and each can be rebuilt alone.
- **Partition.** By year: 60 times fewer rows than the 1-minute table.

**View definition.**

```sql
CREATE MATERIALIZED VIEW IF NOT EXISTS robinhood.candles_1h_mv
TO robinhood.candles_1h
AS
SELECT
    token,
    quote_token,
    toStartOfHour(block_time) AS bucket,
    argMinState(price_raw, block_number * 1048576 + log_index) AS open,
    argMaxState(price_raw, block_number * 1048576 + log_index) AS close,
    max(price_raw) AS high,
    min(price_raw) AS low,
    argMinState(price_raw * usd_per_quote_raw,
                if(usd_per_quote_raw > 0, block_number * 1048576 + log_index, 18446744073709551615)) AS open_usd,
    argMaxState(price_raw * usd_per_quote_raw,
                if(usd_per_quote_raw > 0, block_number * 1048576 + log_index, 0)) AS close_usd,
    max(price_raw * usd_per_quote_raw) AS high_usd,
    min(if(usd_per_quote_raw > 0, price_raw * usd_per_quote_raw, inf)) AS low_usd,
    sum(token_amount_raw) AS volume_token_raw,
    sum(quote_amount_raw) AS volume_quote_raw,
    sumIf(quote_amount_raw, side = 'buy') AS buy_volume_quote_raw,
    sum(toFloat64(quote_amount_raw) * usd_per_quote_raw) AS volume_usd,
    sumIf(toFloat64(quote_amount_raw) * usd_per_quote_raw, side = 'buy') AS buy_volume_usd,
    count() AS trades,
    countIf(side = 'buy') AS buys,
    uniqState(trader) AS traders
FROM robinhood.trades
GROUP BY token, quote_token, bucket
```

---

### robinhood.token_trader_stats

**Purpose.** Running totals per (token, trader, quote): tokens and quote bought and sold, counts, first and last trade. Serves the top traders tab and the trade columns of the holders tab.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 5 Query representation |
| Written by | materialized view on `trades` |
| Engine | `AggregatingMergeTree` |
| PARTITION BY | none |
| ORDER BY | `(token, trader, quote_token)` |
| PRIMARY KEY | `(token, trader, quote_token)` (same as the sort key) |
| Index granularity | 1,024 |
| Secondary indexes | `bf_token` on `token`, `bloom_filter(0.01)`, GRANULARITY 1 |
| Projections | none |
| Materialized view | `token_trader_stats_mv` reads `trades` and writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `token` | `FixedString(20)` | `ZSTD(1)` | no | Token address. |
| `trader` | `FixedString(20)` | `ZSTD(1)` | no | Trader (`trades.trader`). |
| `quote_token` | `FixedString(20)` | `ZSTD(1)` | no | Quote asset. Kept in the key because raw quote amounts of different assets cannot be added. |
| `buys` | `SimpleAggregateFunction(sum, UInt64)` | `ZSTD(1)` | no | Buy count. |
| `sells` | `SimpleAggregateFunction(sum, UInt64)` | `ZSTD(1)` | no | Sell count. |
| `bought_token_raw` | `SimpleAggregateFunction(sum, UInt256)` | `ZSTD(1)` | no | Tokens bought. |
| `sold_token_raw` | `SimpleAggregateFunction(sum, UInt256)` | `ZSTD(1)` | no | Tokens sold. |
| `spent_quote_raw` | `SimpleAggregateFunction(sum, UInt256)` | `ZSTD(1)` | no | Quote paid on buys, gross. |
| `received_quote_raw` | `SimpleAggregateFunction(sum, UInt256)` | `ZSTD(1)` | no | Quote received on sells, net of fee and tax. |
| `spent_usd` | `SimpleAggregateFunction(sum, Float64)` | `ZSTD(1)` | no | Dollars paid, at each trade's rate. |
| `received_usd` | `SimpleAggregateFunction(sum, Float64)` | `ZSTD(1)` | no | Dollars received. |
| `first_time` | `SimpleAggregateFunction(min, DateTime)` | `ZSTD(1)` | no | First trade time. |
| `last_time` | `SimpleAggregateFunction(max, DateTime)` | `ZSTD(1)` | no | Last trade time. |

**Decisions.**

- **Why it exists.** Top traders and the holders tab both need per-wallet totals over a token's whole trade history. Today that is a per-request aggregate over all of the token's trades, or a daily rollup with a 90-day limit and a fallback (code).
- **Additive only.** Every column is a sum, min or max. No state has to be read back. After a reorganisation the affected tokens are rebuilt from their trades (04c section 6).
- **Realized profit is computed at read.** From the four totals, with the same average-cost formula the API uses now. It is arithmetic on one row, not stored.
- **Partition.** None, so a pair's rows meet and merge. No 90-day TTL: the totals are lifetime.
- **No wallet-first mirror.** Nothing reads 'all tokens of a wallet' today. Building the mirror later is one INSERT SELECT from this table (04h).

**View definition.**

```sql
CREATE MATERIALIZED VIEW IF NOT EXISTS robinhood.token_trader_stats_mv
TO robinhood.token_trader_stats
AS
SELECT
    token,
    trader,
    quote_token,
    countIf(side = 'buy') AS buys,
    countIf(side = 'sell') AS sells,
    sumIf(token_amount_raw, side = 'buy') AS bought_token_raw,
    sumIf(token_amount_raw, side = 'sell') AS sold_token_raw,
    sumIf(quote_amount_raw, side = 'buy') AS spent_quote_raw,
    sumIf(toUInt256(quote_amount_raw - fee_raw - tax_raw), side = 'sell') AS received_quote_raw,
    sumIf(toFloat64(quote_amount_raw) * usd_per_quote_raw, side = 'buy') AS spent_usd,
    sumIf(toFloat64(quote_amount_raw - fee_raw - tax_raw) * usd_per_quote_raw, side = 'sell') AS received_usd,
    min(block_time) AS first_time,
    max(block_time) AS last_time
FROM robinhood.trades
GROUP BY token, trader, quote_token
```

---

### robinhood.quote_prices_1m

**Purpose.** Dollar rate of each verified quote asset per minute, measured from this chain's own pools. The rate stamped on a trade in minute M is the row for minute M-1.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 3 Events (derived from pool swaps) |
| Written by | ingest lane (pricing step) |
| Engine | `ReplacingMergeTree(ver)` |
| PARTITION BY | `toYear(minute)` |
| ORDER BY | `(quote_token, minute)` |
| PRIMARY KEY | `(quote_token, minute)` (same as the sort key) |
| Index granularity | 8,192 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `quote_token` | `FixedString(20)` | `ZSTD(1)` | no | Quote asset. |
| `minute` | `DateTime` | `Delta, ZSTD(1)` | no | Start of the minute the swaps happened in. |
| `usd_per_unit` | `Float64` | `ZSTD(1)` | no | Dollars per whole unit (median of pool mid prices in the minute). |
| `swaps` | `UInt32` | `ZSTD(1)` | no | Swaps that contributed. |
| `source` | `Enum8('peg' = 1, 'onchain' = 2, 'carried' = 3, 'external' = 4)` | `ZSTD(1)` | no | carried: no swap in the minute, previous rate kept. |
| `ver` | `UInt64` | `ZSTD(1)` | no | Decoder version. |

**Decisions.**

- **Why stored.** Today the rate lives only in memory, is refreshed every 30 seconds, and falls back to an outside price feed. A trade's dollar value therefore depends on when it is read and cannot be reproduced (code). A stored per-minute rate makes the dollar value of history a pure function of chain data.
- **Previous minute.** Using the closed minute avoids looking ahead in a replay and makes one large swap unable to set its own valuation.
- **Size.** 58 assets times 525,600 minutes is 30 million rows a year at most.

---

### robinhood.checkpoints

**Purpose.** Where the fold has reached. One row per committed window.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 6 Control |
| Written by | ingest lane |
| Engine | `MergeTree` |
| PARTITION BY | none |
| ORDER BY | `(lane, seq)` |
| PRIMARY KEY | `(lane, seq)` (same as the sort key) |
| Index granularity | 8,192 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `lane` | `LowCardinality(String)` | `ZSTD(1)` | no | 'ingest' for the fold, 'enrich', 'export'. |
| `seq` | `UInt64` | `T64, ZSTD(1)` | no | Window number: window end block. |
| `block_number` | `UInt64` | `T64, ZSTD(1)` | no | Last block fully written. |
| `block_hash` | `FixedString(32)` | `NONE` | no | Hash of that block as the fold saw it. |
| `fork_epoch` | `UInt32` | `ZSTD(1)` | no | Raised by one on every reorg repair. Part of every insert token. |
| `written_at` | `DateTime64(3)` | `ZSTD(1)` | no | Wall clock of the write. |

**Decisions.**

- **Append only.** Today the cursor is a read-modify-write of one row: two statements per advance (code). Here it is one insert, and the reader takes the highest `seq` (the newest row when two share a `seq`).
- **TTL.** None (removed by migration 0002). The table had a 30-day TTL. An indexer stopped for longer lost its only `ingest` row, and the next start began 2,000 blocks behind the head with every block in between missing (audit defect D13). The rows are small (43,200 a day for the live lane); pruning all but the newest row per lane is a job to add, never a TTL on the row the fold resumes from.

---

### robinhood.ingest_log

**Purpose.** One row per table per committed window: how many rows went in. Lets a restart see which inserts of an interrupted window already landed.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 6 Control |
| Written by | ingest lane |
| Engine | `MergeTree` |
| PARTITION BY | none |
| ORDER BY | `(window_start, table_name)` |
| PRIMARY KEY | `(window_start, table_name)` (same as the sort key) |
| Index granularity | 8,192 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `window_start` | `UInt64` | `T64, ZSTD(1)` | no | First block of the window. |
| `window_end` | `UInt64` | `T64, ZSTD(1)` | no | Last block of the window. |
| `fork_epoch` | `UInt32` | `ZSTD(1)` | no | Fork epoch of the write. |
| `table_name` | `LowCardinality(String)` | `ZSTD(1)` | no | Target table. |
| `rows` | `UInt64` | `T64, ZSTD(1)` | no | Rows inserted. |
| `written_at` | `DateTime64(3)` | `ZSTD(1)` | no | Wall clock. |
| `selection_version` | `UInt32 DEFAULT 0` | `ZSTD(1)` | no | Version of the selection rule the window was written with (`SELECTION_VERSION` in the indexer's `select.rs`): which logs are decoded and kept in `raw_logs`. Versions start at 1. 0 = not recorded: a row written before the column existed or by an older binary. Added by migration 0003. |
| `decoder_version` | `UInt32 DEFAULT 0` | `ZSTD(1)` | no | Version of the decoders the window was written with (`DECODER_VERSION` in the indexer's `fold.rs`): how a selected log becomes rows. Starts at 1; 0 = not recorded. Added by migration 0003. |
| `router_list_version` | `UInt32 DEFAULT 0` | `ZSTD(1)` | no | Version of the router list the window was written with (`ROUTER_LIST_VERSION`): which addresses make the trader the transaction sender. Starts at 1; 0 = not recorded. Added by migration 0003, so it is the last column. |

**Decisions.**

- **TTL.** None (removed by migration 0011). The table had a 14-day TTL. Since migration 0003 every row carries the three versions its window was written with, and a correction run reads them to find the windows an older decoder wrote. After 14 days those rows were gone and an old window read 'not recorded' (review finding F09). The rows are small; pruning, if ever wanted, is a job that knows which windows a correction no longer needs, never a TTL.
- **Role.** Second guard behind the insert token (04c section 5). Also the simplest audit of rows per table per window. After a restart the fold reads the `balances` row of the one window in doubt: present means every table of that window was written.
- **De-duplication window.** A plain MergeTree: without the window a retried commit doubled the window's rows, and the load scripts compare trade counts against this table (audit defect D1).

---

### robinhood.reorg_log

**Purpose.** One row per detected reorganisation and its repair.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 6 Control |
| Written by | ingest lane |
| Engine | `MergeTree` |
| PARTITION BY | none |
| ORDER BY | `detected_at` |
| PRIMARY KEY | `detected_at` (same as the sort key) |
| Index granularity | 8,192 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `detected_at` | `DateTime64(3)` | `ZSTD(1)` | no | Wall clock. |
| `fork_block` | `UInt64` | `ZSTD(1)` | no | First block that changed. |
| `depth` | `UInt32` | `ZSTD(1)` | no | Blocks replaced. |
| `old_hash` | `FixedString(32)` | `NONE` | no | Hash we had. |
| `new_hash` | `FixedString(32)` | `NONE` | no | Hash the chain has now. |
| `fork_epoch` | `UInt32` | `ZSTD(1)` | no | New fork epoch. |
| `trades_removed` | `UInt64` | `ZSTD(1)` | no | Trade rows removed. |
| `status` | `Enum8('detected' = 1, 'repaired' = 2, 'needs_operator' = 3)` | `ZSTD(1)` | no | Outcome. |

**Decisions.**

- **Role.** No reorg has ever been recorded on this chain and nothing measures them today (code). This table is how the real depth gets measured.

---

### robinhood.correction_log

**Purpose.** Two rows per correction run: 'started' before anything is deleted, 'done' when it has finished. A correction deletes the rows of a scope (a block range, optionally one venue), decodes the scope again and rebuilds what is derived from it. A reorganisation repair is the same run from the window that holds the fork block.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 6 Control |
| Written by | ingest lane (correction runs and reorg repair) |
| Engine | `MergeTree` |
| PARTITION BY | none |
| ORDER BY | `(run_id, status)` |
| PRIMARY KEY | `(run_id, status)` (same as the sort key) |
| Index granularity | 8,192 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `run_id` | `UInt64` | `ZSTD(1)` | no | Wall clock of the start of the run, in milliseconds. Also the middle of the run's insert tokens (`<table>:fix:<run id>:<window>`). |
| `kind` | `Enum8('correction' = 1, 'reorg' = 2)` | `ZSTD(1)` | no | An operator's correction, or the repair of a reorganisation. |
| `status` | `Enum8('started' = 1, 'done' = 2)` | `ZSTD(1)` | no | A run with a 'started' row and no 'done' row stopped half way: run it again with the same scope. |
| `from_block` | `UInt64` | `ZSTD(1)` | no | First block of the scope. |
| `to_block` | `UInt64` | `ZSTD(1)` | no | Last block of the scope. |
| `venue` | `LowCardinality(String)` | `ZSTD(1)` | no | The one venue corrected. Empty = every venue. |
| `fork_epoch` | `UInt32` | `ZSTD(1)` | no | Fork epoch the scope's rows had before the run. |
| `selection_version_before` | `UInt32` | `ZSTD(1)` | no | Lowest `selection_version` in `ingest_log` over the scope's windows. 0 = not recorded. |
| `decoder_version_before` | `UInt32` | `ZSTD(1)` | no | Lowest `decoder_version` over the scope's windows. 0 = not recorded. |
| `router_list_version_before` | `UInt32` | `ZSTD(1)` | no | Lowest `router_list_version` over the scope's windows. 0 = not recorded. |
| `selection_version_after` | `UInt32` | `ZSTD(1)` | no | `SELECTION_VERSION` of the binary that ran the correction. |
| `decoder_version_after` | `UInt32` | `ZSTD(1)` | no | `DECODER_VERSION` of that binary. |
| `router_list_version_after` | `UInt32` | `ZSTD(1)` | no | `ROUTER_LIST_VERSION` of that binary. |
| `tokens_affected` | `UInt64` | `ZSTD(1)` | no | Tokens whose bars, trader totals or state were rebuilt. |
| `trades_removed` | `UInt64` | `ZSTD(1)` | no | Rows deleted from `trades`. |
| `events_removed` | `UInt64` | `ZSTD(1)` | no | Rows deleted from `token_events`. |
| `trades_added` | `UInt64` | `ZSTD(1)` | no | Rows written to `trades` by the run. Says nothing when `added_known` is 0. |
| `events_added` | `UInt64` | `ZSTD(1)` | no | Rows written to `token_events` by the run. Says nothing when `added_known` is 0. |
| `added_known` | `UInt8` | `ZSTD(1)` | no | 1 = the two `_added` counts were counted. 0 = NOT COUNTED: a reorg repair removes rows and the live fold writes the new ones. |
| `balance_rows_added` | `UInt64` | `ZSTD(1)` | no | Rows written to `balances` (opposite deltas, and new deltas when asked). |
| `states_rebuilt` | `UInt64` | `ZSTD(1)` | no | `token_state` rows written from the tables by the state builder. |
| `written_at` | `DateTime64(3)` | `ZSTD(1)` | no | Wall clock of the row. |

**Decisions.**

- **Role.** An insert token stops a duplicate, it cannot fix a wrong row (archive and replay design 10.3). This table is the record of every run that rewrote rows: scope, versions before and after, rows removed and added. Added by migration 0006.
- **Two rows, no update.** Append only, like every control table. The 'done' row carries the counts; the 'started' row proves a run began even when it never finished.

---

### robinhood.archive_exports

**Purpose.** One row per archive folder and dataset written to Azure Blob. A raw partition may be dropped only when its row here says verified.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 6 Control |
| Written by | export job |
| Engine | `ReplacingMergeTree(exported_at)` |
| PARTITION BY | none |
| ORDER BY | `(folder, dataset)` |
| PRIMARY KEY | `(folder, dataset)` (same as the sort key) |
| Index granularity | 8,192 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | none |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `folder` | `UInt32` | `ZSTD(1)` | no | Block number divided by 1,000,000. |
| `dataset` | `LowCardinality(String)` | `ZSTD(1)` | no | 'blocks', 'transactions' or 'logs'. |
| `rows` | `UInt64` | `ZSTD(1)` | no | Rows written. |
| `bytes` | `UInt64` | `ZSTD(1)` | no | Parquet bytes. |
| `checksum` | `UInt64` | `ZSTD(1)` | no | Hash over the exported keys, recomputed from the Parquet file after the write. |
| `verified` | `UInt8` | `ZSTD(1)` | no | 1 when the re-read matched. |
| `exported_at` | `DateTime` | `ZSTD(1)` | no | When. |

**Decisions.**

- **Role.** The gate between the hot tail and the archive.

---

### robinhood.cohort_members

**Purpose.** Which wallets belong to a launch cohort of a token: sniper, bundler or insider. One row per (token, cohort, wallet). The table records the RESULT of detection, not how it was detected, so a detector can be improved or replaced without changing the schema.

| Property | Value |
|---|---|
| Database | `robinhood` |
| Layer | 4 State |
| Written by | ingest lane (cohort detectors) |
| Engine | `ReplacingMergeTree(ver)` |
| PARTITION BY | none |
| ORDER BY | `(token, cohort, wallet)` |
| PRIMARY KEY | `(token, cohort, wallet)` (same as the sort key) |
| Index granularity | 1,024 |
| Secondary indexes | none |
| Projections | none |
| Materialized view | none writes here |
| TTL | none |
| Other settings | `non_replicated_deduplication_window = 10000` |

| Column | Type | Codec | Nullable | Meaning |
|---|---|---|---|---|
| `token` | `FixedString(20)` | `ZSTD(1)` | no | Token address. |
| `cohort` | `Enum8('sniper' = 1, 'bundler' = 2, 'insider' = 3)` | `ZSTD(1)` | no | Which cohort. A wallet in two cohorts has two rows. A new cohort kind is a new enum value, not a new column. |
| `wallet` | `FixedString(20)` | `ZSTD(1)` | no | The buyer wallet (`trades.trader`), never a router. |
| `is_member` | `UInt8` | `ZSTD(1)` | no | 1 = member. 0 = a later detector run withdrew the label. Lets a better detector take a label back without a delete. |
| `detector` | `LowCardinality(String)` | `ZSTD(1)` | no | Name of the rule that decided, for example 'launch_window_v1'. Free text on purpose. |
| `detector_version` | `UInt16` | `ZSTD(1)` | no | Version of that rule. |
| `first_block` | `UInt64` | `T64, ZSTD(1)` | no | Block of the event that put the wallet in the cohort. |
| `ver` | `UInt64` | `T64, ZSTD(1)` | no | detector_version * 2^48 + the block NUMBER of the decision (`first_block`, the low 48 bits; `cohorts.rs` `member_ver`). The log index is not in it: block * 2^20 + log index would pass 2^48 at block 268 million. Highest wins, so a newer detector overrides an older one. |

**Decisions.**

- **Product decision.** Sniper, bundler and insider labels are required for every launchpad (Anand, 2026-11-23, 04k decision 1).
- **Independent of the detector.** The row says who is in a cohort and which rule said so. Nothing in the table is specific to a launchpad or to today's rules (20-block window, 4 buys in a block, token received from the creator). Replacing a rule means writing rows with a higher `detector_version`.
- **Unknown is not 'none'.** Whether a cohort could be judged at all for a token is stored on the token (`token_state.sniper_known` and the two like it). A token with no creator has `insider_known = 0` and shows 'unknown', not 0%.
- **Order.** `(token, cohort, wallet)`: every read is 'the members of this token', optionally one cohort. The set is small (tens to hundreds of wallets), so the tape, holders, top traders and chart marks fetch it once and match in the API.
- **Engine.** ReplacingMergeTree on `ver`. Read with FINAL: the per-token set is tiny.
- **Why the holdings are not here.** How much a cohort still holds changes with every transfer. That is state and lives in `token_state`. This table changes only when membership changes.

---

---

## 3a. The raw archive database `robinhood_raw` (migration 0012)

Owner decisions D9 and D11 (2026-11-25): while the decoders are being proven, ALL raw data stays inside ClickHouse, history and live, in a second database named after the product one (`<db>_raw`, so `robinhood_raw`). The product database can then be rebuilt from it without reading Blob (`HOOD_RAW_SOURCE=clickhouse`). The daily export of finished folders to Blob (decision D1) is cancelled until the owner says the decoding is reliable; the raw data then moves to Blob in one go.

The three tables keep the archive's own shape, the HyperSync Parquet column names and types, every column Nullable, so a rebuild reads history and live rows with one reader. They break the rules of section 1 on purpose (Nullable, hashes as `String`, no codecs): they are a copy of the archive files, not product tables.

| Table | Sort key | Partition | Filled by |
|---|---|---|---|
| `robinhood_raw.blocks` | `number` | `intDiv(ifNull(number, 0), 1000000)` | history: loaded by hand from Blob; live: view `robinhood.raw_blocks_to_archive_mv` on `robinhood.blocks` |
| `robinhood_raw.transactions` | `(block_number, transaction_index)` | `intDiv(ifNull(block_number, 0), 1000000)` | history as above; live: `robinhood.raw_transactions_to_archive_mv` on `robinhood.raw_transactions` |
| `robinhood_raw.logs` | `(block_number, log_index)` | `intDiv(ifNull(block_number, 0), 1000000)` | history as above; live: `robinhood.raw_logs_to_archive_mv` on `robinhood.raw_logs` |

All three carry `allow_nullable_key = 1` and `non_replicated_deduplication_window = 10000`. `transactions` has two columns the Parquet files do not have: `input` (the full calldata) and `input_known`, NULL on every archive row. The column-by-column conversion, the reorganisation repair, the one-time copy and the boot guard that stops a range being stored twice are in `14-raw-live-to-archive.md` of the repository documents. The DDL is the migration's own text, appended to `robinhood_v1.sql` unchanged.

Measured on the testing cluster, 2026-11-25, after the load of blocks 0 to 122,923,203 (`evidence/raw-load-2026-11-25/totals.txt`): 122,923,203 blocks, 1,247,166,691 transactions, 2,783,440,941 logs.

---

## 4. What was checked, and what was not

**Note, 2026-11-28 (task W3).** This section records the FIRST checks, made on 2026-11-24 before anything was created. It is kept as written. Since then: the DDL is executed by the migrations in CI on ClickHouse 25.3 and on the testing cluster (25.3.8); the tests of 04j section 4 were run there (`05-ft1-test-results.md`); every statement was run on loaded data (`review/Q01-statements-on-real-clickhouse.md`); and the database was rebuilt and checked (`evidence/rebuild-tail2-2026-11-25/checks.txt`). So the rows of "Not checked" below are now checked on 25.3. None of it has run on 24.8, the production version: the list of what to re-check there is in `18-rollout-runbook.md`. The table count below (23) is the count at that time; `correction_log` (migration 0006) made it 24.

All checks ran on the production server (ClickHouse 24.8.14.39) in a read-only session. Nothing was created and no stored data was read.

| Check | Method | Result | Evidence |
|---|---|---|---|
| Every `CREATE TABLE` parses | `EXPLAIN SYNTAX CREATE TABLE ...` (the server's parser; creates nothing) | 23 of 23 pass | `evidence/phase4/validation/ddl_syntax_check.txt` |
| Every view body is valid and returns the columns its target expects | The source table name is replaced by `null('<column list>')`, an empty typed input, and the SELECT is analysed with `DESCRIBE` | 6 of 6 pass; names and types match the target tables | `evidence/phase4/validation/query_typecheck.txt` |
| Every product and operational query is valid against these column types | Same method, 32 queries | 32 of 32 pass | same file |
| Every query runs | Executed on the empty typed inputs | 32 of 32 run | `evidence/phase4/validation/query_execute_empty.txt` |
| The candle arithmetic is right | The 1-minute view body run on 3 hand-made trades given through `values()` | Open, close, high, low, dollar open and close, counts, distinct traders and volumes all match the hand calculation | same file |

**Changed after those checks (roadmap phase 8, task T08, 2026-11-24).** The table above describes the schema and the 32 statements as they were when the server checks ran. Since then `launch_time` was added to `token_state`, `token_board` and `tokens_by_creator` (migration 0007), the `tokens_by_creator_mv` body gained that column, and the query file grew to 39 statements, of which 13 are new or changed. None of that has been through a server. It passed the offline check only, which compares names and not types (`evidence/phase4/validation/check_queries_offline.py`, result in `query_offline_check.txt`): every statement's columns exist in this schema, every view returns its target's columns, and the migration files produce the columns and view bodies printed here. Migration 0007 itself has not been executed anywhere. 04g marks each statement that still needs the server checks.

**Changed after those checks (roadmap phase 6, task T06d, 2026-11-24).** Migration `0008_pool_liquidity.sql` adds `liquidity_active_raw`, `liquidity_sqrt_price_x96` and `liquidity_tick` as the last columns of `token_state` and `token_board` (what the fold tracks of a Uniswap v3 or v4 main market), and the meaning of the two reserve columns and of `liquidity_known` is now stated per market kind. No statement of 04g reads the three new columns. Migration 0008 has not been executed anywhere: the unit tests check its column names and order against the fold's insert list, nothing checks it on a server yet.

**Not checked, and why.**

| Not checked | Why | What it needs |
|---|---|---|
| That the `CREATE TABLE` statements execute (codec and type combinations, settings) | `EXPLAIN SYNTAX` parses only. Creating a table needs a writable server. | A scratch ClickHouse |
| `CREATE MATERIALIZED VIEW` syntax | `EXPLAIN SYNTAX` does not accept this statement. The view bodies were checked instead. | A scratch ClickHouse |
| Any read or merge figure in this design | No Robinhood data is loaded anywhere I can reach. The testing cluster that held the old lane is stopped, and I could not run a local ClickHouse in this session (the binary download was not permitted, and Docker is not running). | A scratch ClickHouse loaded with a few archive folders |
| Insert deduplication through the views, lightweight deletes, TTL on the replacing board table | Behaviour depends on the server version and settings and must be seen, not assumed. | The same scratch server. The exact tests are listed in 04j section 4. |

So every number about this design's own performance in these documents is an ESTIMATE from row counts and from Solana measurements. None is a measurement of this schema.

## 5. What is deliberately not in the schema

| Left out | Reason | Where it is covered |
|---|---|---|
| A `transfers` table | No reader. The balance is the stored fact; transfers stay in the archive. | 04b, 04h (W3) |
| 1-second candles | Served from `trades`, which is sorted by token. | 04h (W4) |
| `trades_secondary` | No reader (audit). Swaps in pools without a verified quote stay in the raw archive. | 04b |
| Holder snapshot tables (`holders`, `token_holders`) | Replaced by `balances` (durable) and `token_state` (figures). | 04h (W3) |
| Wallet-first tables (a wallet's trades, a wallet's balances) | No wallet page exists. Can be built later from stored rows without touching the chain. | 04b, 04j |
| `is_deleted`, `ver`, `writer_epoch` on event rows | Event rows are immutable. | 04c |
| Per-row decimals and `_known` flags on trades | Decimals belong to the token, in `token_meta`. | section 1 |
| Projections | None used. Lightweight deletes (the reorg repair) and projections interact badly, and a replacing table's projection can return replaced rows. | 04c |
