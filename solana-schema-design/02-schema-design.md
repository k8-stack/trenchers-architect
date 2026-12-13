# Solana new indexer (ix): schema v1 for the new ClickHouse

Step 2 of the new-ClickHouse program. The schema for the new production server, why each table is the way it is, what is still open, and what the benchmark must prove.

| Field | Value |
|---|---|
| Written | 2026-12-12 |
| Status | DDL executed on ClickHouse 26.8.63.7 (VM `sol-ch-1`) on 2026-12-12 and benchmarked with 2.575 billion synthetic trades: `03-benchmark-synthetic.md`. Not yet run on real data |
| Files | `ddl/solana_v1.sql` (18 tables, 1 view), `queries/reads_v1.sql` (the reads rewritten), `01-read-inventory.md` (the measurements this is built on) |
| Rules followed | `architect/DATA_ENGINEERING_RULES.md`, `robinhood-schema-design/CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md` |
| Starting point | The plan of 13 Dec ("ix ClickHouse schema with full history") and the indexer's current tables (`TrenchersAI/Indexer` at `69b479e`) |
| Target | A new VM, its own ClickHouse, newest LTS (26.8 today). Databases `solana` and `solana_raw` |

## 1. The design in one page

- **One raw event table, coin first.** `trades` is sorted `(mint, slot, tx_index, event_index)` in month partitions. Every measured read names the coin.
- **Events are plain `MergeTree`.** A retried batch is stopped by its insert token, which the sink already does correctly. Readers need no `FINAL` and no `LIMIT 1 BY` on 32 billion rows.
- **One state row per coin** (`coin_state`) holds what 250,000 calls a day now recompute from minute bars: last price, first and last trade, lifetime counts, ATH, graduation, flags, cohort counts.
- **The card is three small rows by owner**: `launches` (chain facts at creation), `token_meta` (fetched from outside), `coin_state` (running state).
- **Bars at 1 minute, 1 hour, 1 day**, one shape and one writer. Sub-minute bars are computed from the coin's own trades.
- **Holder totals are additive sums** keyed coin first (`positions`), with a wallet-order copy that must earn its place in the benchmark.
- **Cohorts are member rows**, not address arrays rewritten on every change.
- **Nothing moves to cold by age.** A month moves only after it is closed and merged to one part.
- **Keys are bytes.** Public keys `FixedString(32)`, signatures `FixedString(64)`; base58 only at the API.

## 2. Tables

| Table | Engine | Sort key | Partition | Granule | Disk | Serves |
|---|---|---|---|---:|---|---|
| `trades` | MergeTree | `(mint, slot, tx_index, event_index)` | month | 2,048 | local, cold after month close | Tape, marks, sub-minute chart, every rebuild |
| `transfers` | MergeTree | `(mint, slot, tx_index, event_index)` | month | 2,048 | local, cold after month close | Rebuild and audit; no user read today |
| `launches` | MergeTree | `(mint, slot)`, projections by creator and by symbol | none | 256 | local | Card identity, dev panel, search |
| `migrations` | MergeTree | `(mint, slot, tx_index)` | none | 256 | local | Graduation mark |
| `liquidity_events` | MergeTree | `(mint, slot, tx_index, event_index)` | none | 1,024 | local | Liquidity tab |
| `coin_state` | Replacing(`version`) | `mint` | none | 256 | local | Card, flags, last price, ATH, lifetime counts |
| `token_meta` | Replacing(`version`) | `mint` | none | 256 | local | Image, socials, dex paid |
| `pools` | Replacing(`version`) | `(mint, pool)` | none | 256 | local | Pool list of a coin |
| `cohort_members` | Replacing(`version`) | `(mint, cohort, wallet)` | none | 1,024 | local | Sniper, bundler, insider, dev lists |
| `candles_1m` | Replacing(`version`) | `(mint, ts)` | month | 1,024 | local | Charts, 24 h windows |
| `candles_1h` | Replacing(`version`) | `(mint, ts)` | year | 1,024 | local | 1h and 4h charts |
| `candles_1d` | Replacing(`version`) | `(mint, ts)` | none | 1,024 | local | 1D charts, daily stats |
| `pool_candles_1m` | Replacing(`version`) | `(mint, pool, ts)` | month | 1,024 | local, cold after 90 days | Per-pool chart, pool volume |
| `quote_rates_1m` | Replacing(`version`) | `(quote_mint, ts)` | year | 1,024 | local | SOL and USD value of a quote at a minute |
| `positions` | Aggregating (sums) | `(mint, trader)` | none | 1,024 | local | Holder totals, top traders |
| `positions_by_trader` | Aggregating (sums) | `(trader, mint)` | none | 1,024 | local | Wallet page. Conditional (gate B6) |
| `ingest_log` | MergeTree | `(first_slot, table_name)` | none | default | local | Checkpoint, per-day and per-table ledger |
| `solana_raw.txs` | MergeTree | `(slot, tx_index)` | 10 epochs | 8,192 | cold | Re-decode source. Owner decision D-RAW |

## 3. What changed from the 13 Dec plan, and why

| # | Plan | This schema | Reason |
|---:|---|---|---|
| 1 | `trades` is `ReplacingMergeTree(version)` | `MergeTree`, no `version` | Events never change. The sink's retry is already exact: a batch sent again is cut the same way under the same token (tested with a changed batch size). Replacing would make every read of a cold coin dedupe at read time, because parts on cold never merge |
| 2 | Move to cold 14 days after the row's time | No TTL move. The month-close job merges, then moves | The cold volume never merges. A 14-day rule sends the open month to cold in pieces, so a coin's read opens several parts a month for ever |
| 3 | Keys as base58 text | `FixedString(32)` and `FixedString(64)` | Rule 2.4. The primary index holds the coin key for every granule: 32 bytes against 44. The size effect on the signature must be measured (gate B2) |
| 4 | No index on `trader` | Bloom filter on `trader`, min-max on `block_time` | "This wallet in this coin" reads the coin's whole range without it. Robinhood: 20.0 million rows against 362,496 for a light wallet, at 1.6% of the table |
| 5 | `tokens`: identity, socials and flags in one replacing row | `launches`, `token_meta`, `coin_state` | Three owners. One replacing row with three writers needs a read before every write, and is how the old card came to disagree with `creates` on 3.4 to 8.6% of sampled coins |
| 6 | `coin_daily` as an aggregating table (max, sum) | `candles_1d`, a replacing row per coin and day | A stored maximum cannot come down after a bad bar or a decoder fix. A row the fold rewrites can |
| 7 | `positions` keyed `(trader, mint)`, "cold after 90 days of no trading" | Owner keyed `(mint, trader)`, local. A wallet-order copy only if measured | ClickHouse moves parts, not wallets: a part sorted by wallet always holds an active one. Coin first also serves holder totals by `(mint, trader list)` (82,932 calls a day today) and lets one coin be rebuilt by a key-prefix delete |
| 8 | `cohorts` as now (address arrays) | `cohort_members` rows plus counts in `coin_state` | The arrays are rewritten whole: 17.48 GiB written a day for 231,898 rows, more than `trades` |
| 9 | `candles_1s` kept, 30 days | Not in v1. Sub-minute bars from `trades` | 19.7 million rows a day across the two 1-second tables for 4,877 reads; `pool_candles_1s` had none. Needs your OK: you asked for 1-second candles on 1 Dec (gate B4 proves the replacement first) |
| 10 | `transfers` key ends `(…, signature, event_index)` | `(mint, slot, tx_index, event_index)` | A random value in the key breaks chain order inside a slot |
| 11 | `tx_fee_lamports UInt32` | `UInt64` | A priority fee above 4.29 SOL does not fit 32 bits. `T64` makes the disk size the same |
| 12 | Reserves "0 on AMM rows"; `signer` empty when equal | `reserves_known`; `signer` zero bytes documented as "the trader" | Rule 5: unknown is never zero |
| 13 | USD only in `positions` | `quote_usd` fixed on each trade at write, with `quote_usd_known` | Dollar volume and positions become sums of values that never change, and a rebuild from `trades` gives the same answer |
| 14 | `pools` with a projection by pool | No projection | No measured read filters by pool alone. Add it when one exists |
| 15 | Decoded files kept 1 to 2 weeks | `solana_raw.txs` | Rule 6. Without it a decoder fix means the 20-hour extract again. Owner decision D-RAW |
| 16 | Checkpoint in `meta` (one replaced row) | `ingest_log`, append-only | Also the per-day ledger, so no check scans coin-sorted trades by day |

Kept from the plan as it was: the coin-first key, month partitions, `UInt64` amounts, `Enum8` side, the new `signer`, `route`, `platform`, fee and tip columns, no trader-sorted copy of trades, no holder history, no separate signature table.

## 4. Decisions that are yours

| ID | Decision | My recommendation |
|---|---|---|
| D-RAW | Keep every venue transaction whole in `solana_raw.txs` (about 3.5 TiB on cold for 2024 to 2026 by my rough estimate from the wallet tracker's 0.55 KB a transaction; not measured) | Yes. The plan already needs a second full extract for transfers; the archive makes every later re-decode local |
| D-1S | Drop both 1-second candle tables | Yes, after gate B4 passes. Otherwise keep `candles_1s` only, 30 days |
| D-PRICE | The plan lists `price_after` only; the table today has `price` (executed). v1 carries both, about 3.5 bytes a row each | Keep both until a reader says which it needs |
| D-WALLET | Build `positions_by_trader` (doubles `positions`, about 300 to 350 GiB more) | Decide from gate B6 |
| D-VER | ClickHouse version of the new server | Newest LTS (26.8). Every test then runs on the version that will serve |
| D-COLD | Whether the new server has a cold tier at all | Yes, same `hot_cold` shape, for `trades`, `transfers`, `pool_candles_1m`, `solana_raw.txs` |

## 5. What the indexer has to change

This schema is not a drop-in for today's tables. The work it creates in `TrenchersAI/Indexer`:

| Change | Where |
|---|---|
| Rows carry raw bytes for keys; readers decode and encode at the edge | `ix-sink` row structs, every `ix-serve` statement |
| The fold writes `coin_state` when a coin's minute closes or a flag changes | daemon, `ix-seed` |
| The fold writes `candles_1h` and `candles_1d` beside `candles_1m` | daemon |
| The fold writes `positions` deltas per batch | daemon, `ix-seed` |
| Cohort changes are written as member rows | daemon |
| The metadata worker is the only writer of `token_meta` | `ix-img` or its successor |
| `ingest_log` rows after each batch; boot reads `max(last_slot)` | `ix-sink` |
| Readers drop `FINAL` on trades; the signature comes with the row | `ix-serve` trades, marks |
| A `DECODER_VERSION` constant stamped on event rows | decoders |

## 6. The month-close job

Runs once a month for each of `trades`, `transfers` and `pool_candles_1m`, a few days after the month ends:

1. `OPTIMIZE TABLE … PARTITION <month> FINAL`.
2. Check the partition is one part and its row count equals the month's `ingest_log` total.
3. `ALTER TABLE … MOVE PARTITION <month> TO VOLUME 'cold'` (for `pool_candles_1m`, 90 days later).

- A month of trades is about 100 GiB at today's rate and about 140 GiB at a 45-million-a-day month. The default merge cap is 150 GiB, and the merge needs that much free local disk again. Whether `OPTIMIZE … FINAL` passes the cap on 26.8 is to be tested (gate B3).
- The local disk holds the open month plus the month being closed: about 200 to 280 GiB of trades.
- The backfill loads each historical month the same way: merged to one part on local, then moved.

## 7. What the benchmark must prove (gates)

Data: the copy of `pulse.trades` and `pulse.transfers` from June 2026, reshaped into this layout, with the derived tables rebuilt from it. It is good for read cost, part counts and bytes per row. It is not proof of the new decoder's values.

Each read is measured on the median coin, the 99th and 99.9th percentile and the busiest coin, warm and cold, with rows, bytes, parts, marks and memory, at the part count the month-close job leaves.

| Gate | Question | Pass |
|---|---|---|
| B1 | Does the DDL run, and does a retried insert change nothing in every table it reaches, the view target included? | Equal row counts and sums after the retry, also across a server restart |
| B2 | Bytes per trade row; the signature and trader columns as bytes against text; `ZSTD(1)` against no codec on the signature | Recorded per column. The plan's estimate was 100 to 110 |
| B3 | Month close: time, free disk used, one part out, on the largest month | Finishes inside the merge cap or with a stated setting |
| B4 | Sub-minute chart from `trades` on the busiest coin | Under 100 ms warm. If not, `candles_1s` stays |
| B5 | Tape, marks and wallet-in-coin on the busiest coin, hot month and cold month | Tape under 50 ms warm; cold first read recorded |
| B6 | Wallet page from `positions_by_trader` against no copy; its insert and merge cost | Keeps the copy only if the read needs it |
| B7 | Card: three point reads for a batch of 50 coins | Under 30 ms, against 94 ms p50 and 2.4 s p99 today |
| B8 | Search by name at 35 million launch rows | Under 300 ms, or it gets an n-gram index |
| B9 | Granule 512, 1,024 and 2,048 on one month of trades: rows read and index memory | Picks the granule by measurement |
| B10 | Reconciliation: duplicate keys in `trades` = 0; trade counts in `candles_1m`, `candles_1h`, `candles_1d` and `positions` equal `trades`; `coin_state` equals a recount | Equal for every coin |
| B11 | Days of live writes with reads running: active parts and merge time per table | Parts stay bounded |

## 8. Not done, and not known

- **The DDL was run; the reads in `queries/reads_v1.sql` were not run as written.** The benchmark ran the same statements with keys as hex literals (`bench/run_bench.py`). The `base58Decode` parameter forms are untested.
- **Sizes are not re-estimated.** Section 1.3 of the plan stands until gate B2.
- **`ix_b` itself was not visible** to the ops tool, so the current tables' sizes come from the repo and the plan, not from the server. The query log was visible and is the basis of step 1.
- **Frequencies are from the test deployment**, about 21 hours of one day.
- **`coin_state` at one row per closed minute per coin** is about 1.2 million rows a day (the `candles_1m` rate). Its merge cost on an unpartitioned 25-to-40-million-key table is not measured (gate B11).
- **A decoder fix on `positions`**: one coin is rebuilt by deleting its key range and re-summing its trades. In the wallet-order copy that delete is not a key prefix. That cost is part of D-WALLET.
- **Wallet tracker tables** are out of scope.
