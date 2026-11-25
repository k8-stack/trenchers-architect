# Phase 1: audit of the existing Solana ClickHouse database

> **Correction, 2026-11-23 (Phase 3).** The "1,100 times" comparison in sections 1 and 4.3 was wrong and is replaced. The corrected measurement is 41 to 158 times, across seven tokens of different sizes. Details: `03-root-cause-analysis.md` section 2 and `evidence/phase3/explain_estimate_mints_v2.tsv`.

**Deliverable 1 of the brief.** Measured on production on 2026-11-23. Read-only. No schema is proposed here.

Every number is MEASURED on production unless it is marked INFERRED or UNKNOWN. The raw outputs are in `evidence/phase1/`. Every column of every table is in `01a-table-and-column-inventory.md`.

---

## 1. The answer in short

1. **The brief is right about the sort key.** `pulse.trades` is sorted by `(slot, signature, event_index)`. Only 6% of the bytes read from it use `slot`. 92% of the bytes are read by queries that filter on the token (`mint`). For those queries the sort key does nothing.
2. **The cost is large and measurable.** For the same token and the same 30 days, the slot-sorted `pulse.trades` reads 41 to 158 times more rows than the token-sorted copy `pulse.trades_marks`. For a small token it reads about 6.7 million rows to find 165. (Corrected in Phase 3. The first version of this report said 1,100 times. That figure came from a `count()` query, which ClickHouse can answer from the index without reading the rows, so it understated the token-sorted side.)
3. **Most of the extra tables exist to work around that one sort key.** 15 tables are filled from `trades` by materialized views. They take 99.8 million rows a day, against 25.5 million rows a day into `trades` itself. One insert into `trades` creates new parts in 16 tables.
4. **Transaction signatures are about a third of the whole disk.** They are stored as 88-character text, they do not compress, and the same signature is stored in up to 7 tables. Together that is about 605 GiB of 1,760 GiB.
5. **Almost nothing is compressed on purpose.** 1,736 of 1,903 columns have no codec and use the server default (LZ4). The few tables that were given codecs later compress 2 to 4 times better on the same columns.
6. **Small "one row per token" tables are read inefficiently.** A lookup of one token reads 40,000 to 320,000 rows to return about one row, because of the default granularity of 8,192 and many unmerged parts.
7. **About 59 GiB is old copies** left behind by earlier re-layouts (`transfers_v2`, `candles_1m_prev_day8192` and two more).
8. **The server is small for this load.** One node, 4 CPUs, 24 GiB of memory, with memory in use at the limit. It reads 34 to 50 TB a day and creates about 1.08 million new parts a day.

---

## 2. Scope and method

**What was audited**

| Database | What it is | Objects | Rows | Size on disk |
|---|---|---:|---:|---:|
| `pulse` | Solana market data: trades, transfers, candles, holders, token state | 110 | 7.05 B | 837.4 GiB |
| `wallet_tracker` | Ledger for tracked wallets | 19 | 3.49 B | 920.9 GiB |
| `wt` | Older wallet ledger | 15 | 14.9 M | 1.4 GiB |
| `ops` | The ClickHouse measurement tables (not product data) | 18 | 2.5 M | 0.14 GiB |

The 162 objects are 133 storage tables, 21 materialized views and 8 plain views. Three scratch databases (`athprobe`, `scratch_cg`, `scratch_ladder`, 126 MiB together) are not product data and are left out.

**How it was measured**

- Schema and sizes: `system.tables`, `system.columns`, `system.parts`, `system.data_skipping_indices`, `system.projection_parts`.
- Inserts and merges: `system.part_log`.
- Reads: `system.query_log`, and the hourly rollup `ops.ch_query_shapes_hourly`.
- Index use: `EXPLAIN indexes = 1` and `EXPLAIN ESTIMATE`. These do not read table data.
- Window: `system.query_log` and `system.part_log` keep 7 days. The per-day figures are averages over the 6 full days they hold, 2026-11-17 to 2026-11-22.
- A query that touches two tables is counted once for each. So the per-table read figures add up to more than the daily total.

**The server**

| Item | Value |
|---|---|
| ClickHouse version | 24.8.14.39, single node, no replica |
| CPU / memory | 4 CPUs, 24 GiB limit, 24 GiB in use at the time of the audit |
| Local disk | 1.97 TiB, 745 GiB free |
| Cold tier | Azure Blob, used by `trades`, `transfers`, `transfers_v2`, `wallet_transfers` |
| Default compression | LZ4 |
| Reads per day | 3.6 to 4.1 million SELECTs, 33.7 to 49.9 TB read, 1,700 to 2,700 failed |
| New parts per day | about 1,083,000 across all tables |

**Earlier work this builds on**

The folder `architect/clickhouse-optimization/` holds an October program that mapped the read workload and fixed many read paths one at a time. This audit re-measures everything today and looks at it from a different angle: what the physical design teaches us for a new chain. Where an October finding still holds, it is confirmed here with today's numbers.

---

## 3. Table inventory

One row per table that holds real data. Columns are in the appendix.

### `pulse` (Solana market data)

| Table | What it stores | Engine | PARTITION BY | ORDER BY | Granularity | Rows | Size | Rows inserted/day | Queries/day | GB read/day |
|---|---|---|---|---|---:|---:|---:|---:|---:|---:|
| `trades` | Every decoded trade, one row per fill. The source for all trade data. | ReplacingMT | `toYYYYMMDD(block_time)` | `slot, signature, event_index` | 8192 | 2.93 B | 522.3 GiB | 25.5 M | 60.0 K | 12,566.5 |
| `trades_marks` | Token-first copy of 20 trade columns, kept 30 days. Serves chart trade markers. | ReplacingMT | `toYYYYMMDD(block_time)` | `mint, block_time, slot, signature, event_index` | 1024 | 695.2 M | 53.8 GiB | 25.5 M | 71.7 K | 203.2 |
| `transfers_v2` | Older copy of `transfers` in the day-partition layout. No inserts and no reads in 6 days (INFERRED: left over from the rebuild). | ReplacingMT | `toYYYYMMDD(block_time)` | `mint, slot, signature, event_index` | 8192 | 523.2 M | 50.9 GiB | 0 | 0 | 0 |
| `transfers` | Token transfers (token, from, to, amount). Feeds holder books and holder flows. | ReplacingMT | `toYYYYMM(block_time)` | `mint, slot, signature, event_index` | 2048 | 663.7 M | 44.5 GiB | 4.8 M | 4.6 K | 89.4 |
| `trader_pnl_daily` | Buy and sell sums per (token, trader, day). Serves top traders and PnL. | AggregatingMT | `toYYYYMM(day)` | `mint, trader, day` | 1024 | 473.5 M | 42.3 GiB | 17.7 M | 961 | 1,138.8 |
| `holder_state` | Current balance per (token, owner). | ReplacingMT | none | `mint, owner` | 8192 | 482.3 M | 26.2 GiB | 37.2 M | 2.7 K | 59.6 |
| `candles_usd_1s` | USD-priced OHLCV per token per second. | AggregatingMT | `toYYYYMMDD(ts)` | `mint, ts` | 8192 | 214.8 M | 15.5 GiB | 7.3 M | 7.0 K | 41.8 |
| `candles_1s` | SOL-priced OHLCV per token per second. | AggregatingMT | `toYYYYMMDD(ts)` | `mint, ts` | 8192 | 212.9 M | 14.0 GiB | 7.3 M | 121.1 K | 329.0 |
| `pool_candles_1s` | OHLCV per (token, pool) per second. | AggregatingMT | `toYYYYMMDD(ts)` | `mint, pool, ts` | 8192 | 195.6 M | 12.1 GiB | 7.1 M | 6 | 16.1 |
| `candles_1m` | SOL-priced OHLCV per token per minute. | AggregatingMT | `toYYYYMM(ts)` | `mint, ts` | 1024 | 170.4 M | 9.5 GiB | 4.3 M | 114.7 K | 2,411.4 |
| `cohorts` | Launch cohort lists per token: snipers, bundlers, insiders. | ReplacingMT | none | `mint` | 256 | 8.2 M | 8.3 GiB | 136.2 K | 41.6 K | 37.9 |
| `candles_1m_prev_day8192` | Old copy of `candles_1m` from before its re-layout. | AggregatingMT | `toYYYYMMDD(ts)` | `mint, ts` | 8192 | 107.7 M | 7.5 GiB | 0 | 0 | 0 |
| `candles_usd_1m` | USD-priced OHLCV per token per minute. | AggregatingMT | `toYYYYMMDD(ts)` | `mint, ts` | 8192 | 55.8 M | 4.4 GiB | 3.3 M | 35.4 K | 1,790.1 |
| `trades_unpriced` | Quarantine for trades that could not be priced. | ReplacingMT | `toYYYYMMDD(block_time)` | `mint, slot, signature, event_index, reason` | 1024 | 35.8 M | 3.5 GiB | 309.4 K | 468 | 7.0 |
| `mint_daily` | Counters per (token, day): trades, buys, sells, volume, fees, first and last signature. | AggregatingMT | none | `mint, day` | 1024 | 18.4 M | 3.3 GiB | 9.6 M | 153.9 K | 305.7 |
| `candles_q_1s` | OHLCV per (token, quote asset) per second, for non-SOL quotes. | AggregatingMT | `toYYYYMMDD(ts)` | `mint, quote_mint, ts` | 8192 | 37.6 M | 2.8 GiB | 1.4 M | 5 | 0.0 |
| `pool_candles_1m` | OHLCV per (token, pool) per minute. | AggregatingMT | `toYYYYMMDD(ts)` | `mint, pool, ts` | 8192 | 40.2 M | 2.7 GiB | 3.7 M | 6 | 13.1 |
| `trader_pnl_fp` | Fingerprints used to verify the `trader_pnl_daily` rebuild. 3-day TTL. | MT | `toDate(at)` | `run, day, mint` | 8192 | 13.9 M | 2.0 GiB | 1.7 M | 6 | 0.4 |
| `creates` | Token creation events. | ReplacingMT | none | `mint` | 8192 | 6.8 M | 2.0 GiB | 47.1 K | 31.7 K | 552.9 |
| `token_card` | Current token card: identity, metadata, flags. | ReplacingMT | none | `chain, mint` | 1024 | 6.5 M | 1.7 GiB | 304.3 K | 133.0 K | 457.7 |
| `candles_q_1m` | OHLCV per (token, quote asset) per minute. | AggregatingMT | `toYYYYMMDD(ts)` | `mint, quote_mint, ts` | 8192 | 13.7 M | 1.1 GiB | 852.9 K | 0 | 0.0 |
| `quote_price_log` | Price observations for quote assets. | MT | `toYYYYMM(ts)` | `mint, ts` | 8192 | 41.6 M | 1.1 GiB | 1.3 M | 1.7 K | 5.8 |
| `programs_undecoded` | Programs seen but not decoded. Diagnostic. | ReplacingMT | `toYYYYMMDD(window_start)` | `program, window_start` | 8192 | 5.3 M | 947.2 MiB | 367.5 K | 0 | 0 |
| `holder_snapshots` | Periodic holder count and top-10 snapshot per token. | ReplacingMT | none | `mint, ts` | 256 | 2.0 M | 689.0 MiB | 10.3 K | 153 | 0.2 |
| `candles_1m_day_high` | Highest price per (token, day). Serves all-time-high. | AggregatingMT | none | `mint, day` | 256 | 14.4 M | 593.8 MiB | 3.3 M | 47.0 K | 8.6 |
| `candles_1m_last_close` | Last close price per token. | AggregatingMT | none | `mint` | 256 | 9.9 M | 583.4 MiB | 3.3 M | 22 | 1.3 |
| `holder_snapshots_prev_g8192` | Old copy of `holder_snapshots` from before its re-layout. | ReplacingMT | none | `mint, ts` | 8192 | 1.7 M | 525.3 MiB | 0 | 0 | 0 |
| `pools` | Pool registry per token: venue, pool, vaults, reserves. | ReplacingMT | none | `mint, venue, pool` | 8192 | 3.8 M | 417.0 MiB | 4.9 M | 2.1 K | 2,391.3 |
| `wallet_links` | Wallet to funder link. Serves the insider graph. | ReplacingMT | none | `wallet` | 256 | 4.4 M | 383.3 MiB | 8.6 K | 10.6 K | 61.7 |
| `slot_expected` | Expected row counts per slot. Ingest completeness ledger. | ReplacingMT | `toYYYYMMDD(flushed_at)` | `slot, writer_epoch` | 8192 | 27.2 M | 339.2 MiB | 402.0 K | 869 | 1.1 |
| `wallet_links_prev_g8192` | Old copy of `wallet_links` from before its re-layout. | ReplacingMT | none | `wallet` | 8192 | 3.6 M | 310.8 MiB | 0 | 0 | 0 |
| `mint_price_summary` | Price summary per token, folded from `candles_1s`. | AggregatingMT | none | `mint` | 256 | 5.0 M | 277.5 MiB | 3.2 M | 125.4 K | 304.4 |
| `fee_claims` | Creator fee claim events. | MT | none | `claimer, block_time, signature, event_index` | 8192 | 3.0 M | 269.0 MiB | 50.7 K | 4 | 0.0 |
| `holder_book_meta` | State of each token's holder book. | ReplacingMT | none | `mint` | 8192 | 4.0 M | 242.1 MiB | 75.2 K | 18.0 K | 49.9 |
| `coverage` | Trade-history coverage ledger per token. | ReplacingMT | none | `mint` | 8192 | 3.8 M | 235.4 MiB | 66.2 K | 45.8 K | 114.4 |
| `candles_usd_1s_repair_stage` | Bookkeeping or state. | MT | `toYYYYMMDD(ts)` | `mint, ts` | 8192 | 1.4 M | 105.9 MiB | 0 | 0 | 0 |
| `graduations` | Token graduation events. | ReplacingMT | none | `mint` | 8192 | 516.8 K | 74.0 MiB | 2.8 K | 22.8 K | 225.4 |
| `token_completeness` | Completeness state per (token, facet). | ReplacingMT | none | `mint, facet` | 8192 | 5.2 M | 64.2 MiB | 110.8 K | 29.2 K | 56.9 |
| `candles_1s_repair_stage` | Bookkeeping or state. | MT | `toYYYYMMDD(ts)` | `mint, ts` | 8192 | 851.4 K | 58.2 MiB | 0 | 0 | 0 |
| `candles_usd_1m_repair_stage` | Bookkeeping or state. | MT | `toYYYYMMDD(ts)` | `mint, ts` | 8192 | 565.1 K | 44.1 MiB | 0 | 0 | 0 |
| `candles_1m_repair_stage` | Bookkeeping or state. | MT | `toYYYYMMDD(ts)` | `mint, ts` | 8192 | 565.1 K | 41.0 MiB | 0 | 0 | 0 |
| `dex_checked` | DEX-paid badge checks. | ReplacingMT | none | `mint` | 8192 | 818.1 K | 28.2 MiB | 27.5 K | 1.5 K | 32.8 |
| `axiom_users` | Wallet labels (INFERRED from the name and columns). | ReplacingMT | none | `wallet` | 8192 | 582.4 K | 26.9 MiB | 6.5 K | 10 | 0.4 |
| `holder_book` | Short-lived snapshot of very large holder books. | MT | none | `mint, snap_ts, owner` | 8192 | 424.4 K | 20.3 MiB | 5.0 M | 768 | 2.7 |
| `candles_q_1s_repair_stage` | Bookkeeping or state. | MT | `toYYYYMMDD(ts)` | `mint, quote_mint, ts` | 8192 | 257.2 K | 19.4 MiB | 0 | 0 | 0 |
| `mint_first_fill` | Time of the first fill per token. | AggregatingMT | none | `mint` | 8192 | 315.9 K | 18.8 MiB | 1.9 M | 4.7 K | 7.2 |
| `trade_key_breaks` | Bookkeeping or state. | MT | `toYYYYMM(detected_at)` | `day, mint, kind` | 8192 | 151.9 K | 12.9 MiB | 601 | 134 | 0.6 |
| `ingest_breaks` | Bookkeeping or state. | ReplacingMT | none | `kind, slot_from, slot_to` | 8192 | 192.4 K | 6.6 MiB | 412 | 4.8 K | 17.6 |
| `liquidity_events` | Add and remove liquidity events. | ReplacingMT | none | `mint, block_time, signature, pool` | 8192 | 31.7 K | 6.5 MiB | 4.8 K | 357 | 1.2 |
| `creates_mint_genesis` | Creation facts for tokens whose create event was not seen. | ReplacingMT | none | `mint` | 8192 | 21.3 K | 3.8 MiB | 3.1 K | 96 | 0.1 |
| `creator_launch_history` | Launch history per creator. | ReplacingMT | none | `creator` | 8192 | 56.5 K | 3.1 MiB | 0 | 0 | 0.0 |
| `wallet_transfers` | SOL transfers between wallets. | ReplacingMT | `toYYYYMMDD(block_time)` | `owner, slot, signature, event_index` | 8192 | 23.9 K | 3.1 MiB | 447 | 294 | 0.0 |
| `dex_orders` | DEX paid orders. | MT | none | `mint, order_type, payment_at, observed_at` | 8192 | 105.6 K | 2.9 MiB | 1.7 K | 1.9 K | 1.6 |
| `token_boosts` | Token boosts. | MT | none | `mint, payment_at, boost_id` | 8192 | 138.5 K | 2.1 MiB | 2.0 K | 2.1 K | 0.9 |
| `sol_usd_minute` | SOL/USD rate per minute. | ReplacingMT | `toYYYYMM(minute)` | `minute` | 8192 | 50.4 K | 593.2 KiB | 0 | 0 | 4.2 |
| `mint_daily_backfill_null` | Null table: entry point for `mint_daily` backfills. | Null | none | `` |  | 0 | 0 | 0 | 0 | 0 |

Small bookkeeping and state tables under 5 MiB, not listed above (34): `candle_repair_queue` (42.7 K rows), `venue_reconciler_price_events` (49.4 K rows), `candles_q_1m_repair_stage` (21.1 K rows), `mint_daily_repair_pending` (35.5 K rows), `transfers_backfill_capped` (14.5 K rows), `shed_ranges` (44.8 K rows), `holder_walk_cursor` (7.4 K rows), `creates_provisional` (600 rows), `candle_repair_publish` (16 rows), `txs_undecodable` (171 rows), `transfers_rebuild_log` (192 rows), `candle_day_trust` (402 rows), `candles_1m_backfill_ledger` (420 rows), `mint_daily_backfill_ledger` (448 rows), `mint_daily_confirmed` (116 rows), `pool_candles_days` (46 rows), `slot_shortfall` (17 rows), `token_card_backfill_ledger` (64 rows), `trades_marks_coverage` (30 rows), `transfers_backfill_cursor` (1 rows), `watermark` (2 rows), `ingest_pins` (17 rows), `schema_fingerprint` (1 rows), `slot_shortfall_judged` (17 rows), `candle_repair_owner` (3 rows), `trader_pnl_backfill_ledger` (0 rows), `trade_fee_legs_backfill_coverage` (0 rows), `trade_fee_legs_backfill` (0 rows), `mint_decimals` (0 rows), `exports` (0 rows), `candles_q_days` (0 rows), `candle_unsafe_mints` (0 rows), `candle_unsafe_days` (0 rows), `mint_decimals_conflicts` (0 rows).

### `wallet_tracker` (tracked-wallet ledger)

| Table | What it stores | Engine | PARTITION BY | ORDER BY | Granularity | Rows | Size | Rows inserted/day | Queries/day | GB read/day |
|---|---|---|---|---|---:|---:|---:|---:|---:|---:|
| `raw_tx` | Raw transaction body per tracked wallet. Source for re-deriving everything else. | ReplacingMT | `chain` | `chain, wallet, height, signature` | 1024 | 934.3 M | 597.0 GiB | 18.8 M | 33.6 K | 9,192.4 |
| `wallet_tx` | One row per (wallet, transaction): balances, fees, class. | ReplacingMT | `chain` | `chain, wallet, height, signature` | 2048 | 1.60 B | 192.9 GiB | 52.3 M | 367.8 K | 6,321.1 |
| `legs` | One row per asset movement inside a wallet's transaction. | ReplacingMT | `chain` | `chain, wallet, height, signature, asset` | 2048 | 839.1 M | 107.3 GiB | 12.4 M | 332.1 K | 3,474.2 |
| `pos_state` | Position state per (wallet, asset). | ReplacingMT | none | `chain, wallet, method, slot, asset` | 8192 | 35.1 M | 17.1 GiB | 12.7 M | 17.5 K | 297.0 |
| `wallet_bucket` | PnL buckets per wallet. | ReplacingMT | none | `chain, wallet, method, slot, bucket` | 8192 | 60.0 M | 6.3 GiB | 9.8 M | 40 | 2.6 |
| `slot_log` | Slot status log. | MT | `toYYYYMMDD(observed_at)` | `chain, height, status` | 8192 | 24.3 M | 244.5 MiB | 802.9 K | 0 | 0 |
| `pos_ckpt` | Position checkpoints. | ReplacingMT | none | `chain, wallet, method, slot, asset` | 256 | 276.6 K | 106.0 MiB | 75.3 K | 177 | 0.4 |
| `wallet_card` | Summary card per wallet. | ReplacingMT | none | `chain, wallet, method` | 8192 | 17.9 K | 10.6 MiB | 65.8 K | 1.8 M | 4,497.3 |
| `copy_outbox` | Copy-trade outbox. | MT | `toYYYYMMDD(emitted_at)` | `region, seq` | 8192 | 28.3 K | 4.5 MiB | 4.2 K | 4 | 0.0 |
| `sol_usd_minute` | SOL/USD rate per minute (a second copy). | ReplacingMT | `chain` | `chain, minute` | 8192 | 52.0 K | 2.4 MiB | 1.4 K | 41.8 K | 4.8 |

Small bookkeeping and state tables under 5 MiB, not listed above (9): `armed_log` (11.0 K rows), `quarantine` (156 rows), `writer_epochs` (438 rows), `wallet_card_pending` (49 rows), `gap_log` (162 rows), `watermarks` (157 rows), `schema_log` (12 rows), `legacy_fills` (0 rows), `wallet_card_coverage` (0 rows).

### `wt` (older wallet ledger)

| Table | What it stores | Engine | PARTITION BY | ORDER BY | Granularity | Rows | Size | Rows inserted/day | Queries/day | GB read/day |
|---|---|---|---|---|---:|---:|---:|---:|---:|---:|
| `fills` | Older wallet ledger fills. | ReplacingMT | `intDiv(slot, 216000)` | `wallet, slot, signature, leg_index` | 2048 | 13.1 M | 1.2 GiB | 141.3 K | 57 | 10.0 |
| `token_identity` | Token metadata for wallet views. | ReplacingMT | none | `mint, chain` | 1024 | 1.9 M | 213.8 MiB | 204.0 K | 21.9 K | 115.1 |
| `wallet_coverage` | Coverage ledger for wallet backfill. | ReplacingMT | none | `wallet, parser_version` | 256 | 688 | 100.7 KiB | 20 | 148 | 0.0 |

Small bookkeeping and state tables under 5 MiB, not listed above (10): `flows` (0 rows), `holdings` (0 rows), `mint_mark` (0 rows), `shed` (0 rows), `subs` (0 rows), `token_dim` (0 rows), `user_daily` (0 rows), `user_feed` (0 rows), `user_wallet_position` (0 rows), `watch` (0 rows).

---

## 4. `pulse.trades`: is the `slot` sort key useful?

This is the table the brief asks about. It is the largest product table and the source of 15 others.

### 4.1 What it is today

| Property | Value |
|---|---|
| Rows / size | 2.93 billion rows, 522.3 GiB |
| ORDER BY and PRIMARY KEY | `slot, signature, event_index` |
| PARTITION BY | `toYYYYMMDD(block_time)`: one partition per day, 550 partitions |
| Parts | 1,828 active parts. 869 of them hold under 1,000 rows |
| Index granularity | 8,192 |
| Skip indexes | bloom filter on `mint` (108 MiB), bloom filter on `trader` (1,006 MiB) |
| Storage | 45.8 GiB on local disk (112 parts), 476.5 GiB on Blob (1,713 parts) |
| Columns | 54. Only `block_time` has a codec |
| Inserts | 25.5 million rows a day in 17,362 inserts (about 1,470 rows each) |
| Reads | 59,964 queries a day, 12.6 TB a day, 747 failed a day |
| Per query | 2.56 million rows read to return 1,126 rows. p95 3.3 s, p99 15.1 s |

### 4.2 How the queries actually filter

All SELECTs on `pulse.trades` on 2026-11-22, grouped by the column they filter on:

| Filter | Queries | GB read | Share of bytes | Rows read per query | Rows returned per query | p95 |
|---|---:|---:|---:|---:|---:|---:|
| token (`mint`) | 28,203 | 7,844 | 85.8% | 3,881,709 | 559 | 4.0 s |
| `slot` only | 2,857 | 545 | 6.0% | 1,081,489 | 10,823 | 2.2 s |
| token and trader | 2,283 | 540 | 5.9% | 1,767,306 | 123 | 1.0 s |
| trader | 175 | 79 | 0.9% | 2,152,832 | 333 | 6.4 s |
| `signature` | 8,577 | 73 | 0.8% | 85,009 | 9 | 1.7 s |
| time or other | 1,307 | 65 | 0.7% | 895,103 | 123 | 0.4 s |

Reading this:

- **91.7% of the bytes** come from queries that filter by token. The sort key starts with `slot`, so it cannot narrow these.
- **6.0% of the bytes** come from queries that use `slot`. These are the indexer's own repair and ledger jobs, not product screens.
- Lookups by `signature` are the second column of the key, so they still read 85,009 rows to return 9.

### 4.3 The same question, asked of the index

One token (the busiest on the day), counted with `EXPLAIN indexes = 1`. Nothing was read.

| Table | Window | Parts opened | Granules to read | Rows to read (estimate) |
|---|---|---:|---:|---:|
| `trades` (slot-first) | 1 day | 22 of 23 | 3,136 of 3,141 | about 25.7 million (the whole day) |
| `trades_marks` (token-first) | 1 day | 14 of 14 | 414 of 23,305 | about 0.4 million |
| `trades` (slot-first) | 30 days | 200 of 292 | 31,556 of 91,828 | 240,393,510 |
| `trades_marks` (token-first) | 30 days | 160 of 190 | 899 of 680,867 | see the correction below |

Reading this:

- On `trades`, the day partition is the only thing that narrows the read. Inside the days it has to read, it reads almost everything.
- The bloom filter on `mint` removed 5 of 3,141 granules for one day. For a busy token it is close to useless, because the token appears in nearly every block of 32,768 rows.
- **Corrected in Phase 3.** The `trades_marks` figures in this table came from a `count()` query and are too low: ClickHouse answered the count from the index. Re-measured with a query that must read the rows, on seven tokens from the busiest to a very small one, the slot-sorted table reads 41 to 158 times more rows than the token-sorted copy. A real run on one token read 7,257,111 rows on `trades` and 172,092 on `trades_marks` for the same answer.
- The token-sorted copy has its own floor of about 165,000 rows per 30-day read, because it has about 165 parts and one 1,024-row granule is read from each. For a token with 165 trades that is still about 1,000 times more than needed.

### 4.4 Verdict

The `slot` sort key helps the indexer write and repair. It does not help the product read. The table is organised around how data arrives, not how it is used. The partition by day then stands in for a sort key, which is what the brief warns against.

There is one real point in favour of `slot`: rows arrive almost in key order, so inserts and merges are cheap, and replaying a block rewrites the same keys. A new design has to keep that replay safety some other way. That is a Phase 4 question.

---

## 5. What depends on `trades`

Every insert into `trades` runs 10 materialized views, and those feed 7 more.

```
trades
 ├─ trades_marks_mv        → trades_marks              (token-first copy, 30 days)
 ├─ candles_1s_mv          → candles_1s
 │    ├─ candles_1m_mv            → candles_1m
 │    │    ├─ candles_1m_day_high_mv   → candles_1m_day_high
 │    │    └─ candles_1m_last_close_mv → candles_1m_last_close
 │    └─ mint_price_summary_mv    → mint_price_summary
 ├─ candles_usd_1s_mv      → candles_usd_1s
 │    └─ candles_usd_1m_mv        → candles_usd_1m
 ├─ candles_q_1s_mv        → candles_q_1s
 │    └─ candles_q_1m_mv          → candles_q_1m
 ├─ pool_candles_1s_mv     → pool_candles_1s
 │    └─ pool_candles_1m_mv       → pool_candles_1m
 ├─ mint_daily_mv          → mint_daily
 ├─ mint_daily_gfee_mv     → mint_daily
 ├─ mint_daily_high_mv     → mint_daily
 ├─ mint_first_fill_mv     → mint_first_fill
 └─ trader_pnl_daily_mv    → trader_pnl_daily
```

Other views: `mint_daily_backfill_mv` and `mint_daily_gfee_backfill_mv` (from the Null table `mint_daily_backfill_null` into `mint_daily`), the plain view `trades_ohlc`, and two views in `wt` whose source table is never written.

**What the fan-out costs each day**

| | Rows | Bytes written | New parts |
|---|---:|---:|---:|
| `trades` itself | 25.5 M | 5.9 GB | 17,362 |
| The 15 tables fed from it | 99.8 M | 10.4 GB | 287,076 |

So for every row written to `trades`, 3.9 more rows are written elsewhere, before any merge. Each of those tables then merges its own parts.

---

## 6. Lookup and rollup tables: why each one exists

This is the list the brief asks to challenge. "Why" is INFERRED from the table's shape and the October program's notes, unless a number is given.

| Table | Size | What it avoids | Would a token-first `trades` remove the need? |
|---|---:|---|---|
| `trades_marks` | 53.8 GiB | Reading `trades` by token. It is a second copy of 20 columns | Yes. It is a direct workaround for the sort key |
| `mint_daily` | 3.3 GiB | Counting a token's trades, volume and fees over its life | Partly. A lifetime count over a token-first table is cheap for small tokens and still large for big ones |
| `mint_first_fill` | 0.02 GiB | Finding a token's first trade | Yes. First row of a token-first key |
| `candles_1m_last_close` | 0.57 GiB | Finding a token's latest price | Yes, or it becomes a field of the token state |
| `candles_1m_day_high`, `mint_price_summary` | 0.85 GiB | Finding a token's all-time high without reading every candle | No. This is a real rollup. Two tables do one job |
| `candles_1s`, `candles_1m` | 23.4 GiB | Building bars from trades on every chart request | No. Bars are a real rollup |
| `candles_usd_*`, `candles_q_*`, `pool_candles_*` | 38.5 GiB | The same bars again in USD, per quote asset and per pool | To be decided in Phase 3. Three more copies of the same shape |
| `trader_pnl_daily` | 42.3 GiB | Summing a wallet's buys and sells per token | No. It is a real rollup. It is sorted token-first, which fits Top Traders and does not fit the job that groups by trader |
| `creates`, `graduations`, `token_card`, `coverage`, `token_completeness`, `holder_book_meta`, `cohorts`, `mint_price_summary`, `candles_1m_last_close`, `mint_first_fill` | 13.4 GiB | Each holds one fact, or a few, per token | These are 10 tables keyed by token. One screen reads several of them |
| `pools` | 0.41 GiB | Pool registry per token | Separate concern. See section 8 |

Two things stand out:

- **Ten tables hold "one row per token".** A token page has to read several of them and join the results in the application. This is the "multiple lookups for one logical query" problem from the brief.
- **Four candle families hold the same shape.** SOL, USD, per quote asset and per pool, each at 1 second and 1 minute, plus 6 repair staging tables. That is 14 candle tables, and 3 more tables derived from them.

---

## 7. Partitioning

| Table | Partition | Partitions | Parts | Parts under 1,000 rows | Note |
|---|---|---:|---:|---:|---|
| `trades` | day | 550 | 1,828 | 869 | 91% of bytes on Blob, where parts are not merged further |
| `transfers_v2` | day | 921 | 4,127 | 2,525 | Old copy, all on Blob |
| `transfers` | month | 36 | 185 | 87 | Rebuilt in October from the day layout |
| `candles_1m` | month | 14 | 53 | 1 | Rebuilt in October from 366 day partitions |
| `candles_usd_1m`, `pool_candles_1m`, `candles_q_1m` | day | 35 to 60 | 142 to 195 | 41 to 59 | Still in the day layout that `candles_1m` left |
| `wt.fills` | `intDiv(slot, 216000)` (about a day) | 1,420 | 2,419 | 1,405 | 13 million rows spread over 1,420 partitions |
| `wallet_tracker.raw_tx`, `wallet_tx`, `legs` | `chain` | 1 | 25 to 59 | 1 to 3 | One partition, large merged parts |
| Token state tables | none | 1 | 6 to 16 | 0 to 4 | Fine |

What this shows:

- **Day partitions on a table read by token are expensive.** A read of one token over a year has to open a part in every day. The October re-layouts of `transfers` and `candles_1m` to month partitions were done for exactly this reason, and they worked.
- **The cold tier freezes the damage.** Parts moved to Blob are not merged again. `trades` has 869 tiny parts and `transfers_v2` has 2,525 because they were moved before they were merged.
- **The two tables with the best layout are the newest ones.** `wallet_tracker` uses one partition and a wallet-first key, and holds 3.4 billion rows in under 60 parts per table.

---

## 8. Small state tables read as if they were large

These tables hold one or a few rows per token. The queries are point lookups.

| Table | Rows | Granularity | Queries/day | Rows read per query | Rows returned per query |
|---|---:|---:|---:|---:|---:|
| `creates` | 6.8 M | 8,192 | 31,735 | 318,269 | 1,693 |
| `graduations` | 0.5 M | 8,192 | 22,792 | 215,200 | 834 |
| `mint_daily` | 18.4 M | 1,024 | 153,887 | 62,993 | 122 |
| `mint_price_summary` | 5.0 M | 256 | 125,383 | 43,591 | 4.9 |
| `coverage` | 3.8 M | 8,192 | 45,800 | 41,674 | 0.9 |
| `token_card` | 6.5 M | 1,024 | 133,047 | 41,289 | 342 |
| `token_completeness` | 5.2 M | 8,192 | 29,208 | 36,671 | 0.3 |
| `holder_book_meta` | 4.0 M | 8,192 | 17,959 | 51,450 | 0.6 |
| `cohorts` | 8.2 M | 256 | 41,598 | 3,425 | 1.4 |
| `pools` | 3.8 M | 8,192 | 2,139 | 8,051,339 | 1,096 |

Why a lookup of one row reads tens of thousands:

- The smallest unit ClickHouse can read is one granule. At 8,192 rows per granule and about 10 parts, one token costs about 80,000 rows.
- `cohorts` was re-laid at 256 rows per granule in October. It now reads 3,425 rows per query. Before, it read about 41,000. Same data, same query.
- These tables are rewritten constantly. `pools` takes 4.85 million rows a day into a table of 3.8 million rows, so readers see more than one whole copy of the table. A read of `pools` scans 8 million rows.
- `wallet_tracker.wallet_card` has 17,855 rows and is read 1.77 million times a day for 4.5 TB a day.

---

## 9. Data types and compression

### 9.1 Census of the 1,903 columns in `pulse`, `wallet_tracker` and `wt`

| Finding | Number |
|---|---:|
| Columns with no codec (server default LZ4) | 1,736 of 1,903 |
| `String` columns | 284 |
| `FixedString` columns | 1 |
| `UInt64` columns | 368 |
| `LowCardinality` columns | 232 |
| `Enum8` columns | 18 |
| `Nullable` columns | 8 |
| `DateTime64` columns | 158 |

### 9.2 Signatures and addresses stored as text

Every signature and address is a `String` holding base58 text. A signature is 64 random bytes written as 88 characters. An address is 32 bytes written as 44 characters. Random text does not compress.

| Table | Column | Size | Share of the table | Ratio |
|---|---|---:|---:|---:|
| `pulse.trades` | `signature` | 238.6 GiB | 45.8% | 1.0 |
| `wallet_tracker.wallet_tx` | `signature` | 132.8 GiB | 68.9% | 1.0 |
| `pulse.trades` | `trader` | 93.0 GiB | 17.9% | 1.3 |
| `wallet_tracker.raw_tx` | `signature` | 77.6 GiB | 13.0% | 1.0 |
| `wallet_tracker.legs` | `signature` | 59.1 GiB | 55.1% | 1.2 |
| `pulse.trades_marks` | `signature` | 40.6 GiB | 75.7% | 1.4 |
| `pulse.transfers_v2` | `signature` | 30.1 GiB | 62.0% | 1.4 |
| `pulse.transfers` | `signature` | 26.6 GiB | 59.7% | 2.1 |
| `pulse.holder_state` | `owner` | 20.1 GiB | 76.8% | 1.0 |
| `pulse.trader_pnl_daily` | `trader` | 18.6 GiB | 44.2% | 1.1 |

- Signatures alone are about 605 GiB, roughly 34% of all 1,760 GiB.
- The same signature is stored once in `trades`, again in `trades_marks`, again in `transfers`, and again in three `wallet_tracker` tables.
- Stored as raw bytes, a signature would be 64 bytes, not 88, and an address 32, not 44. That is 27% smaller before any other change.

### 9.3 Where codecs were added, they worked

The same kind of column, with and without a codec:

| Column | Table without codec | Ratio | Table with codec | Ratio |
|---|---|---:|---|---:|
| `slot` | `transfers_v2` | 7.2 | `transfers` (Delta, ZSTD) | 26.1 |
| `trader` / owner | `trades` | 1.3 | `trades_marks` (ZSTD 3) | 3.9 |
| `mint` | `trades` | 5.7 | `trades_marks` (ZSTD 1, token-first) | 219.8 |
| trade counts | `candles_1s` | 5.2 | `candles_1m` (T64, ZSTD) | 14.5 |
| `amount_raw` | `transfers_v2` | 1.7 | `transfers` (T64, ZSTD) | 2.4 |

The `mint` row shows a second effect. When the table is sorted by token, the token column is the same value for long runs and compresses to almost nothing: 219.8 times against 5.7.

### 9.4 Other type observations

- **Wide integers by default.** Counters such as `buys`, `sells`, `trades` are `UInt64` everywhere. `event_index` is `Int32`. No value range was checked when the types were chosen (INFERRED from the uniform use of `UInt64`).
- **Aggregate states are heavy.** In `candles_1s`, `open` and `close` are `AggregateFunction(argMin/argMax, Float64, Tuple(UInt64, Int32))`. They are 45% of the table and compress 1.4 times. `high`, `low` and the two volumes are `Float64` at a ratio of 1.0 to 1.1.
- **Text arrays.** `cohorts.bundlers` and `cohorts.insiders` are `Array(String)` of addresses and are 89% of that table.
- **Signatures inside a rollup.** `mint_daily.first_sig` and `last_sig` are 64% of that table.
- **Float prices.** `pre_price_sol`, `post_price_sol`, `quote_usd`, `sol_usd` are `Float64` with a ratio of 1.3.
- **Enums are rare.** 232 columns use `LowCardinality(String)` and 18 use `Enum8`. The newer `wallet_tracker` tables use `Enum8`; `pulse` does not.
- **Nullable is rare.** 8 columns. This is good and should stay that way.

---

## 10. Duplicated data

| What | Stored in | Extra copies cost |
|---|---|---:|
| Trade rows | `trades`, `trades_marks` (30 days, 20 columns) | 53.8 GiB |
| Transfer rows | `transfers`, `transfers_v2` (old copy, unread) | 50.9 GiB |
| Minute candles | `candles_1m`, `candles_1m_prev_day8192` (old copy) | 7.5 GiB |
| Holder snapshots, wallet links | current tables plus `_prev_g8192` copies | 0.8 GiB |
| Token creation facts | `creates`, `creates_mint_genesis`, `creates_provisional`, `token_card`, `cohorts.creator`, `trades.creator` | spread |
| Token latest price and high | `candles_1m_last_close`, `candles_1m_day_high`, `mint_price_summary`, `mint_daily.high` | spread |
| SOL/USD per minute | `pulse.sol_usd_minute`, `wallet_tracker.sol_usd_minute` | small |
| Token identity | `pulse.token_card`, `wt.token_identity` | 0.2 GiB |
| A wallet's transactions | `wallet_tracker.raw_tx` (raw body), `wallet_tx`, `legs`, plus `pulse.trades` for the trade itself | by design, but 4 copies of each signature |

About 59 GiB (`transfers_v2`, `candles_1m_prev_day8192` and the two `_prev_g8192` tables) had no inserts and no reads in the 6 days. They look safe to drop, but dropping them is not part of this project and was not done.

---

## 11. The other large tables

| Table | Verdict | Evidence |
|---|---|---|
| `wallet_tracker.raw_tx` | Built for its reads, heavy by nature | Wallet-first key, one partition, 59 parts for 934 M rows. `body` is 85.6% of 597 GiB at ZSTD(6), ratio 7.5. Reads 9.2 TB a day |
| `wallet_tracker.wallet_tx` | Built for its reads | Wallet-first key. `signature` is 68.9% of 193 GiB with no codec |
| `wallet_tracker.legs` | Built for its reads | Wallet-first key. `signature` is 55.1% of 107 GiB |
| `pulse.transfers` | Fixed in October | Token-first key, month partitions, codecs. Reads fell from 26.6 M rows per query to 145 K |
| `pulse.trader_pnl_daily` | Sorted for one reader, read by another | Key `(mint, trader, day)`. Top Traders reads every trader of one token: 5.5 million rows per query to return 20,800. The pro-trader job groups by trader and reads 174 million rows per call |
| `pulse.holder_state` | Written far more than read | 37.2 M rows a day inserted, 2,681 queries a day. `owner` is 76.8% of the table with no codec |
| `pulse.candles_1m` | Fixed in October, still the second most read `pulse` table | 114,720 queries a day, 2.4 TB a day, 554 K rows per query to return 23 |

---

## 12. The 16 questions from the brief, and where each is answered

| # | Question | Where |
|---:|---|---|
| 1 | What it stores | Section 3 |
| 2 | Purpose of each column | Appendix lists every column. Column-by-column purpose is written only for `trades` so far (see section 14) |
| 3 | Data type of each column | Appendix |
| 4 to 7 | Partition key, ORDER BY, PRIMARY KEY, granularity | Section 3 and appendix |
| 8 | Indexes | Appendix. All of them: 2 bloom filters on `trades`, bloom and minmax on `transfers`, minmax on `candles_1m`, bloom and ngram on `creates` and `token_card`. One projection: `creates.p_by_creator` (394 MiB) |
| 9, 10 | Size and rows | Section 3 and appendix |
| 11 | Ingestion rate | Section 3 and appendix |
| 12 | How often it is queried | Section 3 and appendix |
| 13 | Most important access patterns | Section 4 for `trades`. Full treatment is Phase 2 |
| 14 | What depends on it | Section 5 |
| 15 | Redundant or duplicated data | Sections 6 and 10 |
| 16 | Built for the workload or for ingestion | Sections 4, 8 and 11 |

---

## 13. What this already tells us (observations, not a design)

These are the lessons Phase 1 can support with numbers. The design itself waits for Phases 2 and 3.

1. Sort the trade table by how it is read. On Solana that is the token for 92% of the bytes.
2. Do not let day partitions do the job of a sort key.
3. Store hashes and addresses as bytes, and store each one as few times as possible.
4. Choose codecs and granularity when the table is created. Every table that got them later improved, some by more than 10 times.
5. Merge data before it moves to a cold tier.
6. Each extra table fed from the trade table costs writes on every insert. The Solana fan-out is 3.9 rows for each trade row.
7. Ten separate "one row per token" tables is a lot of lookups for one screen.

One note on the Robinhood side. The `pulse_evm` schema on the `robinhood` branch already sorts `trades` by `(chain, token, block_number, tx_hash, log_index)`, so it does not repeat lesson 1. It does store every address and hash as a `String` of hex text, which repeats lesson 3. That will be looked at properly in Phase 3.

---

## 14. What is still unknown

| Gap | Why it matters | How to close it |
|---|---|---|
| Purpose of each of the 1,903 columns | The brief asks for it. Names and types are complete, meanings are written only where they were clear | Read the writer code for each table in `solana-terminal`. Best done table by table as Phase 2 reaches it |
| Which product screen or job sends each query | Needed to judge whether a read should exist at all | Phase 2: `log_comment` shape ids in `system.query_log`, matched to code |
| Read patterns of the three `wallet_tracker` tables | They read 19 TB a day together, more than `trades` | Phase 2. Their queries carry hashes, not names, in the rollup |
| Value ranges per integer column | Needed before narrowing any type | A bounded `min`/`max` per column on one recent partition |
| Whether the 59 GiB of old copies are really unused | They had no activity in 6 days, which is not proof | Check the code for readers. Not part of this project |
| Robinhood Chain query volume | There is no production traffic yet | Take the Solana pattern mix as the starting assumption and state it |

---

## 15. Next step

Phase 2: the query workload. For each query family: the SQL, the tables and columns, the filters, the rows read against rows returned, the index use, and the product feature it serves. The heaviest families measured this week are the starting list, in `evidence/phase1/top_shapes_7d.tsv`.
