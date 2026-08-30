# Rev 5 realtime — the OBSERVABILITY pass (canonical reference)

**Date:** 2026-08-30 · **Status:** instrumentation in progress on four
working trees, none merged · **Parent design:**
[`realtime-ws-architecture.md`](realtime-ws-architecture.md) (rev 5.2; §21
"Observability", §19 "Scaling path", §20 "Memory") · **Review:**
[`realtime-ws-architecture-review.md`](realtime-ws-architecture-review.md)
§20 "Observability review".

This document is the single reference for *what the Rev 5 pipeline measures
about itself*, *how the numbers are produced*, and *what still has to happen*
before the measurements exist in production. Everything below was read from
the working trees as they are on disk today (uncommitted files included);
where a piece is not on disk it says so and names the branch it is pending
in. Nothing here is invented from the brief.

Working trees and branches (the state this doc describes):

| Tree | Branch | On disk | Committed / PR |
|---|---|---|---|
| `solana-terminal/` | `anand/rev5-obs-backend` | contract (`st-common/src/metrics_rev5.rs`, `board_contract.rs` classifier) **committed** `7bc2d0f3`; indexer instrumentation (`crates/st-indexer/src/board_obs.rs` new, `board_publisher.rs`, `registry/mod.rs`, `lib.rs`, `docs/architecture/st-indexerd.md`) **uncommitted** | contract pushed; no PR |
| `st-wt-ws/` | `anand/rev5-obs-backend-ws` | relay / st-ws-server / st-api / st-botd instrumentation + `routes/telemetry.rs` (new) + four architecture docs, **all uncommitted** | branch not pushed; no PR |
| `st-wt-bench/` | `anand/rev5-obs-bench` | `bench/` (new), `crates/st-bench/src/{main,clock,hist}.rs` + `pulse_load/` + `pulse_replay/` (new), `docs/architecture/st-bench.md` (new), `k8s/staging/bench/pulse-load-job.yaml` (new), **all uncommitted** | branch not pushed; no PR |
| `st-wt-monitoring/` | `anand/rev5-obs-monitoring` | dashboard + alert group + `ALERTS.md` §7 **committed** `3a532e7e` | **PR #1699 → dev (open)** |
| `trenchers_fe/` | `feat/rev5-pulse-diag` | `src/lib/pulse-diag.ts`, `pulse-diag-main.ts`, `pulse-client-diag.ts` (new) + worker/client/store/env/hook edits + `scripts/summarise-pulse-diag.mjs` (new) + `docs/trenches-feed.md`, **all uncommitted** | branch not pushed; no PR |

The P1 publisher work this pass stacks on (decision Q1) is
**PR #1698** `anand/rev5-p1-publisher-payload → dev` (open). The staging
baseline in §7 was captured against build `ec330bfa`, i.e. *before* P1.

---

## 1. Purpose, scope and the 24 decisions

**Purpose.** Prove (or disprove) the Rev 5 claims with numbers: that a
`board_tick` leaves the indexer within the 100 ms window, crosses Redis and
the relay in single-digit ms, reaches the browser worker and the main thread
without queueing, and that every `board_snapshot` equals the state a client
built from the ticks. Attribute "why late" to a hop, "why wrong" to a bounded
reason, and "why growing" to a retained part.

**Scope.** Instrumentation only. No delivery semantics, cadence, mailbox
size, ring policy, catch-up logic, frame bytes or money path changes. Every
board frame written to a session stays byte-identical to the publisher's
output. Phase 5 of the parent design (§24 rollout — edge relay, Session
socket cut-over) is **not started**; this pass sits between P1 (publisher
payload, PR #1698) and any further phase.

**The 24 decisions.**

| # | Decision | Where it shows up on disk |
|---|---|---|
| Q1 | Stack on P1 (`anand/rev5-p1-publisher-payload`, PR #1698) | every observability branch is based on the contract commit `7bc2d0f3` above `ce4be660` (P1) |
| Q2 | Four PRs: backend / monitoring / FE / bench | monitoring = PR #1699; the other three are still uncommitted trees. **Note:** the backend is currently split across two branches (`anand/rev5-obs-backend` = indexer, `anand/rev5-obs-backend-ws` = relay/api/botd); folding them into one PR is pending |
| Q3 | Correlation id = `(epoch, tick)` + publisher `ts_ms` already on every frame; per-hop stamps only for opt-in diag sessions | `metrics_rev5.rs` header; `DiagFrame`; `pulse_route.rs` `?diag=1` |
| Q4 | Browser clocks are skew-corrected (approximate); in-cluster clocks (NTP) are authoritative | `pulse-diag.ts` `SkewEstimator`; `pulse_relay.rs` `now_wall_ms()` |
| Q5 | Browser telemetry = in-page ring buffer + bucket-count `POST /telemetry/pulse`; staging ON / prod OFF; no identity read; rate-limited; bounded | `st-api/src/routes/telemetry.rs` (`ST_CLIENT_TELEMETRY` default OFF); `pulse-diag-main.ts` |
| Q6 | Real Prometheus histograms in the `st-common` default registry (not hand-rendered) — except the browser family, which is rendered by hand from bucket counts | `metrics_rev5.rs` `register_histogram*!`; `CLIENT_STAGE_BUCKET/COUNT/SUM` |
| Q7 | Snapshot-vs-tick classification at BOTH the relay and a publisher-side shadow; ≤ 3 mints in a rate-limited log line only, never in labels | `board_contract.rs` `MismatchReport::log_summary`; `board_obs::shadow_check`; `pulse_relay.rs` `warn_mismatch_rate_limited` |
| Q8 | Bench scrapes via `kubectl port-forward` + `kubectl top`; the staging observability policy stays untouched | `bench/scripts/scrape-staging.sh` |
| Q9 | Correctness evidence = natural 24 h classification; a `board:pulse` **replay** only with explicit approval (Q9-b) | `pulse_replay` gates `REPLAY_TARGET_ENV=staging` + `I_UNDERSTAND_THIS_TAKES_OVER_THE_BOARD=1` |
| Q10 | In-cluster load ladder 10 → 100 → 1000 → 2000 → 3000 clients, stop at the first tripped threshold, non-destructive | `run-scenario.sh` `F-multi-client-<N>`; `summarise.py --abort-check` |
| Q11 | One st-ws-server restart under load + one announced off-peak indexer restart | scenarios `G-ws-restart`, `H-indexer-restart` (operator-triggered, `--mark`) |
| Q12 | Browser measurement via Playwright + real Chrome | `scripts/debug-trenches.mjs --diag` — **see §9: it launches Playwright's bundled Chromium, not `channel: "chrome"`** |
| Q13 | Two jemalloc heap profiles (T, T+1h) + retained-bytes gauges | gauges on disk; heap profiles **pending** (build change, §6) |
| Q14 | Overhead budgets are measurement targets, not gates | §5 |
| Q15 | Prod alert rules now, inert while Rev 5 is off, `for:` ≥ 10 m | `monitoring-alerts.yaml` group `trenchers.realtime.rev5` (12 rules) |
| Q16 | Measure the 200 ms store flush separately from the 100 ms worker coalesce | stages `batch_delay` (worker) vs `store_flush_delay` / `store_flush` (main) |
| Q17 | FE switches: `VITE_PULSE_DIAG=1` (build) or `localStorage['pulse.diag']="1"` (runtime), read once at boot | `pulse-diag.ts` `isPulseDiagEnabled`; `src/lib/env.ts` |
| Q18 | Browser traces live in an in-page ring pulled by Playwright; no Tempo/OTel from the browser | `window.__pulseDiag` API; `debug-trenches.mjs` pull loop |
| Q19 | Extend `scripts/debug-trenches.mjs` rather than a new tool | `--diag`, `--pull-interval`, `pulse-diag.jsonl`, `pulse-summary.{json,md}` |
| Q20 | Worker counters reach the page via `__trench().pulseDiag` / `window.__pulseDiag` and the POST; **no PostHog events** | `trenches-store.ts` `pulseDiag:` field; `docs/trenches-feed.md` |
| Q21 | Results under `bench/results/<YYYY-MM-DD>-<scenario>/` (gitignored) | `run-scenario.sh`; `bench/README.md` |
| Q22 | Rust `pulse_load` suite inside the existing `st-bench` crate | `crates/st-bench/src/pulse_load/` |
| Q23 | Per-hop stamps travel as a **separate** `{"type":"diag"}` frame after each board frame (Q23-b); board frames untouched | `pulse_route.rs` `Writer::send_frame` |
| Q24 | Dedicated Grafana dashboard `Realtime — Rev 5 (Pulse)` (uid `realtime-rev5`) | `grafana-dashboard-realtime-rev5.yaml` |

---

## 2. End-to-end trace — what is propagated where

### 2.1 What every frame already carries (T0)

Every `board_tick` / `board_snapshot` carries `epoch`, `tick` and the
publisher's `ts_ms` (wall clock, `Utc::now().timestamp_millis()` taken in
`run_loop` just before `run_window`, `board_publisher.rs`). This is the
correlation id across every hop (Q3). Nothing was added to board frames.

### 2.2 The `diag` frame (T2/T3/T4)

`st_common::metrics_rev5::DiagFrame` — sent by `st-ws-server`
(`pulse_route.rs`, `Writer::send_frame`) **only** to sessions that connected
with `GET /pulse?diag=1` (or `diag=true`; guests allowed), **immediately after
every board frame that session is written** — live fan-out *and* catch-up
(snapshot + ring ticks). Its own WebSocket text frame; the board frame's
bytes are never modified; a non-diag session pays one `bool` check and
receives zero extra bytes.

```json
{"type":"diag","epoch":E,"tick":T,"pub_ms":T0,"relay_rx_ms":T2,"relay_applied_ms":T3,"ws_send_ms":T4,"bytes":N}
```

* all four stamps are wall-clock ms from the cluster (NTP), so the browser
  can compute T0→T4 directly and add its own T5–T9 after skew correction;
* `relay_rx_ms` / `relay_applied_ms` are stored on the relay's `RelayFrame`
  when the frame was **first** received/applied. For a ring or snapshot
  **replay** during catch-up they are the original times, not the replay
  time — a diag frame after a catch-up frame describes when the relay first
  saw that frame (documented in `st-ws.md`; consumers must not read it as
  delivery latency — the relay's own `delivery` histogram excludes replays
  for that reason);
* `ws_send_ms` is `now_wall_ms()` taken **after** the board frame's
  `sink.send(...)` completed (so it includes the WebSocket write);
* `bytes` = the board frame's wire length;
* byte cost: `diag_frame_wire_shape` test pins the encoded frame **< 160
  bytes**; against the 26 kB mean staging tick (§7) that is ≈ 0.6 % extra
  egress on a diag session only. `ws_pulse_diag_sessions` (gauge) counts
  opted-in sessions; `ws_pulse_bytes_total{direction="egress"}` includes diag
  bytes (every text frame written).

### 2.3 What the browser adds (T5–T9) and what is approximate

The FE (`trenchers_fe/src/lib/pulse-diag*.ts`, branch `feat/rev5-pulse-diag`)
keeps a bounded map (64 entries) of board frames the model **applied**, keyed
`epoch:tick`, with the local receive and applied stamps; the `diag` frame with
the same key completes the entry with T0..T4; the completed entries ride on
the next coalesced `board` post's `diag` side-car to the main thread, which
stamps main-receive, store-applied and next-rAF.

**Numbering note (an inconsistency on disk — see §9).** The backend contract
(`DiagFrame` doc comments) and the bench (`pulse_load` hops
`t0_t2 / t2_t3 / t3_t4 / t4_t5`) number the server stamps T0, T2, T3, T4
(T1 reserved for the un-stamped Redis broker) and the first browser stamp T5.
The FE (`pulse-diag.ts` `E2ESample` / `E2E_LABELS`,
`summarise-pulse-diag.mjs`) numbers them T0..T9 contiguously
(`pub, relay_rx, relay_applied, ws_send, worker_rx, worker_applied,
worker_post, main_rx, store_applied, next_raf`), i.e. its "T1" is the
contract's T2 and its "T4" is the contract's T5. The table below uses the
contract numbering and gives the FE array index alongside.

| Stamp | Owner | Clock | Definition | FE `t[]` idx | Exact? |
|---|---|---|---|---|---|
| **T0** `pub_ms` | indexer `run_loop` | wall (NTP) | `Utc::now().timestamp_millis()` passed into `run_window`; the frame's `ts_ms` | 0 | exact |
| T1 | Redis | — | **not stamped.** The broker hop is inside T0→T2 (`redis_hop`) | — | — |
| **T2** `relay_rx_ms` | relay `on_frame` | wall (+ monotonic twin `rx_at`) | `now_wall_ms()` when the bridge hands the bytes to the relay | 1 | exact |
| **T3** `relay_applied_ms` | relay `RelayFrame::new` | wall (+ `applied_at`) | state committed (tick applied / snapshot adopted) | 2 | exact |
| **T4** `ws_send_ms` | `pulse_route.rs` writer | wall | after the board frame's socket write completed for THIS session | 3 | exact |
| **T5** worker receive | `PulseClientDiag.messageStart` | local wall = `performance.timeOrigin + performance.now()` | `MessageEvent.timeStamp` (queue entry) and handler start; `ws_receive` = handler start − event stamp | 4 | local-exact; **skew-shifted** to server time |
| **T6** worker applied | `PulseClientDiag.applied` | local wall | `PulseBoard.applySnapshot/applyTick` returned | 5 | local-exact |
| **T7** worker post | `BoardDiag.posted_at` | local wall | the coalesced `board` message was `postMessage`d | 6 | local-exact |
| **T8** main receive | `PulseDiagMain.boardReceived` | local wall (main thread `timeOrigin`) | store `onmessage` ran | 7 | **approximate**: Worker and page have two `timeOrigin`s on one machine clock (`main_delay` note) |
| **T9a** store applied | `PulseDiagMain.boardApplied` | local wall | the store's apply loop finished | 8 | local-exact |
| **T9b** next rAF | `PulseDiagMain` rAF callback | local wall | first `requestAnimationFrame` after the store flush that published the rows | 9 | **"next frame", NOT a paint event**; never fires in a hidden tab (pending entries capped at 256 and dropped) |

Deltas as computed:

* server hops (`ws_pulse_stage_seconds`): `redis_hop = T2 − T0` (dropped
  silently when negative or `ts_ms ≤ 0`); `receive_to_apply = applied_at −
  rx_at` (monotonic); `delivery = write-completed − rx_at` (monotonic, live
  contiguous frames only); `ws_pulse_send_queue_wait_seconds = taken-from-
  mailbox − applied_at`;
* browser stages are `performance.now()` deltas inside one context (worker
  or main), independent of skew: `ws_receive`, `parse`, `board_apply`,
  `batch_delay`, `post` (worker); `main_delay`, `store_apply`,
  `store_flush_delay`, `store_flush`, `paint`, `longtask` (main);
* `e2e = T9b − T0` after shifting T5..T9 by `skew_ms`. **Skew method**
  (`SkewEstimator`): preferred source is a `pong` carrying a server time
  (`ts_ms|server_ms|now_ms`) → `skew = server − (send + rtt/2)`; **the relay's
  `pong` is bare today**, so the fallback is the diag frames themselves:
  `skew ≈ ws_send_ms + rtt/2 − local_receive`, median of the last 16, with
  `rtt` = the minimum of the `{"type":"ping"}` round-trips sent on open and
  every 30 s. One-way transit is assumed to be half the RTT, so `e2e` and the
  T4→T5 hop are **±RTT/2**; hops wholly on one side (T0→T4, T5→T9) are
  exact. Before the first diag frame `skew_ms` is 0 and the sample is raw
  local time. Every e2e sample carries `approx: true`, `skew_source`
  (`pong|diag|null`) and `rtt_ms`.

### 2.4 What is NEVER propagated

* No user id, wallet, session id, bot id, signature or **mint** in any
  Prometheus label — all label sets are the closed constants in
  `metrics_rev5.rs` (`*_LABELS`), and `validate_client_telemetry` rejects
  anything outside them (`env|runtime|size|stage|buckets|count|sum|event|
  reason`).
* Mints appear only in the rate-limited mismatch **log line** (≤ 3 public
  mint addresses, `MismatchReport::sample_mints(3)`), never in metrics or in
  the diag frame.
* `POST /telemetry/pulse` reads no identity: a JWT, if present, is ignored;
  the only per-caller state is the in-memory per-IP token bucket.
* The browser POSTs only closed-set keys and numbers; `env` is
  `staging|production|dev` (derived from the page host or
  `VITE_PULSE_TELEMETRY_ENV`), `runtime` is `worker|main`.
* Card bodies never reach a log: `log_summary()` prints table names and
  counts only.

---

## 3. Metric catalogue by hop

Contract file: `solana-terminal/crates/st-common/src/metrics_rev5.rs`
(names, closed label sets, buckets). Every static registers in the default
Prometheus registry on first touch; each service's `/metrics` gathers the
default registry (`st-indexerd`: `daemon_metrics.rs` appends
`render_default_registry()`; `st-ws-server/src/main.rs:111`,
`st-api/src/routes/metrics.rs:25`, `st-botd/src/http.rs:52` gather it
directly). Bucket ladders (seconds unless stated):

* `STAGE_BUCKETS` 0.5 ms … 5 s (13); `RECOVERY_BUCKETS` 5 ms … 60 s (12);
  `BYTES_BUCKETS` 256 B … 4 MiB (13); `COUNT_BUCKETS` 0 … 1000 (11);
  `CLIENT_STAGE_BUCKETS` 1 ms … 5 s (12) + `+Inf`.

### 3.1 Indexer — BoardPublisher (`crates/st-indexer/src/board_publisher.rs` + `board_obs.rs`, uncommitted)

| Metric | Type · labels · buckets | Observed at | Question |
|---|---|---|---|
| `st_indexer_board_stage_seconds` | histogram · `stage ∈ sample\|diff\|serialize\|publish\|ack\|commit\|lock_wait\|window` · STAGE | `run_loop` (`sample`, `lock_wait`, `window` → `observe_window_stages`); `run_window` (`diff`, `commit`); `send` (`serialize`, `publish`). `lock_wait` = thread-local accumulator billed by `board_obs::timed_read` around the four registry index `.read()`s inside `BoardState::compute_with_prev` (synchronous, so `take()` before/after brackets exactly its reads) | which stage eats the 100 ms window |
| | | **`ack` is always 0** — the Redis sink is one request/reply future (`Script::invoke_async` / `publish`), the write and the wait for the reply cannot be separated; `publish` carries the round trip (stated in `StageTimes` and `st-indexerd.md`) | |
| `st_indexer_board_window_class_total` | counter · `class ∈ under_50ms\|50_100ms\|100_200ms\|over_200ms` | `record_board_window_class` per non-idle window; idle windows (no leadership term) go to the pre-existing `st_indexer_board_idle_windows_total` | share of windows over target, never hidden (sum of the last two classes) |
| `st_indexer_board_frame_bytes` | histogram · `kind ∈ tick\|snapshot` · BYTES | `send`, for frames delivered or possibly delivered (`Ok` / `Ambiguous`) | payload size distribution |
| `st_indexer_board_tick_section_bytes_total` | counter · `section ∈ add\|remove\|move\|cells\|envelope` | `send` after the publish returned: `board_obs::tick_section_bytes` — ONE structural scan of the already-serialized wire string (string/escape state + nesting depth; a key at depth 3 is a section name, its value spans to the matching bracket); `envelope = total − Σ sections`; exact, not sampled | which part of the tick costs bytes |
| `st_indexer_board_tick_ops` | histogram · `op ∈ tables\|add\|remove\|move\|cells_mints\|cells_fields\|changed_mints` · COUNT | `send`, from the `TickTables` the diff built (`board_obs::tick_ops`); `changed_mints` = distinct mints in add ∪ move ∪ cells | churn vs cell updates per tick |
| `st_indexer_board_redis_publish_total` | counter · `outcome ∈ ok\|timeout\|io\|fenced\|ambiguous\|other` | `send` (`redis_outcome`): `timeout` = `ST_BOARD_PUBLISH_TIMEOUT_MS` elapsed; `io` = Redis I/O / connection dropped; `fenced` = Lua fence refused; `ambiguous` = other no-ack error; `other` = encode failure | is Redis losing or refusing publishes |
| `st_indexer_board_redis_reconnects_total` | counter | `RedisSink::publish` → `redis_error_to_ambiguous`: mirrors `ConnectionManager`'s reconnect predicate (`is_unrecoverable_error() \|\| is_io_error()`) because the manager exposes no hook | connection churn |
| `st_indexer_board_subscribers` | gauge | `RedisSink::publish`: the integer the `PUBLISH` reply returns (previously discarded) = live `board:pulse` subscribers = relay pods | are the relays subscribed |
| `st_indexer_board_shadow_checks_total` | counter · `result ∈ match\|mismatch` | `run_window` → `shadow_check` on every non-epoch-start checkpoint | §4 |
| `st_indexer_board_shadow_mismatch_total` | counter · `reason` (7, §4) | same | §4 |
| `st_indexer_board_retained_bytes` | gauge · `part ∈ published_json\|last_tick_wire\|last_snapshot_wire\|shadow_board\|prev_board_json` | `run_loop` → `BoardPublisherCore::record_retained_bytes` once per window; estimates from `Card::json_len` (cached `board_obs::json_len_estimate`, ~5 % of real) — see §6 | what Rev 5 retains on the indexer |

Pre-existing publisher metrics the dashboard/alerts also use (hand-rendered
in `daemon_metrics.rs`, not part of this pass): `st_indexer_board_epoch`,
`_tick`, `_ready`, `_windows_total`, `_window_seconds` (histogram),
`_window_overruns_total`, `_publish_failed/fenced/ambiguous_total`,
`_snapshot_published_total{reason}`, `_members{table}`, `_tick_bytes_total`.

Cost stated in `st-indexerd.md`: 8 histogram observations + 4 counter/gauge
sets per window on cached children (`board_obs::REV5` resolves every label
value once per process), 2 × `Instant::now()` per index lock (4 per
window), the thread-local add/take; no new log line above DEBUG except the
rate-limited shadow `warn!`.

### 3.2 Redis hop

| Metric | Type · labels | Observed at | Question |
|---|---|---|---|
| `ws_pulse_stage_seconds{stage="redis_hop"}` | histogram · STAGE | relay `on_frame`: `now_wall_ms() − frame.ts_ms` (two NTP wall clocks). Negative (skew) and `ts_ms ≤ 0` samples are **dropped silently** — the contract has no counter for them | publisher → relay transit incl. the broker |
| `ws_pulse_bytes_total{direction="ingress"}` | counter | `redis_bridge.rs` `start_board_channel`: every `board:pulse` payload length | bytes/s entering each relay pod |
| `st_indexer_board_subscribers`, `_redis_publish_total`, `_redis_reconnects_total` | (above) | | Redis health from the publisher's side |

Not on disk: a per-message Redis-side latency metric (bench uses
`redis-cli --latency-history` instead, §7).

### 3.3 Relay core (`st-wt-ws/crates/st-ws/src/pulse_relay.rs`, uncommitted)

`RelayFrame` gained observability-only fields (`pub_ms`, `relay_rx_ms`,
`relay_applied_ms`, monotonic `rx_at`, `applied_at`); the relay's logic clock
stays injected (`now`) and no real-clock read feeds a decision.

| Metric | Type · labels | Observed at | Question |
|---|---|---|---|
| `ws_pulse_stage_seconds` | histogram · `stage ∈ parse\|apply_tick\|apply_snapshot\|fanout\|receive_to_apply` · STAGE | `on_frame` (`parse` = `Frame::from_wire`); `on_tick` / `on_snapshot` / adoption via `observe_applied` (from after parse + lock to the state commit; fan-out excluded); `fan_out` (the whole `try_send` loop incl. closed-session removal); `receive_to_apply` = injected `now` → commit | is the relay itself slow |
| `ws_pulse_send_total` | counter · `outcome ∈ sent\|slot_full\|closed` | `fan_out`, per session per live tick | fan-out outcomes |
| `ws_pulse_behind_events_total{event="marked_behind"}` | counter | `SessionSlot::mark_behind`, counted on the false→true flip only; the flip stores `behind_since` | how often clients fall behind |
| `ws_pulse_snapshot_mismatch_total` | counter · `reason` (7) | `on_snapshot` mismatch arm, classified BEFORE `replace_board` | §4 |
| `ws_pulse_transitions_total` | counter · `to ∈ cold\|warming\|ready\|stale\|rewarming` | `housekeeping` where `last_state` changes (1 s resolution) | lifecycle churn |
| `ws_pulse_retained_bytes` | gauge · `part ∈ board\|ring\|snapshot_wire` | computed in the relay (`RelayStatus`), SET by st-ws-server's 1 s sampler. `board` = Σ card JSON lengths, exact at every snapshot, an upper bound between checkpoints (ticks add, removals not subtracted; corrected ≤ 10 s); `ring` = Σ raw tick lengths kept incrementally; `snapshot_wire` = held snapshot length | what the relay retains |
| `ws_pulse_ring_oldest_age_seconds` | gauge | same sampler | ring depth in time |

### 3.4 Sessions, slow clients, lifecycle, recovery (`st-ws-server/src/pulse_route.rs`, uncommitted)

| Metric | Type · labels | Observed at | Question |
|---|---|---|---|
| `ws_pulse_session_events_total` | counter · `event ∈ connect\|disconnect` × `reason ∈ ok\|client_close\|server_close\|idle_timeout\|error\|refused\|oversize\|auth_failed\|unknown` | `pulse_handler` (`connect`: `ok`, `refused` at the relay cap = 503, `auth_failed` = token rejected, session continues as guest); `run_session` (`disconnect`: Close frame → `client_close`; 90 s idle → `idle_timeout`; inbound text > 4 KiB → `oversize`; stream error → `error`; EOF without Close → `unknown`; either of the last two after the writer already ended → `server_close`) | why sessions end |
| `ws_pulse_session_duration_seconds` | histogram · 10 s … 8 h | `run_session` end | session lifetime |
| `ws_pulse_time_to_first_seconds` | histogram · `what ∈ status\|snapshot\|tick` · RECOVERY | writer latches per session | time to a usable board after upgrade |
| `ws_pulse_recovery_seconds` | histogram · `path ∈ ticks\|snapshot\|initial` · RECOVERY | `initial_catch_up` (upgrade → first servable catch-up done); `Writer::recover` (`behind_since` via `take_behind_since` → catch-up done, by path) | how long a behind client takes to be live again |
| `ws_pulse_behind_events_total` | counter · `event ∈ catchup_started\|catchup_ticks\|catchup_snapshot\|catchup_not_servable` | `Writer::recover` (the `take_behind` path; an `UpToDate` answer counts `catchup_started` only) | recovery outcomes |
| `ws_pulse_send_queue_wait_seconds` | histogram · STAGE | `on_live`: `applied_at` → the writer took the frame from the one-slot mailbox | writer scheduling delay |
| `ws_pulse_stage_seconds{stage="delivery"}` | histogram · STAGE | `on_live`, **live contiguous frames only**: `rx_at` → this session's write completed (catch-up replays excluded — they would measure the frame's age) | relay receive → socket |
| `ws_pulse_bytes_total{direction="egress"}` | counter | `Writer::send_text`: every text frame (board, status, pong, diag) | bytes/s leaving per pod |
| `ws_pulse_diag_sessions` | gauge | session task inc/dec | how many sessions receive diag frames |

Pre-existing series the dashboard/alerts lean on: `ws_pulse_sessions`,
`ws_pulse_sessions_behind`, `ws_pulse_state{state}`,
`ws_pulse_frames_total{outcome}` (incl. `tick_gap`), `ws_pulse_catchup_total`,
`ws_pulse_cursor_lag_ticks`, session refused/reaped/resume-limited counters
(`st_common::metrics`).

**Stages that could not be separated** (as stated in `st-ws-server.md`):
`fanout` includes the session-map iteration and closed-session removal;
`apply_snapshot` includes `RefBoard::from_snapshot` + bounds checks + (mismatch
arm) the classifier; publisher `ack` (§3.1).

### 3.5 Bot dual publish (`st-botd/src/events.rs`, `st-api/src/botd_control.rs`, uncommitted)

| Metric | Type · labels | Observed at | Question |
|---|---|---|---|
| `bot_events_publish_total` | counter · `service ∈ botd\|api` × `channel ∈ aggregate\|per_user` × `outcome ∈ ok\|err\|skipped_no_user` | botd: `PublishTally::record` after the single pipelined round-trip (`build_publish_pipeline`; the batch succeeds or fails as a unit, so every attempted PUBLISH shares the outcome; `skipped_no_user` = flag on but no usable `user_id`). api: `publish_dual` per call (aggregate always; per-user when the twin was in the pipeline; `skipped_no_user` when flag on but event not user-scoped). Flag `BOTS_PER_USER_CHANNELS` off ⇒ no per-user series at all | is the per-user fan-in publishing, from both writers |
| `bot_events_publish_seconds` | histogram · `service` · STAGE | the pipeline / PUBLISH round-trip | Redis cost of bot events |

Existing `botd_events_published_total` / `_dropped_total{reason}` /
`_lagged_total` are untouched and feed the drop-rate alert.

### 3.6 User facts (`st-api/src/order_executor.rs`, `botd_control.rs`, `routes/bots.rs`; `st-ws/src/manager.rs`, uncommitted)

| Metric | Type · labels | Observed at | Question |
|---|---|---|---|
| `st_api_order_fact_steps_total` / `st_api_order_fact_step_seconds` | counter / histogram · `step ∈ persist\|publish` × `outcome ∈ ok\|failed` · STAGE | `persist`: `order_executor::persist_order_fact` around `repo.insert_one_returning_id` (only when a repo is installed); `publish`: `botd_control::record_order_fact_step` for `OrderFilled`/`OrderFailed` in `publish_user_event` (local arm: `event_tx.send`, `failed` = no receiver; Remote arm: inside the spawned task after `publish_dual`, `failed` = Redis error) | are money facts persisted and published, and how fast |
| `st_api_order_fact_resync_total` / `_seconds` | counter · `outcome ∈ ok\|failed` / histogram · STAGE | `routes::bots::list_notifications` `since_id` branch around `repo.list_since` | is `since_id` recovery used and healthy |
| `ws_user_fact_delivered_total` | counter · `kind ∈ with_id\|without_id` | `manager.rs` `broadcast_event`, once per session a fact was accepted for (queued or parked in the reliable lane), keyed on `fact_id.is_some()` | do facts reach sessions with a resumable id |
| `ws_user_fact_delivery_seconds` | histogram · STAGE | **defined but NEVER observed** — `OrderFilled`/`OrderFailed` frames carry no `published_at_ms`; adding one is a `st-common` contract change (stated in `st-ws.md`) | publish → WS latency (**gap**, §9) |

### 3.7 Rooms (`st-ws-server/src/redis_bridge.rs`, uncommitted)

| Metric | Type · labels | Observed at | Question |
|---|---|---|---|
| `ws_room_frames_total` | counter · `verdict ∈ ok\|gap\|dup\|unsequenced\|dropped_n` | `RoomSeqTracker::observe` in `start_room_events_channel`: decodes ONLY `seq` / `dropped_n` from each msgpack body; `mint → last seq` for ≤ 8192 rooms per subscriber task (cleared when full and a new room appears — next frame of every room reads `ok`, never a false gap); precedence `unsequenced → dup → gap → dropped_n → ok`; frame forwarded untouched | producer → relay loss on rooms |
| `ws_room_seq_gap_total` | counter | same, on `gap` | |
| `ws_room_frame_bytes` | histogram · BYTES | same, every frame | |

### 3.8 Browser — worker and main thread (`trenchers_fe/src/lib/pulse-diag*.ts`, uncommitted)

Local view (`window.__pulseDiag`, `__trench().pulseDiag`): per-stage
p50/p95/p99/max/n over a bounded ring (512 per stage), a 2000-sample ring,
cumulative counters, byte/batch gauges, ≤ 500 completed e2e samples, and
`notes()` naming what is approximate. Server view: the hand-rendered family
below, fed by `POST /telemetry/pulse`.

| Metric (server) | Type · labels | Fed by | Question |
|---|---|---|---|
| `client_pulse_stage_seconds_bucket{env,runtime,stage,le}` / `_count` / `_sum_sum` | counters rendered as a histogram family (`histogram_quantile` works unchanged) · `stage ∈ ws_receive\|parse\|board_apply\|batch_delay\|post\|main_delay\|store_apply\|store_flush_delay\|store_flush\|paint\|e2e\|longtask` · CLIENT buckets | `record_client_telemetry` folds NON-cumulative bucket counts (13 per stage) + `sum_seconds` from each report | worker / main-thread stage latency in aggregate |
| `client_pulse_events_total{env,runtime,event,reason}` | counter · 22 events × 9 reasons (`connect_attempt … fact_rehydrate_failure`; `connect_error\|timeout\|server_close\|client_close\|network\|protocol_error\|stale\|silence\|unknown`) | same | reconnects, gaps, fallbacks, resyncs as the browser saw them |
| `client_pulse_reports_total{outcome ∈ accepted\|rejected_schema\|rejected_rate\|rejected_size}` | counter | the endpoint | is telemetry arriving and valid |

Stage definitions (from `docs/trenches-feed.md` / `STAGE_NOTES`): worker —
`ws_receive` (event stamp → handler), `parse` (`parseBoardFrame`),
`board_apply` (every outcome), `batch_delay` (first dirty → 100 ms flush
fired), `post` (`takeDirty` + row mapping + `postMessage`); main —
`main_delay` (approximate, two `timeOrigin`s), `store_apply`,
`store_flush_delay` (200 ms timer armed → ran, includes route-settle holds),
`store_flush` (`flushColumn` per dirty column + viewport sync), `paint`
(flush end → next rAF, **not a paint**), `e2e` (approximate, §2.3),
`longtask` (`PerformanceObserver`, main only). Worker-side data reaches the
page as a `{type:"diag_report"}` every 5 s (cumulative counters +
non-cumulative report + raw samples); the page merges it so there is ONE view.

### 3.9 Telemetry endpoint (`st-api/src/routes/telemetry.rs`, new, uncommitted)

| Rule | Value |
|---|---|
| Path / gate | `POST /telemetry/pulse`; `ST_CLIENT_TELEMETRY=1\|true\|on\|yes`, default **OFF ⇒ route not mounted ⇒ 404** (the FE stops posting for the session on a 404) |
| Auth | none; JWT ignored; guests OK |
| Body | JSON `ClientTelemetry {env, runtime, stages{name → {counts[13], sum_seconds}}, events{name → {reason → count}}}`; **≤ 8 KiB** (`DefaultBodyLimit`) ⇒ 413 `size` |
| Schema | `validate_client_telemetry` ⇒ 400 + reason word; counts clamped at 100 000 per bucket; ≤ 12 stages, ≤ 22 events, ≤ 9 reasons |
| Rate | **4 reports / min / client IP** (`CF-Connecting-IP`, same trust rule as the auth throttle; absent ⇒ one shared `unknown` bucket) ⇒ 429 `rate`; in-memory token bucket per replica, ≤ 10 000 IPs; at the cap idle buckets are swept, then NEW IPs get 429 |
| Concurrency | 10 in flight |
| Success | 204, empty |
| Mounted in | `router.rs` `stateful` router → edge `CorsLayer` applies |
| FE cadence | every 60 s, one body per runtime (worker + main ⇒ 2 POSTs/min/tab, within the 4/min budget), `fetch keepalive`, only when `VITE_PULSE_TELEMETRY=1` **and** diagnostics are on |

Env wiring: `ST_CLIENT_TELEMETRY` is not set in any manifest or secret on
disk (`k8s/staging`, `k8s/frankfurt`) — staging-ON is pending; prod stays OFF
by default (Q5). `VITE_PULSE_DIAG` / `VITE_PULSE_TELEMETRY` /
`VITE_PULSE_TELEMETRY_ENV` are read by `src/lib/env.ts` (defaults `0`, `0`,
derived); no Vercel env values are on disk.

---

## 4. Snapshot correctness diagnostics

**The invariant.** `snapshot(N) == state(N)` — a `board_snapshot` at tick N
must equal the board a consumer built by applying ticks 1..N to the
epoch-start checkpoint. Rev 5 exists to hold this; violating it means a
client that resumes via snapshot sees a different board than one that
followed the ticks.

**The 7 reasons** (`board_contract::MismatchReason`, labels are the ONLY
strings that reach a Prometheus label):

| Label | Meaning (`RefBoard::classify_mismatch(expected = tick-built, actual = snapshot)`) |
|---|---|
| `missing_mint` | a member of the expected order absent from the snapshot table |
| `unexpected_mint` | a snapshot member absent from expected |
| `ordering` | common members whose relative position differs (`reordered` = zip-mismatch count over the common subsequence) |
| `card_cells` | common members whose card body differs |
| `epoch` | `expected.epoch != actual.epoch` |
| `tick` | `expected.tick != actual.tick` |
| `other` | a table present on one side only; `order.len() != cards.len()` on either side; `expected != actual` with no classified difference; an applier refusal (shadow) |

A report may carry several reasons; every reason present is counted once per
check. `MismatchReport::is_clean()` ⇔ no reasons.

**"Changed membership count"** = `MismatchReport::changed_members()` =
Σ over differing tables of `missing.len() + unexpected.len()` — the number
of members whose *membership* differs, ignoring reorders and cell changes.
It is what `changed_members=` in the log line reports.

**Where classified — two independent checkers:**

1. **Publisher shadow** (`board_publisher.rs` `BoardPublisherCore.shadow`,
   `board_obs::shadow_check`): the core keeps a `RefBoard` built with the
   normative applier from every frame it treated as delivered
   (`from_snapshot` at the epoch-start checkpoint, `apply_tick` per tick —
   acknowledged **or ambiguous**, since an ambiguous tick advances the
   published state). Every later checkpoint (`ready_flip` / `periodic` /
   `forced`) is compared to it **before** the publish (a divergence is
   counted whether or not Redis acknowledges). Counters:
   `st_indexer_board_shadow_checks_total{result}`,
   `st_indexer_board_shadow_mismatch_total{reason}`. An `apply_tick` error on
   a tick the core just published (impossible by construction) counts
   `other`, drops the shadow, re-adopts at the next checkpoint; a term change
   / fence loss resets it. A mismatch **here proves the publisher emitted
   it**, not the network.
2. **Relay verification** (`pulse_relay.rs` `on_snapshot`, `n == tick` arm):
   `classify_mismatch(&self.board, &snap)` BEFORE `replace_board`; every
   reason counted into `ws_pulse_snapshot_mismatch_total{reason}` (`other`
   if the report is empty but `snap != board`); then the pre-existing
   self-healing rebase (`replace_board`, `mark_all_behind`,
   `FrameOutcome::SnapshotMismatch`) runs unchanged. A relay mismatch with a
   clean shadow points at the transport (a lost/reordered frame the gap
   detector missed) or the relay's applier.

**Rate-limited log line.** One `warn!` per **10 s** per process on each side
(`log_throttle::LogThrottle` in the indexer; a `static Mutex<Option<Instant>>`
in the relay, `MISMATCH_WARN_EVERY`), carrying `MismatchReport::log_summary()`:

```
reasons=<a,b,...> epoch=<expected>/<actual> tick=<expected>/<actual> changed_members=<K>
  [<table>: expected=<n> actual=<m> missing=<x> unexpected=<y> reordered=<r> cells=<c>]...
  mints=<m1>,<m2>,<m3>
```

(the relay wraps it as `summary = %report.log_summary()` with the message
"pulse relay: snapshot != tick-built board; rebased on the snapshot (WARN
rate-limited to one per 10 s; every reason is counted in
ws_pulse_snapshot_mismatch_total)"). Table names, counts and ≤ 3 public
mint addresses only — never a card body. Every mismatch is still counted;
only the log is throttled.

**Alert.** `RealtimeSnapshotMismatch` (critical): `increase(...)[10m] > 0`
on either counter, held 10 m, guarded on the publisher recording window
classes. Dashboard row 4 splits by side and reason.

**Replay caveat.** `pulse_replay` builds checkpoints from its own applied
state, so `snapshot == ticks` by construction — a zero mismatch count during
a replay says nothing about the real publisher (`st-bench.md` §4.3).

---

## 5. Overhead — budgets and how each is measured

Q14: the budgets are **measurement targets**. The brief's numeric budget
values are not in any file on disk; each line below therefore records the
dimension, the measurement method, and a `measured:` slot. FE figures that
already exist in `docs/trenches-feed.md` are filled in.

| Overhead line | How it is measured | measured: |
|---|---|---|
| Indexer per-window accounting (section scan + op counts + contract observations + retained-bytes sum) | `board_publisher::tests::board_instrumentation_overhead_on_a_large_registry` (`#[ignore]`, release): `ST_BOARD_BENCH_CARDS=73000 cargo test -p st-indexer --release --lib board_instrumentation_overhead_on_a_large_registry -- --ignored --nocapture` — diff → serialize on a realistic tick (~10 % of the board rewritten + 2 entrants) with and without the accounting closure; prints µs and share of window / of `serialize`. `StageTimes.account` carries the same cost at runtime (not a contract label) | **pending** — `st-indexerd.md` still reads `BENCH_NUMBERS_PLACEHOLDER`; the bench was not run (laptop saturated). Note the real staging registry is 531 718 cards vs the bench's 73 000 (§7) |
| Indexer fixed cost per window | stated, not benchmarked: 8 histogram observations + 4 counter/gauge sets on cached children; 4 × 2 `Instant::now()` for lock waits; thread-local add/take | — |
| `diag` frame bytes | `diag_frame_wire_shape` test: encoded frame < 160 B; one extra WS frame per board frame on diag sessions only | **< 160 B/frame** (test bound); ≈ 0.6 % of a 26 kB tick |
| Relay per-frame / per-session cost | `ws_pulse_stage_seconds{fanout}` (the loop incl. the three counter `inc_by`s); per-session `Instant::elapsed` + histogram observe in `on_live`; one `bool` per frame for diag | — (no dedicated bench on disk) |
| Browser diag OFF (the `null` checks a message pays) | `src/lib/pulse-diag.bench.ts` (`pnpm vitest bench --run`) | **0.07 µs / message (14.3 M ops/s)** |
| Browser diag ON per board frame (`messageStart + parsed + applied + count`) | same bench | **2.7 µs (374 k ops/s)** — three `performance.now()` calls dominate; `DiagRecorder.sample` 0.4 µs, `.count` 0.13 µs, `bucketIndex` 0.11 µs, `takeReport` 1.1 µs, `percentiles` over a 512 ring 124 µs per stage (only when `stats()` is pulled) |
| Browser diag ON steady-state | derived in `trenches-feed.md`: at 1–5 frames/s + 1 Hz keepalive, well under 20 µs/s on the socket side | as stated |
| Telemetry POST size / cadence | `TELEMETRY_MAX_BYTES` 8 KiB client-side validation + server 413; 60 s interval, one body per runtime (2/min/tab), server budget 4/min/IP | ≤ 8 KiB × 2 / min per tab (bound); actual bytes **pending** a staging run |
| Prometheus cardinality | closed sets: indexer ≈ 8+4+2+5+7+6+2+7+5 label values; relay ≈ 7+3+5+3+7+2×9+3+2+3; browser 3 env × 2 runtime × (12 stages × 13 le + 22 events × 9 reasons) ≈ 2 100 series max per st-api replica | computed bound; scrape size **pending** |
| Shadow board memory on the indexer | `st_indexer_board_retained_bytes{part="shadow_board"}` (≈ `published_json` + mint strings twice) | **pending** deploy |

---

## 6. Memory / CPU evidence plan

**What is on disk.**

* Retained-bytes gauges: indexer `st_indexer_board_retained_bytes{part}`
  (five parts, once per window — `published_json` Σ cached `json_len`;
  `shadow_board` = `published_json` + mints twice; `prev_board_json` = the
  previous board's projections not shared by `Arc` identity with the fresh
  sample, 0 on a quiet window; `last_tick_wire` / `last_snapshot_wire` = the
  transient wire peaks) and relay `ws_pulse_retained_bytes{part}` (three
  parts, 1 s sampler) + `ws_pulse_ring_oldest_age_seconds`. These are
  serialized-length **estimates**, not allocator truth; they answer "which
  Rev 5 part grew", not "how much RSS".
* Container working set: dashboard row 12 (`container_memory_working_set_bytes`
  vs `kube_pod_container_resource_limits`, indexer 6 h `predict_linear`
  projection, relay CPU); alert `RealtimeIndexerMemoryGrowing` (2 h trend
  crossing the limit within 6 h, held 30 m).
* Live-heap vs RSS on the indexer: the default build's global allocator is
  `st_common::alloc_track::TrackingAllocator` (`crates/st-indexer/src/alloc.rs`),
  which feeds `st_heap_live_bytes` — live FLAT + RSS ratcheted = allocator
  retention, live CLIMBING = real leak. This is the first-line leak test and
  needs no build change.
* Bench: `kubectl top pod` every 10 s into `top-<ts>.txt`, summarised as
  min/avg/max CPU (m) and memory (MiB) per pod (`summarise.py`).

**The jemalloc constraint (Q13 heap profiles).** The shipped st-indexerd
image is built by `docker/Dockerfile` line 85 (`cargo build --release
--locked ... --bin st-indexerd`) with **no `--features`**, so the
`jemalloc` cargo feature (`crates/st-indexer/Cargo.toml`, `dep:tikv-jemallocator`
+ `dep:tikv-jemalloc-ctl`) is **OFF** and `alloc.rs` is inert (`jemalloc_enabled()
== false`, `stats() == None`). `alloc.rs` under the feature exposes only
`stats()` (allocated/active/resident/retained); there is **no profile-dump
route or signal handler** anywhere in the indexer. Therefore the two heap
profiles at T and T+1 h that Q13 asks for require:

1. a one-off staging image built with `--features jemalloc` (a **build
   change** — Dockerfile arg or a manual `docker buildx` of the
   `st-indexerd` target; `alloc.rs` explicitly calls the allocator swap a
   change that needs a full-scale staging soak before prod),
2. `_RJEM_MALLOC_CONF` on that pod carrying the documented decay settings
   (`background_thread:true,metadata_thp:auto,dirty_decay_ms:10000,muzzy_decay_ms:0,narenas:4`)
   **plus** profiling (`prof:true,prof_active:true,lg_prof_sample:<n>`) —
   and a way to trigger the dump (`prof.dump` via a small `/debug` route or
   `prof_gdump`/interval settings), none of which exist yet,
3. staging only, on the `stgdata` indexer, announced.

**This is a build change requiring approval before it is attempted.** Until
then the evidence is the retained gauges + `st_heap_live_bytes` + working
set, which is enough to distinguish "Rev 5 retains X MB by part" from "RSS
ratchet" but not to name the allocation sites.

**Plan (ordered).** (1) Deploy the instrumented backend to staging; read the
five indexer parts and three relay parts for 24 h (scenario D-quiet plus the
natural load). (2) Compare `st_heap_live_bytes` and the working set over the
same window; if live is flat the growth is allocator retention. (3) Only if
live climbs and the retained parts do not explain it: request approval for
the jemalloc profiling image, take profiles at T and T+1 h, diff.

---

## 7. Benchmark plan

Harness: `st-wt-bench/bench/` + `crates/st-bench` (branch
`anand/rev5-obs-bench`, uncommitted). Operator-run only against the
`staging` namespace; nothing runs from CI or a deploy. Load runs
**in-cluster** as a Job (`k8s/staging/bench/pulse-load-job.yaml`, rendered by
`run-scenario.sh`; `stagingarm`, arm64, `staging-lowest` priority; explicit
requests/limits because of the staging ResourceQuota); the replay runs from
the laptop through `kubectl port-forward sts/redis`. The st-bench image has
no CI lane — it must be built and pushed by hand (`docker buildx ...
--target st-bench`, `bench/README.md` § "Build the image"); **not yet built**.

### 7.1 Scenarios A–J

| Scenario | Load | What it captures |
|---|---|---|
| `A-normal` | 100 clients, `DIAG=1` | steady-state stage latencies, hops T0→T5, bytes/s, behind share |
| `B-churn` | 100 clients + replay `churn` (`CHURN_OPS` remove+add pairs per tick) | membership churn cost: `add/remove/move` section bytes, `changed_mints`, relay apply, client `board_apply` — **needs a capture + approval** |
| `C-hot` | 100 clients + replay `hot` (`HOT_CELLS` members' `HOT_FIELDS` ±1 % per tick) | cell-update cost: `cells` section bytes, `cells_fields`, store flush — **needs a capture + approval** |
| `D-quiet` | none (scrape only) | baseline for retained bytes / working set / idle CPU |
| `E-slow-client` | 100 clients, 10 % stall 20 s every 30 s (`SLOW_STALL_SECS < 90`, the reap) | `marked_behind`, `slot_full`, recovery p50/p95 by path, `catchup_*`, that 90 fast clients are untouched |
| `F-multi-client-<N>` | N ∈ 10 / 100 / 1000 / 2000 / 3000 | the load ladder (below) |
| `G-ws-restart` | 100 clients; operator runs `kubectl rollout restart deploy/st-ws-server`, then `--mark ws-restart` | reconnect storm: session events, time-to-first, `initial` recovery, resume outcomes |
| `H-indexer-restart` | 100 clients; operator restarts `st-indexerd` off-peak, announced, `--mark` | epoch change: `epoch_change`, snapshot adoption, relay transitions, `foreign_epoch` |
| `I-bot-burst` | 10 clients; operator drives bot activity | `bot_events_publish_total/seconds`, `botd_events_dropped_total` |
| `J-user-fact` | 10 clients; operator places orders | `st_api_order_fact_*`, `ws_user_fact_delivered_total` |

### 7.2 Load ladder (Q10) and safety

Run `F-multi-client-10 → 100 → 1000 → 2000 → 3000` in order; **stop at the
first tripped threshold**. Max clients 3000 is enforced twice
(`run-scenario.sh` and `Config::validate`; the relay's own cap is 4096/pod).
Ramp `RAMP_PER_SEC` default 50/s. Jobs ≤ 1000 clients get 1000m/512Mi
limits, above 1000 get 2000m/1Gi. Clients send only `resume` after a
detected gap (≤ 1/s) and optional `ping`.

Abort thresholds (`summarise.py --abort-check`, polled every 10 s; on trip the
Job is deleted, the replay killed, `ABORTED.txt` written):

* st-ws-server CPU > **85 %** of its Deployment limit (500m on staging)
  sustained 60 s of `kubectl top` samples;
* Redis `--latency-history` newest 5 s window **max > 20 ms** (the p99 proxy);
* `st_indexer_board_window_class_total{class="over_200ms"}` increasing in
  **3 consecutive scrapes**.

### 7.3 Replay approval rule (Q9-b, B/C only)

`pulse_replay` publishes under a **fresh epoch** (`INCR indexer:leader:epoch`,
the real publisher's counter), so every relay adopts it from its first ready
snapshot and **every `/pulse` session on staging follows the replay, not the
real board**, for the run plus ~15 s (5 s era-takeover silence + the real
publisher's next 10 s checkpoint). The real publisher is untouched (fence
not involved; unfenced `PUBLISH`). Gates: staging only
(`REPLAY_TARGET_ENV=staging`), explicit approval on every invocation
(`I_UNDERSTAND_THIS_TAKES_OVER_THE_BOARD=1`), announce before/after, capture
first with `capture-board-pulse.sh` (read-only SUBSCRIBE, ≥ 30 s so a
snapshot is present). `DRY_RUN=1` runs the transform without Redis.

### 7.4 Results layout (Q21)

`bench/results/<YYYY-MM-DD>-<scenario>[-n]/` (gitignored; directory does
not exist yet — no run has happened): `README.md` (command, Job config,
deployed images, marks), `pulse-load-job.yaml`, `pulse-load.log`,
`results.json` (the suite's JSON: connections, frames, bytes, latency
p50/p95/p99 incl. `negative`, `hops_ms` T0→T2/T2→T3/T3→T4/T4→T5 or `null`
without `DIAG`, apply/resume/slow outcomes, board maxima), `replay.{log,json}`,
`metrics-<svc>-<ts>.prom` every 10 s for st-indexerd :8092 / st-ws-server
:8081 / st-api :9090 / st-botd :8083, `top-<ts>.txt`, `redis-latency.txt`,
`marks.txt`, `ABORTED.txt`, `summary.{md,json}` (histogram p50/p95/p99 from
bucket deltas with `histogram_quantile` interpolation; counter rates; gauge
min/max/last; absent families printed **absent**, never zero).

### 7.5 The "before" column — staging baseline (pre-instrumentation, pre-P1)

From `scratchpad/baseline/SUMMARY.md`, captured 2026-08-30 against build
`ec330bfa` (P1 not deployed, 250 ms cadence), 2 min window, indexer pod up
144 min, 1 pulse session (the staging FE tab):

| Measure | Before |
|---|---|
| Publisher windows/s | 3.70 |
| Mean window | **220.6 ms** at a 250 ms cadence (lifetime mean 204.6 ms, last max 581 ms) — the publisher already consumes ~88 % of its window; the 100 ms target is not met by pre-P1 code |
| Ticks/s · mean tick size | 3.54/s · **26.0 kB** → 92 kB/s per session |
| Snapshots (lifetime) · relay mismatches | 868 · **25 (2.9 %)** — no classification available yet |
| Catch-ups (lifetime) | ticks 32, snapshot 76, not_servable 2 (one FE session over 144 min) |
| Registry | `st_indexer_card_count` = **531 718** (the bench fixture uses 73 000 — 7.3× smaller) |
| Working set | st-indexerd **4 914 Mi**, st-ws-server 156 Mi (1 session), redis 996 Mi |
| CPU | st-indexerd **1708 m** (limit 2000 m), st-ws 49 m, st-botd 385 m, st-api 137 m |

Every scenario's `summary.md` is to be read against this column; the P1
deploy (PR #1698) should move the window and tick-bytes rows before the
observability build does anything.

---

## 8. Dashboard and alerts

### 8.1 Dashboard `Realtime — Rev 5 (Pulse)` (uid `realtime-rev5`)

`st-wt-monitoring/k8s/frankfurt/monitoring/grafana-dashboard-realtime-rev5.yaml`
(PR #1699). Applied **by hand** (`kubectl apply -f`; the Grafana sidecar
picks up `grafana_dashboard: "1"` ConfigMaps — CI does not apply
dashboards). Variables `namespace` (default `trenchers`) and `env` (browser
telemetry env, default `production`). Rows, one per question:

| Row | Title | Panels |
|---|---|---|
| — | At a glance — 14 questions, 14 tiles (thresholds = the Rev 5 targets) | indexer ready · window p95 · windows > 100 ms · redis hop p95 · snapshot mismatches (10 m) · redis publish+ack p95 · relay delivery p95 · sessions behind · abnormal disconnects/min · worker `board_apply` p95 · main `store_flush` p95 · tick bytes p95 · indexer working set / limit · bot drop rate · fact persist failures (10 m) |
| 1 | Is the indexer healthy? | board ready / epoch · ticks/s · members per table · indexer memory |
| 2 | Is the BoardPublisher healthy? | publish rate (ticks/s, snapshots/min by reason) · failures/fenced/ambiguous/overruns · window p50/p95/p99/max · stage p95 · window class rate · windows over 100 ms (%) |
| 3 | Are ticks delayed? | redis hop · receive→apply · delivery · publish→WS total p95 (hop + delivery) and browser e2e p95 |
| 4 | Are snapshots mismatching ticks? | mismatch rate by reason · in-range stats (shadow, relay) · shadow checks by result · relay snapshot outcomes |
| 5 | Is Redis slow? | publish/ack stage · PUBLISH outcomes · reconnects and subscribers |
| 6 | Is the relay slow? | relay stage p95 · send-queue wait · state transitions and current state |
| 7 | Are clients falling behind? | sessions live/behind/% · behind share · fan-out outcomes · behind events · recovery by path · catch-up by kind and cursor lag |
| 8 | Are clients reconnecting? | session events · duration p50/p90 · time-to-first p95 · refused/reaped/resume-limited · browser-reported connect/reconnect · telemetry reports by outcome |
| 9 | Is the browser worker slow? | worker stage p50/p95/p99 · observations/s and fallbacks · mean stage duration |
| 10 | Is the main thread slow? | main stage p50/p95/p99 · long tasks · mean stage duration |
| 11 | Are payloads too large? | frame bytes by kind · tick bytes by section (share) · ops per tick · bytes/s publisher out / relay in/out · relay egress per session |
| 12 | Is memory growing? | indexer retained by part · relay retained by part · working set vs limit · indexer 6 h projection · ring oldest age and entries · relay CPU |
| 13 | Are bot events dropping? | publishes by service/channel/outcome · drop rate and lag · botd drops by reason · publish round-trip p95 · per-user hook drops and user channels · published vs dropped |
| 14 | Are user facts reliable? | fact steps · step p95/p50 · since_id resync rate and p95 · WS facts delivered + user resyncs · fact publish → WS delivery p50/p95/p99 (**empty by design** until `ws_user_fact_delivery_seconds` is observed, §9) |

### 8.2 Alert group `trenchers.realtime.rev5` (12 rules; applied by CI on main deploy)

**Inert-guard pattern** (`ALERTS.md` §7): no `absent()` anywhere; every rule
that a zero or a pre-existing series could satisfy carries a presence guard
on a **Rev 5-only** series — indexer rules `and on(namespace)
rate(st_indexer_board_window_class_total) > 0`; relay rules `rate(ws_pulse_send_total)
> 0`; the bot rule `rate(bot_events_publish_total) > 0` (because
`botd_events_*` pre-date Rev 5); `RealtimeRelayStale` the presence of
`ws_pulse_transitions_total` (`>= 0`); `increase(x) > 0` rules on Rev 5-only
counters need no guard. `for:` ≥ 10 m everywhere (explicit exception to the
`tier: app = for: 0s` convention); `namespace="trenchers"` on every selector
(prod only). Post-deploy check: `count(st_indexer_board_window_class_total
{namespace="trenchers"}) > 0` and `count(ws_pulse_send_total{...}) > 0`.

| Alert | Fires when | `for` | Sev |
|---|---|---|---|
| `RealtimeSnapshotMismatch` | `increase(st_indexer_board_shadow_mismatch_total[10m]) > 0` OR `increase(ws_pulse_snapshot_mismatch_total[10m]) > 0` | 10 m | critical |
| `RealtimeTickGapsPersistent` | `rate(ws_pulse_frames_total{outcome="tick_gap"}[10m]) > 0` | 15 m | warning |
| `RealtimePublisherWindowP95High` | p95 `st_indexer_board_window_seconds` > 0.1 s | 15 m | warning |
| `RealtimePublisherOverrunsSustained` | `(100_200ms + over_200ms) / all` window classes > 0.2 | 15 m | warning |
| `RealtimeRedisPublishSlow` | publish p95 + ack p95 (`st_indexer_board_stage_seconds`) > 0.05 s | 15 m | warning |
| `RealtimeRedisPublishErrors` | `rate(st_indexer_board_redis_publish_total{outcome!="ok"}[10m]) > 0.01` | 10 m | warning |
| `RealtimeClientsBehindRising` | `ws_pulse_sessions_behind / ws_pulse_sessions > 0.05` AND `ws_pulse_sessions > 10` | 15 m | warning |
| `RealtimeRecoveryFailures` | `rate(ws_pulse_behind_events_total{event="catchup_not_servable"}[10m]) > 0` | 15 m | warning |
| `RealtimeBotDropRateElevated` | `botd_events_dropped / (published + dropped) > 0.01` | 15 m | warning |
| `RealtimeFactPersistFailures` | `increase(st_api_order_fact_steps_total{step="persist",outcome="failed"}[10m]) > 0` (deliberately NOT guarded on the publisher — facts are independent of the board) | 10 m | critical |
| `RealtimeIndexerMemoryGrowing` | `predict_linear(container_memory_working_set_bytes{container="st-indexerd"}[2h], 6h)` > the container's memory limit (kube-state-metrics; 26Gi today) | 30 m | warning |
| `RealtimeRelayStale` | `ws_pulse_state{state="stale"} == 1` AND `ws_pulse_sessions > 0` | 10 m | warning |

Note the `RealtimeRedisPublishSlow` rule sums the `publish` and `ack` p95s;
since `ack` is always 0 (§3.1) this is exactly the `publish` round-trip p95.

---

## 9. Open questions, follow-ups and gaps (brief vs disk)

The brief itself is not on disk; the section numbers the code cites (§1
correlation id, §2/§3/§5/§15/§16 publisher, §5–§9 relay, §10–§13 browser,
§14 diag frame, §18 bot dual publish, §19 facts, §20 rooms) all have
implementations. Items the brief presumably covers in its remaining sections
(overhead, memory, bench, dashboard, alerts, docs, rollout) are audited
below against what exists. Honest list:

**Not yet on disk / pending**

1. **Indexer overhead numbers** — `docs/architecture/st-indexerd.md` still
   contains `BENCH_NUMBERS_PLACEHOLDER`; the `#[ignore]` overhead test has
   not been run (no cargo on the saturated laptop). Pending in
   `anand/rev5-obs-backend`.
2. **Backend commits/PR** — indexer and relay/api/botd instrumentation are
   uncommitted on two different branches (`anand/rev5-obs-backend`,
   `anand/rev5-obs-backend-ws`); Q2 wants one backend PR. FE and bench are
   uncommitted too; only monitoring has a PR (#1699).
3. **`ST_CLIENT_TELEMETRY` staging-ON** — not set in any manifest/secret;
   the FE `VITE_PULSE_DIAG` / `VITE_PULSE_TELEMETRY` values are not in any
   Vercel env on disk. Until both are set, `client_pulse_*` stays empty and
   dashboard rows 8–10 read no data.
4. **jemalloc profiling image** (Q13) — requires a build change + a dump
   route; needs approval (§6). `alloc.rs`'s own doc demands a week-long
   staging soak before the allocator swap goes anywhere near prod.
5. **st-bench image** — no CI lane; must be built by hand before any
   scenario; `bench/results/` does not exist (no run yet).
6. **Dashboard apply** — by hand after #1699 merges (CI applies alert rules
   only).

**Inconsistencies found on disk**

7. **T-numbering mismatch** — backend (`DiagFrame`) and bench use T0, T2,
   T3, T4, T5; the FE (`E2ESample`, `E2E_LABELS`,
   `summarise-pulse-diag.mjs`) uses contiguous T0..T9 with `relay_rx` at T1.
   Harmless in code (each side is self-consistent) but the hop names in
   `pulse-summary.md` and `results.json` will not line up when compared
   side by side. Align the FE labels to the contract numbering (or document
   the map, as §2.3 does here).
8. **Q12 "real Chrome"** — `scripts/debug-trenches.mjs` launches
   `chromium.launch({ headless })`, i.e. Playwright's bundled Chromium, not
   `channel: "chrome"`. Either accept Chromium or add the channel option.
9. **`ws_user_fact_delivery_seconds` is defined but never observed** —
   `OrderFilled`/`OrderFailed` carry no `published_at_ms`; dashboard row 14's
   last panel is empty by design. Adding the stamp is a `st-common`
   `TradingEvent` contract change (small, but a wire change — separate PR).
10. **Skew source is always `diag`** — the relay's `pong` carries no server
    time, so the browser's skew is the ±RTT/2 estimate. Adding `ts_ms` to the
    relay's pong (a few lines in `pulse_route.rs`) would upgrade
    `skew_source` to `pong` and tighten `e2e`. Not done; not required by the
    brief.
11. **`redis_hop` negative samples are dropped silently** — no counter for
    skew between the indexer and relay nodes; a NTP problem would show as a
    thinning histogram, not a signal. Consider a `ws_pulse_clock_skew_total`
    or a gauge of the min observed hop.
12. **Staging metrics** — `k8s/staging/monitoring/servicemonitor-staging.yaml`
    covers `st-api` and `st-indexerd` only (no st-ws-server / st-botd
    ServiceMonitor), and staging is deliberately outside the Prometheus
    pipeline (dropped 2026-07-29, three enforcement layers). The bench
    therefore scrapes via port-forward (Q8, policy untouched) and the
    dashboard's `namespace` variable will only ever show `trenchers`. A
    staging st-ws ServiceMonitor would let the dashboard be used during
    bench runs — a policy decision, not a code gap.
13. **Architecture §21 names vs the contract** — §21 lists
    `board_tick_gap_total{group}`, `board_publisher_window_ms`,
    `facts_push_after_commit_seconds`, "per-user bot channel count",
    "sampled client beacons"; the shipped names are
    `ws_pulse_frames_total{outcome="tick_gap"}`,
    `st_indexer_board_window_seconds` / `_stage_seconds`,
    `ws_user_fact_delivery_seconds` (unobserved, item 9), and the browser
    family is bucket counts, not per-event beacons. The contract wins;
    §21 of the parent doc should be re-pointed at `metrics_rev5.rs` on the
    next revision.
14. **`ack` stage is structurally zero** — the Redis sink is one future.
    Separating write from ack would need a pipelined/`send_packed_command`
    path; not worth a semantic change for a measurement. Leave and
    document (done in `st-indexerd.md`).

**Future (explicitly out of this pass)**

15. **Browser traces in Tempo / OTel** — Q18 chose the in-page ring pulled
    by Playwright; a `(epoch, tick)`-keyed browser span exported to Tempo
    would give per-frame traces across cluster and browser but needs an
    OTel web SDK, a collector endpoint through Cloudflare, and sampling
    rules. Revisit only if the aggregate `client_pulse_*` view proves
    insufficient.
16. **Bench-time control of the store flush** — Q16 measures the 200 ms
    flush separately (`store_flush_delay`, `store_flush`); changing it is a
    Phase-5-style FE change, not observability.
17. **`main_delay` accuracy** — two `timeOrigin`s; a `SharedArrayBuffer`
    or a `postMessage` echo could calibrate it, but the current figure is
    usually ~0–2 ms and marked approximate. Leave.

---

*Sources read for this document (as on disk 2026-08-30):*
`solana-terminal/crates/st-common/src/{metrics_rev5.rs,board_contract.rs}`,
`crates/st-indexer/src/{board_publisher.rs,board_obs.rs,daemon_metrics.rs,alloc.rs}`,
`docs/architecture/st-indexerd.md`, `docker/Dockerfile`;
`st-wt-ws/crates/st-ws/src/{pulse_relay.rs,manager.rs}`,
`crates/st-ws-server/src/{pulse_route.rs,redis_bridge.rs,main.rs}`,
`crates/st-api/src/{routes/telemetry.rs,routes/bots.rs,botd_control.rs,router.rs}`,
`crates/st-botd/src/events.rs`, `docs/architecture/{st-ws,st-ws-server,st-api,st-botd}.md`;
`trenchers_fe/src/lib/{pulse-diag,pulse-diag-main,pulse-client-diag,pulse-plane-client,pulse-plane,env}.ts`,
`src/workers/pulse-worker.ts`, `src/store/trenches-store.ts`,
`scripts/{debug-trenches,summarise-pulse-diag}.mjs`, `docs/trenches-feed.md`;
`st-wt-bench/bench/README.md`, `bench/scripts/*`, `crates/st-bench/src/*`,
`docs/architecture/st-bench.md`, `k8s/staging/bench/pulse-load-job.yaml`;
`st-wt-monitoring/k8s/frankfurt/monitoring/{grafana-dashboard-realtime-rev5.yaml,monitoring-alerts.yaml}`,
`k8s/frankfurt/docs/ALERTS.md` §7; `architect/realtime-ws-architecture.md`
§19–§21; `scratchpad/baseline/SUMMARY.md`.
