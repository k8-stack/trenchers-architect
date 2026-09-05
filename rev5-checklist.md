# Rev 5 — the master checklist

**Last updated:** 2026-09-05 — **all four phases are LIVE IN PRODUCTION and
verified on real traffic.** P3 and P4 promoted via st#1906.
**Legend:** ✅ done and verified · 🟡 partial / in progress · ⬜ not started ·
🔒 deliberately gated

> Companions: `realtime-ws-architecture.md` (design),
> `rev5-production-cutover.md` (env reference + runbook),
> `rev5-1-performance-optimization.md` (what was measured),
> `rev5-1-architecture-decision.md` (the Rev 5.1 decisions).

---

## 0. Status in one line

**ALL FOUR PHASES ARE LIVE IN PRODUCTION AND VERIFIED (2026-09-05).** Nothing
in the programme rests on an unmeasured claim, and nothing rests on staging
alone any more: every phase has been checked against production traffic. **P4 is now VERIFIED ON
STAGING with numbers** (dual-publish exact, zero aggregate ingest, guard never
tripped) but stays off in production because it is the money path and needs the
two-stage producer-first deploy. **P3 is now VERIFIED END-TO-END on
staging** (2026-09-03) — a real order drove persist → publish → socket delivery
→ client resync, with durable-first ordering visible in the timings. **Phase 5 (legacy removal) is deliberately
NOT started** and remains gated — legacy is still the only safety net for the
product's primary screen.

| Phase | What | Staging | Production |
|---|---|---|---|
| **P1 Board** | Pulse tables via `/pulse` broadcast | ✅ ON | ✅ **ON (2026-09-01)** |
| **P2 Token room** | bars, stats, cohorts, trades tape | ✅ ON | ✅ **ON (2026-09-02)** |
| **P3 User facts** | orders, bot trades, balances | ✅ ON | ✅ **ON (2026-09-05)** |
| **P4 User state** | positions, watch, PnL, bot isolation | ✅ ON | ✅ **ON (2026-09-05)** |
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
*(Applied 2026-09-03: P4 duly turned out to have numbers. P3 turned out to have
none at all — see §3.)*

### The `dup` metric was lying — st#1834 (2026-09-02)

Found while verifying P2 in production: one of three ws pods reported a **3.2%
`dup` rate against its two peers' 0.0075%**, decaying 9% → 4% → 0% over an hour.
All three read the same Redis channel, so the per-pod asymmetry ruled out a
producer cause.

`RoomSeqTracker` classified `seq == last` (a real duplicate) and `seq < last`
(a room-instance RESTART) with one `seq <= last` arm — and that arm never
updated the watermark. After any restart, every legitimate frame read as `dup`
until the new instance out-ran the stale high-water mark.

Delivery was never affected (the frame is forwarded whatever the verdict), and
the FRONTEND tracker already split `stale` from `reset` after Phase 4 review
P1-2, where the same conflation froze the tape. The relay never got the matching
half. **The defect was confined to the gauge** — but a gauge that turns every
restart into a wall of `dup` would also bury a genuine duplicate-delivery fault
in the same noise, so it could not have warned us.

Fixed: `dup` (`== last`) leaves the watermark alone, new verdict `reset`
(`< last`) moves it down. `reset` is deliberately NOT counted in
`ws_room_seq_gap_total` — that counter answers "did a client see an undetected
hole", and a restart is self-announcing.

**Verified live on staging 2026-09-02**, image `ac8a2f48` confirmed to be the
merge commit of st#1834:

| | |
|---|---|
| `ok` | 341,443 |
| **`reset`** | **223** — the new verdict firing on real traffic |
| **`dup`** | **0** — across all 341,443 frames |
| `ws_room_seq_gap_total` | never incremented |

**Confirmed in PRODUCTION 2026-09-05**, both pods:

| | pod A | pod B |
|---|---|---|
| `ok` | 4,596,434 | 4,592,470 |
| **`reset`** | **1** | **1** |
| **`dup`** | **absent (0)** | **absent (0)** |

The new verdict fires on live production traffic and `dup` is zero across
9.19 M frames.

Room restarts are not rare: ~2,300/day per pod, every one of them previously
mislabelled as duplicate delivery. **Consequence for this document:** any `dup`
figure recorded before this fix — including P2's "6.3% duplicates suppressed"
above — is inflated by room restarts and must not be read as duplicate
suppression.

---

## 3. P3 — User facts ✅ LIVE IN PRODUCTION (2026-09-05)

- [x] Durable-first: Postgres row committed **before** publish
- [x] Monotonic per-user `fact_id`; client keeps `last_fact_id`
- [x] `…/notifications?since_id=` bounded rehydrate
- [x] Overflow sends `user_resync` instead of the 4008 kick
- [x] `VITE_USER_FACTS=1` (frontend) — **already set on staging**
- [x] `WS_USER_RESYNC=1` (backend) — **already set on staging**, correct order
- [x] `VITE_USER_FACTS=1` then `WS_USER_RESYNC=1` in **production** — frontend
      first (Vercel, verified baked into bundle `env-CJ1JhBfZ.js`), backend
      second (st#1884 → st#1906). **Order held.**
- [x] **One staging order exercised end-to-end through the facts path**
      *(also Phase 5 gate item 6)* — **CLOSED 2026-09-03**, see below.
      **NOT closeable by a manual buy/sell**:
      `is_order_fact()` matches only `OrderFilled | OrderFailed`, which come
      from limit/stop/BOT orders. A manual `/trade/swap` takes a different
      route and correctly records nothing. Verified 2026-09-02 with a real
      trade: `st_api_order_fact_steps_total` stayed at 0, which is right.

### Exercised 2026-09-03 — the whole chain fired, in the right order

A real order was placed on staging. Every hop of the facts path registered,
and the ordering the design depends on is visible in the timings:

| hop | metric | result |
|---|---|---|
| 1. persist | `st_api_order_fact_steps_total{step="persist",outcome="ok"}` | **1** — 2.549 ms |
| 2. publish | `st_api_order_fact_steps_total{step="publish",outcome="ok"}` | **1** — 0.188 ms |
| 3. deliver | `ws_user_fact_delivered_total{kind="with_id"}` | **2** |
| 4. client | `client_pulse_events_total{event="fact_resync"}` | **2** |
| resync | `st_api_order_fact_resync_total{outcome="ok"}` | **2** — ~2 ms each |

Zero `outcome="err"` anywhere.

Three things this proves that a code read cannot:

- **Durable-first holds.** `persist` (2.549 ms) is 13x `publish` (0.188 ms) and
  runs before it — the Postgres row is committed before anything is announced,
  which is the entire guarantee of this phase.
- **`kind="with_id"`** — the fact carried a monotonic `fact_id`. That label is
  the basis of the `since_id` rehydrate contract; `without_id` would mean the
  client could not track `last_fact_id` and the bounded rehydrate would be
  inert.
- **The browser actually acted on it.** `client_pulse_events_total{event=
  "fact_resync"}` is FE telemetry, so the client received and handled the
  resync rather than the server merely sending one into the void — which is
  precisely the failure mode the frontend-first ordering exists to prevent.

Only one of the two ws pods recorded delivery, which is correct: facts are
user-scoped and route to the pod holding that session.

**Closes Phase 5 gate item 6.**

### The prior state, for the record — the metrics had never registered

Read directly off the staging `st-api` metrics endpoint (staging is not
Prometheus-scraped, so this is `curl localhost:9090/metrics` inside the pod).
**Zero** fact or resync series exist — not "at 0", ABSENT:

| grep | result |
|---|---|
| `fact` | *(no series)* |
| `resync` | *(no series)* |
| total series on the endpoint | 1,076 — so the endpoint is healthy |

These are `Lazy` statics: a series only registers on FIRST use. Absence is
therefore proof the code path has never run **once**, which is stronger and
worse than a zero counter. Flags confirmed ON inside all three staging pods
(`WS_USER_RESYNC=1` on st-api, st-ws-server and st-botd), so this is not a
configuration problem — nothing has produced a qualifying order.

*(That was the state until the order above was placed. It is preserved because
the DIAGNOSTIC is reusable: these are `Lazy` statics, so an absent series proves
a path has never run, which is a stronger signal than a zero counter — worth
reaching for whenever a phase looks "on" but suspiciously quiet.)*

### Production, verified 2026-09-05

`st_api_order_fact_resync_total{outcome="ok"}` across all three st-api pods:

| pod | resyncs | errors |
|---|---|---|
| `…-rlgl9` | 70 | 0 |
| `…-t4s9p` | 47 | 0 |
| `…-8ms5l` | 62 | 0 |
| **total** | **179** | **0** |

p50 ≈ 10 ms (`…resync_seconds`, 1.22 s over 70 on the busiest pod). Real users
are recovering through the bounded rehydrate right now, and not one resync has
failed.

**The frontend-first order held in practice:** `VITE_USER_FACTS=1` was live on
Vercel and confirmed baked into bundle `env-CJ1JhBfZ.js` BEFORE `WS_USER_RESYNC`
reached production via st#1884 → st#1906. Had it gone the other way, these 179
resyncs would have been frames the client ignored while sitting stale.

**⚠️ Ordering: FRONTEND FIRST.** Backend-first means the server sends a
`user_resync` frame the client ignores — instead of recovering, it sits stale.

**Also unlocks:** orders/positions panels invalidate on `order_filled` instead
of polling every 15 s.

---

## 4. P4 — User state + bot isolation ✅ LIVE IN PRODUCTION (2026-09-05)

- [x] `BotPositionTick` / `BotWatchUpdate` latest-by-`bot:mint`
- [x] `UserPositionTick` merged by position key (conflatable, off the reliable lane)
- [x] Per-user `bots:events:{user_id}` channels
- [x] Consumer refuses per-user-only ingest unless the same pod carries the
      producer flag (raises `ws_bot_per_user_refused`)
- [x] `BOTS_PER_USER_CHANNELS=1` on **st-botd AND st-api** — **FIRST** — on in staging
- [x] **Verify dual-publish is live** — done 2026-09-03, see below
- [x] `WS_BOT_PER_USER=1` on st-ws-server — **SECOND** — on in staging
- [x] The same three in **production** — st#1795 → st#1906, 2026-09-05

**⚠️ Ordering: PRODUCERS FIRST, and this is the dangerous one.** Consumer-first
means the pod subscribes to channels nobody publishes to and **every bot event
silently disappears** — fills, exits, notifications. Money-adjacent. The code
guard only works when both flags are on the *same* pod; it cannot see st-botd,
so this ordering is on the operator.

**Biggest efficiency win of the three:** today **88 % of 12.7 MB/s per pod** is
deserialised and discarded. P4 makes ingest proportional to *connected users*
rather than platform-wide bot count.

### Measured on staging 2026-09-03 — dual-publish exact, aggregate ingest ZERO

Producer side (`st-botd`, `bot_events_publish_total`):

| channel | count |
|---|---|
| `aggregate` | 154,182 |
| `per_user` | **154,182** — identical, so nothing is being missed |
| `critical` | 258 |

Zero `outcome="err"` and zero `outcome="skipped_no_user"`.

Consumer side (`st-ws-server`, `bot_events_received_total` summed by channel):

| channel | count |
|---|---|
| `per_user` | **1,097,935** |
| `aggregate` | **0** — no such series exists |

`ws_bot_per_user_refused` = **0**: the producer/consumer ordering guard never
tripped once.

That is exactly the designed cutover state — producers write both channels, the
consumer reads only the per-user one — and it means the aggregate channel is
provably dark on the consumer side, which is the precondition for the Phase 5
item that stops publishing it.

### Production, verified 2026-09-05 — and the risk that did NOT bite

| | |
|---|---|
| `bot_events_publish_total{aggregate}` | 5,108,837 |
| `bot_events_publish_total{per_user}` | **5,108,837** — exact |
| ws-server ingest, `per_user` | **194,643** |
| ws-server ingest, `aggregate` | **0** |
| `ws_bot_per_user_refused` | **0** |

The efficiency win is directly visible in the split: st-ws-server now ingests
**194 k** while st-api still reads **16.5 M** off the aggregate bus. That is the
88 % reduction the phase existed for, measured rather than projected.

**The ordering risk did not materialise, and it was real.** st#1795 shipped
producers AND consumer in one PR. The in-code guard (`BotIngestMode::
PerUserRefused`) only inspects its OWN pod's env, so it cannot tell whether
st-botd is actually publishing — meaning a consumer that rolled first would
have subscribed to channels nobody was writing, and Redis pub/sub has no
replay, so those bot fills and exits would have been LOST, not delayed.
`ws_bot_per_user_refused = 0` and the exact publish match confirm the rollout
order happened to hold. Worth recording as a near-miss rather than a
vindication: the split (producers first, verify, then consumer) is still the
correct procedure for any future environment.

### ⚠️ The staging volume behind the EARLIER numbers was not real (st-botd was starved)

Found while taking the measurement above: staging `st-botd` was running at
**501m against a 500m CPU limit** — pinned at the ceiling and throttled — and
474Mi against 512Mi. The resources comment still claimed `# real use ~19-25Mi`,
roughly 19x under actual, and that stale note is what kept the sizing there.

Effect over 11 h: `botd_events_lagged_total` 940,974 and
`dropped{queue_full}` 62,906 against only 154,182 published.

Fixed 2026-09-03 (`kubectl patch` on the live deployment + PR st#1879 for the
manifest): requests 200m/128Mi → **500m/512Mi**, limits 500m/512Mi →
**1500m/1Gi**. Patch, not `apply -f`: `kubectl diff` showed the repo pins
`image: :staging` while the cluster runs the sha CI deployed, so a full apply
would have rolled the image back as a side effect.

Result: lag 940,974 → **526**, drops 62,906 → **0**, publish rate ~3.9/s →
**~2,000/s**. st-ws-server absorbed the 500x rise at 73m → 199m CPU.

**The correction that matters.** The first read of this was "staging is running
at 14% event throughput" — that was the SHED rate, and it understated the
problem by about 10x. Throttling did not only drop events, it slowed st-botd's
own bot evaluation loops: total generation was ~28/s before and ~2,000/s after.
Staging was producing about **1.4%** of real event volume. So P4's structural
result above (exact dual-publish, zero aggregate, guard clean) holds, but its
VOLUMES were taken against a workload running at a fiftieth of true rate and
should be re-read now that real load flows.

**Production st-botd was checked and is fine** — requests 3 CPU/4Gi, limits
4/6Gi, actual 1493m and 1375Mi, not throttled. Its 23% lag across 1.04 B
published events is the `shed_first` class absorbing bursts by design, a
different mechanism from starvation. No production change needed.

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
| 6 | One staging order exercised through the facts path | ✅ **CLOSED 2026-09-03** — a real order drove persist (2.549 ms) → publish (0.188 ms) → `ws_user_fact_delivered_total{kind="with_id"}` → FE `fact_resync`, 0 errors. Durable-first visible in the ordering. See §3 |
| 7 | **Production canary, full peak day, structural drops = 0** | ✅ **CLOSED 2026-09-02** — full 24 h, 282 connections, 0 mismatches / 6,932 checks, 0 tick gaps, 0 unservable catch-ups, survived a total Helius outage |
| 13 | Cross-language conformance vectors green in both CI suites | ✅ done |
| 14 | `RING_MAX_LEN` re-derived + `servable()==false` alerting live | ✅ **both done** — ring 226; `RealtimeRecoveryFailures` alerts on `ws_pulse_behind_events_total{event="catchup_not_servable"}`, verified LOADED in prod Prometheus alongside 10 more `Realtime*` rules, 0 firing |
| 15 | The browser measured at all | ✅ done |

**Verdict as of 2026-09-03: every condition LISTED here is green.** Item 6
closed today, item 7 closed 2026-09-02.

> ### ⚠️ DO NOT read that as "Phase 5 is unblocked"
>
> The table is **not self-consistent** and must be reconciled before anyone acts
> on it:
>
> - The numbering runs `1-7, 13, 14, 15` — **10 rows with 8-12 missing.**
> - §10 says "all **11** conditions", which matches neither 10 rows nor a 1-15
>   range.
>
> Those five numbers were not found anywhere in this repo's docs (searched
> 2026-09-03), so either they were dropped when this table was assembled, or the
> numbering was inherited from a review whose IDs were never fully carried over.
> **Unknown which**, and the difference matters: the first case means there are
> five unevaluated conditions standing between here and legacy removal.
>
> Phase 5 deletes the only safety net for the product's primary screen. An
> all-green table with holes in it is exactly the kind of thing that gets read
> as permission. **Resolve the numbering before treating this gate as passed.**

Legacy stays.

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

**Rev 5 is COMPLETE (2026-09-05).** All four phases are live in production and
verified on real traffic. The 2026-09-03 staging-first hold served its purpose
and is now spent — every phase was proven on staging before promotion.

What remains is adjacent, not Rev 5 itself:

1. **Firehose flags** (§5) — `WS_ENFORCE_VIEWPORT_DEFAULT` and
   `WS_LIFECYCLE_REPLAY` in production. Neither is frontend-gated, so both
   change live delivery the moment pods restart.
2. **Phase 5** — still gated, still not starting. Every condition LISTED in §6
   is now green, but that table has gaps (numbering `1-7, 13-15`, and a "11
   conditions" claim that matches neither). Reconcile the list before reading
   the gate as passed — see the warning in §6.

~~Exercise P3~~ — done 2026-09-03, closed Phase 5 gate item 6.
~~Re-read P4's volumes~~ — done.
~~Production cutover for P3 + P4~~ — **done 2026-09-05** (st#1884, st#1795 →
st#1906). Both orderings held.

### Production issues found while verifying — NOT Rev 5

Recorded here because they surfaced during this work and could easily be
mistaken for it. Verified against `main`: none of this programme's code was in
production when either began. Both are pre-existing and load-driven.

- **TRE-2558 (High)** — `bot_log` is classed `Critical` in st-botd and arrives
  at **619/s** against a queue sized for "tens per second", so the protected
  lane overflows and can evict a genuine `bot_trade_closed`. 720 critical
  drops/hour. One-line fix: reclassify as `ShedFirst`.
- **TRE-2559 (Medium)** — bots whose wallet holds 0 SOL retry an impossible
  sell every ~15 min forever with no backoff. Amplifies TRE-2558 (every retry
  emits `bot_log`) and pages `critical` continuously on a condition only the
  user can resolve.

### Done since the last revision

- **P2 live in production** (2026-09-02) — `VITE_ROOM_TAPE=1`
- **`VITE_PULSE_ENC_DEFLATE=1`** — live, 3.15x
- **Room-seq `reset` fix** (st#1834) — see §2
- **P4 verified on staging** with numbers (§4)
- **staging st-botd resized** (st#1879) — §4, and it invalidated earlier staging
  volume figures

**Caveat, twice updated.** The original line said "every measurement in this
programme was P1 only". That is no longer true: P2 has 24 h of staging plus
production, and P4 now has staging numbers. **As of 2026-09-05 every phase is
verified against PRODUCTION traffic** — P1 a full-day soak, P2 9.19 M frames
with the `reset` fix live, P3 179 successful user resyncs with zero failures,
P4 exact dual-publish with zero guard refusals. Two live corrections are worth
carrying forward: staging `dup` rates quoted before st#1834 were inflated by
room restarts and are not duplicate suppression, and staging bot-event volumes
quoted before st#1879 were taken at roughly a fiftieth of real load.
