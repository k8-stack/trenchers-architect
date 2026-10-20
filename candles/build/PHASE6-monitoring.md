# Phase 6: monitoring and correctness verification (backend)

**2026-10-20 update:** rebased on current dev and opened as PR st#3706 (TRE-7445). Not merged or deployed.

Status 2026-10-20:

- **Code:** committed on a local branch; not pushed, no PR. Task CI results are in the final report.
- **Alert tests:** promtool, run locally, pass.
- **Production:** nothing deployed or changed.

Location:

- Branch `obs/candle-latency-correctness` in `/home/anand/TrenchersAI/st-wt-candle-obs` (own clone), from dev `037514c00`.
- Commit `dbed8acc7`. CI ran on throwaway branch `ci/candle-obs`.

## What each item now has

| # | Ask (O-item) | Built | Label |
|---|---|---|---|
| 1 | Chain-to-screen latency (O1) | Two histograms at the room bridge, per live tape row: `rt_tape_ingest_to_publish_seconds` (provider receipt to publish, one pod clock, no skew) and `rt_tape_chain_to_publish_seconds` (block time, 1 s resolution, to publish). Both have buckets from 0.5 ms. Chain to screen = chain_to_publish + `rt_hop_latency_seconds{hop=ws_sent}` + browser `client_received`. | CODE. No FE beacon added; the existing `client_received` / `ingest_to_applied` stay the browser leg |
| 2 | Browser clock-offset accuracy (O2) | Additive report field `clock_uncertainty` and `rt_client_clock_uncertainty_seconds_bucket`. FE estimator fix written up in `realtime-observability.md` (see below). | CODE; FE fix NOT implemented |
| 3 | Watermark lag and freezes (O3) | Alerts `StIndexerdCandleCompleteToStuck`, `...LagRegressed`, `...Unproven` on the existing `st_indexer_candle_complete_to_lag_seconds`. Promtool tests. | Thresholds MEASURED on prod (see below) |
| 4 | Daily stored-vs-raw reconciliation, missing USD rates, missing derived candles (O6) | New lane `candle_parity.rs`. Gauges `st_indexer_candle_parity{check}`, the judged day and its time, a failure counter. Alerts `StIndexerdCandleParityLoss`, `...UsdUnpriced`, `...Stale`. Optional enqueue to the repair (`CANDLE_PARITY_ENQUEUE=1`, default off until TRE-7406 ships). | CODE |
| 5 | Request counts by caller | `st_indexer_candle_requests_total{caller,unit}`. `caller` comes from the request shape (`open`, `catch_up`, `scroll_back`, `prefetch`), because an FE query parameter would split the edge-cache key. | CODE |

Not done in this lane:

- **Live-versus-stored discrepancy sampler (O7).** The room's `finals` reload path already corrects in place. No sampler metric was added.
- **Warm and cold chart-open latency (O5).** This is FE timing; the report struct already has `first_frame` / `terminal_open` maps. Not built.
- **ws-server runtime metrics (O9).** Not built.
- **Fixing the always-firing alerts (O10).** Not built.

Not duplicated: Phase 1's repair metrics and alerts (`publish_pending`, `failed_keys`, `stage_checks`, `CandleRepairPublishPending`, `CandleRepairKeysExhausted`).

## complete_to thresholds (MEASURED, prod Prometheus, 7 d to 2026-10-20)

| Measure | Value |
|---|---|
| Lag gauge median, 7 d | 40 s; hourly median at most 44 s |
| Share of minutes over 300 s / 600 s | 0.88 % / 0.17 % (the 10-minute holds) |
| Minutes with the 10-minute minimum over 900 s (Stuck rule) | 0 |
| 5-minute steps with the hourly median over 90 s (Regressed rule) | 0 |
| Minutes at -1 for a full 15 minutes (Unproven rule) | 0 |

The rules fire only past every designed hold (600 s) and above today's known 40 s floor. That avoids adding another always-firing alert. Tighten Regressed after the candle-scoped `complete_to` fix (R1) lands.

## Parity lane design (CODE)

**What it compares.** Per (mint, minute):

- the raw side uses the repair's deduplicated source and price gate (`dedup_source_sql_filtered`, `candle_price_sql`);
- the stored side is `sum(trades)` in `pulse.candles_1m`;
- both are split into 8 `cityHash64(mint)` shards, run one after another.

**Run size.** One run reads the day's `pulse.trades FINAL` fold columns 8 times. That is about 8 repair-batch-sized reads per day (ESTIMATE). Memory per shard is about 1/8 of a whole-day dedup.

**Baseline for `sol_usd = 0`:** 0 rows on 10-19 (MEASURED).

**Alerts and gauges:**

- Over-counts are gauges only. Phantoms and fork re-inclusions are a known class the repair queue already handles, so alerting on them would fire all the time.
- **UNKNOWN:** the prod baseline of `short_*` and `mints_without_candles` under this exact per-cell rule. L5 found 10-19 and 10-20 exact under the per-minute D-reg SQL, but the first prod run is the real baseline.

## Clock offset (CODE, trenchers_fe `eb0431013`, read-only)

**Today's estimator.** `noteClockSample` takes the minimum over 20 pings of `Date.now() - now_ms`:

- it is one-way;
- it runs on the wall clock;
- a clock step or suspend leaves stale samples in the window for minutes;
- it reports no error bound.

**Root cause of the 22 s p99:** INFERRED as this mechanism. It is not measured; it needs `clock_uncertainty` from clients.

**FE fix, written up but not implemented:**

1. Use monotonic receive times.
2. Reset the window on a wall-versus-monotonic jump over 1 s.
3. Use a request/response ping (offset = `now_ms - (t0 + t3) / 2`, error bound `(t3 - t0) / 2`) and keep the minimum-RTT sample.
4. Send the bound as `clock_uncertainty`, and leave `client_received` samples out while the bound exceeds 250 ms.

This needs a small server echo of the client stamp on `ping`, which is not built.

## Tests

| Test | Where | Result |
|---|---|---|
| `candle_complete_to_alerts_test.yaml`: a 600 s hold never fires; stuck, regressed and unproven do; a fresh pod never fires | promtool, local | SUCCESS |
| `candle_parity_alerts_test.yaml`: not judged (-1) and exact never fire; short, empty-mint and `sol_usd = 0` fire; four failures fire Stale | promtool, local | SUCCESS |
| Rust: shard SQL pin, shard fold, published checks are materialized, enqueue off by default, tape clocks, caller shapes, clock-uncertainty validate and render, metric materialization | task CI `ci/candle-obs` | see final report |

## Process notes

**Rule slip:** one baseline read (`sol_usd = 0` on 10-19) had an EXPLAIN ESTIMATE of 20.87 M rows, over the 20 M limit. It read four narrow columns with no FINAL and finished normally.

Prometheus port-forwards were stopped after each use.
