# Appendix to Phase 2: every query family, measured

Source: `system.query_log` on production, SELECT statements only, 2026-11-17 to 2026-11-22 (6 full days). Per-day figures are the 6-day total divided by 6. Raw file: `evidence/phase2/families_6d.tsv`.

- A family is the name the code puts in `log_comment`: `shape=<name>` for the indexer and the API, `wt:<name>` for the wallet tracker.
- Statements: how many different SQL texts the family has.
- Amplification: rows read divided by rows returned (returned is counted as at least 1).
- Parts and marks: average per call. A mark is one index granule.
- Cause: S = the sort key does not match the filter. F = the minimum read of one granule in every part. R = the same work is repeated. W = wide columns. A = the read is as large as the question. M = the answer needs several tables. Blank = not classified (small).
- Totals: 41.3 TB read per day, 111,481 CPU seconds per day, 196 families.

| # | Family | Lane | Tables | Statements | Calls/day | GB/day | Share | Rows read/call | Rows returned/call | Amplification | MB/call | p50 ms | p95 ms | p99 ms | CPU s/day | CPU ms/call | Mem MB avg | Mem MB max | Parts | Marks | Failed/day | Timeouts/day | Cause |
|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | `wt:raw_tx_wallet` | wallet_tracker | wallet_tracker.raw_tx | 1 | 33,632 | 9,192.4 | 22.2% | 57,066 | 998.1 | 57 | 273.32 | 358 | 2,921 | 12,708 | 12,140 | 361 | 286.9 | 500 | 58 | 48,454 | 0 | 0 | R, W |
| 2 | `ath_seed` | background | candles_1m, candles_1m_backfill_ledger, candles_1m_day_high, candles_usd_1m, mint_price_summary, token_card, trades | 2438 | 164,509 | 7,665.7 | 18.5% | 804,840 | 59.8 | 13,459 | 46.6 | 6 | 468 | 8,852 | 16,265 | 99 | 10.2 | 225 | 51 | 126 | 313 | 1 | S, R |
| 3 | `wt:card_heads` | wallet_tracker | wallet_tracker.wallet_card | 2 | 634,324 | 4,206.5 | 10.2% | 3,820 | 0.2 | 3,820 | 6.63 | 11 | 30 | 52 | 6,158 | 10 | 17.6 | 83 | 1 | 1 | 4 | 0 | R, W, F |
| 4 | `wt:fold_wallet_tx_page` | wallet_tracker | wallet_tracker.wallet_tx | 1 | 137,903 | 3,432.8 | 8.3% | 69,266 | 5,772.1 | 12 | 24.89 | 168 | 1,335 | 2,803 | 23,816 | 173 | 71.9 | 182 | 30 | 37 | 1 | 1 | R, F |
| 5 | `wt:fold_legs_page` | wallet_tracker | wallet_tracker.legs | 1 | 137,893 | 2,515.8 | 6.1% | 53,996 | 4,821.5 | 11 | 18.24 | 83 | 974 | 2,062 | 11,786 | 85 | 45.5 | 135 | 23 | 29 | 0 | 0 | R, F |
| 6 | `terminal_pools` | interactive | creates, mint_daily, pools, trades | 18 | 1,242 | 2,034.8 | 4.9% | 9,843,545 | 6.7 | 1,469,186 | 1638.34 | 28 | 5,007 | 5,196 | 1,761 | 1,418 | 129.3 | 1,529 | 25 | 1,463 | 106 | 106 | S |
| 7 | `wt:version_probe` | wallet_tracker | wallet_tracker.wallet_tx | 1 | 20,822 | 1,290.6 | 3.1% | 974,498 | 1.0 | 974,498 | 61.98 | 28 | 1,862 | 2,132 | 916 | 44 | 4.1 | 8 | 30 | 777 | 859 | 859 | R |
| 8 | `top_traders_rollup` | interactive | trader_pnl_daily, trades | 2 | 948 | 1,048.6 | 2.5% | 5,772,271 | 21,801.0 | 265 | 1106.11 | 194 | 2,643 | 5,353 | 895 | 944 | 34.6 | 289 | 52 | 834 | 9 | 3 | A |
| 9 | `tape_page` | interactive | mint_price_summary, trades | 23 | 2,896 | 752.8 | 1.8% | 1,591,227 | 137.6 | 11,564 | 259.96 | 107 | 635 | 5,004 | 925 | 319 | 32.8 | 296 | 5 | 250 | 38 | 38 | S |
| 10 | `wt:fold_page_tx_rows` | wallet_tracker | wallet_tracker.wallet_tx | 1 | 173,928 | 623.9 | 1.5% | 61,105 | 1.0 | 61,105 | 3.59 | 24 | 1,194 | 2,328 | 3,636 | 21 | 3.1 | 3 | 30 | 33 | 1 | 1 | R, F |
| 11 | `coverage_lookup` | background | coverage, trades | 3 | 30,233 | 516.8 | 1.3% | 313,662 | 1.0 | 313,662 | 17.1 | 7 | 37 | 667 | 541 | 18 | 3.3 | 34 | 10 | 163 | 64 | 64 | S, F |
| 12 | `wt:fold_page_leg_rows` | wallet_tracker | wallet_tracker.legs | 1 | 173,915 | 484.3 | 1.2% | 47,555 | 1.0 | 47,555 | 2.78 | 18 | 929 | 1,949 | 2,905 | 17 | 3.1 | 3 | 23 | 25 | 1 | 1 | R, F |
| 13 | `counters_split` | background | mint_daily, trades | 2 | 369 | 438.9 | 1.1% | 8,305,149 | 1.0 | 8,305,149 | 1190.49 | 61 | 4,720 | 9,834 | 314 | 852 | 15.1 | 76 | 11 | 1,088 | 2 | 2 | S, R |
| 14 | `wt:fold_wallet_tx_capped` | wallet_tracker | wallet_tracker.wallet_tx | 1 | 9,442 | 386.2 | 0.9% | 112,055 | 20,644.1 | 5 | 40.9 | 216 | 441 | 736 | 2,774 | 294 | 96.7 | 211 | 30 | 51 | 0 | 0 | R, F |
| 15 | `quote_price_pool` | background | pools | 1 | 721 | 352.5 | 0.9% | 6,832,999 | 8.3 | 823,253 | 488.95 | 738 | 1,919 | 5,161 | 334 | 463 | 21.8 | 127 | 22 | 884 | 2 | 2 | R |
| 16 | `chart_1s` | interactive | candles_1s, candles_q_1s, candles_usd_1s, pool_candles_1s | 7 | 127,974 | 347.6 | 0.8% | 18,147 | 26.5 | 685 | 2.72 | 19 | 183 | 319 | 1,649 | 13 | 6 | 122 | 4 | 4 | 0 | 0 | A |
| 17 | `api_consistency_parity` | background | trades | 1 | 66 | 301.0 | 0.7% | 30,730,124 | 1.2 | 25,608,437 | 4537.99 | 3,946 | 7,554 | 9,079 | 250 | 3,771 | 28.5 | 164 | 12 | 4,022 | 0 | 0 | S, R |
| 18 | `wt:fold_legs_capped` | wallet_tracker | wallet_tracker.legs | 1 | 9,442 | 294.1 | 0.7% | 91,713 | 17,529.9 | 5 | 31.15 | 120 | 251 | 434 | 1,487 | 157 | 61.2 | 127 | 24 | 41 | 0 | 0 | R, F |
| 19 | `wt:card_head_exists` | wallet_tracker | wallet_tracker.wallet_card | 1 | 1,131,540 | 290.7 | 0.7% | 4,758 | 1.0 | 4,758 | 0.26 | 3 | 13 | 24 | 3,024 | 3 | 3.1 | 3 | 2 | 2 | 0 | 0 | R, F |
| 20 | `wt:fold_page_bounds` | wallet_tracker | wallet_tracker.wallet_tx | 1 | 13,364 | 285.4 | 0.7% | 349,043 | 6.9 | 50,586 | 21.36 | 38 | 905 | 2,340 | 647 | 48 | 26.4 | 1,437 | 30 | 258 | 332 | 8 | R |
| 21 | `token_card_lookup` | background | token_card | 3 | 89,517 | 265.0 | 0.6% | 23,910 | 2.1 | 11,386 | 2.96 | 21 | 306 | 767 | 2,369 | 26 | 5.3 | 47 | 12 | 25 | 1 | 1 | F, R |
| 22 | `chart_trades_exist` | interactive | trades | 1 | 32,362 | 255.1 | 0.6% | 148,704 | 0.0 | 148,704 | 7.88 | 12 | 157 | 297 | 357 | 11 | 3.4 | 109 | 2 | 20 | 0 | 0 | S, R |
| 23 | `wt:fold_wallet_tx` | wallet_tracker | wallet_tracker.wallet_tx | 1 | 10,569 | 241.8 | 0.6% | 63,533 | 3,273.6 | 19 | 22.88 | 195 | 1,488 | 3,088 | 1,875 | 177 | 64.2 | 345 | 30 | 33 | 0 | 0 | A, F |
| 24 | `(none) ops_mcp_ro` | none | candles_usd_1m, coverage, creates, pools, token_card, trades, trades_unpriced, system.one | 592 | 453 | 240.3 | 0.6% | 9,771,975 | 10.4 | 939,613 | 530.75 | 98 | 2,235 | 20,748 | 559 | 1,235 | 63.1 | 3,999 | 18 | 3,816 | 4 | 3 |  |
| 25 | `wt:card_positions` | wallet_tracker | wallet_tracker.pos_state | 1 | 1,822 | 238.0 | 0.6% | 37,626 | 2.6 | 14,472 | 130.65 | 193 | 671 | 1,346 | 307 | 169 | 333.6 | 834 | 12 | 13 | 20 | 0 | W, F |
| 26 | `candle_backfill` | background | candles_1m, candles_1m_backfill_ledger, candles_q_days, ingest_pins, pool_candles_1m, pool_candles_1s, pool_candles_days, trades | 13 | 3,570 | 235.6 | 0.6% | 587,175 | 10.1 | 58,136 | 65.99 | 2 | 20 | 8,485 | 351 | 98 | 5.8 | 575 | 1 | 273 | 0 | 0 | S, R |
| 27 | `terminal_marks` | interactive | creates, dex_orders, graduations, mint_daily_repair_pending, token_boosts, trades_marks, trades_marks_coverage, system.tables | 56 | 80,709 | 235.4 | 0.6% | 14,951 | 7.7 | 1,942 | 2.92 | 15 | 38 | 87 | 1,532 | 19 | 4.9 | 208 | 4 | 11 | 18 | 3 | M |
| 28 | `ath_candle_floor` | background | candles_1m, candles_1m_backfill_ledger, candles_1m_day_high, mint_price_summary, token_card | 34698 | 82,147 | 222.1 | 0.5% | 49,891 | 125.7 | 397 | 2.7 | 9 | 200 | 607 | 2,296 | 28 | 5 | 1,129 | 24 | 68 | 21 | 20 | R |
| 29 | `candle_trust` | background | candle_day_trust, candles_1m, candles_1m_backfill_ledger, trades, system.parts | 6 | 3,594 | 213.8 | 0.5% | 6,631,543 | 1,218.8 | 5,441 | 59.48 | 3 | 1,571 | 3,177 | 433 | 120 | 4.3 | 492 | 3 | 6,459 | 3 | 3 | R |
| 30 | `candle_repair` | background | candle_repair_owner, candle_repair_publish, candle_repair_queue, candles_1m, trade_key_breaks, trades, trades_unpriced | 10 | 7,344 | 209.3 | 0.5% | 154,864 | 0.6 | 154,864 | 28.5 | 27 | 95 | 404 | 614 | 84 | 26.7 | 740 | 2 | 32 | 0 | 0 | S, R |
| 31 | `wt:fold_legs` | wallet_tracker | wallet_tracker.legs | 1 | 10,568 | 175.3 | 0.4% | 48,873 | 2,562.6 | 19 | 16.59 | 95 | 963 | 1,980 | 909 | 86 | 43.5 | 165 | 23 | 26 | 0 | 0 | A, F |
| 32 | `rollup_repair` | background | mint_daily, mint_daily_repair_pending, trades | 8 | 330 | 155.9 | 0.4% | 3,377,361 | 1.3 | 2,597,970 | 472.99 | 12 | 4,349 | 11,356 | 128 | 388 | 8.2 | 353 | 11 | 447 | 1 | 1 | S, R |
| 33 | `api_identity_lookup` | interactive | creates | 5 | 14,416 | 155.5 | 0.4% | 195,133 | 4.1 | 47,593 | 10.78 | 8 | 43 | 167 | 213 | 15 | 3.8 | 288 | 11 | 26 | 0 | 0 | F, M |
| 34 | `dev_tokens` | interactive | creates, graduations | 4 | 462 | 153.8 | 0.4% | 3,263,911 | 50.1 | 65,148 | 332.65 | 157 | 1,721 | 3,223 | 186 | 403 | 15.7 | 184 | 37 | 409 | 0 | 0 | S |
| 35 | `consistency_jobs` | background | candles_1s, ingest_breaks, mint_daily, trade_key_breaks, trades, transfers, wallet_transfers, watermark | 31 | 8,537 | 136.5 | 0.3% | 300,854 | 4.6 | 65,403 | 15.99 | 22 | 322 | 1,040 | 244 | 29 | 6.3 | 58 | 3 | 207 | 0 | 0 | S, R |
| 36 | `api_kol_day_chunk` | background | trades | 1 | 33 | 116.3 | 0.3% | 16,222,298 | 2,770.6 | 5,855 | 3523.65 | 5,972 | 78,661 | 115,936 | 164 | 4,979 | 169.7 | 500 | 11 | 2,145 | 1 | 0 | S |
| 37 | `identity_lookup` | interactive | creates, wt.token_identity | 4 | 33,468 | 110.8 | 0.3% | 54,224 | 1.1 | 49,295 | 3.31 | 7 | 23 | 48 | 367 | 11 | 4.2 | 19 | 10 | 16 | 0 | 0 | F, M |
| 38 | `wt_token_identity` | interactive | wt.token_identity | 2 | 727 | 94.0 | 0.2% | 923,365 | 149.8 | 6,164 | 129.33 | 1,075 | 3,291 | 4,708 | 261 | 359 | 12 | 29 | 9 | 905 | 104 | 6 | F |
| 39 | `card_base_bulk` | background | mint_daily | 1 | 45 | 93.3 | 0.2% | 18,025,811 | 395,641.1 | 46 | 2064.58 | 3,509 | 26,496 | 55,581 | 115 | 2,539 | 112.2 | 119 | 13 | 17,609 | 0 | 0 | A |
| 40 | `fold_confirm` | background | mint_daily, mint_daily_backfill_ledger, mint_daily_confirmed, trades, system.parts | 3 | 334 | 85.7 | 0.2% | 18,065,274 | 530.1 | 34,079 | 256.57 | 735 | 3,633 | 9,532 | 203 | 608 | 8.9 | 132 | 14 | 17,171 | 0 | 0 | R |
| 41 | `mint_daily_counters` | background | mint_daily | 4 | 109,002 | 66.7 | 0.2% | 10,502 | 1.0 | 10,502 | 0.61 | 6 | 39 | 220 | 591 | 5 | 3.2 | 3 | 12 | 12 | 0 | 0 | F |
| 42 | `terminal_holder_flows` | interactive | transfers | 2 | 2,267 | 63.5 | 0.2% | 121,854 | 78.8 | 1,546 | 28.02 | 31 | 226 | 789 | 156 | 69 | 11.2 | 328 | 6 | 80 | 12 | 1 | A |
| 43 | `pro_trader` | background | axiom_users, candle_repair_owner, mint_daily_repair_pending, trader_pnl_daily, trades, system.parts | 7 | 43 | 60.7 | 0.1% | 26,603,722 | 107,922.4 | 247 | 1422.65 | 34 | 50,712 | 76,136 | 108 | 2,534 | 47.3 | 190 | 7 | 22,317 | 0 | 0 | S |
| 44 | `wt:card_position_vers` | wallet_tracker | wallet_tracker.pos_state | 2 | 15,641 | 58.9 | 0.1% | 40,432 | 22.3 | 1,813 | 3.77 | 13 | 127 | 575 | 207 | 13 | 3.8 | 9 | 12 | 14 | 0 | 0 | R, F |
| 45 | `token_completeness` | background | token_completeness | 1 | 29,207 | 56.8 | 0.1% | 36,644 | 0.3 | 36,644 | 1.95 | 7 | 19 | 48 | 142 | 5 | 3.3 | 6 | 5 | 5 | 0 | 0 | F |
| 46 | `search_mint_in` | interactive | dex_checked, holder_snapshots, mint_daily, mint_price_summary, pools, token_card, trades, wt.token_identity | 22 | 1,189 | 56.6 | 0.1% | 843,439 | 3.0 | 281,146 | 47.62 | 37 | 741 | 2,757 | 100 | 84 | 14.8 | 274 | 12 | 192 | 15 | 2 | S, M |
| 47 | `ai_pulse_window` | ai | creates, graduations, trades, system.one | 2 | 526 | 53.2 | 0.1% | 4,963,741 | 1.0 | 4,963,741 | 101.06 | 190 | 369 | 666 | 109 | 207 | 17 | 50 | 14 | 627 | 0 | 0 | S |
| 48 | `counters_reconcile` | background | mint_daily, mint_daily_backfill_ledger, mint_daily_repair_pending, trades | 8 | 1,443 | 49.3 | 0.1% | 342,007 | 1,549.1 | 221 | 34.19 | 2 | 2,890 | 4,665 | 334 | 231 | 106.3 | 1,339 | 2 | 119 | 0 | 0 | R |
| 49 | `ai_token_summary` | ai | creates, graduations, trades | 3 | 267 | 46.3 | 0.1% | 2,831,169 | 1.0 | 2,831,169 | 173.46 | 12 | 817 | 2,416 | 51 | 191 | 6.2 | 26 | 37 | 374 | 0 | 0 | S |
| 50 | `insider_graph` | background | wallet_links | 4 | 7,880 | 42.8 | 0.1% | 94,665 | 36.0 | 2,630 | 5.44 | 12 | 290 | 743 | 255 | 32 | 4.3 | 705 | 8 | 371 | 0 | 0 | F |
| 51 | `wt:quoted_trades` | wallet_tracker | trades | 4 | 6,238 | 41.6 | 0.1% | 72,410 | 5.7 | 12,704 | 6.67 | 21 | 1,051 | 2,119 | 380 | 61 | 26.2 | 214 | 5 | 10 | 176 | 176 | S |
| 52 | `terminal_completeness` | interactive | coverage | 1 | 15,872 | 40.9 | 0.1% | 41,072 | 0.6 | 41,072 | 2.58 | 5 | 15 | 57 | 107 | 7 | 3.8 | 4 | 7 | 7 | 0 | 0 | F |
| 53 | `stonkfun_backfill` | background | creates, token_card | 1 | 85 | 40.5 | 0.1% | 8,989,597 | 996.3 | 9,023 | 478.62 | 356 | 640 | 1,505 | 40 | 468 | 37.2 | 184 | 21 | 3,451 | 0 | 0 | R |
| 54 | `cohort_backfill` | background | cohorts, creates, token_card | 8 | 41,610 | 40.1 | 0.1% | 4,725 | 1.4 | 3,375 | 0.96 | 15 | 78 | 356 | 458 | 11 | 5 | 188 | 13 | 15 | 0 | 0 | F |
| 55 | `graduations_lookup` | background | graduations | 3 | 19,868 | 33.3 | 0.1% | 30,754 | 0.6 | 30,754 | 1.67 | 4 | 66 | 279 | 75 | 4 | 3.1 | 3 | 5 | 5 | 0 | 0 | F |
| 56 | `dex_checked_lookup` | background | dex_checked | 2 | 1,433 | 32.6 | 0.1% | 429,003 | 0.4 | 429,003 | 22.76 | 52 | 344 | 925 | 56 | 39 | 5.3 | 9 | 6 | 56 | 0 | 0 | F |
| 57 | `wt:span_audit_rows` | wallet_tracker | wallet_tracker.wallet_tx | 1 | 1,236 | 32.0 | 0.1% | 196,947 | 1.0 | 196,947 | 25.86 | 102 | 2,575 | 5,021 | 92 | 74 | 22.1 | 206 | 29 | 100 | 18 | 18 | R |
| 58 | `holder_meta` | background | holder_book_meta | 2 | 15,906 | 31.5 | 0.1% | 35,493 | 0.6 | 35,493 | 1.98 | 6 | 15 | 32 | 116 | 7 | 3.8 | 6 | 7 | 7 | 0 | 0 | F |
| 59 | `card_base` | background | mint_daily | 1 | 42,091 | 30.9 | 0.1% | 10,493 | 1.0 | 10,493 | 0.73 | 18 | 256 | 630 | 480 | 11 | 3.2 | 3 | 12 | 12 | 0 | 0 | F |
| 60 | `persist_probe` | writer | holder_book_meta, holder_state, token_card, trades, trades_unpriced, transfers | 14 | 1,253 | 28.0 | 0.1% | 2,701,249 | 484.3 | 5,578 | 22.33 | 17 | 147 | 428 | 47 | 38 | 4.3 | 28 | 2 | 357 | 0 | 0 |  |
| 61 | `slot_ledger` | background | ingest_breaks, slot_expected, slot_shortfall, slot_shortfall_judged, trades | 10 | 3,188 | 25.2 | 0.1% | 104,039 | 1,349.7 | 77 | 7.91 | 11 | 242 | 524 | 75 | 24 | 9.8 | 47 | 2 | 14 | 0 | 0 |  |
| 62 | `chart_1m` | interactive | candles_1m, candles_usd_1m, ingest_pins | 45 | 37,133 | 25.1 | 0.1% | 4,742 | 17.3 | 274 | 0.68 | 19 | 99 | 253 | 446 | 12 | 3.8 | 38 | 5 | 5 | 0 | 0 | A |
| 63 | `(none) trenchers` | none | _table_function.values, ops.ch_query_shapes_hourly, ops.ch_scoreboard_daily, ops.ch_scoreboard_reads_hourly, candles_1m, trades, system.one, wallet_tracker.wallet_card | 25 | 102 | 24.5 | 0.1% | 1,387,680 | 1.5 | 925,120 | 238.8 | 3 | 34 | 30,077 | 61 | 599 | 17.7 | 1,413 | 1 | 444 | 0 | 0 |  |
| 64 | `trader_funders` | interactive | wallet_links | 2 | 2,746 | 18.9 | 0.0% | 111,580 | 71.0 | 1,572 | 6.89 | 35 | 140 | 275 | 135 | 49 | 5.4 | 11 | 7 | 439 | 16 | 0 | F |
| 65 | `holder_book` | background | holder_book_meta, holder_state, holder_walk_cursor, system.one | 4 | 2,021 | 18.7 | 0.0% | 165,027 | 7.7 | 21,432 | 9.24 | 15 | 207 | 797 | 24 | 12 | 3.5 | 30 | 14 | 22 | 0 | 0 |  |
| 66 | `top_traders` | interactive | trades | 4 | 18 | 18.5 | 0.0% | 14,008,221 | 190.0 | 73,727 | 1045.9 | 981 | 8,119 | 8,495 | 30 | 1,692 | 17.3 | 107 | 171 | 3,579 | 3 | 3 | S |
| 67 | `chart_from_trades` | interactive | trades | 12 | 950 | 11.8 | 0.0% | 183,280 | 12.4 | 14,781 | 12.4 | 119 | 955 | 1,314 | 48 | 50 | 8.8 | 49 | 3 | 25 | 0 | 0 | S |
| 68 | `window_backfill` | background | trades | 1 | 27 | 11.1 | 0.0% | 1,731,218 | 1,492,355.5 | 1 | 417.76 | 1,834 | 3,885 | 6,201 | 40 | 1,498 | 64 | 204 | 2 | 228 | 0 | 0 |  |
| 69 | `holder_state_owners` | background | holder_state | 4 | 1,112 | 10.9 | 0.0% | 123,060 | 744.0 | 165 | 9.82 | 66 | 974 | 1,405 | 20 | 18 | 4.6 | 217 | 14 | 16 | 12 | 2 |  |
| 70 | `api_kol_day_increment` | background | trades | 2 | 315 | 10.7 | 0.0% | 404,193 | 21.9 | 18,456 | 34.1 | 21 | 193 | 279 | 12 | 39 | 6.5 | 16 | 6 | 56 | 0 | 0 |  |
| 71 | `wt_fills_read` | interactive | wt.fills | 1 | 56 | 10.0 | 0.0% | 2,025,112 | 23,547.8 | 86 | 177.48 | 2,747 | 8,001 | 8,026 | 43 | 767 | 51.5 | 105 | 1242 | 1,252 | 4 | 3 |  |
| 72 | `wt:activity_page` | wallet_tracker | wallet_tracker.wallet_tx | 1 | 79 | 9.2 | 0.0% | 315,432 | 366.7 | 860 | 117.14 | 2,014 | 4,090 | 4,246 | 42 | 537 | 126.4 | 1,065 | 30 | 314 | 15 | 15 |  |
| 73 | `wt:activity_page_after` | wallet_tracker | wallet_tracker.wallet_tx | 1 | 84 | 8.3 | 0.0% | 267,197 | 671.7 | 398 | 98.93 | 424 | 1,512 | 2,549 | 36 | 425 | 119.8 | 546 | 30 | 121 | 0 | 0 |  |
| 74 | `terminal_resync` | background | ingest_breaks | 1 | 1,441 | 7.9 | 0.0% | 183,180 | 0.0 | 183,180 | 5.5 | 20 | 142 | 399 | 24 | 17 | 8.7 | 9 | 2 | 24 | 0 | 0 |  |
| 75 | `creates_lookup` | background | creates, creates_mint_genesis | 6 | 1,934 | 7.7 | 0.0% | 73,257 | 0.8 | 73,257 | 3.97 | 9 | 65 | 338 | 14 | 7 | 3.2 | 8 | 11 | 11 | 0 | 0 | F |
| 76 | `ath_daily_high_read` | background | mint_daily, mint_price_summary | 2 | 1,794 | 7.6 | 0.0% | 67,251 | 8.5 | 7,912 | 4.25 | 7 | 179 | 436 | 28 | 16 | 3.8 | 34 | 13 | 96 | 0 | 0 |  |
| 77 | `terminal_first_fill` | interactive | mint_first_fill, mint_price_summary | 1 | 4,713 | 7.3 | 0.0% | 19,335 | 1.0 | 19,335 | 1.54 | 19 | 61 | 99 | 45 | 9 | 5.1 | 17 | 14 | 14 | 0 | 0 |  |
| 78 | `counters_rebuild` | background | trades | 3 | 4 | 6.5 | 0.0% | 12,835,547 | 0.8 | 12,835,547 | 1435.43 | 1,147 | 46,610 | 60,006 | 10 | 2,284 | 34.9 | 136 | 107 | 13,977 | 1 | 1 | S, R |
| 79 | `token_card_hydrate` | background | token_card | 2 | 5 | 6.4 | 0.0% | 4,161,763 | 2,093,083.3 | 2 | 1205.07 | 9,846 | 24,624 | 38,719 | 61 | 11,403 | 858.4 | 1,893 | 13 | 5,889 | 0 | 0 |  |
| 80 | `adhoc_wt02` | ops | ops.ch_query_shapes_hourly, wallet_tracker.raw_tx, wallet_tracker.sol_usd_minute, wallet_tracker.wallet_tx | 9 | 162 | 6.3 | 0.0% | 213,091 | 1.0 | 213,091 | 38.87 | 51 | 260 | 478 | 21 | 130 | 28.7 | 116 | 29 | 87 | 0 | 0 |  |
| 81 | `quarantine_replay` | background | trades_unpriced | 2 | 289 | 5.8 | 0.0% | 586,136 | 859.3 | 682 | 20.02 | 60 | 301 | 1,045 | 11 | 38 | 3.7 | 8 | 4 | 577 | 0 | 0 |  |
| 82 | `sol_usd_history` | background | quote_price_log | 1 | 1,659 | 5.8 | 0.0% | 220,611 | 34.3 | 6,432 | 3.51 | 7 | 158 | 542 | 13 | 8 | 3.1 | 4 | 4 | 30 | 0 | 0 |  |
| 83 | `wt:armed_set` | wallet_tracker | wallet_tracker.armed_log | 1 | 6,078 | 5.0 | 0.0% | 10,766 | 10,637.8 | 1 | 0.83 | 38 | 474 | 865 | 140 | 23 | 19.4 | 20 | 3 | 4 | 0 | 0 |  |
| 84 | `wt:sol_usd_minute_range` | wallet_tracker | wallet_tracker.sol_usd_minute | 1 | 41,774 | 4.7 | 0.0% | 1,748 | 145.4 | 12 | 0.11 | 3 | 13 | 244 | 133 | 3 | 3.5 | 13 | 1 | 1 | 0 | 0 |  |
| 85 | `reserves_lookup` | background | trades | 4 | 73 | 4.6 | 0.0% | 1,102,837 | 9.4 | 117,323 | 62.57 | 38 | 6,179 | 37,168 | 19 | 262 | 63.2 | 3,618 | 16 | 592 | 0 | 0 | S |
| 86 | `wt:fold_wallet_tx_tail` | wallet_tracker | wallet_tracker.wallet_tx | 1 | 207 | 4.3 | 0.0% | 59,011 | 14.3 | 4,127 | 20.97 | 94 | 168 | 265 | 33 | 161 | 48.8 | 55 | 31 | 31 | 0 | 0 |  |
| 87 | `terminal_holder_fanout` | interactive | transfers | 67 | 1,046 | 3.8 | 0.0% | 30,937 | 12.4 | 2,495 | 3.61 | 28 | 96 | 165 | 34 | 33 | 7.7 | 38 | 10 | 16 | 2 | 0 |  |
| 88 | `wt:fold_legs_tail` | wallet_tracker | wallet_tracker.legs | 1 | 207 | 3.2 | 0.0% | 44,969 | 12.2 | 3,686 | 15.24 | 47 | 79 | 117 | 16 | 76 | 32.9 | 43 | 24 | 24 | 0 | 0 |  |
| 89 | `pool_inventory_seed` | background | creates, pools | 2 | 5 | 3.1 | 0.0% | 10,315,595 | 434,875.2 | 24 | 580.62 | 4,219 | 8,400 | 14,408 | 18 | 3,387 | 2080.7 | 2,081 | 23 | 1,294 | 0 | 0 |  |
| 90 | `trader_pnl_check` | background | mint_daily_repair_pending, trader_pnl_daily, trader_pnl_fp, trades | 5 | 296 | 2.9 | 0.0% | 524,268 | 261.6 | 2,004 | 9.88 | 3 | 20 | 461 | 5 | 16 | 6.6 | 189 | 2 | 71 | 0 | 0 |  |
| 91 | `gap_heal` | background | ingest_breaks, watermark | 3 | 269 | 2.8 | 0.0% | 43,048 | 0.7 | 43,048 | 10.34 | 18 | 185 | 446 | 4 | 14 | 16.7 | 20 | 4 | 8 | 0 | 0 |  |
| 92 | `holder_book_read` | interactive | holder_book | 1 | 768 | 2.6 | 0.0% | 51,378 | 9.9 | 5,190 | 3.43 | 4 | 129 | 818 | 4 | 5 | 3.4 | 15 | 2 | 7 | 0 | 0 |  |
| 93 | `wt:card_buckets` | wallet_tracker | wallet_tracker.wallet_bucket | 2 | 40 | 2.5 | 0.0% | 67,565 | 472.7 | 143 | 63.02 | 105 | 1,061 | 2,308 | 4 | 111 | 169.5 | 208 | 10 | 10 | 0 | 0 |  |
| 94 | `dev_ratio` | background | creates, graduations | 5 | 12 | 2.5 | 0.0% | 3,238,445 | 1,558,852.2 | 2 | 202.71 | 409 | 46,490 | 62,201 | 33 | 2,728 | 303.4 | 1,462 | 12 | 402 | 0 | 0 |  |
| 95 | `pool_topology` | background | pools, trades | 4 | 11 | 2.3 | 0.0% | 3,211,111 | 1,003.9 | 3,199 | 212.88 | 1,490 | 9,691 | 12,078 | 3 | 237 | 13.1 | 38 | 10 | 418 | 0 | 0 |  |
| 96 | `ai_token_traders` | ai | cohorts, trades | 3 | 6 | 2.0 | 0.0% | 5,499,086 | 8.3 | 662,540 | 359.04 | 300 | 2,205 | 3,286 | 2 | 396 | 8.6 | 16 | 69 | 725 | 0 | 0 |  |
| 97 | `known_mints_seed` | background | creates, creates_provisional, token_card | 1 | 3 | 1.8 | 0.0% | 12,604,682 | 12,604,681.6 | 1 | 673.22 | 6,656 | 8,157 | 8,559 | 4 | 1,665 | 15.2 | 16 | 28 | 6,706 | 0 | 0 |  |
| 98 | `wt:activity_legs` | wallet_tracker | wallet_tracker.legs | 1 | 109 | 1.6 | 0.0% | 43,999 | 601.3 | 73 | 14.93 | 120 | 598 | 818 | 10 | 92 | 41.1 | 68 | 23 | 24 | 0 | 0 |  |
| 99 | `zero_exact_verify` | background | mint_daily_repair_pending, trades | 5 | 293 | 1.5 | 0.0% | 80,537 | 1.2 | 67,114 | 5.04 | 3 | 56 | 232 | 2 | 7 | 3.2 | 24 | 2 | 12 | 0 | 0 |  |
| 100 | `holder_book_meta_lookup` | background | holder_book_meta | 1 | 788 | 1.5 | 0.0% | 32,040 | 0.2 | 32,040 | 1.87 | 42 | 480 | 803 | 5 | 6 | 3.1 | 7 | 5 | 5 | 12 | 0 |  |
| 101 | `transfers_backfill` | background | creates, transfers_backfill_capped, transfers_backfill_cursor | 3 | 8 | 1.2 | 0.0% | 2,206,406 | 1.9 | 1,161,266 | 154.64 | 80 | 19,366 | 22,964 | 3 | 417 | 12.4 | 35 | 5 | 273 | 0 | 0 |  |
| 102 | `ai_migrations` | ai | graduations | 1 | 265 | 1.2 | 0.0% | 508,598 | 18.5 | 27,492 | 4.68 | 12 | 24 | 44 | 5 | 17 | 4.6 | 6 | 7 | 67 | 0 | 0 |  |
| 103 | `liquidity_events` | interactive | liquidity_events | 1 | 357 | 1.1 | 0.0% | 10,192 | 2.9 | 3,514 | 3.14 | 7 | 24 | 52 | 2 | 7 | 6.2 | 14 | 2 | 2 | 0 | 0 |  |
| 104 | `api_created_mints` | interactive | creates | 1 | 8 | 1.1 | 0.0% | 1,746,556 | 370.6 | 4,713 | 148.81 | 40 | 774 | 1,644 | 1 | 181 | 5.7 | 61 | 18 | 218 | 0 | 0 |  |
| 105 | `ath_daily_high_fold` | background | mint_daily_repair_pending | 1 | 3,178 | 0.9 | 0.0% | 5,090 | 518.0 | 10 | 0.29 | 3 | 44 | 203 | 10 | 3 | 3.1 | 3 | 2 | 2 | 0 | 0 |  |
| 106 | `unattributed` | background | ops.ch_scoreboard_daily, ops.ch_scoreboard_events_hourly, ops.ch_scoreboard_reads_hourly, ops.ch_storage_snapshot, mint_daily_repair_pending | 9 | 4,770 | 0.8 | 0.0% | 3,940 | 3.2 | 1,231 | 0.16 | 4 | 41 | 156 | 19 | 4 | 3.7 | 17 | 2 | 2 | 0 | 0 |  |
| 107 | `creates_lookup` | interactive | creates, creates_provisional | 2 | 192 | 0.8 | 0.0% | 73,356 | 0.9 | 73,356 | 4.15 | 10 | 26 | 55 | 2 | 10 | 4.2 | 9 | 11 | 11 | 0 | 0 | F |
| 108 | `ops_burn_ledger` | ops | ops.query_burn_hourly, ops.resource_pressure_hourly | 8 | 809 | 0.7 | 0.0% | 64,711 | 182.2 | 355 | 0.85 | 16 | 105 | 335 | 8 | 10 | 6.4 | 9 | 4 | 12 | 0 | 0 |  |
| 109 | `trader_pnl_rebuild` | background | mint_daily_repair_pending | 1 | 2,875 | 0.7 | 0.0% | 4,460 | 540.0 | 8 | 0.24 | 2 | 7 | 13 | 9 | 3 | 4.2 | 5 | 2 | 2 | 0 | 0 |  |
| 110 | `restart_gap` | background | ingest_breaks, trades, watermark | 5 | 2,896 | 0.5 | 0.0% | 6,380 | 1.0 | 6,380 | 0.17 | 3 | 51 | 220 | 8 | 3 | 3.1 | 3 | 2 | 2 | 0 | 0 |  |
| 111 | `wt:armed_over` | wallet_tracker | wallet_tracker.armed_log | 1 | 573 | 0.5 | 0.0% | 10,829 | 5,241.2 | 2 | 0.82 | 13 | 198 | 508 | 6 | 10 | 7.2 | 8 | 1 | 2 | 0 | 0 |  |
| 112 | `chart_day_bounds` | interactive | candles_1m_day_high | 1 | 4,174 | 0.5 | 0.0% | 2,089 | 3.8 | 550 | 0.11 | 5 | 19 | 46 | 24 | 6 | 3.7 | 6 | 9 | 9 | 0 | 0 |  |
| 113 | `wt:ckpt_assets` | wallet_tracker | system.one, wallet_tracker.pos_ckpt | 2 | 178 | 0.4 | 0.0% | 2,218 | 2.6 | 853 | 2.25 | 10 | 20 | 27 | 2 | 12 | 16.5 | 25 | 5 | 9 | 0 | 0 |  |
| 114 | `dedupbench_minmax_20260928` | none | trades | 1 | 0 | 0.4 | 0.0% | 20,365,983 | 1.0 | 20,365,983 | 2399.12 | 9,306 | 9,306 | 9,306 | 1 | 7,308 | 1336.6 | 1,337 | 7 | 2,601 | 0 | 0 |  |
| 115 | `wt:candle_marks_latest` | wallet_tracker | candles_1m_last_close | 2 | 16 | 0.4 | 0.0% | 297,512 | 218.5 | 1,362 | 23.6 | 188 | 1,021 | 1,175 | 2 | 122 | 11.5 | 38 | 10 | 1,203 | 1 | 1 |  |
| 116 | `dedupbench_arr_20260928` | none | trades | 1 | 0 | 0.4 | 0.0% | 20,365,983 | 1.0 | 20,365,983 | 2399.12 | 15,407 | 15,407 | 15,407 | 2 | 13,332 | 1393 | 1,393 | 7 | 2,601 | 0 | 0 |  |
| 117 | `(none) grafana_ro` | none | ops.ch_query_shapes, ops.ch_query_shapes_hourly, ops.query_burn_hourly, system.one | 20 | 21 | 0.4 | 0.0% | 105,303 | 29.4 | 3,582 | 19.4 | 6 | 204 | 290 | 1 | 36 | 49 | 743 | 4 | 16 | 0 | 0 |  |
| 118 | `wt:candle_marks_last` | wallet_tracker | candles_1m | 2 | 244 | 0.3 | 0.0% | 19,983 | 1.0 | 19,983 | 1.16 | 12 | 53 | 102 | 2 | 8 | 3.7 | 5 | 9 | 21 | 0 | 0 |  |
| 119 | `tokens_batch_cold` | interactive | candles_1m, holder_snapshots, mint_price_summary, token_card | 66 | 79 | 0.3 | 0.0% | 38,850 | 10.7 | 3,631 | 3.37 | 18 | 128 | 231 | 2 | 27 | 5.4 | 19 | 9 | 66 | 0 | 0 |  |
| 120 | `counters_bound_shadow` | background | trades | 1 | 7 | 0.2 | 0.0% | 657,236 | 1.0 | 657,236 | 34.77 | 5 | 111 | 3,053 | 0 | 35 | 3.5 | 17 | 8 | 84 | 0 | 0 |  |
| 121 | `wt:ckpt_torn_positions` | wallet_tracker | wallet_tracker.pos_state | 1 | 20 | 0.2 | 0.0% | 92,808 | 0.0 | 92,808 | 8.14 | 12 | 20 | 26 | 0 | 17 | 3.2 | 3 | 12 | 31 | 0 | 0 |  |
| 122 | `mint_daily_counters` | interactive | mint_daily | 2 | 174 | 0.2 | 0.0% | 21,888 | 1.9 | 11,520 | 1.21 | 37 | 150 | 312 | 2 | 9 | 3.7 | 6 | 13 | 24 | 1 | 0 | F |
| 123 | `wt:epoch_check` | wallet_tracker | wallet_tracker.writer_epochs | 1 | 8,637 | 0.2 | 0.0% | 407 | 1.0 | 407 | 0.02 | 2 | 6 | 15 | 19 | 2 | 3.1 | 3 | 1 | 1 | 0 | 0 |  |
| 124 | `recount` | background | trades | 3 | 2 | 0.2 | 0.0% | 4,011,045 | 9,811.5 | 409 | 65.47 | 82 | 367 | 374 | 0 | 120 | 27 | 97 | 1 | 529 | 0 | 0 |  |
| 125 | `ath_candle_day_high` | background | mint_daily_repair_pending | 1 | 431 | 0.2 | 0.0% | 6,715 | 2.0 | 3,358 | 0.42 | 3 | 41 | 152 | 1 | 3 | 3.1 | 3 | 2 | 2 | 0 | 0 |  |
| 126 | `gate_screen` | background | mint_daily_backfill_ledger, mint_daily_repair_pending, system.one, system.parts | 4 | 1,288 | 0.2 | 0.0% | 3,231 | 112.4 | 29 | 0.15 | 4 | 13 | 45 | 5 | 4 | 3.9 | 5 | 2 | 2 | 0 | 0 |  |
| 127 | `tre10671-q13-script-cand20` | none | creates | 1 | 0 | 0.1 | 0.0% | 6,682,841 | 20.0 | 334,142 | 428.09 | 331 | 331 | 331 | 0 | 625 | 9 | 9 | 14 | 825 | 0 | 0 |  |
| 128 | `tre10671-q3-script-full` | none | creates, token_card | 1 | 0 | 0.1 | 0.0% | 9,067,992 | 50.0 | 181,360 | 529.04 | 513 | 513 | 513 | 0 | 548 | 11 | 11 | 59 | 1,488 | 0 | 0 |  |
| 129 | `wt:wallet_created_mints` | wallet_tracker | wallet_tracker.wallet_tx | 1 | 3 | 0.1 | 0.0% | 203,832 | 380.3 | 536 | 37.32 | 170 | 679 | 714 | 0 | 150 | 24.6 | 60 | 30 | 91 | 0 | 0 |  |
| 130 | `trades_recent_slots` | background | trades | 2 | 9 | 0.1 | 0.0% | 26,543 | 18,355.0 | 1 | 9.4 | 86 | 344 | 663 | 1 | 63 | 28.1 | 59 | 3 | 5 | 0 | 0 |  |
| 131 | `chart_carry_close` | interactive | candles_1s | 1 | 3 | 0.1 | 0.0% | 854,762 | 0.0 | 854,762 | 45.31 | 80 | 144 | 209 | 0 | 68 | 4.8 | 5 | 114 | 114 | 0 | 0 |  |
| 132 | `tre10671-q9-listA-identity10` | none | creates | 1 | 0 | 0.1 | 0.0% | 6,483,925 | 1.0 | 6,483,925 | 502.33 | 352 | 352 | 352 | 0 | 465 | 16.9 | 17 | 39 | 809 | 0 | 0 |  |
| 133 | `global_fees_fold` | background | ingest_pins, mint_daily_repair_pending, trades | 2 | 141 | 0.1 | 0.0% | 18,134 | 37.0 | 490 | 0.64 | 4 | 104 | 432 | 1 | 4 | 3.6 | 21 | 2 | 89 | 0 | 0 |  |
| 134 | `tre10671-q7-script-createdmints30d` | none | creates | 1 | 0 | 0.1 | 0.0% | 6,861,297 | 100.0 | 68,613 | 489.37 | 467 | 467 | 467 | 0 | 648 | 18.3 | 18 | 23 | 847 | 0 | 0 |  |
| 135 | `candle_last_close` | background | mint_daily_repair_pending | 1 | 145 | 0.1 | 0.0% | 6,718 | 1.0 | 6,718 | 0.42 | 3 | 57 | 194 | 0 | 3 | 3.1 | 3 | 2 | 2 | 0 | 0 |  |
| 136 | `tre10671-q12-listA-mayhemslot10` | none | creates, trades | 1 | 0 | 0.1 | 0.0% | 10,596,578 | 199.0 | 53,249 | 824.67 | 854 | 854 | 854 | 0 | 1,166 | 19.6 | 20 | 48 | 1,321 | 0 | 0 |  |
| 137 | `tre10671-q10-listA-mayhem10` | none | creates, trades | 1 | 0 | 0.1 | 0.0% | 6,647,433 | 1.0 | 6,647,433 | 569.64 | 381 | 381 | 381 | 0 | 722 | 21.7 | 22 | 36 | 831 | 0 | 0 |  |
| 138 | `shed_redrive` | background | shed_ranges, trades | 5 | 80 | 0.1 | 0.0% | 35,700 | 14.2 | 2,514 | 0.93 | 29 | 244 | 390 | 2 | 21 | 11.9 | 21 | 5 | 5 | 0 | 0 |  |
| 139 | `wt:candle_marks_on_days` | wallet_tracker | candles_1m | 3 | 11 | 0.0 | 0.0% | 20,558 | 4.7 | 4,374 | 1.58 | 20 | 50 | 104 | 0 | 13 | 4.3 | 5 | 5 | 20 | 0 | 0 |  |
| 140 | `adhoc_wt_raw_tx_wallet` | ops | ops.ch_query_shapes_hourly | 4 | 1 | 0.0 | 0.0% | 640,546 | 7.8 | 82,121 | 9.93 | 46 | 72 | 74 | 0 | 26 | 0.5 | 2 | 6 | 81 | 0 | 0 |  |
| 141 | `tre10671-q4-quiet-full` | none | creates, token_card | 1 | 0 | 0.0 | 0.0% | 4,328,099 | 45.0 | 96,180 | 272.15 | 437 | 437 | 437 | 0 | 336 | 9.5 | 9 | 57 | 873 | 0 | 0 |  |
| 142 | `confirmed_gate_audit` | background | trade_key_breaks | 2 | 5 | 0.0 | 0.0% | 10,117 | 16.6 | 609 | 0.12 | 10 | 135 | 168 | 0 | 3 | 3.2 | 3 | 2 | 3 | 0 | 0 |  |
| 143 | `adhoc_wt_foldpages` | ops | ops.ch_query_shapes_hourly, wallet_tracker.wallet_tx | 5 | 1 | 0.0 | 0.0% | 370,950 | 11.4 | 32,539 | 35.55 | 11 | 168 | 198 | 0 | 99 | 29.7 | 147 | 8 | 121 | 0 | 0 |  |
| 144 | `min_max_slot` | background | trades | 1 | 16 | 0.0 | 0.0% | 1,758 | 1.0 | 1,758 | 0.07 | 5 | 8 | 9 | 0 | 5 | 4.2 | 4 | 0 | 0 | 0 | 0 |  |
| 145 | `(none) wt_api` | none | wallet_tracker.gap_log | 3 | 0 | 0.0 | 0.0% | 60 | 7.7 | 8 | 0 | 9 | 12 | 12 | 0 | 3 | 3.1 | 3 | 3 | 3 | 0 | 0 |  |
| 146 | `terminal_first_candle` | interactive | mint_price_summary | 1 | 52 | 0.0 | 0.0% | 1,969 | 1.0 | 1,969 | 0.11 | 3 | 12 | 36 | 0 | 4 | 4.3 | 5 | 8 | 8 | 0 | 0 |  |
| 147 | `wt:coverage_gaps` | wallet_tracker | wallet_tracker.gap_log | 2 | 118 | 0.0 | 0.0% | 64 | 2.6 | 25 | 0 | 6 | 45 | 110 | 1 | 4 | 3.1 | 3 | 1 | 1 | 0 | 0 |  |
| 148 | `tre10671-q15-script-card20-literal` | none | token_card | 1 | 0 | 0.0 | 0.0% | 189,174 | 20.0 | 9,459 | 13.39 | 17 | 17 | 17 | 0 | 36 | 5.4 | 5 | 12 | 186 | 0 | 0 |  |
| 149 | `tre10674-cards-sub` | none | creates, token_card | 1 | 0 | 0.0 | 0.0% | 1,512,808 | 1.0 | 1,512,808 | 122.88 | 142 | 142 | 142 | 0 | 158 | 11.1 | 11 | 26 | 900 | 0 | 0 |  |
| 150 | `schema_boot` | writer | ingest_pins, trades | 2 | 93 | 0.0 | 0.0% | 98 | 1.0 | 98 | 0 | 1 | 4 | 6 | 0 | 2 | 4.2 | 4 | 1 | 1 | 0 | 0 |  |
| 151 | `tre10671-q14-script-mayhem20-literal` | none | trades | 1 | 0 | 0.0 | 0.0% | 146,966 | 20.0 | 7,348 | 12.66 | 51 | 51 | 51 | 0 | 32 | 4.5 | 5 | 2 | 18 | 0 | 0 |  |
| 152 | `adhoc_wt01_probe2` | none | wallet_tracker.wallet_card | 1 | 0 | 0.0 | 0.0% | 3,658 | 1.0 | 3,658 | 0.2 | 3 | 3 | 3 | 0 | 3 | 0.1 | 0 | 1 | 1 | 0 | 0 |  |
| 153 | `tre10674-cards100` | none | token_card | 1 | 0 | 0.0 | 0.0% | 777,577 | 1.0 | 777,577 | 54.25 | 64 | 64 | 64 | 0 | 107 | 4.8 | 5 | 14 | 762 | 0 | 0 |  |
| 154 | `wt:candle_day_high_complete` | wallet_tracker | mint_daily_repair_pending, system.tables | 1 | 9 | 0.0 | 0.0% | 7,855 | 1.0 | 7,855 | 0.51 | 8 | 80 | 143 | 0 | 7 | 7.5 | 8 | 2 | 2 | 0 | 0 |  |
| 155 | `mint_daily_backfill` | background | mint_daily_backfill_ledger | 1 | 3 | 0.0 | 0.0% | 895 | 448.0 | 2 | 0.01 | 12 | 34 | 36 | 0 | 2 | 5.3 | 5 | 2 | 2 | 0 | 0 |  |
| 156 | `card_base_probe` | background | mint_daily | 2 | 3 | 0.0 | 0.0% | 12,397 | 0.0 | 12,397 | 0.66 | 6 | 251 | 1,004 | 0 | 6 | 3.1 | 3 | 14 | 15 | 0 | 0 |  |
| 157 | `wt_coverage` | interactive | wt.wallet_coverage | 1 | 148 | 0.0 | 0.0% | 234 | 0.5 | 234 | 0.03 | 5 | 38 | 84 | 1 | 4 | 3.1 | 3 | 1 | 1 | 0 | 0 |  |
| 158 | `live_frontier` | background | watermark | 1 | 3 | 0.0 | 0.0% | 3 | 1.0 | 3 | 0 | 74 | 247 | 374 | 0 | 2 | 3.1 | 3 | 2 | 2 | 0 | 0 |  |
| 159 | `tre10674-mayhem-share` | none | trades | 1 | 0 | 0.0 | 0.0% | 1,339,105 | 1.0 | 1,339,105 | 69.61 | 74 | 74 | 74 | 0 | 89 | 4.3 | 4 | 9 | 176 | 0 | 0 |  |
| 160 | `tre10674-cand20-d100` | none | creates | 1 | 0 | 0.0 | 0.0% | 1,134,432 | 1.0 | 1,134,432 | 129 | 259 | 259 | 259 | 0 | 155 | 11.8 | 12 | 12 | 143 | 0 | 0 |  |
| 161 | `schema_gate` | background | mint_daily_repair_pending | 2 | 118 | 0.0 | 0.0% | 4,474 | 1.0 | 4,474 | 0.25 | 2 | 7 | 15 | 0 | 3 | 4.2 | 4 | 2 | 2 | 0 | 0 |  |
| 162 | `wt:candle_marks_newest_day` | wallet_tracker | candles_1m_day_high | 2 | 18 | 0.0 | 0.0% | 7,469 | 3.2 | 2,334 | 0.41 | 12 | 46 | 52 | 0 | 8 | 3.9 | 4 | 9 | 30 | 0 | 0 |  |
| 163 | `schema_gate` | writer | schema_fingerprint | 1 | 4 | 0.0 | 0.0% | 1 | 1.0 | 1 | 0 | 2 | 10 | 16 | 0 | 3 | 4.2 | 4 | 1 | 1 | 0 | 0 |  |
| 164 | `tre10671-q11-listA-card10` | none | creates, token_card | 1 | 0 | 0.0 | 0.0% | 2,481,919 | 200.0 | 12,410 | 230.45 | 164 | 164 | 164 | 0 | 272 | 15.7 | 16 | 24 | 1,369 | 0 | 0 |  |
| 165 | `tre10671-q6-script-card50` | none | creates, token_card | 1 | 0 | 0.0 | 0.0% | 604,547 | 50.0 | 12,091 | 45.86 | 210 | 210 | 210 | 0 | 83 | 5.1 | 5 | 25 | 443 | 0 | 0 |  |
| 166 | `wt:copy_outbox_recent` | wallet_tracker | wallet_tracker.copy_outbox | 1 | 3 | 0.0 | 0.0% | 1,854 | 3.1 | 598 | 0.33 | 2 | 11 | 16 | 0 | 4 | 3.9 | 17 | 1 | 2 | 0 | 0 |  |
| 167 | `tre10671-q1-quiet-proj` | none | creates | 1 | 0 | 0.0 | 0.0% | 83,705 | 45.0 | 1,860 | 9.53 | 28 | 28 | 28 | 0 | 19 | 4.3 | 4 | 10 | 11 | 0 | 0 |  |
| 168 | `wt:card_coverage` | wallet_tracker | wallet_tracker.wallet_card_coverage | 1 | 1,116 | 0.0 | 0.0% | 0 | 0.0 | 0 | 0 | 1 | 8 | 14 | 2 | 1 | 3.1 | 3 | 0 | 0 | 0 | 0 |  |
| 169 | `wt_transfers_read` | interactive | wt.fills | 1 | 0 | 0.0 | 0.0% | 2,225,854 | 50.0 | 44,517 | 154.45 | 2,250 | 2,250 | 2,250 | 0 | 602 | 70.1 | 70 | 1389 | 1,398 | 0 | 0 |  |
| 170 | `tre10671-q5-script-identity50` | none | creates | 1 | 0 | 0.0 | 0.0% | 2,104,706 | 50.0 | 42,094 | 124.93 | 179 | 179 | 179 | 0 | 115 | 8.9 | 9 | 23 | 263 | 0 | 0 |  |
| 171 | `tre10671-q17-listC-cand10` | none | creates | 1 | 0 | 0.0 | 0.0% | 956,869 | 20.0 | 47,843 | 108.96 | 279 | 279 | 279 | 0 | 146 | 15.7 | 16 | 10 | 119 | 0 | 0 |  |
| 172 | `adhoc_wt_fullhist` | ops | wallet_tracker.armed_log | 2 | 0 | 0.0 | 0.0% | 10,724 | 5,280.0 | 2 | 0.81 | 8 | 9 | 9 | 0 | 9 | 5 | 5 | 3 | 4 | 0 | 0 |  |
| 173 | `adhoc_read_volume` | ops | ops.ch_query_shapes_hourly | 2 | 0 | 0.0 | 0.0% | 102,180 | 33.5 | 3,050 | 2.33 | 22 | 36 | 37 | 0 | 15 | 0.3 | 0 | 3 | 12 | 0 | 0 |  |
| 174 | `adhoc_wt_version_probe` | ops | wallet_tracker.wallet_card | 1 | 0 | 0.0 | 0.0% | 3,646 | 0.0 | 3,646 | 0.2 | 3 | 3 | 3 | 0 | 4 | 0.1 | 0 | 2 | 2 | 0 | 0 |  |
| 175 | `tre10671-q2-script-proj` | none | creates | 1 | 0 | 0.0 | 0.0% | 178,506 | 50.0 | 3,570 | 20.17 | 20 | 20 | 20 | 0 | 24 | 4.8 | 5 | 10 | 23 | 0 | 0 |  |
| 176 | `tre10671-q8-listA-cand10` | none | creates | 1 | 0 | 0.0 | 0.0% | 1,242,540 | 20.0 | 62,127 | 141.29 | 246 | 246 | 246 | 0 | 189 | 15.8 | 16 | 12 | 157 | 0 | 0 |  |
| 177 | `adhoc_wt_map` | ops | ops.ch_query_shapes_hourly | 1 | 0 | 0.0 | 0.0% | 104,155 | 42.0 | 2,480 | 1.46 | 9 | 9 | 9 | 0 | 10 | 0.1 | 0 | 3 | 13 | 0 | 0 |  |
| 178 | `wt:epoch_claim` | wallet_tracker | wallet_tracker.writer_epochs | 1 | 9 | 0.0 | 0.0% | 405 | 1.0 | 405 | 0 | 8 | 192 | 294 | 0 | 2 | 3.1 | 3 | 1 | 1 | 0 | 0 |  |
| 179 | `terminal_token_anchor` | interactive | candles_1m, candles_1m_last_close, mint_daily, system.one | 1 | 0 | 0.0 | 0.0% | 95,026 | 1.0 | 95,026 | 5.24 | 46 | 96 | 100 | 0 | 49 | 5.5 | 6 | 109 | 109 | 0 | 0 |  |
| 180 | `tre10674-cand1-before` | none | creates | 1 | 0 | 0.0 | 0.0% | 173,178 | 1.0 | 173,178 | 19.57 | 33 | 33 | 33 | 0 | 24 | 4.4 | 4 | 9 | 22 | 0 | 0 |  |
| 181 | `wt:candle_last_close_complete` | wallet_tracker | mint_daily_repair_pending, system.tables | 1 | 10 | 0.0 | 0.0% | 7,647 | 1.0 | 7,647 | 0.49 | 9 | 92 | 240 | 0 | 7 | 7.5 | 8 | 2 | 2 | 0 | 0 |  |
| 182 | `api_last_trade_price` | interactive | candles_1m_last_close | 2 | 4 | 0.0 | 0.0% | 13,636 | 5.8 | 2,351 | 0.89 | 16 | 52 | 56 | 0 | 13 | 4.3 | 4 | 11 | 54 | 0 | 0 |  |
| 183 | `tre10674-mayhem100-sidecheck` | none | trades | 1 | 0 | 0.0 | 0.0% | 811,227 | 1.0 | 811,227 | 38.22 | 147 | 147 | 147 | 0 | 85 | 5.6 | 6 | 7 | 102 | 0 | 0 |  |
| 184 | `wt:read_watermarks` | wallet_tracker | wallet_tracker.watermarks | 1 | 673 | 0.0 | 0.0% | 145 | 143.0 | 1 | 0 | 2 | 8 | 19 | 2 | 2 | 3.1 | 3 | 3 | 3 | 0 | 0 |  |
| 185 | `tre10671-q16-listA-mayhem200-once` | none | creates, token_card, trades | 1 | 0 | 0.0 | 0.0% | 3,910,825 | 1.0 | 3,910,825 | 280.6 | 404 | 404 | 404 | 0 | 346 | 19.9 | 20 | 34 | 1,552 | 0 | 0 |  |
| 186 | `schema_gate` | interactive | token_card | 1 | 2 | 0.0 | 0.0% | 0 | 0.0 | 0 | 0 | 5 | 52 | 70 | 0 | 2 | 3.2 | 3 | 12 | 5,914 | 0 | 0 |  |
| 187 | `adhoc_wt_verify` | ops | ops.ch_query_shapes_hourly | 1 | 0 | 0.0 | 0.0% | 235,308 | 13.0 | 18,101 | 5.64 | 10 | 10 | 10 | 0 | 16 | 1.1 | 1 | 5 | 30 | 0 | 0 |  |
| 188 | `wt:schema_log_read` | wallet_tracker | wallet_tracker.schema_log | 1 | 19 | 0.0 | 0.0% | 11 | 11.0 | 1 | 0 | 2 | 12 | 24 | 0 | 2 | 3.7 | 4 | 2 | 2 | 0 | 0 |  |
| 189 | `dex_checked_seed` | background | dex_checked | 1 | 3 | 0.0 | 0.0% | 750,282 | 434.6 | 1,726 | 8.15 | 377 | 1,228 | 1,260 | 0 | 36 | 4.1 | 5 | 8 | 98 | 0 | 0 |  |
| 190 | `adhoc_wt_writes` | ops | wallet_tracker.raw_tx, wallet_tracker.wallet_tx | 1 | 0 | 0.0 | 0.0% | 1,068,313 | 2.0 | 534,156 | 159.5 | 812 | 812 | 812 | 0 | 482 | 106.2 | 106 | 82 | 709 | 0 | 0 |  |
| 191 | `wt:legacy_fills_wallets` | wallet_tracker | wallet_tracker.legacy_fills | 1 | 4 | 0.0 | 0.0% | 0 | 0.0 | 0 | 0 | 1 | 2 | 6 | 0 | 1 | 3.1 | 3 | 0 | 0 | 0 | 0 |  |
| 192 | `adhoc_wt01_probe` | none | wallet_tracker.wallet_card | 1 | 0 | 0.0 | 0.0% | 0 | 1.0 | 0 | 0 | 2 | 2 | 2 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |  |
| 193 | `tre10674-mayhem100` | none | trades | 1 | 0 | 0.0 | 0.0% | 811,227 | 1.0 | 811,227 | 37.52 | 246 | 246 | 246 | 0 | 86 | 5.4 | 5 | 7 | 102 | 0 | 0 |  |
| 194 | `wt:gap_log_after` | wallet_tracker | wallet_tracker.gap_log | 1 | 2,396 | 0.0 | 0.0% | 58 | 2.1 | 28 | 0 | 13 | 496 | 837 | 11 | 4 | 3.1 | 3 | 2 | 2 | 0 | 0 |  |
| 195 | `candle_backfill` | writer | candles_1m_backfill_ledger | 1 | 2 | 0.0 | 0.0% | 0 | 1.0 | 0 | 0 | 1 | 2 | 3 | 0 | 2 | 3.1 | 3 | 0 | 0 | 0 | 0 | S, R |
| 196 | `redrive` | background | trades, txs_undecodable | 6 | 884 | 0.0 | 0.0% | 318 | 0.7 | 318 | 0.02 | 6 | 18 | 62 | 6 | 7 | 4.1 | 9 | 20 | 20 | 0 | 0 |  |
