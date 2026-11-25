# Phase 5 (start): test results on ft-1

The tests listed in `04j` section 4, run on a real ClickHouse. This replaces estimates with measurements where a test could be run.

**Where.** Testing cluster `staging`, namespace `ft-1`, pod `clickhouse-evm-0` (the Robinhood ClickHouse of that tenant), 4 vCPU, 64 GiB disk. Date 2026-11-24. Anand asked for this environment and gave permission.

**Version.** ClickHouse 25.3.8 (Altinity stable). Production runs 24.8. Results here hold for 25.3; the de-duplication behaviour in particular must be rechecked if the new database is ever placed on a 24.8 server.

**Databases created on ft-1.**

| Database | What | State |
|---|---|---|
| `robinhood` | The designed schema: 23 tables, 6 views | Created, empty, waiting for the new indexer |
| `rh_test` | Same DDL, throwaway, for write-path tests | Holds test rows |
| `rh_bench` | Same DDL, throwaway, for read tests | Holds 8.29 million real trades and one synthetic token |
| `pulse_evm` | The old lane's data | Not changed |

**Data used for the read tests.**

| Data | Rows | Note |
|---|---|---|
| Real trades converted from the old lane (`pulse_evm.trades`) | 8,292,024 trades, 143,427 tokens, 11 days (2026-09-08 to 09-17, and 11-06) | Old semantics (old trader rule, no dollar rate except a constant for ETH). Good for read and size measurements, not for product correctness |
| One synthetic token | 20,000,000 trades over 10 days, 199,220 traders, one wallet with 1% of trades | The worst case. The busiest REAL token in the data has 6,333 trades; the median token has 8 |

Everything is in `evidence/phase4/ft1-tests/`.

---

## 1. The answer in short

| | Result |
|---|---|
| The schema executes | Yes: 23 tables, 6 views |
| A retried insert is dropped everywhere | **Only after a fix.** As designed, the retry was dropped from `trades` but counted twice in the bars and trader totals. The view targets needed their own de-duplication window. Fixed in the DDL; passes, including across a ClickHouse restart |
| Reorg repair restores the exact state | Yes, 7 seconds on 28 million rows |
| Read floor for a real token | 512 to 1,024 rows, 1 part, 3 to 9 ms warm |
| Board read | 17 to 20 ms at about 15,000 active tokens; 70 to 81 ms at about 72,000 |
| Bytes per trade | 72.9 (estimate was 95 to 110; the old table is 114.5) |
| One read is expensive on a huge token | The per-trader filter and creator marks read all 20 million rows. A bloom index on trader cuts that 55 times for a normal wallet. Added |

---

## 2. Test by test

| Test | What | Result | Evidence |
|---|---|---|---|
| T9 | Every CREATE executes | PASS. 23 tables and 6 views in each of three databases | `T9_ddl_executes.txt` |
| T1 | Same insert token twice | **FAIL as designed, PASS after the fix** (section 3) | `T1_T2_dedup.txt`, `T1_T2_dedup_with_window_on_view_targets.txt` |
| T1b | Same, with a ClickHouse restart between the two inserts | PASS (14, 14, 14, 14 in all four tables) | `T1b_dedup_across_restart.txt` |
| T2 | Different token, byte-identical rows for the views | PASS: both are kept | same files |
| - | Same window with a new fork epoch (after a repair) | PASS: accepted | same files |
| T3 | Reorg repair | PASS: `trades`, both bar tables and trader totals identical before and after; 7 s | `T3_reorg_repair.sql`, `.txt` |
| T4 | Bloom and min-max indexes cut the read | PASS (section 4) | `bench_reads_baseline.tsv` |
| T6 | Board read with FINAL, including the 24-hour volume array | PASS (section 5) | `T6_board_result.txt` |
| T7 | Signed 256-bit sums through merges | PASS: 1e60 minus (1e60 - 1) = 1; +500 - 500 = 0; 4 rows merge to 2 | `T7_T8.txt` |
| T8 | Column TTL clears old block hashes | PASS: 200-day-old hash zeroed, 1-day-old kept | `T7_T8.txt` |
| T11 | Per-trader filter on normal and huge tokens, with and without a trader bloom index | Measured (section 6). Index added | `bench_reads_baseline.tsv`, `bench_reads_with_trader_bloom.tsv` |
| T12, T14 | Reserve accounting and the Axiom comparison | Done for 1 Pons V2 curve (see `04k`, decision 8 review). More tokens needed | `../liquidity-check/` |
| T5, T10 | A day of live ingestion; state against a recount | NOT RUN: they need the new indexer | |
| T13 | v3 and v4 liquidity rule | NOT RUN: needs the decoder | |

---

## 3. The de-duplication finding (T1)

This was the test the whole retry model rests on, and the design as written failed it.

| Step | `trades` | `candles_1m` | `candles_1h` | `token_trader_stats` |
|---|---|---|---|---|
| Window written once | 3 | 3 | 3 | 3 |
| Same window, same token again: as designed | 3 | **6** | **6** | **6** |
| Same step after the fix | 3 | 3 | 3 | 3 |

**Cause.** `non_replicated_deduplication_window` was set on `trades` only. The source insert was dropped, but the views still ran and their target tables had no window of their own, so they accepted the rows again.

**Fix.** The same setting on `candles_1m`, `candles_1h` and `token_trader_stats`. It is now in the generated DDL and applied to the `robinhood` database on ft-1.

**After the fix:** the retry is dropped in all four tables; a different token with identical rows is kept; the same window with a new fork epoch is accepted; a restart of ClickHouse between the two inserts changes nothing.

Risk R1 in `04j` is therefore closed for ClickHouse 25.3, with this condition written into the schema.

---

## 4. Reads (T4)

Warm runs. "Parts" and "granules" are what the server selected after the indexes. The benchmark table had 13 parts.

### Real tokens

| Read | Median token (8 trades) | 99th percentile token (793 trades) | Busiest real token (6,333 trades) |
|---|---|---|---|
| Newest 100 trades (TP1) | 512 rows, 1 part, 4 ms | 512 rows, 1 part, 5 ms | 512 rows, 1 part, 4 ms |
| Header windows (H2) | 1,024 rows, 9 ms | 2,048 rows, 30 ms | 1,024 rows, 8 ms |
| Chart from 1-minute bars (C1) | 1,024 rows, 6 ms | 2,048 rows, 24 ms | 1,024 rows, 6 ms |
| Chart from hourly bars (C2) | 1,024 rows, 6 ms | 1,024 rows, 22 ms | 1,024 rows, 5 ms |
| Sub-minute chart from trades (C3) | 512 rows, 6 ms | 1,024 rows, 22 ms | 1,024 rows, 6 ms |
| Top traders (TT1) | 1,024 rows, 7 ms | 1,024 rows, 25 ms | 1,024 rows, 7 ms |
| Early buyers (EB1) | 512 rows, 4 ms | 1,536 rows, 5 ms | 5,632 rows, 6 ms |
| Per-trader filter (TP3) | 512 rows, 4 ms | 1,536 rows, 4 ms | 512 rows, 3 ms |

The estimate in `04i` was 3,000 to 6,000 rows for the newest trades. Measured: 512, because the bloom filter left one part of 13.

### The synthetic 20-million-trade token

| Read | Rows read | Bytes | Time |
|---|---|---|---|
| Newest 100 trades (TP1) | 2,688 | 0.7 MiB | 13 ms |
| Header windows (H2) | 8,640 | 0.4 MiB | 44 ms |
| Chart, 2,880 five-minute bars (C1) | 15,808 | 3.3 MiB | 9 ms |
| Chart, hourly bars (C2) | 1,216 | 0.1 MiB | 7 ms |
| Sub-minute chart, 1,000 seconds (C3) | 23,652 (47 of 39,082 granules) | 1.9 MiB | 13 ms |
| Early buyers (EB1) | 28,160 | 4.5 MiB | 14 ms |
| Top traders, 199,220 traders (TT1) | 599,136 | 123 MiB | 161 ms |
| Recount of the token (K5, audit only) | 20,000,490 | 1.5 GiB | 922 ms |

So for a token 3,000 times larger than the busiest real one, the tape, header and every chart stay within tens of milliseconds. Top traders grows with the number of traders, as expected: 161 ms for 200,000 traders.

---

## 5. Board (T6)

Statement B1 with FINAL, on `token_board` holding the active set plus 30 unmerged windows of 300 updated tokens each.

| Active tokens in the table | Rows read | Bytes | Time | CPU |
|---|---|---|---|---|
| about 15,000 | 15,331 | 3.1 MiB | 17 to 20 ms | 16 to 20 ms |
| about 72,000 (89,000 rows with unmerged versions) | 88,825 | 18.4 MiB | 70 to 81 ms | 106 to 121 ms |

Once per 2 seconds that is about 1% of one core at 15,000 tokens and 5% at 72,000. The old board read 7.7 million rows per call (the authors' measurement).

Not covered: the eligibility TTL removing rows over days, and real row widths with every column filled.

---

## 6. Per-trader filter and creator marks (T11, product decision 5)

On the 20-million-trade token. "Light wallet" has about 100 trades; "heavy wallet" has 200,000 (1%).

| Read | Without a trader index | With a bloom index on `trader` |
|---|---|---|
| Per-trader tape, light wallet (TP3) | 20,000,490 rows, 393 MiB, 208 ms | 362,496 rows, 22 MiB, 169 ms |
| Per-trader tape, heavy wallet (TP3) | 86,656 rows, 14 MiB, 17 ms (stops after 200 rows) | same |
| Creator chart marks over 10 days, light wallet (M1) | 20,000,490 rows, 465 MiB, 318 ms | 362,496 rows, 16 MiB, 119 ms |
| Creator chart marks, heavy wallet (M1) | 20,000,490 rows, 2.2 GiB, 754 ms | 19,884,477 rows, 2.2 GiB, 763 ms |
| Real tokens (all three) | 512 to 6,656 rows, 3 to 8 ms | same |

**Decision.** The index is added to `trades`. It costs 26 MiB on a 1.64 GiB table (1.6%) and cuts the bytes read for a normal wallet on a huge token 18 times. It does not help a wallet that trades in every stretch of the token's history; that case is 750 ms on 20 million trades and has no cheap fix short of a second copy, which decision 5 defers until real usage shows a need.

Insert cost of the index was not measured separately.

---

## 7. Sizes measured

| Table | Rows | Compressed | Bytes per row | Estimate in `04i` |
|---|---|---|---|---|
| `trades` (real data only) | 8,292,024 | 576 MiB | 72.9 | 95 to 110 |
| `candles_1m` | 821,671 | 95 MiB | 121.5 | about 110 |
| `candles_1h` | 280,649 | 37 MiB | 138.9 | about 110 |
| `token_trader_stats` | 1,745,818 | 103 MiB | 61.6 | about 70 |
| Old `pulse_evm.trades`, same trades | 8,309,413 | 907 MiB | 114.5 | |

| Ratio measured on real data | Value | Assumed in `04i` |
|---|---|---|
| Trades per 1-minute bar | 10.1 | 3 to 5 |
| 1-hour bars per 1-minute bar | 0.34 | 0.2 |
| Trades per (token, trader) pair | 4.7 | 2 to 3 |
| Transaction hash share of `trades` | 31.9 of 72.9 bytes (44%) | a third |

The new `trades` table is 36% smaller than the old one for the same trades, while holding more (256-bit amounts, a second address, fee and tax, price, dollar rate). Bars are fewer than estimated; hourly bars are more.

These 11 days are September data, when the old lane decoded mostly Pons V2. The mix today is different, so the ratios are a first measurement, not a forecast.

---

## 8. What is still not measured

| Item | Needs |
|---|---|
| Live ingestion: parts per table, merge bytes, lag (T5) | The new indexer |
| State correctness against a recount (T10) | The new indexer |
| Sizes of `balances`, `token_state`, `cohort_members`, raw tables | The new indexer or the archive |
| Trade and holder-pair counts for the whole chain | Archive credentials |
| The same tests on ClickHouse 24.8 | Only if the database is to live on a 24.8 server |
| Liquidity for Flap, v2, v3, v4 | Decoders and more tokens |

---

## 9. Counts from the whole archive (2026-11-24)

Read straight from the Parquet archive in Azure Blob by the ft-1 ClickHouse, with a read-only token. Each full read of the 2.76 billion log rows took about 14 minutes. Files: `evidence/phase4/archive/` (`manifest_summary.txt`, `topic_counts.tsv`, `transfer_counts.tsv`).

### Sizes in the archive

| Dataset | Rows | Size | Bytes per row |
|---|---|---|---|
| Logs | 2,761,249,919 | 71.4 GB | 25.8 |
| Transactions | 1,228,551,712 | 61.2 GB | 49.8 |
| Blocks | 120,626,216 | 9.4 GB | 77.6 |

### Activity over time

| Logs per 1,000,000 blocks (about 1.2 days) | Value |
|---|---|
| Median | 20.4 million |
| 90th percentile | 44.2 million |
| Peak (blocks 54 to 55 million, early September) | 86.0 million |
| Last ten folders (November) | 8.8 to 12.5 million |

The chain peaked in September and has been quieter since. My earlier "20 to 53 million logs a day recently" (from 2 sampled blocks) was wrong: recent activity is about 8 to 10 million logs a day. The write load to design for is the September peak, about 70 million logs a day.

### Events

| Event | Rows | Emitting contracts |
|---|---|---|
| ERC-20 Transfer | 1,965,319,051 | 2,526,458 tokens |
| ERC-721 Transfer | about 90,405,000 | |
| Uniswap v3-style Swap | 248,724,654 | 431,669 |
| Uniswap v4 Swap | 225,914,761 | 1 (the pool manager) |
| Hook fee collected | 47,669,781 | 60 |
| Pons curve buy | 18,499,457 | 609,371 curves |
| Pons curve sell | 16,088,059 | 588,238 curves |
| Uniswap v2 Sync | 18,438,587 | 307,412 pairs |
| Uniswap v2 Swap | 18,000,714 | 307,108 pairs |
| Uniswap v4 pool created | 1,169,644 | |
| Pons token launched | 740,019 | |
| Uniswap v3 pool created | 465,861 | |
| Uniswap v2 pair created | 457,365 | |
| Flap token created | 398,832 | |
| Flap buy / sell | 999,303 / 489,922 | |

### What this settles

| Question | Earlier estimate | Measured |
|---|---|---|
| Swaps and curve trades in history | 0.25 to 0.5 billion | 528.7 million at most (v3 248.7 + v4 225.9 + curve 34.6 + v2 18.0 + Flap 1.5). The number of `trades` rows will be lower: a swap counts only when one side is a verified quote asset |
| Distinct (token, holder) pairs | 100 to 400 million | about 180 million (approximate count) |
| Distinct ERC-20 tokens with any transfer | not estimated | 2.53 million |
| Distinct wallets in transfers | not estimated | 21.4 million |
| Tokens that would get a page | 0.3 to 1 million | At least 1.14 million launch events (Pons 740,019 + Flap 398,832), plus pool-only tokens |

**A finding that changes the plan.** Uniswap v3-style swaps are 248.7 million rows, nearly half of all swaps, and the indexer had no v3 trade decoder (v3 was read only for prices). A full load without it would miss about half the trade volume, and adding a venue later means folding the whole chain again. The v3 and v2 trade decoders are therefore being added before the full load.

### Disk for the full load

| Table | Rows | Bytes per row (measured on ft-1 where available) | Size |
|---|---|---|---|
| `trades` | up to 529 million | 72.9 | up to 39 GB |
| `balances` | about 180 million after merges | about 36 (estimate) | about 6.5 GB, more while unmerged |
| Bars and trader totals | from the ratios in section 7 | | about 15 to 25 GB |
| `blocks` | 121 million | | about 3.5 GB |
| Raw rows of the folder being folded | up to 86 M logs and 13 M transactions | | up to about 5 GB at a time |

The ft-1 disk was 64 GiB. It is being grown to 256 GiB (Azure Standard SSD) for the load.

---

## 10. The new indexer live on ft-1 (2026-11-24)

`evm-fold`, built from branch `feat/hood-fold` (pull request 4895 into `robinhood`), writing to database `robinhood` on ft-1.

| Run | Source | Result |
|---|---|---|
| First build, 9 hours | Public RPC, 61 calls per 20-block window | 1.1 blocks a second against about 10 on chain. 270,000 blocks behind. Rate-limited (HTTP 429): about 16 s of RPC time per window. Data correct |
| Fixed build | Public RPC, 21 calls per window, fetch-ahead when behind | Caught up. 9 blocks behind the head (the 8-block safety depth plus one). RPC 141 ms typical, 6.8 s at the 95th percentile. ClickHouse 44 ms per window |
| With the WebSocket head signal | QuickNode socket as the "new block" signal, public RPC for the ordered reads | 521 headers in the first minute, no reconnects, no rate-limit responses in the first 42 windows, 8 blocks behind, commit lands a median of 2.1 s after the block's own timestamp |

Checks on the first run's data (kept as database `robinhood_run1`):

| Check | Result |
|---|---|
| Blocks contiguous | 36,200 of 36,200 |
| `token_state` against a recount from `trades` (test T10, small scale) | 80 of 80 tokens match on trades, buys and dollar volume |
| Bars and trader totals against trades | 8,613 in all four tables |
| Restart | Resumed from the checkpoint with the registry reloaded |
| Indexer memory and CPU | 15 MiB, 0.005 of a core |

Bugs found by running it: the per-minute dollar-rate rows were written with the wrong time unit (fixed, with a test); trades for tokens and pools created before the start block are skipped by design until the archive is loaded.

RPC facts measured: the public endpoint limits by method call, somewhere between 32 and 100 calls a second. The QuickNode endpoint on its free plan refuses log requests wider than 5 blocks but serves the block-header and log subscriptions and `debug_traceBlockByNumber`.

---

## 11. Loading the history: the sequential replay (2026-11-24)

The first way the history was loaded: the indexer in replay mode, one 1,000,000-block folder at a time, in block order. Code and runbook: branch `feat/hood-fold`, `docs/architecture/robinhood-v3/07-archive-replay.md`. Logs: `evidence/phase4/full-load/replay.log`.

| | Value |
|---|---|
| Trial, blocks 0 to 3 million | Rows loaded equal the archive manifest in all three folders; `token_state` equals a recount from `trades` for 5,827 of 5,827 tokens; bars and trader totals equal the trade count (1,113,635) |
| Full run | Started 08:25 UTC, stopped by me at 10:10 after 16 of 121 folders, when the parallel path was proven |
| Speed | 27 s for the first folder, 5 to 10 minutes per folder by folder 10. About 90,000 raw rows a second. Projected total: about 15 hours |
| Kept as | Database `robinhood_seq` on ft-1: blocks 0 to 15,999,999, 46.1 million trades. The reference the parallel path is compared with |

**Where the time went** (5 minutes of `system.query_log`): 20,462 single-token balance reads (75 s) and 7,135 single-token state reads (80 s), against about 12 s for all inserts. More than half of the wall time was one round trip per token. A batching fix was written (one read per window); it was not needed in the end because of section 12.

**Holder counts.** `token_state.holders` equals the count of positive balances in `balances` for 200 of 200 sampled tokens once the designed exclusions are applied (zero address, pool manager, Flap portal, the token's curve, hook contracts), and 300 of 300 in a second sample. Without the exclusions 172 of 200 match, which is what my first quick check saw.

**Bug found:** the supply of a token that never launched on a launchpad was counted only from the moment it was registered. Fixed in the live fold; the parallel path uses the sum of balances.

---

## 12. Loading the history: the parallel backfill (2026-11-24)

Anand asked for the backfill to be much faster. The observation that made it possible: during a backfill almost nothing needs running state.

| Table | Needs block order? | How it is loaded |
|---|---|---|
| `balances` | No, it is a sum | Plain SQL straight from Blob, 4 folders at a time |
| `trades` | No, once every token, pool and dollar rate is known | 6 stateless workers, one folder each |
| Bars, trader totals | No, they are views on `trades` | Fill as trades land |
| `tokens`, `pools`, `token_events`, `quote_prices_1m` | Light | A pre-pass over the launch, pool-creation and pricing-pool logs only |
| `token_state` | Only the final row matters | Built once at the end, 8 builders in parallel |

Design note and runbook: `docs/architecture/robinhood-v3/08-parallel-backfill.md` on the branch. Logs: `evidence/phase4/full-load/` (`balances.log`, `parallel2.log`, `parallel_last_folder.log`, the `*_at.txt` time stamps).

### It gives the same answer as the sequential path

Blocks 0 to 2,999,999, parallel (`rh_par`) against sequential (`rh_trial`): `evidence/phase4/full-load/compare_parallel_vs_sequential_0_3M_with_state.txt`.

| Table | Parallel | Sequential | Equal |
|---|---|---|---|
| `balances` | 436,455 | 436,455 | yes |
| `candles_1m` | 216,517 | 216,517 | yes |
| `candles_1h` | 28,861 | 28,861 | yes |
| `token_trader_stats` | 320,173 | 320,173 | yes |
| `tokens` | 6,212 | 6,212 | yes |
| `pools` | 7,350 | 7,350 | yes |
| `token_events` | 6,568 | 6,568 | yes |
| `token_state` (figures) | 6,212 | 6,212 | yes |
| `trades` | 1,113,635 | 1,113,635 | Same rows. One column, the dollar rate, differed in the last floating-point digit on 146,555 rows (1.7060890163089623e-15 against ...625e-15). Fixed in the code before the full run |

### The full run

| Phase | Time (UTC) | Duration | Result |
|---|---|---|---|
| Balances, SQL, 4 at a time | 10:21 to 10:33 | 11.4 min | 181,137,296 rows, 4.31 GiB, from 1.97 billion transfers. Each folder verified against an independent scan before publishing |
| Tokens and pools pre-pass | 10:36 to 11:01 | 24 min | 2,212,294 tokens, 1,771,096 pools through block 119,999,999 |
| Dollar rates pre-pass | 11:02 to 11:28 | 25 min | 3.1 million per-minute rates for 58 assets, 2026-05-23 to 2026-11-21 |
| Trades, 6 workers | 11:28 to 12:00 | about 32 min | 403,499,110 trades, 0 worker failures of 120 |
| Last, shorter folder | about 12:01 to 12:04 | about 3 min | 398,554 trades |
| Token state | started 12:08 | see section 13 | |

Total for everything except token state: about 1 hour 35 minutes. The sequential path was on course for about 15 hours.

### What is in the database after the load

| Table | Rows | Size |
|---|---|---|
| `trades` | 403,897,664 | 27.97 GiB |
| `candles_1m` | 57,798,400 | 7.61 GiB |
| `token_trader_stats` | 82,593,476 | 5.16 GiB |
| `balances` | 181,137,296 | 4.31 GiB |
| `candles_1h` | 9,608,188 | 1.70 GiB |
| `token_events` | 2,731,928 | 242 MiB |
| `pools` | 1,772,838 | 214 MiB |
| `tokens` | 2,213,827 | 203 MiB |
| `quote_prices_1m` | 3,119,091 | 26 MiB |
| Total | | about 47.5 GiB |

Verification: trades in the table equal trades the workers decoded, 403,897,664 on both sides.

| Estimate in `04i` | Estimated | Measured |
|---|---|---|
| Whole database after the full load | 60 to 130 GB | about 47.5 GiB before token state |
| Trades | 0.25 to 0.5 billion | 403.9 million |
| Holder pairs | 100 to 400 million | 181.1 million |
| Tokens with a page | 0.3 to 1 million | 2.21 million. The estimate counted launchpad tokens only; pool-only tokens (product decision 9) double it |
| The handoff document's estimate | 350 to 500 GB | |

### Faults found by running it, all fixed

| Fault | Effect | Fix |
|---|---|---|
| The archive's last folder is shorter than 1,000,000 blocks and has a different name | The balances script, the registry pre-pass and two more scripts failed on folder 121 | The folder end is now a wildcard everywhere |
| The driver's "where did we stop" query mixed a signed and an unsigned type | The replay driver exited after 9 seconds on its first run | One-line fix |
| Dollar rate differed in the last bit between the two paths | Hash of `trades` differed | Lossless float reads and one shared expression |
| Worker memory limit of 6 GiB | The full registry (2.2 M tokens, 1.8 M pools) takes about 6.7 GiB in memory | Limit raised to 12 GiB before the trade phase |

### Known limits of this first parallel run

| Limit | Detail |
|---|---|
| The pre-pass is the slow part | 49 of the 95 minutes. It reads one folder at a time; the node sat at 7% CPU. Reading several folders at once should bring it to roughly 10 minutes. Not done yet |
| A few curve trades could not be placed | Workers reported 28 to 193 per 100,000-block window (out of about 700,000 trades): a trade on a curve contract whose launch is not in the registry. Not investigated yet |
| The sequential reference predates one pricing change | So a comparison of the full run with `robinhood_seq` may differ in dollar columns for a stated reason. Not run yet |
| The coding agent ran out of working memory near the end | Its last commits (token-state builder, supply fix) were pushed and compile, but its final test run was not confirmed by it |

---

## 13. Infrastructure used on the testing cluster (2026-11-24)

All on cluster `staging`, namespace `ft-1`. Nothing in production was touched.

| Change | Detail | Undo |
|---|---|---|
| Cluster started | It was stopped | `az aks stop` |
| Node pool `ft1evm` scaled 0 to 1 | 4 vCPU, not autoscaled | scale to 0 |
| Node pool `ft1evmxl` added | One 16 vCPU / 64 GiB ARM node, about $0.56 an hour, for the load | delete the pool |
| ClickHouse disk | 64 GiB to 256 GiB, online | cannot shrink |
| ClickHouse limits | 3 CPU / 8 GiB to 12 CPU / 48 GiB; server memory 6 GB to 44 GB; threads 4 to 12 | re-apply the manifest |
| Small node cordoned | So ClickHouse moved to the large node | uncordon |
| Tenant quota `tenant-budget` | CPU limit 20 to 48, memory 42 to 120 GiB | patch back |
| Secrets added | `evm-fold-secrets` (QuickNode URLs), `hood-blob-sas` (read-only archive token, expires 2026-12-08) | delete |
| Databases | `robinhood` (the full parallel load), `robinhood_seq`, `robinhood_live1`, `robinhood_run1`, `rh_trial`, `rh_par`, `rh_bench`, `rh_test`; `pulse_evm` untouched | drop |

CI runs on other people's pull requests were cancelled twice at Anand's request to free the build runner, and re-run afterwards.

---

## 14. Token state and verification of the full load (2026-11-24)

| Step | Time | Result |
|---|---|---|
| Two input tables from Blob (Flap progress reports, Uniswap v2 reserve updates) | 7 min | 1,488,803 and 18,438,587 rows, 121 folders, no problems |
| Eight state builders in parallel | 5 to 7.5 min each | 2,213,827 `token_state` rows, one per token |
| Hand-over checkpoint | seconds | Block 120,626,215 with its real hash, so the live indexer starts at 120,626,216 |

Whole parallel load, wall clock: 10:21 to 12:23 UTC, about 2 hours. Projected for the sequential replay: about 15 hours.

### Verification on the full data (`evidence/phase4/full-load/full_load_verification.txt`)

| Check | Result |
|---|---|
| `token_state` against a recount from `trades`, every token that traded | 1,801,687 of 1,801,687 match on trades, buys, dollar volume and last trade block |
| Bars and trader totals against trades | 403,897,664 in `trades`, `candles_1m`, `candles_1h` and `token_trader_stats` |
| Trades stored against trades the workers decoded | Equal |
| Trial on blocks 0 to 3 million: parallel `token_state` against sequential | 6,212 of 6,212 equal |

### What the chain looks like in the new schema

| | Value |
|---|---|
| Trades by venue | Uniswap v4 195,876,446; Uniswap v3 156,812,895; Pons curve 34,533,787; Uniswap v2 15,185,733; Flap 1,488,803 |
| Trades with a dollar value | 403.5 of 403.9 million |
| Tokens | 1,168,252 pool-only; 1,045,522 launchpad; 53 tokenized stocks |
| Trades per token | median 7; 90th percentile 208; 99th 3,161; 99.9th 32,103; largest 7,029,246 |
| Busiest token | 7,029,246 trades, 293,086 traders |
| Tokens eligible for the board at the archive's end | 12,334 (8,075 new, 13 graduating, 4,246 graduated) of 38,453 rows in `token_board` |

Not placed: 53,729 curve trades (0.16% of 34.59 million curve events in the archive). They are trades on a curve contract whose launch is not in the registry. Not investigated yet.

---

## 15. Read tests on the full chain (2026-11-24)

The schema verdict. Statements from `04g`, run on database `robinhood` holding the whole chain, warm, on the 16 vCPU node. File: `evidence/phase4/ft1-tests/bench_reads_full_chain.tsv`. Run BEFORE closed months were merged to one part: `trades` had 51 parts in 7 month partitions, `candles_1m` 37.

| Read | Median token (7 trades) | 99th percentile (3,204 trades) | 99.9th percentile (31,882 trades) | Busiest (7,029,246 trades) |
|---|---|---|---|---|
| Header state (T2) | 256 rows, 10 ms | 256 rows, 10 ms | 256 rows, 11 ms | 511 rows, 10 ms |
| Header windows (H2) | 3,072 rows, 8 ms | 1,024 rows, 32 ms | 3,072 rows, 7 ms | 7,168 rows, 8 ms |
| Newest 100 trades (TP1) | 1,024 rows, 6 ms | 2,560 rows, 7 ms | 14,336 rows, 12 ms | 37,888 rows, 22 ms |
| Per-trader tape (TP3) | 512 rows, 6 ms | 512 rows, 5 ms | 18,944 rows, 10 ms | 125,894 rows, 19 ms |
| Chart, 1-minute bars, 7 days (C1) | 2,048 rows, 7 ms | 2,048 rows, 24 ms | 4,096 rows, 7 ms | 16,384 rows, 9 ms |
| Chart, hourly bars (C2) | 2,048 rows, 6 ms | 2,048 rows, 22 ms | 15,738 rows, 8 ms | 23,902 rows, 8 ms |
| Sub-minute chart, 1,000 s (C3) | 512 rows, 6 ms | 512 rows, 23 ms | 512 rows, 6 ms | 1,536 rows, 6 ms |
| Top 100 holders (HO1) | 1,024 rows, 4 ms | 2,048 rows, 16 ms | 15,360 rows, 5 ms | 575,488 rows, 54 ms |
| Top traders (TT1) | 2,048 rows, 8 ms | 4,096 rows, 26 ms | 19,456 rows, 10 ms | 667,648 rows, 79 ms |
| Early buyers (EB1) | 1,024 rows, 6 ms | 5,632 rows, 8 ms | 25,514 rows, 11 ms | 233,336 rows, 23 ms |
| Creator marks, 7 days (M1) | 512 rows, 6 ms | 0 rows, 5 ms | 5,632 rows, 7 ms | 411,058 rows, 32 ms |

| Board (B1), `evidence/phase4/ft1-tests/board_full_chain.txt` | Value |
|---|---|
| Rows read | 38,453 (the whole `token_board`) |
| Bytes | 16.6 MiB |
| Time | 34 to 38 ms, 51 to 56 ms of CPU |
| Rows returned | 213 (100 new, 13 graduating, 100 graduated) |

**Reading of the results.**

- Every user-facing read is under 100 ms on the largest token on the chain. The slowest is top traders at 79 to 95 ms for tokens with 200,000 to 290,000 traders.
- A token's size barely changes the header, the charts and the tape: the header is 10 ms from 7 trades to 7 million.
- Reads that list a token's whole set of holders or traders grow with that set, as designed: 54 ms for 575,000 holder rows.
- The newest-trades read touched 48 parts on the busiest token. That is the unmerged case. Section 16 has the figures after the closed months were merged.
- The old board read 7.7 million rows per call (the authors' measurement). This one reads 38,453.

Not measured in this run: search (the test harness did not bind its text parameter; the statement itself was type-checked and its compute cost measured in section 9 of `04k`), and statements that need the live indexer's data.

### Against the estimates in `04i`

| Read | Estimated | Measured at full size |
|---|---|---|
| Board | 20,000 to 100,000 rows | 38,453 rows, 34 to 38 ms |
| Header state | 1,300 to 2,600 rows | 256 to 511 rows |
| Newest trades | 3,000 to 6,000 rows | 1,024 rows for a median token; 37,888 for the busiest, before month merges |
| Top traders | traders of the token plus 8,000 to 15,000 | 667,648 rows for 293,086 traders |

---

## 16. After merging closed months, and back on the small node (2026-11-24)

### Closed months merged to one part

The design says each finished month of `trades` and `candles_1m` is merged to a single part (`04f`). Done once for the months before November: 770 seconds for about 26 GiB.

| Table | Parts before | Parts after |
|---|---|---|
| `trades` | 51 | 15 (one per closed month, the rest in the open month) |
| `candles_1m` | 37 | 12 |

| Read on the busiest token (7.03 M trades) | Before the merge | After |
|---|---|---|
| Newest 100 trades (TP1) | 37,888 rows, 48 parts, 22 ms | 13,839 rows, 13 parts, 12 ms |
| Early buyers (EB1) | 233,336 rows, 48 parts, 23 ms | 115,840 rows, 13 parts, 13 ms |
| Per-trader tape (TP3) | 125,894 rows, 19 ms | 86,528 rows, 14 ms |
| Median token, newest trades | 1,024 rows, 2 parts, 6 ms | 512 rows, 1 part, 5 ms |

File: `evidence/phase4/ft1-tests/bench_reads_full_chain_after_merge.tsv`.

The remaining parts for the busiest token are in the open month. The 13 parts it still touches are the floor the design accepts for a token that trades in every month.

### The same reads on the original 4 vCPU node

After the load, ClickHouse was moved back to the 4 vCPU node with its original limits (3 CPU, 8 GiB, 6 GB server memory). Busiest token, three runs each (`evidence/phase4/ft1-tests/small_node_recheck.txt`):

| Read | First run (cold) | Second and third run |
|---|---|---|
| Header state | 249 ms | 12 to 13 ms |
| Newest 100 trades | 627 ms | 12 ms |
| Top 100 holders | 383 ms | 41 to 48 ms |
| Top traders | 513 ms | 48 to 57 ms |

Warm reads are the same on the small node as on the large one. The first read after a restart is slower because nothing is cached. The large node was needed for the load, not for serving reads.

### Live catch-up: started, then stopped on purpose

The live indexer started from the hand-over checkpoint (block 120,626,216) with the full registry (2,213,827 tokens, 1,772,838 pools) and reported no unplaced trades. On the public RPC it ran at 6.5 to 8.5 blocks a second against about 10 produced, with 78 rate-limit responses in 150 seconds, so the 1.6 million block gap to the chain head was not closing. It was stopped at block 120,632,459.

Closing that gap needs a paid RPC plan or a download of the gap the way the archive was made. It is not needed to judge the schema: it is about 1.3% more data. Anand agreed to stop here (2026-11-24).

### Infrastructure at the end

| Item | State |
|---|---|
| 16 vCPU node pool `ft1evmxl` | Deleted |
| ClickHouse | Back on the 4 vCPU node, original limits and settings |
| Tenant quota | Restored to its original values |
| Live indexer `evm-fold` | Scaled to 0 |
| Disk | 256 GiB, 185 GiB free. It cannot be shrunk |
| Still running and billing | The testing cluster and the one 4 vCPU node |
| Data kept on the ft-1 disk | `robinhood` (the full chain), `robinhood_seq`, `robinhood_live1`, `robinhood_run1`, the scratch databases, and the untouched `pulse_evm` |

---

## 17. Verdict on the schema

Measured on the whole chain: 120.6 million blocks, 403.9 million trades, 181.1 million holder rows, 2.21 million tokens.

| Question | Answer | Evidence |
|---|---|---|
| Does it hold the whole chain? | Yes, in about 47.5 GiB | Section 12 |
| Are reads fast at full size? | Yes. Under 100 ms for every user-facing read on the busiest token; 4 to 12 ms for a typical token | Sections 15 and 16 |
| Is the board cheap? | Yes. 38,453 rows in 34 to 38 ms, against 7.7 million rows per call in the old code | Section 15 |
| Is the stored state right? | Yes. 1,801,687 of 1,801,687 tokens equal a recount; bars and totals equal the trade count | Section 14 |
| Is a retry safe? | Yes, after one fix to the DDL | Section 3 |
| Can a reorganisation be repaired? | Yes on 28 million rows. Not tested at full size | Section 2 |
| Can the history be loaded quickly? | Yes: about 2 hours in parallel | Section 12 |
| Does live ingestion keep up? | At the chain head, yes, 2 seconds behind. A long catch-up needs a better RPC | Sections 10 and 16 |

**Still open, in order of importance.**

| # | Item |
|---|---|
| 1 | A paid RPC source, for catch-up and for steady running without rate-limit spikes |
| 2 | 53,729 curve trades (0.16%) not placed: find which contracts they belong to |
| 3 | Merge and write load under days of live running (test T5): only hours were observed |
| 4 | Reorg repair at full size (test T3 was run on 28 million rows) |
| 5 | The pre-pass of the parallel backfill is 49 of its 120 minutes and reads one folder at a time |
| 6 | Decoders not built: liquidity for Uniswap v3 and v4, cohort detectors, token names and images |
| 7 | The API still reads the old tables; no screen shows the new data |
| 8 | Everything was run on ClickHouse 25.3; production is 24.8 |
| 9 | Pull request 4895 is open and not merged; its last commits were not confirmed by a test run |

---

## 16. Rebuild from Blob on the corrected code (2026-11-25)

After the review fixes (X01 to X04) the stale databases were deleted (`pulse_evm` kept) and `robinhood` was rebuilt from the Blob archive with the same parallel method. Full results: `evidence/rebuild-2026-11-25/RESULTS.md`.

| | Result |
|---|---|
| Load time | About 2 h 05 min: balances 11 min, trades 1 h 22 min (6 workers), token state 16 min, month merge 12 min |
| Trades | 403,897,664 stored = decoded; 0 duplicate keys |
| Token state vs recount | 1,801,687 of 1,801,687 |
| Bars and trader totals | Equal to trades |
| Flap / routers / unknown | 398,470 Flap tokens all with a launch; 0 router traders; no "not known" value shown as zero |
| Live after the hand-over | Started at block 120,626,216; 58,384 blocks with no gap and no duplicate by 12:00 IST; state of 1,360 live-traded tokens equals a recount |
| ClickHouse writes, 3 h | 15,999 inserts, 0 errors, 2 ms typical, 20 ms worst |
| Old vs new | All 8,292,024 `pulse_evm` trades present; every difference explained by a design rule |
| Live push | 0.26 ms socket to Redis, 0 frames lost, over 50 minutes; stopped by QuickNode's daily limit |
