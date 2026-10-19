# E2: candle latency, freshness and delivery (prod, read-only)

Read on 2026-10-19 at 16:28Z (T = 1792427315). Windows: 24 h = 10-18 16:28Z to 10-19 16:28Z. 48 h = from 10-17 16:28Z. Raw queries and outputs are in `E2-metrics.txt`. Sources: Prometheus (namespace="trenchers"), Loki, PostHog, kubectl. ClickHouse was not queried.

Labels: MEASURED = read from a metric or log. INFERRED = a reading plus reasoning. ESTIMATE = arithmetic on measured numbers. UNKNOWN = no data.

Histogram note: a quantile can only land inside a bucket. Where p99 sits on a bucket edge, the table also gives the share above that edge.

## 1. Baseline per stage (24 h unless stated)

| # | Stage | Metric | p50 | p90 | p99 / tail | Label |
|---|---|---|---|---|---|---|
| 1 | Helius wire (tx frames) | `st_indexer_stream_wire_lag_ms{kind=tx}` | 0.26 ms | 0.47 ms | 35 ms | MEASURED |
| 2 | Slot status feed | `st_indexer_slot_status_delay_ms` | 201 ms | 361 ms | 399 ms | MEASURED |
| 3 | Block meta delivery | `st_indexer_blockmeta_delivery_lag_seconds` | 0.91 s | 1.39 s | 1.55 s | MEASURED |
| 4 | Pipeline ingest lag | `st_indexer_ingest_lag_ms` | 0.83 s | 2.0 s | 33 % above 1 s; 0.007 % above 2.5 s | MEASURED |
| 5 | Indexer publish lag | `st_indexer_publish_lag_ms` | 5 ms | 10 ms | 184 ms; 0.03 % above 1 s | MEASURED |
| 6 | block_time to ClickHouse commit, live lane | `st_indexer_ch_ingest_freshness_seconds{producer=live}` | 3.9 s | 8.3 s | 28.6 % above 5 s; 0.02 % above 10 s | MEASURED |
| 6b | same, gap_heal lane | same `{producer=gap_heal}` | 549 s | 1,618 s | 60,570 s | MEASURED |
| 6c | same, catch_up lane | same `{producer=catch_up}` | 1,409 s | 62,117 s | 83,972 s | MEASURED |
| 7 | Candle `complete_to` lag (24 h) | `st_indexer_candle_complete_to_lag_seconds` sampled 30 s | 41 s | 44 s | 536 s; max 1,159 s | MEASURED |
| 7b | same, 48 h | same | 41 s | 44 s | 420 s. Above 120 s for 117 of 5,760 samples (2.0 %, about 58 min). Unproven (-1) 5 samples | MEASURED |
| 8 | Durable watermark age | `st_indexer_watermark_age_secs` | 9 s | 19 s | 44 s; max 589 s | MEASURED |
| 9 | Watermark lag | `st_indexer_watermark_lag_slots` | 207 slots | 218 | 233; max 2,750 | MEASURED |
| 10 | Live-committed frontier behind tip | `st_indexer_live_frontier_slots_behind` | 161 slots | 171 | 190; max 398 | MEASURED |
| 11 | HTTP candles, all | `st_indexer_candles_request_duration_seconds` | 27 ms | 82 ms | 233 ms | MEASURED |
| 11b | by source | same | usd 25 ms, mixed 36, mv 33, page 81, raw 81, ring 0.25 | usd 69, mv 108, raw 208 | usd 200, mv 414, raw 838 ms | MEASURED |
| 11c | slowest resolutions | same | 30m 179 ms, 720 216 ms | 30m 452, 720 455 | 30m 926, 5m 846, 720 837 ms | MEASURED |
| 12 | Candle read by path | `st_indexer_candle_read_seconds` | mv_1s 18 ms, mv_1m 45, ring_partial 37, trades 38 | mv_1m 150 | mv_1m 441, trades 230 ms | MEASURED |
| 13 | Indexer to Redis round trip | `rt_publish_roundtrip_seconds{channel=room:events}` | 2.5 ms | 4.5 ms | 5.0 ms | MEASURED |
| 14 | Publish stamp to ws-server | `rt_hop_latency_seconds{hop=ws_received,room_bar}` | 7.2 ms | 9.9 ms | 23 ms | MEASURED |
| 14b | same, candle_lane | same | 20 ms | 40 ms | 79 ms | MEASURED |
| 15 | Publish stamp to canary (in cluster) | `rt_canary_latency_seconds{hop=ws,room_bar}` | 7.4 ms | 9.9 ms | 24 ms | MEASURED |
| 16 | Publish stamp to browser receive | `rt_client_latency_seconds{hop=client_received,terminal,room_bar}` | 43 ms | 666 ms | 22.6 s | MEASURED |
| 16b | same, room_trades | same | 39 ms | 815 ms | 24.4 s | MEASURED |
| 16c | same, candle_lane (n=560) | same | 113 ms | 490 ms | 2.1 s | MEASURED |
| 17 | Browser apply / render (room_bar) | `hop=client_applied` / `client_rendered` | 2.5 ms / 19 ms | 4.6 / 81 ms | 6 / 239 ms | MEASURED |
| 18 | Ingest to client apply (terminal) | `rt_client_ingest_to_applied_seconds` | 43 ms | 720 ms | 20.2 s | MEASURED |
| 19 | Subscribe to first frame, server (room_trades, producing, n=758) | `ws_subscribe_to_first_frame_seconds` | 0.37 s | 3.1 s | 16.6 s | MEASURED |
| 19b | same, room_bar producing (n=859) | same | 0.28 s | 0.89 s | 6.1 s | MEASURED |
| 20 | Subscribe to first frame, client (bar / trades) | `rt_client_room_first_frame_seconds` | 0.25 / 0.31 s | 0.86 / 3.1 s | 2.8 / 26 s | MEASURED |
| 21 | Subscribe ack, client | `rt_client_room_ack_latency_seconds` | 0.21 s | 1.48 s | 4.8 s | MEASURED |
| 22 | Canary ack to first trades | `rt_canary_subscribe_to_first_trades_seconds` | 0.44 s | 4.9 s | 120 s (cap) | MEASURED |

What the table says, in plain words:
- Chain to ClickHouse commit takes about 4 s at the median on the live lane. MEASURED.
- The candle `complete_to` watermark trails wall clock by about 41 s almost all the time. The 40 s sits after ingest, not inside it: the live commit is about 4 s and the durable watermark row about 9 s old. INFERRED. Other lanes own the cause.
- Inside the cluster the live path is fast: about 7 ms to the ws-server and 24 ms at p99. MEASURED.
- The slow part is the last mile and the browser. The median is 43 ms, but p90 is 0.7 s and p99 is 22 to 24 s. INFERRED: background tabs and mobile networks. The in-cluster canary has no such tail.
- The HTTP candle endpoint is fast: 233 ms at p99. Only 34 requests took more than 1 s in 48 h (Loki "SLOW terminal request"), and they came in bursts of 5 to 8 inside the same second. MEASURED. INFERRED: the frontend fires parallel requests on chart mount.

## 2. Candle availability (24 h)

| Item | Number | Label |
|---|---|---|
| HTTP candle requests (`st_http_candles_total`) | 101,579 (usd 70,752, sol 30,826, quote 0) | MEASURED |
| by resolution | 1S 80,372 (79 %), 60 7,411, 5S 6,122, 1 2,883, 15S 1,896, 5 1,141 | MEASURED |
| by source | usd 70,580, mv 18,864, mixed 10,654, raw 593, page 484, ring 13, error 0 | MEASURED |
| ClickHouse chart_1s queries | 212,405, about 2.1 per HTTP request | MEASURED; ratio ESTIMATE |
| Room seed reads | 124,417 ok, 0 error, 0 timeout (10-17 had 667 errors and 236 timeouts) | MEASURED |
| Seeds per hour, 48 h | 7 to 38,039; follows HTTP candle traffic hour by hour | MEASURED; link INFERRED |
| Ring hits / misses / cold / arm misses | 10,787 / 19,550 / 475 / 4,500. Hit rate 35 %. 136 entries, 5.4 MB of a 64 MB cap | MEASURED |
| Ring invalidations / evictions / refused | 52 / 3,844 / 0 | MEASURED |
| Coalescer flights / joins | 163,509 / 65 (0.04 % joined) | MEASURED |
| Candle reads by path | mv_1s 147,720, mv_1m 12,683, ring_partial 10,670, trades 2,802, ring_full 13. No errors | MEASURED |
| API provisional bars | clickhouse 821,982, room 185,854, memory 19,889 | MEASURED |
| Bars bridged (open set to previous close) | api 495,269, room 304,492 | MEASURED |
| Room bars withheld | before_coverage 57.9 M, revised_open 3.67 M, unpriced_head 182,500 | MEASURED |
| Room bar resets | revision 8,367, retraction 1,281, late_trade 87, reload_removed 11 | MEASURED |
| OHLCV rejects | room reopened_closed 4; api 0 | MEASURED |
| Candle repairs | queued 799, done 799, failed 0. Revisions with no room: candle_repair 510, gap_heal 4,161 | MEASURED |
| `CandleFoldParityFailed` (critical) | fired 10-17 16:28Z to 10-18 09:12Z (1,005 min). Gauge reads 0 now | MEASURED |

Plain words:
- The coalescer does almost nothing: 65 joins in 163 k flights. MEASURED.
- The ring serves about 13 full answers a day. The rest is ClickHouse. MEASURED.
- Seed reads (124 k) exceed HTTP candle requests (102 k). INFERRED: every chart open also seeds a room, so read amplification is about 2 to 3 ClickHouse reads per chart open.

## 3. Live path: delivery, drops, reconnects (24 h)

| Item | Number | Label |
|---|---|---|
| Ingest gate drops | not_viewed 1.37 M (by design), room_evicted 1,982, unknown_mint 174, no_card 9 | MEASURED |
| WS-012 lag drops (`reason=lagged`) | produced room_stats 326,843; published other 45,323. Only in two bursts: 10-18 13:00Z (40,155) and 10-19 10:00Z (380,942), both at deploys. 0 in every other hour of 48 h | MEASURED |
| quality_floor (published) | 1.12 M | MEASURED |
| Conflated at ws_sent | 686,240, almost all pulse. Room frames: 27 | MEASURED |
| ws frames dropped (all classes) | 0 | MEASURED |
| Room resyncs | dropped_n 2, seq_gap 0 (48 h: same) | MEASURED |
| Room frame verdicts | ok 146.9 M, unsequenced 70.7 M, reset 5,623, dup 305, gap 0 | MEASURED |
| Frame routing | delivered 8.32 M, kicked 658 k, no_session 878 k, no_subscriber 208 M, encode_skipped 0 | MEASURED |
| Hidden-tab suppression | bot 43.5 M, pulse 7.8 M, control 1.9 M, price 44 k. Sessions hidden 24 of 29 active at T | MEASURED |
| Redis subscriber reconnects | 0 | MEASURED |
| Session ends | client_close_normal 920, server_reaped 415, io_error 387, client_close_other 61, write_timeout 51 | MEASURED |
| Rooms | active 2,101, cap 2,000, viewed 15. LRU evictions 66,872 (about 46 a minute), lru_viewed 0, viewed teardowns 0 | MEASURED |
| Viewer opens | existing 58,992, created 75, unknown_mint 174, over cap 0 | MEASURED |
| Server subscribe outcomes | accepted 943, rejected_cap 0. ended_silent: never 2, producing 0 | MEASURED |
| Control frames | epoch 17,278, status 8,484, gap_heal 7,942, loss 50, rollover 1 | MEASURED |
| `PulseLossForceRefreshStorm` | 05:09 to 05:18Z on both 10-18 and 10-19. Same time each day | MEASURED; daily job INFERRED |
| Canary tape | 26 missing of 1.03 M checked (0.0025 %). All 26 in post_rotation, steady 0. Misses in 10-18 03, 13, 15Z, 10-19 00 and 10Z | MEASURED |
| Canary anomalies | reset 10 (room_trades 9, room_stats 1) | MEASURED |
| Client sockets | open 1,699, close 1006 1,976, reconnect_scheduled 2,050, stale_close 485, handshake_timeout 25, subscribe_error 39 | MEASURED |
| Client stalls | silent_60s 254, silent_300s 179. Most on surface=other; terminal 22 + 9 | MEASURED |
| Client room state | live 22,374 s, idle 202,475 s, dead 12,506 s (5.3 % of open time; 1.1 % on 10-05) | MEASURED |
| Client dead spike now | terminal dead 928 to 2,904 s per 15 min from 10-19 15:00Z onward. Canary clean, ws_active 24 to 32 | MEASURED. INFERRED: 1 to 3 hidden or stuck tabs (FINDINGS P1b-12 pattern) |
| Client seq_gap anomalies | 118 | MEASURED |
| Client subscribes | acked 639, lost 2, rejected 0 | MEASURED |

## 4. Freshness incidents and deploy correlation (48 h)

Deploys (ReplicaSets): 10-18 13:00Z all four services (a015b61d0). 10-18 14:59Z st-indexerd only. 10-19 10:15Z all four (97913ebbf). One extra ws-server pod started 10-19 12:45Z. No container restarts. ClickHouse last restarted 10-16 20:49Z, Redis 09-27. MEASURED.

| Time (Z) | complete_to peak | Cause | Other signals | Label |
|---|---|---|---|---|
| 10-17 20:00 | 320 s, one sample | none found | no resubscribes | MEASURED; cause UNKNOWN |
| 10-18 13:05 to 13:15 | 425 s | deploy 13:00 | 40 k lag drops, canary misses, `RealtimeEventsDropped` | MEASURED |
| 10-18 15:05 to 15:10 | 457 s | indexer deploy 14:59 | canary 15 misses | MEASURED |
| 10-18 17:12 to 17:33 | 1,099 s | Helius stream silent | 13 resubscribes, ledger frontier stall, watermark age 469 s, `HeliusStreamSilent` 17:15 to 17:20, `ClickHouseWriterStalled` 17:14 to 17:20, then `WsColdOpenSlow` 17:51 to 18:24 | MEASURED |
| 10-19 10:20 to 10:25 | 378 s | deploy 10:15 | 381 k lag drops, canary 18 misses | MEASURED |
| 10-19 11:07 to 11:19 | 573 s, climbing 60 s a minute | no deploy, no ingest stall | 2 resubscribes; live freshness flat at 4 s; watermark age 9 s; 0 ClickHouse errors | MEASURED. INFERRED: `complete_to` can freeze about 12 min while ingest is healthy |

Plain words:
- Every deploy freezes `complete_to` for 5 to 10 minutes and causes the only lag drops and almost all canary misses. MEASURED.
- One provider outage (10-18 17:12Z) froze it for 20 minutes. MEASURED.
- One freeze (10-19 11:07Z) had no outside cause. INFERRED: it is internal to the watermark logic. A lane that owns `complete_to` should look at it.
- Outside these events, `complete_to` sits at 37 to 44 s all day. MEASURED.

## 5. Frontend telemetry

- PostHog has no chart or WS telemetry in the window. MEASURED. `ws:feed_stale` and `ws:feed_recovered` last arrived 09-21. `perf:terminal_first_paint` last arrived 09-18, `perf:route_transition` 10-05, `perf:web_vital` 10-13. Terminal pageviews still arrive (751 in 48 h), so the capture path works. The FE events stopped being sent. INFERRED.
- Last known PostHog baseline (08-27 to 09-18, `perf:terminal_first_paint`): mint plan n=7,947, p50 127 ms, p90 618 ms, p99 2.1 s. denom plan n=807, p50 88 ms, p99 1.9 s. Back then `ws:feed_stale` split as price 8,021, trades 4,299, positions 6. MEASURED, but stale.
- The only live FE telemetry is `POST /telemetry/realtime`, turned into `rt_client_*` in Prometheus (tables 1 and 3). It covers receive, apply and render latency, first frame, ack, dead/idle/live seconds, stalls, socket events and seq anomalies. MEASURED.
- Missing on the FE: chart load time (mount to first bar painted), the HTTP candle fetch time seen by the browser, bar gaps or missing bars as the user sees them, and live-to-history mismatch after a refetch. UNKNOWN: no event exists.
- Sample size is small: 15 viewed rooms and 24 to 32 sockets at T. MEASURED. So one stuck tab moves `dead` seconds a lot.

## 6. Observability inventory

| Area | Exists | Missing |
|---|---|---|
| Candle freshness end to end | `complete_to_lag_seconds` gauge; live ClickHouse freshness histogram; client ingest_to_applied | No alert on `complete_to`. No per-mint freshness. No chain-slot to bar-visible metric |
| Missing or late candles | withheld, bridged, provisional, reset and revision counters; fold parity gauge; canary tape (trades only) | No canary for bars or candle history. No count of empty buckets served. No late-bar age histogram |
| History vs live mismatch | room_bar_reset{revision}, candle_revisions_total, fold mismatches | No check that compares a room bar with the HTTP bar for the same bucket |
| Read amplification | st_http_candles_total, chart_1s query count, seed reads, coalescer | No per-request ClickHouse read count. No link from seed to the request that caused it |
| Cache hit/miss, invalidation | ring hits, misses, cold, arm misses, invalidations, evictions, bytes | No hit rate per resolution or per source. No alert |
| Seed frequency, watermark lag | seed reads by outcome; watermark age, lag and frontier gauges | No seed latency histogram. No seed reason label. No alert on seed rate |
| WS delivery and recovery | rich: drops by hop and reason, resync, seq verdicts, T48, canary, sessions, hidden | Lag drops have no alert keyed to room_bar or candle_lane. No recovery-time histogram after a resync |
| FE chart load, update lag | rt_client_latency, first_frame, state seconds | No chart-ready time. PostHog perf and ws events silent since 09-18 to 10-13 |
| Correctness reconciliation | CandleFoldParityFailed (rungs vs raw trades, sampled) | No served-bar vs ClickHouse audit. No room-vs-API audit. No canary on 1S/1m bars |
| Alert hygiene | many realtime rules | 5 rules fire all the time (see section 7), which hides real signal |

## 7. Existing alerts touching candles, ws or freshness

Candle-specific (prod): `CandleFoldParityFailed` (critical), `StIndexerdCandleRawScans`, `StIndexerdCandleMvServingNothing`, `StIndexerdCandleReadLatency` (p95 above 2 s), `StIndexerdCandleTrustBehindReadEdge`, `PulseLossForceRefreshStorm` (control frames trigger=loss above 20 in 10 min), `ClickHouseAthSeedErroring`. No rule reads `complete_to`, room_seed, the ring, the coalescer, `st_http_candles` or the request-duration histogram. MEASURED (grep count 0 for each).

Freshness: `IndexerIngestLagHigh` (p90 above 10 s), `IndexerIngestLagRising`, `IndexerPublishStalled`, `IndexerFreshnessBudgetBurnFast` and `Slow`, `IngestWatermarkLagSustained` (above 300 slots), `ClickHouseWriterStalled`, `ClickHouseTableStaleWatermark`, `HeliusStream*Silent`, `IndexerStreamSilenceStopped`.

Realtime and ws: 54 rules (`Realtime*`, `Ws*`, `RtCanaryTapeLoss`). Key ones: `RealtimeWsNotDeliveringRoomFrames` (critical), `RealtimeRedisSubscriberHung` (critical), `RealtimeRoomTradesStaleAtWs`, `RealtimeEventsDropped`, `WsColdOpenSlow`, `WsSubscribeSilentOnLiveRoom`, `RtCanaryTapeLoss`.

Firing minutes in 48 h (`ALERTS`, 1-min steps), MEASURED:

| Alert | Minutes of 2,880 | Note |
|---|---|---|
| RealtimeRoomFramesUndeliverable | 2,880 | always on |
| RealtimeRoomFramesUnsequenced | 2,880 | always on (P1b-13) |
| RealtimeRoomsEvictedUnderWatch | 2,863 | always on, lru_viewed 0 |
| IndexerGapQueueRangeStale | 2,879 | always on |
| RealtimeRoomsAtCapacity | 2,082 | by design |
| IndexerCgroupUsageHigh / Critical | 2,132 / 1,893 | |
| IndexerRestartGapUnhealed | 1,562 | |
| RealtimeUsersSlowerThanCanary | 1,092 | |
| CandleFoldParityFailed | 1,005 | 10-17 16:28Z to 10-18 09:12Z |
| RealtimeClientReconnectSpike | 431 | |
| StIndexerdCandleRawScans | 105 | 10 short episodes |
| RealtimeSubscribeFailures | 46 | |
| RealtimeEventsDropped | 45 | the two deploys |
| WsColdOpenSlow | 34 | 10-18 17:51Z to 18:24Z, after the Helius outage |
| PulseLossForceRefreshStorm | 19 | 05:09Z daily |
| ClickHouseWriterStalled / HeliusStreamSilent | 8 / 7 | 10-18 17:14Z |

## 8. Method notes

- `pq.sh` hardcodes port 19171 when no time is given. Every call here passed T, so PQ_PORT=19172 was used. MEASURED.
- The p99 values for ingest lag and live freshness sit on bucket edges (2.45 s and 9.8 s). Use the share-above-edge numbers instead. MEASURED.
- Port-forwards to Prometheus (19172) and Loki (19173) were stopped and checked with pgrep. MEASURED.
- PostHog property blobs with user data were removed from the raw file.
