# Live Terminal Reliability Plan — "an open terminal never silently stops"

**Written:** 2026-10-02 · **Status:** PLAN, awaiting Anand's go. Nothing in here is built.
**Scope:** every path that puts live data on an open token page: room lifecycle, delivery,
client repair, candle storage, deploys, and the canaries that watch them.
**Evidence base:** `FINDINGS.md` (F-001..F-172), `websocket-reliability-audit-2026-09-21.md`
(F1..F38 server, F8..F21 client), `TELEMETRY.md` (T1..T48), and production read on 2026-10-02.
Every status below was **re-verified against `origin/dev` and prod today**, not taken from the
ledgers — three ledger statuses turned out to be stale (§3).

---

## 0. The standard, as a number

> If a terminal is open on a mint that is trading, the chart, tape and stats on it keep
> moving — and if they ever stop, we know before the user does.

That sentence becomes four production measurements. They are the acceptance gate for
every workstream in this plan; a change that does not move one of them is not done.

| # | Measurement (prod, 24 h window) | Today (2026-10-02) | Target |
|---|---|---|---|
| G1 | Time to first candle after opening a token, room not yet live — `ws_subscribe_to_first_frame_seconds{room_bar,quiet}` p50 / p99 | **9.4 s p50** (24 h) · bimodal lifetime: half < 10 s, half **30-45 s** | < 1 s p50, < 5 s p99 |
| G2 | Subscriptions to a LIVE room that received nothing — `ws_subscribe_outcome_total{ended_silent,producing}` | **0** of 813 | stays 0 |
| G3 | Subscriptions that received nothing at all — `{ended_silent,quiet}` | **26** / 24 h | → 0 for trading mints (needs the per-kind activity stamp, W4.2, to separate "quiet token" from "room never came up") |
| G4 | Trade rows the indexer has that the live tape never delivered — `rt_canary_tape_rows_total{missing}` | **3,687 of 1,001,506 = 0.37 %** / 24 h (was 0.18 % on 09-28) | 0 outside deploys; deploys bounded by W2 |

**After Phase 1 + G1.3 (read 2026-10-05, 48 h window to 10-04 17:42Z):** G1 cold-open first heartbeat **0.04 s p50** (`room_bar never`, n=40), first trade frame 3.5 s p50 (market-bound); G2 **0** of 2,442; G3 **43 / 48 h** (flat vs 26 / 24 h, now dominated by `unknown_mint` opens, bounces and dead clients); G4 **0.029 %**, all in the three deploy hours, 0 elsewhere. Numbers and queries in `METRICS.md` §C.

**Reading rule (2026-10-02, Phase 1b-3):** a viewed room emits an empty `live_bars` heartbeat on its first tick, which the ws-server labels `room_bar`. So `room_bar` first-frame time measures *room liveness*; **G1 as "first data" must be read on `event_type="room_trades"`**, and `activity="never"` (M6) is the no-room signal. The G1 row above is re-read on `room_trades` once st#3018 is in prod.

Supporting numbers, same day: `rt_rooms_cap` 2,000 at **100 %**, **3,897 LRU evictions / 24 h**,
**10 rooms** with any live subscriber fleet-wide, **27** active connections,
`rt_room_evict_discarded_inputs` **0** / 24 h.

---

## 1. What is proven to work — do not touch

These are measured, not assumed, and the plan spends nothing on them.

- **Transport is lossless.** Redis → ws-server → browser: `seq_gap` 8 in 27 h (was 22,267/day
  before st#2537), duplicates 0, `terminal_trade` anomalies 0 at both hops, p99 hop latency
  10 ms Redis / 16 ms ws.
- **A live room delivers.** G2 = 0 of 813 over 24 h, 0 of 382 lifetime. No live room has ever
  withheld everything from a subscriber. **This refutes "redesign the delivery layer."**
- **Per-user fact sequencing** ran 612k events with zero anomalies.
- **The write path does not stall on deploys any more** (F-146 fix #2911 merged 09-29): the
  10-02 13:32 deploy showed `ingest_time - block_time` steady at 2.4-3.1 s, max 7 s, no gap.
- **Observability honesty layer** (audit §5, all four 09-22 PRs): every drop/error counter
  materialised at zero, route outcomes labelled, frozen ledger fixed, client batch holes closed.

## 2. The verdict: targeted structural fix, not a rewrite

The user-facing failure is **one mechanism**, now measured end to end:

> A `SubscribeRoom` is recorded in the ws-server and goes no further (F1b). Nothing tells the
> indexer anyone is watching, so the room is created only as a side effect of the page's REST
> fetch marking `interest` (600 s TTL). Until that happens the socket is open, healthy, and
> delivers nothing — and the client cannot tell that from a quiet token.

T48 proved the *shape* on real traffic (F-112): when the room is not publishing at subscribe,
half of users wait 30-45 s for their first candle; when it is, 0.22 s. A live room failing
to hand over its backlog is refuted (G2 = 0).

**Correction, 2026-10-02 (W1.0, `w1-g1-design.md`):** the paragraph above over-attributed
the cause to F1b. For a normal open, `GET /terminal/{mint}/open` already marks interest and
creates the room immediately (`open_viewed_room`, `http_server.rs:4457`), with 256 rooms of
headroom above the cap. The cold-open wait is **"time to the next trade after the room
exists"**, because a room created for a viewer starts **empty** (the ingest gate dropped its
mint's trades — 12.8 M/day — until that moment). `quiet` therefore mixes idle tokens (benign)
with rooms created at open and opens that bypassed `/open` (F1b). The split is unmeasured;
measuring it is W1's first step. F1b remains worth fixing — for robustness and for the viewer
pin (F2) — but it is not *the* cause.

Everything else on the list is either hardening around that mechanism, candle *storage*
correctness (a different layer, §4 W3), or canaries that lie at the edges. **None of it needs
the delivery architecture replaced.** The redesign program (`00-plan.md`) continues as the
understanding track; this plan is the reliability track that the evidence now justifies.

## 3. Defect map, re-verified 2026-10-02

Status is what the code and prod say today. Ledger said otherwise for the three marked ✎.

| ID | Defect | Where | Verified status today | User-visible effect |
|---|---|---|---|---|
| **F1b** | `SubscribeRoom` never reaches the indexer; no control channel | ws-server → indexer | **OPEN** — no `room:subscribe`/interest publish exists in `crates/` | G1: 30-45 s empty chart for ~half of cold opens |
| **F2** | `RoomManager::subscribe/unsubscribe` have zero production callers; "never evict a watched room" is fiction | `rooms.rs:2928-2943` | **OPEN** — only caller is a test (`:4958`) | A watched room can be LRU-evicted mid-view |
| **F3** | Rooms pinned at the 2,000 cap, no headroom | `prewarm.rs:25` | **OPEN** — 100 %, 3,897 LRU evictions/day, 10 rooms actually watched | Cap is spent on rooms nobody watches |
| **F24** | Pre-warm inert at cap | `prewarm.rs` | **UNVERIFIED today** (grep inconclusive) — re-read in W1.0 | Trending tokens never get a warm room |
| **F-112** | Fresh subscribe loses the first 15-45 s | rooms / ws | **CONFIRMED, cause = F1b** (T48 in prod) | G1, G4 |
| **F25** | Room `seq` not epoch-qualified | rooms / FE | **ADDRESSED for bars** (`epoch`+`bar_seq` on `LiveBars`/`BarReset`; `epoch` on `Refresh`; FE `terminal-room.ts` watermark rule). Eviction→recreate rewind of the *main* `seq` **UNVERIFIED end to end** | False gaps on eviction/restart |
| **F26** | Eviction aborts the actor; queued inputs vanish | `rooms.rs:2992-3016` | **OPEN in code, cost measured = 0** (`rt_room_evict_discarded_inputs` 0/24 h; LRU evicts idle rooms) | None today |
| F17 ✎ | Failed rehydrate never retried | FE `query-client.ts` | **FIXED** — `RehydrateRetry` + `scheduleRepairRetry` present (ledger claim confirmed; I had reported it open) | — |
| F20 ✎ | `candles` rehydrate stream unreportable | FE `realtime-telemetry-labels.ts:186` | **FIXED** — `candles` key present | — |
| F13 ✎ | Staleness is a six-key global map, never per-mint | FE `ws.ts`, `ws-subscriptions.ts` | **FIXED** — `getMintLastUpdateAt(mint, feed)` per-channel state machine; the global map remains as the legacy signal | — |
| F12 | Account change replays the previous account's subscriptions | FE | listed closed by `fix/ws-client-hardening`; **not re-verified** | wrong-account rooms after switch |
| F16 | Guest socket never replays price/wallet subs | FE | listed closed; **not re-verified** | dead feeds for guests |
| **F-165** | No candle day since 2026-08-26 trusted/seeded; history = 8 formulas | ClickHouse | **OPEN** — `candle_repair_queue` today: done 13,596 (**13,378 of them `attempts=0`**), failed 1,799, queued 993 (all 10-02) | Wrong historical candles; chart shape differs by day |
| **F-067** | Replay healer stamped `block_time=now()` → healed rows in the wrong candle | indexer | code fix MERGED #2724; **historic rows never re-dated** | Wrong candles for healed periods before the fix |
| **F-146** | Deploy = ~38 s of no pulse | indexer | **FIXED** #2911, merged 09-29; verified clean on the 10-02 deploy | — |
| **F-172** | `CanaryMintsStale` pages on a healthy pipeline after deploys | alerting | **OPEN** — 43 calls / 7 d, 4 unacknowledged | The one write-path alarm is being trained to be ignored |
| T48 caveat | `producing` is stamped by ANY data frame | ws metrics | **OPEN** — `{room_bar,producing}` p99 = 120 s (saturated) cannot be read as fault vs "trades but no new bar" | Blinds G3 |

Not in scope here, tracked elsewhere: phantom trades (F-001/F-002, commitment gate — source
layer), `target_dex` guessing (F-091, fix on dev), memory growth (F-100, T47), fix-01 cutover
PRs (2c-x).

## 4. Workstreams, in order

Ordered by user impact per unit of risk. W1 is the fix; W2-W5 make it hold and make it visible.

### W1 — A subscribe creates and protects the room (F1b, F2, F3, F24, F-112)

**Goal:** opening a token page is what makes its room live, and a room with a viewer is never
evicted. **Gate:** G1 p50 < 1 s, G3 → 0 for trading mints, G4 → 0 outside deploys.

1. **W1.0 DONE 2026-10-02 → `w1-g1-design.md`.** Re-read the viewer path end to end. Result:
   the cap does not delay viewers; the wait is an empty new room until its next trade; the
   `quiet` population must be split before fixing. W1 is re-sequenced as G1.0 (measure the
   split) → G1.1 (idle-token UI) → G1.2 (seed a viewer's new room from ClickHouse) → G1.3
   (control channel + viewer pin, the old W1.1/W1.2) → G1.4 (cap policy, the old W1.3/W1.4).
2. **W1.1 Control path: ws-server → indexer "someone is watching mint M".** One new Redis
   channel (`room:interest`) carrying `{mint, pod, action: subscribe|unsubscribe}`, published
   from `WsManager` on the accepted `SubscribeRoom` / release paths that T48 already
   instruments. Indexer side: `interest::mark` with the existing 600 s TTL **plus** the
   `RoomManager::subscribe/unsubscribe` refcount that has had no callers (F2) — so a viewer
   both creates the room and pins it. The channel is fan-out like `room:events`; the indexer
   dedups by `(mint, pod)`. Measurement first: `rt_room_interest_total{action,outcome=created|
   already_live|refused}` and `rt_room_viewer_refcount` (gauge, sampled) so W1 is visible
   from boot.
3. **W1.2 Eviction respects viewers.** `plan_eviction` already reads `c.viewers == 0`; once
   W1.1 feeds it, the guarantee becomes real. Add `rt_rooms_evicted_total{reason=lru_viewed}`
   that must stay at **0** — if it ever moves, W1.1 has a leak. Reap/disconnect paths release
   the refcount through the same `release_session` helper T48 uses (the F27 lesson: one helper
   for all three removal paths).
4. **W1.3 Cap policy, after W1.1 emits.** Today 2,000 slots hold ~10 watched rooms. With
   viewers real, the cap can be split: `viewed` rooms are never counted against the LRU
   budget; the LRU budget becomes the pre-warm budget. **Do not raise the cap first** — the
   audit's reason still holds (it would mask the mechanism). Decide the number from
   `rt_room_viewer_refcount` after a week of W1.1.
5. **W1.4 Pre-warm (F24).** Only after W1.3; with viewers protected, pre-warm can use the
   LRU budget for the board's top-N without starving anyone. Verify or refute "inert at cap"
   in W1.0 first.

**Rollback:** W1.1 is additive (new channel, new counters); indexer ignores it under a flag
(`ST_ROOM_INTEREST_WS=0`). Nothing in W1 changes frame format.

### W2 — Deploys never cost the terminal a frame

**Goal:** a deploy is invisible on an open terminal. **Gate:** G4 missing rows = 0 across a
deploy; `rt_canary_stalls_total{silent_60s}` does not increment at deploy time.

1. **W2.1 Measure the current deploy cost end to end** — F-146's fix made the *write path*
   clean (verified 10-02). The *live* path (rooms are in-RAM; a new pod boots with none) is
   not measured yet. Correlate `rt_canary` misses and T48 `ended_silent` with
   `process_start_time_seconds` over the next five deploys. One query, zero code.
2. **W2.2** Depends on the fix-01 cutover track (2c-x PRs, `fix-01-restart-and-heal.md`):
   shadow standby + handover means rooms can be re-created on the successor from the
   handover delta before it goes live. This plan does **not** duplicate that work; it adds the
   acceptance gate above to it.

### W3 — Candles are correct, not just present (F-165, F-067)

**Goal:** the chart a user sees for any day is the same chart they would see if we recomputed
it from raw trades. **Gate:** `candle_fold_parity` breaks → 0; repair queue `failed` → 0;
`done` rows have `attempts ≥ 1`.

1. **W3.1 Open unknown to settle first:** 13,378 of 13,596 "done" repair rows have
   `attempts = 0`. Either `done` means "verified no repair needed" (fine) or rows are being
   marked done without running (a defect). Read `candle_repair` state transitions; one
   query + one function. **Recorded in Open unknowns, not as a finding, until read.**
2. **W3.2 Re-date F-067's historic rows** (code fix merged, data never corrected). Scope the
   affected window from `pulse.ingest_breaks` and the healer's venue list; rebuild
   `candles_1s/1m` for those days only.
3. **W3.3 Re-seed trust** (`candle_day_trust`, backfill ledgers end 08-26). This is the
   ClickHouse optimization program's domain (`architect/clickhouse-optimization/`), which is in
   **discussion mode** — W3 is sequenced after that program's storage decisions, not around
   them. The gate above is what this plan needs from it.

### W4 — Canaries and alerts that tell the truth (F-172, T48 caveat, G-gates)

**Goal:** when something stops, a page fires that is correct; when nothing stopped, no page.

1. **W4.1 F-172:** `CanaryMintsStale` must not fire inside the first 5 min of a pod's life,
   and `canary_mints` must rank only on activity observed *by this process* (or require
   `ingest_time` freshness on the picked set before judging). First confirm the hypothesis:
   read whether the snapshot hydrate restores window points. 43 pages/7 d → ~0.
2. **W4.2 Per-kind activity stamp for T48** so `{room_bar, producing}` means "a *bar* was
   published recently", not "any frame". This is what turns G3 from a count into a fault
   rate. Measurement-only; same pattern as T48.
3. **W4.3 Alert the SLO, not the plumbing.** Four rules, one per gate G1-G4, each with a
   `for:` long enough to survive one coalesce tick and a unit test that is seen to fail
   (`promtool`, the audit's "a guard that has never been seen to fail is not evidence").
   Materialised at zero from boot so an absent series cannot read as health.

### W5 — Client residuals (F25 end to end, F12, F16, F26)

**Goal:** close the last "we think it's fixed" items with a measurement each.

1. **W5.1 F25 end to end:** evict-and-recreate a room on staging while a client holds a high
   `seq` watermark; confirm no `seq_gap` and no rehydrate storm. If the main `seq` is not
   epoch-qualified the way bars are, add the epoch to the `Status` frame and the FE watermark.
2. **W5.2 F12 / F16:** re-verify on `origin/dev` (listed closed, not re-read today). Two greps
   and one staging check each.
3. **W5.3 F26:** keep as-is. Cost measured at 0/24 h; the drain-before-abort change is only
   worth its risk if `rt_room_evict_discarded_inputs` ever moves. Alert on it instead.

## 5. Sequencing and why

```
W1.0 ──► W1.1 ──► W1.2 ──► (1 week of numbers) ──► W1.3 ──► W1.4
W4.1 (independent, small, stops the pager noise now)
W4.2 ──► W4.3 (gates need the per-kind stamp to be honest)
W2.1 (zero code, run alongside W1)         W2.2 (rides fix-01)
W3.1 (read first)  ──► W3.2  ──► W3.3 (after CH program decisions)
W5.1-3 (any time, each is a day)
```

W1 first because it is the only item with a measured user cost today (G1) and a measured
cause. W4.1 in parallel because it is cheap and the pager is being burned. W4.2 before W4.3
because an alert on a label that conflates two meanings is a false alert.

**What not to do first** (unchanged from the audit, still true): do not raise
`TERMINAL_MAX_ROOMS`; do not add metrics in bulk; do not touch the transport.

## 6. Decisions needed from Anand

1. **Go/no-go on W1.1 as a new Redis channel** vs. reusing `pulse:control`. New channel is
   cleaner and isolates blast radius; reuse is one fewer thing to subscribe to. Recommend new.
2. **Where W3 lives:** this plan or the ClickHouse program. Recommend the CH program owns
   W3.2-W3.3 with the gate from here; W3.1 (the read) happens here now.
3. **Execution mode:** this plan was asked for *before* doing anything. Nothing starts until
   you say which workstream. Each lands as its own PR to `dev` with the gate numbers in the
   PR body, before and after.

## 7. Open unknowns (honest list, not findings)

- Whether `plan_prewarm` is still inert at cap (F24) — grep inconclusive today.
- Whether `done` in `candle_repair_queue` with `attempts = 0` is "verified clean" or "skipped".
- Whether the registry snapshot restores 5-minute window points (the F-172 mechanism).
- Whether the main room `seq` survives evict→recreate without a client false gap (F25).
- Why G4 doubled 09-28 → 10-02 (0.18 % → 0.37 %); W2.1's deploy correlation is the first cut.

## 8. Ledger hooks

Every workstream records its findings in `FINDINGS.md` (next free ID at the bottom), every
metric in `TELEMETRY.md`, and its status line here — same turn, never later. A workstream is
**done** when its gate number in §0 has moved in production and is written next to the target.
