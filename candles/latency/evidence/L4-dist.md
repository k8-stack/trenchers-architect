# L4: end-to-end latency distribution, tail and jitter (prod, read-only)

Read on 2026-10-20 at 07:50Z (T = 1792482600). Windows: 24 h = 10-19 07:50Z to 10-20 07:50Z. 7 d = from 10-13 07:50Z. Prometheus retention is 45 d or 28 GiB; the oldest sample is 2026-10-03 06:59Z (17 days). Raw queries are in `L4-dist.txt`. Sources: Prometheus (namespace="trenchers"), code at `solana-terminal 97913ebbf` and `trenchers_fe eb0431013`. No ClickHouse, no Loki, no PostHog (E2 showed PostHog has no WS or chart events since September).

Labels: MEASURED (metric read), CODE (read in code), INFERRED (measured plus reasoning), ESTIMATE (arithmetic on measured numbers), UNKNOWN.

Histogram note: every quantile is interpolated inside a bucket. The browser ladder is 5, 10, 25, 50, 100, 250, 500 ms, 1, 2.5, 5, 10, 30 s, then +Inf. A quantile that lands above 30 s is shown as ">30 s" (Prometheus prints 30). Where that happens, the share above an edge is given too.

## 1. What the clocks measure (CODE)

| Metric | Clock starts | Clock stops | Skew handling |
|---|---|---|---|
| `st_indexer_stream_wire_lag_ms{kind=tx}` | Helius `created_at` stamp on the frame | indexer `stream.next()` returns it | two machines' NTP clocks; negative clamps to 0 and counts as skew (`stream_latency.rs` header) |
| `st_indexer_ingest_lag_ms` | BlockMeta `block_time` (Clock sysvar, 1 s resolution) | hot handler after block_time resolves | none needed (pod clock vs chain time). Biased up by 0 to 1 s of truncation, mean 0.5 s (`latency.rs`, `stream_latency.rs` header) |
| `st_indexer_publish_lag_ms` | `PulseEvent` created | Redis PUBLISH done on `pulse:events` | same pod. **Pulse path only, not room or candle frames** |
| `st_indexer_ch_ingest_freshness_seconds{producer=live}` | trade block_time | ClickHouse INSERT committed | 1 s block_time bias as above |
| `rt_publish_roundtrip_seconds{channel=room:events}` | room bridge PUBLISH sent | Redis ack | same pod |
| `rt_hop_latency_seconds{hop=ws_received}` | room frame `pub_ms`, stamped by the indexer room bridge just before PUBLISH | ws-server subscriber decoded it | two pods' clocks; negatives clamp to 0 (`observe_latency_from_stamp`) |
| `rt_hop_latency_seconds{hop=ws_sent}` | same `pub_ms` | frame written to one browser socket | same |
| `rt_client_latency_seconds{hop=client_received}` | `pub_ms` | browser `onmessage` decode (`Date.now()`) | offset = MIN over the last 20 pings of (browser receive - ws pod `now_ms`). Removes skew but also one one-way network delay, so values are UNDERSTATED by about RTT/2 (FE `noteClockSample`). Not skipped when hidden |
| `hop=client_applied` | socket receive (`performance.now`) | last listener returned | one clock |
| `hop=client_rendered` | socket receive | next animation frame (sampled, one pending per event type) | one clock |
| `rt_client_ingest_to_applied_seconds` | room tape row `ingest_ms` = the moment the indexer took the tx off the Helius stream | browser tape listener applied the row | same offset as above, understated by about RTT/2. **Skipped while the tab is hidden.** Trades rows only |
| `rt_client_delivery_class_total` | one count per `client_received` sample | | visibility at receive; `burst` = first frame after a 5 s socket gap plus the 2 s after it |

Answers to the question "is there a chain-to-browser metric": **No.** The longest real clock is Helius receive to browser applied (`ingest_to_applied`), for trade rows only. Nothing measures chain to a bar painted. MEASURED (metric list) and CODE. The chain leg can only be added from `ingest_lag` (1 s resolution). No metric covers ingest to room publish directly. CODE.

Other CODE facts that bound the numbers:
- Rooms flush on the same actor turn as the input (`TERMINAL_ROOM_INSTANT_FLUSH` default on, not set in prod env). The 250 ms timer only carries heartbeats and reads. CODE + prod env MEASURED.
- The browser reports once per 60 s per tab (`RT_REPORT_INTERVAL_MS`). On a 429 or failed post, counters fold into the next report. So a Prometheus timestamp is the report time, not the frame time. CODE.

## 2. Per-stage percentile table

All MEASURED. n = samples in the window. Browser rows are surface=terminal, env=production.

| Stage | Window | n | p50 | p90 | p95 | p99 | p99.9 |
|---|---|---|---|---|---|---|---|
| Helius wire (tx) | 24 h | 48.2 M | 0.26 ms | 0.47 ms | 0.50 ms | 28 ms | 173 ms |
| | 7 d | 344 M | 0.38 ms | 2.7 ms | 5.0 ms | 37 ms | 312 ms |
| block_time to ingest | 24 h | 48.2 M | 0.83 s | 2.05 s | 2.27 s | 2.46 s (edge) | 2.50 s |
| | 7 d | 456 M (bucket count) | 0.83 s | 2.05 s | 2.28 s | 2.46 s (edge) | 2.50 s. Above 2.5 s 0.037 %, above 10 s 0.020 % |
| PROCESSED to CONFIRMED (slot status) | 7 d | 5.56 M | 201 ms | 358 ms | 381 ms | 399 ms | 582 ms |
| BlockMeta delivery vs block_time | 7 d | 2.78 M | 0.91 s | 1.39 s | 1.45 s | 1.59 s | 1.97 s |
| Pulse publish lag (not candles) | 24 h | 43.5 M | 5.4 ms | 9.7 ms | 18 ms | 192 ms | 631 ms |
| | 7 d | 301 M | 5.4 ms | 9.7 ms | 18 ms | 239 ms | 883 ms |
| block_time to ClickHouse commit (live) | 24 h | 21.1 M | 3.98 s | 8.3 s | 9.2 s | 9.8 s (edge) | 10.0 s |
| | 7 d | 134 M | 3.90 s | 8.2 s | 9.1 s | 9.85 s (edge) | 20 s. Above 10 s 0.15 %, above 30 s 0.024 % |
| Redis PUBLISH room:events | 7 d | 149 M | 2.5 ms | 4.5 ms | 4.8 ms | <5 ms (edge) | 21 ms |
| pub_ms to ws-server, room_bar | 24 h | 80.2 M | 8.2 ms | 24 ms | 35 ms | 47 ms | 50 ms |
| | 7 d | 539 M | 6.1 ms | 22 ms | 24 ms | 41 ms | 49 ms. 98.9 % under 50 ms; none above 250 ms in 655 M |
| same, room_trades | 7 d | 348 M | 6.6 ms | 22 ms | 24 ms | 40 ms | 49 ms |
| pub_ms to socket write, room_bar | 7 d | 16.7 M | 7.0 ms | 22 ms | 24 ms | 42 ms | 49 ms |
| ws session queue wait, room_bar | 7 d | 16.7 M | <5 ms | <5 ms | <5 ms | <5 ms | 15 ms |
| canary (in cluster) room_bar | 7 d | 16.3 M | 6.6 ms | 22 ms | 24 ms | 41 ms | 49 ms |
| pub_ms to browser, room_bar | 24 h | 84.9 k | 42 ms | 1.7 s | 20 s | >30 s | >30 s |
| | 7 d | 365 k | 38 ms | 0.37 s | 2.3 s | >30 s | >30 s. Above 1 s 6.8 %, 10 s 3.0 %, 30 s 1.3 % |
| same, room_trades | 24 h | 61.3 k | 43 ms | 4.3 s | 29 s | >30 s | >30 s |
| | 7 d | 250 k | 35 ms | 0.60 s | 4.7 s | >30 s | >30 s |
| WS candle_lane round trip | 24 h | 745 | 95 ms | 0.40 s | 0.54 s | 2.0 s | 4.5 s |
| | 7 d | 2,907 | 174 ms | 0.46 s | 0.70 s | 2.5 s | 7.6 s |
| browser apply, room_bar | 7 d | 379 k | 2.5 ms | 4.5 ms | 4.8 ms | <5 ms (edge) | 20 ms |
| browser render, room_bar | 7 d | 269 k | 14 ms | 50 ms | 95 ms | 229 ms | 491 ms |
| **Helius receive to browser applied (e2e)** | 24 h | 62.9 k | 48 ms | 3.75 s | 28 s | >30 s | >30 s. Above 30 s 4.6 % |
| | 7 d | 253 k | 39 ms | 0.50 s | 3.5 s | >30 s | >30 s. Above 1 s 7.8 %, 10 s 3.5 %, 30 s 1.6 % |
| HTTP candles | 24 h | 112 k | 29 ms | 85 ms | 104 ms | 236 ms | 499 ms |
| | 7 d | 1.14 M | 38 ms | 90 ms | 98 ms | 231 ms | 626 ms |
| browser clock offset abs | 7 d | 17.9 k reports | 153 ms | 0.82 s | 1.7 s | 14 s | 30 s |
| browser network RTT | 7 d | (per report) | 40 ms | 98 ms | 199 ms | 418 ms | 889 ms |

Composed chain, medians only (ESTIMATE; medians do not add exactly):

| Segment | p50 | Share of the ~0.9 s live-bar median |
|---|---|---|
| chain (block_time) to Helius receive | about 0.33 s true (0.83 s measured minus the 0.5 s mean truncation) | largest |
| Helius receive to room publish | 1 to 3 ms (e2e 39.6 ms minus pub-to-browser trades 34.5 ms minus apply 2.5 ms) | tiny |
| Redis plus ws-server plus socket write | 7 ms | tiny |
| network to browser | about 30 ms measured, plus about 20 ms hidden by the offset method (RTT p50 40 ms) | small |
| apply plus render | 2.5 + 14 ms | small |

So a live bar moves on screen about 0.9 s after block_time at the median, and about 0.4 s after the trade's real slot time. The ClickHouse commit (3.9 s) and `complete_to` (41 s, E2) do not sit on that path; they decide when a bar becomes final. INFERRED.

## 3. What dominates p50 vs p99

- **p50:** the chain leg dominates (about 0.3 to 0.8 s). Everything after Helius is about 60 ms. MEASURED + ESTIMATE.
- **p99 inside the cluster:** under 50 ms for every hop, every minute, all week (only 2 of 10,081 minutes had room-bar ws_received p99 above 50 ms, max 66 ms). MEASURED.
- **p99 end to end:** the browser. pub-to-browser p99 is above 30 s while the in-cluster canary p99 is 41 ms on the same frames. MEASURED. The tail is in the browser or on its device, not in the pipeline.

## 4. Browser tail decomposition

### 4.1 Not hidden tabs, not bursts, not mobile networks (MEASURED, 7 d, terminal, `rt_client_delivery_class_total`)

| Class | Samples | Above 1 s | Above 30 s |
|---|---|---|---|
| visible, steady | 1,894,745 | 152,459 (97.0 % of all above 1 s) | 33,655 (97.9 % of all above 30 s) |
| visible, burst | 3,564 | 2,207 (1.4 %) | 551 (1.6 %) |
| hidden (steady + burst) | 7,112 | 2,500 (1.6 %) | 160 (0.5 %) |
| total | 1,905,421 | 157,166 (8.2 %) | 34,366 (1.8 %) |

- Hidden tabs get almost nothing, because the ws-server suppresses frames to hidden sessions (CODE, B lane). So hidden tabs cannot make the tail. `ingest_to_applied` also skips hidden tabs and still has a 1.6 % above-30 s tail. MEASURED + CODE.
- Network: 4g 77 %, unknown 21 %, 3g 1.8 %, 2g/slow-2g 0.03 % of 18.2 k terminal network samples. RTT p99 0.42 s. Neither explains 10 to 30 s. MEASURED.
- Clock skew: hours with offsets above 2.5 s (10-18 05Z to 08Z, 169 samples) have no tail. Tail hours have normal offsets. So the offset correction is not the cause. MEASURED (hour alignment).
- The `burst` label is too narrow for big backlogs: it marks only frames within 2 s of a 5 s socket gap. A backlog that takes longer than 2 s to drain is labelled `steady`. CODE. So "visible, steady" includes post-freeze drains. INFERRED.

### 4.2 A few hours and a few tabs (MEASURED)

- Population is tiny. Terminal reports with a clock offset: 17,888 in 7 d, one per tab-minute, so about 298 tab-hours, about 1.8 terminal tabs open on average. ESTIMATE.
- Of 20,803 samples above 10 s in 7 d (pub-to-browser, room_bar + room_trades), the worst hour holds 46 %, the worst 5 hours 70 %, the worst 12 hours 87 %. 168 hours in total.
- Worst hour: report window 10-19 21:06 to 21:10Z. 68,750 client_received samples in 4 minutes, from about 1 to 2 tabs (normal is under 500 a minute). 21,367 of them above 30 s. Server side at the same minutes was normal: ws_sent 140 k per 2 min flat, ws_sent p99 under 100 ms, ingest p99 2.45 s, 0 resubscribes. 13 `session_expired` kicks at 21:06 to 21:08. INFERRED: one tab whose page was frozen or starved, then drained a backlog and posted one large report. UNKNOWN which; the settling read is st-api's per-report log (`worst_tokens`) in Loki for 10-19 21:04 to 21:12Z.
- Long tasks: 71 of 168 hours had at least one browser long task above 1 s. Those hours hold 97.7 % of the above-10 s samples (20,317 of 20,803) and 89 % of the above-1 s samples, but only 63 % of all samples. In the other 97 hours: above 1 s is 2.2 %, above 10 s is 0.2 %. MEASURED. Long tasks above 1 s in 7 d: 574 (above 5 s: 41), led by `app:event` 170, `shared-chunk` 145, `app:timer` 143, `render` 84, `charting-library` 15. MEASURED. INFERRED: a blocked main thread (or a suspended device) in a few sessions is the tail.
- Deploys: the 10-14 18:24Z all-service deploy is followed by four tail hours (18Z to 21Z, 4,436 samples above 10 s, 955 reconnects in 19Z). The 10-20 06:04Z ws-server deploy is followed by 488. So deploys explain about 24 % of the 7 d above-10 s tail. MEASURED counts; share ESTIMATE.
- Reconnects: terminal 2,712 `reconnect_scheduled` and 2,507 close 1006 in 7 d, about 9 per tab-hour. Server-side `session_expired` kicks: 4,142 in 7 d (all surfaces); `slow_consumer` 1. MEASURED. A reconnect makes a gap, not an old stamp (no replay, CODE), so it does not raise the receive latency; it raises freshness gaps. INFERRED.

### 4.3 What a normal user sees (MEASURED, 7 d, pub-to-browser room_bar + room_trades)

| Population | n | p50 | p90 | p95 | p99 | p99.9 | above 1 s | above 10 s |
|---|---|---|---|---|---|---|---|---|
| all hours | 614 k | 37 ms | 0.44 s | 3.3 s | >30 s | >30 s | 7.5 % | 3.4 % |
| drop worst 1 hour | 595 k | 35 ms | 0.28 s | 1.6 s | 23 s | >30 s | 5.8 % | 1.9 % |
| drop worst 12 hours | 518 k | 34 ms | 0.21 s | 0.62 s | 4.7 s | 29 s | 3.7 % | 0.5 % |
| hours with no long task above 1 s | 228 k | 28 ms | 0.14 s | 0.24 s | 2.9 s | 23 s | 2.2 % | 0.2 % |

Same for e2e Helius receive to applied: all 7 d p50 40 ms, p99 >30 s; no-long-task hours p50 31 ms, p90 146 ms, p95 242 ms, p99 2.65 s, p99.9 8.4 s, above 10 s 0.08 %. MEASURED.

## 5. Jitter and spikes (7 d, per-minute p99, 10,081 minutes)

| Series | Median minute p99 | p90 | p99 | Max | Spike minutes | In deploy windows | Label |
|---|---|---|---|---|---|---|---|
| pub to ws-server room_bar | 22 ms | 39 ms | 50 ms | 66 ms | 2 above 50 ms | 0 | MEASURED |
| pub to socket write, room | 22 ms | 41 ms | 50 ms | 2.03 s | 3 above 50 ms (10-19 19:42 to 19:43Z, 2.0 s) | 0 | MEASURED |
| Redis room PUBLISH | 5.0 ms | 8.0 ms | 11 ms | 23 ms | 150 above 10 ms | 29 % | MEASURED |
| Pulse publish lag | 170 ms | 316 ms | 482 ms | 2.7 s | 1,987 above 250 ms | 5 % (same as base rate) | MEASURED |
| block_time to ingest | 2.46 s (edge) | 2.46 s | 2.46 s | 48 s | 25 above 2.5 s | 44 % | MEASURED |
| ingest median | 832 ms | 853 ms | 871 ms | 6.7 s | 3 above 1.5 s: 10-16 18:55, 19:02, 21:09Z, all deploys | 100 % | MEASURED |
| ClickHouse commit, live | 9.8 s (edge) | 9.85 s | 9.88 s | 59 s | 74 above 10 s, all on 10-15 19:05Z or 10-16 17:05 to 21:10Z | 31 % | MEASURED |
| HTTP candles | 197 ms | 376 ms | 973 ms | 48.6 s | 244 above 0.5 s of 6,376 minutes with traffic | 12 % | MEASURED |
| Browser pub-to-receive (5 min) | 0.24 s | 4.8 s | >30 s | >30 s | see §4 | | MEASURED |

Correlation findings:
- **Deploys.** Ingest and ClickHouse freshness spikes sit in deploy windows (pod start minus 2 to plus 15 min, 5.3 % of minutes): ingest p99 above 2.5 s 44 %, ingest median above 1.5 s 100 % (indexer deploys 10-16 18:51, 18:55, 21:04Z), wire p99 hits the 5 s cap at 10-16 18:55, 10-14 18:18 and 10-20 06:08Z. MEASURED.
- **ClickHouse OOM restarts.** ClickHouse restarted 17 times in 7 d (`kube_pod_container_status_restarts_total`), all on 10-16. Memory drops (about 20 GB to 1 GB) at 16:30, 17:06, 17:34, 18:14, 18:26, 18:37, 18:58, 19:05, 20:17, 20:33, 20:50Z line up with the HTTP candle p99 spikes at 16:30 to 16:31 (24.5 s), 17:06 to 17:07 (7.5 s), 17:34 (7.9 s), 18:13 to 18:15 (9.8 s), 18:57 (48.6 s), 20:49 to 20:51 (9.8 s), and with the ClickHouse freshness spikes. MEASURED (alignment). The HTTP candle tail is ClickHouse availability, not query speed.
- **CPU throttling.** Negligible. Throttled share of CFS periods, per-minute p99: st-indexerd 0.09 %, st-ws-server 0 %, clickhouse 0.29 %, st-api 1.6 % (max 6.9 %). MEASURED. Not a latency source this week.
- **ClickHouse load, trade rate, room count.** Spearman per minute (deploys excluded): every pair between |0.17|. MEASURED. No latency metric tracks load.
- **Helius resubscribes.** 16 in 7 d; no spike episode above coincides. MEASURED.
- **Pulse publish lag p99** is worse when quiet: by hour of day the median minute p99 is 229 to 238 ms at 04Z to 05Z (about 500 events/s) vs 133 to 138 ms at 18Z to 19Z (about 650/s). Longest episode 10-17 02:30 to 07:48Z (median 379 ms, max 733 ms) had no deploy, normal CPU and quiet traffic. INFERRED: a batching or timer effect in the pulse bridge. Not on the candle path.
- **One slow thing blocking unrelated tokens.** In-cluster room latency is aggregated over all rooms and never left 66 ms, so no global head-of-line stall showed on the room path. MEASURED. Ingest is one stream: at 10-16 19:02Z the ingest median (not just p99) rose to 6.7 s, so every token was late at once. MEASURED median; "all tokens" INFERRED. `complete_to` is one watermark for all mints (CODE, REPORT §2.1 step 12), so its freezes (E2 §4) hit every chart together.

## 6. Busy vs quiet minutes (7 d, deploy windows excluded)

Activity = `rate(st_indexer_ingest_lag_ms_count)` (transaction events per s). Quietest 10 %: 954 minutes, median 366/s. Busiest 10 %: 954 minutes, median 826/s. All MEASURED; values are the median of the per-minute value (p90 in brackets).

| Metric | Quiet | Busy |
|---|---|---|
| ingest median | 830 ms (850) | 836 ms (857) |
| ingest p99 | 2.46 s | 2.46 s |
| wire p99 | 33 ms (65) | 36 ms (63) |
| pulse publish p99 | 176 ms (311) | 150 ms (289) |
| Redis room p99 | 5.0 ms (7.1) | 5.0 ms (8.3) |
| pub to ws-server p50 | 7.7 ms (17.6) | 2.6 ms (17.6) |
| pub to ws-server p99 | 23 ms (32) | 17 ms (36) |
| ClickHouse commit p50 | 3.87 s (4.21) | 3.85 s (4.20) |
| HTTP candles p99 | 160 ms (293) | 201 ms (355) |
| browser pub-to-receive p99 (5 min) | 0.25 s (4.7) | 0.24 s (4.9) |
| st-indexerd CPU cores | 2.2 (2.7) | 3.0 (3.6) |

Plain words: at today's 2.3x load range, no stage slows down under load. The one change is the in-cluster median, which is lower when busy (2.6 vs 7.7 ms). INFERRED: idle wake-up cost in the ws-server subscriber, not queueing. HTTP p99 rises 25 %, within noise of the 521 vs 713 minutes with traffic.

## 7. Targets

Floors are the physical or design minimum for that stage. Targets are what the measured best case or a known design change supports.

| Stage | Now p50 / p99 (7 d) | Floor | Target p50 / p99 | Justification |
|---|---|---|---|---|
| chain to Helius receive | 0.83 s / 2.46 s vs block_time (true about 0.33 s / about 2 s) | about 1 slot (0.4 s) at PROCESSED, ESTIMATE; Helius wire 0.3 ms | measure first; then 0.4 s / 1.5 s | Provider bound; no load effect (§6). 1 s block_time hides the real number. A stamp on FIRST_SHRED/PROCESSED slot frames (`slot_status` already receives them) would give ms resolution |
| Helius wire | 0.38 ms / 37 ms | about 0 | keep 0.4 ms / 40 ms | Already at floor outside deploys |
| ingest to room publish | 1 to 3 ms (ESTIMATE) / UNKNOWN | about 1 ms | 2 ms / 20 ms, after adding a metric | Instant flush is on (CODE). No metric; add `ingest_ms` to `pub_ms` on the room bridge |
| Redis PUBLISH | 2.5 ms / under 5 ms | about 1 ms in-zone | keep | At floor |
| pub to ws-server | 6 ms / 41 ms | Redis RTT 2.5 ms | 3 ms / 25 ms | Busy minutes already show median 2.6 ms and p99 17 ms (§6); the quiet-time 7.7 ms is idle wake-up, not work |
| ws queue and socket write | under 5 ms / under 5 ms | 0 | keep | At floor |
| network to browser | about 30 ms measured (+about 20 ms hidden) | RTT/2: 20 ms p50, about 100 to 200 ms p99 | keep 50 ms true / 250 ms | User network; RTT p99 0.42 s |
| browser apply | 2.5 ms / under 5 ms | 0 | keep | At floor |
| browser render | 14 ms / 229 ms | half a frame (8 ms) / 1 frame (17 ms) at 60 Hz | 12 ms / 100 ms | p99 229 ms means long tasks; 97 clean hours show the tail is long-task driven (§4.2) |
| **pub to browser, normal hours** | 28 ms / 2.9 s (no long-task hours) | about 25 ms / about 250 ms | 35 ms / 1 s | Server p99 41 ms plus RTT p99 0.4 s plus render 0.23 s gives about 0.7 s; 1 s leaves room |
| **pub to browser, all hours** | 37 ms / >30 s (above 10 s 3.4 %) | same | 40 ms / 5 s; above 10 s under 0.5 % | Dropping the worst 12 of 168 hours already gives p99 4.7 s and 0.5 % (§4.3). Needs: classify frozen-tab drains (wider burst window or `document.wasDiscarded`/freeze events), fix long tasks in `app:event`/`app:timer`, and exclude drains from the latency SLO |
| e2e Helius receive to applied | 40 ms / >30 s; clean hours 31 ms / 2.65 s | about 25 ms / about 0.5 s | 40 ms / 2 s | Clean hours already reach 2.65 s; same fixes as above |
| live bar visible vs block_time | about 0.9 s p50 (ESTIMATE) / UNKNOWN | about 0.45 s | 0.6 s / 2.5 s | Chain leg dominates; rest is about 60 ms |
| block_time to ClickHouse commit | 3.9 s / 9.85 s | ingest 0.83 s + confirm 0.2 s + insert | 2 s / 5 s | Median 3.9 s matches ingest 0.83 + confirm 0.2 to 0.4 + mean wait of the 5 s flush (2.5 s) + insert, ESTIMATE. A 1 s flush cadence (with dedup token) would cut about 2 s at p50 and about 4 s at p99. ESTIMATE |
| HTTP candles | 38 ms / 231 ms; spikes to 48 s on 10-16 | ClickHouse query time | 30 ms / 200 ms, and no minute above 2 s | Steady state already meets it; the worst minutes were ClickHouse OOM restarts (§5). The target is availability, not query speed |
| WS candle_lane | 174 ms / 2.5 s (n=2,907) | HTTP read 38 ms + RTT | 100 ms / 500 ms | It is an upstream read plus queue; HTTP p99 is 231 ms |

## 8. Gaps found

- No chain-to-screen metric; no ingest-to-room-publish metric; no bar-specific e2e (only trades rows carry `ingest_ms`). CODE.
- The 1 s block_time floor hides sub-second chain latency. CODE.
- `burst` covers only 2 s after a 5 s gap, so a long frozen-tab drain counts as steady. CODE.
- Browser counts arrive as 60 s reports that can be folded after failures, so per-minute timing of the browser tail is approximate. CODE.
- Bucket ladders cap at 30 s (browser) and 2.5 s/10 s edges sit at the server p99s (ingest, ClickHouse freshness). MEASURED.
- About 1.8 terminal tabs on average: one stuck tab moves p99. MEASURED + ESTIMATE.

## 9. Method notes

- Port-forward 19184 to `monitoring-kube-prometheus-prometheus`, started for this lane and stopped at the end (checked with pgrep).
- Helper scripts were kept in the session scratchpad; every query and its output is appended to `L4-dist.txt`.
- Deploy windows were built from `kube_pod_start_time` for st-indexerd, st-ws-server and st-api pods started in the 7 d window.
