# 08 — WebSocket delivery and frontend freshness

Status: DRAFT · 2026-10-29 · stream 08 (Phase 5) · Sources: backend `st-wt-audit-main` @ `d0dc05d9a`, frontend `fe-wt-audit-main` @ `96fd1238a`; deployed ws-server image `5a5c9f8a6` (`git log 5a5c9f8a6..d0dc05d9a` over `crates/st-ws`, `crates/st-ws-server`, `crates/st-indexer/src/terminal`, `fanout`, `k8s/frankfurt/apps/st-ws-server.yaml` is empty, so main equals prod for this tier); telemetry windows 2026-10-22T18Z to 2026-10-29T18Z (the 17:40Z incident is inside the last 25 minutes of the 7-day windows and does not move any 7-day quantile visibly; instant values were read at 17:55Z to 18:08Z). Raw outputs: `evidence/08-ws/prom-2026-10-29.md`.

Prior work reused, not redone: `architect/websocket-reliability-audit-2026-09-21.md` (F1 to F38 ledger), `realtime-ws-architecture.md`, `realtime-target-architecture-2026-09-18.md`, `rev5-*.md`, `prod-ws-observability.md`, `docs/architecture/realtime-delivery.md` (dated 2026-08-28, partly stale, see PA-08-17). Where this document says "fixed since" it cites the code on `d0dc05d9a`.

## Summary

1. The ws tier is small and healthy on the server side. Two pods, 19 to 30 sessions typically (min 12, max 35 over 7 days), CPU 0.15 to 0.18 core per pod against a 1-core limit, working set 44 to 53 MB, event loop never lagged and the Redis subscriptions never reconnected in 7 days. Publish-stamp to `ws_sent` is p50 4 to 25 ms and p95 43 to 54 ms per event type [Verified, rt_hop_latency_seconds, 24 h].
2. The tail that users feel is not on the server. Browser-measured `client_received` is p50 80 ms but p95 2.88 s (24 h), and tape rows ingest-to-applied is p50 51 ms, p95 2.76 s (7 d, visible tabs). The server contributes about 45 ms of that p95. The rest is network, browser scheduling, or clock-offset error, and today the data cannot separate them (PA-08-13).
3. The design has three distinct delivery planes and they are in very different shape. The `/pulse` board plane is snapshot plus `(epoch, tick)` chained deltas with a one-slot-per-session relay and a Worker: a client can always detect a hole and is always brought to current state (best in the system). The `/ws` room plane has per-room `seq`, `bar_seq` and `holder_seq` counters but also frame kinds that carry no counter at all (`marks_patch`, `dev_tokens`, `callout`, `terminal_trade`, `status`/`refresh`): a loss of those before the ws pod is invisible to the client (PA-08-02). The per-user fact plane has a numbered ring (`useq`) with server-side gap handling, but the client accepts a gap silently.
4. Slow-client protection is sound and has held: 256-frame channel, ordered/latest/reliable classes, 10 s grace kick, one `slow_consumer` kick in 7 days. The only real loss is the 4096-key backlog eviction that dropped 10,558 structural pulse frames in 7 days, all in one burst (PA-08-03).
5. Reconnect behaviour is the biggest unexplained number: 6,087 of 16,654 sessions (36%) ended by the server reaping them after 90 s without a pong, steadily (about 900 per day), median session lifetime 112 s. Cause unknown (PA-08-04).
6. `PulseLossForceRefreshStorm` is a real alert on a real mechanism (a global `loss` refresh makes every connected terminal refetch everything), but the production `trenchers` namespace emitted 0 loss frames in the last 24 h and at most 7 per hour in 7 days. The 1,858 loss frames per 24 h are staging. What fired at 17:50Z could not be reproduced from prod series (PA-08-06).
7. `RealtimeRoomFramesUndeliverable{outcome="kicked"}` (firing, 3 to 20 per second) is a mislabel, not a kick storm: the router counts a capability-gated skip as "matched but not delivered", and the label becomes `kicked` (PA-08-05).
8. Room coverage: the indexer holds 2,029 rooms against a cap of 2,000 (constantly pinned), evicts 430k rooms per 7 days, and 11 viewers hold keys. Per-session cap is 5 and `rejected_cap` was 0 in 7 days, so the cap is not currently a silent loss. The earlier critical findings F1b and F2 (a ws subscribe never reached the indexer; dead `viewers` refcount) are fixed on main: `room:interest` plus viewer keys exist (PA-08-07).
9. Nothing bounds how many sockets `/ws` accepts: no per-IP limit, no total session cap, no explicit inbound message size in `st-ws-server` (PA-08-09).
10. Scaling the tier by pods does not scale its dominant cost: every pod receives the whole `room:events` firehose (about 1.2k messages/s per pod) and discards 91% of it as `no_subscriber` (PA-08-10). HPA CPU is at 66% of a 65% target on a 300m request while the pod uses 17% of its limit.

## Scope and method

In scope: `st-ws-server`, `st-ws` (manager, pulse relay, room interest), the indexer's room/terminal side as it feeds `room:events` and consumes `room:interest`, and the frontend socket clients, worker, stores and poll fallbacks. Out of scope here: ingestion (02), indexer core (03), outputs (04), Redis capacity (06), bots/execution internals (09), st-api serving (10).

Method: read the pinned trees, read the live env of the deployed Deployment, query Prometheus and Loki read-only, reuse the September ledger. Nothing was compiled or run. Every number is a trailing window ending at the capture time in the evidence file. `increase()` figures are Prometheus-extrapolated. Quantiles are `histogram_quantile` over bucket increases, so they are bucket-interpolated (resolution at the bottom is 5 ms, `crates/st-common/src/metrics_realtime.rs:388`).

Scale caveat that applies to every conclusion about storms and fan-out cost: production currently has about 26 concurrent `/ws` sessions and 4 `/pulse` sessions (18:05Z). Most failure modes below are bounded by that scale today and are not bounded by design at 10x or 100x.

## 1. The delivery planes

```mermaid
flowchart LR
  subgraph IDX[st-indexerd single pod]
    ING[ingest gate: viewing or room or prewarm]
    RM[room actors up to cap 2000: 250 ms coalesce]
    BP[board publisher 100 ms ticks]
    RI[room:interest subscriber]
    ING --> RM
  end
  RED[(Redis pub/sub at most once)]
  RM -->|room:events envelope mint-pipe-msgpack| RED
  ING -->|pulse:events JSON| RED
  BP -->|board:pulse snapshot and tick| RED
  BOT[st-botd / st-api] -->|bots:events:user| RED
  RED --> W1
  RED --> W2
  subgraph W1[ws pod 1 of 2]
    RB[redis_bridge: one task per channel]
    MGR[WsManager sessions + backlog]
    PR[PulseRelay one slot per session]
    RB --> MGR
    RB --> PR
  end
  subgraph W2[ws pod 2 of 2 same inputs]
    RB2[redis_bridge]
  end
  MGR -->|/ws msgpack+deflate, 100 ms paced state lane| CF[Cloudflare]
  PR -->|/pulse verbatim bytes JSON or deflate| CF
  CF --> BR[browser]
  BR -->|SubscribeRoom, SetPulseViewport, pong| MGR
  MGR -.->|room:interest subscribe/refresh/unsubscribe| RED
  RED -.-> RI
  RI -.-> RM
```

Legend: solid = verified in code at the pinned SHAs; dashed = verified in code but the path was not exercised live by this audit. Redis is shared with all other services (stream 06).

Channel inventory the ws pod consumes (rates are the sum over the two prod pods at 18:05Z, `ws_bus_messages_total`, 1 h): `room:events` 3,087/s (about 1.2k/s per pod after discounting a staging-labelled series), `pulse:events` 1,563/s, `bots:events:*` 1,257/s, `price:updates` 764/s, `grpc:wallet:*` 143/s, `board:pulse` 37.6/s (about 19/s per pod).

### 1.1 Subscribe, unsubscribe and auth

[Verified] The client protocol is the `ClientMessage` enum, `crates/st-ws/src/manager.rs:492-612`: `SubscribePrice/Wallet/TokenData/Room/ExecCtx` and their unsubscribes, `SetPulseViewport` (wholesale replace, cap 256, `:115`), `SetDiscoverBoards` (cap 32, `:121`), `Pong`, `Resume` (accepted and ignored since Phase 3.5, `:564-570`), `SetVisibility`, `SetBotView`, and a request/response lane `Request{id,kind,mint,...}` (`:596`).

Auth, `crates/st-ws-server/src/ws_route.rs:357-440` and `auth.rs:1-80`: JWT in `?token=` or a Bearer header, HS256-style shared `JWT_SECRET` with st-api, 5 s leeway. A missing, expired or invalid token downgrades to a guest session instead of rejecting the upgrade (public feeds are guest-accessible); `expired_token` and `invalid_signature` are counted separately. A read-only ops "view as user" token is admitted only while a kill switch is on. An MCP delegation token never opens a socket here. User-scoped frames are filtered by `WsManager` on the session's `user_id`.

There is no cap on accepted sockets and no per-IP limit in this crate: `git grep` for `max_message_size`, `max_frame_size`, `max_connections`, `WS_MAX_SESSIONS` over `crates/st-ws*` returns nothing; only the Pulse relay has a session cap (`DEFAULT_MAX_SESSIONS = 4096`, `pulse_relay.rs:220`). [Inferred] The WebSocket library defaults therefore apply to inbound size, and Cloudflare is the only front limiter. See PA-08-09.

Room subscribe, `manager.rs:5591-5691`: if the session already holds `max_rooms_per_session` rooms (default 5, `:29`; configurable 1 to 32 by `WS_MAX_ROOMS_PER_SESSION`, not set in the prod manifest, so 5) and the mint is new, the session gets `Unsubscribed{channel:"room:<mint>", reason:"room_cap", cap, active_room_count}` and `rejected_cap` is counted. Otherwise the mint enters `subscribed_rooms`, caps (`bar_patch`, `marks_patch`, `dev_tokens`) are recorded, a first-frame watch starts, `publish_room_interest("subscribe")` runs, and `Subscribed{channel:"room:<mint>"}` is acked. The ACK for the rejection goes through `send_ack(..."room_rejected")`, which the September audit (F34) found could be lost on a full data queue; the fix (control lane for ACKs) is in place on main (`WS_CONTROL_LANE=1` in the live env). 7-day result: `accepted` 6,192, `rejected_cap` 0, `duplicate` 0.

Unsubscribe, `:5692-5710`: removes the mint, settles the watch, publishes `room:interest unsubscribe` only if the session held the room, acks. A reaped or dropped session is released by the common `release_session` helper (`:7405`), which fixes the September F27 refcount leak.

### 1.2 Room creation, retention, eviction and recovery

[Verified] chain of custody for a viewed mint:

1. ws pod publishes `room:interest` JSON through one bounded FIFO (capacity 4,096, `room_interest_publish.rs:60`) drained by one task, so a subscribe and a later unsubscribe cannot reorder. A full queue drops and counts `dropped_full`; the sweep repairs it.
2. Each ws pod refreshes every held `(session, mint)` every 120 s (`DEFAULT_ROOM_INTEREST_REFRESH_SECS`, `manager.rs:104`), five chances inside the indexer's 600 s window.
3. The indexer subscriber (`crates/st-indexer/src/terminal/room_interest.rs:1-130`, flag `ST_ROOM_INTEREST_WS`, default on, live manifest sets it, `k8s/frankfurt/apps/st-indexerd.yaml:407`) marks `interest::global()` (`INTEREST_TTL_SECS = 600`, `interest.rs:19`), adds the `(pod, session)` viewer key (`RoomManager::viewer_add`, `rooms.rs:6788`, per-mint bound `VIEWER_KEY_MAX_MINTS = 8192`, pin age at most 3,600 s `VIEWER_KEY_PINNED_MAX_SECS` `:2125`) and activates the room if the registry holds a card. A mint the registry does not hold gets interest only (`unknown_mint`); its room appears with its next trade. Outcome counters: 7 d `rt_viewer_open_total` created 3,889, existing 1,107,895, unknown_mint 49,243.
4. `plan_eviction` (`rooms.rs:2336`) evicts only candidates with `viewers == 0` and not `protected`, oldest-active first. This is the guarantee the September audit found missing (F2: the refcount had no producer). It now has one. State at 18:05Z: `rt_rooms_active` 2,029 (cap `rt_rooms_cap` 2,000, viewed ceiling `rt_rooms_viewed_cap` 5,000), `rt_room_viewers` 11, `rt_interest_mints` 30, 430,499 evictions in 7 days.
5. Indexer restart: the indexer announces its boot-millis epoch on room route `*` every 5 s once its `room:interest` subscriber is attached (`room_contract.rs` `EPOCH_KIND`; `room_reregister.rs:1-60`). A ws pod that sees a new epoch re-registers every held pair in bounded batches: debounce 1 s, minimum gap 30 s, batch 256, retry 2 s, at most 16,384 pending pairs (`room_reregister.rs:80-92`). Anything past the cap waits for the 120 s sweep. The indexer answers a subscribe for a key it holds as `existing`, so duplicates are harmless.
6. Ingest gate: a trade for a mint with no viewer, no room and no pre-warm is dropped before the first hop counter. It is now counted: 7 d `not_viewed` 15,603,212 and `room_evicted` 12,837 (`st-indexerd.rs:16785-16800`). `room_evicted` is "the room existed within the recent-eviction TTL" (`rooms.rs:7124`), which includes rooms nobody viewed, so it over-counts as a fault. [Inferred] given the eviction rule above, a mint with a live viewer should not be evicted.

Pool rooms (selected-pool tape and bars) use their own backlog slots and counters (`pool_room_backlog_scope`, `manager.rs:1181`); not traced further.

What is not covered by `room:interest`: the 600 s window starts at the last accepted subscribe/refresh. A ws pod that dies without a clean release leaves viewer keys until they expire, by design.

### 1.3 Snapshot versus delta, per plane

| Plane | Snapshot | Delta | Consistent? | Evidence |
|---|---|---|---|---|
| Board (`/pulse`) | `board_snapshot` verbatim bytes at tick S, published at least every 10 s | `board_tick` S+1.. in a ring of at most 15 s / `RING_MAX_LEN` | Yes: the relay serves `snapshot(S)` plus every ring tick `S+1..=tick`, or refuses (`servable()`); a client at any cursor gets only `cursor+1` | `pulse_relay.rs:1-30, 96-190`; `pulse_route.rs:1-45` |
| Room tape/stats/cohorts/legacy bar | HTTP `/terminal/{mint}/snapshot` and `/open`, plus `status` frame on subscribe | `trades/stats/cohorts/bar` frames, one room `seq` | Not atomic: the HTTP snapshot and the WS stream are two reads with no shared watermark visible to the client. A hole is repaired by a bounded rehydrate when `seq` skips or `dropped_n > 0` (`room-tape.ts:160-203`) | `rooms.rs:3085-3120` |
| Room live candle | HTTP `/candles`; ring hydration | `live_bars` (changed bars plus `finals`), `bar_patch` (full reloaded bars), `bar_reset`; one `(epoch, bar_seq)` | A skipped `bar_seq`, lower value, or new epoch is detectable by the chart | `rooms.rs:2443-2520`; `server-live-bar.ts:24-100` |
| Marks | HTTP `/marks` | `marks_patch{epoch, add, remove}` | Delta with no counter | `rooms.rs:2521`; `manager.rs:1309` |
| Holders, windows | HTTP `/holders`, window snapshots | `holders` (own `holder_seq`), `holders_window`/`traders_window` (own `window_seq`) | Skipped counter triggers re-fetch (per comments, `manager.rs:1214-1240`); client side not traced | |
| Price (`price_update`) | none (latest value) | latest value per mint | Replaceable state, no counter needed | `PACEABLE_PULSE_KINDS`, `manager.rs:1091` |
| Per-user facts (bots, fills, balances) | REST by `since_id` | numbered `useq` facts, ring of 256 per user, replay on reconnect with cursor, `user_resync` frame when the ring cannot prove contiguity | Server side yes (`user_seq.rs:19-80`); the client accepts a gap silently (September F14) | |

### 1.4 Sequence numbers and gap detection, per frame class

| Frame class | Counter | Gap detectable by client? | Notes |
|---|---|---|---|
| Board snapshot/tick | `(epoch, tick)`, strict chain | Yes, and the worker sends `resume` (at most 1 per second) | `pulse-plane-client.ts:14-25, 693-707` |
| Room `trades`, `stats`, `cohorts`, `bar`, `trades_retracted` | room `seq`, contiguous across kinds; `dropped_n` | Yes for loss between room and browser; no for a trade that never entered a frame (fixed ingest-side by counting, see 1.2) | `RoomSeqTracker` ignores `epoch`: `seq < last` reads as `reset`, but a recreated room whose `seq` has already passed the old watermark would read `ok` (PA-08-15) |
| `live_bars`, `bar_reset`, `bar_patch` | `(epoch, bar_seq)` | Yes | Own parked slot so a later `stats` cannot supersede it (`manager.rs:1200-1214`) |
| `holders`, `holders_window`, `traders_window` | `holder_seq`, `window_seq` | Yes per comments | Client side not traced |
| `marks_patch` | none (epoch only) | No | Parked FIFO per mint (`manager.rs:1311`), so the ws tier never supersedes it, but loss upstream of the ws pod is silent |
| `dev_tokens`, `callout` | none / `callout_seq` | No / only versioned per callout id | FIFO parked |
| `status`, `refresh` (room control) | 0 (deliberately outside the sequence) | No, they carry no claim | Own slots; `refresh` is the repair instruction itself |
| `terminal_trade` (global tape row) | none | No | FIFO parked (`ordered_pulse_stream`, `manager.rs:1336`) |
| Pulse `trade`/`price_update`/`discover_top`/`metadata_update`/`new`/`migrated`/`evict`/`final_stretch_entry` (main socket) | `(epoch, seq)` on the card events | Gap detector exists (`gap-detector.ts`) but the store runs in plane mode and no longer subscribes to `pulse_event`; these kinds are replaceable state or legacy | `trenches-store.ts:22-26` |
| Per-user facts | `useq` | Server yes, client no | PA-08-02 |

The relay's `ws_room_seq_gap_total` and the alert `RealtimeRoomFramesUnsequenced` (firing at 18:05Z) measure exactly this: frames that cannot raise a gap. The September audit's point stands: zero gaps beside a non-zero unsequenced share is absence of evidence.

### 1.5 Per-session buffer, classes, drop and kick policy

[Verified] `crates/st-ws-server/src/main.rs:112`: per-session data channel `CLIENT_BUFFER_SIZE = 256` frames; a separate control lane of 16 (`manager.rs:2400`). A frame the channel refuses is parked in a per-session backlog by class (`FrameClass`, `manager.rs:336-355`):

| Class | Policy | Cap | On overflow |
|---|---|---|---|
| Reliable (user-scoped facts) | FIFO | 64 with `WS_USER_RESYNC` (`:277`), 512 without (`:268`) | clear lane, owe one `user_resync`, stay connected |
| Ordered (tape, room `seq` frames, `marks_patch`, `dev_tokens`, `callout`, `terminal_trade`, pool trades) | FIFO per stream, never superseded | 512 frames per stream (`ORDERED_STREAM_MAX`, `:297`) | drop that stream's backlog, park one mint `refresh` (`ws_mint_refresh_envelope`, `:1352`) |
| Latest (state: price, stats, bot watch, discover, `live_bars`, `holders`, control slots) | keep newest per (stream, scope) key | 4,096 keys (`LATEST_BACKLOG_MAX_KEYS`, `:287`) | evict oldest key; a card-structural eviction owes a coarse `resync` |

Kick policy: a session whose channel rejects every frame for 10 continuous seconds (`SLOW_CLIENT_DISCONNECT_AFTER`, `:166`) is closed 4008. Pong liveness: no inbound frame for 90 s means dead and is reaped with close 4001 (`is_dead`, `:2761`; `reap_dead_clients`, `:7379`). Deploy: close 4009 to every session on SIGTERM (`CLOSE_CODE_SERVER_RESTARTING`, `manager.rs` constants block near `:140`), graceful drain flag `WS_GRACEFUL_DRAIN=1` in the live env with `minReadySeconds: 10`, `maxUnavailable: 0`, 60 s grace and a 10 s `preStop` sleep (manifest `:35-51, 494-497`).

State lane: paceable state (price, token stats, bot watch, the eight listed pulse kinds) is held and flushed as one batched message every 100 ms (`STATE_LANE_TICK`, `main.rs:192`), at most `STATE_BATCH_MAX_FRAMES = 512` (`manager.rs:730`). Facts, tape, room frames and control are never paced. Hidden tabs (`SetVisibility`) skip state frames only.

Measured 7 days: `ws_frames_dropped_total` structural/`evict_latest` 10,558; ordered/`overflow_resync` 513; volatile/`evict_latest` 57; reliable overflow 0; `ws_frames_conflated_total` 5.55 million (supersession, not loss); `ws_session_queue_depth` p99 in the zero bucket; `slow_consumer` forced disconnects 1. The structural drops are one burst: the one non-zero hourly sample is 1,327 in the hour at 2026-10-24T06:02Z (12-hour sampling, so other bursts could hide between samples; the total of 10,558 says there was at least one larger burst).

Per-user isolation: serialization and compression are done once per received frame and shared by `Arc` across sessions (`manager.rs:6096-6120`: msgpack body, optional deflate once if any deflate session exists, JSON twin lazily once). The Pulse relay deflates once per frame (`pulse_relay.rs:621-695`, `OnceLock`). No per-session serialization except the cap-gated rewritten twin, also built once. A slow session costs its own backlog (bounded to 4,096 keys plus 512 per ordered stream plus 64 reliable) and its own socket task; it cannot slow the shared fan-out loop because every send is `try_send`. `ws_event_loop_lagged_total` was 0 over 7 days. One hot token costs every pod the decode of its frames (PA-08-10) and each subscribed session one send per frame.

### 1.6 Ordering, duplicates and stale overwrite

- Redis pub/sub does not reorder per channel and has no replay. The September audit's F30 fix hoisted `RoomSeqTracker` out of the reconnect scope so a Redis resubscription gap is counted (`redis_bridge.rs:1379-1400`). `ws_redis_sub_reconnects_total` was 0 over 7 days, so this path has not run in the window.
- While a session has any backlog, new frames route through the backlog so per-key order stays monotonic (design comment, `manager.rs:260-266`).
- Paced kinds include `new`, `migrated`, `final_stretch_entry`, `metadata_update` and `evict` (`PACEABLE_PULSE_KINDS`, `:1091`), keyed by (kind, mint). Keep-latest is per kind, so two different structural kinds for one mint (for example `new` then `evict`) occupy different slots and are flushed in insertion order, but `new` followed by a second `new` collapses. [Inferred] This is acceptable on the main socket because the authoritative board is the `/pulse` plane and structural board events on `/ws` are scoped by `WS_STRUCTURAL_BOARD_SCOPE`; it would not be acceptable as the only carrier of discovery.
- Board stale overwrite is prevented by the chain: a `board_snapshot` always replaces board and cursor, a tick must be `cursor+1` in the held epoch (`pulse_route.rs:20-30`).
- Room live candle: `bar_seq` lower than held inside one epoch "can only be a restarted book" (`server-live-bar.ts:98-100`). Equal `seq` on `trades` reads `stale` and is ignored (`room-tape.ts:199`), which deduplicates a repeat.
- Tape rows in `room-tape.ts` that arrive with an empty signature in the same second collide on a synthetic key (September F18); not re-checked.

### 1.7 Pulse loss force-refresh, traced (PulseLossForceRefreshStorm)

Alert: `k8s/frankfurt/monitoring/consistency-alerts.yaml:237-241`, `sum by (namespace)(increase(st_indexer_room_control_frames_total{namespace="trenchers",trigger="loss"}[10m])) > 20`, `for: 0s`, severity warning, tier app.

Mechanism [Verified]:
1. The indexer ingest ledger writes `pulse.ingest_breaks` rows. `resync.rs:1852-1909` documents the rule: only a JUDGED loss is a loss, and only a judged-loss kind may be broadcast (an earlier bug broadcast 12 global refreshes a minute for bands that were not losses).
2. A poll (break-watch) claims new rows, and a `loss` refresh CONSUMES its break row: the cursor advances at claim time (`resync.rs:921-924, 2901-2907`). A Redis publish failure restores the slot hull into `pending_loss` and `retry_pending_loss()` re-publishes (`:554-613, 975-977`).
3. The frame is a room-route `*` (global) `refresh{scope:"global", reason:"loss"}` on `room:events`. Every ws pod forwards it to every session (`redis_bridge.rs:1411-1445`), parked in its own slot per mint/global (never superseded by data), and the browser refetches everything it holds (candles, tape, board rows) ("each frame makes every connected terminal refetch everything", alert description).
4. Prod series: `trigger=loss` increase over 24 h: `trenchers` 0, `staging` 1,858. 7-day hourly increase of `loss` in `trenchers`: at most 6 (2026-10-23) and 7 (2026-10-27). `gap_heal` is far larger (up to 2,021 per hour at 2026-10-28T12:01Z) and `epoch` is a steady 720 per hour (one every 5 s). The alert threshold is on `loss` only.
5. `ALERTS{alertname="PulseLossForceRefreshStorm"}` returned no series at 18:05Z; over the preceding 24 h one 30-minute sample at 08:31Z.

So the alert, as written for `namespace="trenchers"`, cannot be seen firing in the prod series we can read at 18:05Z. The README snapshot says it was firing at 17:50Z; either it cleared before 18:05Z or the firing instance is the staging copy (`k8s/staging/monitoring/consistency-alerts-staging.yaml`). [Unknown] which; settle with `ALERTS{alertname="PulseLossForceRefreshStorm"}` in `[2026-10-29T17:40Z, 18:10Z]` including `namespace`, and with Alertmanager history for that rule. Independently, the amplification is real: one `loss` frame is a fleet-wide refetch. The mitigation that exists is the judged-loss filter; what is missing is any per-client or per-mint scoping of a global loss (a loss in slot range X refreshes tokens that have nothing in X) and any rate cap on the broadcast (PA-08-06).

### 1.8 Reconnect behaviour

Client, `/ws` (`ws.ts`, `ws-reconnect-policy.ts`): the ladder is 1.5 s doubling to 15 s, times a [0.7, 1.3] jitter (`ws-reconnect-policy.ts:`BACKOFF_*). The close-code-aware policy (`restart`: uniform 0 to 5 s; `expired`: immediate once; `slow_consumer`: 10 s to 60 s ladder) exists but is gated by `VITE_WS_CLOSE_POLICY`, whose default is `"0"` (`src/lib/env.ts:354`). Whether the production build sets it is [Unknown] (Vercel env not readable under this audit). Without it a 4009 restart sends every tab through a 1.05 to 1.95 s window.

Silence watchdog: no frame for the stale threshold (45 s ceiling, adaptive) forces a reconnect (`ws.ts:3326-3376`). The socket parks when the tab is hidden and nobody wants frames (`ws.ts:3505-3510`). On reopen the client re-sends every subscription (rooms, viewport, boards, visibility).

Client, `/pulse` (`pulse-plane-client.ts`): ladder 1.5 s to 15 s with the same jitter (`:106-107, 575-588`), resume cursor in the URL (`?epoch=E&tick=T`), a 60 s silence watchdog (`:114`), in-band `resume` at most 1 per second (`:115`), a 10 s connect timeout, bounded inflate queue (512 frames or 4 MiB, over which the socket is dropped and redialed, `:150-157`).

Server side: 4001 on reap, 4008 on kick, 4009 on shutdown. The Pulse relay is one slot per session, so a reconnect storm costs one snapshot plus ring per session and nothing stored per session beyond the slot.

Measured. `ws_connections_total` 16,654 in 7 days (about 2.4k per day). New connections per minute at the 2-minute grid over 11:37Z to 18:07Z were 0 to 16, with no step at the last deploy; at this scale there is no reconnect storm to observe, and the 7-day `server_shutdown` cause count is only 5 sessions (so the 4009 path has almost never been exercised under real load; [Unknown] what happens at 10x). What ends sessions (7 d): `client_close_normal` 4,375, `io_error` 4,767, `server_reaped` 6,087, `client_close_other` 815, `write_timeout` 247, `server_shutdown` 5, `server_kick` 1. `server_reaped` is 36% of all connections, steady at 127 to 316 per 6-hour window with no deploy correlation, and median session lifetime is 112 s. A reaped session reconnects at once (policy `expired`), then resubscribes, re-sends `room:interest`, and rehydrates its tape over HTTP. This is the largest unexplained reconnect source (PA-08-04). `/pulse`: 2,649 connects, 930 `idle_timeout`, 672 `error`, 848 `client_close`, catch-ups 3,362 over 7 days.

HPA 2 to 3 pods: pods come only from CPU (`hpa.yaml`, target 65% of request 300m). Usage is 0.15 to 0.18 core (50 to 61% of request, 15 to 18% of the 1-core limit), so an HPA scale-out to 3 is triggered by the request being small. A new pod admits no existing sessions (sticky TCP); it only takes new ones, and it also receives the full `room:events` stream (PA-08-10). Redis-side presence leases (`rt:presence:ws_pods`) fail open for about 10 minutes after any ws deploy, as documented in September §2.3.

### 1.9 Serialization, compression, frame sizes, batching

- `/ws`: frame body is msgpack `<mint>|<msgpack>` for rooms, JSON text for control, optional raw-DEFLATE of the msgpack when the client negotiates `msgpack+deflate` (`manager.rs:886-929, 1623-1666`). Compression is once per received frame and shared. No `permessage-deflate` (not supported by the stack, documented at `:886-890`).
- `/pulse`: verbatim publisher bytes; deflate once per frame lazily (`pulse_relay.rs:504-700`); `DecompressionStream('deflate-raw')` in the browser.
- Frame sizes: mean room frame 830 B (`ws_room_frame_bytes`, 1 h). Egress per session is large for a market-data socket: 1.66 to 3.03 MB/s total across about 26 sessions, so roughly 60 to 115 KB/s per session on average (post-compression, from `ws_egress_bytes_total`), with the `pulse` kind 2.31 MB/s of about 2.6 MB/s (89%) at 18:05Z and 848 frames/s sent, about 2.7 KB per `pulse` frame. By event type at `ws_sent` (1 h): `pulse_metadata` 307/s, `bot_watch_update` 250/s, `price_update` 172/s, `pulse_migrated` 78/s, `discover_top` 59/s, `room_bar` 50/s, `room_cohorts` 49/s, `room_stats` 48/s, `terminal_trade` 34/s, `room_trades` 33/s. The largest frame class by count on the main socket is `metadata_update`, which is cosmetic enrichment, not a trade (PA-08-11).
- Batching: the state lane sends one message per 100 ms holding many frames (`ws_state_batches_total`, `ws_state_batch_frames_total`); room frames are sent as they arrive; the indexer coalesces room output on a 250 ms tick (`terminal/rooms.rs` drain; up to 25 rows per frame, burst ceiling 200 rows per 250 ms, September §1.2). The board publisher ticks at 100 ms (measured 8 to 8.7 ticks/s per the comment block at `pulse_relay.rs:96-135`).

## 2. Frontend

### 2.1 Where decode and apply run

[Verified] Exactly one Worker exists in the app: `src/workers/pulse-worker.ts` hosts `PulseClient`. The `/pulse` socket, parse, apply and 20 ms coalescing (`DEFAULT_FLUSH_MS = 20`, `pulse-plane-client.ts:163`) run there, and only coalesced mapped rows cross to the UI thread (`pulse-worker.ts:1-20`). If the Worker fails to boot, an inline client on the main thread is the fallback (`pulse-plane.ts:10, 65`). The main `/ws` socket (`src/lib/ws.ts`, 3,750 lines) runs on the main thread: `ws.onmessage` (`:2902`) splits a batch (`splitBatch`) and calls `handleFrameData` per frame, each wrapped so one bad frame cannot abort the batch (`:3003-3040`; fixes September F8, F9). Inflate (`DecompressionStream`) and msgpack decode are on the main thread. This contradicts nothing newer than `realtime-delivery.md §4`, which says "no worker": that is true of `/ws` and stale for `/pulse` (PA-08-17).

### 2.2 Store update rate and render coalescing

- Board: Worker coalesces to at most one `board` post per 20 ms; the trenches store has its own `flusher` with a diagnostic hook (`trenches-store.ts:328-334`). The store no longer subscribes to `pulse_event` and does not publish a pulse viewport (`trenches-store.ts:22-26, 219`). Render cost per tick is therefore bounded by 50 posts/s per tab at most, and the board has at most 180 cards.
- Rooms: every room frame is dispatched to listeners at receipt (`routeFrameData` -> `roomListeners`), with `client_applied` measured when the listeners return. [Unknown] whether every frame also triggers a React render; the telemetry says `client_applied` is p50 3.3 ms, p95 26.7 ms and `client_rendered` (next animation frame) p50 9.0 ms, p95 47.5 ms (24 h, `rt_client_latency_seconds`), so per-frame apply plus paint is cheap for the median browser. The chart (TradingView datafeed) draws directly via its live-bar path rather than through React state.
- Staleness: `feedLastUpdateAt` is a six-key global map (September F13), so a dead room for one mint reads healthy while any other `trades` source ticks. Not re-verified.

### 2.3 HTTP poll fallbacks and their cost

| Poll | Interval | Active when | Source |
|---|---|---|---|
| Trenches column filtered/cold-start poll `GET /pulse/{column}` | 2.5 s | when `wsPrimary()` is false: filtered, per-venue, empty store, `stale`, `reconnecting` | `use-launchpad-filtered-feed.ts:11`; `pulse-feed-health.ts:62-94` |
| Discover top safety poll | 30 s (5 s when filtered) | always | `use-discover-feed.ts:40, 45, 131` |
| Chart live resync | 2 s (`POLL_MS_PULSE`) | armed/disarmed by the datafeed when the live path is not proving itself; quote series use `QUOTE_POLL_MS` | `trenchers-datafeed.ts:2332, 9450` |
| Pool poll | `POOL_POLL_MS` | pool charts | `:4121` |
| Request lane over WS | per request | `Request{kind:"candles"}` to avoid per-request HTTP overhead (p50 837 ms measured vs 24 ms in-cluster); HTTP is never removed | `manager.rs:581-611` |

The store has no reconcile loop of its own; the sections' HTTP poll is the only repair if the board socket dies (`pulse-feed-health.ts:62-94`; memory `rev5-ws-architecture-implemented`). A filtered column (any server-side filter) is always poll-fed (`wsPrimary` requires `filterQuery` empty and `activeSources === null`), so filter users pay 0.4 requests/s each steadily. [Unknown] share of sessions with filters; count by `GET /pulse/*` rate on the API with a filter query.

### 2.4 Telemetry that exists in the client

`RtClientHop` = `client_received`, `client_applied`, `client_rendered` (`realtime-telemetry.ts:79`). Clock: each server ping carries the pod's `now_ms`; the client takes `receive - now_ms` and keeps the MIN over a window as the offset (`:767-783`), so corrected latencies are understated by about one one-way network delay. `ingestToAppliedRows` takes `ingest_ms` on tape rows, subtracts the offset, skips hidden tabs (`:796-806`). Reports are rate limited per IP while the budget is per tab (September F11); 7-day outcomes: accepted 69,735, `rejected_rate` 92, `rejected_schema` 1.

## 3. End-to-end latency

### 3.1 Timestamps that exist at each of the 8 hops

| # | Hop (brief) | Timestamp / metric today | Clock | Uncertainty | 7 d (or stated) result |
|---|---|---|---|---|---|
| 1 | Provider event observed | tape row `ingest_ms` (indexer took the tx off the provider stream); `block_time` (1 s, Clock sysvar) | indexer pod wall clock; chain clock | `block_time` biased up 0 to 1 s (mean 0.5 s) | `rt_tape_chain_to_publish_seconds` p50 0.67 s, p95 1.37 s |
| 2 | Indexer begins/completes | `ingest_ms` to publish stamp `pub_ms` | one indexer pod, no skew | sub-ms bottom bucket | `rt_tape_ingest_to_publish_seconds` p50 1.8 ms, p95 19.9 ms |
| 3 | Persistence complete | not stamped on live frames. Live tape is published before or independent of the ClickHouse insert; persistence is tracked by separate insert-age metrics | n/a | n/a | none per frame |
| 4 | Redis publish begins/completes | `pub_ms` stamp on the envelope; `rt_publish_roundtrip_seconds{channel}` for one pipelined PUBLISH batch | indexer pod | batch granularity | not pulled (stream 06) |
| 5 | ws server receives | `rt_hop_latency_seconds{hop="ws_received"}` = ws pod now minus `pub_ms` | indexer clock vs ws pod clock (both NTP) | cross-node skew, 5 ms bottom bucket | p50 11 to 21 ms, p95 28 to 48 ms (24 h) |
| 6 | Frame sent to socket | `rt_hop_latency_seconds{hop="ws_sent"}`; `rt_ws_queue_wait_seconds`; `rt_ws_socket_write_seconds`; `ws_structural_delivery_latency_seconds` | ws pod | `ws_sent` includes queueing behind other frames | `ws_sent` p50 4 to 25 ms, p95 43 to 54 ms; queue wait p99 92.8 ms; socket write p99 4.95 ms; structural delivery p95 59.9 ms |
| 7 | Browser receives and applies | `rt_client_latency_seconds{hop=client_received|client_applied}` with the ping-derived offset; `rt_client_ingest_to_applied_seconds` for tape rows | browser `Date.now()` minus offset | offset is MIN of a window and contains one network leg; browser clocks drift; hidden tabs excluded for ingest-to-applied only | `client_received` p50 80 ms, p95 2.88 s; `client_applied` (from receive) p50 3.3 ms, p95 26.7 ms; ingest-to-applied p50 51 ms, p95 2.76 s |
| 8 | UI displays the new state | `client_rendered` = next `requestAnimationFrame` after receive, sampled | browser `performance.now()` | rAF is a proxy for paint; it is not a compositor timestamp | p50 9.0 ms, p95 47.5 ms (from receive) |

Board plane has its own per-frame trace: `diag` frames carry `pub_ms`, `relay_rx_ms`, `relay_applied_ms`, `ws_send_ms` (`pulse_route.rs:42-48`, budget 8 diag sessions per pod); `ws_pulse_stage_seconds` p99 (24 h): `redis_hop` 86 ms, `fanout` 0.5 ms, `deflate` 1.0 ms, `delivery` 5.0 ms, browser `apply_tick` 3.9 ms, `apply_snapshot` 2.5 ms, `parse` 2.7 ms.

### 3.2 What the data says

- Server-side, publish to socket write is well under 100 ms at p95 and the Redis hop is about 86 ms at p99 (board). The server is not where seconds appear.
- Chain to screen for a tape row is about 0.67 s (block-time quantisation) + 2 ms (indexer) + ~20 ms (ws) at the median; the dominant median term is the chain clock itself, not our pipeline.
- The p95 of 2.76 to 2.88 s at the browser is 60 times the server p95. Candidates: browser main thread busy when the message arrives (the measurement is taken in `onmessage`, so long tasks before the handler count), mobile/NAT network, throttled background tabs that were not excluded from `client_received` (only ingest-to-applied excludes hidden tabs), and the min-offset estimator (a window with no quiet sample overstates). [Hypothesis] Settle by splitting `rt_client_latency_seconds{hop=client_received}` by `rt_client_delivery_class_total` class and by network type (`rt_client_network_type_total`), which already exist as series.
- The September standard ("detect immediately") is only partly met for latency: there is no alert on browser p95 here.
- The canary (`k8s/frankfurt/apps/st-rt-canary.yaml`) measures a different thing: an in-cluster `ws://` session (bypasses Cloudflare), `enc=msgpack` (no deflate), 10 tokens rotated hourly, and a loss oracle that re-fetches each window over REST and diffs it. 7 d: 8,399,713 rows checked, 2,834 missing (0.034%); checks `complete` 383,363, `truncated` 14,869 (3.9% of checks could not see their whole window), `skipped` 2,007, `error` 706, `missing` 265. It cannot see: Cloudflare, browser, deflate, fan-out through the other pod, any unsequenced class.
- Clock synchronisation: server-to-server comparisons rely on cluster NTP; browser comparisons use the min-sample offset. Treat any single-digit-millisecond statement as below the measurement floor.

## 4. Phase 5 alternative delivery models, evaluated on these facts

### 4.1 Which frame classes may be coalesced, sampled or replaced, and which never

| Class | Examples | Coalesce / sample / replace by newer? | Basis |
|---|---|---|---|
| Replaceable state (latest wins per key) | `price_update`, token stats, `discover_top` (full or diff), bot watch card, fee/blockhash/tip, balances as absolute values | Yes: coalesce to 100 ms already; may be sampled lower for hidden tabs (already skipped) | `PACEABLE_PULSE_KINDS`; 5.55 M conflations in 7 d with no correctness report |
| Cosmetic enrichment | `metadata_update` | Yes, and it is the biggest count on the main socket (307/s); candidate for a slower cadence or board-only carriage | `rt_events_total ws_sent` |
| Board membership/order | `/pulse` ticks | May be coalesced only into a larger tick that still chains (`tick = cursor+1`); never dropped; snapshot replaces | `pulse_route.rs` contract |
| Live candle | `live_bars`, `bar_patch`, `bar_reset` | May supersede only by a newer frame in the same `(epoch, bar_seq)` chain so the skip is visible; never sampled without the counter | `manager.rs:1200-1214` |
| Tape | `trades`, `terminal_trade`, `pool_trades`, retractions | NEVER coalesced, sampled, reordered or dropped; on overflow, refetch (already: ordered class, 512 cap, mint `refresh`) | `manager.rs:347-354` |
| Marks, `dev_tokens`, callouts | | Never superseded; deltas by id; need a counter before they can be called safe | PA-08-02 |
| Per-user facts | fills, order lifecycle, bot lifecycle, balances as events | NEVER coalesced or dropped; numbered; lane clears only with a `user_resync` | `useq` |
| Control | `status`, `refresh`, `resync`, `user_resync`, restart notices, `subscribed`/`unsubscribed`/`room_rejected` ACKs | Never superseded by data; a newer same-kind control may replace an older (a later `status` is the verdict) | `manager.rs:1102-1112` |

### 4.2 Models against the facts

| Model | Fit | Notes |
|---|---|---|
| Full snapshots plus incremental deltas | Already the board plane's contract; correct for the board. For rooms the missing piece is a shared watermark between the HTTP snapshot and the WS stream so a client can prove it continues the snapshot without a rehydrate | Cheap to add: include the room `seq`/`bar_seq`/`holder_seq` high-water marks in `/snapshot`, `/candles`, `/holders` responses; not verified whether they already do (the FE code that reconciles them was not traced) |
| Periodic coalescing of fast market state | Already in place at 100 ms for state and 250 ms in the indexer; leaves headroom to go to 250 ms for hidden or off-viewport mints. Do not extend it to anything in the NEVER rows above | |
| Separate delivery classes (critical events versus replaceable prices) | Already implemented inside one socket (reliable/ordered/latest, control lane). The remaining gap is unnumbered ordered classes (PA-08-02) | One socket is the right answer at this scale; a second socket buys nothing measured |
| Per-user versus shared-room subscriptions | Rooms are shared by mint; each pod receives every room's frames regardless of watchers (fan-out), delivering 8.7% of what it decodes. Per-user subscription multiplies publishing and is the wrong direction. The right split is to publish only the rooms a pod has watchers for | Needs the pod's interest set at the publisher: the `room:interest` message already tells the indexer which pod holds which mint, so publisher-side routing (per-pod channels or Redis sharded pub/sub per mint bucket) is a small step, but Redis cluster/sharded features are a stream 06 decision |
| Shared state publisher versus per-connection processing | Already shared: one decode per frame per pod, serialize and deflate once, per-session work is `try_send`. The shared board relay (one slot per session) is the strongest example | |
| Regional ws fan-out | Not justified by any measurement here: server-side p95 is under 55 ms and the tail is client-side or network. Region only after the browser/network split in 3.2 shows network RTT dominates; a region adds a Redis (or relay) hop per region and multiplies the full-firehose ingress per pod (PA-08-10) | |
| Recovery from snapshots plus sequence-numbered deltas | The pattern to extend to rooms: `bar_seq` is already that. Apply the same to `marks_patch`, `dev_tokens`, callouts and `terminal_trade`; add epoch to `RoomSeqTracker`; add a client gap anomaly to `useq`. Then Redis loss of any frame is both detectable and repairable | The `/pulse` ring (15 s) is the model for how big a replay window needs to be |

Net: no new delivery architecture is indicated by the measurements. The work is (a) closing the unnumbered classes, (b) cutting the per-pod firehose ingress before adding pods or regions, (c) splitting browser latency into causes, and (d) explaining the reap rate.

## 5. Findings table

| ID | Severity | Status | One line | Evidence |
|---|---|---|---|---|
| PA-08-01 | P3 | Open | `/ws` decode, inflate and listener dispatch run on the main thread; only `/pulse` is in a Worker | `ws.ts:2902-2940`; `pulse-worker.ts` @ `96fd1238a` |
| PA-08-02 | P1 | Open | Frame classes with no counter (`marks_patch`, `dev_tokens`, `callout`, `terminal_trade`, `status`/`refresh`) and client-side `useq` gap acceptance: a loss before the ws pod is undetectable; Redis pub/sub has no replay | `manager.rs:1309-1330`; `rooms.rs:2521`; `RealtimeRoomFramesUnsequenced` firing 18:05Z; `ws-useq.ts:75-81` (Sept F14) |
| PA-08-03 | P2 | Open | 10,558 structural frames evicted from the 4,096-key session backlog in 7 d (one burst, 2026-10-24); eviction is a real loss repaired by a coarse resync | `ws_frames_dropped_total{class=structural,path=evict_latest}` 7 d; `manager.rs:287` |
| PA-08-04 | P2 | Open | 36% of `/ws` sessions end by server reap (6,087 of 16,654 in 7 d), median lifetime 112 s, steady, cause unknown | `ws_session_end_total`, `ws_session_lifetime_seconds` 7 d; `manager.rs:2761` |
| PA-08-05 | P3 | Open | `RealtimeRoomFramesUndeliverable{kicked}` counts cap-gated skips as `kicked`; 3 to 20/s while only 1 real kick in 7 d | `manager.rs:6126-6140, 6247-6258`; evidence file |
| PA-08-06 | P2 | Open | A global `loss` refresh makes every terminal refetch everything and has no scope or rate cap; alert not reproducible in prod series (loss = 0 in 24 h; staging 1,858) | `resync.rs:921-977`; `consistency-alerts.yaml:237` |
| PA-08-07 | P2 | Mitigated | Room cap pinned (2,029 of 2,000), 430k evictions/7 d, `room_evicted` over-counts; per-session cap 5 with no rejections; F1b/F2 fixed by `room:interest` and viewer keys | `rooms.rs:2336, 6788`; `room_interest.rs`; metrics 7 d |
| PA-08-08 | P2 | Unknown | `VITE_WS_CLOSE_POLICY` default off: restart jitter only 1.05 to 1.95 s unless prod sets it; 4009 path exercised on only 5 sessions in 7 d | `ws-reconnect-policy.ts`; `env.ts:354` |
| PA-08-09 | P2 | Open | `/ws` has no total-session cap, no per-IP limit and no explicit inbound message size in `st-ws-server` | `git grep` negative; `ws_route.rs:357` |
| PA-08-10 | P2 | Open | Every ws pod receives and probes all `room:events` (about 1.2k/s per pod) and discards 91% (`no_subscriber`); a 3rd pod adds ingress without reducing it; HPA is CPU on a 300m request | `redis_bridge.rs:1379-1445`; `ws_room_frame_route_total`; `hpa.yaml` |
| PA-08-11 | P2 | Open | Egress per session is large (about 60 to 115 KB/s) and 89% is `pulse` kind; `metadata_update` is the largest frame count (307/s) | `ws_egress_bytes_total`, `rt_events_total` |
| PA-08-12 | P3 | Improved | Client telemetry rejection is small now (92 of 69.8k reports in 7 d), but `trimReport` still deletes anomalies first (Sept F10) | `rt_client_reports_total` |
| PA-08-13 | P2 | Open | Browser tail (p95 2.8 s) is 60x the server tail; the data cannot separate network, browser scheduling and clock error; no alert on browser latency | `rt_client_latency_seconds`, `rt_hop_latency_seconds` |
| PA-08-14 | P3 | Open | Canary is in-cluster, msgpack only, one pod, 10 tokens; 3.9% of its checks truncate; it cannot see Cloudflare, deflate, the other pod, or unsequenced classes | `st-rt-canary.yaml`; `rt_canary_tape_checks_total` |
| PA-08-15 | P2 | Open | `RoomSeqTracker` ignores `epoch`: a recreated room with `seq` above the old watermark reads `ok` (Sept F25 still open on the client) | `room-tape.ts:160-203` @ `96fd1238a` |
| PA-08-16 | P3 | Open | `/pulse`: 930 idle-timeouts and 672 errors against 2,649 connects (7 d); each costs a catch-up | `ws_pulse_session_events_total`, `ws_pulse_catchup_total` |
| PA-08-17 | P3 | Open | `realtime-delivery.md` is stale (says no worker, Phase 1 and 3 pending, lifecycle ring) | `docs/architecture/realtime-delivery.md:100-125` |
| PA-08-18 | P3 | Open | Room snapshot and WS stream share no watermark visible to the client; consistency relies on rehydrate-on-gap | `terminal.md`; `room-tape.ts:208` |

## 6. Details behind selected findings

### PA-08-02 Unnumbered frame classes
The ws tier has done its part: every unnumbered ordered class is parked FIFO and a 512-frame overflow owes a mint `refresh`. What it cannot do is notice a frame that never reached it. Redis pub/sub is at-most-once with no replay; a subscriber disconnect loses everything in flight, and the only counter that notices is `ws_room_seq_gap_total`, which can only see sequenced frames. 7-day Redis resubscribes were 0, so the exposure is latent, not currently realised. Fix direction (not a design choice for the user): number `marks_patch` per room epoch; give `terminal_trade` a global tape counter or fall back to the `(epoch, seq)` pulse identity; make the client raise an anomaly on a `useq` gap.

### PA-08-04 Reap rate
`is_dead` is "no inbound frame in 90 s" (`manager.rs:2761`), and every decoded inbound frame stamps liveness. The server pings on a 30 s cadence (`Duration::from_secs(30)` at `ws_route.rs:3112`; the exact call site was not traced) and the client answers with a pong. A session reaped at 90 s that later wakes receives close 4001 and reconnects at once. The steady rate (127 to 316 per 6 h) with no deploy correlation, plus `io_error` 4,767 (half-open TCP) and `write_timeout` 247, suggests sockets that die silently (mobile, sleeping laptops, NAT) rather than a server fault. [Hypothesis]. To settle: `ws_pong_age_seconds` histogram at reap time and `ws_sessions_by_client` split; Loki "reaped dead WS client" lines with their `session_id` joined to the connect line's user-agent class (no user ids). The consequence that matters is cost, not correctness: each reconnect repeats the room subscribe, `room:interest`, tape rehydrate and `Subscribed` ACK path.

### PA-08-05 `kicked` mislabel
`broadcast_room_frame_for_pool_as` increments `matched` for every session subscribed to the mint (`manager.rs:6122-6124`), then `continue`s without touching `delivered` when `split.pick(caps)` returns `None` (a `marks_patch`, `dev_tokens` or other cap-gated frame for a session that did not advertise the cap, `:6144-6148`). At the end `matched > 0 && delivered == 0` is labelled `kicked` (`:6247-6258`), with a comment asserting every matched session was kicked. Evidence it is not kicks: 1 `slow_consumer` disconnect in 7 d, zero Loki lines matching "slow|frames dropped|kicked|disconnecting" on ws pods in 24 h, `encode_skipped` 0. The production FE advertises all three caps (`ROOM_CLIENT_CAPS`, `terminal-room.ts:386`), so the sessions are other clients (for example the canary, which connects with `client=canary` and a msgpack session). [Inferred]. The alert at `realtime-events-alerts.yaml:764-792` is therefore a false positive for a real class of faults; fix by not counting a capability skip in `matched`.

### PA-08-07 Room coverage
There are three distinct limits, and only the first is a session-level one: 5 rooms per session (`rejected_cap` 0 in 7 d), 2,000 warm rooms in the indexer with a 5,000 viewed ceiling (`rt_rooms_cap`, `rt_rooms_viewed_cap`), and the viewer-key/interest bounds (8,192 mints). At 11 viewer keys and 30 interest mints, the viewed set uses 0.2% of the viewed ceiling and the warm pool is full of unviewed rooms evicted at 61k per day, which is working as designed (LRU among unviewed). The cost of an eviction is a room re-created on the next viewer open (3,889 created in 7 d). The fault signal `room_evicted` (12,837 dropped trades in 7 d) is not attributable to a viewer; `RealtimeRoomsEvictedUnderWatch` (104.7 trades lost in 30 m, firing) should be treated as unproven until the metric excludes rooms with no viewer key at eviction time. `unknown_mint` opens (49,243 in 7 d, 4.4% of opens) get interest but no room until the first trade, which is the "viewer sees nothing for a moment on a token the registry does not know" case.

### PA-08-10 Fan-out ingress
`room_events_loop` is one task per pod that receives every message, runs `probe_room_body` (msgpack header decode), updates the seq tracker, records two metrics and calls `broadcast_room_frame_for_pool_as`, which scans `self.sessions.iter()` for subscribers (`redis_bridge.rs:1379-1445`; `manager.rs:6118`). The scan is O(sessions) per frame. At 26 sessions this is nothing; at 5,000 sessions and 1.2k frames/s it is 6 million `contains` checks per second per pod, on one task. `ws_room_frame_route_total` shows 2,737 of about 3,090 frames per second are `no_subscriber`. CPU today is 0.15 to 0.18 core per pod. [Inferred] the first scaling wall is that single room task (and the same for `pulse:events` and `bots:events:*`), not memory (44 to 53 MB).

## 7. Measurements not available (and the safe way to collect each)

| Gap | Why it matters | Safe collection |
|---|---|---|
| Who or what fired `PulseLossForceRefreshStorm` at 17:50Z | PA-08-06 | Alertmanager/ops `alerts_get` history; `ALERTS{alertname=...}` with `namespace` over 17:40Z to 18:10Z |
| Cause of `server_reaped` | PA-08-04 | `ws_pong_age_seconds` quantiles; Loki "reaped dead WS client" counts per hour; `ws_sessions_by_client` |
| Whether prod sets `VITE_WS_CLOSE_POLICY` and the other `VITE_WS_*` flags | PA-08-08 | read the built bundle's env from the deployed site source map, or `vercel env ls` by someone with access; read-only |
| Browser tail split (network vs main thread vs offset) | PA-08-13 | split existing `rt_client_latency_seconds` by `rt_client_delivery_class_total` and `rt_client_network_type_total`; add a long-task share |
| Persistence completion per live frame (hop 3) | none exists | `st_indexer_ch_last_insert_timestamp_seconds` and `clickhouse:insert_age_seconds` give age per table, not per frame; per-frame needs a stamp (a design change, not a read) |
| Redis publish round trip for `room:events` (hop 4) | | `rt_publish_roundtrip_seconds{channel="room:events"}` quantiles (stream 06 owns) |
| Reconnect storm shape at scale | | A staging load test; not runnable in this read-only audit. Prod has 26 sessions |
| Render count per frame in React | PA-08-01 | browser profile in a real session; not collected |
| `holders`/`window` client gap handling | 1.4 | trace `use-holders`/window consumers; not done |
| 7-day series at finer resolution | | Series here are sampled at 6 h or 12 h steps to keep the evidence compact; re-pull at 5 min for any one panel |

## 8. Unresolved questions

1. Is the `PulseLossForceRefreshStorm` instance that was firing at 17:50Z the production rule, the staging copy, or a cleared window?
2. What are the 6,087 reaped sessions per week?
3. Which clients lack the `marks_patch` cap and produce the `kicked` label?
4. Does the production bundle enable the close-code reconnect policy?
5. What is the real browser-side latency split, excluding hidden tabs, per network type?
6. Do `/snapshot`, `/candles` and `/holders` already return the room's `seq`/`bar_seq`/`holder_seq` high-water marks, and does the FE use them to skip a rehydrate?
7. How many of the 10,558 structural evictions happened on how many sessions (one wedged client or many)?
8. What is the CPU profile of the single room task at 10x sessions?

## 9. Reproducible commands/queries (read-only)

All against `franktrench-production` via MCP `prom_query` unless noted. Expected shapes are in `evidence/08-ws/prom-2026-10-29.md`.

```
sum by (path,class)(increase(ws_frames_dropped_total[7d]))                       # 4 series; structural/evict_latest ~1e4
sum by (cause)(increase(ws_session_end_total[7d]))                                # 12 causes; server_reaped ~6e3
sum by (reason)(increase(ws_forced_disconnects_total[7d]))                        # slow_consumer ~1
histogram_quantile(0.5, sum by (le)(increase(ws_session_lifetime_seconds_bucket[7d])))  # ~112 s
sum by (outcome)(rate(ws_room_frame_route_total[1h]))                             # no_subscriber >> delivered; kicked 3-20/s
sum by (channel)(rate(ws_bus_messages_total[1h]))                                 # room:events, pulse:events ...
histogram_quantile(0.95, sum by (le,hop,event_type)(increase(rt_hop_latency_seconds_bucket[24h])))
histogram_quantile(0.95, sum by (le,hop)(increase(rt_client_latency_seconds_bucket[24h])))
histogram_quantile(0.95, sum by (le)(increase(rt_client_ingest_to_applied_seconds_bucket[7d])))
sum by (result)(increase(rt_canary_tape_rows_total[7d]))                          # checked vs missing
sum by (reason)(increase(rt_events_dropped_total{hop="ingest"}[7d]))              # not_viewed, room_evicted, unknown_mint
sum by (trigger)(increase(st_indexer_room_control_frames_total{namespace="trenchers"}[10m]))
max by (__name__)({__name__=~"rt_rooms_cap|rt_rooms_viewed_cap|rt_room_viewers|rt_interest_mints",namespace="trenchers"})
kubectl --context franktrench-production-admin -n trenchers get hpa,deploy st-ws-server -o wide
kubectl --context franktrench-production-admin -n trenchers get deploy st-ws-server -o jsonpath='{range .spec.template.spec.containers[0].env[*]}{.name}={.value}{"\n"}{end}'
logs_query {namespace="trenchers",pod=~"st-ws-server.*"} |~ "slow|frames dropped|kicked|disconnecting"   # 24h: 0 lines
```

Code anchors to re-read: `crates/st-ws/src/manager.rs` (`ClientMessage` 492, `FrameClass` 336, caps 268-297, `is_paceable` 1072, `reap_dead_clients` 7379, room subscribe 5591, room fan-out 6096-6262), `crates/st-ws-server/src/redis_bridge.rs:1379`, `crates/st-ws-server/src/main.rs:112,192`, `crates/st-ws/src/pulse_relay.rs`, `crates/st-ws-server/src/pulse_route.rs`, `crates/st-indexer/src/terminal/room_interest.rs`, `rooms.rs:2336,2443,6788`, FE `src/lib/ws.ts:2902`, `pulse-plane-client.ts`, `room-tape.ts:160`, `ws-reconnect-policy.ts`, `pulse-feed-health.ts`.
