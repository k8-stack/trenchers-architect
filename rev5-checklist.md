# Rev 5 — the master checklist

**Last updated:** 2026-09-02, after the production soak, Scenario H, and the
multi-pod migration test.
**Legend:** ✅ done and verified · 🟡 partial / in progress · ⬜ not started ·
🔒 deliberately gated

> Companions: `realtime-ws-architecture.md` (design),
> `rev5-production-cutover.md` (env reference + runbook),
> `rev5-1-performance-optimization.md` (what was measured),
> `rev5-1-architecture-decision.md` (the Rev 5.1 decisions).

---

## 0. Status in one line

**P1 (Board) is LIVE IN PRODUCTION, verified, and COMPLETE** — every item
closed, including a full production day and `?enc=deflate` at 3.15x. P2/P3/P4 are built and
soaking on staging but not enabled in production. **Phase 5 (legacy removal) is
deliberately NOT started** and remains gated — legacy is still the only safety
net for the product's primary screen.

| Phase | What | Staging | Production |
|---|---|---|---|
| **P1 Board** | Pulse tables via `/pulse` broadcast | ✅ ON | ✅ **ON (2026-09-01)** |
| **P2 Token room** | bars, stats, cohorts, trades tape | ✅ ON | ✅ **ON (2026-09-02)** |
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

### Production soak — first 15 h (2026-09-01 17:35 → 2026-09-02 08:35 UTC)

| | |
|---|---|
| **Shadow mismatches** | **0** across **5,370 checks** |
| **Relay snapshot mismatches** | **0** |
| Pod restarts | **0** on all 4 pods |
| Frames sent | **924,417** |
| `slot_full` | 516 (**0.056 %**) |
| CPU | 298–330 m (~30 % of the 1-core limit) |
| Memory | **21–47 MiB, flat** — no creep over 15 h |
| Sessions | peaked 6, trough 0 (02:00–03:30 UTC) |

**Recovery worked exactly as designed.** 106 sessions fell behind, and:

```
marked_behind        106
catchup_started      106
catchup_ticks        106
catchup_snapshot       0   <- metric never even appears
catchup_not_servable   0   <- ditto
```

**Every one recovered from the ring** — none needed a full snapshot, none was
unservable. That is the ring sizing (226 entries / 15 s) validated in practice,
and it is the strongest evidence yet for Phase 5 gate item 3.

### P1 remaining — NONE. P1 is COMPLETE as of 2026-09-02.
- [x] Promote fe#3156 + fe#3158 to production — **done via fe#3176**
- [x] **Full production day — DONE 2026-09-02.** 24 h of real traffic: **282
      pulse connections**, 15–32 users online throughout, peak 6 concurrent on
      Trenches (users move between pages). **0 shadow mismatches across 6,932
      checks, 0 snapshot mismatches, 0 tick gaps.** 166 clients fell behind,
      163 recovered from the ring, **0 `catchup_not_servable`** (the 3-client
      difference is sessions that closed before their catch-up finished — not
      a drop).

      **It also survived a real incident.** Helius LaserStream went fully down
      for ~15 min (gRPC `service is currently unavailable`, ~130 retries); the
      indexer stopped ingesting and the board froze on stale data. The board
      plane itself stayed perfectly healthy throughout — publisher held its
      10 windows/s cadence, relay stayed `ready`, sessions stayed connected, no
      gaps, no mismatches — and recovered cleanly on the indexer restart with a
      textbook era takeover. Serving stale data rather than breaking is exactly
      the intended failure mode, and this was unplanned evidence rather than a
      test designed to pass.
- [x] **`VITE_PULSE_ENC_DEFLATE=1` — LIVE IN PRODUCTION 2026-09-02.**
      Staging first, then production. Verified on both:

      | | staging | production |
      |---|---|---|
      | binary frames inflated | 509 / 509 | 506 / 506 |
      | **failures** | **0** | **0** |
      | compression | 3.10x | **3.15x** |
      | server `ws_pulse_deflate_total{failed}` | never appears | never appears |

      **Per-session egress ~36.7 -> 13.7 KB/s.** At 10,000 users that is the
      difference between ~4.4 Gbit/s and ~1.4 (~$70-120 k/month). Control
      frames correctly stayed TEXT (2 of 508); only board frames are binary.

      Existing browser tabs report `encoding=json` until reloaded — expected,
      `VITE_*` bakes at build time.

### The deflate sub-saga — five review rounds, and why the flag stays off

`?enc=deflate` took five Greptile findings to settle, each real and each one
level deeper than the last:

| PR | Finding | What it actually was |
|---|---|---|
| fe#3200 | Unbounded backlog | Serial inflation retained every queued buffer |
| fe#3204 | Cap self-perpetuated | Drop left the budget consumed ⇒ **reconnect loop**, strictly worse than the unbounded growth it replaced |
| fe#3211 | Reset left in-flight stream alive | Abandoning a `.then` chain does not cancel the work inside it |
| fe#3277 | **The cancel could not fire** | `new Response(stream).text()` LOCKS the readable; `readable.cancel()` rejects with "locked" and the catch swallowed it — so fe#3211 fixed nothing |
| fe#3279 | The guard test asserted nothing | Cleared `inflateCancel` before `stop()`, plus a literally always-true assertion |

**Five of the tests written for this feature passed against broken code.** The
common cause: this environment settles streams that ought to hang, so any
assertion shaped like *"it did not finish"* passes by default. The fix each time
was to assert a POSITIVE — that a specific call happened — and then verify by
deliberately breaking the code that the assertion can fail. That mutation check
should have been standard from the first round.

**How it was resolved (2026-09-02).** I had recommended holding the flag
indefinitely. That was wrong, and the correction is worth recording: the whole
objection was *"this code has never executed anywhere"*, and the remedy for
that is to **execute it**, not to wait. Enabling it on staging took about ten
minutes and produced 509/509 clean inflations at 3.1x — after which the
objection no longer existed.

What does hold up is the ORDER: staging first, production second. That is what
converted "never run anywhere" into evidence before it reached users. A feature
with five review findings behind it earns a rehearsal, not a veto.

---

## 2. P2 — Token room ✅ LIVE IN PRODUCTION (2026-09-02)

- [x] Room actor, per-room `seq`, bounded 200-row tape window
- [x] `dropped_n` gap detection + bounded rehydrate
- [x] Terminal rooms served (`VITE_TERMINAL_ROOMS` default **true**)
- [x] `VITE_ROOM_TAPE=1` **on staging** — verified 2026-09-02
- [x] `VITE_ROOM_TAPE=1` **in production** — 2026-09-02, verified baked into
      `env-BJsispBt.js` alongside `VITE_PULSE_PLANE` and `VITE_PULSE_ENC_DEFLATE`
- [x] **No backend flag needed** — the server always serves rooms

**Risk:** lowest of the three. Frontend-only, no backend change, no ordering
constraint.

### Measured — and the correction that produced these numbers

I had repeatedly called P2 "not measured" while still recommending it as the
lowest-risk next step, which is inconsistent. It was not that P2 *could not* be
measured — it had been running on staging for weeks with the metrics right
there. I simply had not looked. Anand pushed back on exactly that.

**Staging, 24 h:**

| | |
|---|---|
| Room frames `ok` | **23,981,456** (~277/s) |
| Duplicates suppressed | 1,613,393 (6.3 %) |
| `dropped_n` (server signalled a drop) | **75** — 0.0003 % |
| **`ws_room_seq_gap_total`** | **0** |
| Frame size p95 | 985 bytes |

**Production, first hour after enabling:**

| | |
|---|---|
| Room frames `ok` | **3,134,677** (~870/s) |
| Duplicates suppressed | 39,700 |
| `dropped_n` | **21** |
| **`ws_room_seq_gap_total`** | **0** |

The property that matters, in both environments: drops occur, **every one is
signalled** via `dropped_n` so the client can run a bounded rehydrate, and
**no client ever detected an unexplained hole in its `seq` chain**. Same shape
as P1's recovery result (166 fell behind, 0 unservable).

**Still not measured:** the browser-side benefit — whether room-scoping reduces
what a tab receives versus the global `terminal_trade` firehose. That needs a
logged-in browser with diag flags, the same blocker as T0→T9. Note that the
larger part of that win is already live independently: `WS_SCOPE_TERMINAL_TRADE`
defaults ON and was measured at 76 % of bytes / ~70 frames/s to a browser with
no terminal open. `VITE_ROOM_TAPE` changes the tape SOURCE; the firehose cut
already happened.

**Lesson for P3 and P4:** both have been soaking on staging for weeks too. Read
their metrics before calling either one unmeasured.

---

## 3. P3 — User facts ⬜ built, not enabled in production

- [x] Durable-first: Postgres row committed **before** publish
- [x] Monotonic per-user `fact_id`; client keeps `last_fact_id`
- [x] `…/notifications?since_id=` bounded rehydrate
- [x] Overflow sends `user_resync` instead of the 4008 kick
- [x] `VITE_USER_FACTS=1` (frontend) — **already set on staging**
- [x] `WS_USER_RESYNC=1` (backend) — **already set on staging**, correct order
- [ ] `VITE_USER_FACTS=1` then `WS_USER_RESYNC=1` in **production**
- [ ] One staging order exercised end-to-end through the facts path
      *(also Phase 5 gate item 6)* — **NOT closeable by a manual buy/sell**:
      `is_order_fact()` matches only `OrderFilled | OrderFailed`, which come
      from limit/stop/BOT orders. A manual `/trade/swap` takes a different
      route and correctly records nothing. Verified 2026-09-02 with a real
      trade: `st_api_order_fact_steps_total` stayed at 0, which is right.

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
| 3 | **Multi-pod exercised**, incl. a client migrating between relays | ✅ **PASSED 2026-09-02** — see below |
| 4 | **Scenario H** — indexer restart / era takeover | ✅ **PASSED 2026-09-02** — see below |
| 5 | **Browser T5→T9 measured** | ✅ browser pipeline 352.1 → 35.7 ms measured |
| 6 | One staging order exercised through the facts path | ⬜ needs a BOT or LIMIT order — a manual swap does not touch this path (verified 2026-09-02) |
| 7 | **Production canary, full peak day, structural drops = 0** | ✅ **CLOSED 2026-09-02** — full 24 h, 282 connections, 0 mismatches / 6,932 checks, 0 tick gaps, 0 unservable catch-ups, survived a total Helius outage |
| 13 | Cross-language conformance vectors green in both CI suites | ✅ done |
| 14 | `RING_MAX_LEN` re-derived + `servable()==false` alerting live | ✅ **both done** — ring 226; `RealtimeRecoveryFailures` alerts on `ws_pulse_behind_events_total{event="catchup_not_servable"}`, verified LOADED in prod Prometheus alongside 10 more `Realtime*` rules, 0 firing |
| 15 | The browser measured at all | ✅ done |

**Verdict: 1 fully open (6), 1 partial (7 — needs real peak traffic).** Legacy stays.

### Item 3 — multi-pod + client migration, PASSED (2026-09-02)

**Distribution.** Eight clients from a SINGLE source IP split **6 / 3 across two
relays**. Before st#1779 removed `sessionAffinity: ClientIP` they would all have
pinned to one pod — this is the affinity fix measured, not assumed.

**Migration.** Killed the pod holding 6 of 9 sessions:

| | |
|---|---|
| Converged to the same tick | ✅ **all 8 at tick 7534** |
| Migrated (saw a close) | 5 of 8 |
| **Gaps** | **0** |
| **Foreign-epoch frames** | **0** |
| Reconnect | **782–1,124 ms** |
| Max silence | **930–1,403 ms** |
| Boards after | all full 60/60/60 |

Each migrating client took **2 snapshots** — one at original connect, one from
the new relay. That is the contract exactly: a client arrives at a pod that
cannot serve its cursor from its own ring, and gets a snapshot, which is always
adopted. Sub-1.5 s outage, zero data loss, and every migrated client ended
byte-identical to the ones that never moved.

**Behaviour worth knowing, not a defect:** all 9 sessions landed on the
SURVIVOR and the replacement pod stayed at 0. Clients reconnect within ~1 s,
before the replacement is ready, and nothing migrates an established WebSocket
afterwards. So after a pod loss the fleet is **temporarily unbalanced until
sessions naturally churn**. Irrelevant at current scale; at thousands of
sessions one pod carries the load until reconnects spread it. This is a
property of long-lived WebSockets, not of the affinity setting — it reproduced
with affinity already removed.

### Alerting, confirmed live (2026-09-02)

Eleven `Realtime*` rules are loaded in production Prometheus and currently
0 firing: `RealtimeSnapshotMismatch`, `RealtimeTickGapsPersistent`,
`RealtimePublisherWindowP95High`, `RealtimePublisherOverrunsSustained`,
`RealtimeRedisPublishSlow`, `RealtimeRedisPublishErrors`,
`RealtimeClientsBehindRising`, `RealtimeRecoveryFailures`,
`RealtimeRelayStale`, `RealtimeBotDropRateElevated`,
`RealtimeFactPersistFailures`.

`RealtimeRecoveryFailures` is the `servable()==false` alert item 14 asks for —
it fires on `ws_pulse_behind_events_total{event="catchup_not_servable"}`, the
same counter that read 0 across 106 production catch-ups.

**Scenario H validated `RealtimeRelayStale`'s threshold empirically.** Its
`for: 10m` against the takeover's 39 s of stale means an indexer deploy will
never page, while a genuinely dead publisher still will.

### Scenario H — era takeover, PASSED (2026-09-02)

Four real clients held across a live `rollout restart` of staging st-indexerd:

| | |
|---|---|
| Epoch | **106 → 107** — fenced `INCR` took a NEW era, not a reuse |
| How clients learned | **via snapshot** (`106->107@snapshot`), the contract's own mechanism |
| Gaps / duplicates | **0 / 0** |
| **Foreign-epoch frames** | **0** — the relay never leaked one dead-era tick |
| **Socket closes** | **0** — no client was disconnected |
| Board after | full 60/60/60, 1,725 ticks applied |
| Shadow mismatches | 0 |

Relay side: `stale` ×1 → `ready` ×2. It detected the dead publisher, marked
itself stale and re-armed on the new era, never dropping to `cold` or
`warming` — it kept its board throughout.

**The finding worth carrying forward: ~39 s of complete silence** (38.7–39.3 s
across the four clients) while the old pod terminated and the new one
cold-started.

This is **inherent, not a bug**. The fenced-epoch design REQUIRES the old
publisher to be gone before the new one takes the lease; two concurrent
publishers would be far worse than a gap. So a rolling deploy cannot fix it.

But it means **every st-indexerd deploy freezes the board for ~40 s for every
user**, in production, as of the P1 cutover. Correctness is untouched and
recovery is automatic — the feed visibly stops, it does not break. Two options
if that becomes a problem: surface the relay's `stale` state in the UI so it
reads as "reconnecting" rather than frozen, or shorten the indexer cold start.
Neither is urgent; the point is that nobody should be surprised by it mid-deploy.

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

1. **Soak a full peak day** — closes Phase 5 gate item 7; needs only time
2. ~~Promote fe#3156/#3158~~ — **done** (fe#3176)
3. **`VITE_PULSE_ENC_DEFLATE=1` on STAGING first** — then production once it has
   run somewhere for real. Not the "lowest risk" item any more; see the saga above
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
