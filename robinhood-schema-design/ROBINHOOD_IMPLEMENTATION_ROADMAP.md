# Robinhood Chain: implementation roadmap

The ordered plan to get from today's two disconnected pipelines to one reliable, replayable pipeline on the new schema.

| | |
|---|---|
| Date | 2026-11-24 |
| Status | Plan only. Nothing here is started **[2026-11-25: no longer true. Most tasks are done and merged into the integration branch `feat/hood-v3`. See section 5.]** |
| Based on | `ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md` (defects D1 to D13 and the gap lists), `ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md`, `ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md` |
| Code base | New indexer: branch `feat/hood-fold` (pull request 4895, open). Old lane: branch `robinhood` |

**How to read it.** Twelve phases. Each has: the files it touches, the changes, what it depends on, the risks, the tests, the completion criteria, and whether it can run on its own. Section 2 shows what can run in parallel. No effort estimates are given: none of this has been sized against a team. **[2026-11-25: thirteen phases, numbered 0 to 12. A remediation phase 13 was added after the first review. See section 5.]**

Path shorthand: `F/` = `crates/st-indexerd-evm/src/foldv3/`, `rs/` = `crates/st-indexerd-evm/src/`, `M/` = `migrations/clickhouse-robinhood/`, `K/` = `k8s/testing/evm/`, `S/` = `scripts/hood/`, `Q/` = `architect/robinhood-schema-design/evidence/phase4/queries/queries.py`.

Rules that apply to every phase: no production change without the owner's go-ahead; builds run on GitHub, not on a laptop; every new behaviour gets a test that runs against a real ClickHouse; every number reported is labelled measured or estimated. **[2026-11-25: green now means Task CI AND the real-ClickHouse workflow `hood-fold-clickhouse` on the same commit. See section 5.]**

---

## 1. The phases at a glance

| # | Phase | Kind | Blocks |
|---:|---|---|---|
| 0 | Decisions and protecting the archive | Owner decisions, infrastructure (no code) | 3, 4, 7 |
| 1 | Indexer correctness fixes | Code and one DDL migration | Everything that reads the indexer's output |
| 2 | Test and observability foundation | Code, CI | Confidence in every later phase |
| 3 | Raw capture, version 2 | Code and DDL | 4 |
| 4 | Archive export and retention | Code, job, infrastructure | 7 |
| 5 | Missing writers: quote assets, token metadata, images | Code, data seed | 9, 10 |
| 6 | Decoder completeness: pool naming, routers, launchpads, cohorts, liquidity | Code | 10 (routing), 9 (cohorts) |
| 7 | Reorganisation repair, corrections and replay modes | Code | 12 |
| 8 | Schema and statement additions | DDL, query file | 9 |
| 9 | Read API port | Code | 11, 12 |
| 10 | Trading-path port | Code | 12 |
| 11 | Live publisher and frontend | Code | 12 |
| 12 | Reconciliation, load test, rollout, retirement | Tests, operations | |

---

## 2. Dependencies and parallel work

```
 0 Decisions ──────────────┬──────────────► 3 Raw capture v2 ──► 4 Export ──┐
                           │                                               │
 1 Indexer fixes ──► 2 Tests/metrics ──┬──► 7 Repair + replay ◄────────────┘
        │                              │
        ├──► 5 Missing writers ──┐     │
        ├──► 6 Decoders ─────────┼──► 9 API port ──► 11 Publisher + frontend ──┐
        └──► 8 Statements ───────┘         │                                   ├──► 12 Rollout
                                           └──► 10 Trading path ───────────────┘
```

| Can run in parallel | Must be sequential |
|---|---|
| Phase 0 (decisions) with phase 1 (fixes) | 1 before anything that trusts stored data |
| Phases 5, 6 and 8 with each other, after 1 | 3 before 4 (nothing to export until raw rows are complete) |
| Phase 3 and 4 (archive track) alongside 5, 6, 8 (reader track) | 5 and 8 before 9 (the API needs decimals, names and final statements) |
| Phase 9 route by route, several people | 6's pool naming before 10 |
| Phase 11's publisher alongside phase 9 | 7 before 12 (no rollout without automatic repair) |
| | 12 last |

Two tracks, then, after phase 1: an **archive track** (0, 3, 4, 7) and a **reader track** (5, 6, 8, 9, 10, 11). They share only the indexer binary.

---

## Phase 0. Decisions and protecting the archive

No code. Can start today.

| Item | Detail |
|---|---|
| Decisions needed | (1) Blob before commit, or within a bounded time after (design section 5; recommended: after). (2) Archive everything, or a selection (decide after test 1 below). (3) The RPC provider and plan. (4) Where the archive lives and who owns it. (5) Which ClickHouse server and version the lane runs on. (6) Whether lifetime distinct traders and the "unknown" reason codes are still wanted (matrix section 5) **[2026-11-25: decided: 1 (after, daily), 2 (everything), 3 (public RPC while testing). Open: 4, 5, 6. See section 5.]** |
| Infrastructure | A resource lock on the archive's storage account, or a move to its own resource group. Soft delete and versioning, or an immutability policy. The producer scripts committed to a repo |
| Ask the operator | Extend the existing archive to the present with the existing selection. The gap grows about 824,000 blocks a day |
| Measurements to take (read-only) | Test 1: all logs against selected logs and calldata size, on 10,000 recent and 10,000 peak blocks. Test 10: 50 status-0 transactions from the archive against the RPC |
| Risks | The archive is deleted before it is protected. The operator or the tool is unavailable |
| Completion criteria | The six decisions written down. The archive cannot be deleted by one command. The scripts are in a repo. The two measurements are recorded |
| Independent? | Yes |

---

## Phase 1. Indexer correctness fixes

Small, and the base for everything else. Depends on nothing.

| # | Change | Files | Fixes |
|---:|---|---|---|
| 1.1 | Add `non_replicated_deduplication_window` to `ingest_log`, `tokens`, `pools`, `token_state`, `quote_prices_1m`, `reorg_log`. Add the same line to the schema generator so it cannot be forgotten on a new table | `M/0002_dedup_windows.sql` (new, `ALTER TABLE ... MODIFY SETTING`); `evidence/phase4/schema/build_schema.py` | D1 |
| 1.2 | Emit a launch or pool-created event when the stored launch position equals the event's, not only when the token is new to the registry | `F/fold.rs` (the launch and pool registration paths, around lines 1263 and 1664) | D2 |
| 1.3 | Make the sequential replay write the real hash of the last block in its final checkpoint, or remove the sequential hand-over and document the parallel path as the only one | `F/replay.rs:436`, `S/replay_archive.sh`, `docs/architecture/robinhood-v3/07-archive-replay.md` | D3 |
| 1.4 | Stop writing made-up receipt fields. Add a `receipt_known` flag to `raw_transactions`; write zeros with `receipt_known = 0` when receipts are off | `F/fetch.rs:104-118`, `F/rows.rs`, `M/0003_raw_v2.sql` (shared with phase 3) | D6 |
| 1.5 | Implement the restart guard that reads `ingest_log` for the window in doubt. Remove the full-column scan of `balances` | `F/run.rs:140-175`, `F/commit.rs` | D7 |
| 1.6 | On a window error: reload only the failed window's tokens, back off, and halt with an alert after a set number of failures | `F/run.rs:439-464`, `F/fold.rs` (`load_boot`) | D8 |
| 1.7 | Stream the registry read at boot instead of building every row as a JSON value first | `F/ch.rs:55-83`, `F/fold.rs:519-627` | D9 |
| 1.8 | A halt must not fail the liveness probe. Give `/healthz` a separate readiness answer, or remove the liveness probe from the Deployment | `F/health.rs`, `K/evm-lane.yaml` | D5 |
| 1.9 | Remove the TTL on `checkpoints` for the `ingest` lane, or keep the newest row for ever | `M/0002...` | D13 |
| 1.10 | Give `blocks.log_count` one meaning: all logs of the block. Store the archived count separately for loaded history | `S/load_archive_folder.sh`, `M/0003...` | audit 3.2 **[2026-11-25: done differently: `total_log_count` with a known flag was added (migration 0004); `log_count` keeps its meanings. See section 5.]** |

| | |
|---|---|
| Dependencies | None |
| Risks | 1.2 changes when events are emitted: a wrong condition would emit duplicates. The insert token on `token_events` is the backstop. 1.1 on a loaded database is a setting change, not a rewrite |
| Tests | A retry test that kills the process between every pair of inserts of a window and asserts every table, including `token_events` and `ingest_log` (design test 6). A hand-over test from the sequential replay. A boot of the full registry inside the pod's memory limit |
| Completion criteria | The kill test passes for every insert boundary. `ingest_log` never doubles. Live starts after either load path. The live pod boots on 2.21 million tokens within its limit |
| Independent? | Yes |

---

## Phase 2. Test and observability foundation

The audit found 116 unit tests and no test of the run loop, the commit path, a partial failure, the halt, or the hand-over. Depends on phase 1 only for the tests of the fixed behaviour.

| Change | Files |
|---|---|
| An integration test harness that starts a ClickHouse container in CI, applies `M/*.sql`, and runs the indexer against recorded windows | `crates/st-indexerd-evm/tests/` (new), a CI workflow |
| Recorded fixtures: real windows containing a launch, a graduation, a v2, v3 and v4 swap, a Flap trade with its tax event, an orphan curve trade | `crates/st-indexerd-evm/tests/fixtures/` |
| A Prometheus endpoint in the indexer: blocks behind, seconds behind, time per stage, rows per table, 429s, orphans by kind, decode errors, undecoded selected logs by emitter and topic, export lag | `F/health.rs` (extend), new `F/metrics.rs`, `K/evm-lane.yaml` |
| Alert rules: lag, halt, export lag, error loop | The observability manifests for the cluster the lane runs on |
| The recount sampler (statement K5) and the per-window audit (K4) as a low-rate job | New mode in `rs/bin/evm_fold.rs`, `F/audit.rs` (new) |
| Compile version constants: selection, decoder, router list. Write them into `ingest_log` | `F/select.rs`, `F/fold.rs`, `F/rows.rs`, `M/0004_versions.sql` |

| | |
|---|---|
| Dependencies | Phase 1 |
| Risks | A CI ClickHouse on 25.3 hides 24.8 behaviour. Run the suite on both if the lane may ever run on 24.8 |
| Tests | The harness is the test |
| Completion criteria | The retry, restart, hand-over and halt tests run in CI. Every counter the audit named is a metric. The sampler finds a deliberately corrupted state row |
| Independent? | Yes, after phase 1 |

---

## Phase 3. Raw capture, version 2

Depends on decisions 2 and 3 of phase 0.

| Change | Files |
|---|---|
| Keep every log of the window in `raw_logs`, not the selection. The selection then decides only what is decoded | `F/fold.rs:964-984`, `F/select.rs` |
| Store full calldata. New column `input` on `raw_transactions` | `F/fetch.rs`, `F/rows.rs`, `M/0003_raw_v2.sql` |
| Fetch receipts by default when the provider allows; fill the receipt columns and `receipt_known` | `F/fetch.rs`, `F/config.rs` **[2026-11-25: receipts stay OFF by default while testing (decision D3, public RPC). `receipt_known = 0` on live rows. See section 5.]** |
| Header fields: gas limit, L1 block number, total log count | `F/fetch.rs`, `F/rows.rs`, `M/0003...` |
| Check each log's block hash against the fetched header | `F/fetch.rs` (`flog_of`) |
| Reconcile the decode selection with the archive's 49 contracts and 29 topics; make it a versioned list | `F/select.rs`, `crates/st-evm-core/src/launchpads.rs` |
| Size the ClickHouse disk for the hot tail at the September peak | `K/evm-lane.yaml` or the production manifest |

| | |
|---|---|
| Dependencies | Phase 0 decisions 2 and 3; phase 1.4 |
| Risks | Raw volume several times today's, by an unknown factor until phase 0's test 1. Receipts double the RPC calls: 41 per window against 21 |
| Tests | For a recorded window: rows in `raw_logs` equal the node's log count; every transaction's `input` hashes to the node's. A replay from these raw rows reproduces the decoded rows exactly |
| Completion criteria | For every block, `count()` of its `raw_logs` equals `blocks.log_count`. `receipt_known = 1` on all live rows with the chosen provider. The indexer still commits within the lag target |
| Independent? | Of the reader track, yes |

---

## Phase 4. Archive export and retention

Depends on phase 3 and decisions 1 and 4.

| Change | Files |
|---|---|
| Test that ClickHouse can write Parquet to Blob with a token on the lane's version (design test 2). If not, add a Rust Parquet writer | A scratch container; possibly `Cargo.toml` |
| The export mode: pick the oldest finalized segment with no record; check contiguity and the hash chain; write three Parquet files; read back and compare; write the segment record; insert `archive_exports`; write the folder manifest; drop raw partitions past the retention | New `F/export.rs`; `rs/bin/evm_fold.rs` (mode); `F/rows.rs` (`archive_exports` row); `K/evm-fold-export.yaml` (new) **[2026-11-25: the unit is one whole 1,000,000-block folder exported once a day (decision D1), several Parquet files per folder. No 10,000-block segments. See section 5.]** |
| A write token for the archive container, in a secret, scoped to create and read | Cluster secrets |
| A version 2 reader for replay and backfill, beside the version 1 reader | `F/backfill.rs` (`Blob::az`, `logs_sql`), `S/_common.sh` |
| Lifecycle rule for older folders | The storage account |
| Splice: the first version 2 segment starts at the block after the extended version 1 ends | `S/` runbook |

| | |
|---|---|
| Dependencies | 3; phase 0 decisions 1 and 4 |
| Risks | Dropping a partition whose export is wrong. The read-back comparison and "drop last" are the guard. A second export job running at once: the lease of phase 7 |
| Tests | Design tests 2, 3, 4. Export a folder, drop its partitions, rebuild that folder's decoded rows from Blob into a scratch database, compare with the live rows |
| Completion criteria | Every finalized block older than 3 segments is in Blob with a verified record. A full folder rebuilt from Blob equals live. The hot tail holds at most the configured folders. Export lag is a metric with an alert |
| Independent? | Of the reader track, yes |

If the owner chooses Blob-before-commit (design option B), this phase changes: the indexer appends each window to an open segment object before its ClickHouse commit, and the export job becomes a sealing job. Measure Blob latency (design test 3) before starting.

---

## Phase 5. Missing writers

Depends on phase 1. Blocks the API port.

| Change | Files |
|---|---|
| Seed `quote_assets` (58 rows) from the compiled verified list, with class, priority and decimals. Make that list the single source: the indexer's hard-coded decimals read from it | `M/0005_quote_assets_seed.sql` or a seeding mode; `rs/verified_quotes.rs`; `F/quotes.rs:30-47` |
| The enrichment worker: for tokens without a complete `token_meta` row, most recently active first, call the contract for decimals, name, symbol, supply; for Pons tokens the media and the curve's virtual reserves; write `token_meta` | New `F/enrich.rs` or a separate binary; donor code `rs/indexer.rs:2862-3015`, `rs/http_rpc.rs`; `F/rows.rs` (`token_meta` row) |
| Image upload inside the worker: rows with an image and no key are uploaded to the CDN, then the key is written. Keep the key format `<token>.webp` | Donor `rs/image_mirror.rs`, `crates/st-common/src/image_push.rs` |
| A budget and back-off for the worker's RPC calls, separate from the indexer's | The worker's config |

| | |
|---|---|
| Dependencies | 1; a paid RPC (2.21 million tokens at 4 to 7 calls each is 9 to 15 million calls) **[2026-11-25: no paid RPC while testing (D3). No bulk fill is designed; the worker is started for active tokens in FINAL-CHECKLIST row D5. See section 5.]** |
| Risks | Decimals arrive late for many tokens after a full load: prices cannot be displayed for those tokens until resolved. No data is wrong meanwhile. A token whose contract reverts on `decimals()` must be marked resolved-as-unknown, not retried for ever |
| Tests | 200 tokens: decimals, name and symbol equal a direct contract call. A token that reverts ends in a terminal "unknown" state. Re-running the worker writes nothing new |
| Completion criteria | Every token active in the last 7 days has a complete row. Backlog and rate are metrics. `quote_assets` has 58 rows that match the compiled list |
| Independent? | Yes, after phase 1 |

---

## Phase 6. Decoder completeness

Depends on phase 1. Items are independent of each other and are listed by how much they block.

| # | Change | Files | Blocks |
|---:|---|---|---|
| 6.1 | Port pool naming from the creating transaction (`classify_v4_launch`), using the window's own logs and transactions | `F/fold.rs:1614-1756`; donor `rs/pool_lane.rs:470-509`, `crates/st-evm-core/src/launchpads.rs` | Trade routing (phase 10) |
| 6.2 | One trader rule for every venue; a versioned router list applied to Pons and pools as well as Flap | `F/fold.rs:57-67`, `355-365`, `1338` | Trader correctness |
| 6.3 | Set `graduation_market`; make a graduated Pons token's v4 pool its main market | `F/fold.rs:578`, `1739`; `F/state.rs:117` | Liquidity after graduation |
| 6.4 | v4 price from the post-swap price | `F/fold.rs:1798` (the marked follow-up) | Chart accuracy on v4 |
| 6.5 | Cohort detectors (sniper, bundler, insider) for every launchpad; write `cohort_members` with detector name and version; set the `_known` flags; keep "unknown" where no creator is named | New `F/cohorts.rs`; donor `rs/indexer.rs:160-206`; `F/state.rs:499-504`; `F/rows.rs` | The cohort strip (must not regress on Pons) |
| 6.6 | Launch decoders for the remaining launchpads, in the order product names | `F/fold.rs` dispatch; `crates/st-evm-core/src/abi/` | Creator and progress for those tokens |
| 6.7 | Liquidity for v2 (validate the written rule), then v3 and v4 (decode liquidity changes, define and validate a rule). `liquidity_known` stays 0 until each is validated against the chain | `F/fold.rs`, `F/state.rs`; `evidence/phase4/liquidity-check/check.py` | Header liquidity for pool tokens |
| 6.8 | Find where the 53,729 unplaced curve trades belong | An investigation over `raw_logs`, then a decoder or registry fix | Completeness |

| | |
|---|---|
| Dependencies | 1. 6.5 needs 6.2. 6.7 for v3 and v4 needs the pool-manager liquidity events, which are in the archive |
| Risks | Every decoder change alters history. Until phase 7's correction mode exists, the only way to apply one to the past is a full rebuild (about 2 hours for the chain, measured). 6.5: rules copied from Solana mean something different on a chain with 0.1-second blocks |
| Tests | Per decoder: recorded fixtures with the expected rows. 6.1: `pools.venue` equal to the old database for every pool in both. 6.7: stored reserves equal the contract's own at several blocks, across a graduation, for several tokens per market kind. 6.5: member sets equal the old indexer's on Pons tokens |
| Completion criteria | Per item, its test. For the phase: no venue slug the trading path routes on is missing; unplaced curve trades explained |
| Independent? | Each item, yes |

---

## Phase 7. Reorganisation repair, corrections and replay modes

Depends on phases 1 and 2. The correction mode also needs phase 4 for ranges older than the hot tail.

| Change | Files |
|---|---|
| A writer lease per database, taken by the live indexer and required by every replay, correction and export mode | New `F/lease.rs`; `rs/bin/evm_fold.rs`; a Role for Lease objects in `K/` **[2026-11-25: built as a `writer_lease` lane of `checkpoints`, not a Kubernetes Lease; there is no Role. See section 5.]** |
| Hold every block hash above `finalized` in memory; find the true fork block by walking back | `F/run.rs` (the ring that is filled and never read) |
| Compare stored hashes at `safe` and `finalized` with the chain twice a minute; a mismatch at or below `finalized` halts and pages | `F/run.rs`, `F/fetch.rs` |
| The scoped correction procedure: delete the scope's events, delete affected bar buckets and trader totals, re-decode with a run id in the tokens, refill aggregates, rebuild state for affected tokens, record the run | New `F/correct.rs`; reuses `F/buildstate.rs` (generalised from an address range to a token list); `M/0006_correction_log.sql` |
| The reorganisation repair as that procedure with scope "from the fork block", a raised fork epoch, real depth and rows removed in `reorg_log` | `F/run.rs:195-233`, `F/correct.rs` |
| A dry-run mode that decodes one block or one transaction and prints the rows | `rs/bin/evm_fold.rs` |
| The second-database rebuild and switch as a runbook and scripts | `S/rebuild_switch.sh` (new), `docs/architecture/robinhood-v3/` |
| Guards in the backfill: refuse a range that overlaps the live checkpoint; refuse a database with a live lease | `F/backfill.rs`, `S/backfill_parallel.sh` |

| | |
|---|---|
| Dependencies | 1, 2; 4 for old ranges |
| Risks | The repair is the most dangerous code in the system: it deletes. It will rarely run for real. It must be exercised on a schedule on the test cluster so it does not rot |
| Tests | Design tests 7, 8, 9. Repair at depths 1, 20 and 5,000 on the full database: every table equal to a clean load of the same blocks. A correction of one venue over 1,000,000 blocks: equal to a clean load. Two writers at once: the second refuses |
| Completion criteria | A forced fork is repaired without an operator and the database equals a clean load. `reorg_log` holds the real depth. A venue fix is applied to a range without a rebuild. No mode can write without the lease |
| Independent? | Of the reader track, yes |

---

## Phase 8. Schema and statement additions

Depends on phase 1. Small. Blocks the API port.

| Change | Files |
|---|---|
| Add `launch_time` to `token_state` (it then flows to `token_board`) and to `tokens_by_creator` | `M/0007_launch_time.sql`; `F/state.rs`; `build_schema.py` |
| A statement for the newest buy and sell fee percent | `Q/` |
| Extend H2 with quote-unit volumes for all six windows; print all six | `Q/` |
| S1: tie-break by launch position; add the batched read for launch fields and graduation | `Q/` |
| M1: a bucket parameter; regroup by kind in the API | `Q/` |
| HO1: exclude the token's curve, the pool manager, hooks and pool contracts | `Q/`, or the API |
| Add the indexer's own statements to the query file so they are type-checked and benchmarked: registry scans, hash ring, newest rates | `Q/` |
| Lifetime distinct traders, only if phase 0 says it is wanted | `M/`, `F/state.rs` |
| Re-run the type check and the benchmark for every changed statement; bind the search parameter this time | `evidence/phase4/validation/`, `evidence/phase4/ft1-tests/bench_reads.py` |

| | |
|---|---|
| Dependencies | 1; phase 0 decision 6 |
| Risks | A new state column needs every existing state row rewritten or a default that means "unknown". Use a default and let the next write fill it; back-fill launch time from `tokens` in one statement |
| Tests | The existing validation scripts; the benchmark on the loaded database |
| Completion criteria | Every API need in the migration matrix has a statement. All statements type-check. The ones not yet measured (D1, D2, P1, P2, S1, S2, QR1, T1) have a measured cost |
| Independent? | Yes, after phase 1 |

---

## Phase 9. Read API port

Depends on phases 5 and 8. The largest piece of work.

| Change | Files |
|---|---|
| A reader for the new schema: 256-bit integers as strings, fixed bytes as hex, one place that converts | New `rs/read_v3.rs`, reusing `F/ch.rs` |
| The database as a setting, not a literal | `rs/bin/evm_api.rs:37` |
| Routes, one at a time, each behind a per-route switch so old and new can be compared on the same server: board, token row, header and windows, tape, candles, holders, top traders, dev tokens, marks, search, status, the open bundle, funding, balances | `rs/http_server.rs` (14 handlers), `rs/read.rs` (replaced), `rs/candles.rs`, `rs/tape.rs` |
| Response builders: raw to display with decimals from `token_meta` and `quote_assets`; dollar figures from stored rates; keep every JSON field name | `rs/http_server.rs:541-3550` |
| A cache for immutable reads (token identity) and for metadata | `rs/http_server.rs` |
| Remove: the wanted-set publisher, the in-memory rate refresher, the view-marker read, the routes with no caller | `rs/wanted.rs`, `rs/quote_usd.rs`, `rs/bin/evm_api.rs` **[2026-11-25: not done. Two routes have no switch yet and the live frames still come from the old indexer (task N-06). See section 5.]** |
| New: a dollar unit on candles; an early-buyers route | `rs/http_server.rs`, `rs/candles.rs` |

| | |
|---|---|
| Dependencies | 5 (no number can be scaled without decimals), 8 |
| Risks | Meaning changes reach users: 7-day counters become lifetime, the trader changes, dollar figures stop moving with today's rate. Product must sign off on the list in the migration matrix, section 7. A token with no metadata yet must render as "unknown", not as zero or a broken row |
| Tests | Per route: a parity run of old against new on the same server over the overlap, with the intended differences excluded and every other difference explained. Contract tests on the JSON shape. A load test at the frontend's polling rates |
| Completion criteria | Every route serves from the new database. Parity differences are only the listed ones. p95 per route is measured under polling load while the indexer writes |
| Independent? | Routes are independent of each other |

---

## Phase 10. Trading-path port

Depends on phase 6.1 and on the state the indexer writes. Small and sensitive.

| Change | Files |
|---|---|
| Rewrite the 4 SQL constants for the new tables and byte parameters | `crates/st-api/src/hood/adapters.rs:36-67`, `353-379` |
| Zero address means "none" for a curve; keep zero as native ETH for the quote | `adapters.rs:318-330`, `crates/st-api/src/hood/route.rs:51-52` |
| Read `graduated` from state; refuse when the state row is older than a set number of blocks | `adapters.rs`, `crates/st-api/src/hood/trade.rs:401` **[2026-11-25: the rule built is: valid up to the later of the row and the fold checkpoint, because a quiet token keeps an old `as_of_block`. Review finding F13 is open (task N-07). See section 5.]** |
| Pools of a token from the by-token copy | `adapters.rs:52-59` |

| | |
|---|---|
| Dependencies | 6.1 (venue slugs), 1 |
| Risks | **Live routing changes.** Graduated Pons tokens start routing to their pool and graduated Flap tokens to the Flap DEX, because the graduated flag becomes true for the first time. A wrong venue slug refuses trades |
| Tests | The route table in `route.rs` run with real tokens of every kind: Pons before and after graduation, Flap before and after, a direct pool launch, Doppler, Long.xyz. A dry-run quote for each. Fail-closed behaviour when ClickHouse is slow |
| Completion criteria | Every row of the route table passes with a real token. No token tradable today becomes refused, unless product accepts it |
| Independent? | Of phase 9, yes |

---

## Phase 11. Live publisher and frontend

Depends on phase 5 for decimals. The publisher can be built alongside phase 9.

| Change | Files |
|---|---|
| A publisher in the new indexer that emits the 8 frame kinds after each commit, with a monotonic sequence and a restart-visible epoch | New `F/publish.rs`; donor `rs/publisher.rs:198-506`, `rs/vitals.rs`, `rs/board_cards.rs`; `K/evm-lane.yaml` (Redis setting) **[2026-11-25: wrong since decision D8. Frames are pushed from the chain head the moment an event is seen, never after the commit (task T11a, study S01). See section 5.]** |
| Decide the latency model: frames after commit are about 2 seconds behind the block. The old fast path flushed about 150 ms after a socket log. If that is not acceptable, a head-following pre-commit feed is a separate design | Product decision **[2026-11-25: decided: D8 and L1 to L4. No added delay at all; a trade whose trader is not in the log is sent at once with the trader pending. See section 5.]** |
| Frontend: the dollar chart toggle, the early-buyers tab, the venue against launchpad field mismatch, "unknown" states for cohorts and liquidity, lifetime counters labelled as such | `trenchers_fe`: `lib/hood-api.ts`, `lib/hood-row-adapter.ts`, `lib/terminal-source.tsx`, `components/terminal/terminal-chart-toolbar.tsx` |

| | |
|---|---|
| Dependencies | 5; 9 for the polled side |
| Risks | The chart's live bar and the tape come from frames, not from polls. Without a publisher the live edge stalls between polls |
| Tests | Frame shapes byte-compatible with what the frontend parses. A session that receives both a poll and a frame orders them correctly. A restart is visible to the frontend through the epoch |
| Completion criteria | The token page and the board update live from the new indexer with the old one stopped |
| Independent? | The publisher, yes |

---

## Phase 12. Reconciliation, load test, rollout and retirement

Last. Depends on everything above.

### 12.1 Acceptance criteria for the migration

Every row must be met and recorded before the old lane is switched off.

| Area | Criterion | How it is checked |
|---|---|---|
| Block completeness | Every block from 0 to the checkpoint is present exactly once | `count()`, `uniqExact`, min and max on `blocks` |
| Transaction completeness | Transactions per block equal the header's count | `raw_transactions` against `blocks.tx_count`; archive rows against the manifest |
| Event completeness | Logs per block equal the header's total, for version 2 ranges | `raw_logs` against `blocks.log_count` |
| Archive | Every finalized block older than 3 segments is in Blob; each segment's hash matches its record; the chain of segments is continuous | The export job's verification; a nightly re-hash of a sample **[2026-11-25: read "folders of 1,000,000 blocks, exported daily" for "segments" (D1). See section 5.]** |
| Trade counts | Trades stored equal trades decoded; the trade count carried by both bar tables and trader totals equals the row count of `trades` | Existing checks (403,897,664 on all four at the last load) |
| Token and pool counts | Equal between a sequential and a parallel load on a range; equal to a recount of creation events from the archive | The compare script; a count by event signature |
| Volume | Per token, stored quote and dollar volume equal a recount from `trades` | The state recount, every token |
| Dollar pricing | Every trade's rate equals the rate table's previous closed minute; a sample of ETH rates is within a stated tolerance of an outside source | A join; a sample comparison (never done so far) |
| Trader attribution | For a sample per venue, `trader` equals the rule applied to the raw event | Fixtures and a sample |
| Token state | State equals a recount for every traded token | Existing check (1,801,687 of 1,801,687) |
| Board counters | Board rows equal state rows for the active set | A join of `token_board` and `token_state` |
| Holders | Holder count equals the count of positive balances with the exclusions, on a sample; balances equal the contract's own `balanceOf` on a sample | Existing check (300 of 300); a new sample against the chain |
| Liquidity | For each market kind marked known: stored reserves equal the contract's at several blocks | The liquidity check script, several tokens per kind |
| Unplaced events | Counted, explained, under a stated threshold | The orphan counters |
| Reorganisation corrections | After a forced fork at depths 1, 20 and 5,000, every table equals a clean load | Phase 7's test |
| Replay consistency | A folder rebuilt from Blob equals live; two full rebuilds give identical tables | The compare script |
| API parity | Each route's differences from the old API are only the listed, intended ones | Phase 9's parity run |
| Idempotency | The kill test passes at every insert boundary | Phase 1's test |

### 12.2 Performance to measure before rollout

| Measurement | Why |
|---|---|
| The September peak (about 70 million logs a day) replayed through the live path at real time, for several days | The only evidence so far is hours near the head in a quiet period |
| Active parts per table and merged bytes per inserted byte during that run | The read floor and merge health under live writes |
| The read benchmark during that run, with concurrent clients at the frontend's polling rates | Reads were measured with no writes and one client |
| Export throughput and lag during that run | Not built yet |
| Catch-up speed with the chosen provider after an hour's stop | 6.5 to 8.5 blocks a second on the public endpoint is not enough |
| Indexer memory with the full registry, live | 6.7 GiB measured in backfill; the live limit is 3 GiB |
| Everything on the ClickHouse version the lane will run on | All tests ran on 25.3.8 |

### 12.3 Rollout

| Step | Action | Rollback |
|---:|---|---|
| 1 | Extend the archive to the present; rebuild the test database from it; start the new indexer; let it run beside the old one | Stop the new indexer |
| 2 | Run the acceptance checks and the load test | |
| 3 | Switch the read API route by route on the test tenant | Flip the route's switch back |
| 4 | Switch the trading path on the test tenant; run the route table | Revert the 4 statements |
| 5 | Switch live frames to the new publisher | Restart the old indexer's publisher |
| 6 | Decide where production runs; create the database there; load it; repeat steps 1 to 5 | The old lane is still deployed |
| 7 | Keep the old lane running and unused for an agreed period | |
| 8 | Retire | Not reversible: do it last |

### 12.4 Retirement, in one change

| Remove | Files |
|---|---|
| The old indexer and its helpers | `rs/indexer.rs`, `rs/indexer/`, `rs/writer.rs`, `rs/holder_ledger.rs`, `rs/pool_lane.rs`, `rs/pool_lane/`, `rs/publisher.rs`, `rs/vitals.rs`, `rs/board_cards.rs`, `rs/wanted.rs`, `rs/quote_usd.rs`, `rs/image_mirror.rs`, `rs/bin/evm_indexer.rs`, `rs/bin/evm_probe.rs` |
| The old read code | `rs/read.rs`, `rs/candles.rs`, `rs/coalesce.rs`, `rs/tape.rs` |
| Old migrations, and the pins on them | `migrations/clickhouse/0051` to `0072`, `0190` to `0197` (the `pulse_evm` ones); the list and hash pins in `crates/st-indexer/src/persistence/clickhouse.rs`; `.github/workflows/pulse-evm-clickhouse.yml`; `scripts/ci-pulse-evm-acceptance.sh` |
| Deploy wiring | The old loop and the view pass in `K/migrate.sh`; the old Deployment in `K/evm-lane.yaml`; image targets in `.github/workflows/build-images.yml` and `deploy-ft-1st.yml`; give the new indexer its own image target |
| Documents | Mark `docs/architecture/pulse-evm-schema.md`, `st-indexerd-evm.md` and `hood-v2.md` as superseded |
| Data | Drop `pulse_evm` after the agreed period |

Keep, because the new indexer imports them: `rs/venues/`, `rs/abi.rs`, `rs/http_rpc.rs`, `rs/rpc.rs`, `rs/retry.rs`, `rs/onchain_quotes.rs`, `rs/verified_quotes.rs`, `rs/transport.rs`, `rs/ch_auth.rs`.

---

## 3. Risks across the whole plan

| Risk | Phase | Mitigation |
|---|---|---|
| The archive is lost before it is protected | 0 | Do phase 0's infrastructure items first |
| No provider can serve full blocks, all logs and receipts at 10 blocks a second at an acceptable cost | 0, 3 | Decide early; the fallback is receipts off with `receipt_known = 0` |
| "Everything" is too large to archive | 0, 3 | The sampling test before committing; the fallback in the design, section 4.3 |
| Decoder changes pile up before the correction mode exists | 6, 7 | Batch decoder changes and apply them with one full rebuild, which takes about 2 hours |
| Meaning changes surprise users | 9 | Product sign-off on the list; label lifetime counters |
| Trade routing regresses | 10 | The route table with real tokens; staged switch |
| The repair code rots | 7 | A scheduled forced-fork run on the test cluster |
| The lane ends up on ClickHouse 24.8 without tests | 12 | Decide the server in phase 0 |
| Pull request 4895 grows without review | All | Merge it after phase 1, then land each phase as its own pull request **[2026-11-25: superseded. 19 task pull requests were merged into `feat/hood-v3`; how that branch is promoted is decision DN-23. See section 5.]** |

---

## 4. What can start now, with no decision pending

| Work | Phase |
|---|---|
| Protect the archive and get the scripts into a repo | 0 |
| The two read-only measurements (log and calldata sampling; status spot-check) | 0 |
| The de-duplication setting, the lost-event fix, the hand-over fix, the halt fix | 1 |
| The integration test harness and metrics | 2 |
| The `quote_assets` seed | 5 |
| Pool naming and the router rule | 6 |
| The statement fixes | 8 |

Everything else waits on a phase 0 decision or on one of these.

---

## 5. State and changes since 2026-11-24

Written 2026-11-25 by task TR1. The text above is the plan of 2026-11-24 and is kept as history. Where it is now wrong, a dated note stands beside the line. This section is the current state. Task states are from `orchestration/state.json` as read at 2026-11-25 about 01:35; `PROGRESS.md` is regenerated every 2 minutes and is the live copy. The full triage is `review/TRIAGE-open-items.md` and `orchestration/triage.json`.

### 5.1 Where the work stands

| Fact | Value | Source |
|---|---|---|
| Integration branches | `feat/hood-v3` (backend, from `feat/hood-fold`), `hood-v3-fe` (frontend, from `ft-1-hood`) | `orchestration/README.md` |
| Tip of `feat/hood-v3` | `31356c8478` since 01:31 (FIX2, pull request 4954). The code lines cited by the triage were read at `6992036169`, one merge earlier | `git ls-remote`, `orchestration/logs/master.log` |
| Last commit with Task CI and the ClickHouse workflow both green | `03a2bf5cef` | `orchestration/integ.json` |
| ClickHouse workflow on `6992036169` | green, 21 of 21 tests, 16 against ClickHouse 25.3 (run 45470959323) | review 2 |
| Task CI | Red on one unit test of T03 at `1e91402fa6`; it never ran on `6992036169`. FIX2 repaired the test, Task CI green on its branch (run 45472356571), merged 01:31. The integration build of `31356c8478` was running when this was written | review 2, `status/FIX2.json`, master log |
| Verdict of review 2 | ClickHouse checks pass. NOT ready for full integration testing until Task CI and the ClickHouse workflow are green on one commit. Historic pool naming (F03) blocks any load that is kept | `review/REVIEW-2-after-fixes.md` |
| Old lane | Unchanged and still the only thing any reader uses. Every new path is behind a switch that is off | review 1 section 8 |
| Production | Not touched. No production manifest exists for this lane | audit section 8 |

### 5.2 Every task that exists now

36 tasks: 24 done, 9 pending, 3 running. The original plan had 23 (T01 to T12c). Added since: FIX1 and FIX2 (integration build fixes), R01 to R05 (remediation after review 1), RV2 (review 2), Q01 (statements on a real server), S01 (real-time study), TR1 (this triage), and at 01:21 on 2026-11-25 T11c (frontend: trader pending) and T11m (measure the live path).

| Task | Phase | Title | State | Pull request | Waits for, or note |
|---|---:|---|---|---|---|
| T01 | 1 | Indexer correctness fixes | done | solana-terminal #4930 |  |
| T02 | 2 | Integration test harness, metrics, version constants | done | solana-terminal #4940 |  |
| T03 | 3 | Raw capture version 2 | done | solana-terminal #4951 | merged after the last green build; its unit test is what FIX2 repairs |
| T04 | 4 | Archive export job and version 2 reader | pending |  | parked by GOAL.md. D4 and FLAG_archive_protected are open (DN-01, DN-02) |
| T05a | 5 | Quote assets seed | done | solana-terminal #4929 |  |
| T05b | 5 | Token metadata enrichment worker and image upload | done | solana-terminal #4939 | the worker has never run: replicas 0; FINAL-CHECKLIST row D5 starts it |
| T06a | 6 | Pool naming, one trader rule, graduation market, v4 price | done | solana-terminal #4932 | live naming only; history naming is N-01 |
| T06b | 6 | Cohort detectors | done | solana-terminal #4936 |  |
| T06c | 6 | Launch decoders for the remaining launchpads | pending |  | parked by GOAL.md. D7 is open (DN-05) |
| T06d | 6 | Liquidity for v2, then v3 and v4 | done | solana-terminal #4938 |  |
| T06e | 6 | Find where the 53,729 unplaced curve trades belong | pending |  | parked by GOAL.md; a retry had been requested at 01:29 |
| T07a | 7 | Writer lease, reorganisation repair, scoped corrections | done | solana-terminal #4945 |  |
| T07b | 7 | Second-database rebuild and switch; backfill guards | pending |  | parked by GOAL.md. T04 |
| T08 | 8 | Schema and statement additions | done | solana-terminal #4933 |  |
| T09a | 9 | API foundation: new reader, database setting, board, token row, header | done | solana-terminal #4941 |  |
| T09b | 9 | API: tape, candles, marks, status | done | solana-terminal #4944 |  |
| T09c | 9 | API: holders, top traders, dev tokens, search, open bundle, early buyers | done | solana-terminal #4943 |  |
| T10 | 10 | Trading path: four statements on the new schema | done | solana-terminal #4935 | the switch is off; never run on a server (N-07) |
| T11a | 11 | Live push from the chain head, built from study S01 | running |  | third try started 01:21 on a brief rewritten from study S01 and decisions L1 to L4 |
| T11c | 11 | Frontend: trader pending on live trades, trader update frame | pending |  | T11a |
| T11m | 11 | Measure the live path on the test cluster: latency, reliability, recovery | pending |  | T11a, APPROVE_live_latency_test_on_test_cluster (DN-24) |
| T11b | 11 | Frontend: dollar chart, early buyers, unknown states | done | trenchers_fe #13495 |  |
| T12a | 12 | Reconciliation suite and recount sampler | pending |  | parked by GOAL.md. T04, T11a |
| T12b | 12 | Peak load test on the test cluster | pending |  | parked by GOAL.md. T12a, APPROVE_load_test (DN-06) |
| T12c | 12 | Retire the old lane | pending |  | parked by GOAL.md. T12b, APPROVE_retirement (DN-07) |
| R01 | 13 | F01: Flap launch registered as a plain v2 pool token | done | solana-terminal #4946 |  |
| R02 | 13 | F04/F05: metadata worker terminal-state handling | done | solana-terminal #4948 |  |
| R03 | 13 | F07/F08: make the ClickHouse tests prove what they claim | done | solana-terminal #4950 | merged after the last green build |
| R04 | 13 | F02: the real ClickHouse job must gate; why did all runs fail | done | solana-terminal #4947 |  |
| R05 | 13 | F03: investigate historic pool naming (report only) | done |  | report only: `review/F03-historic-pool-naming.md`. The fix is new task N-01 |
| RV2 | 13 | Fresh independent test report after the fixes | done |  | report only: `review/REVIEW-2-after-fixes.md`. Verdict: not ready yet |
| Q01 | 13 | Run every new-schema statement on the real test ClickHouse | running |  | its report must be triaged when it lands |
| S01 | 13 | Study: real-time data in the Solana indexer and the existing Robinhood indexer | done |  | report only: `review/S01-realtime-architecture-solana-and-robinhood.md` |
| TR1 | 13 | Triage every open item; update the roadmap; nothing may be lost | running (this session) |  | this task. Documents only |
| FIX1 | 0 | Fix the integration build | done | solana-terminal #4934 |  |
| FIX2 | 0 | Fix the integration build | done | solana-terminal #4954 | merged 01:31 as 31356c8478; the integration build of that commit was running |

The state `done` is the master script's word: the session ended with a status file and, for code tasks, its pull request was merged into the integration branch. It does not mean proven on data. What each task left open is in the triage.

### 5.3 Decisions

Made (text in `orchestration/decisions.json`):

| Key | Decision | Date |
|---|---|---|
| D1 | Raw rows go to ClickHouse first, in the same commit. A daily job exports each finished 1,000,000-block folder to Blob once it is finalized, verifies it by reading it back, and only then may the ClickHouse partition be dropped. No 10,000-block segments | 2026-11-25 |
| D2 | Archive everything: all logs, full calldata, transaction and block metadata. New coverage does not repair history | 2026-11-24 |
| D3 | While testing: the free public RPC for all reads, plus the QuickNode WebSocket as a head signal. No paid RPC. Receipts off by default. A paid RPC is chosen at the production gate (DN-21) | 2026-11-25 |
| D8 | No added delay at all. Live updates are pushed the moment an event is seen at the chain head, never after the database commit | 2026-11-25 |
| L1 (in D8, amends D3) | The QuickNode WebSocket log subscription is used for the trade events while testing. Rows in ClickHouse still come only from the ordered HTTP fetch | 2026-11-25 |
| L2 (in D8) | A trade is published at once. If the trader is not in the log it is marked pending, the transaction is fetched in the background and an update frame follows. A router is never shown as the trader | 2026-11-25 |
| L3 (in D8) | Card update limit 0. No intentional delay or batching. Measure load before adding any limit | 2026-11-25 |
| L4 (in D8) | Holders and cohorts are pushed after the ClickHouse commit in the first version | 2026-11-25 |
| Completion rule (in D8) | The live path is not complete until its end-to-end latency, reliability and recovery are measured on the test cluster | 2026-11-25 |
| FLAG_test_clickhouse_available | Yes: testing cluster `staging`, namespace ft-1, pod clickhouse-evm-0, read and test use only | 2026-11-25 |
| PLAN_test_database | Option A: keep every database for now; never delete `pulse_evm`; finish the fixes and get a fresh review; only then delete the stale new-schema databases; rebuild from the raw history already in Blob; start live from the right block. One clean database | 2026-11-25 |

Still open. DN-01 to DN-07 and DN-24 are empty keys of `decisions.json`. The others were raised by the agents and the reviews and are not keys yet. `GOAL.md` parks all of them except DN-24; they are listed so that none is lost, not to be raised now. Numbers left unused: DN-08 to DN-11 (decided as L1 to L4 above), DN-16 (parked with N-01), DN-17 (accepted for testing by FINAL-CHECKLIST row D3), DN-22 (FINAL-CHECKLIST row D5).

| Id | GOAL.md | Question | Recommendation | Blocks |
|---|---|---|---|---|
| DN-01 | parked | Where does the raw archive live, who owns it, and who runs the producer tool (D4)? | A dedicated account in its own resource group, an owner named in decisions.json, the producer scripts committed to a repo, and a write token scoped to create and read. | T04, T07b, T12a |
| DN-02 | parked | Is the existing archive protected against deletion (FLAG_archive_protected)? | Lock and soft delete today; it needs no code and review R05 shows the archive is the only source for history. | T04 |
| DN-03 | parked | Which ClickHouse server and version does the lane run on, and where does production run (D5)? | Its own server on 25.3, the version every test ran on. If 24.8 or replication is wanted, re-run the harness and the playbook tests there first. | T12b, N-19 |
| DN-04 | parked | Are lifetime distinct traders and the reason codes for unknown still wanted (D6)? | Header only for traders (the T08 proposal), nothing on the board, and no reason codes: the three _known flags are enough. | N-06 |
| DN-05 | parked | In which order are launch decoders built for the remaining launchpads (D7)? | By share of v4 pools in the R05 sample (estimate): Doppler 16.6 percent, Long.xyz 5.1, Pools Instant 3.8, Letscash 1.3, Clanker 1.1. Product may reorder. | T06c |
| DN-06 | parked | May the load test and the full-size checks run on the test cluster (APPROVE_load_test)? | Yes, after N-17 and T12a. | T12b, N-16 |
| DN-07 | parked | May the old lane be retired (APPROVE_retirement)? | Not yet. Decide after N-19 and an agreed period with the old lane unused. | T12c |
| DN-12 | parked | For a v3 or v4 pool, is liquidity the virtual reserves at the current price, or the tokens the pool holds? | Stay unknown until five such tokens are compared with what Axiom shows (04j test T14), then choose the one that matches. | N-03, N-09 |
| DN-13 | parked | What is the value of ST__HOOD_TRADING__TOKENS_STATE_MAX_AGE_BLOCKS? | Measure the fold lag on the rebuilt database first; start from 600 blocks (about 60 s, an estimate). | N-07 |
| DN-14 | parked | How is a token or pool delisted on the new schema? | A small operator table read by T1 and P2. It needs no fold change and no rewrite of history. | N-07 |
| DN-15 | parked | Cohort rules: keep the old thresholds, and judge tokens that have no creator? | Keep the old values until the member sets are compared with the old lane (N-08), then decide. Any change raises the detector version. | N-03, N-09 |
| DN-18 | parked | Make hood-fold-clickhouse a required check on feat/hood-v3? | Yes, after N-13 makes the master wait for checks. The command is in 12-clickhouse-ci-gate.md section 4. | N-13 |
| DN-19 | parked | How are agent fixes logged in the Fixes tracker, and do task pull requests need a Linear issue? | Log the three entries by hand when the lane first runs on a tenant (N-19), check by hand. One umbrella Linear issue for the program. | N-19 |
| DN-20 | parked | Does product accept the meaning changes users will see? | Accept, with two changes to consider: count trades in every quote on holder and early-buyer rows, and decide whether an outside rate may be used when no on-chain rate exists. | N-06, N-12, N-19 |
| DN-21 | parked | Which paid RPC provider and plan for production (D3, second half)? | At the production gate. Then flip RECEIPTS_BY_DEFAULT and run design test 5. | N-19 |
| DN-23 | parked | How are feat/hood-v3 and hood-v3-fe promoted, and who reviews that? | One pull request each after review 3 (N-18) passes, reviewed by a person. | N-19 |
| DN-24 | on path | May the live path be measured on the test cluster (APPROVE_live_latency_test_on_test_cluster)? | Yes, after T11a and N-17. The owner rule is that the live path is not complete until latency, reliability and recovery are measured. | T11m |

### 5.4 Corrections to the original plan

| # | The plan above says | What is true now | Why |
|---:|---|---|---|
| 1 | Twelve phases | Thirteen phases, 0 to 12. Plus a remediation phase 13: R01 to R05, RV2, Q01, S01, TR1, FIX1, FIX2 | Counting error in the plan; review 1 added work |
| 2 | Phase 11: a publisher that emits frames after each commit; the latency model is a product decision | Live push from the chain head. A separate live task decodes socket logs and publishes in the same turn. It never writes ClickHouse. The commit loop tells it what was committed and it reconciles | Decision D8; study S01 shows both existing systems publish before the durable write |
| 3 | Phase 11: the same 8 frame shapes, no frontend change for the publisher | The frame contract changes: a trade frame may carry a pending trader, and a trader-update frame follows. That needs frontend task T11c. The live path counts as complete only after T11m measures it | Decision L2 and the completion rule |
| 4 | Phase 4: export sealed 10,000-block segments, about 45 minutes after the commit | A daily export of whole 1,000,000-block folders (about 1.2 days of blocks), several Parquet files per folder, verified by reading back before any partition is dropped | Decision D1 |
| 5 | Phases 0, 3, 5: a paid RPC; receipts on by default; 9 to 15 million metadata calls | The public RPC in testing. Receipts off (`RECEIPTS_BY_DEFAULT = false`), receipt columns written with `receipt_known = 0`. No bulk metadata fill and no fast catch-up is designed | Decision D3 |
| 6 | Rules: builds run on GitHub | Green means Task CI AND the real-ClickHouse workflow `hood-fold-clickhouse` on the same commit. The master script sets `green_sha` only then | Review 1 finding F02: Task CI skips the ClickHouse tests |
| 7 | Phase 7: a Kubernetes Lease with a Role | A `writer_lease` lane in `checkpoints` with a heartbeat | The repo has no Kubernetes client (T07a) |
| 8 | Phase 1.10: one meaning for `blocks.log_count` | `total_log_count` with a known flag was added instead | T03 chose not to change an existing column |
| 9 | Phase 3: every log in `raw_logs` | Built behind `ST_EVM_FOLD_RAW_ALL_LOGS`, off by default until the volume is measured (N-15). The decode selection is version 2 and holds the whole archive selection | T03 |
| 10 | Phase 6.1: pool naming is ported | True for live windows only. A replay or backfill names about 10.5 percent of v4 pools wrongly (estimate, report R05). The archive holds every input; the readers drop it | Review 1 F03, report R05; fix is N-01 |
| 11 | Phase 6.5: cohort detectors | Live only. Phase C of the backfill writes all three `_known` flags as 0, so history has no cohorts | T06b; fix is N-09 |
| 12 | Phase 6.7: liquidity for v3 and v4 | Tracked and equal to the contract, but not claimed: what "liquidity" means there is an owner decision | T06d; DN-12 |
| 13 | Phase 9: 14 routes behind switches; remove the wanted-set publisher and the rate refresher | 13 route names have a switch. `/board` and `/tokens/{token}/trades` do not. Nothing was removed | T09b, T09c; N-06 |
| 14 | Phase 10: refuse when the state row is older than a set number of blocks | Valid up to the later of the row and the fold checkpoint; the limit has no default | T10; F13, DN-13 |
| 15 | Phase 12.3 step 1: extend the archive, rebuild the test database | Rebuild from the raw history already in Blob, do not download history again; the blocks after the archive end are not fetched in testing and the lag will not close on the public RPC (FINAL-CHECKLIST row D3) | PLAN_test_database; DN-17 |
| 16 | Risk: pull request 4895 grows without review | 19 task pull requests were merged into `feat/hood-v3` by the master script after CI, with two independent reviews of the branch. No person has reviewed it and nothing is promoted | DN-23, N-18 |

### 5.5 Proposed new tasks

From the triage. None is in `plan.json` yet; the master writes the briefs from `orchestration/triage.json`. Listed in the order they would start. The GOAL.md column says whether the owner wants the task worked now; a parked task must not be started.

| Id | Severity | GOAL.md | Title | Repo | Depends on | Needs |
|---|---|---|---|---|---|---|
| N-13 | blocker | on path | Master script: start tasks only from a green branch; wait for checks before a merge | none | nothing | none |
| N-01 | before production | parked | History pool naming: the backfill registry pass and the replay pass the launcher evidence | st | T03, FIX2 | none |
| N-15 | before production | parked | Read-only chain measurements (public RPC, no cluster) | none | nothing | none |
| N-17 | blocker | on path | Run and record FINAL-CHECKLIST sections B to D: rebuild the test database from Blob, check it, start live | none, cluster | FIX2, Q01 | FLAG_test_clickhouse_available, PLAN_test_database |
| N-02 | before production | parked | A retried or restarted window writes the same rows: rate book seed, open minute, insert token | st | R03, FIX2 | none |
| N-04 | before production | parked | Versions, ingest_log and seed hygiene | st | FIX2 | none |
| N-03 | before production | parked | Fold correctness, round 2: pool contracts, routers, main market, reorg leftovers | st | N-15 | none |
| N-09 | before production | parked | Backfill phase C builds cohorts and v3 and v4 liquidity | st | N-03 | none |
| N-05 | before production | parked | Enrichment worker, round 2 | st | Q01 | none |
| N-06 | before production | on path | Read API, round 2 | st | Q01, T11a | none |
| N-07 | before production | parked | Trading path, round 2 | st | Q01, N-01 | DN-13, DN-14 |
| N-10 | before production | parked | Harness tests the agents listed as missing | st | R03, FIX2 | none |
| N-14 | before production | parked | Metrics and alert rules for the lane | st | T11a | none |
| N-08 | before production | on path | Old against new data comparison on the test ClickHouse (checklist E4) | none, cluster | N-17, Q01 | FLAG_test_clickhouse_available |
| N-16 | before production | parked | Full-size checks on the test cluster | none, cluster | N-17, T12a | FLAG_test_clickhouse_available, APPROVE_load_test |
| N-12 | before production | on path | Frontend, round 2 | fe | T11b, T11c, N-06 | none |
| N-18 | before production | parked | Independent review 3: code no review has read | none | T11a | none |
| N-19 | before production | parked | Rollout runbook: switch the test tenant, then promote the branches | none, cluster | N-17, N-06, N-07, N-08, N-12, T11a, T12a | DN-23 |
| N-11 | later | parked | Bring documents, the schema generator and the statement file in line with the code | st | N-04, N-06, N-07 | none |

Tasks already in the plan whose brief must be widened before they run (the text to add is in `triage.json` under `existing_task_amendments`):

| Task | Add |
|---|---|
| FIX2 | Review 2 verdict: the ClickHouse checks pass on 6992036169 (run 45470959323, 21 of 21) but the branch is not ready, because Task CI was red on one unit test T03 added (run 45469526313). FIX2 fixed the test: Task CI green on 235817a00d (run 45472356571), which also covers the clippy and unit tests of R03. PR 4954 was merged at 01:31 as 31356c8478 and the integration build of that commit was started; its result was not known when this was written. Left to do: read both workflows green on 31356c8478, then rerun the review verdict, which PLAN_test_database step 4 needs. |
| Q01 | Q01 is running. It applies the missing migrations to the test database, runs every statement of queries.py, read_v3.rs, robinhood_directory.rs and the enrichment worker, and measures them. Read its report when it lands and triage its failures. |
| T06e | T06e is running (report only). Its proposed decoder or registry fix will need a task of its own. |
| T11a | T11a is running (third try, started 01:21) on a brief rewritten from study S01 and decisions L1 to L4. When it lands, check what it delivers against the 21 corrections of S01 section 7, the token_meta reader, the chain-wide resync, the REDIS_URL wiring of the evm-fold container (evm-lane.yaml has it only at :298 and :587 at the checked commit) and the tests S01 lists. |
| T11m | T11m is in the plan since 01:21 and waits for T11a and the approval key (DN-24). The owner rule is that the live path is not complete until these are measured on the test cluster. It should also verify that the QuickNode log stream is reliable and what the plan costs (L1). |
| T04 | T04 is pending on D4 and FLAG_archive_protected (DN-01, DN-02). Add to its brief: prove a folder holds every log with sum(blocks.total_log_count) = count(raw_logs) and write selection all only for such folders; the version 2 loader must fill gas_limit, total_log_count and input; the three live Blob tests (design tests 2, 3, 4); an export lag metric. |
| T06c | T06c is pending on D7 (DN-05). |
| T07b | T07b is pending on T04. Add to its brief: a correction that re-decodes from the Blob archive (T07a left it out); refuse a replay or live range that overlaps blocks the parallel backfill already folded (it would double token_events); let replay_archive.sh and backfill_parallel.sh rely on the lease instead of the replica check (scripts/hood/replay_archive.sh:48, backfill_parallel.sh:37). |
| T12a | T12a is pending on T04 and T11a. It owns the 18 acceptance rows, the K4 and K5 jobs, and the comparisons the playbook lists (bars and realized profit against a recompute, dollar values against an outside source, parallel against sequential load). |
| T12b | T12b is pending on T12a and APPROVE_load_test (DN-06). It owns the seven measurements of roadmap 12.2 and the playbook gaps on merges, views, TTL and concurrent reads. It should also decide whether the tape and the bars need a cache. |
| T12c | T12c is pending on T12b and APPROVE_retirement (DN-07). |

### 5.6 Future dependencies, in order, up to production

| Stage | GOAL.md | What must be true | Tasks | Decisions |
|---:|---|---|---|---|
| 1 | on the path | One commit of `feat/hood-v3` has Task CI and the ClickHouse workflow green, and the master cannot start work from a red branch (GOAL step 1, checklist A1) | the integration build of `31356c8478` (FIX2 is merged), N-13 | none |
| 2 | on the path | Every new query runs on a real database and what fails is fixed (GOAL step 2, checklist A2, A3) | Q01, then the Q01 part of N-06 | none |
| 3 | on the path | One clean test database: stale databases deleted, migrations 0001 to 0010 applied, history rebuilt from Blob, data checked, live running from the hand-over block, metadata worker started (GOAL steps 3 to 5, checklist B, C, D) | N-17 (an operator run; images built from the green commit, checklist A4) | none |
| 4 | on the path | The API serves from the new database and is compared with the old one on the overlap (GOAL step 6, checklist E) | N-06 (part), N-08, N-12 (part) | none |
| 5 | on the path | Live updates with no added delay, measured on the test cluster (GOAL step 7, checklist F) | T11a, T11c, T11m | DN-24 |
| 6 | parked | History labels, cohorts and liquidity for history, and the open fold, worker and trading-path defects are closed; then a second rebuild or a correction run | N-01, N-09, N-02, N-03, N-04, N-05, N-07, N-10, N-14, N-15 | DN-12 to DN-15, DN-04 |
| 7 | parked | Raw data reaches Blob daily and a rebuild into a second database is scripted | T04, T07b | DN-01, DN-02 |
| 8 | parked | Acceptance is measured: 18 criteria, full-size checks, the peak load test; a third review reads the code no review has read | T12a, N-16, T12b, N-18, T06e | DN-06 |
| 9 | parked | The test tenant is switched route by route, then trading, then live frames; the branches are promoted | N-19, N-11 | DN-20, DN-23, DN-19, DN-18 |
| 10 | parked | Production: a server and version, a paid RPC, a production manifest, the load, the same switches. Then the old lane stays unused for an agreed period and is retired | a production task that does not exist yet (write it at this gate), T12c, T06c when its order is known | DN-03, DN-21, DN-07, DN-05 |

Stages 1 to 5 are the path of `GOAL.md` (written by the owner on 2026-11-25) and the rows of `FINAL-CHECKLIST.md`. Stages 6 to 10 are parked by `GOAL.md`: recorded here so that nothing is lost, not to be started or raised until the owner asks. Nothing in stages 1 to 9 touches production. Stage 10 has no task and no manifest today.

Two consequences of the parking that a reader of the rebuilt test data must know: some old v4 pools carry a wrong venue and launchpad label (about 10.5 percent of v4 pools, estimate of report R05; N-01), and cohorts and v3 and v4 liquidity read unknown for all backfilled history (N-09).

### 5.7 Counts of the triage

| | Entries | Items |
|---|---:|---:|
| Already fixed, with proof | 32 | 187 |
| Requires a task | 30 | 462 |
| Requires the owner's decision | 17 | 67 |
| Accepted as is | 24 | 93 |
| **Total** | **103** | **809** |

809 items in = 103 merged entries (32 + 30 + 17 + 24) + 706 duplicates merged. Code was checked at `6992036169`.

### 5.8 Not verified by this update

- Nothing was compiled or run by this triage. Every already fixed entry cites lines read at the checked commit and a CI run reported by an agent or the master log; the run logs themselves were not re-read.
- No commit after 03a2bf5cef has both workflows green yet. On 6992036169 the ClickHouse workflow is green (run 45470959323, read by review 2) and Task CI never ran. FIX2 merged at 01:31 as 31356c8478; the result of its integration build was not known when this was written.
- The reports of Q01 and T06e and the result of T11a did not exist when the items were collected (all three were running; T06e and T11a were being retried). Their findings are not in this triage.
- Frontend items were not checked in the frontend code, except that the Early Buyers files and the unit=usd request exist.
- Items mapped to N-03, N-05 and N-12 are stated by the agents; only the lines cited in each entry were re-read.
- The statements in evidence/phase4/queries/queries.py were not compared with the code line by line.
- Whether the stale test databases still hold the rows described (Flap tokens as uniswap-v2, doubled view-target rows) was not queried; no cluster was touched.
- The share figures used in DN-05 are estimates taken from report F03, not measured here.
- GOAL.md and FINAL-CHECKLIST.md were written at 01:29 and 01:32, after most of this triage. They were read and the on-path and parked marks follow them, but their rows were not collected as items.
