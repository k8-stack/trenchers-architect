# Q01: every new-schema statement, run on the real test ClickHouse

Date: 2026-11-25 (server clock 2026-11-24 19:11 to 20:20 UTC). Task Q01, roadmap phase 13.
Raw outputs: `evidence/phase6/q01/`. Scripts that produced them: `evidence/phase6/q01/tools/`.

## 1. The answer in short

| Question | Answer | How it was measured |
|---|---|---|
| Do the statements run? | Yes. 300 statement and token combinations, 900 runs, 0 failed. | Each run is one `clickhouse-client` call. Status and cost come from `system.query_log`. |
| Which code was tested? | `origin/feat/hood-v3` at commit `03a2bf5cefdcd3acd98dd983913e630c28680782`. | `git rev-parse` after `git fetch`. |
| Were the migrations on the server? | No. None of 0002 to 0009 was applied. All were applied in this task, 23 statements, all ok. | `system.columns`, `system.tables`, then `evidence/phase6/q01/migrations/apply_log.jsonl`. |
| Are the answers right? | Yes on the sample. 420 checks on 20 tokens, 0 differences. | State against a recount of `trades`, tape order, bars against trade counts. |
| Does the new lane hold what the old lane holds? | Yes. All 8,292,024 old trade keys are in `robinhood.trades`. 0 are missing. | Key = token, block, log index. Section 8. |
| Is anything slow? | Yes. 13 statements are over 100 ms warm or read a whole large table (4 on a user path). None is on the token page for a normal token. | Section 5. |

Two findings matter most:

1. The trading path refuses the busiest tokens. `v4_pools_of` fails when a token has more than 8 v4 pools. 8,675 tokens have more than 8. They hold 196,552,440 of the 403,902,921 trades (48.7 percent). The SQL is correct. The rule is in the application. Section 6.1.
2. Migration 0007, applied to a loaded database, makes the board 12 times larger until a TTL merge runs. `token_board` went from 36,570 rows to 421,327 and the board read took 100 to 118 ms. The server merged it back to 36,282 rows by itself between 46 and 65 minutes later, and the read is 34 to 51 ms again. Section 3.3.

## 2. What was tested, and how

| Item | Value |
|---|---|
| Server | ClickHouse 25.3.8.10042.altinitystable, pod `clickhouse-evm-0`, namespace `ft-1`, testing cluster |
| Server start | 2026-11-24 19:08:55 UTC, about 2 minutes before this task's first query. This task did not start it. Uptime was 139 s at the first query and it never restarted during the task. |
| Access | Only `kubectl -n ft-1 exec clickhouse-evm-0 -- clickhouse-client`. No other verb, namespace or cluster. |
| Limits on every query | `max_execution_time = 60`, `max_memory_usage = 3000000000`. One query at a time. No `OPTIMIZE`. |
| Data | `robinhood`: 403,902,921 trades, 2,213,837 tokens, 1,772,847 pools, 181,153,465 balance rows. Newest chain time 2026-11-22 12:36:29, block 120,632,619. |
| Data that is empty | `token_meta` (0 rows: the enrichment worker never ran here), `cohort_members` (0), `reorg_log` (0), `correction_log` (0). Statements on them ran and returned nothing. Their cost on a full table is NOT MEASURED. |

**The statement text is not retyped.** `tools/statements.py` cuts each Rust string literal out of the source file, resolves the Rust escapes, and fills the `format!` holes with real values. Where the code builds a statement from parts (the six windows, the chart, the tape) the script builds it the same way. Every statement sent is stored in `results/*_statements.jsonl`.

**How each kind was sent.**

| Kind | How |
|---|---|
| Read API, enrichment worker, fold | Database `robinhood`, and `FORMAT JSONEachRow` appended. This is what `foldv3/ch.rs` `send_json_query` does. |
| Trading path | The constant as it is, with the query parameter `token` or `pool` as bare hex. |
| Design catalogue | The text of `queries.py`, placeholders bound, `FORMAT JSONEachRow` appended. |
| Answers too large to print (whole registry, whole board, a 200-token ledger) | Run 1: the exact text, answer cut at about 1,000 rows by client settings. Runs 2 and 3: the exact text with `FORMAT Null`. The cost in the tables is from runs 2 and 3. |

**Three runs per statement.** "First run" is run 1. "Warm" is the faster of runs 2 and 3. Time is `query_duration_ms` from `system.query_log` after `SYSTEM FLUSH LOGS`. It is server time and has no network in it.

**The four tokens.** Chosen from a full recount of `trades` (one statement, 403.9 million rows, `picks_raw.txt`). Tokens with at least one trade: 1,801,696. The token at position `ceil(p * N)` of the list sorted by trade count was taken.

| Label | Token | Trades | Traders | Note |
|---|---|---|---|---|
| Median | `ca2f1299b6141f727fead98f4c84143b96176587` | 6 | 4 | v3 pool token |
| 99th percentile | `9fa4398f6af8bd5b7ace3a4a176faacaeb9942e6` | 2,912 | 163 | 6 v4 pools, quote is native ETH |
| 99.9th percentile | `4c4cddb8138c97b123375cf65b0456ae877410da` | 19,058 | 5,165 | v2 and v4 pools |
| Busiest | `d0601ce157db5bdc3162bbac2a2c8af5320d9eec` | 7,029,530 | 293,093 | tokenized stock, 712 v4 pools, 4 quote assets |

These differ from `05` section 15 (7; 3,204; 31,882; 7,029,246). The figures here are from today's recount. Why the earlier ones differ is not known.

**The clock.** The data ends on 2026-11-22. The server's clock is two days later. A statement that uses `now()` therefore finds nothing recent. Each such statement was run twice: as written, and with `now()` replaced by the newest time in the data. The second is the realistic cost. It is marked in the tables.

**Cold reads.** The four tokens were read while their parameters were collected, so their first run is not cold. Section 5.3 has a real first touch on four other tokens.

## 3. Step 1: the migrations

### 3.1 State before

Commit `03a2bf5cefdcd3acd98dd983913e630c28680782`. Files: 0001, 0002, 0003, 0005, 0006, 0007, 0008, 0009. There is no 0004.

| Migration | On the server before? | Evidence |
|---|---|---|
| 0002 dedup window, `receipt_known`, no TTL on `checkpoints` | No | `ingest_log`, `tokens`, `pools`, `token_state`, `quote_prices_1m`, `reorg_log` had no dedup window. No `receipt_known` column. `checkpoints` had `TTL written_at + 30 days`. |
| 0003 version columns | No | No such columns on `ingest_log`. |
| 0005 quote asset seed | No | `quote_assets` had 0 rows. |
| 0006 `correction_log` | No | No such table. |
| 0007 `launch_time` | No | Column only on `tokens`. |
| 0008 pool liquidity columns | No | No such columns. |
| 0009 enrichment retry state | No | No such columns. |

### 3.2 What was applied

All in order, each statement on its own. Full text, query id and result of each: `migrations/apply_log.jsonl`.

| Migration | Statements | Result | Note |
|---|---|---|---|
| 0002 | 9 | all ok | |
| 0003 | 1 | ok | |
| 0005 | 1 insert | ok | `quote_assets` now holds 58 rows |
| 0006 | 1 | ok | |
| 0007 | 5 alters, 2 back-fills | all ok | See below |
| 0008 | 3 | all ok | |
| 0009 | 1 | ok | |

The two back-fills of 0007 were estimated first with `EXPLAIN ESTIMATE`:

| Back-fill | Estimate | Limit | Time | Result |
|---|---|---|---|---|
| `tokens_by_creator` | 2,208,461 rows | 5 billion | 3.3 s | ok |
| `token_state` | 4,428,190 rows | 5 billion | 10.4 s | ok |

Nothing was skipped. Times are client times and include about 1.4 s of `kubectl`.

Checked after: every new column exists with its default. The six tables have the dedup window. `checkpoints` has no TTL. Both views have the new `SELECT`. 0 rows of `token_state FINAL`, `tokens_by_creator FINAL` and `tokens FINAL` have `launch_time = 0`.

### 3.3 What the 0007 back-fill did to a loaded database

| Table | Rows before | Rows after | Rows with `FINAL` |
|---|---|---|---|
| `token_state` | 2,214,353 | 4,358,245 | 2,213,837 |
| `tokens_by_creator` | 737,046 | 1,474,092 | 737,046 |
| `token_board` | 36,570 | 421,327 | 414,776 |

- The state back-fill writes one row per token. The view copies every one into `token_board`. Only 40,305 of them are inside the board's 7 days. The other 374,000 are past the TTL and stay until a TTL merge removes them.
- The server ran that merge by itself. The back-fill ended at 19:13:07. At 19:59 the board still held 421,327 rows. At 20:18 it held 36,282. So the enlarged board lasted between 46 and 65 minutes. Nothing was done to trigger the merge.
- `token_state` (4,358,245 rows) and `tokens_by_creator` had NOT merged their twins by the end of the task.
- While it lasted, every statement that reads the board read 457,867 rows: the board (B1), the fold's boot read (K2) and the enrichment worker's first query. The main tables of section 4 were measured in that state. The same statements after the merge:

| Statement | Enlarged board (warm) | After the TTL merge (3 runs) |
|---|---|---|
| B1 `board_sql`, as written | 100 ms, 457,867 rows, 242 MiB | 34 to 39 ms, 36,282 rows, 21.6 MiB |
| B1 `board_sql`, clock at the end of the data | 118 ms | 48 to 51 ms |
| K2 fold boot read | 104 to 120 ms | 36 to 43 ms |
| Enrichment `unresolved`, board first | 13 ms | 3 ms |

File: `results/board_after_ttl_merge.tsv`. The figures after the merge agree with `05` section 15 (38,453 rows, 34 to 38 ms).
- A state read without `FINAL` can return the older twin of a token, which has `launch_time = 0`. This was seen: the multi-token state read returned rows that differ from the `FINAL` answer only in `launch_time` (`results/proposed_fix_states.tsv`, run of `tools/try_fixes.py`). The migration's own comment says this can happen. It ends when the parts merge.

Proposed: this does not arise if the database is rebuilt, which is the plan (`PLAN_test_database`). If 0007 is ever applied to a loaded database, expect a slower board for up to about an hour, or follow the migration with `ALTER TABLE robinhood.token_board MATERIALIZE TTL`. That statement was NOT run here (the brief allows only the migrations) and its effect is not measured.

## 4. Steps 2 and 3: every statement, pass or fail, and its cost

Counts: 97 source sites, 126 statement ids (a site run with different parameters counts once per parameter set), 300 statement and token combinations, 900 runs. 0 failed.

How to read the tables. For a statement that takes a token, cells hold four values: median / 99th / 99.9th / busiest token. "Bytes read" is for the busiest token. "Marks" and "Parts" are `SelectedMarks` and `SelectedParts`. The per-run file is `results/runs.tsv`, the per-statement file `results/summary.tsv`.

### Read API (`crates/st-indexerd-evm/src/read_v3.rs`)

| Statement | Line | Result | Warm ms | First run ms | Rows read | Bytes read | Parts | Marks | Rows returned |
|---|---|---|---|---|---|---|---|---|---|
| B1 board_sql | 578 | pass | 100 | 117 | 457,867 | 241.7 MiB | 3 | 53 | 113 |
| B1 board_sql **(clock set to the end of the data)** | 578 | pass | 118 | 127 | 457,867 | 241.7 MiB | 3 | 53 | 213 |
| B1 board_sql (two launchpads) | 578 | pass | 104 | 123 | 457,867 | 241.7 MiB | 3 | 53 | 113 |
| B1 board_sql (two launchpads) **(clock set to the end of the data)** | 578 | pass | 114 | 127 | 457,867 | 241.7 MiB | 3 | 53 | 213 |
| QUOTE_ASSETS_SQL | 694 | pass | 1 | 1 | 58 | 2.0 KiB | 1 | 1 | 58 |
| QR1 RATES_SQL | 685 | pass | 2 | 2 | 0 | 0 B | 0 | 0 | 0 |
| QR1 RATES_SQL **(clock set to the end of the data)** | 685 | pass | 4 | 17 | 53,555 | 1.6 MiB | 3 | 9 | 34 |
| K1 CHECKPOINT_SQL | 3047 | pass | 2 | 2 | 5,988 | 149.5 KiB | 1 | 1 | 1 |
| B2 meta_sql (300 tokens) | 597 | pass | 7 | 8 | 0 | 0 B | 0 | 0 | 0 |
| T1 identity_sql (300 tokens) | 610 | pass | 53 | 53 | 244,310 | 8.7 MiB | 6 | 955 | 300 |
| D2 states_sql (100 tokens) | 887 | pass | 251 | 243 | 57,367 | 18.8 MiB | 6 | 224 | 100 |
| D1 creator_tokens_sql (creator with the most launches, 13791) | 861 | pass | 10 | 10 | 28,928 | 1.6 MiB | 5 | 113 | 100 |
| D1 creator_total_sql (creator with the most launches, 13791) | 875 | pass | 4 | 4 | 28,928 | 1.1 MiB | 5 | 113 | 1 |
| D1 creator_tokens_sql (creator with one launch) | 861 | pass | 3 | 4 | 512 | 19.1 KiB | 2 | 2 | 1 |
| D1 creator_total_sql (creator with one launch) | 875 | pass | 2 | 2 | 512 | 15.1 KiB | 2 | 2 | 1 |
| S1 search_sql (prefix 'pe') | 909 | pass | 6 | 6 | 0 | 0 B | 0 | 0 | 0 |
| S1 search_sql (prefix 'nvda') | 909 | pass | 6 | 6 | 0 | 0 B | 0 | 0 | 0 |
| S3 search_facts_sql (50 tokens) | 943 | pass | 24 | 27 | 81,728 | 1.9 MiB | 11 | 320 | 50 |
| B2 meta_sql (1 token) | 597 | pass | 2 / 2 / 2 / 2 | 2 / 2 / 2 / 2 | 0 / 0 / 0 / 0 | 0 B | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| T1 identity_sql (1 token) | 610 | pass | 4 / 5 / 5 / 4 | 5 / 4 / 5 / 5 | 1,033 / 1,033 / 1,033 / 1,033 | 31.0 KiB | 5 / 5 / 5 / 5 | 5 / 5 / 5 / 5 | 1 / 1 / 1 / 1 |
| T2 state_sql | 625 | pass | 14 / 13 / 13 / 13 | 14 / 14 / 13 / 13 | 1,023 / 1,264 / 1,024 / 1,022 | 286.4 KiB | 4 / 5 / 4 / 4 | 4 / 5 / 4 / 4 | 1 / 1 / 1 / 1 |
| H2 windows_sql | 676 | pass | 9 / 9 / 9 / 9 | 9 / 9 / 10 / 9 | 0 / 0 / 0 / 0 | 0 B | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 1 / 1 / 1 / 1 |
| H2 windows_sql **(clock set to the end of the data)** | 676 | pass | 12 / 12 / 13 / 13 | 150 / 57 / 70 / 57 | 1,024 / 1,024 / 1,024 / 8,457 | 1.2 MiB | 1 / 1 / 1 / 5 | 1 / 1 / 1 / 9 | 1 / 1 / 1 / 1 |
| HO1 holders_sql (limit 100) | 742 | pass | 11 / 11 / 13 / 60 | 20 / 14 / 14 / 96 | 5,129 / 6,155 / 14,345 / 582,727 | 39.8 MiB | 18 / 19 / 21 / 27 | 18 / 19 / 27 / 589 | 3 / 4 / 100 / 100 |
| HO2 trader_stats_sql (4 holders) | 774 | pass | 6 | 111 | 4,096 | 243.1 KiB | 4 | 4 | 1 |
| HO2 trader_stats_sql (3 early buyers) | 774 | pass | 7 | 91 | 4,096 | 619.1 KiB | 4 | 4 | 3 |
| TT1 top_traders_sql (limit 200) | 790 | pass | 9 / 8 / 14 / 110 | 10 / 50 / 65 / 164 | 4,096 / 4,096 / 13,312 / 667,661 | 145.2 MiB | 4 / 3 / 7 / 14 | 4 / 4 / 13 / 653 | 4 / 163 / 200 / 200 |
| CM1 cohorts_sql | 809 | pass | 1 / 1 / 1 / 1 | 1 / 1 / 1 / 1 | 0 / 0 / 0 / 0 | 0 B | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| EB2 balances_sql (3 early buyers) | 820 | pass | 4 | 4 | 1,024 | 72.0 KiB | 1 | 1 | 3 |
| EB1 early_buyers_sql | 836 | pass | 6 / 7 / 9 / 17 | 77 / 46 / 59 / 160 | 1,536 / 3,584 / 7,218 / 65,798 | 11.9 MiB | 3 / 2 / 5 / 13 | 3 / 7 / 42 / 13,743 | 3 / 100 / 100 / 100 |
| TP1 tape_sql (newest 100) | 2255 | pass | 7 / 6 / 9 / 16 | 233 / 76 / 98 / 232 | 1,536 / 1,024 / 3,584 / 9,743 | 2.0 MiB | 3 / 2 / 5 / 13 | 3 / 7 / 42 / 13,743 | 6 / 101 / 101 / 101 |
| TP2 tape_sql (page before a cursor) | 2255 | pass | 7 / 7 / 9 / 18 | 7 / 7 / 8 / 17 | 1,536 / 1,024 / 3,584 / 9,743 | 1.9 MiB | 3 / 2 / 5 / 13 | 3 / 7 / 42 / 13,743 | 5 / 101 / 101 / 101 |
| TP3 tape_sql (one trader, the token's most active) | 2255 | pass | 7 / 6 / 6 / 40 | 26 / 13 / 17 / 129 | 1,024 / 512 / 512 / 48,212 | 8.7 MiB | 2 / 1 / 1 / 12 | 2 / 1 / 1 / 5,395 | 2 / 2 / 22 / 101 |
| TP3 tape_sql (one trader that never traded the token) | 2255 | pass | 4 / 4 / 4 / 13 | 4 / 4 / 4 / 14 | 0 / 0 / 1,024 / 69,630 | 1.3 MiB | 0 / 0 / 1 / 8 | 0 / 0 / 2 / 136 | 0 / 0 / 0 / 0 |
| C3 candles_sql (1 s bars, quote, 2,000 bars) | 2609 | pass | 6 / 6 / 6 / 6 | 20 / 28 / 6 / 8 | 512 / 512 / 512 / 2,575 | 344.6 KiB | 1 / 1 / 1 / 3 | 1 / 1 / 1 / 6 | 1 / 1 / 1 / 167 |
| C3 candles_sql (15 s bars, dollars, 2,000 bars) | 2609 | pass | 6 / 6 / 6 / 10 | 6 / 27 / 6 / 17 | 512 / 512 / 512 / 10,767 | 1.2 MiB | 1 / 1 / 1 / 3 | 1 / 1 / 1 / 22 | 1 / 1 / 1 / 1,271 |
| C1 candles_sql (1 min bars, quote, 2,000 bars) | 2609 | pass | 6 / 6 / 6 / 8 | 44 / 20 / 32 / 22 | 1,024 / 1,024 / 1,024 / 8,457 | 1.1 MiB | 1 / 1 / 1 / 5 | 1 / 1 / 1 / 9 | 1 / 1 / 1 / 1,576 |
| C1 candles_sql (5 min bars, quote, 2,000 bars) | 2609 | pass | 6 / 6 / 6 / 9 | 22 / 6 / 6 / 50 | 1,024 / 1,024 / 1,024 / 17,673 | 3.1 MiB | 1 / 1 / 1 / 6 | 1 / 1 / 1 / 18 | 1 / 1 / 2 / 2,000 |
| C2U candles_sql (15 min bars, dollars, 2,000 bars) | 2609 | pass | 6 / 5 / 6 / 18 | 72 / 24 / 25 / 79 | 2,048 / 1,024 / 2,048 / 80,137 | 13.5 MiB | 2 / 1 / 2 / 6 | 2 / 1 / 2 / 79 | 2 / 1 / 2 / 2,001 |
| C2 candles_sql (1 h bars, quote, 2,000 bars) | 2609 | pass | 6 / 6 / 8 / 11 | 86 / 60 / 97 / 102 | 2,048 / 2,048 / 5,120 / 17,910 | 2.1 MiB | 2 / 2 / 5 / 10 | 2 / 2 / 5 / 19 | 5 / 3 / 63 / 2,000 |
| C2 candles_sql (1 day bars, quote, 2,000 bars) | 2609 | pass | 6 / 7 / 8 / 10 | 7 / 6 / 8 / 11 | 2,048 / 2,048 / 5,120 / 17,910 | 2.3 MiB | 2 / 2 / 5 / 10 | 2 / 2 / 5 / 19 | 5 / 3 / 56 / 144 |
| C2U candles_sql (1 day bars, dollars, 2,000 bars) | 2609 | pass | 6 / 6 / 8 / 10 | 43 / 20 / 36 / 40 | 2,048 / 2,048 / 5,120 / 17,910 | 3.0 MiB | 2 / 2 / 5 / 10 | 2 / 2 / 5 / 19 | 5 / 3 / 56 / 144 |
| M1 marks_sql (60 s buckets, 1,000 buckets, 3 wallets) | 2804 | pass | 6 | 6 | 512 | 68.5 KiB | 1 | 1 | 1 |
| M1 marks_sql (1 day buckets, 1,000 buckets, 3 wallets) | 2804 | pass | 7 | 33 | 1,536 | 149.9 KiB | 3 | 3 | 5 |
| HO2 trader_stats_sql (5 holders) | 774 | pass | 7 | 56 | 4,096 | 340.7 KiB | 3 | 4 | 1 |
| HO2 trader_stats_sql (100 early buyers) | 774 | pass | 8 / 11 / 39 | 69 / 24 / 410 | 4,096 / 13,312 / 386,061 | 30.8 MiB | 3 / 7 / 14 | 4 / 13 / 378 | 100 / 100 / 95 |
| EB2 balances_sql (100 early buyers) | 820 | pass | 6 / 6 / 13 | 6 / 7 / 21 | 2,048 / 10,240 / 288,828 | 7.9 MiB | 2 / 4 / 10 | 2 / 10 / 283 | 98 / 93 / 66 |
| M1 marks_sql (60 s buckets, 1,000 buckets, 21 wallets) | 2804 | pass | 6 / 5 / 9 | 7 / 6 / 11 | 512 / 0 / 13,839 | 1.8 MiB | 1 / 0 / 3 | 1 / 0 / 28 | 1 / 0 / 430 |
| M1 marks_sql (1 day buckets, 1,000 buckets, 21 wallets) | 2804 | pass | 8 / 10 / 223 | 20 / 23 / 1,661 | 3,584 / 10,240 / 3,628,293 | 398.0 MiB | 2 / 2 / 13 | 7 / 20 / 7,088 | 21 / 45 / 147 |
| HO2 trader_stats_sql (100 holders) | 774 | pass | 11 / 30 | 76 / 657 | 13,312 / 400,397 | 20.8 MiB | 7 / 14 | 13 / 392 | 17 / 34 |

### Trading path (`crates/st-api/src/hood/robinhood_directory.rs`)

| Statement | Line | Result | Warm ms | First run ms | Rows read | Bytes read | Parts | Marks | Rows returned |
|---|---|---|---|---|---|---|---|---|---|
| T1 TOKEN_SQL | 44 | pass | 3 / 3 / 3 / 4 | 4 / 3 / 3 / 4 | 1,033 / 1,033 / 1,033 / 1,033 | 27.6 KiB | 5 / 5 / 5 / 5 | 5 / 5 / 5 / 5 | 1 / 1 / 1 / 1 |
| P3 STATE_SQL | 49 | pass | 3 / 3 / 3 / 3 | 4 / 3 / 3 / 4 | 1,023 / 1,264 / 1,024 / 1,022 | 28.0 KiB | 4 / 5 / 4 / 4 | 4 / 5 / 4 / 4 | 1 / 1 / 1 / 1 |
| P2 POOLS_OF_TOKEN_SQL | 57 | pass | 4 / 5 / 6 / 6 | 5 / 34 / 28 / 34 | 1,536 / 1,537 / 1,536 / 2,561 | 325.9 KiB | 6 / 6 / 6 / 6 | 6 / 6 / 6 / 10 | 0 / 6 / 3 / 9 |
| P1 POOL_BY_ID_SQL | 66 | pass | 4 / 5 / 5 / 6 | 20 / 49 / 53 / 31 | 1,536 / 1,536 / 1,536 / 1,536 | 59.5 KiB | 6 / 6 / 6 / 6 | 6 / 6 / 6 / 6 | 0 / 1 / 1 / 1 |
| K1 FOLD_POSITION_SQL | 53 | pass | 2 | 2 | 5,988 | 149.5 KiB | 1 | 1 | 1 |

### Enrichment worker (`crates/st-indexerd-evm/src/foldv3/enrich.rs`)

| Statement | Line | Result | Warm ms | First run ms | Rows read | Bytes read | Parts | Marks | Rows returned |
|---|---|---|---|---|---|---|---|---|---|
| check_schema: tables | 1006 | pass | 1 | 2 | 5 | 184 B | 0 | 0 | 1 |
| check_schema: retry columns | 1022 | pass | 2 | 2 | 21 | 1.2 KiB | 0 | 0 | 1 |
| unresolved: board first (limit 64) | 1110 | pass | 13 | 15 | 457,867 | 14.0 MiB | 3 | 53 | 64 |
| unresolved: every other token (limit 64) | 1127 | pass | 173 | 213 | 2,213,837 | 59.1 MiB | 6 | 8,651 | 64 |
| registry (64 tokens) | 1050 | pass | 14 | 15 | 62,741 | 1.5 MiB | 5 | 246 | 64 |
| retries_due (limit 16) | 1073 | pass | 2 | 2 | 0 | 0 B | 0 | 0 | 0 |
| pending_curves (limit 64) | 1073 | pass | 116 | 116 | 2,213,837 | 70.8 MiB | 6 | 8,651 | 0 |
| pending_images (limit 64) | 1073 | pass | 2 | 2 | 0 | 0 B | 0 | 0 | 0 |
| fold_checkpoint | 1195 | pass | 2 | 2 | 5,988 | 149.5 KiB | 1 | 1 | 1 |
| curve_state | 1218 | pass | 4 / 4 / 4 / 4 | 5 / 5 / 4 / 4 | 1,023 / 1,264 / 1,024 / 1,022 | 61.0 KiB | 4 / 5 / 4 / 4 | 4 / 5 / 4 / 4 | 1 / 1 / 1 / 1 |
| backlog | 1251 | pass | 133 | 137 | 2,213,837 | 42.2 MiB | 6 | 8,651 | 1 |

### Fold boot and first-touch reads (`crates/st-indexerd-evm/src/foldv3/`)

| Statement | Line | Result | Warm ms | First run ms | Rows read | Bytes read | Parts | Marks | Rows returned |
|---|---|---|---|---|---|---|---|---|---|
| check_schema: 14 tables | run.rs:352 | pass | 2 | 2 | 14 | 512 B | 0 | 0 | 1 |
| check_schema: receipt_known (0002) | run.rs:375 | pass | 2 | 2 | 15 | 922 B | 0 | 0 | 1 |
| check_schema: version columns (0003) | run.rs:390 | pass | 2 | 2 | 9 | 521 B | 0 | 0 | 1 |
| check_schema: correction_log (0006) | run.rs:405 | pass | 1 | 1 | 1 | 41 B | 0 | 0 | 1 |
| check_schema: launch_time (0007) | run.rs:420 | pass | 2 | 2 | 108 | 6.3 KiB | 0 | 0 | 1 |
| check_schema: pool liquidity columns (0008) | run.rs:436 | pass | 2 | 2 | 108 | 6.3 KiB | 0 | 0 | 1 |
| K1 read_checkpoint | run.rs:296 | pass | 2 | 2 | 5,988 | 162.2 KiB | 1 | 1 | 1 |
| K6 read_ring (no finalized block: newest 16,384) | run.rs:320 | pass | 2 | 8 | 6,404 | 250.2 KiB | 2 | 2 | 6,404 |
| K6 read_ring (from a finalized block 100 below the head) | run.rs:320 | pass | 2 | 2 | 6,404 | 250.2 KiB | 2 | 2 | 101 |
| read_block_time | run.rs:339 | pass | 1 | 1 | 20 | 240 B | 1 | 1 | 1 |
| K10 settle_window_in_doubt | run.rs:517 | pass | 2 | 2 | 4,417 | 73.5 KiB | 1 | 1 | 1 |
| unfinished_repair | run.rs:865 | pass | 2 | 2 | 0 | 0 B | 0 | 0 | 0 |
| close_repair | run.rs:903 | pass | 1 | 1 | 0 | 0 B | 0 | 0 | 0 |
| reorg_already_logged | run.rs:1029 | pass | 1 | 1 | 0 | 0 B | 0 | 0 | 1 |
| K7 load_boot: token registry (whole table) | fold.rs:896 | pass | 173 | 180 | 2,215,903 | 236.9 MiB | 6 | 8,651 | 2,213,837 |
| K8 load_boot: pool registry (whole table, sorted) | fold.rs:910 | pass | 626 | 661 | 1,775,928 | 260.8 MiB | 7 | 6,931 | 1,772,847 |
| K2 load_boot: active set | fold.rs:925 | pass | 120 | 115 | 457,867 | 241.7 MiB | 3 | 53 | 36,461 |
| K2 load_boot: active set **(clock set to the end of the data)** | fold.rs:925 | pass | 104 | 128 | 457,867 | 241.7 MiB | 3 | 53 | 40,305 |
| K9 load_boot: newest on-chain rates | fold.rs:944 | pass | 27 | 207 | 3,119,244 | 90.7 MiB | 5 | 385 | 57 |
| fetch_states (1,000 tokens, one batch) | fold.rs:972 | pass | 951 | 1,005 | 480,479 | 169.8 MiB | 6 | 1,876 | 1,000 |
| fetch_states (the 4 test tokens) | fold.rs:972 | pass | 20 | 21 | 3,566 | 645.6 KiB | 5 | 14 | 4 |
| K3 fetch_ledgers (200 tokens, one batch) | fold.rs:1009 | pass | 2,858 | 2,776 | 9,863,977 | 672.2 MiB | 10 | 9,634 | 3,937,392 |
| K3 fetch_ledgers (1 token) | fold.rs:1009 | pass | 3 / 4 / 4 / 61 | 6 / 4 / 4 / 61 | 1,024 / 2,048 / 10,240 / 576,572 | 39.6 MiB | 1 / 2 / 4 / 10 | 1 / 2 / 10 / 564 | 4 / 5 / 319 / 198,385 |
| fetch_members (200 tokens, one batch) | fold.rs:1055 | pass | 5 | 5 | 0 | 0 B | 0 | 0 | 0 |
| lease read_holders (horizon 180 s) | lease.rs:189 | pass | 2 | 2 | 0 | 0 B | 0 | 0 | 0 |
| lease server clock | lease.rs:199 | pass | 0 | 1 | 1 | 1 B | 0 | 0 | 1 |

### Design catalogue (`evidence/phase4/queries/queries.py`)

| Statement | Line | Result | Warm ms | First run ms | Rows read | Bytes read | Parts | Marks | Rows returned |
|---|---|---|---|---|---|---|---|---|---|
| B1 | 27 | pass | 77 | 95 | 457,867 | 201.0 MiB | 3 | 53 | 113 |
| B1 **(clock set to the end of the data)** | 27 | pass | 82 | 99 | 457,867 | 201.0 MiB | 3 | 53 | 213 |
| B2 | 57 | pass | 5 | 5 | 0 | 0 B | 0 | 0 | 0 |
| T1 | 70 | pass | 5 / 4 / 4 / 5 | 13 / 13 / 11 / 11 | 1,033 / 1,033 / 1,033 / 1,033 | 45.2 KiB | 5 / 5 / 5 / 5 | 5 / 5 / 5 / 5 | 1 / 1 / 1 / 1 |
| T2 | 81 | pass | 12 / 12 / 12 / 12 | 13 / 13 / 12 / 12 | 1,023 / 1,264 / 1,024 / 1,022 | 286.4 KiB | 4 / 5 / 4 / 4 | 4 / 5 / 4 / 4 | 1 / 1 / 1 / 1 |
| H2 | 122 | pass | 8 / 8 / 8 / 8 | 8 / 8 / 8 / 8 | 0 / 0 / 0 / 0 | 0 B | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 1 / 1 / 1 / 1 |
| H2 **(clock set to the end of the data)** | 122 | pass | 11 / 11 / 11 / 13 | 11 / 11 / 11 / 12 | 1,024 / 1,024 / 1,024 / 8,457 | 1.2 MiB | 1 / 1 / 1 / 5 | 1 / 1 / 1 / 9 | 1 / 1 / 1 / 1 |
| F1 | 129 | pass | 16 / 11 / 17 / 22 | 13 / 13 / 14 / 21 | 3,072 / 2,048 / 5,120 / 15,390 | 1.1 MiB | 6 / 4 / 10 / 26 | 6 / 14 / 84 / 27,486 | 2 / 2 / 2 / 2 |
| TP1 | 162 | pass | 6 / 6 / 8 / 14 | 8 / 5 / 8 / 16 | 1,536 / 1,024 / 3,584 / 9,743 | 2.0 MiB | 3 / 2 / 5 / 13 | 3 / 7 / 42 / 13,743 | 6 / 101 / 101 / 101 |
| TP2 | 176 | pass | 6 / 5 / 7 / 13 | 7 / 5 / 7 / 15 | 1,536 / 1,024 / 3,584 / 9,743 | 1.6 MiB | 3 / 2 / 5 / 13 | 3 / 7 / 42 / 13,743 | 5 / 101 / 101 / 101 |
| TP3 | 187 | pass | 5 / 4 / 5 / 18 | 5 / 5 / 5 / 42 | 1,024 / 512 / 512 / 74,752 | 9.7 MiB | 2 / 1 / 1 / 12 | 2 / 1 / 1 / 5,395 | 2 / 2 / 22 / 200 |
| C1 | 197 | pass | 6 / 6 / 6 / 10 | 6 / 6 / 6 / 9 | 1,024 / 1,024 / 1,024 / 17,673 | 3.1 MiB | 1 / 1 / 1 / 6 | 1 / 1 / 1 / 18 | 1 / 1 / 2 / 2,014 |
| C2 | 220 | pass | 6 / 6 / 8 / 10 | 6 / 23 / 8 / 12 | 2,048 / 2,048 / 5,120 / 17,910 | 2.1 MiB | 2 / 2 / 5 / 10 | 2 / 2 / 5 / 19 | 4 / 2 / 56 / 144 |
| C2U | 239 | pass | 4 / 5 / 5 / 9 | 5 / 20 / 5 / 10 | 1,024 / 1,024 / 1,024 / 38,153 | 4.7 MiB | 1 / 1 / 1 / 6 | 1 / 1 / 1 / 38 | 1 / 1 / 2 / 673 |
| C3 | 256 | pass | 6 / 6 / 6 / 6 | 13 / 23 / 7 / 10 | 512 / 512 / 512 / 2,063 | 211.6 KiB | 1 / 1 / 1 / 3 | 1 / 1 / 1 / 5 | 1 / 1 / 1 / 110 |
| HO1 | 278 | pass | 11 / 11 / 17 / 68 | 32 / 28 / 21 / 99 | 5,129 / 6,155 / 14,345 / 582,727 | 44.1 MiB | 18 / 19 / 21 / 27 | 18 / 19 / 27 / 589 | 3 / 4 / 100 / 100 |
| HO2 | 302 | pass | 6 / 6 / 11 / 30 | 6 / 19 / 12 / 30 | 4,096 / 4,096 / 13,312 / 400,397 | 20.6 MiB | 4 / 3 / 7 / 14 | 4 / 4 / 13 / 392 | 1 / 1 / 17 / 34 |
| EB1 | 315 | pass | 6 / 6 / 9 / 16 | 6 / 6 / 9 / 17 | 1,536 / 3,584 / 7,697 / 71,397 | 11.5 MiB | 3 / 2 / 5 / 13 | 3 / 7 / 42 / 13,743 | 3 / 100 / 100 / 100 |
| EB2 | 337 | pass | 4 / 4 / 8 / 15 | 3 / 4 / 8 / 16 | 1,024 / 2,048 / 10,240 / 291,900 | 12.9 MiB | 1 / 2 / 4 / 10 | 1 / 2 / 10 / 286 | 4 / 5 / 100 / 100 |
| TT1 | 346 | pass | 7 / 8 / 12 / 108 | 8 / 9 / 13 / 115 | 4,096 / 4,096 / 13,312 / 667,661 | 145.2 MiB | 4 / 3 / 7 / 14 | 4 / 4 / 13 / 653 | 4 / 50 / 50 / 50 |
| D1 | 370 | pass | 9 | 12 | 28,928 | 1.6 MiB | 5 | 113 | 30 |
| D2 | 382 | pass | 55 | 55 | 57,367 | 3.8 MiB | 6 | 224 | 100 |
| S1 | 392 | pass | 6 | 7 | 0 | 0 B | 0 | 0 | 0 |
| S3 | 425 | pass | 45 | 47 | 150,829 | 3.6 MiB | 12 | 591 | 100 |
| S2 | 452 | pass | 1 / 1 / 1 / 1 | 1 / 1 / 1 / 1 | 0 / 0 / 0 / 0 | 0 B | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| CM1 | 462 | pass | 1 / 1 / 1 / 1 | 1 / 1 / 1 / 1 | 0 / 0 / 0 / 0 | 0 B | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| M1 | 472 | pass | 5 / 7 / 6 / 31 | 5 / 18 / 5 / 34 | 512 / 512 / 0 / 413,633 | 46.2 MiB | 1 / 1 / 0 / 8 | 1 / 1 / 0 / 809 | 1 / 1 / 0 / 6,140 |
| P1 | 488 | pass | 4 / 4 / 4 / 4 | 15 / 4 / 5 / 4 | 1,536 / 1,536 / 1,536 / 1,536 | 60.2 KiB | 6 / 6 / 6 / 6 | 6 / 6 / 6 / 6 | 1 / 1 / 1 / 1 |
| P2 | 498 | pass | 4 / 5 / 5 / 6 | 4 / 11 / 10 / 10 | 1,536 / 1,537 / 1,536 / 2,561 | 376.0 KiB | 6 / 6 / 6 / 6 | 6 / 6 / 6 / 10 | 0 / 6 / 3 / 9 |
| P3 | 509 | pass | 3 / 3 / 3 / 3 | 4 / 4 / 3 / 3 | 1,023 / 1,264 / 1,024 / 1,022 | 28.2 KiB | 4 / 5 / 4 / 4 | 4 / 5 / 4 / 4 | 1 / 1 / 1 / 1 |
| QR1 | 519 | pass | 2 | 2 | 0 | 0 B | 0 | 0 | 0 |
| QR1 **(clock set to the end of the data)** | 519 | pass | 4 | 4 | 53,555 | 1.6 MiB | 3 | 9 | 34 |
| K1 | 528 | pass | 2 | 2 | 5,988 | 115.4 KiB | 1 | 1 | 1 |
| K2 | 538 | pass | 92 | 117 | 457,867 | 241.7 MiB | 3 | 53 | 36,401 |
| K2 **(clock set to the end of the data)** | 538 | pass | 97 | 119 | 457,867 | 241.7 MiB | 3 | 53 | 40,305 |
| K3 | 546 | pass | 3 / 3 / 4 / 38 | 4 / 3 / 4 / 40 | 1,024 / 2,048 / 10,240 / 576,572 | 39.6 MiB | 1 / 2 / 4 / 10 | 1 / 2 / 10 / 564 | 4 / 5 / 319 / 198,385 |
| K4 | 556 | pass | 2 | 2 | 4,417 | 73.5 KiB | 1 | 1 | 10 |
| K5 | 565 | pass | 5 / 6 / 7 / 294 | 5 / 20 / 8 / 910 | 1,536 / 3,584 / 21,504 / 7,035,532 | 543.5 MiB | 3 / 2 / 5 / 13 | 3 / 7 / 42 / 13,743 | 1 / 1 / 1 / 1 |
| K6 | 582 | pass | 2 | 2 | 6,404 | 250.2 KiB | 2 | 2 | 64 |
| K7 | 593 | pass | 194 | 181 | 2,215,903 | 236.9 MiB | 6 | 8,651 | 2,213,837 |
| K8 | 606 | pass | 609 | 629 | 1,775,928 | 260.8 MiB | 7 | 6,931 | 1,772,847 |
| K9 | 618 | pass | 27 | 29 | 3,119,244 | 90.7 MiB | 5 | 385 | 57 |
| K10 | 630 | pass | 2 | 2 | 4,417 | 73.5 KiB | 1 | 1 | 1 |


Notes on the tables:

- A chart row that returns 2,001 bars: the window bound in this test was not moved down to a bucket start, as the route does. It is the test's parameter, not the statement.
- M1 wallets: the four tokens name no creator and `cohort_members` is empty, so the API would send no M1 for them. The test used the token's most active trader and its first 20 early buyers.
- The dev tokens statements used the creator with the most launches (13,791) and a creator with one.
- Search (S1) and names (B2, S2) return nothing because `token_meta` is empty. They were type-checked and executed, not measured.

### Not run, with the reason

| What | Sites | Reason |
|---|---|---|
| Every `INSERT` of the fold and of the enrichment worker (`foldv3/ch.rs:240`) | 1 site, all tables | A write. The brief allows only the migrations. |
| Lease row insert and prune (`lease.rs:211`, `:333`) | 2 | Writes. The prune is a `DELETE`. |
| Checkpoint set-back (`run.rs:809`) | 1 | A `DELETE`. |
| Correction deletes and refills (`correct.rs:309`, `:327`, `:341`, `:378`) | 4 | `DELETE` and `INSERT`. |
| Correction reads (`correct.rs`, 10 sites) | 10 | Not in the brief's list (read API, trading path, enrichment, fold boot). They need a correction scope. |
| State rebuild reads (`buildstate.rs`, 12 sites) | 12 | Not in the brief's list. Batch job over whole tables. |
| Replay reads (`replay.rs`, 6 sites) | 6 | Not in the brief's list. |
| Backfill reads (`backfill.rs`, 4 sites) | 4 | Not in the brief's list. One reads Azure Blob with a SAS. |

File and line of each: `not_run_statement_sites.tsv` (40 sites).

## 5. Slow statements and whole-table reads

No statement failed, so there is no error text to report. This section lists everything over 100 ms warm or that reads a whole large table, with file, line and a proposed change.

### 5.1 On a user path

| # | Statement | File and line | Measured (warm) | Cause | Proposed |
|---|---|---|---|---|---|
| S1 | Board, B1 | `read_v3.rs:578` | 100 to 118 ms, 457,867 rows, 242 MiB, 142 to 155 MiB of memory. After the TTL merge: 34 to 51 ms, 36,282 rows. | Temporary. The board held 421,327 rows for about an hour after the 0007 back-fill (section 3.3). | Nothing in the statement. Slow only after 0007 on a loaded database. |
| S2 | State of a set of tokens, D2 `states_sql`, 100 tokens | `read_v3.rs:887` | 251 ms, 57,367 rows, 18.8 MiB | It reads the whole state row (54 columns) of every row in each token's granule. The design's D2 reads 8 columns of the same 100 tokens in 55 ms. Three narrow columns take 17 ms. | Select only the columns the dev tokens row shows, as the design's D2 does. Two rewrites that keep the whole row were measured and do NOT help (keys first: 250 ms; keys in `PREWHERE`: 254 ms). `results/proposed_fix_states.tsv`, `proposed_fix_states_2.tsv`. |
| S3 | Top traders, TT1, busiest token | `read_v3.rs:790` | 110 ms, 667,661 rows, 145 MiB, 129 MiB of memory | 293,093 traders of one token are aggregated and sorted. 8 to 14 ms for the other three tokens. | As designed. The route caches it 5 s. If it must be faster, keep a ranked copy. No change proposed now. |
| S4 | Chart marks, M1, one-day buckets, busiest token | `read_v3.rs:2804` | 223 ms, first run 1,661 ms, 3,628,293 rows, 398 MiB | 1,000 buckets of one day is the token's whole life. `trader` is not in the sort key, so the window's trades are walked. 5 to 10 ms for the other tokens and for 60 s buckets. | Bound the marks window in seconds, not only in buckets. |

Everything else the token page runs is under 20 ms warm for the median, 99th and 99.9th percentile tokens, and under 60 ms for the busiest (holders 60 ms, per-trader tape 40 ms, tape 16 ms, header 13 ms, charts 6 to 18 ms).

### 5.2 Not on a user path

| # | Statement | File and line | Measured (warm) | Cause | Proposed |
|---|---|---|---|---|---|
| S5 | Fold: state of 1,000 tokens, `fetch_states` | `fold.rs:972` | 951 ms, 480,479 rows, 170 MiB | Same as S2. The fold needs the whole row. About 1 ms per token. | None found. Two rewrites measured, no gain. Note that `token_state` held every row twice during this test (section 3.3). Re-measure after the rebuild. |
| S6 | Fold: holder ledgers of 200 tokens, `fetch_ledgers` | `fold.rs:1009` | 2,858 ms, 9,863,977 rows, 672 MiB, **2.05 GB of server memory**, 3,937,392 rows returned | The batch is 200 tokens whatever their size. The 200 most recently active tokens include the large stock tokens. One token: 3 to 4 ms, busiest 61 ms and 198,385 rows. | Size the batch by holders (`token_state.holders` is known), not by token count. Read with `query_each`, as the registry is, so the answer is not held twice in the fold. The run stayed under this task's 3 GB limit by a third. The server's own limit is 6 GB (`05` section 16). |
| S7 | Enrichment: `unresolved`, second query | `enrich.rs:1127` | 173 ms, all 2,213,837 `tokens` rows, 335 MiB of memory | `NOT IN (SELECT token FROM token_meta)` and `GROUP BY token` over the whole registry, on every pass in which the board gives fewer than a batch. Measured with `token_meta` EMPTY. | As review F11: keep a cursor (highest launch block done) instead of an anti-join over the whole table. |
| S8 | Enrichment: `pending_curves` | `enrich.rs:1073` (filter at `:1170`) | 116 ms, all 2,213,837 `tokens` rows, 165 MiB of memory | The filter `token IN (SELECT token FROM tokens WHERE launchpad = 'pons-v2' ...)` is evaluated even though `token_meta` has no row. Every pass. | Read the pending rows first, then look their registry rows up by key. `registry()` already does that lookup (14 ms for 64 tokens). |
| S9 | Enrichment: `backlog` | `enrich.rs:1251` | 133 ms, all `tokens` rows, 335 MiB of memory | Counts unresolved tokens by an anti-join. Every 60 s. | Same cursor as S7, or count less often. |
| S10 | Fold boot: token registry, K7 | `fold.rs:896` | 173 to 194 ms, 2,215,903 rows, 237 MiB, 2,213,837 rows returned | Whole table with `FINAL`, once per start. | None. Acceptable at boot. Rendering 2.2 million JSON rows to the fold is extra and was not measured here. |
| S11 | Fold boot: pool registry, K8 | `fold.rs:910` | 609 to 626 ms, 1,775,928 rows, 261 MiB, 435 MiB of memory | Whole table with `FINAL` and a sort, once per start. | None. |
| S12 | Fold boot: active set, K2 | `fold.rs:925` | 104 to 120 ms, 457,867 rows, 242 MiB. After the TTL merge: 36 to 43 ms. | The enlarged board (S1). 36,461 rows returned as written, 40,305 with the clock at the end of the data. | Same as S1. |
| S13 | Audit recount, K5, busiest token | `queries.py:565` | 294 ms, first run 910 ms, 7,035,532 rows | All trades of one token. A sampler, by design. | None. |

F11 of the review asked for the cost of the enrichment statements. With an empty `token_meta` one idle pass costs about 0.3 s of server time (S7 plus S8 plus the 13 ms board read) and peaks at 335 MiB. The cost with 2.2 million `token_meta` rows is NOT MEASURED: this task may not write that table.

### 5.3 Cold reads

Four other tokens of the same sizes, never read before in this session. Run 1 is the first touch since the server started. Run 2 is the same statement again. File: `results/cold.tsv`.

| Read | Median size (6 trades) | 99th (2,929) | 99.9th (18,862) | Third busiest (5,107,846) |
|---|---|---|---|---|
| Header state (T2) | 39 then 14 ms | 31 then 14 | 48 then 16 | 27 then 15 |
| Newest 100 trades (TP1) | 62 then 7 | 63 then 9 | 75 then 11 | 235 then 15 |
| Six windows (H2) | 68 then 12 | 67 then 12 | 43 then 13 | 56 then 14 |
| Chart, 5-minute bars (C1) | 28 then 5 | 29 then 6 | 40 then 7 | 46 then 10 |
| Chart, daily bars (C2) | 28 then 6 | 44 then 10 | 80 then 9 | 91 then 11 |
| Top 100 holders (HO1) | 35 then 11 | 31 then 12 | 31 then 12 | 81 then 54 |
| Top traders (TT1) | 51 then 7 | 88 then 10 | 98 then 16 | 615 then 100 |
| Early buyers (EB1) | 6 then 7 | 26 then 8 | 51 then 11 | 184 then 18 |

The worst first touch is top traders of a 5 million trade token: 615 ms. Every other first touch is under 250 ms. Whether the operating system's file cache was empty is not known. The server process had been up for about an hour.

## 6. Other findings

### 6.1 The trading path refuses tokens with more than 8 v4 pools

- Statement: P2, `robinhood_directory.rs:57`. It ran correctly on all four tokens (4 to 6 ms warm).
- It reads at most 9 pools. `adapters.rs:508` returns an error when more than 8 come back (`MAX_POOLS_READ = 8`, `adapters.rs:48`).
- Measured on this database: 692,927 tokens have a v4 pool. 8,675 of them have more than 8. The most is 7,456. Those 8,675 tokens hold 196,552,440 trades, 48.7 percent of all.
- The busiest token has 712 v4 pools, the third busiest 482. For them `v4_pools_of` fails and trading is refused.
- The old `pulse_evm.pools` held 1,066 pools in total, so the rule rarely tripped there.
- This is behaviour, not a SQL fault. It is outside this task. Proposed for the owner: choose the pools to offer (by liquidity or recent volume) in the statement, instead of failing on a count.

### 6.2 What review findings F10 and F11 asked

| Finding | Asked | Result |
|---|---|---|
| F10 | Run T1, P3, K1, P2 and P1 exactly as written | Done. All 5 pass on all four tokens. 2 to 6 ms warm, 1 to 6 parts, about 1,000 to 2,600 rows read. Output columns have the names the parser reads (`curve_hex`, `quote_hex`, `as_of`, `fold_block`, `pool_hex`, `token_hex`, `c0_hex`, `c1_hex`, `hooks_hex`). |
| F11 | Run the `ChStore` statements and measure | Done for an empty `token_meta`. 11 statements pass. Three read the whole `tokens` table (S7, S8, S9). |

Still not done for F10: a test of `RobinhoodTokenDirectory` itself (a missing state row, a failed head read, no checkpoint). That needs code, which is out of scope here.

### 6.3 Smaller observations

- `checkpoints` still had its 30-day TTL until this task applied 0002. Its rows were written on 2026-11-24, so none was lost.
- The trading path's staleness rule would refuse every listing on this database: the fold's checkpoint is block 120,632,619 and the chain is far ahead. Expected, the data is stale.
- K1 reads all 5,988 rows of `checkpoints` (one granule) in 2 ms. The table also holds the backfill lanes.
- The design catalogue selects raw `FixedString` columns. Their JSON is not valid UTF-8. The Rust code selects `hex(...)` everywhere, so it is not affected.

## 7. Step 4: are the answers right

Sample: the 4 test tokens, plus 8 tokens with at least one trade, 4 with at least 1,000 and 4 with at least 50,000, each group in the fixed order of `cityHash64(token)`. List: `sanity/sample.tsv`. Every check: `sanity/checks.tsv`.

| Check | Tokens that agree | Differ |
|---|---|---|
| `token_state` trades, buys, sells against a recount of `trades` | 20 | 0 |
| Last trade block and time | 20 | 0 |
| Last price (in the token's primary quote) | 20 | 0 |
| Dollar volume (relative difference under 1e-6) | 20 | 0 |
| Quote volume (primary quote) | 20 | 0 |
| All-time-high price | 20 | 0 |
| No trade key (block, log index) twice | 20 | 0 |
| Tape (the API's own TP1 text): strictly newest first by block and log index | 20 | 0 |
| Tape starts at the token's newest trade | 20 | 0 |
| `candles_1m`: trades, buys, dollar volume add up to `trades` | 20 | 0 |
| `candles_1h`: the same | 20 | 0 |
| `token_trader_stats`: buys and sells add up | 20 | 0 |

Two things the recount showed, neither a difference:

- For a token traded against several quote assets, `last_price_raw` and `volume_quote_raw` are those of the primary quote only. Example: the busiest token's state says 1,889,652,927,897,742 raw units, the sum over all four quotes is 229,319,405,429,080,643,990,386. Adding raw amounts of different assets would be meaningless, so the state is right.
- The busiest token's all-time high is 3.4e38 in raw price. That is one trade's price, real or an artefact of a tiny amount. It is the kind of value "v4 price" in the known-stale list covers.

Not checked here: holders, liquidity, cohorts and the trader on routed trades. The brief names them as known stale.

## 8. Step 5: the old lane, read only

`pulse_evm` was only read. Files: `oldlane/`.

### 8.1 What the old lane covers

| Item | Value |
|---|---|
| `pulse_evm.trades` rows | 8,309,413 |
| Distinct keys (token, block, log index) | 8,292,024 (17,389 rows are unmerged copies) |
| Block range A | 57,814,698 to 65,149,874 (2026-09-08 to 2026-09-17, 10 days) |
| Block range B | 107,453,284 to 107,974,511 (2026-11-06, part of one day) |
| Tokens | 143,427 |
| Venues | `pons` 8,305,440 rows, `uniswap` 2,750, `unknown` 1,132, `doppler` 57, `pons-v2` 33, `pangea` 1 |

`robinhood.trades` covers the whole chain, so the overlap is ranges A and B.

### 8.2 Key parity

| | Range A | Range B | Both |
|---|---|---|---|
| Old keys | 8,268,566 | 23,458 | 8,292,024 |
| In both lanes | 8,268,566 | 23,458 | 8,292,024 |
| **Only in the old lane** | **0** | **0** | **0** |
| New lane trades in the range | 46,006,040 | 734,726 | 46,740,766 |
| Only in the new lane | 37,737,474 | 711,268 | 38,448,742 |

Every trade the old lane has is in the new lane under the same key.

### 8.3 Kinds of difference

**A. Trades only the new lane has (38,448,742).** By venue: `oldlane/new_only_by_venue.tsv`.

| Kind | Range A | Range B | Label |
|---|---|---|---|
| Pool and portal trades (Uniswap v2, v3, v4, Doppler, Flap and others) on tokens the old lane does not have | 25,226,811 | 661,430 | Expected: the new lane's wider scope |
| Pool trades (v2, v3, v4) on tokens the old lane does have | 12,077,122 | 25,515 | Expected: the old lane kept one market per token |
| Pons curve trades on tokens the old lane does have | 245,226 | 1,755 | A gap in the OLD lane. 104,234 of them are on 2026-09-08 below the old lane's backfill floor (block 58,092,878). `oldlane/new_only_curve_by_day.tsv` |
| Pons curve trades on tokens the old lane does not have | 188,315 | 22,568 | A gap in the OLD lane |

**B. Fields of the 8,292,024 trades in both lanes.** `oldlane/matched_fields_total.tsv`.

| Field | Equal | Different | Kind of difference | Label |
|---|---|---|---|---|
| Side | 8,292,024 | 0 | | |
| Transaction hash | 8,292,024 | 0 | | |
| Block time | 8,292,024 | 0 | | |
| Token amount | 8,292,024 | 0 | | |
| Quote asset | 8,292,024 | 0 | | |
| Quote amount | 4,432,466 | 3,859,558 | In all 3,859,558 the old value equals the new value minus fee minus tax. All are Pons curve sells. The old lane stores a sell net, the new lane gross. | A convention, by design (`token_trader_stats` subtracts fee and tax for sells). Not a bug. |
| Trader | 7,233,936 | 1,058,088 | New is the transaction sender: 744,470. Old is the transaction sender: 199,918. Neither: 113,700. | EXPECTED: "trader on routed trades" is in the brief's known-stale list. |
| Fee, where both lanes know it | 6,731,745 | 0 | | |
| Fee known | | 1,556,306 | Known only in the new lane. 3,973 known in neither (all v4 pool trades). | The new lane knows more. |
| Venue name | | 8,288,051 | Old `pons` is new `pons-v2`. The other names are equal. | A rename. |
| Dollar value | | not compared | The old lane's `value_usd_e6` is 0 on all 8,292,024 rows of this test database. The new lane has no rate on 42,244 of them. | Cannot be compared here. |

No new bug was found in this comparison.

## 9. What is still not measured

- The enrichment statements, search (S1) and names (B2, S2) against a filled `token_meta`.
- Cohort statements (CM1, `fetch_members`) and marks for real cohort members: `cohort_members` is empty.
- The 40 statement sites of section 4 that were not run.
- Any statement under concurrent load. Every run here was alone on the server.
- The time to carry and parse the whole-registry answers in the fold (K7, K8). Only the server side was measured.
- The same reads after the planned rebuild. The state reads (S2, S5) were measured while `token_state` held every row twice (the 0007 back-fill).

## 10. What this task wrote

| Where | What |
|---|---|
| Database `robinhood` | Migrations 0002, 0003, 0005, 0006, 0007, 0008, 0009. Nothing else. |
| `system.query_log` | `SYSTEM FLUSH LOGS`, as the brief asks. |
| Any other database | Nothing. `pulse_evm` was only read. |
| Dropped, truncated, deleted | Nothing. The only removal is the `checkpoints` TTL definition, which is migration 0002. |
| Kubernetes | Only `kubectl -n ft-1 exec clickhouse-evm-0 -- clickhouse-client`. |

Checked on the server at the end: since its start, `system.query_log` holds 23 finished statements that are not reads (19 `ALTER`, 3 `INSERT`, 1 `CREATE`), all on `robinhood`, and 12 `SYSTEM FLUSH LOGS`. Nothing else. 0 of this task's queries ended in an exception.
