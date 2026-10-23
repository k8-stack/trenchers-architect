# Realtime Phase 1 — measure the whole pipeline before redesigning it

**Status:** built, shipped to production, collecting.
**Backend measuring since:** 2026-09-15 13:46 UTC (prod deploy `73e8f3b8f`).
**Browser measuring since:** 2026-09-15 14:35 UTC.
**Numbers in this doc are a snapshot at:** 2026-09-16 08:33 UTC (~19 h of backend data, ~18 h of browser data).

---

## 1. Why this exists

The reported problem: **open a token on the Terminal page and the live data sometimes stops
updating.** Trades stop arriving, the chart stops moving, the page looks alive but is stale.

Nobody could say *where* it broke. The realtime path crosses five systems — indexer → Redis →
WS server → browser → React — and until now **not one of those hops counted what passed
through it.** Every explanation was a guess.

The instruction was explicit: *measure the entire real-time system before redesigning it. Do
not redesign based on assumptions.* Phase 1 is therefore measurement only. No behaviour of the
live pipeline was changed; the only production changes are counters, a canary, a dashboard and
alerts.

---

## 2. What we built

### 2.1 One contract, every hop (`st_common::metrics_realtime`)

A single module defines every metric name, label value and bucket, so the indexer, the WS tier,
the browser sink, the canary and the dashboards cannot drift apart.

**Hops measured, in order:**

| Hop | Where it is counted | Meaning |
|---|---|---|
| `produced` | indexer (room drain, pulse emit) | the event was created |
| `published` | indexer (after Redis PUBLISH) | Redis accepted it |
| `ws_received` | WS server subscriber | a WS pod decoded it |
| `ws_sent` | WS server socket writer | written to one browser socket |
| `client_received` | browser | the browser decoded it |
| `client_applied` | browser | the UI state took it |
| `client_rendered` | browser (sampled) | it reached an animation frame |

Each is labelled with a closed set of 22 `event_type` values (`room_trades`, `terminal_trade`,
`price_update`, …). **No mint, user, wallet or session is ever a metric label** — per-token
detail is logged, never labelled, so cardinality stays bounded and the data stays privacy-safe.

Alongside the counts: drops with a reason (`evicted`, `conflated`, `lagged`, `mailbox_full`, …),
per-hop latency from a wire timestamp, queue wait and socket-write time, last-event age per
event type, room and interest population, Redis subscriber health per channel.

### 2.2 The browser half

The frontend records what it received, applied and rendered, plus connection lifecycle,
reconnects and close codes, stream stalls, clock skew, repair outcomes and long tasks. Every
60 s (and on page hide) it POSTs a small report to `/telemetry/realtime`: bucket counts over
closed label sets, 12 KiB cap, its own 4/min per-IP budget.

This is what makes the difference between *"the backend lost it"* and *"the user's connection
lost it"* measurable rather than arguable.

### 2.3 The canary (`st-rt-canary`)

One pod that behaves exactly like a browser — anonymous `/ws` session, msgpack, 5 rooms per
socket, 10 busiest tokens — **and simultaneously taps the same Redis channel directly.**

- A frame on the Redis tap but not on the socket ⇒ **lost inside the WS tier.**
- Missing from both ⇒ **lost before Redis.**
- Every 15 s it also checks the live tape against the indexer's authoritative trade list, which
  catches loss no sequence number can see.

Because it has no browser, no React and no home network, canary-vs-user divergence separates
backend faults from frontend and network ones.

### 2.4 Dashboard and alerts

A generated Grafana dashboard (`realtime-events`, 8 rows / 33 panels) shows the hops side by
side so a drop is read off as "the count falls here". 15 alert rules cover stale streams,
abnormal latency, drops, rate collapse, reconnect spikes, subscription failures, growing
queues, and canary-vs-user divergence.

### 2.5 Shipped as

| PR | What |
|---|---|
| st#2249 | per-hop counters, drops, latency, wire stamps, frame metering |
| st#2250 | `st-rt-canary` + its deployment, ServiceMonitor, readiness, supervision |
| st#2251 | Grafana dashboard + 15 alert rules + runbook |
| fe#5231 | browser recorder, reporter, stall/divergence detection |
| st#2277 | enable the browser sink in production (`ST_CLIENT_TELEMETRY`) |
| fe#5388 | follow-up accuracy fix (same-second trade matching) |

All reached Greptile 5/5. Roughly 25 review findings were fixed by hand along the way; several
were real measurement bugs that would have produced a wrong baseline (false stalls on healthy
sessions, double-counted boundary trades, an outage that looked ever younger than it was).

---

## 3. What the data says

### 3.1 The result that matters: the terminal event path is clean

| Event type | produced | published | loss |
|---|---|---|---|
| `room_trades` | 1,685,955 | 1,685,955 | **0** |
| `room_stats` | 1,683,070 | 1,683,070 | **0** |
| `room_bar` | 1,276,216 | 1,276,216 | **0** |
| `room_cohorts` | 725,868 | 725,868 | **0** |
| `terminal_trade` | 1,493,291 | 1,493,291 | **0** |

`ws_received` is exactly 2× `published` for each (two WS pods, each receives everything), so
**Redis delivery is lossless too.**

Latency is not the problem either: canary publish→receive **p50 ≈ 2.5 ms**, server hop p95
**49 ms** at `ws_received` and **72 ms** at `ws_sent`.

**Conclusion: the Terminal page going stale is not caused by the event pipeline losing or
delaying token events.** That single fact removes the largest assumed cause and redirects the
whole investigation.

### 3.2 Where it actually breaks: the connection

Browser reports, ~18 h:

| Signal | Count |
|---|---|
| connections opened | 247 |
| closed abnormally (1006) | 98 |
| closed by the page as dead (`stale_close`) | 62 |
| reconnects scheduled | 119 |
| socket silent ≥ 60 s | 27 |
| socket silent ≥ 300 s | 14 |
| handshake timeouts | 13 |
| session revoked (4009) / expired (4001) | 5 / 3 |

About **40 % of connections end abnormally**, and 62 times the page itself concluded its socket
was dead. Fourteen sockets delivered nothing at all for over five minutes while the backend was
publishing normally throughout.

Corroboration from the canary: **63 sequence gaps on the WebSocket path and 0 on the direct
Redis tap.** Same frames, same moment — the WS tier is where sequenced frames go missing.

### 3.3 Real loss, away from the terminal

| Loss | Count (~19 h) | What it means |
|---|---|---|
| `lagged` at `published` | 287,060 | the internal bus overflowed; the publisher never saw these events (≈5/s) |
| `evicted` at `ws_sent` | 509,829 | a browser's send queue was full; 99.9 % are board-card updates |
| `conflated` at `ws_sent` | 37,981 | superseded by a newer value (by design) |
| forced board refreshes | 3,679 | one every ~15 s — the system constantly repairing the losses above |

These hit the **Discover board plane**, not the token page. They are real, ongoing, and were
previously invisible.

### 3.4 Independent loss oracle (canary tape check)

| Outcome | Count |
|---|---|
| complete | 41,645 |
| missing | 62 |
| truncated (window too busy to verify) | 2,596 |
| error | 57 |

**1,031 missing trades out of 920,643 checked = 0.11 %.** Small, but not zero: a live tape that
silently skips ~1 trade in 900 on busy tokens.

### 3.5 One number that lies (fix before the baseline report)

`pulse_trade` reads **8,183,500 produced vs 820,619 published** — an apparent 90 % loss. It is
not loss: the bridge deliberately **downsamples** most trades into lighter `price_update`
frames, which show **0 produced vs 7,311,380 published**. Same events, renamed in flight.

The transformation is not counted anywhere, so the dashboard invites an operator to chase a
phantom seven-million-event leak. **This must be instrumented before the Phase 1 baseline is
published.**

---

## 4. Honest assessment after ~19 hours

**What went well**

- Every hop from indexer to rendered frame is now counted, for every event type, in production.
- It found real problems within minutes of going live, not weeks.
- It **eliminated** the most popular theory (backend event loss on the terminal path) with
  evidence instead of argument.
- It **localised** the real fault to the connection layer, and the canary's WS-vs-Redis split
  confirms it independently.
- Backend latency turned out to be excellent, which reframes the work ahead as reliability, not
  performance.

**What is not done**

- The downsampling blind spot (§3.5) makes one panel actively misleading.
- The socket failures are localised but not yet attributed — which pods, which close codes
  cluster, whether they track deploys, tab backgrounding, or specific networks.
- The 0.11 % tape misses are not yet explained.
- `st#2277` is merged to `dev` but **not yet on `main`.** Production currently has
  `ST_CLIENT_TELEMETRY` set by a direct cluster command; the next deploy from `main` would wipe
  it. `fe#5388` is still open.
- One week of data is the agreed baseline window; this is day one.

---

## 5. Next steps

1. Instrument the trade→price_update downsample so the produced→published comparison is honest.
2. Attribute the socket deaths: per-pod, per-close-code, against deploy times and session age.
3. Explain the 0.11 % tape misses (burst summarisation vs genuine loss).
4. Land `st#2277` on `main` and merge `fe#5388`.
5. Collect the full week, then publish the Phase 1 baseline: normal ranges per hop, plus the
   evidence-backed list of failure modes.
6. **Only then** decide what to redesign.

---

## 6. Where things live

- Contract: `crates/st-common/src/metrics_realtime.rs`
- Model and hop table: `docs/architecture/realtime-observability.md`
- Canary: `crates/st-rt-canary/`, `docs/architecture/st-rt-canary.md`
- Browser side: `src/lib/realtime-telemetry*.ts`, `docs/realtime-telemetry.md` (frontend repo)
- Dashboard: `k8s/frankfurt/monitoring/grafana-dashboard-realtime-events.yaml`
  (generated by `scripts/gen-realtime-events-dashboard.py`)
- Alerts + runbook: `k8s/frankfurt/monitoring/realtime-events-alerts.yaml`,
  `k8s/frankfurt/docs/ALERTS.md#realtime-events`
