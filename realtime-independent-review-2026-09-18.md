# Realtime architecture: independent review (2026-09-18)

Second opinion on the Terminal realtime system, produced without relying on the Phase 1
conclusions. Phase 1 claims were treated as hypotheses and re-tested against code, production
metrics, logs and manifests.

**Scope reviewed.** Code at production HEAD: backend `c7c2fcd00` (the image running in
`trenchers`), frontend `eec72c8a`. Production Prometheus and Loki, 6 to 24 hour windows ending
2026-09-18 07:15 UTC, all queries scoped to `namespace="trenchers"` (this Prometheus also
scrapes `staging`; unscoped queries silently mix the two).

**Limits of this review.** About 20 concurrent sessions (peak 31), one day, daily peak only
partly covered. Capacity figures are linear extrapolations and should be read as plus or minus
2x until load-tested. Not inspected: Vercel environment variables, Cloudflare dashboard
settings, decrypted SOPS values (`WS_ENFORCE_VIEWPORT_DEFAULT` is set in prod secrets, value
unknown). Nothing was changed anywhere.

Confidence tags: **[M]** measured in production, **[C]** verified in code, **[I]** inferred.

---

## 0. Verdict in one page

1. **The delivery pipeline is not broken.** Server hop p99 is 48 ms, per-session queue wait
   p99.9 is 96 ms, frames dropped 0, slow-consumer evictions 0, Redis reconnects 0 in 12 h [M].
   Browser main threads are healthy: apply p99 5 ms, render p99 46 ms [M].
2. **The system is wildly over-sending, and that is the real problem.** Each session receives
   about 76 frames/s and 145 KB/s (1.2 Mbit/s) [M]. Most of it has no consumer:
   - The largest class on the main socket (`pulse_other`, 50% of frames, most of the bytes) is
     dominated by structural cards (`new`, `metadata_update`, `evict`, `migrated`,
     `final_stretch_entry`) sent to every session. On the main socket their only use is
     advancing a resume cursor for a feature that is disabled in production [C].
   - The second largest (`user_other`, 39% of frames) is `bot_watch_update` and
     `bot_position_tick`, emitted up to 4 to 5 Hz per (bot, mint) with full cards [C].
3. **The worst waste is upstream of the socket and Phase 1 did not size it.** st-botd
   transmits **45 MB/s** into Redis (about 3.9 TB/day) and burns 2.7 cores for 52 running bots.
   Redis takes 12,556 PUBLISH/s and 48.7 MB/s in, and sends 5.4 MB/s out. At least 95% of bot
   event volume is published to channels with no subscriber [M][C].
4. **The proposed causal chain (event flood, browser pressure, queue growth, lost heartbeats,
   disconnects, reconnect storm) is not happening at current load.** Each link was tested; see
   section 3. It *will* start happening at roughly 400 to 500 concurrent sessions, because the
   only thing protecting the system today is that it is small.
5. **Disconnect numbers are mostly normal lifecycle, not failure.** 255 server reaps and 300
   client `stale_close` events in 12 h are the two halves of the same thing: devices sleeping
   and tabs being frozen. Phase 1's mechanism for this (background timer throttling stops the
   pong) is wrong: the pong is sent inside `onmessage` [C].
6. **Deploys are the one genuinely broken lifecycle event**: every production deploy rolls the
   WS tier whether or not WS code changed, cuts 100% of sockets in seconds, and the dying pod
   keeps accepting and re-kicking reconnecting clients [C].
7. **There are real correctness gaps in user/trading facts** that a pure performance redesign
   would not fix and that batching could make worse (section 4.3).

**Recommendation in one line:** do not re-architect transport. Classify events, stop sending
what nobody reads, put a rate policy on latest-value classes, gate bot telemetry on presence,
fix deploy draining, and give user facts sequence numbers. Redis pub/sub, the two-socket
layout, the viewport filter and the `/pulse` tick plane should stay.

---

## 1. Current architecture (as built)

```
Helius LaserStream -> st-indexerd (singleton, 2.1 cores)
                        | registry -> pulse:events   (trade/price_update/terminal_trade/structural/discover_top)
                        | rooms    -> room:events    (msgpack, per-room seq, 250 ms coalesce)
                        | board    -> board:pulse    (100 ms diff ticks, 10 s snapshot)
st-botd (singleton, 2.7 cores) -> bots:events + bots:events:{user} + bots:events:critical
st-api  -> price:updates (derived from pulse:events), fee/tip/blockhash, portfolio ticks
                        v
              Redis (single instance, pub/sub, no persistence of the bus)
                        v   every WS pod subscribes to everything except bots:events:{user}
       st-ws-server x2 (HPA 2..3, CPU 65% of a 300m request)
         /ws    main socket: one mpsc(256) per session, conflation only under backpressure
         /pulse board socket: one slot + cursor per session, tick ring, snapshot catch-up
                        v
     Azure LB (30 min idle, no affinity, externalTrafficPolicy Cluster) <- Cloudflare proxy (100 s idle)
                        v
     Browser: main socket on the main thread (msgpack), /pulse socket in a Web Worker,
              zustand/react-query stores, client watchdog closes after 45 s of silence
```

Measured production load, 6 h average [M]:

| Quantity | Value |
|---|---|
| Concurrent main-socket sessions | 17 avg, 31 peak (includes 2 canary sessions) |
| `/pulse` sessions | 1 to 8 |
| True bus rate into each WS pod | about 850 msg/s, 1.2 MB/s |
| Frames sent, all sessions | about 1,480/s (pulse 884, bot 582, control 19) |
| Egress, all sessions | 2.4 MB/s (pulse 1.84, bot 0.60) = about 207 GB/day |
| WS CPU | 0.17 cores total across 2 pods |
| New connections | 50 to 110 per hour (mean session life about 15 to 20 min) |
| Redis | 0.12 cores, 1.68 GB of 2.0 GB `maxmemory` (`noeviction`), 95 clients |

Note: `ws_received` sums over pods that each receive the whole bus, so divide by pod count to
get true bus rates. Phase 1's prod figures reproduce exactly under namespace scoping, so its
raw numbers are trustworthy; the disagreement below is about interpretation.

---

## 2. Phase 1 conclusions, re-tested

| # | Phase 1 claim | Verdict | Evidence |
|---|---|---|---|
| 1 | Two event types are 89% of frames | **Confirmed** | `pulse_other` 739/s + `user_other` 578/s of about 1,480/s [M] |
| 2 | The 30 s+ client p99 belongs to the flooded `pulse_other` lane | **Numbers confirmed, causal reading not supported** | See 2.1 |
| 3 | One shared 256-slot queue starves heartbeats and loses goodbyes | **Code confirmed, impact overstated** | 68 `queue_full` ping failures vs 255 reaps in 12 h. A reap needs about 3 consecutive missed pings, so starvation can explain at most about 9% of reaps. A session with a full queue is by definition receiving data, which resets the client's 45 s watchdog [M][C] |
| 4 | Conflation engages only under backpressure, never as a rate policy | **Confirmed, and it is the central design gap** | `manager.rs:2038` [C]; only 2.3 conflations/s in prod [M] |
| 5 | JSON ping/pong needs page JS, so backgrounded tabs get reaped at 90 s | **Count confirmed, mechanism wrong** | Pong is sent directly inside `onmessage` (`ws.ts:2183`), which browsers do not timer-throttle. The reaped population is frozen or discarded tabs, sleeping devices and dead networks, where reaping is the correct outcome [C] |
| 6 | No `minReadySeconds`, no preStop: a rollout cuts every socket in 13 to 30 s | **Confirmed, and worse than stated** | See section 4.2 |
| 7 | Frontend decodes and dispatches synchronously on the main thread | **True in code, negligible in measurement** | apply p99 5 ms; 5,738 long tasks in 12 h across all clients, mostly 50 to 250 ms [M] |
| 8 | Full stream keeps flowing while the tab is hidden | **Partly** | The pulse viewport is already visibility-aware (empty when hidden). Structural frames, all bot/user frames, rooms and the entire `/pulse` socket do keep flowing [C] |
| 9 | Every close code is treated identically | **Confirmed** | Only 4003 is special-cased (`ws.ts:2253`) [C] |
| 10 | `WS_LIFECYCLE_REPLAY` was never enabled | **Confirmed, with a consequence Phase 1 missed** | The structural frames exist on the main socket mainly to feed that disabled cursor [C] |
| 11 | A 180 to 240 s cut suggests the Azure LB 4 min idle default | **Refuted** | LB idle is annotated to 30 min (`services.yaml:89`) and the server sends traffic every 30 s. The rival explanation (own reaper: 90 s threshold + sweep granularity + lost close frame) stands [C] |
| 12 | `price_update` is over-counted about 1.76x at `ws_received` | **Confirmed, cause identified** | Label collision: the pulse `price_update` kind and the separate `price:updates` channel share one label [C] |

### 2.1 The 30 second latency tail is probably a measurement artifact, not queueing

Facts [M]:
- `pulse_other` client_received: p50 24 ms, 95.6% under 1 s, 2.2% over 30 s.
- Server side for the same frames: produced to `ws_sent` p99 = 48 ms. Queue wait p99.9 = 96 ms.
  Of 69.5 M socket writes, about 1,600 took over 5 ms.
- Browser side: received to applied p99 = 5 ms.
- The late fraction is **episodic**: under 2% in most hours, 35% and 30% in two individual hours.
- All event types for a session share one queue and one TCP connection.

Reasoning. A flooded lane cannot delay only its own type when everything shares one FIFO and
one TCP stream; `terminal_trade` on the same session would be just as late. And nothing on the
server or in the browser holds a frame for 30 s. So the delay arises between the server socket
and the JS handler, in episodes. The mechanism that fits: a device sleeps or a tab is frozen,
the server keeps writing at about 145 KB/s into kernel, Cloudflare and browser buffers for up
to 90 to 120 s until the reaper fires, and on wake the buffered frames are delivered at once
with their original stamps. Order of magnitude: 255 such episodes times a few thousand
buffered frames is about the 650 k late samples observed. `pulse_other` dominates simply
because it is 89% of *stamped* traffic: `user_other` frames carry no publish stamp at all and
have zero received-latency samples, so "only pulse_other has the tail" is partly selection.

Status: **unproven either way.** One change settles it: tag each client latency sample with
`visibilityState` and with "gap since previous frame over 5 s". If the tail collapses when
wake bursts and hidden tabs are excluded, no user ever saw it.

This matters because Phase 1's headline symptom may not be a user-facing problem at all, while
the things below are.

---

## 3. Is the failure chain real?

Chain under test: excessive event rate, browser pressure, queue growth, dropped control
messages, heartbeat failure, disconnect, reconnect storm.

| Link | Test | Result |
|---|---|---|
| Excessive event rate | frames and bytes per session | **True**: 76 frames/s, 145 KB/s |
| leads to browser pressure | apply/render latency, long tasks | **False today**: apply p99 5 ms, render p99 46 ms |
| leads to queue growth | queue depth histogram | **Rare**: p99 = 0; full (255) in about 0.1% of samples |
| leads to dropped control messages | `ws_ping_send_failed_total` | **Real but tiny**: 68 in 12 h |
| leads to heartbeat failure and disconnect | reaps vs ping failures | **No**: at most about 9% of 255 reaps; 0 slow-consumer kicks |
| leads to reconnect storm | new connections per hour | **No storm**: steady 50 to 110/h; storms occur only at deploys |

Conclusion: the chain is **disproved at current load**. It is a correct description of how the
system will fail at scale, because nothing enforces a rate: the only limiter is backpressure,
and backpressure shares a queue with control traffic. WS CPU is about 6 to 9 millicores per
session at today's send rate; with pods limited to 1 CPU and HPA capped at 3, saturation
arrives at roughly 400 to 500 sessions [I]. From that point queues fill, conflation engages,
pings drop and the chain becomes real.

Chains that **are** happening today:

1. **Deploy chain** [C]: any prod deploy, all six services re-tagged, WS pods SIGTERMed with no
   preStop, every session closed 4009 at once, dying pod still accepts for 5 s and kicks
   reconnecting clients again, client backoff resets on `open` so it redials every 1.5 s with
   no growth, each tab opens two sockets and fires unjittered HTTP rehydrates, global `*`
   refresh makes the whole fleet refetch simultaneously.
2. **Sleep/wake chain** [M][C]: client suspended, server streams into buffers for 90 to 120 s,
   reap (close frame usually lost, so the client later reports 1006), wake, `stale_close`,
   1.5 s backoff, two sockets, full rehydrate. Benign but it is 35% of all session ends and it
   pollutes every disconnect metric.
3. **Frozen peer chain** [C]: no TCP keepalive, no write timeout, the slow-consumer kick is
   effectively unreachable once conflation is on, and Cloudflare terminates TCP so the origin
   never sees client-side backpressure. A wedged peer holds a task and fd until the reaper, and
   the close frame waits behind the same stalled sink.

---

## 4. Verified problems and root causes

### 4.1 Symptom table

| Observed symptom | Evidence | Root cause | Layer | Impact | Fix | Verify |
|---|---|---|---|---|---|---|
| 145 KB/s per session | `ws_egress_bytes_total`, pod tx 2.6 MB/s [M] | Structural cards broadcast globally with no main-socket consumer; bot telemetry at 4 to 5 Hz full cards; no rate policy | WS, producers | About $25 per concurrent user per month egress; 0.5 GB/h on mobile data; ceiling about 500 sessions | 6.1, 6.2, 6.3 | Egress per session p95 under 20 KB/s |
| botd 45 MB/s, 2.7 cores | pod tx, `redis_commands_total{publish}` 12.5 k/s, Redis rx 48.7 vs tx 5.4 MB/s [M] | Every bot event published 2 to 3 times (aggregate + per-user + critical), no presence gate, `BotWatchUpdate` every 250 ms per (bot, mint) up to 30 mints; botd's own queue drops 714/s and lags 3,947/s | Producer | CPU, a known st-api/WS OOM vector, and it drops events in its own queue while doing it | 6.3 | botd tx under 2 MB/s, `botd_events_dropped_total` = 0 |
| Every deploy cuts all sockets | workflow + manifest + `main.rs` [C]; 15 deployment generation changes in 7 d [M] | No path filter, no preStop, no readiness flip, accept during shutdown, synchronized 4009, backoff reset on open, unjittered rehydrate | Deploy, WS, FE | The only true reconnect storm in the system | 6.6 | Deploy-induced stale time p95 under 5 s; zero double kicks |
| 35% of session ends are reaps; 1006 is the top client close code | `ws_forced_disconnects_total{session_expired}` 255, `stale_close` 300, 1006 501 per 12 h [M] | Suspended clients; lost close frames; no `server_reaped` end cause; reset text misclassified as `protocol_error` | WS, metrics | Metrics cannot separate healthy churn from failure; the abnormal-death alert cannot fire | 6.7, 9 | Reaps labelled; unplanned-disconnect SLO computable |
| 30 s+ latency samples | 2.2% of `pulse_other`, episodic [M] | Most likely wake-burst delivery (2.1) | Measurement | Misleads prioritisation | Tag samples with visibility and gap | Tail disappears for visible, continuous sessions |
| Phantom open positions, stale balances after reconnect | FE code [C] | `use-open-position-rows` has no reconnect recovery; portfolio refresh has no reopen invalidate | FE | User-visible wrong trading state | 6.5 | Kill socket during a bot close; row clears within 5 s |
| Canary sees seq gaps on a perfect in-cluster link | 32 `seq_gap`, 12 `dropped_n` in 24 h; tape 108 of 55 k checks missing [M] | Room `bar`, `trades`, `stats`, `cohorts` share one conflation slot per mint, so a parked tape delta is overwritten by a later `stats` frame; hourly canary rotation | WS | Forced HTTP rehydrates; about 0.1 to 0.2% tape misses | Separate slot for `trades`; never conflate the tape, batch it | Canary `seq_gap` = 0 outside reconnects |

### 4.2 Deploy path, second by second [C]

`t=0` new pod Ready as soon as the port binds (tcp probe; `/ready` exists but returns a constant
"ok" and is unused, so Ready does not mean Redis subscriptions are attached). `t=0` old pod gets
SIGTERM immediately, with no endpoint-removal delay, and sends 4009 to every session at once.
`t=0..5 s` the process sleeps to flush close notices while axum **still accepts**; a client that
reconnects into it pays JWT + Redis auth and is closed 4009 again. `t=5..15 s` drain, then hard
exit. `/pulse` sessions get no goodbye at all. The manifest also pins `replicas: 1` while the
HPA says min 2; a spec of 1 was observed in the last 7 days but not at the 09-17 17:54 deploy,
so treat the "collapse to one pod" effect as plausible, not proven, and remove the field anyway.

### 4.3 Correctness gaps (do not batch over these)

| Gap | Evidence | Risk |
|---|---|---|
| User facts are unsequenced. Only `OrderFilled` / `OrderFailed` carry a `fact_id` | `types.rs:2638` [C] | A lost `bot_trade_closed` or `order_triggered` is undetectable by the client |
| Loss upstream of the WS session never produces a `user_resync` (botd queue drop, broadcast lag, publish retry exhaustion, Redis reconnect, WS event-loop lag emits only a *pulse* resync) | `manager.rs:3909`, `events.rs` [C] | Silent loss of trading facts |
| `user_online` / `user_offline` race can unsubscribe `bots:events:{user}` for a live session | `manager.rs:2463-2473, 2694-2702` [C] | A user silently stops receiving bot events until the next reconnect; aligned with multi-tab and reconnect overlap |
| Reaper never releases token-data refcounts | `manager.rs:3855` [C] | Upstream subscription leak per reaped session (35% of ends) |
| Some "ticks" are deltas, not state: `UserHoldingUpdate` carries a delta; `UserPositionTick` sends only changed entries then advances `last_sent`; `BotPositionTick` can carry `tier_changed` | `manager.rs:1964` [C] | These look conflatable and are not. Convert to absolute state **before** putting them on a latest-value lane |
| `price:updates` is derived only from `price_update` and `terminal_trade`, ignoring `trade` keyframes | `price_publisher.rs:157` [C, not independently re-read] | Limit-order and alert triggers may miss first-sight and keyframe prices. Verify before acting |
| Redis at 84% of `maxmemory` with `noeviction`, and the bus shares the instance with snapshot and control state | `redis.yaml`, [M] | Writes start failing at 2.0 GB; an RDB fork stalls the bus |

---

## 5. Event classification

Rates are production 6 h averages. "Sent" is summed over about 19 sessions.

| Event | Bus rate | Sent | Size (raw) | Recipients today | Semantics | Ordering | Guaranteed | Every update needed? | Target class |
|---|---|---|---|---|---|---|---|---|---|
| `pulse` structural: new, metadata_update, evict, migrated, final_stretch_entry | most of 64/s | most of 739/s | about 3.4 kB | **all sessions** | none on main socket (cursor only); Discover uses cards for on-board mints | no | no | **No. No consumer outside Discover** | **Remove from main socket**; Discover gets cards for its declared boards only |
| `discover_top` | up to 20/s, change-only | part of 739/s | about 13 kB, full 200-row snapshot | sessions with that board mounted | latest state | no | no | 1 Hz is plenty | S: diff or 1 Hz snapshot |
| pulse `price_update` / `trade` | 292/s | about 100/s | 0.3 / 3.4 kB | viewport-scoped | latest state per mint | no | no | 2 to 4 Hz per mint | S, paced |
| `terminal_trade` | 51/s | 16/s | 0.45 kB | room/token subscribers | event log (tape, candle fold) | per mint | detect + repair | yes | E: batch, never conflate |
| room `trades` | 42/s | 9/s | msgpack, up to 25 rows | room subscribers | event log | per-room seq | detect + repair | yes | E: own slot, batch |
| room `bar` / `stats` / `cohorts` | 94/s | 19/s | small | room subscribers | latest state | no | no | about 4 Hz | S |
| room `status` / `refresh`, global `*` | under 1/s | under 1/s | tiny | room / all | control | no | yes | yes | C, jittered on the client |
| `board:pulse` tick / snapshot | 9.5/s | `/pulse` only | tick about 10 kB, snapshot 360 kB | all `/pulse` sessions | state diff on (epoch, tick) chain | strict | self-heals | 10 Hz exceeds human use | S: keep design, 4 Hz, stop off-route and when hidden |
| `bot_watch_update` | most of 148/s (5,825/s emitted by botd) | most of 578/s | 1 to 7 kB full card + scorecard | owner sessions | latest state per (bot, mint) | no | no | 1 Hz, only while the bots UI is visible | S, presence- and view-gated |
| `bot_position_tick` | part of above | part of above | about 1 kB | owner | latest state, **except** `tier_changed` | no | tier change yes | 1 to 2 Hz | S, with the tier change split into a fact |
| `bot_trade_*`, `bot_error`, `bot_log`, buys paused/resumed | 0.1/s | 0.1/s | small | owner | event log | per user | **yes** | yes | F |
| `order_triggered` / `filled` / `failed`, `trade_executed` | near 0 | near 0 | small | owner | event log | per user | **yes**, idempotent | yes | F |
| `user_balance_update` | near 0 | near 0 | small | owner | absolute state | no | latest suffices | no | S |
| `user_holding_update` | near 0 | near 0 | small | owner | **delta** | yes | **yes** | yes | F until made absolute |
| `user_position_tick` | 0.01/s | 0.01/s | small | owner | changed-entries only | yes | **yes** as built | yes | F until made absolute |
| `price:updates` | 207/s | part of 94/s | tiny | `subscribed_mints` | latest state | no | no | 2 Hz per mint | S |
| fee / tip / blockhash | 3/s | 19/s | tiny | all | latest singleton | no | no | 1 Hz | S |
| `grpc:wallet:*` | 58/s | 0.005/s | JSON | legacy `subscribed_wallets` | | | | **99.99% discarded after full deserialize** | Stop subscribing |
| `grpc:new_tokens`, `grpc:pump_trades`, `grpc:raydium_pools`, `pulse:new_listings`, `whale:trades`, `pf:state:*`, `token:*` | 0 | 0 | | | | | | **No producer exists** | Delete: 9 Redis connections per pod and 2 pattern subscriptions |
| ping / connected / acks / `user_resync` / `snapshot_required` | 19/s | 19/s | tiny | session | control | yes | yes | yes | C, own lane |

Classes: **C** control, **F** user fact (reliable, sequenced, replayable), **E** market event
log (ordered per key, gap-detectable, repaired by snapshot), **S** latest-value state (paced,
conflatable, no replay).

**Are we sending more than clients can consume?** Yes, by roughly an order of magnitude. A
session receives 76 frames/s; the frontend itself already throttles its consumers to 100 to
250 ms flushes, so at most about 4 to 10 visual updates per second per surface are ever shown,
and about half of all frames by count (and most bytes) are structural cards that no main-socket
consumer reads.

---

## 6. Proposed architecture

Principle: **keep the transport, add semantics.** Redis pub/sub, axum/tungstenite, two sockets,
the viewport filter, serialize-once fan-out and the `/pulse` cursor design are all sound and
measured healthy. What is missing is the notion that different events have different delivery
contracts.

### 6.1 Four event classes, enforced in one place

Every outbound frame is tagged C, F, E or S at the point where `FrameClass` is assigned today.
Per-session outbound becomes three lanes drained in strict priority:

| Lane | Contents | Capacity and overflow | Flush |
|---|---|---|---|
| Control | C | small dedicated channel; never shares with data | immediate |
| Reliable | F, E | FIFO; on overflow owe a `user_resync` (F) or a per-key `dropped_n` (E). This exists today | immediate, E rows coalesced per key |
| State | S | keep-latest map keyed by (class, scope). This exists today as the backlog, but only under backpressure | **paced tick, always on** |

- Current: one `mpsc(256)` shared by everything; conflation only when the channel refuses.
- Proposed: the existing keep-latest map becomes the *normal* path for S; a per-session timer
  (100 ms visible, off when hidden) drains it as **one batched WS message**.
- Why: makes client cost independent of event rate, which is what protects every scale and
  multi-chain scenario below. Removes 4 to 8x of per-frame syscalls (each frame is a separate
  `send` + flush today) and improves deflate ratio.
- Expected: about 76 frames/s to at most 10 to 12 messages/s per session.
- Risk: misclassifying a delta as S (4.3). Mitigation: the class table above is the contract;
  anything not provably absolute state stays F.
- Measure: `ws_frames_sent_total` per session, `ws_frames_conflated_total` by class, client
  staleness per S key p99 under 1 s.

### 6.2 Stop sending what has no consumer

| Current | Proposed | Expected |
|---|---|---|
| Structural pulse cards are global frames to every main-socket session | Send only to sessions that declared a Discover board, filtered to on-board mints; delete the main-socket lifecycle ring, `resume` and cursor tracking | Roughly half of all frames and the majority of bytes disappear. Needs a per-kind counter first to get the exact split from `discover_top` |
| `discover_top` full 200-row snapshot up to 20/s | Order diff, or a 1 Hz snapshot per mounted board | 13 kB frames become sub-kB |
| `/pulse` socket lives for the life of the page on every route, 10 Hz | Open on Trenches mount, close on unmount plus grace, pause when hidden, tick at 250 ms | Removes a whole socket for most sessions |
| WS pod subscribes to 8 dead channels, `token:*`, `grpc:wallet:*` | Delete | 9 fewer Redis connections per pod, 2 fewer pattern matches on every PUBLISH |

Risk: a consumer I did not find. Mitigation: ship behind a server flag per kind, watch
`rt_client_anomalies_total` and Discover card fill for a day.

### 6.3 Bot telemetry: presence-gated, view-gated, absolute

- Current: botd emits every watch/position tick for every bot regardless of whether anyone is
  connected, publishes each 2 to 3 times, and drops 714/s in its own queue.
- Proposed: (a) drop the aggregate `bots:events` publish once its last reader is confirmed gone;
  (b) presence gate: botd publishes S-class bot telemetry only for users in an `online` set that
  the WS tier already maintains for its per-user subscribe/unsubscribe hook; (c) raise
  `BOT_WATCH_EMIT_THROTTLE_MS` to 1000; (d) the client declares which bots are on screen, same
  pattern as the pulse viewport; (e) F-class bot events stay unconditional and get sequence
  numbers (6.4). On `user_online` the existing REST bot-watch backfill provides the snapshot.
- Why: 45 MB/s and 2.7 cores for a stream consumed at 0.6 MB/s, and the flood is what causes
  botd to drop events in the first place.
- Risk: gating must touch only UI telemetry, never execution, persistence or F events. A missed
  `online` signal means a blank bots panel, so the gate needs a TTL-refreshed presence key rather
  than edge-triggered events (and fix the online/offline race in 4.3 first).
- Measure: botd tx, botd CPU, `botd_events_dropped_total`, bots-panel time-to-first-row.

### 6.4 User facts: sequence numbers, a small ring, resume

- Current: unsequenced pub/sub; WS-to-browser hop protected by a reliable lane; everything
  upstream can lose silently; repair is a coarse `user_resync` that only fires for one loss site.
- Proposed: per-user monotonic `useq` stamped where the fact is published; WS pod keeps the last
  N (about 256) F frames per online user; client sends `last_useq` on connect; server replays or
  answers `user_resync`. Every upstream loss site (botd critical-queue drop, publish exhaustion,
  Redis reconnect, event-loop lag) marks affected users as owing a resync. All F events get an
  idempotency id like `OrderFilled` already has.
- Why: this is the only class where loss is a correctness bug, and it is about 0.2 events/s, so
  the mechanism is nearly free. Replay for market data is **not** worth it: snapshots are cheaper
  and already exist.
- Risk: three producers write to `bots:events:{user}` (botd, st-api `publish_dual`,
  `portfolio_pnl`), so `useq` needs a single stamping authority, for example a Redis `INCR` per
  user in the same pipeline as the PUBLISH.
- Measure: `ws_user_resync_total` by reason, client-detected `useq` gaps (target 0 unrepaired).

### 6.5 Frontend processing model

Keep: main-thread msgpack decode (5 ms p99 does not justify a Worker), the `/pulse` Worker, the
100 to 250 ms store flushes. Change:

1. Accept batched S messages and apply them in one store transaction per tick.
2. Visibility protocol: on `hidden` send `set_visibility:hidden`; the server stops the S lane and
   keeps C and F (toasts and sounds for bot trades must still work in a hidden tab). On `visible`
   the server sends the current S snapshot for declared scopes.
3. Close-code policy: 4009 (draining) reconnect immediately with 0 to 5 s jitter; 4001 reconnect
   now; 4008 back off hard; 1006 exponential. Do not reset the attempt counter until the socket
   has been open 30 s.
4. Refresh the JWT *before* dialing when it is near expiry (today an aged token costs two dials
   per tab in every mass reconnect).
5. Jitter all open-transition rehydrates and the global `*` refresh over 0 to 3 s.
6. Add reconnect recovery to `use-open-position-rows` and a reopen invalidate to
   `use-portfolio-live-refresh`.
7. Fix the logout race in `openSocket` (`mayDial()` checked before an `await`), and move the JWT
   out of the URL query string when convenient.

### 6.6 Connection lifecycle and deployment

| Current | Proposed | Why |
|---|---|---|
| Every deploy re-tags and rolls all six services | Roll `st-ws-server` only when its image digest changed | WS changes are a small fraction of deploys; this alone removes most socket cuts |
| tcp readiness; `/ready` constant | `/ready` true only when all Redis subscriptions are attached and the board relay has a snapshot; `minReadySeconds: 10` | No traffic to a pod that cannot serve |
| SIGTERM closes everything at once; pod keeps accepting | On SIGTERM: fail `/ready` and stop accepting immediately, `preStop` sleep 10 s for endpoint removal, then send 4009 spread over 20 to 30 s; `terminationGracePeriodSeconds: 60`; `/pulse` gets the same goodbye | Turns a cliff into a ramp; with `maxSurge: 1` the new pod is already warm |
| `replicas: 1` in the manifest | Remove the field (HPA owns it) | Avoids a scale-down racing the rollout |
| HPA on CPU at 65% of a 300m request, max 3 | Scale on sessions per pod (target about 1,500), CPU as a guard; raise max | CPU is a poor proxy and scale-down kills sockets; long stabilisation window |
| No TCP keepalive, no write timeout | `SO_KEEPALIVE` (30 s / 10 s / 3) and a 10 s write timeout that ends the session as `write_timeout` | Frozen peers are detected in under a minute instead of at the reaper, and the close frame stops queueing behind a dead sink |
| JSON ping, 90 s reaper | Keep the app-level ping as the *consumption* signal. Optionally add a protocol Ping for transport liveness, but never let it keep a frozen tab's S lane running | A browser answers protocol pings even when the page is frozen, which would stream to nobody |

### 6.7 Failure and recovery model

| Failure | Detection | Recovery | Class guarantee |
|---|---|---|---|
| Client sleeps or freezes | app ping age, write timeout | reap with cause `server_reaped`; on wake client reconnects immediately (skip backoff on `visibility_revive`), sends `last_useq`, re-declares scopes | F replayed, S re-snapshotted |
| WS pod drain | 4009 | staggered reconnect to a warm pod | same |
| WS pod crash | 1006 | exponential backoff with jitter | F via `useq` ring miss, so `user_resync` |
| Redis restart | subscriber reconnect | WS marks all online users as owing `user_resync`, rooms emit `refresh`, board relay goes stale and resnapshots (already does) | today only the board does this |
| botd or st-api publish loss | queue-drop counters at the loss site | mark user as owing resync | today silent |
| Slow consumer | S lane absorbs by design; F/E overflow owes resync; write timeout ends wedged sockets | | never blocks other sessions |

### 6.8 Backpressure strategy

Backpressure should never be the rate limiter; the pacing tick is. Backpressure then only handles
genuinely slow links: S keeps the latest value and the batch simply gets older, E coalesces rows
per key and reports `dropped_n`, F overflows into an owed resync, C has its own lane and always
gets through. A session whose writes time out is ended with an explicit cause instead of lingering.

---

## 7. Capacity model

Per-session measurements today: 76 frames/s, 145 KB/s, about 6 to 9 mcore of WS CPU, 2 sockets
per tab, about 0.5 MiB per socket. Target after 6.1 to 6.3: at most 12 messages/s, 10 to 20 KB/s
visible and about 1 KB/s hidden. Egress priced at about $0.08/GB (Azure internet egress list
price; confirm the actual rate behind Cloudflare). All figures plus or minus 2x.

| Load | Today's design | After proposed changes | Next bottleneck |
|---|---|---|---|
| Now, about 20 sessions | 2.4 MB/s, 0.17 core, about $500/mo egress | about 0.3 MB/s | none |
| 100 | 14.5 MB/s, about 0.8 core, HPA already pinned at max 3 (it scales at about 30 sessions per pod), about $2.7 k/mo | 1.5 MB/s, about $300/mo | none |
| 1,000 | 145 MB/s (1.2 Gbit/s), 6 to 9 cores needed vs 3 available. **Does not work**: CPU saturates near 400 to 500 sessions, queues fill and the section 3 chain becomes real. About $30 k/mo egress | 15 MB/s, 1 to 2 cores, 3 to 4 pods, about $3 k/mo | memory ceiling about 2,040 sockets per pod at 1280 Mi; session-based HPA required |
| 10,000 | Not viable (1.45 GB/s, about $300 k/mo) | 150 MB/s, 10 to 15 pods, about $30 k/mo | full-bus ingest duplicated on every pod; O(sessions) fan-out scan per event (needs mint-to-sessions and user-to-sessions indexes); one reader task per channel means head-of-line blocking between structural, volatile and terminal traffic on `pulse:events`; single indexer, single Redis, single region |
| 10x event rate | Client and egress cost scale 10x | **Client cost unchanged** (paced S lanes); per-pod bus ingest rises to about 8.5 k msg/s, 12 MB/s, about 0.5 core per pod | split `pulse:events` by class; per-mint room channels with interest-driven subscribe, the same pattern already used for `bots:events:{user}` |
| Multiple chains | Multiplies everything | Prefix channels by chain and subscribe per chain with at least one interested session; one board per chain | producer singletons per chain; Redis bus instance per chain if one NIC or core becomes limiting |

Redis itself is **not** a near-term bottleneck: 0.12 cores while absorbing 48 MB/s of mostly
wasted botd traffic, and it has no replay duty. Its risks are being a single instance, sharing
with state, and the 84% memory level, not throughput.

---

## 8. Cost implications

| Item | Today | After |
|---|---|---|
| Internet egress | about 6.2 TB/month for about 20 concurrent users, roughly $25 per concurrent user per month | under $3 per concurrent user per month |
| botd | 2.7 cores, 45 MB/s intra-cluster | expected under 1 core |
| User data usage | about 0.5 GB/hour per open tab | under 0.07 GB/hour |
| Engineering | Phases 0 and 1 below are flags, filters and manifest edits, not new infrastructure | |

Nothing proposed adds a new stateful system.

---

## 9. Observability review

| Metric | Verdict | Problem | Fix |
|---|---|---|---|
| `rt_events_total` produced/published/ws_received/ws_sent | Trustworthy | `ws_received` is per pod; any query without `namespace` mixes staging into prod | Document it; add `namespace` to every rule and panel |
| `rt_hop_latency_seconds`, `rt_ws_queue_wait_seconds` | Trustworthy | | |
| `rt_ws_socket_write_seconds` | Misleading | Measures flush to the kernel, and Cloudflare terminates TCP, so client slowness is invisible | Keep, rename the panel; add a write-timeout counter |
| `rt_client_latency_seconds{hop=client_received}` | Misleading as used | Includes hidden and wake-burst samples; offset is taken from the WS pod clock while the stamp comes from the indexer clock; clamped at 0; `user_other` has no stamp, so 40% of traffic is unmeasured | Add `visible` and `burst` labels; stamp F and bot frames; stop clamping |
| `ws_session_end_total{cause}` | Incorrect | No `server_reaped`, `server_shutdown`, `server_kick` or `write_timeout` cause; reset text lands in `protocol_error`, so `io_error` stays near 0 and the `RealtimeWsSessionsDyingAbnormally` alert cannot fire | Set the cause where the server ends the session; match tungstenite error variants, not substrings |
| `ws_egress_bytes_total`, `ws_frames_sent_total` | Misleading | Counted at enqueue, not at write; control and candle frames count as 0 bytes | Count in the writer task |
| `ws_sessions_by_subscription_mode` | Misleading | Default-viewport sessions are labelled "viewport" | Three values |
| `price_update` label | Incorrect | Two different streams share it (the 1.76x) | Separate label for the `price:updates` channel |
| `pulse_other`, `user_other` | Too coarse | The two buckets that are 89% of traffic are the two that are not broken down | Per-kind / per-variant label (bounded cardinality) |
| `ws_user_fact_delivered_total`, room `delivered` | Incorrect | Increment on closed channels and on frames later cleared | Count at write |
| Canary | Partly blind | Connects to the ClusterIP, so it never sees Cloudflare, the LB or deploy edge effects; its 2 sessions pollute server metrics and keep `ws_sent > 0` guards permanently true | Second canary through the public hostname; `client=canary` label and exclusion |
| Alerts | 18 rules, all `for: 0s`; two day-over-day rules self-suppress for 24 h after any incident | | Add alerts on 4009 rate per deploy, reap ratio, Redis pubsub output buffer, Redis memory |

Missing and required to validate the redesign: frames and bytes per session (p50/p95), per-class
conflation counts, S-lane staleness per key, `useq` gap and replay counters, reconnect-to-live
seconds, deploy-induced stale seconds, hidden-session egress, botd publish volume by class and
presence-gate hit rate, and a join key (`session_id` on client reports) so client and server views
of one session can be correlated.

### Minimum SLOs

| SLO | Target |
|---|---|
| F (orders, fills, bot trades): server stamp to client received, visible and connected | p99 under 1 s; undetected loss = 0; every gap repaired within 5 s |
| E (tape, candles): same hop | p99 under 500 ms; tape completeness at least 99.99% after repair |
| S: staleness of a visible key | p99 under 1 s |
| Unplanned disconnects (excluding reaps of hidden or suspended clients and client-initiated closes) | under 0.2 per user-hour |
| Reconnect to live data | p95 under 3 s |
| Deploy-induced stale time per session | p95 under 5 s, and at most one reconnect per session per deploy |
| Wire budget per visible session | p95 at most 20 KB/s and 15 messages/s; hidden at most 1 KB/s |

---

## 10. Migration strategy

Each step is independently shippable and reversible by flag. Measure for at least 24 h between
steps, and do not deploy WS during a measurement window.

**Phase 0: measure what decides the rest (days)**
1. Per-kind labels for `pulse_other` and `user_other`; `server_reaped` and friends as end causes;
   fix `classify_stream_error`; `visible` and `burst` labels on client latency; canary label.
2. Confirm nobody reads aggregate `bots:events`.

**Phase 1: stop the waste (about 1 week, no protocol change)**
3. Structural pulse kinds off the main socket except for sessions with declared Discover boards.
4. botd: drop the aggregate publish, throttle to 1 s, presence gate for S-class bot events.
5. Delete dead subscriptions.
6. Deploy hygiene: path-filtered WS rollout, remove `replicas: 1`, real `/ready`,
   `minReadySeconds`, stop accepting on SIGTERM, preStop, staggered 4009; client close-code policy,
   backoff reset only after 30 s open, jittered rehydrates.
7. Separate control lane; TCP keepalive; write timeout.
Expected after Phase 1: egress per session down at least 60%, botd tx down at least 90%, deploy
reconnect storms gone. If that does not happen, stop and re-examine before Phase 2.

**Phase 2: semantics (2 to 3 weeks, additive protocol, old clients keep working)**
8. Always-on paced S lane with batched messages, negotiated by a `proto` bump.
9. Visibility protocol; `/pulse` lifecycle tied to route and visibility; tick at 250 ms.
10. `discover_top` diffs; bot view scope.
11. Room `trades` gets its own slot; absolute-state versions of holding and position ticks.

**Phase 3: fact reliability (2 to 3 weeks)**
12. `useq`, per-user ring, resume on connect, owed-resync from every upstream loss site,
    idempotency ids on all F events; fix the online/offline race and the reaper refcount leak;
    frontend recovery for open-position rows and portfolio refresh.

**Phase 4: only when the numbers demand it**
13. Session-based HPA; mint and user inverted indexes; split `pulse:events` by class; per-mint
    room channels; a separate Redis for the bus. Triggers: more than about 1,500 sessions per pod,
    fan-out task above 50% of a core, or Redis memory pressure.

---

## 11. Final recommendation

**What is actually broken**
- Deploys: every production deploy disconnects every user, badly.
- User-fact reliability: unsequenced, silently lossy upstream of the WS pod, with gaps in frontend
  recovery and a race that can unsubscribe a live user.
- Metrics that cannot separate healthy churn from failure, including one alert that cannot fire.
- Room tape frames sharing a conflation slot with stats frames.

**What is unnecessarily expensive**
- botd publishing 45 MB/s, at least 95% of it to nobody.
- Structural cards to every session with no consumer; 13 kB leaderboard snapshots; a second
  socket at 10 Hz on every route; 1.2 Mbit/s to every tab, visible or not.

**Fix immediately:** Phase 0 and Phase 1 above.

**Redesign:** event classes with an always-on rate policy for latest-value data (6.1), the
visibility protocol (6.5), presence- and view-gated bot telemetry (6.3), sequenced user facts
(6.4), graceful drain (6.6).

**Leave alone:** Redis pub/sub as the bus; serialize-once fan-out; the viewport filter for
volatile pulse frames (it works: 585/s in, about 100/s out); the `/pulse` cursor and snapshot
design; the room seq + `dropped_n` + HTTP rehydrate contract; main-thread msgpack decoding; the
server reaper as a concept.

**Do not build**
- Kafka, Redis Streams or any durable log for market data. Snapshots are the right recovery.
- WS sharding or consistent-hash routing by user. Pods are stateless and that is an asset.
- Worker-based decoding for the main socket. Measured apply p99 is 5 ms; cutting frames fixes more.
- Generic resume/replay for market events. Delete the dormant lifecycle ring instead of enabling it.
- A protocol-level heartbeat as a *replacement* for the app ping. It would keep frozen tabs
  subscribed.
- Multi-region WS now. The measured problem is volume, not distance (client RTT p50 108 ms).
- A new binary delta wire format. Batching plus the existing msgpack + deflate is enough.

**Highest-risk decisions**
1. Where the conflation boundary sits. Three "tick" types are secretly deltas (4.3). Get this wrong
   and users see wrong positions.
2. Presence-gating botd. It must only ever affect UI telemetry, and it depends on a presence signal
   that currently has a race.
3. The hidden-tab pause must not silence trade notifications.
4. Removing structural frames assumes no hidden consumer; ship per kind behind a flag.
5. Longer graceful drains lengthen deploys; this is only acceptable together with path-filtered
   WS rollouts.

**Implement first:** the four Phase 0 metrics, then structural-frame removal and the botd gate.
Those two changes are small, reversible, and should remove most of the bytes on both sides of
Redis. Everything else gets easier to reason about once they are in.

**Evidence that the redesign succeeded**
- Egress per visible session p95 at most 20 KB/s; hidden at most 1 KB/s.
- botd tx under 2 MB/s and `botd_events_dropped_total` flat at 0.
- A production deploy that does not touch WS produces zero WS disconnects; one that does produces
  at most one reconnect per session and stale time p95 under 5 s.
- Every session end has a truthful cause; unplanned disconnects under 0.2 per user-hour.
- Client latency for *visible, continuous* sessions shows no tail above 1 s at p99 for any class.
- Kill-socket tests during a bot close and an order fill: the UI is correct within 5 s, via `useq`
  replay, with zero unrepaired gaps in a week.
- A load test (the repo already has `pulse_bench`) at 1,000 simulated sessions holds all SLOs on at
  most 4 pods.

---

## Appendix: where Phase 1 and this review differ

| Topic | Phase 1 | This review |
|---|---|---|
| Headline problem | Flooded conflatable lane causes a 30 s tail; connection layer is where it breaks | Pipeline is healthy; the 30 s tail is probably wake-burst measurement; the real problems are volume with no consumer, deploys, and fact reliability |
| Heartbeat starvation | Structural cause of disconnects | Real bug, explains under 10% of reaps |
| Reaped background tabs | Timer throttling stops the pong | Pong is in `onmessage`; reaps are suspended or frozen clients and are mostly correct |
| 240 s cut | Possibly Azure LB idle | LB idle is 30 min; it is the app reaper |
| Frontend main-thread decode | A cause | Not measurable as a problem |
| botd | Mentioned as a side note (5,854/s, drops 689/s) | Largest single waste in the system: 45 MB/s, 2.7 cores |
| Structural frames | Not identified | No main-socket consumer; largest share of egress |
| Resume / replay | Exists but never enabled (implied: enable it) | Delete it for market data; build a much smaller one for user facts only |
| Agreement | Two types are 89% of frames; conflation is not a rate policy; rollout config cuts sockets; close codes are undifferentiated; metric caveats | Same |
