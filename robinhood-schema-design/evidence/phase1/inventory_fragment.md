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
