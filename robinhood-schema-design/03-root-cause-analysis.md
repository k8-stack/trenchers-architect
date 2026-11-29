# Phase 3: root cause analysis

What is wrong with how the Solana database is read and written, why, and which kind of change each problem needs. Investigation only. No schema is designed and nothing is implemented.

Labels: **MEASURED** (production; the 6 days 2026-11-17 to 11-22 unless a date is given), **VERIFIED** (source code I read myself at commit `7541a10fc9`, or a helper agent's claim I re-checked), **CODE** (traced by a helper agent, not re-read by me), **REHEARSAL** (the team's September test on the testing cluster), **INFERRED**.

Companion documents:

| File | Covers |
|---|---|
| `03a-optimization-opportunity-matrix.md` | The opportunities, ranked, with trade-offs |
| `03b-data-ownership-and-duplication.md` | Who owns each duplicated fact |
| `03c-wallet-tracker-deep-dive.md` | The wallet tracker in detail |
| `03d-market-data-physical-layout-analysis.md` | Layout alternatives for market data |
| `evidence/phase3/` | Raw measurements, EXPLAIN output, code traces |

---

## 1. The answer in short

**What is wrong.** The database does a large amount of work, and most of it is not answering a user. Of 41.3 TB read a day, 5.5 TB is for someone waiting on a screen.

**Why.** Four root causes explain almost all of it. They are separate and they multiply each other.

| # | Root cause | Kind of problem | Share of bytes that carry it |
|---:|---|---|---:|
| 1 | **State is rebuilt from history.** When something changes that the live path did not see, the answer is to read the whole wallet or token again from the start | Application architecture | 53% |
| 2 | **The minimum read is "one block from every part".** A lookup of one key reads at least one granule in each part of the table. Tables have 12 to 165 parts and granules of 1,024 to 8,192 rows | Physical data organization | 76% (together with cause 3) |
| 3 | **The trade table is sorted by block, and read by token.** 53 query families pay for that | Physical data organization | 36% |
| 4 | **The same work is done more than once.** A count before a read, a read before a write, the same page twice, the same check on a timer | Duplicate processing | 42% |

Two smaller causes sit beside them: a raw archive that is re-read in full when a parser changes (22% of bytes, in bursts), and wide JSON columns stored in rows that are read often (12%).

**Which direction fixes the most.** Not one change. In order of size:

1. Keep state that can be updated from a checkpoint, so a correction does not mean a rebuild from the first row. This is application design, with a schema that supports it.
2. Lay tables out so a key lookup touches few parts and small granules.
3. Sort trades for how they are read, and give the other access paths their own representation.
4. Remove checks and guards that re-read what the process already knows.

Only 4% of today's bytes are reads that are as large as the question they answer.

**One correction to the earlier phases.** Phase 1 said the token-sorted copy reads 1,100 times fewer rows. That was wrong. The measured figure is 41 to 158 times. Section 2 explains.

---

## 2. Validation of the Phase 1 and Phase 2 findings

Each important finding was re-checked against production or against the source.

| # | Finding | How it was checked | Result |
|---:|---|---|---|
| 1 | Token-sorted trades read 1,100 times fewer rows | Re-ran on 7 tokens with a query that must read rows, and ran one for real | **Wrong. Corrected to 41 to 158 times.** The first test used `count()`, which ClickHouse answers from the index. One real run: 7,257,111 rows against 172,092 |
| 2 | 82% of bytes are repeated work | Two direct measurements on 2026-11-22 | **A judgement, now bounded.** 28% of bytes are byte-identical statements repeated in one day. 96% of the bytes in single-key families are a second or later read of the same wallet or token that day |
| 3 | Wallet tracker reads 23.8 TB a day, 58% | Recounted by database user | Confirmed. Walker 18.26, writer 5.14, API 0.44 TB a day |
| 4 | 19.1 TB on 2026-11-22 for 5 wallets | Extracted the wallet and paging cursor from all 73,248 calls | Confirmed. And each page was read once: 34,326 distinct cursors in 34,340 calls for the largest wallet. It is one long walk, not a loop |
| 5 | The raw body is 85.6% of its table | `system.columns`, and the list of all readers | Confirmed. One reader only: the re-parse job, 57.4 TB in 7 days |
| 6 | One-row lookups read 40,000 to 320,000 rows | `EXPLAIN indexes = 1` on the real statements, on 20 families | Confirmed and explained: granules read equals parts read. The number is parts times granule size |
| 7 | Latest price, all-time high, creator and metadata are duplicated | Code trace of every writer, plus a measured comparison of 471 tokens | Confirmed, and the copies disagree: creator 3.4%, name 8.6%, all-time high 3.2%, last-trade time 6.2% |
| 8 | 15 tables are fed from `trades` by materialized views | `system.query_views_log` for one day | Confirmed: 17 views run on every insert into `trades`, writing to 15 tables. They take 10,171 of the 19,378 seconds a day spent inserting trades |

### 2.1 The corrected sort-key measurement

MEASURED. Same question on both tables for each token: a sum and a distinct count over 30 days.

| Token rank by 30-day trades | Rows the token has | Slot-sorted `trades` reads | Token-sorted copy reads | Ratio |
|---:|---:|---:|---:|---:|
| 1 | 10,418,423 | 696,213,176 | 10,577,174 | 66 |
| 10 | 709,718 | 137,796,300 | 872,979 | 158 |
| 100 | 203,824 | 39,001,598 | 372,924 | 105 |
| 1,000 | 45,026 | 8,594,165 | 208,945 | 41 |
| 10,000 | 8,409 | 7,257,111 | 173,871 | 42 |
| 100,000 | 943 | 17,615,308 | 168,106 | 105 |
| 300,000 | 165 | 6,671,301 | 164,316 | 41 |

The team's own rehearsal of a token-ordered trades table measured 14 to 250 times across 17 query shapes (REHEARSAL, `03d` section 3.2). The two agree.

The table also shows the second root cause. The token-sorted copy reads about 164,000 rows for a token with 165 trades. Sorting fixed one problem and left the floor.

### 2.2 The repeated-work figure, measured two ways

MEASURED on 2026-11-22 (49.1 TB that day).

| Measure | What it counts | Result |
|---|---|---:|
| Exact repeat | Bytes read by a statement whose exact text had already run that day | 13,867 GB, 28.2% |
| Same-key repeat | In families keyed by one wallet or token: bytes read by any call after the first for that key that day | 43,395 of 45,040 GB, 96.3% |

- The first is a floor. It misses repeats where a timestamp or a list changes.
- The second is a ceiling. It counts paging through a large wallet as a repeat, which it is not: 19.1 TB of it is the raw-archive walk.
- Without that walk, same-key repeats are 24,295 of 25,940 GB, 94%.

So the honest statement is: at least 28% and at most about 94% of the bytes are repeated work, and my reading of the code puts it near the top of that range.

Exact repeats by lane: wallet tracker 29%, background 23%, **interactive 47%**. Nearly half of the user-facing bytes are the identical statement run again the same day.

---

## 3. Root cause analysis of every major query family

63 families are classified. They read 40,811 of 41,333 GB a day, 98.7%. Numbers are MEASURED. The judgements in the other columns are mine, from the SQL, the EXPLAIN output and the code. The remaining 133 families are in `02a-query-family-inventory.md` and read 1.3% between them.

Classes: **S** schema. **P** physical data organization. **Q** query. **A** application architecture. **L** data lifecycle. **D** duplicate processing. **U** unnecessary workload.

| # | Family | Lane | GB/day | CPU s/day | What causes the read cost | Reads rows it does not need? | Reads columns it does not need? | Repeats earlier work? | Rebuilds state from history? | Is the result needed? | Could it be maintained incrementally? | Problem is in | Class |
|---:|---|---|---:|---:|---|---|---|---|---|---|---|---|---|
| 1 | `wt:raw_tx_wallet` | wallet_tracker | 9,192 | 12,140 | Re-parse of stored raw transactions; 59 parts x 1,024 rows of a 4.6 KB column per page | yes: 57 rows read per row returned | no: needs the body | yes: per parser change | re-reads inputs | yes, while parsers change | no | both | L, P |
| 2 | `ath_seed` | background | 7,666 | 16,265 | All-time high recomputed from a token's whole history at the end of every counter rebuild; on trades the token is not in the sort key | yes | no | yes | yes | the value is; the recompute is not | yes | both | P, A, D |
| 3 | `wt:card_heads` | wallet_tracker | 4,206 | 6,158 | Summary head read before every summary write; selects 2 JSON columns | yes: 3,820 rows for 0.2 returned | yes: JSON columns for a version check | yes | no | the guard is | the guard could be a key-only check | both | A, S |
| 4 | `wt:fold_wallet_tx_page` | wallet_tracker | 3,433 | 23,816 | Whole wallet re-read page by page on rebuild and re-parse; each page statement ran twice on average | floor of 30 parts x 2,048 | reads 44 of 52 columns | yes | yes | partly | yes, from a checkpoint | application | A, D, P |
| 5 | `wt:fold_legs_page` | wallet_tracker | 2,516 | 11,786 | Same as the page read above, for legs | floor of 23 parts x 2,048 | 25 of 35 columns | yes | yes | partly | yes, from a checkpoint | application | A, D, P |
| 6 | `terminal_pools` | interactive | 2,035 | 1,761 | 24-hour activity per pool: a scan of whole days of trades for one token and its pools | yes: bloom filter removes nothing (3,275 of 3,275 granules) | no | cached 300 s | no | yes | yes: per-pool running totals | ClickHouse layout | P |
| 7 | `wt:version_probe` | wallet_tracker | 1,291 | 916 | Counts every row of a wallet to learn if anything changed | yes: whole wallet for 1 row | no | yes | no | the answer is | yes: a stored version | application | A, Q |
| 8 | `top_traders_rollup` | interactive | 1,049 | 895 | Reads every (trader, day) row of one token to rank traders; plus a trades read for the newest part where the bloom removes nothing | partly: the trades part | no | 20 s cache | no | yes | partly: per-token top-N | both | P (trades part), inherent (rollup part) |
| 9 | `tape_page` | interactive | 753 | 925 | Older pages of a token's trade list on a slot-sorted table | yes: 4,716 of 10,757 granules after the bloom | no | no | no | yes | no | ClickHouse layout | P |
| 10 | `wt:fold_page_tx_rows` | wallet_tracker | 624 | 3,636 | Count before each read, as a memory guard | yes: 61,105 rows for 1 | no | yes | no | the guard is | yes: a stored count | application | D, P |
| 11 | `coverage_lookup` | background | 517 | 541 | min and max slot and count of a token's trades, over its whole life, on a slot-sorted table; plus a point read of coverage | yes: 27.7 M rows for 1 on the trades statement | no | yes | yes | the value is | yes | both | P, A |
| 12 | `wt:fold_page_leg_rows` | wallet_tracker | 484 | 2,905 | Count before each read, legs | yes | no | yes | no | the guard is | yes | application | D, P |
| 13 | `counters_split` | background | 439 | 314 | One day of raw trades for one token, to replace a distrusted rollup cell | yes | no | yes | yes | only while a cell is distrusted | n/a | both | P, D |
| 14 | `wt:fold_wallet_tx_capped` | wallet_tracker | 386 | 2,774 | Whole wallet read to rebuild in-memory state after restart, eviction or drop | floor | 44 columns | yes | yes | partly | yes: persist the state | application | A |
| 15 | `quote_price_pool` | background | 352 | 334 | Every 120 s: read almost all of pools (410 of 496 granules) to pick pools for up to 1,000 assets | yes | no | yes: 721 times a day, never the same text | no | yes | yes: keep the chosen pool | both | Q, S |
| 16 | `chart_1s` | interactive | 348 | 1,649 | Bars for one token and a window | no: 8 of 462 granules | no | partly | no | yes | no | none | inherent |
| 17 | `api_consistency_parity` | background | 301 | 250 | Daily check that user fills exist in trades: signature IN list on whole days; 5 distinct statements run 283 times | yes: 3,598 of 3,598 granules | no | yes: 98% identical repeats | no | the check is | n/a | both | P, D |
| 18 | `wt:fold_legs_capped` | wallet_tracker | 294 | 1,487 | Same as the capped read above, legs | floor | 25 columns | yes | yes | partly | yes | application | A |
| 19 | `wt:card_head_exists` | wallet_tracker | 291 | 3,024 | Does this wallet have a summary: asked before every write | floor: 2 parts x 8,192 | no | yes: one wallet 161,935 times in a day | no | the guard is | yes: remember the answer | application | A, D |
| 20 | `wt:fold_page_bounds` | wallet_tracker | 285 | 647 | Scans a large wallet's heights to plan pages | yes | no | yes | yes | only for paged folds | yes: resume point | application | A |
| 21 | `token_card_lookup` | background | 265 | 2,369 | Read the stored card before writing it, up to 128 tokens per batch | yes: 480 of 6,327 granules for a batch | reads 30 columns | yes: before every write | no | the guard is | partly | both | A, P |
| 22 | `chart_trades_exist` | interactive | 255 | 357 | Is there any trade for this token in this window, asked after an empty candle read | yes: whole days (1,802 of 1,802 granules) for no rows | no | yes | no | the answer is | yes: a per-token 'has trades since' fact | both | P, Q |
| 23 | `wt:fold_wallet_tx` | wallet_tracker | 242 | 1,875 | Whole wallet read to compute PnL for a request the summary cannot answer | floor | 44 columns | partly | yes | yes | yes | application | A |
| 25 | `wt:card_positions` | wallet_tracker | 238 | 307 | Positions of a wallet; the 3.4 KB report column at 8,192 rows per granule | yes: 37,626 rows for 2.6 | yes: the report for every row in the granule | no | no | yes | no | ClickHouse layout | S, P |
| 26 | `candle_backfill` | background | 236 | 351 | Counts and re-folds whole days of trades for candle maintenance | no: it is a day scan | no | yes: 60 texts run 6,147 times | yes | partly | n/a | application | D |
| 27 | `terminal_marks` | interactive | 235 | 1,532 | Trade markers: reads the token-first copy plus four small event tables | no: 112 of 31,898 granules | no | no | no | yes | no | none | inherent, several tables |
| 28 | `ath_candle_floor` | background | 222 | 2,296 | Batch read of candles to check all-time-high values | no: key read | no | yes | yes | partly | yes | application | D, A |
| 29 | `candle_trust` | background | 214 | 433 | Per-day counts over candles and trades to decide whether candles can be trusted | yes: whole tables grouped by day | no | yes: every 60 s | yes | the verdict is | yes: a per-day ledger | application | D, Q |
| 30 | `candle_repair` | background | 209 | 614 | Re-reads a day of trades per batch of tokens to repair candles | yes | no | yes | yes | only on damage | n/a | application | D, P |
| 31 | `wt:fold_legs` | wallet_tracker | 175 | 909 | Same as fold_wallet_tx, legs | floor | 25 columns | partly | yes | yes | yes | application | A |
| 32 | `rollup_repair` | background | 156 | 128 | Rebuilds one (token, day) cell from raw trades | yes | no | yes | yes | only on damage | n/a | both | P, D |
| 33 | `api_identity_lookup` | interactive | 156 | 213 | Names for a list of tokens from creates; the IN list touches nearly every granule (801 of 835) | yes | no | yes: the indexer reads the same columns | no | yes | no | both | P, D |
| 34 | `dev_tokens` | interactive | 154 | 186 | Tokens created by a wallet: creates is sorted by token, so the creator filter scans it (831 of 832 granules) | yes | no | no | no | yes | no | ClickHouse layout | P |
| 35 | `consistency_jobs` | background | 136 | 244 | Detectors that re-count trades by window | yes | no | yes | yes | the checks are | n/a | application | D |
| 36 | `api_kol_day_chunk` | background | 116 | 164 | Trades of a list of traders for one day; the bloom removes nothing (3,352 of 3,352 granules) | yes | no | no | yes | yes | yes: per-trader state | ClickHouse layout | P |
| 37 | `identity_lookup` | interactive | 111 | 367 | Names for tokens from creates and the identity cache | yes: floor | no | yes | no | yes | no | both | P, D |
| 38 | `wt_token_identity` | interactive | 94 | 261 | Metadata for up to 200 tokens; 923,365 rows read | yes | no | no | no | yes | no | ClickHouse layout | P |
| 39 | `card_base_bulk` | background | 93 | 115 | At each restart: 16 passes, each scanning all of mint_daily, to load counters | yes: 16 full scans for one result | no | yes: 16 times | yes | yes | yes: one pass, or a stored state | both | Q, A |
| 40 | `fold_confirm` | background | 86 | 203 | Every 270 s: aggregates all of mint_daily by day to compare with part row counts | yes | no | yes | yes | the verdict is | yes | application | D, Q |
| 41 | `mint_daily_counters` | background | 67 | 591 | Lifetime counters of one token from the daily rollup | floor: 12 parts x 1,024 | no | partly | no | yes | already a rollup | ClickHouse layout | P |
| 42 | `terminal_holder_flows` | interactive | 64 | 156 | Transfer flows for a list of wallets on one token | no: 2,409 of 324,366 granules | no | no | no | yes | no | none | inherent |
| 43 | `pro_trader` | background | 61 | 108 | Classifies traders across all tokens from a table sorted by token | yes: full scan | no | every 6 h | yes | yes | yes | ClickHouse layout | P |
| 44 | `wt:card_position_vers` | wallet_tracker | 59 | 207 | Versions of a wallet's positions, read by several steps | floor | no | yes | no | the guard is | yes | application | A, D |
| 45 | `token_completeness` | background | 57 | 142 | One completeness row per token | floor: 5 parts x 8,192 | no | no | no | yes | no | ClickHouse layout | P |
| 46 | `search_mint_in` | interactive | 57 | 100 | Cold token card and cold search: 11 to 13 statements over up to 11 tables, some on trades by token | yes on the trades statements | no | partly | partly | yes | yes: one stored card | both | P, S |
| 47 | `ai_pulse_window` | ai | 53 | 109 | AI tool: counts over trades for a window | yes | no | no | yes | yes | partly | ClickHouse layout | P |
| 48 | `counters_reconcile` | background | 49 | 334 | Daily exact reconcile of the daily rollup against raw trades | no: by design a full pass | no | yes | yes | the check is | n/a | application | D |
| 49 | `ai_token_summary` | ai | 46 | 51 | AI tool: one token's trades since a date | yes | no | no | yes | yes | partly | ClickHouse layout | P |
| 50 | `insider_graph` | background | 43 | 255 | Wallet-to-funder links for a batch of wallets | floor | no | partly | no | yes | no | ClickHouse layout | P |
| 51 | `wt:quoted_trades` | wallet_tracker | 42 | 380 | Wallet tracker price lookups in trades by slot and signature lists | partly | no | no | no | yes | no | both | P |
| 52 | `terminal_completeness` | interactive | 41 | 107 | The coverage row of a token, per page open | floor: 7 parts x 8,192 | no | yes: the indexer wrote the row itself | no | yes | could be served from memory | both | P, A |
| 53 | `stonkfun_backfill` | background | 40 | 40 | One-off backfill: tokens in lists of 1,000 from creates | yes | no | once | no | once | n/a | application | U after completion |
| 54 | `cohort_backfill` | background | 40 | 458 | Stored launch cohort per token | floor: 13 parts x 256 | no | partly | no | yes | no | ClickHouse layout | P |
| 55 | `graduations_lookup` | background | 33 | 75 | One graduation row per token | floor: 5 parts x 8,192 | no | partly | no | yes | no | ClickHouse layout | P |
| 56 | `dex_checked_lookup` | background | 33 | 56 | Dex-paid answers for 128 tokens; 429,003 rows read | yes | no | every 60 s | no | yes | yes | ClickHouse layout | P |
| 57 | `wt:span_audit_rows` | wallet_tracker | 32 | 92 | Daily audit count over a wallet | yes | no | daily | no | the check is | n/a | application | D |
| 58 | `holder_meta` | background | 32 | 116 | One holder-book row per token | floor | no | no | no | yes | no | ClickHouse layout | P |
| 59 | `card_base` | background | 31 | 480 | Lifetime counters of one token: same SQL as mint_daily_counters under another name | floor | no | yes: duplicate of another family | no | yes | already a rollup | both | P, D |
| 60 | `persist_probe` | writer | 28 | 47 | Reads before writes in the writer: dedup and existence checks | partly | no | yes | no | the guard is | partly | application | A |
| 61 | `slot_ledger` | background | 25 | 75 | Counts trades per block window for the ingest ledger | no: uses the slot key | no | every 300 s | no | yes | n/a | none | inherent: the one reader the slot key serves |
| 62 | `chart_1m` | interactive | 25 | 446 | Bars for one token and a window, 1 minute | no: 68 of 78,471 granules | no | partly | no | yes | no | none | inherent |
| 122 | `mint_daily_counters` | interactive | 0 | 2 | Lifetime counters of one token from the daily rollup | floor: 12 parts x 1,024 | no | partly | no | yes | already a rollup | ClickHouse layout | P |
| 195 | `candle_backfill` | writer | 0 | 0 | Counts and re-folds whole days of trades for candle maintenance | no: it is a day scan | no | yes: 60 texts run 6,147 times | yes | partly | n/a | application | D |

### 3.1 Totals by class

A family can carry more than one class, so the shares add up to more than 100%.

| Class | GB/day carrying it | Share | What it means here |
|---|---:|---:|---|
| P: physical data organization | 31,396 | 76% | The sort order does not match the filter, or the read pays the parts floor |
| A: application architecture | 22,010 | 53% | State rebuilt from history; guards done by reading |
| D: duplicate processing | 17,449 | 42% | The same check or read done again |
| L: data lifecycle | 9,192 | 22% | The raw archive re-read on each parser change |
| S: schema | 4,854 | 12% | Wide columns in hot rows; one fact in several tables |
| Q: query | 2,291 | 6% | The statement itself asks for more than it needs |
| Inherent | 1,745 | 4% | The read is as large as the question |
| U: unnecessary | 40 | 0.1% | A one-off job that keeps running |

### 3.2 Is the problem in ClickHouse or in the application?

| Where | Families | GB/day | Share |
|---|---:|---:|---:|
| Both | 18 | 24,928 | 60.3% |
| The application | 23 | 11,333 | 27.4% |
| The ClickHouse layout | 17 | 3,854 | 9.3% |
| Neither (inherent) | 5 | 697 | 1.7% |

"Both" means the application asks too often **and** each ask costs too much because of the layout. That is the largest group: the two kinds of problem multiply.

### 3.3 What causes the CPU

MEASURED: 111,481 CPU seconds a day in SELECTs. Inserts into `trades`, with their views, take about 17,000 CPU seconds a day. Merges take about 16,400 seconds of wall time a day.

| Family | CPU s/day | CPU ms per call | Why |
|---|---:|---:|---|
| `wt:fold_wallet_tx_page` | 23,816 | 173 | `FINAL` over 30 parts, 44 columns, then rows shipped to the client |
| `ath_seed` | 16,265 | 99 | Price expression evaluated over millions of trade rows |
| `wt:raw_tx_wallet` | 12,140 | 361 | Decompressing ZSTD(6) JSON for 57,000 rows per page |
| `wt:fold_legs_page` | 11,786 | 85 | `FINAL` over 23 parts |
| `wt:card_heads` | 6,158 | 10 | 634,324 calls |
| `wt:fold_page_tx_rows` | 3,636 | 21 | 173,928 calls |
| `wt:card_head_exists` | 3,024 | 3 | 1,131,540 calls |

The wallet tracker is 66% of SELECT CPU. Three things drive CPU: `FINAL` over many parts, decompressing wide columns, and sheer call count for cheap statements.

---

## 4. The root causes, one by one

### Root cause 1: state is rebuilt from history

**What happens.** A value that depends on history (a wallet's cost basis, a token's lifetime counters, its all-time high) is kept as a running state. The live path updates it. Anything the live path did not see makes the state suspect, and the response is a full recompute from the first row.

**Evidence.**

| Where | What triggers the rebuild | Basis |
|---|---|---|
| Wallet tracker | A late transaction, a gap fill, a history load, a parser change, a restart, memory pressure. The per-trade path skips every row that is not from the live stream | VERIFIED (`events/task.rs:564-566`) |
| Wallet tracker | Every refusal of the per-trade step ends in a rebuild from the first transaction. No path resumes from an earlier checkpoint | CODE |
| Token all-time high | Seeded from a token's whole history at the end of every counter rebuild | VERIFIED (`trade_backfill.rs:5055`) |
| Token counters | A distrusted cell is replaced by a raw read of that token's day | CODE |
| Token card | An unloaded token is rebuilt from up to 11 tables | VERIFIED (`search_ch.rs:3702`) |
| Indexer restart | 16 passes over the whole daily rollup to reload counters | CODE; 39 calls a day at 18 million rows |

**Why it is built this way.** Correctness. Cost basis depends on order, so an inserted past trade changes later results. The code chooses "detect and rebuild" over "patch", because a wrong patch is silent.

**Size.** Families tagged A read 22,010 GB a day. Production was deployed 10 times between 11-19 and 11-23, and each deploy drops in-memory state.

**Kind of fix.** Incrementally maintained state with checkpoints, so a correction replays from the last good point. Detail and limits: `03c` section 4.

### Root cause 2: the parts floor

**What happens.** ClickHouse keeps a table as a set of parts, each sorted by the key. To look up one key it must read at least one granule from every part whose key range includes it. For a key that has been active through the table's life, that is every part.

**Evidence (MEASURED, `EXPLAIN indexes = 1`).**

| Statement | Parts read | Granules read | Rows read | Rows returned |
|---|---:|---:|---:|---:|
| Wallet transaction count | 32 of 32 | 33 | 61,105 | 1 |
| Token completeness row | 5 | 5 | 36,644 | 0.3 |
| Coverage row | 7 | 7 | 41,072 | 0.6 |
| Token counters from the daily rollup | 14 | 16 | 10,502 | 1 |
| Stored launch cohort | 13 | 15 | 4,725 | 1.4 |
| Token-sorted trades, a token with 165 trades, 30 days | 168 | 168 | 164,316 | 165 |
| 1-second candles, same token | about 145 | about 145 | 1,050,425 | few |

Granules read equals parts read. The index is working. The cost is structure.

**Why the part counts are what they are.**

- Day partitions: 30 days times about 5 parts is 165 parts.
- The wallet tracker's main tables carry a setting that caps a part at 16 GiB, so a 193 GiB table has about 30 parts and the count grows with the table (MEASURED, table DDL).
- Parts moved to the Blob tier are never merged again.
- Granule size is the default 8,192 on most tables.

**Kind of fix.** Physical organization: fewer parts per key, smaller granules where lookups are by key, and a per-part filter so parts without the key are skipped. Each has a merge cost. Detail: `03d` sections 4 and 5.

### Root cause 3: trades sorted by block, read by token

**What happens.** `pulse.trades` is ordered `(slot, signature, event_index)`. 92% of its read bytes filter by token.

**Evidence (MEASURED).**

- 53 families read `trades`, 14.9 TB a day.
- For busy tokens the bloom filter on token removes nothing: `terminal_pools` 3,275 of 3,275 granules, `chart_trades_exist` 1,802 of 1,802, `api_consistency_parity` 3,598 of 3,598.
- For reads by trader the trader filter removes nothing: `api_kol_day_chunk` 3,352 of 3,352.
- 41 to 158 times more rows than the token-sorted copy.

**Why it is still this way.** A token-ordered table was designed, migrated and rehearsed in September. It is switched off in production (`CH_TRADES_MINT_ORDERED=0`, VERIFIED on the running pod). The rehearsal showed block-range readers getting 33 to 53 times worse, and a helper table for them is also switched off (`CH_TRADES_RECENT=0`).

**What grew around it.** 15 tables fed by views. Their migration notes name the cost of reading trades by token as the reason for at least four of them (VERIFIED for `mint_price_summary`).

**Kind of fix.** Physical organization, with more than one representation. Detail: `03d`.

### Root cause 4: the same work done more than once

**Evidence (MEASURED unless marked).**

| Pattern | Calls/day | GB/day | Basis |
|---|---:|---:|---|
| Summary head read before every summary write | 1,765,864 | 4,497 | VERIFIED (`store/card_ch.rs:1112-1132`) |
| Count before each wallet read | 347,843 | 1,108 | VERIFIED (`events/task.rs:1395-1420`) |
| Each wallet page statement run twice | 137,903 | about half of 5,949 | MEASURED; code path not found |
| Whole-wallet scan to ask "did anything change" | 20,822 | 1,291 | VERIFIED (`api/pnl.rs:1168`) |
| Stored token card read before every card write | 89,517 | 265 | CODE |
| "Any trade in this window?" after every empty candle read | 32,362 | 255 | VERIFIED (`terminal/candles.rs:1965`) |
| Two families, same SQL, same table (`mint_daily_counters`, `card_base`) | 151,093 | 98 | CODE |
| The indexer and the API reading the same name columns | 47,884 | 266 | CODE |
| Daily parity check: 5 statements run 283 times | 283 | 1,120 on 11-22 | MEASURED |
| Per-day verification jobs on timers | | 1,826 | CODE |

**Why.** Three reasons recur in the code:

1. **No conditional write.** ClickHouse has no compare-and-set, so a guard has to read first (VERIFIED, `store/card_ch.rs:24`).
2. **Memory guards.** Whole-wallet reads once killed 2 GiB pods, so the code counts before it reads.
3. **No shared "has this changed" signal.** Each consumer probes for itself.

**Kind of fix.** Application: version checks on key columns only, a stored per-key version or count, and trusting what the same process just wrote. Correctness limits: `03c` section 7.

### Root cause 5: the raw archive and its lifecycle

- One table, 597 GiB, 85.6% of it one JSON column.
- One reader, the re-parse job. 9.2 TB a day on average, 19.1 TB on a burst day.
- 13 parser versions in 30 days (CODE, git history). Each one makes every stored wallet stale.
- Each page of 1,000 rows reads 57,000 rows of body, because of root cause 2.
- No retention rule. Stored once per tracked wallet that a transaction touches.

**Kind of fix.** Data lifecycle and storage: the archive's layout, retention and store can differ from the ledger's. Detail: `03c` section 5.

### Root cause 6: wide columns in rows that are read often

| Table | Column | Size per row | Effect (MEASURED) |
|---|---|---:|---|
| `wallet_card` | two JSON columns | about 2.3 KB | 6.6 MB read to return 0.2 rows, 634,324 times a day |
| `pos_state` | `report` | about 3.4 KB | about 130 MB read to return 2.6 rows |
| `raw_tx` | `body` | about 4.6 KB | 273 MB per page |
| Every large table | signatures and addresses as text | 88 and 44 characters | about 605 GiB, 34% of the disk (Phase 1) |

**Kind of fix.** Schema: keep the small, often-checked fields apart from the large ones, and store hashes and addresses as bytes.

---

## 5. How the causes multiply

Three worked cases, all MEASURED.

**A wallet's transaction count.** The question needs one number that the summary already stores.
- Cause 4: it is asked 173,928 times a day.
- Cause 2: each ask reads 61,105 rows.
- Result: 624 GB a day.

**A token's all-time high.** The question needs one number per token.
- Cause 1: it is recomputed from history after every counter rebuild.
- Cause 3: on `trades` the token is not in the sort key. One statement selects 242 parts and 4,015 granules.
- Result: 7,666 GB a day, the second-largest family.

**One page of the raw archive.** The question needs 1,000 rows.
- Cause 5: every stored transaction is re-read after a parser change.
- Cause 2: 59 parts, so 57,000 rows are read.
- Cause 6: each row carries 4.6 KB.
- Result: 273 MB per page, 9,192 GB a day.

Fixing one cause in each case helps. Fixing two changes the order of magnitude.

---

## 6. Closing the Phase 2 evidence gaps

| Gap from Phase 2 | What was done | Result |
|---|---|---|
| Feature flags on running pods | Read the environment of the five running deployments (values of secret-backed variables were not read) | 271 variables recorded in `evidence/phase3/prod_env_flags.tsv`. All the flags that matter matched the manifests. Key values: `CH_TRADES_MINT_ORDERED=0`, `CH_TRADES_RECENT=0`, `TRADER_ROLLUP_READ=on`, `TERMINAL_CANDLE_1M_READ=1`, `CH_POINT_LOOKUP_MAP=1`, `WT_TRACKER_STRICT=off`, `HOLDER_HYDRATE=0`, `CH_BOUND_RAW_READS=1` |
| Pulse boards, Discover, trending, rankings | Traced every route to the bottom | **Confirmed: no ClickHouse on the request path.** They read the in-memory registry. A busy filtered read returns an error, never a ClickHouse fallback. No ranking is persisted. I re-read the `/pulse/new` handler myself |
| The boards' hidden cost | Mapped each board field to the background job that keeps it right | The boards depend on the background families: window backfill, counters base, all-time-high seed, cohorts, Dex-paid, pro traders. So their cost is in the 11.6 TB background lane, not zero |
| Lab database and backtesting | Searched every namespace; read staging and production ClickHouse; traced the code | **There is no lab ClickHouse in production.** It was removed on 2026-11-21. No lab tables exist in either ClickHouse. No user-facing backtesting feature exists: the AI tool for it returns "not yet trained". An internal replay tool exists in code and is not deployed. It would read stored signal frames ordered by sequence, not production trades |
| Bot path | Traced | No ClickHouse read. Inputs are Redis, an HTTP pull from the wallet tracker, and Postgres |
| Wallet tracker changes of 11-18 and 11-23 | Mapped commits to production deploys | Done: `03c` section 9. The 11-18 change cut the full head read 20 times. Everything dated 11-23 shipped after the measured window |
| Per-statement EXPLAIN | Ran `EXPLAIN indexes = 1` on the heaviest real statement of 31 families | Done: `evidence/phase3/explain_pulse_statements.tsv` and `explain_wt_statements.tsv` |
| Deployed code against measured queries | Read the deploy history | Production deployed 10 times between 11-19 and 11-23. The traced commit went live on 11-23 at 10:12 UTC, after the measured window. Query names are stable across those builds; the wallet tracker's call counts are not |

**Still not verified**

| Item | Why |
|---|---|
| Flags that could be set through the shared secret | The secret's values were not read. The agent checked that no flag name appears among the secret's keys in the repo |
| `GAP_HEAL_ENABLED`, `CATCHUP_ENABLED`, `TRADE_BACKFILL_ENABLED` | Deliberately not pinned in the manifest and not present in the pod environment I read, so they run on code defaults |
| What a pre-warmed chart room reads when it activates | Not traced |
| Which code path runs each wallet page statement twice | Not found |
| The effect of the 11-23 wallet tracker changes | Not yet measurable |
| Disagreement rates between duplicated facts for the whole database | Only a 471-token sample |
| The deployed frontend's polling | Not checked |

---

## 7. What is wrong, why, and what direction fixes it

**What is wrong.** The system reads 41.3 TB a day to serve 5.5 TB of user requests, on a single server with 4 CPUs whose memory is at its limit.

**Why.**

1. It rebuilds from history what it could update from a checkpoint.
2. Its tables make every key lookup read one block from each of 12 to 165 parts.
3. Its largest table is sorted for how data arrives, not how it is read. That was diagnosed and a fix rehearsed in September. It was not rolled out.
4. It checks before it acts by reading again, because the store has no conditional write and no cheap "has this changed" signal.
5. It keeps a 523 GiB raw archive in the same kind of table as the ledger and re-reads it whenever a parser changes.
6. It stores each fact in 5 to 12 places with different rules, and then spends reads reconciling them.

**What direction offers the most.** For a new chain, where nothing is built yet, the order is:

1. **Decide the owner and the update rule of each piece of state first.** State that can take a correction without a restart from zero removes the largest class of reads. This is the lesson the Solana schema could not retrofit.
2. **Choose part counts and granule sizes from the lookup pattern.** This is free at creation and expensive later.
3. **Sort facts by the key they are read by, and give each real access path its own representation.** Token, trader and block range are three paths. A copy is cheap at insert time (6 ms per insert, MEASURED). Aggregating views are what cost.
4. **Keep small, often-checked fields apart from large ones**, and store hashes and addresses as bytes.
5. **Separate the archive of inputs from the data that is queried.**

What the evidence does **not** support: that fewer tables is the goal. Rollups for bars and per-trader sums are real. The tables that should go are the ones that exist only because the base table was hard to read, and that is a count of 3 to 4.

The ranked list with numbers and trade-offs is in `03a-optimization-opportunity-matrix.md`.

**Next.** Phase 4, the design of the new-chain schema. Waiting for approval.
