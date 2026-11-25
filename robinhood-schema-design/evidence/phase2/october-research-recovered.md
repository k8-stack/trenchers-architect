# October 2026 research, recovered for the Robinhood schema design

Phase 2 input. Written 2026-11-23. Read-only document research. Nothing was run on any database.

**What this is.** A recovery of what the October 2026 ClickHouse program learned about how the Trenchers application reads the Solana database. It is meant so that the Robinhood schema work does not redo that research.

**How to read the numbers.**

- Every number below comes from a file in `/home/anand/TrenchersAI/architect/clickhouse-optimization/` (called OCT below). The file and the section are given next to it.
- The October measurements were taken on many different days (09-30, 10-05, 10-07, 10-15, 10-19, 10-25 and others). Each number carries its date. Numbers from different days must not be compared as if they were one baseline.
- "TB" in the October files is `read_bytes` from `system.query_log`: uncompressed column bytes the query processed. Issue 6 measured that for cache-resident reads this overstates the physical cost a lot (section 4, issue 6).
- Where two files disagree, both are given and the disagreement is stated.
- INFERRED means I derived it from the files and the file does not say it.
- The October program ran on ClickHouse 24.8.14.39, single node, 4 CPUs, 24 GiB (OCT `CONTEXT.md` section 7, `tables/INVENTORY.md`). Phase 1 (`01-solana-database-audit.md`) says the same server is still 24.8.14.39 with 4 CPUs and 24 GiB on 2026-11-23.

**Source shorthand.**

| Code | File under OCT |
|---|---|
| CTX | `CONTEXT.md` |
| WM | `workload-map.md` (WM 3A to 3J are its investigation sections, WM 5.1 the ten causes, WM 8 the surviving workload) |
| CAT | `queries/CATALOGUE.md` (CAT #n = rank n of 49 families, day 2026-09-30) |
| Q/name | `queries/<name>.md` |
| S01 to S17 | `solving/01-...` to `solving/17-...` (one file per issue) |
| S05b, S05c, S05d | `solving/05-measure-2026-10-25.md`, `05-redesign-under-0.5tb.md`, `05-code-research-2026-10-25.md` |
| S07b | `solving/07-ath-candles-1m-relayout.md` |
| STL | `solving/solved-todo-later.md` |
| INV | `tables/INVENTORY.md` |
| SCH | `tables/SCHEMA.md` |
| T/name | `tables/<name>.md` (table card) |
| TRP | `tables/transfers-rebuild-plan.md` |
| DEC | `redesign/DECISIONS.md` |
| R12, R34 | `redesign/R1-R2-counters-and-fees.md`, `redesign/R3-R4-fee-state-and-bots.md` |
| BKL | `redesign/BACKLOG.md` |
| FIN | `final-production-clickhouse.md` |
| LED | `LEDGER.md` |
| P1AUD | `/home/anand/TrenchersAI/architect/robinhood-schema-design/01-solana-database-audit.md` (Phase 1, not October) |

---

## Table of contents

1. Query family inventory
2. Production SQL
3. Known bottlenecks and root causes
4. What was changed and what happened (17 issues, plus table re-layouts)
5. Product requirements and decisions that constrain the schema
6. Schema ideas already on file (candidates, not decisions)
7. Gaps and stale numbers

---

## 1. Query family inventory

Reading guide for the table.

- **Caller.** "idx-bg" is a st-indexer background job (priority 10). "idx-int" is a st-indexer HTTP route serving a user (priority 1). "api" is st-api. "bot" is st-botd. "ops" is the ops MCP read-only user. In October, background jobs were 85.0% of the bytes (58.41 of 68.74 TB/day on 10-04 to 10-05, WM 2), users were 6.8%.
- **Cost.** "calls/day, TB or GB/day, rows read per call, p95, kills". Kills are queries cancelled at their time limit (code 159) unless said otherwise. The date of each measurement is in the cell.
- **After.** Where an issue changed the family, the after number is in the same cell.
- Families marked NOT ASKED BY A USER are work the indexer did for itself. They were mostly removed or moved to memory. They are listed because the new schema must not recreate them.

### 1.1 Counters, fees, coverage, completeness

| Family | Feature or job served | Caller | Tables read | Filter columns | What it returns | Measured cost in October | Source |
|---|---|---|---|---|---|---|---|
| `counters_rebuild` | Lifetime counters on a token card (trades, buys, sells, SOL volume, venue fees). NOT ASKED BY A USER: 99.9% of calls were a post-write audit of the rollup answer | idx-bg (gap healer 30 s sweeps, coverage commit, walk settle, heal finish) | `pulse.trades` | `mint`, `slot >=` and `block_time >=` (lifecycle floor), `slot <=`; dedup `LIMIT 1 BY signature, event_index` | 1 row of 5 sums | 09-30: 19,892 calls, 22,460.7 GB, 8.77 M rows/call, 0.87 rows returned, p95 15,004 ms, 2,633 kills (CAT #1). 10-04/05 window: 20,026 calls, 26.44 TB, 10.77 M rows/call, p95 15,011 ms, 2,875 kills (WM 4.2). 10-06: 20,852 calls, 22.84 TB, 9.1 M rows/call, 2,177 kills (S01 2.1). After: 0.91 TB/day on 10-15 (S01 11); about 0.8 TB/day at close 10-18; reopened 10-20 at 1 to 1.5 TB/day (S01 11) | WM 3A, CAT #1, Q/counters_rebuild, S01 |
| `counters_bound_shadow` | 1% sampled tripwire proving the lifecycle floor drops no rows. NOT ASKED BY A USER | idx-bg | `pulse.trades` | `mint` only (unbounded by design) | 1 row | 09-30: 172 calls, 219.2 GB, 19.75 M rows/call (CAT #24). 10-06: 197 calls, 0.24 TB (S01 2.2). 10-15: 0.01 TB (S01 11) | CAT #24, Q/counters_bound_shadow |
| `mint_daily_counters` (counters arm) | Rollup read that gives a card its lifetime counters | idx-bg | `pulse.mint_daily` | `mint` | 1 row of sums | 09-30: 42,940 calls, 393.2 GB, 159.6 k rows/call, p95 41 ms (CAT #19). 10-15: 0.07 TB/day (S01 11) | CAT #19, S01 |
| `mint_daily_coverage` (coverage arm) | Earliest slot, latest slot and trade count of a token (backfill and completeness decisions) | idx-bg | `pulse.mint_daily` | `mint` | 1 row: min(min_slot), max(max_slot), sum(trades) | 09-30: 92,634 calls, 799.9 GB, 160.0 k rows/call, p95 29 ms, 7 kills (CAT #13). 10-06: 97,926 calls, 0.991 TB, 187 k rows/call, 45 parts avg (S04 2.1). After the `mint_daily` re-layout on 10-12 12:25Z: 2,099 reads, avg 2,638 rows and 167 KiB, p50 3 ms, was 225,920 to 236,521 rows (S04 19). 10-16: avg 8,048 rows (S04 20) | CAT #13, S04 |
| `exec_fee` | "Global Fees Paid" on cards, fee filter, and the bot fee floor (48 bots). NOT ASKED BY A USER: re-reads a total that ingestion already computed | idx-bg (coverage sweep when a token settles) | `pulse.trades` | `mint`, `slot >=`, `block_time >=`; dedup keeps the largest fee row | 1 row (sum of fee legs, overflow flag) | 09-30: 26,290 calls, 3,536.5 GB, 1.31 M rows/call, p95 309 ms, 82 kills (CAT #3). 10-04/05: 34,840 calls, 7.83 TB, 147 kills (WM 3B). 10-06: 35,825 calls, 7.75 TB, 152 kills (S02 1). Peak 22.4 TB on 10-02 (S02 2.1). After: reads gone (CTX 5.2, S02 status) | WM 3B, CAT #3, S02 |
| `coverage_lookup`, mint probe (unfloored and floored) | Decide whether to settle a token, write its coverage row, or start a paid walk | idx-bg (30 s sweep, up to 128 probes) | `pulse.trades` | `mint`, optional `slot >=` and `block_time >=` | 1 row: min(slot), max(slot), count() | 09-30: 37,915 calls, 2,053.4 GB, 1.02 M rows/call (CAT #5). 10-06: unfloored 1,363 calls, 1.286 TB, 17.8 M rows/call; floored 33,053 calls, about 0 TB, 270 rows/call (S04 2.1). 10-05 spike: unfloored 11,730 calls, 10.91 TB (S04 2.2). After: 31 unfloored calls on 10-16 (S04 20) | WM 3C, CAT #5, S04 |
| `coverage_lookup`, `pool_coverage` | Decide whether to walk the history of a quote-asset card's primary pool. NOT ASKED BY A USER: no walk ever started | idx-bg (retry every 300 s) | `pulse.trades` | `mint`, `pool`, `slot >=`, `block_time >=` | 1 row: min, max, count, argMax(venue, slot) | 09-30: 498 calls, 810.4 GB, 25.53 M rows/call, p95 5,001 ms, 60 kills (CAT #12). 10-04/05: 2,936 calls, 8.12 TB, 700 kills (WM 3C). 10-06: 1,503 calls, 4.085 TB, 495 kills (S04 2.1). After: 0 since 10-12 12:21Z (S04 19) | WM 3C, CAT #12, S04 |
| `cohort_birth` (raw first-trade probe) | Launch anchor of a token with no create row. NOT ASKED BY A USER | idx-bg (cohort sweep, up to 40 mints per 30 s) | `pulse.trades` | `mint` only | 1 row: min(slot) | 09-30: 2,361 calls, 2,066.3 GB, 16.55 M rows/call (CAT #4). 10-07: 2,286 calls, 2.175 TB, 18.0 M rows (S05 2.1). After: 9 first-trade scans on 10-16 (S04 20) | CAT #4, S04, S05 |
| `terminal_completeness` | "Full history loaded" badge on the chart; WS status push every 5 s for up to 32 rooms | idx-int (status lane) | `pulse.coverage` | `mint` | newest row: birth_slot, have_from, have_to, reached_birth | 09-30: 228,949 calls, 696.6 GB, 55.4 k rows/call, 84% no row (CAT #15). 10-04/05: 233,453 calls, 0.53 TB (WM 3C). 10-06: 271,837 calls, 0.727 TB (S04 2.1). After: 18,183 calls, 0.05 TB (10-10, S04 15); 44 GB (10-16, S04 20). About 2,000 pre-warmed rooms for 11.2 viewers (S04 2.3) | WM 3C, CAT #15, S04 |
| `prior_coverage`, cohort `have_from` | Guard against regressing `reached_birth`; cohort reconstruction input | idx-bg | `pulse.coverage` | `mint` | newest row | 09-30: 7,062 calls, 22.2 GB; 10,784 calls, 33.2 GB (CAT #44, #40). 10-06: 11,845 calls, 0.032 TB; 29,060 calls, 0.076 TB (S04 2.1) | CAT #44, #40, S04 |
| `counters_reconcile` (new, issue 1) | Daily proof that every (token, day) rollup cell equals deduplicated raw trades; also a fingerprint column | idx-bg (once per day partition, plus re-checks of late-touched days) | `pulse.trades` (one day partition), `pulse.mint_daily` | day, slot chunks of 20,000; `GROUP BY mint` | per-cell sums, fingerprint | First prod run 10-08: 7 days in 235 s, 28.9 GB, 664,343 cells agree, 1,228 disagree (S01 11). 10-15: 0.18 TB/day (S01 11). Steady state estimate about 4.1 GB per production day (S01 11) | S01 |
| `card_base`, `card_base_bulk`, `card_base_probe` (new, issue 1) | Exact card counters: one lifetime read per card appearance, one bulk read of `mint_daily` at boot | idx-bg | `pulse.mint_daily` | `mint` | lifetime sums | 10-15: 0.02 TB/day (S01 11). 10-27: `card_base_bulk` 0.39 TB, 215 queries, 5x its usual 0.07 (S17 2) | S01, S17 |
| `zero_exact_verify` (new, issue 4) | Next-day proof that a served "zero trades" was right: 200 mints per day | idx-bg (about 02:00 UTC) | `pulse.trades` (one partition per day) | partition day, mint list | counts | One read of 200 mints: 18.97 M rows, 1.18 GiB, 1.2 s (S04 17). 10-25: 0.001 TB (S04) | S04 |

### 1.2 Launch cohorts, dev ratio, insiders, identity

| Family | Feature or job served | Caller | Tables read | Filter columns | What it returns | Measured cost in October | Source |
|---|---|---|---|---|---|---|---|
| `cohort_backfill`, bundle scan (`bundle_buyers_window`) | Bundler set of a token not seen born: slots in the launch window with at least 4 signatures, distinct buyers | idx-bg | `pulse.trades` UNION ALL `pulse.trades_unpriced` | `mint`, `slot` range of 27,000 slots from the create slot, `ohlc_side_pool = 0`, venue and ix filters; unpriced leg `reason IN (...)` | up to about 18 rows (buyers per qualifying slot) | 09-30: 16,683 calls, 1,463.3 GB, 1.28 M rows/call, 60.8% empty (CAT #8). 10-07: 25,248 calls, 2.763 TB, 1.56 M rows/call, p95 890 ms (S05 2.1). 10-25: 56,857 calls, 4.81 TiB, 1.33 M rows/call (S05b 0). Need per call: about 215 rows or 15 KB, read 93 MB (S05b 5). After TRE-8136 steps: about 4.8 MB per call and 0.62 TB read by about 14:30Z on 10-28, a pace of about 1.1 TB/day for both cohort lanes together (S16 13) | WM 3F, CAT #8, S05, S05b, S16 |
| `cohort_birth`, sniper scan | Snipers: buyers in the first 6 slots after create | idx-bg | `pulse.trades` UNION ALL `pulse.trades_unpriced` | `mint`, `slot` in create..create+5 | 1 to 5 rows | 10-25: 56,856 calls, 3.05 TiB, 1.10 M rows/call; need about 4 rows (S05b 0, 5). 10-28 after fixes: 0.06 TB, 28 K calls, 2.1 MB per call (S16 13) | S05b, S16 |
| `cohort_persisted` (read-back) | Stored cohort of a returning token | idx-bg | `pulse.cohorts` | `mint` (`ORDER BY updated_at DESC LIMIT 1`) | one row with arrays: snipers, bundlers, insiders, rule stamps | 09-30: 19,510 calls, 129.2 GB, 39.6 k rows/call (CAT #31). 10-07: 28,227 calls, 0.268 TB (S05 2.1). 10-25: 87,235 calls, 1.03 TiB, 23.6 k rows, 12.9 MB per call, 12 granules, 17 parts (S05b 1) | CAT #31, S05, S05b |
| `cohort_transfers` (DBC airdrop arm) | Airdrop bundlers for Meteora DBC launches | idx-bg | `pulse.transfers` | `mint IN`, `slot` range, later `block_time` bounds | transfer rows | 09-30: 376 calls, 156.2 GB, 7.65 M rows/call, p95 14,946 ms (CAT #28). 10-07: 694 calls, 0.334 TB, 8.69 M rows, 560 partitions avg (S05 2.1). After the era bound: 96 calls, avg 11 MiB (was about 495 MB) in the first 35 minutes on 10-17 (STL issue 5) | CAT #28, S05 |
| Coverage guard for transfers (`cohort_backfill`) | "Is `pulse.transfers` complete for the last 45 days": hole detection in 25-slot buckets. NOT ASKED BY A USER | idx-bg (about every 5.6 min) | `pulse.transfers` (45 days, scanned twice) | `block_time >= now() - 45 DAY`, `source IN (...)` | holes list, freshness flag | 10-25: 258 calls, 1.02 TiB, 273 M rows per call, mostly cold blob (S05b 1, 3d) | S05b |
| `cohort_buys` (launch-window buys) | Buyers in the first slots, cheap path | idx-bg | `pulse.trades` | `mint`, small slot window | about 5 rows | 09-30: 17,059 calls, 12.6 GB, 9.5 k rows/call (CAT #45); verdict OK | CAT #45 |
| `dev_ratio` (fast lane, 300 s sweep, non-birth list) | "This dev migrated X of Y tokens" badge and two filters. No bot reads it | idx-bg | `pulse.creates`, `pulse.graduations` | creator | counts per creator | 10-07: about 27,400 calls, 1.90 TB, 0.70 M rows/call (S05 1). Per day the answer changed 63,268 times and was asked 139,579 creator-times (WM 3F). After: DEV_RATIO_STATE live (STL issue 5); no separate after-number in the files | WM 3F, S05 |
| `dev_tokens` | Dev Tokens panel: newest 30 tokens of a creator; count; mint to creator | idx-int | `pulse.creates` (projection `p_by_creator`) | `creator` | up to 30 rows | 09-30: 549 calls, 162.6 GB, 4.18 M rows/call, 12.42 rows (CAT #26). 10-07: list 278 calls, 0.091 TB (S05 2.1) | CAT #26, S05 |
| `insider_graph` known-funding guard (`insider_funding_count`) | Guard so a re-walked wallet's empty result does not erase a stored funding amount | idx-bg | `pulse.wallet_links` | `wallet` | count | 09-30: 11,515 calls, 26.9 GB, 44.1 k rows/call (CAT #41). 10-07: 14,367 calls, 0.041 TB (S05 2.1). Helius credits are the real cost: about 280 K credits/day (S14 1) | CAT #41, S14 |
| `creates_lookup` (genesis, create anchor, floor) | Create slot and time of a token | idx-bg | `pulse.creates` | `mint` | 0 or 1 row | 09-30: 139,290 calls, 500.7 GB, 67.8 k rows/call, 92.3% no row (CAT #17). 10-19: 137,339 calls, 365 GB; 8,747 never-create tokens took 86,427 calls (S13 2.2). 10-31: 0.077 TB (S13 12) | CAT #17, S13 |
| `graduations_lookup` | Graduation time or slot of a token | idx-bg | `pulse.graduations` | `mint` | `min(block_time)` or `min(slot)` | 09-30: 168,322 calls, 320.2 GB, 35.9 k rows/call (CAT #21). 10-19: 124,991 calls, 171 GB (S13 2.2). 10-31: 0.124 TB (S13 12) | CAT #21, S13 |
| `token_card_lookup` | Read-before-write of the indexer's own card row (sticky merge) | idx-bg | `pulse.token_card` | `chain`, `mint` | newest card row | 09-30: 159,955 calls, 160.5 GB, 12.3 k rows/call (CAT #27). 10-19: 156,664 calls, 350 GB, 55% empty (S13 2.2). 10-31: 0.164 TB (S13 12) | CAT #27, S13 |
| `api_identity_lookup`, `identity_creates`, `wt_token_identity` | Names and images for portfolio and wallet-tracker tokens | api, idx-int | `pulse.creates`, `wt.token_identity` | `mint` lists | name, symbol, image, supply | 09-30: 8,923 calls, 35.1 GB (CAT #39); 5,658 calls, 22.8 GB (CAT #43); 9,377 calls, 2.7 GB (CAT #47). Verdict KEEP or CACHE | CAT #39, #43, #47, WM 3J |
| `creator_repair` walk | Repair creator column on cards. NOT ASKED BY A USER | idx-bg (every boot) | `pulse.token_card`, `pulse.creates` | `chain`, `mint > cursor` | 2,000 mints per page | 09-30: 4,812 calls, 153.4 GB, 585.9 k rows/call (CAT #29). After DISTINCT removed (Q-F1): 2.02 M to 284 k rows per window (Q/Q-F1 3) | CAT #29, Q/Q-F1 |

### 1.3 Price, all-time high, candles and charts

| Family | Feature or job served | Caller | Tables read | Filter columns | What it returns | Measured cost in October | Source |
|---|---|---|---|---|---|---|---|
| `ath_seed` raw (lane B) | All-time high before tracking began, from raw trades, after counter rebuilds | idx-bg (Redis daily budget 8,000) | `pulse.trades` | `mint`, `slot >=`, `block_time` range, price expression, row caps | 1 row: max price | 09-30: 2,112 calls, 1,152.1 GB, 9.70 M rows/call, 89 cap rejections (CAT #9). 10-15: 4,658 calls, 3.97 TB, 15.0 M rows/call, p99 18.1 s (S07 2.2). After: 0 raw B calls on 10-22 (STL I7-M04) | CAT #9, S07 |
| `ath_seed` summary read (lane D) | Per-token summary max and first/last time | idx-bg | `pulse.mint_price_summary` | `mint` | 1 row | 09-30: 38,783 calls, 103.9 GB, 48.4 k rows/call (CAT #35). 10-15: 15,098 + 36,951 calls, 0.36 TB (S07 2.2) | CAT #35, S07 |
| `ath_candle_floor` lane A (data-quality "verified ATH") | Check that the card's ATH is not above any candle; every 60 s for up to 500 tokens on a board | idx-bg | `pulse.candles_1m` UNION `mint_price_summary` | `mint IN` (up to 1,000), no time bound | per-token max | 10-15: 1,435 calls, 5.49 TB, 71.4 M rows/call (S07 2.2). Changed a verdict for about 118 tokens per day out of about 52 k read (S07 20.1). After: A reads `mint_daily.high` (live 10-23) | S07 |
| `ath_candle_floor` lane C (clean peak) | Highest non-outlier candle, used before raising an ATH | idx-bg | `pulse.candles_1m` (3 window functions) | `mint IN`, ts | clean max, raw max, first bar | 10-15: batch 4,577 calls, 2.36 TB; single 4,902 + 4,574 calls, 1.79 TB (S07 2.2). Pruned variant regressed 10-23 (4x worse), rolled back; fixed st#3869; 10-25 rounds 8 to 12 GB per 15 min (STL I7-M07) | S07, STL |
| `candle_repair` (raw_counts, raw_rows, three INSERT..SELECT rebuilds, checks) | Rebuild a token-day of candles after a fork twin or phantom. NOT ASKED BY A USER | idx-bg (worker, 32 to 64 mints per batch) | `pulse.trades FINAL` | `mint IN`, `toYYYYMMDD(block_time) IN (day-1, day, day+1)` | per-mint counts | 09-30: raw_counts 874 calls, 10,621.1 GB, 52.9 M rows/call, p95 36,048 ms; raw_rows 874 calls, 1,014.7 GB (CAT #2, #11). 10-19: 255 big reads, 1.091 TB of 1.098 TB (S12 2.2). Steady about 1.0 TB/day (S12 2.1) | CAT #2, #11, S12 |
| `candle_trust` | Verify a candle day against trades | idx-bg | `pulse.candle_day_trust`, `candles_*` partitions | day | verdict | 4,818 calls, 62 GB (WM 3G); 10-15: 2.4 k reads/day (INV #46) | WM 3G |
| `chart_1s` USD window (S1) | 1-second chart in USD: browser asks the last 1,500 s | idx-int (HTTP `/terminal/{mint}/candles?res=1S`, USD companion) | `pulse.candles_usd_1s` | `mint`, `ts` range 1,500 s ending now | about 794 rows | 10-15: 276,196 calls, 1.98 TB, 23.2 K rows/call, 7.2 MB per call (S08 2.2, 13.1). 10-16: 217,627 calls, 1.479 TB. 10-24: 25,672 calls, 0.101 TB after FE changes (S08 15) | S08 |
| `chart_1s` SOL tail and room seeds (S2) | 1-second chart tail; room seed reads re-reading the last 1 to 3 minutes. Seeds are NOT ASKED BY A USER | idx-int, rooms | `pulse.candles_1s` | `mint`, `ts` window of 60 to 540 s | about 31 rows | 10-15: 278,614 calls, 0.803 TB, 9.8 K rows/call; 179,713 were room seeds. 10-16: 397,463 calls, 1.080 TB; 289,681 seeds (S08 13.1, 13.2). 10-24: 0.389 TB (S08 15) | S08 |
| `chart_1m` windows, `chart_1h` | Charts at 1 minute to 1 day; 1 h and above folded from the 1-minute rung | idx-int | `pulse.candles_1m` | `mint`, `ts` range | 27 to 500 rows | 09-30: chart_1h 4,799 calls, 224.0 GB, 686 k rows/call (CAT #23); chart_1m windows about 11,900 calls (WM 3G). 10-26: 17,515 calls, 40 parts, p50 33 k rows (S07b 1). After month layout 10-28: 28-day window 138 to about 20 parts (ESTIMATE, S07b 5) | CAT #23, S07b |
| `chart_trades_exist` | After an empty candle read, ask raw trades whether any trade exists. NOT ASKED BY A USER | idx-int | `pulse.trades` | `mint`, `block_time` range, `LIMIT 1` | 0 or 1 row | 09-30: 6,924 calls, 114.7 GB, 99.5% empty (CAT #32). 10-27: 0.39 TB, 59 K queries (S17 2) | CAT #32, S17 |
| `quote_price_pool` | Which pools had a fill in the last 300 s. NOT ASKED BY A USER | idx-bg (every 2 min) | `pulse.trades` | time window | pool list | WM: 720 calls, 73 GB. 10-27: 0.22 TB, 707 calls, about 300 MB each (S17 2) | WM 3G, S17 |

### 1.4 Trader panels, tape, marks, search

| Family | Feature or job served | Caller | Tables read | Filter columns | What it returns | Measured cost in October | Source |
|---|---|---|---|---|---|---|---|
| `top_traders`, 7-day arm | Top Traders and Holders tabs, first paint. The screen has no 7-day view | idx-int (cache miss, 20 s TTL) | `pulse.trades` | `mint`, `trader != ''`, `block_time >= now() - 7 DAY` | about 2,033 rows of per-trader sums | 09-30: 1,022 calls, 617.6 GB, 4.03 M rows/call, 18 kills (CAT #16). 10-18/19: 858 calls in 2 days, 665 GB, 5.2 M rows (S11 2.2) | CAT #16, S11 |
| `top_traders`, lifetime arm | The same panel, whole life, refreshed on every cache expiry | idx-int (concurrency 2) | `pulse.trades` | `mint`, `trader != ''`, `slot >=`, `block_time >=` | about 2,069 rows | 09-30: 998 calls, 439.6 GB, 2.61 M rows/call (CAT #18). 10-18/19, unfloored: 183 calls in 2 days, 1,443 GB, 71.6 M rows/call, 16 tokens; floored: 2,203 calls, 737 GB, 1.7 M rows/call (S11 2.2). 10-18 whole shape 2.16 TB (S11 2.1) | CAT #18, S11 |
| `trader_funders` | Funder column of Top Traders: funders of about 100 wallets per page | idx-int | `pulse.wallet_links` | `wallet IN (~100)` | latest row per wallet | 10-18/19: 6,979 calls, 1,177 GB, 2.3 M rows/call (S11 2.2). After `wallet_links` re-layout to granule 256 on 10-21: 2.26 M to 101 k rows, 166 to 6.9 MB per call (S11 14.7) | S11 |
| `tape_page` (page read) | Trade tape under the chart: newest 50 to 200 fills, 1 hour first then 72 hours | idx-int (`GET /terminal/{mint}/trades`) | `pulse.trades` | `mint`, `block_time >= now() - INTERVAL h HOUR` | up to 200 rows | 09-30: 363 calls, 2,033.0 GB, 35.48 M rows/call, 155 rows returned, p95 3,389 ms (CAT #6). 10-23: 3,391 calls, 4.83 TB; 10-24 (to 11:54Z): 4,346 calls, 7.18 TB (S15 2). 97% of calls were the realtime canary in 10-04/05 (WM 3H) | CAT #6, S15 |
| `tape_page` fill-count base read | Per-maker fill count next to each tape row (live since 10-24 09:20Z). NOT ASKED BY A USER in effect: 90% timed out | idx-int (room, retry 30 s) | `pulse.trades` | `mint`, `slot <=` or `block_time <=`, exclusion list; `GROUP BY trader LIMIT 50001` | counts per maker | 10-24: 2,686 calls, 4,342 GB, 19.2 M rows/call, 2,415 timeouts at 5 s, 326 tokens (S15 2). After kill switch 10-24 13:31Z: 0 base reads (S15) | S15 |
| `terminal_marks` | Chart bubbles for creator, KOL and tracked wallets per time bucket | idx-int (`GET /terminal/{mint}/marks`) | `pulse.trades` | `mint`, `block_time` range, `side IN`, trader lists | about 4 rows | 09-30: 9,980 calls, 749.5 GB, 619.7 k rows/call, 75.2% empty, p95 66 ms (CAT #14). Live tail re-asked every 15 s (WM 3H) | CAT #14, WM 3H |
| `terminal_pools` | Pools route; no frontend code calls it | idx-int | `pulse.pools` / `trades` | mint | pool list | 10-27: 0.25 TB, 776 calls; 10-30: 1.47 TB, 1,154 calls (S17 2) | WM 3H, S17 |
| `search_mint_in`, `search_metrics` | Cold token open and text search (five statements per cold card) | idx-int | `pulse.token_card FINAL`, `mint_price_summary` x2, `holder_snapshots`, `pulse.trades` (30 days) | `mint IN` | card, money fields | 09-30: search_metrics 3,481 calls, 60.8 GB (CAT #37). 10-19: 70,980 calls, 439 GB, 318 tokens polled in lockstep (S13 2.2). 10-31: 0.200 TB (S13 12) | CAT #37, S13 |
| `kol_day_chunk` (`api_kol_frontier`) | KOL PnL leaderboard day chunks | api (every 600 s, leader) | `pulse.trades` | `trader IN (109 KOL wallets)`, `block_time` day | about 1,635 rows | 09-30: 151 calls, 172.1 GB, 9.88 M rows/call (CAT #25). 10-19: 144 identical statements per day (S11 2.3). Step 2c PR: 10.5 M rows per sweep to 220 k (S11 14.7) | CAT #25, S11 |
| `pro_trader` | Router-user set (28 days) and profitable-wallet classifier | idx-bg (every 6 h) | `pulse.trades`, `trader_pnl_daily` | 28 days | trader set | P1: 555 M rows, 381 GB over 10 calls in 2 days; P2: 127 M rows (S11 2.2). P2 turned off in st#3701 (live 10-21) | S11 |

### 1.5 Holders and transfers

| Family | Feature or job served | Caller | Tables read | Filter columns | What it returns | Measured cost in October | Source |
|---|---|---|---|---|---|---|---|
| `terminal_holder_flows` (F1) and `terminal_holder_fanout` (F2) | Holders tab and Top Traders: where each holder's tokens came from, who sent to whom | idx-int | `pulse.transfers` | `mint`, `to_owner IN (...)` (F1, no time bound) or `from_owner IN (...)` (F2, slot bound only) | per-wallet flow columns | 10-16: F1 1,260 calls, 611 GB, 9.0 M rows/call; F2 about 524 calls, 255 GB, 9.1 M rows (S09 2.2). 10-19: 2.28 TB (S09 14.5). After `transfers` month layout 10-28 10:58Z: 11.48 to 0.008 M rows/call (F1), 11.49 to 0.010 M (F2) (S09 status) | S09 |
| `holder_state_owners` trust pass (O1, O2) | Reconciler compares RAM holder book with stored balances. NOT ASKED BY A USER (shadow mode) | idx-bg (every 30 s) | `pulse.holder_state` | `mint IN`, `(mint, owner) IN` | counts per boot epoch | 09-30: epoch groups 2,857 calls, 303.8 GB, 1.76 M rows/call (CAT #22). 10-16: O1 2,828 calls, 318 GB; O2 about 2,800 calls, 450 GB (S09 2.2). 10-26: 536 GB/day; after trust off: about 5 GB/day (S09 status) | CAT #22, S09 |
| `holder_book_meta_lookup` (M1, M2) | Boot hydration of the holder book; trust pass meta batch. M1 hydrated 0 of about 2.4 M attempts in 30 days. NOT ASKED BY A USER | idx-bg | `pulse.holder_book_meta` | `mint IN` (`ORDER BY ver DESC LIMIT 1 BY mint`) | meta row | 09-30: 128,390 calls, 330.8 GB, 45.6 k rows/call, 42.1% empty (CAT #20). 10-16: M1 114,943 calls, 304 GB (S09 2.2). After `HOLDER_HYDRATE=0` 10-25: about 0 (S09 status) | CAT #20, S09 |
| `holder_meta` sticky supply (M3) and snapshot newest row | Sticky supply resolver; newest `holder_snapshots` row for holders, top-10 % and dev % on visible cards | idx-bg (cohort sweep every 30 s) | `pulse.holder_book_meta`, `pulse.holder_snapshots` | `mint` | 0 or 1 row | 09-30: sticky 32,178 calls, 141.2 GB; snapshot newest 47,350 calls, 106.0 GB, 41.9 k rows/call (CAT #30, #34). After `holder_snapshots` relayout to G256 on 10-29: 35,888 to 801 rows/call, 193 GB/day to about 4 GB/day (S09 status) | CAT #30, #34, S09 |

### 1.6 Transfers backfill and writer guards

| Family | Feature or job served | Caller | Tables read | Filter columns | What it returns | Measured cost in October | Source |
|---|---|---|---|---|---|---|---|
| `transfers_backfill` landed check | Prove the backfill's own rows landed before moving a cursor. NOT ASKED BY A USER; never found a lost row | idx-bg (every 60 s) | `pulse.transfers` | `mint IN [..30]`, `slot >= and <=` (no day) | keys: mint, slot, signature, event_index | 09-30: 539 calls, 1,054.6 GB, 36.9 M rows/call, p95 5,023 ms (CAT #10). 10-06 to 10-16: 1,312 calls and 2.4 to 4.1 TB per day (S06 2.1, 2.6). After receipts 10-17: 0.72 GB (10-18), 0.36 GB (10-19) (S06) | CAT #10, S06 |
| `transfers_backfill` worklist | Launches in the backfill window, keyset-paged 200 at a time | idx-bg (10 s tick) | `pulse.creates FINAL` | `block_time` window, `(slot, mint) >` cursor | 200 rows | 09-30: 5,448 calls, 1,581.5 GB, 4.17 M rows/call (CAT #7). After Q-F1 read-ahead 50,000 rows: about 22 calls/day (Q/Q-F1 4) | CAT #7, Q/Q-F1 |
| `transfers_backfill` traded filter | Which launches in scope (at least 100 trades) | idx-bg | `pulse.mint_daily` | `mint IN (<=200)`, `HAVING sum(trades) >= 100` | mint list | 09-30: 5,448 calls, 107.8 GB, 367 k rows/call (CAT #33). After `mint_daily` relayout: 186 k rows, 10 MiB per call (S06 2.4) | CAT #33, S06 |
| `persist_probe` / `dedup_probe` | Writer guard: does this key already exist, to avoid a double fold | idx-bg (writer) | `pulse.trades`, `pulse.transfers` | `signature`, `(slot, signature, event_index)` keyed with slot | 0 to a few rows | 09-30: 14,254 calls, 4.1 GB (CAT #46). 10-24: `persist_probe` 21.9 GB for transfers (S06 12.6). Verdict KEEP: finds about 1 duplicate per 330 probes (WM 3E) | CAT #46, WM 3E |
| `consistency_jobs`, `j5_parity`, `gap_queue_breaks`, `reserves_lookup` | Canary, candle parity, band checks, phantom audit, break census; price bootstrap | idx-bg, api | `pulse.trades`, `pulse.ingest_breaks FINAL` | various | small | j5_parity 169 calls, 26.7 GB, 100% empty by design (CAT #42); gap_queue_breaks 651 calls, 0.4 GB (CAT #49); reserves_lookup 1 call, 14.34 M rows (CAT #48); consistency_jobs 3,340 calls, 92 GB (WM 3E) | CAT #42, #48, #49, WM 3E |

### 1.7 Other readers (AI, ops, monitoring, small lanes)

| Family | Feature or job served | Caller | Tables read | Filter columns | What it returns | Measured cost in October | Source |
|---|---|---|---|---|---|---|---|
| `ai_*` (token summary, traders, pulse window, migrations) | AI chat tools | api (st-api for the AI service) | `pulse.trades` and others | token | token facts | 0.13 TB/day, about 1,000 calls; one statement counting 30 days of trades read 91 GB (WM 3D) | WM 3D |
| Ops MCP ad-hoc reads | Engineers' analysis through the ops tool (no limits, no tag) | ops | any | any | any | 4.91 TB on 10-04/05, 83% one scripted sweep; median about 0.7 TB/day, range 87 to 4,166 GB/day (WM 3D) | WM 3D |
| Monitoring (burn ledger, scoreboard exporter, workload rollup job) | Alerts and dashboards | idx-bg, CronJob | `system.query_log`, `part_log`, `ops.*`, one day of `trades` | | | About 31 GB/day, 0.05% of reads (WM 3D) | WM 3D |
| Issue 17 lanes: `stonkfun_backfill`, `card_base_bulk`, `trader_pnl_check`, `terminal_pools`, `creator_repair`, `quote_price_pool`, `counters_reconcile`, `terminal_marks`, `consistency_jobs`, `chart_trades_exist` | Small background and interactive jobs | mixed | mixed | | | 10-27: 0.87, 0.39, 0.26, 0.25, 0.24, 0.22, 0.16, 0.16, 0.32, 0.39 TB, about 3.6 TB total. Research not started (S17 2) | S17 |
| `wallet_tracker.*` and `wt.*` readers | Wallet tracker | api | `wt.fills`, `wt.token_identity`, `wt.wallet_coverage` | wallet, mint | | `wt.fills`: 41 calls/day, 1.66 M rows/call (INV #11); `wt.token_identity`: 12,295 calls/day, 24.1 k rows/call (INV #21). The `wallet_tracker` database did not exist in October (see section 7) | INV |

**Count.** 62 rows are listed in tables 1.1 to 1.7 (some rows hold two to four closely related shapes, for example F1 and F2, or O1 and O2). The October catalogue itself holds 49 shapes (CAT coverage) and the workload map holds 41 families or about 110 statements (WM 9).

### 1.8 What survives: the workload the new schema must serve (WM 8, verbatim in meaning)

WM 8 lists what the product needs from the database once the wasteful work is gone. This is the shortest summary of "what the application really asks".

| Requirement in product terms | Today's family | Volume then | Note from WM |
|---|---|---|---|
| A token's lifetime counters for a card that missed trades | `mint_daily_counters` | about 47,000 reads/day | Served by the rollup |
| Durable trade bounds (earliest, latest, count) for adopted or restored tokens | `mint_daily_counters` coverage arm | up to about 24,000/day | |
| Top traders of a token, lifetime, top 100 | `top_traders` lifetime | 289 mints/day, re-asked every 20 to 40 s while viewed | Returned every trader; screen shows 100; largest tokens fail |
| Recent trades of a token (first page; wallet-filtered history) | `tape_page` user arm | about 100/day | Live tape is in memory |
| Chart candles 1S to 1D, first load 1,500 buckets, scroll-back, up to 28 days | `chart_1s`, `chart_1m` real windows | about 42,000 requests/day | 22 to 36% of window reads return nothing |
| Chart marks for a panned-back range | `terminal_marks` historic | about 1,700/day | |
| A creator's newest tokens | `dev_tokens` list | about 450/day | Re-asked every 60 s |
| A token header for a token not in memory | `search_mint_in` cold arm | about 375/day steady | Five statements per open |
| Token search by text | `search_mint_in` text | about 22/day | |
| A token's launch cohort for a token not seen at birth | cohort reconstruction, first time only | about 700 first-time scans/day | |
| Stored cohort for a returning token | `cohort_backfill` read-back | about 19,000/day | |
| All-time high before tracking began | `ath_seed` raw, as a one-time fold | finite | Decision 14 |
| Launch-era transfers of a token (airdrop cohort, holder flows) | readers of `pulse.transfers` | about 400 mints/day | About 8.3 M rows each, whatever the token |
| Holder list when the live book is incomplete; last-known holder numbers | `holder_book_read`, snapshot read | about 64 + 16,000/day | |
| Names for portfolio and wallet-tracker tokens | identity lookups | about 14,000/day | |
| AI chat tool answers | `ai_*` | about 1,000/day | |
| Operational checks | `consistency_jobs`, rollup job, burn ledger | continuous | |
| Writer guards against duplicate rows | `persist_probe` | about 16,500/day | Exists because of cause T8 (section 3) |

Source: WM 8. Statement in WM 8: "Everything not in this table is, by this map, work that should not reach ClickHouse."

---
## 2. Production SQL

How to read this section.

- The first 27 blocks are copied by script, byte for byte, from the "Representative normalised SQL" block of each query card in `queries/`. They are the statement text as `system.query_log` normalises it: literals are `?`, long lists are `?..`, and `…` marks text the card elided (settings or expressions). The cards say each block is the first about 600 characters.
- All code locations in these 27 blocks are at `solana-terminal` `origin/main` commit `d159c9f12` (the card header says so), unless a later card section says the code moved.
- Families where the October files do not quote any SQL text are listed at the end of the section with what the files say instead.
- The settings clause on every background statement carried `max_threads = 1`, `priority = 10` and a `max_execution_time` of 15 or 60 s (S05b section 1, sample texts). Interactive statements carried `priority = 1`.
- The `log_comment` of every statement is `shape=<id> lane=<lane>` since 2026-10-02 (CTX section 3, FIN changelog 10-02).

### counters_rebuild (CAT #1)

Source: `queries/counters_rebuild.md` section 2. Caller and code location as given there: st-indexer `trade_backfill.rs:4263-4288` `raw_rebuild_counters` (SQL via `bound` + `LIMIT 1 BY signature, event_index`) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT toUInt64(count()) AS tx_count, toUInt64(countIf(side=?)) AS buy_count, toUInt64(countIf(side=?)) AS sell_count, toUInt64(sum(sol_amount_lamports)) AS vol_lamports, toUInt64(sum( multiIf( fee_lamports > toUInt64(sol_amount_lamports * if(venue = ?..)), toUInt64(sol_amount_lamports * ?), fee_lamports ) + multiIf( creator_fee_lamports > toUInt64(sol_amount_lamports * if(venue = ?..)), toUInt64(sol_amount_lamports * ?), creator_fee_lamports ) )) AS fees_lamports FROM (SELECT side, sol_amount_lamports, fee_lamports, creator_fee_lamports, venue FROM pulse.trades WHERE mint = ? AND slot >= ? AND block_time >= toDateTime64(?..) AND slot <= ? ORDER BY slot, signature, event_index LIMIT ? BY signature, event_index) SETTINGS max_threads = ?, …, priority = ?, max_execution_time = ?, optimize_aggregation_in_order = ?, optimize_read_in_order = ?
```

### counters_bound_shadow (CAT #24)

Source: `queries/counters_bound_shadow.md` section 2. Caller and code location as given there: st-indexer `trade_backfill.rs:4332-4359` `bound_shadow_sql` / `maybe_shadow_bound` (`ch_bounds::spawn_shadow`) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT toUInt64(count()) AS tx_count, toUInt64(countIf(side=?)) AS buy_count, toUInt64(countIf(side=?)) AS sell_count, toUInt64(sum(sol_amount_lamports)) AS vol_lamports, toUInt64(countIf(slot >= ? AND block_time >= toDateTime64(?..))) AS tx_count_bounded, … AS vol_lamports_bounded, toUInt64(min(slot)) AS min_slot FROM (SELECT slot, block_time, side, sol_amount_lamports FROM pulse.trades WHERE mint = ? ORDER BY slot, signature, event_index LIMIT ? BY signature, event_index) SETTINGS …, optimize_aggregation_in_order = ?, optimize_read_in_order = ?
```

### mint_daily_counters, counters arm (CAT #19)

Source: `queries/mint_daily_counters--counters.md` section 2. Caller and code location as given there: st-indexer `mint_daily.rs:348-360` `counters_sql` (`fetch_one`) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT toUInt64(sum(trades)) AS tx_count, toUInt64(sum(buys)) AS buy_count, toUInt64(sum(sells)) AS sell_count, toUInt64(sum(vol_lamports)) AS vol_lamports, toUInt64(sum(fees_lamports)) AS fees_lamports, toUInt64(max(max_slot)) AS max_slot FROM pulse.mint_daily WHERE mint = ? SETTINGS …
```

### mint_daily_counters, coverage arm = mint_daily_coverage (CAT #13)

Source: `queries/mint_daily_counters--coverage.md` section 2. Caller and code location as given there: st-indexer `mint_daily.rs:262-275` `coverage_sql_with_guard` via `coverage_with_deadline` (`fetch_one`) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT toUInt64(min(min_slot)) AS min_slot, toUInt64(max(max_slot)) AS max_slot, toUInt64(sum(trades)) AS cnt FROM pulse.mint_daily WHERE mint = ? SETTINGS …
```

### exec_fee (CAT #3)

Source: `queries/exec_fee.md` section 2. Caller and code location as given there: st-indexer `trade_backfill.rs:3996-4041` `rebuild_exec_fees_sql_bounded`, run from `rebuild_counters_inner` (`:4836` on the shape branch) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT toUInt64(sum( toUInt128(network_fee_lamports) + toUInt128(counted_tip_lamports) + intDiv(toUInt128(if(toUInt128(router_fee_gross_lamports) * ? > toUInt128(sol_amount_lamports) * ? AND sol_amount_lamports > ?.., router_fee_gross_lamports)) * ? + ?..) )) AS exec_fee_lamports, toUInt8(sum(…) > toUInt128(?)) AS overflowed FROM (SELECT slot, signature, event_index, sol_amount_lamports, network_fee_lamports, counted_tip_lamports, router_fee_gross_lamports FROM pulse.trades WHERE mint = ? AND slot >= ? AND block_time >= toDateTime64(?..) ORDER BY signature, event_index, (toUInt128(network_fee_lamports) + toUInt128(counted_tip_lamports) + toUInt128(router_fee_gross_lamports)) DESC, slot LIMIT ? BY signature, event_index) SETTINGS …
```

### coverage_lookup, mint coverage probe (CAT #5)

Source: `queries/coverage_lookup--coverage_probe.md` section 2. Caller and code location as given there: st-indexer `trade_backfill.rs:2311-2324` `coverage_probe_sql_floored` (floor empty → unbounded) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT toUInt64(min(slot)) AS min_slot, toUInt64(max(slot)) AS max_slot, count() AS cnt FROM pulse.trades WHERE mint = ? [AND slot >= ? AND block_time >= toDateTime64(?..)] SETTINGS …
```

### coverage_lookup, pool_coverage (CAT #12)

Source: `queries/coverage_lookup--pool_coverage.md` section 2. Caller and code location as given there: st-indexer `trade_backfill.rs:5750-5776` `pool_coverage_sql_bounded` (`pool_coverage_and_venue`) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT toUInt64(min(slot)) AS min_slot, toUInt64(max(slot)) AS max_slot, count() AS cnt, toString(argMax(venue, slot)) AS venue FROM pulse.trades WHERE mint = ? AND pool = ? AND slot >= ? AND block_time >= toDateTime64(?..) SETTINGS …
```

### cohort_birth, raw first-trade probe (CAT #4)

Source: `queries/cohort_birth.md` section 2. Caller and code location as given there: st-indexer `cohort_backfill.rs:1787` (`earliest_trade_slot`, unbounded arm) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT min(slot) AS slot FROM pulse.trades WHERE mint = ? SETTINGS max_threads = ?, …, priority = ?, max_execution_time = ?
```

### terminal_completeness (CAT #15)

Source: `queries/terminal_completeness.md` section 2. Caller and code location as given there: st-indexer `terminal/completeness.rs:110-136` `build_coverage_sql`/`fetch_coverage` (new client per call) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT birth_slot, have_from, have_to, reached_birth FROM pulse.coverage WHERE mint = ? ORDER BY updated_at DESC LIMIT ? SETTINGS …
```

### cohort_backfill, bundle_buyers_window (CAT #8)

Source: `queries/cohort_backfill--bundle_buyers_window.md` section 2. Caller and code location as given there: st-indexer `cohort_backfill.rs:1003-1034` `ch_bundle_blocks_sql` (run by `run_bundle_scan`, stamped `cohort_backfill`; the `buyers_window` id exists but is unused) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT groupUniqArrayIf(trader, side = ? AND trader != ?) AS buyers FROM (SELECT slot, signature, trader, side FROM pulse.trades WHERE mint = ? AND slot >= ? AND slot <= ? UNION ALL SELECT slot, signature, trader, side FROM pulse.trades_unpriced WHERE reason IN (?..) AND mint = ? AND slot >= ? AND slot <= ? AND venue NOT IN (?..)) GROUP BY slot HAVING uniqExact(signature) >= ? AND notEmpty(buyers) SETTINGS …
```

### ath_seed, raw trades peak (family B) (CAT #9)

Source: `queries/ath_seed--raw.md` section 2. Caller and code location as given there: st-indexer `trade_backfill.rs:3601-3618` `trades_max_price_sql_bounded` (via `seed_ath_from_history_with`) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT maxIf((if(virtual_token_reserves > ?, virtual_sol_reserves / (virtual_token_reserves * if(venue IN (?..), ?..)), if(real_token_reserves > ?, (real_sol_reserves + virtual_sol_reserves) / real_token_reserves * pow(?, if(token_decimals = ?, …, token_decimals)) / ?..))) AS p, NOT (p >= ? AND abs(p / ? - ?) < ?)) AS max_price FROM pulse.trades WHERE mint = ? AND slot >= ? AND block_time >= toDateTime64(?..) AND block_time <= toDateTime64(?..) SETTINGS …, max_rows_to_read = ?, max_bytes_to_read = ?, read_overflow_mode = ?
```

### candle_repair, raw_counts (CAT #2)

Source: `queries/candle_repair--raw_counts.md` section 2. Caller and code location as given there: st-indexer `candle_repair.rs:572` `raw_counts_sql` over `dedup_source_sql` `:455` (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT mint, toUInt64(count()) AS trades, toUInt64(countIf(side = ?)) AS buys, toUInt64(countIf(side != ?)) AS sells FROM (SELECT mint, side, multiIf(post_price_sol > ?, post_price_sol, …) AS price_sol FROM (SELECT <CANDLE_HISTORY_INPUT_COLUMNS> FROM ( SELECT <cols> FROM pulse.trades FINAL WHERE mint IN (?..) AND toYYYYMMDD(block_time) IN (?..) ORDER BY slot ASC LIMIT ? BY signature, event_index) WHERE toYYYYMMDD(block_time) = ?)) WHERE isFinite(price_sol) AND price_sol > ? GROUP BY mint
```

### candle_repair, raw_rows (CAT #11)

Source: `queries/candle_repair--raw_rows.md` section 2. Caller and code location as given there: st-indexer `candle_repair.rs:591` `raw_rows_sql` (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT toUInt64(count()) FROM pulse.trades WHERE mint IN (?..) AND toYYYYMMDD(block_time) = ? FORMAT RowBinary
```

### creates_lookup, genesis (CAT #17)

Source: `queries/creates_lookup--genesis.md` section 2. Caller and code location as given there: st-indexer `cohort_backfill.rs:3194-3197` `genesis_sql` (`genesis_lookup`) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT toInt64(toUnixTimestamp(block_time)) AS block_time, slot FROM pulse.creates WHERE mint = ? LIMIT ? SETTINGS …
```

### graduations_lookup (CAT #21)

Source: `queries/graduations_lookup.md` section 2. Caller and code location as given there: st-indexer `cohort_backfill.rs:4266` / `:4276-4280` (`graduation_slot_from_ch`, `graduation_from_ch`) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT toInt64(toUnixTimestamp(min(block_time))) AS block_time FROM pulse.graduations WHERE mint = ? SETTINGS …   |   SELECT min(slot) AS slot FROM pulse.graduations WHERE mint = ? SETTINGS …
```

### holder_book_meta_lookup (CAT #20)

Source: `queries/holder_book_meta_lookup.md` section 2. Caller and code location as given there: st-indexer `holder_state_reader.rs:831-836` `build_meta_sql` (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT mint, complete, boot_epoch, toUnixTimestamp64Milli(as_of) AS as_of_ms, holders_est, last_walk_slot, armed_slot, supply_raw, supply_resolved FROM pulse.holder_book_meta WHERE mint IN (?) ORDER BY mint ASC, ver DESC LIMIT ? BY mint FORMAT RowBinary
```

### holder_state_owners, epoch groups (CAT #22)

Source: `queries/holder_state_owners--epoch_groups.md` section 2. Caller and code location as given there: st-indexer `holder_state_reader.rs:852-872` `build_epoch_groups_sql` (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT mint, tupleElement(w, ?) AS boot_epoch, toUInt32(countIf(tupleElement(w, ?) > ?)) AS owners FROM ( SELECT mint, owner, argMax(tuple(boot_epoch, balance_raw), ver) AS w FROM pulse.holder_state WHERE mint IN (?..) GROUP BY mint, owner ) GROUP BY mint, tupleElement(w, ?) FORMAT RowBinary
```

### tape_page, page read (CAT #6)

Source: `queries/tape_page.md` section 2. Caller and code location as given there: st-indexer `terminal/trades.rs:459-525` `build_recent_trades_sql_since`; HTTP `GET /terminal/{mint}/trades` (`http_server.rs`) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT signature, ts, side_is_buy, trader, sol_amount, token_amount, price_sol, is_dev, slot, event_index, quote_mint, quote_amount_raw, quote_decimals, fill_sol_usd FROM ( SELECT signature, toInt64(toUnixTimestamp(toDateTime(block_time))) AS ts, slot, event_index, toUInt8(side = ?) AS side_is_buy, trader, … AS price_sol, toUInt8(trader = creator) AS is_dev, quote_mint, quote_amount_raw, quote_decimals, sol_usd AS fill_sol_usd FROM pulse.trades WHERE mint = ? AND block_time >= now() - INTERVAL ? HOUR LIMIT ? BY signature, event_index ) WHERE isFinite(price_sol) AND price_sol > ? ORDER BY ts DESC, slot DESC, event_index DESC, signature DESC LIMIT ?
```

### terminal_marks (CAT #14)

Source: `queries/terminal_marks.md` section 2. Caller and code location as given there: st-indexer `terminal/marks.rs:896-907` `marks_inner_sql` (`marks_query` `:2035` on the shape branch) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT bucket_ts, kind, ts, side_is_buy, trader, sol_amount, sig FROM (SELECT intDiv(toInt64(toUnixTimestamp(toDateTime(block_time))), ?) * ? AS bucket_ts, toInt64(toUnixTimestamp(toDateTime(block_time))) AS ts, toUInt8(side = ?) AS side_is_buy, trader, sol_amount_lamports / ? AS sol_amount, signature AS sig, arrayJoin(arrayConcat(if(trader = creator, [?], emptyArrayString()), if(trader IN (?..), [?], emptyArrayString()), if(trader IN (?..), [?], emptyArrayString()))) AS kind FROM ( SELECT block_time, side, trader, sol_amount_lamports, signature, creator, event_index FROM pulse.trades WHERE mint = ? AND block_time >= fromUnixTimestamp(?) AND block_time < fromUnixTimestamp(?) AND side IN (?..) LIMIT ? BY signature, event_index )) ORDER BY sol_amount DESC, ts DESC, sig ASC LIMIT ? BY bucket_ts, kind SETTINGS …  (the aggregate variants end in `GROUP BY bucket_ts, kind` with `count()`/`count
```

### top_traders, 7 day arm (CAT #16)

Source: `queries/top_traders--7d.md` section 2. Caller and code location as given there: st-indexer `terminal/traders.rs:545-583` `build_trader_agg_sql_inner` (7 d arm) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT trader, sumIf(sol_amount_lamports, side = ?) / ? AS bought_sol, sumIf(sol_amount_lamports, side = ?) / ? AS sold_sol, sumIf(token_ui, side = ?) AS bought_tokens, sumIf(token_ui, side = ?) AS sold_tokens, countIf(side = ?) AS buy_count, countIf(side = ?) AS sell_count, toInt64(toUnixTimestamp(toDateTime(min(block_time)))) AS first_ts, toInt64(toUnixTimestamp(toDateTime(max(block_time)))) AS last_ts, if(…) AS realized_pnl_sol FROM ( SELECT trader, side, sol_amount_lamports, token_amount_raw / pow(?, if(token_decimals = ?, …, token_decimals)) AS token_ui, block_time FROM pulse.trades WHERE mint = ? AND trader != ? AND block_time >= now() - INTERVAL ? DAY LIMIT ? BY signature, event_index ) GROUP BY trader SETTINGS …
```

### top_traders, lifetime arm (CAT #18)

Source: `queries/top_traders--lifetime.md` section 2. Caller and code location as given there: st-indexer `terminal/traders.rs:1049-1140` lifetime refresh (`run_full_refresh`) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
same select list as top_traders_7d; inner WHERE mint = ? AND trader != ? AND slot >= ? AND block_time >= toDateTime64(?..) LIMIT ? BY signature, event_index (10649137807794576389: WHERE mint = ? AND trader != ? only)
```

### transfers_backfill, landed check (CAT #10)

Source: `queries/transfers_backfill--landed.md` section 2. Caller and code location as given there: st-indexer `transfers_backfill.rs:451-452` `landed_sql` (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT mint, slot, signature, event_index FROM pulse.transfers WHERE mint IN [?..] AND slot >= toUInt64(?) AND slot <= toUInt64(?) LIMIT ? FORMAT RowBinary
```

### transfers_backfill, worklist (CAT #7)

Source: `queries/transfers_backfill--worklist.md` section 2. Caller and code location as given there: st-indexer `transfers_backfill.rs:306-322` `worklist_sql` (keyset page `(slot, mint) > (?, ?) ORDER BY slot, mint LIMIT 200`) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT mint, slot, venue FROM pulse.creates FINAL WHERE block_time >= fromUnixTimestamp64Milli(toInt64(?)) AND block_time < fromUnixTimestamp64Milli(toInt64(?)) AND (slot, mint) > (toUInt64(?), ?) ORDER BY slot, mint LIMIT ? SETTINGS …
```

### api_kol_frontier, kol_day_chunk (CAT #25)

Source: `queries/api_kol_frontier.md` section 2. Caller and code location as given there: st-api `providers/kol_leaderboard.rs:302-322` `build_day_chunk_sql` (raw HTTP) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT trader, mint, sumIf(sol_amount_lamports, side = ?) AS buy_sol, sumIf(sol_amount_lamports, side = ?) AS sell_sol, sumIf(token_amount_raw, side = ?) AS buy_tok, sumIf(token_amount_raw, side = ?) AS sell_tok FROM pulse.trades PREWHERE trader IN (?..) WHERE block_time >= toDateTime(?..) AND block_time < toDateTime(?..) GROUP BY trader, mint SETTINGS max_threads = 1, spill 250 MB, max_memory_usage = 500 MB, max_execution_time = 120
```

### chart_1h (CAT #23)

Source: `queries/chart_1h.md` section 2. Caller and code location as given there: st-indexer `terminal/candles.rs:664-700` MV window over `candles_1m` with `toStartOfInterval(ts, INTERVAL 1 HOUR)` (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT toInt64(toUnixTimestamp(bucket)) AS ts, argMinMerge(open) AS open, max(high) AS high, min(low) AS low, argMaxMerge(close) AS close, sum(vol_sol) AS volume_sol, sum(vol_token) AS volume_token, sum(trades) AS trades, sum(buys) AS buys, sum(sells) AS sells FROM ( SELECT toStartOfInterval(ts, INTERVAL ? HOUR) AS bucket, open, high, low, close, vol_sol, vol_token, trades, buys, sells FROM pulse.candles_1m WHERE mint = ? AND ts >= fromUnixTimestamp(?) AND ts < fromUnixTimestamp(?) ) GROUP BY bucket ORDER BY bucket ASC SETTINGS …
```

### chart_trades_exist (CAT #32)

Source: `queries/chart_trades_exist.md` section 2. Caller and code location as given there: st-indexer `terminal/candles.rs:3341` `probe_trades_exist` (`SELECT 1 FROM pulse.trades WHERE mint = ? AND block_time range LIMIT 1`) (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT ? FROM pulse.trades WHERE mint = ? AND block_time >= fromUnixTimestamp(?) AND block_time < fromUnixTimestamp(?) LIMIT ? SETTINGS …
```

### creator_repair walk (CAT #29)

Source: `queries/creator_repair.md` section 2. Caller and code location as given there: st-indexer `creator_repair.rs:494` (walk) and `:586` (page), `start_creator_sentinel_repair` (`solana-terminal` `origin/main` `d159c9f12`).

```sql
SELECT DISTINCT mint FROM pulse.token_card WHERE chain = ? AND mint > ? ORDER BY mint ASC LIMIT ?   |   SELECT mint, argMin(creator, block_time) AS birth_creator FROM pulse.creates WHERE mint > ? AND mint <= ? AND mint IN (SELECT mint FROM ( SELECT mint, creator FROM pulse.token_card WHERE chain = ? AND mint > ? AND mint <= ? ORDER BY mint ASC, ver DESC LIMIT ? BY chain, mint ) WHERE creator = ?) GROUP BY mint
```

### Cohort scans, read-back and coverage guard as measured on 2026-10-25 (full text, not normalised)

Source: `solving/05-measure-2026-10-25.md` section 1, "Sample texts". Hashes: bundle 267998656869026731, read-back 16474876222149999325, coverage guard 3168336454815457221 (S05b section 0). Code at `f8244e391` per S05d: bundle `cohort_backfill.rs:1751` `ch_bundle_blocks_sql`; coverage guard `cohort_backfill.rs:1092` `ch_transfers_coverage_sql`; read-back `cohort_backfill.rs:3362` `persisted_cohort_sql_projecting` (S05d section 0).

Bundle scan (window = create_slot to create_slot + 27,000):

```sql
SELECT groupUniqArrayIf(trader, side = 'buy' AND trader != '') AS buyers FROM (
  SELECT slot, signature, trader, side FROM pulse.trades WHERE mint = 'FFDY...pump' AND ohlc_side_pool = 0
    AND slot >= 455882954 AND slot <= 455909954 AND NOT startsWith(ix_name, 'pumpswap_')
  UNION ALL
  SELECT slot, signature, trader, side FROM pulse.trades_unpriced WHERE reason IN ('dust', 'exotic_quote')
    AND mint = 'FFDY...pump' AND slot >= 455882954 AND slot <= 455909954 AND venue NOT IN ('pumpswap', 'send.fun'))
GROUP BY slot HAVING uniqExact(signature) >= 4 AND notEmpty(buyers)
```

Sniper scan. The file gives it in words, not as a block: "same UNION ALL shape, `side='buy'`, `slot >= S AND slot <= S+5`, selects `trader, slot`", window hash 9751746825117046976 (S05b section 1).

Stored cohort read-back:

```sql
SELECT creator, create_slot, anchored, snipers, bundlers, insiders, venue, sniper_window, complete_through_slot, rule_epoch, insiders_checked
FROM pulse.cohorts WHERE mint = '4uhy...' ORDER BY updated_at DESC LIMIT 1
```

The file adds: hash 34844931963085507 is the same statement with `SELECT insiders`; hash 14948740558744671256 is the same plus `updated_at_ms`.

Coverage guard for transfers:

```sql
WITH (SELECT minOrNull(slot) FROM pulse.transfers WHERE source IN ('stream_a','stream_t') AND block_time >= now() - INTERVAL 45 DAY) AS live_from
SELECT live_from AS from_slot,
  toUInt8(ifNull((SELECT max(block_time) FROM pulse.transfers WHERE block_time >= now() - INTERVAL 1 DAY) >= now() - INTERVAL 120 SECOND, 0)) AS fresh,
  groupArray(1001)((prev * 25, (b + 1) * 25)) AS holes
FROM (SELECT b, lagInFrame(b) OVER (ORDER BY b ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS prev
      FROM (SELECT DISTINCT intDiv(slot, 25) AS b FROM pulse.transfers WHERE block_time >= now() - INTERVAL 45 DAY AND slot >= ifNull(live_from, 0)))
WHERE prev > 0 AND b - prev > 1
```

### Other statement texts quoted in the October files (copied as written there)

Candle repair verification after Q-F1 (`queries/Q-F1-fix-callers.md` section 2 and 4). Before: `... FROM pulse.trades FINAL WHERE mint IN (<32>) AND toYYYYMMDD(block_time) IN (<d-1>, <d>, <d+1>) ORDER BY slot ASC LIMIT 1 BY signature, event_index) WHERE toYYYYMMDD(block_time) = <d>`. After (flag `CANDLE_REPAIR_SLOT_BOUND`, default on): the dedup gains `AND slot >= (SELECT toUInt64(greatest(min(slot),1500)-1500) FROM pulse.trades WHERE toYYYYMMDD(block_time)=<d>) AND slot <= (SELECT toUInt64(max(slot)+1500) ...)` inside the dedup, before `LIMIT 1 BY`. Code: `candle_repair.rs` `dedup_source_sql`.

Unfloored mint probe on 2026-10-17 (hash 16740267880460655851), as described in `solving/04-coverage-lookups.md` section 23: `min/max/count FROM pulse.trades WHERE mint = ? AND ohlc_side_pool = 0`, 33,228 calls, 34.82 TB that day, about 19.8 M rows each.

Fill-count base read (issue 15, `solving/15-tape-page-reads.md` section 2, code `trader_txns.rs` `build_base_sql` `:127` at `b0aa816e5`): `SELECT trader, uniqExact(signature, event_index) ... WHERE mint = ? AND (slot <= ? OR block_time <= ?) AND NOT has(?, slot) ... GROUP BY trader LIMIT 50001`. Page counts for one page (`build_page_counts_sql` `:108`): `... AND trader IN ? GROUP BY trader`.

Tape page statement (`terminal/trades.rs:459-525` `build_recent_trades_sql_since`, `build_tape_sql` `:630`): the card block above shows it. Default windows: first stage 1 hour, then `TERMINAL_TRADES_WINDOW_HOURS` = 72, deadline `TERMINAL_TRADES_MAX_SECS` = 5 s (S15 section 3).

Holder flows F1 and F2 (`terminal/holder_flows.rs:229` and `:346`, run by `read_flows` `:871`): described in S09 section 3. F1: `pulse.transfers` by `mint`, `to_owner IN (...)`, no time bound. F2: `mint`, `from_owner IN (...)`, `slot` bound only. Verbatim SQL is not in the file.

Transfers landed check (`transfers_backfill.rs:662` `landed_sql`, S06 section 3): `SELECT mint, slot, signature, event_index FROM pulse.transfers WHERE mint IN ? AND slot >= lo AND slot <= hi LIMIT 1000000`. The fix added `block_time` in the window plus or minus 10 minutes: 1,666 parts and 5,416 granules became 11 parts and 20 granules on the card instance (Q/transfers_backfill--landed section 2).

Trade filter (`traded_filter_sql`, `transfers_backfill.rs:563`, S06 section 2.4): `SELECT mint FROM pulse.mint_daily WHERE mint IN (<= 200) GROUP BY mint HAVING sum(trades) >= 100`.

Materialized views that write the derived tables (bodies are not quoted verbatim in the files read; described in SCH and S07):
- `candles_1s_mv` from `pulse.trades` into `candles_1s`: `high = max(if(ohlc_eligible, greatest(open_price, price_sol), 0.))` over `trades WHERE is_wash_dust = 0 AND ohlc_side_pool = 0`, then `isFinite(price_sol) AND price_sol > 0` (S07 section 14).
- `candles_1m_mv` from `candles_1s` into `candles_1m`; `mint_daily_mv` and `mint_daily_gfee_mv` from `trades` into `mint_daily`; `trader_pnl_daily_mv` from `trades`; `mint_price_summary_mv` from `candles_1s` (INV views table).
- Shared ordinal used by `candles_1s_mv` for argMin/argMax states: `(if(block_time >= toDateTime64('2026-08-25 00:00:00', 3, 'UTC'), slot * 1073741824 + if(slot >= 451719008 AND tx_index < 1073741824, tx_index, bitAnd(cityHash64(signature), 1073741823)), slot), event_index) AS ord` (SCH X1).

Query shapes with no SQL text in the files read: `dev_ratio` (three arms), `holder_meta` sticky and snapshot newest-row (hash 7518957546531772271), `terminal_pools`, `search_mint_in` five statements, `api_identity_lookup`, `ai_*`, `pro_trader` P1 and P2, `trader_funders` (described as `wallet_links WHERE wallet IN (...)`, latest row per wallet, S11 section 3), `chart_1s` S1 and S2 (built by `build_usd_candles_sql` `terminal/candles.rs:594`, described in S08 section 13.5), coverage `prior_coverage`.


---

## 3. Known bottlenecks and root causes

### 3.1 The ten recurring causes (WM 5.1)

Each cause produces several query families. "TB/day behind it" overlaps between causes. Window of the numbers: 2026-10-04 08:00 to 10-05 08:00 (WM section 3 intro).

| # | Cause in plain words | Families it produced | TB/day behind it |
|---|---|---|---:|
| T1 | "Already checked" lives only in process memory, so every restart (17 boots in 7 days) starts again | exec fee, coverage probes, ATH seed, cohort memos, migration-anchor memo, creator repair walk, sticky supply, insider guard | about 12 |
| T2 | Card eviction, then thin re-adoption. About 243,000 evictions that day, 175,000 in one hour at 92% of the memory limit. A returning card has no name, birth, creator, graduation, fee total, cohort or counters | cohort scans, create anchor, graduation lookups, identity, exec fee restores, counter rebuilds, card merge reads | about 10 |
| T3 | Stored answers the indexer wrote itself are not trusted or not read back (stored cohorts marked stale, graduation time not copied from the card row, holder book hydrated 0 of 2.4 M times, fee total not in its durable row) | cohort bundle scan, migration-anchor loop, holder hydration, exec fee | about 10 |
| T4 | Verification, shadow and soak lanes with no consumer and no end condition | counters post-write verify, bound shadow, holder trust shadow, pro-trader compare, transfers landed check, candle day-trust re-verify | about 31 |
| T5 | Retry loops on answers that cannot change | pool probe (every 5 min), migration anchor (every 30 min for 7 days), never-settling cohorts (every 10 min), unresolvable dev-ratio creators, USDC identity (every minute), room seeds that never settle | about 14 |
| T6 | `CH_ZERO_AUTHORITATIVE=0`: the rollup's "zero rows" is not trusted, so a raw scan confirms it | unfloored coverage probe, `cohort_birth` raw probe, 19,000 coverage refusals a day | 2.3 |
| T7 | Non-user traffic counted as user traffic, and callers nobody can identify | canary tape reads, room chart seeds, scripted route sweeps, ops MCP scans | about 6 |
| T8 | Ingestion at Processed commitment creates fork twins and phantom rows, and writers can re-deliver rows that rollups then fold twice | candle repair, post-write verify, persist probes, consistency audits | about 28 (mostly through T4) |
| T9 | Recompute everything when only the newest slice changed | KOL day chunk, pro-trader 28-day re-read, dev-ratio sweep, top-traders lifetime, AI 30-day count | about 2.5 |
| T10 | Lazy one-mint-at-a-time backfills that never finish | ATH raw seed, launch-cohort reconstruction of old tokens, creator repair remainder | about 3 |

WM 1 summary of verdicts for the 68.7 TB/day: FIX UPSTREAM 57.0, PRECOMPUTE 3.4, REMOVE 3.2, MOVE TO MEMORY 2.7, KEEP 2.0, CACHE 0.03. WM forecast (INFERRED by WM, not measured): 4 to 7 TB/day after the verdicts "before any table is redesigned".

### 3.2 Root-cause candidates by family (WM 5.2, RC1 to RC34)

| RC | Upstream behaviour | Symptom in the database | Cost per day |
|---|---|---|---|
| RC1 | Post-write verify re-derives a token's whole lifetime when a few healed rows were written | `counters_rebuild` wide scans | 23.6 TB, 2,856 kills |
| RC2 | Tokens marked "recently written" at accept, before dedup, and re-marked on every requeue | same tokens verified all day; 583 never finish | 14.5 TB (inside RC1) |
| RC3 | Lifecycle floor wrong for adopted and old tokens, so the bounded raw read under-counts; disagreements never repaired | false disagreements | correctness |
| RC4 | Heal and backfill writers can re-insert rows the rollup then folds twice | the reason a verify exists | about 15,300 rows/day drive 20 k scans |
| RC5 | Card loses its Global Fees Paid total (eviction, re-adoption, restart); durable copy does not track it | `exec_fee` re-reads raw trades | 7.8 TB, 147 kills |
| RC6 | "Settled" state for exec fee and coverage is process-local | every deploy re-opens every token | part of RC5 and coverage |
| RC7 | A safety bound switches itself off "until restart" after one disagreement | 16 hours of unbounded exec-fee scans on 10-03/04 | 23.95 TB in one episode |
| RC8 | Pool probe gates a walk that never starts; timed-out probe retried every 5 min | `coverage_lookup` pool arm, grew 7x in 5 days | 8.1 TB, 700 kills |
| RC9 | `CH_ZERO_AUTHORITATIVE=0` | 19,064 refusals, 912 unfloored raw scans | 0.84 TB |
| RC10 | Status lane polls for about 2,000 pre-warmed rooms, for rows this process wrote | `terminal_completeness` | 0.53 TB, 233 k calls |
| RC11 | Ops MCP has no byte limit, no attribution, normal priority | multi-TB ad-hoc scans | 0.1 to 4.2 TB (median 0.7) |
| RC12 | Scoreboard "rollup refused" counts a door closed by construction | misleading 36.5% | no bytes |
| RC13 | Transfers backfill sends rows with no commit answer, then scans the table to check | landed check | 2.8 TB |
| RC14 | Every restore of a stored cohort marks its bundler set stale | bundle scans of stored cohorts | 1.3 TB |
| RC15 | Tokens with no create row never settle and are rescanned every 10 min | never-settling class | 0.34 TB |
| RC16 | No per-creator running count exists; unresolvable creators re-arm every 300 s | `dev_ratio` | 1.5 TB |
| RC17 | Pool-opener rows stored in `pulse.creates` as if creates | dev-ratio non-birth list | 35 GB |
| RC18 | ATH "seeded" stamp is in memory only | `ath_seed` summary arm | 0.12 TB |
| RC19 | ATH floor conversion fires for every newborn token | `ath_candle_floor` | 0.22 TB |
| RC20 | Fork ledger queues a full candle rebuild even when the writer dropped the twin; phantom keys queued although a rebuild cannot remove a phantom | `candle_repair` | 0.8 TB reads + 0.8 TB INSERT..SELECT |
| RC21 | Any late row in an old partition marks the whole day unverified | `candle_trust` | 61 GB |
| RC22 | Frontend asks "where does history start" by requesting 28 days of hourly bars | `chart_1m` floor probe | 0.26 TB |
| RC23 | Chart rooms fold only trades after creation and poll for the seconds before | `chart_1s` room seeds (later measured 2 to 4x larger, S08 13.2) | 0.19 TB |
| RC24 | 7-day "fast first paint" in front of the lifetime query for tokens younger than 7 days | `top_traders` 7-day arm | 0.9 TB, 43 lost |
| RC25 | Per-trader rollup read disabled by a hard-coded `false` (decimal provenance) | `top_traders` lifetime | 0.54 TB |
| RC26 | Canary asks a 200-row page to check the last 30 s | `tape_page` canary arm | 0.31 TB |
| RC27 | Chart marks for the live tail re-read from raw trades every 15 s | `terminal_marks` live tail | 0.44 TB |
| RC28 | Public indexer routes have no caller identity or budget | `search_mint_in` sweep, `terminal_pools` | 0.5 TB |
| RC29 | Holder durable-trust lane left in shadow | reconciler trust pass | 0.72 TB |
| RC30 | Indexer writes a "not complete" holder meta row just before asking for it (INFERRED) | holder hydration 0 of 2.4 M | 0.37 TB and about 515 k RPC walks a day |
| RC31 | Migrated card with no provable graduation re-checked every 30 min for 7 days | migration-anchor loop | 0.46 TB, 172 k calls |
| RC32 | Card merge stage reads the stored row on every batch | `token_card_lookup` | 0.18 TB, 146 k calls |
| RC33 | Permanently negative identity answers expire after 60 s | `api_identity_lookup` | 33 GB |
| RC34 | Funder cache warm-loads only the newest 50,000 of 3.76 M links | insider guard, `trader_funders` | 0.25 TB |

### 3.3 Root cause per issue, with the evidence number

| Issue | Root cause in plain words | Evidence number | Source |
|---|---|---|---|
| 1 Counters | After any repair write, the indexer re-derived the token's whole life from raw trades to audit an answer the rollup had already served. It also did not protect the card, the least exact of four copies (540 trades applied twice a day) | 22.84 TB/day, 20,852 calls, 2,177 kills, 570 unrepaired disagreements/day (10-06) | S01 1, 3 |
| 2 Global Fees | The fee total lived only in the memory card and was lost on eviction; a job re-read the token's whole history from raw trades. Repair lanes stored fills with zero fee legs | 7.75 TB/day, 98.4% of calls raised nothing; about 15,000 zero-leg rows/day | S02 1, 2.3 |
| 3 Phantoms | Ingest at Processed commitment stores rows from abandoned blocks; the duplicate door keeps the wrong copy in 46% of fork pairs; nothing removes them | about 919 phantom rows/day, 341 real trades counted twice/day, 24 missing/day | S03 1, 2 |
| 4 Coverage | Seven lookups protected decisions about data the indexer wrote itself seconds earlier. The biggest asked a pool question that never changed. A MODIFY QUERY at boot moved the rollup's coverage floor and switched off the cheap path | about 9.4 TB/day, about 504 kills/day; 10-05 spike 17.8 TB | S04 1, 2.2 |
| 5 Cohorts, dev ratio | Stored cohort marked stale on every restore; a launch-window scan on the slot-sorted `pulse.trades` reads about 1.3 M rows for 215 rows needed; the `trades_unpriced` reason-first key costs about 1.04 M rows per call for every token; a crawl over old tokens triggered by restarts and rule epoch bumps | 10-25: 9.94 TiB/day; about 6.3 TiB of it from `trades_unpriced` (ESTIMATE) | S05, S05b, S05c |
| 6 Transfers backfill | The check names the launches and a slot range but not the day; the table has about 900 day partitions, so each proof opens every part | 1,312 calls/day, 2.4 to 4.1 TB/day; 0 lost rows in 14 days | S06 1, 2 |
| 7 ATH | Lanes A and C name tokens but not dates, so they open all 365 day parts of `candles_1m`; lane B re-asks raw trades a question whose answer never changes, with the "done" mark in memory only | 14 TB/day on 10-15 (37% of all reads) | S07 1 |
| 8 Chart 1s | The USD chart request has no cache, no coalescing: every request reads 25 minutes; the browser re-asks the full USD window on every cache hit; room seeds poll for about 40 s because `complete_to` lagged 40 to 48 s | 2.79 TB/day on 10-15; 276,196 USD reads | S08 1, 13 |
| 9 Holders | `pulse.transfers` was split into about 3,000 tiny parts across 911 day partitions with a no-merge cold tier, so one lookup of any token opens every part; plus two lanes (trust pass, hydration) whose output nothing used | 2.33 TB/day on 10-16; 9.4 M rows for a 9-row answer | S09 1, 14.2 |
| 10 Durable writes | A row lives only in RAM until ClickHouse says OK; failed batches are thrown away; a crash or deploy drops the buffers | 10-16 incident: 34,217 trade rows and 2,827 unpriced rows dropped, 17 ClickHouse OOM restarts | S10 1, 2.2 |
| 11 Trader analytics | Each panel re-aggregates raw trades that were already aggregated; the rollup read path was disabled; `wallet_links` read at 8,192-row granules | 1.93 TB/day (10-19), 3.23 TB/day (10-18) | S11 1, 2.1 |
| 12 Candle repair | A batch reads the same day of raw trades about 8 times; the demand (about 800 keys/day) came from J7's false phantom flags | about 1.0 TB/day, 255 reads over 1 M rows carry 1.091 of 1.098 TB (10-19) | S12 13.1, 2.2 |
| 13 Point lookups | Immutable create and graduation rows and the card's own last write are not cached though written by the same process; one cold-token poll in lockstep | 1.33 TB/day (10-19), 1.43 TB/day (10-27 baseline), about 490 K calls | S13 1, 9 |
| 14 Insider graph | Walks repeat after restarts because only the newest 50 K stored links are reloaded; funder of a busy wallet drifts because a walk reads at most 2 signature pages | about 280 K Helius credits/day; 7,853 stored funders changed on 10-20 | S14 1 |
| 15 Tape page | A new per-maker fill count reads a token's whole lifetime under a 5 s deadline and retries every 30 s with no cap; the 72-hour page read on mega-tokens scans 31 to 51 M rows | 10-24: 7.18 TB by 11:54Z, 90% of base reads timed out | S15 1, 2 |
| 16 Cohort steady reads | Same as issue 5 follow-up (TRE-8136); duplicate | 6.25 TB on 10-27 for two lanes | S16 |
| 17 Background tail | Eleven small jobs, none owned | about 3.6 TB/day total (10-27) | S17 |

### 3.4 Physical-layout causes that cut across issues

| Cause | Evidence number | Source |
|---|---|---|
| `pulse.trades` is sorted `(slot, signature, event_index)` but 98.8% of its read bytes filter by `mint`. A mint read costs what the bloom filter lets through | 98.8% of read bytes by mint; 61.9 TB/day, 3.2 M rows/call, 2,805 kills/day on 10-01; single-mint lifetime read 8.86 M rows | INV #1, SCH, FIN section C |
| A point lookup of a one-row-per-key table costs one granule in every active part | rows per read is about parts x granularity: creates 14 parts x 8,192; coverage 7 of 8 parts; mint_daily 38 to 47 parts | SCH X7, CAT #13 |
| Day partitions on a table read by token: every day is another part to open | 19 day parts read 155,648 rows, 1 month part read 8,192 (ft-1 test T1) | SCH X5 |
| Cold tier has `prefer_not_to_merge = 1`, so tiny parts moved there are frozen for ever | `transfers`: 3,124 of 3,130 parts on cold blob; Aug 2026 holds 1,342 parts; `trades` had 1,067 of 1,365 cold parts under 10 MiB | TRP 1, FIN section C |
| A day partition can only merge with itself, so each day stops at about 3 parts | transfers: 2,877 parts under 100 K rows | TRP 1 |
| Day-partition table read by `mint IN` plus a slot range cannot prune partitions | landed check: 1,932 parts and 30.3 M rows vs 8 parts and 260 K rows with a `block_time` bound, same 562 rows | S06 2.2 |
| `trades_unpriced` ORDER BY `(reason, mint, slot, ...)`, 31 day partitions, no time bound in the query | about 110 parts x 1.7 granules x 8,192 rows = about 1.0 M rows per call for any token | S05b 3a |
| `ReplacingMergeTree` state tables rewritten constantly: merge amplification | coverage 517x, graduations 829x, slot_expected 693x, wallet_links 236x, creates 179x | INV table |
| Lightweight DELETE on aggregating candle tables: mutation churn | candles_1m: 287 DELETE + 81 DROP PARTITION a day gave 182,000 MutatePart a day | INV #6, SCH row 11 |
| Mint bloom index (`GRANULARITY 4`) is useless on a hot token over a 27,000-slot window | 548 of 560 granules kept | S05b 3b |
| Array columns inside 8,192-row granules (`cohorts`, `holder_snapshots`) | cohort read-back reads 12.9 MB for one 1 KB row | S05b 3c |
| Reads and the writer share one ClickHouse user with a limit of 56 concurrent queries | 10-25: 4,683 and 13,180 code-202 rejections, including `INSERT INTO trades`; 10-16 incident OOM with the same user | S04 section 2026-10-25 |
| `async_load_databases=1` (image default) let inserts run before views loaded | 10-16: 6 trades inserts (12,038 rows) ran with `views=[]`; fixed by `async_load_databases=false` | S04 22a |
| Server memory limit | 17 OOM restarts on 10-16 with 24 Gi pod and 20e9 server cap | S04 22a |
| Aggregating-state dedup: additive views fold twice with a different insert token | `candles_q_*`, `candles_usd_*`, `mint_price_summary` had no dedup window until the fold-proof PR | S10 3.3, 2.4 |

---

## 4. What was changed and what happened

### 4.1 The 17 issues

State is the last state in the files, which stop on 2026-10-31 (S13, S14) at the latest. "Live" means in the production image per the issue file.

| # | Issue (Linear) | What was built | Live? | Before and after | Tried, failed, rolled back | Source |
|---|---|---|---|---|---|---|
| 1 | Exact counters (TRE-6074) | Confirmed-slot gate on writes (A); daily per-cell reconciliation with a fingerprint column `mint_daily.fp` (migration 0141) (B); exact card = durable sum + committed deltas + identity-keyed overlay (C) | CLOSED 10-18, all live (prod `a015b61d0`); old check off 10-12 07:12Z; reopened 10-20 for a residual | 25.39 TB/day (10-05) to about 1.19 (10-15): `counters_rebuild` 23.57 to 0.91, `mint_daily_counters` 1.57 to 0.07, new reconcile 0.18, card_base 0.02. About 0.8 at close. Residual 1 to 1.5 TB/day from 10-20 (raw fallback when gate closed, 1% sample) | Staging read storm (509,506 point reads, 2.41 TiB in 2.5 h); prod repair loop (570 GiB in 35 min); 393,796 cards parked `uncovered_history` because migration 0141's MODIFY QUERY moved the coverage floor; repairs did not converge (17.73 TiB in 11 h); prod rollback 10-16 20:54Z; `ingest_time` MATERIALIZED column unknown identifier broke reconcile 10-23 to 10-25 | S01 11, CTX 5.2 |
| 2 | Global Fees Paid (TRE-6078) | `pulse.trades.fee_counted_lamports` and `fee_rule_version` (migration 0142); `mint_daily.gfee_lamports`, `gfee_unstamped_rows` via separate view `mint_daily_gfee_mv`; one-time fold from 2026-09-18; confirmed-only amount for bots; coverage states; exec_fee removed | CLOSED 10-18, all live | `exec_fee` per day 10-04 16.92, 10-05 8.47, 10-06 6.97, 10-07 10.01, 10-08 8.41 TB, then 0 on 10-09 and 10-10; `exec_fee_inflated` writes 29,867 to 37,296 rows/day then 0 from 10-09; card equals durable fee on 71 of 71 sampled tokens; stamped fee equals the card's fee on 54,967 of 54,982 pairs (99.97%); new view added `mint_daily` parts 791/h to 1,649/h | PRs merged before the last Greptile fixes (I2-T14); fee-only rows must carry real `min_slot`/`max_slot` (trap); cell rewrite resets unlisted columns (trap) | S02, STL |
| 3 | Phantom and forked trades (TRE-6086) | Slot-status feed; `CH_CONFIRMED_GATE` (trades) and `CH_CONFIRMED_GATE_ALL` (47 write paths); fast abandonment; RPC backup verdict; live retraction (silent, decided 10-09) | CLOSED 10-17, last fix live 10-20 | About 919 phantom rows/day stored and 46% wrong-copy rate before. After the gate (checked 10-12, 4 days): 0 rows stored in any of 542 skipped slots (pre-gate control 100 rows in 5 slots), 0 twins, 0 fork pairs after 10-08 09:30, 0 wrong drops; our stream reports confirmation at p50 200 ms, p99 437 ms; early verdict agreed with finality on 112 of 112 | Steps 5 (hourly correction) and 6 (history clean-up) NOT built by owner decision 10-09; leaks stay counted only; gate fails open after 30 s, on feed loss, at 200,000 held rows. 10-12 checks that FAILED: database delay p50 4.78 s, p99 about 29.6 s (baseline 3.6 s and 9.8 s, cause UNKNOWN); `released_unknown` 1,347,061 holder_state rows in 24 h with 0 coverage gaps; RPC backup answered 13,939 getBlocks in 24 h with 0 reconnects. Parts per hour of the trade pipeline +12%, merges +34% | S03 7, STL |
| 4 | Coverage lookups (TRE-6190) | Floor fix; exact zero from the rollup (`CH_ZERO_EXACT`); one verdict and viewed-only rooms; quote-asset live-only (pool walk and probe deleted); `mint_daily` re-layout (flat, granule 1024); zero self-check; fold proof; `async_load_databases=false` | CLOSED 10-25 | About 9.4 TB/day and about 504 kills to 0.317 TB/day and 1 kill (10-16, 24 h, issue arms only) | 10-17 zero guard tripped (13.18 TB in 7.5 h; about 35 TB that day); 10-25 post-close surge to 1.37 TB/day (chart burst exhausted the 56-query user limit); st#3827 regression (cached identity width) | S04, S04 20 |
| 5 | Launch cohorts, dev ratio (TRE-6288, follow-up TRE-8136) | Trust stored cohort (`COHORT_TRUST_STORED`, migration 0171 `complete_through_slot`, `rule_epoch`); one-time re-derivation; per-creator dev-ratio state; follow-up: scans read `trades_marks`, `trades_unpriced` mint-first relayout, `pulse.cohorts` granule 256, proof at window close, coverage guard as state | Parts 1 and 2 live 10-20; TRE-8136 steps mostly in prod 10-27/28 | 7.67 TB/day (10-07) to 9.94 TiB/day (10-25, after a rule-epoch bump) to about 1.1 TB/day pace (10-28, two lanes) | Re-derivation stalled on pruned-stamp overflow (fix st#3840); rule epochs 4 and 5 (10-21, 10-23) outdated 5.19 M stored rows; rerun stopped 10-24 on a 60 s transfers-era timeout; L5 per-part epochs waits for the rule owner | S05 to S05d, S16 |
| 6 | Transfers backfill landed check (TRE-6770) | Writer commit receipts; open capped rows held in RAM | DONE 10-19 (live 10-17 09:05Z) | Landed check 5,458 GB (10-16) to 0.72 GB (10-18) to 0.36 GB (10-19); 0 lost rows, 0 re-walks | S06 2.7 first recommended no action (0.8 CPU-h/day, ends by itself); Anand then set the goal of zero landed-check reads (S06 12) and receipts were built; defect found, not fixed: `old_row_exists_sql` omits the mint for `pulse.transfers` | S06 |
| 7 | ATH lookups (TRE-7079) | `mint_daily.high` column (migration 0174) with fold; readers B and A on the column; `pulse.candles_1m_day_high` table (migration 0178) for day-pruned C; boot view replay fix; `candles_1m` re-layout; `candle_day_high` and `mint_price_summary` at granule 256 | Steps 1 to 4 flags live 10-20 to 10-23; layout step 1 live 10-28 11:14 to 11:18Z; step 2 live 10-27 | 14 TB/day (10-15) to B 7.9 TB/day to about 13 GB/day (10-21); 4.86 TB/day on 10-26 before layout step 1; target 0.5 TB/day not yet measured | First four PRs closed by Anand 10-17 and rebuilt; pruned C regressed 10-23 (about 4x worse, 50% timeouts), rolled back (st#3865), refixed; day pruning on `mint_daily.high` proven NOT exact (1 of 89 token-days had a candle above the column) | S07, S07b, STL |
| 8 | Chart 1s reads (TRE-7113) | Frontend: narrowed 1S USD re-ask (fe#9326), live edge never waits on USD (fe#9327); backend phases (USD ring st#3962, room seeds st#3960, coarse reads st#3961, labels st#3959) drafted; `complete_to` lag fixed in the candle program | Frontend changes live about 10-23 15:00Z (INFERRED from the drop in the USD to SOL call ratio, S08 15); backend phases drafts to dev 10-25, deploy not confirmed in the files | 1S USD: 276,196 calls, 1.98 TB (10-15) to 25,672 calls, 0.101 TB (10-24); 1S SOL 0.389 TB (10-24); USD bytes per SOL call 3.7 MB to 0.54 MB | Original estimate "1.98 to 0.2 TB" was wrong: cost per call is set by parts, not window length (S08 13.6) | S08, STL |
| 9 | Holder reads (TRE-7174) | `pulse.transfers` rebuilt to month partitions (st#3949); trust pass off; hydration off; `holder_snapshots` granule 256 (st#4090, #4096) | CLOSED 10-30 | 2.33 TB/day (10-16) to about 0.09 TB/day (10-29 to 10-30, 18 h) | Creation-time floor REJECTED by Anand 10-20 (rule 11); phase 4 no-row memo missed (99.5% of calls asked once); rebuild blocked 10-27 by disk (102 GiB free vs 126 GiB floor), disk P20 to P30 10-28 | S09 |
| 10 | Durable writes (TRE-7388) | `st-chlog` write-ahead log on a local fsynced disk for every insert, spool mode, always on | ALL LIVE (prod `515ee6e1d`, 10-23) | Prod 10-21 to 10-23: appended 547,963, acked 538,776; 5 handovers drained | S4 staging ClickHouse-outage test not run; `wt.token_identity` writes failed from 10-21 (u128 vs UInt64) until st#3827 | S10 |
| 11 | Trader analytics (TRE-7416) | Step 1: `wallet_links` granule 256 (st#3710), pro-trader P2 off (st#3701). Step 2: rebuild `trader_pnl_daily` flat with full history plus new columns (st#3800), KOL increment (st#3803) | Step 1 live 10-21 14:25Z. Step 2 PRs open on 10-22; production blocked by disk | Funders read 2.26 M to 101 k rows, 166 to 6.9 MB per call (22x) | Projection `p_by_trader` impossible (lightweight DELETE refused on a table with projections in 24.8); prod disk 56.6 GiB free vs about 59 GiB needed on 10-21 | S11 |
| 12 | Candle repair reads (TRE-7417) | Not built under this issue. The candle program rebuilt repair as stage, check, publish, delete, copy (st#3704) | PARTIAL: candle program PRs merged to dev | About 1.0 TB/day (10-14 to 10-19) | Awaiting go; K1 (delete then insert leaves empty days; 1,429 mints on 10-10) | S12 |
| 13 | Point lookups (TRE-7420) | Write-through map for creates and graduations (`CH_POINT_LOOKUP_MAP`, st#4093); sticky merge reads its own image (st#4095) | LIVE 10-30 06:06Z | 1.43 TB/day (10-27) baseline; 24 h after: creates 0.077, graduations 0.124, card 0.164, search 0.200 TB; exact, bytes target not met | Targets (creates + graduations under 0.10, card under 0.07) missed | S13 |
| 14 | Insider graph (TRE-7536) | Final-link flag and lookup before walking (st#4097), unknown for capped funders (st#4100), credit budgets (st#4148, #4149) | Phases 1 and 2 live 10-29/30; phase 3 built 10-31, not merged | About 280 K credits/day; 311 K on 10-27; 174.7 K on 10-31; ESTIMATE about 76 K after A+B | None recorded | S14 |
| 15 | Tape page reads (TRE-7913) | Kill switch `TERMINAL_TRADER_TX_COUNT=0` (st#3911, #3915) | LIVE 10-24 13:31Z | `tape_page` 13.2 TB (10-24) to 0 (10-25); base reads 0 in 13.5 h | Phases 1 to 3 (give up, carry-forward counts, no 72 h fall-through) not built; D1 product question open | S15 |
| 16 | Cohort steady reads (TRE-8436) | None; duplicate of TRE-8136 | n/a | 6.25 TB (10-27) to about 1.1 TB/day pace (10-28) | n/a | S16 |
| 17 | Background tail (TRE-8437) | None; research not started | n/a | about 3.6 TB/day (10-27) | n/a | S17 |

Total reads, as the files record them: 68.7 TB/day (10-05), 38.3 TB (10-19, best day), 70.68 TB (10-16/17, zero trip), 72 to 85 TB (10-20 to 10-22, one-time sweeps and the pruned-C regression), 30.0 TB (10-27), 10.46 TB (10-30) (CTX 5.1, S04 23, S17 12). Phase 1 measured 33.7 to 49.9 TB/day on 2026-11-17 to 11-22 (P1AUD section 2), so the volume rose again after October.

### 4.2 Table re-layouts and their measured effect

| Table | Layout change | Date and state | Measured effect | Source |
|---|---|---|---|---|
| `pulse.transfers` | Day partitions (911) to month partitions (35); bloom filter on `mint` (GRANULARITY 1), `PRIMARY KEY (mint, slot)` ORDER BY unchanged, minmax on `block_time`, granule 2048 (plan), codecs; built mint-range chunks; old table kept as `transfers_v2` | Swapped 10-28 10:58:30Z; 515,101,652 keys equal | Parts 3,130 to 114 (35 partitions, 35.2 GiB); holder flows 11.48 to 0.008 M rows/call, fanout 11.49 to 0.010 M (1 h after); P1AUD 11-23: 26.6 M to 145 K rows per query. Old table 50.9 GiB still present on 11-23 (P1AUD) | S09, TRP, P1AUD section 3 and 7 |
| `pulse.candles_1m` | 366 day partitions to month partitions, granule 8192 to 1024, 13-month TTL (design); other day-layout candle tables untouched | Live 10-28 11:14 to 11:18Z; 102,519,595 rows, every day proven equal before the swap | Estimate only in October: ATH candle reads 61 G to 4.5 G rows/day (13x). No measured after in the files. P1AUD 11-23: `candles_1m` still 114,720 queries/day, 2.4 TB/day, 554 K rows per query (different mix of shapes) | S07b, S07 status, P1AUD |
| `pulse.cohorts` | Granule 8192 to 256 (L3); arrays unchanged | Planned in st#4014 (approval pending 10-27); P1AUD 11-23 shows granule 256 (INFERRED done) | 41,000 rows per query to 3,425 (P1AUD section 8) | S05c, P1AUD |
| `pulse.holder_snapshots` | Granule 8192 to 256 | Switched 10-29 ~12:00Z; 1,707,775 rows equal | 35,888 to 801 rows per call; 193 GB/day to about 4 GB/day | S09 status |
| `pulse.mint_daily` | Month partitions (20, 15 of them dust) to no partition; granule 8192 to 1024; columns unchanged | Switched 10-12 ~12:25Z (flag removed 10-16) | One-token coverage read 225,920 to 236,521 rows to 2,638 rows (167 KiB, p50 22 to 3 ms); rehearsal: 137,651 rows/read (old) to 11,705 (flat 1,024) | S04 18, 19 |
| `pulse.wallet_links` | Granule 8192 to 256 | Live 10-21 14:25Z; 4,650,042 rows equal in 3.9 s | Funders read 2.26 M to 101 k rows, 166 to 6.9 MB per call (22x) | S11 14.7 |
| `pulse.trades_marks` (new table) | Token-first slim copy of `trades` (20 columns), ORDER BY `(mint, block_time, slot, signature, event_index)`, day partitions, 30-day TTL, filled by a materialized view (migration 0176); columns `ix_name` and `venue` added by migration 0187 | Live 10-13; 264 M rows, 20 GiB on 10-26 | Typical launch window: 3 parts, 15,756 rows vs 1 part, 80,314 rows on `trades` vs 106 parts, 857,988 rows on `trades_unpriced`. Bundle scan reads 73,310 rows with both bounds vs 1,216,771 on `trades` (S05c 6) | S05c |
| `pulse.trades_unpriced` | Key `(reason, mint, slot, ...)` to mint-first `(mint, slot, signature, event_index, reason)`, granule 1024 | PR st#4012 open 10-27; P1AUD 11-23 shows the new key and granule 1024 (INFERRED done) | Plan: unpriced arm 6.3 TiB/day to 5 to 10 GB/day (ESTIMATE) | S05c, P1AUD |
| `pulse.trader_pnl_daily` | Flat, granule 1024, no TTL, full history from 2024-08-20, new columns | PRs st#3800 and #3803 open 10-22; P1AUD 11-23 shows granule 1024, 473.5 M rows (INFERRED rebuilt) | Rollup read for one token whole history: 127 to 190 k rows, 7 to 16 MiB, vs raw 2.6 to 34 M rows (S11 14.2) | S11, P1AUD |
| `pulse.mint_price_summary`, `candle_day_high` | Granule 8192 to 256 | PRs st#3996, #4006, #4008 merged dev 10-26; promotion pending | Estimate only | STL ship log |
| `pulse.trades` | No change. Re-sort to mint-first (T#16) was never done | P1AUD 11-23 still `(slot, signature, event_index)`, 522.3 GiB | n/a | P1AUD, SCH |

---

## 5. Product requirements and decisions that constrain the schema

### 5.1 Requirements R1 to R4 and C1 to C7 (DEC, in force since 2026-10-05)

| ID | Requirement |
|---|---|
| Standing rule | Do not trade away correctness merely to reduce ClickHouse reads. Chain: preserve the product requirement, find why the current implementation is expensive, redesign the computation and state, organise the data, write the query for it, benchmark it |
| R1 Counters | The counter must be correct. The 26 TB/day cost may not be removed by accepting errors, disabling, sampling or weakening verification. Make the exact counter cheap; do not repeatedly scan a token's whole history |
| R2 Global Fees Paid | Exact fee tracking from the point the new system is authoritative. No historical backfill unless the product needs it. A tracked value is never mistaken for a lifetime value. No new table assumed |
| R3 Existing fee values | Not trusted. New state must be correct, durable, correctable in both directions. Not acceptable: set to zero, carry forward blindly, new table without analysis |
| R4 Bots | Bots receive a trustworthy fee value and never decide on a silently wrong one. Behaviour for unknown, stale or reconciling state is determined by analysis. The decision path must not trigger an expensive ClickHouse scan |
| P3 | Fee is counted per fill (per trade event), as built |
| Q-W | On-screen wording of a tracked total is deferred (frontend) |
| C1 | Correctness is non-negotiable |
| C2 | Optimise the work, not just the SQL: ask whether the computation belongs at ingestion, as state, aggregated, cached, moved out of ClickHouse, or queried differently |
| C3 | Optimise schema and queries together |
| C4 | Avoid unnecessary new tables; a new table only when workload and storage analysis justify it |
| C5 | Handle corrections and failures (restarts, duplicates, phantoms, retractions, recovery) without full historical rebuilds |
| C6 | Use the existing metrics heavily as proof |
| C7 | Preserve product semantics: never present a partial value as a complete lifetime value |

### 5.2 Decisions

| Decision | Status | What it fixes for the schema |
|---|---|---|
| Decision 5, quote-asset cards (mSOL, jupSOL, xStocks, about 460 to 543 mints) | IN FORCE, approved 2026-10-10 (DEC table). The `LED.md` row still says "SKIPPED" (disagreement; DEC and S04 17 are later) | Live-only from first sighting; no pool probe or walk; repair fills kept; coverage is "tracked since first sighting" |
| Question 11, transfers backfill | SKIPPED by Anand 10-06 | Not investigated |
| Decision 12, launch cohorts for tokens not seen born | IN FORCE 10-06 | Keep cohorts (51 of 505 live running bots gate on a cohort); one stored row per token and rule version; recompute only when launch-window rows or the rule change; durable "cannot be determined"; unknown never passes a bot cap silently; rule-versioned replace instead of union |
| Decision 13 points 1 to 5, dev ratio | IN FORCE 10-06 | Labelled "tracked since" lower bound (window since 2026-06-12); one creator identity (37 of 80 sampled creators were wrong because of identity); per-creator state updated on create and graduation; lifetime chain fill off; unknown stays unknown. Lifetime baseline deferred (BKL U3) |
| Decision 14, all-time high | PROPOSED 10-06, still awaiting approval | ATH carries coverage (complete, since date, unknown); one bounded fold of 06-12 to 08-20; held at (token, day) grain so a wrong day is fixed by one day; entry ATH gate waits on "since" or unknown. Which quantity: card uses USD market cap, summary holds SOL price |
| Rule 11 (CTX section 2, Anand 2026-10-20) | IN FORCE | "Never make a per-token read cheaper by bounding it to the token's birth. A token born 2 years ago still reads 2 years. A per-token read should cost about the size of that token's data, whatever its age: fix the table layout (few partitions, large merged parts, sorted by token) or keep the answer as state." Before proposing a query-side bound, check the table's parts and partitions |
| Other CTX rules (section 2) | IN FORCE | 1: correctness is never traded for fewer reads. 2: do not ask Anand to choose an implementation that code, schema, workload or metrics can answer. 4: no new tables unless the workload and storage analysis justify them. 5: every claim labelled MEASURED, INFERRED, ESTIMATE, PROPOSED or UNKNOWN |
| P4 gross volume (S01 9) | DECIDED 10-06 | The card's lifetime `total_volume_sol` is gross: every fill, wash legs included, exactly as `mint_daily.vol_lamports` |
| P2 counters, tokens not seen from birth (S01 9) | DECIDED 10-16 | Show a marker: keep the number and mark it "counted since a date" |
| P2 retraction display (S03 7) | DECIDED 10-09 | A retracted fill disappears silently |
| P1 bot trigger (S03 10) | RECOMMENDED: confirmed for entries, processed for protective exits; additive inputs (fees, counters) always from confirmed data | Not clearly decided in the files |
| D1 tape fill count (S15 10) | OPEN | Lifetime count (needs carried-forward state) or tape-window count (72 h) |
| P1 product, wick as ATH (S07 I7-P01) | OPEN | Does a one-moment wick count as the ATH (decides whether the clean-peak lane stays) |
| Transfers retention (SCH G.3 row, TRP 2) | "never delete" (ON HOLD 10-20 on the 90-day TTL idea) | Holder flows read a token's whole life |

### 5.3 What "correct" means in the data (definitions the schema must keep)

- Canonical trade: one fill identified by `(signature, event_index)`, in a block the cluster confirmed. No phantoms, no abandoned fork copy, no twins (S01 section 4).
- Side-pool rows are excluded from candles, counters and cohorts (`ohlc_side_pool = 0`; S05b sample SQL; TRE-6026 in S01 11).
- Fee per fill, in integer lamports, rule versioned (S02 section 4).
- Rollup cells are summed columns that cannot subtract; duplicates fold twice; a cell can only be rewritten (S01 3.2).
- Within one slot, ordering uses the shared ordinal in section 6 (SCH X1). Same-slot rows with the same `event_index` exist (62% of rows on 10-01 share `(mint, slot, event_index)` with a different signature, SCH X1).
- `pulse.trades` has no finality column; confirmed gating happens at insert (S03 3).

### 5.4 Stated freshness and latency requirements per feature

| Feature | Requirement as stated or measured | Source |
|---|---|---|
| Lifetime counters on a card | Minutes; not time-critical for the audit; the exact card converges to durable sum plus not-yet-durable fills at once | WM 3A, S01 4 |
| Global Fees Paid | Live per trade (met by ingestion); durable copy lands minutes to 24 h later | WM 3B |
| Bot buy decision | Pure function of the signal frame, 0.5 ms p50, no ClickHouse client in the bot's dependency tree | S02 2.4, R34 |
| Chart "full history" badge | Seconds; frontend tolerates 15 s | WM 3C |
| Live chart bar | Over WebSocket; 2 s resync poll; server caps 2,000 bars and 28 days; resolutions 1S to 1D; default 1S; first load 1,500 buckets; scroll back 200 at a time | WM 3G |
| Top Traders | About 20 s cache; frontend re-reads on every trade frame at least 5 s apart; screen shows 100 rows; question 19 (is 20 s acceptable, must the largest tokens answer) still open | WM 3H, 6 |
| Tape | Live tape from RAM (cap 500); ClickHouse for cold opens and pages; deadline 5 s | S15 3, Q/tape_page |
| Time from block to ClickHouse commit | p50 about 3.6 s, p90 7.8 s, p99 9.8 s (5 s batch age); confirmation adds about 0.15 to 0.6 s | S03 6.4 |
| Dev ratio badge | Shown 4 to 9 s after create today (waits for the create to reach ClickHouse); target "at ingest" | DEC Decision 13 |
| Chart marks | 10 s cache; may lag one refresh | S03 6.4 |
| Cohort values on cards and for bots | Stored cohort read on restore; a launch fact that does not change after the window closes | DEC Decision 12 |
| ATH | Raised live per fill; durable (token, day) value for correction | DEC Decision 14 |
| Holder lists | Live RAM book or RPC walk; stored holder book is not served (trust has not been earned) | S09 4 |

---

## 6. Schema ideas already on file

Everything in this section is a **candidate idea from October, not a decision**. It is listed so Phase 3 and 4 can see what was thought of. I have not evaluated it. Sources: `tables/SCHEMA.md` (dated 2026-10-02, "Stage S", design only, nothing applied), `final-production-clickhouse.md` section G, `redesign/BACKLOG.md` T1, and the issue files.

### 6.1 Cross-table ideas (SCH X1 to X9)

| ID | Idea | Numbers quoted for it |
|---|---|---|
| X1 | One shared ordinal `Tuple(UInt64, Int32)` for argMin/argMax states in candles and `mint_daily`: `(if(block_time >= 2026-08-25, slot * 2^30 + (tx_index if slot >= 451719008 AND tx_index < 2^30 else bitAnd(cityHash64(signature), 2^30-1)), slot), event_index)` | 12,711,424 of 20,604,188 trades on 10-01 share `(mint, slot, event_index)` with another signature |
| X2 | `ReplacingMergeTree(ingest_version, is_deleted)` plus `lane` and `writer_epoch`; `ingest_version = (writer_epoch << 32) or chunk_seq`; order `(mint, slot, signature, event_index)`, `PRIMARY KEY (mint, slot)`. A `sig_hash` column was rejected | `sig_hash` +8.0 B/row, +6.7%, +13 GiB; version columns under 0.1 B/row; 1.79 rows per `(mint, slot)` |
| X3 | `non_replicated_deduplication_window = 10000` on every insert target and view target | 19,081 inserts/day: window 1,000 covers 75 min, 10,000 covers 12.6 h |
| X4 | Codec vocabulary: ZSTD(1) base58 strings, ZSTD(3) free text on tables up to 5 M rows, LowCardinality for enums, T64 on dense amounts, Delta on time/slot, Gorilla on prices, T64+ZSTD on sum counts; `SimpleAggregateFunction(sum, UInt32)` is rejected by 24.8 | `trades.signature` 64.75 vs 89.0 B/row (LZ4); `real_sol_reserves` 4.03 vs 5.08; 1,736 of 1,903 columns have no codec in P1AUD |
| X5 | Partition unit per retention class: month for raw facts, day for 3-day and 30-day tables, week for 14-day ledgers, month for 90-day rollups, `tuple()` for state | 19 day parts read 155,648 rows vs 1 month part 8,192 (ft-1 T1) |
| X6 | Keep base58 `String`, never `FixedString` in the first cut | `FixedString(64)` saves 0.6 to 1.2% of the signature column |
| X7 | `index_granularity = 256` for one-row-per-key state tables, `PARTITION BY tuple()`; no `min_age_to_force_merge_seconds` on them | rows per read = parts x granularity: 2.0 to 3.6 k at 8 to 14 parts |
| X8 | If the indexer caches hot lookups in RAM, the tables become write-mostly durable copies, cheap to scan once at boot | about 666,000 calls/day to cache (CAT) |
| X9 | Small-table flush cadence 30 s instead of 5 s (dependency, not schema) | merge amplification 125x to 830x on small tables |

### 6.2 Per-table targets (SCH summary table)

| Table | Current (10-01) | Target idea | Numbers quoted |
|---|---|---|---|
| `trades` | RMT(block_time), day partitions, ORDER BY `(slot, signature, event_index)`, G 8192, codec only on `block_time`, two bloom indexes, Blob cold tier; 1.776 B rows, 286.7 GiB, 173.4 B/row | RMT(ingest_version, is_deleted), month partitions, ORDER BY `(mint, slot, signature, event_index)`, PRIMARY KEY `(mint, slot)`, G 4096, codecs, no skip indexes, single local tier, 13-month TTL | About 110 B/row (about 181 GiB); single-mint lifetime read 8.86 M to 135 k rows at 20 open-month parts (94 k at 10, 176 k at 30); merge amplification for month partitions UNKNOWN |
| `trades_recent` | not in production on 10-01 | Slot-ordered, day partitions, 3-day TTL, for slot-window readers | ft-1 T1(d): 2,000-slot window 1.5 M rows on day partitions vs 25.8 M on month partitions of a mint-sorted table; about 60 M rows, 10 GiB |
| `transfers` | day partitions | Month partitions, mint-first, PK `(mint, slot)`, G 4096, codecs, 90-day TTL (ON HOLD), later plan: bloom on mint, G 2048 | B/row 106.9 to about 73 |
| `candles_1s`, `candles_1m` | day partitions; DELETE-based repair | `candles_1m` month partitions, G 1024, 13-month TTL; repair by partition swap (`REPLACE PARTITION`) from a corrected copy; `candles_1h` as a 5-minute scheduled rollup | B/row 73.1 to about 59; `chart_1h` 686 k to about 20 k rows |
| `mint_daily` | month partitions, G 8192 | `PARTITION BY tuple()`, G 256 (built: 1024), new columns `exec_fee_lamports`, `high_price`, first/last price time, fee model; retire `mint_price_summary` | B/row 273.5 to about 206; point read 160 to 186 k rows to at most 2.6 k |
| `trader_pnl_daily` | month partitions, 90-day TTL | G 2048 and codecs; no `p_by_trader` projection (projection costs +155% bytes and needs `deduplicate_merge_projection_mode`); built later: flat, no TTL, new columns | B/row 75.0 to about 53 |
| `holder_state` | RMT(ver), no TTL; 22% duplicate versions, 36% zero-balance rows | `is_deleted MATERIALIZED balance_raw = 0`, G 2048, weekly `OPTIMIZE ... FINAL CLEANUP` instead of a TTL (a TTL inside a part can resurrect an older version) | B/row 58.0 to about 42; 44.9% of keys latest-zero |
| `cohorts`, `coverage`, `creates`, `graduations`, `holder_book_meta`, `token_card`, `holder_snapshots`, `wallet_links`, `wt.token_identity` | G 8192 (token_card 1,024), `tuple()` | G 256 plus codecs; `creates` keeps `p_by_creator` widened with name and symbol and drops search indexes; `token_card` drops its two search indexes | 17 `lower(symbol)` calls/day read 2.71 M rows (100% of `token_card`); `holder_snapshots` `top_owners` is 90% of bytes with no SQL reader |
| `trades_unpriced` | key starts with `reason` | mint-first key, G 1024 | 208 k rows/call; 48x merge amplification |
| `pools` | 4.9 M rows/day appended into a 372 k-row table | Write only on change; G 1024; drop dead `base_vault`/`quote_vault` | 13x its size per day |
| `txs_undecodable` | 5,747 `ALTER UPDATE`/day as a claim queue | Append-only facts + claims ledger | 146 k MutatePart/day to 0 |
| `slot_expected`, `ingest_breaks`, `quote_price_log`, `fee_claims`, `programs_undecoded`, `wt.fills` | various | Partition and key changes per card (for example `PARTITION BY intDiv(slot, 6480000)` for `slot_expected`, `tuple()` for `wt.fills`) | `wt.fills` 1,253 partitions for 6.7 M rows |

Totals quoted: the 26 redesigned tables 375.3 GiB to about 244 GiB (-35%) at 10-01 row counts (SCH).

### 6.3 Final-architecture ideas (FIN sections D, G, P)

| Idea | Note |
|---|---|
| Confirmed-slot gate on ClickHouse writes only, Processed to Redis/WebSocket unchanged; 30 s fail-open with `lane = 'unconfirmed'` | built as issue 1 part A and issue 3 (S03) |
| Idempotent inserts: `insert_deduplication_token = epoch:lane:table:chunk_seq`, `deduplicate_blocks_in_dependent_materialized_views = 1`, `non_replicated_deduplication_window = 10000` | partly built (S10) |
| `trades_recent` 3-day slot-ordered copy through a materialized view | not built |
| Single local tier, Blob only for backups and a Parquet archive; no `Merge` view over hot and cold | Phase 1 shows Blob tier still used on 11-23 (P1AUD) |
| `candles_1h` scheduled job instead of 5 m and 15 m materialized-view rungs | not built |
| Replica plus Keeper only after a restore drill passes | no backup existed on 10-23 (CTX 5.5) |
| Separate ClickHouse users per lane (`st_writer`, `st_interactive`, `st_background`, `ops_mcp_ro`, `st_ai_ro`) with bound profiles | issue 4 follow-up (a) in S04 section 2026-10-25 proposes a writer user |
| "What we deliberately do NOT build": Merge hot/cold views, 5m/15m/1h MV rungs, `mint_price_summary` as an MV target, hash-partitioned `holder_state`, FixedString in the migration, `minmax` skip index on `slot`, bounding raw reads as a lever, age-forced merges on closed partitions, `async_insert`, Buffer tables, query cache, Distributed tables, a second sort copy of `trades` | FIN section P |

### 6.4 Backlog T1 and other ideas filed with the issues

- **BKL T1.** The daily verification needs: one day of trades readable once cheaply with `FINAL` semantics; one token's rows for one day readable without scanning the day; one token's lifetime sums as one small read; a defined "day sealed" point for late rows (S01 5.4, BKL T1).
- **`pulse.transfers` rebuild plan (TRP).** Use month partitions, a bloom filter on `mint` (the biggest single lever, false positive rate about 2.5%), `PRIMARY KEY (mint, slot)`, granule 2048 (lab compares 1024, 2048, 4096), codecs, copy old months as disjoint mint ranges, move to cold only after merge. Rejected there: aggregating view for flows (writers re-insert and an aggregate would double count), `FixedString`, owner projection on 24.8, TTL delete, lightweight DELETE or `is_deleted`, query cache. Later options needing an upgrade: query condition cache (25.3+), skip indexes across OR (25.12+), `_part_offset` projections (25.11+).
- **ATH as a per-day column** `mint_daily.high` (S07 14); **a day-high bound table** `candles_1m_day_high` (S07 24).
- **Launch-window source rows** in `trades_marks` (mint-first slim copy) instead of a new `launch_fills` table (S05c 4, a new table was withdrawn 10-26).
- **Leg table** for holder flows (one row per mint, owner, side, kind, counterparty) fed by a view, only if huge tokens stay slow (TRP section 2 "MAYBE", S09 14.4 Step B).
- **Per-part rule epochs** packed into the existing `rule_epoch UInt16` (S05 proposal).
- **Counted fee on the row** (`fee_counted_lamports`) and a fee-only backfill into the rollup (S02 6).
- **Per-creator state** updated on create and graduation (DEC Decision 13).
- **A fingerprint column** in the rollup (`fp = sum(cityHash64(signature, event_index))`) so "same totals, different trades" is detectable (S01 5.3).

---

## 7. Gaps and stale numbers

### 7.1 What October did not cover

- **`wallet_tracker`.** The database (19 objects, 3.49 B rows, 920.9 GiB, 19 TB/day of reads across `raw_tx`, `wallet_tx`, `legs`) is in P1AUD section 2 and section 3. October knew only the `wt` database (13 tables, 3 with data; INV: `wt.fills` 6.6 M rows, `wt.token_identity` 561 K rows) and could not even list `wt` from the ops user (INV section "What is in scope"). Its read patterns are not in the October files. Phase 1 says its queries "carry hashes, not names" in the rollup (P1AUD, open-items table, row "Read patterns of the three `wallet_tracker` tables").
- **Other chains.** Nothing in October covers the EVM chain, `pulse_evm` or Robinhood. The October program is single-chain Solana (`chain` appears only in `token_card` and `wallet_tracker` keys).
- **New tables that appeared after October's measurements:** `trades_marks` (migration 0176, 10-13, covered in S05c only), `candles_1m_last_close`, `candles_1m_day_high`, `mint_first_fill`, `token_completeness`, `candles_usd_*`, `candles_q_*`, `pool_candles_*`, `sol_usd_minute` and repair staging tables. The October catalogue (09-30) does not list their query families (CAT covers 49 shapes). Their read shapes appear only where an issue touched them (for example `candles_usd_1s` in issue 8).
- **The new `trades` layout was never built or benchmarked** in October. The mint-first re-sort (T#16) waited on a backup (P1), the writer change (W#11) and a disk change. P1AUD shows `trades` still sorted by slot on 11-23. The 14x to 250x gain for a mint-first layout is from the ft-1 harness (FIN section C, "0092 runbook"), not from production.
- **Raw-retention requirement for trades.** FIN section Q lists it as UNKNOWN. October assumed 13 months as the disk model ceiling (SCH `trades` checklist row 8).
- **Which products read which tables** at the HTTP level: October traced by code and query shape, not by user. Frontend facts came from local checkouts, not what Vercel serves (WM 9 notes; S08 U4 settled later from GitHub deployments).
- **Several families have no SQL text in the files** (section 2 end).
- **Never settled in October (UNKNOWN or open):** Decision 14; question 19 (top traders freshness); questions 6, 15 to 24 of WM 6 (about 19 open); D1 tape count definition; issue 8 USD ring in production; issue 12 build; issue 15 phases 1 to 3; issue 17 research; BKL U1, U2, U3; the `old_row_exists_sql` mint omission; why `complete_to` lagged beyond the confirmed-gate regression; the open-month part count under month partitions (SCH `trades` UNKNOWN); G 4096 vs 2048 vs 8192 on real shapes; CLEANUP duration on `holder_state`; whether `writer_epoch` survives a Redis loss; no ClickHouse backup existed (CTX 5.5, still the oldest hand step on 10-23).

### 7.2 Numbers that are clearly stale

| Item | October value | Value in Phase 1 (2026-11-23) | Note |
|---|---|---|---|
| `trades` rows, size | 1.776 B rows, 286.7 GiB (10-01), 2.26 B rows, 387 GiB (10-25) | 2.93 B rows, 522.3 GiB | P1AUD section 3; S05b section 2 |
| `trades` partitions, parts | 497 partitions, 1,675 parts | 550 partitions, 1,828 parts | P1AUD section 7 |
| `trades_marks` | 264 M rows, 20 GiB (10-26) | 695.2 M rows, 53.8 GiB | the table was new in October |
| `mint_daily` | 6.69 M rows (10-01); 9.54 M (10-12) | 18.4 M rows, 3.3 GiB, flat layout | |
| `transfers` | 393 M rows (10-01); 510.9 M (10-25) | 663.7 M rows, 44.5 GiB, month layout | |
| `trader_pnl_daily` | 151 M rows (10-01); 232 M (10-19) | 473.5 M rows | partly because the TTL was dropped (INFERRED) |
| Server | 24 GiB limit, memory near the limit | 24 GiB, memory in use at the limit | same node |
| Daily reads | 68.7 TB (10-05), 38.3 TB best day (10-19), 10.46 TB (10-30) | 33.7 to 49.9 TB/day (11-17 to 11-22) | volume rose again |
| Query families per day | 1.54 M SELECTs/day (10-05) | 3.6 to 4.1 M SELECTs/day | |
| Parts created per day | about 300 to 495 k, 702 k in the 10-04 regression | about 1.08 M | |
| Decision status | Decision 14 PROPOSED; Decision 5 "SKIPPED" in `LED.md` | not applicable | `LED.md` row for Decision 5 lags DEC and S04 17 |
| Cohort numbers | 7.67 TB/day (10-07), 9.94 TiB/day (10-25) | not re-measured in Phase 1 | rule epochs changed 10-21 and 10-23; TRE-8136 changed the read paths 10-26 to 10-28 |
| `candles_1m` | estimate after relayout: 28-day window about 20 parts | 554 K rows/query and 2.4 TB/day (all calls) | October's after-number is an ESTIMATE |

### 7.3 Where two October files disagree

| Quantity | File A | File B | Likely reason |
|---|---|---|---|
| `counters_rebuild` TB/day | 26.44 TB, 10-04/05 (WM 4.2) | 22,460.7 GB, 09-30 (CAT #1); 22.84 TB, 10-06 (S01 2.1) | different days; WM and CAT also differ in what they count (WM includes the bound shadow in its 26.70) |
| `exec_fee` TB/day | 7.83 TB (WM 3B) | 3,536.5 GB on 09-30 (CAT #3); 7.75 TB on 10-06 (S02) | 09-29 18:00 bound cut it 27.6 to 3.5 TB/day (CAT trend table); the 10-03/04 bound-off episode raised it again (WM 3B) |
| `terminal_completeness` calls/day | 233,453 (WM 3C) | 228,949 (CAT #15); 271,837 (S04 2.1) | different days |
| `coverage_lookup` total | 9,000 GB (WM 3C) | 5.49 TB, 76,831 calls (S04 1), whole issue 9.4 TB | WM counts all arms; S04 sums its arms on a later day |
| Cohort bundle scan | 2.763 TB (S05 2.1, 10-07) | 4.81 TiB (S05b, 10-25) | one is TB, one is TiB, on different days, and the rule epoch bumps of 10-21 and 10-23 raised the rescans |
| ATH total | 11.1 TB/day (S07 status, 10-17 window) | 14 TB/day (S07 1, 10-15) and 14.3 TB/day trailing (S07 13.9) | windows differ |
| Issue 1 after-number | about 0.8 TB/day (CTX 5.2, close 10-18) | 1.19 TB/day (S01 11, 10-15 table); 1 to 1.5 TB/day residual (S01 11, 10-20) | after reopening |
| Transfers backfill benefit | "not worth building" (S06 2.7) | built and live (S06 13) | Anand asked to build it |
| Issue 5 `pulse.cohorts` row count | 4.81 M rows (S05 2.4) | 10.03 M rows, about 5.59 M distinct mints (S05b 6) | unmerged versions |
| Target `transfers` granularity | 4096 (SCH target) | 2048 (TRP plan) | later plan overrides |
| Target `mint_daily` granularity | 256 (SCH) | 1024 (built, S04 18) | rehearsal picked 1,024 |
| Active read-time model "TB" | `read_bytes` counted as cost (WM, CTX) | S06 2.7: physical cost far lower for cached reads (0.8 CPU-h/day, 22.9 GB OS reads for 4.16 TB `read_bytes`) | S06 note says TB/day figures overstate physical cost on cache-resident reads |

---

End of file.
