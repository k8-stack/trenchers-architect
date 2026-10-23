# A2 report — ws delivery (branch `obs/ws-p1-delivery`, crates `st-common st-ws`)

**Agent:** A2 · **Date:** 2026-10-02 · **PR:** https://github.com/TrenchersAI/solana-terminal/pull/3018 · **task-CI run:** https://github.com/TrenchersAI/solana-terminal/actions/runs/37026185290 (green; first run 37025641798 failed on cargo fmt only)
**Base:** `origin/dev` @ `e5cce63dc` · **Commit:** `1022ba5eb` (fmt-amended from `1f5a09246`)
`st-ws-server` was not touched (`probe_room_body` was not needed), so `st-ws-server.md` is unchanged.

## Metrics

| ID | Metric | Type | Labels (closed) | Recording site | Materialize fn |
|---|---|---|---|---|---|
| M6 | `activity="never"` on `ws_subscribe_to_first_frame_seconds`, `ws_subscribe_outcome_total`, `ws_subscribe_room_activity_total` | label value | `WS_SUBSCRIBE_ACTIVITIES = [producing, quiet, never]` (`crates/st-common/src/metrics.rs`) | at subscribe: `room_activity_at_subscribe` (`crates/st-ws/src/manager.rs`, `SubscribeRoom` arm of `handle_message`); at release: `record_room_sub_outcome`; entry creation: `note_room_activity` called from `broadcast_room_binary_as` for every received room frame | `materialize_ws_delivery_metrics` (existing `WS_SUBSCRIBE_ACTIVITIES` loops now emit the 3rd value: +7 histogram children, +3 outcome cells, +1 activity cell) |
| M7 | per-kind activity stamps (no new series) | bookkeeping | — | `RoomKindStamps` (one `u64` per `trades/bar/stats/cohorts`), `RoomSubWatch::kind_activity: [&'static str; 4]`; histogram label chosen in `note_first_room_frame` via `room_data_kind_index` | — |
| M8 | `ws_room_first_frame_rows_total{signed}` | counter (`inc_by(rows)`) | `WS_ROOM_FIRST_FRAME_SIGNED = [yes, no]` | direct path: `broadcast_room_binary_as`, right after `note_first_room_frame` returns `true` for a `room_trades` frame (`FirstFrameRows::from_envelope(body)`, memoised per received frame); parked path: `drain_session`, after the drain's `note_first_room_frame` returns `true` (`FirstFrameRows::from_frame`, JSON / msgpack / inflated deflate by session encoding) | `materialize_ws_delivery_metrics` |
| M9 | `ws_room_subscribe_total{outcome}` | counter | `WS_ROOM_SUBSCRIBE_OUTCOMES = [accepted, rejected_cap, duplicate]` | `SubscribeRoom` arm of `WsManager::handle_message`: `rejected_cap` in the cap branch (beside `record_ws_cap_truncation("rooms")`), `accepted`/`duplicate` from the `fresh` insert result | `materialize_ws_delivery_metrics` |

Exact lines (branch `obs/ws-p1-delivery`, commit `1f5a09246`): `grep -n "Phase 1 M[6-9]" crates/st-ws/src/manager.rs` lists every site; the line numbers shift with every edit of this 13k-line file so they are not frozen here.

### Why each exists
* **M6** — the G1 split (`w1-g1-design.md` §3): `quiet` conflated "no room existed" with "room existed, token idle". `never` = this pod has received no room frame for the mint since boot (the per-mint map has no entry). `room:events` is fan-out, so `never` ≈ no room. `quiet` is now "a room the pod has heard of, no recent data": any room frame (incl. `room_status`) creates the entry, only data kinds move a stamp. `{ended_silent, never}` = subscribed to a room this pod never saw for the subscription's whole life — F1b territory. Cap handling: at 8,192 entries, those idle > 10 min are evicted first; wholesale clear only if that freed nothing (otherwise every cap hit would relabel every live room `never`).
* **M7** — one bar frame used to make `room_trades` read `producing`. Now kind K's histogram child is labelled from K's own stamp at subscribe. Outcome activity unchanged (any data kind during the subscription). Hot path unchanged: one `get_mut(&str)` + one array store per received frame.
* **M8** — the canary hypothesis (§3.1): do first frames carry unsigned rows? Decoded once per (session, mint), on the first `room_trades` frame delivered (the same instant the histogram observes), both delivery paths. Steady-state frames are never decoded; undecodable → nothing recorded; `rows: []` → `inc_by(0)`.
* **M9** — every subscribe's fate in one family; `accepted` is the denominator of `ws_subscribe_room_activity_total` (identity asserted in the test).

### PromQL
```promql
# M6: G1 p50 per population
histogram_quantile(0.5, sum by (le, activity) (rate(ws_subscribe_to_first_frame_seconds_bucket{event_type="room_bar"}[1h])))
sum(rate(ws_subscribe_room_activity_total{activity="never"}[1h])) / sum(rate(ws_subscribe_room_activity_total[1h]))
increase(ws_subscribe_outcome_total{outcome="ended_silent",activity="never"}[24h])
# M7: trades-only verdict
histogram_quantile(0.5, sum by (le, activity) (rate(ws_subscribe_to_first_frame_seconds_bucket{event_type="room_trades"}[1h])))
# M8
sum(increase(ws_room_first_frame_rows_total{signed="no"}[24h])) / sum(increase(ws_room_first_frame_rows_total[24h]))
# M9
sum by (outcome) (increase(ws_room_subscribe_total[24h]))
increase(ws_room_subscribe_total{outcome="accepted"}[1h]) - sum(increase(ws_subscribe_room_activity_total[1h]))   # must be 0
```

## Tests (all serialize on `T48_METRICS`, `crates/st-ws/src/manager.rs`)
New, one per metric:
* M6 `t48_labels_a_mint_this_pod_never_saw_as_never_and_a_known_silent_room_as_quiet`
* M7 `t48_judges_each_kinds_first_frame_against_that_kinds_own_stamp`
* M8 `t48_counts_the_signatures_of_the_first_trades_frame_once_on_both_delivery_paths` (direct JSON session + parked frame on a MsgpackDeflate session, inflate branch)
* M9 `t48_counts_every_subscribe_by_its_fate`

Existing T48 tests: all 16 still pass. By M6's own definition a subscribe to a mint the pod has never seen is `never`, not `quiet`, so the assertions in these tests moved with the label (no other change): `t48_times_the_first_frame_of_each_kind_exactly_once`, `t48_counts_a_subscription_that_never_received_a_frame_as_ended_silent`, `t48_ignores_a_repeat_subscribe_for_a_room_the_session_already_holds`, `t48_keeps_a_hidden_tab_that_got_nothing_out_of_the_ended_silent_fault`, `t48_does_not_credit_a_frame_parked_before_a_resubscribe_to_the_new_subscription`, `t48_counts_a_parked_room_frame_only_when_the_drain_sends_it`, and `t48_labels_a_room_quiet_before_it_publishes_and_producing_after` renamed `t48_labels_a_room_never_before_it_publishes_and_producing_after`. `t48_does_not_mark_a_room_producing_on_a_status_frame` is untouched and still asserts `quiet` (a status frame now creates the entry, so that is the correct label).

## Answer: where do the rows in the first `room_trades` frame come from, and can `signature` be empty?

**Live coalesce, never a ledger snapshot.** `RoomFrame::Trades { rows }` is built only in `crates/st-indexer/src/terminal/rooms.rs` `drain_frames_with` (`:1985`; pushes at `:1995` single frame, `:2019` burst chunks) from `pending_trades`, which `apply_trade` fills per incoming trade (`:1798`, `TapeRow::from_trade`). The room-ledger snapshot (`room_ledger::put_tape`, `rooms.rs:2589`, `recent_tape(TAPE_SNAPSHOT_CAP)` `:2592`) goes to Redis for the REST `/terminal/{mint}/snapshot` hydrate and is never turned into a WS frame; the ws-server tells nobody about a subscribe (F1b, `manager.rs` `SubscribeRoom` arm), so nothing can trigger a hydrate frame. The first frame a fresh subscriber gets is the next 250 ms coalesce tick that had input = the next trade after the room exists (consistent with "bar, stats and trades land together" in `w1-g1-design.md` §3).

**Signature:** copied unchanged from the fill, end to end: `TapeRow::from_trade` (`rooms.rs:777`) ← `RoomTrade::from_detail` (`rooms.rs:314`) ← `TerminalTradeDetail::signature` (`crates/st-indexer/src/fanout/broadcast.rs:641`). Producers: the live PumpSwap path sets it from the transaction signature (`st-indexerd.rs:3244` `signature: sig.to_string()`, `sig: &str` parameter of `apply_routed_pumpswap_fill` `:2319`, passed as `&rec.signature` `:3981` on replay and `&sig` `:21184` live); the shared record feed sets it from `rec.signature` (`crates/st-indexer/src/terminal/room_feed.rs:164`). **No production site constructs a `TerminalTradeDetail` with an empty signature** — the only `signature: String::new()` is inside `#[cfg(test)]` (`broadcast.rs:1519`, test module starts `:938`); the REST tape validator refuses an empty one (`terminal/trades.rs:218`). So an empty `signature` on a WS tape row can only arrive from upstream (a `TradeRecord` / event whose signature is already empty), which this read cannot exclude. F18 (audit) documents the FE's handling of empty signatures (`room-tape.ts:25`) but no server source. **M8 is the number that settles it; verdict after 48 h in prod.**

## Open questions
1. Does the indexer publish a `room_status` on spawn (A1 question (b))? If yes, `never` is exactly "no room"; if no, a room that spawned and has not traded yet also reads `never` until its first data frame. Either way `never` ⊂ "no data frame yet", but the reading differs.
2. Cap eviction (`ROOM_ACTIVITY_RETAIN_MS` = 10 min at 8,192 mints): with ~12k rooms created/day fleet-wide the map will hit the cap on long-lived pods; the retain keeps rooms active in the last 10 min. If prod shows `never` spikes coinciding with cap hits, raise the cap (it is `ROOM_ACTIVITY_MAX_MINTS`, memory is ~100 B/entry).
3. `TradeRecord.signature` origin per venue (pump.fun curve, Raydium, Meteora, …) was not traced below `room_feed.rs:164`; if M8 shows `signed="no"` > 0, that is where to look next.
4. `ws_subscribe_outcome_total{activity="never"}` cannot distinguish "never, because this pod only joined the fleet after the room's last frame" (pod restart) from "no room"; a pod restart makes every room `never` until it publishes again. Read `never` with `ws_rooms_seen` and pod uptime beside it.

## Round 2 (Greptile 4/5, thread at manager.rs:2819 "Recent idle rooms look missing")
Finding (correct): the cap eviction judged idleness by `stamps.latest()` (max of the four DATA stamps), so a room this pod had heard from moments ago only through `room_status`/`room_refresh` (all data stamps zero) was evicted at the 8,192 cap and its next subscribe read `never` (no room) instead of `quiet` (a room, idle) — idle rooms leaking into the no-room count.
Fix: `RoomKindStamps::last_any_ms`, moved by EVERY received room frame in `note_room_activity` (one extra u64 store on the existing `get_mut`, no allocation); the eviction `retain` now keys on `last_any_ms > cutoff`. The four per-kind data stamps and every `producing`/`quiet`/`never` verdict are unchanged — they never read `last_any_ms`.
Test: `t48_keeps_a_room_seen_only_through_status_frames_across_the_cap_eviction` — fills the map to the cap with idle rooms, adds one room seen only via `room_status` now, triggers the eviction with a new mint, asserts the status-only room survives, an idle room is dropped, and the subscribe reads `quiet` (+1) not `never` (+0). Docs: st-ws.md M6 eviction paragraph updated. Commit `056451ec8`; task-CI https://github.com/TrenchersAI/solana-terminal/actions/runs/37027622419 completed/success with `t48_keeps_a_room_seen_only_through_status_frames_across_the_cap_eviction ... ok` (st-ws 294 passed); label gate (`any(.=="autopilot-working")` = false, labels `[]`) passed and the commit was pushed to `origin/obs/ws-p1-delivery` with GREPTILE_SKIP=1; Greptile thread r4167192516 answered, not resolved.
