# ROBINHOOD LESSONS

| Field | Value |
|---|---|
| Purpose | Every concrete lesson of the Robinhood program, with the rule it produced and whether the current code implements it |
| Summary | 18 lessons of PROMPT.md section 4 plus 27 more, each with evidence path and a code check on `origin/feat/hood-v3` (tip `e323b7d64e`). each is marked YES, PARTLY, OPEN or N/A (process); 16 open items are listed in section 6 |
| Status | COMPLETE for step zero (code verified by reading and `git grep`; nothing was compiled or run by me) |
| Owner session | main orchestrator (step zero agent) |
| Last updated | 2026-11-25 |
| Sources | `/home/anand/TrenchersAI/architect/robinhood-schema-design/` (playbook, reviews, RESULTS.md, review/, orchestration/); code via `git show origin/feat/hood-v3:<path>` |
| Open questions | Do the Base RPCs allow `eth_getBlockReceipts` at Base volume? Does Base need 1-block windows (section 6)? |
| Next actions | Use TRANSFERABILITY_MATRIX.md to turn each lesson into a Base task; measure the numbers listed there before any design |

Paths are relative to the Robinhood design folder unless they start with `crates/`, `migrations/`, `scripts/`, `k8s/`, `.github/` (those are on `origin/feat/hood-v3`). Labels: MEASURED, ESTIMATE, CODE (I read the line), CLAIMED (a report says so, I did not check).

## 1. The answer first

| Rank | Lesson for Base | One line |
|---:|---|---|
| 1 | L1, L2, L3 | Sort by the filter of the readers, count parts times granules, one owner per fact. Robinhood: token-first, month partitions, 24 tables, 72.9 bytes a trade |
| 2 | L4, L29 | Every insert needs a token, every table including view targets needs a dedup window, and the token must name the window end |
| 3 | L10, L23, L24 | Keep raw data and pass every raw input to every reader. Robinhood lost pool names because readers dropped inputs the archive had |
| 4 | L12, L20 | Raw in ClickHouse made rebuilds fast but its load took 4 runs and 2 h 43 min; plan memory and sort keys for it |
| 5 | L14, L43 | The real ClickHouse CI job must gate. Branch protection is still off (`gh api` says `protected: false`) |
| 6 | L15, L30, L31 | RPC limits, window size and finality are chain facts. Robinhood is 10 blocks a second; Base is about 2 s. Do not copy 20 block windows |
| 7 | L17, L44 | Agents miss things. Three reviews found 1 critical, 5 high (4 in review 1, 1 in review 3) and dozens of medium defects after green builds |

## 2. The 18 lessons of PROMPT.md section 4

| # | What happened | Evidence | Rule it produced | In current code? |
|---|---|---|---|---|
| L1 | Solana trades sorted by slot, read by token (91.7 percent of bytes). Robinhood designed all 24 tables from a table of 25 read patterns (20 filter by token, 0 by block) | playbook 4.2, 4.3, 6.3; `04e`; `queries.py` | List every read first (filter, order, rows, frequency, freshness). Derive keys from it. Never quote the "1,100 times" figure; validated range 41 to 158 times | YES. `migrations/clickhouse-robinhood/0001_init.sql:226` `ORDER BY (token, block_number, log_index)`, `:224` `PARTITION BY toYYYYMM(block_time)`, `:227` granule 512 |
| L2 | Read cost = parts holding the key x rows per granule + own rows. Solana lookups read 61,105 rows to return 1. Robinhood: 51 parts gave 22 ms on the busiest token, 15 parts gave 12 ms after merging closed months (770 s for about 26 GiB, MEASURED) | playbook 4.5, 9.3, 14.4; `RESULTS.md` section 2 (merge 12 min) | Granule 256 for point state, 512 trades, 1,024 aggregates, 8,192 raw. Month partitions, merge closed months to one part. Record parts selected beside every benchmark | PARTLY. DDL has the granules (`0001_init.sql:90,104,131,156,227,381,411`). The month merge is a manual `OPTIMIZE ... PARTITION` loop in `evidence/rebuild-from-raw-2026-11-25/run_rebuild.sh`; the monthly job is parked (MASTER-TRACKER section 5) |
| L3 | Solana: 17 views on each trade insert wrote 3.9 extra rows per trade; 13 facts in 5 to 12 stores disagreed 3 to 9 percent. Robinhood: 6 views (3 plain copies, 3 aggregates); trade count equals 403,897,664 in `trades`, `candles_1m`, `candles_1h`, `token_trader_stats` | playbook 4.7, 4.10, 6.5; `03b`; `RESULTS.md` section 3 | One owner and one writer per fact. A copy is another sort order of the same rows or an aggregate, filled by a view. Add a copy only with a benchmark. A (token, trader) copy was rejected (D-8) | YES. `0001_init.sql:564-640` six views. Wallet copies not built. A projection for marks tested and rejected: 329 MiB on a 497 MiB table (FIX9 S4) |
| L4 | Test T1: a retried insert was dropped in `trades` but counted twice in 3 view targets until each target had its own window. Later the window was missing on 4 more tables (D1, F19), `token_meta`, cohort and 3 copy tables | playbook 12.3; `05` section 3; REVIEW-1 F19; `migrations/.../0002,0010,0011` | `insert_deduplication_token` on every insert, `non_replicated_deduplication_window = 10000` on every written table including view targets, `deduplicate_blocks_in_dependent_materialized_views = 1` | YES for 21 of 24 tables. `ch.rs:322-323` sets both settings; `window.rs:37` token `<table>:<start>-<end>:<epoch>`. Not covered: `quote_assets` (migration seed) and `archive_exports` (export script) have no window. Tested on 25.3 only, never on 24.8 or replicated tables |
| L5 | Token state rows carry `as_of_block` and `as_of_log_index`; first header after restart is checked against the stored hash. The sequential replay wrote an all-zero hash and the live fold halted (D3) | playbook D-2, 12.5; E2E audit D3; `restart_test.txt` | State is its own checkpoint. Checkpoints carry the real hash. Hand-over script writes the archive's hash | YES. `0001_init.sql:254-255`; `state.rs:249` `(block, log_index) > (as_of_block, as_of_log_index)`; `run.rs:271-300` parent hash check; `scripts/hood/backfill_finish.sh:36-48` real hash; harness test `live_takes_over_from_a_checkpoint_written_by_replay` (REVIEW-2 section 2). Hard kill test: resumed, 0 duplicates, 364 of 364 blocks contiguous (`restart_test.txt`) |
| L6 | Normal runs proved nothing: the kill test could not see physical duplicates (F07), the mock node reverted every `eth_call` so the rate path never ran (F06), the rows test failed at line 758 for days (F08) | REVIEW-1 F06, F07, F08; REVIEW-2 section 2 | Test retries, kills, double kills, window-size change, reorg depth 1 and 20, one-venue correction, on a real server, compare `count()` without FINAL | PARTLY. 21 tests, 16 on ClickHouse (`tests/fold_clickhouse.rs`). Not run: deep reorg (5,000 blocks), kill between specific inserts as own case, large insert above block size (F37), a real WETH/USDG pool in kill fixtures (F06 still open) |
| L7 | Old code stored 0 for missing dollars, reserves, receipts; Robinhood added `liquidity_known`, `sniper_known`, `bundler_known`, `insider_known`, `fee_known`, `decimals_known`, `receipt_known`, `input_known`, `total_log_count_known` | `04d`; `0001_init.sql` token_state; `0002:receipt_known`, `0004` | Unknown is a flag, never a zero. No Nullable | YES. `0001_init.sql` (token_state `*_known`), `0002`, `0004`, `0009`. RESULTS check: no row with `liquidity_known = 0` carries a value. Gap: for v3 and v4 the reserve columns hold non zero virtual reserves while the flag is 0 (REVIEW-1 T06d note); every reader must test the flag |
| L8 | Trader meant 3 things. Rule: venue beneficiary unless known router, then tx sender. 3 routers at first, 16 after FIX8 (12 relays covering 12,194,598 rows) | `04d` 4.1; FIX8; REVIEW-1 F16 | Store `trader` and `tx_from`; versioned router list in code; counter for "recipient is tx `to`, not sender" | YES. `meaning.rs:37` `ROUTER_LIST_VERSION = 3`, `:42` `KNOWN_ROUTERS` 16 entries, `:102` `trader_of`; `fold.rs:656` `is_unlisted_relay`. Historic trades still carry old traders: `correct.rs` cannot fix backfilled history (FIX8 "Limit") |
| L9 | 1 percent of Pons curve trades had no dollar price (240,124); causes: 30 community tokens as quote, plus cbBTC and CRCL before their first rate | FIX7 | Verified quote list, per-minute USD book (median of pool mid prices, USDG = 1.00), one hop through the quote token's own USD price, unpriced stays unknown (`usd_source = 'none'`) | YES. `quotes.rs:484` `TokenUsd`; fix merged PR 4986. Not applied to history until the rebuild from raw (stage 16.7 open). Live push does not use it (FIX7 follow-up) |
| L10 | v1 archive: all transactions, selected logs, no calldata. D2 decided "everything". Raw v2 capture added `input`, `total_log_count`, `gas_limit` | `evidence/phase6/raw-archive-provenance-and-infra.md`; `0004_raw_v2.sql` | Keep blocks, transactions, all logs, calldata, receipts so derived data rebuilds without the chain | PARTLY. Columns exist (`0004`). `ST_EVM_FOLD_RAW_ALL_LOGS` defaults to false (`config.rs:356`) and is on only in the test manifest (`evm-lane.yaml:449`). Receipts off by default (D3) so `receipt_known = 0`. Export to Blob (FIX10, PR 4987) never run against Blob |
| L11 | Parallel backfill of 121 folders: balances 11 min, registry plus trades 1 h 22 min with 6 workers, state 16 min, merge 12 min, about 2 h 05 min. Sequential replay would take about 15 h (ESTIMATE) | `RESULTS.md` section 2; playbook 14.6 | Split by what needs order: balances by SQL, registry and prices pre-pass, stateless trade workers, state builders, hand-over checkpoint | YES. `scripts/hood/backfill_parallel.sh` (B2, A1, A2, B1, then state); `backfill_finish.sh`. Cost: cohorts and v3 and v4 liquidity are not built for history (unknown until next swap, `RESULTS.md`) |
| L12 | Decision D9: raw in `robinhood_raw`. Load of 372 folders took 09:49 to 12:32 UTC (2 h 43 min), 204.09 GiB, needed 4 runs (6, 0, 58, 4 failed folders). First rebuild from it: balances 10 to 122 s per folder, then ClickHouse queries cancelled and `kubectl exec` exited 138; a re-key copy (`rekey.sh`) was started | `evidence/raw-load-2026-11-25/`; `evidence/rebuild-from-raw-2026-11-25/` | Raw inside ClickHouse speeds rebuilds, but size raw tables for range reads and cap memory. Blob stays the permanent copy | PARTLY and UNFINISHED. `HOOD_RAW_SOURCE=clickhouse` exists (FIX15, `scripts/hood/_common.sh` `raw_ch`). The raw table DDL is in no repo file. Rebuild from raw has not completed (timeline.txt shows only the start line) |
| L13 | Live path decodes the socket log and publishes in the same step, trader `pending` then updated, reconcile after commit, never wait for ClickHouse. Measured 50 minutes: socket to Redis 0.26 ms mean, 0 frames dropped. Stopped by QuickNode's daily limit (my own observer used a second subscription) | S01; `11-live-path.md`; `RESULTS.md` section 6; `live.rs` header lines 1-60 | Separate live and durable paths; frame never waits; missing trader never blocks | YES in code (`live.rs`: no DB client, no timer, tested by a source-reading test). NOT proven: 6-hour reliability, frames against rows, Redis outage, socket drop recovery (T11m pending). Off by default (`ST_EVM_FOLD_LIVE`) |
| L14 | The only ClickHouse workflow was red on all 4 runs and gated nothing (F02). Task CI skipped the ClickHouse tests | REVIEW-1 F02; REVIEW-2 section 3; `12-clickhouse-ci-gate.md` | Green = Task CI and the ClickHouse workflow on the same commit; no `paths:` filter; one run per commit; verdict script refuses an empty run | PARTLY. `.github/workflows/hood-fold-clickhouse.yml:47` runs on every push to `robinhood` and `feat/hood-v3`; `scripts/ci/hood-fold-verdict.py`; tip run 45589825852 success. Branch protection `false` (MEASURED 2026-11-25 with `gh api`). A unit test added by T03 broke Task CI and reached the branch because the workflow ran only the integration test file (N1, N4) |
| L15 | Public RPC answered 429 to most calls; QuickNode caps 15 calls a second counting each batch item and refused a 20-block all-logs window (HTTP 413); daily request limit hit at about 06:30 IST | `RESULTS.md` section 5; FIX4 and FIX5 briefs | Rate-limit every client; `ST_EVM_RPC_MAX_RPS` and `ST_EVM_FOLD_RPC_BATCH`; treat "request limit reached" as throttling. Caps add up per provider key (R3-4) | YES. `config.rs:420-429`; `http_rpc.rs:197` `with_limits`. Limit is per client, not per process (R3-4, accepted) |
| L16 | Liveness probe on `/healthz` restarted a halted pod in a loop (D5) | E2E audit D5; `health.rs:60,103-105` | Liveness `/livez` always 200; readiness `/readyz` 503 on halt or stall | YES. `evm-lane.yaml:488` `httpGet /livez` on port 8792 for the fold |
| L17 | Review 1: 1 critical, 4 high, 12 medium, 20 low after a green Task CI. Review 2: blockers fixed, new N1 to N5. Review 3 (FIX11): 1 high (R3-1), 2 medium, 3 low | `review/REVIEW-*.md` | Independent review after every merge batch; read the log of the first run of any new workflow | N/A (process). Review 3 covered only X01 to X04, FIX4 to FIX6; T03, T07a, T09b, T09c, T11a were never read line by line (REVIEW-2 section 8, triage N-18 parked) |
| L18 | A `count()` answered from the index produced the false "1,100 times". Q01 ran 300 statement and token combinations, 900 runs; FIX9 measured before and after for 13 slow statements | playbook 4.3, 13; `Q01`; `FIX9` | Benchmark each read at median, p99, p99.9 and busiest key, cold and warm, rows, bytes, parts, memory. Use an aggregate that must read rows | PARTLY. Harness is real (`evidence/phase6/q01/tools/`). Not done: concurrent reads, reads while writing, days of live merges (playbook section 20) |

## 3. Defects D1 to D13 of the end-to-end audit, status at the tip

| # | Defect (audit, commit `86252d654c`) | Fixed by | Verified at tip |
|---|---|---|---|
| D1 | No dedup window on 5 tables | `0002`, `0010`, `0011` | CODE, harness test 1 |
| D2 | Crash between inserts loses launch events | T01 | harness kill tests (REVIEW-2) |
| D3 | Replay writes zero hash, live halts | T01 (`replay.rs`, `run.rs:91-106`) | harness test 9 |
| D4 | Reorg: detect and halt only | T07a: hash ring, fork walk, repair, `correct.rs` | harness test 12 (depth 1 and 20) |
| D5 | Liveness on `/healthz` | `health.rs` | `evm-lane.yaml:488` |
| D6 | Fabricated receipt fields | `receipt_known` | `fetch.rs:126-137,197` |
| D7 | Boot read of `balances` | `settle_window_in_doubt` point read | `run.rs:570` |
| D8 | State thrown away on any error, fixed 2 s loop | back-off and stop (F22) | REVIEW-1 table; "slow retry for connection errors" asked in X01, CLAIMED |
| D9 | Registry memory unbounded (6.7 GiB MEASURED) | streamed boot read only | OPEN. `fold.rs:942-966` still loads every token and pool; `evm-lane.yaml:478` limit is `3Gi` for `evm-fold`; the backfill Job limit is 12Gi |
| D10 | Hash ring never read | HashRing | `run.rs:37` |
| D11 | No writer guard | `lease.rs` | harness test 11 |
| D12 | No metrics | `metrics.rs` (16 series) | REVIEW-1 T02 |
| D13 | `checkpoints` TTL 30 days | `0002` | CODE; `ingest_log` TTL removed by `0011` |

## 4. Review findings F01 to F37, R3-1 to R3-6, N1 to N5

| Id | Sev | What happened | Rule | Implemented now |
|---|---|---|---|---|
| F01 | critical | Flap `PairCreated` came before `TokenCreated` in one tx; token registered as `uniswap-v2` and launch dropped | A launch in the same tx replaces a first-pool registration | FIXED (R01, `fold.rs` `first_pool_in_tx`, `replace_first_pool`; 398,470 Flap tokens, 0 without launch) |
| F02 | high | ClickHouse workflow red, gated nothing | Make it a gate | FIXED in workflow and master; NOT enforced by GitHub |
| F03 | high | Historic v4 pools named by hook only (about 10.5 percent misnamed, ESTIMATE) | Pass tx `to` and launcher logs to replay and backfill | OPEN: `replay.rs:283`, `backfill.rs:418` |
| F04, F05, F12 | high, high, medium | Enrichment wrote a terminal unknown row after node errors or an empty answer from a lagging node, or at a historic block | Never make a transport or node-state error terminal; vouch for an empty answer by head and `eth_getCode` | FIXED (R02: `enrich.rs:492` `classify`, `gave_up` rows selected again). Gap: behind a load balancer head and code can come from another node |
| F06 | medium | A rebooted fold seeded rates from a minute closed inside the retried window | Seed only from minutes before the window | FIXED in X01 (`fold.rs:1016`, `quotes.rs:231`). No kill fixture with a real rate pool yet |
| F07, F08 | medium | Kill test hid physical duplicates; rows test never passed | Compare `count()` without FINAL; read the whole run | FIXED (R03, 21 tests) |
| F09 | medium | `ingest_log` 14 day TTL while corrections read versions from it | No TTL on control tables a correction reads | FIXED `0011` |
| F10, F13 | medium | Trading path statements never run on a server; staleness rule | Run every statement on a server | PARTLY (X04 fixed per tracker; Q01 ran statements). `MAX_POOLS_READ = 8` still refuses tokens with more than 8 v4 pools (48.7 percent of trades by Q01) `adapters.rs:48,508` |
| F11 | medium | Enrichment scans of 2.2 M tokens every 15 s | Keys first, rows second | FIXED in FIX9 (discovery 201 to 306 ms down to 74 to 77 ms) |
| F14 | medium | Pool contracts counted as holders and insiders | Exclude v2 pair and v3 pool addresses | FIXED (`fold.rs:789` `excluded_addrs(info, hooks, pools)`) |
| F15 | medium | Insert token named only the window start | Token names start and end | FIXED (`window.rs:37`) but created R3-1 |
| F16 | medium | Unlisted relay recorded as trader | Router list grows from data | FIXED partly: 16 routers; 7 bot contracts left as traders (FIX8) |
| F17, F18 | medium, low | Boot and run main-market rule differed; `DECODER_VERSION` never raised | Pin decoder version to a fingerprint of output | FIXED (`fold.rs:102` = 2; test `the_decoder_version_names_the_decoder_output`) |
| F19 to F37 | low | dedup on cohort table, hand-listed migration files in a test, `0007` back-fill on every deploy, no alert on stall, rate seed, fault hook in prod binary, metric gaps, scrape annotations, truncating `decimals`, `token_meta` window, `usd_method` unused, seed guard, 4 trading points, no delist marker, stale repo docs, generator outside git, large insert | per finding | F19, F24, F26 (cfg gated), F29, F30 table setting FIXED; F20, F21, F27, F28, F31 to F37 OPEN or unchecked at tip |
| R3-1 | high | Window end in token turned a lost-rows case into duplicated rows for a half written window of another size | Refuse to continue when `blocks` holds part of the window under another end | FIXED FIX13 (`run.rs:538` `half_written_window`, live mode only; replay does not run it) |
| R3-2, R3-3 | medium | Correction in-doubt token used clipped end; first FIX4 image over FIX3 data changes token format | Compute token from the live window end; deploy only after a graceful stop | R3-2 FIXED by FIX13; R3-3 is a deploy note in `06-evm-fold-milestone-1.md` |
| R3-4 to R3-6 | low | Limiter per client; poisoned mutex; clock-based `ver` for `token_meta` | Accepted | ACCEPTED |
| N1 | high | T03 unit test required the PoolManager both in and not in the archive list; Task CI red | Run unit tests in the ClickHouse workflow's PR gate too | FIXED (green_sha = tip) |

## 5. More lessons (L19 onward)

| # | What happened | Evidence | Rule | In code now |
|---|---|---|---|---|
| L19 | Counting events from the archive before the load found 248,724,654 v3 swaps (about half of all swaps) with no decoder | playbook 6.8 | Count events by type from raw before any load | N/A (method). Done once |
| L20 | The ft-1 audit query `uniqExact(block_number, log_index)` over 403.9 M trades hit the 22.35 GiB limit twice; checks had to be run in 10 M block slices | `evidence/rebuild-2026-11-25/checks.txt` | Audit queries need external group by or slices | N/A |
| L21 | Two writers on one database would double sums | T07a; `11-lease-reorg-corrections.md` | Lease in `checkpoints` lane `writer_lease`, server clock, exclusive and shared | YES `lease.rs:357`. Caveat: ClickHouse has no compare and swap, so a claim is read, write, wait 1 s, read |
| L22 | After a decoder fix nobody could say which windows an older decoder wrote | `0003_versions.sql` | Store `selection_version`, `decoder_version`, `router_list_version` in `ingest_log` | YES. `fold.rs:102`, `select.rs:40`, `meaning.rs:37` |
| L23 | Historic pool names wrong because readers dropped inputs the archive had (F03 report) | `review/F03-historic-pool-naming.md` | Each reader must pass tx `to` and launcher logs; archive them in v2 | OPEN for history; live fold has them |
| L24 | Order of logs inside one tx mattered (pair created before launch) | F01 | Decode a tx's logs as a unit | YES (F01 fix) |
| L25 | Enrichment treats empty or failed RPC as terminal | F04, F05 | Terminal states need proof | FIXED |
| L26 | The generator `build_schema.py` and repo docs drifted from migrations (125 differing lines) | F35, F36 | Version generator with the branch; CI checks agreement | OPEN: generator still in the architect folder, outside git |
| L27 | Migration 0007 on a loaded database multiplied `token_board` rows 12 times (36,570 to 421,327) and the board read went 34 to 51 ms to 100 to 118 ms until a TTL merge 46 to 65 minutes later | Q01 section 3.3; F21 | Back-fills belong in a one-off job, not in a file applied on every deploy | PARTLY. `migrate.sh` skips 0007 when applied (`HOOD_REAPPLY_0007`); F21 in the migration itself unchanged |
| L28 | Finality was 25 to 27 minutes (MEASURED), the design doc said 14 to 16 | playbook 3.3 | Measure finality, block rate and reorg history on the chain; do not take a document's number | N/A. Base values unknown |
| L29 | Window size change after a partial write loses or doubles rows | F15, R3-1 | Refuse a window of another size when part of it exists | FIXED live; not replay |
| L30 | Robinhood blocks are 0.1 s; 20 block window is about 2 s; commit depth 8 blocks is 0.8 s | `config.rs:10`; playbook 11 | Window and depth are chain facts | Hard coded defaults (`DEFAULT_COMMIT_DEPTH = 8`; window 20) |
| L31 | Retry exactness: a pure function of the window is needed for token idempotency | F06, F24, F25 | Rate book and peg rows must be reproducible from rows before the window | FIXED mostly |
| L32 | Every capacity estimate was off by up to 4 times (bytes per trade 95 to 110 estimated, 72.9 measured; tokens with a page 0.3 to 1 M estimated, 2.21 M measured) | playbook 13.5 | Keep an estimate against measured table | N/A |
| L33 | A heavy audit query on production read 145.75 GiB and kept running after the client stopped | playbook 13.6 | System tables first, `EXPLAIN ESTIMATE`, read one part | N/A. Rule 1 of PROMPT section 2 already covers it |
| L34 | Statement text used by tests must be the text the code sends | Q01 `tools/statements.py` | Cut SQL out of the Rust source, fill `format!` holes, run it | Method exists |
| L35 | Registry, ledgers and state live in process memory; `fetch_ledgers` for 200 tokens used 1.01 to 1.07 GiB | D9; FIX9 S6 | Size batches by holders, not by tokens; stream | PARTLY (327 MiB after FIX9; batch sizing not done) |
| L36 | Trading path refuses busiest tokens (over 8 v4 pools) | Q01 6.1 | Eligibility rules must be tested against the distribution | OPEN |
| L37 | Unknown dollar rates older than 15 minutes are dropped, so dollars become unknown when the fold lags | REVIEW-1 T09a note; `read_v3.rs:566` | Show unknown and count it | YES, needs a metric |
| L38 | Do not TTL control tables that recovery reads | D13, F09 | `checkpoints` and `ingest_log` have no TTL | YES `0002`, `0011` |
| L39 | Replay and backfill use the same decoders and `commit_window` | REVIEW-3 "verified correct" | One decoder, several readers | YES (`commit.rs:67`) |
| L40 | Full rebuild from Blob took about 2 h 05 min and rebuilt an identical database (checks all equal) | `RESULTS.md` | Rebuild on every fix, compare with checks.txt | YES, repeatable |
| L41 | Own observer used the second QuickNode subscription and consumed the plan's daily limit | `RESULTS.md` section 5 | Count provider quota in tests; one subscription | Process lesson |
| L42 | A manual operator step (views created by hand) had no record whether it ran | 04a table | Views are part of the schema | YES (`0001_init.sql:564-640`) |
| L43 | CI workflow without `paths:` filter, one run per commit, proof that an empty run is refused | `12-clickhouse-ci-gate.md` | Gates must be observable per commit | YES (workflow) |
| L44 | Agents' status files were wrong or silent: T03 claimed all 39 identifiers in the archive list (false for PoolManager), T02 shipped a red workflow nobody read, FIX4 brief overwritten, 6 holes in `integ_build` (CLAIMED) | REVIEW-2 N1; `orchestration/briefs/FIX4.md` | The master verifies evidence itself; a task is done only on evidence | Process |
| L45 | Test harness fidelity: the mock node reverted every `eth_call`, so rate and enrichment paths did not run | F06, F10, F11 | Mock what the code calls | PARTLY |

## 6. Open items and defects the code has today (Base would inherit them)

| # | Item | Where |
|---|---|---|
| O1 | Historic pools are named by hook only; replay and backfill pass no transactions | `foldv3/replay.rs:283`, `backfill.rs:418` |
| O2 | The fold is hard-wired to Robinhood: no chain profile in `foldv3/`; default db `robinhood` (`config.rs:475`); Pons and Flap venues; PoolManager and 58 quote assets and 16 routers are Robinhood addresses | `foldv3/*`, `0005_quote_assets_seed.sql` |
| O3 | No L1 fee or L1 gas in any ClickHouse table; `blocks.l1_block_number` is 0 for archive rows (`backfill.rs:408`); `effective_gas_price` UInt64 | `0001_init.sql:7-22,25-46` |
| O4 | Whole registry in memory; `evm-fold` limit 3Gi against 6.7 GiB measured | `fold.rs:942-966`, `evm-lane.yaml:478` |
| O5 | Backfill and replay build cohorts as unknown and v3 and v4 liquidity as not tracked for history | MASTER-TRACKER section 5 |
| O6 | Trading path refuses tokens with more than 8 v4 pools | `adapters.rs:48,508` |
| O7 | Month merge of closed partitions is manual | `run_rebuild.sh` |
| O8 | Branch protection off; ClickHouse workflow only on `robinhood` and `feat/hood-v3` | `gh api`, workflow `on:` |
| O9 | `cohort_members` is outside `TABLE_ORDER`, so not in `ingest_log` or the rows metric | `commit.rs:17-28` |
| O10 | Receipts off by default; raw all-logs off by default; export to Blob never run | `config.rs:356`, FIX10 |
| O11 | Tested on ClickHouse 25.3 only; production is 24.8.14.39 | playbook 14.8 |
| O12 | Live path 6-hour reliability, Redis outage and socket drop recovery unmeasured | MASTER-TRACKER 13.5, 13.6 |
| O13 | Deep reorg (5,000 blocks) repair never run at full size | `11-lease-reorg-corrections.md` section 8 |
| O14 | Schema generator outside git; repo docs 04c, 04f, 04g differ from design copies | F35, F36 |
| O15 | 53,729 unplaced curve trades (0.16 percent), not investigated | T06e parked |
| O16 | Rebuild from `robinhood_raw` unfinished; raw table DDL not in the repo | evidence folder |
