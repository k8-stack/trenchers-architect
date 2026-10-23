# A1 report — indexer: rooms and the viewer path (2026-10-02)

Branch `obs/ws-p1-rooms` off `origin/dev` @ `e5cce63dc`. Crates `st-common`, `st-indexer`.
Measurement only: every addition is a counter, a histogram observation or a `Copy` enum carried
into the room actor; no decision changed (`activate_for_viewer` is now `outcome != Refused`).

- **PR:** https://github.com/TrenchersAI/solana-terminal/pull/3020 (base `dev`, opened 2026-10-02 after task-CI run 2 went green; pushed with `GREPTILE_SKIP=1`)
- **task-CI runs:** run 1 https://github.com/TrenchersAI/solana-terminal/actions/runs/37025124187 — `cargo fmt --check` PASSED, `tests` job PASSED (st-common 506 passed; st-indexer lib 7235 passed / 0 failed; all six new test names `... ok`), `cargo clippy --all-targets -D warnings` FAILED on 7 `int_plus_one` lints in the new tests (`x >= before + 1`). Fixed to `x > before` in `107665d4b`; run 2 https://github.com/TrenchersAI/solana-terminal/actions/runs/37026904148 (**completed/success** 2026-10-02T15:25:44Z -> 15:38:17Z: fmt, clippy and both test jobs green).
- **Commits:** `8abc6f8d2` (instruments + tests), `62636b4cc` (docs), `107665d4b` (clippy int_plus_one fix in tests)
- **Docs:** `docs/architecture/st-indexerd.md` EOF section "The viewer path into a token room, measured";
  `docs/architecture/st-common.md` block at the end of "## `metrics_realtime.rs`" (before "## Quote-price lane telemetry").

All `file:line` below are on the branch unless marked `dev` (= `origin/dev` @ `e5cce63dc`).

## Metrics

### M1 `rt_viewer_open_total{outcome}`
- **Type:** IntCounterVec. **Labels:** `outcome` in `RT_VIEWER_OPEN_OUTCOME_LABELS` = `created | existing | no_room | unknown_mint` (`metrics_realtime.rs:795`).
- **Recording site:** `crates/st-indexer/src/http_server.rs:4506` in `count_viewer_open` (`:4505`), the ONE funnel for a request's FINAL answer: called from the `/candles` open (`:1124`) and from `settle_open_room` (`:4519`) on both of its exits, so a cold `/open` whose early step said `UnknownMint` and whose settle step opened the room counts once, as `created`.
- **created vs existing:** the spec suggested `rooms.contains(mint)` before `activate_for_viewer`; that leaves a race between the check and the spawn (two concurrent openers both read "absent"). Instead `RoomManager::activate_for_viewer_outcome` (`rooms.rs:2683`) returns `ViewerActivate::{Existing, Created, Refused}` from inside the `viewer_open` lock, and `activate_for_viewer` is `outcome != Refused` (same decision, finer answer). `open_viewed_room` maps it to `ViewerRoomOpen::Opened { created }` (`http_server.rs:4457-4469`).
- **Why:** `rt_rooms_created_total{trigger="interest"}` counts spawns, not requests, so the `created` SHARE of opens (the G1.2 population: rooms that start empty) was unknown.
- **Read:** `sum by (outcome)(increase(rt_viewer_open_total[1h]))`; `created / (created + existing)`.
- **Materialized in:** `materialize_room_lifecycle` (`metrics_realtime.rs:946`), `inc_by(0)` per outcome.

### M2 `rt_room_first_publish_seconds{trigger}`
- **Type:** HistogramVec, buckets `RT_ROOM_FIRST_PUBLISH_BUCKETS` = 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 45, 60, 120. **Labels:** `trigger` in the existing `RT_ROOM_CREATE_TRIGGER_LABELS` = `prewarm | route_activate | explicit | interest`.
- **Recording site:** `crates/st-indexer/src/terminal/rooms.rs:2566` inside the actor's drain loop, guarded by a one-shot `first_frame_pending`; the clock is `Instant::now()` taken when the actor starts (`spawned`, just after `tail_published`). `spawn_room` now takes `trigger` (`rooms.rs:2438`); `ensure_room_with_trigger` passes its trigger, `RoomManager::subscribe` (no production caller) passes `explicit`.
- **What it measures:** spawn to the first drained `RoomFrame` of ANY kind (the `produced` hop, observed before the broadcast and the egress send). **Caveat found while placing it (answer b):** for a VIEWED room this is the empty `live_bars` heartbeat on the first coalesce tick, not the next-trade wait; see "Answers" and "Open questions".
- **Not observed:** a room evicted before its first frame (no sample). Compare `_count` with `rt_rooms_created_total{trigger}`.
- **Read:** `histogram_quantile(0.5, sum by (le, trigger)(rate(rt_room_first_publish_seconds_bucket[1h])))`.
- **Materialized in:** `materialize_room_lifecycle`, each trigger child resolved (`with_label_values`) so `_bucket`/`_sum`/`_count` exist at zero.

### M3 `rt_room_seed_rows{kind}`
- **Type:** HistogramVec, buckets `RT_ROOM_SEED_ROWS_BUCKETS` = 0, 1, 2, 5, 10, 25, 50, 100, 200 (the snapshot caps `SNAPSHOT_CAP` / `TAPE_SNAPSHOT_CAP` = 200). **Labels:** `kind` in `RT_ROOM_SEED_KIND_LABELS` = `tape | traders` (`metrics_realtime.rs:838`).
- **Recording site:** `rooms.rs:2629` (traders) and `:2633` (tape), inside the publish-right critical section, before the FIRST `room_ledger::put_traders` / `put_tape` of the room (one-shot `first_ledger_write_pending`). The vectors are built once and then written, so the write is byte-identical to before.
- **Why:** "what does a new room start with?" The first ledger write happens on the first drain after a trade made the ledger dirty (`rooms.rs:1800`), so today the expected sample is `1` = "one trade, no seed". A seed-on-create (G1.2) moves it to the seed size.
- **Read:** `rate(rt_room_seed_rows_sum[1h]) / rate(rt_room_seed_rows_count[1h])` by kind; the `le="1"` bucket share = rooms that started with at most one row.
- **Materialized in:** `materialize_room_lifecycle`, both kind children resolved.

### M4 `rt_room_burst_dropped_rows_total`
- **Type:** IntCounter, no labels.
- **Recording site:** `rooms.rs:2019` in `RoomState::drain_frames_with`, right after `dropped_total = total - budget` (budget = `trades_per_frame * MAX_TRADES_FRAMES_PER_DRAIN` = 25 x 8 = 200 rows per coalesce tick), only when `> 0`.
- **Why:** the server-side tape loss (audit F33) was only visible as `dropped_n` on the oldest frame (client) and as canary `dropped_n` anomalies; now it is a row count where the drop happens.
- **Read:** `increase(rt_room_burst_dropped_rows_total[1h])`.
- **Materialized in:** `materialize_room_lifecycle`, `inc_by(0)` (forces the `Lazy`).

### M5 `rt_interest_mark_total{source}`
- **Type:** IntCounterVec. **Labels:** `source` in `RT_INTEREST_MARK_SOURCE_LABELS` = `open | candles | snapshot | holders | other` (`metrics_realtime.rs:889`).
- **Recording site:** `crates/st-indexer/src/terminal/interest.rs:43` in `TerminalInterest::mark(&self, mint, source)`, before `mark_at` (so it counts marks ASKED for, including those the `MAX_TRACKED` cap ignores).
- **Every caller, classified (11 production sites, all in `http_server.rs`; the spec listed 4):**
  `open` = `handle_terminal_open` `:4520`; `candles` = `handle_candles` `:1083` (skipped on `warm=1`); `snapshot` = `handle_snapshot` `:6507`; `holders` = `handle_holders` `:5608`;
  `other` = `handle_marks` `:2344`, `marks_wallets_response` `:2599`, `handle_terminal_trades` `:2977`, `handle_terminal_status` `:4196`, `handle_token` cold branch `:5261`, `handle_token_pools` cold branch `:5351`, `handle_top_traders` `:5792`. Test-only callers (`st-indexerd.rs:39145, 39786, 39947, 41431`; `rooms.rs:4762`) pass `other`.
- **Why:** which path tells the indexer a token is viewed; the baseline for the planned ws `room:interest` source (G1.3).
- **Read:** `sum by (source)(rate(rt_interest_mark_total[5m]))`.
- **Materialized in:** `materialize_room_lifecycle`, `inc_by(0)` per source.

## Tests (one per metric + the boot materialization)
| Test | File:line | Pins |
|---|---|---|
| `should_materialize_every_viewer_path_series_at_zero` | `crates/st-common/src/metrics_realtime.rs:1978` | every label value of every closed set is a series after `materialize_room_lifecycle`; no duplicate labels; the plain counter is registered; the histogram has its full `le` ladder |
| `a_viewer_open_is_counted_once_as_created_then_existing` (M1) | `crates/st-indexer/src/http_server.rs:9368` | first settle for a warm mint = `Opened{created:true}` and `created` +1; second = `Opened{created:false}` and `existing` +1; cold open with durable card = `created` |
| `a_rooms_first_frame_observes_the_spawn_to_publish_wait_by_trigger` (M2) | `crates/st-indexer/src/terminal/rooms.rs:6206` | `explicit` child gains a sample by the time the first egress frame is received |
| `a_rooms_first_ledger_write_observes_the_rows_it_started_with` (M3) | `rooms.rs:6231` | once `room_ledger::get_tape` is readable, `tape`/`traders` each gained a sample and `_sum` grew by >= 1 |
| `a_burst_past_the_ceiling_counts_the_rows_it_dropped` (M4) | `rooms.rs:6271` | 240 trades / 25 per frame / 8 frames: `dropped_n` = 40 and the counter grew by >= 40 |
| `mark_counts_its_source` (M5) | `crates/st-indexer/src/terminal/interest.rs:221` | a mark with `snapshot` increments that series and still lands in the set |

The metrics are process-global and the test binaries run tests in parallel, so counter checks are lower bounds (`>=`), like the existing `refused.get() > before` pattern in `http_server.rs`. Existing tests updated for the new shapes: `ViewerRoomOpen::Opened` -> `Opened { created: true }` (3 asserts in `an_open_judges_a_cold_mint_after_its_durable_card_read`), `mark(&mint)` -> `mark(&mint, "other")` at the 5 test sites.

## Answers

**(a) What `/terminal/{mint}/open` seeds into a room it just created: NOTHING.**
`open_viewed_room` (`dev http_server.rs:4457-4468`) only calls `rooms.activate_for_viewer(mint)` (`dev :4464`); `activate_for_viewer` -> `activate_with_trigger(mint, "interest")` -> `ensure_room_with_trigger` -> `spawn_room`, which starts the actor from `RoomState::new(mint)` (`dev rooms.rs:2457`): empty `TradeTape`, empty `WalletTokenLedger`, fresh bars, and a `LiveBarBook::starting_now` (`room_bars.rs:682`) with no bars. Nothing on that path writes `room_ledger::put_tape` / `put_traders` or sends a `RoomInput`. The `/open` response's `trades` and `holders` pages are READ from RAM after the room step (`open_tape_page` / `open_holders_page`, `dev http_server.rs:4611-4613`; `open_tape_page` reads `ram_trades(s.registry.holder_ledger(), ...)`, `dev :4285`, the registry's holder ledger, not the room), so they describe what the registry already had, and are `null`/empty for a newly roomed mint. The only "seed" a new room performs is the live-candle book's `seed_request` (`dev rooms.rs:2505`), a ClickHouse read of CANDLES (`room_seed::read`, `room_seed.rs:299`) for the chart's provisional tail: bars, never tape or traders. M3 will show this as `1` row at the first ledger write (first trade), never more unless the first drain is a burst.

**(b) Does any room publish a frame on spawn with no input? YES, a VIEWED room does; an unviewed one does not.**
`drain_frames_with` (`dev rooms.rs:1981-2074`) emits `Trades` only from `pending_trades`, `Stats`/`Cohorts` only when dirty, closed bars only from `pending_closed`, then defers to the live book (`dev :2068`). `LiveBarBook::drain_with` (`room_bars.rs:1405`) pushes a `LiveBars` frame when `!bars.is_empty() || !finals.is_empty() || heartbeat_due` (`:1466`), and `heartbeat_due = ctx.viewing && ctx.complete_to.is_some() && last_frame_at.is_none_or(>= HEARTBEAT_INTERVAL)` (`:1461-1465`; `HEARTBEAT_INTERVAL` = 1 s, `:479`; `last_frame_at` starts `None`, so the FIRST drain qualifies). The actor sets `viewing = interest::is_viewing(mint)` (`dev rooms.rs:2498`) and `complete_to = complete_to::current()` (`dev :2501`; default on, `Some` on a writer pod with anchors, `complete_to.rs:477-485`). `/open` marks interest BEFORE opening the room (`dev http_server.rs:4520` then `:4529`), so a room `/open` creates emits an EMPTY `live_bars` heartbeat on its first coalesce tick (<= 250 ms) with no trade. A pre-warm / route_activate room for an unviewed mint has `viewing = false`: no heartbeat, no seed, first frame = first input.
Consequence for M2: `rt_room_first_publish_seconds{trigger="interest"}` will cluster at the first tick and does NOT time the empty-room wait; `{prewarm}` and `{route_activate}` do time "spawn to first input" (route_activate rooms are born under a trade, so ~one tick as well). The empty-room wait that G1.2 needs is "spawn to first NON-heartbeat frame" (or to the first `Trades` frame) -- see Open questions.

**(c) Is `start_room_prewarm` inert at the cap (audit F24)? NO, not since 2026-10-01.**
The tick evicts FIRST, down to `prewarm_evict_target(max_rooms, viewed_missing + visible_wanted)` with warm candidates protected (`dev prewarm.rs:245-252`), then opens every viewed mint that has no room through `rooms.activate_for_viewer(m)` (`dev :257-259`), which at the ceiling itself evicts the least-recently-active unviewed, non-visible room (`dev rooms.rs:2646-2665`) and refuses only when every room is viewed or visible (counted `rt_events_dropped_total{event_type="room_open",reason="ceiling"}`), then warms visible rooms within the cap and per-tick budget via `plan_prewarm` (`dev prewarm.rs:261-270`). `viewed_missing` is limited to mints the registry holds a card for (`plan_interest_rooms(..., registry.contains)`, `dev :180-181`). F24's premise ("activation stops at the cap") is gone; what remains true is that a visible-only mint still waits for a free slot (`plan_prewarm` bounded by `max_rooms` and `budget` = 32/tick).

## Open questions (for the lead; nothing here was guessed into the code)
1. **M2 reads the heartbeat for viewed rooms** (answer b). Options, one line each in the actor: (i) observe the first frame that is not an empty `LiveBars` (`bars` and `finals` both empty), or (ii) add a `first_data` variant / a `kind` label. I kept the spec's "any kind" so the lead decides which to read; today's series still separates "a room spawned and never drained" from "drained", and times `prewarm` rooms correctly.
2. **M5 `other` holds 7 of the 11 routes** (`/trades`, `/status`, `/marks`, `/marks/wallets`, `/top-traders`, cold `/pulse/token`, cold `/pools`). If `/status` (the FE polls it while history is incomplete) or `/trades` turn out to dominate, the set could grow (`status`, `trades`, `top_traders`, `marks`, `token`) at the cost of 5 more series.
3. **M1 counts at the funnel, not inside `open_viewed_room`.** `handle_candles`'s open is counted through `count_viewer_open` as well; any future caller of `open_viewed_room` that bypasses the funnel would be uncounted (the function doc says so).
4. **Rooms evicted before their first frame** are invisible to M2 (no sample). `rt_rooms_created_total - rt_room_first_publish_seconds_count` per trigger is the proxy; a dedicated counter is a one-liner in `deactivate_with_reason` if wanted.
5. The pre-push hook's ssh-banner parse bug was bypassed with `GREPTILE_SKIP=1` (said in the PR body).

## Round 2 (Greptile 4/5 on st#3020, 3 threads; 2026-10-02)

All three judged VALID and fixed in commit `9e0502079` ("Answer Greptile round 1 on the viewer-path instruments"); each thread answered with the reasoning and SHA, none resolved, nothing merged.

| Thread | Verdict | What changed |
|---|---|---|
| `rooms.rs` ~2717 — `activate_for_viewer_outcome` says `Created` even if `route_or_activate` (no `viewer_open` lock) inserted the room between the viewer's `contains` check and its spawn | valid | `ensure_room_with_trigger` returns `(handle, born)`; `activate_with_trigger` returns `born`; the outcome is `Created` iff this call spawned, else `Existing`. Agrees with `rt_rooms_created_total{trigger}` (that spawn was `route_activate`). Test `a_viewer_open_is_existing_when_the_insertion_was_not_its_own` (`rooms.rs` tests, end of module). |
| `rooms.rs` ~2499 — `spawned` clock started inside the task, after scheduling + `RoomState::new` | valid | `let spawned = Instant::now()` moved to `spawn_room` before `tokio::spawn` and moved into the task. Measurement-only; no deterministic assertion possible for runtime scheduling delay, existing M2 test still covers the series. |
| `metrics_realtime.rs` ~971 — `materialize_room_lifecycle` only ran inside `start_room_prewarm`, which `TERMINAL_ROOMS=0` skips, while HTTP still marks interest / counts `no_room` | valid | `st_common::metrics_realtime::materialize_room_lifecycle()` added to `async_main`'s ungated boot block (beside `room_bars::materialize_metrics()`, after the rooms decision, before the gated pre-warm start; idempotent). Source-scan test `room_lifecycle_series_are_materialized_at_boot_with_rooms_off` in `st-indexerd.rs` pins the position. |

- task-CI run 3 (with `9e0502079`): https://github.com/TrenchersAI/solana-terminal/actions/runs/37030469751 — completed/success (fmt, clippy, tests green; st-indexer 7236 passed / 0 failed, st-common 506; all 8 new test names `... ok`, including `a_viewer_open_is_existing_when_the_insertion_was_not_its_own` and `room_lifecycle_series_are_materialized_at_boot_with_rooms_off`)
- Push gate: `autopilot-working` ABSENT (`labels: []`) -> pushed `107665d4b..9e0502079` to `origin/obs/ws-p1-rooms` with `GREPTILE_SKIP=1`. Threads answered (not resolved): discussion_r4167442247, r4167442557, r4167442849.

## Round 3 (Greptile 4/5 on st#3020, 1 thread; 2026-10-02)

| Thread | Verdict | What changed |
|---|---|---|
| `docs/architecture/st-indexerd.md` ~61089 "Docs describe old measurements": M2 text still said `Instant::now()` runs inside the actor; both docs attributed the zero-filled series only to pre-warm startup | valid (docs drift after round 2) | Commit `21f19d0c5`, docs only. `st-indexerd.md`: intro now states `async_main` calls `materialize_room_lifecycle` at boot outside the `TERMINAL_ROOMS` branch and `start_room_prewarm` calls it again (idempotent, rooms-off pods included); M2 says the clock is taken before `tokio::spawn` and moved into the actor; M1 adds that `Created` is decided by the insertion (`activate_with_trigger` -> `born`), not the `contains` check. `st-common.md`: materializer sentence updated the same way. Thread answered, not resolved. |

- task-CI run 4 (with `21f19d0c5`): https://github.com/TrenchersAI/solana-terminal/actions/runs/37034458085 — completed/success; all 8 new test names `... ok`, 0 failed.
- Push gate: `autopilot-working` ABSENT (`labels: []`) -> pushed `9e0502079..21f19d0c5` with `GREPTILE_SKIP=1`; `origin/obs/ws-p1-rooms` head verified = `21f19d0c5` = local HEAD. Thread answered (not resolved): discussion_r4167720205.
