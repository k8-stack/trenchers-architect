# Triage of every open item (task TR1)

Written 2026-11-25. Code checked at `origin/feat/hood-v3` commit `6992036169`. Frontend facts at `origin/hood-v3-fe` `2532a2c64c`.
Machine-readable copy: `orchestration/triage.json` (it also holds the text of every collected item under `raw_items`).
Nothing was compiled, run, committed or deployed. No cluster was touched. Only four files were written.

## 1. The answer in short

1. 809 items were collected from 11 kinds of source. They merge into 103 entries. No item was dropped: section 8 shows the sum.
2. 32 entries (187 items) are already fixed or decided, each with its proof: a pull request, a file and a line, or the decision text.
3. 30 entries (462 items) need a task. 11 of them belong to a task that is already in the plan and whose brief must be widened. 19 need one of 19 new tasks.
4. 17 entries (67 items) need the owner. That is 17 questions, 8 of them already keys of `decisions.json`. Only one (DN-24) is on the goal path; the rest are parked.
5. 24 entries (93 items) are accepted as they are, each with the reason and what would change that.
6. `GOAL.md` (written by the owner at 01:29) sets the path and parks the rest. Section 1a maps this triage to it. On the path and still open: the build of the tip (FIX2 is merged), the Q01 report and its fixes, the rebuild and live start of `FINAL-CHECKLIST.md` sections B to D (N-17), the live path (T11a, T11c, T11m) and one approval (DN-24). Everything else here is parked by `GOAL.md`: it is recorded so that it is not lost, not raised for work now.

## 1a. How this triage maps to GOAL.md and FINAL-CHECKLIST.md

`GOAL.md` says: do not start and do not raise what is parked. So the tables below carry every item, and this section says which of them are on the path today.

| Goal step | Checklist rows | Open work on the path | Where it is in this triage |
|---|---|---|---|
| 1 Build green, both workflows | A1 | The integration build of `31356c8478` was running. The master script can still start work from a red branch | FIX2 entry, N-13 |
| 2 Reads proven on a real database | A2, A3 | Q01 is running. Its failures need fixing | Q01 entry, the Q01 part of N-06 |
| 3 to 5 Delete stale databases, rebuild from Blob, start live | B1 to B8, C1 to C9, D1 to D5 | No task owns the run; it needs an operator | N-17 |
| 6 API serving from the new database, compared with the old | E1 to E5 | Two routes have no switch; nothing was compared on data; the frontend must show unknown, not zero | N-06 (part), N-08, N-12 (part) |
| 7 Live updates with no added delay, measured | F1 to F6 | T11a running, T11c and T11m waiting, one approval open | T11a and T11m entries, DN-24 |

| On the path | Why |
|---|---|
| N-13 Master script: start tasks only from a green branch; wait for checks before a merge | supports step 1: green must mean both workflows on the tip before anything starts |
| N-17 Run and record FINAL-CHECKLIST sections B to D: rebuild the test database from Blob, check it, start live | steps 3 to 5: FINAL-CHECKLIST sections B, C, D |
| N-06 Read API, round 2 | step 6, only the part the checklist needs: fix what Q01 finds (A3) and what rows E2 and E3 need to answer |
| N-08 Old against new data comparison on the test ClickHouse (checklist E4) | step 6: FINAL-CHECKLIST row E4 |
| N-12 Frontend, round 2 | step 6, only the part row E3 needs: unknown shown where data is missing |
| Tasks already in the plan: FIX2, Q01, T11a, T11c, T11m | steps 1, 2 and 7 |
| Decision DN-24 | listed under Needs Anand in FINAL-CHECKLIST.md (rows F3 to F6) |

| Parked by GOAL.md (recorded, not to be started or raised now) | Why |
|---|---|
| N-01 History pool naming: the backfill registry pass and the replay pass the launcher evidence | named in GOAL.md: historic pool-name repair is a separate workstream |
| N-15 Read-only chain measurements (public RPC, no cluster) | not on the path |
| N-02 A retried or restarted window writes the same rows: rate book seed, open minute, insert token | medium and low review findings |
| N-04 Versions, ingest_log and seed hygiene | medium and low review findings |
| N-03 Fold correctness, round 2: pool contracts, routers, main market, reorg leftovers | medium and low review findings |
| N-09 Backfill phase C builds cohorts and v3 and v4 liquidity | not on the path: the checklist accepts unknown for cohorts and liquidity (row C8) |
| N-05 Enrichment worker, round 2 | medium and low review findings; the worker fix the checklist needs (R02) is merged |
| N-07 Trading path, round 2 | the trading switch is not on the path |
| N-10 Harness tests the agents listed as missing | medium and low review findings |
| N-14 Metrics and alert rules for the lane | production |
| N-16 Full-size checks on the test cluster | production |
| N-18 Independent review 3: code no review has read | production gate |
| N-19 Rollout runbook: switch the test tenant, then promote the branches | production |
| N-11 Bring documents, the schema generator and the statement file in line with the code | documents |
| Tasks already in the plan: T04, T07b, T06c, T06e, T12a, T12b, T12c | named in GOAL.md |
| Decisions DN-01, DN-02, DN-03, DN-04, DN-05, DN-06, DN-07, DN-12, DN-13, DN-14, DN-15, DN-18, DN-19, DN-20, DN-21, DN-23 | production, archive, minor, or not needed for steps 1 to 7 |

Two things the owner has accepted for the test that a reader of the rebuilt data must know. Some old v4 pools will carry a wrong venue and launchpad label, about 10.5 percent of v4 pools by the estimate of report R05 (N-01 is parked). Cohorts and v3 and v4 liquidity will read unknown for all backfilled history (N-09 is parked; checklist row C8 expects unknown, never zero).

## 2. What was collected

| Source | Items |
|---|---:|
| Status files, current (orchestration/status/*.json) | 306 |
| Status files, earlier tries (orchestration/status/*.old) | 94 |
| Review 1 (review/REVIEW-2026-11-24-merged-tasks.md) | 78 |
| Review 2 (review/REVIEW-2-after-fixes.md) | 47 |
| Report F03 (review/F03-historic-pool-naming.md) | 17 |
| Study S01 (review/S01-realtime-architecture-solana-and-robinhood.md) | 47 |
| Audit (D1 to D13, sections 6, 10, 11) | 46 |
| Migration matrix (sections 5 and 10) | 14 |
| Roadmap (every phase row, section 12, risks) | 132 |
| Playbook section 20.1 | 20 |
| Open keys of orchestration/decisions.json | 8 |
| **Total** | **809** |

The status file of this task (TR1.json) is not a source; what it leaves open is in its own not_done and follow_ups.
Status files, current, by field: not_done 44, follow_ups 159, found 103. No current status file has a `blocked_on` text.
Status files, earlier tries: 94 items, of which 61 are word for word the same as an item of the current file (merged into it) and 33 are not in any current file. One of those is the `blocked_on` of the first T01 try.

| Task | Items in its current status file |
|---|---:|
| FIX1 | 2 |
| FIX2 | 3 |
| R01 | 10 |
| R02 | 17 |
| R03 | 10 |
| R04 | 17 |
| R05 | 17 |
| RV2 | 14 |
| S01 | 17 |
| T01 | 6 |
| T02 | 17 |
| T03 | 15 |
| T05a | 10 |
| T05b | 6 |
| T06a | 14 |
| T06b | 18 |
| T06d | 17 |
| T07a | 19 |
| T08 | 22 |
| T09a | 8 |
| T09b | 6 |
| T09c | 14 |
| T10 | 11 |
| T11b | 16 |

How a reference reads: `T08.follow_ups[2]` is the third follow-up of `orchestration/status/T08.json`. `T01.old.found[0]` comes from the `.old` file of T01. `REV1.F14` is finding F14 of review 1; `RV2R` is review 2 (`S5` rows are its re-check of review 1, `N` its new findings); `REV1.X`, `MT`, `WT`, `NR` are its cross-task, missing-test, weak-test and not-reviewed rows. `F03R` is the pool-naming report, `S01R` the real-time study (`B` rows are the 21 corrections to brief T11a), `AUD` the audit (`G61` to `G63` are sections 6.1 to 6.3, `N` is section 11), `MX` the matrix, `RM` the roadmap (`P7.4` is the fourth change row of phase 7), `PB` the playbook section 20.1.

Review 2 (RV2), the final FIX2 status, the owner decisions L1 to L4 and the new tasks T11c and T11m landed while this triage was being written and are included. Not in this triage, because they did not exist: the reports of Q01 and T06e and the status file of T11a. All three were running or being retried. They must be triaged when they land.

## 3. Category 1: already fixed (32 entries, 187 items)

Line numbers are at commit `6992036169`. A run number is a GitHub Actions run of `TrenchersAI/solana-terminal`.

| Id | What | Proof | Items merged here |
|---|---|---|---|
| TI-001 | Flap launch registered as a uniswap-v2 pool token (F01) | PR 4946 (R01), merge 6461f8d4d1. crates/st-indexerd-evm/src/foldv3/fold.rs:1754-1800 (first_pool_in_tx, replace_first_pool); unit test at fold.rs:6336. the_recorded_windows_fold_into_every_kind_of_row passed whole in run 45461542001 and in hood-fold-clickhouse run 45468578591 on the R03 head: 21 tests passed, 16 against ClickHouse 25.3 (status/R03.json). | `REV1.F01`, `REV1.X1`, `REV1.MT1`, `R04.found[0]`, `R04.found[5]`, `RV2R.F01` |
| TI-002 | The ClickHouse workflow gates the integration build (F02) | PR 4947 (R04), merge 107458aa64. .github/workflows/hood-fold-clickhouse.yml:49-51 (every push and pull request, no paths filter), :111-112 (floors 21 and 16), scripts/ci/hood-fold-verdict.py. orchestration/run.py:347-362 requires the ClickHouse run on the same commit before green_sha is set. Still open and tracked apart: required check on GitHub (DN-18), run.py holes (N-13). | `REV1.F02`, `REV1.X3`, `T02.follow_ups[0]`, `T07a.found[6]`, `R02.old.follow_ups[3]`, `R02.follow_ups[9]`, `R04.follow_ups[9]`, `RV2R.F02`, `T02.old.follow_ups[0]` |
| TI-003 | Enrichment worker terminal-state handling (F04, F05, F12, F29) | PR 4948 (R02), merge 03a2bf5cef. crates/st-indexerd-evm/src/foldv3/enrich.rs:353 (Fact::Retryable), :447-459 (settle never writes a settled row on a retryable outcome), :481-495 (retry and gave_up states, attempts stored), :1500 (eth_getCode before an empty answer is trusted), :239 (ST_EVM_ENRICH_FOLD_MAX_LAG_BLOCKS). crates/st-indexerd-evm/src/http_rpc.rs:809-810 and :1085 (a decimals word above 255 is refused). migrations/clickhouse-robinhood/0009_token_meta_enrich_state.sql:54. Harness test fold_clickhouse.rs:3412 passed in hood-fold-clickhouse run 45468578591 on the R03 head: 21 tests passed, 16 against ClickHouse 25.3 (status/R03.json). | `REV1.F04`, `REV1.F05`, `REV1.F12`, `REV1.F29`, `REV1.X6`, `T05b.follow_ups[2]`, `RV2R.F04`, `RV2R.F05`, `RV2R.S5.F12`, `RV2R.S5.F29` |
| TI-004 | The ClickHouse tests prove what they claim (F07, F08, F19, F24) | PR 4950 (R03), merge 6992036169. crates/st-indexerd-evm/tests/fold_clickhouse.rs:742 (physical_counts, no FINAL), :1431 (after-send fault), :1456 (double kill), :1639 (same token twice), :1784 (a duplicated row is seen). migrations/clickhouse-robinhood/0010_dedup_view_targets_and_cohorts.sql:38-48 (cohort_members, tokens_by_creator, pools_by_token, token_board). crates/st-indexerd-evm/src/foldv3/fold.rs:871-873 (peg rows resume after the newest stored block). hood-fold-clickhouse run 45468578591 on the R03 head: 21 tests passed, 16 against ClickHouse 25.3 (status/R03.json). | `REV1.F07`, `REV1.F08`, `REV1.F19`, `REV1.F24`, `REV1.MT2`, `T02.found[0]`, `T02.found[1]`, `T02.found[3]`, `T06b.found[1]`, `R03.found[3]`, `RV2R.F07`, `RV2R.F08`, `RV2R.S5.F19`, `RV2R.S5.F24`, `T02.old.found[0]`, `T02.old.found[1]`, `T02.old.found[3]` |
| TI-005 | Boot rule for a Flap main market equals the running rule (F17); v2 Sync reads the state first | PR 4946 (R01). crates/st-indexerd-evm/src/foldv3/fold.rs:320-331 (add_loaded_pool gives a launchpad token no main market), :2868-2872 (on_v2_sync reads the state before the main market). | `REV1.F17`, `T06a.found[1]`, `T06d.found[2]`, `RV2R.S5.F17`, `T06a.old.found[1]` |
| TI-006 | Insert de-duplication on every written table (audit D1) | PR 4930 (T01), merge 5162baac3c. migrations/clickhouse-robinhood/0002_dedup_and_raw_flags.sql:18-34 (six tables); 0010:38-48 (four more). Proven on a server by fold_clickhouse.rs:1639 in hood-fold-clickhouse run 45468578591 on the R03 head: 21 tests passed, 16 against ClickHouse 25.3 (status/R03.json). | `AUD.D1`, `RM.P1.1` |
| TI-007 | A retried window emits launch and pool-created events again (audit D2) | PR 4930 (T01). crates/st-indexerd-evm/src/foldv3/fold.rs:1741-1746 (known_token answers Some(true) for the registering event). Kill test fold_clickhouse.rs:1413 green in hood-fold-clickhouse run 45468578591 on the R03 head: 21 tests passed, 16 against ClickHouse 25.3 (status/R03.json). | `AUD.D2`, `RM.P1.2`, `T01.follow_ups[1]`, `T01.old.follow_ups[2]` |
| TI-008 | Sequential replay hands over to live (audit D3) | PR 4930 (T01). crates/st-indexerd-evm/src/foldv3/replay.rs:295-304 (the checkpoint carries the stored block hash). Harness test fold_clickhouse.rs:1925 (live_takes_over_from_a_checkpoint_written_by_replay) green in hood-fold-clickhouse run 45468578591 on the R03 head: 21 tests passed, 16 against ClickHouse 25.3 (status/R03.json). | `AUD.D3`, `RM.P1.3` |
| TI-009 | Reorganisation repair, fork search, safe and finalized check (audit D4, D10) | PR 4945 (T07a), merge 30b73f45b9. crates/st-indexerd-evm/src/foldv3/run.rs:178 (find_fork), :206-224 (safe and finalized verdict), :31-47 (repair). Harness test fold_clickhouse.rs:2367 (fork at depth 1 and 20 equals a clean load) green in hood-fold-clickhouse run 45468578591 on the R03 head: 21 tests passed, 16 against ClickHouse 25.3 (status/R03.json). The test runs on every push, which also answers the roadmap risk that the repair code rots. Depth 5,000 at full size is open (N-16). | `AUD.D4`, `AUD.D10`, `RM.P7.2`, `RM.P7.3`, `RM.P7.5`, `RM.R7`, `T07a.not_done[0]`, `T07a.follow_ups[7]`, `T07a.old.not_done[0]`, `T07a.old.follow_ups[7]` |
| TI-010 | A halt holds on Kubernetes (audit D5) | PR 4930 (T01). k8s/testing/evm/evm-lane.yaml:443-455 (liveness on /livez, readiness on /readyz). Harness test fold_clickhouse.rs:2063 (one reorg_log row across a restart) green in hood-fold-clickhouse run 45468578591 on the R03 head: 21 tests passed, 16 against ClickHouse 25.3 (status/R03.json). | `AUD.D5`, `RM.P1.8` |
| TI-011 | No made-up receipt fields (audit D6) | PR 4930 (T01). crates/st-indexerd-evm/src/foldv3/fetch.rs:129-140 (receipt_known 0 without a receipt), :200 (1 only when a receipt is applied). migrations 0002:52. | `AUD.D6`, `RM.P1.4` |
| TI-012 | Restart guard reads ingest_log, not balances (audit D7) | PR 4930 (T01). crates/st-indexerd-evm/src/foldv3/run.rs:354 (the window in doubt is settled from the ingest_log rows of TABLE_ORDER); no balances scan remains (review 1, checked list). | `AUD.D7`, `RM.P1.5` |
| TI-013 | Window error: back-off and stop after 10 failures (audit D8) | PR 4930 (T01). Review 1 section 4 T01 table: met as specified (run.rs back-off 2 s to 60 s, stop after 10). The missing alert is F22 (N-14). | `AUD.D8`, `RM.P1.6` |
| TI-014 | Single-writer lease inside the binary (audit D11) | PR 4945 (T07a). crates/st-indexerd-evm/src/foldv3/lease.rs:62 (writer_lease lane), :344 (acquire); backfill.rs:333-343 (shared lease). Harness test fold_clickhouse.rs:2177 (a second writer refuses) green in hood-fold-clickhouse run 45468578591 on the R03 head: 21 tests passed, 16 against ClickHouse 25.3 (status/R03.json). | `AUD.D11`, `RM.P7.1` |
| TI-015 | Metrics endpoint (audit D12) | PR 4940 (T02), merge 8d9719719e. crates/st-indexerd-evm/src/foldv3/metrics.rs:9-20, :72 (16 series); evm-lane.yaml:383-385 (scrape annotations on evm-fold). | `AUD.D12`, `RM.P2.3` |
| TI-016 | checkpoints TTL removed (audit D13) | PR 4930 (T01). migrations/clickhouse-robinhood/0002_dedup_and_raw_flags.sql:65-70 (MODIFY TTL then REMOVE TTL). The T10 status line about a 30-day TTL is out of date. | `AUD.D13`, `RM.P1.9`, `T10.found[3]` |
| TI-017 | Boot registry read is streamed (code part of audit D9) | PR 4930 (T01). crates/st-indexerd-evm/src/foldv3/ch.rs:562-595 (streaming reader and its tests). The boot of the full registry inside the 3 GiB limit is NOT measured; that part is TI of N-16. | `RM.P1.7` |
| TI-018 | Integration harness, fixtures, migrations applied twice | PR 4940 (T02). crates/st-indexerd-evm/tests/fold_clickhouse.rs:1076 (the_migrations_apply_twice_and_the_fold_accepts_the_schema), :3665 (fixtures hold every event kind). All ten migration files 0001 to 0010 are on the branch at 6992036169. hood-fold-clickhouse run 45468578591 on the R03 head: 21 tests passed, 16 against ClickHouse 25.3 (status/R03.json). | `RM.P2.1`, `RM.P2.2`, `T01.follow_ups[0]`, `T01.old.follow_ups[1]`, `T01.found[1]`, `T05a.follow_ups[4]`, `T08.not_done[1]`, `T02.follow_ups[1]`, `T02.old.follow_ups[1]` |
| TI-019 | Selection, decoder and router-list versions are written into ingest_log | PR 4940 (T02). crates/st-indexerd-evm/src/foldv3/rows.rs:530-532 and :552-554; migrations/clickhouse-robinhood/0003_versions.sql:33. | `AUD.G62.8`, `RM.P2.6`, `T06a.not_done[2]`, `T06a.follow_ups[2]`, `T06a.old.not_done[2]`, `T06a.old.follow_ups[2]` |
| TI-020 | Raw capture version 2: all logs behind a setting, calldata, gas limit, total log count, block hash check | PR 4951 (T03), merge 1e91402fa6. migrations/clickhouse-robinhood/0004_raw_v2.sql:45-47 and :63-64; crates/st-indexerd-evm/src/foldv3/fetch.rs:237-248 (blockHash check). ST_EVM_FOLD_RAW_ALL_LOGS is off by default until the volume is measured (N-15). The L1 block number of roadmap phase 3 is not captured (N-04). | `RM.P3.1`, `RM.P3.2`, `RM.P3.5`, `RM.P1.10` |
| TI-021 | Live selection now holds the whole archive selection (version 2) | PR 4951 (T03). crates/st-indexerd-evm/src/foldv3/select.rs:6-11 and :40 (SELECTION_VERSION = 2); crates/st-evm-core/src/launchpads.rs:892 and :949 (ARCHIVE_V1_EMITTERS 49, ARCHIVE_V1_TOPICS 29). The test at fold.rs:5184 now filters with is_selected_v1. The unit test that pins the difference broke the integration build on the PoolManager row: FIX2, PR 4954, merged at 01:31 as 31356c8478. | `AUD.G62.9`, `AUD.N3`, `RM.P3.6`, `F03R.S6.1`, `F03R.S8.6`, `F03R.S8.7`, `R05.follow_ups[3]`, `R05.found[2]`, `R05.found[3]` |
| TI-022 | Writers exist for quote_assets, token_meta, images and cohort_members | quote_assets: PR 4929 (T05a), migrations/clickhouse-robinhood/0005_quote_assets_seed.sql. token_meta and images: PR 4939 (T05b), crates/st-indexerd-evm/src/foldv3/enrich.rs:1233 (the one write), :2074 (image_mirror::mirror_one), :228 (own rate ST_EVM_ENRICH_RPS). cohort_members: PR 4936 (T06b), crates/st-indexerd-evm/src/foldv3/commit.rs:103, cohorts.rs:50 and :58. The worker has never run; FINAL-CHECKLIST row D5 starts it (N-17). | `AUD.G61.1`, `AUD.G61.2`, `AUD.G61.3`, `AUD.G61.4`, `RM.P5.1`, `RM.P5.2`, `RM.P5.3`, `RM.P5.4`, `RM.P6.5`, `T05a.follow_ups[0]` |
| TI-023 | Live pool naming, one trader rule, graduation market, v4 post-swap price | PR 4932 (T06a), merge 30dccb0beb. crates/st-indexerd-evm/src/foldv3/fold.rs:2267 (classify_v4_launch in the fold), :637 (trader_of), :975-977 (main market from graduation_market), :2509-2512 (v4 price from sqrtPriceX96). History naming is NOT fixed: N-01. | `AUD.G62.3`, `AUD.G62.5`, `AUD.G62.6`, `RM.P6.1`, `RM.P6.2`, `RM.P6.3`, `RM.P6.4` |
| TI-024 | Scoped correction, dry-run, correction_log | PR 4945 (T07a). crates/st-indexerd-evm/src/bin/evm_fold.rs:12-17; crates/st-indexerd-evm/src/foldv3/correct.rs; migrations/clickhouse-robinhood/0006_correction_log.sql. Harness test fold_clickhouse.rs:2577 green in hood-fold-clickhouse run 45468578591 on the R03 head: 21 tests passed, 16 against ClickHouse 25.3 (status/R03.json). The generated DDL in the design folder holds correction_log (04f and evidence/phase4/ddl/robinhood_v1.sql, 2 matches each). A correction of a range older than the hot tail is open (T07b). | `RM.P7.4`, `RM.P7.6`, `T07a.not_done[3]`, `T07a.follow_ups[2]`, `T07a.old.not_done[3]`, `T07a.old.follow_ups[2]` |
| TI-025 | launch_time, six-window H2, fee statement, search, marks, holders exclusion, fold statements in the query file | PR 4933 (T08), merge d3530353ce. migrations/clickhouse-robinhood/0007_launch_time.sql:29-35. The statements are in evidence/phase4/queries/queries.py (39 statements, status/T08.json). The read API uses them: crates/st-indexerd-evm/src/read_v3.rs (T09a to T09c). Reading F1 in the API is open (N-06). | `AUD.G63.1`, `AUD.G63.4`, `AUD.G63.5`, `AUD.G63.6`, `AUD.G63.7`, `MX.5.1`, `MX.5.4`, `MX.5.5`, `MX.5.6`, `MX.5.7`, `RM.P8.1`, `RM.P8.2`, `RM.P8.3`, `RM.P8.4`, `RM.P8.5`, `RM.P8.6`, `RM.P8.7` |
| TI-026 | Read API on the new schema: reader, database setting, converter, caches, dollar candles, early buyers, open bundle | PRs 4941, 4943, 4944 (T09a, T09c, T09b). crates/st-indexerd-evm/src/read_v3.rs:138-152 (13 route names), :245-278 (ST_EVM_API_DB_V3), :304 (Scale); http_server.rs:4030-4095 (early-buyers route), :2224 and :4377 (unit=usd). Harness test fold_clickhouse.rs:3025 green in hood-fold-clickhouse run 45468578591 on the R03 head: 21 tests passed, 16 against ClickHouse 25.3 (status/R03.json). | `RM.P9.1`, `RM.P9.2`, `RM.P9.4`, `RM.P9.5`, `RM.P9.7`, `T09a.follow_ups[2]`, `T09c.not_done[1]`, `T09c.follow_ups[7]`, `T09b.old.follow_ups[3]` |
| TI-027 | Trading path statements on the new schema behind a switch | PR 4935 (T10), merge bf8ced5990. crates/st-api/src/hood/robinhood_directory.rs:46-63 (T1, P3, P2 on pools_by_token, byte parameters through unhex), :276 (staleness rule). Never run on a server and the staleness rule is weaker than planned: N-07. | `RM.P10.1`, `RM.P10.2`, `RM.P10.3`, `RM.P10.4` |
| TI-028 | Code that was written without a compile has now been compiled and tested on GitHub | Integration build GREEN at 03a2bf5cef: Task CI plus hood-fold-clickhouse, run 45465512153 (orchestration/logs/master.log 00:52:15). That commit holds every task merged up to R02 (T01 to T10, T09a to T09c, T07a, R01, R04, R02, FIX1). Review 2 found the R01 and R02 unit tests by name in that run. T03 and R03 merged later and are covered by the entry for FIX2. | `T02.not_done[0]`, `T09c.not_done[2]`, `R01.not_done[0]`, `T09b.not_done[0]`, `T09b.follow_ups[0]`, `T01.old.follow_ups[0]`, `T01.old.not_done[0]`, `T01.old.blocked_on`, `PB.18`, `T02.old.not_done[0]` |
| TI-029 | Frontend: dollar chart on unit=usd and the Early Buyers tab exist | PR 13495 (T11b), merged into hood-v3-fe at 2532a2c64c. src/components/terminal/terminal-early-buyers-panel.tsx, src/hooks/use-hood-early-buyers.ts, src/lib/tradingview/candle-page.ts:433-438 (unit=usd companion). | `T09c.follow_ups[2]`, `T09b.old.follow_ups[2]` |
| TI-030 | Owner decisions that the roadmap listed as open and are now made | orchestration/decisions.json: D1 (after, daily, 1,000,000-block folders, 2026-11-25), D2 (everything, 2026-11-24), D3 (public RPC while testing, 2026-11-25), D8 (no added delay, 2026-11-25). D3 for production is still open (DN-21). | `RM.P0.1`, `RM.P0.2`, `RM.P0.3`, `RM.P11.2` |
| TI-031 | The four live-path questions of study S01 are decided (L1 to L4) | orchestration/decisions.json, key D8, block LIVE PATH DECISIONS (Anand, 2026-11-25): L1 the QuickNode WebSocket log subscription is used for trade events while testing (D3 is amended to say so). L2 a trade is published at once with the trader marked pending, the transaction is fetched in the background and an update frame follows; a router is never shown. This is option B of the study, not option A which the study recommended. L3 card update limit 0. L4 holders and cohorts are pushed after the ClickHouse commit. The same rules are section 16 of ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md. Brief T11a was rewritten from them at 01:21 and frontend task T11c was added for the pending trader. | `S01R.D1`, `S01R.D2`, `S01R.D3`, `S01R.D4`, `S01.follow_ups[1]`, `S01.follow_ups[2]`, `S01.follow_ups[3]`, `S01.follow_ups[4]` |
| TI-032 | Schema generator was re-run after T01 | status/T08.json and status/R03.json: build_schema.py was run and the design folder 04f carries receipt_known, the dedup settings and correction_log. The repo copies are still stale (N-11). | `T01.old.not_done[1]` |

## 4. Category 2: requires a task (30 entries, 462 items)

### 4.1 Owned by a task that is already in the plan (11 entries)

The master must add the text in the third column to that task when it writes or reruns its brief.

| Id | Severity | What, and what to add to the brief | Task | Items merged here |
|---|---|---|---|---|
| TI-033 | blocker | **No commit of feat/hood-v3 after 03a2bf5cef has both Task CI and the ClickHouse workflow green yet.** Review 2 verdict: the ClickHouse checks pass on 6992036169 (run 45470959323, 21 of 21) but the branch is not ready, because Task CI was red on one unit test T03 added (run 45469526313). FIX2 fixed the test: Task CI green on 235817a00d (run 45472356571), which also covers the clippy and unit tests of R03. PR 4954 was merged at 01:31 as 31356c8478 and the integration build of that commit was started; its result was not known when this was written. Left to do: read both workflows green on 31356c8478, then rerun the review verdict, which PLAN_test_database step 4 needs. | FIX2 | `R03.follow_ups[1]`, `FIX2.found[2]`, `RV2R.B1`, `RV2R.B2`, `RV2R.N1`, `RV2.not_done[0]`, `RV2.follow_ups[0]`, `RV2.found[0]` |
| TI-034 | blocker | **No new-schema statement has been proven on a real server with data.** Q01 is running. It applies the missing migrations to the test database, runs every statement of queries.py, read_v3.rs, robinhood_directory.rs and the enrichment worker, and measures them. Read its report when it lands and triage its failures. | Q01 | `REV1.F10`, `REV1.F11`, `REV1.MT8`, `REV1.NR1`, `T08.not_done[0]`, `T08.not_done[2]`, `T08.follow_ups[0]`, `T08.follow_ups[1]`, `T08.follow_ups[2]`, `RM.P8.9`, `MX.10.2`, `MX.10.4`, `PB.11`, `RV2R.S5.F10` |
| TI-035 | before_production | **The 53,729 unplaced curve trades are not explained.** T06e is running (report only). Its proposed decoder or registry fix will need a task of its own. | T06e | `AUD.G62.7`, `RM.P6.8`, `PB.7` |
| TI-036 | before_production | **Live push from the chain head: build what study S01 lists.** T11a is running (third try, started 01:21) on a brief rewritten from study S01 and decisions L1 to L4. When it lands, check what it delivers against the 21 corrections of S01 section 7, the token_meta reader, the chain-wide resync, the REDIS_URL wiring of the evm-fold container (evm-lane.yaml has it only at :298 and :587 at the checked commit) and the tests S01 lists. | T11a | `S01.follow_ups[0]`, `S01.follow_ups[7]`, `S01.found[4]`, `S01.found[5]`, `S01R.B1`, `S01R.B2`, `S01R.B3`, `S01R.B4`, `S01R.B5`, `S01R.B6`, `S01R.B7`, `S01R.B8`, `S01R.B9`, `S01R.B10`, `S01R.B11`, `S01R.B12`, `S01R.B13`, `S01R.B14`, `S01R.B15`, `S01R.B16`, `S01R.B17`, `S01R.B18`, `S01R.B19`, `S01R.B20`, `S01R.B21`, `S01R.U4`, `AUD.G63.9`, `RM.P11.1` |
| TI-037 | before_production | **No latency, reliability or recovery figure exists for the live path.** T11m is in the plan since 01:21 and waits for T11a and the approval key (DN-24). The owner rule is that the live path is not complete until these are measured on the test cluster. It should also verify that the QuickNode log stream is reliable and what the plan costs (L1). | T11m | `S01.not_done[0]`, `S01R.U1`, `S01R.U3` |
| TI-038 | before_production | **Archive export, version 2 reader, retention.** T04 is pending on D4 and FLAG_archive_protected (DN-01, DN-02). Add to its brief: prove a folder holds every log with sum(blocks.total_log_count) = count(raw_logs) and write selection all only for such folders; the version 2 loader must fill gas_limit, total_log_count and input; the three live Blob tests (design tests 2, 3, 4); an export lag metric. | T04 | `AUD.G61.5`, `AUD.N5`, `AUD.N6`, `RM.P4.1`, `RM.P4.2`, `RM.P4.4`, `RM.P4.6`, `T03.follow_ups[1]`, `T03.follow_ups[3]` |
| TI-039 | later | **Launch decoders for the remaining launchpads.** T06c is pending on D7 (DN-05). | T06c | `AUD.G62.1`, `RM.P6.6` |
| TI-040 | before_production | **Second-database rebuild and switch; backfill guards; corrections from Blob.** T07b is pending on T04. Add to its brief: a correction that re-decodes from the Blob archive (T07a left it out); refuse a replay or live range that overlaps blocks the parallel backfill already folded (it would double token_events); let replay_archive.sh and backfill_parallel.sh rely on the lease instead of the replica check (scripts/hood/replay_archive.sh:48, backfill_parallel.sh:37). | T07b | `RM.P7.7`, `RM.P7.8`, `T07a.not_done[2]`, `T07a.follow_ups[5]`, `T07a.follow_ups[6]`, `T01.old.found[0]`, `T07a.old.not_done[2]`, `T07a.old.follow_ups[5]`, `T07a.old.follow_ups[6]` |
| TI-041 | before_production | **Reconciliation suite and recount sampler.** T12a is pending on T04 and T11a. It owns the 18 acceptance rows, the K4 and K5 jobs, and the comparisons the playbook lists (bars and realized profit against a recompute, dollar values against an outside source, parallel against sequential load). | T12a | `RM.P2.5`, `RM.P12.1.1`, `RM.P12.1.2`, `RM.P12.1.3`, `RM.P12.1.4`, `RM.P12.1.5`, `RM.P12.1.6`, `RM.P12.1.7`, `RM.P12.1.8`, `RM.P12.1.9`, `RM.P12.1.10`, `RM.P12.1.11`, `RM.P12.1.12`, `RM.P12.1.13`, `RM.P12.1.14`, `RM.P12.1.15`, `RM.P12.1.16`, `RM.P12.1.17`, `RM.P12.1.18`, `PB.12`, `PB.13`, `PB.14` |
| TI-042 | before_production | **Peak load test on the test cluster.** T12b is pending on T12a and APPROVE_load_test (DN-06). It owns the seven measurements of roadmap 12.2 and the playbook gaps on merges, views, TTL and concurrent reads. It should also decide whether the tape and the bars need a cache. | T12b | `RM.P12.2.1`, `RM.P12.2.2`, `RM.P12.2.3`, `RM.P12.2.4`, `RM.P12.2.5`, `RM.P12.2.6`, `RM.P12.2.7`, `RM.P12.3.2`, `PB.1`, `PB.15`, `PB.16`, `PB.17`, `PB.20`, `MX.10.1`, `T09b.old.follow_ups[6]` |
| TI-043 | later | **Retire the old lane.** T12c is pending on T12b and APPROVE_retirement (DN-07). | T12c | `RM.P12.4.1`, `RM.P12.4.2`, `RM.P12.4.3`, `RM.P12.4.4`, `RM.P12.4.5`, `RM.P12.4.6`, `RM.P12.3.7`, `RM.P12.3.8` |

### 4.2 Needs a new task (19 entries)

| Id | Severity | What | State at the checked commit | New task | Items merged here |
|---|---|---|---|---|---|
| TI-044 | before_production | History is named by the hook only: about 10.5 percent of v4 pools get a wrong name (F03). PARKED by the owner | Not fixed at 6992036169: crates/st-indexerd-evm/src/foldv3/backfill.rs:83 (registry_filter keeps nine topics) and :226 (txs: Vec::new()); replay.rs:246 reads from_addr only and :281 passes no transactions; the test at fold.rs:5291 still pins the hook rule. Report R05 measured it: 184 of 316 targeted pools and 150 of 1,333 random pools misnamed (estimate about 123,000 of 1,169,644); it recommends a naming pass from archive data with zero RPC calls. GOAL.md (2026-11-25 01:29) parks this: the rebuild accepts wrong labels on some old pool tokens for now. What that means for the rebuilt database: pools.venue, the first-pool tokens.launchpad and trades.venue are wrong for those pools, the trading path on the new schema would refuse or misroute them, and a later fix needs a second rebuild or a correction run. About 8.4 percent of v4 pools stay unknown even under the full rule (estimate). | N-01 | `REV1.F03`, `REV1.X2`, `AUD.G62.2`, `F03R.S8.1`, `F03R.S6.3`, `F03R.S7.1`, `F03R.S7.2`, `F03R.S8.5`, `T06a.not_done[0]`, `T06a.follow_ups[0]`, `T06a.follow_ups[1]`, `T03.follow_ups[4]`, `T10.found[1]`, `R05.follow_ups[0]`, `R05.follow_ups[1]`, `R05.found[0]`, `R05.found[1]`, `R05.not_done[2]`, `R05.found[7]`, `RV2R.B3`, `RV2R.S5.F03`, `RV2.follow_ups[2]`, `T06a.old.not_done[0]`, `T06a.old.follow_ups[0]`, `T06a.old.follow_ups[1]` |
| TI-045 | before_production | A retried or restarted window does not write the same dollar rates; insert token ignores the window end | Not fixed at 6992036169: crates/st-indexerd-evm/src/foldv3/fold.rs:984-988 (boot rate read has no bound to before the window, and no time bound); quotes.rs:197-203 (seed sets last_closed only); window.rs:28-29 (token is table, start, fork epoch). The harness mock reverts every eth_call, so the on-chain rate path never runs against ClickHouse. | N-02 | `REV1.F06`, `REV1.F15`, `REV1.F23`, `REV1.F25`, `REV1.F37`, `REV1.X4`, `REV1.MT3`, `REV1.MT7`, `FIX1.follow_ups[0]`, `FIX1.found[0]`, `T02.found[2]`, `T07a.found[2]`, `T08.found[6]`, `T01.old.found[1]`, `T01.old.found[3]`, `RV2R.S5.F06`, `RV2R.S5.F15`, `RV2R.S5.F22-25`, `RV2R.S5.F37`, `RV2R.LM1`, `T02.old.found[2]`, `T07a.old.found[2]` |
| TI-046 | before_production | Fold correctness, round 2: pool contracts as holders and insiders, unknown routers, main market, reorg leftovers | Not fixed at 6992036169: crates/st-indexerd-evm/src/foldv3/fold.rs:810-821 (excluded_addrs has no v2 pair or v3 pool); fold.rs:104 and :3583 (KNOWN_ROUTERS has 3 entries; 0x387a...8755 is not classified). The rest are stated by the agents and were not re-traced here. | N-03 | `REV1.F14`, `REV1.F16`, `REV1.X5`, `REV1.MT12`, `T06a.found[0]`, `T08.found[0]`, `T09c.found[1]`, `T06b.follow_ups[6]`, `T06d.found[3]`, `T06d.follow_ups[4]`, `T07a.found[0]`, `T07a.found[1]`, `T07a.follow_ups[3]`, `RV2R.S5.F14`, `RV2R.S5.F16`, `T06a.old.found[0]`, `T07a.old.follow_ups[3]`, `T07a.old.found[0]`, `T07a.old.found[1]` |
| TI-047 | before_production | Versions, ingest_log and seed hygiene | Not fixed at 6992036169: crates/st-indexerd-evm/src/foldv3/fold.rs:94 (DECODER_VERSION = 1 after T06a, T06b, T06d, R01); migrations/clickhouse-robinhood/0001_init.sql:511 (ingest_log TTL 14 days, no later migration changes it); commit.rs:17 and :100 (cohort_members outside TABLE_ORDER, ingest_log and the rows metric); rows.rs:986-997 (migration files named by hand); quotes.rs:25-40 (usd_method copied, never used for pricing); 0004_raw_v2.sql has no L1 block number. | N-04 | `REV1.F09`, `REV1.F18`, `REV1.F20`, `REV1.F21`, `REV1.F31`, `REV1.F32`, `REV1.X9`, `REV1.WT6`, `RM.P3.4`, `T02.follow_ups[4]`, `T06b.follow_ups[5]`, `R03.found[0]`, `T01.old.follow_ups[6]`, `T05a.not_done[1]`, `T05a.follow_ups[2]`, `T05a.follow_ups[3]`, `RV2R.S5.F09`, `RV2R.S5.F18`, `RV2R.S5.F20`, `RV2R.S5.F21`, `RV2R.S5.F31-34`, `RV2R.N2`, `RV2.follow_ups[3]`, `RV2.found[1]`, `RV2.found[4]`, `T02.old.follow_ups[4]` |
| TI-048 | before_production | Enrichment worker, round 2: scan cost, images, small terminal cases, missing tests | Not fixed at 6992036169: crates/st-indexerd-evm/src/foldv3/enrich.rs:1111, :1128 and :1253 (NOT IN (SELECT token FROM token_meta) on every pass). The worker is at replicas 0 (evm-lane.yaml:482), so none of this has run. Needed before it is scaled above 0 at full size. | N-05 | `REV1.F30`, `REV1.MT11`, `REV1.WT1`, `R02.follow_ups[0]`, `R02.follow_ups[2]`, `R02.follow_ups[3]`, `R02.follow_ups[6]`, `R02.found[0]`, `R02.found[1]`, `R02.found[2]`, `R02.found[3]`, `T05b.follow_ups[0]`, `T05b.follow_ups[3]`, `T05b.found[0]`, `RV2R.S5.F11`, `RV2R.S5.F30`, `RV2R.N5`, `R02.old.follow_ups[0]`, `R02.old.follow_ups[2]`, `R02.old.follow_ups[4]`, `R02.old.follow_ups[7]`, `R02.old.found[0]`, `R02.old.found[1]`, `R02.old.found[2]`, `R02.old.found[3]` |
| TI-049 | before_production | Read API, round 2: two routes without a switch, old helpers still running, unread statements, harness tests | Not fixed at 6992036169: read_v3.rs:138-152 has 13 route names and none for /board or /tokens/{token}/trades; crates/st-indexerd-evm/src/bin/evm_api.rs:54-68 still starts the rate refresher and the wanted-set publisher; read_v3.rs:685 (argMax(usd_per_unit, minute) without the version). Only the tape, chart, marks and status have a harness test (fold_clickhouse.rs:3025). | N-06 | `REV1.T9A1`, `RM.P9.3`, `RM.P9.6`, `AUD.G63.3`, `AUD.G63.8`, `MX.5.3`, `MX.5.8`, `T09c.not_done[0]`, `T09b.follow_ups[2]`, `T09a.follow_ups[3]`, `T09a.follow_ups[5]`, `T09a.follow_ups[0]`, `T09c.follow_ups[0]`, `T08.follow_ups[8]`, `T08.found[5]`, `T09b.follow_ups[1]`, `T09b.old.follow_ups[0]`, `R02.follow_ups[5]`, `T09c.follow_ups[5]`, `T09b.old.follow_ups[5]`, `T09b.old.follow_ups[7]`, `R02.old.follow_ups[6]` |
| TI-050 | before_production | Trading path, round 2: tests on a server, the ordering rule, a head cache, a typed refusal | Not fixed at 6992036169: crates/st-api/src/hood/robinhood_directory.rs has no mock-server test of the directory object (grep for MockServer and wiremock: none); the staleness rule at :276 trusts the checkpoint (F13). Must land before ST__HOOD_TRADING__TOKENS_SCHEMA=robinhood is set anywhere. | N-07 | `REV1.F13`, `REV1.F33`, `REV1.MT9`, `REV1.MT10`, `REV1.WT2`, `REV1.WT3`, `REV1.WT4`, `RM.R6`, `T10.follow_ups[0]`, `T10.follow_ups[4]`, `T10.follow_ups[5]`, `RV2R.S5.F13` |
| TI-051 | before_production | Old against new data was never compared: venue, launchpad, cohort members, trades | Needs both databases on the test ClickHouse, after the rebuild (N-17). Q01 step 5 does a first key parity on the stale data. Also the three checks report R05 asks for before the naming pass is trusted. | N-08 | `AUD.N4`, `MX.10.3`, `F03R.S7.3`, `F03R.S4.4a`, `F03R.S4.4b`, `F03R.S4.4c`, `F03R.S4.4d`, `PB.9`, `T06a.follow_ups[5]`, `T10.not_done[0]`, `T10.follow_ups[1]`, `R05.not_done[0]`, `R05.not_done[1]`, `R05.not_done[3]`, `R05.follow_ups[2]`, `RV2R.NR4`, `T06a.old.follow_ups[5]` |
| TI-052 | before_production | A backfilled history has no cohorts and no v3 or v4 liquidity figures | Stated by T06b, T06d, T07a and review 1 (cross-task 7): phase C (crates/st-indexerd-evm/src/foldv3/buildstate.rs) builds token_state with no detector and no in-range liquidity. After the rebuild every historic token shows cohorts unknown. If this is not merged before N-17, phase C must be run again later. | N-09 | `REV1.X7`, `T06b.follow_ups[3]`, `T06b.found[0]`, `T06b.follow_ups[4]`, `T06d.follow_ups[3]`, `T07a.found[4]`, `T07a.old.found[4]` |
| TI-053 | before_production | Harness tests the agents listed as missing | Not present at 6992036169: the test list of crates/st-indexerd-evm/tests/fold_clickhouse.rs (21 tests, read by name) has no test for a boot before a Flap graduation, load_boot from token_board, the 58 seed rows, the 0008 round trip, launch_time read back, CM1, a halt at finalized through run::run, an unfinished repair, a lost lease, dry-run, balances undo and redo, a stall, receipts on, or the real loader script. The header comment at :15 still says --ignored. ci.yml does not run scripts/ci/test_hood_fold_verdict.py. | N-10 | `REV1.MT4`, `REV1.MT5`, `REV1.MT6`, `REV1.MT13`, `REV1.WT5`, `REV1.WT7`, `R01.follow_ups[0]`, `T06a.follow_ups[4]`, `T05a.follow_ups[1]`, `T06b.follow_ups[2]`, `T06d.follow_ups[2]`, `T08.follow_ups[3]`, `T07a.follow_ups[1]`, `R03.not_done[1]`, `R03.follow_ups[3]`, `R04.found[3]`, `R04.follow_ups[8]`, `RV2R.LM2`, `RV2.found[3]`, `T06a.old.follow_ups[4]`, `T07a.old.follow_ups[1]` |
| TI-054 | later | Documents, the schema generator and the statement file do not match the code | At 6992036169: docs/architecture/robinhood-v3/robinhood_v1.sql has 1 match for the columns added by migrations 0002 to 0009; 06-evm-fold-milestone-1.md:11 still describes receipts in step 1; evidence/phase4/queries/queries.py K1 orders by seq DESC only (:534); evidence/phase4/validation/check_queries.py:31 hard-codes the production context. The generator build_schema.py is outside git. | N-11 | `REV1.F35`, `REV1.F36`, `REV1.X8`, `REV1.NR9`, `S01R.ST1`, `S01R.ST2`, `T02.found[4]`, `T06d.found[1]`, `T08.found[3]`, `R03.found[1]`, `T01.old.follow_ups[4]`, `T03.found[4]`, `T06d.found[0]`, `T06b.follow_ups[11]`, `T08.follow_ups[9]`, `T08.follow_ups[10]`, `T08.found[1]`, `T08.found[2]`, `T08.found[4]`, `T08.found[7]`, `T09a.follow_ups[4]`, `T09c.follow_ups[3]`, `T10.follow_ups[3]`, `T09b.old.follow_ups[4]`, `T05a.found[0]`, `T05a.found[1]`, `T01.old.found[4]`, `T11b.found[1]`, `RV2R.S5.F35-36`, `RV2R.NR5`, `FIX2.found[1]`, `T02.old.found[4]` |
| TI-055 | before_production | Frontend, round 2: null states, retraction frame, failing tests, checks against a live API | Open after PR 13495. Not re-verified in the frontend code by this triage, except that the Early Buyers files exist at 2532a2c64c. Two tests of src/lib/terminal-source.test.tsx fail on the integration branch (reported by T11b). | N-12 | `RM.P11.3`, `S01R.U5`, `S01R.U6`, `S01.follow_ups[5]`, `S01.not_done[1]`, `T09a.follow_ups[1]`, `T09c.follow_ups[1]`, `T09b.old.follow_ups[1]`, `T11b.not_done[1]`, `T11b.not_done[2]`, `T11b.follow_ups[0]`, `T11b.follow_ups[2]`, `T11b.follow_ups[3]`, `T11b.follow_ups[4]`, `T11b.follow_ups[5]`, `T11b.follow_ups[6]`, `T11b.follow_ups[8]`, `T11b.found[0]`, `T11b.found[2]` |
| TI-056 | blocker | Master script holes: tasks can start from a branch that is not green; merges ignore checks | orchestration/run.py integ_build (lines 307 onward) and finish (line 234): six holes listed by R04 with the fix for each. Also the header note that asks agents to re-run CI contradicts rule 3, a pull request gets no run of the unit tests before it is merged, and a worktree hook path points at the shared clone. | N-13 | `R04.follow_ups[0]`, `R04.follow_ups[1]`, `R04.follow_ups[2]`, `R04.follow_ups[3]`, `R04.follow_ups[4]`, `R04.follow_ups[5]`, `R01.found[4]`, `T02.not_done[1]`, `T06a.found[4]`, `T09b.found[0]`, `R02.follow_ups[10]`, `T01.old.found[5]`, `RV2R.N4`, `RV2R.NR3`, `RV2.follow_ups[4]` |
| TI-057 | before_production | No alert rule exists; replay, backfill and the worker are blind | Not present at 6992036169: no alert rule for the lane in the repo (review 1 F22); evm-lane.yaml:478-545 (evm-enrich) has no prometheus annotations; replay and the backfill modes serve no /metrics. F22 asks for the stall alert before any long run. | N-14 | `REV1.F22`, `REV1.F27`, `REV1.F28`, `REV1.T9A2`, `RM.P2.4`, `S01R.U2`, `PB.5`, `T02.follow_ups[5]`, `T02.follow_ups[6]`, `T02.follow_ups[7]`, `T02.follow_ups[8]`, `T07a.follow_ups[4]`, `S01.follow_ups[6]`, `RV2R.S5.F27-28`, `T02.old.follow_ups[5]`, `T02.old.follow_ups[6]`, `T02.old.follow_ups[7]`, `T07a.old.follow_ups[4]` |
| TI-058 | before_production | Chain facts nobody has measured (read-only, public RPC) | All open. They need only read calls to the public RPC, paced, no cluster: the all-logs ratio and calldata size (design test 1), 50 status-0 transactions (design test 10), the block time and state window for the worker defaults, whether 0x387a...8755 is a router, the two hooks missing from the hook table, the odd Pools and non-canonical v3 pools, the second Flap pair factory, liquidity for Flap and across a graduation, names for the 18 archive-only topics. | N-15 | `AUD.N2`, `AUD.N7`, `RM.P0.11`, `RM.P0.12`, `RM.R3`, `F03R.S8.2`, `F03R.S8.3`, `F03R.S8.4`, `PB.8`, `REV1.NR7`, `REV1.NR8`, `T03.follow_ups[0]`, `T03.follow_ups[5]`, `R02.follow_ups[1]`, `R01.found[3]`, `R05.found[4]`, `R05.found[5]`, `R05.found[6]`, `T06d.not_done[2]`, `T06d.follow_ups[6]`, `T06d.found[5]`, `R02.old.follow_ups[1]` |
| TI-059 | before_production | Nothing was checked at full size: registry boot memory, deep repair, lightweight deletes, disk | Open. Needs the rebuilt database (N-17) and an operator approval. The live pod limit is 3 GiB and 6.7 GiB was measured in the backfill before the read was streamed. | N-16 | `AUD.D9`, `PB.4`, `RM.P3.7`, `T01.old.follow_ups[3]`, `T07a.follow_ups[0]`, `T03.not_done[2]`, `T07a.old.follow_ups[0]` |
| TI-060 | blocker | The rebuild of the test database and the live start are a checklist, not a task in the plan | FINAL-CHECKLIST.md (2026-11-25 01:32) sections B, C and D are the run list: add the 16 vCPU node, delete the stale new-schema databases, apply all migrations to an empty robinhood, seed quote assets, backfill from Blob, build state and the hand-over checkpoint, check the data, start live, restart test, start the metadata worker. No task of plan.json owns it and no agent may touch the cluster, so it needs an operator and a results document (checklist G). Every deploy-order note of the agents belongs in that run: apply 0001 to 0010 before any binary starts; the fold and the worker refuse to start without their columns. Old rows the rebuild replaces: uniswap-v2 Flap tokens, doubled view-target rows from before 0010, receipt_known 0 on archive rows. The worker is at replicas 0 today (evm-lane.yaml:482); until it runs, the tape shows null amounts and the chart answers 503 for a token with no token_meta row. | N-17 | `RM.P12.3.1`, `R01.follow_ups[1]`, `R01.follow_ups[2]`, `R03.follow_ups[0]`, `R03.found[2]`, `R02.follow_ups[4]`, `T02.follow_ups[3]`, `T06d.follow_ups[7]`, `T08.follow_ups[4]`, `T01.follow_ups[2]`, `T01.follow_ups[3]`, `T01.old.follow_ups[5]`, `RV2.follow_ups[5]`, `PB.10`, `T05b.follow_ups[1]`, `T09b.old.found[1]`, `R02.old.follow_ups[5]`, `T02.old.follow_ups[3]` |
| TI-061 | before_production | Code that no review has read | Review 1 section 9 lists what it did not read. RV2 covers only the level "does it break the ClickHouse checks". T03, R03, T11a and T11b merged or will merge after both reviews. | N-18 | `REV1.NR2`, `REV1.NR4`, `REV1.NR5`, `REV1.NR6`, `REV1.NR3`, `RV2R.NR1`, `RV2R.NR2`, `RV2.not_done[1]`, `RV2.not_done[2]` |
| TI-062 | before_production | Rollout steps after the tests have no task: switching the test tenant, promoting the branches | Roadmap 12.3 steps 3 to 6 and the promotion of feat/hood-v3 and hood-v3-fe have no task. The workflow leaves main out of its branch list on purpose (hood-fold-clickhouse.yml:41-51). | N-19 | `RM.P12.3.3`, `RM.P12.3.4`, `RM.P12.3.5`, `PB.19`, `R04.follow_ups[7]` |

## 5. Category 3: requires the owner's decision (17 entries, 67 items)

| Id | Decision | Why it is open | Blocks | Items merged here |
|---|---|---|---|---|
| TI-063 | DN-01 | **Where the archive lives, who owns it, who runs the producer tool (D4).** decisions.json D4_archive_account_and_owner is empty. It gates T04. | T04, T07b, T12a | `DEC.D4`, `RM.P0.4`, `RM.P0.9`, `RM.P4.3`, `RM.P4.5`, `AUD.N8` |
| TI-064 | DN-02 | **Is the existing archive protected against deletion (FLAG_archive_protected).** decisions.json FLAG_archive_protected is empty. The account has no soft delete, no versioning and no lock, in a resource group another project deleted wholesale (audit section 7). It gates T04. | T04 | `DEC.FLAG_archive_protected`, `RM.P0.7`, `RM.P0.8`, `RM.R1` |
| TI-065 | DN-03 | **Which ClickHouse server and version the lane runs on, and where production runs (D5).** decisions.json D5 is empty. Every test ran on 25.3.8, single node, not replicated. | T12b, N-19 | `DEC.D5`, `RM.P0.5`, `RM.P12.3.6`, `RM.R8`, `AUD.N1`, `AUD.N9`, `MX.10.5`, `PB.2`, `PB.3` |
| TI-066 | DN-04 | **Lifetime distinct traders and the reason codes for unknown (D6).** decisions.json D6 is empty. Today traders is null on the three routes and cohort_reason is served as 9. | N-06 | `DEC.D6`, `RM.P0.6`, `RM.P8.8`, `AUD.G63.2`, `MX.5.2`, `MX.5.9`, `T08.follow_ups[6]`, `T08.follow_ups[7]`, `T09a.found[0]`, `T09a.found[1]` |
| TI-067 | DN-05 | **Order of the launch decoders for the remaining launchpads (D7).** decisions.json D7 is empty. It gates T06c. | T06c | `DEC.D7` |
| TI-068 | DN-12 | **What "liquidity" means for a v3 or v4 pool.** Tracking is built and equals the contract on 12 pools, but v3 and v4 stay unknown: state.rs:49 (CL_LIQUIDITY_CLAIMED = false). Virtual reserves were 0.0003 to 191 times the tokens the sampled v3 pools hold. Pool hook fees are not decoded either. | N-03, N-09 | `AUD.G62.4`, `RM.P6.7`, `T06d.not_done[0]`, `T06d.follow_ups[0]`, `T06d.follow_ups[1]`, `T06d.follow_ups[5]` |
| TI-069 | DN-13 | **Value of ST__HOOD_TRADING__TOKENS_STATE_MAX_AGE_BLOCKS.** No default exists; trading on the new schema stays off without it (robinhood_directory.rs). | N-07 | `T10.follow_ups[2]` |
| TI-070 | DN-14 | **How a token or pool is delisted on the new schema.** The new tables have no delete marker (review F34). A token the old indexer tombstoned is listed again when the trading switch is flipped. | N-07 | `REV1.F34` |
| TI-071 | DN-15 | **Cohort thresholds and who is judged.** cohorts.rs:50 (SNIPER_WINDOW_BLOCKS = 20, about 2 s on this chain) and :58 (BUNDLE_MIN_BUY_TXS = 4 in one 0.1 s block) are the old lane defaults, not validated. Sniper and bundler are judged for tokens with no creator, where the creator cannot be excluded. | N-03, N-09 | `T06b.follow_ups[0]`, `T06b.follow_ups[7]`, `T06b.follow_ups[8]` |
| TI-072 | DN-18 | **Make hood-fold-clickhouse a required check on feat/hood-v3.** feat/hood-v3 has no branch protection and no ruleset (R04, read only). The gh api call is in docs/architecture/robinhood-v3/12-clickhouse-ci-gate.md section 4 and was not run. run.py merges with gh pr merge without reading a check (N-13 must land first). | N-13 | `R04.follow_ups[6]`, `R04.found[2]`, `RV2.follow_ups[1]` |
| TI-073 | DN-19 | **Fixes tracker entries and Linear issues for agent pull requests.** Agents were refused the fixes_list tool and did not go around it. Not logged: R01 (PR 4946), R02 (PR 4948), T11b (PR 13495). T05b and T06b logged nothing because nothing is deployed. No task pull request names a Linear issue although the repo rule asks for one. | N-19 | `REV1.NR10`, `R01.not_done[1]`, `R02.follow_ups[7]`, `T11b.follow_ups[7]`, `T05b.follow_ups[4]`, `T06b.follow_ups[14]`, `T06b.follow_ups[15]`, `T07a.found[5]`, `RV2R.NR6`, `R02.old.follow_ups[8]`, `T07a.old.found[5]` |
| TI-074 | DN-20 | **Product sign-off on what changes meaning for users.** Listed by the matrix section 7 and added to by the agents: realized profit counts fees as cost; holder and early-buyer totals count the primary quote only; following_trades now stays true after graduation; wallet balances have no fallback rate when the fold is behind; a dollar bar traded only in a non-primary quote is not drawn. | N-06, N-12, N-19 | `RM.R5`, `T09c.found[0]`, `T09c.follow_ups[4]`, `T09c.follow_ups[6]`, `T09b.old.found[0]`, `T11b.follow_ups[1]` |
| TI-075 | DN-21 | **Paid RPC provider and plan for production (D3, second half).** D3 covers testing only. Receipts are off (config RECEIPTS_BY_DEFAULT = false), so receipt columns are unknown on every live row until a paid provider is chosen. | N-19 | `RM.R2`, `T03.follow_ups[2]` |
| TI-076 | DN-23 | **How feat/hood-v3 and hood-v3-fe are promoted, and who reviews that.** The roadmap assumed pull request 4895 would be merged after phase 1. Instead 19 task pull requests were merged into feat/hood-v3, and nothing goes to robinhood, dev or main by this program. | N-19 | `RM.R9` |
| TI-077 | DN-06 | **Approval of the load test on the test cluster (APPROVE_load_test).** decisions.json APPROVE_load_test is empty. It gates T12b and, by the same reasoning, N-16. | T12b, N-16 | `DEC.APPROVE_load_test` |
| TI-078 | DN-07 | **Approval to retire the old lane (APPROVE_retirement).** decisions.json APPROVE_retirement is empty. It gates T12c. Not reversible. | T12c | `DEC.APPROVE_retirement` |
| TI-079 | DN-24 | **Approval to measure the live path on the test cluster (APPROVE_live_latency_test_on_test_cluster).** The key was added to decisions.json on 2026-11-25 and is empty. It gates T11m. | T11m | `DEC.APPROVE_live_latency_test_on_test_cluster` |

### The questions, the options and the recommendation

| Id | GOAL.md | Question | Options | Recommendation |
|---|---|---|---|---|
| DN-01 | parked | Where does the raw archive live, who owns it, and who runs the producer tool (D4)? | (1) The existing account hoodbfd1f2b8 with protection added; (2) A dedicated storage account in its own resource group; (3) Leave as is | A dedicated account in its own resource group, an owner named in decisions.json, the producer scripts committed to a repo, and a write token scoped to create and read. |
| DN-02 | parked | Is the existing archive protected against deletion (FLAG_archive_protected)? | (1) Resource lock plus soft delete and versioning now; (2) Immutability policy; (3) Not yet | Lock and soft delete today; it needs no code and review R05 shows the archive is the only source for history. |
| DN-03 | parked | Which ClickHouse server and version does the lane run on, and where does production run (D5)? | (1) Its own 25.3 server; (2) The shared 24.8 server after re-running the tests there; (3) Decide at the production gate | Its own server on 25.3, the version every test ran on. If 24.8 or replication is wanted, re-run the harness and the playbook tests there first. |
| DN-04 | parked | Are lifetime distinct traders and the reason codes for unknown still wanted (D6)? | (1) Header only, one statement over token_trader_stats, no schema change; (2) On the board too, with a counter in token_state; (3) Drop both | Header only for traders (the T08 proposal), nothing on the board, and no reason codes: the three _known flags are enough. |
| DN-05 | parked | In which order are launch decoders built for the remaining launchpads (D7)? | (1) By share of v4 pools; (2) By trading volume; (3) Named by product | By share of v4 pools in the R05 sample (estimate): Doppler 16.6 percent, Long.xyz 5.1, Pools Instant 3.8, Letscash 1.3, Clanker 1.1. Product may reorder. |
| DN-06 | parked | May the load test and the full-size checks run on the test cluster (APPROVE_load_test)? | (1) Yes, after the rebuild; (2) No | Yes, after N-17 and T12a. |
| DN-07 | parked | May the old lane be retired (APPROVE_retirement)? | (1) After the agreed unused period; (2) Not yet | Not yet. Decide after N-19 and an agreed period with the old lane unused. |
| DN-12 | parked | For a v3 or v4 pool, is liquidity the virtual reserves at the current price, or the tokens the pool holds? | (1) Virtual reserves (built and validated; set CL_LIQUIDITY_CLAIMED); (2) Held tokens (needs Collect and Flash logs for v3 and per-range amounts for v4; not built); (3) Stay unknown | Stay unknown until five such tokens are compared with what Axiom shows (04j test T14), then choose the one that matches. |
| DN-13 | parked | What is the value of ST__HOOD_TRADING__TOKENS_STATE_MAX_AGE_BLOCKS? | (1) 600 blocks, the readiness limit T02 suggested (estimate); (2) A value from the measured fold lag | Measure the fold lag on the rebuilt database first; start from 600 blocks (about 60 s, an estimate). |
| DN-14 | parked | How is a token or pool delisted on the new schema? | (1) A small operator table the trading statements read; (2) An is_deleted column on tokens and pools; (3) No delist | A small operator table read by T1 and P2. It needs no fold change and no rewrite of history. |
| DN-15 | parked | Cohort rules: keep the old thresholds, and judge tokens that have no creator? | (1) Keep 20 blocks and 4 buy transactions for parity; judge every token; (2) Rescale to chain time (about 80 blocks for 8 s); (3) Leave sniper unknown without a creator, as the old lane did | Keep the old values until the member sets are compared with the old lane (N-08), then decide. Any change raises the detector version. |
| DN-18 | parked | Make hood-fold-clickhouse a required check on feat/hood-v3? | (1) Yes, after N-13; (2) No | Yes, after N-13 makes the master wait for checks. The command is in 12-clickhouse-ci-gate.md section 4. |
| DN-19 | parked | How are agent fixes logged in the Fixes tracker, and do task pull requests need a Linear issue? | (1) The master logs one entry per merged fix; (2) Allow the fixes tools for agents; (3) Log by hand at the first deploy | Log the three entries by hand when the lane first runs on a tenant (N-19), check by hand. One umbrella Linear issue for the program. |
| DN-20 | parked | Does product accept the meaning changes users will see? | (1) Accept the list; (2) Change items before the switch | Accept, with two changes to consider: count trades in every quote on holder and early-buyer rows, and decide whether an outside rate may be used when no on-chain rate exists. |
| DN-21 | parked | Which paid RPC provider and plan for production (D3, second half)? | (1) Decide at the production gate; (2) Decide now | At the production gate. Then flip RECEIPTS_BY_DEFAULT and run design test 5. |
| DN-23 | parked | How are feat/hood-v3 and hood-v3-fe promoted, and who reviews that? | (1) One reviewed pull request into robinhood and ft-1-hood after N-18; (2) Phase by phase | One pull request each after review 3 (N-18) passes, reviewed by a person. |
| DN-24 | on path | May the live path be measured on the test cluster (APPROVE_live_latency_test_on_test_cluster)? | (1) Yes, after T11a is merged and the database is rebuilt; (2) No | Yes, after T11a and N-17. The owner rule is that the live path is not complete until latency, reliability and recovery are measured. |

DN-01 to DN-07 and DN-24 are the empty keys of `orchestration/decisions.json` (D4, FLAG_archive_protected, D5, D6, D7, APPROVE_load_test, APPROVE_retirement, APPROVE_live_latency_test_on_test_cluster). The others are new. Numbers left unused on purpose: DN-08 to DN-11 were the four questions of study S01 and the owner decided them as L1 to L4 (category 1); DN-16 (recovery of historic pool names) is parked by GOAL.md and sits with N-01; DN-17 (the gap after the archive end) is accepted for testing by FINAL-CHECKLIST row D3 (category 4); DN-22 (running the metadata worker) is FINAL-CHECKLIST row D5 and sits with N-17.

## 6. Category 4: accepted as is (24 entries, 93 items)

| Id | What | Reason, and what would change it | Items merged here |
|---|---|---|---|
| TI-080 | Receipts are off by default | Reason: decision D3 keeps the lane on the public RPC, which throttles receipts. The off path writes receipt_known = 0 and the on path is tested. Changes when a paid RPC is chosen (DN-21): flip RECEIPTS_BY_DEFAULT and run design test 5. | `RM.P3.3`, `T03.not_done[0]` |
| TI-081 | blocks.log_count keeps three meanings | Reason: T03 added total_log_count with a known flag instead of changing an existing column (0004:46-47). Changes if a reader starts to use log_count as a completeness proof. | `T03.found[2]` |
| TI-082 | A fold that starts inside history misregisters tokens whose launch or pool creation it never saw | Reason: every load in the plan starts at block 0 and live continues from its checkpoint, so the registry always holds the launch. Changes if any load or cold start begins above block 0 on an empty registry, or if T06e finds this is the cause of the unplaced trades. | `R01.found[2]`, `T06a.follow_ups[3]`, `T06a.old.follow_ups[3]` |
| TI-083 | State written between a pool creation and the launch event of one transaction is not carried over | Reason: no recorded Flap or Pons creation has such a log. Changes if a fixture or the chain shows a swap between the two. | `R01.found[1]`, `RV2R.N3`, `RV2.found[2]` |
| TI-084 | The fault hook stays compiled into the production binary | Reason: review 1 found it is not reachable by environment or HTTP and refuses before sending; moving it behind a feature changes how the test crate is built. Changes if any setting or route can reach it. | `REV1.F26`, `R03.not_done[0]`, `RV2R.S5.F26` |
| TI-085 | The double kill samples every third insert boundary | Reason: a full sweep is about 13 x 14 x 14 databases; the sample keeps the job near 8 minutes. Changes if a double-kill defect is ever found: run the full sweep once by hand. | `R03.follow_ups[2]`, `RV2R.LM3` |
| TI-086 | The writer lease is a lane of checkpoints, not a Kubernetes Lease | Reason: the repo has no Kubernetes client; the lease is tested on a server (fold_clickhouse.rs:2177). Changes if two clusters could ever write one database. | `T07a.not_done[1]`, `T07a.old.not_done[1]` |
| TI-087 | Replay exits after 3 failures with no back-off | Reason: review 1 judged it acceptable for a Job (replay.rs:479, :507). Changes if replay becomes a long-running mode. | `T01.old.found[2]` |
| TI-088 | No correction of a kept history load is built for pool names | Reason: PLAN_test_database deletes the stale databases and rebuilds, which report R05 calls simpler than correcting. Changes if a loaded history must be kept. | `R05.follow_ups[4]`, `RM.R4` |
| TI-089 | Rows the old worker gave up on would read settled | Reason: the worker has only ever been at replicas 0, so no such row exists. Changes if the pre-R02 worker ran against any database: find decimals_known = 0 AND complete = 1 rows and insert them again as gave_up. | `R02.follow_ups[8]`, `R02.old.follow_ups[9]` |
| TI-090 | A parked curve is read again after every restart | Reason: small cost, no wrong data. | `R02.found[4]`, `R02.old.found[4]` |
| TI-091 | erc20_decimals and pons_curve_reserves now answer None for an oversized word, also for the old indexer | Reason: intended by F29 and stated in PR 4948. Changes if the old lane shows tokens losing decimals. | `R02.found[5]`, `R02.old.found[5]` |
| TI-092 | A Flap TaxCharged from an emitter outside the 49 contracts is not in the version 1 archive | Reason: the Flap Portal is one of the 49 and no other emitter is known. Changes if a Flap tax event from another contract is found. | `T03.follow_ups[6]` |
| TI-093 | token_state.as_of_block is not a freshness stamp | Reason: the fold writes a state row only when a token is touched; T10 works around it with the ingest checkpoint and the docs say so. The remaining weakness is F13 (N-07). Changes if any other reader uses as_of_block alone. | `T10.found[0]` |
| TI-094 | Cohort holdings can be low for a pool-only token | Reason: its ledger began mid-life (ledger_ok = 0), which the API already serves as not vouched for. | `T06b.follow_ups[13]` |
| TI-095 | A read of token_state without FINAL can return the old or the back-filled row after 0007 | Reason: the two rows differ only in launch_time and readers that need it use T1. Moot after the rebuild (N-17). | `T08.follow_ups[5]` |
| TI-096 | The workflow pulls ClickHouse 25.3 from Docker Hub | Reason: no 429 was seen in the runs read. Changes at the first 429: switch to a mirror. | `T02.follow_ups[2]`, `T02.old.follow_ups[2]` |
| TI-097 | No manual run with an empty filter was made | Reason: workflow_dispatch needs the file on the default branch; the same case runs as a step of every run. | `R04.not_done[0]` |
| TI-098 | Flaws of the old Robinhood indexer live path | Reason: the old lane is to be retired (T12c) and T11a is told not to copy these shapes (study S01 section 6.7). Changes if the old lane stays in service beyond the agreed period. | `S01R.O1`, `S01R.O2`, `S01R.O3`, `S01R.O4`, `S01R.O5`, `S01R.O6`, `S01R.O7`, `S01R.O8`, `S01R.O9`, `S01R.O10`, `S01R.O11`, `S01.found[0]`, `S01.found[1]`, `S01.found[2]` |
| TI-099 | Solana notes from study S01 | Reason: outside this program. A stale code comment about the commitment level, and board handlers that were not re-verified. Report to the Solana owners. | `S01R.ST4`, `S01R.ST5`, `S01R.ST3`, `S01.found[3]`, `S01.not_done[2]` |
| TI-100 | Decisions the agents recorded and the code follows | Reason: each is written in the code or docs and none contradicts an owner decision. Listed so they are visible: receipt_known defaults to 0 for old rows; effective_gas_price keeps the transaction gasPrice; the restart guard runs after every boot; a changed window size stops the fold; a readiness probe on /readyz; /healthz kept as a second name; detector names and versions; an insider is a transfer recipient; the insider rule also excludes the Portal, PoolManager, hooks and routers. Changes on an owner objection. | `T01.old.follow_ups[7]`, `T01.old.follow_ups[8]`, `T01.old.follow_ups[9]`, `T01.old.follow_ups[10]`, `T01.old.follow_ups[11]`, `T01.old.follow_ups[12]`, `T06b.follow_ups[1]`, `T06b.follow_ups[9]`, `T06b.follow_ups[10]` |
| TI-101 | Notes that report no defect and need no action | Reason: each states a fact, a brief wording difference, or a change already made in the same pull request. Kept here so the count reconciles. The 'uniswap-v4' slug T10 saw is a test fixture (foldv3/fold.rs:3371, inside mod tests from :3352). | `R01.found[0]`, `R04.found[1]`, `R04.found[4]`, `T01.found[0]`, `T02.found[5]`, `T03.not_done[1]`, `T03.found[0]`, `T03.found[1]`, `T03.found[3]`, `T05a.not_done[0]`, `T05a.not_done[2]`, `T06a.not_done[1]`, `T06a.found[2]`, `T06a.found[3]`, `T06b.follow_ups[12]`, `T06d.not_done[1]`, `T06d.found[4]`, `T07a.found[3]`, `T09b.found[1]`, `T09c.found[2]`, `T10.found[2]`, `T11b.not_done[0]`, `T11b.found[3]`, `T02.old.found[5]`, `T06a.old.not_done[1]`, `T06a.old.found[2]`, `T06a.old.found[3]`, `T07a.old.found[3]` |
| TI-102 | FIX2 weakened one unit test by one row | Reason: the loop no longer requires the PoolManager to be in the 49 archive addresses. The same test asserts it is not in that list, the archive selects it through its own field, and review 2 prescribed exactly this change. Changes if the PoolManager is ever moved into the list. | `FIX2.found[0]` |
| TI-103 | The blocks between the archive end and the chain head will not be closed while testing | Reason: FINAL-CHECKLIST.md row D3 (2026-11-25): live starts at the hand-over block 120,626,215 and on the free public RPC the gap since 22 November will not close; that is expected in testing. The gap was 1,655,282 blocks on 2026-11-24 and grows about 824,000 a day (audit section 7). No history is downloaded again (PLAN_test_database). Changes at the production gate: a paid RPC (DN-21) or an extension of the archive by its operator (DN-01). | `F03R.S6.2`, `RM.P0.10`, `AUD.S10.1`, `PB.6` |

## 7. Proposed new tasks, in order

19 tasks. Each is sized for one agent session. Severity says when the work is needed: blocker (for the goal path), before production, or later. The GOAL.md column says whether the owner wants it worked now: 5 are on the path, 14 are parked.

| Order | Id | Severity | GOAL.md | Title | Repo | Depends on | Gates and decisions | Entries |
|---:|---|---|---|---|---|---|---|---|
| 1 | N-13 | blocker | on path | Master script: start tasks only from a green branch; wait for checks before a merge | none | nothing | none | TI-056 |
| 2 | N-01 | before_production | parked | History pool naming: the backfill registry pass and the replay pass the launcher evidence | st | T03, FIX2 | none | TI-044 |
| 3 | N-15 | before_production | parked | Read-only chain measurements (public RPC, no cluster) | none | nothing | none | TI-058 |
| 4 | N-17 | blocker | on path | Run and record FINAL-CHECKLIST sections B to D: rebuild the test database from Blob, check it, start live | none, cluster | FIX2, Q01 | FLAG_test_clickhouse_available, PLAN_test_database | TI-060 |
| 5 | N-02 | before_production | parked | A retried or restarted window writes the same rows: rate book seed, open minute, insert token | st | R03, FIX2 | none | TI-045 |
| 6 | N-04 | before_production | parked | Versions, ingest_log and seed hygiene | st | FIX2 | none | TI-047 |
| 7 | N-03 | before_production | parked | Fold correctness, round 2: pool contracts, routers, main market, reorg leftovers | st | N-15 | none | TI-046 |
| 8 | N-09 | before_production | parked | Backfill phase C builds cohorts and v3 and v4 liquidity | st | N-03 | none | TI-052 |
| 9 | N-05 | before_production | parked | Enrichment worker, round 2 | st | Q01 | none | TI-048 |
| 10 | N-06 | before_production | on path | Read API, round 2 | st | Q01, T11a | none | TI-049 |
| 11 | N-07 | before_production | parked | Trading path, round 2 | st | Q01, N-01 | DN-13, DN-14 | TI-050 |
| 12 | N-10 | before_production | parked | Harness tests the agents listed as missing | st | R03, FIX2 | none | TI-053 |
| 13 | N-14 | before_production | parked | Metrics and alert rules for the lane | st | T11a | none | TI-057 |
| 14 | N-08 | before_production | on path | Old against new data comparison on the test ClickHouse (checklist E4) | none, cluster | N-17, Q01 | FLAG_test_clickhouse_available | TI-051 |
| 15 | N-16 | before_production | parked | Full-size checks on the test cluster | none, cluster | N-17, T12a | FLAG_test_clickhouse_available, APPROVE_load_test | TI-059 |
| 16 | N-12 | before_production | on path | Frontend, round 2 | fe | T11b, T11c, N-06 | none | TI-055 |
| 17 | N-18 | before_production | parked | Independent review 3: code no review has read | none | T11a | none | TI-061 |
| 18 | N-19 | before_production | parked | Rollout runbook: switch the test tenant, then promote the branches | none, cluster | N-17, N-06, N-07, N-08, N-12, T11a, T12a | DN-23 | TI-062 |
| 19 | N-11 | later | parked | Bring documents, the schema generator and the statement file in line with the code | st | N-04, N-06, N-07 | none | TI-054 |

### N-13: Master script: start tasks only from a green branch; wait for checks before a merge

GOAL.md: on path (supports step 1: green must mean both workflows on the tip before anything starts).
Severity: blocker. Repo: none. Depends on: nothing. Gates: none.

Files:

- `orchestration/run.py`
- `orchestration/COMMON.md`
- `orchestration/build_briefs.py`

What to do:

- integ_build returns green_sha == tip sha instead of the final return True (hole 1).
- Give a queued or running ClickHouse run a time limit (hole 2).
- Re-run a cancelled run, a lost runner or a start-up failure instead of starting a fix agent (hole 3).
- Look the ClickHouse run up by commit, event push and branch (hole 4).
- Say in the log that Task CI runs on the throwaway merge ci/hood-integ and only the ClickHouse run is on the exact commit (hole 5).
- finish waits for the pull request checks before gh pr merge (hole 6). This must land before DN-18 makes the check required.
- Remove the header sentence that asks an agent to re-run CI, or change rule 3; they contradict each other today.
- Start the unit tests of the changed crates on each task pull request, or state that the integration build is their first run.
- Give each worktree its own hook path. Decide how agents log to the Fixes tracker (DN-19).

Done means:

- A red or missing result never lets a backend task start (shown with the fake agent used on 2026-11-24).
- A task pull request is merged only after its checks are green.

### N-01: History pool naming: the backfill registry pass and the replay pass the launcher evidence

GOAL.md: parked (named in GOAL.md: historic pool-name repair is a separate workstream).
Severity: before_production. Repo: st. Depends on: T03, FIX2. Gates: none.

Files:

- `crates/st-indexerd-evm/src/foldv3/backfill.rs`
- `crates/st-indexerd-evm/src/foldv3/replay.rs`
- `crates/st-indexerd-evm/src/foldv3/fold.rs`
- `crates/st-evm-core/src/launchpads.rs`
- `docs/architecture/robinhood-v3/07-archive-replay.md`
- `docs/architecture/robinhood-v3/08-parallel-backfill.md`

What to do:

- registry_filter also reads every log of the addresses in launchpads::V4_LAUNCHERS, POOLS_LIQUIDITY_LAUNCHER, POOLS_TOKEN_FACTORY and SHARED_HOOK_FRONTENDS, taken from those tables.
- window_of and replay read_window pass the transaction to (raw_transactions.to_addr, archive transactions.to) to init_txs_of.
- Replace the test without_the_creating_transactions_logs_the_name_is_the_hook_rule with one that pins replay and backfill names equal to live names on the five recorded fixtures, using the archive selection and to.
- Raise DECODER_VERSION in the same change: R01 and this task change what is written, and review 2 asks for it before the first kept write.
- Measure the time of the pass when it first runs and write it down.
- Do not add hooks to the hook table here; that waits for N-15.

Done means:

- On the five fixtures the registry pass, the replay and live give the same venue for every pool (test).
- No RPC call is added.
- Task CI and hood-fold-clickhouse green.

### N-15: Read-only chain measurements (public RPC, no cluster)

GOAL.md: parked (not on the path).
Severity: before_production. Repo: none. Depends on: nothing. Gates: none.

Files:

- `review/N15-chain-measurements.md (new)`
- `review/N15-evidence/ (new)`

What to do:

- Design test 1: all logs against selected logs and calldata size on 10,000 recent and 10,000 peak blocks. Needed before ST_EVM_FOLD_RAW_ALL_LOGS is on for longer than a test.
- Design test 10: 50 status-0 transactions of the archive against the RPC.
- Block time, the fold normal distance from the head, how far back the node keeps state: set ST_EVM_ENRICH_FOLD_MAX_LAG_BLOCKS from them.
- Is 0x387a453d75a1b8fa825a9b9d4ad87323c0f48755 a router. Do other launchpads share hooks 0x48b8f6ad... and 0xefe66981... before they go into the hook table.
- The Pools pools with fee 10,000 and spacing 200; the token factory without the LiquidityLauncher; the second Flap pair factory 0x0d1ebb17...; the share of trades in non-canonical v3 pools.
- Liquidity check for the Flap portal, more Pons curves and one token across its graduation.
- Names for the 18 archive-only topics (4byte or the producer selection.py). The name() of the 54 quote assets with an empty name.
- Pace under 8 calls a second with a generic User-Agent. Report only. Every number measured or labelled.

Done means:

- The report answers each point with the method and the number of calls.

### N-17: Run and record FINAL-CHECKLIST sections B to D: rebuild the test database from Blob, check it, start live

GOAL.md: on path (steps 3 to 5: FINAL-CHECKLIST sections B, C, D).
Severity: blocker. Repo: none (needs the test cluster). Depends on: FIX2, Q01. Gates: FLAG_test_clickhouse_available, PLAN_test_database.

Files:

- `FINAL-CHECKLIST.md`
- `review/N17-rebuild-result.md (new)`
- `scripts/hood/* (read only)`
- `k8s/testing/evm/migrate.sh (read only)`

What to do:

- Operator task. It follows FINAL-CHECKLIST.md rows B1 to B8, C1 to C9 and D1 to D5 and changes nothing in that list.
- Start only when checklist A1 is met: the master log shows GREEN on the branch tip, both workflows on one commit. Record that commit; build the images from it.
- Delete only the stale new-schema databases the checklist names. Never pulse_evm.
- Apply migrations 0001 to 0010 with migrate.sh to an empty robinhood before any binary starts.
- Backfill from the Blob archive, blocks 0 to 120,626,215. No new download. Build state and the hand-over checkpoint with the real block hash.
- Record every count of section C as measured. Row C6 must show Flap tokens as flap with a launch event. Record, for row C8, that cohorts and v3 and v4 liquidity are unknown for backfilled history (N-09 is parked) and that some old v4 pools carry a wrong label (N-01 is parked).
- Start live from the hand-over checkpoint; show no gap and no duplicate; run the restart test; start the metadata worker.

Done means:

- Every row of checklist sections B, C and D has a result and a status in the results document.
- One database robinhood built by one recorded commit.

### N-02: A retried or restarted window writes the same rows: rate book seed, open minute, insert token

GOAL.md: parked (medium and low review findings).
Severity: before_production. Repo: st. Depends on: R03, FIX2. Gates: none.

Files:

- `crates/st-indexerd-evm/src/foldv3/fold.rs`
- `crates/st-indexerd-evm/src/foldv3/quotes.rs`
- `crates/st-indexerd-evm/src/foldv3/window.rs`
- `crates/st-indexerd-evm/src/foldv3/run.rs`
- `crates/st-indexerd-evm/tests/fold_clickhouse.rs`
- `crates/st-indexerd-evm/tests/fixtures/`

What to do:

- Seed each rate series from rows strictly before the first block of the window to fold, bounded by minute (F06, F23).
- Seed swap_closed as well as last_closed (F25).
- Rebuild the open minute from stored swaps at boot, or persist it (F06, T02, T07a).
- Put the window end in the insert token, or record the planned window before the first insert (F15).
- Harness: a fixture with a real WETH/USDG pool so the on-chain rate path runs in the kill test; a changed window size after a partial write; one insert above the server block size (F37).
- Raise DECODER_VERSION if any stored value changes.

Done means:

- The kill tests pass with the rate fixture and compare dollar fields exactly.
- A retried window after a changed window size loses no row (test).
- Task CI and hood-fold-clickhouse green.

### N-04: Versions, ingest_log and seed hygiene

GOAL.md: parked (medium and low review findings).
Severity: before_production. Repo: st. Depends on: FIX2. Gates: none.

Files:

- `migrations/clickhouse-robinhood/0011_*.sql (new)`
- `crates/st-indexerd-evm/src/foldv3/fold.rs`
- `crates/st-indexerd-evm/src/foldv3/commit.rs`
- `crates/st-indexerd-evm/src/foldv3/rows.rs`
- `crates/st-indexerd-evm/src/foldv3/quotes.rs`
- `crates/st-indexerd-evm/src/foldv3/metrics.rs`
- `crates/st-indexerd-evm/src/verified_quotes.rs`
- `evidence/phase4/schema/build_schema.py`

What to do:

- A guard test that ties DECODER_VERSION to behaviour, so a decoder change cannot ship under the same number (F18; the raise itself is in N-01).
- Remove or lengthen the ingest_log TTL, or keep the version stamps somewhere durable (F09).
- Put cohort_members in TABLE_ORDER, ingest_log and the rows metric (cross-task 9).
- The column-list test reads every migration file of the directory and checks types (F20).
- Guard the 0007 back-fill so it runs once (F21).
- Honour usd_method or drop the column (F31). A delete step for a removed quote asset; a test that every list row parses (F32).
- Fill the 54 empty quote asset names in a new seed with a raised list version (source: N-15 or pulse_evm.quote_assets).
- De-duplication window on token_meta. A prune rule for checkpoints (43,200 rows a day). Decide on the L1 block number of roadmap phase 3.
- Same change in build_schema.py.

Done means:

- The migration applies twice in the harness.
- ingest_log holds a row for cohort_members.
- Task CI and hood-fold-clickhouse green.

### N-03: Fold correctness, round 2: pool contracts, routers, main market, reorg leftovers

GOAL.md: parked (medium and low review findings).
Severity: before_production. Repo: st. Depends on: N-15. Gates: none.

Files:

- `crates/st-indexerd-evm/src/foldv3/fold.rs`
- `crates/st-indexerd-evm/src/foldv3/cohorts.rs`
- `crates/st-indexerd-evm/src/foldv3/state.rs`
- `crates/st-indexerd-evm/src/foldv3/run.rs`
- `crates/st-indexerd-evm/src/foldv3/correct.rs`
- `crates/st-indexerd-evm/src/foldv3/metrics.rs`

What to do:

- Add the token registered v2 pair and v3 pool addresses to excluded_addrs and to the insider rule; raise the detector versions and DECODER_VERSION (F14).
- Add 0x387a453d75a1b8fa825a9b9d4ad87323c0f48755 to KNOWN_ROUTERS only if N-15 shows it is a router; raise ROUTER_LIST_VERSION. Add a counter for recipient equals the transaction to and is not the sender (F16).
- Withdraw a cohort member whose only trade a reorg removed, or show that the repair already does.
- Decide and write the rule for a pool-only token whose first pool dies (main market).
- After a reorg repair: balances.last_block, the wrapped transfers count, and the state when a merge dropped the pre-fork row. Confirm with a test what readers see.
- liquidity_added and liquidity_removed rows in token_events only if DN-12 needs a recount from events.

Done means:

- A creator transfer to a v2 pair or v3 pool makes no insider and no holder (test).
- token_state.holders and statement HO1 agree on a fixture with a v2 pool.
- Task CI and hood-fold-clickhouse green.

### N-09: Backfill phase C builds cohorts and v3 and v4 liquidity

GOAL.md: parked (not on the path: the checklist accepts unknown for cohorts and liquidity (row C8)).
Severity: before_production. Repo: st. Depends on: N-03. Gates: none.

Files:

- `crates/st-indexerd-evm/src/foldv3/buildstate.rs`
- `crates/st-indexerd-evm/src/foldv3/cohorts.rs`
- `crates/st-indexerd-evm/src/foldv3/backfill.rs`
- `scripts/hood/backfill_state_inputs.sh`
- `docs/architecture/robinhood-v3/08-parallel-backfill.md`

What to do:

- A detector pass over trades and transfers in phase C that writes cohort_members and sets the three _known flags as live does.
- Rebuild in-range liquidity, price and tick of each v3 and v4 main market from its last Swap and the liquidity changes after it.
- State what a sequential replay does to a token it re-registers.

Done means:

- The test the_state_built_from_the_tables_equals_the_sequential_state compares the cohort fields again, without clearing them.
- Task CI and hood-fold-clickhouse green.

### N-05: Enrichment worker, round 2

GOAL.md: parked (medium and low review findings; the worker fix the checklist needs (R02) is merged).
Severity: before_production. Repo: st. Depends on: Q01. Gates: none.

Files:

- `crates/st-indexerd-evm/src/foldv3/enrich.rs`
- `crates/st-indexerd-evm/src/http_rpc.rs`
- `crates/st-indexerd-evm/tests/fold_clickhouse.rs`
- `k8s/testing/evm/evm-lane.yaml`
- `docs/architecture/robinhood-v3/09-enrichment-worker.md`

What to do:

- Select keys first, then rows by key; drop NOT IN over token_meta; measure on the loaded table with Q01 figures (F11).
- Images: a transient failure never yields complete = 1 with an empty key.
- F30: require fee_known_trades = trades for launch reserves; a deferral limit for a Pons token with no state row; undecodable socials are not final; state one replica as an invariant.
- Pin the calls of one token to one block number at or past the launch block.
- Check the two suspected cases: reserve below the trade total from a state row ahead of the call block; out of gas from a node gas cap.
- A token in token_board with no tokens row yet must be revisited.
- An operator switch to try gave_up rows now.
- Harness tests: pending_images, curve_state, an empty answer with no code, a 5xx to gave_up, a restart with a parked curve. Replace the test that searches its own source.

Done means:

- Every ChStore statement runs in the harness.
- No pass reads all of token_meta (shown by the statement text and a Q01-style measurement).
- Task CI and hood-fold-clickhouse green.

### N-06: Read API, round 2

GOAL.md: on path (step 6, only the part the checklist needs: fix what Q01 finds (A3) and what rows E2 and E3 need to answer).
Severity: before_production. Repo: st. Depends on: Q01, T11a. Gates: none.

Files:

- `crates/st-indexerd-evm/src/read_v3.rs`
- `crates/st-indexerd-evm/src/http_server.rs`
- `crates/st-indexerd-evm/src/bin/evm_api.rs`
- `crates/st-indexerd-evm/tests/fold_clickhouse.rs`
- `docs/architecture/robinhood-v3/10-api-reader.md`

What to do:

- Fix every statement Q01 reports as failed or slow.
- Switches for /board and /tokens/{token}/trades.
- When every route has a switch and T11a publishes: remove the wanted-set publisher, the rate refresher and the view-marker read.
- Read F1 (fee percent). A 24-hour reference price for H2. Market cap before the first trade from token_meta reserves.
- QR1 and RATES_SQL: argMax over (minute, ver). S1: filter after taking the newest token_meta version.
- Status: check complete against ingest_log and the backfill lanes.
- Serve enrich_state so a page can tell not resolved yet from no decimals.
- Early buyers: cache the list long, read balances fresh. Marks: the insider kind, with the frontend contract.
- Harness tests for B1, B2, T1, T2, H2, QR1, HO1, HO2, TT1, CM1, D1, S1, S3, EB1, EB2 and a token traded in two quote assets.

Done means:

- Every route has a switch and a harness test on rows the fold wrote.
- Task CI and hood-fold-clickhouse green.

### N-07: Trading path, round 2

GOAL.md: parked (the trading switch is not on the path).
Severity: before_production. Repo: st. Depends on: Q01, N-01. Gates: DN-13, DN-14.

Files:

- `crates/st-api/src/hood/robinhood_directory.rs`
- `crates/st-api/src/hood/route.rs`
- `crates/st-api/src/hood/trade.rs`
- `crates/st-indexerd-evm/tests/fold_clickhouse.rs`
- `docs/architecture/st-api.md`

What to do:

- Run T1, P3, K1, P2 and P1 exactly as written in the harness, on rows the fold wrote; check column names and types.
- A mock-HTTP test of the four trait methods: joined reads, a missing state row, a failed head read, no checkpoint.
- Write the ordering rule: the state build is complete before the switch is on. An operator check that every tokens row has a state row and that graduated agrees with token_events on a sample (F13).
- A test across crates: every slug the fold can write is one the route table knows.
- A short cache of the head and the checkpoint. A typed refusal for stale state.
- The delist mechanism of DN-14.

Done means:

- The five statements pass in hood-fold-clickhouse.
- The directory object has tests that can fail.
- Task CI green.

### N-10: Harness tests the agents listed as missing

GOAL.md: parked (medium and low review findings).
Severity: before_production. Repo: st. Depends on: R03, FIX2. Gates: none.

Files:

- `crates/st-indexerd-evm/tests/fold_clickhouse.rs`
- `.github/workflows/hood-fold-clickhouse.yml`
- `.github/workflows/ci.yml`

What to do:

- A fold booted before a Flap graduation has no main market and a Sync leaves liquidity unknown (F17).
- load_boot restores pons_pool and the main market from token_board.
- 0005 applied twice gives 58 rows with the right enum values. The 0008 round trip through token_board_mv. launch_time read back from three tables. cohort_members through commit_window and CM1.
- A mismatch at finalized halts through run::run. An unfinished repair is finished at the next start. A lost lease stops the fold. dry-run output. --balances undo then redo.
- A stall: 10 failures, then /readyz 503. A window with receipts on. A failure inside the restart guard insert. Hand-over through load_archive_folder.sh.
- The reorganisation test compares peg rows exactly. Print the kill point counts in the log (--nocapture). Adjacent multi-block windows in the kill fixtures.
- Fix the --ignored header comment. Add scripts/ci/test_hood_fold_verdict.py to the python job of ci.yml.

Done means:

- Each listed case is a test that can fail and runs in hood-fold-clickhouse.
- The floors in the workflow are raised to the new counts.

### N-14: Metrics and alert rules for the lane

GOAL.md: parked (production).
Severity: before_production. Repo: st. Depends on: T11a. Gates: none.

Files:

- `crates/st-indexerd-evm/src/foldv3/metrics.rs`
- `crates/st-indexerd-evm/src/foldv3/replay.rs`
- `crates/st-indexerd-evm/src/foldv3/backfill.rs`
- `k8s/testing/evm/evm-lane.yaml`
- `the alert rule files checked by .github/workflows/alert-rules.yml`

What to do:

- Alert rules from the T02 list; thresholds are estimates until measured. The stall and halt alerts first (F22).
- Check that the test cluster Prometheus discovers pods by annotation. Add the annotations to evm-enrich (F28).
- Metrics for replay and the backfill modes. Count rows stored, not rows sent, or document it (F27).
- A metric and an alert for a repair and for a lost lease. A metric for rates dropped as older than 15 minutes.
- Count head replacements from the T11a head ring and from reorg_log, so the real depth and rate are known.

Done means:

- Every rule names a metric that exists (scripts/ci/alert-metrics-exist.py passes).
- Task CI green.

### N-08: Old against new data comparison on the test ClickHouse (checklist E4)

GOAL.md: on path (step 6: FINAL-CHECKLIST row E4).
Severity: before_production. Repo: none (needs the test cluster). Depends on: N-17, Q01. Gates: FLAG_test_clickhouse_available.

Files:

- `review/N08-old-against-new.md (new)`
- `evidence/phase6/n08/ (new)`

What to do:

- Read only, the same narrow kubectl exception as Q01.
- pools.venue and tokens.launchpad, old against new, for every pool and token in both databases.
- Per-contract log counts of the eight evidence contracts in ClickHouse against the chain; a few thousand creating transactions by RPC receipt with review/F03-evidence/sample.py.
- Cohort member sets, old against new, per Pons token (M37).
- Trade key parity on the overlap, with the intended differences of matrix section 7 excluded.
- One real token per differing route row, as a dry-run quote only.

Done means:

- Every difference is counted and either listed as intended or reported as a defect with a query that shows it.

### N-16: Full-size checks on the test cluster

GOAL.md: parked (production).
Severity: before_production. Repo: none (needs the test cluster). Depends on: N-17, T12a. Gates: FLAG_test_clickhouse_available, APPROVE_load_test.

Files:

- `review/N16-full-size-checks.md (new)`

What to do:

- Operator task; stop as blocked without the approval.
- Boot the live pod on the full registry inside its 3 GiB limit; record peak memory.
- Reorganisation repair at depth 5,000 on the full database, compared with a clean load (design test 8).
- A correction of one venue over 1,000,000 blocks (design test 7). Time and memory of the lightweight deletes.
- Disk needed for the hot tail at the September peak, from the measured all-logs ratio of N-15.

Done means:

- Each check has a measured result and a pass or fail.

### N-12: Frontend, round 2

GOAL.md: on path (step 6, only the part row E3 needs: unknown shown where data is missing).
Severity: before_production. Repo: fe. Depends on: T11b, T11c, N-06. Gates: none.

Files:

- `src/lib/hood-api.ts`
- `src/lib/hood-row-adapter.ts`
- `src/lib/terminal-source.tsx`
- `src/lib/terminal-source.test.tsx`
- `src/components/terminal/*`
- `src/lib/tradingview/*`

What to do:

- A third state for is_dev, is_sniper, is_bundler and is_insider on holder, trader and tape rows. An unknown age on the trenches row.
- Check traders null, null trader amounts, null ts_ms, launch_time_ms and graduated, and a 503 on the chart, against an API with the switches on.
- The dollar view: gap where a bucket has no dollar leg (04k decision 7); the live fold must not change the meaning of volume_usd.
- A per-token trades_retracted frame for the Hood terminal, like Solana. Check how a chain-wide resync looks on an open page.
- Fix or explain the 2 failing tests in terminal-source.test.tsx. Run the full build in CI.
- Label lifetime counters. Explorer link on Early Buyers wallets. A native check of the nine translated strings. strictNullChecks as a later item.

Done means:

- No null from the API is shown as 0, false or 1970.
- The frontend CI is green on hood-v3-fe.

### N-18: Independent review 3: code no review has read

GOAL.md: parked (production gate).
Severity: before_production. Repo: none. Depends on: T11a. Gates: none.

Files:

- `review/REVIEW-3.md (new)`

What to do:

- Read only. read_v3.rs bodies and the switched handlers of http_server.rs; st-api hood trade.rs, store.rs and tests.rs; backfill.rs, buildstate.rs, correct.rs, lease.rs, select.rs in full; the image path of the worker; T03, R03, T11a and T11b.
- Re-check every open medium finding of review 1 and RV2.

Done means:

- A findings table with file and line, and a verdict for the production gate.

### N-19: Rollout runbook: switch the test tenant, then promote the branches

GOAL.md: parked (production).
Severity: before_production. Repo: none (needs the test cluster). Depends on: N-17, N-06, N-07, N-08, N-12, T11a, T12a. Gates: DN-23.

Files:

- `review/N19-rollout-runbook.md (new)`

What to do:

- Operator runbook, written first, run only with the owner go-ahead.
- Switch the read API route by route (ST_EVM_API_V3_ROUTES), then the trading path, then live frames with the old publisher off in the same change. A rollback line for each step.
- Add main to the workflow branch list with a scope job when the line is promoted.
- Log the fixes that are then on a real tenant in the Fixes tracker (DN-19).

Done means:

- Each step has a check, a result and a rollback that was tried once.

### N-11: Bring documents, the schema generator and the statement file in line with the code

GOAL.md: parked (documents).
Severity: later. Repo: st. Depends on: N-04, N-06, N-07. Gates: none.

Files:

- `docs/architecture/robinhood-v3/*`
- `evidence/phase4/schema/build_schema.py`
- `evidence/phase4/queries/queries.py`
- `evidence/phase4/validation/*`
- `crates/st-indexerd-evm/src/verified_quotes.rs`
- `ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md`
- `ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md`

What to do:

- Regenerate the repo copies of 04f and robinhood_v1.sql in one commit. Put the generator in git, or check in CI that it equals the migrations.
- Run check_queries_offline.py --migrations and fix what it reports.
- queries.py and 04g: the served statements of T09a to T09c and T10, K1 with written_at, an id for the quote_assets read, the head sentence of 04g.
- A test that compares K6 to K10 with the fold own text. The benchmark harness for the new statements.
- The check scripts take the kubectl context from an environment variable, never the production default.
- Dated notes in the audit and the matrix where they are now wrong: the late-balances check, finding N2, the First Candle line M16, the 150 ms settle claim, the checkpoints TTL in the T10 doc.
- Small text: 57 against 58 addresses, the decimals line of robinhood-chain-facts.md, receipts in step 1 of the fold document, the ver formula of cohort_members in the design 04f.

Done means:

- The generator output equals the migrations and the repo copies (diff shown).
- Every statement in queries.py is the one the code runs.

## 8. Reconciliation of totals

| | Entries | Items |
|---|---:|---:|
| Category 1: already fixed | 32 | 187 |
| Category 2: requires a task | 30 | 462 |
| Category 3: requires the owner's decision | 17 | 67 |
| Category 4: accepted as is | 24 | 93 |
| **Total** | **103** | **809** |

- Items in: **809** (section 2).
- Merged entries: **103** = 32 + 30 + 17 + 24.
- Duplicates merged into another item of the same entry: **706** = 809 - 103.
- So: 809 items in = 103 entries + 706 duplicates merged. Every item is in exactly one entry; the script that wrote these files stops if an item has no entry or two.

## 9. What could not be verified

- Nothing was compiled or run by this triage. Every already fixed entry cites lines read at the checked commit and a CI run reported by an agent or the master log; the run logs themselves were not re-read.
- No commit after 03a2bf5cef has both workflows green yet. On 6992036169 the ClickHouse workflow is green (run 45470959323, read by review 2) and Task CI never ran. FIX2 merged at 01:31 as 31356c8478; the result of its integration build was not known when this was written.
- The reports of Q01 and T06e and the result of T11a did not exist when the items were collected (all three were running; T06e and T11a were being retried). Their findings are not in this triage.
- Frontend items were not checked in the frontend code, except that the Early Buyers files and the unit=usd request exist.
- Items mapped to N-03, N-05 and N-12 are stated by the agents; only the lines cited in each entry were re-read.
- The statements in evidence/phase4/queries/queries.py were not compared with the code line by line.
- Whether the stale test databases still hold the rows described (Flap tokens as uniswap-v2, doubled view-target rows) was not queried; no cluster was touched.
- The share figures used in DN-05 are estimates taken from report F03, not measured here.
- GOAL.md and FINAL-CHECKLIST.md were written at 01:29 and 01:32, after most of this triage. They were read and the on-path and parked marks follow them, but their rows were not collected as items.

