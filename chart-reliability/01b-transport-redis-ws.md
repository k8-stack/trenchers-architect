# 01b - Transport audit: indexer -> Redis -> st-ws-server -> browser

Date 2026-10-31. Read-only audit. Backend: `st-wt-chart-reliability` (origin/main 25a5fc2605). FE: `fe-wt-chart-lag` (55c958880).
Labels: CODE (read in source), MEASURED (prod Prometheus `franktrench-production`, 24 h to 2026-10-31 ~08:00Z, or cited doc), INFERRED, UNKNOWN.
Paths: `B/` = `st-wt-chart-reliability/crates/`, `F/` = `fe-wt-chart-lag/src/`.
Prior art not re-derived: `architect/ws/live-terminal-reliability-plan.md` (G1-G4, "transport is lossless", W1-W5), `architect/redesign/FINDINGS.md` (F-112 first frame, F-189 user_resync flood, T48), `architect/candles/latency/REPORT.md` (hop latency), `architect/chart-reliability/00-README.md` (the 1S reset symptom: `older_bucket` 45, `reconnect` 1, `seq_gap` 1 in one session).

## 0. Verdict in six lines

1. The transport is clean at the frame level (MEASURED): `room_bar` produced = published = 33.24 M/24 h, zero publish/egress drops, `ws_frames_dropped_total` 0 on every path, `ws_room_frames_total{gap}` 0, p99 ws hop 25 ms. The 1S "reset every 8-30 s" is NOT caused by lost frames; `seq_gap` was 1 of 47 resets in the README session.
2. What the transport does do to a healthy chart: **579 `stale_close` socket kills per 24 h against 864 opens** (MEASURED, 12 live sessions). Each is a client-initiated reconnect, which arms a `reconnect` seq-proof and, if no frame proves continuity within 5 s, a screen read. This is the largest transport-level reset source I found (D1).
3. Two silent-loss windows exist by design and are repaired only by a client reset: a slow session's parked `live_bars` is superseded (D3), and a hidden tab is sent nothing (D4). Both surface as `bar_seq` gap -> `seq_gap` reset (KEEP, immediate).
4. There is **no server-side continuity check for `bar_seq`** (relay tracker reads only `seq`), and the browser's chart-reset reasons are never reported to Prometheus (D5, D6). So "did frame X reach the chart" cannot be proven from metrics today (section 5).
5. A room restart/recreate changes `epoch`; every open chart then does a KEEP reset. Rate = indexer restarts + room teardowns of viewed rooms (17 `4009` closes/24 h is the ws-pod side).
6. Several counters mislabel: `ws_room_frame_route_total{kicked}` 733 k/24 h with zero actual kicks (D7); `rt_events_dropped_total{room_stats,lagged}` 866 k is a missed-event count, not frames (D8).

## 1. Publish path (indexer side)

### 1.1 Channel and envelope
- One Redis **Pub/Sub** channel `room:events` (not a Stream; no replay, no history). CODE `B/st-common/src/room_contract.rs:28`. Pub/Sub, so a subscriber reconnect always loses what was published meanwhile (stated in `B/st-ws-server/src/redis_bridge.rs:1384-1391`).
- Envelope `<route>|<msgpack map>`; route = mint, or `*` (`GLOBAL_ROUTE`) for every-session frames. CODE `room_contract.rs:9-22`. Body is `rmp_serde::to_vec_named(RoomFrame + pub_ms)` - `pub_ms` is a top-level key stamped immediately before PUBLISH. CODE `B/st-indexer/src/fanout/room_bridge.rs` (`StampedRoomFrame`, `wire_room_frame_at`).
- Control side channel `room:interest` (ws edge -> indexer, JSON `{action, mint, pod, session, refresh}`), `B/st-common/src/room_interest.rs:38`. Viewer key = (pod, session), TTL `INTEREST_TTL_SECS`=600 (`B/st-indexer/src/terminal/interest.rs:19`); ws pod re-publishes held rooms every 120 s (`manager.rs:107`) and re-registers all held rooms within seconds of an indexer `epoch` announce (`room_reregister.rs`, announce every 5 s, `rooms.rs:2767`).

### 1.2 Frame kinds and sequencing (CODE `B/st-indexer/src/terminal/rooms.rs:2367-2768`)
| kind | counter | notes |
|---|---|---|
| `trades`, `stats`, `cohorts`, `trades_retracted`, legacy `bar` | room `seq`, contiguous, per `RoomState`, stamped in `drain_frames_with` (`rooms.rs:5033-5034`, `5069`, `5090`) | **no epoch on this counter**; restarts at 1 for a new room instance |
| `live_bars`, `bar_reset`, `bar_patch` | `(epoch, bar_seq)`, one counter across the three, `room_bars.rs:1902-1939`; `epoch = next_room_epoch()` (boot ms, strictly increasing, `room_bars.rs:432`) | outside `seq` on purpose (`rooms.rs:2443`) |
| `holders` | `holder_seq` | own slot |
| `holders_window`/`traders_window` | `window_seq` | own slot |
| `marks_patch`, `dev_tokens`, `callout` | none (`marks_patch` has `epoch`) | FIFO "ordered" stream in ws; lost-patch recovery by `owed_marks` (`rooms.rs:5246-5290`) |
| `status`, `refresh`, `epoch` | none (refresh has `watermark_slot`+`epoch`=process boot ms) | out of band; `epoch` frame never forwarded to browsers |
- One `live_bars` frame carries **all 14 resolutions' changed bars** plus `finals` plus `complete_to` (`room_bars.rs:50`). `bar_reset` is rate-limited to 1 per room per 2 s (`room_bars.rs:779`).
- **Heartbeat**: a *viewed* room (`interest.is_viewing(mint)`, `rooms.rs:5472-5477`) emits an empty `live_bars` at least every 1 s once `complete_to` is known (`room_bars.rs:499`, `1926-1931`). An unviewed room emits none. CODE.

### 1.3 Batching / conflation / drop on the indexer
- Per-room actor: mailbox `ROOM_INPUT_CAP`=1024 (`rooms.rs:5392`, drop-newest; a refused tape input becomes a `bar_reset{mailbox_drop}`, `rooms.rs:5213`); residual tick 250 ms (`DEFAULT_COALESCE_MS`, `rooms.rs:5442`) plus **instant flush** when mailbox empties (`rooms.rs:5900-5912`). So one frame set per trade burst, not a fixed clock. CODE.
- Trades: `trades_per_frame`=25, up to 8 frames per drain, beyond that oldest rows dropped and `dropped_n` set on the first frame (`rooms.rs:5480-5487`, `4925-4960`). MEASURED `dropped_n` verdict 0/24 h.
- Single egress `mpsc` `ROOM_EGRESS_CAP`=8192, `try_send` drop-newest, counted `egress_full` (`rooms.rs:6107-6112`); dropped `bar_reset`/`bar_patch` are re-queued (`redeliver_dropped`, `rooms.rs:5246`). MEASURED `egress_full` 0 on every kind.
- Bridge: batches up to 256 frames per pipelined PUBLISH (`room_bridge.rs` `MAX_BATCH`), leader-fenced (`LivePublishFence`); on `publish_failed`/`lock_vacant`/`fenced` it counts a drop and hands frames back to `resync`/`pool_rooms` (`room_bridge.rs` match on verdict). MEASURED all 0.
- In-process `frames_task` broadcast (`ROOM_FRAME_CAP`=256, `rooms.rs:5438`) is not on the Redis path.
- Room caps / eviction: pool cap `DEFAULT_MAX_ROOMS` (prewarm), viewed headroom `DEFAULT_MAX_VIEWED_ROOMS`=5000 (`rooms.rs:2089`); `plan_eviction` is LRU over `viewers==0 && !protected` (`rooms.rs:2335-2352`); viewed teardown publishes a mint `refresh{loss}` (`rooms.rs:7005-7008`). MEASURED `room_trades` ingest drop `room_evicted` 1,512/24 h, `not_viewed` 2.37 M/24 h (by design, no viewer). Per-session cap: 5 rooms, `manager.rs:29`, ack `room_rejected` on overflow (`manager.rs:5605-5650`).

## 2. Relay (st-ws-server) and session delivery

### 2.1 Subscribe loop
- One Redis subscription per ws pod to `room:events`; **every pod receives every room's frames** (HPA min 2 max 3, `k8s/frankfurt/apps/st-ws-server.yaml`), forwards the whole envelope to sessions subscribed to the mint. CODE `redis_bridge.rs:1375-1495`. MEASURED fan-in: `room_bar` ws_received 66.9 M vs published 33.2 M (two pods), ws_sent 2.84 M.
- Redis reconnect: `connect_channel` with backoff `RECONNECT_MIN..`, tracker hoisted so the post-reconnect gap is visible (`redis_bridge.rs:1384-1400`).
- Relay continuity tracker `RoomSeqTracker` is keyed by mint and reads only `seq` (`redis_bridge.rs:1636-1665`). `live_bars`/`bar_reset`/`bar_patch`/`holders` carry no `seq`, so they count `unsequenced` (MEASURED 62.1 M/24 h vs 139.7 M `ok`). **`bar_seq`/`epoch` continuity is not checked anywhere server-side** (D5).
- Verdicts MEASURED 24 h: `ok` 139.7 M, `gap` 0, `dup` 164, `reset` 8,903 (room restarts/recreates seen at the relay), `dropped_n` 0.

### 2.2 Per-session queueing (CODE `manager.rs`)
- Per-session `mpsc` of `CLIENT_BUFFER_SIZE`=256 (`st-ws-server/src/main.rs:113`). `send_or_backlog_tagged` (`manager.rs:4274`): try_send while backlog is empty; on `Full` park.
- Classes (`ordered_room_stream`, `room_backlog_scope`, `manager.rs:1181-1330`):
  - **Ordered FIFO** (never superseded, cap `ORDERED_STREAM_MAX`=512 per stream): `trades`, `stats`, `cohorts`, legacy `bar`, `pool_trades`, `marks_patch`, `dev_tokens`, `callout`. Overflow drops that stream's parked frames and owes one mint `refresh` (`ws_frames_dropped_total{overflow_resync}`).
  - **Keep-latest per slot**: `live_bars`+`bar_reset`+`bar_patch` share slot `<mint>|bars`; `holders`, `status`, `refresh`, `trades_retracted`, windows each have own slot. A newer frame in a slot **replaces** the parked one (`record_ws_frame_conflated("room")`, `manager.rs:4331-4343`... main non-paced path `4491-4503`). Room kinds are never paced (`is_paceable`, `manager.rs:1074-1087`).
  - Total keys cap `LATEST_BACKLOG_MAX_KEYS`=4096, eviction counted `evict_latest` and may kick (`manager.rs:4560-4660`).
- Slow consumer: kick (close 4008) after an eviction streak past grace (`on_frame_dropped`, `manager.rs:4015-4046`; client ladder 10-60 s only if `VITE_WS_CLOSE_POLICY`). MEASURED: zero `ws_frames_dropped_total`, no 4008 closes in the client close table.
- Conflation MEASURED 24 h: `ws_frames_conflated_total{room}` **9**, `{pulse}` 468,800, `{event}` 2,917; `rt_events_dropped_total{ws_sent,reason=conflated}` `room_bar` 2, `room_cohorts` 3. So D3 below is real in code but rare in prod.
- Encodings: msgpack / msgpack+deflate shared `Arc` per broadcast, JSON text twin built lazily (`manager.rs:6128-6150`). Capability split: `bar_patch`/`marks_patch`/`dev_tokens`/window frames only to sessions that sent `caps` in `subscribe_room`; `bar_reset{patch_follows}` becomes an empty `bar_patch` with the same `bar_seq` for capable sessions (`RoomCapSplit`, `manager.rs:2125-2237`).
- Hidden tab: with `WS_VISIBILITY_PROTOCOL=1` (prod manifest line 253; MEASURED `ws_sessions_hidden` 5+2 of 12 sessions, so the prod FE sends `set_visibility`; this resolves the UNKNOWN in `architect/candles/REPORT.md` F9) every `Latest`/`Ordered` frame - **including room `status`/`refresh` and `live_bars`** - is neither sent nor parked (`manager.rs:4301-4313`). On return the server owes a pulse `resync` only if something was suppressed (`manager.rs:5814-5827`).
- Liveness: server ping every 30 s (`spawn_heartbeat_loop`, `manager.rs:7542-7567`), reap if no inbound frame for 90 s (`is_dead`, `manager.rs:2761`) -> close 4001. `Resume` message is accepted and ignored (`manager.rs:5831`): **there is no server resume**; a reconnect may land on a different pod with no shared session state.

## 3. Subscription lifecycle and what a client receives

### 3.1 Subscribe / unsubscribe (CODE)
- FE: `useTerminalRoom` -> `wsClient.acquireRoom(mint)` refcounted lease; first lease sends `subscribe_room{mint, caps}`, last release sends `unsubscribe_room` (`F/lib/ws.ts:2233-2296`, `F/hooks/use-terminal-room.ts:99`). `use-table-window.ts:287` also acquires a lease.
- Server: accept (<5 rooms) -> insert `subscribed_rooms`, start T48 watch, publish `room:interest{subscribe}`, ack `subscribed room:<mint>` (`manager.rs:5646-5703`). Unsubscribe removes room, caps, publishes `unsubscribe` (`manager.rs:5706-5718`).
- **The server sends NO snapshot or catch-up on subscribe**; only the ack. State comes from REST (`/terminal/{mint}/open`, `/candles`, `/trades`, `/snapshot`) and from the room's next frames. A joining client lands mid-stream: first `live_bars` primes the cursor (`first`), the tape tracker primes on first sequenced frame.
- A room created for a viewer starts empty (no history); first heartbeat arrives in <=1 s once `complete_to` is known (MEASURED in plan: 0.04 s p50 `room_bar`; first trade is market-bound). Room frames before the msgpack decoder is ready, or with zero `roomListeners`, are dropped by the FE (`ws.ts:3065`, `decodeRoomFrame` `no_decoder`, `ws.ts:2538`): harmless because the REST hydrate follows, but there is no counter of "frames dropped before decoder" (minor).

### 3.2 Token switching with frames in flight
- Old room's frames still arrive until the ack of `unsubscribe` is processed; each listener filters `m !== mint` and returns `WS_IGNORED` (every `onRoomFrame` consumer, section 4). No cross-mint contamination found: datafeed series are keyed by `identity.mint` (`trenchers-datafeed.ts:10859`); `use-trades` closure writes into its own `queryKey` and flushes on cleanup (`use-trades.ts:668-690`). CODE. Non-issue.
- Server side a parked-in-backlog frame of an unsubscribed room can survive (the backlog is not cleared on unsubscribe); T48 guards the first-frame stat with `parked_ms < subscribed_ms` (`manager.rs:3980-3995`). Frames for an unsubscribed mint that were already in the session channel are written to the socket and ignored by the FE filter. Harmless.

### 3.3 Reconnect / backoff / dead-connection detection (client)
- Backoff: legacy ladder 1.5 s doubling to 15 s cap, x[0.7,1.3] jitter (`F/lib/ws-reconnect-policy.ts:70-92`). The code-aware policy (4009 jitter 0-5 s, 4008 10-60 s, ladder resets only after 30 s stable) is behind `VITE_WS_CLOSE_POLICY` (default 0, `env.ts:354`; prod value UNKNOWN).
- On open the client replays every sub it holds, including `subscribe_room` with caps (`ws.ts:2796-2880`). No cursor is sent (server ignores `resume`).
- Dead-socket detection: `closeIfStale` every 2 s (adaptive) / 10 s: silence > `max(12 s, 4 x largest gap in last 120 s)` when visible with >=30 samples, else 45 s (`F/lib/ws-stale.ts:25-80`, `ws.ts:3361-3385`). Any frame, including 30 s pings, counts as life. Connect timeout 10 s (`ws.ts:1430`). On tab return the fixed 45 s rule is re-run and `notifyResume("wake")` fires only if silence > 35 s (`ws.ts:3455-3475`, `1458`).
- MEASURED 24 h client lifecycle (`rt_client_connection_total`): open 864, reconnect_scheduled 949, **stale_close 579**, close 1006: 787, 4009: 17, 4001: 12, handshake_timeout 102, offline/online 41, visibility_revive 25. Only 12 sessions live now, so this is high churn per user.
- Background tab: server sends nothing (2.2); the FE's own hidden handling defers repairs (`serverReset.canRepaint` requires `!document.hidden`, `trenchers-datafeed.ts:8970`; `use-trades` `owedRepair`, `use-trades.ts:552-575`). `setVisibleInterval` skips hidden tabs for liveness polling.

### 3.4 How a healthy socket can deliver stale state (CODE/INFERRED)
1. Hidden tab: server suppresses; on return the bar stream shows a `bar_seq` gap -> `seq_gap` (KEEP reset), or, if the tab was hidden <35 s, silence is below the wake threshold so no `resume` proof is armed - the gap is discovered by the next frame (fine) but a *status/refresh* frame suppressed meanwhile is lost with no repair signal the chart consumes (pulse `resync` is read only by table windows, `use-table-window.ts:278`). INFERRED, low.
2. Room torn down/recreated on the indexer, ws unaware: client sees `epoch` change (bars) / lower `seq` (tape). Detected.
3. Indexer restart: no `live_bars` heartbeat until the new process receives `room:interest` re-registration (<=5 s epoch announce + 250 ms tick + 1 s debounce, `room_reregister.rs:80-94`). The 45 s stale rule does not fire (pings continue). The chart is silent for seconds with a healthy-looking socket; `useTerminalRoomLiveness` calls it `dead` only at 15 s (`F/lib/terminal-room-liveness.ts`), and nothing acts on `dead` except the label. CODE.
4. Redis subscriber reconnect on a ws pod: frames lost silently for the outage (Pub/Sub); detected by the next sequenced frame as gap (tape and bars). `rt_subscriber_connected{room:events}` shows it server-side.
5. `isRoomDataKind` counts the `live_bars` heartbeat as a data frame for liveness, so a room whose trades stalled but which still heartbeats reads "alive" in `getChannelLastDataAt("room", mint)`; the trade-specific stamp (`tradeAt`) separates it only for the idle/live label. This matches the README's "Trades tab frozen on five rows while header stats moved" and is a UI-only blind spot (D9).

## 4. Delivery guarantees

| question | answer |
|---|---|
| Can a client miss a frame without detecting it? | **Tape/stats/cohorts/retracted**: no - `seq` gaps detected (`room-tape.ts:176-205`) except the epoch-less restart collision below. **Bars**: no for `live_bars`/`bar_reset`/`bar_patch` (cursor `(epoch,bar_seq)`, `F/lib/tradingview/server-live-bar.ts:101-131`). **Undetectable**: `marks_patch` (no counter; relies on `owed_marks` and the egress/bridge hand-back, `rooms.rs:5246-5290`), `dev_tokens`, `status`, `refresh` (superseded in own slot - safe because newest wins; suppressed while hidden - not safe), `callout` (`callout_seq` per callout). Trailing loss of the LAST frame of a burst on a quiet mint is undetected until the next frame; heartbeat (1 s) bounds that for bars only. |
| Duplicate? | Yes, bounded: relay `dup` 164/24 h; FE drops `seq == last` as `stale` (`room-tape.ts:197`) and `bar_seq == last` as `duplicate` (`server-live-bar.ts:121`). Two bar listeners get the same frame twice by design. Marks arrive twice (pulse `terminal_trade` + room `marks_patch`) and are de-duplicated by pending-mark identity (`tradingview-chart.tsx:2290-2297`). |
| Out of order? | Not on Pub/Sub or in the relay. In the ws backlog, ordered streams drain FIFO; keep-latest keys are re-queued last-update-first (`manager.rs:4500-4520`). A lower seq is treated as restart, not reorder (`room-tape.ts:198-201`, `server-live-bar.ts:122`). Cross-slot ordering: `live_bars` (slot `mint|bars`) and `trades`/`stats` (ordered stream) are separate queues, so on a backlogged session a bar frame can reach the socket before an older `trades` frame; the chart does not require cross-kind order. INFERRED, no defect. |

### 4.1 What the chart does on seq_gap / seq_restart / epoch (CODE)
- `LiveBarSequence.observe` returns `gap` (>last+1), `restart` (<last), `epoch` (epoch changed), `duplicate`, `first`, `unsequenced`; `resetForSeqVerdict` maps gap/restart/epoch to `seq_gap`/`seq_restart`/`epoch` (`server-live-bar.ts:101-143`). All three are KEEP reasons: immediate, take any owed 5-minute patch batch with them, read from `-Infinity` (whole window) (`reset-policy.ts:15-24`, `scheduleServerReset` `trenchers-datafeed.ts:9457-9485`).
- Rate limiter: coalesce delay 1 s, **at most one reload per series per 5 s** (`SERVER_BAR_RESET_DELAY_MS`/`MIN_GAP_MS`, `server-live-bar.ts:252-262`), plus the series governor (`createSeriesResetGovernor`, datafeed `:3230`) and pointer-quiet hold; a read that finds nothing different does not start the gap. A read that differs triggers `resetData()`.
- So the maximum frequency of transport-triggered resets is bounded by 1 per 5 s per series, and the TRUE frequency equals the loss/restart event rate: (a) socket reconnects (579/24 h stale_close + 17 4009 + 12 4001 + 787 1006 closes, each followed by `awaitSeqProof("reconnect")`, `datafeed:10822-10850`; proof frame within 5 s of `ok`/`duplicate` avoids the read), (b) hidden-tab returns, (c) slow-session supersession (9/24 h), (d) epoch changes (indexer restart/room recreate).
- Reconnect proof gap: `awaitSeqProof` primes only when the socket status goes `open` after the first open; a **new `LiveBarSequence` is created per `subscribeBars`**, so any TV re-subscribe (resolution change, `resetData`) starts at `first` with no continuity proof for the window between the old listener's removal and the new one. Cost is already covered by the rebuild's own read. INFERRED, no defect.

### 4.2 Tape (use-trades) on gap/reset
`needsRehydrate`: `gap`, `reset`, or `dropped_n>0` -> debounced forward fill from the tape cursor (`room-tape.ts:208-211`, `use-trades.ts:552-575`); hidden -> owed to return. MEASURED client `room_trades seq_gap` 29/24 h, `reset` 0.
Edge: the tape tracker has no epoch. If the old instance's last seq was N and the new instance emits seq 1..: `seq==last` (N==1) is dropped as duplicate with no rehydrate (`room-tape.ts:197`); if new seq lands on `last+1` it is accepted as `ok`. Probability low (needs a quiet room with last==1 or a coincident count). F25 end-to-end remained UNVERIFIED in the 10-02 plan; I did not run the test (read-only).

## 5. Frontend listeners on the room channel (item 4)

Every `wsClient.onRoomFrame` callback runs for **every frame of every subscribed room** (`ws.ts:2609-2612`; filter is inside each listener), serially on the main thread inside `deliverRoomFrame`. Listeners on the terminal page:

| # | Listener (file:line) | Kinds acted on | Per-frame work |
|---|---|---|---|
| 1 | `useTerminalRoom` tap -> `useTerminalFastPaint.onRoomFrame` (`use-terminal-room.ts:100`, `use-terminal-fast-paint.ts:92`) | `status` (announce), `refresh` mint (RefreshThrottle, 2 s), `stats` (`setQueryData` token view + `recordRoomStatsPrice`), `cohorts` (`setQueryData`), `trades_retracted` (ingest + invalidate token view); `track` list empty so no setState | one React-Query write per stats/cohorts frame |
| 2 | `use-trades` (`use-trades.ts:573`) | all sequenced kinds feed `RoomSeqTracker`; `trades` rows -> buffer -> tape flush; `trades_retracted` -> cache patch | tape buffer + scheduled flush; gap -> REST fill |
| 3 | `use-holder-deltas` (`use-holder-deltas.ts:558`) | `holders` (own `holder_seq` cursor) | batches into holders cache |
| 4 | `use-terminal-dev-tokens` (`:123`) | `dev_tokens` | local state |
| 5 | `use-table-window` x2 (holders, traders) (`:250`) | `holders_window`/`traders_window`, mint `refresh` | window sync; also `acquireRoom` lease |
| 6 | `tradingview-chart` revival (`tradingview-chart.tsx:1544`) | first `live_bars` with bars after a failed first history -> `resetChartData` once per mint | one-shot reset |
| 7 | `tradingview-chart` marks (`:2247`) | `marks_patch` | pending marks + TV marks refresh |
| 8 | **datafeed `subscribeBars` (one per TV series)** (`trenchers-datafeed.ts:10858`) | `live_bars`, `bar_reset`, `bar_patch`; own `LiveBarSequence` per series | draw bars, `finals` -> `applyRoomFinal`, scheduleServerReset |
| 9 | `useGlobalRefresh` -> `onGlobalRefresh` (`use-global-refresh.ts:40`) | global `refresh` on `*` route | candle cache invalidation + chart reload |

Parallel non-room live paths for the same data (duplicate delivery of the same trades/prices): pulse `terminal_trade` consumers `onEventOfType("pulse_event")` in the datafeed fold (`datafeed:10036`, held until a room bar covers it, falls back to fold after `BAR_FRAME_SILENCE_MS`), `tradingview-chart.tsx:2170`, `use-holders.ts:217`, `use-top-traders.ts:124`, `use-token-view.ts:189/514`. Two datafeed listeners exist whenever TV holds two series for the mint (main + any study/quote) and each does its own resets, so one lost frame can schedule one KEEP reset per series (coalesced per series only). UNKNOWN: how many concurrent `subscribeBars` the production chart holds (`window.__chartServerBars()` would show).

## 6. Observability: what exists and what is missing

### 6.1 Exists
Server: `rt_events_total{hop=produced|published|ws_received|ws_sent,event_type}`; `rt_events_dropped_total{hop,event_type,reason}`; `rt_hop_latency_seconds{hop,event_type}` from the `pub_ms` stamp (`metrics_realtime.rs:535`); `rt_tape_ingest_to_publish_seconds`, `rt_tape_chain_to_publish_seconds` per tape row; `rt_publish_roundtrip_seconds`; `rt_room_egress_depth`; `rt_ws_queue_wait_seconds`, `rt_ws_socket_write_seconds`; `ws_room_frames_total{verdict}`, `ws_room_seq_gap_total`, `ws_room_frame_route_total{outcome}`, `ws_frames_conflated_total{path}`, `ws_frames_dropped_total{path,class}`; T48 `ws_subscribe_outcome_total`, `ws_subscribe_to_first_frame_seconds`; `rt_subscriber_connected/last_message`; `rt_room_*` lifecycle (`rt_rooms_created/evicted`, `rt_room_viewers`, `rt_room_interest_received_total`). Logs: "room bridge alive" every 2000 frames, "room events forwarding", WARN throttled per client on drop.
Client (`POST /telemetry/realtime`, `metrics_realtime.rs:1440-1960`): `rt_client_events_total{client_received|client_applied|client_rendered}`, `rt_client_latency_seconds{client_received}` (clock-offset corrected from `pub_ms`), `rt_client_ingest_to_applied_seconds` (tape rows only), `rt_client_anomalies_total{event_type,reason}`, `rt_client_connection_total{event,reason}`, `rt_client_stalls_total`, `rt_client_room_silence`, `rt_client_rehydrate_total`, `room_lifecycle` (ack/first-frame/state seconds). In-browser only: `window.__chartServerBars()`, `__rt()`.

### 6.2 Missing to prove "frame X published at t0 reached client at t1" (UNKNOWN today)
- No per-frame identity on the wire except `(epoch, bar_seq)` for bars and `seq` for tape, and no metric or log carries it, so a single frame cannot be traced end to end; only histograms of `client_received - pub_ms` exist (clock-skew limited; report uncertainty exists, `clock_uncertainty`).
- Client telemetry is sampled: `room_bar` client_received 94 k/24 h vs ws_sent 2.84 M (3.3 %), `room_trades` 58 k vs 1.44 M (4 %). Sampling rule UNKNOWN (not read: `F/lib/realtime-telemetry*.ts`). Loss estimates from `ws_sent - client_received` are therefore invalid.
- Chart reset reasons (`seq_gap`, `epoch`, `reconnect`, `older_bucket`...) are only in `window.__chartServerBars()`; no `rt_client_anomalies_total{room_bar,...}` and no Prometheus series (D6). Only `room_trades` anomalies are reported (29 `seq_gap`).
- No relay continuity check for `bar_seq` (D5), so Redis-level bar loss is invisible server-side.
- `ws_sent` is counted when the frame is *written* to the socket, per session, and the queue/backlog dwell is `rt_ws_queue_wait_seconds`; the browser's JS main-thread delay between socket receive and `deliverRoomFrame` (long tasks) is only in `rt_client_longtask`.
- `rt_client_rendered` is a next-paint proxy; there is no "bar_seq N drawn on screen" signal.
Cheap fixes: add `bar_seq` continuity to `RoomSeqTracker` keyed `(mint, kind-family)`; report the datafeed `resetCounts` and outcome counters in the existing realtime report; add `epoch`/`bar_seq` and `pub_ms` to a 1-in-N client debug log; add `producer_pod` and monotonic `emit_ns` to the envelope.

## 7. Defect candidates (evidence, severity)

| # | Candidate | Evidence | Sev |
|---|---|---|---|
| D1 | **High socket churn from client `stale_close`**: 579 forced closes/24 h vs 864 opens and 12 sessions. Adaptive rule can fire at 12 s of silence (4x largest recent gap, min 12 s) on a visible tab; a main-thread stall or throttled delivery makes `lastMessageAt` old while the socket is fine. Each close = new pod possible, resubscribe all, seq-proof/screen read on every chart. Cause not proven. | MEASURED count (`rt_client_connection_total`); rule CODE `ws-stale.ts:22-80`, `ws.ts:3361-3385`; cause INFERRED/UNKNOWN | **High** (largest transport-driven reset source; verify by correlating `stale_close` with `rt_client_longtask` and visibility state) |
| D2 | Silence after indexer restart/room recreate while socket looks healthy: viewed-room heartbeat resumes only after `room:interest` re-registration; `dead` label at 15 s, no automated repair; epoch change then forces a KEEP reset on every open chart. | CODE `room_reregister.rs:80-94`, `terminal-room-liveness.ts`, `server-live-bar.ts:116-120`; frequency = indexer restarts (~2/day, FINDINGS F-053) plus viewed teardowns | Medium |
| D3 | Keep-latest slot `mint|bars` supersedes a parked `live_bars` (a DELTA frame carrying changed bars + `finals`) on a slow session; detected as `bar_seq` gap but costs a KEEP reset. | CODE `manager.rs:1197-1209`, `4491-4503`; MEASURED rare: `conflated{room}` 9/24 h, `room_bar` 2 | Low (rate), design smell |
| D4 | Hidden tab: server suppresses `live_bars`, `trades`, `stats`, and also room `refresh`/`status` (they are `Latest` class); on return a gap -> immediate KEEP reset plus tape rehydrate; a `refresh` suppressed while hidden has no replay and its only compensation (`resync`) is read by table windows only. | CODE `manager.rs:4301-4313`, `5814-5827`; MEASURED 7/12 sessions hidden now, `ended_hidden` 84/24 h | Medium (chart cost = 1 wide read per tab return), refresh loss Low |
| D5 | No server-side `bar_seq`/`epoch` continuity tracker; relay tracker only reads `seq`. `unsequenced` is 62 M of 202 M room frames and includes all bars. | CODE `redis_bridge.rs:1636-1665` | Medium (observability) |
| D6 | Chart reset reasons never leave the browser; only `room_trades` anomalies are reported. `older_bucket` (45) dominated the README session and is invisible fleet-wide. | CODE `server-live-bar.ts:415` (`resetCounts` local); MEASURED `rt_client_anomalies_total` has only `room_trades` series | Medium (observability) |
| D7 | `ws_room_frame_route_total{kicked}` mislabels gated skips: if every matched session lacks the cap for a `marks_patch`/`dev_tokens`/window frame, `pick` returns `None`, `delivered` stays 0 and the frame is counted `kicked`. | CODE `manager.rs:6156-6165` (`continue` after `matched += 1`), `6270-6285`; MEASURED `kicked` 733,316/24 h with `ws_frames_dropped_total` all 0 and no 4008 closes | Low (misleading alert/dashboard) |
| D8 | `rt_events_dropped_total{produced,room_stats,lagged}` 866,548 counts missed pulse events (`n` of `RecvError::Lagged`), not dropped frames, and the response is "refresh every open room". Hides a real signal: the card-refresh subscriber lags (broadcast overflow) and triggers all-room card reads. | CODE `card_refresh.rs:112-118`; MEASURED 866 k/24 h | Low-Medium |
| D9 | Liveness blind spot: `live_bars` heartbeat counts as data for room liveness and `useWsFeedStaleness("trades",{mint})`, so a stuck tape under a live chart reads healthy (matches README "Trades frozen 08:02-08:50Z while stats moved"). Needs `trades` stamp, not any-data stamp. | CODE `ws.ts:2585-2600` (`feedTypeForRoomFrame`/`subs.data`), `terminal-room-liveness.ts` | Medium (UX/diagnosis, not data loss) |
| D10 | Tape `seq` has no epoch; `seq==last` after a room recreate is dropped as duplicate with no rehydrate; `last+1` coincidence accepted. | CODE `room-tape.ts:176-205`; F25 UNVERIFIED end to end | Low |
| D11 | Client may run with `VITE_WS_CLOSE_POLICY` off: 4009 restart storms redial in 1.05-1.95 s and a socket that opens then dies resets the ladder every time. Prod value UNKNOWN. | CODE `env.ts:354`, `ws-reconnect-policy.ts` | Low-Medium (UNKNOWN flag) |
| D12 | No resume on reconnect (server ignores `Resume`); each reconnect = fresh subscribe on a possibly different pod, so every reconnect costs a chart read unless the first frame proves `bar_seq` continuity (works only if the same room epoch continues and the frame arrives <5 s). | CODE `manager.rs:5831`, `datafeed:10822-10850` | Medium (design) |

## 8. Non-issues ruled out
- Frame loss in Redis/ws for bars/tape: produced = published, ws_received consistent across 2 pods, relay `gap` 0, `ws_frames_dropped_total` 0, `egress_full`/`publish_failed`/`fenced`/`mailbox_full` 0 on every kind (MEASURED).
- Latency: ws hop p99 25 ms for `room_bar` (MEASURED 6 h), matches REPORT.md baseline.
- Cross-mint contamination on token switch (CODE, section 3.2).
- Ordered-stream overflow and reliable lane: 0 drops (MEASURED).
- Dead-socket detection gap: 45 s ceiling and 90 s server reap are consistent; the problem is over-triggering (D1), not under-triggering.
- Room cap rejection (`room_rejected`): `subscribe_error` 0/24 h.
- Duplicate frames reaching the chart: de-duplicated by `bar_seq == last` and by signature in marks; not a source of resets.
- Epoch collisions for bars: epoch is strictly increasing per process (`room_bars.rs:432`); across an indexer restart boot ms is larger.

## 9. Unknowns to close with one query each
1. Why 579 `stale_close`: join `rt_client_connection{stale_close}` with `rt_client_longtask` and `ws_sessions_hidden`; log silence duration and visibility at close.
2. Client telemetry sampling rule (read `F/lib/realtime-telemetry*.ts`) before using any `client_*` ratio.
3. Prod `VITE_WS_CLOSE_POLICY`, `VITE_WS_ADAPTIVE_STALE` (Vercel env, read-only).
4. Number of concurrent `subscribeBars` per mint on prod pages (`window.__chartServerBars()` in a live tab).
5. Rate of `epoch`/`seq_restart` resets: needs D6 fixed; proxy today = relay `reset` verdict 8,903/24 h (tape-side room restarts across all rooms).
