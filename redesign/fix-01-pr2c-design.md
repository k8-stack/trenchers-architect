# fix-01 PR 2c design: make-before-break at a slot boundary

**Created:** 2026-09-26 · **Status:** DESIGN for review, nothing built · **Parent plan:** `fix-01-restart-and-heal.md`
("PR 2c") · **Code read at:** `solana-terminal` `origin/dev` `c873cab4f` (#2784) · **Findings/telemetry:** F-092, T36-T38.

Goal: on a PLANNED rolling deploy, the gap consumers see between the old leader's last published frame and the new
leader's first is **under 1 s**, with 0 lost and 0 doubled rows in `pulse.trades` per `(slot, signature, event_index)`,
never two publishers of one frame, fencing still the arbiter, and crashes keeping today's behaviour.

## 0. The one-paragraph design

The old leader keeps ingesting and publishing through SIGTERM. The new pod, while still a standby, is a **shadow
ingester**: it joins stream A at an exact slot after its ClickHouse-built registry, applies frames to its OWN registry
with every output switched off, and HOLDS frames above the old leader's published progress. On SIGTERM the old leader
**proposes cutover slot N** (its applied progress + 1) in Redis; the standby acks. The old leader applies and publishes
every frame `<= N`, skips every frame `> N`, waits until BlockMeta `N + K` has passed through all its ingest lanes (the
barrier), then in ONE Lua script releases the lock and wakes the standby. The standby takes the lock, activates a
pre-minted epoch, applies its held frames `(P, N]` shadow and `> N` live, and publishes from `N + 1`. The ClickHouse
split is enforced twice: by the per-frame lane gate, and by a slot **ceiling N** on the old writer and **floor N** on
the new one. The old writer drains `<= N` AFTER the transfer, off the critical path. Anything that fails before the
transfer falls back to today's handover path.

## 1. Evidence (prod, read-only, 2026-09-26)

**The 13:34Z deploy, both pods' logs** (Loki + `kubectl logs st-indexerd-8f7554b69-phh2v`):

| t (Z) | pod | event | on 2c's critical path? |
|---|---|---|---|
| 13:34:24.494 | new | pre-boot registry built (`through=450689364`), Ready | before SIGTERM |
| 13:34:33.397 | old | `SIGTERM received`; stream and lanes stop at once | **freeze starts here** |
| 13:34:34.781 | old | writer drained, `handover: recorded ... slot=450689408`, lock released (drain 1.38 s) | no (after transfer) |
| 13:34:34.877 | new | `ACQUIRED leadership` epoch 1048606 (lock_wait 96 ms) | replaced by the wake (~2 ms) |
| 13:34:37.752 | new | `ClickHouse schema ensured statements=130` (2.9 s) | no (step 1 + pre-lock) |
| 13:34:39.922 | new | `takeover delta` 15,381 rows read from the SNAPSHOT slot, 581 applied, 2,169 ms | no (shadow = 0) |
| 13:34:42.288 | new | `boot complete; entering live LaserStream subscription` (2.37 s of spawns) | no (pre-lock) |
| 13:34:42.422 | new | first frame, `pause_ms=7610`, `gap_slots=0` | — |

**F-092:** `st_indexer_handover_pause_ms` starts at the handover RECORD, which the old leader writes after its drain;
the consumer freeze starts at SIGTERM. True freeze on this deploy = 42.42 − 33.40 = **~9.0 s**, not 7.6 s (the 1.38 s
drain is invisible). 2c must measure from the old leader's LAST PUBLISH (T36).

**The split today is already exact by epoch** (`pulse.trades`, slots 450689380..450689440): `writer_epoch=1048605`
spans 450689380..450689408 (1,650 rows), `1048606` spans 450689409..450689440 (1,902). The same query is 2c's
per-deploy proof (§6).

**Rates for sizing** (prom, 10 min, prod pod): 794 stream-A frames/s handled; handler busy 1,394 s over 2.69 M frames =
**0.52 ms/frame**, lane 0 = 48% of the busy time (lanes 0-3: 672/186/212/325 s). `pulse.trades`: 58 rows/slot mean,
p99 136, max 242 (slots 450689000..450690500). Pulse Redis bridge batches greedily (`collect_batch`, no timer), so a
bridge flush is one round trip.

**Two-pod resources:** node `aks-dataarm8-...005` allocatable 30.55 GiB / 7.82 CPU; old pod 11.2 GiB and 2.0 CPU at
1h (grows to ~14.2 GiB at 20h), redis-0 2.4 GiB. Requests 2 × 13.5 GiB (+ redis) already schedule under maxSurge 1
(five rolling deploys). A shadow ingester adds the ingest working set (~1-2 GiB, estimate) and ~0.4-1 CPU to the new
pod for the overlap (seconds to a few minutes). **Memory is not the blocker**; T38 records the real peak.

## 2. Protocol

### 2.1 Redis keys (all on the lock's Redis, so Lua can fuse them with the lock)

| Key | Writer | Content | Life |
|---|---|---|---|
| `indexer:progress` | leader, every barrier advance (~2.5/s), Lua-fenced `GET lock == me` | `{epoch, instance, applied P, committed C, at_ms}` | PX 10 s |
| `indexer:shadow:<instance>` | standby, every 250 ms | `{state, joined_from, applied A, held_from, held_frames, held_bytes, reconnects, at_ms}` | PX 2 s |
| `indexer:cutover` | old leader (Lua, owner-checked) then new | `{id, N, K, old, old_epoch, new, state, proposed_ms, transfer_ms, last_publish_ms, lost_floor}` | PX 10 min |
| `indexer:cutover:wake:<new>` | transfer Lua (RPUSH) | cutover id | PX 30 s |
| `indexer:handover` | old leader after its drain (existing key, existing reader) | `Handover{slot: N or lower}` | existing |

- **P (applied progress)** = `LaneBarrier::min()`: the minimum over ingest lanes of the last BlockMeta slot each lane
  worker has fully handled. BlockMeta is broadcast to every lane (`laser::route_update`, `Route::Broadcast`) and each
  lane is FIFO (`spawn_ingest_lanes`), so once every lane has handled BlockMeta(S), every frame that reached the socket
  before BlockMeta(S) has been applied. Yellowstone sends a slot's BlockMeta after its transactions (`gap_heal.rs`
  `ReplayTimeBuffer` doc), so P is "all of `<= S` applied" up to stragglers (§4.3).
- **C (committed progress)** = the largest P the writer has DURABLY flushed: each lane sends a new
  `WriterEvent::LaneMark{lane, slot}` after handling a BlockMeta; the writer (`persistence/clickhouse.rs` main loop, next
  to `WriterEvent::TradeFlush`) tracks `min_lane_mark` over marks it has DEQUEUED and, on every successful live flush
  (`note_flushed_with_live`), sets `committed_through = min_lane_mark` as of that flush. New `PersistFrontier` field.

### 2.2 States

Old leader: `Leading → Proposed → Fencing → Transferred → Draining → Done`, or `→ Aborted` (= today's path).
New pod: `Warm (today) → Joining → Shadowing → Acked → Live`, or back to `Warm`/takeover-by-today's-path on abort.

### 2.3 Standby side, before SIGTERM (new code in `st-indexerd.rs` standby closure, `run_until_leader` tick)

1. **Warm** exactly as today (`build_registry_from_durable` pre-boot, `replay_durable_tail` every `ST_STANDBY_TAIL_MS`).
2. **Join** (flag `ST_STANDBY_SHADOW`): read `indexer:progress`; require it fresh (< 2 s) and `C > replay.through`.
   Run `replay_durable_tail(&registry, &mut replay, Some(C), "shadow join")` (the `until` bound already exists), stop
   the tail loop for good, and subscribe stream A with `from_slot = C + 1` through the SAME `supervise_laserstream` the
   leader uses, band armed with `BootBand::arm_exact` (card edges admitted: nothing above C is on the cards). `C` must
   be `<= replay.covered_through(C)`; a failed read = stay Warm and retry next tick.
3. **Shadowing:** the socket task (`RouterSink::deliver`, `laser.rs`) stamps every `LaneItem` with a mode:
   `Shadow` when `slot <= horizon`, else the frame goes to a `CutoverHold` FIFO (not routed). `horizon = min(P_old,
   N if proposed)`, where `P_old` is re-read from `indexer:progress` every 250 ms. Held frames are released as Shadow
   when the horizon moves past them. BlockMeta frames follow the same rule (their slot).
   - Shadow-mode lane calls run the normal handler with a thread-local `OutputMode::Shadow` (set next to
     `enter_lane_apply_context`, `laser.rs`); every output site returns early under it (§3.2).
   - Trade keys applied in shadow are also recorded in the `DurableReplay` key set (`admit`, via the
     `send_trade_and_stamp` funnel), so an abort can fall back to a CH delta read without double-applying (§2.6).
4. **Ready** (`/readyz`, `health_plane.rs`): with the flag on, a standby reports Ready only once Shadowing and
   `applied A >= P_old - 5` slots, bounded: after `ST_SHADOW_READY_MAX_MS` (60 s) of trying it reports Ready on the
   Warm rule anyway, so a broken shadow never blocks a rollout (the old leader then takes today's path).
   Any stream-A reconnect while Shadowing (a hole the band cannot close exactly) drops the state to `broken`: it stays
   Ready on the Warm rule and 2c is not offered.

Hold bounds: `ST_CUTOVER_HOLD_MAX_FRAMES` 20,000 (~25 s at 794/s) and `_MAX_BYTES` 64 MiB. In steady state the hold is
the skew between the two sockets plus the 250 ms progress poll: ~1-2 slots, ~300-800 frames, ~1-3 MiB. Hitting a
bound = `broken` (not offered), frames released as Shadow in order, never dropped.

### 2.4 The cutover (old leader: new module `cutover.rs` + a SIGTERM intercept in `async_main`)

The OS signal is currently fanned straight into `stop_tx` (`st-indexerd.rs` ~15913, the `signal_watch` task) and into
`run_until_leader`. With `ST_CUTOVER_2C=1` that task instead calls `cutover::run(...)` when a standby key
`indexer:shadow:*` exists with `state=shadowing`, fresh, `held_from <= P + 1` and `reconnects == 0`; otherwise it
sends `stop_tx` exactly as today. Every other `signal` subscriber is audited to follow the effective stop instead
(list in PR 2c-4). Steps, all bounded, times from SIGTERM:

| # | Old leader does | Bound | On failure |
|---|---|---|---|
| 1 | `N = P + 1`; Lua: owner-check lock, SET `indexer:cutover{state:proposed, N, K}`, `PEXPIRE` lock to 3 s (heartbeat refreshes 1 s while in cutover). Sends `WriterEvent::SetCeiling(N)` | 1 RTT | abort → today |
| 2 | Lane gate on: every lane skips frames with `slot > N` (the check sits in the lane worker before the handler; skipped frames are counted, not recorded as discards: the successor owns them) | — | — |
| 3 | Wait for the standby's ack in `indexer:cutover` (`state:acked`, `new=<id>`, its `held_from <= N + 1`) | 300 ms | abort |
| 4 | Wait `LaneBarrier::min() >= N + K` | `(K+2) × 400 ms` + 1 s | abort |
| 5 | Writer accept marker (`WriterEvent::Mark` + oneshot ack; the writer has DEQUEUED every `<= N` row, so none is stamped epoch 0 later) | 200 ms | continue (rows keep epoch 0; logged) |
| 6 | Bridge flush: each live bridge (`fanout::redis_bridge`, `room_bridge`, `signals_bridge` via `batched_bridge_loop`, `board_publisher`, wallet publisher) exposes `published_through` (last broadcast ordinal it has published); wait until each reaches the ordinal taken at step 4 | 200 ms | continue (a late `<= N` frame is then fenced out: bounded loss of `<= 200 ms` of frames to consumers, never a double) |
| 7 | **Transfer Lua** (`LeaderHandle::transfer_to`, `leader.rs`): `if GET lock == old then SET lock new PX 3000; SET cutover.state=transferred, transfer_ms, last_publish_ms; RPUSH wake:<new> id; return 1`. Heartbeat stopped first (`stop_and_wait`) so it cannot refresh over it | 1 RTT | abort only if the script returns 0 (lock not ours) |
| 8 | `stop_tx.send(true)`: today's drain runs. Stepped-down (epoch zeroed by the heartbeat's owner check), so Lua-fenced writers stop; the trade writer is NOT fenced and drains `<= N` | ≤ 20 s zombie guard | drain losses → `lost_floor` |
| 9 | After the writer drains: Lua keyed on the CUTOVER id (not the lock): SET `indexer:cutover.state=drained, lost_floor`, and write `indexer:handover{slot: handover_slot_below(..) min N}` so a crash of the new pod resumes like a handover | 1 RTT | — |

`K` (`ST_CUTOVER_STRAGGLER_SLOTS`, default 1) is set from measurement (T37, §4.3), 0 only if T37 shows no
straggler after BlockMeta(N).

### 2.5 New leader at the wake (`run_until_leader` gains a Shadowing-aware wait)

The standby loop `BLPOP indexer:cutover:wake:<me> 1` instead of polling `SET NX` while `indexer:cutover.state` is
`proposed|acked` (it keeps polling otherwise). On wake:

1. `PEXPIRE` lock 30 s after `GET lock == me` (1 RTT), start the heartbeat thread, publish the **pre-minted** epoch
   (minted from the PG sequence at ack time: the sequence is monotonic, so it is above the old term; an aborted
   cutover only burns a value), `register_fence_identity` (moved to process start: a standby that never acquired
   then fences every Redis publish as `FencedOut/LockVacant` instead of publishing unfenced).
2. `SetFloor(N)` to its writer (started pre-lock in held mode, §3.1); `CutoverHold::go_live(N)`: release held
   `(horizon, N]` as Shadow, then `> N` as Live, then route every new frame Live. All in the socket task, so the mode
   switch is one sequential point: no lane can see Live before every Shadow frame ahead of it in its FIFO.
3. Start what is leader-only but not on the frame path: snapshot task, board publisher (tick 0 snapshot under the new
   epoch), chainmeta, tee accepting sinks, the Pulse/room/signals bridges (constructed pre-lock, subscribed to the
   registry broadcasts, publishing only now).
4. Deferred lanes (`boot_defer.rs`) and every non-live writer wait for `indexer:cutover.state == drained` (bound 25 s,
   the old pod's zombie guard + margin), then `SetFloor(0)` and release: history writers of the two pods never overlap,
   which is today's guarantee.
5. `lost_floor` (and T37's late frames, §4.3) → `restart_gap`/gap queue as a loss range `[lo, N]`, healed
   probe-filtered after `drained` (existing `spawn_boot_recorder` / gap queue path).

### 2.6 Failure matrix (anything not listed = today's path)

| Failure | What happens | Cost |
|---|---|---|
| No shadowing standby at SIGTERM / flag off on either side | today's path (`release_with_record`) | today |
| No ack in 300 ms, barrier timeout, Redis error before step 7 | old: `state=aborted`, lane gate + ceiling cleared (ceiling only ever LOWERED rows' fate: nothing was dropped yet, frames `> N` skipped in steps 2-4 go to `discarded_slot_lo` so H is lowered below them), then today's path. New: sees `aborted`, freezes its horizon, waits for the handover record, runs today's takeover with `covered_through` (its shadow-applied keys are in `DurableReplay`, so the CH delta skips them; stream restarts at `max(H, A) + 1`) | today + ~0.5 s |
| Old dies after propose, before transfer | lock (PX 3 s) lapses; new acquires by poll, no record. It holds a contiguous registry through A and the stream from A+1: take over at `A + 1` with the R12 boot band ARMED FAIL-CLOSED on `(A, N]` (old may have written part of it; it is dead, so the probe is race-free) | ~3 s, better than today's crash (30 s TTL) |
| New dies after transfer | lock PX 3 s lapses; old is past the point of return (it skipped `> N`) and drains; its step-9 handover record makes the restarted pod resume at N+1 | crash path, 0 loss inside the 120 s record freshness |
| Frames `<= N` reach the new pod after transfer | dropped from live, counted (T37), loss range to the healer after `drained` | healed, never doubled |
| Old drain loses `<= N` rows | `lost_floor` → healer | healed |
| Standby stream reconnect while Shadowing | `broken`, not offered | today |

## 3. What must be built

### 3.1 Moving the ingest path before the lock (the large refactor)

Today `async_main` returns from `run_until_leader` (line ~15885) and only then builds ~4,000 lines of handler
dependencies, the writer, bridges and the stream (entered at ~19803). 2c needs the frame path pre-lock:
`StreamAHandlerDeps` (line 5173), `stream_a_deps`, the filter manager, tracked-wallet sets, the ClickHouse writer and
the bridges. Rule for each: **construct pre-lock, output held until Live.** The writer runs pre-lock with
`floor = u64::MAX` (accepts nothing) and needs **step 1** (`feat/schema-off-takeover`): its process state (slot pins,
version floors) loaded without DDL; if the new binary carries an unapplied CH migration, 2c is not offered (the DDL must
run under one writer set; the ack carries `schema_pending=false`). The single-instance path (no `REDIS_URL`) and the
crash path construct the same things and go Live immediately, so the refactor is a reorder, not a fork.

### 3.2 Output gating (every side effect of a Shadow frame)

One thread-local `laser::output_mode()` (default `Live` off lane threads, so reconcilers and backfills are unchanged).
Each output site checks it; a test drives a recorded prod frame set through the handler in Shadow mode and asserts
every sink saw zero sends.

| Output (`StreamAHandlerDeps` field / emit) | Shadow treatment |
|---|---|
| `ch_tx` (all `WriterEvent`s incl. trades via `send_trade_and_stamp`, creates, provisional creates, transfers, slot_expected) | not sent; trade key → `DurableReplay`; writer floor is the backstop |
| registry broadcasts `subscribe()` / `subscribe_signals()` / `subscribe_launches()` (pulse:events, signals:trades, wallet:created) | not emitted; `frame_seq` ordinal not taken (so the new term counts from 1 at Live) |
| `rooms_for_handler` (room:events) | not offered |
| `chainmeta_feed_handler`, `pool_book_feed_handler`, `meteora_pool_book_feed_handler`, `pool_topology_feed_handler` | not offered |
| `wallet_pub_tx` (grpc:wallet:*), `own_fill_tx`, `wt_lane_handler` (wt.fills) | not offered |
| `metadata_enricher`, `supply_enricher`, `mc_reconciler`, `dbc_curve_params`, `cpmm_poller_handler` | enqueue allowed (registry-local caches, RPC reads) ONLY if their workers write nothing shared; else not offered. Audit in PR 2c-2 |
| slot ledger socket leg (`ingest_observe::observe_socket_frame`) | counts, but the seal never emits `SlotExpected` for slots `<= N` (writer floor also drops them) |
| `resume::note_seen_slot`, lag trackers, metrics | allowed (process-local) |

Defence in depth: before Live the writer accepts nothing and every Redis publish is fenced (identity registered at
boot, lock not ours). A missed site costs a dropped frame in shadow, never a shared write.

### 3.3 Old-leader gates

Lane gate `slot > N` in `spawn_ingest_worker_with_drain` (before the handler, after `enter_lane_apply_context`);
`WriterEvent::SetCeiling(N)` drops any trade/transfer/slot_expected row `> N` from ANY producer (catch-up and heal
included), counted `st_indexer_cutover_rows_dropped_total{side="old_ceiling"}`; `LaneBarrier` (array of
`AtomicU64`, one per lane, set after a lane handles a BlockMeta; `MAX_INGEST_LANES = 8`).

## 4. Exactness

### 4.1 `pulse.trades` (and the additive MVs `mint_daily`, `candles_1s`, `trader_pnl_daily`)

Every row carries its frame's slot. Old writes only `<= N` (lane gate + ceiling), new only `> N` (hold + floor), and
the non-live writers of the two pods never run at the same time (§2.5 step 4). Disjoint slot ranges mean the two
writers can run concurrently with no key in common, so no probe or dedup token is needed between them. The 4 lanes
and the writer's batching do not matter: the rule is per ROW, not per stream position. The old-partition lane only
carries rows whose partition is >= 2 days old; live rows never qualify, and history producers are serialized as above.

### 4.2 Registry

Contiguous by construction: `snapshot + CH replay through C` then stream from `C + 1`, then continuous. No takeover
delta at cutover (was 0.06-2.2 s). Known differences from the old leader's registry, same as today's handover: effects
of leader-only lanes (reconcilers, backfills) that ran on the old pod during the overlap. Measured, not assumed:
both pods log a board fingerprint (hash of `(mint, price, vol_24h, holders)` over the 180 board cards) as of slot N;
T38 counts differing cards.

### 4.3 Stragglers (the open question; measure before building)

A tx frame for slot `S <= N` that reaches a socket after BlockMeta(N+K) is not applied by the old leader (it stopped)
and is refused by the new one (`<= N`): it is healed, not lost for good, and never doubled. The rate decides K:
**T37** counts, at the socket, tx frames whose slot is below the highest BlockMeta slot already seen, bucketed by the
distance (0, 1, 2, 3-8, >8). Build 2c with `K = max(1, p99.99 distance)` unless T37 shows none. Forks at `processed`
(frames of a skipped slot) are harmless: those rows are phantoms either way (F-001 family), and the rule by slot value
treats them identically on both pods.

## 5. Critical path and the pause estimate

Freeze = from the old leader's last `<= N` publish to the new leader's first `N + 1` publish. Nothing is stopped at
SIGTERM, so frames of slots `<= N` are published on time; the frames that wait are `N + 1 ..` from their arrival
until the new leader goes Live.

| Step (still on the path) | Cost | Basis |
|---|---|---|
| Wait for BlockMeta(N+K) at the old socket after slot N+1 starts | K × ~400 ms + slot close (~0-100 ms) | slot time; BlockMeta follows its txs |
| Lane barrier (all 4 lanes handle it) | ~5-20 ms | `st_indexer_ingest_queue_wait_ms{lane}` p99 (T1) |
| Writer accept marker | ~1-5 ms | channel FIFO, no flush |
| Bridge flush | ~1-5 ms | greedy batches, one RTT |
| Transfer Lua + BLPOP wake + PEXPIRE | ~3 ms | 3 in-cluster RTTs |
| Epoch activation | ~0 | pre-minted at ack |
| Fence identity, writer start, stream connect, schema ensure, takeover delta, ~60 spawns | 0 | all pre-lock (§3.1) |
| Apply held `> N` frames | ~50-150 ms | (K+1) slots × ~320 frames × 0.52 ms, lane 0 ≈ half |
| First Redis publish + board tick 0 snapshot | ~5-30 ms | one fenced EVALSHA; snapshot render |

**Estimate: ~0.15-0.35 s at K=0, ~0.55-0.75 s at K=1.** Old drain (1.38 s on 09-26), lock wait, schema (2.9 s),
delta (2.2 s), spawns (2.37 s) all leave the path.

**What cannot go below:** K slots of waiting (the price of never publishing a straggler twice) + one slot close +
~3 Redis round trips + one pass over the held frames: **~150 ms at K=0, ~550 ms at K=1.** Zero would need two
simultaneous publishers and consumer-side dedup on every channel (ws-server, FE, botd, labd): rejected.

## 6. Consumers during the switch

- **`board:pulse` (board publisher):** new epoch at Live; tick 0 snapshot published immediately. ws-server treats a
  new epoch as an era takeover (`pulse_route.rs`) and resyncs sessions from the snapshot. The old publisher is fenced
  out by the transfer Lua (`PUBLISH_FENCE_LUA` owner check). No overlap possible.
- **`pulse:events`, `room:events`, `signals:trades`, `grpc:wallet:*`:** Lua live fence (`fanout/live_fence.rs`): old
  publishes through step 6, the transfer flips ownership atomically, new publishes from Live. Signals `seq` restarts
  at `(new_epoch << 40) | 1` (a documented regime boundary in `frame_seq.rs`); bots see each trade once, at most
  ~0.75 s late. Rooms: per-process room seq restarts; the FE room rehydrate absorbs it (A-3), as on every handover.
- **rt-canary:** its tape-loss oracle is the independent proof: for the deploy window it must show 0 missing tape
  signatures and 0 duplicates around N, and the per-room seq restart must be classified as an era change, not a gap.
- **tee consumers (staging, ft-1):** the old tee closes at step 8, the new accepts sinks at Live; the sink reconnect
  loop covers it (unchanged from today). 2c is NOT offered when the pod itself is a tee consumer
  (`ST_INGEST_SOURCE=tee`): the shadow stream would need a second tee sink. Today's path there.

## 7. Telemetry, test plan, flags, rollback

**New series** (TELEMETRY.md T36-T38; each at zero from boot):
- **T36** `st_indexer_cutover_total{outcome=transferred|aborted_no_standby|aborted_no_ack|aborted_barrier|aborted_redis|aborted_schema|old_died|new_died}`,
  `st_indexer_cutover_phase_ms{phase=ack|barrier|writer_mark|bridge_flush|transfer|wake|held_apply|first_publish}`,
  `st_indexer_cutover_consumer_pause_ms` (= new first publish − `last_publish_ms` from the cutover record),
  `st_indexer_cutover_slot`, `st_indexer_cutover_rows_dropped_total{side=old_ceiling|new_floor}`. ALSO on today's
  path: `last_publish_ms` in the handover record, so today's true freeze (F-092) is measured before 2c exists.
- **T37** `st_indexer_stream_late_frames_total{distance=0|1|2|3_8|gt8}` (socket, tx frames below the highest
  BlockMeta seen) and `st_indexer_cutover_late_frames_total{side}`. Measurement-only PR first (2c-0).
- **T38** `st_indexer_shadow_state` (0 off, 1 joining, 2 shadowing, 3 broken), `st_indexer_shadow_held_{frames,bytes}`,
  `st_indexer_shadow_applied_lag_slots`, `st_indexer_cutover_card_divergence`, two-pod working set at the overlap
  (`container_memory_working_set_bytes`, both pods).

**Per-deploy proof (SQL, bounded):**
```sql
-- 1. epochs own disjoint slot ranges around N
SELECT writer_epoch, min(slot), max(slot), count() FROM pulse.trades
WHERE slot BETWEEN {N}-200 AND {N}+200 GROUP BY writer_epoch ORDER BY 2;
-- 2. zero duplicate keys around N
SELECT count() - uniqExact(slot, signature, event_index) FROM pulse.trades WHERE slot BETWEEN {N}-200 AND {N}+200;
-- 3. mint_daily vs raw for mints traded in the window (existing rollup shadow check, T31)
```

**ft-1 before prod** (ft-1 switched to direct Helius for the test; shared env: take the deploy lock):
1. Flags off: deploy the 2c binary twice; behaviour and T12 numbers identical to today (regression gate).
2. `ST_STANDBY_SHADOW=1` only: a standby shadows for 1 h with no deploy; 0 CH rows and 0 Redis publishes from it
   (writer_epoch of the standby never appears; `redis MONITOR` sample on the channels), T38 memory/CPU.
3. `ST_CUTOVER_2C=1`: 10 rolling deploys. Pass: all `transferred`, consumer pause p100 < 1 s, SQL 1-3 clean every
   time, rt-canary 0 tape loss, card divergence recorded.
4. Fault injection (test-only env `ST_CUTOVER_FAULT=kill_old_after_propose|kill_new_after_ack|kill_new_after_transfer|
   drop_ack|stall_barrier|stall_bridge`): each outcome row of §2.6 observed once, SQL 1-2 clean, gaps healed ≤ 30 min.
5. K: run T37 for 24 h on prod (2c-0) before choosing the default.
Then staging (direct Helius), then prod at a quiet hour with the SQL proof and the rt-canary read.

**Flags** (all default OFF; both pods must have `ST_CUTOVER_2C=1` for a cutover to happen, so the first rollout of
the 2c binary always takes today's path): `ST_STANDBY_SHADOW`, `ST_CUTOVER_2C`, `ST_CUTOVER_STRAGGLER_SLOTS` (1),
`ST_CUTOVER_ACK_MS` (300), `ST_CUTOVER_HOLD_MAX_FRAMES` (20000), `ST_CUTOVER_HOLD_MAX_BYTES` (64 MiB),
`ST_SHADOW_READY_MAX_MS` (60000).

**Rollback:** `ST_CUTOVER_2C=0` (manifest env): the SIGTERM intercept is skipped and today's handover runs unchanged.
`ST_STANDBY_SHADOW=0` returns the standby to Warm (tail) mode. Code-free, one manifest line each.

## 8. Build breakdown (reviewable PRs, in order)

| PR | Content | Size (est.) | Depends on |
|---|---|---|---|
| **2c-0** | Measurement only: T37 late-frame histogram at the socket; `last_publish_ms` in the handover record + true-freeze metric (F-092); LaneBarrier as a gauge only | ~250 lines | — |
| **2c-1** | `LaneBarrier`, `WriterEvent::{LaneMark, SetCeiling, SetFloor, Mark}`, `PersistFrontier::committed_through`, `indexer:progress` publisher (Lua-fenced); all inert unless a ceiling/floor is set; unit tests for the ceiling/floor on every row type | ~600 | 2c-0 |
| **2c-2** | Output mode: `LaneItem.mode`, thread-local `output_mode()`, every §3.2 site, `DurableReplay` key capture; recorded-frame test "Shadow emits nothing"; `register_fence_identity` at boot | ~900-1,200 | 2c-1 |
| **2c-3** | Pre-lock construction of the frame path (§3.1), writer held mode, `CutoverHold`, shadow join via C, `indexer:shadow` heartbeat, readiness rule | ~1,200-1,500 (mostly moves) | step 1, 2c-2 |
| **2c-4** | `cutover.rs` driver, SIGTERM intercept + `signal` subscriber audit, `LeaderHandle::transfer_to`, BLPOP wake + pre-minted epoch, deferred lanes gated on `drained`, failure matrix, T36 | ~900 | 2c-3 |
| **2c-5** | Manifest flags (ft-1 → staging → prod), alerts + promtool tests (`cutover_total{outcome!="transferred"}`, consumer pause > 1 s), docs (`st-indexerd.md`, `st-common.md`) | ~200 | 2c-4 on ft-1 |

## 9. Risks, ranked

1. **An ungated output site in Shadow mode** (the handler is ~10k lines of side effects). Effect: the standby writes
   or publishes shared state before owning it. Bounded by the defences in §3.2 (writer accepts nothing before Live;
   identity registered at boot so Redis publishes are Lua-fenced), which turn a miss into a dropped shadow frame; the
   recorded-frame test and ft-1 step 2 catch the rest.
2. **Stragglers below N after BlockMeta(N+K)** (§4.3). Effect: a few fills missing from live frames and the tape until
   the healer replays them (never doubled). Unknown rate today: T37 decides K before 2c-4 is built; if the p99.99
   distance is large, the pause floor rises by 400 ms per slot of K.
3. **The pre-lock reorder of `async_main` (2c-3)** touches the crash, single-instance and tee paths and depends on
   step 1's schema split; a regression there hurts every boot, not only deploys. Mitigation: pure reorder with flags
   off, ft-1 step 1 as the gate, T12 phases compared before/after.
4. **Registry divergence** between the shadow registry and the leader's (leader-only lanes during the overlap).
   Same class as today's handover; measured by T38's fingerprint, absorbed by the board era takeover and room rehydrate.
5. **Crash windows inside the protocol** (new dies after transfer; Redis failover mid-script). Bounded by the 3 s lock
   PX during cutover and the step-9 handover record; worst case is today's crash path, with 0 loss inside the record's
   120 s freshness.
6. **Two ingesters on one node for the overlap** (CPU ~2 + ~1 of 7.82; memory ~11-14 + ~9-11 of 30.55 GiB). Low;
   T38 records the real peak on ft-1 and in prod.
