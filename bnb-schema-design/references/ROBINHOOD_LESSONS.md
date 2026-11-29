# Robinhood lessons for BNB (L1 to L18, plus the ones found while reading)

| | |
|---|---|
| Purpose | Every lesson the Robinhood program taught, with the file where it was learned and the exact mechanism in the code on `origin/feat/hood-v3`, so BNB can copy the mechanism and not just the slogan |
| Summary | L1 to L18 of PROMPT section 4 all hold against the code (two need a correction: the insert token formula and "every table has a dedup window"); 22 more lessons (L19 to L40) were found; 11 doc-versus-code contradictions are listed in section 5 |
| Status | COMPLETE |
| Owner session | BNB step zero (reference reading) |
| Last updated | 2026-11-25 |
| Sources | Robinhood folder (playbook, GOAL, MOTIVE, MASTER-TRACKER, 04a, E2E audit, 03*, 04d to 04k, archive design, review/*, orchestration/*, RESULTS.md); code via `git -C ~/TrenchersAI/solana-terminal show origin/feat/hood-v3:<path>` at `e323b7d64e` |
| Open questions | (1) Rebuild from `robinhood_raw` (decision D9) is not proven: the 2026-11-25 18:19 attempt failed in the balances step (`evidence/rebuild-from-raw-2026-11-25/parallel.log`). (2) Nothing was tested on ClickHouse 24.8 or on replicated tables; every Robinhood result is ClickHouse 25.3.8. (3) Sustained live ingestion for days, merge load under live writes, and reorg depth on the real chain were never measured. |
| Next actions | Use section 2 as the checklist when writing `audits/` and `design/`; resolve (1) before copying the `bnb_raw` rebuild path; feed section 5 into `open-items/OPEN_ITEMS.md` |

Labels: MEASURED, RECONCILED, TESTED, ESTIMATE, CODE (read by me at the file and line given), DOC (a Robinhood document says so, not re-checked). Paths starting `foldv3/` are `crates/st-indexerd-evm/src/foldv3/`; `M0001` etc. are `migrations/clickhouse-robinhood/000N_*.sql`.

## 1. Answer

1. The design that worked: trades sorted `(token, block_number, log_index)`, monthly partitions merged to one part when closed, granule 512 on trades and 256 on one-row-per-key state, state rows that carry their own position, balances as signed sums, bars at 1 minute and 1 hour only, raw archive outside the query tables (CODE: M0001).
2. Idempotency is four separate guards: fixed aligned windows, an insert token per table per window with a dedup window on every written table (view targets included), the state position, and sums for additive facts. The token is `<table>:<start>-<end>:<fork epoch>` in code (`foldv3/window.rs:37`), not the formula in the documents.
3. The first design FAILED its own retry test (view targets double counted); the review found a second, subtler token bug (window end) after green builds. Both classes must be tested on BNB on purpose.
4. History is loaded by the same decoder in parallel by phase (balances by SQL, registry and rate pre-passes, stateless trade workers, state last). 121 folders took about 2 h 05 min (MEASURED, RESULTS.md section 2). The hand-over needs a checkpoint with the real block hash.
5. Reorgs are repaired, not waited on: a hash ring of blocks above `finalized`, walk back to the fork, scoped delete, fork epoch plus one (CODE: `foldv3/run.rs` header). Never observed on the real chain; tested synthetically at depth 1 and 20.
6. The real-ClickHouse CI job must be part of "green". For several days the branch was called green while that job was red (review F02).
7. What is NOT proven: 24.8, replication, days of live load, deep reorgs, raw-in-ClickHouse rebuild, six hour live push reliability, dollar values against an outside price.

## 2. L1 to L18 against the code

| # | Verdict | One line |
|---|---|---|
| L1 | HOLDS | 20 of 25 user read patterns filter by token; no read starts from block or wallet (04e section 3.1); `trades` key matches (M0001) |
| L2 | HOLDS | rows read = parts x granule + own rows; month partitions, closed months merged (OPTIMIZE per partition), granule 512/256/1024 |
| L3 | HOLDS, with the measured cost caveat | 6 views: 3 plain copies, 3 aggregates; wallet and (token, trader) copies deliberately not built; a trader projection measured at +66 percent disk and rejected (FIX9) |
| L4 | HOLDS, CORRECTED | token formula differs from docs; not literally every table has a window (see L4) |
| L5 | HOLDS | `as_of_block`, `as_of_log_index`, `checkpoints.block_hash`; all-zero hash means "none held" |
| L6 | HOLDS | kill, stored-then-failed, double kill, half-written window with changed size, hand-over from replay, reorg depth 1 and 20 |
| L7 | HOLDS | 14 flag columns; version 0 = not recorded |
| L8 | HOLDS | `trader_of`, versioned `KNOWN_ROUTERS` (16 addresses, version 3), `tx_from` stored |
| L9 | HOLDS, with a residue | one hop via `TokenUsd`; 8,289 cbBTC and CRCL trades stay unpriced by design |
| L10 | HOLDS, ARCHIVE v1 NARROWER | v1 holds a selection of logs and no calldata; v2 (tail) holds all logs and calldata |
| L11 | HOLDS | phases A1, A2, B1, B2, C |
| L12 | NOT YET PROVEN | `robinhood_raw` exists (204 GiB) but the rebuild from it failed on its first attempt |
| L13 | HOLDS | `live.rs`; 0.04 ms socket-to-queue, 0.26 ms to Redis ack, 5,176 frames, 0 dropped in a 50 minute window (MEASURED, RESULTS.md section 6) |
| L14 | HOLDS | `hood-fold-clickhouse` workflow, verdict script, floors 21/16 |
| L15 | HOLDS | `ST_EVM_RPC_MAX_RPS`, batch cap, QuickNode 413 and daily limit |
| L16 | HOLDS | `/livez` always 200; `/readyz` 503 when halted or over 600 blocks behind |
| L17 | HOLDS | review 1: 37 findings (1 critical, 4 high, 12 medium, 20 low) on a green Task CI; review 3 still found a high |
| L18 | HOLDS | Q01 runs 900 statements; FIX9 records rows, bytes, memory, parts |

## 3. Lesson cards

### L1. Design the physical schema from the measured queries

| | |
|---|---|
| Source | `04e-query-access-patterns.md`, `03-root-cause-analysis.md`, `03d`, playbook sections 6.3, 10 |
| Mechanism | Table of read patterns first (leading filter, order, rows returned, frequency, freshness), then the keys. 04e: 25 user patterns, 20 lead with token, 1 board (active set), 1 creator, 1 pool id, 1 text prefix, 1 time only, 0 block, 0 wallet. Frequencies came from frontend poll intervals, because no traffic existed (stated as a limit). Product questions decided whether a query exists at all (7-day board counter was a performance workaround, not a rule) |
| Verified | `M0001` trades `ORDER BY (token, block_number, log_index)`; no wallet-sorted table exists |
| For BNB | Measure BNB's real reads (the BNB branch already has an API and queries); do not assume 20 of 25 |

### L2. Read cost = parts x granule + own rows

| | |
|---|---|
| Source | `03d` section 4, playbook 4.5 and 9.1 |
| Mechanism | Granules read equals parts read for key lookups (EXPLAIN indexes = 1 on 20 Solana families). Robinhood fixes both factors at creation. Concrete values (CODE, M0001): `trades` PARTITION `toYYYYMM(block_time)`, granule 512, `bf_token` bloom(0.01) granularity 1, `mm_time` minmax, `bf_trader` bloom(0.01); `token_events` `toYear`, 1024; `token_state`, `tokens`, `token_meta`, `pools`: no partition, 256; `balances`, `token_trader_stats`: no partition, 1024, bloom on token; `candles_1m` month, `candles_1h` year, 1024; `token_board` no partition, 8192, TTL `last_activity_time + 7 DAY`; raw tables `intDiv(block_number, 1000000)`, 8192. Closed months merged to one part: `OPTIMIZE TABLE robinhood.trades PARTITION <p> FINAL` for every partition before the current month (`run_rebuild.sh`) |
| Numbers | Before merge: 51 parts, busiest token newest 100 trades read 37,888 rows over 48 parts, 22 ms. After merging (770 s for about 26 GiB on 2026-11-24; 734 s on 11-25): 15 parts, 13,839 rows, 13 parts, 12 ms. Median token: 1 part, 512 rows, 5 ms (MEASURED) |
| For BNB | Month partitions may be too coarse at 10x volume: a closed month merged to one part is a large rewrite and a large part. Decide by measuring BNB's part sizes (see matrix) |

### L3. One owner per fact; extra copies must earn their cost

| | |
|---|---|
| Source | `03b`, `04c` section 4, `04h` W1 to W8, FIX9 |
| Mechanism | One writer per table. `tokens` (chain facts), `token_meta` (RPC facts, written only by the enrichment worker), `token_state` (running state) are three tables with three owners. Derived copies are views filled by the same insert: `tokens_by_creator_mv`, `pools_by_token_mv`, `token_board_mv` (`SELECT * FROM token_state`), plus aggregates `candles_1m_mv`, `candles_1h_mv`, `token_trader_stats_mv`. Not built, each with a rebuild source: transfers table, 1-second bars, wallet-sorted copies, (token, trader) copy |
| Evidence | A trader-ordered projection on `trades` measured in scratch: marks 234 to 115 ms but +66 percent disk (329 MiB on 497 MiB; about 18 GiB on the full table, ESTIMATE). Rejected (FIX9 S4) |
| Cost seen | Migration 0007 re-inserted state rows on a loaded database: `token_board` went from 36,570 to 421,327 rows and the board read from 40 ms to 100 to 118 ms until a TTL merge, 46 to 65 minutes later (Q01 3.3, MEASURED) |

### L4. Insert tokens and dedup windows (the exact mechanism)

| | |
|---|---|
| Source | playbook 12.3 and D-16, `review/REVIEW-2026-11-24` F15, F07, F19, F30, F37, `review/REVIEW-3-final.md` R3-1, migrations 0001, 0002, 0010, 0011 |
| Per-insert settings (CODE `foldv3/ch.rs:315-324`) | URL params `insert_deduplication_token=<token>`, `deduplicate_blocks_in_dependent_materialized_views=1`, `async_insert=0`; body RowBinary; an empty slice sends nothing |
| Live and replay token (CODE `foldv3/window.rs:37-39`) | `format!("{table}:{start}-{end}:{fork_epoch}")`, for example `trades:121480000-121480019:0`. Window = fixed aligned range: `start = block - block % size` (`window_start`), `end = window_start(start) + size - 1`; size `DEFAULT_WINDOW = 20` (`foldv3/config.rs:8`); the first window after an unaligned history is short (4 blocks after the Robinhood hand-over at 120,626,216) |
| Why `end` is in the token | F15: with the start only, a half-written window re-folded with another window size had its inserts silently dropped while the checkpoint advanced (rows lost). Fix: end in the token. R3-1 then showed the opposite failure (duplicates in `trades`, bars, balances) when the half-written window is re-folded with another end; guard: `run.rs:541 half_written_window` refuses a changed window size, test `a_half_written_window_folded_again_with_another_size_is_refused` (`tests/fold_clickhouse.rs:1722`). Operational rule from R3-3: deploy a token-format change only after a graceful stop with the checkpoint caught up |
| Other token shapes (CODE) | backfill `<table>:<salt>:<window start>`, salt `bf` (`foldv3/backfill.rs:587`); balances SQL `balances:bf:<folder tag>:<end>` (`scripts/hood/backfill_balances.sh`); state inputs `bf_flap_progress:<folder>:<until>`; archive load `<table>:archive:<folder-start>`; corrections `<table>:fix:<run id>:<part>` (`foldv3/correct.rs:442`), new per run so a refill after a delete is not dropped; `reorg_log:detected:<fork block>:<epoch>` and `reorg_log:repaired:<fork block>:<epoch>` (`run.rs`); enrichment `token_meta:<ver>:<first token>:<row count>` (`enrich.rs`, `ver` is clock based, R3-6) |
| Window setting | `non_replicated_deduplication_window = 10000` everywhere it is set. M0001: 10 tables (`blocks`, `raw_transactions`, `raw_logs`, `trades`, `token_events`, `balances`, `candles_1m`, `candles_1h`, `token_trader_stats`, `checkpoints`); M0002: `ingest_log`, `tokens`, `pools`, `token_state`, `quote_prices_1m`, `reorg_log`; M0006: `correction_log` (in its CREATE); M0010: `cohort_members`, `tokens_by_creator`, `pools_by_token`, `token_board`; M0011: `token_meta`. NOT set: `quote_assets` (seed insert guarded by "only while no row of this version exists") and `archive_exports` (written by the export job). The harness checks the list against the tables the code writes (`the_migrations_apply_twice_and_the_fold_accepts_the_schema`) |
| The failure that started it | T1: window set on `trades` only; retry dropped from `trades` but `candles_1m`, `candles_1h`, `token_trader_stats` went 3 to 6 (TESTED, 25.3.8) |
| Horizon | 10,000 tokens per table. At 20-block windows that is 200,000 blocks, about 5.6 hours at 10 blocks a second (ESTIMATE, arithmetic). A retry older than that is not deduplicated by the token; the other guards must cover it |
| Untested | One INSERT that the server splits into several blocks (above about 1 million rows) on retry (F37); ClickHouse 24.8; replicated tables (different setting) |
| Second and third guards | `ingest_log` rows per table per window (read after restart by `settle_window_in_doubt` to decide whether the window's balances are stored); state position on each state row |

### L5. Position on state, real hash on checkpoints

| | |
|---|---|
| Source | `04c` 5.3, 5.4, 6.1; `T01`; `backfill_finish.sh` |
| Mechanism | `token_state` has `version`, `as_of_block`, `as_of_log_index`; an event at or before the stored position is not applied. `checkpoints (lane, seq, block_number, block_hash FixedString(32), fork_epoch, written_at DateTime64(3))`, append only, lane `ingest`, `seq = window end`; the position is the newest row of the highest `seq`; TTL removed (M0002) because an indexer stopped over 30 days lost its only row (D13). First header after restart: parent hash checked against the held hash; an all-zero held hash means "no hash held" and is never a mismatch (`run.rs` test `a_zero_held_hash_is_no_hash_held_and_never_a_mismatch`) |
| Hand-over | `scripts/hood/backfill_finish.sh`: reads the hash of the last archive block from the archive `blocks` dataset and inserts `('ingest', LAST, LAST, unhex(hash), 0, now64(3))`; if a checkpoint already exists it only checks block and hash, otherwise refuses. Proof on 2026-11-25: live started at 120,626,216, 204 blocks contiguous after hand-over, 0 duplicate trade keys around it (`evidence/rebuild-2026-11-25/handover.txt`) |
| Also | `blocks.hash` has a 90 day column TTL; the hash ring loaded at boot covers only blocks above `finalized`; log vs header fork check `foldv3/fetch.rs:236 check_log_block`: every log's `blockHash` must equal the fetched header's hash or the window fails |

### L6. Test retries, crashes, reorgs on purpose

| | |
|---|---|
| Source | `T01`, `T07a`, `X01`, `REVIEW-3`, `tests/fold_clickhouse.rs`, playbook 12.4 |
| Mechanism | Fault hook `Ch::fail_inserts_after*` behind `#[cfg(any(test, feature = "fault-injection"))]`. Tests (names from the file): kill after every insert boundary, "stored insert reported failed" (server stored it, client saw error), killed twice (every third boundary, stated), same token stores nothing twice and a new token stores again, physical duplicates are seen (compare `count()` without FINAL), half-written window with another size refused, live takes over from a replay checkpoint, parent-hash mismatch writes one `reorg_log` row across a restart, second writer refuses, fork depth 1 and 20 equals clean load of the new chain, one venue corrected over a range equals clean load. 21 tests, 16 against ClickHouse |
| Limits | Not tested: deep reorgs (thousands of blocks), 24.8, replication, a kill between two named inserts as its own case beyond the sweeps |

### L7. Unknown is not zero

| | |
|---|---|
| Source | `04d`, `04k`, migrations |
| Mechanism | Flag columns: `fee_known`, `fee_known_trades`, `decimals_known`, `supply_known`, `curve_reserves_known`, `liquidity_known`, `ledger_ok`, `sniper_known`, `bundler_known`, `insider_known`, `receipt_known` (0 means status/gas not fetched, M0002), `input_known`, `total_log_count_known` (M0004), `added_known` (`correction_log`). Version columns 0 = not recorded (M0003). `launch_time` 0 = not known (M0007). `liquidity_sqrt_price_x96 = 0` = not tracked (M0008). `usd_per_quote_raw = 0` together with `usd_source = 'none'` = no rate. No Nullable columns anywhere (design rule). Rule for `liquidity_known = 1`: rule implemented, validated against the chain, every event since market start folded. Result: v3 and v4 liquidity validated but NOT claimed (`liquidity_known = 0`) until the owner decides what to show |
| Residue | A zero price with a flag is still a zero in sums: `low_usd` uses `if(usd_per_quote_raw > 0, ..., inf)` (M0001) so unknown rates do not become the low |

### L8. One trader rule

| | |
|---|---|
| Source | `04d` 4.1, `T06a`, `FIX8`, CODE `foldv3/meaning.rs:37-120` |
| Mechanism | `trader_of(beneficiary, tx_from)`: the venue's named beneficiary unless it is on `KNOWN_ROUTERS`, then `tx_from`. Pons: event `recipient`; Flap: the event's trader word; Uniswap v2/v3/v4: the swap names only its caller, so `tx_from` is passed as the beneficiary. Both `trader` and `tx_from` are stored. `ROUTER_LIST_VERSION = 3` (`meaning.rs:37`): 3 launch/router addresses, 1 owner relay (F16), 12 shared relays (FIX8). A list change raises the version and earlier rows are corrected from stored columns (`trader` becomes `tx_from`), no chain re-read. `trader_in_log` lets the live path answer from the log alone, else send the frame with `trader: ""`, `trader_pending: true` |
| How relays were found | FIX8 rule: contract is the transaction `to` on every joined trade in the raw window and is called by many unrelated wallets; operator contracts that buy and sell the same token themselves were left as trader. Top relay: 9,802,212 trades, 348,894 tokens, 152,572 senders (MEASURED) |
| Known gap | ERC-4337 smart wallets (EntryPoint as `to`) are not covered by the rule |

### L9. Prices and dollars

| | |
|---|---|
| Source | `04d` 4.3, 4.4, `T05a`, `FIX7`, CODE `foldv3/quotes.rs` |
| Mechanism | `trades.price_raw` Float64 raw quote per raw token after fee and tax (Flap: event post price / 1e18; v3/v4: `sqrtPriceX96` after the swap; Pons: `(gross - fee - tax) / tokens`). `quote_prices_1m (quote_token, minute)`: median of pool mid prices per closed minute from the chain's own v3 pools against USDG or WETH; USDG is a peg of 1.0 (`peg_rows`); a minute without swaps is carried (written lazily in the parallel path). A trade is stamped with the PREVIOUS closed minute's rate, fixed at write (`usd_per_quote_raw`, `usd_source` enum none/peg/onchain/external). FIX7 added `TokenUsd`: a quote that is itself a traded token takes that token's last USD price per raw unit, one hop only, derived prices never stored |
| Numbers | 403.5 of 403.9 million trades have a dollar value (MEASURED). Unpriced curve trades 240,124 of which 228,365 (community-token quotes) fixed by FIX7, 5,490 cbBTC and 2,799 CRCL (no market existed yet, left), 3,467 WYFI (owner choice) |
| Bugs it cost | F06 retry not row-identical for dollar fields (boot seeds the rate from the newest `onchain` row without a bound); F25 seed sets `last_closed` but not `swap_closed`; one column differed in the last float digit between the parallel and sequential path until both used one expression |

### L10. Keep raw data

| | |
|---|---|
| Source | archive design, `F03`, `T03`, `FIX10`, `evidence/phase6/raw-archive-provenance-and-infra.md` |
| Mechanism | v1 archive: Parquet zstd, 121 folders of 1,000,000 blocks (`v1/raw/<dataset>/<start10>-<end10>/part-NNNNN.parquet`), 141.97 GB, `manifest.json` with per-file sha256 and `complete: true`; blocks (6 columns), transactions (14, all, with real receipt fields, no calldata), logs (10, a selection: every log of 49 launchpad contracts and the pool manager, 29 topics, v2/v3 swap, mint, burn, sync, creation, every ERC-20/721 Transfer). v2/tail (`tools/hood-archive/hood_archive.py`): every log of every block (unfiltered `eth_getLogs`), full calldata (`input`), extra columns `gas_limit, miner, l1_block_number, tx_count, log_count`, `receipt_known`. Live raw tables: `raw_logs` ordered `(block_number, log_index)`, `raw_transactions` `(block_number, tx_index)`, partition per 1,000,000 blocks so an exported folder is one `DROP PARTITION`. `ST_EVM_FOLD_RAW_ALL_LOGS` default OFF in code (`config.rs:136-141`), set to 1 in `evm-lane.yaml` |
| Why it matters | F03: historic v4 pools were misnamed (about 10.5 percent, ESTIMATE; Long.xyz as `doppler`, Pools Instant as `uniswap`) because history readers saw only selected logs and no transaction `to`. The archive itself held everything the naming rule needs; the readers dropped it. Live selection was narrower (3 contracts) than the archive (49) until T03 widened it (`SELECTION_VERSION = 2`, 50 contracts, 40 topics, `select.rs:40`) |
| Protection | The v1 account has LRS, no soft delete, no versioning, no immutability, and sat in a resource group an earlier cleanup deleted wholesale. Its producer scripts are in no repo. Decision D4 still open |
| Export (D1) | Daily job exports each finished 1,000,000-block folder, verifies (rows, checksum), writes `archive_exports`, only then may the ClickHouse partition drop (`scripts/hood/export_folder.sh`, `hood-export-cronjob.yaml`, FIX10, "not run against Blob") |

### L11. Parallel backfill by phase

| | |
|---|---|
| Source | `07-archive-replay.md`, `08-parallel-backfill.md`, `13-gap-fill-plan.md`, CODE `scripts/hood/backfill_*.sh`, `foldv3/backfill.rs`, `buildstate.rs` |
| Mechanism | Per table "does it need order": B2 `balances` pure SQL per folder (aggregate Transfer logs into a stage table, compare with an independent scan: log count, number of non-zero sides, signed sum; copy with token `balances:bf:<folder>:<end>`; marker row in `checkpoints` lane `bf_balances`); A1 registry (same decoders, launch/pool-created/graduation logs only, about 5 million of 2.76 billion logs); A2 `quote_prices_1m` from v3 swaps of quote pools; B1 stateless trade workers, one Job per folder, densest first (`sort -k5,5nr`), progress lane `backfill:<from>`; verify trades stored equals trades decoded (`ingest_log`); C `token_state` built once at the end (8 jobs, 16 shards in the raw attempt), plus `bf_flap_progress` and `bf_v2_sync` side tables; `backfill_finish.sh` hand-over; merge closed months. Preconditions: live Deployment scaled to 0 (script check) and the writer lease (shared kind) |
| Timings (MEASURED) | 11-24: sequential 16 of 121 folders in 1 h 45 min (projected about 15 h); parallel about 2 h. 11-25: balances 11 min (4 folders at a time), registry+prices+trades 1 h 22 min (6 workers), state 16 min, merge 12 min, total about 2 h 05 min. Machine: one 16 vCPU 64 GiB node, ClickHouse 12 CPU / 48 GiB |
| Equality proof | Parallel equals sequential on blocks 0 to 2,999,999, table by table (`compare_backfill.sql`), after one float fix; the full-range comparison (0 to 15,999,999) was not run |
| Faults found | last folder shorter and named differently; signed vs unsigned in the "where did we stop" query; 6 GiB worker limit against a 6.7 GiB registry; folders not on million boundaries (FIX14 merges several archive manifests, refuses a gap or overlap) |

### L12. Raw data inside ClickHouse during testing (decision D9)

| | |
|---|---|
| Source | `MASTER-TRACKER` stage 16, `08-parallel-backfill.md` section 5, `evidence/raw-load-2026-11-25/`, `evidence/rebuild-from-raw-2026-11-25/` |
| Mechanism | `robinhood_raw.{blocks,transactions,logs}` with the Parquet column names and types (all Nullable), sorted by block; `HOOD_RAW_SOURCE=clickhouse` makes every reader use `(SELECT * FROM robinhood_raw.<dataset> WHERE block >= a AND block < b)` instead of `azureBlobStorage(...)` |
| Cost (MEASURED) | 372 folders, 122,923,203 blocks, 1,247,166,691 transactions, 2,783,440,941 logs, 204.09 GiB; 09:49 to 12:32 UTC over four runs; failures: Parquet reader out of memory, "total memory limit exceeded" at 40.98 GiB, i/o timeout. Disk grown 256 to 512 GiB; ClickHouse on a 32 vCPU node for the rebuild |
| Status | NOT proven: the rebuild attempt (12 workers, 8 balance folders at a time, `max_bytes_before_external_group_by = 16 GB`) died with exit code 138 in the balances step repeatedly; raw tables were then re-keyed into `logs_k`, `transactions_k`, `blocks_k` (13 partitions each). Reason not recorded |

### L13. Live push

| | |
|---|---|
| Source | `S01`, archive design section 16, CODE `foldv3/live.rs`, `ws.rs`, `publish.rs`, `headsig.rs` |
| Mechanism | One WebSocket session carries `newHeads` and a `logs` subscription; the live task decodes with the same pure functions as the fold (`meaning.rs`, "a second implementation drifts"), keeps a small head overlay, publishes through `LivePublisher` (Redis PUBLISH on `st_common::redis_keys::pulse_events(chain)`) in the turn of the read; no timer, no sleep, never touches ClickHouse (a test reads the source and refuses a DB client or a timer). Trader: from the log when answered by it, else frame with `trader_pending` and a `trader_update` after a background transaction lookup; a router is never shown as trader. Take-back: socket log flagged `removed`, head ring parent mismatch, and reconcile at commit (published and not committed: retracted via `trades_retracted`; committed and not published: sent, flagged `late`). Floor: nothing is published below the first block the process saw. Rows still come only from the ordered HTTP fetch; `newHeads` only signals that a window may be ready |
| Numbers (MEASURED, 50 min, 2026-11-25) | socket to queue 0.04 ms mean (2,319 frames); socket to Redis ack 0.26 ms mean; 5,176 frames, 0 dropped; 0 reconnects until the provider's daily request limit stopped it. Not measured: percentiles, chain-to-client latency, Redis outage, socket drop, 6 hour reliability |
| Constants | socket silence 15 s (`ws.rs:35`, comment "a block is about 100 ms"); socket fresh 5 s, safety poll 10 s, poll 250 ms (`headsig.rs`) |

### L14. The real ClickHouse CI job must gate

| | |
|---|---|
| Source | `R03`, `R04`, `docs/architecture/robinhood-v3/12-clickhouse-ci-gate.md`, `.github/workflows/hood-fold-clickhouse.yml` |
| Mechanism | Service container `clickhouse/clickhouse-server:25.3`; no `paths:` filter; push concurrency group is the commit (a later merge cannot cancel it); verdict script `scripts/ci/hood-fold-verdict.py` (not cargo's exit code) requires exactly one `test result:` line with 0 failed, 0 ignored, 0 filtered, every test function of the file shown ok, `MIN_TESTS=21`, `MIN_CLICKHOUSE_TESTS=16`; every run first proves that a filter matching nothing is refused; after the tests it reads `system.events` of the service for `InsertQuery` and `InsertedRows` because the fold sends `log_queries=0`; job limit 30 min. The master called the branch green only on Task CI until R04; `integ_build` now requires both on the same commit |
| What went wrong | Nine of ten early runs failed on one real defect (F01) and gated nothing; PR #4940 merged before its first run finished; a weakened or skipped test reads as green |

### L15. RPC limits shape the design

| | |
|---|---|
| Source | `FIX4`, `FIX5`, `RESULTS.md` section 5, `REVIEW-3` R3-4, CODE `http_rpc.rs`, `config.rs` |
| Mechanism | `ST_EVM_RPC_MAX_RPS` (0 = unlimited default; 5 on the public node, 12 for QuickNode in the manifest notes) is a window counted per call in a batch (a batch of N counts N, also on every retry); `ST_EVM_FOLD_RPC_BATCH` default 25, capped at the RPS cap; a JSON "request limit reached" on one batch item is retried with throttle back-off and trips the shared gate; `ST_EVM_FOLD_FETCH_AHEAD` default 4 windows (clamp 1 to 16) while more than 3 windows behind, commits stay in order; a refused `eth_getLogs` range is bisected to one block, never skipped; `ST_EVM_ENRICH_RPS` own budget (2) for the worker |
| Measured | First live build: 61 RPC calls per 20-block window, 1.1 blocks/s against about 10 produced; fixed: 21 calls, caught up (RPC 141 ms typical, 6.8 s p95; ClickHouse 44 ms per window). Public node 6.5 to 8.5 blocks/s with the full registry; QuickNode refused 20-block all-log windows (HTTP 413), limits 15 requests/s and a daily request limit that an independent observer helped exhaust. The cap is per client, not per key (R3-4) |

### L16. Liveness must not depend on the head

| | |
|---|---|
| Source | D5 in the E2E audit, CODE `foldv3/health.rs:60-105`, `k8s/testing/evm/evm-lane.yaml:487-502` |
| Mechanism | `/livez` always 200. `/readyz` (and `/healthz` as its alias) 503 when the fold halted, stalled on a failing window, or is more than 600 blocks behind the head. Deployment: `livenessProbe /livez` (delay 30 s, period 20 s, failureThreshold 6), `readinessProbe /readyz`. Nothing routes traffic to the pod, so "not ready" restarts nothing. A halt or stall keeps the process alive. Window failure: back-off 2 s doubling to 60 s (`run.rs:688 backoff`), after 10 failures of one window in a row the fold stops writing and reports not ready; a ClickHouse connection error never counts and is retried every 60 s (F22) |

### L17. Agents miss things

| | |
|---|---|
| Source | `review/REVIEW-2026-11-24-merged-tasks.md`, `REVIEW-2`, `REVIEW-3`, `TRIAGE` |
| Examples | Critical F01 (a Flap token registered as a v2 pool token and its launch dropped) found only because the one real-ClickHouse test was red; F04/F05 permanent "unknown" rows after transient node errors; F06 retries not row-identical; F07 the kill test could not see physical duplicates (compared with `FINAL`); R3-1 window-end token turned lost rows into duplicates. Triage: 809 notes merged into 103 items so nothing stayed buried |

### L18. Benchmarks must report rows, bytes, parts, cold and warm, by key rank

| | |
|---|---|
| Source | `Q01`, `FIX9`, playbook 13 |
| Mechanism | Keys: median, p99, p99.9, busiest, plus a synthetic 20-million-trade token; the first set (8.29 million trades) had a busiest token of 6,333 trades and said nothing about heavy keys. Record rows read, rows returned, bytes, parts and granules selected, wall, CPU, memory, warm and cold, part count at the time, ClickHouse version, exact statement text from one file. Q01: statements cut out of the Rust source by script (not retyped), `log_comment` tag, three runs, `SYSTEM FLUSH LOGS`, `use_query_cache = 0`, memory cap 2 to 3 GB, `now()` replaced by the data's newest time because the data ends two days before the server clock. `count()` with key filters is answered from the index: do not use it to compare layouts (the "1,100 times" error; real figure 41 to 158) |
| Traps seen | harness silently skipping the search statement; harness too heavy for the 4 vCPU node; benchmark right after bulk load (51 parts) versus after merge (15) |

## 4. Lessons found while reading (L19 to L40)

| # | Lesson | Source | Mechanism |
|---|---|---|---|
| L19 | One writer per database, enforced in the binary | `foldv3/lease.rs` (header), D11 | Lease rows in `checkpoints` lane `writer_lease`: `seq` = server clock ms, `block_hash` = 12 random bytes + label, `block_number` 1 held / 0 released, `fork_epoch` 1 exclusive / 2 shared. Live holder TTL 60 s (`DEFAULT_TTL_SECS`), heartbeat each quarter. No compare-and-swap: claim = read, write claim, wait, read again; two simultaneous claims both withdraw. `ensure_held` before every window; not atomic with the write, so insert tokens are the second guard. Shared claims (backfill workers) do not refuse each other; enrich uses its own lane |
| L20 | Corrections are scoped delete-then-rewrite, logged | `foldv3/correct.rs` (header), M0006 | `correction_log (run_id, kind correction/reorg, status started/done, from/to block, venue, fork_epoch, versions before and after, tokens_affected, trades_removed ...)`. Lightweight `DELETE FROM` awaited (mutations, so merges must not be stopped). Bars: delete buckets from the first affected minute/hour and refill by INSERT SELECT with the view's own SELECT; trader totals: delete the affected tokens whole and refill from `trades`; balances: insert the opposite deltas (signed column). `balances.last_block` is a max and may keep naming a replaced block. A run that stopped half way is run again with the same scope |
| L21 | Version every compiled-in rule that shapes rows | M0003, `select.rs:40`, `fold.rs:102`, `meaning.rs:37` | `SELECTION_VERSION = 2`, `DECODER_VERSION = 2`, `ROUTER_LIST_VERSION = 3`, stored on every `ingest_log` row (0 = not recorded). A fingerprint test (`the_decoder_version_names_the_decoder_output`) fails when decoder output changes until the number and fingerprint are raised together. `ingest_log` must keep its rows: its 14 day TTL made old windows indistinguishable (F09, removed in M0011) |
| L22 | One decode path for the durable row and the live frame | `meaning.rs` header | Pure functions `pons_gross`, `after_fee_price`, `v3_side`, `trader_of` used by both `fold.rs` and `live.rs`; a second implementation drifts |
| L23 | Check that logs and headers come from the same fork | `fetch.rs:236` | Every log's `blockHash` must equal the fetched header hash (two calls can be answered from two forks); a log without `blockHash` is refused ("the check never passes by default") |
| L24 | A placeholder in a raw table is a lie | D6, M0002, M0004 | With receipts off the code wrote `status = 1` for every tx; now `receipt_known`, `input_known`, `total_log_count_known`; `blocks.log_count` had two meanings (live: all logs; archive: selected only) |
| L25 | Boot reads and memory are design inputs | D8, D9, `config.rs:84-86` | Registry 6.7 GiB in process vs 3 GiB pod limit (MEASURED); `ST_EVM_FOLD_MAX_STATES = 200,000`, `MAX_LEDGER_ENTRIES = 5,000,000` with least-recently-touched eviction (replay equal with limits at zero); boot read streamed; any window error throws the in-memory fold away and reloads (never mutate state twice); `COLD_LOOKBACK = 2,000` blocks |
| L26 | Count events by type from the raw source before loading | playbook 6.8 | A count by topic over the archive found 248,724,654 Uniswap v3-style swaps (nearly half of all swaps) with no decoder; a venue added later means folding the chain again |
| L27 | Enrichment is separate and must distinguish "answered" from "failed" | M0009, F04, F05 | `token_meta` written only by the worker; `enrich_state` settled / retry / gave_up / curve_retry / curve_gave_up, back-off 1 min doubling to 24 h; an empty `0x` answer is trusted only if the node head is at or past the launch block or code exists; calls at a block number, never a node-state error as terminal |
| L28 | A trading-path rule can refuse the busiest tokens | Q01 section 1 | `v4_pools_of` fails above 8 v4 pools; 8,675 tokens exceed it and hold 196,552,440 of 403,902,921 trades (48.7 percent). SQL right, rule wrong |
| L29 | Rewriting rows with a migration on a loaded database has a transient cost | Q01 3.3 | M0007 back-fill made `token_board` 12 times larger until TTL merge |
| L30 | Idempotent migrations applied on every deploy | `migrate.sh`, M0002, M0011 | `REMOVE TTL` fails on a table with none, so first `MODIFY TTL ... + INTERVAL 20 YEAR SETTINGS materialize_ttl_after_modify = 0` then `REMOVE TTL`; views changed with `MODIFY QUERY`; new columns appended last, view targets altered before views; `ADD COLUMN IF NOT EXISTS`; seeds insert only while no row of this version exists; a unit test fails when the seed file and the compiled list differ; own migration directory because numbers collided on dev/main |
| L31 | Do not call a venue or pool type supported until reserve accounting is validated | playbook D-11, T12 to T14, M0008 | Validated on one Pons V2 curve (matches the contract to 1 wei); v3/v4 liquidity uses `liquidity_active_raw`, `liquidity_sqrt_price_x96`, `liquidity_tick` (virtual reserves `floor(L * 2^96 / sqrtP)` and `floor(L * sqrtP / 2^96)`), validated but not claimed |
| L32 | Fee and tax: always store gross with fee beside it | `04d` 4.2, `meaning.rs` | A Pons sell's `quoteOut` is net; `gross = quoteOut + fee + tax`; price after fee so a 97 percent snipe tax does not draw a spike 30 times the real price |
| L33 | Cohort labels are results plus rule version | `04k` decision 1, `cohorts.rs` | `cohort_members (token, cohort, wallet, is_member, detector, detector_version, first_block)`; thresholds are block-based constants (`SNIPER_WINDOW_BLOCKS = 20`, `BUNDLE_MIN_BUY_TXS = 4`) with comments that they were written for 0.1 s blocks and "need a product decision"; historic cohorts stay unknown in a parallel backfill (the fast path does not judge them) |
| L34 | Holder counts: write the exclusions down | `04d` 4.7, RESULTS section 3 | 300 sampled tokens differ from raw positive balances by 1 or 2 = curve and pool contracts; first quick comparison matched 172 of 200 until exclusions were applied; F14 added v2 pair and v3 pool contracts; rebasing tokens set `ledger_ok = 0` |
| L35 | A degraded-input run is not a schema result | playbook 11.5 | The live catch-up shortfall was RPC throughput (the schema was fine); our own sequential replay did one round trip per key (found in `system.query_log` in five minutes) |
| L36 | Read the running state, not the manifest | Solana S14, playbook 5.6 | Flags decide what runs (`CH_TRADES_MINT_ORDERED=0`); code defaults can differ from manifests (`RAW_ALL_LOGS` default off, manifest on) |
| L37 | Documents and generators drift | F35, F36 | Repo copies of 04f and the DDL lacked four migrations; `build_schema.py` sits outside git and was edited by parallel agents; fix: version the generator with the branch or check agreement in CI |
| L38 | Protect the archive before anything else | archive design 8.1, D4 | No soft delete or lock; the producer tool is in no repo; Blob data is the only copy of 2 billion logs |
| L39 | Heavy audit queries on shared servers do harm | playbook 13.6 | A whole-table cardinality query read 145.75 GiB in 175 s and kept running after the client stopped; system tables first, `EXPLAIN ESTIMATE`, one part (`WHERE _part = ...`) |
| L40 | Orchestration practice | PROMPT section 7, `COMMON.md`, `run.py` | One new `claude -p` session per task in its own worktree; status JSON; merge into the integration branch only; tasks start before the build is green (`HOOD_GATE_ON_GREEN=0`, a deliberate speed choice that let broken branches be built on); every agent finding goes to the open-items list the same hour; no local Rust builds; push with `GREPTILE_SKIP=1` |

## 5. Documents against the code

| # | Document says | Code says | Impact for BNB |
|---|---|---|---|
| 1 | Insert token `<table>:<window start>:<fork epoch>` (04c 5.2, 04f, playbook D-16, 12.3, archive design 10.1, migration comments 0002/0010/0011) | `<table>:<start>-<end>:<epoch>` (`window.rs:37`) | Copying the documented formula reintroduces F15 |
| 2 | `checkpoints` TTL 30 days, `ingest_log` 14 days (04c 10, M0001) | Both removed (M0002, M0011) | A checkpoint that expires makes a restart cold-start with a gap |
| 3 | E2E audit D4 and D5: reorg is detect-and-halt and the halt restarts the pod | `run.rs` repairs reorgs; liveness is `/livez` | The audit lists what to test, not current defects |
| 4 | Decision D2 "archive everything" | `ST_EVM_FOLD_RAW_ALL_LOGS` default off (`config.rs:136-141`); on only via manifest | A deployment without the env var keeps only the selection |
| 5 | Receipts "off by default (owner decision D3)" for the public node; raw tables hold made-up fields (audit D6) | `receipt_known` flag; fields mean "not known" when 0 | BNB must decide receipts on or off and store the flag |
| 6 | 04f/README: 22, 23 or 24 tables | M0001 creates 23 tables and 6 views; M0006 adds `correction_log` (24) | none, but count from DDL |
| 7 | Playbook section 20: cohort detectors, v3/v4 liquidity and `token_meta` writer "not built" | T06b, T06d, T05b merged | The playbook underreports what exists |
| 8 | M0001 header "Same DDL as docs/.../robinhood_v1.sql" | Repo copy lacks later migrations (F35) | Use migrations, not the doc copies |
| 9 | 05-ft1 section 15 token counts per quantile (7; 3,204; 31,882; 7,029,246) | Q01 recount (6; 2,912; 19,058; 7,029,530) | Unexplained difference; recount on BNB before picking benchmark keys |
| 10 | MASTER-TRACKER stage 16 as in progress | Evidence shows the first raw rebuild failing | L12 is unproven |
| 11 | `orchestration/README.md`: 23 tasks, no real agent run | 53 tasks, 45 done | none |

## 6. Robinhood reference numbers (for sizing contrast only; BNB must be measured)

| Quantity | Value | Label |
|---|---|---|
| Chain | id 4663, about 10 blocks/s (9.07 to 9.98), finalized 25 to 27 minutes behind, about 10 blocks share one timestamp | MEASURED (04c 3) |
| History | 120.6 M blocks, 1.23 B transactions, 2.76 B selected logs, 141.97 GB Parquet; logs per million blocks median 20.4 M, p90 44.2 M, peak 86.0 M, last ten 8.8 to 12.5 M | MEASURED |
| Loaded | trades 403,897,664 (27.97 GiB), `candles_1m` 57,798,400, `token_trader_stats` 82,593,476, `balances` 181,137,296 from 1,965,319,051 transfers, 2,213,827 tokens; about 47.5 GiB; 72.9 bytes per trade (transaction hash 31.9 of them) | MEASURED |
| Per token | trades median 7, p90 208, p99 3,161, p99.9 32,103, max 7,029,246 | MEASURED |
| Reads, busiest token | state 10 ms, newest 100 trades 12 ms, top traders 79 to 108 ms, board 34 to 38 ms (38,453 rows) | MEASURED |
| Trades by venue | v4 195.9 M, v3 156.8 M, Pons curve 34.5 M, v2 15.2 M, Flap 1.5 M | MEASURED |

## 7. Defects

| ID | Item | Severity (high/med/low) | Evidence |
|---|---|---|---|
| RL-1 | Documented insert-token formula is wrong for the code | high | section 5 row 1 |
| RL-2 | Raw-in-ClickHouse rebuild (L12) unproven and its failure unrecorded | med | `evidence/rebuild-from-raw-2026-11-25/parallel.log` exit code 138 |
| RL-3 | Dedup horizon of 10,000 tokens is not documented in any lesson and not tested at its edge | med | L4 horizon (ESTIMATE) |
| RL-4 | `ST_EVM_FOLD_RAW_ALL_LOGS` default contradicts decision D2 | low | `config.rs:136-141` |
| RL-5 | Cohort thresholds are block counts tuned for 0.1 s blocks | med | `cohorts.rs` header |
| RL-6 | No test on 24.8 or replicated tables, no deep-reorg test, no sustained-load test | high | playbook 14.8 and 20.1 |
