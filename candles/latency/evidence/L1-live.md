# L1: live hot path latency, trade on chain to live bar frame leaving st-ws-server

Read-only. Code at `97913ebbf` (prod image `ff3b8dc23`, same candle/indexer/ws code). Prometheus read 2026-10-20 07:56Z (T = 1792482971). Raw PromQL and outputs: `L1-live.txt` (this folder). Port-forward 19181 stopped and checked with pgrep.

Labels: MEASURED (Prometheus or pod logs, query in L1-live.txt), CODE (file:line at 97913ebbf), INFERRED, ESTIMATE, UNKNOWN.

Paths: `laser` = crates/st-indexer/src/laser.rs, `sl` = crates/st-indexer-core/src/stream_latency.rs, `d` = crates/st-indexer/src/bin/st-indexerd.rs, `rf` = crates/st-indexer/src/terminal/room_feed.rs, `rooms` = terminal/rooms.rs, `rb` = terminal/room_bars.rs, `rbr` = fanout/room_bridge.rs, `lf` = fanout/live_fence.rs, `wsrb` = crates/st-ws-server/src/redis_bridge.rs, `mgr` = crates/st-ws/src/manager.rs, `wr` = crates/st-ws-server/src/ws_route.rs.

## 0. Headline

1. **The in-cluster live path is fast. Real cost from Helius frame to frame written on the browser socket is about 5 to 10 ms at p50 and 50 to 80 ms at p99.** The biggest in-cluster tail is the indexer ingest lane queue, not Redis or the ws tier. MEASURED (hop sums), ESTIMATE (sum).
2. **The `rt_hop_latency_seconds` jump since 10-16 is clock skew, not latency.** ws_received p50 went from 2 ms to 17-21 ms on 10-16 04-07Z and again on 10-19 20-22Z. Each jump hit every ws pod at once, then decayed about 1 ms per 3 h (a clock slew). Same-pod monotonic round trips (Redis publish, ws queue wait) stayed flat. Today one ws pod reads 17 ms and the other 2-3 ms. MEASURED; skew INFERRED. So E2's "7 ms p50, 23 ms p99" was skew-inflated. The pre-skew baseline (72 h to 10-16 03Z) is p50 2.6 ms, p99 11 ms, p99.9 24 ms.
3. **Nothing on the room path waits for confirmation, BlockMeta, the Clock sysvar or lane marks.** The room is fed synchronously inside the lane handler. Rooms drain on input ("instant flush"), not on the 250 ms tick. CODE.
4. **CPU throttling is zero.** st-indexerd throttled-period ratio 1.2e-6 (24 h), st-ws-server 1.3e-6. `IndexerCgroupUsageHigh` is a MEMORY alert (`memory.current / memory.max`), not CPU. MEASURED + CODE.
5. **The ingest tail comes from periodic lane stalls.** About 450 handler calls an hour take 50 ms or more (p50 96 ms, max 189 ms in the logs). The logged ones bunch at fixed seconds of every minute (:10.4 in 94 of 110 minutes, :15.4 and :45.4 every 30 s). That points to a periodic job holding something every lane needs. The job is UNKNOWN. MEASURED (logs).
6. **The browser tail (client_received p99 of 30 s or more) is not hidden tabs.** 34,206 of 34,366 frames over 30 s were from visible tabs (7 d). The client clock-offset estimate is wide (p90 1.0 s, p99 22 s), so the tail is most likely a measurement artifact. MEASURED; artifact INFERRED.

## 1. Hop-by-hop

Quantiles are 7 d unless marked. "pre-skew" = 72 h ending 2026-10-16 03Z.

| # | Hop | What it does | Code | p50 | p90 | p99 | p99.9 | Dominated by | Label |
|---|---|---|---|---|---|---|---|---|---|
| 0 | Trade in slot to frame at Helius | Slot execution, Helius replay, PROCESSED emit | provider | ~0.33 s from slot-start second (see 1.1) | | | | chain + provider | ESTIMATE |
| 1 | Helius emit to `stream.next()` | Network, HTTP/2, tonic decompress + decode, recv loop not polling | `sl`:1-50; observe `laser`:4708 | 0.38 ms (24 h 0.26) | 2.7 ms (24 h 0.47) | 37 ms (24 h 28) | 310 ms (24 h 173) | network / provider; cross-machine clock | MEASURED (`stream_wire_lag_ms{kind=tx}`) |
| 2 | Router to lane worker | Bounded mpsc per lane (cap 4096), 4 lanes by mint | `laser`:2181-2195, 2345-2355 (default 4), 3686-3850 | 0.33 ms (lane 0 0.65, 24 h) | 4.8 ms (lane 0 8.3) | 41 ms (lane 0 48, lanes 1-3 19) | 173 ms (lane 0 190) | queueing behind slow handler calls (HOL in lane) | MEASURED (`ingest_queue_wait_ms`) |
| 3 | Lane handler: parse + registry + choke point + room feed | Decode venue, settle block time (no wait), stamp rates/price, `feed_rooms_from_record`, `route_or_activate` (try_send) | `d`:281-296 (settle "never waits"), :359-365; `rf`:948-1035 | mean 0.75-0.81 ms per update | | 0.02 % of calls >= 50 ms | | processing | MEASURED (busy/updates) |
| 4 | Room mailbox wait + actor turn | mpsc cap 1024 per room; actor applies, reads card, drains when mailbox empty | `rooms`:4335, 4806-4877, 4976-4999 | not measured | | | | runtime scheduling; per-trade card snapshot clone | UNKNOWN; ESTIMATE ~1 ms p50, <=10 ms p99 from event-loop lag |
| 5 | Fold + drain | `LiveBarBook::fold`, `drain_with`: one `live_bars` per drain, all 14 lanes' dirty bars | `rb`:1379, 1644-1750 | not measured (in-memory, microseconds INFERRED) | | | | processing | CODE |
| 6 | Egress mpsc to bridge | One mpsc (cap 8192) for every room; the bridge is ONE task | `rooms`:4433, `rbr`:136-150 | not measured | | | | waits for the previous batch's round trip | ESTIMATE: mean <0.5 ms, max ~one round trip (5 ms p99) |
| 7 | Encode (stamps `pub_ms`) + EVALSHA publish | msgpack `to_vec_named` per frame; one fenced Lua EVALSHA per batch (mean 4 frames) | `rbr`:82-89, 169-216; `lf`:399-430 | 2.5 ms | 4.5 ms | 5.0 ms | edge | Redis round trip | MEASURED (`rt_publish_roundtrip_seconds`), monotonic |
| 8 | Redis to ws pod subscriber loop | pub/sub push; one serial loop per pod: copy payload, msgpack probe-decode, record | `wsrb`:1379-1475, 1579-1580 | pre-skew 2.6 ms | 4.7 ms | 11.4 ms | 24 ms | Redis delivery + ws worker scheduling | MEASURED (`hop=ws_received`, pre-skew) |
| 9 | Fan-out to sessions | Copy body to Arc, deflate once if ANY deflate session, scan all sessions, try_send | `mgr`:5977-6150 (deflate 5999, scan 6030), `send_or_backlog_tagged` 4189-4320 | inside 8/10 | | | | processing; wasted on 96 % unsubscribed frames | CODE + MEASURED (route counts) |
| 10 | Session queue to socket write | Per-session task, `sink.send` per frame, TCP_NODELAY on | `wr`:305-316, 871-881; `st-ws-server/src/main.rs`:733 | queue wait <5 ms for 99.56 % | | <5 ms (bucket floor) | 15 ms | queue | MEASURED (`rt_ws_queue_wait_seconds{room_bar}`) |
| 10b | Socket write itself | Kernel write; slow peers back-pressure only their own session | `wr`:305-316 | <5 ms for 99.86 % | | <5 ms | 16 ms; 0.02 % > 1 s | client link | MEASURED (`rt_ws_socket_write_seconds`) |
| 8-10 | Publish stamp to written | Sum of 8 to 10 | | pre-skew 2.6 ms | 4.7 ms | 14.7 ms | 32 ms | | MEASURED (`hop=ws_sent`, pre-skew) |
| 11 | Cloudflare + internet to browser | Edge hop (proxied WS) | n/a | RTT 41 ms (one way ~20 INFERRED) | RTT 145 ms | RTT 473 ms | RTT 3.9 s | network | MEASURED (`rt_client_network_rtt_seconds`) |
| 12 | Browser receive (publish to client_received) | Includes offset-corrected clock error | FE | 37 ms | 366 ms | >= 30 s (cap) | | network + clock error | MEASURED; tail UNKNOWN |
| 13 | Browser apply / render | Listeners / next paint | FE | 2.5 / 14 ms | 4.5 / 50 ms | 5 / 229 ms | 20 / 491 ms | main thread (260 k long tasks >= 50 ms in 7 d) | MEASURED |

Cross-check: in-cluster canary, pre-skew, room_bar: `hop=redis` p99 5.0 ms, p99.9 19 ms; `hop=ws` p99 16 ms, p99.9 37 ms. The ws tier adds about 11 ms at p99 and 18 ms at p99.9. MEASURED.

### 1.1 Chain time (trade to ingest)
* `st_indexer_ingest_lag_ms` = wall clock at the handler minus the trade's `block_time` (`d`:11644-11649). `block_time` is the slot's Clock sysvar unix_timestamp, which is whole seconds. CODE.
* 7 d: 17.0 % of samples < 500 ms, 66.6 % < 1 s, 99.96 % < 2.5 s; p50 833 ms. MEASURED. If the true delay is a constant d plus a uniform 0-1 s truncation, both the 500 ms and 1 s shares give d ≈ 0.33 s from the slot-start second to handler receipt. ESTIMATE. The 0.83 s p50 is mostly the 1-second rounding, not delay.
* Validator timestamp drift is inside this number too. There is no metric for (receipt minus true slot start). Measurement gap G1.
* `slot_status_delay_ms` (confirmed/finalized feed) p50 201 ms, p99 399 ms. MEASURED. The room path does not use it (CODE: the confirmation gate is in the ClickHouse writer only, A-write-path.md row 6).

## 2. Does the live room path wait for anything? (CODE)
* Confirmation gate: no. It sits in the writer (`ch.rs:22005-22036`). The room is fed at the choke point `send_trade_and_stamp_with_pool_mode` (`d`:281-365), before or beside the writer send.
* BlockMeta / Clock sysvar: no. `trade_block_time::settle` "never waits" (`d`:291-296). The tx arm asks the slot clock store first and interpolates otherwise (`d`:11605-11630).
* LaneMark: writer-side only (`laser`:3269-3279).
* Per-slot buffering: none for rooms. Exception: PumpSwap fills for a pool that is not yet routed are PARKED and replayed later (registry `pending_pumpswap`, `d`:4208; about 80 parks a second, `d`:2733; replay "up to two minutes", `d`:303). A freshly graduated pool's first fills can reach its room seconds to minutes late. No park-duration histogram exists. Gap G5.
* Pump.fun and PumpSwap sites build the room frame BEFORE the row (`rf`:27-29).
* Withholding: until a room's first seed lands, the straddle bucket of every lane coarser than 1 min is withheld (`rb`:1754-1767; 57.9 M/day per E2). This is a new-room delay (seed read), not steady-state latency.

## 3. Room actor and emission (CODE)
* Mailbox `ROOM_INPUT_CAP` 1024 (`rooms`:4335). Drop-newest with a `mailbox_drop` reset. 7 d `mailbox_full` drops: 0. MEASURED.
* Cadence: `TERMINAL_COALESCE_MS` default 250 ms (`rooms`:4385). `TERMINAL_ROOM_INSTANT_FLUSH` default ON (`rooms`:4395-4408). Neither is set in the deployment env (MEASURED, kubectl). The `trenchers-secrets` envFrom was not read (UNKNOWN). With instant flush ON, an input drains on the same actor turn once the mailbox is empty (`rooms`:4874-4876). A burst coalesces into one drain. No debounce is added. The 250 ms tick carries finality, heartbeats, seeds, reloads and redelivery only.
* Each trade's actor turn also reads the card again (`card_refresh::read` = registry `snapshot_state` clone, `rooms`:4867-4871). The producer side already did one snapshot in `feed_admitted` (`rf`:970). Two card clones per trade. Cost not measured.
* One `live_bars` per drain with every changed bar of 14 lanes (`rb`:1739-1749). Finality (`finals`) waits for `complete_to` (~41 s, F1 in REPORT). That is staleness, not update latency.
* Egress: single mpsc cap 8192 (`rooms`:4433). 7 d `egress_full` drops: 0. `rt_room_egress_depth` is 0 at every sample over 7 d. But it is sampled AFTER the bridge greedily takes up to 256 (`rbr`:150), so it cannot show waits under 256 frames. Gap G3.
* Bridge (`rbr`:136-216): one task, block on the first frame, take up to 256 more, encode each (msgpack named map plus `pub_ms`), one EVALSHA (fence script: GET leader key, then N PUBLISHes; `lf`:151-156, 399-430). One batch in flight at a time. MEASURED: 256 batches/s, 1,021 frames/s (mean ~4 per batch), round trip busy 14 % average, 30 % peak 5-min.
* `pub_ms` is stamped at encode, after the frame left the egress queue (`rbr`:82-89). So the egress wait, the actor time and the lane time before it are NOT in any hop metric. Gap G2.

## 4. st-ws-server (CODE + MEASURED)
* One `room_events_loop` per pod (`wsrb`:1379), serial. Every pod receives EVERY room frame. MEASURED: ~885 room msgs/s per pod (24 h average), peak ~1,950/s (5 min). Same pods also take pulse:events ~434/s, bots:events ~256/s, price:updates ~215/s.
* Per frame: payload copied to a Vec, msgpack probe decode of the whole body (`wsrb`:1579-1580), then `broadcast_room_frame_for_pool_as` (`mgr`:5977). That copies the body into an `Arc` and runs deflate (`Compression::fast`) **before checking whether any session holds that mint** whenever any deflate session exists on the pod (`mgr`:5999). Then it scans all sessions (`mgr`:6030).
* MEASURED 24 h route outcomes: delivered 8.76 M, no_subscriber 234.9 M (96 %), no_session 0.73 M, kicked 0.77 M. 18 of 20 sessions are `msgpack_deflate`. So about 96 % of frames are probed and compressed for nobody.
* Encoding: once per frame, shared by sessions: SharedBin for msgpack, shared deflate for deflate sessions, lazily built JSON twin (`mgr`:2161-2177). No per-session re-encode. permessage-deflate is not used. Compression is app-level raw deflate (`mgr`:1604-1625).
* Room frames are not paced (`BK_ROOM` is not in `is_paceable`, `mgr`:1071-1081). Hidden tabs are suppressed (`mgr`:4199-4207). The keep-latest `{mint}|bars` slot only matters under backpressure.
* Writer: one `sink.send` (feed + flush) per frame (`wr`:871-881). TCP_NODELAY is set on accept (`main.rs`:733). No Nagle delay. No write batching. That is fine for latency.
* Runtime: `#[tokio::main]` (`main.rs`:194). No TOKIO_WORKER_THREADS. CPU limit 1, request 300m (MEASURED). tokio sizes workers from the cgroup quota (num_cpus), so **one worker thread per pod** runs every subscriber loop and every session writer. INFERRED, high confidence; no runtime metric exported. CPU use 0.46 cores average, 0.75 peak 5-min. MEASURED. That busy share is consistent with the canary's extra ~11 ms at p99 on the ws hop.
* Replicas: 2 now (E2 saw 3). Session queue depth p99.9 = 0 (7 d). MEASURED.

## 5. Tail sources

| Source | Evidence | Effect | Label |
|---|---|---|---|
| Periodic lane stalls (~100 ms at :10.4 every minute, :15.4/:45.4 every 30 s) | 324 logged slow-handler lines in 110 min; second-of-minute :10.4 x94, :15.4 x57, :45.4 x49; elapsed p50 96 ms, p90 127, max 189 (logs are rate-limited to 1 per second). Counter: lane 0 3,728/day, lanes 1-3 ~2,300/day each | Every frame queued behind a stall waits up to its length: the ingest queue p99 (19-48 ms) and p99.9 (120-190 ms) | MEASURED; culprit UNKNOWN. Candidates: 60 s and 30 s sweeps in st-indexerd (for example the holder-book LRU at `d`:26249-26263). Settling read: correlate the slow-handler log with each periodic task's start log |
| Load | Hourly queue-wait p99: ~15-19 ms at 400 upd/s, 30-50 ms at 650-850, 93-99 ms worst hours (10-14 03Z, 10-15 23Z) | Tail grows with traffic | MEASURED |
| Deploy / boot replay | Queue wait p99 576 ms in the 5 min after the 10-15 20:40Z roll; saturation counter 534 in 7 d | Seconds at boot | MEASURED |
| Lane 0 is the hot lane | 254 upd/s vs ~120 on lanes 1-3; busy 20.5 % (peak 5-min 46 %) vs ~9 % | Lane 0's queue tail is 2.5x the others | MEASURED. INFERRED: lane 0 takes the broadcast BlockMeta plus multi-mint / unrouted txs |
| Tokio scheduling (ingest runtime) | 6 ingest workers (cpu limit 7); busy 1.85 of 6 on average; global queue p99 1-2, max 81; 1 s tick overshoot p99 4-14 ms, max 39-62 ms (1.06 s at boot) | ~1 ms typical, ~10 ms p99 on room actor and lane wake-ups | MEASURED; effect ESTIMATE |
| Shared locks across rooms | Rooms are a DashMap directory; `viewer_open` mutex only on room open; per-room publish mutex has no await | No cross-room lock on the trade path found | CODE |
| Slow ClickHouse read blocking rooms | Seeds, reloads and pool reads are `tokio::spawn`ed off the actor (`rooms`:4933-4965); results come back by channel | A slow read does not block a room's live drain | CODE |
| Redis single connection | One bridge connection, one batch in flight; round trip p99 5 ms, flat for 7 d | <= 5 ms HOL per frame | MEASURED |
| ws single worker + firehose | ~1,900 msgs/s per pod on 1 worker; 96 % of room frames deflated and probed for nobody | ~11 ms at p99, ~18 ms at p99.9 (canary redis vs ws) | MEASURED; cause INFERRED |
| Allocator pauses | Default build = system glibc malloc plus a tracking allocator (`alloc.rs`:63-80); jemalloc is behind a cargo feature, default off | No purge-pause evidence | CODE; prod feature UNKNOWN |
| Arc clone with tee on | `ST_TEE_ENABLE=true` (MEASURED). While the tee holds a reference, the worker deep-clones the protobuf (`laser`:3819-3820) | Per-frame copy, size UNKNOWN; inside the 0.8 ms handler mean | CODE |
| Clock skew | Per-pod ws_received p50 2 vs 17 ms at the same moment; monotonic metrics flat | Inflates every cross-pod hop metric by 0-20 ms | MEASURED / INFERRED |

## 6. CPU throttling (MEASURED)
| Pod | Limit / request | Use avg / peak 5 m (24 h) | Throttled periods 24 h / 7 d | Throttled s per hour |
|---|---|---|---|---|
| st-indexerd | 7 / 3 cores | 2.71 / 3.68 | 1.2e-6 / 1.6e-5 | 0.00004 |
| st-ws-server (2 pods) | 1 / 0.3 core | 0.46 / 0.75 (sum of pods) | 1.3e-6 / 1.3e-6 | 0.0005 |

`IndexerCgroupUsageHigh` = `st_indexer_cgroup_usage_ratio > 0.85`, and that gauge is `memory.current / memory.max` (`daemon_metrics.rs`:1611-1618). It is not a CPU signal. Throttling plays no part in live latency.

## 7. Avoidable delays, ranked by end-to-end ms (all ESTIMATE unless marked)

| # | Delay | Where | Benefit | Matters end to end? |
|---|---|---|---|---|
| 1 | Periodic ~100 ms lane stalls | Unknown periodic job vs ingest lanes | p99 ingest queue ~20-48 ms to ~5 ms; p99.9 120-190 ms to ~20 ms | Yes for the in-cluster tail. It is the largest in-cluster term at p99 and above. Small next to the browser network (RTT p50 41 ms) |
| 2 | Lane 0 imbalance | Router: BlockMeta broadcast plus pinned txs on lane 0 | Lane 0 p90 8 ms vs 3.7 ms on the others: ~4 ms p90, ~30 ms p99 for mints on lane 0 | Minor |
| 3 | ws tier: 1 worker, every pod decodes and deflates every frame | `mgr`:5999 deflate before the subscriber check; firehose subscribe | ~10 ms at p99, ~15 ms at p99.9 (canary ws minus redis); CPU drops by a large share of 96 % wasted work | Minor at p50, visible at p99 |
| 4 | Frames for unviewed warm rooms published at all | Rooms with no viewer still drain to Redis (2,101 rooms, 15 viewed) | Smaller bridge batches and less Redis/ws work; <1 ms on the hot path | No for latency; yes for CPU |
| 5 | Two card snapshot clones per trade | `rf`:970 and `rooms`:4867 | Sub-ms per trade (UNKNOWN size) | No |
| 6 | PumpSwap park on unrouted pools | registry pending_pumpswap | Seconds to 2 min for the first fills of a new pool | Yes for graduation moments; not measured (G5) |
| 7 | 250 ms tick | Only if instant flush were OFF | 0 today (flush ON by default) | No |
| — | Not avoidable by us | Chain plus provider (~0.33 s), internet plus Cloudflare (RTT p50 41 ms) | — | They dominate p50 end to end |

## 8. Measurement gaps
* G1: no (receipt minus true slot time) metric; `ingest_lag_ms` has 1 s resolution.
* G2: nothing measures ingest receipt to `pub_ms` for bars (lane, handler, mailbox, actor, egress). `RoomTrade.ingest_ms` exists (`rooms`:419, 1009-1015) but only the browser reads it (`rt_client_ingest_to_applied`). A server-side histogram `pub_ms - ingest_ms` at the bridge would close this.
* G3: `rt_room_egress_depth` is sampled after the greedy drain (always 0); no egress wait histogram.
* G4: RT buckets start at 5 ms (`metrics_realtime.rs`:384-386), so ws queue wait and socket write p50 are interpolation. Add 0.5/1/2 ms buckets.
* G5: no PumpSwap park-duration histogram.
* G6: no ws-server tokio metrics (workers, busy, loop lag).
* G7: cross-pod hops are clock-skewed (now 0 to 20 ms). Track node clock offsets (node_timex_offset is ~0 on every node, so the skew is between nodes and not visible to node exporter), or report pod-local monotonic segments.
* G8: client_received tail is not trustworthy with clock offsets up to p99 22 s.
* G9: room actor per-turn time and mailbox wait are not measured.
* G10: the slow-handler log is rate-limited to 1 per second and has no "what else was running" field.
