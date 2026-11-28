# REVIEW 1: Base (8453) ClickHouse schema and query design

| Field | Value |
|---|---|
| Purpose | Independent adversarial review of the Base schema design (keys, partitions, parts, dedup, views, unknown-vs-zero, block-time switch, migrations 0005-0011, query coverage) against the Robinhood playbook and the code on `origin/feat/base-v3` |
| Summary | Verdict PASS WITH FIXES. The core physical choices (token-first keys, month partitions, 512-row granules, windows of 10 blocks, insert tokens with window end, dedup windows on every table and view target) hold up. 24 findings: 0 critical, 7 high, 11 medium, 6 low. The worst are: the new columns and statements are shared code that Robinhood's live database does not have (BR-01); search truncates to 200 arbitrary tokens before ranking (BR-02); the M1 marks statement breaks on NULL USD rates (BR-03); unpriced trades still become zero in views, trader totals, windows and the board (BR-04, BR-05); three things are defined in blocks across the 2 s to 0.2 s switch (BR-06) |
| Status | COMPLETE |
| Owner session | Independent reviewer session (not the design author) |
| Last updated | 2026-11-25 |
| Sources | design/{REQUIREMENTS,DATA_MODEL,PHYSICAL_SCHEMA_DESIGN,QUERY_DESIGN,MIGRATION_MATRIX}.md; benchmarks/BASE_CHAIN_WORKLOAD.md; DECISIONS.md; Robinhood CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md (sections 1, 9), review/REVIEW-3-final.md, review/FIX9-slow-queries.md; `origin/feat/base-v3` (read with `git show`): migrations/clickhouse-base/0001-0004, read_v3.rs, foldv3/{rows,commit,fold,chain,window,run,correct,ch}.rs. Nothing was run on a server. Base data does not exist, so every size below is an ESTIMATE unless marked |
| Open questions | Section 4 |
| Next actions | Design owner fixes BR-01 to BR-07 before Phase 5 applies 0005-0009; apply 0001-0009 once on a scratch ClickHouse 25.3 and run SHOW CREATE on all six views; re-run this review on the statement texts after the changes |

Labels: MEASURED (a Base or Robinhood measurement in a source doc), ESTIMATE (reasoned), CODE (read in the branch).

## 1. Verdict

**PASS WITH FIXES.** No sort key, partition or engine needs to change. The fixes are in the migrations' interplay with shared code, in four statements, in unknown-vs-zero, and in everything the design defines in blocks.

## 2. What was checked and held

| Check | Result | Evidence |
|---|---|---|
| Every read filter matches a sort-key prefix | Holds for all 28 reads except as noted in BR-02, BR-03, BR-12 | QUERY_DESIGN 3; read_v3.rs |
| Nullable in a sort key | None. Only `trades.usd_per_quote_raw` is Nullable, not a key column | 0001, 0004 |
| FINAL on large tables | Only `token_board` (7 day TTL, bounded), `cohort_members` by token prefix, `quote_assets` (11 rows), boot `tokens`/`pools` (planned away by R-23) | read_v3.rs:617, 844, 729 |
| Insert tokens carry window end (R3-1 lesson) | Holds. `window.rs:37` token is `table:start-end:epoch`; `run.rs` has `half_written_window` and `balances_in_doubt` | window.rs, run.rs:513-545 |
| Dedup window on view targets | Holds. All 24 tables set `non_replicated_deduplication_window = 10000`, and `ch.rs:360` sends `deduplicate_blocks_in_dependent_materialized_views = 1` with the token | 0001, ch.rs:359-360 |
| Views double count on retry | Not on retry. See BR-14 for the one path that can (correction refill) | ch.rs, correct.rs |
| Partition count at Base volume | Fine. `trades` 53 M rows a month (ESTIMATE), `raw_*` 158 partitions a year at 0.2 s | PHYSICAL 3 |
| Projections | None exist, so "column add on a table with projections" does not arise | 0001 |
| MODIFY QUERY targets | All six views are `TO` views, so MODIFY QUERY on a changed column set is legal when the target gains the column first. 0006, 0007, 0008 add columns before MODIFY QUERY | 0001:631-725 |
| Arithmetic of the headline volumes | 1.77 M x 365 = 645 M; 645 M x 73 B = 47 GB; 43,200 windows a day; blocks 432 k a day. All correct | PHYSICAL 5 |

## 3. Findings

### High

#### BR-01 (high): 0005 to 0009 and their statements are shared code, but Robinhood's live database has none of the new columns

Where: PHYSICAL 8 ("the fold reads column types from system.columns ... a new column with a DEFAULT is safe"), 0007 text ("`STATE_SELECT` and the `COLUMNS` list in `foldv3/state.rs` must add the five names"), 0008 text ("`foldv3/correct.rs` and `candles_sql` change in the same task"). CODE: `correct.rs:233-263` (`CANDLE_AGGREGATES`, `CANDLE_COLUMNS`) and the pin tests at `correct.rs:1117-1152`; `read_v3.rs` `STATE_SELECT`, `candles_sql`.

What is wrong: the fold and `read_v3.rs` serve both chains (`ST_EVM_CHAIN`, `chain.rs`). The design only checks the direction "new column, old writer". The other direction is not checked: `STATE_SELECT` with `launch_known` and `trades_hourly`, `candles_sql` with `sum(usd_trades)`, and `CANDLE_AGGREGATES` with `countIf(...) AS usd_trades` all run against `robinhood.*`, which lacks the columns (migrations/clickhouse-robinhood stop at 0011). `correct.rs:1129` asserts `CANDLE_AGGREGATES` occurs exactly twice in Robinhood `0001`; adding the Base-only aggregate breaks that test, or breaks Robinhood refills. Robinhood is live on ft-1.

Fix: choose one before any code change. (a) Add matching Robinhood migrations 0012+ for the same columns (cheap, additive) and keep one code path. (b) Make the column lists and aggregate text per chain in `FoldChain`, and pin each against its own migration. State the choice in D4-2.

#### BR-02 (high): the S-S1 search rewrite truncates to 200 arbitrary tokens before it ranks

Where: QUERY_DESIGN 4.4, S1: `WHERE startsWith(...) ORDER BY symbol_lc = {p} DESC, token, ver DESC LIMIT 1 BY token LIMIT 200`, then S3 ranks "by activity".

What is wrong: after the exact-symbol key the order is by `token` (an address), so the 200 candidates are the lowest 200 addresses among all matches, not the best. At 1 to 3 M tokens a two letter prefix matches tens of thousands (ESTIMATE: R-24 says "a one-letter prefix returns 10 percent of tokens"). The real token is in the 200 with probability 200 / matches. S3 then ranks a random sample. The note under 4.4 only covers "exact symbol with more than 200 copies", which is the smaller case. Second defect: the flag `symbol_lc = p` sorts before `token, ver DESC`, so for a token whose symbol changed between versions, `LIMIT 1 BY token` keeps the OLDER version that matched the flag.

Evidence: statement text, QUERY_DESIGN 4.4 lines for S1; R-24 asks to rank by activity.

Fix: rank before cutting. Add activity to the candidate read (join `token_state` volume or `last_trade_time` inside S1 for matches, which is a bounded cost if the prefix is at least 3 characters and a pre-limit of a few thousand by `symbol_lc` length), or keep a small `search_rank` column (24 h volume bucket) on `token_meta` written by the fold. Dedup by version first (`ORDER BY token, ver DESC LIMIT 1 BY token` in a subquery), then filter and rank in the outer query. Benchmark BM-6 must measure result quality (is the known top token in the 20 returned), not only time.

#### BR-03 (high): M1 marks statement breaks on NULL USD rates, and the design says "statement text unchanged"

Where: read_v3.rs:2851-2876 (`marks_sql`, lines 2865-2868): `toFloat64(quote_amount_raw) * usd_per_quote_raw` and `toString(usd_per_quote_raw)` inside `concat(...)`; QUERY_DESIGN 4.5 ("Statement text unchanged"); 0004 makes the column Nullable.

What is wrong: on Base an unpriced trade has NULL. `toString(NULL)` is NULL and `concat` with a NULL argument is NULL, so the example text of that trade is NULL. `top` is then an array with a null element, and `mark_group_of` (read_v3.rs:2905-2912) does `e.as_str()?` on each element, so the whole bucket group is dropped or the read errors. The sort key of the tuple has a NULL first element too, so unpriced trades may sort to the front of the top-N. The tests at read_v3.rs 7470-7480 only check text shape, not NULL data. Robinhood never saw this because its column is Float64.

Evidence: CODE above; rows.rs:438-442 shows the NULL write.

Fix: `ifNull(usd_per_quote_raw, 0)` inside the tuple and `if(isNull(usd_per_quote_raw), '', toString(...))` in the text, and make `mark_example_of` accept an empty rate as "unknown". Add a harness test with one unpriced trade in a bucket. Same review for `tape_sql` and `early_buyers_sql` (those return JSON null, and `j_f64` maps it to 0.0 then `positive()` refuses it, which is correct).

#### BR-04 (high): unknown USD is still zero in four places the design marks OK or does not list

Where: DATA_MODEL 5 rows 2, 3, 20; PHYSICAL 0008; 0004 (views use `ifNull(..., 0)`); read_v3.rs `windows_sql` (681-715), `TRADER_STATS_SELECT` (795-800), board `vol_usd_hourly`.

What is wrong: R-15 says unknown is never zero. After 0004 and 0008:

| Where | Still zero for unpriced trades | Flag added by design |
|---|---|---|
| `candles_*.volume_usd`, `buy_volume_usd` of a partly priced bar | Understated, no coverage ratio read | `usd_trades` counts priced trades, but only `candles_sql` is said to read it |
| `windows_sql` (Q07) `volume_usd_*`, `buy_volume_usd_*`, `trades_24h` | Sums zero, never null | none |
| `token_trader_stats.spent_usd`, `received_usd` (HO2, TT1) | Unpriced buys and sells add 0 | none. 0008 does not touch this table |
| `token_state.volume_usd`, `vol_usd_hourly` (board, Q03) | Add 0 | `unpriced_trades` is lifetime only, so a 24 h figure cannot be marked partial |
| `all-unpriced bar high_usd` | 0 (`max(price*0)`); `low_usd` = `inf` | covered by `usd_trades = 0` only if the API checks it |

Fix: add `usd_trades` (or `unpriced`) to `token_trader_stats` and to the hourly state arrays (a parallel `unpriced_hourly Array(UInt16)`), read `sum(usd_trades)` in `windows_sql`, and require every USD figure the API serves to carry "partial" when the count is below the trade count. Extend DATA_MODEL 5 with these rows; today it lists 22 fields and these four are not among the GAPs.

#### BR-05 (high): trader totals ignore `fee_known`; most Base launchpad tokens have unaccounted fees

Where: 0001:719-721 (`received_quote_raw = quote - fee_raw - tax_raw`), DATA_MODEL 5 row 7 and R-14 ("`fee_known = 0` until the hook family is accounted: Clanker v5, o1, Doppler, Zora"), read_v3.rs `top_traders_sql` (821-836).

What is wrong: `fee_raw`/`tax_raw` are 0 when `fee_known = 0`. The view then computes net received equal to gross, so realized profit (TT1, "top traders by realized profit") is overstated for exactly the launchpad tokens that dominate Base. There is no per-trader count of unknown-fee trades. Second risk: `toUInt256(quote_amount_raw - fee_raw - tax_raw)` is unsigned 256-bit subtraction. ClickHouse wraps silently, so any trade where `fee_raw + tax_raw > quote_amount_raw` (for example a tax stored in token units) adds about 2^256 to the trader's sum and puts that trader first. No guard exists. I did not verify the unit of `tax_raw` per hook family (CODE does not state it in rows.rs).

Fix: add `fee_unknown_trades SimpleAggregateFunction(sum, UInt64)` to `token_trader_stats` (0005+), return it from TT1/HO2, label profit "gross" when above zero. Clamp the subtraction: `if(fee_raw + tax_raw <= quote_amount_raw, quote_amount_raw - fee_raw - tax_raw, 0)` and count the clamped rows.

#### BR-06 (high): three rules are defined in blocks across the 2 s to 0.2 s switch at 53,556,127

Where: chain.rs:109-112 (`window: 10`, `commit_depth: 8`, `sniper_window_blocks: 10`); DATA_MODEL 2 (cohort row: "Window 10 blocks = 2 s for snipers (CODE)"); D3-7 ("Time rules are in seconds, converted per era"); R-26.

What is wrong: D3-7 says time rules are in seconds. CODE has the sniper threshold, the commit depth and the window in blocks. Before the switch (53.56 M of 62.1 M blocks, about 27 months, MEASURED) 10 blocks are 20 s, not 2 s. So:

| Setting | After switch | Before switch | Effect |
|---|---|---|---|
| `sniper_window_blocks = 10` | 2 s | 20 s | Sniper cohorts of the whole history (R-07 loads from about Aug 2024) are 10 times looser than live ones. The same token card shows two different definitions. Cohort `detector_version` does not change at the switch |
| `commit_depth = 8` | 1.6 s | 16 s | Reorg safety is ten times thinner live than in history |
| window 10 blocks | 2 s, 43,200 a day | 20 s, 4,320 a day | Fine for correctness. The dedup window of 10,000 inserts is 5.6 h live and 2.3 days in history (see BR-17) |

Evidence: S-17 gives the switch block; chain.rs lines above.

Fix: make `sniper_window_blocks` a function of block number (era table: 2 s before 53,556,127, 0.2 s after) or compute it from `blocks.block_time`, and bump `detector_version` when the rule changes. State the live commit depth in seconds with its source (see BR-07). Add a unit test that a launch at block 53,556,100 and a buyer at 53,556,200 are judged by seconds.

#### BR-07 (high): commit depth of 1.6 s rests on 959 head blocks (3 minutes) of observation

Where: PHYSICAL 2 S-14 ("0 replaced blocks in 959 head blocks; `safe` 203 blocks behind"), REQUIREMENTS R-26 ("depth 8 blocks as a starting value"), chain.rs:111.

What is wrong: 959 blocks is 192 s. It cannot show the absence of reorgs on an `unsafe` head that is produced by one sequencer and re-published. The fold commits a window when its end is 8 blocks old; `reorg_log` is "near zero" by assumption. A reorg deeper than 8 blocks forces the repair path in `correct.rs` (delete and refill, whole trader history for each affected token, see BR-14). The design's own number for `safe` is 203 blocks (40 s).

Fix: observe `unsafe` head reorg and re-org depth for at least 7 days before fixing a depth (S-14 is a SLOT that was filled from three minutes). Until then use at least the sequencer's soft-confirm delay plus margin, for example 25 blocks (5 s), and accept 5 s extra latency on the live path.

### Medium

#### BR-08 (medium): creator share reads 0 percent when the creator is unknown

Where: DATA_MODEL 5 row 9 ("OK"), QUERY_DESIGN 4.3 (writes zero creator for zap launches), 0001 `token_state.creator_balance_raw`, `creator_ever_held`.

What is wrong: the zero address means "unknown creator". `creator_balance_raw` and `creator_ever_held` are then computed against a creator that is not known, so they are 0 and the card shows "creator holds 0 percent". Flaunch writes the zap (B-P13-03) and Base launches are mostly through zaps or factories, so this is the common case. Row 9 is marked OK because `tokens_by_creator_mv` drops zero; that fixes dev tokens, not the board.

Fix: add `creator_known` to `token_state` and `token_board` (0007). Q04 returns null for creator share when 0.

#### BR-09 (medium): Aerodrome pool fee stored as 0 is unknown stored as zero, and the design accepts it

Where: DATA_MODEL 5 row 16 ("GAP in meaning ... use `venue` to tell; document"), `pools.fee`, `pools_by_token.fee`.

What is wrong: `fee = 0` is also a valid v4 fee. The design adds only `stable` and leaves 0 as the unknown sentinel. A quote or a price-impact estimate for the trading path reads `pools_by_token.fee` (Q25), so an Aerodrome pool looks free.

Fix: `fee_known UInt8 DEFAULT 0` on `pools` and `pools_by_token` in 0006, or read the fee from the pool's `fee()` at registration.

#### BR-10 (medium): S-B1 board statement cannot run as written, and drops two existing behaviors

Where: QUERY_DESIGN 4.1 and verdict for Q01.

What is wrong: (1) `{floor_trades}` and `{floor_usd}` are SLOT values (open question 1), so the statement is not final, yet Q01 is listed as solved by it. (2) The current `board_sql` (read_v3.rs:596-625) takes a launchpad filter (`AND launchpad IN (...)`); S-B1 has no `pad_filter`. (3) The `migrated` stage (graduated) disappears; R-02 may intend that, but then Robinhood's `graduated = 1` tokens are not shown unless active. (4) `trades_hourly` must align to `vol_hour` exactly as `vol_usd_hourly` does; the text defers this ("hour alignment as in Robinhood B1") with no test. (5) A token that is both new and active is only in New, so busy new tokens are absent from Active.

Fix: write the final statement with chosen floors, keep `pad_filter`, state the stage overlap rule, and add the alignment test. Q01 stays "defect" until then.

#### BR-11 (medium): S-P2 returns an error for tokens that have more than 64 pools; AERO, ZORA, DEGEN, VIRTUAL are such tokens

Where: QUERY_DESIGN 4.7 (`LIMIT 65`, "more than 64 is an error"), R-18 (project tokens are both quote and token), R-30.

What is wrong: AERO, ZORA, DEGEN and VIRTUAL are in `quote_assets` and are also tokens, and each is the quote of many pools. Each is likely above 64 pools (ESTIMATE; not measured, the workload does not count pools per token). The trading read then errors for the most popular tokens. The proper bound requires a ranking by liquidity, which needs `pool_state` (0011, "default NOT adopted").

Fix: measure pools per token (the workload has `pools.jsonl.gz`), then either adopt `pool_state` or cap and rank by `init_block` desc plus kind, with the top 64 kept and the cut reported, not an error.

#### BR-12 (medium): Q16 and Q18 pass only if a reader-profile setting exists that nobody has verified

Where: QUERY_DESIGN 4.6 and open question 4; MIGRATION_MATRIX T24 ("profile setting `optimize_aggregation_in_order`", stated as done); PHYSICAL 6 hot spot 2.

What is wrong: TT1 on the busiest token is 1.3 GB of aggregation memory without in-order aggregation (ESTIMATE, 437 B x 3 M), against the design's own budget of 100 MB. The fix is a setting that cannot be in the SQL (`readonly` rejects it, B-QRY-11) and must be in the reader role's profile. QUERY_DESIGN calls it an open question; MIGRATION_MATRIX writes it as a fact.

Fix: make it a Phase 5 task with a test: connect as the API user, run TT1 on a synthetic 3 M-trader token, read `memory_usage` from `query_log`. Correct T24.

#### BR-13 (medium): closed-month merge to one part is assumed but no mechanism is specified

Where: PHYSICAL 3.1 ("12 closed (1 part each after merge)"; "13 to 15 MEASURED on Robinhood"), OP-1 (open month only, conditional).

What is wrong: ClickHouse does not merge a closed partition to one part on its own. The Robinhood figure of 13 to 15 followed a manual month merge (REVIEW-3 and playbook 4.6 mention manual OPTIMIZE; PHYSICAL 3.1 itself says "manual month merge"). Base has no month-close job. Without it a closed month can hold tens of parts and the read floor (P_T x 512 rows per part holding the token) is 10 to 50 times the quoted 6.7 k for a median token that traded in many months.

Fix: add OP-2: `min_age_to_force_merge_seconds = 86400` and `min_age_to_force_merge_on_partition_only = 1` on `trades`, `candles_1m`, `token_trader_stats` (no partition, so only the first two), or a monthly `OPTIMIZE ... PARTITION ... FINAL` job. Gate: BM-1 must report parts per closed month.

#### BR-14 (medium): refills after a reorg or correction can lose `usd_trades`, and refill of trader totals reads whole token history

Where: correct.rs:233-263 (`CANDLE_AGGREGATES` has no `usd_trades`), PHYSICAL 0008 ("`correct.rs` changes in the same task"), correct.rs:430-447 (trader totals: "delete the affected tokens whole, refill").

What is wrong: if 0008 lands before `correct.rs` is updated (the design applies 0005-0009 first), every refilled bar gets `usd_trades = 0`, and the API returns null USD for bars that had prices. Also a reorg of one block that touches the busiest token refills `token_trader_stats` from 73 M trades (ESTIMATE one year), which is far from "scoped" (playbook lesson 13).

Fix: land the `correct.rs` change in the same PR as 0008 (see BR-01 for the chain split). For the trader totals, refill only the affected `(token, trader, quote)` keys: delete by `(token, trader)` set and refill from `trades` with `trader IN (...)` using the `bf_trader` skip index.

#### BR-15 (medium): P16's in-doubt balances argument depends on a full registry at boot, which R-23 removes

Where: fold.rs:3243-3250 (comment: "Such a token was not in `tokens` at boot ... so no earlier attempt stored balance rows of it"), QUERY_DESIGN 5 (K7, K8 become "active tokens only", R-23).

What is wrong: the reasoning holds only while boot reads every row of `tokens`. If the registry in RAM holds only active tokens, a token stored in `tokens` by the earlier attempt but not active at boot is treated as `first_registered_here`; the guard inserts its balance rows under the new token `balances_first_registered:...`, while the earlier attempt already stored the same rows under `balances:...`. Result: that token's holders double counted (same class as R3-1).

Fix: when R-23 lands, decide "first registered" by a point read on `tokens` for the window's new tokens (key lookup) rather than by the in-memory registry. Add the harness case: crash after `balances` insert, restart with an empty active set.

#### BR-16 (medium): `token_events` row count and R-01 disagree

Where: DATA_MODEL 2 (events "about 4,000 a day (3,068 pools + 1,988 launches)"), PHYSICAL 3.2 ("about 120 k a month", 4 "about 1.5 M a year"), R-01 (a token row is created at first trade, not at pool creation).

What is wrong: 3,068 + 1,988 = 5,056 a day, which is 152 k a month and 1.85 M a year (the doc says 4,000, 120 k, 1.5 M). More important: `token_events` has `token` as the first key, and a `pool_created` event is written for every pool, including pools whose token never trades and is never registered (30 to 70 percent, S-04). That reintroduces the dead-token rows R-01 avoids, in a table keyed by token.

Fix: correct the arithmetic; write `pool_created` events only when the token is registered, or key them by `pool_id` in a separate (cheap) table.

#### BR-17 (medium): dedup horizon is 5.6 hours of inserts at Base cadence

Where: 0001 (`non_replicated_deduplication_window = 10000` on every table), PHYSICAL S-15 (43,200 inserts a day per table).

What is wrong: 10,000 tokens is 5.6 h of windows live. Retry of the window in doubt is safe (it is the newest). Anything that re-inserts an older window with an old token (a replay over windows already written, a correction using the old token format, a second fold lane) is not deduplicated, and AggregatingMergeTree tables (`balances`, candles, trader totals) then add the same window twice. REVIEW-3 R3-1 is the same family. The design does not state this limit.

Fix: document it; make replay refuse windows whose `ingest_log` rows already exist unless run through `correct.rs`; or raise the window to 100,000 on `trades`, `balances` (cost: dedup hashes in memory, small).

#### BR-18 (medium): token-keyed estimates for Base reuse Robinhood ratios that Base's shape contradicts

Where: PHYSICAL 3.2 (candles 0.2 to 0.37 of trades), 4 row 17 (trader stats 0.2 of trades), QUERY_DESIGN 2 (traders of busiest token 4 percent), 5.1 (candle rows 1.3 M a day).

What is wrong: Base has 4,000 to 13,000 active pools a day over 1.77 M swaps, about 135 to 440 trades per pool-day. A pool with n trades a day makes about `1440 x (1 - exp(-n/1440))` distinct minutes, so for the tail nearly every trade is its own one-minute bar. My ESTIMATE of merged `candles_1m` rows is about 1.0 M a day (0.57 of trades), against 0.37 to 0.67 M a day implied by "130 M to 240 M a year". PHYSICAL 5.1 itself says 1.3 M rows inserted per day. The trader ratio has the same issue: bots and one-off wallets on tail tokens make most `(token, trader, quote)` triples unique, so 0.2 of trades is likely low (ESTIMATE 0.4 to 0.6). Disk impact is small (a few GB), but the TT1 and bloom-index estimates scale with it.

Fix: replace with the measured Base ratio after BM-10 (7 days of data), and mark section 5.2 "ESTIMATE, ratio from Robinhood, expect up to 2x on candles and trader stats".

### Low

#### BR-19 (low): 1.77 M swap logs a day is called "trades", but quote-to-quote swaps are not trades

Where: BASE_CHAIN_WORKLOAD summary ("1.77 M swap logs (trades)"), PHYSICAL 3.1.

What is wrong: swaps in WETH/USDC, cbBTC/USDC and similar pools (the dollar-book pools carry a large share, `BASE_USD_POOLS` ranks them by swaps) have two verified quote assets and no eligible token. They go to `quote_prices_1m`, not `trades`. So `trades` is below 1.77 M a day (ESTIMATE 60 to 80 percent). Sizing is conservative, but "within 10 percent of Robinhood, so Robinhood part counts transfer" is a coincidence of the raw count, not of the trade count. Also DATA_MODEL H1: 39 percent of swaps from two unknown factories produce no trade until the decoder task lands.

Fix: measure `trades / swap logs` in the first live day and replace the 20.5 per second.

#### BR-20 (low): months and years are in the server's time zone

Where: 0001 partition keys `toYYYYMM(block_time)`, `toYear(bucket)`; view buckets `toStartOfMinute/Hour(block_time)`; read_v3.rs `candles_sql` uses `intDiv(toUnixTimestamp(...), step)`.

What is wrong: bars are stored by local-time `toStartOfHour`; reads bucket by UTC epoch arithmetic. On a server in a half-hour zone the stored hour starts 30 minutes off the read's hour. The comment at read_v3.rs 2598 claims the reader does not depend on the zone, but the writer does.

Fix: add a Phase 5 check `SELECT timezone() = 'UTC'` on ft-1, or use `toStartOfHour(block_time, 'UTC')` in the views.

#### BR-21 (low): version mismatch in the design (24.8 versus 25.3)

Where: PHYSICAL 3.1 ("production version, 24.8"), task brief (25.3), playbook 1.3 ("Every test ran on 25.3.8").

What is wrong: lightweight DELETE (used by `correct.rs`), MODIFY QUERY on views and `optimize_aggregation_in_order` all behave differently by version. The design never states which version ft-1 `clickhouse-evm-0` runs.

Fix: record `SELECT version()` on ft-1 in the design and run 0001-0009 on that exact version.

#### BR-22 (low): skip indexes that duplicate the sort key

Where: 0001: `bf_token` on `trades` (key is token-first), `candles_1m`, `candles_1h`, `token_trader_stats`, `balances`.

What is wrong: for a table sorted by `token` the primary index already prunes by token; a bloom on `token` adds index bytes and insert CPU for every part and helps only across parts whose key range spans the token (small effect after merges). Playbook 9.4 says bloom on the leading key helps skip a part that does not hold the key, which is the P_T read floor, so keep it on `trades` only after BM-1 shows a gain.

Fix: BM-1 with and without; drop the rest.

#### BR-23 (low): `quote_prices_1m` reads by `minute` only, and 0009 allows 1 M rows a day

Where: read_v3.rs `RATES_SQL`, 0009 cost note ("up to 1 M rows a day" if creator coins become quote assets), PHYSICAL 4.1 row `quote_prices_1m`.

What is wrong: the key is `(quote_token, minute)`. With 12 quotes the generic exclusion search prunes. With thousands of quote tokens it reads nearly every mark of the year partition (365 M rows a year, 45 k marks at granule 8192).

Fix: if creator coins become quotes, add `minute` first in a second key or restrict the 15 minute read to `quote_token IN (verified list)`.

#### BR-24 (low): tape ordering and open questions about project tokens that are also quotes

Where: R-18, trades key, MIGRATION_MATRIX 6 ("0 duplicate `(block_number, log_index)`").

What is wrong: a swap between AERO and ZORA (both quote and token) can be one row or two. One row hides it on one token's page; two rows breaks the "0 duplicates" check and double counts volume chain-wide. The design does not say.

Fix: decide and write it in DATA_MODEL 2 (Trade row); change the check to `(token, block_number, log_index)`.

## 4. Open questions for the design owner

| # | Question | Needed for |
|---|---|---|
| 1 | BR-01 option (a) or (b): migrate Robinhood too, or split code per chain? | Phase 5 |
| 2 | How is `trades` counted: swap logs or only swaps with an eligible token? Measure on day 1 | BR-18, BR-19 |
| 3 | Which version does ft-1 run, and what is its time zone? | BR-20, BR-21 |
| 4 | Is there a markets tab in the product (many pools per token)? No read serves a list of pools with liquidity except the trading path | BR-11, R-22 |
| 5 | Is `unsafe` head reorg frequency known over days? | BR-07 |

## 5. Coverage of Q01 to Q28

| Verdict in QUERY_DESIGN | This review |
|---|---|
| 17 meet | Q14 also needs BR-04 (windows, trader totals). Q04 reads creator share, see BR-08. Q07 see BR-04. Q17 and Q18 see BR-05 |
| 7 meet with a defect | Q16, Q18 conditional on BR-12. Q23 is worse than stated (BR-02). Q01 not final (BR-10) |
| 4 fail | Q15 fails on NULL data as well as on the busiest token (BR-03). Q25 error for AERO-like tokens (BR-11) |
| Missing | No read for a per-pool list with liquidity (question 4). No statement for exact-address search appears in S-S1 (it is a point read on `tokens`; confirm) |

## 6. Migration DDL check (ClickHouse 25.3, by reading only)

| File | Verdict | Note |
|---|---|---|
| 0005 | Correct. ADD COLUMN on `trades` with an Enum8 DEFAULT; the three views read `trades` through `SELECT *` and ignore the new column | Not in the fold's `COLUMNS`, so rows get `unset` until the fold task lands |
| 0006 | Correct if run in order. Columns added to `pools_by_token` before MODIFY QUERY | BR-09 adds `fee_known` |
| 0007 | Correct. `MODIFY QUERY SELECT * FROM base.token_state` is a no-op (the `*` expands at insert) and harmless | Defaults 0 mean "not known", good. BR-08 adds `creator_known` |
| 0008 | Correct DDL. `countIf(...)` is UInt64 into `SimpleAggregateFunction(sum, UInt64)` | Breaks the Robinhood pin test and refills, BR-01, BR-14 |
| 0009 | Correct | none |
| 0010 | Correct. Bloom on `address` of `raw_logs`, `MATERIALIZE INDEX` only when parts exist | Benchmark gate is right |
| 0011 | Correct | Default hold is right, see BR-11 |
| 0004 (existing) | `SELECT * REPLACE` inside a FROM subquery of a materialized view is accepted by the analyzer only if the MV source is found through the subquery; the design says no server run exists. Verify with SHOW CREATE and an insert on 25.3 before relying on it | Applies to all three views |

None of 0001-0011 has been run on a server (D3-4: `base` does not exist). The first apply on a scratch database must be done before Phase 5 starts.

## 7. Final verdict

**Design: PASS WITH FIXES.** Keys, partitions, granules, engines, windows and dedup tokens are right and consistent with the playbook. Block Phase 5 on BR-01 to BR-07 (cross-chain columns, search, marks NULL, unknown USD, fee unknown, blocks-based rules, commit depth). The rest can be fixed while the first live day runs.

Fixes tracker: this review changed no code, so nothing was logged.
