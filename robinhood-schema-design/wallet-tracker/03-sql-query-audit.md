# Wallet tracker audit 03: complete SQL query audit

Every SQL statement the wallet tracker runs against ClickHouse: where it is in the code, what it is for, its real text, and what production measured. Then the inefficient ones, one by one.

Labels: **MEASURED** (production `system.query_log`, 6 days 2026-11-17 to 11-22, per-day averages), **VERIFIED** (source I read at commit `7541a10fc9`), **CODE** (traced by a helper agent), **INFERRED**.

Evidence: `evidence/wt_statements_6d.tsv` (every statement), `evidence/wt_statement_sql.tsv` (real SQL text), `evidence/explain_plans_representative.md` (plans), `evidence/wt_statement_locations.tsv` (source lines), `../evidence/phase2/code-query-inventory-wallet-tracker.md` (the code's SQL templates and callers).

---

## 1. The answer in short

1. **52 named statements ran in the 6 days. 16 of them read 99.6% of the bytes.**
2. **No statement uses `SELECT *`, and every wallet statement filters on the sort key.** The SQL is written carefully. The waste is in what is asked and how often, not in sloppy text.
3. **The largest inefficiency is asking at all.** Four statements exist only to check something before another statement runs: two counts, a version probe and an existence check. They are 1.5 million calls and 2,690 GB a day.
4. **The second is reading more columns than the decision needs.** The summary guard reads 43 columns to compare a position and a version. The re-parse reads 46 and 27 columns to learn which rows are stored.
5. **The third is `FINAL` over about 30 parts on every read.** It is where the CPU goes: 173 ms per page.
6. **There are no JOINs.** One statement has a subquery. Two have `IN` lists.
7. **Three statements fail regularly:** `version_probe` 859 times a day on a 2-second limit, `fold_page_bounds` 332 times a day on a memory limit, `quoted_trades` 176 times a day on a timeout.

---

## 2. How the statements are named, limited and run (CODE and MEASURED)

- Every statement is a named constant. The name is sent as `log_comment = 'wt:<name>'`, so production can be matched to code exactly.
- Three database users, one per role, each with its own limits (MEASURED from `system.settings_profile_elements`):

| User | Role | Concurrent queries allowed | Time limit | Memory per query | Priority |
|---|---|---:|---:|---:|---:|
| `wt_live` | writer | 11 | 30 s | 1 GB | 1 |
| `wt_api` | API | 56 | 10 s | 1.5 GB | 1 |
| `wt_walker` | walker | 10 | 120 s | 0.5 GB | 20 (lowest) |

- The tracker also limits itself before sending: 8 at a time for the writer, 12 per API pod, and a governor that allows the walker 1 or 2 at a time depending on server load.

**Concurrency actually seen (MEASURED, 2026-11-22):**

| User | Queries/day | Peak running at once | 99th percentile | TB/day | p95 latency |
|---|---:|---:|---:|---:|---:|
| `wt_walker` | 771,942 | 9 | 4 | 18.26 | 1,088 ms |
| `wt_live` | 1,826,943 | 8 | 5 | 5.14 | 26 ms |
| `wt_api` | 20,766 | 27 | 13 | 0.44 | 290 ms |

The walker reached 9 of its 10 allowed. The tracker's own limiter refused 2,215 walker queries in the 6 days.

**Failures (MEASURED, per day):**

| User | Error | Per day |
|---|---|---:|
| `wt_walker` | Timeout (most at the 2-second limit of `version_probe`) | 1,053 |
| `wt_walker` | Memory limit for the query (0.5 GB) | 315 |
| `wt_api` | Memory limit for the query. One message reads "would use 39.05 GiB" | 33 |
| `wt_api` | Timeout at 4 seconds | 27 |

---

## 3. Every statement

MEASURED. Sorted by bytes read.

| # | Statement | Defined at (`crates/st-wallet-tracker/src/`) | Purpose | Trigger | Calls/day | GB/day | Share | Rows read | Rows returned | MB/call | avg ms | p50 | p95 | p99 | CPU s/day | Mem MB avg / max | Parts | Granules | Columns read | Failed/day (timeout / memory) |
|---:|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---|
| 1 | `raw_tx_wallet` | `service/store/ch_queries.rs:1154` | Read the next 1,000 archived raw transactions of one wallet, to re-parse them | Re-parse job, one call per page (`history/rederive.rs:477`) | 33,632 | 9,192.4 | 38.6% | 57,066 | 998.1 | 273.32 | 889 | 363 | 3,239 | 12,063 | 12,140 | 286.9 / 500 | 58.1 | 48,454 | 9 | 0.5 (0 / 0.5) |
| 2 | `card_heads` | `service/store/card_ch.rs:350` | Read a wallet's stored summary head, all 43 columns | Before every summary write (`store/card_ch.rs:1112`); summary reads; the card seed sweep in batches of 256 | 634,324 | 4,206.5 | 17.6% | 3,820 | 0.2 | 6.63 | 14.4 | 11 | 32 | 53 | 6,158 | 17.6 / 83 | 1.3 | 1 | 43 | 3.5 (0 / 3.5) |
| 3 | `fold_wallet_tx_page` | `service/store/ch_queries.rs:413` | Read one height range of a wallet's transactions | Paged fold, checkpoint lineage build, and the stored-identity read of a re-parse page | 137,903 | 3,432.8 | 14.4% | 69,266 | 5,772.1 | 24.89 | 310.9 | 167 | 1,329 | 2,668 | 23,816 | 71.9 / 182 | 29.5 | 37 | 46 | 0.7 (0.7 / 0) |
| 4 | `fold_legs_page` | `service/store/ch_queries.rs:397` | Read the same height range of the wallet's legs | Always issued with the page read above | 137,893 | 2,515.8 | 10.6% | 53,996 | 4,821.5 | 18.24 | 196.6 | 83 | 1,010 | 2,016 | 11,786 | 45.5 / 135 | 22.6 | 29 | 27 | 0 (0 / 0) |
| 5 | `version_probe` | `service/store/ch_queries.rs:480` | Count a wallet's rows and find its newest write time | Before a fold, to validate the fold cache (`api/pnl.rs:1168`); warm-ups; re-parse guard | 20,822 | 1,290.6 | 5.4% | 974,498 | 1.0 | 61.98 | 219.2 | 28 | 1,773 | 2,126 | 916 | 4.1 / 8 | 29.6 | 777 | 4 | 858.7 (858.7 / 0) |
| 6 | `fold_page_tx_rows` | `service/store/ch_queries.rs:370` | Count a wallet's transactions in a height range | Memory guard before nearly every read: seed, catch-up, each page of a paged fold, each re-parse page | 173,928 | 623.9 | 2.6% | 61,105 | 1.0 | 3.59 | 165.3 | 24 | 1,250 | 2,315 | 3,636 | 3.1 / 3 | 29.6 | 33 | 3 | 1.2 (1.2 / 0) |
| 7 | `fold_page_leg_rows` | `service/store/ch_queries.rs:383` | Count a wallet's legs in a height range | Issued as a pair with the count above | 173,915 | 484.3 | 2.0% | 47,555 | 1.0 | 2.78 | 114.4 | 18 | 793 | 1,873 | 2,905 | 3.1 / 3 | 22.7 | 25 | 3 | 0.8 (0.8 / 0) |
| 8 | `fold_wallet_tx_capped` | `service/store/ch_queries.rs:329` | Read a whole wallet's transactions, capped at the in-memory limit | Seeding the writer's in-memory state after a restart, eviction or drop; one wallet every 5 minutes as a check | 9,442 | 386.2 | 1.6% | 112,055 | 20,644.1 | 40.9 | 253.3 | 222 | 453 | 742 | 2,774 | 96.7 / 211 | 30 | 51 | 46 | 0 (0 / 0) |
| 9 | `fold_legs_capped` | `service/store/ch_queries.rs:288` | Read a whole wallet's legs, capped | Pair of the read above | 9,442 | 294.1 | 1.2% | 91,713 | 17,529.9 | 31.15 | 137.9 | 119 | 248 | 407 | 1,487 | 61.2 / 127 | 23.9 | 41 | 27 | 0.2 (0 / 0) |
| 10 | `card_head_exists` | `service/store/card_ch.rs:373` | Does this wallet have a stored summary | Before every summary write and catch-up, since 2026-11-18 | 1,131,540 | 290.7 | 1.2% | 4,758 | 1.0 | 0.26 | 4.9 | 3 | 12 | 24 | 3,024 | 3.1 / 3 | 1.6 | 2 | 3 | 0 (0 / 0) |
| 11 | `fold_page_bounds` | `service/store/ch_queries.rs:354` | Find every 20,000th height of a wallet, to plan pages | Start of every paged fold | 13,364 | 285.4 | 1.2% | 349,043 | 6.9 | 21.36 | 166.9 | 38 | 895 | 2,086 | 647 | 26.4 / 1,437 | 29.5 | 258 | 3 | 332 (8 / 324) |
| 12 | `fold_wallet_tx` | `service/store/ch_queries.rs:306` | Read a whole wallet's transactions | A fold for a request the stored summary cannot answer; first summary; shadow checks | 10,569 | 241.8 | 1.0% | 63,533 | 3,273.6 | 22.88 | 369.6 | 196 | 1,493 | 2,959 | 1,875 | 64.2 / 345 | 29.7 | 33 | 46 | 0.2 (0 / 0.2) |
| 13 | `card_positions` | `service/store/card_ch.rs:399` | Read a wallet's stored positions | Serving a summary | 1,822 | 238.0 | 1.0% | 37,626 | 2.6 | 130.65 | 267.6 | 194 | 664 | 1,316 | 307 | 333.6 / 834 | 11.7 | 13 | 12 | 19.7 (0 / 19.7) |
| 14 | `fold_legs` | `service/store/ch_queries.rs:269` | Read a whole wallet's legs | Pair of fold_wallet_tx | 10,568 | 175.3 | 0.7% | 48,873 | 2,562.6 | 16.59 | 218.6 | 95 | 974 | 2,065 | 909 | 43.5 / 165 | 23 | 26 | 27 | 0 (0 / 0) |
| 15 | `card_position_vers` | `service/store/card_ch.rs:448` | Read the newest version per position set of a wallet | Summary read rule, stamp, advance | 15,641 | 58.9 | 0.2% | 40,432 | 22.3 | 3.77 | 37.7 | 13 | 122 | 604 | 207 | 3.8 / 9 | 11.5 | 14 | 9 | 0 (0 / 0) |
| 16 | `quoted_trades` | `service/store/ch_queries.rs:853` | Look up market trades by slot and signature in `pulse.trades` | Valuing a paired swap during a fold or catch-up | 6,238 | 41.6 | 0.2% | 72,410 | 5.7 | 6.67 | 166.8 | 20 | 1,022 | 2,126 | 380 | 26.2 / 214 | 4.5 | 10 | 11 | 176.5 (176.5 / 0) |
| 17 | `span_audit_rows` | `service/store/ch_queries.rs:501` | Count ledger rows in a span | Daily audit of history spans against the ledger | 1,236 | 32.0 | 0.1% | 196,947 | 1.0 | 25.86 | 558.8 | 102 | 2,575 | 5,021 | 92 | 22.1 / 206 | 29.5 | 100 | 5 | 18.2 (18.2 / 0) |
| 18 | `governor_probe` | `service/governor/mod.rs:1051` | Read server load from system tables | Every 5 seconds per walker pod, to decide how many walker queries may run | 33,411 | 11.7 | 0.0% | 3,436 | 12.0 | 0.35 | 144.7 | 39 | 584 | 870 | 321 | 3.1 / 3 | 0 | 0 | 15 | 0 (0 / 0) |
| 19 | `activity_page` | `service/store/ch_queries.rs:532` | First page of a wallet's activity | Wallet activity and transfers tabs; scan card | 79 | 9.2 | 0.0% | 315,432 | 366.7 | 117.14 | 2136.6 | 2,014 | 4,090 | 4,246 | 42 | 126.4 / 1,065 | 30 | 314 | 46 | 14.7 (14.7 / 0) |
| 20 | `activity_page_after` | `service/store/ch_queries.rs:553` | A later page of a wallet's activity | Same, paging | 84 | 8.3 | 0.0% | 267,197 | 671.7 | 98.93 | 585.7 | 424 | 1,512 | 2,549 | 36 | 119.8 / 546 | 30.2 | 121 | 46 | 0.3 (0.3 / 0) |
| 21 | `armed_set` | `service/store/ch_queries.rs:966` | Current set of armed wallets, by aggregating the whole armed log | Walker intake every 30 s; KOL feeder and follow-up every 60 s; API coverage, cached 15 s | 6,078 | 5.0 | 0.0% | 10,766 | 10,637.8 | 0.83 | 109 | 38 | 479 | 875 | 140 | 19.4 / 20 | 2.8 | 4 | 8 | 0 (0 / 0) |
| 22 | `sol_usd_minute_range` | `service/store/ch_queries.rs:1023` | SOL/USD minute bars for a range | Rate book misses | 41,774 | 4.8 | 0.0% | 1,748 | 145.4 | 0.11 | 10.3 | 2 | 14 | 266 | 133 | 3.5 / 13 | 0.6 | 1 | 11 | 0 (0 / 0) |
| 23 | `fold_wallet_tx_tail` | `service/store/ch_queries.rs:454` | Rows of a wallet above the summary head | Large-wallet catch-up; 15-minute count check | 207 | 4.3 | 0.0% | 59,011 | 14.3 | 20.97 | 105.8 | 94 | 168 | 265 | 33 | 48.8 / 55 | 30.6 | 31 | 46 | 0 (0 / 0) |
| 24 | `fold_legs_tail` | `service/store/ch_queries.rs:436` | Legs of a wallet above the summary head | Pair of the tail read | 207 | 3.2 | 0.0% | 44,969 | 12.2 | 15.24 | 51.4 | 47 | 79 | 117 | 16 | 32.9 / 43 | 23.9 | 24 | 27 | 0 (0 / 0) |
| 25 | `card_buckets` | `service/store/card_ch.rs:476` | A wallet's 15-minute PnL buckets | Calendar on a summary read | 40 | 2.5 | 0.0% | 67,565 | 472.7 | 63.02 | 250.5 | 105 | 1,061 | 2,308 | 4 | 169.5 / 208 | 9.5 | 10 | 23 | 0.2 (0 / 0) |
| 26 | `activity_legs` | `service/store/ch_queries.rs:576` | Legs for one activity page | After each activity page | 109 | 1.6 | 0.0% | 43,999 | 601.3 | 14.93 | 200.1 | 120 | 598 | 818 | 10 | 41.1 / 68 | 23.4 | 24 | 27 | 0 (0 / 0) |
| 27 | `armed_over` | `service/store/ch_queries.rs:989` | Arm history over a height range | Gap reconciler | 573 | 0.5 | 0.0% | 10,829 | 5,241.2 | 0.82 | 42.9 | 13 | 198 | 508 | 6 | 7.2 / 8 | 1.5 | 2 | 7 | 0 (0 / 0) |
| 28 | `ckpt_assets` | `service/store/ch_queries.rs:1347` | Checkpoint rows for the assets a catch-up touches | Large-wallet catch-up | 178 | 0.4 | 0.0% | 2,218 | 2.6 | 2.25 | 11.3 | 10 | 20 | 27 | 2 | 16.5 / 25 | 4.8 | 9 | 12 | 0 (0 / 0) |
| 29 | `candle_marks_latest` | `service/store/ch_queries.rs:788` | Latest candle close for a list of tokens, from `pulse` | Token prices when Redis has none | 16 | 0.4 | 0.0% | 297,512 | 218.5 | 23.6 | 304.4 | 188 | 1,021 | 1,175 | 2 | 11.5 / 38 | 10.3 | 1,203 | 3 | 1 (1 / 0) |
| 30 | `candle_marks_last` | `service/store/ch_queries.rs:679` | Last candle close for one token | Same | 244 | 0.3 | 0.0% | 19,983 | 1.0 | 1.16 | 18.5 | 12 | 53 | 102 | 2 | 3.7 / 5 | 8.6 | 21 | 3 | 0 (0 / 0) |
| 31 | `epoch_check` | `service/store/ch_queries.rs:950` | Newest writer epoch | Every 10 seconds, to detect a second writer | 8,637 | 0.2 | 0.0% | 407 | 1.0 | 0.02 | 2.9 | 2 | 5 | 13 | 19 | 3.1 / 3 | 1 | 1 | 5 | 0 (0 / 0) |
| 32 | `ckpt_torn_positions` | `service/store/ch_queries.rs:1383` | Positions left by a half-finished write | Before a checkpoint advance | 20 | 0.2 | 0.0% | 92,808 | 0.0 | 8.14 | 12.6 | 12 | 20 | 26 | 0 | 3.2 / 3 | 11.7 | 31 | 9 | 0 (0 / 0) |
| 33 | `wallet_created_mints` | `service/store/ch_queries.rs:515` | Tokens a wallet created, read from every row of the wallet | Created-tokens tab | 3 | 0.1 | 0.0% | 203,832 | 380.3 | 37.32 | 247 | 170 | 679 | 714 | 0 | 24.6 / 60 | 30.5 | 91 | 5 | 0 (0 / 0) |
| 34 | `candle_marks_on_days` | `service/store/ch_queries.rs:725` | Candle closes on given days | Historical token prices | 11 | 0.0 | 0.0% | 20,558 | 4.7 | 1.58 | 25.8 | 20 | 50 | 104 | 0 | 4.3 / 5 | 4.5 | 20 | 3 | 0 (0 / 0) |
| 35 | `candle_marks_newest_day` | `service/store/ch_queries.rs:704` | Newest candle day for tokens | Same | 18 | 0.0 | 0.0% | 7,469 | 3.2 | 0.41 | 16 | 12 | 46 | 52 | 0 | 3.9 / 4 | 8.7 | 30 | 3 | 0 (0 / 0) |
| 36 | `candle_last_close_complete` | `service/store/ch_queries.rs:809` | Whether the last-close table is complete | Before using it for prices | 10 | 0.0 | 0.0% | 7,647 | 1.0 | 0.49 | 23.4 | 9 | 92 | 240 | 0 | 7.5 / 8 | 1.5 | 2 | 9 | 0 (0 / 0) |
| 37 | `gap_log_after` | `service/store/ch_queries.rs:639` | Gap rows after a point | Gap reconciler, every 60 s | 2,396 | 0.0 | 0.0% | 58 | 2.1 | 0 | 93.1 | 13 | 491 | 851 | 11 | 3.1 / 3 | 1.6 | 2 | 8 | 0 (0 / 0) |
| 38 | `schema_columns` | `service/store/ch_queries.rs:1252` | Columns of the tracker's tables | Start of every pod | 299 | 0.0 | 0.0% | 16 | 16.3 | 0 | 2.7 | 1 | 9 | 16 | 0 | 3.7 / 4 | 0 | 0 | 6 | 0 (0 / 0) |
| 39 | `fence_policy` | `service/store/ch_queries.rs:1196` | Storage policy check | Start of every pod | 19 | 0.0 | 0.0% | 3 | 1.0 | 0 | 1.5 | 1 | 3 | 8 | 0 | 3.7 / 4 | 0 | 0 | 1 | 0 (0 / 0) |
| 40 | `fence_table_policies` | `service/store/ch_queries.rs:1217` | Storage policy per table | Start of every pod | 19 | 0.0 | 0.0% | 18 | 0.0 | 0 | 2.2 | 1 | 8 | 11 | 0 | 3.1 / 3 | 0 | 0 | 4 | 0 (0 / 0) |
| 41 | `schema_log_read` | `service/store/ch_queries.rs:1261` | Applied schema files | Start of every pod | 19 | 0.0 | 0.0% | 11 | 11.0 | 0 | 3.2 | 2 | 12 | 24 | 0 | 3.7 / 4 | 2 | 2 | 2 | 0 (0 / 0) |
| 42 | `copy_outbox_recent` | `service/store/ch_queries.rs:1569` | Recent copy-trade outbox rows | Start of the writer | 3 | 0.0 | 0.0% | 1,854 | 3.1 | 0.33 | 4.9 | 2 | 11 | 16 | 0 | 3.9 / 17 | 1.4 | 2 | 11 | 0 (0 / 0) |
| 43 | `legacy_fills_wallets` | `service/legacy_copy.rs:240` | Wallets in the legacy copy (table is empty) | Daily shadow check | 4 | 0.0 | 0.0% | 0 | 0.0 | 0 | 1.3 | 1 | 2 | 6 | 0 | 3.1 / 3 | 0 | 0 | 1 | 0 (0 / 0) |
| 44 | `read_watermarks` | `service/store/ch_queries.rs:932` | Stream cursors and other watermarks | Start; coverage cache | 673 | 0.0 | 0.0% | 145 | 143.0 | 0 | 3.1 | 2 | 8 | 19 | 2 | 3.1 / 3 | 3 | 3 | 5 | 0 (0 / 0) |
| 45 | `schema_merge_caps` | `service/store/ch_queries.rs:1229` | The merge cap setting of the three large tables | Schema apply | 9 | 0.0 | 0.0% | 3 | 3.0 | 0 | 5.5 | 4 | 16 | 21 | 0 | 3.1 / 3 | 0 | 0 | 3 | 0 (0 / 0) |
| 46 | `size_guard_parts` | `not found` | Total size of the tracker's parts | Every 300 s per walker pod | 578 | 0.0 | 0.0% | 238 | 1.0 | 0.01 | 55.6 | 6 | 308 | 578 | 1 | 3.1 / 3 | 0 | 0 | 3 | 0 (0 / 0) |
| 47 | `card_coverage` | `service/store/card_ch.rs:463` | Stored coverage verdict (table is empty) | Summary read | 1,116 | 0.0 | 0.0% | 0 | 0.0 | 0 | 2.4 | 1 | 8 | 14 | 2 | 3.1 / 3 | 0 | 0 | 5 | 0 (0 / 0) |
| 48 | `size_guard_disks` | `not found` | Free disk space | Every 300 s per walker pod | 578 | 0.0 | 0.0% | 6 | 1.0 | 0 | 44.5 | 7 | 239 | 565 | 1 | 3.1 / 3 | 0 | 0 | 5 | 0 (0 / 0) |
| 49 | `coverage_gaps` | `service/store/ch_queries.rs:601` | Open gaps of a wallet | Coverage on a summary read | 118 | 0.0 | 0.0% | 64 | 2.6 | 0 | 12.6 | 6 | 45 | 110 | 1 | 3.1 / 3 | 1 | 1 | 8 | 0 (0 / 0) |
| 50 | `candle_day_high_complete` | `service/store/ch_queries.rs:755` | Whether the day-high table is complete | Before using it for prices | 9 | 0.0 | 0.0% | 7,855 | 1.0 | 0.51 | 20.4 | 8 | 80 | 143 | 0 | 7.5 / 8 | 1.6 | 2 | 9 | 0 (0 / 0) |
| 51 | `epoch_claim` | `service/store/ch_queries.rs:941` | Claim a writer epoch | Start of writer and walker | 9 | 0.0 | 0.0% | 405 | 1.0 | 0 | 34.6 | 8 | 192 | 294 | 0 | 3.1 / 3 | 1.3 | 1 | 3 | 0 (0 / 0) |
| 52 | `fence_macro` | `service/store/ch_queries.rs:1188` | Server macro check | Start of every pod | 19 | 0.0 | 0.0% | 0 | 0.0 | 0 | 2.2 | 1 | 6 | 11 | 0 | 3.1 / 3 | 0 | 0 | 2 | 0 (0 / 0) |

**Statements defined in the code that did not run in the 6 days** (CODE): the feed statements (`feed_page`, `feed_page_after`, `feed_legs`: used only in strict mode, which is off), `tombstone_wallet_tx` and `tombstone_legs` under their own names, `wallet_tx_full` and `legs_full` (tests), `gap_log_chain`, `quarantine_page` (admin), `slot_log_range` (no caller found), `copy_outbox_page`, and two legacy statements. One statement first ran on 2026-11-23: `card_pending`.

---

## 4. The checklist from the brief

| Pattern | Found? | Where |
|---|---|---|
| `SELECT *` | No. Every column list is explicit | CODE |
| Reading raw bodies when not needed | No. One statement selects `body`, and it needs it | `raw_tx_wallet` |
| `COUNT` before `SELECT` | **Yes** | `fold_page_tx_rows`, `fold_page_leg_rows`; `card_head_exists` before `card_heads` |
| Repeated `SELECT` for the same wallet | **Yes** | 63% of page reads repeat a page read earlier the same day (`04` section 7) |
| Reading a summary before every write | **Yes** | `card_head_exists`, `card_heads`, `card_position_vers` |
| Rebuilding information that exists | **Yes** | All `fold_*` reads when a stored summary existed and was refused |
| Scanning history for a simple statistic | **Yes** | `version_probe`, the counts, `fold_page_bounds`, `wallet_created_mints`, `span_audit_rows` |
| Unnecessary `ORDER BY` | No. `raw_tx_wallet` and `card_positions` order by what they page on. The fold reads have no `ORDER BY` and sort in the application | CODE |
| Inefficient `LIMIT` or pagination | Partly | `raw_tx_wallet` pages by key correctly but pays the part floor per page. `fold_wallet_tx_capped` uses `LIMIT` as a cap, not for paging |
| Unnecessary subqueries | One, and it is the problem | `fold_page_bounds` |
| Excessive `IN` lists | No. `card_heads` takes up to 256 wallets; `quoted_trades` up to 50 keys | CODE |
| Repeated queries across workers | **Yes** | Two walker pods and two API pods can each process the same wallet (`07`) |
| Overlapping information | **Yes** | `wallet_tx` and `legs` for the same range, always as a pair; `version_probe` and the counts both ask "how big is this wallet" |
| Same data read again without caching | **Yes** | No cache of the summary head; fold cache hit rate 5% |
| Maintained state would replace an aggregation | **Yes** | The counts, the probe, the bounds, `armed_set`, `wallet_created_mints` |

---

## 5. The inefficient statements, one by one

Each has: the real SQL, the measured cost, the actual problem, why it is expensive in ClickHouse terms, and a possible approach with how it would change execution. The approaches are options, not decisions, and none was tested.

### 5.1 `raw_tx_wallet`: 9,192 GB a day

```sql
SELECT chain, wallet, height, signature, tx_index, block_time, source, norm_version, body FROM wallet_tracker.raw_tx FINAL WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (height >= _CAST(319943096, 'UInt64')) AND (height <= _CAST(18446744073709551615, 'UInt64')) ORDER BY height ASC, signature ASC LIMIT _CAST(1000, 'UInt32') SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_block_size = 128, max_execution_time = 60, log_comment = 'wt:raw_tx_wallet' FORMAT RowBinary
```

| | |
|---|---|
| Source | `service/store/ch_queries.rs:1154`; called once per page by the re-parse loop (`service/history/rederive.rs:477`) (VERIFIED) |
| Measured | 33,632 calls a day; 57,066 rows read, 998 returned; 273 MB and 361 ms of CPU per call; 58 parts, 48,454 granules selected; memory 287 MB |
| Filters | `chain`, `wallet`, `height >= cursor`: the sort key prefix |
| Problem | 57 rows of the 4.6 KB body are read for each row returned |
| Why it is expensive | With `FINAL`, `ORDER BY` and `LIMIT 1000` across 60 parts, ClickHouse reads the first granule of the range in every part and merges them. 60 x 1,024 rows x 4.6 KB is about 275 MB. The upper bound `height <= max` does nothing |
| Possible approach | (a) Bound each page from both sides, using the height the previous page ended on plus a window, so the range in each part is short. This does not remove the one-granule-per-part floor. (b) Reduce the parts a wallet's range touches (`05`, option B). (c) Read the body only for rows that pass a cheap key-only pre-read: a first statement selects `height, signature, norm_version` under `FINAL`, a second reads `body` for those keys. That moves the wide column out of the merge. Whether a keyed second read costs less than the range read is not known without a test |

### 5.2 `card_heads`: 4,207 GB a day

```sql
SELECT chain, wallet, method, fold_version, height, tx_index, signature, ledger_txs, writer, stale, floor_known, floor_height, floor_tx_index, floor_signature, floor_txs, usd_final, complete, native_balance_known, native_balance_raw, last_tx_known, last_tx_ms, undated_txs, ledger_known, ledger_rows, ledger_max_recorded_at_ms, ledger_legs, rate_known, rate_boot, rate_generation, rated, slot, base, base_ver_hi, base_ver_lo, write_id, ver_hi, ver_lo, recorded_at, has_buckets, aggregates_known, aggregates, ckpt_known, ckpt FROM wallet_tracker.wallet_card FINAL WHERE (chain = 'solana') AND (wallet IN _CAST(['<wallet>'], 'Array(String)')) AND (('wac' = '') OR (method = 'wac')) SETTINGS max_threads = 2, max_execution_time = 8 FORMAT RowBinary
```

| | |
|---|---|
| Source | `service/store/card_ch.rs:350`; guard call at `:1112-1132` (VERIFIED) |
| Measured | 634,324 calls a day; 3,820 rows read, 0.2 returned; 6.63 MB per call; 43 columns |
| Problem | It is a guard. It needs to know whether the head stands where the writer left it. It reads two JSON columns to find out |
| Why it is expensive | The table has 18,040 rows in granules of 8,192. One lookup reads whole granules, with every selected column, and `FINAL` merges them. Half the table is read to return one row |
| What already changed | Since 2026-11-18 an existence check runs first. Calls fell from 2.17 million to about 100,000 a day |
| Possible approach | For the guard, select only the key, the position (`height`, `tx_index`, `signature`, `ledger_txs`) and the version halves. ClickHouse then never opens the JSON columns. Read the JSON in a second statement only when the head is about to be served or advanced. A granule of 256 on this table would also cut rows read by about 30 times, as it did for `pulse.cohorts` (Phase 1) |

### 5.3 `fold_wallet_tx_page` and `fold_legs_page`: 5,949 GB a day together

```sql
SELECT height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, arrayFilter(p -> has(_CAST(['<wallet>'], 'Array(String)'), p), programs) AS intent_programs, flags, source, parser_version, cfg_rev, writer_epoch, ver, transfer_counterparty FROM wallet_tracker.wallet_tx FINAL WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (height >= _CAST(0, 'UInt64')) AND (height < _CAST(18446744073709551615, 'UInt64')) SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_wallet_tx_page' FORMAT RowBinary
```

```sql
SELECT height, tx_index, signature, asset, asset_kind, role, kind, leg_index, delta_raw, decimals, decimals_src, pre_observed_raw, post_observed_raw, value_asset, value_raw, value_src, route_fee_raw, counterparty, flags, source, parser_version, ver, block_time, fills, lp_share_bps FROM wallet_tracker.legs FINAL WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (height >= _CAST(391584284, 'UInt64')) AND (height < _CAST(392440363, 'UInt64')) SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_legs_page' FORMAT RowBinary
```

| | |
|---|---|
| Source | `service/store/ch_queries.rs:413` and `:397` |
| Measured | 137,903 and 137,893 calls a day; 69,266 and 53,996 rows read for 5,772 and 4,822 returned; 173 and 85 ms of CPU; 46 and 27 columns; 23,816 and 11,786 CPU seconds a day. The largest CPU consumer in the database |
| Callers | Paged fold; checkpoint lineage build; and the re-parse, which reads a page of stored rows to compare them with what it just parsed (VERIFIED, `service/history/rederive.rs:611-632`) |
| Problem 1 | 63% of the calls repeat a page that was read earlier the same day |
| Problem 2 | The re-parse calls the full page statement to learn which rows are stored. It needs the keys and the parser version. It gets 46 columns |
| Problem 3 | CODE: 8 of the 44 selected `wallet_tx` columns have no consumer in the fold |
| Why it is expensive | `FINAL` over about 30 parts with 46 columns, most of them 16 bytes wide. One granule per part: 12 rows read for each returned |
| Possible approach | For the re-parse's identity read, a statement selecting only `height, signature, ver` (and `asset` for legs). With 3 or 4 columns the merge handles a fraction of the bytes. For the fold, drop the columns with no consumer. For the repeats, see `04` |

### 5.4 `version_probe`: 1,291 GB a day, 859 failures a day

```sql
SELECT count() AS n_rows, toUnixTimestamp64Milli(max(recorded_at)) AS max_recorded_at_ms, sum(leg_count) AS n_legs FROM wallet_tracker.wallet_tx WHERE (chain = 'solana') AND (wallet = '<wallet>') SETTINGS max_threads = 1, max_execution_time = 2, log_comment = 'wt:version_probe' FORMAT RowBinary
```

| | |
|---|---|
| Source | `service/store/ch_queries.rs:480`; used at `service/api/pnl.rs:1168` (VERIFIED) |
| Measured | 20,822 calls a day; 974,498 rows read to return 1; p95 1,773 ms; 859 timeouts a day at its 2-second limit |
| Problem | It scans every row of the wallet to decide whether a cached fold is still valid. The cache it protects had 24 hits in 6 days |
| Why it is expensive | A bare `count()` is answered from index marks. This statement also asks for `max(recorded_at)` and `sum(leg_count)`, so ClickHouse must read those two columns for every row of the wallet. No `FINAL`, so it also counts old versions |
| Possible approach | Compare against stored state: whole summaries already carry the ledger's row count and newest write time (CODE). Or keep a small per-wallet "ledger version" row that every ledger writer bumps; the probe becomes a one-row read. The second needs the walker and the writer both to update it, which is a new consistency requirement |

### 5.5 `fold_page_tx_rows` and `fold_page_leg_rows`: 1,108 GB a day

```sql
SELECT count() AS n_rows FROM wallet_tracker.wallet_tx WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (height >= _CAST(0, 'UInt64')) AND (height < _CAST(18446744073709551615, 'UInt64')) LIMIT 1 SETTINGS max_threads = 1, max_execution_time = 5, log_comment = 'wt:fold_page_tx_rows' FORMAT RowBinary
```

| | |
|---|---|
| Source | `service/store/ch_queries.rs:370` and `:383` (VERIFIED) |
| Measured | 173,928 and 173,915 calls a day; 61,105 and 47,555 rows read to return 1; 3 columns |
| Problem | A count before a read, as a memory guard |
| Why it is expensive | It is already the cheapest form: ClickHouse counts from marks and reads only the edge granules. That is still one granule in each of 30 parts |
| Possible approach | Ask once per pass. The bounds statement can return the count of each page with the heights, so the per-page counts disappear. For the seed, the read is already capped by `LIMIT`, and the code calls the count "a cheap early refusal" (VERIFIED) |

### 5.6 `fold_wallet_tx_capped` and `fold_legs_capped`: 680 GB a day

```sql
SELECT height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, arrayFilter(p -> has(_CAST(['<wallet>'], 'Array(String)'), p), programs) AS intent_programs, flags, source, parser_version, cfg_rev, writer_epoch, ver, transfer_counterparty FROM wallet_tracker.wallet_tx FINAL WHERE (chain = 'solana') AND (wallet = '<wallet>') LIMIT _CAST(196608, 'UInt64') SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_wallet_tx_capped' FORMAT RowBinary
```

| | |
|---|---|
| Source | `service/store/ch_queries.rs:329` and `:288`; called from the seed (`service/events/task.rs:1414`) (VERIFIED) |
| Measured | 9,442 calls a day each; 112,055 and 91,713 rows read for 20,644 and 17,530 returned |
| Problem | It reads a whole wallet to rebuild in-memory state. 62% of seeds then fail (`04` section 3.4) |
| Why it is expensive | A whole wallet under `FINAL`, 46 columns |
| Possible approach | Start from the stored checkpoint and read only the tail above it. That is what the large-wallet path does. It needs a lineage to exist, and 20 were written in 6 days |

### 5.7 `card_head_exists`: 291 GB a day, 1.13 million calls

```sql
SELECT count() AS n FROM wallet_tracker.wallet_card WHERE (chain = 'solana') AND (wallet = '<wallet>') AND (method = 'wac') SETTINGS max_threads = 1, max_execution_time = 8 FORMAT RowBinary
```

| | |
|---|---|
| Source | `service/store/card_ch.rs:373` (VERIFIED) |
| Measured | 1,131,540 calls a day; 4,758 rows read to return 1; 0.26 MB; 3 ms |
| Problem | Cheap per call, asked more than a million times a day. One wallet was asked 161,935 times in a day |
| Why it is expensive | 2 granules of 8,192 on a 7-granule table |
| Possible approach | Remember the answer in the writer for a wallet that has no summary, and clear it when a summary is written. 4.05 million summary writes in 6 days were invalidations of a summary that did not exist. The walker writes summaries too, so the writer needs to learn of them |

### 5.8 `fold_page_bounds`: 285 GB a day, 332 failures a day

```sql
SELECT arrayJoin(arrayDistinct(arrayMap(i -> (heights[i]), range(toUInt64(_CAST(20000, 'UInt32')) + 1, length(heights) + 1, toUInt64(_CAST(20000, 'UInt32')))))) AS bound FROM (SELECT arraySort(groupArray(height)) AS heights FROM wallet_tracker.wallet_tx WHERE (chain = 'solana') AND (wallet = '<wallet>')) SETTINGS max_threads = 2, max_execution_time = 8, log_comment = 'wt:fold_page_bounds' FORMAT RowBinary
```

| | |
|---|---|
| Source | `service/store/ch_queries.rs:354` |
| Measured | 13,364 calls a day; 349,043 rows read to return 7; 324 memory failures a day |
| Problem | To return every 20,000th height it collects **every** height of the wallet into one array, sorts it in memory and picks elements |
| Why it is expensive | `groupArray(height)` over a wallet with tens of millions of rows is an array of that many 8-byte values, inside a 0.5 GB limit. It fails for exactly the wallets that need paging |
| Possible approach | The table is already sorted by height inside a wallet. A statement can number the rows as they stream and keep every 20,000th, without building an array: for example `SELECT height FROM (SELECT height, rowNumberInAllBlocks() AS n FROM ... ORDER BY height) WHERE n % 20000 = 0`. That reads the same column and holds almost nothing in memory. With several parts the order needs a merge, which ClickHouse does as a stream. Or use exact quantiles of height. Or store page boundaries when the wallet is written |

### 5.9 `card_positions`: 238 GB a day, 20 failures a day

```sql
SELECT chain, wallet, method, slot, asset, state, last_ms, report, base, write_id, ver_hi, ver_lo FROM wallet_tracker.pos_state FINAL WHERE (chain = 'solana') AND (wallet IN _CAST(['<wallet>'], 'Array(String)')) AND (method = 'wac') AND (concat(wallet, '/', toString(slot), '/', toString(base)) IN _CAST(['<wallet>/<slot>/<base>'], 'Array(String)')) AND (NOT startsWith(asset, '~fence')) AND ((state = 'open') OR (last_ms >= _CAST(0, 'Int64'))) ORDER BY wallet ASC, state = 'open' DESC, last_ms DESC, asset ASC LIMIT _CAST(0, 'UInt32') BY wallet, state = 'open' SETTINGS max_threads = 2, max_execution_time = 8 FORMAT RowBinary
```

| | |
|---|---|
| Source | `service/store/card_ch.rs:399` |
| Measured | 1,822 calls a day; 37,626 rows read to return 2.6; 131 MB per call; memory 334 MB average, 834 MB peak |
| Problem | It reads the 3.4 KB `report` JSON for every row in the granules it touches, then filters |
| Why it is expensive | 8,192 rows per granule times 3.4 KB. The filter on a concatenated string (`concat(wallet, '/', slot, '/', base) IN ...`) cannot use the index for `slot` |
| What already changed | On 2026-11-23 it was split into two stages. In the first 3.2 hours it ran 3.6 times as often and read 9 times fewer bytes an hour |

### 5.10 `fold_wallet_tx` and `fold_legs`: 417 GB a day

```sql
SELECT height, tx_index, signature, block_time, block_time_src, failed, err, is_fee_payer, is_signer, native_pre, native_post, native_delta, wrap_delta, fee_total, tip, pf_ours_wallet, pf_other_wallet, venue_fee_wallet, pf_ours_route, pf_other_route, pf_ours_quote, pf_other_quote, quote_fee_asset, rent_paid_own, rent_refund_own, rent_paid_other, rent_refund_other, rent_gifted, rent_closed_away, swap_native, transfer_native, unexplained, unattributed_value, leg_count, class, venue, arrayFilter(p -> has(_CAST(['<wallet>'], 'Array(String)'), p), programs) AS intent_programs, flags, source, parser_version, cfg_rev, writer_epoch, ver, transfer_counterparty FROM wallet_tracker.wallet_tx FINAL WHERE (chain = 'solana') AND (wallet = '<wallet>') SETTINGS do_not_merge_across_partitions_select_final = 1, max_threads = 2, max_execution_time = 8, max_result_rows = 2000000, result_overflow_mode = 'throw', log_comment = 'wt:fold_wallet_tx' FORMAT RowBinary
```

| | |
|---|---|
| Source | `service/store/ch_queries.rs:306` and `:269` |
| Measured | 10,569 calls a day each; 63,533 rows read for 3,274 returned |
| Problem | A user request folds a whole wallet when the stored summary is refused |
| Verdict | This is the honest one. If the summary cannot answer, the wallet must be read. The cost is the floor plus the wallet's rows. Its volume depends on how often summaries are refused |

### 5.11 `quoted_trades`: 42 GB a day, 176 failures a day

```sql
SELECT signature, m AS mint, qm AS quote_mint, toUInt64(sum(sol)) AS sol_lamports, toUInt64(sum(if(qm = '', tok, q))) AS quote_raw FROM (SELECT signature, argMax(mint, ingest_time) AS m, argMax(quote_mint, ingest_time) AS qm, argMax(sol_amount_lamports, ingest_time) AS sol, argMax(quote_amount_raw, ingest_time) AS q, argMax(token_amount_raw, ingest_time) AS tok, argMax(quote_trust, ingest_time) AS trust, argMax(block_time, ingest_time) AS bt, max(ingest_time) AS newest FROM pulse.trades WHERE (slot IN _CAST([<list of N slots>], 'Array(UInt64)')) AND (signature IN _CAST([<list of N>, ], 'Array(String)')) AND (block_time >= fromUnixTimestamp64Milli(_CAST(1794436942000, 'Int64'), 'UTC')) AND (block_time <= fromUnixTimestamp64Milli(_CAST(1794688436000, 'Int64'), 'UTC')) GROUP BY slot, signature, event_index) WHERE (((qm = '') AND (trust = '')) OR ((qm != '') AND (trust IN ('canonical', 'deep_pool', 'corroborated')))) AND (m IN _CAST([<list of N>, ], 'Array(String)')) AND (sol > 0) AND (if(qm = '', tok, q) > 0) AND (newest <= (bt + toIntervalMinute(15))) GROUP BY signature, m, qm SETTINGS max_threads = 2, max_execution_time = 2, max_rows_to_read = 1600000, max_bytes_to_read = 300000000, read_overflow_mode = 'throw', max_memory_usage = 250000000, max_result_rows = 1000, result_overflow_mode = 'throw', log_comment = 'wt:quoted_trades' FORMAT RowBinary
```

| | |
|---|---|
| Source | `service/store/ch_queries.rs:853`; reads `pulse.trades` |
| Measured | 6,238 calls a day; 72,410 rows read to return 6; p95 1,022 ms; 176 timeouts a day |
| Problem | It is the one tracker statement that fits the market-data table's sort key (`slot`, then `signature`). It still times out |
| Why it is expensive | `pulse.trades` has day partitions and many parts per day. The statement bounds `block_time`, but a slot list across several days opens parts in each |
| Note | This is the only reader in the whole platform that benefits from the block-first order of `pulse.trades` (Phase 3) |

### 5.12 `armed_set`: 5 GB a day, 6,078 calls

| | |
|---|---|
| Source | `service/store/ch_queries.rs:966` |
| Measured | 6,078 calls a day; 10,766 rows read to return 10,638 |
| Problem | Small, but a pattern: the current set of armed wallets is recomputed by aggregating the whole append-only log, every 30 to 60 seconds, by each of four pods |
| Possible approach | A maintained "current" table, or the Postgres membership tables that are the real source |

### 5.13 `wallet_created_mints`: 3 calls a day

| | |
|---|---|
| Source | `service/store/ch_queries.rs:515` |
| Measured | 203,832 rows read to return 380 |
| Problem | It reads every transaction of a wallet, under `FINAL`, to collect a set that changes when the wallet creates a token |
| Verdict | Rare today. It is the model case of "a statistic computed from history that should be state" |

---

## 6. What the statements have in common

| Property | Count of statements | Bytes/day |
|---|---:|---:|
| Use `FINAL` | 11 of the top 20 | 20,700 GB |
| Exist only to check before another statement | 4 (`fold_page_tx_rows`, `fold_page_leg_rows`, `version_probe`, `card_head_exists`) | 2,690 GB |
| Read a JSON or raw body column | 3 (`raw_tx_wallet`, `card_heads`, `card_positions`) | 13,637 GB |
| Read a whole wallet with no height bound | 7 (`fold_wallet_tx`, `fold_legs`, the two capped reads, `version_probe`, `fold_page_bounds`, `wallet_created_mints`) | 2,675 GB |
| Have a JOIN | 0 | |
| Have a subquery | 1 (`fold_page_bounds`) | 285 GB |

---

## 7. Changes between builds

MEASURED. Production ran 10 builds between 2026-11-19 and 11-23. The code described here (`7541a10fc9`) went live on 2026-11-23 at 10:17 UTC, after the 6-day window.

| Statement | 11-17 | 11-18 | 11-19 | 11-22 | 11-23 before 10:17 UTC, per hour | New build, first 3.2 hours, per hour |
|---|---:|---:|---:|---:|---:|---:|
| `card_heads` calls | 2,174,876 | 1,227,109 | 105,074 | 158,888 | 8,237 | 11,009 |
| `card_head_exists` calls | 0 | 1,061,953 | 2,057,330 | 1,085,568 | 41,752 | 41,997 |
| `raw_tx_wallet` GB | 10,783 | 1,247 | 1,292 | 19,100 | 188 | 154 |
| `version_probe` GB | 6,802 | 126 | 195 | 292 | 6.6 | 15.4 |
| `card_positions` GB | 4 | 2 | 88 | 442 | 19.8 | 2.2 |
| `fold_wallet_tx_page` GB | 2,396 | 1,802 | 3,194 | 5,350 | 113 | 195 |

- **2026-11-18:** the existence check went in front of `card_heads`. The full read fell 20 times.
- **2026-11-17 to 11-18:** `version_probe` fell from 6,802 to 126 GB a day. The 2-second limit visible in the failures is the likely cause (INFERRED: the statement text carries `max_execution_time = 2`).
- **2026-11-20 to 11-22:** `raw_tx_wallet` rose as the largest wallets began their re-parse.
- **2026-11-23:** `card_positions` was split in two stages and reads 9 times less per hour. One new statement, `card_pending`, appeared. `card_heads` and the page reads are running at a higher hourly rate than the day before, in the hours right after a restart.

Three hours after a deploy is too short to judge the new build. Every pod had just restarted and was re-seeding.

---

## 8. Not determined

| Gap | Note |
|---|---|
| Per-statement concurrency | Only per database user |
| The caller of each individual call | Several callers share one statement name |
| Whether the proposed forms are faster | None was tested. Each needs a run on a copy of the data |
| Statements against Postgres and Redis | Out of scope for the ClickHouse audit. The job queue lives in Postgres |
