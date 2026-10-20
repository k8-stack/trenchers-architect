# Phase 1: failure-safe candle repair (stage, check, then swap)

**2026-10-20 update:** rebased on current dev and opened as PR st#3704 (TRE-7406). Not merged or deployed.

Status 2026-10-20: **code written and committed on a local branch; the Rust tests have NOT been compiled or run.** The SQL behaviour is proven on a real ClickHouse 24.8.14.39. Nothing is pushed, deployed or changed in production.

- Branch: `fix/candle-repair-staged-swap` in `/home/anand/TrenchersAI/st-wt-candle-repair` (own clone), from dev `ba5226e9b`
- Commit: `d8e7957e4`, not pushed

## What was wrong (from the reports)

| ID | Problem | Label |
| --- | --- | --- |
| K1 | The repair DELETEd a batch, then ran the rebuild INSERT. On 10-10 the INSERT hit the memory limit 5 times; 1,429 mints lost the day. | MEASURED (REPORT.md) |
| N1 | Every successful repair left the batch's day empty for 40-95 s, the INSERT's duration. | MEASURED (latency/REPORT.md) |
| New | The repair's INSERT never set `deduplicate_blocks_in_dependent_materialized_views`. A retry the server had already applied was dropped in 1s but folded again into 1m (2x). The verification catches it and reruns, so it was never silent. | MEASURED on scratch for the new copy statement; INFERRED for the old INSERT (same mechanism, same settings) |

## Engine facts that decided the design (MEASURED, prod read-only)

- ClickHouse is 24.8.14.39.
- All six candle tables are `AggregatingMergeTree`, partitioned by day, `ORDER BY (mint, ts)` (`(mint, quote_mint, ts)` for quote). Each has `non_replicated_deduplication_window = 1000`.
- A 1s insert fires the 1m views (`candles_1m_mv`, `candles_q_1m_mv`, `candles_usd_1m_mv`).
- Prod default is `deduplicate_blocks_in_dependent_materialized_views = 0`.

Rejected options:

| Option | Why not |
| --- | --- |
| Insert the new rows, then delete the old ones | A background merge can fold an old and a new state of one bucket into one row, which nothing can separate again |
| `REPLACE PARTITION` per day | Copies the whole day (about 550 MiB for 1s) and drops live writes that land between the copy and the swap. Late heals land up to 20 h late (N5). |
| Versioned rows read with `argMax` | Removes the window entirely, but changes all six tables and every reader. That is redesign L-1, not the smallest safe change. |

## The change

1. **STAGE.** Clear the day in six new `pulse.<rung>_repair_stage` tables (plain `MergeTree`, no view reads them, migration 0179). Then run the three existing rebuild statements, with only the target table swapped.
2. **CHECK.** Staged counts must equal the deduplicated raw counts, SOL and USD, under the keyed insert fence. A disagreement or overlap re-checks, then re-stages. Nothing is deleted.
3. **RECORD.** Write `'publishing'` to `pulse.candle_repair_publish`, under the owner fence.
4. **SWAP.**
   - DELETE the live rows, same steps as before.
   - `INSERT INTO <live> SELECT ... FROM <stage>`: sorted, one thread, a per-run token per family, `deduplicate_blocks_in_dependent_materialized_views = 1`.
5. **RECORD.** Write `'published'`, clear the stage, then run the existing fenced verification.

Recovery:

- The worker reads the ledger first on every pass.
- An owed copy is finished before anything else: delete again, then copy again from the same stage.
- It is retried every 60 s once the failed batch's 40-minute day lease expires.
- It is never marked `failed`.
- Other batches of that day are refused (`publish_pending`), not counted as an attempt.

Ordering change: the trust withdrawal moved after the stage. A stage failure now leaves trust untouched. It still comes before any DELETE.

**Not solved (stated in the code and docs):**

- The swap is not atomic. The batch's day can read empty for the copy's duration. The copy reads only the staged batch rows instead of the day's trades; its prod duration is UNKNOWN until it is measured.
- A copy that fails keeps the day empty until the next pass finishes it, at least 40 minutes later (the abandoned-statement lease rule).

## Files

| File | Change |
| --- | --- |
| `migrations/clickhouse/0179_candle_repair_stage.sql` | 6 stage tables (prod's live columns, no TTL, no dedup window), publish ledger |
| `crates/st-indexer/src/persistence/clickhouse.rs` | registers 0179 in the 0104/0105 boot loop |
| `crates/st-indexer/src/candle_repair.rs` | builders (`stage_insert_sql`, `publish_sql`, `clear_stage_sql`, `staged_counts_sql`, `mark_publish_sql`, `pending_publishes_sql`, `failed_keys_sql`); store trait `stage` / `staged_counts` / `publish` / `pending_publish` / `mark_publish` / `clear_stage` replace `reinsert`; `check_stage`; `leased_run` rewritten; worker pass resumes owed copies first and sets two gauges; module header |
| `crates/st-indexer/src/candle_repair/tests.rs` | Sim moved to stage/publish with failure injection; the existing statement-sequence, lease-count and read-index assertions updated to the new order (intent kept; one mutation test that the new order made vacuous was fixed); 14 new tests |
| `crates/st-common/src/metrics.rs` | `st_indexer_candle_repair_publish_pending`, `_failed_keys`, `_stage_checks_total{outcome}` + materialization test |
| `k8s/frankfurt/monitoring/clickhouse-program-alerts.yaml` + `tests/candle_repair_alerts_test.yaml` | `CandleRepairPublishPending` (owed copy > 60 min), `CandleRepairKeysExhausted` (keys out of attempts in the last hour) |
| `docs/architecture/candle-data-model-and-repair.md`, `st-indexerd.md`, `st-common.md` | recipe, steps table, idempotence, metrics |

New Rust tests (the brief's list):

| Scenario | Test |
| --- | --- |
| OOM in the rebuild | `should_leave_every_live_candle_when_the_rebuild_hits_the_memory_limit` |
| partial insert / retry | `should_stage_again_from_a_clean_stage_after_a_failed_attempt` |
| copy fails after the delete | `should_finish_an_owed_copy_from_the_stage_after_the_copy_fails` |
| process crash between delete and copy; other batch of the day | `should_finish_an_owed_copy_after_a_crash_and_hold_other_batches_of_the_day` |
| copy landed, ledger write failed | `should_copy_again_without_doubling_when_the_landed_copy_was_not_recorded` |
| concurrent live write after the stage read | `should_stage_again_when_a_trade_lands_after_the_stage_read` |
| USD stage dropped | `should_not_delete_while_the_usd_stage_disagrees` |
| concurrent reads during the rebuild | `should_serve_the_old_candles_while_the_rebuild_runs` |
| SQL and migration pins | `should_stage_with_the_rebuild_statement_itself`, `should_copy_the_stage_column_for_column_under_the_fence`, `should_create_a_stage_for_every_family_with_its_columns`, `should_record_and_read_the_publish_ledger_under_the_fence`, `should_record_stage_checks_only_under_materialized_labels`, `should_deduplicate_the_cascade_of_a_retried_copy` |

## Tests actually run

| Check | Result | Label |
| --- | --- | --- |
| `cargo build` / `clippy` / `test` | **NOT RUN.** The no-local-cargo rule applies, and task CI needs a push to `ci/<topic>`, which needs approval. | UNKNOWN |
| `rustfmt --check` on the changed Rust files | pass | MEASURED |
| `promtool test rules tests/candle_repair_alerts_test.yaml` | SUCCESS | MEASURED |
| full `scripts/check-alert-rules.sh` | NOT FINISHED: stopped by Claude Code for low laptop memory; every file it reached said SUCCESS | UNKNOWN |
| scratch ClickHouse proof (`evidence/proof.py`): prod 24.8.14.39 image in ft-1, prod DDL, three prod rebuild statements verbatim from `system.query_log` 10-19 | **25/25** (`evidence/proof-run.txt`) | MEASURED |
| dependent-view dedup with and without the setting (`evidence/p1-dependent-mv-dedup*`) | without: retried copy left `candles_1m` at 600 for a true 300. With: 300; a new token after delete exact; the old token after delete drops everything (why each run takes a fresh token). | MEASURED |

What the 25 checks cover:

- the stage changes no live rung;
- clear-then-restage holds one copy;
- a memory-limit stage failure (Code 241) leaves live rows untouched;
- the owner fence blocks ledger and copy writes from another worker;
- the swap is exact in 1s, 1m (through the cascade), USD 1s/1m and quote 1m;
- a mint outside the batch is untouched;
- a retried copy is not doubled anywhere;
- a resume is exact;
- a copy that fails after the delete keeps the stage, and the resume is exact;
- the ledger owed/cleared states are correct;
- a trade after the stage read is detected.

## Remaining risks

1. **The Rust code is uncompiled.** I reviewed it by eye. Expect compile or clippy fixes in CI.
2. **The swap window is not measured.** It needs a staging or prod measurement after deploy: query_log time between the DELETE end and the copy end, per batch.
3. **The worker-pass resume is untested.** `worker_pass` runs only against `ChStore`; the resume logic inside `repair_batch` / `leased_run` is Sim-tested.
4. **Stage leftovers.** A stage that never reached `'publishing'` leaves at most one batch per day, cleared by the next stage of that day. There is no TTL, by design.
5. **Lease wait.** An owed copy waits for the 40-minute lease TTL after a failed batch, unchanged rule.
6. **Schema coupling.** A future migration that adds a column the repair writes must also add it to the stage tables. This is pinned by `should_create_a_stage_for_every_family_with_its_columns`.
7. **Existing failed keys stay failed.** Re-driving them is Phase 2 data work.

## Post-ship checks (to `solving/solved-todo-later.md` when this ships)

- After the 0179 boot apply: `SELECT name FROM system.tables WHERE database = 'pulse' AND name LIKE '%repair_stage%' OR name = 'candle_repair_publish'` returns 7.
- `st_indexer_candle_repair_stage_checks_total{outcome="agree"}` moves; `publish_pending` returns to 0 after every batch.
- `query_log`: per batch, time from DELETE end to copy end (the new empty window) vs the 40-95 s before.
- No `CandleRepairPublishPending` firing in 7 days.
