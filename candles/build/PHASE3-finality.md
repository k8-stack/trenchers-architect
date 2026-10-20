# Phase 3: candle finality (`complete_to`)

**2026-10-20 update:** rebased on current dev and opened as DRAFT PR st#3708 (TRE-7443; ft-1 validation before merge). Not merged or deployed.

Status 2026-10-20: code committed on a local branch; task CI run on a throwaway branch (result in the last section). Not pushed as a PR, not deployed, no flag changed anywhere.

- Clone `/home/anand/TrenchersAI/st-wt-candle-finality`, branch `fix/candle-complete-to-scope` from dev `037514c00`
- Commits `a2bf88c44` (code, tests, st-indexerd doc), `7a8e9d586` (st-common doc)
- CI branch `ci/candle-complete-to`

## Root cause

| # | Fact | Label |
| --- | --- | --- |
| 1 | `complete_to` = time(C) - 1 s, C = `PersistFrontier::committed_through()` (`terminal/complete_to.rs`, `Watermark::current`) | CODE |
| 2 | `committed_through` is clamped below `pending_floor()` = min(confirmation-gate floor, `unflushed_floor`); `unflushed_floor` is the lowest slot still buffered in ANY non-trade table (creates, creates_provisional, graduations, transfers, wallet_transfers, holder_state, trades_unpriced, fee_claims), from `UnflushedFloors` (`persistence/clickhouse.rs`) | CODE (dev 037514c00) |
| 3 | The candle views (`candles_1s_mv`, `candles_q_1s_mv`, `candles_usd_1s_mv` and their 1m cascades) read only `pulse.trades` | MEASURED (prod DDL, 10-20) |
| 4 | The C gap jumped from 4-16 slots to 152-175 at `d40111e62` (10-08 ~10:30Z, `aa8b3df36` turned the gate on for all kinds, which turns on `UnflushedFloors`) | MEASURED (latency L2) |
| 5 | Gate hold itself: p50 77 ms, awaiting-finality rows 0 | MEASURED (L2) |
| 6 | Which buffer: holder_state (30 s durable flush, part slots 148-190 behind the newest trade, matches the C gap p10-p90 163-195) | strongly supported, NOT proven. No per-table metric existed (CODE: none in st-common), so this change adds one. |

The fix does not depend on which non-trade table it is: candles need none of them. Correctness: `complete_to` still never passes an unflushed or gate-held trade row, an unrepaired loss, or a live row parked in the old-partition lane.

Stream-loss hold:
- Every live-edge resubscribe called `note_stream_loss()`, released only after 600 s (CODE). There were 16 such resubscribes in 7 days; the 10-19 11:07-11:20Z freeze was one of them (MEASURED, L2).
- The gap queue already records each resubscribe's hole (`gap_queue::reset_hole`, both edge slots) and resolves it only after a durable read-back (`gap_heal::chunk_durable`). The proof is therefore available (CODE).

Boot hold: **not changed.**
- It already ends on proof: `restart_gap::note_drained` calls `note_boot_hole(Clear, "healed")` after `range_holds_at_least`.
- The 600 s bound fires only when the heal has not landed. 7-day outcomes: expired 9, healed 1, zero_width 4 (MEASURED, L2).
- An earlier release would claim slots that are not yet written. Making the restart-gap heal faster is separate work.

## Change

| Part | What |
| --- | --- |
| `PersistFrontier::trades_committed_through()` | Same lane marks, loss horizon, old-partition hold and gate hold as `committed_through`, without `unflushed_floor`. A new atomic is promoted in `promote_committed`. `trades >= committed` always (tested). `committed_through` is unchanged for handover, standby and `indexer:progress`. |
| `complete_to` | Reads `trades_committed_through`. Rollback: `TERMINAL_CANDLE_COMPLETE_TO_TRADES_ONLY=0`. |
| Resubscribe loss | `note_resubscribe_loss()` (daemon live-edge arm) records `ResubscribeLoss { floor, since, end, forgotten_at }`. `gap_queue::note_frame` sets `end` (the new connection's first slot) after the hole is buffered. See the release rules below. Rollback: `TERMINAL_CANDLE_LOSS_PROOF=0`. |
| Tee losses | Unchanged, timer only: lost tee frames may belong to any slot in flight, which no reset hole names. |
| Metrics | `st_indexer_writer_unflushed_floor_slot{table}` (1 s cadence), `st_indexer_candle_complete_to_scope_gain_slots`, `st_indexer_candle_complete_to_loss_total{outcome}` |

Release rules for a resubscribe loss:
- **Released early only when all hold:**
  - `end` is known;
  - the queue healer has started;
  - `gap_queue::forgotten_holes()` has not moved since the loss. It counts holes that left RAM unqueued: discarded at healer start, drained at shutdown, or parked by a full queue.
  - `gap_queue::range_unhealed(floor, end)` finds no RAM hole and no queued range over the lost slots.
- **Otherwise** it is released by the 600 s bound, as before.

Flags: the repo convention for this module is default-ON with an opt-out rollback (`TERMINAL_CANDLE_COMPLETE_TO`, `TERMINAL_ROOM_SEED`), so both new flags are default ON. Merge plus deploy changes behaviour; the ft-1 validation below comes before any prod rollout.

## Tests (in the commit)

| Scenario | Test |
| --- | --- |
| normal operation: holder_state buffer holds C, not T | `should_hold_the_trades_frontier_below_trade_buffers_only`, `should_follow_the_trades_frontier_not_the_non_trade_buffers` |
| invariant T >= C for every floor mix | `should_never_put_the_trades_frontier_below_committed_through` |
| gate-held row, old-partition row, unrepaired loss still hold T | `should_hold_the_trades_frontier_below_trade_buffers_only` |
| resubscribe with no hole | `should_release_a_resubscribe_hold_once_the_gap_queue_proves_it_healed` |
| resubscribe, hole open then healed | `should_hold_a_resubscribe_while_its_hole_is_open_then_release_on_heal` |
| failed recovery / healer off | `should_release_an_unhealed_resubscribe_at_its_bound_only` |
| hole left RAM unqueued (full queue, drain, healer start) | `should_not_prove_a_resubscribe_healed_after_a_hole_left_ram_unqueued` |
| pure rule edges | `should_prove_a_resubscribe_healed_only_with_all_three` |
| deploy/boot | boot-hole path unchanged; existing `should_cap_below_an_open_boot_hole`, `should_hold_below_the_restart_hole_until_it_is_healed`, `should_release_an_open_hole_and_a_pending_boot_after_their_bounds` still apply |
| incomplete backfill | backfill/heal lanes are corrections, outside C by design (unchanged); covered by the loss-horizon arm of the frontier test |
| daemon wiring | `should_hold_below_a_live_edge_resubscribe` (source scan now expects `note_resubscribe_loss`) |
| metric label set pinned to the writer's tables | `should_note_and_reconcile_every_gated_non_trade_buffer` |

Results: see the last section. No local cargo was run (memory rule); `rustfmt --check` is clean on every changed file.

## Expected effect (ESTIMATE)

| Clock | Now | After |
| --- | --- | --- |
| `complete_to` lag p50 | 41 s (MEASURED) | ~3-6 s: the pre-10-08 level was 2-6 s hourly p50 on the same 5 s trade batch (MEASURED), and L2's floor estimate is ~3 s after a flush |
| `complete_to` lag p99 (steady pod) | ~60 s+ | ~8-12 s |
| freeze per live-edge resubscribe | 600 s | seconds when no hole is left; heal time (replay lane ~1,500 slots in ~50 s, CODE comment) when one is; 600 s only when the heal fails |
| room seed re-reads (issue 8 H5) | ~26 per window (L2) | should drop with the lag; measure |

## ft-1 validation (required before prod)

ft-1 is powered down (0 pods in `ft-1`, checked 10-20). I did not power it on: that is more than a revertible pod scale-up.

1. Power on ft-1 per [[ft1-power-on]] (`st-wt-ft-power-on` notes): ClickHouse, Redis, Postgres, st-indexerd.
2. Deploy the branch with `deploy-ft-1st.yml`. Check `gh run list --workflow deploy-ft-1st.yml` first; ft-1 is shared with the ClickHouse workstream.
3. **Baseline, flags off** (`TERMINAL_CANDLE_COMPLETE_TO_TRADES_ONLY=0`, `TERMINAL_CANDLE_LOSS_PROOF=0`), 30 min. Record:
   - `st_indexer_candle_complete_to_lag_seconds` p50/p99;
   - `st_indexer_writer_unflushed_floor_slot{table}` against `st_indexer_progress_slot{kind="applied"}`. This is where holder_state is proven or refuted.
4. **On** (unset both), 30 min. Pass when:
   - lag p50 is 8 s or less;
   - `st_indexer_candle_complete_to_scope_gain_slots` is about the old C gap;
   - for 30 sampled final buckets, a ClickHouse count right after `complete_to` passed equals the count 10 min later (no bucket called final before it was complete).
5. **Hypothesis A/B:**
   - `HOLDER_DURABLE_FLUSH_SECS=5` with the trades flag OFF: the C gap should shrink if holder_state is the floor;
   - `HOLDER_DURABLE_WRITE=0`: same.
6. **Resubscribe:** kill the LaserStream connection (restart the stream task, or block egress for 20 s).
   - Expect `st_indexer_candle_complete_to_loss_total{outcome="healed"}` +1 within the heal time, not after 600 s.
   - Expect the reset hole's `gap_queue` row in `pulse.ingest_breaks` to go `open` then `resolved` first.
7. **Failed recovery:** `GAP_HEAL_ENABLED=0`, resubscribe again. Expect `outcome="expired"` at 600 s.
8. **Deploy/boot:** roll st-indexerd. The boot outcome should be unchanged (`healed` or `expired` as today).
9. Power ft-1 back down.

## Risks

1. **Shared assumption with the gap queue's design (INFERRED):** slots below the highest frame seen before a disconnect are complete. The reset hole only covers the edge slots. If that assumption is wrong, both the healer and this proof miss the same rows.
2. **Anything else that read `complete_to` as "every table is flushed"** would now be wrong. I found none (CODE: `complete_to` consumers are terminal candles, rooms, the ring and edge settle). Other `committed_through` readers are untouched.
3. **Gate floor:** held non-trade rows still clamp T, because the gate floor is not per kind. The gate hold is about 77 ms (MEASURED), so this is negligible.
4. **`range_unhealed` takes the reset-holes and queue mutexes** every 100 ms while a resubscribe loss is pending. Contention is not measured.
5. **The holder_state hypothesis is still UNPROVEN** until step 3 or 5 on ft-1. The fix holds either way.

## CI

| Run | Result |
| --- | --- |
| 39418523464 (`7a8e9d586`) | **failed**, for 3 of ours and 1 that is not ours |
| 2nd run (`edfdab96b`) | pushed; still running when this was written |

The first run's failures:
- `should_read_a_borrowers_candle_order_from_the_deployed_view`, `should_fail_the_boot_at_once_on_a_refused_grant` and `should_fail_a_borrowers_boot_on_an_unreadable_view` failed. These tests cut `clickhouse.rs` at its first `#[cfg(test)]` to read the production half. My two `#[cfg(test)]` helpers inside `impl PersistFrontier` moved that cut above `ensure_schema_from_env`.
- Fixed in `edfdab96b`: the helpers moved into an impl block in the test module. No production change, no test changed.
- `routes::tracker_strict::...legacy_token_cards` ("7.5" vs "7.50") also fails on dev; it is not ours.

Check: `scripts/ci/task-ci.sh status candle-complete-to` in the clone. Clean after merge: `scripts/ci/task-ci.sh clean candle-complete-to`.
