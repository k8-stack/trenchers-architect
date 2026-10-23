# A6 report — P1b-1: server side of M13 (`room_lifecycle` in `POST /telemetry/realtime`)

Branch `obs/ws-p1b-client-server` (solana-terminal, off `origin/dev` at `adcf12a37` = st#3020 merge).
Pairs with the client PR https://github.com/TrenchersAI/trenchers_fe/pull/7310 (no FE change needed:
the client already sends exactly these keys).

- PR: https://github.com/TrenchersAI/solana-terminal/pull/3028
- Task-CI run: https://github.com/TrenchersAI/solana-terminal/actions/runs/37043556786 (green; first run https://github.com/TrenchersAI/solana-terminal/actions/runs/37042687050 failed one test, see §4 note) (fmt + clippy + tests for `st-common st-api`)
- Labels on open: `[]` (no `autopilot-working` at open; checked right after `gh pr create`). Per the brief I stop here: no further pushes, no thread resolution, no merge.

## 1. What changed (all measurement-only; no sink behaviour changes)

| File | Change |
|---|---|
| `crates/st-common/src/metrics_realtime.rs:272-302` | four closed label sets (`pub const`) mirrored from the client |
| `crates/st-common/src/metrics_realtime.rs:393-404` | `RT_FIRST_FRAME_BUCKETS` (12) + 13-rung `RT_CLIENT_FIRST_FRAME_LE_LABELS` |
| `crates/st-common/src/metrics_realtime.rs:1083-1120` | `RealtimeClientReport.room_lifecycle: Option<RtClientRoomLifecycle>` (`#[serde(default)]`, absent = older client) + the struct |
| `crates/st-common/src/metrics_realtime.rs:1296-1402` | five families (statics) |
| `crates/st-common/src/metrics_realtime.rs:1408-1451` | `materialize_realtime_client_room_lifecycle()` — 420 series at zero (3 env x 2 surface) |
| `crates/st-common/src/metrics_realtime.rs:1504-1517` | `check_flat_counts` (one-level `check_counts`) |
| `crates/st-common/src/metrics_realtime.rs:1623-1651` | validation of every closed set inside `validate_realtime_client_report` |
| `crates/st-common/src/metrics_realtime.rs:1768-1814` | fold inside `record_realtime_client_report` |
| `crates/st-api/src/main.rs:2458` | boot call of the materializer (unconditional, next to the CH scoreboard one) |
| `crates/st-api/src/routes/telemetry.rs:36-39` | module doc; test fixture gets `room_lifecycle: None` |
| `docs/architecture/st-common.md:7063-7108` | block at the END of the `## metrics_realtime.rs` section (before `## Quote-price lane telemetry`) |
| `docs/architecture/st-api.md:16548-16586` | appended section (file existed) |

## 2. Metric table

All five carry `{env,surface}` like every `rt_client_*` family (`env` in `staging|production|dev`,
`surface` in `terminal|other`). No mint / session / wallet label anywhere. Recording site = the
fold in `record_realtime_client_report`; the "source" is the browser (fe#7310
`src/lib/realtime-telemetry.ts` `report()` ~:1239-1260).

| # | Family | Type | Labels (closed set) | Recording site | Materialized at | Why |
|---|---|---|---|---|---|---|
| 1 | `rt_client_room_subscribe_total` | IntCounterVec | `outcome` = `RT_CLIENT_ROOM_SUBSCRIBE_LABELS` `[acked, rejected, lost]` (:285) | `metrics_realtime.rs:1769-1773` | `:1411-1415` | are subscribes rejected (session room cap) or lost (no ack), and how often |
| 2 | `rt_client_room_ack_latency_seconds_{bucket,count,sum}` | hand-rendered cumulative histogram (IntCounterVec x2 + CounterVec) | `le` = `RT_LATENCY_LE_LABELS` (13; the client's `RT_LATENCY_BOUNDS`) | `:1774-1788` | `:1416-1426` | subscribe written -> `subscribed` received, as the user waited |
| 3 | `rt_client_room_first_frame_seconds_{bucket,count,sum}` | same | `kind` = `RT_CLIENT_ROOM_FIRST_FRAME_KIND_LABELS` `[trades, bar, stats]` (:290); `le` = `RT_CLIENT_FIRST_FRAME_LE_LABELS` `[0.1 0.25 0.5 1 2 5 10 15 30 45 60 120 +Inf]` (:401) | `:1789-1802` | `:1427-1438` | ack -> first frame of each kind per room, once per kind: the client's view of G1, on T48's ladder minus the 0.05 s rung |
| 4 | `rt_client_room_state_seconds_total` | CounterVec (f64) | `state` = `RT_CLIENT_ROOM_STATE_LABELS` `[dead, idle, live]` (:295) | `:1803-1807` | `:1439-1444` | of the time users sat on a subscribed room, how much showed nothing (`dead`) vs a quiet token (`idle`) |
| 5 | `rt_client_terminal_open_total` | IntCounterVec | `result` = `RT_CLIENT_TERMINAL_OPEN_LABELS` `[ok, failed, skipped, none]` (:302) | `:1808-1812` | `:1445-1449` | rooms that mounted WITHOUT a `/terminal/{mint}/open` result — the population `rt_viewer_open_total` cannot see |

Validation (`:1623-1651`): keys outside a set -> 400 `label`; more keys than the set -> `size`;
count > `RT_CLIENT_MAX_COUNT` -> `count`; ladder length != 13 -> `buckets`; bad histogram sum ->
`sum`; a `state_seconds` value that is not finite in `0..=1e8` -> new reason word `seconds`.
Any failure rejects the WHOLE report, exactly like the existing sets.

## 3. PromQL per family

```promql
# 1 rejection + loss share of subscribes (production, 1h)
sum(rate(rt_client_room_subscribe_total{env="production",outcome!="acked"}[1h]))
  / sum(rate(rt_client_room_subscribe_total{env="production"}[1h]))

# 2 p50 / p95 ack latency as the browser saw it
histogram_quantile(0.5, sum by (le) (rate(rt_client_room_ack_latency_seconds_bucket{env="production"}[1h])))
histogram_quantile(0.95, sum by (le) (rate(rt_client_room_ack_latency_seconds_bucket{env="production"}[1h])))

# 3 p50 cold open per kind (chart = bar, tape = trades, header = stats)
histogram_quantile(0.5, sum by (kind, le) (rate(rt_client_room_first_frame_seconds_bucket{env="production"}[1h])))
# rooms whose tape never arrived within 120 s (the +Inf rung minus the 120 rung)
sum(rate(rt_client_room_first_frame_seconds_bucket{env="production",kind="trades",le="+Inf"}[1h]))
  - sum(rate(rt_client_room_first_frame_seconds_bucket{env="production",kind="trades",le="120"}[1h]))
# side by side with the server's T48 view on the same ladder
histogram_quantile(0.5, sum by (le) (rate(ws_subscribe_to_first_frame_seconds_bucket{event_type="room_bar"}[1h])))

# 4 dead share of user time on subscribed rooms
sum(rate(rt_client_room_state_seconds_total{env="production",state="dead"}[1h]))
  / sum(rate(rt_client_room_state_seconds_total{env="production"}[1h]))

# 5 opens without /open
sum(rate(rt_client_terminal_open_total{env="production",result=~"none|skipped"}[1h]))
  / sum(rate(rt_client_terminal_open_total{env="production"}[1h]))
```

Note: the series only move once `ST_CLIENT_TELEMETRY` is on for st-api AND the FE build with
fe#7310 (and `VITE_RT_TELEMETRY`) is deployed. They exist at 0 from boot regardless.

## 4. Tests (all in the task-CI run; names as they print)

st-common `metrics_realtime::tests`:
- `should_fold_room_subscribe_outcomes_from_a_client_report` (family 1)
- `should_render_room_ack_latency_as_a_cumulative_histogram_on_the_client_ladder` (family 2 + wrong ladder length -> `buckets`)
- `should_render_room_first_frame_per_kind_on_the_13_rung_cold_open_ladder` (family 3 + pins the 13 `le` strings + `cohorts` kind -> `label`)
- `should_sum_room_state_seconds_into_a_float_counter_per_state` (family 4 + NaN/Inf/negative/1e9 -> `seconds`)
- `should_count_terminal_open_results_including_rooms_opened_without_open` (family 5 + over-cap -> `count`)
- `should_accept_a_report_without_room_lifecycle` (older client; also `"room_lifecycle": {}`)
- `should_reject_an_unknown_room_lifecycle_label_value` (one unknown value per set + pins the exact client spellings of all four arrays)
  (first CI run failed here: the fixture fills every key of a set, so a 4th key hit `size` before `label`, the same precedence `check_counts` has; the test now sends the unknown key alone — commit amended, second run green)
- `should_materialize_every_room_lifecycle_series_at_zero` (every label value of every set x every env/surface, full `le` ladders, and no series outside the sets)

st-api `routes::telemetry::tests`:
- `should_fold_room_lifecycle_through_the_realtime_sink_and_reject_an_unknown_result` — posts a LITERAL JSON body spelled as the client emits it (not the Rust type), asserts the fold, a 400 `label` on `terminal_open.pending`, and a 204 for a body without the field.

## 5. Client/server mismatches found

- **None in the wire contract.** Every key name (`subscribe`, `ack_latency`, `first_frame`, `state_seconds`,
  `terminal_open`), every label value, the histogram shape (`{counts: number[13], sum_seconds}` =
  `RtClientBuckets`), the ack ladder (`RT_LATENCY_BOUNDS` = `RT_LATENCY_LE_LABELS`) and the first-frame
  ladder (`RT_FIRST_FRAME_BOUNDS` = `RT_CLIENT_FIRST_FRAME_LE_LABELS`) match A4 §4 and the client byte for byte.
- **Brief vs code:** the brief said "zero-filled from boot in the existing client-report materializer".
  There is NO such materializer: every existing `rt_client_*` family registers lazily on the first
  accepted report (`metrics_realtime.rs` has only `materialize_hop`, `materialize_drops`,
  `materialize_room_lifecycle` — the last is A1's indexer-side one, same name family, different
  families). I added `materialize_realtime_client_room_lifecycle()` for the five NEW families and
  wired it into st-api `main.rs` boot. I did not materialize the older `rt_client_*` families (the
  latency one alone would be 13 x 32 x 3 x 2 x 3 = 7 488 series) — out of scope, noted below.
- `state_seconds` values: the client rounds to 3 decimals and caps at `RT_MAX_COUNT` (100 000);
  the server accepts any finite `0..=1e8` (A4 §4 wording), so a future client cap change cannot
  reject reports.

## 6. Open questions

1. Should the pre-existing `rt_client_*` families also be materialized at boot (at least the small
   ones: `rt_client_connection_total`, `rt_client_stalls_total`, `rt_client_rehydrate_total`,
   `rt_client_delivery_class_total`)? Today a fresh st-api pod has none of them until a report
   lands, which is the absent-series trap for any alert on them.
2. `ST_CLIENT_TELEMETRY` is default OFF and production sits on the gate; the five families stay at
   0 in prod until it is enabled for st-api — the lead should confirm which env flips first.
3. The `seconds` reason word is new in the 400 vocabulary (`st-api.md` lists it); the FE's
   `realtime-telemetry.ts` never inspects the reason, so no client change.
