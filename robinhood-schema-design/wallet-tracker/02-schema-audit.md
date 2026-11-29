# Wallet tracker audit 02: complete schema audit

Every ClickHouse table the wallet tracker uses, every column, and the physical design, with the problems found.

Labels: **MEASURED** (production, 2026-11-23; rates are per day over 2026-11-17 to 11-22), **CODE** (commit `7541a10fc9`, traced by a helper agent; file and line for every column are in `evidence/column-meaning-code-trace.md`), **VERIFIED** (source I read myself), **INFERRED**.

How the per-table sections were built: sizes, parts, codecs and per-column read counts are measured from `system.columns`, `system.parts` and `system.query_log`. The "Meaning", "Needed?" and "Also stored in" columns come from the code trace. The script is `evidence/build_schema_tables.py`.

---

## 1. The answer in short

1. **19 tables, 311 columns, 920.6 GiB.** Three tables hold 97.5% of it: `raw_tx` 597 GiB, `wallet_tx` 193 GiB, `legs` 107 GiB.
2. **The sort keys match the queries.** Every wallet read filters `chain`, `wallet`, then `height`. This schema does not have the problem the market-data tables have.
3. **The physical recipe is the problem, and it was a deliberate trade.** One partition, parts capped at 16 GiB, so a wallet is in every part. The team's design doc accepts "more parts for FINAL to merge at read time" in exchange for bounded merge disk use.
4. **Text where bytes would do.** Signatures are 269.5 GiB, 29% of the database, stored as 88-character text with no compression gain, in three tables.
5. **Integers twice as wide as any value.** 32 columns in `wallet_tx` and `legs` are 128-bit. The code only ever puts 64-bit values in them. They are 311 GiB uncompressed, which is what a read has to process.
6. **Almost no codecs.** 307 of 311 columns use the server default. Four JSON columns have ZSTD.
7. **Small state tables are written like logs.** `watermarks` has 161 rows and takes 177,131 inserts a day. `wallet_card` has 18,040 rows and takes 65,835.
8. **Columns that are stored and never used.** 79 columns were not selected by any query in 6 days. 8 columns of `legs` are never read by a fold; they are 8.3 GiB.
9. **No retention.** Only two small log tables have a TTL.
10. **No secondary structures at all.** No skip index, projection, materialized view or sampling key on any table.

---

## 2. All tables at a glance

MEASURED.

| Table | Engine | Sort key | Granule | Rows | Size | Parts | Inserts/day | Rows/day | Queries/day | GB read/day |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `raw_tx` | Replacing(norm_version) | chain, wallet, height, signature | 1,024 | 934 M | 597.1 GiB | 61 | 20,799 | 18.8 M | 33,632 | 9,192 |
| `wallet_tx` | Replacing(ver, is_deleted) | chain, wallet, height, signature | 2,048 | 1,600 M | 192.9 GiB | 28 | 88,395 | 52.3 M | 367,799 | 6,321 |
| `legs` | Replacing(ver, is_deleted) | chain, wallet, height, signature, asset | 2,048 | 839 M | 107.4 GiB | 23 | 82,897 | 12.4 M | 332,135 | 3,474 |
| `pos_state` | Replacing(ver) | chain, wallet, method, slot, asset | 8,192 | 39.9 M | 19.5 GiB | 13 | 64,756 | 12.7 M | 17,483 | 297 |
| `wallet_bucket` | Replacing(ver) | chain, wallet, method, slot, bucket | 8,192 | 64.7 M | 6.8 GiB | 10 | 3,181 | 9.8 M | 40 | 2.5 |
| `slot_log` | MergeTree | chain, height, status | 8,192 | 24.2 M | 0.24 GiB | 70 | 17,001 | 0.8 M | 0 | 0 |
| `pos_ckpt` | Replacing | chain, wallet, method, slot, asset | 256 | 384,656 | 0.15 GiB | 11 | 161 | 75,332 | 178 | 0.4 |
| `wallet_card` | Replacing(ver) | chain, wallet, method | 8,192 | 18,040 | 11 MiB | 5 | 65,835 | 65,835 | 1,765,864 | 4,497 |
| `copy_outbox` | MergeTree | region, seq | 8,192 | 28,641 | 4.5 MiB | 11 | 2,086 | 4,235 | 3 | 0 |
| `sol_usd_minute` | Replacing | chain, minute | 8,192 | 52,070 | 2.4 MiB | 3 | 1,437 | 1,439 | 41,774 | 4.8 |
| `armed_log` | MergeTree | chain, wallet, at_height, at | 8,192 | 11,011 | 0.6 MiB | 2 | 34 | 38 | 6,651 | 5.5 |
| `quarantine` | MergeTree | chain, wallet, height, signature, reason | 8,192 | 156 | 0.2 MiB | 2 | 2 | 4 | 0 | 0 |
| `wallet_card_pending` | Replacing(ver) | chain, wallet, method | 8,192 | 80 | 17 KiB | 4 | new on 11-23 | | new on 11-23 | |
| `writer_epochs` | MergeTree | chain, role, epoch, nonce | 8,192 | 441 | 14 KiB | 4 | 9 | 9 | 8,646 | 0.2 |
| `watermarks` | Replacing | chain, name | 8,192 | 161 | 7 KiB | 5 | 177,131 | 177,131 | 673 | 0 |
| `gap_log` | MergeTree | chain, address, from_height | 8,192 | 164 | 7 KiB | 3 | 150 | 151 | 2,514 | 0 |
| `schema_log` | MergeTree | file | 8,192 | 12 | 2 KiB | 1 | 0 | 0 | 19 | 0 |
| `legacy_fills` | Replacing | wallet, slot, signature, leg_index | 8,192 | 0 | 0 | 0 | 0 | 0 | 4 | 0 |
| `wallet_card_coverage` | Replacing | chain, wallet | 8,192 | 0 | 0 | 0 | 0 | 0 | 1,116 | 0 |

- Partitioning: `raw_tx`, `wallet_tx`, `legs` and `sol_usd_minute` by `chain` (one value). `slot_log` and `copy_outbox` by day, `quarantine` by month. The rest are not partitioned.
- TTL: `slot_log` 30 days, `copy_outbox` 14 days. Nothing else.
- Merge cap of 16 GiB: `raw_tx`, `wallet_tx`, `legs`. It is added by the schema applier, not written in the DDL files (CODE).

**The older `wt` database** (CODE): 15 objects. Three hold rows and are still read by the main API: `wt.fills` (13 million rows), `wt.token_identity`, `wt.wallet_coverage`. Twelve are empty: 10 tables and 2 materialized views whose source table is never written. `wt.fills` is partitioned by day into 1,420 partitions, which is the layout the tracker's design doc calls "the 1.8M-row floor lesson" and replaced.

---

## 3. The ten questions, for the tables that matter

| Question | `raw_tx` | `wallet_tx` | `legs` | `pos_state` | `wallet_card` |
|---|---|---|---|---|---|
| 1. Does the sort key match the queries? | Yes | Yes | Yes | Yes | Yes |
| 2. Can ClickHouse locate a wallet efficiently? | Yes: 8,751 of 913,488 granules for a large wallet | Yes: 44 of 786,138 | Yes: 56 of 412,470 | Yes: 24 of 12,689 | Yes: 3 of 10 |
| 3. Does a wallet's data span many parts? | Its key range is in all 61 | all 28 | all 23 | all 13 | 3 of 5 |
| 4. Are queries scanning unneeded granules? | Yes: about 1 per part beyond what holds the rows | Yes | Yes | Yes | Yes: 3 granules is up to 43% of the table |
| 5. Is partitioning useful? | No: one partition | No | No | none | none |
| 6. Are parts fragmented? | 61 parts, most 10 to 17 GiB, by the cap | 28 | 23 | 13 | 5 |
| 7. Too many small parts? | No in steady state. 20,799 new parts a day, merged quickly | 88,395 a day | 82,897 a day | 64,756 a day | 65,835 a day for 18,040 rows |
| 8. Optimised for ingestion over reads? | Yes: the cap bounds merge cost and raises read cost | Yes | Yes | Partly | Yes: one insert per event |
| 9. Do wide columns make reads expensive? | Yes: `body`, 587 bytes per row compressed, 4.6 KB raw | Moderately: 25 columns of 128 bits | Moderately | Yes: `report` JSON, 3.4 KB | Yes: 2 JSON columns |
| 10. Is data duplicated across tables? | Yes: whole body per wallet; keys in 3 tables | Yes: derived from `raw_tx.body` | Yes | Yes: head version repeated | Yes |

---

## 4. Schema-level problems

Each problem with its table, the element, the current configuration, the access pattern, the evidence, why it hurts, alternatives, the expected benefit and the trade-off. Benefits are stated only where a measurement supports a number.

### S1. One block from every part, on every wallet read

| | |
|---|---|
| Tables | `wallet_tx`, `legs`, `raw_tx`, and to a lesser degree `pos_state`, `wallet_bucket` |
| Element | `PARTITION BY chain`; table setting `max_bytes_to_merge_at_max_space_in_pool = 16 GiB`; granules of 2,048, 2,048 and 1,024 |
| Access pattern | Point and range reads by one wallet, about 730,000 a day |
| Evidence | Granules read equals parts read in every plan. A count returning one number reads 61,105 rows. A wallet with rows in 3 parts is read in 29 (`06-read-floor.md`) |
| Why it is a problem | The floor is parts times granule. The part count is table size divided by 16 GiB and grows with the data |
| Why it is this way | CODE, the design doc: the cap is "the most free disk one merge can ask for", on a disk shared with the market data. It states the cost: "more parts for FINAL to merge at read time on the biggest tables" |
| Alternatives | A larger cap or none; smaller granules; a per-part filter on wallet; partitioning by a hash bucket of the wallet |
| Expected benefit | Linear in the part count and in the granule size. Not benchmarked on these tables |
| Trade-offs | A larger cap means merges that need more free disk and rewrite more data: `wallet_tx` already merges 18.8 bytes per byte inserted. Smaller granules mean a larger index in memory. Hash buckets were considered and rejected in the design doc: "more parts per insert, no gain < ~1B legs". `legs` is now at 839 million |

### S2. The archive shares the ledger's physical recipe

| | |
|---|---|
| Table | `raw_tx` |
| Element | Same engine, key, partition and cap as the ledger; granule 1,024; `body` at ZSTD(6) |
| Access pattern | Never read by key. Read as one wallet's whole range, in pages, by one background job |
| Evidence | 57 rows of body read per row returned; 273 MB per 1,000 rows; 184 GB a day of merges, the most of any table |
| Why it is a problem | A layout chosen for point reads costs the most on the table that has none |
| Alternatives, benefit, trade-offs | `05-raw-transaction-table.md` |

### S3. One archived body per wallet, not per transaction

| | |
|---|---|
| Table | `raw_tx` |
| Element | Sort key includes `wallet`; one row per (wallet, transaction) |
| Evidence | VERIFIED in the writer. The share of transactions stored more than once was not measured |
| Why it is a problem | The same 4.6 KB body is stored once for every tracked wallet in the transaction |
| Alternatives | One body per transaction with a small per-wallet index |
| Trade-offs | A re-parse of one wallet then reads bodies that are not contiguous by wallet. The current key was chosen so that "a per-wallet re-derivation is one range read" (CODE, DDL comment) |

### S4. Signatures and addresses stored as text

| | |
|---|---|
| Tables | `raw_tx`, `wallet_tx`, `legs`, and every table that names a wallet, asset or counterparty |
| Element | `String` holding base58 text: 88 characters for a signature, 44 for an address |
| Evidence | `signature`: 77.6 + 132.8 + 59.1 = 269.5 GiB, 29% of the database, ratio 1.0 to 1.2. `asset` 7.2 GiB, `counterparty` 6.7 GiB, `transfer_counterparty` 5.2 GiB, `pool` 3.1 GiB |
| Why it is a problem | Random text does not compress. The same signature is stored in three tables, and in `legs` once per asset |
| Alternatives | Fixed-width bytes (64 for a signature, 32 for an address); a compact transaction reference in `legs` in place of the signature |
| Expected benefit | 27% on those columns by arithmetic (64 against 88 bytes) |
| Trade-offs | Every reader and writer must encode and decode. The signature is part of the sort key in all three tables, so a change is a rebuild |

### S5. 128-bit integers holding 64-bit values

| | |
|---|---|
| Tables | `wallet_tx` (25 columns), `legs` (7 columns) |
| Element | `UInt128` and `Int128` for lamport and raw token amounts |
| Evidence | CODE: every source value is 64-bit, and the fold refuses an overflow. MEASURED on one part of each table: 0 of 5.8 million `native_post` values and 0 of 3.5 million leg deltas exceed 64 bits. Largest values seen: 5.4e14 and 8.4e17 |
| Size | 29.4 + 20.1 = 49.5 GiB compressed; 236 + 75 = 311 GiB uncompressed |
| Why it is a problem | A read decompresses and merges the uncompressed width. The fold page reads 46 columns, most of them 16 bytes wide |
| Why it is this way | CODE: the wide type exists for other chains that are not enabled |
| Alternatives | 64-bit columns for a chain whose amounts fit |
| Trade-offs | A chain with 256-bit amounts needs the wide type. That is a per-chain decision, and it applies to the EVM chain this project is ultimately for |

### S6. No codecs

| | |
|---|---|
| Tables | All |
| Element | 307 of 311 columns use the server default (LZ4) |
| Evidence | `height` 9.8 GiB, `block_time` 10.1 GiB, `ver` 9.1 GiB, `tx_index` 8.4 GiB across the tables, at ratios of 1.4 to 2.7. In the market-data tables the same kinds of column reach ratios of 12 to 26 with delta codecs (Phase 1) |
| Why it is a problem | Larger parts, more bytes per granule read |
| Trade-offs | Within one wallet the heights rise, so delta coding fits. Across wallets in one part they jump. The gain is real but smaller than on a time-sorted table |

### S7. Small state tables written one row per event

| | |
|---|---|
| Tables | `watermarks`, `wallet_card`, `pos_state`, `wallet_bucket` |
| Evidence | `watermarks`: 161 rows, 177,131 inserts a day, 36,302 merges a day. `wallet_card`: 18,040 rows, 65,835 inserts a day, 44.9 GB a day merged for 0.3 GB inserted. `pos_state`: 64,756 inserts a day, 52.4 GB a day merged. `wallet_bucket`: 9.8 million rows a day into a 64.7-million-row table |
| Why it is a problem | Each insert is a new part. Merges rewrite the table many times a day. Readers must use `FINAL` to see one version |
| Alternatives | Batch the writes; or keep fast-changing small state in a store built for updates |
| Trade-offs | Batching delays durability of a cursor. Another store is another system |

### S8. Large JSON in rows that are read by key

| | |
|---|---|
| Tables | `wallet_card` (`aggregates`, `ckpt`), `pos_state` (`report`, 15.5 GiB of the table's 19.5), `wallet_bucket` (`v2`, 5.0 GiB of 6.8) |
| Element | `String` JSON columns in tables with 8,192-row granules |
| Evidence | `card_heads`: 6.63 MB read to return 0.2 rows. `card_positions`: 130 MB for 2.6 rows; after the statement was split in two on 2026-11-23 its volume fell from 19.8 to 2.2 GB an hour |
| Why it is a problem | A granule of 8,192 rows of 3.4 KB JSON is about 28 MB. A point lookup reads whole granules |
| Alternatives | Smaller granules on these tables (`pos_ckpt` already uses 256); keep the JSON apart from the small guard fields; read the key columns first, then the JSON only for the rows needed |
| Trade-offs | Two reads per lookup. The 11-23 change shows the direction works |

### S9. Columns stored and not used

| | |
|---|---|
| Evidence, MEASURED | 79 of 311 columns were not selected by any query in 6 days. Most are in empty or write-only tables |
| Evidence, CODE | In `legs`, 8 columns are never read by a fold: `token_program`, `accounts_opened`, `accounts_closed`, `pool`, `pool_base_post`, `pool_quote_post`, `is_deleted`, `recorded_at`: 8.3 GiB. In `wallet_tx`, `fee_base`, `fee_priority` and `fee_split_src` are read only by tests and tombstone reads: 3.3 GiB. `recorded_at` is written on every table and read only by `version_probe` on `wallet_tx`: 1.2 GiB in total |
| Evidence, CODE | 8 of the 44 columns that the fold selects from `wallet_tx` have no consumer in the fold: `err`, `wrap_delta`, `pf_ours_route`, `pf_other_route`, `source`, `parser_version`, `cfg_rev`, `writer_epoch`. They are small (0.4 GiB) but are read 300,000 times a day |
| Why it is a problem | Storage, and bytes carried through every `FINAL` merge |
| Trade-offs | Some are kept as evidence for debugging. Whether that is worth a column is a product decision |

### S10. Enum values and columns that carry one value

| | |
|---|---|
| Evidence, CODE | `legs.decimals_src` is always `tx_meta`. `legs.value_src = per_ix` and `legs.asset_kind = perp` are never produced. `chain` is always `solana` in every table |
| Evidence, MEASURED on one part | `wallet_tx`: one `parser_version`, one `cfg_rev`; 88% of rows have no counterparty; 60% have no programs; 99.9% of `legs` rows have a zero route fee and a zero liquidity share |
| Why it is a problem | Low cost on disk because they compress well. They widen every row that is read and merged |

### S11. No retention on any data table

| | |
|---|---|
| Tables | All except `slot_log` (30 days) and `copy_outbox` (14 days) |
| Evidence | `raw_tx` grows about 12.9 GB a day. The database is 920.6 GiB on a disk with 745 GiB free that it shares with market data |
| Why it is this way | CODE, the design doc: "no TTL on truth tables" |
| Trade-offs | The ledger is the source of truth for PnL. The archive is a different question (`05-raw-transaction-table.md`) |

### S12. `FINAL` on every read, with versions that never collapse

| | |
|---|---|
| Tables | All replacing tables |
| Element | Reads use `FINAL`; the merge cap means old versions in different large parts are never merged away |
| Evidence | One small wallet: 129 distinct rows stored 387 times, in 3 parts (MEASURED). `fold_wallet_tx_page` costs 173 ms of CPU per call |
| Why it is a problem | Each read merges about 30 sorted streams. Re-parses and history loads write new versions of old rows, and the old versions stay |
| Trade-offs | The design doc states the choice: "a key whose versions sit in parts that never merge still reads as one row" |

### S13. The version column means six different things

| | |
|---|---|
| Evidence, CODE | `wallet_tx`, `legs`: parser version in the top 16 bits and a sequence. Summary tables: a 256-bit value built from two 128-bit halves. `wallet_card_pending`: a 128-bit value with a generation. `wallet_card_coverage`: milliseconds. `sol_usd_minute`: sample count and a sequence. `watermarks`: a clock |
| Why it is a problem | Not a performance problem. It makes the tables hard to reason about, and three DDL comments on these columns are out of date |

### S14. Empty and superseded tables

| | |
|---|---|
| Evidence | `legacy_fills` and `wallet_card_coverage` have 0 rows and are still queried (4 and 1,116 times a day). In `wt`, 12 objects are empty. Postgres still has `wallet_card` and `pos_state` tables the code no longer uses (CODE) |

### S15. The sort key and the processing order differ slightly

| | |
|---|---|
| Tables | `wallet_tx`, `legs` |
| Element | Key ends in `signature`. The fold orders by height, then index in the block |
| Evidence | CODE: the fold builds its own order key from `(height, tx_index, signature)` |
| Why it matters | Rows of one wallet in one block come back in signature order and are re-sorted in the application. Small, and only relevant when designing the key for a new chain |

---

## 5. Type and encoding facts the code guarantees

These are the facts a later design step needs. From the code trace (CODE) and the sample measurements (MEASURED).

| Fact | Basis |
|---|---|
| Every lamport and token amount is 64-bit at the source | CODE; MEASURED on samples |
| `height` fits in 40 bits (the summary version packs it so and refuses more) | CODE |
| `tx_index` is 32-bit, with 4294967295 meaning unknown | CODE |
| `leg_count` is 16-bit; more than 65,535 legs is rejected | CODE |
| `block_time` is stored with millisecond type and always holds whole seconds | MEASURED: 0 of 5.8 million rows have a millisecond part |
| No column is `Nullable`. Empty string and zero are the "none" markers | MEASURED and CODE |
| 18 columns are `Enum8`, 45 are `LowCardinality(String)` | MEASURED |
| `wallet_tx` has 10 classes, 7 venues, 3 sources in one part | MEASURED |
| `legs` has 13 kinds, 3 roles, 2 asset kinds, 5 value assets, 13 distinct decimals values in one part | MEASURED |
| Largest `tx_index` seen 7,061; most legs in one transaction 61 | MEASURED on one part |

---

## 6. Every table, every column

"Selected by queries per day" is MEASURED from `system.query_log`: how many SELECTs a day touched the column. 0 means no query read it in 6 days. "Bytes per row" is compressed bytes divided by rows.

### `wallet_tracker.raw_tx`

One row = one normalized transaction body archived for one tracked wallet. The same transaction is archived once per wallet it is processed for, so the key is (chain, wallet, height, signature).

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `chain` |
| ORDER BY and PRIMARY KEY | `chain, wallet, height, signature` |
| Index granularity | 1024 |
| Merge cap on the table | 16 GiB |
| TTL | none |
| Rows | 934,424,263 |
| Size on disk | 597.06 GiB (uncompressed 3985.34 GiB, ratio 6.7) |
| Active parts / partitions | 61 / 1 |
| Average part size / largest part | 10509.6 MB / 16.97 GB |
| Parts under 1,000 rows | 1 |
| Writes per day | 20,799 inserts, 18,804,690 rows, 904.1 rows per insert, 98.1 ms average |
| Reads per day | 33,632 queries, 9,192.4 GB, by 1 statements: raw_tx_wallet |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `chain` | `LowCardinality(String)` | chain slug, always `solana` (section 0.4). Partition key and first sort key | 12.52 MiB | 0.0% | 0.0 | 72.8 | default (LZ4) | 33,632 | yes | wallet_tx.chain, legs.chain, every table |
| `wallet` | `String` | base58 address of the tracked wallet W the body was processed for | 198.82 MiB | 0.0% | 0.2 | 201.4 | default (LZ4) | 33,632 | yes | wallet_tx.wallet, legs.wallet |
| `height` | `UInt64` | Solana slot of the transaction (`SvmTx.slot`) | 2.57 GiB | 0.4% | 2.9 | 2.7 | default (LZ4) | 33,632 | yes | body.slot, wallet_tx.height, legs.height |
| `signature` | `String` | base58 transaction signature | 77.60 GiB | 13.0% | 89.2 | 1.0 | default (LZ4) | 33,632 | yes | body.signature, wallet_tx.signature, legs.signature |
| `tx_index` | `UInt32` | index of the transaction inside its block; 4294967295 = unknown. From the stream frame field 5 or the RPC `transactionIndex` | 2.46 GiB | 0.4% | 2.8 | 1.4 | default (LZ4) | 33,632 | carried | body.tx_index (Option), wallet_tx.tx_index, legs.tx_index |
| `block_time` | `DateTime64(3, 'UTC')` | unix milliseconds; 0 = unknown. Writer: the block time stamped on the promoted item; walker: `tx.block_time_ms.unwrap_or(0)`; raw RPC item: `blockTime * 1000` | 2.54 GiB | 0.4% | 2.9 | 2.7 | default (LZ4) | 33,632 | yes (rederive) | body.block_time_ms (None for a stream body, see, wallet_tx.block_time, legs.block_time |
| `source` | `Enum8('stream' = 1, 'backfill' = 2, 'heal' = 3)` | which path wrote the input. `rederive` is refused, "archives inputs: a rederive never writes one") | 4.10 MiB | 0.0% | 0.0 | 217.5 | default (LZ4) | 33,632 | carried | wallet_tx.source, legs.source (those two can read `rederive`) |
| `norm_version` | `UInt16` | shape version of `body`: 1 = `NORM_VERSION` normalized `SvmTx`; 0 = the provider's raw RPC item. Version column of the engine | 7.97 MiB | 0.0% | 0.0 | 223.7 | default (LZ4) | 33,632 | yes | none |
| `body` | `String` | JSON of struct `SvmTx` for norm_version 1; the raw RPC item JSON for norm_version 0. See 1.5 | 511.10 GiB | 85.6% | 587.3 | 7.5 | ZSTD(6) | 33,632 | yes | pre/post lamports duplicate wallet_tx.native_pre/native_post; whole tx duplicated once per wallet |
| `recorded_at` | `DateTime64(3, 'UTC')` | server insert time | 417.49 MiB | 0.1% | 0.5 | 17.1 | default (LZ4) | 0 | never read | none |

### `wallet_tracker.wallet_tx`

One row = what one transaction did to one wallet's native balance, plus its class. Key (chain, wallet, height, signature); one row per (wallet, tx).

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `chain` |
| ORDER BY and PRIMARY KEY | `chain, wallet, height, signature` |
| Index granularity | 2048 |
| Merge cap on the table | 16 GiB |
| TTL | none |
| Rows | 1,600,349,152 |
| Size on disk | 192.94 GiB (uncompressed 571.79 GiB, ratio 3.0) |
| Active parts / partitions | 28 / 1 |
| Average part size / largest part | 7398.9 MB / 17.02 GB |
| Parts under 1,000 rows | 3 |
| Writes per day | 88,395 inserts, 52,283,450 rows, 591.5 rows per insert, 10.6 ms average |
| Reads per day | 367,637 queries, 6,314.8 GB, by 11 statements: activity_page, activity_page_after, fold_page_bounds, fold_page_tx_rows, fold_wallet_tx, fold_wallet_tx_capped, fold_wallet_tx_page, fold_wallet_tx_tail ... |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `chain` | `LowCardinality(String)` | chain slug, `solana` | 8.84 MiB | 0.0% | 0.0 | 173.9 | default (LZ4) | 366,573 | yes | every table |
| `wallet` | `String` | base58 address of W | 332.01 MiB | 0.2% | 0.2 | 206.4 | default (LZ4) | 366,573 | yes | legs.wallet, raw_tx.wallet |
| `height` | `UInt64` | Solana slot of the tx (`tx.slot`) | 4.58 GiB | 2.4% | 3.1 | 2.6 | default (LZ4) | 346,606 | yes (order key, page range, span audit) | legs.height, raw_tx.height, body.slot |
| `tx_index` | `UInt32` | index in block, 4294967295 unknown; sorts last inside its height | 4.08 GiB | 2.1% | 2.7 | 1.5 | default (LZ4) | 158,268 | yes (order key `OrderKey`, | legs.tx_index, raw_tx.tx_index, body.tx_index |
| `signature` | `String` | base58 signature | 132.82 GiB | 68.9% | 89.1 | 1.0 | default (LZ4) | 159,486 | yes | legs.signature, raw_tx.signature, body.signature |
| `block_time` | `DateTime64(3, 'UTC')` | unix ms of the block; 0 when unknown. Decompose sets `tx.block_time_ms.unwrap_or(0)`; the stream pipeline stamps it later from blocks_meta, interpolation or receive time, `stamp_block_time`) | 4.69 GiB | 2.4% | 3.1 | 2.5 | default (LZ4) | 158,433 | yes (rates, windows, buckets: | legs.block_time, raw_tx.block_time, body.block_time_ms |
| `block_time_src` | `Enum8('unknown' = 0, 'chain' = 1, 'interpolated' = 2)` | where the time came from: `chain` = the tx carried a time, `interpolated` = derived from real blocks_meta anchors only, `unknown` = no time | 6.85 MiB | 0.0% | 0.0 | 222.6 | default (LZ4) | 158,269 | output-only (activity `block_time_src`,; st-api drops a feed row with `unknown`,; the fold does not read it | flag TIME_INTERPOLATED (bit 8) when `interpolated` |
| `failed` | `UInt8` | 1 = the tx failed on chain; a failed tx writes only a wallet_tx row (fee only, no legs, | 1.66 MiB | 0.0% | 0.0 | 7.8 | default (LZ4) | 158,268 | yes,, | class `failed`, flag FAILED_TX (bit 10) |
| `err` | `LowCardinality(String)` | error text of a failed tx, `''` = none | 11.03 MiB | 0.0% | 0.0 | 140.3 | default (LZ4) | 158,268 | carried (no consumer found; activity does not output it) | body.err |
| `is_fee_payer` | `UInt8` | 1 when W is account index 0 | 202.78 MiB | 0.1% | 0.1 | 7.5 | default (LZ4) | 158,268 | yes relayer stamp) | body.keys[0] |
| `is_signer` | `UInt8` | 1 when W signed (`ctx.w_signed`) | 205.82 MiB | 0.1% | 0.1 | 7.4 | default (LZ4) | 158,268 | yes, | body (first `num_required_signatures` keys) |
| `native_pre` | `UInt128` | W's lamports before the tx; 0 when W is not an account key | 7.17 GiB | 3.7% | 4.8 | 3.3 | default (LZ4) | 158,268 | yes, one use: `UnreadBalances` decides whether the balances were read | body.pre_lamports |
| `native_post` | `UInt128` | W's lamports after the tx; the fold books the tradeable SOL balance from it, skipped for a PASSIVE_INFLOW row) | 7.17 GiB | 3.7% | 4.8 | 3.3 | default (LZ4) | 158,268 | yes | body.post_lamports; wallet_card.native_balance_raw (last value) |
| `native_delta` | `Int128` | `native_post - native_pre` | 4.28 GiB | 2.2% | 2.9 | 5.6 | default (LZ4) | 158,268 | yes, one use: `UnreadBalances`; also lamport identity | derivable from native_pre, native_post |
| `wrap_delta` | `Int128` | sum of the deltas of W's wSOL legs (role `wrap`), lamports | 319.18 MiB | 0.2% | 0.2 | 10.1 | default (LZ4) | 158,268 | carried (fold does not read it; only and the simulator) | sum of legs.delta_raw where role=wrap |
| `fee_total` | `UInt128` | the tx fee when W is the fee payer, else 0 | 2.43 GiB | 1.3% | 1.6 | 9.8 | default (LZ4) | 158,268 | yes,, | body.fee; fee_base + fee_priority |
| `fee_base` | `UInt128` | `min(5,000 x num_signatures, fee)` lamports | 627.00 MiB | 0.3% | 0.4 | 38.9 | default (LZ4) | 0 | never read by TXR (the fold SELECT omits it, | fee_total - fee_priority |
| `fee_priority` | `UInt128` | `fee_total - fee_base` | 2.35 GiB | 1.2% | 1.6 | 10.1 | default (LZ4) | 0 | never read by TXR | fee_total - fee_base |
| `fee_split_src` | `Enum8('none' = 0, 'sig_count' = 1, 'compute_budget' = 2)` | how the split was found: `compute_budget` when the ComputeBudget price x limit gives exactly the priority (floor or ceil), else `sig_count`; `none` when W did not pay | 298.19 MiB | 0.2% | 0.2 | 5.1 | default (LZ4) | 0 | never read by TXR | flag FEE_SPLIT (bit 2) is set whenever fee_total > 0 |
| `tip` | `UInt128` | lamports W paid as a tip (own fee outside the swap value; | 713.95 MiB | 0.4% | 0.5 | 30.9 | default (LZ4) | 158,268 | yes,, | none |
| `pf_ours_wallet` | `UInt128` | lamports W paid to our platform treasury as a platform fee | 2.25 MiB | 0.0% | 0.0 | 7.0 | default (LZ4) | 158,268 | yes, | flags VIA_TRENCHERS_MANUAL/BOT label its rate |
| `pf_other_wallet` | `UInt128` | lamports W paid to a third-party platform (listed fee wallets) | 640.82 MiB | 0.3% | 0.4 | 20.4 | default (LZ4) | 158,268 | yes | none |
| `venue_fee_wallet` | `UInt128` | lamports W paid as venue fees | 1.60 MiB | 0.0% | 0.0 | 8.0 | default (LZ4) | 158,268 | yes, | none |
| `pf_ours_route` | `UInt128` | route fee of ours taken inside the route from non-W accounts, gross add-back only; set only for class trade or token_swap | 1.60 MiB | 0.0% | 0.0 | 8.0 | default (LZ4) | 158,268 | carried (fold does not read it; only, a route with no caller found in st-api) | legs.route_fee_raw (per leg) |
| `pf_other_route` | `UInt128` | the same for third parties | 12.38 MiB | 0.0% | 0.0 | 3.8 | default (LZ4) | 158,268 | carried (as above, | legs.route_fee_raw |
| `pf_ours_quote` | `UInt128` | stable platform fee of ours, raw units of `quote_fee_asset` | 1.61 MiB | 0.0% | 0.0 | 8.0 | default (LZ4) | 158,268 | yes,, | none |
| `pf_other_quote` | `UInt128` | stable platform fee of others, same unit | 13.60 MiB | 0.0% | 0.0 | 4.3 | default (LZ4) | 158,268 | yes, | none |
| `quote_fee_asset` | `String` | the stable mint the quote fees are in, `''` none; never `native`, never empty for a stable | 4.47 MiB | 0.0% | 0.0 | 30.1 | default (LZ4) | 158,268 | yes, | none |
| `rent_paid_own` | `UInt128` | rent W funded for a W-owned token account kept by the tx: a balance (`rent_locked`), not PnL | 244.23 MiB | 0.1% | 0.2 | 33.6 | default (LZ4) | 158,268 | yes, through `rent_locked_delta()`, called | none |
| `rent_refund_own` | `UInt128` | a W-owned token account that existed, closed to W | 46.55 MiB | 0.0% | 0.0 | 26.5 | default (LZ4) | 158,268 | yes, through `rent_locked_delta()` | none |
| `rent_paid_other` | `UInt128` | rent W funded for any other kept account (venue PDA, recipient ATA): a cost | 205.07 MiB | 0.1% | 0.1 | 22.1 | default (LZ4) | 158,268 | yes, | none |
| `rent_refund_other` | `UInt128` | rent returned to W from any other account: income reversing `rent_paid_other` | 4.63 MiB | 0.0% | 0.0 | 11.1 | default (LZ4) | 158,268 | yes | none |
| `rent_gifted` | `UInt128` | a W-owned account kept, funded by another key: outside the identity, inside `rent_locked` | 16.58 MiB | 0.0% | 0.0 | 12.5 | default (LZ4) | 158,268 | yes | none |
| `rent_closed_away` | `UInt128` | a W-owned token account closed to another key: outside the identity, leaves `rent_locked`, | 2.73 MiB | 0.0% | 0.0 | 7.6 | default (LZ4) | 158,268 | yes | none |
| `swap_native` | `Int128` | the part of residual R attributed to a swap (class table,; wallet perspective, negative = paid | 1.83 GiB | 0.9% | 1.2 | 11.2 | default (LZ4) | 158,268 | yes,, | none |
| `transfer_native` | `Int128` | the part of R attributed to a transfer | 1.35 GiB | 0.7% | 0.9 | 15.7 | default (LZ4) | 158,268 | yes, | none |
| `unexplained` | `Int128` | R that matched no class row; non-zero = out of the headline | 1.95 MiB | 0.0% | 0.0 | 7.0 | default (LZ4) | 158,268 | yes | flag UNEXPLAINED (bit 0) |
| `unattributed_value` | `Int128` | swap value no position leg carries, in the legs' value asset, | 49.01 MiB | 0.0% | 0.0 | 3.1 | default (LZ4) | 158,268 | yes,, | flag UNATTRIBUTED_VALUE (bit 12) |
| `leg_count` | `UInt16` | number of legs rows of this tx; invariant I19 | 436.92 MiB | 0.2% | 0.3 | 6.6 | default (LZ4) | 178,231 | yes (fold guard, `torn_txs` | count of legs rows of the same key |
| `class` | `Enum8('unknown' = 0, 'trade' = 1, 'token_swap' = 2, 'transfer' = 3, 'airdrop' = 4, 'fee_only' = 5, 'failed' = 6, 'conversion' = 7, 'lp' = 8, 'mint_burn' = 9)` | transaction class: 0 unknown (`unexplained = R`), 1 trade (SOL or stable quoted buy/sell), 2 token_swap (position legs both ways), 3 transfer, 4 airdrop, 5 fee_only, 6 failed, 7 conversion (stables move opposite to R), 8 lp, 9 mint_burn. Table at | 253.30 MiB | 0.1% | 0.2 | 6.0 | default (LZ4) | 158,268 | yes,, | none |
| `venue` | `LowCardinality(String)` | one of 18 venue strings, `VENUE_VOCAB`), else `unknown`; chosen by `tx_venue` | 414.52 MiB | 0.2% | 0.3 | 3.7 | default (LZ4) | 158,268 | yes; output in activity | none |
| `programs` | `Array(LowCardinality(String))` | every program called, deduplicated in call order | 2.23 GiB | 1.2% | 1.5 | 7.4 | default (LZ4) | 158,268 | the filtered list is used; the full list is never read by TXR | body.calls[].program (indexes into keys) |
| `flags` | `UInt64` | bit set, see 2.5 | 638.75 MiB | 0.3% | 0.4 | 19.1 | default (LZ4) | 158,268 | yes (bits listed in 2.5) | class, failed, etc. restate some bits |
| `source` | `Enum8('stream' = 1, 'backfill' = 2, 'heal' = 3, 'rederive' = 4)` | which path wrote the row | 7.02 MiB | 0.0% | 0.0 | 217.2 | default (LZ4) | 158,268 | carried (fold ignores it; the hot path reads `prov.source` on in-memory rows, | raw_tx.source, legs.source |
| `parser_version` | `UInt16` | decomposition rules version, `PARSER_VERSION` = 13 | 13.74 MiB | 0.0% | 0.0 | 222.1 | default (LZ4) | 158,268 | carried (guards use `ver >> 48`, | `ver >> 48` |
| `cfg_rev` | `UInt32` | revision of the decomposition config (hash of the config fields, `SvmConfig::compute_rev`, | 27.34 MiB | 0.0% | 0.0 | 223.2 | default (LZ4) | 158,268 | carried; copied to leg provenance by `LegCarried`, no consumer found | body of the config is not stored |
| `writer_epoch` | `UInt32` | epoch of the process that wrote it (`writer_epochs`), never part of `ver` | 29.78 MiB | 0.0% | 0.0 | 204.9 | default (LZ4) | 158,268 | carried; copied to leg provenance, no consumer found | gap_log.writer_epoch, armed_log.writer_epoch, watermarks.epoch |
| `ver` | `UInt64` | version, see 0.5 | 6.19 GiB | 3.2% | 4.2 | 1.9 | default (LZ4) | 158,268 | yes (engine version; torn-write guard; dedupe in the fold; checkpoint rate revision | `(parser_version << 48) \\| seq48` |
| `is_deleted` | `UInt8` | 1 = tombstone (R9) | 825.87 KiB | 0.0% | 0.0 | 8.4 | default (LZ4) | 1,221 | yes | none |
| `recorded_at` | `DateTime64(3, 'UTC')` | server insert time | 482.65 MiB | 0.2% | 0.3 | 25.3 | default (LZ4) | 20,124 | yes, one use: ledger version (`LedgerVersion.max_recorded_at_ms`,, also stored as `wallet_card.ledger_max_recorded_at_ms` | none |
| `transfer_counterparty` | `String` | the one system-program peer of a SOL-only transfer (sender if W received, recipient if W sent), or the program/outer signer when inferred (flag PEER_INFERRED), `''` unknown (`D2`, | 5.19 GiB | 2.7% | 3.5 | 2.2 | default (LZ4) | 158,268 | yes funding sender,; also activity feed | legs.counterparty on a transfer's money legs |
| `created_mints` | `Array(String)` | mints W created in this tx (Tier A launchpad creates, `D3`, `core/svm/create.rs`), sorted, each once | 189.34 MiB | 0.1% | 0.1 | 65.1 | default (LZ4) | 3 | yes for the created-mints route only; TXR never reads it | none |

### `wallet_tracker.legs`

One row = one asset's balance change of one wallet in one transaction. Key (chain, wallet, height, signature, asset).

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `chain` |
| ORDER BY and PRIMARY KEY | `chain, wallet, height, signature, asset` |
| Index granularity | 2048 |
| Merge cap on the table | 16 GiB |
| TTL | none |
| Rows | 839,147,320 |
| Size on disk | 107.35 GiB (uncompressed 286.69 GiB, ratio 2.7) |
| Active parts / partitions | 23 / 1 |
| Average part size / largest part | 5011.7 MB / 11.37 GB |
| Parts under 1,000 rows | 1 |
| Writes per day | 82,897 inserts, 12,376,456 rows, 149.3 rows per insert, 6.9 ms average |
| Reads per day | 332,134 queries, 3,474.3 GB, by 6 statements: activity_legs, fold_legs, fold_legs_capped, fold_legs_page, fold_legs_tail, fold_page_leg_rows |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `chain` | `LowCardinality(String)` | `solana` | 4.72 MiB | 0.0% | 0.0 | 170.8 | default (LZ4) | 332,133 | yes | every table |
| `wallet` | `String` | base58 address of W | 174.84 MiB | 0.2% | 0.2 | 205.4 | default (LZ4) | 332,133 | yes | wallet_tx.wallet |
| `height` | `UInt64` | slot of the tx | 2.60 GiB | 2.4% | 3.3 | 2.4 | default (LZ4) | 332,133 | yes (order key, page range) | wallet_tx.height |
| `tx_index` | `UInt32` | index in block, 4294967295 unknown | 1.88 GiB | 1.8% | 2.4 | 1.7 | default (LZ4) | 158,219 | yes (order key) | wallet_tx.tx_index |
| `signature` | `String` | base58 tx signature | 59.11 GiB | 55.1% | 75.6 | 1.2 | default (LZ4) | 158,219 | yes (join to tx in `attach_legs`, | wallet_tx.signature |
| `asset` | `String` | token mint (base58) of the leg, or the literal `native` for a DLMM native-coin leg (`NATIVE_ASSET`,, | 5.80 GiB | 5.4% | 7.4 | 6.0 | default (LZ4) | 158,219 | yes (key, `OrderKey`) | none |
| `asset_kind` | `Enum8('fungible' = 1, 'native' = 2, 'perp' = 3)` | `fungible` for every draft leg; `native` only the DLMM LP SOL leg; `perp` is reserved and never produced | 4.04 MiB | 0.0% | 0.0 | 197.9 | default (LZ4) | 158,219 | yes, | none |
| `token_program` | `Enum8('none' = 0, 'spl' = 1, 't22' = 2)` | token program of W's accounts of the mint (Token or Token-2022) | 98.02 MiB | 0.1% | 0.1 | 8.2 | default (LZ4) | 0 | never read by LGR; the read row sets `TokenProgram::None` | none |
| `role` | `Enum8('position' = 1, 'quote' = 2, 'wrap' = 3)` | position = an investment; quote = a stable (money); wrap = wSOL (money). Never a position for quote or wrap | 135.95 MiB | 0.1% | 0.2 | 5.9 | default (LZ4) | 158,219 | yes,,, | none |
| `kind` | `Enum8('unknown' = 0, 'buy' = 1, 'sell' = 2, 'swap_in' = 3, 'swap_out' = 4, 'transfer_in' = 5, 'transfer_out' = 6, 'airdrop' = 7, 'mint' = 8, 'burn' = 9, 'lp_in' = 10, 'lp_out' = 11, 'conversion' = 12)` | the class table's kind of the leg. Comment: "airdrop and mint are costless, transfer_in is unbased (doc 8.2)" | 280.99 MiB | 0.3% | 0.4 | 2.8 | default (LZ4) | 158,219 | yes,,, | none |
| `leg_index` | `UInt16` | dense index of the leg inside (tx, wallet), assets sorted by mint ascending "feeds the copy wire"; `Decomposition::check_shape`, | 92.39 MiB | 0.1% | 0.1 | 17.3 | default (LZ4) | 158,219 | output-only: activity sorts legs by it; hot checkpoint tie-break sort; the fold does not read it | position in the asset-sorted list |
| `delta_raw` | `Int128` | W's net change of the mint in raw token units: `sum(post) - sum(pre)` over W's accounts of the mint; negative = sent | 4.50 GiB | 4.2% | 5.8 | 2.8 | default (LZ4) | 158,219 | yes, | derivable from pre/post observed |
| `decimals` | `UInt8` | token decimals taken from the tx's own pre and post token balances; two different values in one tx quarantine the tx | 131.89 MiB | 0.1% | 0.2 | 6.1 | default (LZ4) | 158,219 | yes, | none |
| `decimals_src` | `Enum8('unknown' = 0, 'tx_meta' = 1, 'conflict' = 2, 'token_meta' = 3)` | where the decimals came from. The writer sets `tx_meta` for every leg; the other three values are never constructed in the writer path (no `DecimalsSrc::Conflict/Unknown/TokenMeta` construction found outside tests) | 3.56 MiB | 0.0% | 0.0 | 224.7 | default (LZ4) | 158,219 | yes, confidence reason; activity decides if decimals are shown | flag DECIMALS_CONFLICT (bit 3) |
| `pre_observed_raw` | `UInt128` | sum of the pre-tx balances of W's accounts of the mint that the tx lists (accounts the tx did not touch are not counted) | 4.60 GiB | 4.3% | 5.9 | 2.7 | default (LZ4) | 158,219 | yes, two uses: `UnreadBalances` and the activity lifecycle | none (aggregate of body.pre_tokens) |
| `post_observed_raw` | `UInt128` | the same after the tx | 4.61 GiB | 4.3% | 5.9 | 2.7 | default (LZ4) | 158,219 | yes wrapped and stable balances;; activity lifecycle) | body.post_tokens aggregate |
| `accounts_opened` | `UInt8` | W's token accounts of the mint present post but not pre, clamped to 255 | 133.86 MiB | 0.1% | 0.2 | 5.0 | default (LZ4) | 0 | never read by LGR (read row sets 0) | none |
| `accounts_closed` | `UInt8` | accounts present pre but not post, clamped to 255 | 50.58 MiB | 0.0% | 0.1 | 11.9 | default (LZ4) | 0 | never read by LGR | none |
| `value_asset` | `LowCardinality(String)` | unit of `value_raw` and `route_fee_raw`: `''` no value side, `native` lamports, or a stable mint,; stables listed in: USDC, USDT, USD1, wSOL) | 135.73 MiB | 0.1% | 0.2 | 6.0 | default (LZ4) | 158,219 | yes,, | repeated on every priced leg of a tx; `wallet_tx.quote_fee_asset` for fee side |
| `value_raw` | `Int128` | the leg's value in `value_asset` raw units from W's side, + received, - paid; meaningful only when `value_src` is measured, else 0,, | 1.85 GiB | 1.7% | 2.4 | 6.7 | default (LZ4) | 158,219 | yes (via `leg.value()`:, | none |
| `value_src` | `Enum8('none' = 0, 'exact_single' = 1, 'route_flow' = 2, 'per_ix' = 3, 'unknown' = 4, 'market' = 5)` | the value ladder rung: none and unknown = value unknown (A7 marker); exact_single, route_flow, market = measured; `per_ix` is reserved and never produced (no producer found); market = a token-swap side priced by the other side's pool flow (TRE-7604) | 130.99 MiB | 0.1% | 0.2 | 6.1 | default (LZ4) | 158,219 | yes (`is_measured()` gates `value_raw`,;,; output in activity | flag VALUE_UNKNOWN (bit 0) when unknown |
| `route_fee_raw` | `UInt128` | fee taken inside the route from non-W accounts, in `value_asset` units: gross add-back | 11.88 MiB | 0.0% | 0.0 | 3.5 | default (LZ4) | 158,219 | yes, | wallet_tx.pf_ours_route + pf_other_route (tx level) |
| `counterparty` | `String` | `''` none. For transfer legs the one owner that sent or received the mint; for a Meteora DLMM LP leg the pair (parser 12, | 6.67 GiB | 6.2% | 8.5 | 2.0 | default (LZ4) | 158,219 | yes,,,; output in activity | wallet_tx.transfer_counterparty for SOL transfers |
| `pool` | `String` | address of the counterparty pool group a `route_flow` leg was measured against, `''` none (`PoolObs.address`, | 3.06 GiB | 2.8% | 3.9 | 4.6 | default (LZ4) | 0 | never read by LGR (read row: `pool: None`); tests `leg.pool` and therefore sees `None` on a read leg | none |
| `pool_base_post` | `UInt128` | post-tx balance of the pool's base vault; meaningful only with flag POOL_POST_KNOWN | 2.48 GiB | 2.3% | 3.2 | 5.0 | default (LZ4) | 0 | never read by LGR | none |
| `pool_quote_post` | `UInt128` | the quote vault, same rule | 2.10 GiB | 2.0% | 2.7 | 6.0 | default (LZ4) | 0 | never read by LGR | none |
| `flags` | `UInt32` | bits, see 3.5 | 289.62 MiB | 0.3% | 0.4 | 11.0 | default (LZ4) | 158,219 | yes for 2 bits (3.5) | none |
| `source` | `Enum8('stream' = 1, 'backfill' = 2, 'heal' = 3, 'rederive' = 4)` | writer path | 3.84 MiB | 0.0% | 0.0 | 208.3 | default (LZ4) | 158,219 | carried | wallet_tx.source (same `Provenance`) |
| `parser_version` | `UInt16` | `PARSER_VERSION` of the decomposition | 7.38 MiB | 0.0% | 0.0 | 217.0 | default (LZ4) | 158,219 | carried (the guard uses `ver >> 48`) | `ver >> 48` |
| `ver` | `UInt64` | version, section 0.5; equals the tx row's `ver` for one write ("Every write gives a transaction's row and legs one ver", | 2.93 GiB | 2.7% | 3.7 | 2.1 | default (LZ4) | 158,219 | yes (engine version, read guard, torn check, checkpoint rev | wallet_tx.ver |
| `is_deleted` | `UInt8` | 1 = tombstone | 520.78 KiB | 0.0% | 0.0 | 7.1 | default (LZ4) | 0 | yes (engine) | none |
| `block_time` | `DateTime64(3, 'UTC')` | unix ms of the tx; same value as wallet_tx.block_time with `block_time_ms`, restamped by `stamp_block_time`, | 2.91 GiB | 2.7% | 3.7 | 2.1 | default (LZ4) | 158,219 | yes, | wallet_tx.block_time, raw_tx.block_time |
| `recorded_at` | `DateTime64(3, 'UTC')` | server insert time | 350.64 MiB | 0.3% | 0.4 | 18.3 | default (LZ4) | 0 | never read | none |
| `fills` | `UInt16` | pools filled through (D4 comment above); 0 = not recorded | 188.55 MiB | 0.2% | 0.2 | 8.5 | default (LZ4) | 158,219 | yes,,, | none |
| `lp_share_bps` | `UInt16` | share of a DLMM position withdrawn, 0..10000 bps, on `lp_out` legs; 0 = none (`rows::lp_share_of`, | 1.12 MiB | 0.0% | 0.0 | 6.2 | default (LZ4) | 158,219 | yes | none |

### `wallet_tracker.pos_state`

One row = one position (asset) of one card version set: key (chain, wallet, method, slot, asset); the `base` and `ver` name which write produced it. Also holds lineage fence rows with `asset = '~fence:<base>'`.

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | none |
| ORDER BY and PRIMARY KEY | `chain, wallet, method, slot, asset` |
| Index granularity | 8192 |
| Merge cap on the table | none (server default 150 GiB) |
| TTL | none |
| Rows | 39,884,200 |
| Size on disk | 19.48 GiB (uncompressed 125.58 GiB, ratio 6.4) |
| Active parts / partitions | 13 / 1 |
| Average part size / largest part | 1609.1 MB / 11.57 GB |
| Parts under 1,000 rows | 3 |
| Writes per day | 64,756 inserts, 12,734,686 rows, 196.7 rows per insert, 5.1 ms average |
| Reads per day | 17,483 queries, 297.1 GB, by 3 statements: card_position_vers, card_positions, ckpt_torn_positions |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `chain` | `LowCardinality(String)` | `solana` | 254.93 KiB | 0.0% | 0.0 | 135.1 | default (LZ4) | 17,463 | yes | all |
| `wallet` | `String` | base58 wallet | 7.57 MiB | 0.0% | 0.2 | 198.5 | default (LZ4) | 17,463 | yes | wallet_card.wallet |
| `method` | `LowCardinality(String)` | `wac` or `fifo` | 254.90 KiB | 0.0% | 0.0 | 135.1 | default (LZ4) | 17,463 | yes | wallet_card.method |
| `slot` | `UInt8` | 0 or 1, the position slot | 230.56 KiB | 0.0% | 0.0 | 148.4 | default (LZ4) | 17,463 | yes | wallet_card.slot |
| `asset` | `String` | mint base58, or `~fence:<base>` for a lineage fence | 1.37 GiB | 8.0% | 36.9 | 1.1 | default (LZ4) | 17,463 | yes | `report.asset` |
| `state` | `LowCardinality(String)` | `open`, `closed_exact`, `closed_dust`, `closed_transfer`, `closed_swapped` (`state_text`,, or `fence` for a fence row | 5.19 MiB | 0.0% | 0.1 | 6.5 | default (LZ4) | 1,802 | yes | `report.state` |
| `last_ms` | `Int64` | ms of the position's last event (`PositionReport.last_ms`); 0 for a fence | 177.81 MiB | 1.0% | 4.7 | 1.5 | default (LZ4) | 1,802 | yes | `report.last_ms` |
| `report` | `String` | JSON of `PositionReport` (5.4); `''` for a fence | 15.54 GiB | 90.8% | 418.4 | 6.7 | default (LZ4) | 1,802 | yes (parsed at | state, last_ms, asset repeat inside |
| `base` | `UInt64` | `write_id` of the whole card that started the set | 1.76 MiB | 0.0% | 0.0 | 151.8 | default (LZ4) | 17,463 | yes | wallet_card.base |
| `write_id` | `UInt64` | id of the write | 1.76 MiB | 0.0% | 0.0 | 152.4 | default (LZ4) | 1,802 | carried (not used at | wallet_card.write_id |
| `ver_hi` | `UInt128` | version high half of the head the row was written for | 2.69 MiB | 0.0% | 0.1 | 199.4 | default (LZ4) | 17,463 | yes (rules 1 and 2) | wallet_card.ver_hi (same write) |
| `ver_lo` | `UInt128` | low half | 2.65 MiB | 0.0% | 0.1 | 202.3 | default (LZ4) | 17,463 | yes | wallet_card.ver_lo |
| `ver` | `UInt256` | engine version `ver_hi * 2^128 + ver_lo` | 5.41 MiB | 0.0% | 0.1 | 198.0 | default (LZ4) | 15,661 | yes | ver_hi, ver_lo |
| `recorded_at` | `DateTime64(3, 'UTC')` | server insert time | 1.80 MiB | 0.0% | 0.0 | 148.5 | default (LZ4) | 0 | never read | none |

### `wallet_tracker.wallet_bucket`

One row = one 15-minute bucket of one card slot: key (chain, wallet, method, slot, bucket). `bucket` is UTC minutes since 1970 floored to 15 (`bucket_of`, `FOLD/buckets.rs:68-72`).

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | none |
| ORDER BY and PRIMARY KEY | `chain, wallet, method, slot, bucket` |
| Index granularity | 8192 |
| Merge cap on the table | none (server default 150 GiB) |
| TTL | none |
| Rows | 64,653,161 |
| Size on disk | 6.76 GiB (uncompressed 55.40 GiB, ratio 8.2) |
| Active parts / partitions | 10 / 1 |
| Average part size / largest part | 725.9 MB / 2.49 GB |
| Parts under 1,000 rows | 1 |
| Writes per day | 3,181 inserts, 9,822,926 rows, 3088 rows per insert, 13.5 ms average |
| Reads per day | 40 queries, 2.5 GB, by 1 statements: card_buckets |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `chain` | `LowCardinality(String)` | `solana` | 319.51 KiB | 0.0% | 0.0 | 183.8 | default (LZ4) | 40 | yes | all |
| `wallet` | `String` | base58 wallet | 11.27 MiB | 0.2% | 0.2 | 228.2 | default (LZ4) | 40 | yes | all |
| `method` | `LowCardinality(String)` | `wac`/`fifo` | 319.47 KiB | 0.0% | 0.0 | 183.8 | default (LZ4) | 40 | yes | wallet_card.method |
| `slot` | `UInt8` | 0 or 1, the card's slot | 319.57 KiB | 0.0% | 0.0 | 183.4 | default (LZ4) | 40 | yes | wallet_card.slot |
| `bucket` | `UInt32` | minutes since 1970, multiple of 15, saturating at u32::MAX (year 10,135, | 197.67 MiB | 3.1% | 3.2 | 1.2 | default (LZ4) | 40 | yes | derivable from `last_t_ms` |
| `base` | `UInt64` | `write_id` of the whole card that started the lineage | 2.13 MiB | 0.0% | 0.0 | 214.7 | default (LZ4) | 40 | yes (`bucket_breaks`) | wallet_card.base |
| `write_id` | `UInt64` | id of the write | 2.13 MiB | 0.0% | 0.0 | 214.7 | default (LZ4) | 40 | carried (`totals_of` ignores it) | wallet_card.write_id |
| `realized_native_known` | `UInt8` | marker: 1 when `realized_native` is known; 0 when a sum overflowed Int64 or a native value was unknown | 281.69 KiB | 0.0% | 0.0 | 208.0 | default (LZ4) | 40 | yes | none |
| `realized_native` | `Int64` | realized PnL of the bucket's disposals in native raw units (lamports); a sum that does not fit an Int64 is stored unknown, never wrapped | 136.24 MiB | 2.1% | 2.2 | 3.4 | default (LZ4) | 40 | yes (calendar) | none |
| `realized_usd_known` | `UInt8` | marker for `realized_usd_e6` | 330.92 KiB | 0.0% | 0.0 | 177.1 | default (LZ4) | 40 | yes | none |
| `realized_usd_e6` | `Int64` | realized PnL in micro-dollars | 129.35 MiB | 2.0% | 2.1 | 3.5 | default (LZ4) | 40 | yes | none |
| `disposals` | `UInt32` | number of disposals in the bucket | 43.95 MiB | 0.7% | 0.7 | 5.2 | default (LZ4) | 40 | yes | none |
| `wins` | `UInt32` | closed episodes won in the bucket | 25.85 MiB | 0.4% | 0.4 | 8.9 | default (LZ4) | 40 | yes | `v2.breakeven`, `v2.unscored` are the other outcomes |
| `losses` | `UInt32` | closed episodes lost | 32.75 MiB | 0.5% | 0.5 | 7.0 | default (LZ4) | 40 | yes | none |
| `rated` | `UInt8` | 1 only when the bucket's realized USD came from a real rate; the calendar serves rows only when every bucket row is rated; written as `totals.rated && usd.is_some()` | 48.98 KiB | 0.0% | 0.0 | 4.5 | default (LZ4) | 40 | yes (serve gate) | wallet_card.rated is the head-level cousin |
| `last_t_ms` | `Int64` | ms of the bucket's last applied tx (`BucketTotals.last_t_ms`) | 323.79 MiB | 5.0% | 5.3 | 1.4 | default (LZ4) | 40 | yes | wallet_tx.block_time (max) |
| `ver_hi` | `UInt128` | version of the write (head's version) | 4.18 MiB | 0.1% | 0.1 | 219.2 | default (LZ4) | 40 | yes (`bucket_breaks`) | wallet_card.ver_hi |
| `ver_lo` | `UInt128` | low half | 4.21 MiB | 0.1% | 0.1 | 217.5 | default (LZ4) | 40 | yes | wallet_card.ver_lo |
| `ver` | `UInt256` | engine version (server DEFAULT, | 8.13 MiB | 0.1% | 0.1 | 225.1 | default (LZ4) | 0 | yes (engine) | ver_hi, ver_lo |
| `recorded_at` | `DateTime64(3, 'UTC')` | server insert time | 2.13 MiB | 0.0% | 0.0 | 214.5 | default (LZ4) | 0 | never read | none |
| `end_native_balance` | `Int64` | wallet native lamports after the bucket's last applied tx (the fold's last observed `native_post`); 0 when `end_known = 0` | 241.74 MiB | 3.8% | 3.9 | 1.9 | default (LZ4) | 40 | yes (calendar day balances, `end_of`, | wallet_tx.native_post of the bucket's last tx |
| `end_position_basis_native` | `Int64` | native cost of the open positions after that tx | 117.04 MiB | 1.8% | 1.9 | 3.9 | default (LZ4) | 40 | yes | sum of open positions' basis in pos_state.report |
| `end_known` | `UInt8` | marker; 0 also when a value does not fit an Int64 or is negative (`end_of` reads a negative as unknown) | 301.49 KiB | 0.0% | 0.0 | 194.4 | default (LZ4) | 40 | yes | none |
| `v2_known` | `UInt8` | marker for `v2` | 259.55 KiB | 0.0% | 0.0 | 225.8 | default (LZ4) | 40 | yes | none |
| `v2` | `String` | JSON of `BucketV2` (7.4); `''` unknown | 5.03 GiB | 80.0% | 83.5 | 8.0 | default (LZ4) | 40 | yes (window sums `periods_of`, parsed by `totals_of` | none |

### `wallet_tracker.wallet_card`

One row = one stored version of a card head for (chain, wallet, method). `method` is `wac` or `fifo` (`CostMethod::as_str`, `FOLD/mod.rs:217-222`). After merges one row per key; before, several versions.

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | none |
| ORDER BY and PRIMARY KEY | `chain, wallet, method` |
| Index granularity | 8192 |
| Merge cap on the table | none (server default 150 GiB) |
| TTL | none |
| Rows | 18,040 |
| Size on disk | 11.12 MiB (uncompressed 40.75 MiB, ratio 3.7) |
| Active parts / partitions | 5 / 1 |
| Average part size / largest part | 2.3 MB / 0.01 GB |
| Parts under 1,000 rows | 3 |
| Writes per day | 65,835 inserts, 65,835 rows, 1 rows per insert, 5.3 ms average |
| Reads per day | 1,765,864 queries, 4,497.2 GB, by 2 statements: card_head_exists, card_heads |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `chain` | `LowCardinality(String)` | `solana` | 288 B | 0.0% | 0.0 | 59.2 | default (LZ4) | 1,765,862 | yes | all tables |
| `wallet` | `String` | base58 wallet | 745.33 KiB | 7.2% | 42.3 | 1.0 | default (LZ4) | 1,765,862 | yes | all tables |
| `method` | `LowCardinality(String)` | cost method `wac` or `fifo` | 282 B | 0.0% | 0.0 | 60.4 | default (LZ4) | 1,765,862 | yes | pos_state.method, wallet_bucket.method, pos_ckpt.method |
| `fold_version` | `UInt16` | `FOLD_VERSION` of the fold that wrote the card (16 at 7541a10fc9,; top 16 bits of `ver_hi` | 205 B | 0.0% | 0.0 | 165.0 | default (LZ4) | 634,321 | yes (`accepts` guard; read serves only the current fold version) | `ver_hi >> 112` |
| `height` | `UInt64` | slot of the card's applied key: the newest applied tx (`CardHead.applied`,; 0 for an empty fold | 59.86 KiB | 0.6% | 3.4 | 2.2 | default (LZ4) | 634,321 | yes (guard order, `ver_hi` bits 72..111) | `ver_hi`, ckpt JSON `applied_through` |
| `tx_index` | `UInt32` | tx index of the applied key; 4294967295 unknown | 37.57 KiB | 0.4% | 2.1 | 1.8 | default (LZ4) | 634,321 | yes | `ver_hi` bits 40..71, ckpt JSON |
| `signature` | `String` | signature of the applied key (not part of `ver`: two txs of one block with unknown index tie, | 900.25 KiB | 8.8% | 51.1 | 1.0 | default (LZ4) | 634,321 | yes (`CardKey` order) | ckpt JSON `applied_through` |
| `ledger_txs` | `UInt64` | transactions the card folded; with the applied key, its revision (`FullCard.txs`, | 49.47 KiB | 0.5% | 2.8 | 2.7 | default (LZ4) | 634,321 | yes (`accepts`: at the same key the card with more txs wins) | `ver_hi` low 40 bits; `aggregates.txs` |
| `writer` | `LowCardinality(String)` | `fold` = an API process's read fold, `hot` = the writer's hot state (`CardWriter`, | 2.72 KiB | 0.0% | 0.2 | 6.1 | default (LZ4) | 634,321 | yes (`accepts`: a hot write never replaces a fold card at the same count; top bit of `ver_lo`) | `ver_lo` bit 127 |
| `stale` | `UInt8` | 1 = the head can no longer be vouched for (an invalidation) | 5.19 KiB | 0.1% | 0.3 | 3.2 | default (LZ4) | 634,321 | yes (every read refuses a stale head) | none |
| `floor_known` | `UInt8` | marker: 1 when the floor columns hold a value | 5.19 KiB | 0.1% | 0.3 | 3.2 | default (LZ4) | 634,321 | yes | none |
| `floor_height` | `UInt64` | while stale: height of the revision a whole card must reach to replace the head (`mark_stale`, | 11.69 KiB | 0.1% | 0.7 | 11.3 | default (LZ4) | 634,321 | yes | wallet_card_pending.floor_height (a separate concept: a pending tx floor) |
| `floor_tx_index` | `UInt32` | tx index of that floor | 9.30 KiB | 0.1% | 0.5 | 7.1 | default (LZ4) | 634,321 | yes | wallet_card_pending |
| `floor_signature` | `String` | signature of that floor | 159.42 KiB | 1.5% | 9.0 | 1.1 | default (LZ4) | 634,321 | yes | wallet_card_pending |
| `floor_txs` | `UInt64` | tx count of that floor | 1.17 KiB | 0.0% | 0.1 | 1.3 | default (LZ4) | 634,321 | yes | wallet_card_pending |
| `usd_final` | `UInt8` | "A fold with final rates: its USD is final" (`CardFigures`, | 2.57 KiB | 0.0% | 0.1 | 6.4 | default (LZ4) | 634,321 | yes, | none |
| `complete` | `UInt8` | `pnl_confidence` complete | 9.75 KiB | 0.1% | 0.6 | 1.7 | default (LZ4) | 634,321 | output-only | `aggregates.confidence_complete` |
| `native_balance_known` | `UInt8` | marker for `native_balance_raw` | 9.86 KiB | 0.1% | 0.6 | 1.7 | default (LZ4) | 634,321 | yes (marker) | none |
| `native_balance_raw` | `UInt128` | lamports: the card summary's native balance (the fold's last `native_post`, `CardSummary::native_balance_raw`) | 53.53 KiB | 0.5% | 3.0 | 4.9 | default (LZ4) | 634,321 | output-only | wallet_tx.native_post (last), `aggregates.balances` |
| `last_tx_known` | `UInt8` | marker for `last_tx_ms` | 9.60 KiB | 0.1% | 0.5 | 1.7 | default (LZ4) | 634,321 | yes (marker) | none |
| `last_tx_ms` | `Int64` | ms of the newest dated tx | 68.12 KiB | 0.7% | 3.9 | 1.9 | default (LZ4) | 634,321 | yes max on advance,, monitor) | wallet_tx.block_time (max), ckpt JSON `last_tx_ms` |
| `undated_txs` | `UInt32` | txs without a block time among the folded txs | 22.20 KiB | 0.2% | 1.3 | 3.0 | default (LZ4) | 634,321 | output-only/yes withholds when > 0; | count of wallet_tx rows with block_time 0 |
| `ledger_known` | `UInt8` | marker: 1 when the card was folded from a known ledger (a fold), 0 for a hot write | 2.58 KiB | 0.0% | 0.1 | 6.4 | default (LZ4) | 634,321 | yes | none |
| `ledger_rows` | `UInt64` | `version_probe.count()` at fold time (`LedgerVersion.rows`, | 48.44 KiB | 0.5% | 2.7 | 2.7 | default (LZ4) | 634,321 | yes (`folded_from_an_older_ledger`, | wallet_tx row count |
| `ledger_max_recorded_at_ms` | `Int64` | `max(wallet_tx.recorded_at)` at fold time, ms; negative counts as 0 in the rank | 62.74 KiB | 0.6% | 3.6 | 2.1 | default (LZ4) | 634,321 | yes (same guard, `ver_lo` bits 84..126) | wallet_tx.recorded_at (max) |
| `ledger_legs` | `UInt64` | `sum(wallet_tx.leg_count)` at fold time (the probe's `n_legs`) | 46.99 KiB | 0.5% | 2.7 | 2.8 | default (LZ4) | 634,321 | output-only (`as_of` in, `LedgerVersion.legs` sizes the fold permit, | legs row count |
| `rate_known` | `UInt8` | marker for the rate epoch | 144 B | 0.0% | 0.0 | 117.5 | default (LZ4) | 634,321 | yes | none |
| `rate_boot` | `Int64` | which process computed the card's USD: pid and boot time mixed to 63 bits (`BOOT`,; -1 = `AT_WRITE`, a card whose USD the writer computed at write time from its own rate book, so every reader may serve it | 29.11 KiB | 0.3% | 1.7 | 4.5 | default (LZ4) | 634,321 | yes, | none |
| `rate_generation` | `Int64` | the fold cache generation of that process (moved by every reprice) | 11.07 KiB | 0.1% | 0.6 | 11.9 | default (LZ4) | 634,321 | yes `rate_book_version`) | none |
| `rated` | `UInt8` | "The ledger has a stable-valued leg, whose native amounts the fold derived from a rate: another rate book changes those native amounts too. Never set by a hot write" (`CardFigures`, | 8.96 KiB | 0.1% | 0.5 | 1.8 | default (LZ4) | 634,321 | yes | none |
| `slot` | `UInt8` | 0 or 1: the position slot the head names; a whole card writes the OTHER slot: `1 - stored.slot`) | 9.79 KiB | 0.1% | 0.6 | 1.7 | default (LZ4) | 634,321 | yes (read rule 1 and 2) | pos_state.slot, wallet_bucket.slot, pos_ckpt.slot |
| `base` | `UInt64` | `write_id` of the whole card that started the position set | 67.53 KiB | 0.7% | 3.8 | 2.0 | default (LZ4) | 634,321 | yes | pos_state.base, wallet_bucket.base, pos_ckpt.base |
| `base_ver_hi` | `UInt128` | high half of that whole card's version | 143.96 KiB | 1.4% | 8.2 | 1.8 | default (LZ4) | 634,321 | yes (read rule 2: a row of another base at or above `base_ver` blocks the read, | `ver_hi` of the base write |
| `base_ver_lo` | `UInt128` | low half | 134.07 KiB | 1.3% | 7.6 | 2.0 | default (LZ4) | 634,321 | yes | `ver_lo` of the base write |
| `write_id` | `UInt64` | process-unique id of this write: boot nanos rotated and xored with the pid, plus a counter; keeps the dedup token of two distinct writes apart | 67.64 KiB | 0.7% | 3.8 | 2.0 | default (LZ4) | 634,321 | carried (`stored_of` does not read it) | pos_state.write_id of the same write |
| `ver_hi` | `UInt128` | high half of the version (bit layout in the DDL comment above and: fold_version 16, height 40, tx_index 32, ledger_txs 40 | 143.07 KiB | 1.4% | 8.1 | 1.8 | default (LZ4) | 634,321 | yes (version; guard `Ver`) | fold_version, height, tx_index, ledger_txs |
| `ver_lo` | `UInt128` | low half: writer 1, ledger_max_recorded_at_ms 43, ledger_rows 40, bump 44 | 121.64 KiB | 1.2% | 6.9 | 2.2 | default (LZ4) | 634,321 | yes | writer, ledger_max_recorded_at_ms, ledger_rows |
| `ver` | `UInt256` | server-computed engine version column; the client never sends it | 262.16 KiB | 2.5% | 14.9 | 2.0 | default (LZ4) | 0 | yes (engine) | ver_hi, ver_lo |
| `recorded_at` | `DateTime64(3, 'UTC')` | the card's `updated_at` in ms, sent by the row instead of the DEFAULT: the writer's clock when a whole card's fold STARTED (`FullCard.folded_at_ms`), the write's clock for an advance or a stale head, | 83.44 KiB | 0.8% | 4.7 | 1.6 | default (LZ4) | 634,321 | yes (`recorded_ms` in `misses_pending`, | none |
| `has_buckets` | `UInt8` | the head's lineage has `wallet_bucket` rows; 0 for a seed card or a head written before the file) | 2.58 KiB | 0.0% | 0.1 | 6.4 | default (LZ4) | 634,321 | yes | none |
| `aggregates_known` | `UInt8` | 1 when `aggregates` holds the card's `CardAggregates`; 0 = unknown | 3.61 KiB | 0.0% | 0.2 | 4.6 | default (LZ4) | 634,321 | yes (marker) | none |
| `aggregates` | `String` | JSON of `CardAggregates` (section 4.5), `''` when unknown | 6.32 MiB | 63.0% | 367.6 | 4.8 | default (LZ4) | 634,321 | yes, | totals partly repeated in pos_state rows and wallet_bucket |
| `ckpt_known` | `UInt8` | 1 = the head is a checkpoint lineage | 1.58 KiB | 0.0% | 0.1 | 4.4 | default (LZ4) | 634,321 | yes (marker) | none |
| `ckpt` | `String` | JSON of `WalletCkpt` (section 4.6); a delta advance splices the touched asset rows under the key `store_delta`, | 395.84 KiB | 3.8% | 22.5 | 4.8 | default (LZ4) | 634,321 | yes wallet_ckpt_of, `service/events/ckpt.rs`) | `applied_through`, `last_tx_ms`, chain, wallet repeat head columns |

### `wallet_tracker.pos_ckpt`

One row = the checkpoint of one (wallet, method, slot, asset) of a checkpoint lineage: the full position after its last tx.

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | none |
| ORDER BY and PRIMARY KEY | `chain, wallet, method, slot, asset` |
| Index granularity | 256 |
| Merge cap on the table | none (server default 150 GiB) |
| TTL | none |
| Rows | 384,656 |
| Size on disk | 148.63 MiB (uncompressed 1.63 GiB, ratio 11.2) |
| Active parts / partitions | 11 / 1 |
| Average part size / largest part | 14.2 MB / 0.05 GB |
| Parts under 1,000 rows | 4 |
| Writes per day | 161 inserts, 75,332 rows, 467.9 rows per insert, 9.4 ms average |
| Reads per day | 178 queries, 0.4 GB, by 1 statements: ckpt_assets |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `chain` | `LowCardinality(String)` | `solana` | 14.64 KiB | 0.0% | 0.0 | 19.6 | default (LZ4) | 178 | yes | all |
| `wallet` | `String` | base58 wallet | 64.82 KiB | 0.1% | 0.2 | 186.3 | default (LZ4) | 178 | yes | all |
| `method` | `LowCardinality(String)` | `wac`/`fifo` | 14.63 KiB | 0.0% | 0.0 | 19.6 | default (LZ4) | 178 | yes | wallet_card.method |
| `slot` | `UInt8` | slot of the lineage | 1.59 KiB | 0.0% | 0.0 | 169.2 | default (LZ4) | 178 | yes | wallet_card.slot |
| `asset` | `String` | mint base58 | 11.26 MiB | 10.7% | 30.7 | 1.0 | default (LZ4) | 178 | yes | ckpt JSON `position.asset` |
| `base` | `UInt64` | `write_id` of the whole card of the lineage | 10.58 KiB | 0.0% | 0.0 | 202.9 | default (LZ4) | 178 | yes (own-lineage test, | wallet_card.base |
| `write_id` | `UInt64` | id of the write | 10.62 KiB | 0.0% | 0.0 | 202.2 | default (LZ4) | 0 | never read | wallet_card.write_id |
| `ckpt_version` | `UInt16` | `ASSET_CKPT_VERSION` (1, | 2.46 KiB | 0.0% | 0.0 | 218.2 | default (LZ4) | 178 | yes (`row_version != ASSET_CKPT_VERSION` refuses, | `version` inside the ckpt JSON (`AssetCkpt.version`) |
| `ckpt` | `String` | JSON of `AssetCkpt` (6.4) | 93.67 MiB | 89.1% | 255.4 | 12.4 | ZSTD(3) | 178 | yes | none |
| `ver_hi` | `UInt128` | version of the head the row was written at | 21.69 KiB | 0.0% | 0.1 | 198.0 | default (LZ4) | 178 | yes | wallet_card.ver_hi |
| `ver_lo` | `UInt128` | low half | 21.66 KiB | 0.0% | 0.1 | 198.2 | default (LZ4) | 178 | yes | wallet_card.ver_lo |
| `ver` | `UInt256` | server computed engine version | 45.16 KiB | 0.0% | 0.1 | 190.1 | default (LZ4) | 178 | yes | ver_hi, ver_lo |
| `recorded_at` | `DateTime64(3, 'UTC')` | server insert time | 14.17 KiB | 0.0% | 0.0 | 151.5 | default (LZ4) | 0 | never read | none |

### `wallet_tracker.wallet_card_pending`

One row = the newest pending floor of one card (the revision a confirmed tx would make the card reach, while the checkpoint catch-up that carries it waits or runs). Key (chain, wallet, method).

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | none |
| ORDER BY and PRIMARY KEY | `chain, wallet, method` |
| Index granularity | 8192 |
| Merge cap on the table | none (server default 150 GiB) |
| TTL | none |
| Rows | 80 |
| Size on disk | 17.10 KiB (uncompressed 14.38 KiB, ratio 0.8) |
| Active parts / partitions | 4 / 1 |
| Average part size / largest part | 0 MB / 0 GB |
| Parts under 1,000 rows | 4 |
| Writes per day | none in the 6 days |
| Reads per day | none in the 6 days |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `chain` | `LowCardinality(String)` | `solana` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | yes | all |
| `wallet` | `String` | base58 wallet | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | yes | all |
| `method` | `LowCardinality(String)` | `wac`/`fifo` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | yes | wallet_card.method |
| `floor_height` | `UInt64` | slot of the pending tx (`CardKey.height`) | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | yes (`misses_pending` guard) | `ver` bits 64..103 |
| `floor_tx_index` | `UInt32` | tx index of the pending tx | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | yes | `ver` bits 32..63 |
| `floor_signature` | `String` | signature of the pending tx (not in `ver`) | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | yes | none |
| `floor_txs` | `UInt64` | transaction count the card must reach | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | yes | `ver` low 32 bits (clamped) |
| `write_id` | `UInt64` | id of the write | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | carried | none |
| `ver` | `UInt128` | `generation (24 bits) << 104 \\| height (40) << 64 \\| tx_index (32) << 32 \\| txs (32)`; a new generation outranks any floor of an ended one | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | yes (engine version and generation) | floor_height, floor_tx_index, floor_txs |
| `recorded_at` | `DateTime64(3, 'UTC')` | ms: the writer's clock when the floor was stored (`PendingFloor.set_ms`) | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | yes (compared with a fold's start clock, `misses_pending`) | wallet_card.recorded_at is a different clock |

### `wallet_tracker.wallet_card_coverage`

One row = the last coverage verdict of one wallet (all methods): key (chain, wallet).

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | none |
| ORDER BY and PRIMARY KEY | `chain, wallet` |
| Index granularity | 8192 |
| Merge cap on the table | none (server default 150 GiB) |
| TTL | none |
| Rows | 0 |
| Size on disk | 0 B (uncompressed 0 B, ratio 0.0) |
| Active parts / partitions | 0 / 0 |
| Average part size / largest part | 0 MB / 0 GB |
| Parts under 1,000 rows | 0 |
| Writes per day | none in the 6 days |
| Reads per day | 1,116 queries, 0.0 GB, by 1 statements: card_coverage |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `chain` | `LowCardinality(String)` | `solana` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 1,116 | yes | all |
| `wallet` | `String` | base58 wallet | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 1,116 | yes | all |
| `coverage` | `String` | JSON of `StoredCoverage`: `serves` bool, `read_at_ms`, `until_ms`, `known_at_ms` (Option), `known_bound_ms` (Option), `known_floor` (Option LedgerVersion: rows, max_recorded_at_ms, legs) | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 1,116 | yes; an empty text is skipped) | none |
| `write_id` | `UInt64` | id of the write | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 1,116 | carried | none |
| `ver` | `UInt64` | `read_at_ms` of the verdict (clamped at 0): "An older verdict never replaces a newer one, whatever order the inserts land in" | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 1,116 | yes (engine) | `coverage.read_at_ms` |
| `recorded_at` | `DateTime64(3, 'UTC')` | server insert time | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | never read | none |

### `wallet_tracker.slot_log`

One row = the first observation of a (slot, status) with status confirmed, finalized or dead, across lanes. Key (chain, height, status).

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMMDD(observed_at)` |
| ORDER BY and PRIMARY KEY | `chain, height, status` |
| Index granularity | 8192 |
| Merge cap on the table | none (server default 150 GiB) |
| TTL | `toDateTime(observed_at) + toIntervalDay(30)` |
| Rows | 24,237,168 |
| Size on disk | 243.84 MiB (uncompressed 647.38 MiB, ratio 2.7) |
| Active parts / partitions | 70 / 31 |
| Average part size / largest part | 3.7 MB / 0.01 GB |
| Parts under 1,000 rows | 25 |
| Writes per day | 17,001 inserts, 802,938 rows, 47.2 rows per insert, 3 ms average |
| Reads per day | none in the 6 days |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `chain` | `LowCardinality(String)` | `solana` | 123.88 KiB | 0.1% | 0.0 | 189.5 | default (LZ4) | 0 | yes (WHERE) | all |
| `height` | `UInt64` | the slot | 79.88 MiB | 33.2% | 3.5 | 2.3 | default (LZ4) | 0 | yes (WHERE, ORDER BY) | wallet_tx.height of txs in the slot |
| `parent` | `UInt64` | parent slot; 0 unless `parent_known = 1` (A7) | 50.78 MiB | 21.1% | 2.2 | 3.6 | default (LZ4) | 0 | output-only | none |
| `parent_known` | `UInt8` | marker, 1 when the status update carried a parent | 106.43 KiB | 0.0% | 0.0 | 219.8 | default (LZ4) | 0 | output-only | none |
| `dead_error` | `String` | error text of a dead slot, `''` otherwise (`update.dead_error`) | 6.86 KiB | 0.0% | 0.0 | 6.0 | default (LZ4) | 0 | output-only | none |
| `status` | `Enum8('confirmed' = 1, 'finalized' = 2, 'dead' = 6)` | slot commitment (`slot_status_code`,; processed and other are refused) | 106.45 KiB | 0.0% | 0.0 | 219.8 | default (LZ4) | 0 | yes (key, ORDER BY) | none |
| `lane` | `LowCardinality(String)` | the lane that first observed it: `w1` or `w2` (`Lane::as_str`) | 10.39 MiB | 4.3% | 0.4 | 2.2 | default (LZ4) | 0 | output-only | none (armed_log.lane is Enum8, gap_log.lane is a string with a third value `walk`) |
| `observed_at` | `DateTime64(3, 'UTC')` | ms, the pipeline's event clock (`event_ms()`,: wall clock live, replay clock in replay) | 98.96 MiB | 41.2% | 4.3 | 1.8 | default (LZ4) | 0 | yes (TTL and partition key) | none |

### `wallet_tracker.gap_log`

One row = one detected hole (lane, address, height range, reason). No TTL, no partition. Key (chain, address, from_height).

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | none |
| ORDER BY and PRIMARY KEY | `chain, address, from_height` |
| Index granularity | 8192 |
| Merge cap on the table | none (server default 150 GiB) |
| TTL | none |
| Rows | 164 |
| Size on disk | 6.89 KiB (uncompressed 11.53 KiB, ratio 1.7) |
| Active parts / partitions | 3 / 1 |
| Average part size / largest part | 0 MB / 0 GB |
| Parts under 1,000 rows | 3 |
| Writes per day | 150 inserts, 151 rows, 1 rows per insert, 32.1 ms average |
| Reads per day | 2,514 queries, 0.0 GB, by 2 statements: coverage_gaps, gap_log_after |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `chain` | `LowCardinality(String)` | `solana` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 2,515 | yes | all |
| `lane` | `LowCardinality(String)` | `w1`, `w2` (stream lanes) or `walk` (the walker), `GapLane` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 2,515 | yes (armed-lane test in `coverage_gaps`, GROUP BY) | armed_log.lane (Enum8 1,2), slot_log.lane |
| `address` | `String` | wallet address of the hole, `''` = the whole lane | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 2,515 | yes (key, `address IN ('', ..)`) | wallet columns elsewhere |
| `from_height` | `UInt64` | first slot of the hole | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 2,515 | yes (key, ORDER BY) | none |
| `to_height` | `UInt64` | last slot of the hole; must be `>= from_height` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 2,515 | yes (compared with the lane's arm height) | none |
| `reason` | `LowCardinality(String)` | one of 8: `replay_window_exceeded`, `pending_overflow`, `ch_buffer_overflow`, `budget_shed`, `arm_bridge`, `decode_hole`, `provider_error`, `finality_unresolved` (`GapReason`,; "the Postgres gap.reason CHECK vocabulary") | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 2,515 | yes (GROUP BY, output) | none |
| `writer_epoch` | `UInt32` | the epoch of the store that wrote it (writer or walker epoch) | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 2,515 | output-only | wallet_tx.writer_epoch of the same process |
| `detected_at` | `DateTime64(3, 'UTC')` | server insert time | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 2,515 | yes (reconciler cursor) | none |

### `wallet_tracker.armed_log`

One row = one filter change of one wallet on one lane (arm, disarm, shed). Key (chain, wallet, at_height, at).

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | none |
| ORDER BY and PRIMARY KEY | `chain, wallet, at_height, at` |
| Index granularity | 8192 |
| Merge cap on the table | none (server default 150 GiB) |
| TTL | none |
| Rows | 11,011 |
| Size on disk | 566.26 KiB (uncompressed 741.48 KiB, ratio 1.3) |
| Active parts / partitions | 2 / 1 |
| Average part size / largest part | 0.3 MB / 0 GB |
| Parts under 1,000 rows | 1 |
| Writes per day | 34 inserts, 38 rows, 1.1 rows per insert, 3.3 ms average |
| Reads per day | 6,651 queries, 5.5 GB, by 2 statements: armed_over, armed_set |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `chain` | `LowCardinality(String)` | `solana` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 6,652 | yes | all |
| `wallet` | `String` | base58 wallet | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 6,652 | yes | all |
| `lane` | `Enum8('w1' = 1, 'w2' = 2)` | stream lane (`Lane`, | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 6,652 | yes | gap_log.lane (string) |
| `action` | `Enum8('arm' = 1, 'disarm' = 2, 'shed' = 3)` | `ArmAction`; `shed` = the stream budget guard shed the wallet (W1 only, | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 6,652 | yes | none |
| `at_height` | `UInt64` | the lane's last seen slot at the change, else its cursor doc) | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 6,652 | yes (key, argMax order) | none |
| `reason` | `LowCardinality(String)` | `membership`, `control`, `boot`, `budget`, `admin` (`ArmReason`,; the code emits `control`, `budget`, `membership` in `on_applied` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 6,078 | output-only (parsed into the record; `ArmReason::parse`, | none |
| `writer_epoch` | `UInt32` | epoch of the writing process | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 6,652 | yes | wallet_tx.writer_epoch |
| `at` | `DateTime64(3, 'UTC')` | ms, sent by the row (`at_ms`) although the column has a DEFAULT | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 6,652 | yes (argMax tie-break, key) | none |

### `wallet_tracker.watermarks`

One row = one named counter, latest `rev` wins. Key (chain, name).

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | none |
| ORDER BY and PRIMARY KEY | `chain, name` |
| Index granularity | 8192 |
| Merge cap on the table | none (server default 150 GiB) |
| TTL | none |
| Rows | 161 |
| Size on disk | 7.04 KiB (uncompressed 8.27 KiB, ratio 1.2) |
| Active parts / partitions | 5 / 1 |
| Average part size / largest part | 0 MB / 0 GB |
| Parts under 1,000 rows | 5 |
| Writes per day | 177,131 inserts, 177,131 rows, 1 rows per insert, 1.5 ms average |
| Reads per day | 673 queries, 0.0 GB, by 1 statements: read_watermarks |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `chain` | `LowCardinality(String)` | `solana` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 673 | yes | all |
| `name` | `LowCardinality(String)` | the counter name (13.2) | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 673 | yes (key) | none |
| `value` | `UInt64` | the counter: a slot, a unix ms, credits, a seq or an hour index depending on `name` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 673 | yes | cursor also in wallet_card? no |
| `epoch` | `UInt32` | writer epoch at the write | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 673 | carried (the map drops it, | wallet_tx.writer_epoch |
| `rev` | `UInt64` | version: the `ver` clock's `seq48` (`next_rev`,, so the latest write wins | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 673 | yes (engine) | none |
| `updated_at` | `DateTime64(3, 'UTC')` | server insert time | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | never read | none |

### `wallet_tracker.writer_epochs`

One row = one epoch claim of a role. Key (chain, role, epoch, nonce).

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | none |
| ORDER BY and PRIMARY KEY | `chain, role, epoch, nonce` |
| Index granularity | 8192 |
| Merge cap on the table | none (server default 150 GiB) |
| TTL | none |
| Rows | 441 |
| Size on disk | 14.45 KiB (uncompressed 23.14 KiB, ratio 1.6) |
| Active parts / partitions | 4 / 1 |
| Average part size / largest part | 0 MB / 0 GB |
| Parts under 1,000 rows | 4 |
| Writes per day | 9 inserts, 9 rows, 1 rows per insert, 20.6 ms average |
| Reads per day | 8,646 queries, 0.2 GB, by 2 statements: epoch_check, epoch_claim |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `chain` | `LowCardinality(String)` | `solana` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 8,646 | yes | all |
| `role` | `LowCardinality(String)` | `writer` or `walker` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 8,646 | yes | none |
| `epoch` | `UInt32` | claim number: previous max + 1 | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 8,646 | yes | stamped into wallet_tx/gap_log/armed_log/watermarks `writer_epoch` and into copy seq |
| `nonce` | `UInt64` | random tie-break; the highest (epoch, nonce) wins | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 8,637 | yes | none |
| `holder` | `String` | the claiming pod name | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 8,637 | output-only (logged on supersede) | none |
| `started_at` | `DateTime64(3, 'UTC')` | server insert time | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | never read | none |

### `wallet_tracker.quarantine`

One row = one refused input (wallet, tx, reason). Key (chain, wallet, height, signature, reason). Not unique: retries and repeated refusals append.

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMM(recorded_at)` |
| ORDER BY and PRIMARY KEY | `chain, wallet, height, signature, reason` |
| Index granularity | 8192 |
| Merge cap on the table | none (server default 150 GiB) |
| TTL | none |
| Rows | 156 |
| Size on disk | 179.41 KiB (uncompressed 1.10 MiB, ratio 6.3) |
| Active parts / partitions | 2 / 2 |
| Average part size / largest part | 0.1 MB / 0 GB |
| Parts under 1,000 rows | 2 |
| Writes per day | 2 inserts, 4 rows, 1.9 rows per insert, 2.2 ms average |
| Reads per day | none in the 6 days |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `chain` | `LowCardinality(String)` | `solana` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | yes | all |
| `wallet` | `String` | wallet of the refused pair | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | output-only | all |
| `height` | `UInt64` | slot of the refused tx | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | output-only | raw_tx.height |
| `signature` | `String` | signature | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | output-only | raw_tx.signature |
| `reason` | `LowCardinality(String)` | one of 7: `decode`, `identity`, `decimals_conflict`, `sig_height_conflict`, `leg_value`, `amount_overflow`, `confirmed_orphan` (`QuarantineReason`,; `confirmed_orphan` is evidence only, ledger unchanged) | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | output-only | none |
| `detail` | `String` | canonical JSON `{stage, code, detail, wallet, cfg_rev, source, svm_tx, rpc_item}` that the simulator replays (`quarantine_detail`,,; I7 rows carry `first_height`, `second_height`; `svm_tx` is the full `SvmTx`, so a refusal also stores a copy of the body | 0 B | 0.0% | 0.0 | 0.0 | ZSTD(3) | 0 | output-only | raw_tx.body (same SvmTx) |
| `parser_version` | `UInt16` | `PARSER_VERSION` at refusal | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | output-only | wallet_tx.parser_version |
| `source` | `LowCardinality(String)` | `Source::as_str` (stream, backfill, heal, rederive) | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | output-only | wallet_tx.source (Enum8 there) |
| `recorded_at` | `DateTime64(3, 'UTC')` | server insert time; the partition key and the 30-day window | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | yes | none |

### `wallet_tracker.sol_usd_minute`

One row = one UTC minute bar of the SOL/USD price from the Pyth feed. Key (chain, minute).

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | `chain` |
| ORDER BY and PRIMARY KEY | `chain, minute` |
| Index granularity | 8192 |
| Merge cap on the table | none (server default 150 GiB) |
| TTL | none |
| Rows | 52,070 |
| Size on disk | 2.40 MiB (uncompressed 3.68 MiB, ratio 1.5) |
| Active parts / partitions | 3 / 1 |
| Average part size / largest part | 0.8 MB / 0 GB |
| Parts under 1,000 rows | 2 |
| Writes per day | 1,437 inserts, 1,439 rows, 1 rows per insert, 2.5 ms average |
| Reads per day | 41,774 queries, 4.8 GB, by 1 statements: sol_usd_minute_range |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `chain` | `LowCardinality(String)` | `solana` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 41,775 | yes | all |
| `minute` | `DateTime('UTC')` | start of the UTC minute in whole seconds; the row refuses a start that is not a whole minute; seconds precision | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 41,775 | yes | none |
| `expo` | `Int32` | the Pyth price exponent: price = value x 10^expo USD | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 41,774 | yes (`close_usd_e6`, `price_usd_e6`, | none |
| `open` | `Int64` | first accepted sample's price (integer in feed scale) | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 41,774 | carried (rates_ch.rs ignores it) | none |
| `high` | `Int64` | max accepted sample | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 41,774 | carried in the CH reader | none |
| `low` | `Int64` | min accepted sample | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 41,774 | carried in the CH reader | none |
| `close` | `Int64` | last accepted sample | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 41,774 | yes (`close_usd_e6`) | none |
| `samples` | `UInt32` | accepted samples in the minute (never 0) | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 41,774 | carried | `ver >> 48` (clamped at 65,535) |
| `last_conf` | `UInt64` | the last sample's confidence half-width, same scale as the price | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 41,774 | carried | none |
| `last_publish_time` | `DateTime('UTC')` | publish time (seconds) of the last sample | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 41,774 | carried | none |
| `source` | `LowCardinality(String)` | constant `pyth` (`SOL_USD_SOURCE`, | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | never read | none |
| `ver` | `UInt64` | `(min(samples, 65535) << 48) \\| seq48`: more samples win, then the later write | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 41,774 | yes (engine) | samples |
| `recorded_at` | `DateTime64(3, 'UTC')` | server insert time | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | never read | none |

### `wallet_tracker.copy_outbox`

One row = one copy frame that took a sequence number. Key (region, seq); not unique (a retried flush may land twice).

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | `toYYYYMMDD(emitted_at)` |
| ORDER BY and PRIMARY KEY | `region, seq` |
| Index granularity | 8192 |
| Merge cap on the table | none (server default 150 GiB) |
| TTL | `toDateTime(emitted_at) + toIntervalDay(14)` |
| Rows | 28,641 |
| Size on disk | 4.53 MiB (uncompressed 24.65 MiB, ratio 5.4) |
| Active parts / partitions | 11 / 4 |
| Average part size / largest part | 0.4 MB / 0 GB |
| Parts under 1,000 rows | 7 |
| Writes per day | 2,086 inserts, 4,235 rows, 2 rows per insert, 2.5 ms average |
| Reads per day | 3 queries, 0.0 GB, by 1 statements: copy_outbox_recent |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `region` | `LowCardinality(String)` | the producer region (`copyfills:{region}`) | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 3 | yes | none |
| `seq` | `UInt64` | `(epoch << 40) \\| counter`; the consumer's resume cursor | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 3 | yes | writer_epochs.epoch in its top bits |
| `kind` | `Enum8('fill' = 1, 'exit_hint' = 2, 'retraction' = 3, 'confirmed' = 4, 'gap' = 5)` | `FrameKind::code` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 3 | yes | `payload.type` |
| `chain` | `LowCardinality(String)` | `solana` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 3 | carried | all |
| `wallet` | `String` | the leader wallet of the frame | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 3 | yes | payload.wallet |
| `signature` | `String` | tx signature of the frame | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 3 | yes | payload.signature |
| `height` | `UInt64` | slot (`outgoing.height`) | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 3 | yes | payload.slot |
| `commitment` | `Enum8('processed' = 1, 'confirmed' = 2, 'finalized' = 3)` | commitment the frame was emitted at; the code maps only processed and confirmed (`Commitment` has two variants,, `commitment_code`: `finalized` is never written | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 3 | yes | payload.commitment |
| `xadd` | `Enum8('ok' = 1, 'failed' = 2, 'skipped_guard' = 3)` | how the Redis XADD went (`XaddOutcome`, | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 3 | output-only | none |
| `payload` | `String` | the JSON of the frame as XADDed: `CopyBusEvent`, a tagged enum (`"type"`: `wallet_fill`, `leader_exit_hint`, `wallet_fill_retraction`, `wallet_fill_confirmed`, `copy_feed_gap`,. `WalletFillWire` v1 fields: wallet, signature, leg_index, slot, block_time, block_time_is_onchain, ...; v2 fields optional. Returned verbatim as a `RawValue` to the pull consumer | 0 B | 0.0% | 0.0 | 0.0 | ZSTD(3) | 3 | yes | wallet_tx/legs values restated (price, amounts) |
| `emitted_at` | `DateTime64(3, 'UTC')` | ms the frame was emitted | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 3 | yes (partition and TTL key) | payload.emitted_at_ms |

### `wallet_tracker.schema_log`

| Property | Value |
|---|---|
| Engine | MergeTree |
| PARTITION BY | none |
| ORDER BY and PRIMARY KEY | `file` |
| Index granularity | 8192 |
| Merge cap on the table | none (server default 150 GiB) |
| TTL | none |
| Rows | 12 |
| Size on disk | 1.61 KiB (uncompressed 1.22 KiB, ratio 0.8) |
| Active parts / partitions | 1 / 1 |
| Average part size / largest part | 0 MB / 0 GB |
| Parts under 1,000 rows | 1 |
| Writes per day | none in the 6 days |
| Reads per day | 19 queries, 0.0 GB, by 1 statements: schema_log_read |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `file` | `String` | schema file name, e.g. `0001_init.sql` | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 19 | yes | none |
| `sha256` | `FixedString(64)` | lowercase hex SHA-256 of the file text (`file_sha256`,, exactly 64 ASCII characters (`FixedString64::from_ascii`,; a `String` would shift the RowBinary row) | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 19 | yes (a changed hash refuses boot) | none |
| `app_version` | `String` | `CARGO_PKG_VERSION` of the applying build | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | never read | none |
| `applied_at` | `DateTime64(3, 'UTC')` | server insert time | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 | never read | none |

### `wallet_tracker.legacy_fills`

| Property | Value |
|---|---|
| Engine | ReplacingMergeTree |
| PARTITION BY | none |
| ORDER BY and PRIMARY KEY | `wallet, slot, signature, leg_index` |
| Index granularity | 8192 |
| Merge cap on the table | none (server default 150 GiB) |
| TTL | none |
| Rows | 0 |
| Size on disk | 0 B (uncompressed 0 B, ratio 0.0) |
| Active parts / partitions | 0 / 0 |
| Average part size / largest part | 0 MB / 0 GB |
| Parts under 1,000 rows | 0 |
| Writes per day | none in the 6 days |
| Reads per day | 4 queries, 0.0 GB, by 1 statements: legacy_fills_wallets |
| Skip indexes, projections, materialized views, sampling key | none |

| Column | Type | Meaning (from the code) | Stored size | Share | Bytes per row | Ratio | Codec | Selected by queries per day | Needed? | Also stored in |
|---|---|---|---:|---:|---:|---:|---|---:|---|---|
| `wallet` | `String` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 4 |  |  |
| `slot` | `UInt64` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `signature` | `String` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `leg_index` | `UInt16` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `ver` | `UInt32` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `source` | `LowCardinality(String)` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `block_time` | `DateTime64(3, 'UTC')` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `block_time_src` | `LowCardinality(String)` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `side` | `LowCardinality(String)` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `venue` | `LowCardinality(String)` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `mint` | `String` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `token_raw` | `UInt128` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `token_decimals` | `UInt8` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `token_decimals_src` | `LowCardinality(String)` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `token_post_observed_raw` | `UInt128` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `token_accounts_observed` | `UInt16` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `token_accounts_closed` | `UInt16` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `activity` | `LowCardinality(String)` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `value_kind` | `LowCardinality(String)` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `value_leg_src` | `LowCardinality(String)` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `value_lamports` | `UInt128` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `quote_mint` | `String` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `quote_raw` | `UInt128` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `quote_decimals` | `UInt8` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `tx_fee_lamports` | `UInt128` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `is_fee_payer` | `UInt8` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `writer_epoch` | `UInt64` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `recorded_at` | `DateTime64(3, 'UTC')` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |
| `migrated_at` | `DateTime64(3, 'UTC')` | same meaning as the column of that name in the older `wt.fills` table; this table has 0 rows | 0 B | 0.0% | 0.0 | 0.0 | default (LZ4) | 0 |  |  |

---

## 7. Not determined

| Gap | Note |
|---|---|
| Why each index granularity was chosen | Not stated in the DDL files or their comments |
| Cardinality of every column over the whole table | Measured on one part of `wallet_tx` and one of `legs` only. A full-table attempt was stopped after it proved too heavy (see `evidence/README.md`) |
| The sub-fields of the position, aggregates and bucket JSON | The structures are named in the code trace; their fields were not enumerated |
| Who receives the amounts in `tip` and the `pf_*` fee columns | Not traced |
| Whether `st-indexer` and the older `st-wallet-tracking` crate still read `wt.*` | Not traced |
| The share of transactions archived for more than one wallet | Needs a scan of the signature column |
