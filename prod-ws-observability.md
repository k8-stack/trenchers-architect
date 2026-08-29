# Production WS observability — current state

> Snapshot of what's live on **production** (franktrench, ns `trenchers`) and the
> first real numbers from the Phase 0/0.1 instrumentation. Companion to
> `architect/staging-ws-verification.md`. Captured 2026-08-28 ~23:25 UTC.

## Deployment state
- **Image:** `st-ws-server:9c91a1db` = *Merge PR #1663 (dev→main)*, deployed
  ~23:10 UTC tonight. 3 replicas, 0 restarts, healthy.
- **Contains Phase 0 + 0.1 + 1 + 2 code** (verified: the Phase-0 commit is an
  ancestor of the prod image, and the new metrics are live in prod Prometheus).
- **Flags: OFF.** No `WS_ENFORCE_VIEWPORT_DEFAULT`, no `WS_LIFECYCLE_REPLAY` in
  the prod deployment env → Phase 1 & 2 behavior is **dark**. Only the
  observability (Phase 0/0.1) is active. **Zero user-facing change.**
- Greptile follow-up **#1662** (dynamic default viewport + docs) is NOT in this
  image; it only matters when `WS_ENFORCE_VIEWPORT_DEFAULT` is on, which it isn't.

## Live prod metrics (first real readings)
| Metric | Value | Read |
| --- | --- | --- |
| `ws_sessions_by_subscription_mode{firehose}` | **0** (peak 0 since deploy) | **No firehose clients on prod** — modern FE all send `SetPulseViewport` |
| `ws_sessions_by_subscription_mode{viewport}` | 15 (peak 15) | everyone is filtered already |
| `ws_active_connections` | 16 (peak 23) | current off-peak load |
| `ws_frames_dropped_total{class="structural"}` rate | **~44 / min** | **real launch/lifecycle events being dropped, live** |
| `ws_frames_dropped_total{class="volatile"}` rate | ~4,800 / 6h window | cosmetic, self-repairs |
| `ws_session_queue_depth` p95 / p99 | **6.5 / 9.9** (of 256); peak p99 **255** | fleet is healthy; a FEW slow sessions hit the full buffer |
| `ws_structural_delivery_latency_seconds` p95 | **~14 ms** | indexer→WS transport is fast — not the lag source |
| `ws_forced_disconnects{slow_consumer}` | ~5 / hr | modest slow-consumer kicks |
| `ws_lifecycle_ring_entries` | 0 | expected — `WS_LIFECYCLE_REPLAY` is OFF, ring not built |

## What the prod data tells us (design implications)
1. **The firehose is NOT the current prod problem.** `firehose = 0`, peak 0 —
   essentially no undeclared/legacy clients. So **Phase 1 (enforce viewport)
   would have near-zero effect on prod right now.** It stays valuable as safe
   insurance against old/embedded/guest clients, but it is *not* the lever.
2. **Structural drops ARE happening — ~44/min.** Real lifecycle events (new
   tokens, migrations, metadata) are being dropped for slow clients and today
   are recovered only by the FE's 30s safety poll. **This is exactly what Phase 2
   (the lifecycle ring) fixes** — turning a 30s-poll recovery into ~1s in-place
   catch-up / reconnect replay. **Phase 2 is the high-value lever on prod.**
3. **It's per-connection, confirmed at scale.** Fleet queue depth is shallow
   (p95 = 6.5) while a few sessions spike to the full 256 (peak p99 = 255). The
   drops are concentrated in a handful of slow clients, not a global stall.
4. **Transport is fast (~14 ms hop).** The user-visible lag is the per-session
   drop + poll, never upstream/Redis/WS.

## Recommended rollout (data-driven)
- **Phase 2 first, not Phase 1.** The prod data flips the earlier assumption:
  there are no firehose clients to fix, but there ARE ~44 structural drops/min
  to recover. Turn on `WS_LIFECYCLE_REPLAY` (backend) after FE `Resume` is in
  prod, and watch `ws_lifecycle_replay_events_total` climb while structural drops
  stop mattering.
- **Phase 1 can wait / stay off** until the data shows a firehose cohort (e.g.
  embeds or an old client build appearing in `ws_sessions_by_subscription_mode`).
- Keep watching: `rate(ws_frames_dropped_total{class="structural"})` is the KPI
  to beat; `ws_structural_delivery_latency_seconds` p95 confirms transport stays
  fast; `ws_session_queue_depth` p99 shows how many clients run near full.

## Status of the code
- Prod: Phase 0/0.1 observability LIVE (flags off) — this doc.
- `#1662` (Greptile follow-up: dynamic default viewport + crate docs) — open
  against `dev`, awaiting Greptile re-review; needed before Phase 1 is ever
  turned on, harmless while it's off.
- FE `Resume` (#2582) merged to `dev`; needs to reach prod before Phase 2's
  reconnect-replay benefits real users (server-side catch-up works without it).

---

## 24-hour production diagnosis (2026-08-29)

~24h of continuous data (3 pods, 0 restarts → clean counters).

### The numbers
| Signal | 24h value | Verdict |
| --- | --- | --- |
| **Firehose sessions** | **peak 1, avg 0.014** | firehose is a NON-issue on prod — over a full day it was essentially always 0 |
| Viewport sessions / conns | peak 24, avg ~14 | small concurrent userbase |
| **Structural drops (lost launches)** | **9,261 in 24h** — avg **16/min**, **peak 271/min** | THE problem: ~9,300 lifecycle events dropped/day |
| Volatile drops | 46,899 | cosmetic, self-repair |
| Slow-consumer kicks | 104 (~4/hr) | modest |
| Structural frames broadcast (hop count) | ~2.64M | ~30 structural/s system-wide |
| Structural drop fraction | ~9.3k / ~37M frame-sends ≈ **0.025%** | small %, but 9,261 real per-client misses |
| Queue depth p50/p95/p99 | **0 / 3.7 / 10** (of 256); **peak p99 = 255** | fleet shallow; a FEW sessions hit full during bursts |
| Structural hop (indexer→WS) p95/p99 | **22 ms / 36 ms** | transport is fast — never the lag source |
| Per-pod structural drops | 3921 / 3684 / 1340 | spread across pods (∝ load) — not a bad pod |

### Diagnosis
1. **Firehose eliminated as a cause.** peak 1 / avg 0 over 24h. Phase 1 (enforce
   viewport) has essentially nothing to fix on prod — modern FE all declare a
   viewport. Confirmed over a full day, not a snapshot.
2. **Root cause = per-connection structural drops.** ~9,300 launch/lifecycle
   events dropped in a day, recovered only by the FE's 30s poll → this IS the
   "User B sees the token 20–30s late" symptom, now quantified.
3. **Bursty, not systemic.** Fleet queue depth is shallow (p95 = 3.7) but a few
   sessions spike to the full 256 (peak p99 = 255). Drops cluster in slow-client
   moments — and the **peak 271/min** lines up with hot launch windows, i.e.
   exactly when users most want to see new tokens fast. During a burst a slow
   client can miss ~15 launches/min live.
4. **Not a pod / not upstream.** Drops spread across pods ∝ load; hop latency
   p95 = 22 ms. The lag is 100% the per-session drop + poll — never Redis/WS/pod.

### Conclusion
- **Phase 2 (the lifecycle ring) is the fix**, and the data sizes it: it turns
  ~9,300 daily drops from "lost until the 30s poll" into ~1s in-place catch-up /
  reconnect replay. KPI to beat: `rate(ws_frames_dropped_total{class="structural"})`
  → the ring should drive *net* lifecycle loss toward 0.
- **Phase 1 stays off** — no firehose cohort to justify it at current scale.
- Enable order on prod: FE `Resume` → main/prod, then `WS_LIFECYCLE_REPLAY=on`,
  then watch structural drops become recovered replays.
