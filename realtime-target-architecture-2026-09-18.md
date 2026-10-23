# Realtime Target Architecture and Implementation Program (2026-09-18)

**Source of truth for the realtime path (indexer, botd, Redis bus, st-ws-server, browser) going forward. Reconciles two earlier documents: the Phase 1 analysis (written in session, never filed) and [realtime-independent-review-2026-09-18.md](realtime-independent-review-2026-09-18.md). Every disagreement between them was re-tested against production and code; the outcome of each is recorded in §3. Where this document and an earlier one disagree, this one wins; where this document and production disagree, production wins.**

| | |
|---|---|
| **Evidence window** | 6 h to 24 h windows ending 2026-09-18 07:45 UTC. Production Prometheus scoped to `namespace="trenchers"`, one uninterrupted 12 h 40 m run of both `st-ws-server` pods with no restart. Backend `main@c7c2fcd00` (the image running in prod), frontend `origin/main`, `k8s/frankfurt` manifests, the prod deploy workflow |
| **Load during the window** | 17 sessions average, 31 peak, 2 of them canaries. Evening and overnight UTC plus part of one morning. The daily peak is only partly covered |
| **Production footprint of this document** | none; nothing was changed to write it |
| **Verdict** | **Keep the transport. Change the semantics.** No new stateful system is required. The program is four phases, each flag-guarded, each with a production metric that proves or disproves it |

Labels: **FACT** (read from code, manifest or a metric) · **MEASURED** (a number over a stated window) · **MODEL** (arithmetic on measured inputs) · **UNPROVEN** (consistent with the evidence, not yet demonstrated) · **DECISION**.

---

## 0. Status (2026-09-20)

**Phases 0-3 are built, reviewed, merged and LIVE in production for real users
since 2026-09-19 22:56 UTC (backend `a0cc3b016`) and 22:53 UTC (frontend
`0da0fa60`)**, with every backend flag on except `BOTS_PRESENCE_GATE`
(solana-terminal #2493, its own rollout) and the six `VITE_WS_*` production
flags on. Phase 4 is not started: its triggers (about 1,500 sessions per pod,
fan-out above half a core, Redis pressure on the bus) are not near.

First two hours on real users, same load as before (22-29 sessions): bytes per
session -30 to -40%, events per session -30%, aggregate `bots:events` bus -85%,
structural pulse frames evicted from slow sessions 2,483/s to 0, `protocol_error`
session ends 16-27 to 3-6 per 30 min (now attributable), 0 numbered-fact
anomalies across ~48k facts, reconnects 104 current / 1 replayed / 4 resync.
The full record, the order things shipped in, the deviations and the two open
watches (Discover diff share, `io_error` ends) are in
`docs/runbooks/realtime-rollout.md` of solana-terminal.

How it was proven before production: every phase on the ft-1 testing tenant with
every flag on; the in-cluster benchmark harness (`scripts/rtbench`): 0 silent
loss / duplicates / reordering across 8 fault scenarios at 720 sessions; a
forced connect-race test that found the last hole (baseline read after the 101
upgrade response, 2 of 2,666 facts) and proved the fix (0 lost, 131 replayed, 18
resynced); signed-in browser checks. Reviews: Greptile 5/5 on every PR after the
findings were fixed (each round is recorded on the PRs; the notable ones were
the connect-gap baseline ordering, the paced-lane allow-list, the write-timeout
cause precedence, and per-pod presence authority).

## 1. Executive summary

**Root cause, in one sentence.** The realtime system has no notion that different events deserve different delivery contracts, so everything is sent to everyone as fast as it is produced, and the only thing limiting it is backpressure that shares a queue with the control traffic.

At today's load this is expensive rather than broken:

1. **The delivery pipeline is healthy.** Publish to socket write p99 is 48 ms, per-session queue wait p99.9 is 93 ms, slow-consumer kicks are 0, conflation engages 2.4 times per second across the whole tier, and both WS pods together use 0.17 cores (MEASURED).
2. **It over-sends by about an order of magnitude.** Each session receives about 76 frames/s and 142 KB/s. Two event types are 89% of frames: `pulse_other` (736/s) and `user_other` (552/s). The first is structural cards broadcast to every session; the second is bot telemetry at 4 Hz with full cards (MEASURED, FACT).
3. **The largest waste is upstream of the socket.** st-botd transmits 45.2 MB/s into Redis and burns 2.69 cores. Redis takes 12,604 PUBLISH/s and 48.9 MB/s in, and sends 5.4 MB/s out: about 89% of what enters the bus is delivered to no subscriber (MEASURED).
4. **Deploys are the one genuinely broken lifecycle event.** Every production deploy rolls all six services whether or not WS code changed, the WS pods cut 100% of sockets within seconds, the dying pod keeps accepting connections for 5 s and kicks them again, and the client resets its backoff on every successful open (FACT). 15 WS deployment generations in the last 7 days (MEASURED).
5. **User trading facts have real correctness gaps** that a performance redesign would not fix and that careless batching would make worse: they are unsequenced, silently lossy upstream of the WS pod, and a race can unsubscribe a live user from their own bot channel (FACT).
6. **Most "disconnect" numbers are healthy churn that the metrics cannot separate from failure.** 250 to 255 server reaps and about 320 client `stale_close` events per 12 h are two views of sleeping devices and frozen tabs. The end-cause metric has no label for "we reaped it", and mislabels connection resets as protocol errors, so the alert built to catch dying sockets cannot fire (FACT, MEASURED).

**What this document commits to.** Four event classes with explicit contracts; per-session lanes drained in strict priority; an always-on pacing tick for latest-value state; interest filtering before the socket and presence gating before the bus; sequenced user facts with a small replay ring; a drained, staggered deploy. **What it rejects:** Kafka or Redis Streams, WS sharding, multi-region, Worker-based decoding, generic market-data replay, a protocol-level heartbeat as a replacement for the application ping, and a new wire format (§10).

---

## 2. The system as it actually runs

```mermaid
flowchart TB
  LS[Helius LaserStream] --> IDX[st-indexerd, singleton]
  IDX -->|"pulse:events 594/s (2 pods)"| R[(Redis pub/sub, single instance)]
  IDX -->|"room:events 279/s"| R
  IDX -->|"board:pulse 19/s"| R
  BOTD["st-botd, singleton, 2.69 cores\n5,854 events/s, each published 2 to 3 times\ndrops 689/s in its own queue"] -->|"45.2 MB/s"| R
  API[st-api] -->|"price:updates 421/s, fee, tip, blockhash"| R
  W[wallet stream] -->|"grpc:wallet:* 139/s"| R
  R -->|"5.4 MB/s out, of 48.9 MB/s in"| WS["st-ws-server x2\nevery pod receives the whole bus\nexcept bots:events:{user}"]
  WS -->|"/ws: one mpsc(256) per session\ndata + pings + close notices\nconflation only under backpressure"| CF[Cloudflare, 100 s idle]
  WS -->|"/pulse: slot + cursor per session\ntick ring, snapshot catch-up"| CF
  CF --> LB[Azure LB, 30 min idle, no affinity]
  LB --> BR["Browser\n/ws on the main thread: inflate, msgpack, sync dispatch\n/pulse in a Web Worker\n45 s silence watchdog"]
```

Bus rates in the diagram are summed over both pods; divide by two for the true rate. All values MEASURED over 6 h.

| Quantity | Value | Label |
|---|---|---|
| Frames sent, all sessions | about 1,450/s | MEASURED |
| Frames per session | about 76/s | MODEL (1,450 / 19) |
| Egress, all sessions | 2.7 MB/s (pulse 82%, bot 18%), about 234 GB/day | MEASURED |
| Bytes per session | about 142 KB/s, about 0.5 GB per hour per open tab | MODEL |
| Browser renders per session | about 3/s | MODEL (from `client_rendered`) |
| WS CPU | 0.17 cores across 2 pods | MEASURED |
| botd | 2.69 cores, 45.2 MB/s tx | MEASURED |
| Redis | 12,604 PUBLISH/s, 48.9 MB/s rx, 5.4 MB/s tx, 80% of `maxmemory` | MEASURED |

### 2.1 Per event type (6 h averages)

| Event | Published/s | ws_sent/s (all sessions) | Browser received/s | Browser rendered/s |
|---|---|---|---|---|
| `pulse_other` (structural cards, `discover_top`) | 65 | **736** | 527 | 27.8 |
| `user_other` (`bot_watch_update`, `bot_position_tick`) | no producer counter | **552** | 475 | 25.4 |
| `price_update` | 160 | 93 | 7.4 | 2.3 |
| `terminal_trade` | 51 | 15.8 | 0.64 | 0.15 |
| `room_trades` / `room_stats` | 43 / 43 | 9.0 / 9.0 | 0.42 / 0.42 | 0.08 / 0.08 |
| `room_bar` / `room_cohorts` | 34 / 20 | 5.1 / 5.2 | 0.33 / 0.26 | 0.04 / 0.06 |
| `pulse_trade` | 20 (after downsampling 182) | 5.7 | 0.33 | 0.28 |
| user facts (orders, balance, holding, position) | near 0 | near 0 | near 0 | near 0 |

Caveat (FACT): `ws_sent` to `client_received` is **not** a loss ratio. The canary holds room subscriptions and reports under `rt_canary_*`, and not every browser reports telemetry. True loss needs sequence gaps (§8, Phase 3).

---

## 3. Reconciliation: what each analysis got right and wrong

### 3.1 Phase 1 claims that were wrong

| Phase 1 claim | Outcome | Evidence |
|---|---|---|
| The 180 to 240 s death cluster is the Azure LB idle timeout | **Wrong** | `services.yaml:89` annotates `azure-load-balancer-tcp-idle-timeout: "30"` (minutes), and the server writes every 30 s. The cluster is the application reaper: 90 s threshold, plus up to 30 s of sweep granularity, plus a close frame the client never reads (FACT) |
| Backgrounded tabs are reaped because timer throttling stops the pong | **Wrong mechanism** | The pong is sent inside `onmessage` (`ws.ts:2183`), which browsers do not timer-throttle. The reaped population is frozen or discarded tabs, sleeping devices and dead networks. Reaping them is correct (FACT) |
| Heartbeat starvation is a structural cause of disconnects | **Overstated** | 68 refused pings against 255 reaps in 12 h. A reap needs about three consecutive missed pings and no other inbound traffic, so starvation bounds at about 9% of reaps. A full queue also means data is flowing, which feeds the client's 45 s watchdog (MEASURED, FACT) |
| The 30 s latency tail is the flooded lane queueing | **Not supported** | Server queue wait p99.9 is 93 ms. The late fraction is 2.2% for `pulse_other` and 2.3% for `room_refresh`, the two types broadcast to every session, against 0.019% for `room_trades` and 0.012% for `terminal_trade`, which only reach a session actively viewing a room. The tail therefore comes from idle and suspended sessions, not from queueing in active ones (MEASURED). The wake-burst mechanism itself is **UNPROVEN** until latency samples carry a visibility label |
| Main-thread decode and dispatch is a bottleneck | **Not measured as one** | Browser apply p99 is 5 ms (MEASURED) |

### 3.2 Phase 1 claims that stand

Two event types are 89% of frames. Conflation engages only under backpressure and is not a rate policy (`manager.rs:2038`). The rollout configuration cuts every socket. Close codes are handled identically. `WS_LIFECYCLE_REPLAY` was never enabled. The raw numbers reproduce exactly.

### 3.3 Independent review claims, verified

| Claim | Outcome | Evidence |
|---|---|---|
| Pipeline healthy at current load | **Confirmed** | §1 item 1 |
| Structural cards reach every session and have no main-socket consumer outside Discover | **Confirmed** | `is_global = mint.is_empty() \|\| !is_volatile(kind)` (`manager.rs:3576`). `use-discover-feed` discards mints that are not on its board; `use-token-view` reads only `terminal_trade`. Arithmetic agrees: about 45 structural/s times about 17 sessions is the observed 736/s. Three other listeners (holders, top traders, chart datafeed) were not read line by line: **ship per kind behind a flag** |
| botd 45 MB/s, 2.7 cores, 12.5 k PUBLISH/s | **Confirmed** | 45.2 MB/s, 2.69 cores, 12,604/s |
| Each bot event is published 2 to 3 times with no presence check | **Confirmed** | `events.rs:460-480`: aggregate, plus per-user, plus critical where applicable |
| Nobody reads the aggregate `bots:events` | **Confirmed in manifest, not on the wire** | `ST_API_BOT_EVENTS_CHANNEL=critical` is set in `st-api.yaml:178`, and Redis tx of 5.4 MB/s is incompatible with three st-api pods receiving 14 MB/s each. Confirm with `PUBSUB NUMSUB bots:events` before deleting the publish |
| Watch emit throttle is 250 ms | **Confirmed** | `bot_engine.rs:7464` |
| User facts are unsequenced | **Confirmed** | `fact_id` exists only on `OrderFilled` and `OrderFailed` (`types.rs:2638`) |
| `user_online` / `user_offline` race | **Confirmed in code, unmeasured in prod** | Offline path decrements under the entry guard, releases it, then removes the entry and unsubscribes (`manager.rs:2463-2473`). A connect that increments 0 to 1 in between (`2694-2702`) is left live and unsubscribed. The window opens exactly when a reaped session overlaps its own reconnect |
| Reaper leaks token-data refcounts | **Confirmed** | `disconnect()` unsubscribes each `subscribed_token_data` mint; `reap_dead_clients` does not, and the socket loop's later `disconnect()` finds no session to clean up |
| Room tape shares a conflation slot with stats | **Confirmed** | `room_backlog_scope` returns the bare mint for bar, trades, stats and cohorts. A parked `trades` frame is overwritten by a later `stats` frame. Canary recorded 46 anomalies in 24 h on an in-cluster link |
| Backoff resets on open | **Confirmed** | `ws.ts:2035`, inside `onopen` |
| Deploy path | **Confirmed** | All six services re-tagged per deploy (`deploy-frankfurt.yml:314,548,596`); tcp readiness; `/ready` returns a constant `"ok"` (`main.rs:408`); the goodbye flush sleeps 5 s inside the graceful-shutdown future, so axum is still accepting; no `preStop`, no `minReadySeconds`; `replicas: 1` in a manifest whose HPA says min 2 |
| Pulse viewport is already visibility-aware | **Confirmed** | `pulse-viewport.ts:91` |

### 3.4 Independent review claims that were off

| Claim | Outcome | Evidence |
|---|---|---|
| "Frames dropped 0" | **Incorrect** | `ws_frames_dropped_total{path="evict_latest",class="structural"}` is 656,859 in 12 h. Best explanation (UNPROVEN): a frozen peer stops draining, structural cards arrive at about 45 new keys per second, and the 4,096-key backlog overflows before the 90 to 120 s reap. That supports the review's own sleep and wake story, and it disappears with §5.2 |
| `UserHoldingUpdate` "carries a delta" | **Partial** | It carries an authoritative absolute `new_amount` plus a fallback `delta_tokens`, and the frontend writes the absolute. The server **already** classes it and `UserPositionTick` as Reliable, with a comment explaining why. The warning is still correct for anything moved onto a paced lane, and `BotPositionTick.tier_changed` is genuinely at risk today because that tick is classed Latest |
| Late fraction reaches 30 to 35% in individual hours | **Partial** | In this window the hourly maximum was 6.6% against a median of 1.6%. Episodic, less extreme |
| Not re-verified here | **UNPROVEN** | `price_publisher.rs:157` ignoring trade keyframes; the JWT double-dial; `use-portfolio-live-refresh` reopen invalidate. `use-open-position-rows` was read and has no reconnect handling |

---

## 4. Root causes

Ten symptoms, four causes.

| # | Root cause | What it explains | Where |
|---|---|---|---|
| **R1** | **No delivery contract per event.** Every frame is sent immediately to every session the coarse filter admits. Conflation exists only as an overflow path | 76 frames/s and 142 KB/s per session; 234 GB/day; 657 k backlog evictions; the 400 to 500 session ceiling | WS |
| **R2** | **Producers publish without knowing whether anyone is listening.** botd emits every tick for every bot, three times. WS pods subscribe to channels with no producer and to a wallet pattern that is 99.7% discarded | botd 2.69 cores and 45 MB/s; botd dropping 689/s in its own queue; a known st-api and WS OOM vector | Producers, Redis |
| **R3** | **Lifecycle events are unmanaged.** Deploys are a cliff, not a ramp. Control frames share a queue with data. Frozen peers are detected only by a 90 s reaper. Session ends are not labelled by who ended them | The only real reconnect storm; goodbyes received by 16% of kicked sessions; metrics that cannot separate churn from failure; an alert that cannot fire | Deploy, WS, FE, metrics |
| **R4** | **User facts ride the same best-effort bus as telemetry.** No sequence, no replay, silent loss upstream, a race that unsubscribes a live user | Undetectable loss of `bot_trade_closed` or `order_triggered`; phantom open positions after reconnect | Producers, WS, FE |

The failure chain "event flood, browser pressure, queue growth, lost heartbeats, disconnects, reconnect storm" is **not occurring today** (each link tested, §3). It is a correct prediction of how R1 fails at scale: WS CPU is about 6 to 9 millicores per session at today's send rate, pods are limited to 1 CPU and the HPA to 3, so saturation arrives near 400 to 500 sessions (MODEL). From that point queues fill, conflation engages, pings drop, and the chain becomes real.

---

## 5. Target architecture

**Principle: keep the transport, add semantics.** Redis pub/sub, axum and tungstenite, the two-socket layout, serialize-once fan-out, the viewport filter, the `/pulse` tick plane with its cursor and snapshot catch-up, and the room `seq` plus `dropped_n` plus HTTP rehydrate contract are all measured healthy and all stay.

```mermaid
flowchart TB
  P["Producers: st-indexerd, st-botd, st-api"] --> CL["Classify at publish: C / F / E / S\nF gets a per-user useq (Redis INCR in the PUBLISH pipeline)"]
  CL --> PG{"S-class bot telemetry:\nuser in presence set?"}
  PG -- no --> X1[not published]
  PG -- yes --> R[(Redis pub/sub, unchanged)]
  CL --> R
  R --> IF["WS pod interest filter\nviewport, declared boards, rooms, visible bots\ndead channels and grpc:wallet:* removed"]
  IF --> S{{Per-session lanes, strict priority}}
  S --> C["Control lane: own channel, immediate\nping, acks, close notice, restart notice, resync, refresh"]
  S --> RL["Reliable lane: F + E, FIFO\noverflow: F owes user_resync, E reports dropped_n"]
  S --> ST["State lane: keep-latest map keyed by (class, scope)\n100 ms tick, ONE batched message\nstopped while the tab is hidden"]
  C --> SOCK[socket writer, biased select]
  RL --> SOCK
  ST --> SOCK
  SOCK --> BR["Browser: decode on main thread (unchanged)\none store transaction per batch\nclose-code policy, resume with last_useq"]
  BR --> UI["Controlled rendering: existing 100 to 250 ms store flushes"]
```

### 5.1 Event classes (DECISION)

| Class | Meaning | Guarantee | Ordering / sequence | Batch safe | Conflate safe | Max staleness | Recovery | Interest model |
|---|---|---|---|---|---|---|---|---|
| **C** control | Connection and subscription lifecycle | Must arrive, ahead of all data | In order | No | No | n/a | n/a | The session |
| **F** user fact | A discrete thing that happened to the user's money or bots | No undetected loss. Duplicates allowed, dropped by id | Per-user monotonic `useq` | No | **Never** | p99 1 s | Replay from a per-user ring, else `user_resync` then HTTP truth | Owner |
| **E** market event log | Tape rows that fold into candles and lists | Gaps are detected and repaired | Per-key `seq` (exists for rooms) | Yes, rows per key | **Never** | p99 500 ms | `dropped_n`, then HTTP rehydrate (exists) | Room or token subscribers |
| **S** latest-value state | The current value of something | The latest value suffices | None | Yes | Yes | p99 1 s while visible | Snapshot on subscribe or on becoming visible | Viewport, declared board, room, visible bot view |

**The conflation boundary is the highest-risk decision in this program.** An event goes to S only if its payload is provably absolute state. Anything else stays F until its producer is changed.

### 5.2 Event-by-event assignment

| Event | Today | Target class | Change required |
|---|---|---|---|
| pulse structural: `new`, `metadata_update`, `evict`, `migrated`, `final_stretch_entry` | Global to every session | **S, board-scoped** | Send only to sessions that declared a Discover board, filtered to on-board mints. Delete the main-socket lifecycle ring, `resume` and cursor tracking that these frames exist to feed |
| `discover_top` | Full 200-row snapshot, up to 20/s, about 13 kB | S | Order diff, or a 1 Hz snapshot per mounted board |
| pulse `price_update`, pulse `trade` | Viewport-scoped, unpaced | S | Paced |
| `price:updates` | Every pod receives 421/s, sends 93/s | S | Paced. Give it its own metric label (it currently collides with the pulse kind and inflates `ws_received` 1.76x) |
| room `bar`, `stats`, `cohorts` | Share one conflation slot with `trades` | S | Paced, slot per (mint, type) |
| room `trades`, `terminal_trade` | Conflatable today | **E** | Own slot, never conflated, rows batched per key |
| room `status`, `refresh`, global `*` refresh | Shares the data queue | C | Control lane. Client jitters its reaction over 0 to 3 s |
| `board:pulse` tick and snapshot | 10 Hz, every route, hidden or not | S | Keep the design. Tick at 250 ms. Open on Trenches mount, close on unmount plus grace, pause when hidden |
| `bot_watch_update` | 4 Hz per (bot, mint), full card, regardless of audience | S, presence- and view-gated | 1 Hz. Published only for online users. Sent only while a bots view is mounted |
| `bot_position_tick` | Latest class, but may carry `tier_changed` | S, after the split | **Split `tier_changed` into an F event first** |
| `bot_trade_*`, `bot_error`, `bot_log`, buys paused/resumed | Unsequenced | F | `useq`, idempotency id |
| `order_triggered`, `order_filled`, `order_failed`, `trade_executed` | `fact_id` on two of them | F | `useq` and an id on all |
| `user_holding_update` | Reliable (correct) | F | Keep F. May move to S keyed by (wallet, mint) later, because `new_amount` is absolute |
| `user_position_tick` | Reliable (correct); producer sends changed entries only and advances `last_sent` | F | Keep F until the producer sends absolute state |
| `user_balance_update` | Latest, absolute | S | None |
| fee, tip, blockhash | 3/s in, fanned to all | S | Paced at 1 Hz |
| `grpc:wallet:*` | 139/s in, 0.4/s out | removed | Stop the pattern subscription. Subscribe per tracked wallet on demand if the feature needs it |
| `grpc:new_tokens`, `grpc:pump_trades`, `grpc:raydium_pools`, `pulse:new_listings`, `whale:trades`, `pf:state:*`, `token:*` | Subscribed, no producer | removed | Delete: nine fewer Redis connections per pod and two fewer pattern matches on every PUBLISH |

### 5.3 Per-session lanes

| Lane | Contents | Capacity and overflow | Flush |
|---|---|---|---|
| Control | C | Small dedicated channel (16). Never shares with data | Immediate. The writer uses a biased `select!` that always prefers this lane |
| Reliable | F, E | FIFO. On overflow F owes a `user_resync` and E reports a per-key `dropped_n`. Both mechanisms exist today | Immediate, E rows coalesced per key |
| State | S | The existing keep-latest map keyed by (class, scope), which today is only an overflow path | **Always-on tick: 100 ms while visible, stopped while hidden. One batched WS message per tick** |

Consequences (MODEL unless stated):
- Client cost becomes independent of event rate. That is the property that protects every scale and multi-chain scenario in §7.
- Refused heartbeats go to zero by construction, and close notices stop queueing behind data (68 refused pings and a 16% goodbye receipt rate today, MEASURED).
- The backlog stops being a second code path. One path instead of two is a simplification, not an addition.
- Backpressure is no longer the rate limiter. It only handles genuinely slow links: the S batch gets older, E reports `dropped_n`, F owes a resync, C always gets through.

### 5.4 Producer side

1. **botd.** Drop the aggregate `bots:events` publish once `PUBSUB NUMSUB` confirms no reader. Gate S-class bot telemetry on a **TTL-refreshed presence key** written by the WS tier, not on edge-triggered online and offline events. Raise `BOT_WATCH_EMIT_THROTTLE_MS` to 1000. F-class bot events stay unconditional. The gate must never touch execution or persistence.
2. **`useq`.** Three producers write to `bots:events:{user}` (botd, st-api `publish_dual`, `portfolio_pnl`), so the sequence needs one stamping authority: a Redis `INCR user:{id}:useq` in the same pipeline as the PUBLISH. Volume is about 0.2 facts/s in total, so this is nearly free.
3. **Interest.** WS pods stop subscribing to dead channels and to `grpc:wallet:*`. Per-mint room channels with interest-driven subscribe are deferred to Phase 4; at today's 279 msg/s they are not needed.

### 5.5 Connection lifecycle and deployment

| Today (FACT) | Target (DECISION) |
|---|---|
| Every deploy rolls all six services | Roll `st-ws-server` only when its image digest changed |
| tcp readiness; `/ready` returns a constant | `/ready` true only when every Redis subscription is attached and the board relay holds a snapshot. `minReadySeconds: 10` |
| SIGTERM sends 4009 to everyone at once and keeps accepting for 5 s | On SIGTERM: fail `/ready` and stop accepting immediately. `preStop` sleeps 10 s for endpoint removal. Then a **control-lane restart notice** tells each client to reconnect after a random 0 to 25 s. Remaining sockets are closed 4009 at 40 s. `terminationGracePeriodSeconds: 60`. `/pulse` gets the same goodbye |
| `replicas: 1` in the manifest | Remove the field. The HPA owns it |
| HPA on CPU at 65% of a 300m request, max 3 | Phase 4: scale on sessions per pod with CPU as a guard, long stabilisation window |
| No TCP keepalive, no write timeout | `SO_KEEPALIVE` (30 s, 10 s, 3 probes) and a 10 s write timeout that ends the session with cause `write_timeout`. Frozen peers are found in under a minute instead of at the reaper |
| JSON ping, 90 s reaper | **Keep the application ping as the consumption signal.** Do not replace it with a protocol-level ping: a browser answers those even when the page is frozen, which would keep streaming to nobody |

Client close-code policy (frontend):

| Code | Meaning | Reaction |
|---|---|---|
| restart notice / 4009 | Pod is draining | Reconnect at the server-given offset, or 0 to 5 s jitter. Attempt counter unchanged |
| 4001 | Session expired (reaped) | Reconnect now, send `last_useq`, re-declare scopes |
| 4008 | Slow consumer | Back off hard |
| 4003 | Session revoked | Existing behaviour |
| 1006 and others | Unknown | Exponential backoff with jitter |

The attempt counter resets only after the socket has been open for 30 s (today it resets in `onopen`, so a flapping client redials every 1.5 s forever). All open-transition rehydrates and the global `*` refresh are jittered over 0 to 3 s.

Connection state machine:

```
CONNECTING -> CONNECTED -> HEALTHY <-> PAUSED (hidden: S lane off, C and F on)
HEALTHY -> DEGRADED (no data 10 s) -> RECONNECTING -> RESUMING (F replay by useq, S snapshot, scopes re-declared) -> HEALTHY
```

### 5.6 Frontend

Keep: main-thread msgpack decode, the `/pulse` Worker, the 100 to 250 ms store flushes. Change:

1. Accept batched S messages and apply each batch in one store transaction.
2. Visibility protocol: `set_visibility: hidden` stops the S lane and keeps C and F, because toasts and sounds for bot trades must still work in a hidden tab. `visible` triggers a snapshot of declared scopes.
3. Close-code policy and the backoff fix (§5.5).
4. Refresh the JWT before dialing when it is near expiry.
5. Reconnect recovery in `use-open-position-rows`, and a reopen invalidate in `use-portfolio-live-refresh` (the second is UNPROVEN, verify first).
6. `client_applied` becomes a real hop: increment after the store commit. Today both counters read exactly 45,046,832, so the hop measures nothing.

---

## 6. Failure model

The system must fail predictably and recover without a human.

| Failure | Detection | What happens | Guarantee kept |
|---|---|---|---|
| WS pod deployment | restart notice, then 4009 | `/ready` fails, accept stops, clients migrate over 25 s to a pod that is already warm, one reconnect each | F replayed by `useq`; S re-snapshotted |
| WS pod crash | 1006 | Exponential backoff with jitter. The ring is gone, so the `useq` miss produces `user_resync` and an HTTP refetch | F via resync |
| Redis reconnect | subscriber reconnect | WS marks every online user as owing `user_resync`; rooms emit `refresh`; the board relay goes stale and resnapshots (the last already happens) | F via resync, E via rehydrate |
| Browser disconnect, network interruption | close or 45 s watchdog | Backoff, reconnect, resume | same |
| Sleeping device, frozen tab | write timeout (10 s) or application ping age | Session ends with cause `write_timeout` or `server_reaped`. On wake the client reconnects at once with `last_useq` and re-declares scopes | same. Nothing is streamed into a dead socket for 90 s |
| Background tab | `set_visibility` | S lane stops. C and F continue. Snapshot on return | No staleness visible to the user |
| Slow client | S lane absorbs it | The batch simply gets older. Other sessions are never blocked | S staleness may exceed 1 s for that session only |
| Queue overflow | lane full | S: cannot overflow (one slot per key). E: `dropped_n` then rehydrate. F: owed `user_resync`. C: separate lane | per class |
| Missed F event | client sees a `useq` gap | Replay from the ring; if outside the ring, `user_resync` | Zero undetected loss |
| Duplicate F event | idempotency id | Dropped by the client | At-least-once is safe |
| Out-of-order event | `useq` or per-key `seq` | F is applied in `useq` order; E rows ordered per key; S has no ordering | per class |
| Upstream loss (botd queue drop, publish retry exhaustion, WS event-loop lag) | counter at the loss site | The affected user is marked as owing a resync. Today this is silent | F via resync |
| Subscription race | n/a | Removed: decrement and unsubscribe happen under one entry guard, and the presence key is TTL-refreshed rather than edge-triggered | A live session is never unsubscribed |
| Reconnect storm | new connections per second | Staggered restart notice, jittered client reactions, backoff that does not reset on open, jittered rehydrates, no double kick | At most one reconnect per session per deploy |

---

## 7. Capacity model

Inputs (MEASURED): 76 frames/s, 142 KB/s, about 6 to 9 millicores of WS CPU per session, about 0.5 MiB per socket. Egress priced at about $0.08/GB (list price; confirm the real rate behind Cloudflare). All projections are MODEL and should be read as plus or minus 2x until load-tested.

| Change | Frames per session | Bytes per session | Other effect |
|---|---|---|---|
| Today | about 76/s | about 142 KB/s | |
| Structural cards to declared boards only | minus about 39/s | most of the pulse lane, which is 82% of bytes | The 657 k backlog evictions lose their source |
| Bot telemetry at 1 Hz, presence- and view-gated | minus about 25/s | most of the bot lane, which is 18% of bytes | botd 45 MB/s falls to a few MB/s; botd stops dropping in its own queue |
| Paced S lane | remaining about 12/s becomes at most 10 messages/s | better deflate ratio on batches | 4 to 8x fewer `send` plus flush syscalls |
| **Result** | **at most 12 messages/s** | **at most 20 KB/s visible, about 1 KB/s hidden** | |

| Load | Today's design | After this program | Next bottleneck |
|---|---|---|---|
| About 20 sessions (now) | 2.7 MB/s, 0.17 cores, about $560/month egress | about 0.3 MB/s | none |
| 1,000 sessions | 142 MB/s, 6 to 9 cores against 3 available. **Does not work.** About $29 k/month | about 15 MB/s, 1 to 2 cores, about $3 k/month | Memory, about 2,000 sockets per pod at 1280 Mi; session-based HPA |
| 10,000 sessions | Not viable | about 150 MB/s, 10 to 15 pods | Full-bus ingest duplicated on every pod; O(sessions) fan-out scan per event |
| 10x event rate | Client and egress cost rise 10x | **Client cost unchanged**; per-pod ingest rises | Split `pulse:events` by class; per-mint room channels |
| More chains | Multiplies everything | Channels prefixed by chain, subscribed only with an interested session | Producer singletons per chain |

Redis is not a near-term throughput bottleneck: 0.12 cores while absorbing 48.9 MB/s. Its risks are being a single instance, sharing with snapshot state, and sitting at 80% of `maxmemory` with `noeviction`.

---

## 8. Implementation program

Every step is independently shippable and reversible by flag. Measure for at least 24 h between steps. **Do not deploy WS during a measurement window.**

### Phase 0: instrumentation (days)

Nothing below can be verified without this.

| # | Change | Proves |
|---|---|---|
| 0.1 | Per-kind label for `pulse_other`, per-variant label for `user_other` (bounded cardinality) | The exact split between structural cards and `discover_top`; sizes 1.1 |
| 0.2 | End causes `server_reaped`, `server_shutdown`, `server_kick`, `write_timeout`, set where the server ends the session | Healthy churn is separable from failure |
| 0.3 | `classify_stream_error` matches tungstenite error variants, not substrings. "Connection reset without closing handshake" currently lands in `protocol_error` | `io_error` becomes truthful and `RealtimeWsSessionsDyingAbnormally` can fire |
| 0.4 | `visible` and `burst` (gap since previous frame over 5 s) labels on client latency samples | Settles the 30 s tail (§3.1) |
| 0.5 | `client=canary` label and exclusion from server session metrics | `ws_sent` guards stop being permanently true |
| 0.6 | Split `client_applied` from `client_received` | Recovers a dead hop |
| 0.7 | Sample queue depth after `drain_session`, not before | Ends the "p99 depth 0 while pings fail `queue_full`" contradiction |
| 0.8 | Separate label for the `price:updates` channel; producer counters for bot events | `ws_received` reconciles against `published` |
| 0.9 | Thresholds on the two always-on alerts (`RealtimeWsHeartbeatStarved` fires on any failure; `quality_floor` at about 28/s by design trips `RealtimeEventsDropped`) | Alerts are readable |
| 0.10 | `PUBSUB NUMSUB bots:events` in prod | Gates 1.2 |

### Phase 1: stop the waste and fix the lifecycle (about 1 week, no protocol change)

| # | Change | Flag | Rollback |
|---|---|---|---|
| 1.1 | Structural pulse kinds only to sessions with a declared Discover board, on-board mints only. Shipped **per kind** | server flag per kind | flip the flag |
| 1.2 | botd: drop the aggregate publish, throttle to 1 s, presence gate for S-class bot events | env per change | delete the env |
| 1.3 | Delete dead subscriptions and `grpc:wallet:*` | none | revert |
| 1.4 | Deploy hygiene: digest-filtered WS rollout, remove `replicas: 1`, real `/ready`, `minReadySeconds`, stop accepting on SIGTERM, `preStop`, staggered restart notice | manifest and env | revert the manifest |
| 1.5 | Control lane; TCP keepalive; 10 s write timeout | server flag | flip the flag |
| 1.6 | Frontend close-code policy, backoff reset only after 30 s open, jittered rehydrates | build flag | flip the flag |
| 1.7 | Fix the online/offline race and the reaper's token-data leak | none | revert |
| 1.8 | Room `trades` gets its own conflation slot | none | revert |

**Gate to Phase 2:** egress per session down at least 60%, botd tx down at least 90%, a deploy that does not touch WS produces zero WS disconnects, and canary `seq_gap` is 0 outside reconnects. **If the gate is missed, stop and re-examine before building more.**

### Phase 2: delivery semantics (2 to 3 weeks, additive protocol)

| # | Change |
|---|---|
| 2.1 | Always-on paced S lane with batched messages, negotiated by a `proto` bump. Old clients keep the current behaviour |
| 2.2 | Visibility protocol. `/pulse` lifecycle tied to route and visibility; tick at 250 ms |
| 2.3 | `discover_top` diffs; bot view scope declared by the client, same pattern as the pulse viewport |
| 2.4 | `tier_changed` split out of `BotPositionTick` into an F event. Absolute-state versions of holding and position ticks where wanted |

**Gate to Phase 3:** at most 15 messages/s and 20 KB/s per visible session at p95, at most 1 KB/s hidden, S staleness p99 under 1 s for a visible key.

### Phase 3: fact reliability and frontend recovery (2 to 3 weeks)

| # | Change |
|---|---|
| 3.1 | `useq` via Redis `INCR` in the PUBLISH pipeline; per-user ring of 256 F frames on the WS pod; `last_useq` on connect; replay or `user_resync` |
| 3.2 | Owed-resync marking at every upstream loss site: botd critical-queue drop, publish retry exhaustion, Redis reconnect, WS event-loop lag |
| 3.3 | Idempotency ids on all F events, like `OrderFilled` has today |
| 3.4 | Reconnect recovery in `use-open-position-rows`; reopen invalidate in portfolio refresh (after verifying the gap) |
| 3.5 | Delete the dormant main-socket lifecycle ring, `resume` and cursor code |

**Gate:** kill-socket tests during a bot close and during an order fill leave the UI correct within 5 s; zero unrepaired `useq` gaps in a week.

### Phase 4: scale, only when the numbers demand it

Load test at 1,000 simulated sessions with `pulse_bench` on at most 4 pods. Then, on these triggers only: more than about 1,500 sessions per pod, the fan-out task above 50% of a core, or Redis memory pressure. Responses, in order: session-based HPA; mint-to-sessions and user-to-sessions inverted indexes; split `pulse:events` by class; per-mint room channels; a separate Redis instance for the bus.

---

## 9. SLOs and validation

| SLO | Baseline (MEASURED) | Target |
|---|---|---|
| F: server stamp to client received, visible and connected | unmeasured (no stamp on `user_other`) | p99 under 1 s |
| F: undetected loss | undetectable today | 0; every gap repaired within 5 s |
| E: tape latency | `room_trades` p99 1.2 s, `terminal_trade` 0.9 s | p99 under 500 ms |
| E: tape completeness after repair | about 99.8% (108 of 55 k canary checks missing; figure from the independent review, not re-measured here) | at least 99.99% |
| S: staleness of a visible key | unmeasured | p99 under 1 s |
| Wire budget, visible session | about 142 KB/s, about 76 frames/s | p95 at most 20 KB/s and 15 messages/s |
| Wire budget, hidden session | same as visible for non-viewport lanes | at most 1 KB/s |
| Reconnect to live data | unmeasured | p95 under 3 s |
| Deploy-induced stale time per session | every session, every deploy | p95 under 5 s, at most one reconnect per session |
| Unplanned disconnects (excluding reaps of suspended clients and client closes) | not computable today | under 0.2 per user-hour |
| Goodbye receipt rate | 16% (40 of 250) | above 95% |
| Refused heartbeats | 68 per 12 h | 0 |
| botd | 45.2 MB/s tx, 2.69 cores, 689 drops/s | under 2 MB/s, under 1 core, 0 drops |
| Redis PUBLISH rate | 12,604/s | under 1,500/s |

**Two ledgers must keep closing exactly after every phase**, because they are what makes the rest trustworthy: `produced - transformed - dropped = published` (30,922,036 - 8,051,663 - 339,067 = 22,531,306 against 22,531,305) and `opens - ends = active` with all four end-count families in agreement (799 - 779 = 20).

---

## 10. What we will not build

| Not building | Why |
|---|---|
| Kafka, Redis Streams or any durable log for market data | Snapshots are the right recovery for state, and they already exist. Redis is at 0.12 cores |
| WS sharding or consistent-hash routing by user | Pods are stateless, which is an asset. Nothing measured requires it below about 1,500 sessions per pod |
| Worker-based decoding for the main socket | Apply p99 is 5 ms. Cutting frames fixes more than moving them |
| Generic resume and replay for market events | Delete the dormant lifecycle ring instead of enabling it. Replay is for F only, at about 0.2 events/s |
| A protocol-level heartbeat replacing the application ping | It would keep frozen tabs subscribed. TCP keepalive plus a write timeout gives transport liveness without that side effect |
| Multi-region WS | The measured problem is volume, not distance (client RTT p50 about 108 ms) |
| A new binary delta wire format | Batching plus the existing msgpack and deflate is enough |

---

## 11. Risks and open questions

| Risk | Mitigation |
|---|---|
| Misplacing the conflation boundary shows users wrong positions | The §5.2 table is the contract. Anything not provably absolute stays F. `tier_changed` is split before bot ticks are paced |
| Presence-gating botd blanks the bots panel on a missed signal | TTL-refreshed presence key, not edge-triggered events. The race in §3.3 is fixed first. The gate touches S-class telemetry only |
| The hidden-tab pause silences trade notifications | C and F keep flowing while hidden, by design |
| Removing structural frames breaks a consumer nobody found | Per-kind flags; watch `rt_client_anomalies_total` and Discover card fill for a day per kind |
| Longer drains lengthen deploys | Only acceptable together with digest-filtered WS rollouts, which remove most WS rollouts entirely |
| Pacing adds up to one tick of latency to S | At most 100 ms, never applied to F, E or C |

Open, to be closed by Phase 0: whether the 30 s tail is wake-burst (0.4); the structural versus `discover_top` split (0.1); whether any reader of aggregate `bots:events` remains (0.10). Unverified and must be checked before acting on them: `price_publisher.rs:157` ignoring trade keyframes, the JWT double-dial, and the portfolio-refresh reopen gap.

---

## 12. Decision record

1. **Transport stays.** Redis pub/sub, two sockets, stateless pods, serialize-once fan-out.
2. **Four classes, three lanes, one pacing tick.** The existing keep-latest backlog becomes the normal path for S instead of an overflow path.
3. **Send nothing that has no consumer**, at the producer where possible and at the pod otherwise.
4. **Only user facts get sequence numbers and replay.** Market data recovers by snapshot.
5. **A deploy is a ramp.** At most one reconnect per session, and no WS rollout at all when WS did not change.
6. **Every session end names who ended it.**
7. **Order of work:** instruments, then waste and lifecycle, then semantics, then fact reliability, then scale on trigger. No phase starts until the previous gate is met in production metrics.
