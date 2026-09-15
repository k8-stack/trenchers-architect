# L1: Live end-to-end latency, prod data path (2026-09-15)

Scope: strictly read-only measurement of the prod path Solana slot → Helius LaserStream → st-indexerd → Redis → st-ws-server → Cloudflare → browser (India vantage), plus HTTP and trade/bot legs.
Window: 2026-09-15 13:19–13:40 UTC. Author vantage: laptop in India (Delhi PoP), IPv6 via Cloudflare DEL.

## 0. Read these caveats first

1. **Prod runs image `774cec9188` (st-api, st-botd, st-indexerd, st-ws-server), not `3af266207`.** It is an ancestor, 96 commits behind (`git merge-base --is-ancestor` true). Measurement code for ingest lag, publish lag, slot_time and latency.rs is byte-identical between the two. **The realtime per-hop families from shared-update-24 (`rt_hop_latency_seconds`, `rt_ws_queue_wait_seconds`, `rt_publish_roundtrip_seconds`, `rt_ws_socket_write_seconds`) and browser RUM (`client_pulse_stage_seconds`) exist ONLY in `namespace="staging"`.** Nothing from them is a prod number. File:line refs below are from `3af266207` unless marked `@774c`.
2. **The prod Prometheus also scrapes staging.** Any query without `namespace="trenchers"` blends the two. For example, the earlier §6.2 "ingest lag p50 1,573 ms" was a blended number. Prod-only is 1,546 ms. Every prod number below is filtered to `namespace="trenchers"`.
3. **The ingest-lag metric cannot resolve better than about ±0.5 s** (see §1.1). Treat "block → handler" as "0.5–1.3 s, best single number ≈1.0 s", not as the literal p50.
4. **Prod load was very light during the window:** 4 Pulse-plane sessions (24 h max 11) and 17 `/ws` connections (24 h max 29). Server-side queueing numbers are from an unstressed system.
5. The indexer lag histograms have **coarse buckets** (10, 25, 50, 100, 250, 500, 1000, 2500, 5000 … ms). `histogram_quantile` interpolates linearly inside a bucket, so an ingest "p50 1546" only means "the median is somewhere in [1000, 2500)". The exact numbers are `_sum/_count` means and the bucket CDF.

## 1. Metric definitions: what each metric really measures

| Metric (prod?) | Start timestamp | End timestamp | Clock / resolution caveat | Code |
|---|---|---|---|---|
| `st_indexer_ingest_lag_ms` (prod) | `block_time_dt` = slot→time from `SlotTimeCache` (BlockMeta `block_time`, **whole unix seconds**, interpolated at a hard-coded **400 ms/slot** and truncated to whole seconds) | `Utc::now()` at the laser tx handler, after the lane queue, before any decode or registry work | Start is floored to the second (+~0.5 s bias on average). Solana `blockTime` is vote-timestamp-derived, and its residual vs a slot-linear fit was sd 0.46–0.69 s (§4.4). Real mainnet slot time is **315.6–322.6 ms**, not 400 ms. Histogram buckets are 1000/2500 wide. | `crates/st-indexer/src/bin/st-indexerd.rs:2149-2178` (`@774c :2099`); `slot_time.rs:66` (`SOL_AVG_SLOT_MS = 400`), `:245` (integer secs), `:253,262` (`from_timestamp(unix,0)`); `latency.rs:8-14,79-81` |
| `st_indexer_publish_lag_ms` (prod) | `PulseEvent.created_at_us` (monotonic µs), stamped when the registry constructs the event | Redis ACK of the pipelined `PUBLISH` batch on `pulse:events` | Covers broadcast-channel dwell, quality filter, keyframer, JSON serialization and the Redis round trip. Same process and clock, so it is accurate. Buckets 10/25/50/100… | `fanout/broadcast.rs:101-128,407,426`; `fanout/redis_bridge.rs:450-553` (`MAX_BATCH=128` at `:68`) |
| `/healthz hotpath_us.{pre_pulse,fold,handler_total}` (prod, JSON only) | registry trade-handler entry | `pre_pulse`: `PulseEvent::Trade` broadcast; `fold`: signals fold (after send); `handler_total`: exit | µs buckets 1…5000. Since boot. Bonding-curve trades only. | `hotpath_metrics.rs:1-35`; `http_server.rs:4689` |
| `st_indexer_board_stage_seconds{stage}` (prod) | per 100 ms publisher window: `sample` = registry read + compute; `publish` = Redis PUBLISH round trip; `window` = whole window | same | `ts_ms` on the frame is stamped **after** `sample` (`Utc::now()` passed to `run_window`), so downstream `redis_hop` excludes compute time | `board_publisher.rs:76` (`DEFAULT_WINDOW=100ms`), `:1756-1811`; `metrics_rev5.rs:57-110` |
| `ws_pulse_stage_seconds{stage}` (prod) | `redis_hop`: publisher `ts_ms` → relay receive (**cross-pod wall clocks**); `apply_tick`, `fanout`, `receive_to_apply`; `delivery`: relay receive → WS write completed (live frames only); `replay_age`: relay receive → write for frames served from the ring or checkpoint (catch-up) | as named | `delivery` has survivorship bias (slow sessions move to `replay_age`) | `metrics_rev5.rs:262-306`; `st-ws-server/src/pulse_route.rs:547-563,709` |
| `ws_pulse_send_queue_wait_seconds` (prod) | frame put in a session's one-slot mailbox | writer takes it | — | `metrics_rev5.rs:308-318` |
| `ws_pulse_time_to_first_seconds{what}` (prod) | WS upgrade | first status / snapshot / tick frame **written** (server side) | Excludes TLS, CF and the client download of a 318 KB snapshot | `pulse_route.rs:418-435`; `metrics_rev5.rs:437-447` |
| `ws_structural_delivery_latency_seconds` (prod) | `published_at_ms` spliced into **structural** `pulse:events` frames (wall clock, indexer) | WS write on `/ws` | Cross-pod clocks. Negative samples dropped. Volatile frames (trade, price_update) carry no stamp. | `redis_bridge.rs:236-250`; `st-ws/src/manager.rs:964`; `metrics.rs:2048-2060` |
| `st_indexer_terminal_http_seconds{route}` (prod) | handler entry at st-indexerd | response built | Origin only (no CF or network). **No equivalent for `/pulse/new`, `/discover/*`, `/search`.** | `st-common/src/metrics.rs:5489-5497`; `http_server.rs:4890` |
| `http_request_duration_seconds{path,status_class}` (prod, st-api) | axum middleware entry | response | Origin only | `metrics.rs:1725-1745`; `st-api/src/middleware.rs:566` |
| `trade_submission_latency_seconds` (prod, api + botd) | executor "decided to swap" (`swap_started_at`) or settle start | **success only**, after quote + build + sign + submit + **confirm** | So this is decide→confirmed, not decide→submit. Very low n. | `@774c st-engine/src/executor.rs:4148,5979` and `:11647,11794` |
| `client_signing_stage_seconds{stage}` (prod, st-api) | per-stage browser-signed swap timeline (prepare, client_build, client_sign, settle, total) | — | n = 16 in 24 h | `st-api/src/client_signing.rs:645` |
| `bot_events_publish_seconds{service}` (prod) | bots:events publish pipeline round trip | — | — | `metrics_rev5.rs:733-741` |
| `botd_control_consume_lag_seconds` (prod gauge) | control-stream command seq time | consumed | gauge, whole seconds | `st-botd/src/control.rs:736` |
| `st_indexer_event_loop_lag_seconds` (prod gauge) | tokio scheduling probe | — | — | `daemon_metrics.rs:590` |
| `rt_hop_latency_seconds`, `rt_ws_queue_wait_seconds`, `rt_ws_socket_write_seconds`, `rt_publish_roundtrip_seconds` | indexer `pub_ms` stamp → `ws_received` / `ws_sent`; session queue; socket write; PUBLISH RTT | — | **STAGING ONLY (not deployed to prod).** Lowest bucket is 5 ms, so p50 values like "2.5 ms" and "7.5 ms" are bucket interpolation. | `st-common/src/metrics_realtime.rs:219-221,311-420` |
| `client_pulse_stage_seconds{stage}` | browser RUM (diag sessions) | — | **STAGING ONLY** | `metrics_rev5.rs:960-1040` |
| `st_indexer_watermark_lag_slots` / `_age_secs` | consistency-job watermark vs tip | — | Not a live-path metric (prod value 4,966,634 slots = a backfill watermark) | `consistency_jobs.rs:1334-1338` |

Not measured anywhere: the provider stamp. The Yellowstone `SubscribeUpdate.created_at` is never read (`grep created_at laser.rs` finds nothing). Also unmeasured: socket receive → handler entry (lane queue dwell; queue depth is only a gauge), `signals:trades` publish, botd signal→decision, and `/pulse/*` + `/discover/*` origin latency.

### 1.1 Why ingest lag is ambiguous

- `block_time_dt` comes from whole-second `blockTime` values. The floor alone adds 0–999 ms (mean ~500) to every sample.
- Solana `blockTime` is itself a stake-weighted vote-timestamp estimate. Against a local slot-linear fit its residual sd was 0.46 s, vs 0.29 s expected from flooring alone (§4.4). Its absolute bias vs true block production is **UNVERIFIED**.
- Mainnet slots are **315.6 ms** (blockTime over 20,000 slots, 13:33 UTC) and **314–323 ms** (`getRecentPerformanceSamples`), but interpolation assumes 400 ms. This only matters for slots more than 2 slots from a BlockMeta anchor, since the result is truncated to whole seconds anyway.
- Net: the mean of **1,296 ms is an upper-leaning estimate. True block→handler is ≈0.5–1.1 s** (UNVERIFIED split). The bucket CDF shows **21.4 % of samples under 1.0 s, 99.98 % under 2.5 s, 0.03 % under 0.5 s**.

## 2. Hop table (prod, `namespace="trenchers"`)

Query form: `histogram_quantile(q, sum by (le[,label]) (rate(<m>_bucket{namespace="trenchers"}[W])))`. Means are `rate(_sum)/rate(_count)`. UTC times are query execution times.

| Hop | Metric / source | p50 1h | p95 1h | p99 1h | p50 24h | p95 24h | p99 24h | UTC | Notes |
|---|---|---|---|---|---|---|---|---|---|
| **(a)** slot produced → provider delivers (processed) | NOT MEASURED directly. Proxy: `st_indexer_ingest_lag_ms` (block_time second → handler) | 1,546 ms (interp.) | 2,405 | 2,481 | 1,551 | 2,406 | 2,482 | 13:24:04 | **mean 1,296 ms (1 h) / 1,300 ms (24 h)**; CDF ≤500 ms 0.03 %, ≤1000 ms 21.4 %, ≤2500 ms 99.98 %; 718 samples/s; since-boot max 4,158 ms (`/healthz`, 13:26:27). `/healthz` window_60s max 2,057–2,459 ms. Real value ≈0.5–1.1 s (§1.1) |
| **(b)** socket receive → handler entry | NOT MEASURED | – | – | – | – | – | – | 13:23:37 | `st_indexer_ingest_queue_depth` avg 0.03, max 1 over 1 h, so dwell is negligible. Handler CPU 0.289 cores for 732 updates/s = **0.39 ms avg per update**. `event_loop_lag` avg 1.9 ms, max 70.6 ms (1 h) |
| **(c)** handler → registry fold → PulseEvent | `/healthz hotpath_us.pre_pulse` (since boot, n=7.61 M) | 100 µs | 500 µs | 1,000 µs | – | – | – | 13:26:36 | mean 222 µs; `fold` p50 10 µs, p99 50 µs; `handler_total` mean 372 µs, p99 5 ms, max 404 ms |
| **(d1)** registry → Redis `pulse:events` ACK | `st_indexer_publish_lag_ms` | 5.5 ms (interp.) | 22.8 | **452** | 5.3 | 16.1 | **327** | 13:24:04 | mean 13.2 ms; CDF ≤10 ms 90.7 %, ≤25 ms 95.7 %, ≤100 ms 97.4 %, ≤1 s 99.94 %; 305 events/s. `/healthz` 60 s window p99 500–952 ms, max 579–952 ms |
| **(d2)** registry → `board:pulse` tick | cadence `DEFAULT_WINDOW = 100 ms` (`board_publisher.rs:76`) + `board_stage{sample}` | sample 37.7 ms | 49.3 | 81.4 | 22.6 | 47.6 | 57.3 | 13:24:22 | `window` p50 38.0/28 (1 h/24 h), p95 49.7/48.6, p99 91.4/78.0. `publish` p50 0.28 ms, p99 9.4/8.4 ms. 9.97 windows/s. 24 h classes: <50 ms 98.1 %, 50–100 ms 1.7 %, 100–200 ms 0.17 %, >200 ms 0.09 %. **Data age at `ts_ms` ≈ tick wait (U[0,100], mean 50) + sample ≈ ~75–90 ms mean, ~190 ms worst** (derived) |
| (d3) registry → `room:events` (terminal page) | NOT MEASURED in prod. Constant `DEFAULT_COALESCE_MS = 250` (`@774c terminal/rooms.rs:1160`) | – | – | – | – | – | – | – | adds U[0,250] ms, **mean 125 ms**, to every room trade, bar and stat. `room_bridge MAX_BATCH=256` |
| (d4) → `signals:trades` | NOT MEASURED | – | – | – | – | – | – | – | same batched bridge (`@774c fanout/signals_bridge.rs:59-61`) |
| **(e)** Redis → st-ws-server receive (board) | `ws_pulse_stage{redis_hop}` (cross-pod clocks) | 0.93 ms | 4.1 | 17.7 | 0.85 | 3.4 | 16.1 | 13:24:14 | 19.2 frames/s parsed (2 pods × ~9.6) |
| (e') Redis → `/ws` write, structural pulse frames | `ws_structural_delivery_latency_seconds` | – | – | – | 5.7 ms | 19.1 | 23.9 | 13:24:22 | includes (e) + (f) on `/ws` |
| **(f)** relay → frame written to socket | `ws_pulse_stage{receive_to_apply}` / `{delivery}` / mailbox wait | apply 1.57 / delivery 1.71 / mailbox 0.28 ms | 2.4 / 2.4 / – | 2.8 / 3.4 / 1.0 ms (24 h) | 1.55 / 1.70 / 0.28 | 2.4 / 2.4 | 2.8 / 3.3 / 1.1 | 13:24:14 | `fanout` 0.25 ms; `deflate` 0.25 ms p50. **`replay_age` p50 3.49 s (1 h), 3.25 s (24 h), p95/p99 ≥5 s (top bucket)** at 0.55 frames/s: frames served to connecting or catching-up sessions are 3–5 s old. FE worker flush throttle `DEFAULT_FLUSH_MS = 20` (`trenchers_fe src/lib/pulse-plane-client.ts:163`) |
| (f') session setup | `ws_pulse_time_to_first_seconds` (24 h) | – | – | – | status 2.5 ms, snapshot 6.0 ms, tick 5.5 ms | 4.75 / 9.7 / 9.7 ms | – | 13:23:37 | server-side only; see §4.3 for what the client actually sees |
| **(g)** bots: signal → decision → submit | NOT MEASURED (signal→decision). `trade_submission_latency{job=st-botd}` = decide→**confirmed** | – | – | – | **3.13 s** | 4.81 s | – | 13:39:18 | n = 5 in 24 h (bucket-interpolated). Throttles on the bot path: `POSITION_TICK_THROTTLE 200 ms`, `POSITION_REEVAL_INTERVAL 2 s` (`@774c st-sniper/src/bot_engine.rs:166,174`). `bot_events_publish{botd}` p50 2.2 ms, p99 84 ms. `botd_control_consume_lag` 0 s |
| (g') manual trade (st-api) | `trade_submission_latency{job=st-api}` | – | – | – | 0.56 s | 0.96 s | – | 13:39:18 | n=16. Client-signed timeline (n=16, 24 h): prepare p50 0.30 s / p95 0.82; client_build 0.50 / 2.6; client_sign 0.62 / 2.6; settle 0.67 / 4.2; **total 1.40 s / 7.0 s** |
| **(h1)** HTTP st-indexerd terminal (origin) | `st_indexer_terminal_http_seconds{route}` | token 2.6 ms; snapshot 2.5; candles 9.7; trades 45; status 11; open 20; holders 221; top_traders 379; dev_tokens 175 | token 4.9; candles 45; trades 228; holders 938; top_traders 1,211 | candles 97; trades 4,200; holders 6,000; top_traders 6,033 | token 2.7; snapshot 2.5; candles 18.6; trades 23; holders 85; top_traders 236; search 72 | token 212; candles 68; trades 173; **holders 1,383; top_traders 1,791; search 2,075** | **token 11,550; holders 8,544; top_traders 8,868**; trades 752; candles 200 | 13:39:05 / 13:39:18 | 24 h n: candles 86 k, snapshot 62 k, token 24 k, holders 1.7 k, top_traders 1.7 k |
| (h2) HTTP `/pulse/new`, `/discover/*` (origin) | NOT MEASURED (no histogram) | – | – | – | – | – | – | – | outside-in warm TTFB 247 ms from India (§3), of which ~170 ms is network RTT |
| **(h3)** HTTP st-api (origin, 2xx, all paths) | `http_request_duration_seconds` | 21.5 ms | 212 | 484 | 21.5 | 237 | 686 | 13:39:18 | `/trade/swap/prepare` p50 281 ms / p95 819 / p99 964 (24 h); `/solana/submit` 19.8 / 44.7 / 48.9; `/portfolio/holdings` 23.5 / 356 / 711; `/bots/{id}/positions/{mint}/buy` 19.9 / 48 / 163 |

## 3. Outside-in network table (India → Cloudflare DEL → Azure Germany West Central)

Hostnames verified with `dig +short`: `api-production`, `pulse-production` and `ws-production.trenchers.ai` all resolve to Cloudflare anycast (172.67.72.57, 104.26.0.5, 104.26.1.5). `/cdn-cgi/trace` reported `colo=DEL`, http/2, TLS 1.3 for all three (13:28:12). cf-ray suffix `-DEL`. Origins (Azure LB 4.182.3.94 api, 4.182.101.29 indexerd, 20.113.126.88 ws) **refuse direct HTTP** (origin lockdown), so origin-only network cannot be isolated. ICMP RTT laptop→origin IPs: **171.7 ms avg (api LB), 188.1 ms (ws LB)**.

Script: `scratchpad/latency/curl_bench.sh` (`curl -w '%{time_namelookup} %{time_connect} %{time_appconnect} %{time_starttransfer} %{time_total}'`), 10 fresh connections each, 13:27:35–13:27:50 UTC. Raw data in `raw_curl.txt`.

| Endpoint (new connection each time, n=10) | DNS p50 | TCP RTT to edge p50 | TLS p50 | request→first byte p50 (min–max) | TTFB p50 | total p50 |
|---|---|---|---|---|---|---|
| `api-production /health/live` (18 B) | 1 ms | 32 ms | 47 ms | 177 (166–325) | **263 ms** | 263 ms |
| `pulse-production /healthz` (1.8 KB) | 1 | 6 | 43 | 247 (231–279) | **299** | 299 |
| `pulse-production /pulse/new` (146 KB) | 1 | 7 | 36 | 257 (232–276) | 303 | **567 ms** |
| `ws-production /health` (2 B) | 1 | 5 | 42 | 248 (228–495) | **297** | 297 |

Warm connection (11 requests in one curl process, first discarded), 13:28:56 UTC:

| Endpoint | warm TTFB min / p50 / max | total p50 |
|---|---|---|
| api `/health/live` | 244 / **252** / 255 ms | 252 |
| ws `/health` | 170 / **172** / 184 | 172 |
| pulse `/healthz` | 229 / **244** / 261 | 245 |
| pulse `/pulse/new` (146 KB) | 225 / **247** / 260 | **501** |

Takeaway: every HTTP round trip from India costs **≥170 ms of pure geography** (DEL edge → Frankfurt origin and back), even with CF warm and a trivial origin handler. For comparison, st-api `/health/live` is 2.5 ms at origin.

### 3.1 Pulse board WebSocket, 70 s capture (guest, `?diag=1`)

`capture.py` / `analyze.py`, run 13:30:32–13:31:42 UTC, file `capture-20260915T133032Z.jsonl`. Local clock offset measured by SNTP to time.google.com: **+18.5 ms (delay 100 ms)**. The offset was subtracted, leaving about ±50 ms of cross-clock uncertainty.

| Measure | min | p50 | p90 | p95 | p99 | max | mean |
|---|---|---|---|---|---|---|---|
| WS handshake (TCP + TLS + upgrade) | – | **691 ms** | – | – | – | – | – |
| open → first snapshot received (318 KB) | – | **865 ms** | – | – | – | – | – |
| snapshot age at receive (rx − ts_ms) | – | **1,634 ms** (an earlier 6 s peek at 13:29:35 saw **4.1 s**, served as replay) | – | – | – | – | – |
| open → first LIVE tick | – | **893 ms** | – | – | – | – | – |
| replayed frames age at client (n=12) | 498 | 1,192 | 1,579 | 1,634 | – | 1,634 | 1,094 |
| diag: pub → relay_rx (server clocks, n=654 live) | 0 | 1 | 2 | 3 | 9 | 23 | 2 |
| diag: relay_rx → applied | 0 | 1 | 2 | 2 | 2 | 2 | 1 |
| diag: applied → ws_send | 0 | 0 | 0 | 1 | 1 | 576 | 1 |
| diag: pub → ws_send (server total) | 1 | **3** | 3 | 4 | 11 | 578 | 4 |
| ws_send → client rx (CF + network, cross-clock) | 129 | **139** | 158 | 172 | 219 | 400 | 143 |
| pub (`ts_ms`) → client rx | 131 | **142** | 161 | 177 | 222 | 978 | 147 |
| inter-tick gap at client (steady) | 0 | 100 | 120 | 161 | 300 | 504 | 105 |
| inter-tick `ts_ms` gap (publisher cadence) | 29 | 100 | 103 | 121 | 301 | 502 | 106 |
| tick frame bytes | 198 | 2,817 | 4,973 | 5,517 | 7,321 | 11,839 | 2,975 |
| **client rx − `last_trade_at`** (whole-second block_time; cells whose `last_trade_at` changed, n=1,741) | **488** | **1,289** | 1,716 | 1,827 | 2,004 | 2,649 | **1,275** |

`last_trade_at` is set from `e.block_time` / `e.timestamp` (whole seconds). See `registry/mod.rs:13497` and `:7575`.

### 3.2 Guest `/ws` pulse-events firehose, 45 s capture

`room_capture.py`, 13:35:12–13:36:10 UTC. `subscribe_room` for the hottest mint returned no room frames to a guest. The session did receive the guest `pulse_event` firehose at ~95 frames/s: metadata_update 41/s, price_update 27/s, trade 2.2/s.

| Measure (trade events, n=97) | min | p50 | p90 | p95 | max | mean |
|---|---|---|---|---|---|---|
| client rx − `last_trade_at` (whole second) | 821 | **1,494** | 2,069 | 2,182 | 2,670 | **1,518** |
| client rx − slot time, slot→time from 43 `getBlockTime` samples, local LS fit + 0.5 s floor correction (**UNVERIFIED**, blockTime too noisy) | −446 | 307 | 1,046 | 1,416 | 5,277 | 420 |
| same with a global LS fit | 375 | 945 | 1,801 | 2,019 | 5,823 | 1,076 |

The two slot-based fits disagree by about 640 ms and one yields negative latencies. **The public-RPC blockTime clock is not precise enough to measure hop (a) to better than ±0.5 s.** Consistency check: for the `/ws` path, rx − last_trade_at mean 1,518 ms minus network ~143 minus server ~10 leaves **≈1,365 ms**, which matches the prod ingest-lag mean of 1,296 ms. The board path is 1,275 ms, about 250 ms below expectation, most likely because the first trade of a new second has a small sub-second fraction (selection bias). UNVERIFIED.

Public RPC reference (same capture): `getSlot` RTT from India p50 87 ms. First-seen at processed minus blockTime: p50 1,395 ms, min 936 (n=10). Slot pacing 316 ms/slot.

## 4. Supporting measurements

### 4.1 Commands and queries (all read-only)
- Prometheus via ops MCP `prom_query`, cluster `franktrench-production`. Examples:
  - `histogram_quantile(0.5, sum(rate(st_indexer_ingest_lag_ms_bucket{namespace="trenchers"}[1h])) by (le))`, and the same with `[24h]` and q 0.95/0.99, run at 13:24:04 UTC
  - `sum by (le) (rate(st_indexer_ingest_lag_ms_bucket{namespace="trenchers",le=~"500.0|1000.0|2500.0"}[1h])) / ignoring(le) group_left sum(rate(st_indexer_ingest_lag_ms_count{namespace="trenchers"}[1h]))` (CDF)
  - `histogram_quantile(q, sum by (le, stage) (rate(ws_pulse_stage_seconds_bucket{namespace="trenchers"}[1h|24h])))` at 13:24:14
  - `... st_indexer_board_stage_seconds_bucket{namespace="trenchers",stage=~"window|sample|publish"} ...` and `sum by (class)(rate(st_indexer_board_window_class_total[24h]))` at 13:24:22
  - `... st_indexer_terminal_http_seconds_bucket{namespace="trenchers"} by (le, route)` at 13:39:05 (24 h) and 13:39:18 (1 h)
  - `... http_request_duration_seconds_bucket{namespace="trenchers",status_class="2xx"} ...`, `trade_submission_latency_seconds_bucket`, `client_signing_stage_seconds_bucket` at 13:39:18
  - `count by (namespace, __name__)({__name__=~"rt_hop_latency_seconds_count|client_pulse_stage_seconds_count|..."})` at 13:24 (this is what showed rt_* and client_* are staging-only)
- `curl -s https://pulse-production.trenchers.ai/healthz` at 13:26:27 and 13:26:36 (saved as `healthz-132636.json`)
- `kubectl --context franktrench-production-admin -n trenchers get deploy -o json` (images and env) and `get svc` (LB IPs); `git merge-base --is-ancestor 774cec918 3af266207`
- Solana public RPC: `getRecentPerformanceSamples(10)` and `getBlockTime` over 20,000 slots (13:33:06 UTC): **315.6 ms/slot**, samples 314.1–322.6 ms/slot

### 4.2 Staging-only realtime numbers (NOT prod; context only)
Staging `rt_hop_latency{hop=ws_received}` p50 about 7.5 ms (interpolated inside the 5–10 ms bucket), p99 about 22 ms. `rt_publish_roundtrip` p50 2.5 ms, p99 9.8 ms. `rt_ws_queue_wait` p99 below 5 ms (entirely in the first bucket). Browser RUM `client_pulse_stage{e2e}` 24 h: p50 **328 ms**, p95 **3.25 s**, p99 ≥5 s; `main_delay` p95 3.4 s; `store_flush_delay` p50 40 ms, p95 695 ms; `longtask` p50 124 ms (n: e2e 89 k, main_delay 1.0 M). This suggests the browser main thread is a large tail contributor, but it is **UNVERIFIED for prod** until shared-update-24 ships.

### 4.3 Connect and reconnect path (what a page load feels like from India)
WS handshake 691 ms, then 865 ms to a 318 KB snapshot that is already 1.6–4.1 s old, then catch-up replay (prod `replay_age` p50 3.3–3.5 s). **From India the Pulse board needs about 0.9 s to render and about 1 s more to become current.** HTTP hydrate of `/pulse/new` adds 501–567 ms per call.

## 5. Top 5 latency contributors (steady state, India user, Pulse board path)

End-to-end budget (mean), block_time second → pixels, built from prod numbers:
hop (a+b) 1,296 ms (metric) + (c) 0.2 + board cadence and sample ≈85 + (e) 1 + (f) 3 + network ≈143 + FE flush ≤20 (mean ~10) ≈ **1,538 ms**. The outside-in capture independently measured **1,275 ms** (board) and **1,518 ms** (`/ws`) from the same second-granular reference.

| # | Contributor | Measured | Share of e2e (metric basis 1,538 ms) | Share if (a) is floor-corrected to ~800 ms (total ~1,040 ms) | Confidence |
|---|---|---|---|---|---|
| 1 | **Block → our handler (Helius LaserStream delivery at processed, plus the blockTime/second-floor artifact)** | mean 1,296 ms; 78.6 % of samples 1.0–2.5 s; outside-in min 488 ms | **~84 %** | **~77 %** | The number exists but the start timestamp is second-granular. The provider vs artifact split is **UNVERIFIED**. Needs `SubscribeUpdate.created_at` plus a local slot clock |
| 2 | **Geography: India → CF DEL → Frankfurt origin** | WS frames +139 ms one-way (p99 219). Every HTTP request ≥170–252 ms warm, 263–303 ms cold. WS handshake 691 ms. ICMP 172–188 ms | **~9 %** of streaming, and it dominates every HTTP interaction | ~14 % | measured |
| 3 | **Board publisher cadence (100 ms window + 23–38 ms sample)**; terminal rooms coalesce at 250 ms | derived ~85 ms mean, ~190 ms worst (board); +125 ms mean (rooms) | **~6 %** (Pulse); ~8 % (terminal room frames) | ~8 % | constants from code; sample from metric |
| 4 | **Connect/replay staleness** (snapshot 1.6–4.1 s old, `replay_age` p50 3.3–3.5 s, first live tick 0.9 s after open) | see §4.3 | not steady state; **dominates first ~2 s after load or reconnect** | – | measured |
| 5 | **`pulse:events` publish tail** (creation → Redis ACK) | p99 452 ms (1 h), 327 ms (24 h); 2.6 % of events over 100 ms; `/healthz` window max up to 952 ms | p50 about 0.4 %, **p99 about 25 %** of a p99 frame | – | measured |

Honourable mentions (not on the streaming path): terminal HTTP tails (holders p95 1.4 s / p99 8.5 s, top_traders p95 1.8 s / p99 8.9 s, token p99 11.6 s, search p95 2.1 s, all 24 h); `/trade/swap/prepare` p50 281 ms / p95 819 ms; client-signed trade total p50 1.4 s / p95 7.0 s; bot decide→confirmed p50 3.1 s (n=5); staging-only browser `main_delay` p95 3.4 s.

What is NOT a contributor today: Redis hop (~1 ms), relay apply, fan-out and mailbox (<3 ms p99), indexer handler (0.2–0.4 ms mean), board publish RTT (0.3 ms p50).

## 6. Gaps to close (so the next measurement is exact)
1. Record the provider stamp: `SubscribeUpdate.created_at`, plus local receive time per update, as `st_indexer_provider_delay_ms` (created_at → recv) and `st_indexer_slot_first_seen` (use LaserStream `slots` updates for a sub-second slot clock). Then ingest lag can be measured from slot first-seen instead of whole-second blockTime.
2. Change `SOL_AVG_SLOT_MS` (400) at `slot_time.rs:66` to about 316 ms or measure it live, and resolve to milliseconds instead of whole seconds (`slot_time.rs:245,253`).
3. Ship shared-update-24 to prod so the `rt_*` hop histograms and browser RUM exist there. Add a sub-5 ms bucket, since the lowest `RT_LATENCY_BUCKETS` bound of 5 ms hides everything.
4. Add an origin histogram for `/pulse/*`, `/discover/*` and `/search`.
5. Always filter `namespace="trenchers"` in dashboards and alerts (the staging scrape silently blends in).

Artifacts (scratchpad/latency/): `capture.py`, `analyze.py`, `capture-20260915T133032Z.jsonl`, `room_capture.py`, `room-20260915T133525Z.jsonl`, `room_trade_pts.json`, `slotfit.json`, `curl_bench.sh`, `raw_curl.txt`, `healthz-132636.json`, `executor_774.rs` (prod-image source extract).
