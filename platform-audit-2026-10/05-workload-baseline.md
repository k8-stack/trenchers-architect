# 05 — Measured production workload baseline

Status: DRAFT · 2026-10-29 · stream 05 · Sources: backend `d0dc05d9a` (metric definitions), prod Prometheus `franktrench-production`
(window 2026-10-26 17:30Z to 2026-10-29 17:30Z unless stated), prod ClickHouse system tables, Helius and Azure APIs via the ops MCP.
Raw results: `evidence/05-workload/` (index in its `README.md`; every PromQL/SQL is in `queries.jsonl`).

## Summary

- **Ordinary 72 h** (10-26 17:30Z to 10-29 17:30Z): the indexer saw **113.4 M Stream-A tx frames** (437/s mean, p50 423, p95 662, p99 764, max 872 per second at a 5 min rate), parsed 82.1 M venue events, and inserted **61.5 M `pulse.trades` rows** (237/s, 20.5 M/day).
- **Peak hour** by inbound frames: 2026-10-27 19:41Z to 20:41Z, 2.483 M frames (690/s), 1.04 M trade rows, 39.2 M Redis commands, 111.5 GB Redis ingress. The hourly floor is about 0.98 M frames (272/s) at 07:41Z on 10-29, so the diurnal swing is 2.5×.
- **Indexer CPU** is 2.52 cores mean (p50 2.51, p99 3.70, max 4.14; limit 7). That is **5.75 ms CPU per frame** over 72 h and **4.0 ms at the peak hour**. Throttling is nil (6.6e-5 of periods, 1.6 s in 72 h). The CPU bound is not reached; this does not say what capacity is.
- **Indexer memory** is the binding resource: p50 14.8 GiB, p99 19.2 GiB, max 25.2 GiB, all summed across overlapping pods, against a **20 GiB per-pod limit**. In the 10-27 flood one pod reached 20.39 GB (95% of the limit). 17 distinct indexerd pods ran in 72 h (16 rollouts or restarts, 6 inside the 10-27 11:43Z to 12:59Z flood).
- **Redis is the largest byte mover in the system**: 7.20 TB in and 3.69 TB out in 72 h (27.8 MB/s in, 14.2 MB/s out), 2.30 B commands (8.9 k/s mean, 18.4 k/s max), 783 M PUBLISH and 849 M HSET. Input rose 40% on 10-26 while frames fell 17%. Redis memory grew 2.3 to 3.4 GB in 14 days.
- **ClickHouse**: trades grew by 20 M rows/day; the table is now 2.351 B rows / 433.7 GB compressed. The PVC is 590.8 GB of 1,082 GB used, **+144 GB in the last 24 h**. The materialized view `trades_marks` writes 15.3 rows per trade row and is the largest write by bytes.
- **WS** is small in fan-out (21 to 35 connections) but egress is 425.6 GB in 72 h (1.64 MB/s), 92% uncompressed msgpack `pulse` frames.
- **Provider**: Helius cycle 10-15 to 11-14 is at 65% of credits at 49% of the cycle; **RPC is 83% of credits** (108.3 M of 130.0 M) at 37 req/s; LaserStream transfer is 446 GB/day.
- Where independent sources were compared, 11 reconcile within 5% and 6 do not; section 5 lists each.

## Scope and method

Measured, not inferred. This document does not estimate capacity from traffic (brief PHASE 1C); the capacity model is doc 16.

**Prometheus facts [Verified]**

| Item | Value | Source |
|---|---|---|
| Retention | 45 d time, 28 GiB size guard | `k8s/frankfurt/monitoring/monitoring-values.yaml:25-26` @ d0dc05d9a |
| Global scrape interval | 30 s | `monitoring-values.yaml:28` |
| Per-service scrape interval | 30 s (st-indexerd, st-botd, st-ai, st-mcpd, st-labd, alt-fleetd); st-api and st-ws via their ServiceMonitors (not re-read); venue-idl-watch 60 s | `servicemonitor-*.yaml` interval |
| Query tool horizon | `prom_query_range` max 20160 min (14 d) ending now; instant queries accept `@ <ts>` and `offset`, so 72 h windows ending 17:30Z are evaluated with `@ 1793295000` | probed 2026-10-29 17:59Z |
| Window start | 2026-10-26 17:30Z (the brief says 17:00Z; the half hour was dropped to keep a clean 72 h = 259,200 s) | – |

**Statistics.** "pXX/max" of a rate = quantile of `rate(x[5m])` sampled every 5 min over the 72 h (864 points). Totals = `increase(x[72h] @ 1793295000)` (Prometheus extrapolates at window edges; error under 0.1% at 30 s scrape for these magnitudes). Only totals and ratios are computed; no number was produced outside the queries.

**Namespace filter.** All queries use `namespace="trenchers"`. Prometheus also holds the `staging` namespace with the same job names; leaving the filter out roughly doubles pod counts (verified: 111 series for `st_indexer_stream_tx_frames_total` across both).

**Windows**

| # | Window | Definition |
|---|---|---|
| W1 | ordinary 72 h | 2026-10-26 17:30Z to 10-29 17:30Z. Contains the 10-27 OOM flood and seven deploy windows. It is "ordinary" in the brief's sense (ends before the live incident), not "quiet". |
| W2 | peak hour | busiest hour by `increase(st_indexer_stream_tx_frames_total[1h])` among 72 hourly points: **10-27 19:41:14Z to 20:41:14Z** (point `@ 1793133674`) |
| W3a | indexerd OOM flood | 10-27 11:30Z to 13:05Z (95 min). Start/end from the project post-mortem (11:31 to 13:03Z) and pod creation times (11:43, 11:59, 12:05, 12:26, 12:32, 12:59Z). |
| W3b | st-api pool incident | from 10-29 17:40Z; first symptoms in metrics at 17:05 to 17:25Z (section 4.3). Not in any aggregate except a 0.5 h tail inside W1. |
| W4 | deploy windows | 17 `kube_pod_created` times for `st-indexerd-*` (table in 4.4) |
| W5 | trends | 14 d daily (range query ceiling); 30 d/44 d requested for PVC but series absent (section 6) |

**Prior baselines used for deltas**: `architect/data-platform/research/live-measurements-2026-09-14.md` (§6 to §8, "D14"), `architect/clickhouse-optimization/TELEMETRY.md` (09-30 scoreboard baselines, "CH30"). `architect/redesign/TELEMETRY.md` was read for metric names only.

## Findings

### 1. Inbound events and bytes

**1.1 Frames and rate [Verified]**

| Series | Metric / PromQL | Value |
|---|---|---|
| Stream-A tx frames total | `sum(increase(st_indexer_stream_tx_frames_total[72h]))` | 113,387,799 |
| Rate p50 / p95 / p99 / max | `sum(rate(...[5m]))` subquery 5 m | 422.6 / 661.6 / 764.0 / 871.9 frames/s |
| Mean | total ÷ 259,200 s | 437.4 frames/s |
| Hourly min / max in W1 | `increase(...[1h])`, hourly points | 982,802 (10-29 07:41Z) / 2,482,596 (10-27 20:41Z) |

Definition (`crates/st-indexer/src/daemon_metrics.rs:2104` @ d0dc05d9a): "Stream-A tx frames seen by the socket router". It counts frames, one per transaction delivered by the provider; it is the denominator for late frames.

Daily frames (M): 50.1, 52.8, 49.7, 44.3, 46.4, 47.6, 50.5, 52.3, 46.8, 42.3, 39.2, 43.1, 39.6, 37.5, 36.5 for 10-15 to 10-29 (days end 18:05Z). **Frames are falling about 30% over 14 days**; CPU is flat (2.4 to 3.1 cores), trade rows are flat (18.4 to 22.3 M/day). [Verified]

**1.2 Bytes: three non-equivalent sources [Verified, with unit caveats]**

| Source | 72 h total | Mean rate | Meaning |
|---|---|---|---|
| `st_stream_a_venue_bytes_total` | 1.217 TB | 4.70 MB/s | encoded tx-info length, **counted once per venue the tx touches** (overlapping; `crates/st-common/src/metrics.rs:8105`) |
| `st_stream_a_venue_tx_total` | 145.1 M | 560/s | same overlap: 1.28× the 113.4 M frames |
| container RX, `st-indexerd-*` pods | 1.516 TB | 5.85 MB/s | all inbound bytes: provider stream, ClickHouse replies, Redis replies, RPC; includes overlap pods |
| Helius billed LaserStream transfer | 6.576 TB over 10-15 to 10-29 18:04Z (14.75 d) | 5.16 MB/s (446 GB/d) | provider side, different window |

The venue-overlap counter cannot be divided by frames to get bytes per frame (10.7 KB would overstate by about 28%). A non-overlapping per-frame byte counter does not exist. **[PA-05-01]** For comparison with D14: 504 GB/day then, 446 GB/day now (-11%), consistent with fewer frames.

**1.3 Parsed, registry, stored, per venue [Verified]**

`st_indexer_decode_funnel_total{stage}`, 72 h:

| Stage | Events | % of parsed |
|---|---|---|
| parsed | 82,084,810 | 100 |
| registry | 64,484,015 | 78.6 |
| writer_sent | 51,490,306 | 62.7 |
| stored | 61,415,907 | 74.8 |
| writer_deduped / writer_send_failed | 0 / 0 | 0 |
| writer_refused | 2 | 0 |

`st_indexer_parser_calls_total`: 1,851,672,051 empty + 79,053,391 matched = 1.931 B calls = 17.0 calls per frame (17 parsers) with 4.1% matching. 79.05 M matched vs 82.08 M parsed: 3.8% apart (an event can match more than once or come from a non-matched path; not traced). [Inferred]

Parsed events by venue (72 h): pumpswap 41.49 M (50.5%), meteora_damm_v2 15.50 M, pump_fun 11.86 M, meteora_dlmm 3.24 M, raydium_clmm 2.99 M, whirlpool 2.68 M, meteora_dbc 2.22 M, raydium_cpmm 1.16 M, raydium_launchpad 0.68 M, raydium_v4 0.16 M, meteora_damm_v1 0.11 M, moonit 410.

The stages are not additive: `stored` (61.4 M) exceeds `writer_sent` (51.5 M) by 9.9 M, and registry-to-parsed loses 17.6 M (21.4%) with no reason label. `stored` therefore includes a path that does not pass `writer_sent` (heal/replay lanes, [Hypothesis]) and the 21.4% drop at the registry is unexplained without reading `crates/st-indexer` code (stream 03/13). **[PA-05-06]**

**1.4 Rejected and deduplicated [Verified]**

`st_indexer_ch_rows_total{table="trades"}`, 72 h: inserted 61,495,603; dropped **5,113.6**; dedup_boot_band 6,354; dedup_committed 583; dedup_preexisting 108; dedup_in_batch 2; dropped_catchup / past_retention / shed_historical / heal_enqueue_refused / redrive_enqueued: 0. All 5,113.6 dropped rows fall in the 24 h before 13:05Z on 10-27 and none in the last hour of that window, i.e. inside the OOM flood (section 4.1). The counter is the only loss evidence; the restart gaps that the flood created are measured by other metrics (watermark gap, heal) that this stream did not pull. **[PA-05-02]**

Rows for non-trade tables (inserted, 72 h): holder_state 79.16 M, transfers 12.81 M, trades_unpriced 4.12 M, cohorts 2.09 M, slot_expected 1.21 M, holder_book_meta 1.17 M, token_card 0.68 M, shed_ranges 0.22 M, wallet_links 0.20 M, creates 0.17 M, fee_claims 0.12 M, coverage 0.09 M, graduations 15.6 k, watermarks 18.3 k, token_boosts 7.7 k, dex_orders 6.4 k.

### 2. Indexer resources

**2.1 CPU, throttling, memory [Verified]**

| Series | p50 | p95 | p99 | max |
|---|---|---|---|---|
| CPU, cores (`rate(container_cpu_usage_seconds_total[5m])`, sum over pods) | 2.51 | 3.44 | 3.70 | 4.14 |
| Memory working set, GiB (sum over pods; overlapping pods double-count) | 13.8 | 17.4 | 17.9 | 23.5 |
| Memory working set, bytes (same) | 14.83e9 | 18.73e9 | 19.21e9 | 25.20e9 |

Limits (`kube_pod_container_resource_limits`, current pod `st-indexerd-6f7b9b46f-692q4`): CPU 7 cores, memory 21,474,836,480 B (20 GiB). D14: 6 CPU request / 7 limit and 26 Gi; the memory limit is now 6 GiB lower.

- Total CPU: 652,494 core-seconds in 72 h (mean 2.517 cores).
- **CPU per frame**: 652,494 ÷ 113,387,799 = **5.75 ms/frame** (72 h), **4.00 ms** (peak hour: 9,930 core-s ÷ 2,482,596), **7.38 ms** (flood window: 16,973 core-s ÷ 2,299,052). The ratio differs because boot work (hydration, handover overlap) is in the numerator but not in the denominator: more restarts means more CPU per frame. It is not a per-event cost to size from.
- Throttling: `increase(throttled_periods)/increase(periods)` = 6.6e-5; throttled seconds 1.65 in 72 h; flood window 0.52 s. [Verified] No CPU throttling anywhere.
- Current pod: working set 10.39 GB at 12:05Z (10 min after start), 14.84 GB at 15:05Z, 15.77 GB at 18:05Z. Growth +5.4 GB in 6 h, flattening. [Verified]
- Registry cards (`st_indexer_card_count`): p50 514 k, max 600 k in W1; 530 k (10-28 12:05Z) to 600 k (10-29 18:05Z), +2.3 k/h. D14: 858 k cards. Wanted/subscribed stream set 5,130 of cap 50,000. Card evictions 6,716 in 72 h.

**2.2 Restarts, OOM, stream health [Verified]**

- Pods: 17 distinct (Section 4.4). `increase(kube_pod_container_status_restarts_total[72h])` by container: st-indexerd 8.1, st-api 14.0, st-wallet-tracker 12.0, st-botd 2.0 (values are extrapolated, so they are integers ±0.1). A sum difference of the raw counter at two timestamps gives 0 for indexerd because the OOM-restarted pods no longer exist at the end timestamp; do not use it. **[PA-05-12]**
- Provider stream: `st_indexer_stream_reconnects_total` +5.0; `stream_silence_stops_total` 0; `stream_late_frames_total` +1,943 (0.0017% of frames). [Verified]
- Scrape coverage: `avg_over_time(up)` is 1.0 for 14 pods, 0.9986 for 1 and 0.9444 for 2 (pods `d7c67844f-lvqn2` and `b9dd9c46b-6szbw`, which lived minutes during the flood). **[PA-05-11]**

### 3. Persistence: ClickHouse

**3.1 Writes: three sources reconcile for `trades`, and one does not [Verified]**

| Table | App `st_indexer_ch_rows_total{outcome="inserted"}` | `system.part_log` NewPart rows | Δ | Verdict |
|---|---|---|---|---|
| trades | 61,495,603 | 61,510,345 | +0.024% | reconciles |
| trades_unpriced | 4,115,204 | 4,117,432 | +0.054% | reconciles |
| transfers | 12,806,252 | 12,863,704 | +0.45% | reconciles |
| cohorts | 2,087,837 | 2,082,272 | -0.27% | reconciles |
| holder_state | 79,156,528 | 86,216,880 | +8.9% | **does not**; app counter and part rows disagree (cause not traced; holder_state parts are 54,425 = flush count, 1,584 rows/part, matching the app mean batch 1,594) |
| `system.query_log` `written_rows` for `pulse.trades` | – | 1,572,181,392 | 25.6× | **unit mismatch**: `written_rows` is per query and includes materialized-view target rows; `arrayJoin(tables)` assigns the whole query to every table. Do not use for per-table rates. **[PA-05-07]** |

Flush counts: `st_indexer_ch_inserts_total` = 599,202 in 72 h (2.31/s). Batch sizes (mean rows per flush, `ch_insert_rows_sum/count`): holder_state 1,594; trades 1,081 (61.50 M ÷ 1,081 = 56,886 flushes vs 56,888 `NewPart` rows for trades: reconciles); transfers 255; trades_unpriced 82; cohorts 58; slot_expected 25; holder_book_meta 23; token_card 14; wallet_links 12.

**3.2 Write amplification by materialized view [Verified]**

`system.part_log` NewPart, database `pulse`, 72 h (rows / new-part bytes):

| Table | Rows | New-part bytes | Rows per trade row (61.5 M) |
|---|---|---|---|
| trades_marks | 943.4 M | 81.2 GB | **15.3** |
| transfers_v2 | 700.1 M | 50.9 GB | backfill job (546 parts), not workload |
| trades | 61.5 M | 14.5 GB | 1.0 |
| holder_state | 86.2 M | 5.0 GB | – |
| trader_pnl_daily | 45.8 M | 4.4 GB | 0.74 |
| mint_daily | 30.9 M | 4.4 GB (170,537 parts) | 0.50 |
| candles_1s / candles_usd_1s / candles_1m | 29.2 M / 29.2 M / 28.3 M | 2.6 / 2.7 / 2.6 GB | ≈0.47 |
| `*_relayout_next` (candles_1m, trades_unpriced, cohorts, mint_price_summary) | 102.5 M + 35.9 M + 10.2 M + 3.9 M | 6.2 + 3.6 + 7.3 + 0.2 GB | one-off relayouts, not workload |

The 30 largest tables account for 213 GB of new parts in 72 h; excluding the relayout/backfill tables (about 68 GB) the organic figure is about 145 GB per 72 h (48 GB/day) before merges. `trades_marks` alone is 56% of that. **[PA-05-08]** The cause (ordering of the marks view, 15 rows/trade) belongs to stream 07.

`mint_daily` writes 170,537 parts in 72 h (0.66/s) for 30.9 M rows; that is 181 rows/part. Parts per second is the load, not rows. [Verified]

**3.3 Reads [Verified]**

`system.query_log`, 72 h, `query_kind='Select'`, types QueryFinish + ExceptionWhileProcessing:

| User | SELECTs | Read bytes | Read rows | p50 / p95 / p99 / max ms | Exceptions |
|---|---|---|---|---|---|
| trenchers (st-indexerd, st-api) | 6,005,385 (23.2/s) | 73.46 TB (283 MB/s mean) | 876.7 G | 9 / 137 / 572 / 202,036 | 2,155 |
| wt_walker | 124,977 | 1.82 TB | 1.9 G | 19 / 638 / 2,137 / 17,064 | 760 |
| wt_api | 54,883 | 0.37 TB | 1.6 G | 24 / 115 / 225 / 3,790 | 6 |
| ops_mcp_ro | 6,662 | 0.31 TB | 4.1 G | 53 / 206 / 631 / 30,400 | 4 |
| wt_live | 34,592 | 0.02 TB | 0.07 G | 2 / 5 / 202 / 2,868 | 0 |

Delta vs CH30 (2026-09-30, 24 h, all users): read bytes 60.4 TB/day (44.88 finished + 15.53 killed) → 24.8 TB/day (all users, W1 mean), -59%. SELECTs 1.49 M/day → 2.06 M/day, +38%. Latency (finished only there; finished + errored here, so not identical): 6/63/786 ms → 9/137/572 ms. Exceptions 2,829/day (code 159 only) → 2,925/3 = 975/day (all codes, trenchers + others). The definitions differ; treat the bytes and counts as comparable, the latency as indicative. **[PA-05-09]**

App-side client count: `st_indexer_ch_query_duration_seconds_count` = 5,783,923 (ok 5,779,744; cancelled 1,865; server_error 1,315) vs 6,005,385 trenchers SELECTs, 3.7% lower. The gap is st-api's own raw-HTTP statements (separate `st_api_ch_*` family, not summed here) and probes. [Inferred]

Top client families by cumulative client seconds (72 h): cohort_backfill 62,283 s (610 k calls), chart_1s 37,183 s (746 k), cohort_rederive 25,490 s (219 k), cohort_birth 21,447 s, token_card_lookup 19,545 s (581 k), tape_page 15,698 s, candle_repair 14,844 s, coverage_lookup 13,662 s (419 k), mint_daily_counters 12,827 s (619 k), ath_candle_floor 10,883 s (225 k), holder_meta 10,791 s (467 k). The top three consumers of time are background (cohort_*), not user-facing.

**3.4 Storage by table and growth [Verified]**

`system.parts` active, 2026-10-29 ~18:00Z (full 25-row list in `ch_parts_by_table.csv`):

| Table | Rows | Compressed | Bytes/row | Parts |
|---|---|---|---|---|
| trades | 2.351 B | 433.7 GB | 184 | 1,534 |
| transfers_v2 | 523 M | 54.7 GB | 105 | 4,145 |
| trades_marks | 621 M | 52.0 GB | 84 | 204 |
| transfers | 524 M | 38.1 GB | 73 | 118 |
| trader_pnl_daily | 370 M | 35.9 GB | 97 | 75 |
| holder_state | 345 M | 20.1 GB | 58 | 18 |
| candles_1s | 264 M | 18.4 GB | 70 | 216 |
| candles_usd_1s | 213 M | 16.5 GB | 77 | 212 |
| candles_1m_prev_day8192 | 109 M | 8.2 GB | 75 | 742 |
| cohorts | 7.1 M | 7.0 GB | 973 | 15 |
| candles_1m | 105 M | 6.2 GB | 59 | 24 |

Disk (`system.disks`): local `default` 1,081.9 GB total, 490.6 GB free; `blob`/`blob_cached` are object storage with undefined totals. Volume (kubelet): `clickhouse-data-clickhouse-0` 590.8 GB used.

| Offset | Used GB | Note |
|---|---|---|
| now | 590.8 | |
| -1 d | 446.3 | **+144.5 GB in 24 h** |
| -3 d | 382.1 | |
| -7 d | 470.0 | |
| -14 d | 418.6 | |
| -30 d, -44 d | no series | **[PA-05-18]** |

Daily used GB 10-15 to 10-29: 418.6, 428.5, 431.0, 434.6, 457.3, 470.5, 483.4, 470.0, 485.0, 354.4 (-130.7 GB, 10-24 cleanup), 367.7, 383.1, 399.0, 446.3, 590.8. Organic growth between cleanups: +13 GB/day (10-24 to 10-27), then +47 GB (10-27 to 10-28) and +144 GB (10-28 to 10-29), the last two matching the `*_relayout_next` and prev-table writes in 3.2 and the memory note "step 11 relayout" for cohorts. The temporary component is not separable from live metrics. **[PA-05-10]**

`pulse.trades` vs CH30 (2026-09-30: 286.69 GiB, 1.775 G rows, 173.4 B/row): now 403.9 GiB, 2.351 B rows, 184.4 B/row; +117.2 GiB and +576 M rows in 29 d = **4.04 GiB/day and 19.9 M rows/day**; app inserts in W1 are 20.5 M/day. Reconciles within 3%. [Verified] vs D14 (09-14: 1.46 B rows, 230.8 GiB): +0.891 B rows in 45 d = 19.8 M/day.

### 4. Redis, pub/sub, WS, API, bots

**4.1 Redis [Verified]**

| Series | Value (72 h) | Rate |
|---|---|---|
| commands processed | 2,303,562,688 | mean 8,887/s; p50 8,695, p95 11,785, p99 16,393, max 18,387 |
| `redis_net_input_bytes_total` | 7.196 TB | 27.76 MB/s |
| `redis_net_output_bytes_total` | 3.686 TB | 14.22 MB/s; p50 13.28, p95 20.17, p99 21.89, max 24.95 MB/s |
| pod network RX / TX (`redis-0`) | 7.313 TB / 3.807 TB | exporter vs kernel: +1.6% / +3.3% (reconciles; exporter counts only Redis traffic) |
| memory used | p50 3.03 GB, max 3.46 GB | 3.39 GB at 18:05Z; was 2.31 GB 14 d ago |
| clients | p50 125, max 197 | |
| PVC `redis-data-redis-0` | 3.88 GB used | |

Commands by `cmd` (72 h): hset 849.0 M (3,275/s), publish 783.2 M (3,022/s), get 173.0 M, evalsha 168.0 M (648/s), setex 83.8 M, multi = exec 54.7 M, xadd 51.7 M, time 35.9 M, del 25.5 M, set 4.9 M, spop 4.4 M.

Delta vs D14 (2026-09-14): ops 14.8 k/s instantaneous → 8.9 k/s mean (-40%); PUBLISH lifetime rate 10,583/s → 3,022/s (-71%); input 44.7 MB/s → 27.8 MB/s (-38%); **output 5.96 MB/s → 14.2 MB/s (+138%)**; memory 1.46 to 1.57 GB (maxmemory 1.95 G) → 3.03 to 3.46 GB (live maxmemory is 3,800 mb per project memory, STS restart pending). D14 observed ingress 7.5× egress; it is now 1.95×. The bot-plane publish storm in D14 appears to have shrunk, output grew. [Inferred, no per-channel byte counters on either date]

Trend (daily, 10-15 to 10-29): input GB/day 1,575 → 1,754 (10-23) → 1,691 → **2,134 (10-26), 2,407, 2,481, 2,341**; output GB/day 1,367 → 1,011 (10-25) → 1,163 → 1,300 → 1,236 → 1,152. Input per frame went from 30 KB (10-15: 1,575 GB ÷ 50.1 M) to 64 KB (10-29: 2,341 GB ÷ 36.5 M). Something added about 450 to 700 GB/day of ingress on 10-26 with no matching increase in frames, trades or CPU. The cause is not identifiable from the exporter (no per-client byte attribution). **[PA-05-04]**

Byte attribution gap: the only app-side Redis byte counters are the board (`st_indexer_board_tick_bytes_total` 12.4 GB, `board_snapshot_bytes_total` 11.3 GB in 72 h, 2.50 M board publishes). Together 23.6 GB, 0.33% of Redis input. The remaining 7.17 TB has no app-side byte counter. Redis app publish bytes vs exporter input cannot be reconciled with existing metrics. **[Unknown]** Safe way to settle: add `rt_publish_bytes_total{hop,channel_class}` in a later program; short-term, a 5-second sampled `PUBSUB`/`CLIENT LIST` `tot-net-in` per client name (read-only) can attribute input per connection.

**4.2 Event hops and pub/sub [Verified]**

`rt_events_total{hop}` by job, 72 h:

| Job | produced | published | ws_received | ws_sent |
|---|---|---|---|---|
| st-indexerd | 474,776,245 | 390,673,045 | – | – |
| st-botd | 253,035,248 | 253,035,225 | – | – |
| st-api | 832,751 | 832,750 | – | – |
| st-ws-server | – | – | 1,225,182,138 | 168,263,432 |

- Indexer produced to published: 84.10 M events differ. `rt_events_transformed_total` 72.51 M (price updates folded) + `rt_events_dropped_total` (lagged 3.69 M, not_viewed 5.50 M, quality_floor 2.89 M, conflated 2.02 M, unknown_mint 45 k, room_evicted 3.9 k = 14.15 M) = 86.66 M, within 3% of 84.10 M (residual -2.56 M). [Inferred: the counters overlap in meaning; no per-event proof]
- Fan-in: published sum (indexerd + botd + api) = 644.54 M. `ws_received` is 1,225.18 M = **1.90×**; with 2 ws-server replicas each receiving every message, 2× would be 1,289.1 M; observed is 95.0% of that. [Inferred] `ws_received` ÷ `ws_sent` = 7.3: 87% of what ws-server receives is not forwarded to any client. With 21 to 35 connections, per-room interest filtering does the work; nothing is wrong, but 1.2 B events per 72 h (4,725/s) are processed by ws-server to deliver 168 M (649/s).
- Indexer `produced` by type: pulse_trade 89.9 M, room_bar 89.2 M, room_stats 77.0 M, price_update 72.5 M, room_trades 55.3 M, room_cohorts 37.3 M, pulse_metadata 27.9 M, terminal_trade 12.6 M, pulse_migrated 7.4 M, discover_top 5.1 M.
- Unit mismatch: `bot_events_publish_total` 510.6 M is 2.02× `botd_events_published_total` 253.05 M (= rt produced/published for botd). They count different layers (aggregate vs per-channel) [Hypothesis]; use `rt_events_total` only. **[PA-05-14]**

**4.3 WebSocket [Verified]**

| Series | Value |
|---|---|
| `ws_active_connections` (sum over pods) p50 / p95 / p99 / max | 21 / 29 / 33 / 35 |
| now | 22 (pods: 10 + 13) |
| D14 comparison | 34 now, 22.9 24 h avg, 7 d peak 47 |
| `ws_pulse_sessions` now | 4 |
| `ws_egress_bytes_total` | 425.64 GB (1.64 MB/s mean) |
| – `pulse` msgpack (no deflate) | 392.90 GB (92.3%) |
| – `bot` msgpack_deflate | 26.42 GB (6.2%) |
| – `pulse` msgpack_deflate | 5.99 GB |
| – control (both encodings) | 0.28 GB |
| – price / wallet / trade | 3 MB / 38 MB / 25 kB |
| `ws_room_frames_total{verdict}` | ok 374.35 M; unsequenced 201.63 M (35.0%); reset 29.1 k; dup 2.6 k; gap 0; dropped_n 0 |
| `ws_frames_dropped_total` | 0 |
| `ws_redis_sub_reconnects_total` | 0 |
| peak hour: egress / connections | 6.90 GB (1.92 MB/s) / 26 max |

Per-connection egress is 1.64 MB/s ÷ 21 = 78 KB/s p50. The audit does not see browser clients, so no claim on browser update rate or rendering frequency is made; the FE side is unmeasured here (section 6). `ws_pulse_sessions_behind/refused/reaped` were not pulled. The 35% `unsequenced` frame share is unexplained here (stream 08). **[PA-05-13]**

**4.4 Deploy windows (pod starts, `kube_pod_created`) [Verified]**

st-indexerd, UTC: 10-26 16:37, 10-27 05:57, 11:43, 11:59, 12:05, 12:26, 12:32, 12:59, 15:23, 18:39, 10-28 06:46, 08:09, 08:25, 08:51, 11:11, 10-29 05:49, 11:56. Each start is a handover: the new pod hydrates while the old one still runs, so summed memory and CPU double-count for minutes (summed memory max 25.2 GiB exceeds the 20 GiB per-pod limit for this reason). Distinct pods in 72 h by container: st-ws-server 28, st-api 24, st-wallet-tracker-api 19, st-mcpd 18, st-indexerd 17, st-botd 12, st-ai 11, st-wallet-tracker-walker 11, alt-fleetd 10, st-rt-canary 10, st-wallet-tracker 10, st-labd 4, clickhouse 2, redis 1.

Memory notes: knob flips (10-28 11:11Z) cause 4-5 min handover gaps per project memory; those are not separable from deploys in Prometheus. The indexerd deploy cadence is 17 in 72 h (one per 4.2 h); 6 of them are the flood.

**4.5 Flood and incident windows**

*W3a, 10-27 11:30Z to 13:05Z (indexerd OOM flood)* [Verified]

| Metric | Value |
|---|---|
| frames in window | 2,299,052 (404/s, at the daily floor, not elevated) |
| `/terminal/.../candles` requests in 95 min | 431,922 (75.8/s), 59% of the 72 h candles total (731,242) |
| CPU | 16,973 core-s (2.98 cores avg; 7.38 ms/frame) |
| summed memory max | 25.87 GB; single-pod max 20.39 GB vs 21.47 GB limit (94.9%) |
| throttled | 0.52 s |
| trades rows dropped (counter) | 5,113.6 |
| new pods | 6 (11:43 to 12:59Z) |

The flood raised request load (59% of 72 h candles in 1.3% of the time) while provider load stayed at the daily low; memory, not CPU, failed. This agrees with the post-mortem (glibc retention, load-shedding st#4049/#4050). The drops are bounded to this window. **[PA-05-02]**

*W3b, 10-29 17:05Z to 18:05Z (st-api)* [Verified, 10-minute steps]

| Time | 5xx/s | p99 (s) | pg pool size / idle |
|---|---|---|---|
| 17:05 | 0.007 | 0.47 | – |
| 17:15 | **0.120** | **7.90** | – |
| 17:25 | 0.067 | 3.76 | 36 / 18 |
| 17:35 | 0.004 | 0.46 | 46 / 40 |
| 17:45 | 0.004 | 0.46 | 33 / 25 |
| 17:55 | 0.011 | 2.28 | 36 / 27 |
| 18:05 | 0 | 1.12 | 35 / 26 |

The latency and 5xx spike started by 17:10 to 17:15Z, 25 to 30 minutes before the 17:40Z start stated for the incident. `st_db_pool_connections` shows size 33 to 46 and idle 18 to 40; at 10-minute samples it does not show exhaustion. Waits are not exposed in the metric family I found (`db_pool_connections_*`, `st_db_pool_connections` only), so pool wait time is **[Unknown]**. **[PA-05-15]** W1 includes the 17:05 to 17:30Z tail; its effect on 72 h aggregates is under 0.7% of requests (2,204,729 total) and is negligible for rates.

**4.6 st-api [Verified]**

72 h: 2,204,729 requests (8.5/s mean): 2xx 2,176,912; 4xx 25,884; 5xx 1,933 (0.088%). Aggregate p50 16.5 ms, p99 653 ms (`histogram_quantile` over `rate([72h])`, bucket ceiling 10 s).

| Route | Calls | Total seconds | Mean ms |
|---|---|---|---|
| /tokens/{mint}/exec-context | 871,981 | 35,778 | 41 |
| /portfolio/holdings | 354,962 | 47,466 | **134** |
| /bots/{id}/trades | 116,914 | 7,147 | 61 |
| /bots | 58,326 | 9,183 | 157 |
| /bots/notifications | 71,199 | 5,375 | 75 |
| /bots/stats | – | 5,216 | – |
| /bots/{id}/positions | 79,903 | 3,089 | 39 |
| /health, /health/live | 103,086 / 73,521 | – | – |

Routes with p99 near the 10 s ceiling (72 h): `/trackers/{id}/scan`, `/wallets/{addr}/scan`, `/bots/{id}/wallet/fund`, `/bots/{id}/resume`, `/internal/ai/market/wallet-activity`, `/trackers/transfers` (9.85 s), `/trade/swap/prepare` (7.2 s). Counts for these are small. The most expensive by time are `/portfolio/holdings` (47,466 s) and exec-context (35,778 s) together 63% of the top-12 seconds.

st-indexerd also serves user HTTP (`st_indexer_terminal_http_requests_total`, 72 h): candles 731,242 (2.82/s), snapshot 174,927, trades 171,434, token 28,326, tokens_batch 10,750, top_traders 5,208, holders 2,420, pools 1,760, status 729, dev_tokens 667, open 212, search 41. So the indexer process is both ingest and the primary chart/tape server. [Verified]

**4.7 Bots [Verified, partial]**

72 h: `bot_trades_total` 3,002; `bot_trade_facts_received_total` 601,644; `bot_trade_facts_published_total` 200,580 (33.3%); `bot_trade_persist_failed_total` 265; botd `rt_events` produced 253.0 M (the largest consumer of Redis publish after the indexer). `bot_engine_tasks_running` max 599. botd CPU p50 2.92 cores, max 5.27, memory max 3.93 GB. Facts received vs published at 33% needs stream 09 to explain; the `unpublished` ratio alert exists (`namespace_fact:bot_trade_facts_unpublished:ratio30m`). Signals consumed per second and commands issued per second were not isolated (no distinct counter identified in the time available). **[Unknown]**

**4.8 Provider credits and spend [Verified]**

Helius (`helius_usage`, 2026-10-29 18:04Z, cycle 10-15 to 11-14, plan professional_plus_5_v4, 200 M credits):

| Item | Value |
|---|---|
| used | 130.05 M (65.0%) at 49.2% of cycle; projected 264.4 M; exhaustion in 7.9 d |
| RPC | **108.30 M credits (83.3%)**, 47.59 M requests (37.3 req/s over 14.75 d; 2.28 credits/request) |
| LaserStream gRPC | 19.45 M credits; 6.576 TB transfer |
| DAS / enhanced / wallet | 1.55 M / 0.75 M / 9.9 k credits |
| per day (cycle to date) | 8.82 M credits/day: RPC 7.34 M, LaserStream 1.32 M |

Delta vs D14: LaserStream 182.5 M credits (67.9%) at 504 GB/day, RPC 69.4 M credits at 25 req/s. Now RPC is 83% (+56% in req/s) and LaserStream credits are about -78% per day (1.32 M/day vs 6.08 M/day = 182.53 M over a 30 d cycle) while transfer fell only 11%, so the LaserStream billing basis changed or the 09-14 figure included other items [Hypothesis]. The per-GB credit rate cannot be derived from this API. The README's `RpcCreditBurnRateCeiling` alert (>3 M/day) is exceeded by 2.4×. [Verified]

Azure (`azure_cost`, cache fetched 2026-10-29T00:18Z; values through 10-28; USD):

| Item | Value |
|---|---|
| month to date | $5,308.82 |
| by service | Virtual Machines 1,383.22; Foundry Models 1,373.81; GitHub 1,306.85; Storage 540.68; Load Balancer 258.77; Bandwidth 238.38; VNet 67.77; Monitor 58.69; Log Analytics 51.90; Network Watcher 28.72 |
| by resource group | prod managed RG 2,242.40; `franktrench-production` 1,532.89; GitHub (blank) 1,306.85; staging managed RG 195.05 |
| daily, 10-22 to 10-28 | 134.6, 158.4, 169.7, 161.4, 152.3, 145.0, 109.1; mean $147.2/day |
| infra only (excl. GitHub, Foundry) MTD | $2,628.2 = $93.9/day = $2.8 k/month |

By node pool is **not available** from the API this tool returns (resource groups only). The README's "$3.8k/month run-rate" from `ops_overview` is not reproduced: summed daily over the last seven days is $4.4 k/month with GitHub and Foundry, $2.8 k excluding them. Different definitions; unreconciled. **[PA-05-17]** 10-28 ($109) is partial or low; the cache predates 10-29. Node pools list (README): apparm ×2, botdf8, chpoole4, dataarm8, labdchpool, obsd4, stagingarm, stgdata, wbfimp ×3. Costs per pool require `Microsoft.Compute` VMSS tag grouping, not pulled.

### 5. Reconciliation ledger

| # | Quantity A | Quantity B | A | B | Δ | Verdict |
|---|---|---|---|---|---|---|
| 1 | trade rows: app inserted | CH `part_log` NewPart rows | 61,495,603 | 61,510,345 | +0.024% | reconciles |
| 2 | trade flushes: app `insert_rows_count` | part_log NewPart parts | ≈56,886 (61.50 M ÷ 1,081) | 56,888 | 0.004% | reconciles |
| 3 | trades_unpriced inserted | part_log | 4,115,204 | 4,117,432 | 0.05% | reconciles |
| 4 | transfers inserted | part_log | 12,806,252 | 12,863,704 | 0.45% | reconciles |
| 5 | decode_funnel `stored` | CH inserted trade rows | 61,415,907 | 61,495,603 | -0.13% | reconciles |
| 6 | decode_funnel `writer_sent` | `stored` | 51,490,306 | 61,415,907 | -16% | **disagree** (stage semantics) |
| 7 | parser `matched` | funnel `parsed` | 79,053,391 | 82,084,810 | -3.7% | within 4% |
| 8 | Redis exporter RX | `redis-0` pod RX | 7.196 TB | 7.313 TB | -1.6% | reconciles |
| 9 | indexer published + botd + api | ws_received ÷ 2 replicas | 644.5 M | 612.6 M | -5.0% | reconciles (inferred 2×) |
| 10 | indexer produced - published | transformed + dropped | 84.10 M | 86.66 M | +3.0% | reconciles |
| 11 | CH query_log trenchers SELECT | app `st_indexer_ch_query_duration_seconds_count` | 6,005,385 | 5,783,923 | -3.7% | reconciles (st-api raw HTTP separate) |
| 12 | provider bytes: venue-overlap counter | pod RX | 1.217 TB | 1.516 TB | -20% | consistent, not equal (RX has non-provider traffic) |
| 13 | Helius LaserStream rate (10-15 to 10-29) | pod RX (10-26 to 10-29) | 5.16 MB/s | 5.85 MB/s | +13% | different windows |
| 14 | query_log `written_rows` pulse.trades | app/part_log | 1.572 B | 61.5 M | 25.6× | **unit mismatch** (MV rows) |
| 15 | holder_state: app inserted | part_log rows | 79.16 M | 86.22 M | +8.9% | **disagree**, cause open |
| 16 | `bot_events_publish_total` | `botd_events_published_total` | 510.6 M | 253.1 M | 2.02× | **unit mismatch** |
| 17 | frames | venue_tx_total | 113.4 M | 145.1 M | 1.28× | **overlap** by design |
| 18 | PVC used growth, trades | trades rows × B/row | 4.04 GiB/day (table) | – | – | PVC growth is 3 to 11× higher (relayouts) |
| 19 | Redis app publish bytes | Redis input | 23.6 GB (board only) | 7.196 TB | – | **[Unknown]** no counter |

### 6. Data quality: resets, gaps, cardinality, units

**Counter resets.** Every indexerd counter resets at each of the 17 pod starts. All totals above use `increase`/`rate`, which handle resets; the 10-27 pod churn (6 pods in 76 min) means each pod's final partial scrape is lost (up to 30 s of counts each, bounded at 6 × 30 s × 437/s = 79 k frames, 0.07% of total). Sum of raw counter differences at two instants must not be used (example: restarts = 0, PA-05-12).

**Missing scrapes.** Two pods with `up` mean 0.944; one 0.9986; scrape-failure rate 0 elsewhere. No hole in the 14 d range queries. Prometheus self-scrape health (`prometheus_target_scrape_pool_exceeded_*`) was not pulled. [Verified for indexerd; Unknown for other jobs]

**Cardinality.** With `pod` as a target label, rollout churn multiplies series. In prod+staging `st_indexer_stream_tx_frames_total` has 111 series (one per pod ever seen in 45 d); `st_stream_a_venue_bytes_total` 1,443; in prod indexerd the largest families are `st_indexer_ch_query_duration_seconds_bucket` 1,696 series, `st_indexer_ch_log_rows_total` 1,247, `st_indexer_ch_log_records_total` 1,247, `st_indexer_candles_request_duration_seconds_bucket` 735, `st_indexer_ch_query_rows_returned_bucket` 660, `st_indexer_ch_scoreboard` 337. None of these is unbounded by user ids or mints. **[PA-05-16]** (P3, hygiene: pod churn; queries must always `sum` over pod). `prom_discover` returns up to 1,193 metric names for the indexer namespace; wide label selectors (`{namespace=..}`) return tens of kilobytes.

**Unit mismatches** are listed in section 5 rows 12, 14, 16, 17 and in 1.2. Rates are per second; bytes are decimal (1 GB = 1e9) in this document unless GiB is written; `system.parts` compressed bytes are on-disk compressed; `written_bytes` in `query_log` is uncompressed.

**Windows where sources disagree**: Azure cache stops at 10-28, window mismatches in rows 12 and 13, Helius is billed per cycle (10-15 to 10-29) and not 72 h.

**Unavailable measurements, and the safe way to collect each**

| Missing | Why | Safe collection |
|---|---|---|
| Per-channel / per-client Redis byte attribution | No app counter; exporter has no client label | read-only `redis-cli CLIENT LIST` sampled 3× at 60 s intervals (fields `tot-net-in/out`, `name`), later a counter `rt_publish_bytes_total{hop}` |
| Browser update rate, render frequency | Not in Prometheus; FE telemetry (PostHog/Mixpanel) not queried here | PostHog read-only query for `pulse_frame` events, if instrumented; else FE profiling is out of scope for read-only |
| st-api PG pool wait time | No wait histogram found | add `db_pool_wait_seconds` (next program), meanwhile `pg_stat_activity` via `db_query` (read-only) |
| botd signals consumed/s, commands/s | Not isolated | search `bot_*_total` family in doc 09; metric exists for trade facts only |
| 30 d storage trend | CH PVC series absent at -30 d/-44 d | `ops.ch_storage_snapshot` hourly table via `ch_query` (referenced by CH30 TELEMETRY) |
| Azure by node pool | API returns resource groups | `az consumption usage` filtered by VMSS (outside this MCP) |
| Helius credits per request class vs events | Billing API aggregates | `helius_credit_attribution` memory + `st_indexer_catchup_rpc_calls_total` (not pulled) |
| Restart gap heal counters | not pulled | `st_indexer_restart_gap_slots`, `st_indexer_handover_*` (doc 03/13) |

## Baseline table for docs 14 to 16

One row per quantity. Window W1 unless stated. Confidence: H = verified on at least two independent sources, M = single source verified, L = inferred or incomplete.

| Quantity | Value | Unit | Window | Source | Conf |
|---|---|---|---|---|---|
| Stream-A tx frames, total | 113.39 M | frames | W1 | `st_indexer_stream_tx_frames_total` | M |
| Frames rate mean / p50 / p95 / p99 / max | 437 / 423 / 662 / 764 / 872 | frames/s | W1 | same, 5 m rate | M |
| Frames, peak hour | 2.483 M (690/s) | frames/h | W2 | same | M |
| Frames, trough hour | 0.983 M (273/s) | frames/h | 10-29 07:41Z | same | M |
| Provider bytes (overlap-counted) | 1.217 TB (4.70 MB/s) | bytes | W1 | `st_stream_a_venue_bytes_total` | L (overlap 1.28×) |
| Indexer pod RX / TX | 1.516 / 2.936 TB (5.85 / 11.33 MB/s) | bytes | W1 | `container_network_*` | H |
| Helius LaserStream transfer | 6.576 TB (446 GB/day) | bytes | 10-15 to 10-29 | `helius_usage` | M |
| Parsed venue events | 82.08 M | events | W1 | `decode_funnel{parsed}` | M |
| Passed registry | 64.48 M | events | W1 | `decode_funnel{registry}` | M |
| Stored / inserted trade rows | 61.4 / 61.5 M (237/s; 20.5 M/day) | rows | W1 | funnel, `ch_rows_total`, `part_log` | H |
| Trade rows, peak hour | 1.036 M | rows/h | W2 | `ch_rows_total` | M |
| Trade rows dropped (counted) | 5,114 | rows | W1 (all in W3a) | `ch_rows_total{dropped}` | M |
| Trade rows deduped (all kinds) | 7,047 | rows | W1 | `ch_rows_total{dedup_*}` | M |
| Parser calls / matched | 1.931 B / 79.05 M | calls | W1 | `parser_calls_total` | M |
| Indexer CPU mean / p99 / max | 2.52 / 3.70 / 4.14 | cores | W1 | cAdvisor | H |
| Indexer CPU per frame | 5.75 (4.00 at peak) | ms | W1 (W2) | CPU s ÷ frames | L (boot work in numerator) |
| Indexer CPU throttle | 6.6e-5 | ratio | W1 | cfs periods | H |
| Indexer memory p50 / p99 / max (summed pods) | 14.8 / 19.2 / 25.2 | GB | W1 | cAdvisor | M (overlap) |
| Indexer memory limit (per pod) | 21.47 (20 GiB) | GB | now | kube-state | H |
| Indexer single-pod memory max in flood | 20.39 | GB | W3a | cAdvisor | M |
| Indexer pods / rollouts | 17 / 16 | pods | W1 | `kube_pod_created` | H |
| Registry cards p50 / max | 514 k / 600 k (+2.3 k/h) | cards | W1 | `st_indexer_card_count` | M |
| Stream wanted/subscribed set / cap | 5,130 / 50,000 | tokens | W1 max | `stream_set_*` | M |
| CH insert flushes | 599,202 (2.31/s) | inserts | W1 | `ch_inserts_total` | M |
| CH batch, trades / holder_state / transfers | 1,081 / 1,594 / 255 | rows/flush | W1 | `ch_insert_rows` | H |
| CH new parts, `trades_marks` MV | 943 M rows; 81.2 GB; 15.3 rows per trade | rows, bytes | W1 | `part_log` | H |
| CH new-part bytes, top 30 tables | 213 GB (145 GB organic) | bytes | W1 | `part_log` | M |
| CH SELECTs by trenchers | 6.005 M (23.2/s) | queries | W1 | `query_log` | H |
| CH read bytes, all users | 75.0 TB (24.8 TB/day; 289 MB/s) | bytes | W1 | `query_log` | M |
| CH query latency, trenchers p50/p95/p99 | 9 / 137 / 572 | ms | W1 | `query_log` | M |
| CH exceptions, all users | 2,925 | queries | W1 | `query_log` | M |
| `pulse.trades` size | 2.351 B rows; 433.7 GB; 184 B/row | rows, bytes | now | `system.parts` | H |
| `pulse.trades` growth | 19.9 M rows/day; 4.04 GiB/day | rows, GiB/day | 09-30 to 10-29 | CH30 vs `system.parts` | H |
| CH volume used / total | 590.8 / 1,082 | GB | now | kubelet, `system.disks` | H |
| CH volume 24 h growth | +144.5 | GB | 10-28 to 10-29 | kubelet | M (temporary relayout share unknown) |
| Redis commands mean / p99 / max | 8,887 / 16,393 / 18,387 | cmd/s | W1 | `redis_commands_processed_total` | H |
| Redis PUBLISH / HSET / EVALSHA / GET | 3,022 / 3,275 / 648 / 668 | cmd/s | W1 | `redis_commands_total` | M |
| Redis net in / out mean | 27.8 / 14.2 | MB/s | W1 | exporter + `redis-0` pod | H |
| Redis net out p99 / max | 21.9 / 24.9 | MB/s | W1 | exporter | M |
| Redis net in, peak hour | 111.5 GB (31.0 MB/s) | bytes/h | W2 | exporter | M |
| Redis memory p50 / max / now | 3.03 / 3.46 / 3.39 | GB | W1 | exporter | H |
| Redis clients p50 / max | 125 / 197 | clients | W1 | exporter | M |
| Events published (indexer/botd/api) | 390.7 / 253.0 / 0.83 | M events | W1 | `rt_events_total{hop=published}` | M |
| ws-server events received / sent | 1,225 / 168 | M events | W1 | `rt_events_total` | M |
| WS connections p50 / p99 / max | 21 / 33 / 35 | conns | W1 | `ws_active_connections` | M |
| WS egress, total | 425.6 GB (1.64 MB/s; 92% pulse msgpack) | bytes | W1 | `ws_egress_bytes_total` | M |
| WS frames dropped / Redis sub reconnects | 0 / 0 | count | W1 | `ws_frames_dropped_total` | M |
| st-api requests / p50 / p99 | 2.205 M (8.5/s) / 16.5 ms / 653 ms | req | W1 | `http_request_duration_seconds` | M |
| st-api 5xx | 1,933 (0.088%) | req | W1 | same | M |
| st-indexerd user HTTP | candles 731 k; snapshot 175 k; trades 171 k | req | W1 | `terminal_http_requests_total` | M |
| botd trades / facts received / published | 3,002 / 601,644 / 200,580 | count | W1 | `bot_trade_*` | M |
| botd CPU p50 / max; mem max | 2.92 / 5.27 cores; 3.93 GB | – | W1 | cAdvisor | M |
| Helius credits used / rate | 130.05 M; 8.82 M/day | credits | 10-15 to 10-29 | `helius_usage` | M |
| Helius RPC requests / credits | 47.59 M (37.3/s); 108.3 M | – | same | same | M |
| Azure MTD (through 10-28) / daily mean (7 d) | $5,308.82 / $147.2 | USD | 10-01 to 10-28 | `azure_cost` | M (cache) |
| Azure infra-only run-rate | $93.9/day (≈$2.8 k/mo) | USD | 10-01 to 10-28 | `azure_cost` excl. GitHub, Foundry | L |

## Findings table

| ID | Severity | Status | One line | Evidence |
|---|---|---|---|---|
| PA-05-01 | P3 | Open | Provider byte counter is overlap-counted (1.28× frames); no non-overlapping per-frame bytes | `metrics.rs:8092,8105`; sums 145.1 M vs 113.4 M |
| PA-05-02 | P1 | Open | 5,114 trade rows dropped (counted) in the 10-27 OOM flood; restart-gap loss not measured here | `ch_rows_total{dropped}`; W3a |
| PA-05-03 | P2 | Open | Indexer memory is the binding resource: single pod hit 20.39 GB of 21.47 GB; steady 14 to 16 GB; summed overlap max 25.2 GB | cAdvisor, W1/W3a |
| PA-05-04 | P2 | Open | Redis input +40% on 10-26 (1.7 to 2.1-2.5 TB/day) with falling frames; 64 KB/frame; no byte attribution below Redis | daily trend |
| PA-05-05 | P2 | Open | Redis memory 2.3 → 3.4 GB in 14 d (89% of live 3,800 mb); noeviction risk | exporter |
| PA-05-06 | P3 | Open | Decode-funnel stages not additive (writer_sent < stored; 21% registry drop unlabelled) | funnel |
| PA-05-07 | P3 | Open | `query_log.written_rows` per table is MV-inflated (25.6× for trades); do not use | query_log vs part_log |
| PA-05-08 | P2 | Open | `trades_marks` writes 15.3 rows per trade row and 56% of organic new-part bytes | part_log |
| PA-05-09 | P3 | Info | CH SELECT read bytes -59% vs 09-30 (24.8 TB/day vs 60.4); calls +38% | CH30 vs query_log |
| PA-05-10 | P2 | Open | CH volume +144.5 GB in 24 h; 490.6 GB free of 1,082; relayout temporary share unknown | kubelet |
| PA-05-11 | P3 | Info | `up` 0.944 on two flood-window pods | `avg_over_time(up)` |
| PA-05-12 | P3 | Info | Restarts via sum of raw counter at two instants = 0; `increase` per series = 8.1 (indexerd) | kube-state |
| PA-05-13 | P2 | Open | WS egress 425.6 GB for 21 to 35 connections (78 KB/s each); 92% uncompressed pulse msgpack; 35% frames "unsequenced" | `ws_egress_bytes_total` |
| PA-05-14 | P3 | Info | `bot_events_publish_total` is 2.02× `botd_events_published_total` | counters |
| PA-05-15 | P1 | Open | st-api latency/5xx started 17:10Z, before the stated 17:40Z; pool wait time not measurable | range query W3b |
| PA-05-16 | P3 | Open | Series cardinality driven by pod churn; largest families 1.2 k to 1.7 k series per indexerd metric | `count by (__name__)` |
| PA-05-17 | P3 | Open | Azure cost has no node-pool breakdown; run-rate ($4.4 k vs $3.8 k README) unreconciled; cache stale | `azure_cost` |
| PA-05-18 | P3 | Open | No CH PVC series at -30 d/-44 d; 30-day storage trend unavailable | prom_query offset |
| PA-05-19 | P2 | Open | Helius RPC is 83% of credits at 37 req/s (+49% vs 09-14); projected 264 M vs 200 M limit | `helius_usage` |
| PA-05-20 | P2 | Open | 17 indexerd pods in 72 h; each handover double-counts memory and loses restart-gap data | `kube_pod_created` |

## Unresolved questions

1. Why did Redis input rise ~40% on 10-26 (and what deployed that day; check `kube_pod_created` for api/botd/ws and the main commits since 10-25)? Pull per-job rt_events hop counts at daily steps for 10-24 to 10-28.
2. Why does `holder_state` differ 8.9% between the app counter and `part_log`?
3. What is the content of the 21% parsed → registry drop (unknown mint, untracked pool, filter)?
4. How much of the +144 GB in 24 h is temporary (`*_relayout_next`, prev tables)? Sum `system.parts` bytes for `*_relayout_next` and `*_prev*` tables.
5. Are the 87% of events ws-server receives but never forwards avoidable (per-room Redis channels vs one firehose)? (stream 08/06)
6. Who consumes the 3,275 HSET/s? Candidate `registry:snapshot`, `bots:events`; the exporter has no keyspace attribution.
7. What do the fractional restart counts for st-api (14) and st-wallet-tracker (12) hide? Both restarted more than the indexer.

## Reproducible commands/queries (read-only)

Window macro `W = [72h] @ 1793295000`; run through MCP `prom_query` (instant).

```
# total inbound frames, expected ~1.134e8
sum(increase(st_indexer_stream_tx_frames_total{namespace="trenchers"}[72h] @ 1793295000))
# rate quantiles, expected p50 ~423, max ~872 (use 0.5/0.95/0.99, max_over_time)
quantile_over_time(0.95,(sum(rate(st_indexer_stream_tx_frames_total{namespace="trenchers"}[5m])))[72h:5m] @ 1793295000)
# busiest hour (hourly points, take max): prom_query_range step 3600, sinceMinutes 4400
sum(increase(st_indexer_stream_tx_frames_total{namespace="trenchers"}[1h]))
# CPU seconds per frame ~5.75e-3
sum(increase(container_cpu_usage_seconds_total{namespace="trenchers",container="st-indexerd"}[72h] @ 1793295000)) / sum(increase(st_indexer_stream_tx_frames_total{namespace="trenchers"}[72h] @ 1793295000))
# funnel
sum by (stage)(increase(st_indexer_decode_funnel_total{namespace="trenchers"}[72h] @ 1793295000))
# redis
sum(increase(redis_net_input_bytes_total{namespace="trenchers"}[72h] @ 1793295000))
topk(12, sum by (cmd)(increase(redis_commands_total{namespace="trenchers"}[72h] @ 1793295000)))
# hops
sum by (job,hop)(increase(rt_events_total{namespace="trenchers"}[72h] @ 1793295000))
# pods in window
sort(last_over_time(kube_pod_created{namespace="trenchers",pod=~"st-indexerd-.*"}[72h] @ 1793295000))
# storage trend
kubelet_volume_stats_used_bytes{persistentvolumeclaim="clickhouse-data-clickhouse-0"} offset 1d
```

```sql
-- ch_query (readonly), expected 7 rows (users); trenchers ~6.0 M selects
SELECT user, count() n, sum(read_bytes) rb, quantile(0.5)(query_duration_ms) p50
FROM system.query_log
WHERE event_time >= '2026-10-26 17:30:00' AND event_time < '2026-10-29 17:30:00'
  AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind='Select'
GROUP BY user ORDER BY rb DESC LIMIT 15;
-- per-table new-part rows (not query_log written_rows)
SELECT table, count() parts, sum(rows) rows, sum(size_in_bytes) bytes
FROM system.part_log
WHERE database='pulse' AND event_type='NewPart'
  AND event_time >= '2026-10-26 17:30:00' AND event_time < '2026-10-29 17:30:00'
GROUP BY table ORDER BY rows DESC LIMIT 30;
```

Caveats on reproduction: `@` pinned queries are exact; `kubelet_volume_stats_used_bytes offset` and `up`/instant "now" values will move. `system.part_log` and `query_log` retention begins 2026-10-23 (`part_log` min event_time 2026-10-23 00:00:00), so these cannot reproduce W1 after about 2026-10-30 to 11-01 without a longer-retention source.

Two MCP flakes occurred and were retried singly: `ch_query` returned "endpoint not found" and then HTTP 503 on a batch of two (17:59Z); the single retry succeeded (17:59Z). No query was run concurrently beyond two.
