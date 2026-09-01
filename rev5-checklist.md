# Rev 5 — the master checklist

**Last updated:** 2026-09-01, after the P1 production cutover.
**Legend:** ✅ done and verified · 🟡 partial / in progress · ⬜ not started ·
🔒 deliberately gated

> Companions: `realtime-ws-architecture.md` (design),
> `rev5-production-cutover.md` (env reference + runbook),
> `rev5-1-performance-optimization.md` (what was measured),
> `rev5-1-architecture-decision.md` (the Rev 5.1 decisions).

---

## 0. Status in one line

**P1 (Board) is LIVE IN PRODUCTION and verified.** P2/P3/P4 are built and
soaking on staging but not enabled in production. **Phase 5 (legacy removal) is
deliberately NOT started** and remains gated — legacy is still the only safety
net for the product's primary screen.

| Phase | What | Staging | Production |
|---|---|---|---|
| **P1 Board** | Pulse tables via `/pulse` broadcast | ✅ ON | ✅ **ON (2026-09-01)** |
| **P2 Token room** | bars, stats, cohorts, trades tape | ✅ served | ⬜ FE flag off |
| **P3 User facts** | orders, bot trades, balances | ✅ ON | ⬜ off |
| **P4 User state** | positions, watch, PnL, bot isolation | ✅ ON | ⬜ off |
| **P5 Legacy removal** | delete the old path | 🔒 gated | 🔒 gated |

---

## 1. P1 — Board plane ✅ LIVE IN PRODUCTION

### Backend
- [x] Board publisher: 3 tables × ≤60 cards, net diff on `(epoch, tick)`
- [x] Fenced Redis `INCR` epoch + era-takeover rule
- [x] Snapshot checkpoint every 10 s
- [x] `board:pulse` Redis pub/sub transport
- [x] WS relay: per-pod ring (15 s / 226 entries), one-slot mailboxes, `behind` catch-up
- [x] Dedicated `/pulse` socket, isolated from `/ws`
- [x] Shadow check (publisher self-verifies tick-built vs snapshot)
- [x] `ST_BOARD_PUBLISH=1` + `WS_PULSE_PLANE=1` in prod secret (st#1812)
- [x] **Verified in prod:** 10.0 windows/s, 0 shadow mismatches

### Frontend
- [x] Pulse Worker hosting the socket off the main thread
- [x] `PulseBoard` applier, normative parity with `RefBoard::apply_tick`
- [x] Null-sentinel contract (`null` is a VALUE, never a delete)
- [x] Shared conformance vectors, byte-identical in both repos
- [x] Server-authoritative order (no client re-ranking)
- [x] `VITE_PULSE_PLANE=1` on Vercel production
- [x] **Verified baked:** `VITE_PULSE_PLANE:\`1\`` in the shipped bundle

### Production verification (2026-09-01)
- [x] **Convergence PROVEN against live traffic** — client A built from 926
      ticks / 90 s (0 gaps) vs client B from checkpoint + 46 catch-up ticks:
      **180 cards, 11,340 fields, byte-identical**
- [x] 150 s soak: **1,449 ticks, 0 gaps, 0 duplicates, 0 foreign-epoch**
- [x] Board full 60/60/60; 176,580 cell fields applied
- [x] Sessions climbing 0 → 2 → 4; `sessions_behind` 0; `slot_full` 0 of 5,252
- [x] `fanout` p95 0.48 ms, `delivery` p95 2.48 ms
- [x] 0 pod restarts; CPU ~40 % of limit; memory 19–62 MiB
- [x] Legacy `/ws` unaffected (26 sessions healthy)

### Performance work shipped on P1
- [x] Browser coalescers: fixed delay → rate ceiling
      (`batch_delay` 168.1 → 0.30 ms, `store_flush_delay` 175.1 → 29.1 ms)
- [x] Row identity: structural compare + volatile-aware
      (671 → 77 fresh row objects/sec)
- [x] Board `sample`: running top-N floor (**38.2 → 19.8 ms p50 in production**)
- [x] Egress: wire rounding + 9-field prune (mean tick 6,406 → 4,744 B)
- [x] Long-task attribution (LoAF, 15 closed buckets)
- [x] `terminal-chart` chunk un-swallowed (626 KB → 79 KB)
- [x] Render fixes: positional prop (16 row bodies → 1), 17 subscriptions/row removed
- [x] `sessionAffinity: ClientIP` removed; pod topology spread applied
- [x] Scaling curve to 10,008 clients; `WS_PULSE_MAX_SESSIONS` configurable
- [x] `process_*` metrics for all 4 Rust services; dead `ack` stage removed

### P1 remaining
- [ ] `VITE_PULSE_ENC_DEFLATE=1` in production — **3.38× egress**, measured
      36.7 KB/s/session on prod today
- [ ] Promote fe#3156 + fe#3158 to production (chunk fix + render fixes are on
      `dev` only; prod FE still predates them)
- [ ] Watch a full peak day (this is also Phase 5 gate item 7)

---

## 2. P2 — Token room ⬜ built, not enabled in production

- [x] Room actor, per-room `seq`, bounded 200-row tape window
- [x] `dropped_n` gap detection + bounded rehydrate
- [x] Terminal rooms served (`VITE_TERMINAL_ROOMS` default **true**)
- [ ] `VITE_ROOM_TAPE=1` in production
- [ ] **No backend flag needed** — the server always serves rooms

**Risk:** lowest of the three. Frontend-only, no backend change, no ordering
constraint. **Not measured** — no numbers behind it.

---

## 3. P3 — User facts ⬜ built, not enabled in production

- [x] Durable-first: Postgres row committed **before** publish
- [x] Monotonic per-user `fact_id`; client keeps `last_fact_id`
- [x] `…/notifications?since_id=` bounded rehydrate
- [x] Overflow sends `user_resync` instead of the 4008 kick
- [ ] `VITE_USER_FACTS=1` (frontend) — **do this FIRST**
- [ ] `WS_USER_RESYNC=1` (backend) — **do this SECOND**
- [ ] One staging order exercised end-to-end through the facts path
      *(also Phase 5 gate item 6)*

**⚠️ Ordering: FRONTEND FIRST.** Backend-first means the server sends a
`user_resync` frame the client ignores — instead of recovering, it sits stale.

**Also unlocks:** orders/positions panels invalidate on `order_filled` instead
of polling every 15 s.

---

## 4. P4 — User state + bot isolation ⬜ built, not enabled in production

- [x] `BotPositionTick` / `BotWatchUpdate` latest-by-`bot:mint`
- [x] `UserPositionTick` merged by position key (conflatable, off the reliable lane)
- [x] Per-user `bots:events:{user_id}` channels
- [x] Consumer refuses per-user-only ingest unless the same pod carries the
      producer flag (raises `ws_bot_per_user_refused`)
- [ ] `BOTS_PER_USER_CHANNELS=1` on **st-botd AND st-api** — **FIRST**
- [ ] Verify dual-publish is live
- [ ] `WS_BOT_PER_USER=1` on st-ws-server — **SECOND**

**⚠️ Ordering: PRODUCERS FIRST, and this is the dangerous one.** Consumer-first
means the pod subscribes to channels nobody publishes to and **every bot event
silently disappears** — fills, exits, notifications. Money-adjacent. The code
guard only works when both flags are on the *same* pod; it cannot see st-botd,
so this ordering is on the operator.

**Biggest efficiency win of the three:** today **88 % of 12.7 MB/s per pod** is
deserialised and discarded. P4 makes ingest proportional to *connected users*
rather than platform-wide bot count.

---

## 5. Firehose reduction (adjacent to Rev 5) ⬜ not enabled in production

- [x] `WS_ENFORCE_VIEWPORT_DEFAULT` — undeclared sessions get a filtered
      viewport instead of the ~380k-mint firehose
- [x] `WS_LIFECYCLE_REPLAY` — structural frames retained in a bounded ring
- [x] `WS_SCOPE_TERMINAL_TRADE` — **already ON by default** (opt-OUT only);
      was 76 % of bytes / ~70 frames/s to a browser with no terminal open
- [ ] Enable the two flags in production

**⚠️ Neither is frontend-gated** — both change live delivery for existing
clients the moment pods restart.

---

## 6. Phase 5 — Legacy removal 🔒 GATED, DO NOT START

**The decisive argument:** in plane mode the frontend has **no HTTP reconcile
path**. Legacy is the only remaining safety net for the product's primary
screen.

| # | Condition | Status |
|---|---|---|
| 1 | #1744 reviewed 5/5 and merged | ✅ done |
| 2 | **Mismatch = 0 across a full staging day** | ✅ **0 over 24 h, across 8,335 shadow checks** |
| 3 | **Multi-pod exercised**, incl. a client migrating between relays | 🟡 scale ladder ran 3 pods to 10k clients and killed a pod (1000/1000 recovered, p50 1,006 ms, 0 gaps) — but that was **staging**, and `sessionAffinity` was only removed afterwards |
| 4 | **Scenario H** — indexer restart / era takeover | ⬜ **not run** |
| 5 | **Browser T5→T9 measured** | ✅ browser pipeline 352.1 → 35.7 ms measured |
| 6 | One staging order exercised through the facts path | ⬜ not done |
| 7 | **Production canary, full peak day, structural drops = 0** | 🟡 **started 2026-09-01** — needs a full day |
| 13 | Cross-language conformance vectors green in both CI suites | ✅ done |
| 14 | `RING_MAX_LEN` re-derived + `servable()==false` alerting live | 🟡 ring re-derived to 226; alerting not confirmed |
| 15 | The browser measured at all | ✅ done |

**Verdict: 3 of 11 conditions still open** (4, 6, 7 in progress). Legacy stays.

---

## 7. Environment checklist

### Backend — `k8s/frankfurt/secrets/secrets.enc.yaml`
- [x] `ST_BOARD_PUBLISH=1`
- [x] `WS_PULSE_PLANE=1`
- [ ] `WS_USER_RESYNC=1` (P3, after the FE flag)
- [ ] `WS_BOT_PER_USER=1` (P4, after producers)
- [ ] `BOTS_PER_USER_CHANNELS=1` (P4, st-botd + st-api, FIRST)
- [ ] `WS_ENFORCE_VIEWPORT_DEFAULT=true` (firehose)
- [ ] `WS_LIFECYCLE_REPLAY=true` (firehose)
- [ ] `ST_CLIENT_TELEMETRY` — **staging-only by design**, leave off

### Frontend — Vercel `trenchers-fe` / Production
- [x] `VITE_PULSE_PLANE=1`
- [x] `VITE_USE_PULSE_EVENTS="true"` (pre-existing, required second gate)
- [ ] `VITE_PULSE_ENC_DEFLATE=1` (3.38× egress)
- [ ] `VITE_ROOM_TAPE=1` (P2)
- [ ] `VITE_USER_FACTS=1` (P3, BEFORE the backend flag)
- [x] `VITE_WS_PULSE_VIEWPORT=1`, `VITE_WS_TRUST_RESYNC` — already correct

**Remember:** `VITE_*` bakes at BUILD time. Setting a variable does nothing
until production is redeployed.

---

## 8. Known-open, not blocking

- [ ] **T0→T9 end-to-end never cleanly measured.** The browser half is verified
      (352 → 35.7 ms); the full number is contaminated by ~140 ms of network
      transit difference between the baseline and after sessions.
- [ ] **Post-fix long-task data is directional only** — 76 tasks over 7 min vs
      2,002 before. Early signal: `render` p95 5,000 → 205 ms, worst bucket now
      `app:event` at 650 ms, `terminal-chart` zero.
- [ ] **PostHog session replay is now measurable but not measured** — chunk is
      named `vendor-posthog-*` as of fe#3156. A zero on `analytics` previously
      meant "not measurable", not "innocent".
- [ ] **A dead widget can still `markReady()` the chart singleton** —
      pre-existing, found during the LoAF work, deliberately kept out of an
      observability PR.
- [ ] Snapshot is 41 % of pod ingest for 1.27 % of frames — assessed and
      **deliberately left** (1.05 % of relay CPU, not billed, both levers negative).
- [ ] `WS_PULSE_MAX_SESSIONS` default 4096 is **above** both measured ceilings
      (~2,040 memory, ~3,460 CPU) — a pod OOMKills at half the cap.

---

## 9. Capacity reference

```
memory = 25 MiB + 0.49 MiB × sessions
CPU    ≈ 50 m  + 0.10 m  × sessions     (0.13 m in the 3–4k band)
egress ≈ 36.7 KB/s per session          (~11 KB/s with deflate)
```

Verified to **10,008 concurrent clients**, 0 gaps at every rung. Production
peaks at ~30 sessions ≈ 40 MiB — capacity is a non-issue at current scale.

**First bottleneck as it grows:** memory at ~2,040 sessions/pod, then CPU at
~3,460/pod, then the session cap. **Egress, not compute, is the cost ceiling**
(~1000× the compute cost at 10k users).

---

## 10. Recommended next order

1. **`VITE_PULSE_ENC_DEFLATE=1`** — biggest win, lowest risk, one variable
2. **Promote fe#3156/#3158 to production** — chunk + render fixes
3. **Soak a full peak day** — closes Phase 5 gate item 7
4. **P2** (`VITE_ROOM_TAPE=1`) — frontend-only, no ordering constraint
5. **P4** — biggest efficiency win, but money-path and needs the two-stage
   producer→consumer deploy
6. **P3** — smallest change, fixes an edge case
7. **Firehose flags** — both change live delivery, neither is gated
8. **Scenario H + facts-path exercise** — closes Phase 5 gate items 4 and 6
9. **Phase 5** — only when all 11 conditions are green

**Caveat worth repeating:** every measurement in this programme was **P1 only**.
P2, P3 and P4 have a staging soak but no numbers. Claims about them rest on the
architecture doc and the code.
