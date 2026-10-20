# Phase 5: tail latency and wasted work

**2026-10-20 update:** rebased on current dev and opened as PR st#3707 (TRE-7444). Not merged or deployed.

Status 2026-10-20:

- Two changes are committed on a local branch, and task CI is running (result below).
- Nothing is pushed for PR, deployed or changed in production.
- Seed coalescing is a design only.

Branch and commits:

- Branch: `perf/tails-instrument-ws-skip` in `/home/anand/TrenchersAI/st-wt-tails`, from dev `037514c00`.
- Commits:
  - `e2a72c08c`: stall attribution.
  - `50c3a19af`: ws no-subscriber skip.
- Task CI branch: `ci/tails`.

## 1. Periodic ~100 ms ingest stalls

What is known (MEASURED, L1):

- Handler calls of 50 ms or more fall on every lane at :10.4 of each minute and at :15.4 and :45.4. Their p50 is 96 ms, their max 189 ms.
- The handler is synchronous (`laser.rs`, `note_handler_call`). So every lane at once means something every lane waits on: a lock or a map shard, or the lane thread losing the CPU.

Candidates found in code (CODE; none proven to be the cause):

| Phase | Job | Where | Why it can stall lanes |
|---|---|---|---|
| 60 s (the :10.4 one fits a 60 s `interval` started at boot) | holder-book LRU sweep | `bin/st-indexerd.rs` ~26274 | Runs on a tokio worker, not `spawn_blocking`. Each minute it does four full-registry passes: `evict_holder_books` (the visible-set build from every board, a scan and sort of about 150k books, then `remove_if` per evicted book under its shard lock), `publish_board_coverage`, `evict_signal_trackers` (scan, sort, remove) and `evict_window_trackers` (a `windows` scan with a `by_mint` lookup per entry). |
| 30 s (:15.4 / :45.4) | holder reconciler sweep | `holder_reconciler.rs` ~563 | `evict_stale_from_pages`, `evict_dead_and_weird` (flag-gated), `prune_cold_cards_bounded`, `evict_over_budget`, then `board_pages` and six column pages. These are whole-registry passes that take card and page locks the ingest path also takes. |
| 30 s | other sweeps (`insider_reconciler`, `cohort_backfill`, `holder_stream` re-bootstrap, `hot_transfers`) | various | Mostly read pages and await I/O; not probed in this pass. |

Instrumentation added (`crates/st-indexer/src/stall_probe.rs`):

- `stall_probe::span(job)` wraps the synchronous section of each of the nine jobs above. It records running state and last end time in atomics, and adds runs, total and max time.
- Every slow handler call (`note_handler_call`) counts the jobs that overlapped it and names them on its WARN (`overlapping_jobs=...`).

| Metric | Meaning |
|---|---|
| `st_indexer_ingest_slow_handler_overlap_total{job}` | Slow calls per overlapping job; `job="none"` when none of the nine ran |
| `st_indexer_periodic_job_runs_total{job}` | Runs per job |
| `st_indexer_periodic_job_seconds_total{job}` | Time per job |
| `st_indexer_periodic_job_seconds_max{job}` | Longest run since boot |

Tests: 4 unit tests cover overlap during the call, a job that ended before the call, a job still running, and the counters.

How to settle the cause (proposed experiment, needs your go):

1. Deploy the probe and read it for 2 h on prod. It is read-only measurement.
2. Compare `rate(st_indexer_ingest_slow_handler_overlap_total[1h])` per job with `rate(st_indexer_ingest_slow_handler_total[1h])`, and each job's `_seconds_max` with the stall length.
3. Then confirm with one toggle at a time:
   - Set `HOLDER_LEDGER_MAX_MINTS` far above the book count, so `evict_holder_books` returns before sorting. If the :10.4 stalls stop, that confirms the eviction.
   - `HOLDER_SWEEP_SECS` moves the 30 s sweep's phase. If :15.4/:45.4 moves with it, that confirms the reconciler.
   - If `none` dominates, the stall is not one of these jobs. The next step would be a runtime-level probe (tokio `on_thread_park` / task poll-time histogram).
4. Likely fix, once proven: chunk the sweep (bounded work per tick, yielding between shards), or move the sort to `spawn_blocking`. Hold no shard guard while sorting.

ft-1 cannot reproduce this: it has no live stream (powered down), and the stalls scale with prod's about 150k-mint registry. So prod with the flags above is the experiment.

## 2. st-ws-server: work for frames nobody on the pod watches

| Fact | Source | Label |
|---|---|---|
| 96 % of room frames reach no session of the pod (24 h: 234.9 M `no_subscriber` of 245.2 M) | L1 | MEASURED |
| Each frame was copied, deflated and cap-split before the session scan (`broadcast_room_frame_for_pool_as`) | `manager.rs` | CODE |
| A non-subscribed session was skipped (`continue`) before anything was built for it | `manager.rs` loop | CODE |

Change:

- One scan of the sessions for any subscriber of the mint before any of that work.
- With none, it records `no_subscriber` and returns 0.
- Delivery is unchanged by construction.

Test: `should_not_compress_a_room_frame_no_session_subscribes_to`. A frame for an unwatched mint causes zero deflate calls, still counts `no_subscriber`, and delivers nothing. A frame for the watched mint deflates once and inflates to the same bytes.

Kept on purpose:

- The bridge's `probe_room_body` still decodes every frame. It feeds the per-room `seq` gap tracker and the `ws_received` latency, which cover every room the pod hears.
- Skipping it would blind the continuity monitor. If it shows up in a CPU profile after this change, it can get a cheaper header-only probe.

Expected effect (ESTIMATE): the deflate and copy cost drops for about 96 % of frames on the single-worker pods. Measure with pod CPU and the canary's ws-minus-redis p99 (about 11 ms before).

## 3. Room seed re-reads and chart-burst queueing

| Fact | Label |
|---|---|
| HTTP candle reads already go through a singleflight (`terminal/candle_coalesce.rs`) | CODE |
| One seed loop per room per process, so identical concurrent seeds are not the waste | CODE |
| The waste is each seed re-reading the room's whole 1 s part every 1 to 10 s until `complete_to >= hi`. With `complete_to` about 40 s behind, that is about 40 reads per room (issue 8, H5). | MEASURED (issue 8 section 13.2) |

So a singleflight would save little. Two changes would save a lot:

1. **Root cause: candle finality** (Phase 3, candle-scoped `complete_to`). Lag goes from about 40 s to about 3.5-5.5 s, so about 40 reads become about 4.
2. **Incremental seed (design, not built).**
   - Each seed read remembers the `complete_to` it saw (`c`).
   - Rows with `ts < c` are final; the next read asks only for `[c, hi]`.
   - The stored rows below `c` are kept.
   - Today they are replaced (`room_bars.rs:1516`).

   Correctness conditions:
   - A late fill or a repair below `c` must still reach the room. That holds today: `candle_revision` sends `bar_reset` after a repair and rebuilds from the day start. A late fill behind `complete_to` would be a `complete_to` bug, which a seed should not hide.
   - A fresh seed after `bar_reset` stays a full read.

   Tests needed: incremental read equals full read across late fill, revision and restart.

   It touches the room bar store's replace semantics, so it is its own PR after Phase 3.

Not done (out of this pass): the chart-burst ClickHouse queueing after restarts (stagger re-seeds after boot), and the `st_interactive` / `st_background` profiles being unused (L6). Both are configuration and design work for a later unit.

## Checks run

| Check | Result |
|---|---|
| `rustfmt` on changed files | clean |
| task CI `ci/tails` (fmt, clippy, workspace tests) | see the final report |
| prod experiment | not run (needs your go and a deploy) |
