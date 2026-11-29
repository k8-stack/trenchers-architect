# FIX9: the 13 slow statements of Q01, on the rebuilt database

Date: 2026-11-25. Database: ft-1 `clickhouse-evm-0`, `robinhood` (403,945,469 trades, 2,214,008 tokens,
180.8 M balance rows), 4 vCPU node, live indexer writing. Code: branch `hood/FIX9` from `feat/hood-v3` (824da1d18d).

## 1. In short

- 5 statements got cheaper, with the same rows (section 4): D2 (user path), fold `fetch_states`,
  fold `fetch_ledgers` (memory), enrichment discovery, enrichment backlog (memory).
- 2 are no longer slow on the rebuilt database: the board B1 (S1) and the boot active set K2 (S12),
  42 to 48 ms. Q01 measured them during the 0007 back-fill, with 10 times the rows.
- S8 (`pending_curves`) was already fixed in code before this task (keys first, no subquery over
  `tokens`): 5 ms.
- 5 are left as they are, with the reason (section 3): top traders TT1 (S3), chart marks M1 (S4),
  boot registry reads K7 and K8 (S10, S11), audit recount K5 (S13).
- No migration. The one structure measured (a trader-ordered projection on `trades` for M1) halves
  M1 but costs about two thirds of the `trades` disk (section 3, S4). Not proposed.

## 2. How it was measured

- Each statement ran twice, `FORMAT Null`, `use_query_cache = 0`, tagged with `log_comment`. The table
  shows the second (warm) run, read from `system.query_log` (`query_duration_ms`, `read_rows`,
  `read_bytes`, `memory_usage`, `ProfileEvents['SelectedParts']`, `['SelectedMarks']`, `result_rows`).
- The statements are the code's own text (`read_v3.rs`, `foldv3/fold.rs`, `foldv3/enrich.rs`) with
  `robinhood.` added, and `STATE_SELECT` read out of `foldv3/state.rs`.
- Parameters, picked on the rebuilt data:
  - busiest token `0xd0601ce1...` (7,030,723 trades), quote `0x5fc5360d...`;
  - median token `0x000027a3...` (7 trades); 99th percentile token `0x00228054...` (3,204 trades);
  - D2: the newest 100 launches of the creator with the most launches (`0x5be0405d...`);
  - M1: the busiest token's most active trader plus its first 20 early buyers, 1,000 one-day buckets;
  - fold reads: the 1,000 (states) and 200 (ledgers) most recently active board tokens.
- Two full passes were run ("before" and "final"). Times move between runs on this shared node
  (the live indexer writes all the time); both are given where they differ.
- Scripts (not committed): `/tmp/fix9/bench.py`, `fix9_new.py`, `verify.py`, `mkparams.py`.
- Memory limit 2 GB on every query. No write to `robinhood` or `pulse_evm`.

## 3. Before and after, all 13

Warm ms, rows read, bytes read, server memory. "Before" is the code on `feat/hood-v3`. Two runs
where they differ.

| # | Statement (file) | Path | Before | After | Change |
|---|---|---|---|---|---|
| S1 | B1 `board_sql` (`read_v3.rs:562`) | user | 42 to 45 ms, 40,029 to 46,265 rows, 23 to 27 MiB, 34 to 38 MiB mem | same | None needed. Q01's 100 to 118 ms was the 0007 back-fill state (421,327 board rows); the board holds about 36,000 rows now. |
| S2 | D2 `states_sql`, 100 tokens (`read_v3.rs:908`) | user | 133 to 153 ms, 32,914 rows, 8.63 MiB, 16.2 MiB mem | **30 to 36 ms**, 33,217 rows, 1.57 to 2.12 MiB, 0.18 MiB mem | Read only the 9 columns a dev tokens row uses (`DEV_STATE_SELECT`, parser `dev_state_of`). |
| S3 | TT1 `top_traders_sql`, busiest token, limit 200 (`read_v3.rs:787`) | user | 110 ms, 671,744 rows, 145.6 MiB, 128 MiB mem | not changed | 293 k traders of one token are aggregated and ranked; the read is already one key range. Route cache 5 s. See section 5. |
| S4 | M1 `marks_sql`, busiest token, 1-day buckets, 21 wallets (`read_v3.rs:2795`) | user | 229 to 241 ms, 3,637,935 rows, 397 MiB, 118 to 122 MiB mem | not changed | Measured and rejected: explicit `PREWHERE trader IN` (266 ms), no skip index (257 ms). A projection ordered by `(token, trader, block_time)` measured in `rh_scratch` on a copy of the busiest token (7.03 M rows): 234 ms to 115 ms, rows 3.62 M to 222 k, but the projection was 329 MiB on a 497 MiB table (66 percent more disk; about 18 GiB on the full table, ESTIMATE by ratio). Not proposed. 5 to 10 ms for other tokens and for 60 s buckets (Q01). Cache 10 s plus a per-window gate. |
| S5 | fold `fetch_states`, 1,000 tokens (`fold.rs:1043`) | fold | 384 to 422 ms (Q01: 951 ms), 249,416 rows, 82 MiB, 37 MiB mem | **94 to 96 ms**, 498,918 rows, 12.9 MiB, 18.9 MiB mem | Keys first: `AND (token, version) IN (SELECT token, max(version) ... GROUP BY token)`, which runs as PREWHERE on two narrow columns. |
| S6 | fold `fetch_ledgers`, 200 tokens (`fold.rs:1074`) | fold | 980 to 1,516 ms, 7,298,112 rows, 494 MiB, **1.01 to 1.07 GiB mem**, 2,335,093 rows out | 877 to 926 ms, same rows read, **327 MiB mem** | `SETTINGS optimize_aggregation_in_order = 1`: the group key is the sort key, so no hash table of every holder. Batch sizing by holders (Q01) not done (section 5). |
| S7 | enrich discovery, `tokens` half (`enrich.rs:1162`) | enrich | 201 to 306 ms, 2,222,599 rows, 59 MiB, 297 to 302 MiB mem | **74 to 77 ms**, same rows read, 113 to 116 MiB mem | `ORDER BY launch_block DESC, token LIMIT 1 BY token LIMIT n` instead of `GROUP BY token ORDER BY max(launch_block) DESC`. The board half: 9 to 10 ms, not changed. Already limited to once per `discover_every` in code. |
| S8 | enrich `pending_curves` keys (`enrich.rs:1380`) | enrich | 5 ms, 9,149 rows | not changed | Already fixed in code before this task (keys first, Pons check on rows by key). Q01 measured the older subquery. |
| S9 | enrich `backlog` (`enrich.rs:1488`) | enrich | 159 to 201 ms, 2,231,748 rows, 43 MiB, **329 MiB mem** | 184 to 191 ms, same rows read, **106 to 139 MiB mem** | `count()` over `GROUP BY token` with `optimize_aggregation_in_order` instead of `uniqExact`. A memory fix only; time is about the same. Runs every 5 minutes. |
| S10 | boot K7 token registry, `tokens FINAL` (`fold.rs:944`) | boot | 180 to 194 ms, 2,216,425 rows, 237 MiB, 60 to 63 MiB mem | not changed | Whole table once per start, streamed (`query_each`). Acceptable. |
| S11 | boot K8 pool registry, `pools FINAL ORDER BY init_block` (`fold.rs:958`) | boot | 597 to 654 ms, 1,776,366 rows, 261 MiB, 433 to 434 MiB mem | not changed | Whole table once per start. The creation-order sort is needed (first pool is the main market). Acceptable at boot. |
| S12 | boot K2 active set (`fold.rs:972`) | boot | 41 to 48 ms, 39,962 rows, 23 MiB | same | None needed. Same cause as S1. |
| S13 | K5 audit recount, busiest token (`queries.py`) | audit | 303 to 312 ms, 7,036,395 rows, 544 MiB, 95 KiB mem | not changed | All trades of one token by design; a low-rate sampler, not in the service code. |

## 4. Same rows: old statement against new

Each pair ran back to back; the check is `count()` and `sum(cityHash64(*))` over the answer
(`cityHash64(groupArray(cityHash64(*)))` where order matters). All 14 pairs: SAME.

| Pair | Tokens | Rows | Result |
|---|---|---|---|
| S2 D2 narrow (the 9 columns from the old full-row read vs the new read) | median, 99th, busiest, one each | 1, 1, 1 | SAME |
| S2 D2 narrow | 100 dev tokens | 100 | SAME |
| S5 `fetch_states` | median, 99th, busiest, one each | 1, 1, 1 | SAME |
| S5 `fetch_states` | 100 dev tokens plus 900 active | 1,000 | SAME |
| S6 `fetch_ledgers` | median, 99th, busiest, one each | 8, 47, 198,366 | SAME |
| S6 `fetch_ledgers` | 200 active | 2,335,311 | SAME |
| S7 discovery, `tokens` half, ordered | whole registry | 5,000 | SAME (same order) |
| S9 backlog unresolved count | whole registry | 1 | SAME |

For D2 the code also has a unit test that a dev tokens row built from the narrow row equals one built
from the whole state row (`should_build_the_same_dev_token_row_from_the_narrow_state_read`).

## 5. Not done, and what would do it

- **S3 top traders.** Faster only with a ranked copy per token (a summary table kept by the fold).
  Not worth it at 110 ms for the single busiest token, 8 to 14 ms for the others, behind a 5 s cache.
- **S4 marks.** Options: (a) the projection above, too much disk for a 2 times gain; (b) bound the
  window in seconds as Q01 proposed, which drops marks older than the bound on daily charts (a
  product decision, not made here).
- **S6 batch sizing.** Size the ledger batch by `token_state.holders` instead of 200 tokens, so one
  batch never holds several large tokens. Fold logic change, not a statement rewrite.
- **S10, S11.** Reading the registries without `FINAL` would need proof that no duplicate rows exist;
  boot only, left alone.

## 6. Code changed

- `crates/st-indexerd-evm/src/read_v3.rs`: `DEV_STATE_SELECT`, `dev_state_of`, `states_sql` (D2).
- `crates/st-indexerd-evm/src/foldv3/fold.rs`: `fetch_states_sql`, `fetch_ledgers_sql`.
- `crates/st-indexerd-evm/src/foldv3/enrich.rs`: `discover_rest_sql`, `BACKLOG_SQL`.
- Unit tests in all three files. Docs: `st-indexerd-evm.md`, `robinhood-v3/06`, `09`, `10`.
- `evidence/phase4/queries/queries.py`: D2 now lists the code's nine columns.
- Scratch: `rh_scratch` was created for the S4 projection test and dropped (checked: 0 databases named
  `rh_scratch` left).
