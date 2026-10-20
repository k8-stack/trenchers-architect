# L2: candle FRESHNESS budget and HISTORY API latency

Read-only. Read on 2026-10-20 ~07:50-08:30Z (T = 1792482824 for the 24 h and 7 d windows; every query and output is in `L2-fresh.txt`).
Prod st-indexerd image `ff3b8dc23` (pod started 2026-10-20 06:04:23Z). Code read at `97913ebbf` (candle code identical). FE read at `trenchers_fe eb0431013`.
Sources: Prometheus only (namespace="trenchers"). No ClickHouse, no Loki. Port-forward 19182 stopped and checked with pgrep.
Labels: MEASURED, CODE, INFERRED, ESTIMATE, UNKNOWN.
Paths: `ch.rs` = crates/st-indexer/src/persistence/clickhouse.rs, `ct` = terminal/complete_to.rs, `hs` = holder_stream.rs, `cg` = confirmed_gate.rs, `cdl` = terminal/candles.rs, `http` = http_server.rs, `rs` = terminal/room_seed.rs.

Histogram note: request and query histograms have buckets 25, 50, 100, 250, 500, 1000, 2500 ms. p99.9 values near 250 or 500 ms are interpolation inside a bucket, not exact.

## 0. Key measured facts

| Fact | Value | Label |
|---|---|---|
| Stream slot rate now (deriv of applied slot) | 4.57 slots/s (3.7 slots/s on 10-07/10-08) | MEASURED |
| `applied - committed` (C gap), 24 h | p10 163, p50 182, p90 195 slots = 36 / 40 / 43 s | MEASURED; seconds ESTIMATE |
| `complete_to` lag, 24 h | p10 25 s, p50 41, p90 44, p95 45, p99 395, p99.9 589 | MEASURED |
| `complete_to` lag, 7 d | p10 13 s, p50 40, p90 45, p95 47, p99 261, p99.9 636 | MEASURED |
| C gap before 10-08 10:30Z (3 h medians, 10-07 06Z to 10-08 09Z) | 4 to 16 slots (1 to 4 s) | MEASURED |
| C gap after (10-08 12Z, 15Z, 18Z) | 152, 171, 175 slots (= 41, 46, 47 s at 3.7 slots/s; matches the 45-48 s lag then) | MEASURED |
| Gate oldest held age, 24 h | p50 77 ms, p90 224, p99 1,651 ms | MEASURED |
| Gate awaiting-finality rows | 0 at every quantile over 7 d | MEASURED |

Plain words: the whole 40 s sits inside `committed_through` (C). `complete_to` = time(C) - 1 s, and C trails the stream by ~182 slots, which is ~40 s. The anchors, boot hold and loss hold add nothing in steady state. The gate adds well under 1 s.

## 1. Freshness budget per stage

| # | Stage | Timer / constant in code | p50 | p99 (or tail) | Required or avoidable | Label |
|---|---|---|---|---|---|---|
| 1 | block_time granularity | chain stamps whole seconds | ~0.5 s avg | 1 s | Required | INFERRED |
| 2 | Helius to BlockMeta (lane mark) | upstream | 0.91 s | 1.52 s | Required | MEASURED `blockmeta_delivery_lag_seconds` |
| 3 | Pipeline ingest lag | upstream + parse | 0.83 s | 2.45 s (bucket edge; 0.007 % > 2.5 s per E2) | Required | MEASURED `ingest_lag_ms` |
| 4 | Writer queue wait | mpsc 100 k (`ch.rs:15-24`) | 0.4 ms | 39 ms | Required | MEASURED `ingest_queue_wait_ms` |
| 5 | Slot confirmed verdict | slot-status feed | 301 ms | 456 ms | Required by the confirmation rule | MEASURED `slot_status_verdict_seconds{confirmed}` |
| 6 | Gate hold | sweep 150 ms `cg:191`; max hold 30 s `cg:194`; stall 10 s | held age 77 ms | 1.65 s | Required (small) | MEASURED `confirmed_gate_held_age_ms` (gauge) |
| 7 | Gate flush grace | `FLUSH_GRACE` 1,000 ms `confirmed_gate_grace.rs:52` | 96 ms | 678 ms | Partly avoidable | MEASURED `confirmed_gate_flush_grace_ms` |
| 8 | Awaiting finality | early set 60 s cap `confirmed_gate_early.rs:77-78` | 0 rows | 0 rows (7 d) | Not active now | MEASURED |
| 9 | Trade batch | prod `CH_WRITER_MAX_BATCH_AGE_MS=5000` (code default 1,000, `ch.rs:885`); 5,000 rows `ch.rs:868` | U(0, 5 s), mean 2.5 s | 5 s | Avoidable (tunable) | CODE; MEASURED 13 trade inserts/min = age-driven |
| 10 | INSERT + MV fold (sync inside INSERT) | `ct` header: views fold before ack | 528 ms | 900 ms, max 6.5 s | Required | MEASURED by E1 (query_log); no Prometheus insert-duration histogram |
| 11 | Fold proof probe per flush | `fold_proof.rs` PRE_PROBE_MAX_AGE 10 s, probe timeout 5 s | 8.4 ms | 47 ms | Required by design | MEASURED `ch_query_duration{shape=fold_proof_probe}` |
| 9-11 | block_time to trades commit, live | `ch_ingest_freshness_seconds{producer=live}` | 3.98 s | 9.8 s (bucket edge; 0.02 % > 10 s per E2) | | MEASURED |
| 12 | C promotion | `promote_committed` `ch.rs:5756-5767` at each trade flush or empty batch; read clamp `ch.rs:5777-5793` | | | | CODE |
| 13 | UnflushedFloors clamp | every non-trade buffer, released only when the 5 s small-table window flushes (`ch.rs:21384-21420`, reconcile `ch.rs:22986-23001`; `CH_SMALL_TABLE_MAX_BATCH_AGE_MS=5000`) | C gap ~40 s | | Avoidable for candles (F1) | CODE; MEASURED C gap |
| 14 | holder_state durable flush | `HOLDER_DURABLE_FLUSH_SECS` default 30 s `hs:2946`, not set in prod | rows up to ~30 s old at write | | Avoidable for candles | CODE; prod env MEASURED |
| 15 | holder bootstrap rows | stamped at FETCH START (`hs` ~4944-4987, `holder_book.rs:412`) | walk time + RPC lag | | Avoidable for candles | CODE; size UNKNOWN |
| 16 | complete_to compute | skew 1 s `ct:99`; recompute 100 ms `ct:116`; monotone `fetch_max` | 1 s | 1 s | Skew required by its proof; recompute negligible | CODE |
| 17 | Boot hold | `BOOT_HOLD_MAX_SECS=600` `ct:106`, `BOOT_PENDING_MAX_SECS=300` `ct:109` | 0 | 395-636 s (p99 / p99.9) | Tail; fixed constant | CODE; MEASURED 7 d outcomes: expired 9, healed 1, zero_width 4 |
| 18 | Stream loss hold | `LOSS_HOLD_MAX_SECS=600` `ct:236`, released by time only (`loss_cap` `ct:244-250`); called on every live-edge resubscribe (`st-indexerd.rs:29507`) | 0 | 10 min freeze per event | Fixed constant; avoidable | CODE; MEASURED 16 live-edge resubscribes in 7 d, all `outcome=disabled` |
| | **Result: complete_to lag** | | **41 s** | **395 s (24 h)** | | MEASURED |

Not on the complete_to path: `st_indexer_watermark_age_secs` (durable watermark row) p50 9 s, p90 20 s, p99 40 s (24 h). MEASURED.

## 2. Which floor dominates (holder_state, strongly supported, not proven)

Evidence:
1. The lag equals the C gap. 182 slots at 4.57 slots/s is 39.8 s, plus 1 s skew = 41 s. On 10-08 after the change: 175 slots at 3.7 slots/s = 47 s, the lag then was 45-48 s. Two dates, two slot rates, same match. MEASURED.
2. Not the gate: held age p50 77 ms, p99 1.65 s; awaiting-finality rows 0 for 7 d. MEASURED.
3. Not trades: live block_time-to-commit p99 under 10 s. MEASURED.
4. The jump is UnflushedFloors: C gap 4-16 slots before 10-08 10:30Z, 152-175 after. MEASURED. `aa8b3df36` added the floor (F-followup). CODE.
5. Only holder_state carries old slots among the clamping tables. Lane A measured holder_state part slot distances of 148-190 slots behind the newest trade (it converted at 0.4 s/slot to 59-76 s; at the measured 4.57 slots/s that is 32-42 s). This matches C gap p10-p90 163-195 slots. Transfers sit ~20 slots behind; fee_claims 5-10 s. MEASURED (lane A) + ESTIMATE (rate conversion).
6. Mechanism, CODE: holder durable pending keeps the NEWEST slot per (mint, owner) and flushes every 30 s (`hs:2975`, `hs:3862-3920`), so an owner touched early in the window is written ~30 s old. Bootstrap walks (83 a minute, MEASURED) write rows stamped at fetch start. holder_state inserts run 12 a minute, every 5 s small-table window (MEASURED), so an old holder slot is in almost every window and C can only advance to just below it.
7. The 10-17 22:00-23:20Z dip (lag 13-24 s for ~80 min) did NOT line up with holder row volume or bootstrap rate at 5-min resolution. UNKNOWN cause. It is the one observation that does not fit cleanly.

Settle it with: a per-table floor gauge (`unflushed_floor{table}` age), or an ft-1 run with `HOLDER_DURABLE_WRITE=0` / `HOLDER_DURABLE_FLUSH_SECS=5`.

### Side finding: the 10-19 11:07-11:19Z freeze is a stream-loss hold, not a floor
* During the freeze C kept moving: C gap 166-208 slots every minute. MEASURED.
* complete_to climbed 60 s a minute from 11:07 to 11:19 and released at 11:20. MEASURED.
* 2 stream resubscribes at 11:09-11:10, both `resume outcome=disabled` = `ResumePlan::LiveEdge`, which calls `note_stream_loss()`. MEASURED + CODE.
* The loss hold lasts exactly `LOSS_HOLD_MAX_SECS = 600` and is released only by time, never by a heal. CODE.
* So every live-edge resubscribe freezes candle finality for 10 min. INFERRED, strongly supported. 16 such resubscribes in 7 d (most at boot, where it is a no-op; 13 on 10-18 17:12Z, 2 on 10-19 11:10Z).
* The holder bootstrap burst at 11:07-11:15 (bootstraps 24 to 412 a minute) followed the resubscribe; it is not the cause. INFERRED.

## 3. Minimal achievable complete_to lag

With a candle frontier of trades only (plus the gate for trades), keeping today's rules:

| Part | Value | Source |
|---|---|---|
| Skew | 1 s | CODE `ct:99` |
| block_time whole-second truncation | ~0.5 s avg | INFERRED |
| Lane mark arrives with BlockMeta | 0.9 s p50, 1.5 s p99 | MEASURED |
| Gate and grace | ~0.1-0.3 s p50 | MEASURED |
| INSERT + fold + proof probe | ~0.54 s p50, ~0.95 s p99 | MEASURED (E1 + probe) |
| Floor right after a flush | **~3 s** | ESTIMATE |
| Plus trade batch sawtooth | U(0, batch age) | CODE |
| Time-averaged p50 at 5 s batch age | **~5.5 s** (range ~3 to 8 s) | ESTIMATE |
| Time-averaged p50 at 1 s batch age (code default) | **~3.5 s** | ESTIMATE |

Check: before 10-08 the hourly p50 was 2-6 s on the same 5 s batch (F-followup) and the C gap 4-16 slots. MEASURED. The `ct` header estimated 6-7 s. So ~5 s p50 / ~8 s p99 is the realistic target; ~3 s is the floor without changing the skew, the confirmation rule or batching.

## 4. How freshness reaches users: derived vs fixed timers

| Timer | Where | Derived from complete_to? | Still adds delay after F1? |
|---|---|---|---|
| HTTP `provisional` flag, tail merge after complete_to | `http` finish_served_candles | Yes | Shrinks with the lag |
| Room bar FINAL / `finals` | rb finalize_lane | Yes | Shrinks |
| Room heartbeat 1 s | rb:1731-1735, needs complete_to known | Gate only | 1 s cadence fixed |
| Seed: stop when `complete_to >= hi` | `rs:104-146` | Stop rule yes | Re-reads fall from ~40 to ~5 per plan (INFERRED) |
| Seed: `fold_from = created + 5 s` rounded up to min(res, 60) | rb:731-740 | No | Yes, 5-60 s |
| Seed poll 1 s until hi + 120 s, then 10 s | `rs:137-146` | No | Yes (cadence) |
| Ring settle `max(90, now - complete_to)` | ring:636, `ct:515` | Only above 90 s | Yes: fixed 90 s floor, today and after |
| Edge cache shares only settled windows | `http:1569-1574` | Same rule | Yes, 90 s |
| FE cache finality `CANDLE_SETTLE_SEC = 90` | cwh:48 | No | Yes |
| FE settle reads every 20 s until bar is 90 + 5 s old | slb:276, painted-bar-repair.ts:117, df:8114 | No | Yes, ~5 reads per bar |
| FE `rateRedrawIsCurrent` | slb:85-95 | Yes | Shrinks |
| FE waits: 700 ms `/open` seed, 1.5 s USD, 1.5 s resolveSymbol, 500 ms rate | lane C | No | Yes |
| Boot hold 600 s, pending 300 s | `ct:106-109` | It IS complete_to | Yes, every deploy |
| Loss hold 600 s per live-edge resubscribe | `ct:236` | It IS complete_to | Yes, every resubscribe |
| Raw arm permit wait 2.5 s, CH 5 s deadline | cdl:1909, cdl:1940 | No | Only on raw arm |
| WS resync lane timeout 3 s | rsy:82 | No | Only on resync |

## 5. History API latency

What the timer covers (CODE, `http:9233-9246`, `http:1304`): handler plus eager JSON serialization. It excludes gzip (level 4, bodies > 1 KiB, `http:9547-9569`; code comment measures 5.1 ms for the largest 401 KB body), queueing before axum, and the network. Path: Cloudflare to Azure LoadBalancer 4.182.101.29 to the pod, no ingress controller (MEASURED: `svc/st-indexerd` type LoadBalancer, no Ingress objects). Read runtime: `(cpus/4).clamp(1, 2)` threads; CPU limit 7 gives 1 read thread (CODE runtime.rs:180; INFERRED value).

### By source (ms)
| Source | 24 h n | p50 | p90 | p95 | p99 | p99.9 | mean | 7 d p50 / p99 / p99.9 |
|---|---|---|---|---|---|---|---|---|
| usd | 79,683 | 27 | 73 | 92 | 206 | 395 | 33 | 35 / 199 / 362 |
| mv | 18,382 | 35 | 143 | 213 | 427 | 901 | 56 | 36 / 484 / 1,368 |
| mixed (ring partial) | 12,031 | 39 | 92 | 116 | 226 | 285 | 45 | 49 / 196 / 248 |
| page | 486 | 88 | 221 | 241 | 420 | 757 | 96 | 76 / 398 / 959 |
| raw | 448 | 83 | 212 | 245 | 752 | 2,164 | 108 | 85 / 1,347 / 2,485 |
| ring (full hit) | 4 | 0.2 | 0.5 | 0.5 | 0.5 | 0.5 | 0.02 | 115 in 7 d |
| error | 0 | | | | | | | 536 in 7 d, p50 67 ms, p99 48 s; 10-16 OOM day mostly |
| **all** | 111,035 | 30 | 86 | 105 | 236 | 499 | | 38 / 231 / 626 |

### By resolution, 24 h (ms)
| Res | n | p50 | p90 | p99 |
|---|---|---|---|---|
| 1S | 89,620 | 26 | 72 | 191 |
| 5S | 6,500 | 35 | 95 | 232 |
| 60 | 6,470 | 66 | 201 | 490 |
| 1 | 3,501 | 38 | 120 | 321 |
| 15S | 2,102 | 40 | 148 | 250 |
| 5 | 1,174 | 76 | 240 | 811 |
| 30 | 469 | 119 | 362 | 787 |
| 3 | 470 | 22 | 97 | 234 |
| 720 | 114 | 212 | 455 | 858 |
| 1D (7 d) | 624 | 80 | 723 | 2,216 |

### ClickHouse round trips (interactive lane, ok), ms
| Shape | 24 h n | p50 | p90 | p99 | p99.9 | mean |
|---|---|---|---|---|---|---|
| chart_1s (HTTP + seeds + USD) | 212,621 | 22.5 | 65 | 184 | 248 | 29 |
| chart_1m | 20,595 | 47 | 177 | 468 | 948 | 68 |
| chart_trades_exist (MV-empty probe) | 14,494 | 11 | 47 | 214 | 479 | 21 |
| chart_from_trades (raw) | 1,968 | 41 | 88 | 245 | 516 | 48 |

`candle_read_seconds` by path (24 h): mv_1s p50 19 / p99 191; mv_1m 48 / 441; ring_partial 40 / 226; trades 39 / 245; ring_full 2.5 / 5 ms. 7 d adds `mv-degraded` n=246 p50 184 ms, p99 12.8 s. MEASURED.

### Breakdown of one request
| Step | Cost | Label |
|---|---|---|
| interest mark, complete_to sample (atomic, 100 ms cache), window parse | < 0.1 ms | CODE; bounded by ring-hit request mean 0.02 ms |
| `open_viewed_room` (lock, LRU evict up to 8 tries) | unmeasured | UNKNOWN |
| Ring lookup + finish/bridge + JSON for a full hit | 0.02 ms mean, 0.5 ms p99 | MEASURED (source=ring) |
| USD coverage lookup | 60 s cache; miss = one CH query | CODE |
| ClickHouse round trip | ~all of the rest: 1 read (usd, mixed), 1-2 (mv + empty probe), 3 (mv empty + probe + raw) | INFERRED from means: usd 33 vs chart_1s 29; mixed 45 vs ring_partial 45 |
| Raw arm permit | 2 permits, 2.5 s wait then shed to empty 200 | CODE cdl:1898-1910; no wait metric; source `none` 9 in 7 d |
| Mini endpoint permit | mean wait 0.001 ms, 0 shed; mean read 31 ms (24 h, 714 reads) | MEASURED |
| gzip | ~1.7-5 ms CPU on the largest body, outside the metric | CODE comment |
| Cloudflare + LB + browser | not measured | UNKNOWN (Server-Timing header exists; no FE beacon) |

### Cold and miss penalties (24 h p50 / p99)
* Ring full hit 0.2 / 0.5 ms vs any ClickHouse answer 27-88 / 191-752 ms: the miss costs ~30 ms at p50, ~200 ms at p99.
* mv to raw: +50 ms p50, +325 ms p99 (raw = MV empty, probe, raw scan).
* Coarse resolutions (1m rung over long spans): 30m p50 119 ms, 720 p50 212 ms, 1D p99 2.2 s (7 d).
* `/open` (no ring): 24 h n=85, p50 42 ms, p90 138, p95 244, p99 2,076 ms; 7 d n=405, p99 2,043, p99.9 3,988 ms. MEASURED (`terminal_http_seconds{route=open}`).

### Deploys (MEASURED, 10-18 13:00Z, 10-19 10:16Z, 10-20 06:04Z)
* complete_to goes unproven (-1) for ~1-2 min, then is held and climbs 60 s a minute to 545-618 s, releasing ~10 min after start (boot hold). 7 d boot outcomes: expired 9, healed 1, zero_width 4.
* Ring hydrate on 10-20: 85.8 s elapsed, 1,154 planned, 753 filled, 401 declined.
* Ring hit rate after 10-19 10:16Z: 0.10 at 10:34, 0.41 at 10:42 (pre-deploy normal ~0.2-0.35).
* Room seed burst: 2,115 a minute at 06:10Z on 10-20; 995 a minute at 10:28Z on 10-19 (every room re-seeds and polls through the hold).
* chart_1s p99 rose to ~370-500 ms for ~10 min after 10-19 10:16Z (normal ~25-200 ms). Request p99 412-495 ms in the same window. Traffic was very low, so these are few samples.
* After 10-18 13:14Z and 10-20 06:18Z release, lag ran 3-28 s for 5-15 min, then returned to 37-46 s (INFERRED: holder writes ramp back after boot).

## 6. Seed timing and first bar

| Measure | p50 | p90 | p95 | p99 | Label |
|---|---|---|---|---|---|
| Room spawn to first publish, `interest` (24 h, n=330) | 27 ms | 49 ms | 352 ms | 7.1 s | MEASURED |
| same, `route_activate` (n=64) | 25 ms | 46 ms | 48 ms | 340 ms | MEASURED |
| same, `prewarm` (n=74,692) | 470 ms | 3.7 s | 4.8 s | 41 s | MEASURED |
| Server subscribe to first frame, room_bar producing (24 h n=868) | 266 ms | 899 ms | 1.1 s | 69.5 s (7 d: 2.0 s) | MEASURED |
| same, room_trades producing (n=755) | 334 ms | 3.3 s | 5.5 s | 18.1 s | MEASURED |
| Client first bar (n=473) | 248 ms | 851 ms | 964 ms | 1.87 s | MEASURED |
| Seed read latency | ~chart_1s: 22.5 ms p50 | | | 184 ms | INFERRED (no seed histogram) |
| Seed becomes exact | `fold_from` (+5 s) + complete_to lag (41 s) = ~46 s after spawn | | | | CODE + MEASURED lag |
| Seed re-reads per window | median 26, p90 51, max 232 | | | | MEASURED by E1 |

## 7. Measurement gaps
1. No per-table unflushed-floor gauge; holder_state as the floor is inferred.
2. No Prometheus histogram for trades INSERT duration or for the fold proof's total time per flush.
3. No seed latency histogram (spawn to first seed landed, spawn to exact).
4. No raw-arm permit wait metric.
5. No timing for `open_viewed_room` or the USD coverage lookup.
6. No per-mint freshness (last bar vs last trade).
7. No browser-side request time; Server-Timing is stamped but nothing reports it. Cloudflare edge hit rate for settled candle windows UNKNOWN.
8. Bucket edges (25/50/100/250/500 ms; 10 s freshness; 2.5 s ingest) make p99/p99.9 approximate.
9. Cause of the 10-17 22:00-23:20Z low-lag period UNKNOWN.
10. Holder bootstrap snapshot-slot age not measured (would confirm the bootstrap share of the floor).
