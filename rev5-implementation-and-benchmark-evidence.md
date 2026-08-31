# Rev 5 — implementation history and benchmark evidence

2026-08-31. Evidence/handoff document. The architecture itself is NOT described here — the
normative design is [realtime-ws-architecture.md](realtime-ws-architecture.md) (Rev 5 / 5.1) and
the shipped metric/trace contract is catalogued in [rev5-observability.md](rev5-observability.md).
Read this document first to know what was wrong, what Rev 5 changed, what is proven, what the live
benchmark showed, what is still wrong, and what must happen next.

Legend: **implemented** = merged code · **verified** = backed by staging/prod measurement cited
here · **unverified** = built and unit-tested, no live measurement · **blocked** = could not be
measured, reason given.

---

## 1. What problem we had

Measured on production legacy (24 h diagnosis, 2026-08-29 — see
[prod-ws-observability.md](prod-ws-observability.md)):

- **9,261 structural drops/day** (avg 16/min, peak 271/min): launch/lifecycle events dropped per
  slow client, recovered only by the FE's **30 s poll** — the user-visible symptom "two users on the
  same pod see a launch seconds apart".
- Per-session firehose: **~105 frames/s, ~107 kB/s per session**; fan-out marking cost
  O(events × sessions).
- Board membership derived in **three places** (registry pages, WS event replay, FE `phase`
  heuristic) with no single owner — divergence undetectable (review P0-1).
- `seq` not a per-card version (P0-2); no staleness/readiness signal after Redis reconnects (P0-3,
  90 reconnects/7 d with no gap signal); FE hydrate could overwrite newer live values (P0-4).
- Aggregate `bots:events` delivered to every WS pod and filtered per session — pod ingest ∝ all
  bots, isolation resting on filter code.

Rev 5 exists to make that class of failure impossible by construction: one authoritative board,
versioned diffs + checkpoints, deterministic cursor recovery, per-user channels, durable user facts.

## 2. What we built (Phases 1–4, high level)

| Phase | What (details in the architecture doc) | PRs (solana-terminal `st#`, trenchers_fe `fe#`) | Status |
|---|---|---|---|
| 1 — BoardPublisher | Indexer-owned authoritative board; `board_tick` (net diff / 100 ms window) + `board_snapshot` (10 s) on Redis `board:pulse`; `(epoch, tick)` clock, fenced epoch | Phase 1 + fixes; payload/100 ms optimisation **st#1698** (P1: FE-field projection −54 % bytes, minimal moves, about-to-migrate prune, 100 ms default window) | implemented, verified |
| 2 — WS Pulse relay | Per-pod relay consuming `board:pulse`: RefBoard + 128/15 s ring, one-slot session mailboxes, behind→catch-up (ticks or snapshot), `/pulse` route (guest OK), 5-state readiness | **st#1686** | implemented, verified |
| 3 — FE Pulse worker/client | Worker-owned WebSocket, normative applier in the browser, 100 ms dirty-table batching to the main thread, cursor resume | **fe#2737** | implemented, verified (protocol level; in-browser stages unmeasured, §8) |
| 4 — Rooms, facts, user state, bot isolation | Per-room `seq` + tape; durable order facts + `since_id` + `user_resync`; user-state latest-by-key with position-tick merge; per-user `bots:events:{user}` channels | **st#1689**, **fe#2751** (staging merge **st#1696**) | implemented; isolation verified, facts path unverified (§8) |
| Observability pass (2026-08-30) | Metric/trace contract, diag frame, mismatch classifier, dashboard+alerts, bench tooling, FE diagnostics | **st#1701**, **st#1699**, **st#1700**, **fe#2788** (all Greptile 5/5) | implemented |

## 3. What problems the new system solved (staging evidence)

- **Tick continuity / no silent loss** — verified: **0 gaps, 0 duplicates, 0 foreign-epoch** across
  >700k applied ticks over every scenario (A, E, F-10/100/300, G). Legacy's 9.3k daily silent drops
  have no Rev 5 equivalent: a lost frame is a detected gap followed by a cursor resume.
- **Deterministic recovery, no 30 s poll** — verified: connect→live p50 2.7 ms / p95 6.6 ms; tick
  catch-up p50 0.8 s / p95 2.3 s; WS pod restart (§5) recovered all clients without polling.
- **Slow clients** — verified: 3/10 clients stalling 20 s ⇒ 9/9 stalls recovered (6 via ticks, 3 via
  snapshot), recovery p50 63 ms / p95 586 ms, zero effect on the other clients.
- **Bot/user isolation** — verified (staging probes, 2026-08-30 observation pass): two users +
  guest with injected `bots:events:{user}` events — no cross-user delivery, no guest leakage;
  channel lifecycle correct. Dual publish: aggregate = per_user counts exactly (§5).
- **Room sequencing** — verified in probes: per-room `seq` contiguous, `dropped_n` honoured,
  rehydrate on gap.
- **Payload** — verified: tick p50 6.2–6.9 kB (legacy-era Rev 5 was 26.6 kB mean / 92 kB max);
  **52–66 kB/s per session vs legacy 107 kB/s**.
- **One board owner** — the three-way derivation is gone structurally; the relay and browser are
  pure appliers of the normative semantics, checked at every 10 s checkpoint (which is also how the
  remaining bug in §7 is *detected* rather than silent).

## 4. Latest staging deployment (benchmark build)

- Backend: `dev @ 293bce44` — includes P1 **st#1698**, instrumentation **st#1701**, bench
  **st#1700** (dashboard/alerts st#1699 merged; Grafana ConfigMap applied by hand separately).
  Deployed 2026-08-30 ~12:55 UTC.
- FE: `dev` with **fe#2788** (deployed ~18:14 IST via Vercel custom env `dev`).
- Registry at test time: **535,988 cards**. One relay pod (`st_indexer_board_subscribers` = 1).
- Flags ON (staging): `ST_BOARD_PUBLISH=1`, `WS_PULSE_PLANE=1`, `WS_USER_RESYNC=1`,
  `WS_BOT_PER_USER=1`, `BOTS_PER_USER_CHANNELS=1`, `ST_CLIENT_TELEMETRY=1` (st-api manifest);
  FE `VITE_PULSE_PLANE=1`, `VITE_USER_FACTS=1`, `VITE_ROOM_TAPE=1`, `VITE_PULSE_DIAG=1`,
  `VITE_PULSE_TELEMETRY=1`. Defaults in code: `ST_BOARD_WINDOW_MS`→100 ms,
  `WS_PULSE_DIAG_MAX_SESSIONS`→8. All prod flags OFF.

## 5. Live benchmark results (2026-08-30; exact numbers, no normalization)

Full data: `solana-terminal/bench/results/2026-08-30-REPORT.md` + per-scenario directories.

**End-to-end (in-cluster, publish→client)** — p50 **5.4 / 12.2 / 21.3 ms** and p95 **56 / 62 /
82 ms** at 10 / 100 / 300 clients. Client-side p99/max (4–12 s) is the initial 15 s ring catch-up
(replayed frames keep original timestamps), not steady state. Hops: T0→T2 (Redis) p50 2.3 ms /
p95 24–30 ms / p99 92–129 ms; T2→T3 (relay apply) p50 1–2.2 ms / p95 3.5 ms; T4→T5 (ws→client)
p50 0.9 / 7.3 / 12.5 ms at 10/100/300.

**Publisher** — window p50 **80.9 ms** / p95 **224.7 ms** / p99 **356.2 ms**;
**21.3 % of windows > 100 ms** in scenario A (17.6 % in 100–200 ms, 3.7 % > 200 ms); cumulative
since deploy 22.2 % over 21,949 windows; 8.8 windows/s of the nominal 10. Stage split: sample
(registry pages) 78.9 / 208.9 / 244.0 ms; diff 0.5 / 2.5 / 24.5 ms; serialize 0.3 / 0.5 / 2.5 ms;
publish 0.4 / 19.8 / 95.6 ms; ack ≤ 0.5 ms; commit 0.3 / 0.5 / 10.3 ms; lock_wait 0.3 ms —
**entirely CPU in the page computation**.

**Payload** — tick p50 6.2–6.9 kB / p95 13–16 kB / p99 18–21 kB / max 27 kB; snapshot 358–365 kB
(served only at connect/catch-up, not broadcast); 8.0–8.7 ticks/s/client; **52–66 kB/s per
session**. 0 null cells in 29,596 sampled cell values.

**Redis** — 19,570 PUBLISHes, 0 timeout/io/fenced/ambiguous; publish stage p95 19.8 ms / p99
95.6 ms (shared with ack above).

**Relay** — parse 0.3 ms; apply_tick p50 1.6–2.2 ms; fan-out **0.3 ms p50, constant from 10 to 300
sessions**; per-session delivery (receive→socket-write-done) p50 2.0–3.6 ms / p95 4.6–9.4 ms;
mailbox wait p50 0.3–2.1 ms / p95 0.7–7.3 ms.

**WS client scaling** (in-cluster generator, `st#1700` `pulse_load`):

| clients | egress | st-ws CPU avg/max | st-ws mem avg/max | slot_full | behind max | result |
|---|---|---|---|---|---|---|
| 10 | 0.6 MB/s | 85/122 m | 92/150 Mi | 34 | 0 | clean |
| 100 | 6.6 MB/s | 75/87 m | 100/124 Mi | 3 | 0 | clean |
| 300 | 15.7 MB/s | 63/94 m | 114/**173 Mi** | 52 | 2 | clean, 0 gaps |
| 500 | — | — | **OOMKilled at the 256 Mi staging limit** during the 25/s ramp (~195 sessions seen) | — | — | aborted |
| 1,000 | — | — | **OOMKilled ×4**; the generator pod (2 GiB) also OOMed | — | — | aborted |

**Slow-client recovery (E)** — 9/9 stalls recovered (6 ticks / 3 snapshot), p50 63 ms / p95 586 ms.

**Pod restart (G)** — st-ws pod deleted at 15:18:39 UTC under 100 clients; replacement Ready at
15:18:52 ⇒ **13 s outage**; 100 read errors, 205 failed connects during the window, then **100/100
reconnected with cursors**, all served a snapshot (fresh relay), 21 `waiting` frames while warming;
**0 gaps / 0 duplicates**; first frame after reconnect p50 7.5 ms / p95 678 ms.

**CPU** — st-indexerd 1,399–1,931 m of a 2,000 m limit (publisher ≈ one core of it); st-ws ≤ 122 m
of 500 m at 300 sessions; redis 35–146 m.

**Memory** — Rev 5 retained state: indexer ≈ **1.1 MB** (`published_json` 340 kB +
`last_snapshot_wire` 357 kB + `shadow_board` 356 kB + …), relay ≈ **1.7–2.1 MB** (board 0.67–0.82 MB,
ring 0.62–0.88 MB, snapshot 0.36 MB). st-indexerd working set 3.7–4.9 GiB = the 536k-card registry,
**not** Rev 5. st-ws ≈ 0.45 Mi/session steady + connect-burst snapshot buffers.

**Bot publishing** — `aggregate ok` = `per_user ok` exactly (1,539,530 = 1,539,530 in 10 min),
0 err / 0 skipped_no_user; drops 6,128 `queue_full` in the same window ⇒ **0.40 %**, at botd's
admission queue, before and independent of the dual publish.

**Tick gaps / duplicates** — **zero**, every scenario.

**Snapshot correctness** — relay-observed mismatch **2.5 %** (3/118 in A; 2/42, 1/34 elsewhere),
classification **100 % `card_cells`**: exactly one card per mismatch, membership 60/60 and order
identical, same mint repeating at consecutive checkpoints until it leaves the board (≥ 5 mints over
3 h; e.g. `DeZvifvF…` ×11, `4mHUEnZW…` ×11). The indexer-side shadow reported **26.5 %** (65/245) —
it disagrees with the normative applier and its rate is NOT trustworthy until fixed.

## 6. What is working (verified)

- Board plane end-to-end at 100 ms cadence: contiguity, ordering, checkpoint model, 0 gaps/dups.
- Cursor recovery in every observed form: reconnect, resume, slow-client stall, WS pod restart.
- Fan-out cost flat with session count; relay CPU essentially constant 10→300 sessions.
- Payload: ~2× better than legacy per session (52–66 vs 107 kB/s), 4× smaller ticks than pre-P1.
- Per-user bot channels + guest isolation; dual publish exact parity.
- Room `seq`/tape in probes; no seq gaps.
- The observability layer itself: stage timings, window classes, mismatch classifier (it localized
  the mismatch in one afternoon), diag frames, in-cluster load generator, restart-safe summariser.

## 7. What is still broken (all supported by the evidence)

**P1**
1. **`card_cells` snapshot mismatch** — 2.5 % of checkpoints at the relay; single card,
   publisher-side (both ends see it), reproducible mints logged. Root cause not yet identified.
   Companion defect: the publisher shadow over-reports (26.5 %) — its applier is not equivalent to
   the normative one; fix the shadow first so its rate is meaningful.
2. **Publisher 100 ms compliance** — 21–22 % of windows exceed 100 ms (p95 225 ms) on a 536k-card
   registry; the cost is 100 % the `sample` page computation. The P1 73k-card bench (28.5 ms p50)
   does not transfer to production registry size.
3. **st-ws connect-burst memory** — OOMKilled between ~300 and 500 sessions at the staging 256 Mi
   limit (~360 kB snapshot served per connecting session at 25 connects/s). First measured
   scalability ceiling; config on staging, but the burst behaviour itself needs bounding.

**P2**
4. Snapshot size (358 kB) dominates new-session cost and the connect burst.
5. Browser end-to-end (T5→T9) unmeasured; structurally the worker 100 ms + store 200 ms coalescers
   stack up to ~300 ms before React (behaviour deliberately unchanged in the observability pass).
6. botd `queue_full` drops 0.40 % (admission queue, pre-existing; not dual-publish).
7. Facts path (`st_api_order_fact_*`) has zero live samples (§8) — unverified, not broken.

## 8. Benchmark limitations (blocked / not run)

- **Browser T0→T9**: headless Chrome is stopped by the Privy login wall on `/trenches` (the gate is
  Privy's `authenticated` state, not an injectable token). Needs a logged-in manual run:
  `localStorage['pulse.diag']='1'` → reload → 5 min → `window.__pulseDiag.stats()` / `.e2e()`.
- **500 / 1,000 clients** aborted on the st-ws 256 Mi OOM (and the generator's own 2 GiB at 1,000);
  2,000 / 3,000 never attempted.
- **B/C (churn/hot replay)** not run — takes over the staging board; requires explicit per-run
  approval (`pulse_replay` gates).
- **D (quiet market)** — the market never went quiet during the window.
- **H (indexer restart / era takeover)** not run — approval not given.
- **I/J (bot burst, live order facts)** — not safely inducible; no orders occurred on staging
  during the runs.
- **jemalloc heap profile** — the indexer image builds without the `jemalloc` feature and has no
  dump route; enabling it is a build change needing approval.
- Generator placement note: the 10-client and E runs executed earlier through `kubectl
  port-forward` carry tunnel latency in T4→T5; all numbers in §5 marked in-cluster are from the
  in-cluster pod runs.

## 9. Current verdict

- **Working end-to-end?** Yes — all four phases live on staging together, 0 gaps/dups across
  >700k ticks, recovery proven including a pod restart.
- **Architecturally sound?** Yes, on the evidence: fan-out and latency scale flat to 300 sessions,
  recovery is deterministic, and each measured flaw is an implementation issue inside the contract,
  not a contract flaw. (Full assessment: 2026-08-30 session; scores legacy 46 → Rev 5 63/100.)
- **Production-ready:** the relay/recovery model, per-user channels, rooms, payload representation.
- **NOT production-ready:** the publisher at production registry size (22 % window overruns), the
  2.5 % checkpoint mismatch, the connect-burst memory ceiling, and anything unverified (§8).
- **Phase 5 legacy removal:** **not yet.**
- **Gate for Phase 5:** mismatch = 0 over a full staging day (with a corrected shadow), window
  p95 < 100 ms at ≥ 500k cards, a clean ladder to ≥ 1,000 sessions with a realistic st-ws memory
  limit, and the facts path exercised at least once end-to-end.

## 10. Next required work (concrete, from the benchmark only)

1. Fix the publisher shadow applier so shadow rate == relay rate on identical input.
2. Root-cause `card_cells` using the logged mints + diag capture; fix; watch
   `*_snapshot_mismatch_total` go to 0 for 24 h.
3. Reduce publisher `sample` cost at 500k+ cards until window p95 < 100 ms (the only stage > 2 ms).
4. Bound connect-burst snapshot buffering in st-ws and set a realistic staging memory limit; re-run
   F-500/1000/2000/3000 (generator needs > 2 GiB for 1,000+ clients).
5. Run the manual logged-in browser measurement (T5→T9) and decide on the stacked 100 + 200 ms
   coalescers with data.
6. With approval: H (indexer restart / era takeover) and one B/C replay window; place one staging
   order to exercise the facts metrics.
7. Apply the Grafana dashboard ConfigMap (st#1699) by hand; alerts are already CI-applied and
   inert until prod flags flip.

## Source of Truth

Architecture:
`architect/realtime-ws-architecture.md`

Evidence:
`solana-terminal/bench/results/2026-08-30-REPORT.md`
