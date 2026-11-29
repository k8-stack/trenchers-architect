# Review 2: `feat/hood-v3` after the fixes

Date: 2026-11-25 (01:00 to 01:20 IST; 2026-11-24 19:30 to 19:50 UTC). Task RV2.
Reviewed commit: `69920361691d23c09d0b4b1e757012b3d6d82a70` (merge of pull request #4950, R03). Detached checkout at `/home/anand/TrenchersAI/st-wt-hood-review2`, read only.
Review 1 commit: `ba3a4ce14d`. Merged since then, in order: T09c #4943, T09b #4944, T07a #4945, R01 #4946, R04 #4947, R02 #4948, T03 #4951, R03 #4950.
Nothing was compiled, run, edited, committed or pushed by this review. I wrote none of the code.
"VERIFIED" means I read the lines or the log myself. "CLAIMED" means it comes from an agent's status file and I did not check it.

## 1. Verdict

**The real-ClickHouse checks pass on this exact commit. The branch is NOT yet ready for full integration testing, because of one blocker: Task CI is red.**

| Question | Answer |
|---|---|
| Does `hood-fold-clickhouse` pass on `6992036169`? | Yes. 21 tests ran, 21 passed, 0 failed, 0 skipped. Run 45470959323 |
| Are the four blockers of review 1 fixed? | F01 fixed. F02 fixed in the workflow and the master script, not enforced by GitHub. F04 and F05 fixed. F03 still open (it blocks a kept history load only) |
| Was any test weakened, skipped or deleted? | No. One unit test that asserted the defect was replaced (section 4) |
| Is the branch green? | No. The last Task CI is red on one unit test, and no Task CI has run on this commit |

Exact remaining blockers:

| # | Blocker | Blocks what | Size of the fix |
|---|---|---|---|
| B1 | Task CI fails: unit test `st-evm-core launchpads::tests::the_archive_selection_holds_every_identifier_of_the_name_table` (added by T03). Run 45469526313 on the parent commit `1e91402fa6`. The test is unchanged in the reviewed commit, so it will fail there too | Calling the branch green. Any integration run that needs "Task CI and ClickHouse green on the same commit" | One test. See section 3 |
| B2 | No Task CI run exists for `6992036169`. Clippy and two new unit tests of R03 have run nowhere | Same | Runs by itself after B1 |
| B3 | F03: history folded from the archive is still named by the hook only | A history load that is kept. Not a throwaway run | A fix task (R05 wrote the plan) |

Once B1 is fixed and Task CI and the ClickHouse workflow are both green on one commit, the branch is ready for full integration testing on a throwaway database. B3 must be closed before any load whose rows are kept.

Conditions for that run, not blockers: keep the enrichment worker at 0 replicas until migration 0009 is applied; apply migrations 0004, 0006, 0009 and 0010 before a new binary starts (the fold and the worker refuse to start without their columns); raise `DECODER_VERSION` before the first kept write (F18).

## 2. The ClickHouse workflow on the reviewed commit

| Fact | Value | How checked |
|---|---|---|
| Run | https://github.com/TrenchersAI/solana-terminal/actions/runs/45470959323 | `gh run list --workflow hood-fold-clickhouse.yml --commit 6992036169...` |
| Event, branch, commit | push, `feat/hood-v3`, `69920361691d23c09d0b4b1e757012b3d6d82a70` | `gh run view --json` |
| Conclusion | success | same |
| Timing | created 19:30:38Z, queued 7 minutes, job 19:37:51Z to 19:46:17Z | same |
| Server | `clickhouse/clickhouse-server:25.3`, answered version `25.3.14.14` | log line 693 |
| Empty-run proof | A real run with a filter that matches nothing printed `0 passed; 21 filtered out`, and the verdict answered FAILED | log, step "Build the tests and prove that a run of zero tests is refused" |
| Tests | `running 21 tests`, `test result: ok. 21 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 435.79s` | log |
| Verdict script | `tests in the source file: 21 (16 need ClickHouse)`, `tests that ran and passed: 21 (16 against ClickHouse)`, `VERDICT: ok` | log |
| Server counters | 53,335 INSERT statements and 9,577,732 inserted rows in the job | log, step "ClickHouse counted the inserts of the tests" |

Tests run: 21. Passed: 21. Failed: 0. Skipped or ignored: 0. Filtered out: 0.

Passed, against ClickHouse (16):

1. `the_migrations_apply_twice_and_the_fold_accepts_the_schema`
2. `the_recorded_windows_fold_into_every_kind_of_row`
3. `a_commit_killed_after_any_insert_ends_equal_to_a_clean_single_write`
4. `a_commit_whose_stored_insert_was_reported_failed_ends_equal_to_a_clean_single_write`
5. `a_commit_killed_twice_ends_equal_to_a_clean_single_write`
6. `the_same_insert_token_stores_nothing_twice_and_another_token_stores_again`
7. `before_migration_0010_a_retried_insert_was_stored_twice_in_four_tables`
8. `a_physically_duplicated_row_in_any_written_table_is_seen`
9. `live_takes_over_from_a_checkpoint_written_by_replay`
10. `a_parent_hash_mismatch_writes_one_reorg_row_across_a_restart`
11. `a_second_writer_on_the_same_database_refuses`
12. `a_fork_at_depth_1_and_20_is_repaired_to_equal_a_clean_load_of_the_new_chain`
13. `one_venue_corrected_over_a_range_equals_a_clean_load`
14. `with_every_log_kept_the_raw_tables_hold_the_node_and_a_replay_reproduces_the_rows`
15. `the_read_api_serves_the_tape_the_chart_the_marks_and_the_status`
16. `the_enrichment_store_keeps_a_gave_up_row_apart_from_an_answer`

Passed, no ClickHouse needed (5): `logs_served_from_another_fork_fail_the_window`, `a_reorganised_chain_keeps_everything_below_the_fork_and_chains_above_it`, `a_migration_file_is_cut_into_its_statements`, `every_migration_is_renamed_to_the_test_database`, `the_fixtures_hold_every_event_the_brief_lists`.

Other runs of the same workflow, for context (VERIFIED with `gh run list`): every run since R01 merged is green: push runs on `6461f8d4d1`, `107458aa64`, `03a2bf5cef`, `1e91402fa6`, and the pull request runs of R02, T03 and R03. The R03 pull request head `7b221a2bb5` has the same tree as the reviewed commit (`git diff 7b221a2bb5 HEAD` is empty) and its run 45468578591 was also green with 21 tests. So the result was seen twice on the same code.

Limits of what this run proves: the mock node still makes every `eth_call` revert, so the on-chain rate path never runs against ClickHouse (F06). The kill fixtures name no cohort member, so the kill tests compare `cohort_members` as 0 rows against 0 rows; the token test and the duplicate test cover that table with one built row. The double kill tries every third insert boundary, not every one (stated by R03, VERIFIED at `tests/fold_clickhouse.rs:1479`).

## 3. Task CI on `ci/hood-integ`

| Run | `ci/hood-integ` commit | Parent on `feat/hood-v3` | Result |
|---|---|---|---|
| none | none | `6992036169` (the reviewed commit) | NOT RUN. At 19:47Z no run existed for this commit |
| 45469526313 | `16e3ca7c8e` | `1e91402fa6` (T03 merged, R03 not yet) | FAILED. `fmt + clippy` green. `tests`: 26,641 run, 26,640 passed, 1 failed |
| 45465512153 | `3a54052d26` | `03a2bf5cef` (R01, R04, R02 merged) | green. 26,626 run, 26,626 passed. Ignored-test step: 1,626 passed |

The failure (VERIFIED in the log of 45469526313, lines 8223 to 8238):

- Test: `st-evm-core launchpads::tests::the_archive_selection_holds_every_identifier_of_the_name_table`, panicked at `crates/st-evm-core/src/launchpads.rs:1001`: `0x8366a39CC670B4001A1121B8F6A443A643e40951 (uniswap) is not in the archive's selection`.
- Cause: the test contradicts itself. Lines 1000 to 1007 require every address of `IDENTIFIERS` to be in `ARCHIVE_V1_EMITTERS`. The v4 PoolManager is in `IDENTIFIERS` (line 681). Line 1021 of the same test requires the PoolManager NOT to be in `ARCHIVE_V1_EMITTERS`. Both cannot hold.
- It is a defect of the test T03 added, not of the selection: the archive keeps the PoolManager as its own field, as the test's last comment says. T03's status file claims "all 39 IDENTIFIERS addresses are in the archive's 49". That claim is wrong for the PoolManager entry.
- The file is unchanged between `1e91402fa6` and the reviewed commit, so the reviewed commit fails the same way.
- It does not touch the ClickHouse checks. `orchestration/integ.json` shows the master script counted it (`fixes: 1`, `green_sha` still `03a2bf5cef`).

What Task CI has proven so far: the unit tests of R01 and R02 ran and passed in run 45465512153. I found these by name in its log: `a_flap_launch_that_follows_its_pair_creation_in_one_transaction_wins`, `a_flap_creation_folded_again_gives_the_same_token_row_and_one_launch`, `a_stored_first_pool_row_of_a_flap_token_is_replaced_when_the_window_is_folded_again`, `a_launch_for_a_first_pool_token_of_another_transaction_is_still_refused`, `a_restart_before_graduation_gives_a_flap_token_the_same_main_market_as_no_restart`, `should_end_answered_after_the_node_returned_5xx_and_never_unknown`, `should_defer_an_empty_answer_from_a_node_below_the_launch_block`, `should_mark_a_failing_token_gave_up_and_select_it_again`, `should_never_complete_a_row_after_a_node_state_error_on_the_curve`, `a_decimals_word_is_a_value_only_when_it_fits_a_byte`.

Not proven by any run: clippy on R03's code, and R03's two unit tests (`foldv3::ch::tests::the_after_send_failure_sends_one_insert_more_and_then_refuses`, `foldv3::quotes::tests::a_rebooted_fold_writes_the_peg_minutes_an_uninterrupted_one_writes`).

## 4. The six fixes, read by me

| Id | Verdict | Where | What I checked |
|---|---|---|---|
| F01 | FIXED | `crates/st-indexerd-evm/src/foldv3/fold.rs:1753-1757` (`first_pool_in_tx`), `:1776-1816` (`replace_first_pool`), `:2042-2072` (Flap launch), `:1837-1865` (Pons launch), `:2379-2390` and `:2424-2434` (`add_pool` notes the first-pool registration), `:1384` (the note is cleared per window) | A launch event that meets a token registered by a pool creation earlier in the same transaction (same block and transaction index, lower log index) replaces the registry entry, the window's first-pool `tokens` row, the state and the main market. The `pools` row and the `pool_created` event stay. A launch for a first-pool token of another transaction is still refused. A window folded again takes the "this very launch" path and writes the same rows. Evidence it works: the harness assertion `launchpad = 'flap' >= 2` now passes (test 2 above), the kill tests pass with these fixtures, and the five unit tests passed in Task CI 45465512153 |
| F02 | FIXED in the workflow and in the master script. NOT enforced by GitHub | `.github/workflows/hood-fold-clickhouse.yml:47-51` (every push and every pull request, no paths filter), `:65-67` (a push run is never cancelled), `:111-112` (floors 21 and 16), `:165-192` (empty-run proof), `:201-215` (verdict), `:220-234` (server insert counters); `scripts/ci/hood-fold-verdict.py:85-138`; `orchestration/run.py:347-365` | The verdict fails on a failed, ignored, filtered-out or missing test and on fewer tests than the floors. `run.py` sets `green_sha` only when Task CI and this workflow both succeeded for the commit. `integ.json` agrees: `green_sha` is `03a2bf5cef`, where both were green. Still open: `gh api repos/.../branches/feat%2Fhood-v3` answers `protected: false`, so a pull request can still be merged with this check red. The command for the owner is in `docs/architecture/robinhood-v3/12-clickhouse-ci-gate.md:84`. R04 lists six holes in `integ_build` (CLAIMED, not checked by me) |
| F04 | FIXED | `crates/st-indexerd-evm/src/foldv3/enrich.rs:422-437` (`classify`), `:447-461` (`settle`), `:478-500` (`note_retryable`), `:1850-1856` (`seal`), `:1913-2021` (`resolve_stage`); `migrations/clickhouse-robinhood/0009_token_meta_enrich_state.sql` | Every call ends ANSWERED, ABSENT or RETRYABLE. A RETRYABLE try writes the row as `retry` or, at the bound, `gave_up`, always `complete = 0`. `seal` cannot set `complete = 1` unless the state is `settled`. A 429, a node that is down and a node behind write nothing. `gave_up` rows are selected again (`retries_due`, `:1157-1164`). Unit tests passed in Task CI 45465512153; test 16 above passed on a server |
| F05 | FIXED for one node. One gap left | `enrich.rs:1485-1515` (`vouch`), `:1522-1552` (`ask`); `crates/st-indexerd-evm/src/http_rpc.rs:1046-1073` | An empty answer is ABSENT only when the node head is at or past the launch block and `eth_getCode` is not empty. Otherwise it is RETRYABLE. Gap: behind a load balancer the head and the code can come from another node than the empty answer. Calls still go to `latest`. R02 says so itself |
| F07 | FIXED | `crates/st-indexerd-evm/tests/fold_clickhouse.rs:626-628` (`exact_fingerprints`), `:742-786` (`physical_counts`, `physical_differences`), `:1349-1366` (`assert_equal_to_clean`), `:1639-1693`, `:1740-1770`, `:1784-1860`; `migrations/clickhouse-robinhood/0010_dedup_view_targets_and_cohorts.sql` | Every kill test now also compares `count()` without `FINAL` for every table, and the peg rows exactly. The token test proves the mechanism per table with a control (another token stores again). The negative test proves one extra physical row in any of the 20 written tables is seen. The control test proves that without migration 0010 four tables did store a retried insert twice. All passed on the reviewed commit |
| F08 | FIXED | `tests/fold_clickhouse.rs:1155-1272` | The rows test body is line for line the body of review 1 (`diff` of the two function bodies shows no change in it). It now returns ok, so every assertion after the old line 758 ran and passed |

Were tests weakened, skipped or deleted? Checked by `git diff ba3a4ce14d HEAD` on the test file and on the changed source files.

- `tests/fold_clickhouse.rs`: 8 tests at review 1, 21 now. All 8 old names are still there, all 5 old ClickHouse tests still carry the same `#[ignore]` reason and no new attribute. The kill test body moved into `KillBed` and `kill_at_every_insert` and gained checks (physical counts, exact peg rows, 20 tables that must hold rows). `fingerprints` still has the peg exception, but only the reorganisation test uses it now. No assertion of the rows test changed.
- `foldv3/fold.rs` tests: lines were only added, plus one test comment reworded by T03.
- `foldv3/enrich.rs`: `should_give_up_on_a_token_whose_calls_keep_failing_but_never_at_once` was replaced by `should_mark_a_failing_token_gave_up_and_select_it_again`. The old test asserted the defect itself (`complete = 1` after failures). This is a correct replacement, not a weakening.
- `foldv3/rows.rs`: `a_transaction_row_ends_with_the_receipt_flag` became `a_transaction_row_ends_with_the_calldata_and_its_flag` because the row has two more columns (T03).
- The workflow floors went up (8, then 13 and 9, now 21 and 16). Nothing was lowered.
- No applied migration was edited: 0001, 0002, 0003, 0005, 0007 and 0008 are byte for byte unchanged.

## 5. Every other critical, high and medium finding of review 1

| Id | Sev | Status now | Evidence |
|---|---|---|---|
| F03 | high | STILL OPEN, changed | Both history readers still build windows with no transaction rows: `foldv3/replay.rs:281` and `foldv3/backfill.rs:226` (`txs: Vec::new()`), so `tx_to` is never passed. The backfill registry pass still filters by topic (`backfill.rs:80-111`). Changed by T03: selection version 2 holds the archive's 49 contracts, and a replay now applies the selection, so a replay of raw rows that hold the launcher logs keeps most names. R05 (report only, `review/F03-historic-pool-naming.md`) found the archive holds every input, the readers drop it, and about 10.5 percent of v4 pools are misnamed (its estimate). No fix is merged |
| F06 | medium | STILL OPEN | The boot read of the newest rate is unchanged and unbounded (`fold.rs:984-989`). No kill fixture has a real WETH/USDG pool |
| F09 | medium | STILL OPEN | `0001_init.sql:511` still gives `ingest_log` a 14-day TTL. No migration changes it. More important now: the correction run of T07a reads the version columns |
| F10 | medium | STILL OPEN | `crates/st-api` is unchanged since review 1 (`git diff --name-only` is empty). No trading-path statement has run on a server |
| F11 | medium | PARTLY FIXED | Test 16 runs `ChStore::write`, `retries_due`, `unresolved` and `backlog` on a server. I did not see `pending_curves`, `pending_images` or `curve_state` called in it. Scan cost is not measured |
| F12 | medium | FIXED | `enrich.rs:1697-1723`: the curve step waits unless the checkpoint is fresh AND within `fold_max_lag_blocks` of the node head. `:1821-1843`: a node error gives `curve_retry` or `curve_gave_up`, never a complete row. The default of 1,000 blocks is a chosen value, not measured |
| F13 | medium | STILL OPEN | `st-api` unchanged |
| F14 | medium | STILL OPEN | `fold.rs:808-821` (`excluded_addrs`) still lists only zero, curve, Flap Portal, PoolManager and hooks |
| F15 | medium | STILL OPEN | `foldv3/window.rs:27-29`: the insert token still names the window start only |
| F16 | medium | STILL OPEN | `KNOWN_ROUTERS` still has 3 entries and `ROUTER_LIST_VERSION` is 1 (`fold.rs:84`, `:104`) |
| F17 | medium | FIXED | `fold.rs:320-331` (a launchpad token gets no main market at boot), `:2867-2873` (`on_v2_sync` reads the state before the main market). Unit test passed in Task CI 45465512153. No harness assertion for it |

Low findings, re-checked where it was cheap:

| Id | Status | Evidence |
|---|---|---|
| F18 | OPEN, and it matters more | `DECODER_VERSION` is still 1 (`fold.rs:94`) although R01 changed what the decoder writes for Flap tokens. `SELECTION_VERSION` went to 2 (T03) |
| F19 | FIXED | Migration 0010; harness test 1 checks the window on all 20 written tables |
| F20 | OPEN | `rows.rs:986-998` still names the files by hand (0004 and 0009 were added to the list) |
| F21 | OPEN | 0007 unchanged |
| F22, F23, F25 | OPEN | `run.rs:596-601`, `fold.rs:984-989`, `quotes.rs:197-203` unchanged in substance |
| F24 | FIXED | `run.rs:565-576`, `fold.rs:871-873`; the kill tests now compare peg rows exactly and pass |
| F26 | PARTLY FIXED | After-send mode and double kill exist and pass. The fault hook is still in the production binary |
| F27, F28 | OPEN | `commit.rs:17-28` (no `cohort_members` in `TABLE_ORDER`), `metrics.rs` and `evm-lane.yaml` unchanged; the enrich pod has no scrape annotations |
| F29 | FIXED | `http_rpc.rs:1086-1120`: a word past its type is `Answer::Overflow`, refused |
| F30 | OPEN | `token_meta` still has no de-duplication window (not in 0010). Other points untouched (R02 says so) |
| F31 to F34 | OPEN | Files unchanged |
| F35, F36 | OPEN | R03 measured 125 differing lines between the repo copy of 04f and the generator output (CLAIMED). The generator is still outside git |
| F37 | OPEN | No large-insert test |

## 6. What merged after review 1

Level of this section: does it break the ClickHouse checks or contradict a fix. The code of these tasks was not reviewed line by line.

| Task | Breaks the ClickHouse checks? | Contradicts a fix? | Notes |
|---|---|---|---|
| T09a #4941 (in review 1 as a light read) | No. All 21 tests pass with it | No | Its statements for pulse, tokens and overview have still never run on a server |
| T09b #4944 | No. Its own harness test (15) passes | No | Tape, chart, marks and status statements now run on a server on rows the fold wrote |
| T09c #4943 | No | No | Holders, top traders, dev tokens, search, funding, balances and early buyers: no statement has run on a server. All are off unless `ST_EVM_API_DB_V3` and the route name are set; no manifest sets them (`evm-lane.yaml` unchanged) |
| T07a #4945 | No. Its three harness tests (11, 12, 13) pass | No | The lease lives in `checkpoints` as lane `writer_lease`. I checked every reader of `checkpoints`: all filter by lane (`run.rs:296-297`, `enrich.rs:1195-1197`, `read_v3.rs:3048-3049`, `robinhood_directory.rs:54`, backfill and buildstate by their own lane). So the lease rows cannot be read as a fold checkpoint. Its own open points (CLAIMED): a halt at finalized, an unfinished repair and a lost lease have no integration test; `balances.last_block` can name a replaced block after a repair |
| T03 #4951 | No. Its harness tests (14 and `logs_served_from_another_fork_fail_the_window`) pass | No. It helps F03 in part | It breaks Task CI: blocker B1. Receipts stay off by default (decision D3). `ST_EVM_FOLD_RAW_ALL_LOGS` defaults to off |

Cross checks between the fixes and the later tasks:

- R02 changed `read_v3.rs` and `rows.rs` for the three new `token_meta` columns. A `retry` or `gave_up` row has `decimals_known = 0`, which the read API shows as null, not zero (`read_v3.rs:1015`, `:1043`). It cannot tell "not resolved yet" from "the contract has none"; R02 lists this as a follow-up.
- R01's replacement uses the same `Fold` that a correction (T07a) and a replay use, so the rule applies there too. Its per-window note is cleared at each window (`fold.rs:1384`).
- Migrations 0004, 0006, 0009 and 0010 apply twice on ClickHouse 25.3 (test 1). No number is used twice. The sequence 0001 to 0010 is complete.

## 7. New findings of this review

| Id | Sev | Where | What | Status |
|---|---|---|---|---|
| N1 | high (blocks green) | `crates/st-evm-core/src/launchpads.rs:991-1022` | Blocker B1. The T03 unit test requires the PoolManager both in and not in the archive's 49 contracts. Task CI fails on it | VERIFIED in the log of run 45469526313 and in the code |
| N2 | medium | `foldv3/fold.rs:94` | Same as F18, now with a concrete case: rows written before and after R01 differ for Flap tokens under the same `DECODER_VERSION` 1, so a correction run cannot find the windows to rewrite by version | VERIFIED |
| N3 | low | `foldv3/fold.rs:1795-1798` | When a launch replaces a first-pool registration made in this window, the state is started fresh. Anything a log between the pool creation and the launch event wrote to the state is dropped. The two recorded Flap creations have no such log. Stated by R01 | VERIFIED (code). Occurrence not measured |
| N4 | low | `.github/workflows/hood-fold-clickhouse.yml` | The workflow runs only `--test fold_clickhouse`. A pull request into `feat/hood-v3` gets no unit test run before the merge. That is how N1 reached the branch | VERIFIED |
| N5 | low | `enrich.rs:390-398` | `is_execution_error` treats "out of gas" as the contract's answer, which is final. A node gas cap on `eth_call` could produce it for a contract that does answer. Raised by R02 | SUSPECTED. Would be confirmed by a node that caps gas |

## 8. What was not reviewed

| Not reviewed | Why |
|---|---|
| `read_v3.rs` (7,600 changed lines), `http_server.rs`, `correct.rs`, `lease.rs` beyond its header, `buildstate.rs`, `select.rs`, `fetch.rs` | The brief asks only whether they break the ClickHouse checks or contradict a fix. They are judged by the workflow result and by the cross checks of section 6 |
| The bodies of the new harness tests after line 1860, except the calls of the read API and enrichment tests | Time. Their pass or fail is read from the log |
| The six holes R04 lists in `integ_build` | Read only lines 347 to 365 of `run.py` |
| R05's numbers | Report only, outside this task. Quoted as its estimate |
| The generator against the migrations, the repo doc copies | Same reason as in review 1 (F35, F36) |
| The fixes tracker | This review changed no code and made no fix, so nothing was logged |
