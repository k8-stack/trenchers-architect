# BNB Chain physical schema design (phase 4b)

**Purpose.** Choose, for every table of the BNB ClickHouse database `bnb`, the engine, `ORDER BY`, partitioning, granularity, codecs, deduplication window, TTL and skip indexes from the measured BNB workload and the measured reads, and say for each table why it differs from Robinhood's (lesson L1: derive the schema from the reads).

**Summary.** Robinhood's shape survives (token-first `trades`, state rows with their position, signed balances, minute and hour bars, insert tokens on every written table), but six things are re-derived from BNB data: `trades` and 1-minute bars are partitioned by quarter (history is 10 to 13 times deeper, writes are not), commit windows are 5 blocks with a 20,000-insert dedup window, the raw hot tail keeps only selected logs, search gets a prefix-keyed copy, the full registry is not held in RAM, and `balances` is gated on a measurement before it is built for every token.

**Status.** COMPLETE. The DDL in `SCHEMA_CHANGES_FOR_B04.md` was applied to ClickHouse 25.3.8 in `bnb_scratch` on the test cluster (section 9); it is not applied to `bnb`.

**Owner session.** bnb-schema phase 3+4 design agent.

**Last updated.** 2026-11-25.

**Sources.**
- `design/REQUIREMENTS.md`, `design/DATA_MODEL.md` (this folder); `benchmarks/CHAIN_CENSUS.md`; `audits/QUERY_WORKLOAD_AUDIT.md`, `audits/CURRENT_SCHEMA_AUDIT.md`; `references/ROBINHOOD_LESSONS.md`, `references/TRANSFERABILITY_MATRIX.md`.
- Robinhood playbook `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md` (read in full), `04e`, `04f`, `04g`, `04i`; `migrations/clickhouse-bnb/0001_init.sql` on `origin/feat/bnb-v3` (a concatenation of Robinhood 0001..0011).
- Experiments on the test cluster (`clickhouse-evm-0`, ClickHouse 25.3.8, database `bnb_scratch` only): section 9. They use synthetic rows and are labelled MEASURED (synthetic).

**Open questions.** (1) Distinct `(token, holder)` pairs per day on BNB (sizes `balances`, decides the gate in D-S24). (2) Bars per trade on BNB (sizes `candles_1m`: 7 per bar as on Robinhood, or 3). (3) Real part counts under days of live writes (never measured on Robinhood either). (4) ClickHouse 24.8 behaviour (all Robinhood tests ran on 25.3.8). (5) The shape of the other engineer's archive (D4).

**Next actions.** B04 applies `SCHEMA_CHANGES_FOR_B04.md`. Then the benchmark task runs `QUERY_DESIGN.md` on a bounded real load plus a synthetic 100 M-trade token and replaces every ESTIMATE column.

Labels: MEASURED, ESTIMATE, CODE, DOC (as in `REQUIREMENTS.md`); MEASURED (synthetic) = measured on generated rows in `bnb_scratch`.

---

## 1. The answer in short

| Decision | Choice | Differs from Robinhood | ID |
|---|---|---|---|
| `trades` key | `(token, block_number, log_index)`, granule 512, bloom on `token` and `trader`, minmax on `block_time` | no | D-S15, D-S17 |
| `trades` partition | **quarter** (`toStartOfQuarter(block_time)`), closed quarters merged to one part | month | D-S16 |
| Bars | `candles_1m` (quarter), `candles_1h` (year); no stored 1 s bars; no TTL | partition of `candles_1m` | D-S19 |
| Commit window and dedup | **5 blocks** (2.25 s), insert token `<table>:<start>-<end>:<fork_epoch>`, **dedup window 20,000** on every written table (12.5 h) | 20 blocks, 10,000 | D-S20 |
| Commit depth | **4 blocks**; hash ring 64 blocks | 8 blocks; 16,000 | D-S21 |
| Raw hot tail | selected logs only, transactions only if they hold a kept non-Transfer log, calldata only for launch transactions; folders of 1,000,000 blocks (5.2 days) | everything for `raw_logs` | D-S22, D-S23 |
| Holders | `balances` for every token **except verified quote assets**, gated on a one-day measurement | every token | D-S24 |
| Registry | not held whole in RAM: hot set plus one batched read of misses per window | whole registry | D-S25 |
| Search | `token_search`, a prefix-keyed copy of `token_meta` (two rows per token) | scan of `token_meta` | D-S26 |
| Time | header seconds in every row, `blocks.block_ms` for the millisecond part | seconds only | D-S13 |
| Control tables | no TTL; `ingest_log` partitioned by `intDiv(window_start, 10,000,000)` | `ingest_log` unpartitioned | D-S28 |

Everything not listed is as in Robinhood `0001..0011`, with the Robinhood `ALTER`s folded into the `CREATE`s (nothing is applied, MEASURED: `SHOW DATABASES` on the test cluster has no `bnb`).

---

## 2. Method and cost model

The cost of a key read is (L2):

> rows read = (parts the key can be in, after partition pruning and skip indexes) x (rows per granule) + the key's own rows

BNB inputs (all from `REQUIREMENTS.md` section 3 unless marked):

| Input | Value | Label |
|---|---|---|
| Stored trades | 4.00 M a day, 20.8 per block, 104 per 5-block window | ESTIMATE |
| Lifetime stored trades | about 4.2 B (5.3 B v2 and Pancake v3 swap logs times 0.713 quote filter, plus 0.3 B other venues) | ESTIMATE, plus or minus 50 percent |
| Bytes per trade row | 72.9 B on Robinhood (MEASURED, 576 MiB for 8,292,024 rows, 44 percent is the 32-byte transaction hash); 66.1 B on this design's synthetic rows (MEASURED (synthetic): 189.1 MiB for 3,000,000 rows) | MEASURED |
| Active-quarter parts | 6 to 12 (Robinhood's active month, ESTIMATE); 6 MEASURED (synthetic) with 12 inserts | MEASURED (synthetic) |
| Closed quarter | merged once to one part: about 360 M rows, about 26 GB; Robinhood merged 26 GiB in 770 s | ESTIMATE |
| Reference tokens | p50: 10 lifetime trades, 1 to 2 quarters; p99: 3,000; p99.9: 40,000; busiest: 223 k trades a day, present in every closed quarter since launch (assumed 27 quarters), 60 M lifetime trades, 4 M traders, 8 M holder rows | ESTIMATE (the benchmark task replaces them) |

---

## 3. Tables

Common to every written table: `non_replicated_deduplication_window = 20000` (section 4.5). "Granule" is `index_granularity`. "Codecs" lists the rule; the full column list is in `SCHEMA_CHANGES_FOR_B04.md`. `FixedString(n)` identifiers throughout (token, trader, holder 20 bytes; pool id, transaction hash 32 bytes).

### 3.1 Raw hot tail (live capture, exported per folder then dropped)

| Table | Engine | ORDER BY | PARTITION BY | Granule | Codecs | Dedup | TTL | Skip idx | Differs from Robinhood because |
|---|---|---|---|---|---|---|---|---|---|
| `blocks` | MergeTree | `number` | `toYYYYMM(block_time)` | 8192 | `number` Delta+ZSTD(1); `block_time` DoubleDelta+ZSTD(1); counts T64+ZSTD(1); `hash` ZSTD(1) | 20,000 | column TTL on `hash`: `block_time + 90 DAY` | none | Adds `block_ms`, `block_ms_known` (CEN-08, CEN-10: 2.2 blocks share a second). `log_count` now counts rows kept in `raw_logs` and `total_log_count` all logs of the block, because only selected logs are kept (CEN-05). `l1_block_number` and `base_fee_wei` stay, always 0 on BSC: an all-zero column costs no compressed bytes and removing it touches nine code files (D-S27). Month partitions are right here: 5.8 M blocks a month |
| `raw_transactions` | MergeTree | `(block_number, tx_index)` | `intDiv(block_number, 1000000)` | 8192 | `tx_hash` NONE; addresses ZSTD(1); counts T64+ZSTD(1); `input` ZSTD(3) | 20,000 | none (partition dropped after verified export) | none | Written only for transactions that hold a kept non-Transfer log (3.64 M of 16.7 M a day, 21.8 percent); `input` kept only for launch and pool-creation transactions (calldata would add about 1 GB a day, no read uses it for swaps). A 1,000,000-block folder is **5.2 days** here (0.45 s blocks), not 1.2 days: about 5 GB per folder dense, 1.1 GB with this selection (ESTIMATE) |
| `raw_logs` | MergeTree | `(block_number, log_index)` | `intDiv(block_number, 1000000)` | 8192 | topics and address ZSTD(1); `data` ZSTD(3); `tx_hash` ZSTD(1) | 20,000 | none | none | Selection list (section 4.9) instead of all logs: 111.6 M logs a day exist, about 53 M (47 percent) are read by a decoder (ESTIMATE). Dense would be 13.4 GB per folder (23.0 B per log, MEASURED sample), selected about 6 GB. `tx_hash` is kept for tooling parity (dropping it saves about 5 B a log and breaks the export and replay scripts) |

### 3.2 Registry

| Table | Engine | ORDER BY | PARTITION BY | Granule | Codecs | Dedup | TTL | Skip idx | Differs from Robinhood because |
|---|---|---|---|---|---|---|---|---|---|
| `tokens` | ReplacingMergeTree(`ver`) | `token` | none | 256 | ZSTD(1); `launch_tx` NONE; `launch_block` T64 | 20,000 | none | none | Same keys. 15 to 30 M rows expected (Robinhood 2.2 M), still point reads only. The registry is read at boot by the hot set (section 4.11), never as a whole table. Enum values `tokenized_stock` and `listed` stay unused (an unused `Enum8` value costs nothing; removing it touches the decoders) |
| `tokens_by_creator` | ReplacingMergeTree(`ver`) | `(creator, launch_block, token)` | none | 256 | ZSTD(1) | 20,000 | none | none | Only launchpad tokens have a creator; pool tokens (`creator` zero) are not written, so 6.3 k rows a day against 32 k tokens |
| `token_meta` | ReplacingMergeTree(`ver`) | `token` | none | 256 | strings ZSTD(1); `description` ZSTD(3) | 20,000 | none | none | Adds `launch_block`, `launch_log_index`, copied by the worker from `tokens`, so the search copy can rank without a join (D-S26). `symbol_lc` and `name_lc` stay as materialized columns |
| `token_search` (new) | ReplacingMergeTree(`ver`) | `(key, kind, token)` | none | 256 | ZSTD(1) | 20,000 | none | none | Does not exist on Robinhood. Robinhood's scan of two columns cost 33 to 35 ms at 1 M tokens and its own exit was "a copy sorted by symbol at about 5 M tokens"; BNB expects 15 to 30 M, so the scan would read 0.2 to 0.4 GB per keystroke (ESTIMATE) |
| `pools` | ReplacingMergeTree(`ver`) | `pool_id` | none | 256 | `pool_id`, `init_tx` NONE; rest ZSTD(1) | 20,000 | none | none | `kind` gains `infinity_cl` and `infinity_bin`. 15 to 40 M rows and several pools per token (fee tiers) |
| `pools_by_token` | ReplacingMergeTree(`ver`) | `(token, pool_id)` | none | 256 | as `pools` | 20,000 | none | none | Read with no cap on pools per token (REF-07: Robinhood's 8-pool cap refused 48.7 percent of its trades) |
| `quote_assets` | ReplacingMergeTree(`ver`) | `address` | none | 8192 | ZSTD(1) | none (seed guarded by "insert only while no row of this version exists") | none | none | Seeded by `0002_bnb_quote_seed.sql` (7 rows, list version 1); no Robinhood seed |
| `fourmeme_quote` (new, 0008, B31) | ReplacingMergeTree(`read_at_block`) | `token` | none | 8192 | ZSTD(1); block columns T64 | 20,000 | none | none | Does not exist on Robinhood. The four.meme quote of every TokenManager2 launch (`token`, `quote`, `quote_known`, `manager`, `launch_block`, `read_at_block`), read ahead by backfill step A0 through Multicall3 so the history registry makes no per-token call. `quote_known = 0`: unread (revert, unknown token), `quote` then means nothing. About 2.3 M rows (ESTIMATE from DEC-03)

### 3.3 Events

| Table | Engine | ORDER BY | PARTITION BY | Granule | Codecs | Dedup | TTL | Skip idx | Differs from Robinhood because |
|---|---|---|---|---|---|---|---|---|---|
| `trades` | MergeTree | `(token, block_number, log_index)` | **`toStartOfQuarter(block_time)`** | 512 | `block_number` Delta+ZSTD(1); `block_time` Delta+ZSTD(1); `log_index` T64+ZSTD(1); `tx_hash` NONE; amounts and prices ZSTD(1) | 20,000 | none | `bf_token` bloom 0.01 gran 1; `mm_time` minmax gran 1; `bf_trader` bloom 0.01 gran 1 | **Quarter partitions.** At 4.0 M trades a day and 27 closed quarters of history, a busy old token touches about 34 parts with quarters, 86 with months (section 4.2); MEASURED (synthetic) 33 against 95 (section 9). `market_kind` gains `infinity_cl`, `infinity_bin`. Everything else as Robinhood: the read patterns lead with token (section 4.1) |
| `token_events` | MergeTree | `(token, block_number, log_index)` | `toYear(block_time)` | 1024 | as `trades` | 20,000 | none | none | Same. About 0.2 M rows a day (launches 18.6 k, liquidity changes about 0.15 M), 73 M a year |
| `quote_prices_1m` | ReplacingMergeTree(`ver`) | `(quote_token, minute)` | `toYear(minute)` | 8192 | Delta on `minute`, ZSTD(1) | 20,000 | none | none | Same table; the boot read K9 is bounded to 7 days (it was unbounded on Robinhood). B30 (migration 0008): `source` adds `'chainlink' = 5`, the Chainlink BNB/USD answer a history decode writes for WBNB and native BNB (`ver` 0 or 1, below any `onchain` row) |

### 3.4 State

| Table | Engine | ORDER BY | PARTITION BY | Granule | Codecs | Dedup | TTL | Skip idx | Differs from Robinhood because |
|---|---|---|---|---|---|---|---|---|---|
| `token_state` | ReplacingMergeTree(`version`) | `token` | none | 256 | `UInt256` ZSTD(1); counters T64+ZSTD(1) | 20,000 | none | none | Same 54 columns. About 1.9 M row inserts a day (about 50 touched tokens per window, 38,386 windows), 0.6 GB a day before merges (ESTIMATE). `liquidity_market_kind` gains the two Infinity values |
| `token_board` | ReplacingMergeTree(`version`) | `token` | none | 8192 | as `token_state` | 20,000 | `last_activity_time + 7 DAY DELETE`, `merge_with_ttl_timeout = 3600` | none | Same. Active set about 100 k rows (ESTIMATE, weak), read whole with `FINAL` every 2 s. Exit lever: a second TTL rule that drops idle `new` tokens after 1 day (section 4.12) |
| `balances` | AggregatingMergeTree | `(token, holder)` | none | 1024 | sums ZSTD(1) | 20,000 | none | `bf_token` bloom | Same shape. **Does not receive Transfers of verified quote assets** (D-S24). Expect 1 to 4 B rows (ESTIMATE, unmeasured); the playbook's own exit for "above about 1 B rows" (hash-bucket partitions) is untested and is a benchmark item (DES-09) |
| `cohort_members` | ReplacingMergeTree(`ver`) | `(token, cohort, wallet)` | none | 1024 | ZSTD(1) | 20,000 | none | none | Same. Thresholds are detector data, not schema (OD-2) |

### 3.5 Rollups and copies filled by views from the same insert

| Table | Engine | ORDER BY | PARTITION BY | Granule | Codecs | Dedup | TTL | Skip idx | Differs from Robinhood because |
|---|---|---|---|---|---|---|---|---|---|
| `candles_1m` | AggregatingMergeTree | `(token, quote_token, bucket)` | **`toStartOfQuarter(bucket)`** | 1024 | `bucket` Delta+ZSTD(1); aggregate states ZSTD(1) | 20,000 | none | `bf_token` bloom | Partition follows `trades` for the same part-count reason. Central estimate 0.57 M bars a day (7 trades a bar, the Robinhood ratio); high case 1.33 M (3 a bar), because BNB has many thin tokens |
| `candles_1h` | AggregatingMergeTree | `(token, quote_token, bucket)` | `toYear(bucket)` | 1024 | as `candles_1m` | 20,000 | none | `bf_token` bloom | Same (0.1 M bars a day central) |
| `token_trader_stats` | AggregatingMergeTree | `(token, trader, quote_token)` | none | 1024 | sums ZSTD(1) | 20,000 | none | `bf_token` bloom | Same. About 0.82 M new rows a day (4.9 trades a pair, Robinhood ratio). Reads grow with a token's trader set (DES-10) |

Migration 0007 (B23): `trades` gains `price_eligible UInt8 DEFAULT 1 CODEC(ZSTD(1))` (written by the fold as the BNB tail of the trade row; old rows read 1). `candles_1m_mv` and `candles_1h_mv` are dropped and created again: `open`, `close`, `high`, `low` and the four `_usd` prices are taken over rows with `price_eligible = 1` only (an ineligible row adds 0 to `high`, `inf` to `low`, and a sentinel key to `open`/`close`); volumes, `trades`, `buys`, `priced_trades` and `traders` still cover every row. No column is added to the candle tables. Rule: DATA_MODEL.md 4.3a.

### 3.6 Control

| Table | Engine | ORDER BY | PARTITION BY | Granule | Codecs | Dedup | TTL | Differs from Robinhood because |
|---|---|---|---|---|---|---|---|---|
| `checkpoints` | MergeTree | `(lane, seq)` | none | 8192 | `block_hash` NONE | 20,000 | none (the Robinhood TTL lost a checkpoint after 30 days, D13) | 38,386 rows a day, about 14 M a year, about 0.8 GB a year (ESTIMATE) |
| `ingest_log` | MergeTree | `(window_start, table_name)` | **`intDiv(window_start, 10000000)`** | 8192 | T64 on counts | 20,000 | none (a TTL erased version evidence on Robinhood, F09) | 460 k rows a day (12 tables times 38,386 windows), 168 M a year. The partition (about 52 days of blocks) lets an operator drop a verified range; nothing drops one automatically |
| `reorg_log` | MergeTree | `detected_at` | none | 8192 | `old_hash`, `new_hash` NONE | 20,000 | none | Same |
| `correction_log` | MergeTree | `(run_id, status)` | none | 8192 | ZSTD(1) | 20,000 | none | Same |
| `archive_exports` | ReplacingMergeTree(`exported_at`) | `(folder, dataset)` | none | 8192 | ZSTD(1) | none (the export job is its only writer) | none | Same; `folder` is a 1,000,000-block folder = 5.2 days |

### 3.7 `bnb_raw` (archive copy, test only)

`bnb_raw.blocks`, `bnb_raw.transactions`, `bnb_raw.logs`: the target shape is that of `bnb.blocks`, `bnb.raw_transactions`, `bnb.raw_logs` (same keys and partitions, so one reader works on either), without TTL, and with **all** logs if the archive is dense. The DDL is not written now: the archive's shape is unknown (D4, parked). It is written when the other engineer's backfill is inventoried (section 8, step 1). Robinhood's `robinhood_raw` was loaded with Nullable Parquet column names and re-keyed afterwards, and the rebuild from it was never proven (REF-04, exit code 138): BNB defines the keyed tables first and loads into them.

---

## 4. Derivations

### 4.1 `trades` sort key: the reads decide (L1)

User-facing reads of BNB (`QUERY_DESIGN.md`), by leading filter:

| Leading filter | Reads | Count |
|---|---|---|
| `token` | T1, T2, H2, F1, TP1, TP1a, TP2, TP3, C1, C2, C2U, C3, HO1, HO2, EB1, EB2, TT1, CM1, M1, P2, P3, D2, S3 | 23 |
| Active set (board) | B1 | 1 |
| `creator` | D1 | 1 |
| `pool_id` | P1 | 1 |
| Text prefix or address | S1, S2 | 2 |
| Time only | QR1 | 1 |
| Block number, wallet alone | none | 0 |

23 of 29 reads lead with a token; none leads with a block or a wallet. So `trades` is token-first, as on Robinhood. The cost of that choice is the same as there: a read by block range (reorg repair, the fold's own re-checks) has no key; section 6 scopes it with `block_time`, which prunes partitions.

BNB-specific check: 223 k trades a day for the busiest token means its rows are a long contiguous run; the `ORDER BY` tail `(block_number, log_index)` gives the tape, the bars and the early-buyers list in order for free.

### 4.2 Partition width for `trades` (the main re-derivation)

Options, for the same 4.2 B-row history (ESTIMATE) at 4.0 M rows a day:

| | Month | **Quarter** | Year |
|---|---|---|---|
| Closed partitions of the history today (genesis 2020-04 to now, 79 months) | 78 | **26** | 6 |
| Rows in the biggest closed partition (current rate) | 120 M, 9 GB | **360 M, 26 GB** | 1.46 B, 107 GB |
| One-off merge of a closed partition (Robinhood: 770 s for 26 GiB) | 4 min | **13 min** | 53 min, 107 GB free needed |
| Parts a busy old token touches (closed + 8 active-partition parts, ESTIMATE) | 86 | **34** | 14 |
| Rows read for its newest 100 trades (parts times 512 to 1,024) | 44 to 88 k | **17 to 35 k** | 7 to 14 k |
| Rows scanned to find a reorg range (`block_number` column of the active partition, about 1 B a row) | 120 MB | **360 MB** | 1.5 GB |
| Backfill unit | one month | **one quarter** | one year |

Merge cost is not the constraint: BNB inserts about 0.3 GB of trade rows a day, so even a ratio of 27 merged bytes per inserted byte is 8 GB a day. The read floor and the reorg scan are the constraints, and the year option makes the reorg scan 12 times larger than months for a procedure that must be fast the day it is needed. **Quarter** is the middle: it cuts the busy-token floor by 2.4 times against months and keeps every closed-partition merge under 30 minutes and 30 GB.

The measured effect on synthetic data (the same 28 M rows in 32 quarters and in 95 months) is in section 9, E4: for the busiest token 33 parts and 22,016 rows (31 ms) against 95 parts and 62,976 rows (64 ms).

What would change it: a measured tape p99 on the busiest tokens above target at 34 parts (then year for closed history, rebuilt by one `INSERT SELECT`, about 300 GB), or a free-disk limit under 30 GB (then month).

A second lever needs no rebuild: the tape statement TP1a asks first for a 1-day window (`block_time >= now() - INTERVAL 1 DAY`), then 30 days, then all time. The partition expression is monotonic in `block_time`, so the window prunes closed partitions: a busy token answers from the 6 to 12 active-quarter parts and never opens the 27 closed ones. A token that is quiet falls through to the unbounded read, where its bloom filter skips most parts anyway (section 9).

### 4.3 Granularity

`trades` keeps 512 rows. A granule of 256 would halve the busy-token floor and double the primary index (about 260 MB at 4.2 B rows with 512, ESTIMATE: 32 bytes a mark), but the median token reads 1 to 3 granules either way, and the floor is dominated by the number of parts, not the granule. State and registry tables keep 256 (point reads of one key), bars and sums 1024, board 8192 (whole-table read), raw tables 8192 (range reads only). Index memory for every table together: about 0.6 GB (ESTIMATE).

### 4.4 Codecs and bytes

`trades` bytes per row, from Robinhood's measurement (72.9 B) and this design's synthetic load (66.1 B, MEASURED (synthetic)):

| Column group | Approx. bytes per row (ESTIMATE) | Codec rule |
|---|---|---|
| `tx_hash` | 31.9 (44 percent, MEASURED on Robinhood) | NONE: random bytes do not compress and the attempt costs CPU |
| `trader`, `tx_from` | about 14 each | ZSTD(1): addresses in random order |
| `token` | 0.01 | sorted by token: one value per long run (ratio 219.8 against 5.7 on Solana) |
| `block_number`, `log_index`, `block_time` | about 4 | Delta+ZSTD(1), T64+ZSTD(1) |
| four `UInt256` amounts | about 10 | ZSTD(1): the zero high bytes compress away |
| prices, rate, enums, `market` | about 6 | ZSTD(1) |

Dropping `tx_hash` would save 44 percent of the largest table (about 130 GB of history) but every tape row links to an explorer, and a lookup table by `(block_number, tx_index)` costs 32 bytes per distinct transaction (3.64 M a day, 65 percent of trades): it saves 17 GB a year and adds a join to a read that runs every 4 seconds. **Kept** (D-S18).

Addresses stay `FixedString(20)`/`(32)`; `LowCardinality` is used only for slugs (`launchpad`, `venue`, `detector`, `table_name`).

### 4.5 Insert tokens, windows and the dedup horizon (L4)

| Item | Robinhood | BNB | Evidence |
|---|---|---|---|
| Commit window | 20 blocks (2 s) | **5 blocks (2.25 s)**, aligned: `start = block - block % 5`, `end = start + 4` | blocks are 0.450 s (MEASURED) |
| Insert token | `<table>:<start>-<end>:<fork_epoch>` (code, `window.rs:37`; the documents' start-only formula is wrong, RL-1) | same | R3-1 guard `half_written_window` must stay green on BNB (REF-01) |
| Windows a day | 43,200 | **38,386** | 191,931 blocks / 5 |
| `non_replicated_deduplication_window` | 10,000 (5.6 h) | **20,000 (12.5 h)** = 20,000 x 5 x 0.45 s | ESTIMATE, arithmetic |
| Tables that receive a part per window | about 15 | about 19 (`blocks`, `raw_transactions`, `raw_logs`, `tokens` + creator copy, `pools` + token copy, `token_meta` + search copy when written, `quote_prices_1m`, `token_events`, `trades` + 3 rollups, `balances`, `token_state` + board, `cohort_members`, `ingest_log`, `checkpoints`; empty slices send nothing) | CODE: `commit.rs` `TABLE_ORDER` |
| New parts a day | about 650,000 | **about 730,000** (19 x 38,386), 8.4 a second | ESTIMATE |

What the horizon must cover: an insert that failed and is sent again (seconds to a minute of back-off), a restart (minutes), an operator action (hours). Beyond 12.5 hours the token no longer protects; the second guard (`ingest_log` rows read after a restart by `settle_window_in_doubt`) and the third (the position on every state row) still do. Replays and corrections use their own token namespaces (`<table>:bf:...`, `<table>:fix:<run id>:...`), so they never consume the live horizon. A bigger window costs about 100 bytes of dedup log per entry: 2 MB a table.

Rules carried from the review (not optional): `deduplicate_blocks_in_dependent_materialized_views = 1` on every insert; the window setting on **every** view target (the first Robinhood design failed T1 by missing it: 3 became 6 in three targets); the harness list of tables must equal the list the code writes; a token-format change is deployed only after a graceful stop with the checkpoint caught up (R3-3). Nothing was tested on ClickHouse 24.8 or on replicated tables (RL-6).

### 4.6 Timestamps (CEN-08, CEN-10)

Blocks carry `milliTimestamp` from the Lorentz fork on and seconds before it; the step to 0.45 s happened in three forks (1.5 s, then 1.0 and 0.75 s within 156 blocks, then 0.75 to 0.45 s; MEASURED, `c11`). Rules:

1. `block_time` in every table is the header `timestamp` in seconds (`DateTime`). A "minute" bucket is `toStartOfMinute(block_time)`. Nothing derives time from the block number (blocks per hour changed four times).
2. `blocks.block_ms` is `milliTimestamp mod 1000` and `block_ms_known = 1` when the header has it; 0 and 0 otherwise. A check in the harness: `intDiv(milliTimestamp, 1000) = timestamp`.
3. Order inside a second is `(block_number, log_index)` everywhere (`argMin`/`argMax` bar columns use `block_number * 1048576 + log_index`; `log_index` stays under 2^20 because the gas limit caps a block at about 213 k logs).
4. Time-based thresholds (sniper window, freshness limits, readiness) are written in seconds in the code and converted with the measured interval of the head, never copied from Robinhood's block counts.

### 4.7 What earns a view or a copy (L3)

Cost per source row, central case. "Rows per day" uses 4.0 M trades.

| Object | Source | Rows a day | Bytes per row | Read it serves | Decision |
|---|---|---|---|---|---|
| `candles_1m` | `trades` | 0.57 M (high 1.33 M) | 121.5 (Robinhood) | C1, H2, C2U | Keep: 1,000 bars read 1,000 rows against the 160 k trade rows of a busy token's day |
| `candles_1h` | `trades` | 0.1 M | 138.9 | C2 | Keep |
| `token_trader_stats` | `trades` | 0.82 M | 61.6 | HO2, TT1 | Keep: the alternative hashes a token's whole history (QRY-03) |
| `token_board` | `token_state` | about 1.9 M | about 350 | B1 | Keep: the only small table that serves a list; the alternative scans 15 to 30 M state rows |
| `tokens_by_creator` | `tokens` | 6.3 k | 60 | D1 | Keep |
| `pools_by_token` | `pools` | 32 k | 110 | P2, HO1 | Keep |
| `token_search` (new) | `token_meta` | 64 k (2 per token) | about 45 | S1 | Add: removes a 0.2 to 0.4 GB scan per keystroke |
| Stored 1-second bars | `trades` | about 4.0 M (one per trade at 1 trade a second a token) | 121.5 | C3 | **Not built**: see 4.8 |
| `transfers` event table | raw logs | 45 M | about 45 | none | Not built: 2 GB a day, 740 GB a year, no reader; its effect is in `balances`; rebuild from raw |
| Wallet-sorted copies of `trades`, `token_trader_stats`, `balances` | existing tables | | | none (wallet page out of scope, 04k P2) | Not built; each is one `INSERT SELECT` later; trades copy about 250 GB (ESTIMATE) |
| `(token, trader)` copy of `trades` | `trades` | | | TP3 | Not built (04k P5); the `trader` bloom serves light wallets, a heavy wallet on a huge token is the known gap |
| Top-N holders and top-N traders snapshot | `balances`, `token_trader_stats` | | | HO1, TT1 for the largest tokens | Not built; the exit for OD-3 if a benchmark exceeds target (DES-10) |
| Projection on `trades` by trader | | | | | Not built: measured +66 percent disk on Robinhood (FIX9) |

### 4.8 Per-minute against per-second candles

| | Stored 1 s bars | **1 m and 1 h bars, sub-minute from `trades`** |
|---|---|---|
| Rows a day | about 4.0 M (a token trades about once a second at most; the busiest token 2.6 a second) | 0.57 M and 0.1 M |
| Bytes a day | about 0.5 GB (170 GB a year) | about 0.08 GB |
| View cost on the hottest insert | an aggregating view per trade (Solana: four 1 s views were 80 percent of view time, MEASURED) | none |
| Read of 1,000 one-second bars of the busiest token | 1,000 rows | about 2.6 k trade rows, minmax on `block_time` skips the rest of the token's range |
| Worst case, 2,000 bars of 30 s of the busiest token | 2,000 rows | about 155 k trade rows (16.7 hours at 2.6 a second) |

At 0.45 s blocks a 1-second bar holds about 2.2 blocks and, for almost every token, 0 or 1 trades. A stored 1-second table would be as large as `trades` and carry heavier rows. Not built (D-S19). One stored coarser rung (5 minutes) is the exit if a measured 30-second chart of a very busy token exceeds target.

### 4.9 What the hot raw tail keeps (CEN-05)

111.6 M logs a day exist; no read of the product needs most of them. The selection (list version `selection_version`, stored on every `ingest_log` row):

| Kept | Why | Logs a day |
|---|---|---|
| Swap events of every decoded venue (v2, Pancake v3, Uniswap v3, Infinity CL and Bin, v4, Flap, four.meme) | trades | 5.6 M |
| v2 `Sync` | v2 liquidity | 1.8 M |
| v2 `Mint`/`Burn`, v3 `Mint`/`Burn`, v4 `ModifyLiquidity` | liquidity | 0.14 M |
| Launch and creation events (`TokenCreate`, `TokenCreated`, `PairCreated`, `PoolCreated`, `Initialize`, graduation) | registry | about 0.03 M |
| ERC-20 `Transfer` (3 topics) of every token except verified quote assets | `balances`, replay | up to 45.3 M (less the quote assets' share, UNMEASURED) |
| **Total kept** | | **at most about 53 M (47 percent)** |
| **Not kept** | oracle `FeedUpdated` 6.5 M, order books `OrderFilled`, `OrdersMatched`, `PositionSplit` about 4.4 M, `Approval` 8.1 M, `TransferSingle` 8.2 M, `Credited`, `FeeCharged`, `FeeRefunded` about 4 M, Flap token-level events 2.5 M, and about 25 M of other kinds | about 59 M |

Size: 53 M logs times 23.0 B (MEASURED sample, compressed) is 1.2 GB a day; the dense day is 2.6 GB for logs and 1.0 GB for transactions (MEASURED sample). The Transfers are 85 percent of what is kept: they are what makes `balances` rebuildable. If D-S24 gates balances to registered tokens, the Transfer share of the tail drops with it.

A decoder added later for an event that is not kept needs the archive or the chain, not the hot tail. That is the price of 2 GB a day of space; the full archive (the other engineer's) is the system of record. A per-folder invariant replaces Robinhood's "all logs" check: `count(raw_logs of the block) = blocks.log_count` and `blocks.total_log_count - blocks.log_count` is the number of logs the selection dropped (this also measures CEN-05 for free).

Transactions kept: those that contain a kept non-Transfer log (swaps, creations, liquidity): 3.64 M a day, 0.21 GB a day. A plain transfer or an airdrop does not need its transaction row.

### 4.10 `bnb_raw` (what to keep)

A bounded copy for rebuild tests. Disk budget on the test cluster (156.9 GiB free, MEASURED): not the whole archive. Per 1,000,000-block folder (5.2 days, MEASURED rate): dense about 18.4 GB (581 M logs x 23.0 B plus 87 M transactions x 58 B, ESTIMATE), with this selection about 7 GB. A 30-day window dense is about 105 GB; with the selection about 40 GB. Decision D-S23: load one whole quarter at most, selected logs only, until disk is added.

### 4.11 Registry memory (REF-08) and the boot reads

| Input | Value | Label |
|---|---|---|
| Robinhood process memory for its registry | 6.7 GiB for 2.2 M tokens and 1.8 M pools, about 3 KB per token | MEASURED (Robinhood) |
| BNB new tokens a day | 32 k planning figure (18.6 k measured launches, 32 k distinct tokens traded) | ESTIMATE |
| Registry after one year of live data alone | 11.7 M tokens, about 35 GiB at 3 KB | ESTIMATE |
| With history | 15 to 30 M tokens, 45 to 90 GiB | ESTIMATE, weak |

A pod cannot hold that (the Robinhood pod limit is 3 GiB). So the fold holds a **hot set**: tokens and pools that traded or were created in the last 7 days (about 300 k tokens, about 1 GiB, ESTIMATE; the existing `ST_EVM_FOLD_MAX_STATES = 200,000` least-recently-touched eviction is the same idea). A swap from an address that is not in the hot set is looked up once per window with one batched point read of `pools` (statement K11), plus a negative cache of addresses that are not pools. At boot it loads the board's active set (K2), their pools through `pools_by_token`, and recent creations: no whole-table read. Robinhood's K7 and K8 (read every row of `tokens` and `pools` at boot) are replaced (D-S25).

### 4.12 Board and TTL

`token_board` holds the active set once per token (a replacing copy of `token_state` with a 7-day storage bound). Estimated 100 k rows (distinct tokens traded in 7 days from the census growth fit, weak; range 50 k to 300 k). Robinhood measured 88,825 rows in 70 to 81 ms with `FINAL`; BNB at 100 k to 300 k rows is 80 to 250 ms every 2 seconds, shared by all users. If it exceeds the board target, add a second TTL rule `last_activity_time + INTERVAL 1 DAY DELETE WHERE graduated = 0 AND progress_bps < 5000` so idle new tokens leave the table after the 1 day their eligibility already gives them. Not applied now: the TTL stays a storage bound only (04k decision 4).

---

## 5. Write path per window

One window = 5 blocks. Each INSERT carries `insert_deduplication_token = '<table>:<start>-<end>:<fork_epoch>'` and `deduplicate_blocks_in_dependent_materialized_views = 1`, with `async_insert = 0`.

| Table | Rows per window (central, ESTIMATE) | Notes |
|---|---|---|
| `blocks` | 5 | |
| `raw_transactions` | 95 | 3.64 M relevant transactions a day |
| `raw_logs` | 1,400 | 53 M a day |
| `tokens`, `pools` | 0.8 each | launches and creations |
| `token_events` | 5 | |
| `trades` | 104 (at most about 975) | feeds 3 rollups |
| `balances` | up to 2,400 | 2 rows per Transfer, before netting inside the window; the largest insert |
| `token_state` | 50 | feeds `token_board` |
| `quote_prices_1m` | 0 or 7 | minutes that closed |
| `ingest_log` | 12 | one per table |
| `checkpoints` | 1 | |

The window that exceeds one million rows in an insert (the untested F37 case) cannot occur on live data (the largest estimated insert is 2,400 rows); it can occur in a parallel backfill, which uses 100,000-block windows and its own tokens.

---

## 6. Repair statements (scoped by `block_time`, so partitions prune)

A reorganisation or a correction removes rows from a block `W` (time `T` of block `W`, read from `blocks`). Every delete carries both bounds, so only the active quarter is scanned:

```sql
DELETE FROM trades        WHERE block_time >= {T} AND block_number >= {W};
DELETE FROM token_events  WHERE block_time >= {T} AND block_number >= {W};
DELETE FROM raw_logs      WHERE block_number >= {W};          -- partition = intDiv(block_number, 1000000)
DELETE FROM raw_transactions WHERE block_number >= {W};
DELETE FROM blocks        WHERE number >= {W} AND block_time >= {T};
ALTER TABLE candles_1m DELETE WHERE bucket >= toStartOfMinute({T}) AND token IN ({affected});
ALTER TABLE candles_1h DELETE WHERE bucket >= toStartOfHour({T})   AND token IN ({affected});
ALTER TABLE token_trader_stats DELETE WHERE token IN ({affected});   -- refilled from trades below W by one INSERT SELECT
-- balances: insert the opposite deltas of the removed windows (the column is signed)
```

Cost: the active quarter is at most 360 M rows; the `block_number` column is about 1 byte a row compressed, so a delete scans about 0.1 to 0.4 GB (ESTIMATE). Depth to test: 1 and 20 blocks (Robinhood's tests) plus a window of 20 blocks wide at the 0.45 s rate; the measured finalized lag of 0 to 2 blocks means anything deeper than 6 blocks that is not caused by a provider fault is an incident, not a reorganisation (REQUIREMENTS section 9.2).

---

## 7. Capacity (ESTIMATE unless marked)

Central case uses the Robinhood ratios (7.0 trades a bar, 4.9 trades a trader pair); the high case uses 3 and 3 and 1.5 times the trades. Bytes per row are Robinhood's MEASURED sizes.

| Table | Rows a day | Bytes a row | GB a day | GB a year | History rows | History GB (central) | History GB (high) |
|---|---|---|---|---|---|---|---|
| `trades` | 4.00 M | 72.9 | 0.29 | 106 | 4.2 B | 306 | 437 (6 B rows) |
| `candles_1m` | 0.57 M | 121.5 | 0.069 | 25 | 0.6 B | 73 | 243 (2.0 B rows) |
| `candles_1h` | 0.10 M | 138.9 | 0.014 | 5 | 0.1 B | 14 | 47 |
| `token_trader_stats` | 0.82 M | 61.6 | 0.050 | 18 | 0.86 B | 53 | 123 |
| `balances` (after merge) | 5 to 15 M | 25.6 | 0.13 to 0.38 | 47 to 140 | 1 to 4 B | 26 to 102 | 102 |
| Registry, meta, search, state, cohorts | 0.1 M | about 250 | 0.03 | 10 | 15 to 30 M tokens | about 25 | 30 |
| **Total `bnb` without raw** | | | **0.58 to 0.83** | **211 to 304** | | **about 500 to 575** | **about 1,000** |
| Raw hot tail (7 days kept) | 53 M logs, 3.64 M tx | 23.0, 58 | 1.4 | n/a (bounded) | | 8 to 10 | |

Cross-check: Robinhood holds 403.9 M trades in about 47.5 GiB; 4.2 B is 10.4 times as many, 494 GiB (consistent with the central 500 to 575).

| Quantity | Value | Label |
|---|---|---|
| Free disk on `clickhouse-evm-0` | 156.9 GiB of 503.4 GiB | MEASURED (INF-09) |
| Full-history load fits? | **No**: central about 0.5 TB, high about 1.0 TB. Whole quarters only until disk is approved | DES-02 |
| Bytes inserted a day (incl. state rows, raw tail, balances before merge) | about 4 GB | ESTIMATE |
| Bytes merged a day (ratios 8 to 27 on collapsing and unpartitioned tables, 5 on partitioned) | 35 to 115 GB, about 0.4 to 1.3 MB a second | ESTIMATE |
| Primary index memory, all tables | about 0.6 GB | ESTIMATE (32 to 52 bytes a mark) |
| Largest single merge | a closed quarter of `trades`, about 26 GB, 13 minutes; 26 GB of free disk needed | ESTIMATE |
| Largest single insert | `balances`, up to 2,400 rows | ESTIMATE |

---

## 8. Not built, and how to add each

| Not built | Why | Add from | Cost |
|---|---|---|---|
| Wallet-sorted copies (trades, totals, balances) | no wallet page (04k P2) | `INSERT SELECT` from each table | trades copy about 250 GB |
| `(token, trader)` copy of trades | no measured need | `trades` | about 150 GB |
| Stored 1-second or 5-minute bars | section 4.8 | `trades` | 170 GB a year (1 s) |
| `transfers` table | no reader | raw logs (the archive) | 740 GB a year |
| Top-N snapshot tables for the largest tokens | exit for OD-3, only if benchmarked slow | `balances`, `token_trader_stats` | small |
| Hash-bucket partitions for `balances` | untested threshold of 1 B rows | rebuild from raw by SQL | a full rebuild |
| Pool state and liquidity history | no pool pages | raw logs | |

Order of work after B04 (for the main agent, not decisions): (1) when the archive is inventoried, write the `bnb_raw` DDL and load one quarter; (2) the benchmark task of `QUERY_DESIGN.md` section 7; (3) the one-day transfer-by-emitter count that decides D-S24.

---

## 9. Experiments run for this design (test cluster, `bnb_scratch` only)

Cluster: `clickhouse-evm-0`, ClickHouse 25.3.8.10042. The database `bnb_scratch` did not exist before; this task created it and dropped it afterwards (MEASURED: `SHOW DATABASES` after the work lists the same databases as before). No Robinhood object was read or changed. Synthetic rows; the numbers calibrate the model, they do not replace the benchmark task.

| # | Test | Result | Label |
|---|---|---|---|
| E1 | The DDL of `SCHEMA_CHANGES_FOR_B04.md` (25 tables, 7 views) executed twice in a row | Both runs succeed, no error; so `IF NOT EXISTS` makes it re-runnable | MEASURED |
| E2 | `token_search_mv` with four `token_meta` rows (two with the same symbol, one with empty names) | 6 rows in `token_search` (two per token, none for the token with empty name and symbol); `startsWith(key, 'pe')` prunes with `Condition: (key in ['pe', 'pf'))` | MEASURED |
| E3 | 24.6 M synthetic trades in 8 quarters (3 M each, tokens skewed so rank 0 holds 4.3 percent), closed quarters merged to 1 part, current quarter 6 parts | 189 MiB per 3 M rows (66.1 B a row); see table below | MEASURED (synthetic) |
| E4 | The same 28.2 M rows in 32 quarterly partitions and in 95 monthly partitions (`trades_m`), closed partitions merged | rows read and time per statement, table after the E3 readings | MEASURED (synthetic) |
| E5 | The conditional board TTL lever (`TTL last_activity_time + INTERVAL 1 DAY DELETE WHERE graduated = 0 AND progress_bps < 5000, last_activity_time + INTERVAL 7 DAY DELETE`) on a scratch table with four rows | After `OPTIMIZE ... FINAL`: the idle new token (2 days) and the 8-day graduated token were removed; the 2-day graduated and the 2-day about-stage tokens stayed | MEASURED |
| E6 | The views with data: one `token_state` row with `liquidity_market_kind = 'infinity_cl'`, two `tokens` (one with no creator), one `pools` row of kind `infinity_bin` | `token_board` 1 row with the same kind and tick; `tokens_by_creator` 1 row (the zero-creator token excluded); `pools_by_token` 1 row | MEASURED |

E3 read costs (warm, third of three runs, `max_threads = 4`):

| Token | Own trades, quarters | Statement | Parts | Rows read | Bytes read | ms |
|---|---|---|---|---|---|---|
| p50 | 25, 2 | newest 101 | 7 | 3,584 | 427 KiB | 9 |
| p50 | 25, 2 | 1-day window | 6 | 3,072 | 183 KiB | 7 |
| p99 | 328, 2 | newest 101 | 7 | 4,096 | 724 KiB | 8 |
| p99.9 | 706, 2 | newest 101 | 7 | 4,096 | 721 KiB | 8 |
| busiest | 1,061,733, 8 | newest 101 | 13 | 7,680 | 1.55 MiB | 12 |
| busiest | same | 1-day window | 6 | 3,584 | 661 KiB | 8 |
| busiest | same | 30-day window | 6 | 4,096 | 782 KiB | 8 |
| busiest | same | first 100 distinct buyers (EB1) | 9 | 50,688 | 8.17 MiB | 13 |
| busiest | same | one light wallet (TP3) | 18 | 113,152 | 4.11 MiB | 37 |
| busiest | same | 1,000 one-second bars | 2 | 1,024 | 76 KiB | 6 |

Readings: (1) the bloom filter on `token` removed every closed-quarter part for a token that lives in the two newest quarters (7 parts read of 13, one granule each), so a median token costs about one granule per active-quarter part, as the model says; (2) the busiest token reads about 590 rows per part (13 parts, 7,680 rows); (3) the 1-day window prunes the closed quarters (13 parts to 6, 7,680 rows to 3,584); (4) the first read after a pod restart was 75 to 250 ms cold and 7 to 13 ms warm, as on Robinhood (MEASURED 249 ms cold, 12 ms warm). E4 below extends E3 to 31 closed quarters and compares months.

E4: the same rows in two layouts (MEASURED (synthetic)). `trades` holds 28.2 M rows in 32 quarterly partitions (31 closed, merged to one part each, plus the active quarter, which background merges had reduced to 2 parts); `trades_m` holds the identical rows in 95 monthly partitions (closed months merged). The busiest token has 1.8 M rows in all 32 quarters; the median token (25 trades) lives in the two newest. Warm = third of three runs.

| Token | Statement | Quarters: parts / rows read / bytes / ms (cold) | Months: parts / rows read / bytes / ms (cold) | Months cost |
|---|---|---|---|---|
| busiest | newest 101 (TP1) | 33 / 22,016 / 4.0 MiB / 31 (71) | 95 / 62,976 / 11.4 MiB / 64 (130) | 2.9 times the rows, 2.1 times the time |
| busiest | newest 101, 1-day window (TP1a) | 2 / 1,024 / 159 KiB / 5 | 1 / 512 / 122 KiB / 5 | same |
| busiest | first 100 buyers, unbounded (EB1) | 33 / 185,856 / 30.0 MiB / 27 (53) | 95 / 535,040 / 86.2 MiB / 63 (69) | 2.9 times |
| busiest | first 100 buyers, first 10 days (EB1a) | 1 / 4,096 / 676 KiB / 5 | 1 / 4,096 / 676 KiB / 5 | same; 45 times fewer rows than EB1 |
| median (25 trades, 2 quarters) | newest 101 | 3 / 1,536 / 365 KiB / 7 | 6 / 3,072 / 663 KiB / 11 | 2 times |
| median | newest 101, 1-day window | 2 / 1,024 / 243 KiB / 6 | 2 / 1,024 / 243 KiB / 5 | same |
| mid (11.5 k trades, 8 quarters) | newest 101 | 9 / 8,704 / 1.41 MiB / 10 | 23 / 14,336 / 2.24 MiB / 22 | 1.6 to 2.2 times |

Readings of E4: (1) rows read follow the parts count almost linearly (about 670 rows a part for the busiest token in quarters, 660 in months); (2) the month layout reads 2.9 times the rows of the quarter layout on 79 months of history, as the model predicted for 86 against 34 parts (2.5 times); (3) a time window removes the difference for any statement that can use one (TP1a, EB1a), which is why D-S30 exists, and EB1a is the largest single gain (185,856 to 4,096 rows); (4) the active quarter's part count fell from 6 (right after the load) to 2 (after background merges at idle): the production figure under live writes is the open item DES-08.

Not tested: ClickHouse 24.8; replicated tables; concurrent reads and writes; days of live merges; a real BNB distribution.

---

## 10. Decisions

| ID | Decision | Rationale |
|---|---|---|
| D-S15 | `trades` is `MergeTree` ordered `(token, block_number, log_index)`; no `FINAL` on any read | 23 of 29 reads lead with a token and none with a block or a wallet (section 4.1); events are immutable, so duplicate protection comes from insert tokens, not the engine |
| D-S16 | `trades` and `candles_1m` are partitioned by quarter; closed quarters are merged once to one part (`OPTIMIZE ... PARTITION ... FINAL`, a few days after the quarter ends) | Busy old tokens touch about 34 parts instead of 86 (MEASURED (synthetic): 33 against 95, rows read 22 k against 63 k); a merge of one closed quarter is about 26 GB and 13 minutes; the reorg scan stays under 0.4 GB (section 4.2) |
| D-S17 | `trades` granule 512; skip indexes `bf_token`, `mm_time`, `bf_trader` as on Robinhood | The bloom on `token` removed every part that lacks the token (E3); the floor is parts, not granule size (section 4.3; E4: rows read 22,016 with 33 parts) |
| D-S18 | `tx_hash` stays on `trades` (`FixedString(32)`, no codec) | 44 percent of the row but the explorer link is on every tape row; the lookup alternative saves 17 GB a year and adds a join to a 4-second read |
| D-S19 | Bars: `candles_1m` and `candles_1h` only, no TTL; sub-minute bars come from `trades` | A stored 1 s table is as large as `trades` (section 4.8); no TTL cliff |
| D-S20 | Commit window 5 blocks; insert token `<table>:<start>-<end>:<fork_epoch>`; `non_replicated_deduplication_window = 20000` on every written table including view targets and `token_search`; `deduplicate_blocks_in_dependent_materialized_views = 1` | Same 2.25 s cadence as Robinhood's 2 s; 12.5 h horizon; the T1 failure of Robinhood; R3-1 |
| D-S21 | Commit depth 4 blocks; hash ring 64 blocks; `blocks.hash` 90-day column TTL; a mismatch at or below `finalized` is an incident | Finalized lag 0 to 2 blocks and 0 reorgs in 588 heads (MEASURED); CEN-06 forces one provider for both tags |
| D-S22 | The hot raw tail keeps the logs a decoder selects (swaps, `Sync`, liquidity, creations, Transfers of non-quote tokens) and the transactions that hold a kept non-Transfer log; `input` only for launch transactions; `blocks.log_count` = rows kept, `blocks.total_log_count` = all | 59 M of 111.6 M logs a day have no reader (CEN-05); keeps the export invariant checkable |
| D-S23 | Raw tables and `bnb_raw` are partitioned by `intDiv(block_number, 1000000)` (5.2 days); `bnb_raw` is a bounded window of whole folders, selected logs only; its DDL waits for the archive inventory | MEASURED block rate; 156.9 GiB free; D4 |
| D-S24 | `balances` receives Transfers of every token except verified quote assets; before it is built for every token, a one-day count of Transfers by emitter and of new `(token, holder)` pairs decides: fold all, or fold only registered tokens and rebuild a late-qualifying token from raw by a scoped SQL | 45.3 M transfers a day, unmeasured pair growth (5 to 15 M rows a day, 47 to 140 GB a year); quote assets have no page |
| D-S25 | The fold holds a hot-set registry (tokens and pools active or created in 7 days) and reads misses with one batched `pools` point read per window; boot loads the board's active set; no whole-table registry read | 3 KB per token times 15 to 30 M tokens is 45 to 90 GiB (REF-08) |
| D-S26 | `token_search` is a replacing copy of `token_meta` keyed `(key, kind, token)` with two rows per token, filled by `token_search_mv`; `token_meta` gains `launch_block`, `launch_log_index` | A prefix is a primary-key range (E2); Robinhood's own exit threshold is 5 M tokens |
| D-S27 | Enum values and the always-zero columns `l1_block_number`, `base_fee_wei` stay; only new values are added (`infinity_cl`, `infinity_bin`) | An unused value or an all-zero column costs no compressed bytes; removal touches nine files for nothing |
| D-S28 | Control tables have no TTL; `ingest_log` is partitioned by `intDiv(window_start, 10000000)` | A TTL lost a checkpoint (D13) and version evidence (F09); 168 M `ingest_log` rows a year need a droppable unit |
| D-S29 | `token_board` keeps the 7-day TTL as a storage bound only; the conditional 1-day TTL rule is a lever, not applied | 04k decision 4: expiry must not depend on a product rule; the table is about 100 k rows |
| D-S30 | The tape asks first for a 1-day window, then 30 days, then all time | The window prunes closed quarters (E3: 13 parts to 6; E4: 33 parts to 2, 22,016 rows to 1,024; EB1a: 185,856 rows to 4,096) |
| D-S31 | Reads of a token's whole holder set (HO1) or trader set (TT1) are cached 60 s for tokens above a row threshold and benchmarked first on a synthetic 5 M-holder token | OD-3; costs grow with the set |
| D-S32 | Search requires a prefix of at least 3 characters; address search is a point read | A 1-character prefix matches millions of rows |
| D-S33 | `pools_by_token` is read with `LIMIT 200` and no application cap | REF-07 |
| D-S34 | Boot reads are bounded: `quote_prices_1m` by 7 days; board by 7 days; creations by 7 days | Robinhood's K9 read every row, growing 525,600 rows per asset a year |
| D-S35 | `migrations/clickhouse-bnb/0001_init.sql` is rewritten as final `CREATE`s (no `ALTER`s) and `0002_bnb_quote_seed.sql` is unchanged; any later schema change is `0003` and up | Nothing is applied (MEASURED: no `bnb`, `bnb_raw`, `bnb_scratch` on the test cluster before this work); the file never reached any server |
| D-S36 | `token_meta.launch_block` and `launch_log_index` are written by the enrichment worker from the `tokens` row it already reads | Keeps one writer per table and one owner per fact (the copy is a view) |
| D-S37 | Repair deletes carry a `block_time` bound as well as a block bound | Partition pruning; keeps a reorg repair at 0.1 to 0.4 GB |

---

## Defects

| ID | Item | Severity | Evidence |
|---|---|---|---|
| DES-08 | Part counts under days of live writes at 730,000 new parts a day were never measured (Robinhood did not either); a quarter's merge level structure may leave more than 12 active parts, which raises every read's floor | high | playbook 20.1 gap 1; section 5 |
| DES-09 | `balances` at 1 to 4 B rows is unpartitioned with no tested exit; EB2 (100 wallets) and K3 read many granules there, and the playbook's hash-bucket idea is untested | high | section 3.4, section 7 |
| DES-10 | HO1 and TT1 read every holder or trader row of a token; for BTCB, ETH or CAKE-sized tokens that is an estimated 4 to 8 M rows, 0.3 to 0.6 GB a call, at a 15 s poll | high | `QUERY_DESIGN.md` HO1, TT1; OD-3 |
| DES-11 | The bar count per trade on BNB (7 by Robinhood's ratio, possibly 3) moves `candles_1m` between 73 and 243 GB of history; unknown until real trades are loaded | med | section 7 |
| DES-12 | The synthetic experiment has uniform times and 31 closed quarters of which 24 hold only the 250 long-lived tokens; it does not reproduce a real token's burstiness, real bars per trade (the synthetic bars were one per trade and are not used), or the real number of active-quarter parts | med | section 9 |
| DES-13 | `token_search` ranks by launch position inside a prefix range read whole; a prefix of 3 characters can match 0.2 M rows (ESTIMATE), 10 to 40 MB per search before the API's 2 s cache | med | section 3.2; D-S32 |
| DES-14 | The raw-tail selection drops about 59 M logs a day; a venue or event added later cannot be replayed from the hot tail, only from the archive or the chain | med | section 4.9; D4 (archive parked) |
| DES-15 | No test on ClickHouse 24.8 or on replicated tables; the dedup window of 20,000 and the view-target setting are proven on 25.3.8 only (Robinhood T1) | med | RL-6 |
