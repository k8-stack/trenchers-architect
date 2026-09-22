# WebSocket / Realtime Reliability and Observability Audit

**Opened:** 2026-09-21
**Status:** AUDIT COMPLETE. **REMEDIATION MERGED TO `dev` (both repos), NOT YET IN `main`.**
Not in production until `dev` is promoted. See §14, including the GitHub account deletion
that destroyed every PR record for this work.
Sections 1-6 and 13 carry production evidence and were written before any code changed.
Findings corrected *during* remediation are marked inline, because a finding that turned out to
be overstated is as important to record as one that held.
**Scope:** the whole realtime path, both repos (`solana-terminal`, `trenchers_fe`)
**Supersedes nothing.** Companion to `realtime-target-architecture-2026-09-18.md`, which
described the *delivery* redesign (Phases 0-3, now live). This document is about whether we
can *tell* when that delivery is failing a user.

---

## 0. The standard this audit is measured against

> A user should not silently miss WebSocket data, experience stale data, lose their
> subscription, or have a broken realtime connection without the system detecting it
> immediately and giving us enough evidence to diagnose exactly what happened.

Two things follow that shape every decision below.

**"Detecting it immediately" is the bar, not "the process is up."** An alert that proves
st-ws-server has a pulse is not evidence that users are receiving correct data. The realtime
program shipped in September made the pipeline cheaper and better behaved. It did not make it
self-detecting. That is this audit's job.

**Existing observability is a claim, not a fact.** Every metric, alert and dashboard named
here is verified against live production Prometheus before it is described as working. Code
that defines a metric is not evidence that the metric is emitted; a metric that is emitted is
not evidence that it is non-zero when it should be; an alert that exists is not evidence that
its expression can ever fire. Each is checked separately, and the ones that fail are listed as
loudly as the gaps.

### Why this is not a bug fix

The trigger was a single mint losing roughly a fifth of its trades from the live tape on
2026-09-21. But the interesting property of that incident is not the missing trades. It is
that **every layer reported success**:

| Layer | What it said | Truth |
|---|---|---|
| Indexer | no drop counted | trades discarded |
| Redis hop | `produced == published` exactly | nothing to publish |
| ws-server | no conflation, no eviction, no queue overflow | nothing arrived to send |
| Browser seq tracker | contiguous `seq`, no gap, no `dropped_n` | rows silently absent |
| Alerts | quiet | user losing data |

A system that can lose user-visible data while every counter reads green has an observability
defect, not a delivery defect. Fixing the one mint would leave that property intact.

**The only thing that caught it was `st-rt-canary`**, which does not trust any of the above:
it holds a real subscription like a browser and diffs what it received against the
source of truth. That is the model the rest of this work should follow.

---

## 1. Current architecture (as built, 2026-09-21)

### 1.1 The path

```
Helius LaserStream
  └─> st-indexerd
        ├─ registry (TokenState cards, f64 display values)
        ├─ terminal::interest        ← which mints someone is looking at
        ├─ terminal::prewarm         ← activates + LRU-evicts rooms, 1s tick
        └─ terminal::rooms           ← one actor per mint; coalesces on a 250ms tick
              └─ egress channel ──> Redis pub/sub ──> st-ws-server
                                                        └─ st-ws::WsManager
                                                             ├─ control lane (ping, restart)
                                                             ├─ reliable lane (facts, tape)
                                                             └─ paced state lane (100ms batches)
                                                                  └─> browser (src/lib/ws.ts)
st-botd ─┐
st-api  ─┴─> per-user Redis channels ──> st-ws-server (useq-numbered facts)
```

### 1.2 Room model

A **room** is a live actor for one mint. It receives trades, coalesces every kind on one
250 ms tick, and emits `RoomFrame`s: `Bar`, `Trades`, `Stats`, `Cohorts`, plus out-of-band
`Status` / `Refresh` control frames.

Two properties matter for this audit:

- **One contiguous `seq` per room, shared across every data kind.** `RoomFrame::seq()`
  (`crates/st-indexer/src/terminal/rooms.rs`). Control frames report 0 and sit outside the
  sequence deliberately. This is what lets a browser detect a lost frame — and it is also what
  made the paced lane dangerous (§3.2).
- **Rooms are capped and LRU-evicted.** `DEFAULT_MAX_ROOMS = 2000`
  (`crates/st-indexer/src/terminal/prewarm.rs`), `TERMINAL_MAX_ROOMS` overrides it and is
  **not set in production**. Eviction is `plan_eviction` in `rooms.rs`.

### 1.3 Delivery lanes (st-ws)

Shipped as realtime Phases 0-3, all flags ON in production since 2026-09-19 22:56 UTC:

| Lane | Carries | Conflates? |
|---|---|---|
| Control | ping, restart notice | never |
| Reliable | user facts, tape rows, transitions, room data | never (except slow-client overflow) |
| Paced state | prices, token stats, scalars, balances, bot watch cards, allow-listed pulse kinds | yes, keep-latest per key, 100 ms batches |

`is_paceable` (`crates/st-ws/src/manager.rs`) is the boundary. As of st#2537 **no `BK_ROOM`
key is paceable** — see §3.2 for why that had to change.

### 1.4 Integrity mechanisms already in place

| Mechanism | Detects | Blind to |
|---|---|---|
| Room `seq` + `dropped_n` | a frame lost between room and browser | a trade that never entered a frame |
| Per-user `useq` ring (256) + replay/resync | a user fact lost or reordered across reconnect | display telemetry (not numbered) |
| `rt_events_total` per hop | loss between hops | loss *before* the first hop |
| Client telemetry (`rt_client_anomalies_total`) | what the browser noticed | what the browser cannot notice — **and biased low in the worst sessions, §4.3** |
| **`st-rt-canary` tape oracle** | **trades the source has that the live tape never delivered** | mints it does not watch — **and currently cannot separate real loss from a frozen ledger, §3.1a** |

**The pattern is visible in the right-hand column.** Every mechanism except the canary
validates the pipeline against *itself*. Only the canary validates it against the source of
truth, which is exactly why it was the only thing that saw the 2026-09-21 loss.

**And the audit found that both of the two mechanisms we actually trusted are compromised.**
Client telemetry deletes anomalies first when a report overflows and loses them permanently
(§4.3). The canary's oracle compares against an HTTP surface that serves frozen rows for
evicted rooms (§3.1a). Neither is worthless — they agreed with each other on the st#2537 fix,
which is real corroboration — but neither is the independent ground truth it was taken to be.
Restoring that independence is a first-class goal of this work, not a footnote.

---

## 2. Production evidence, 2026-09-21

Deploy at 13:22 UTC, image `81ab6199e`, carrying st#2537 (room data off the paced lane) and
st#2493 (`BOTS_PRESENCE_GATE`). Verified live, not inferred from the merge.

### 2.1 What the realtime program delivered (33h baseline, 09-19 → 09-21)

| | before | after |
|---|---|---|
| bytes per session | 120-200 KB/s | 63-135 KB/s |
| events per session | 55-154/s | 26-99/s |
| ws memory per pod | 67 MB | 52 MB |
| structural frames evicted from slow sessions | bursts of 103-215/s | 0 |
| session ends per 24h | ~2,169 | ~1,397 |
| `protocol_error` ends per 24h | 918 | 35 |

### 2.2 After st#2537 + st#2493

| | before | after |
|---|---|---|
| room `seq_gap` anomalies | ~22,267/day | 0 |
| tape rehydrates | ~99 per 20 min | 5.2 per 20 min |
| `room_trades` conflated drops | 727/day | 0 |
| presence gate suppression | n/a (gate off) | 72% of display telemetry |
| messages per session | 46-61 | 46-47 |

Client telemetry was confirmed flowing throughout (391 reports accepted per 20 min), so the
zeros are real rather than silence.

### 2.3 Gotchas worth writing down

- **The presence gate fails OPEN for ~10 minutes after any ws deploy.** Dead pods' leases sit
  in `rt:presence:ws_pods` until the `PRESENCE_POD_GRACE` (10 min) sweep, and
  `PresenceView::authoritative()` requires `stale_pods == 0`. Until then every decision is
  `published_unknown`. This is designed, not broken. Do not diagnose the gate before T+10 min.
- **`increase()` across a pod restart lies.** `ws_useq_burned_total` read 23 over 20 minutes
  while the series did not exist at all on the new pods. Confirm any suspicious counter with an
  instant query before calling it a regression.
- **`sum()` without a namespace filter includes staging.** `rt_rooms_active` appeared to be
  4000 (= 2× the cap) purely because the staging indexer also reports.

---

## 3. Root cause analysis

### 3.1 The current bug — silent room-tape loss

**Symptom.** `RealtimeCanaryTapeLoss` firing. Over a 20-minute window the canary checked
26,009 rows and found 102 missing (0.39% overall, ~20% of one mint's trades). Every warning
named a single mint. Burst began 14:27 UTC, decayed by 14:49.

**Ruled out, with evidence:**

| Hypothesis | Evidence against |
|---|---|
| Room mailbox overflow (`ROOM_INPUT_CAP` 1024) | `rt_events_dropped_total{reason="mailbox_full"}` = 0 over 2h, and **both** `route` and `route_or_activate` do count it. Mint only does 2-39 trades/**minute**. |
| Frame row cap (25 rows / 250 ms) | same volume argument; would also set `dropped_n`, which stayed 0 |
| Egress overflow | `reason="egress_full"` = 0 over 2h |
| Backfill artifact (healer rows in the source the live wire never carried) | every row's `ingest_time - block_time` is 1-2 s; `countIf(lag > 20s)` = 0 across 100 min. The trades were genuinely live. |
| Caused by st#2537 | zero missing rows for the first 65 minutes after the deploy; loss began at 14:27 |

**Root cause — the ingest interest gate, one level above where I first looked.**

`crates/st-indexer/src/bin/st-indexerd.rs:5916` (LaserStream) and `:1012` (PumpSwap):

```rust
let viewing = interest::global().is_viewing(&mint_str);
let has_room = rooms.contains(&mint_str);
if viewing || has_room || stamping_own_fill {
    // ... the entire room + terminal_trade emit lives in here
}
```

When that condition is false the trade is discarded with **no metric, no log, and no drop
reason that could even express it** — `RT_DROP_REASON_LABELS`
(`crates/st-common/src/metrics_realtime.rs:140-170`) has no `not_viewed` / `no_room` variant.

**This is why the hop metrics looked perfect.** `produced` is recorded *inside* the gate. Every
counter in the pipeline begins after the largest loss surface in it, so `produced == published`
exactly (verified in production over 2h, for every room event type) while saying nothing at all
about what never entered.

**Correction to my earlier hypothesis.** I first named `RoomManager::route`'s silent
`None => false` (`crates/st-indexer/src/terminal/rooms.rs:1830`) as the prime suspect. It *is* a
genuine unmetered drop and should be counted — but it is **narrower than I claimed**. The caller
only reaches `route()` in the `else` of `if viewing { route_or_activate } else { route }`, so
`None` requires `has_room` to be true at the check and false a few lines later: an eviction that
landed in between, or the `stamping_own_fill` path. It is a race, not the main path. The main
path is the gate above it.

**Why the gate opens under a live viewer.** Confirmed, three independent reasons:

1. **A `subscribe_room` never reaches the indexer.** There is no control channel from
   st-ws-server to `RoomManager`; `ClientMessage::SubscribeRoom` (`manager.rs:3633-3653`) fires
   no cross-process hook. `terminal::interest` is written **only** by st-indexerd's own HTTP
   handlers (candles, status, open, holders, top-traders, snapshot), with
   `INTEREST_TTL_SECS = 600`. Interest is therefore a side effect of *asking for candles*, never
   of *subscribing to a room*. A tab holding a live socket that stops issuing HTTP requests for
   ten minutes silently falls out of the protected set.
2. **The `viewers` refcount is dead.** `RoomManager::subscribe`/`unsubscribe` have **no
   production callers anywhere in the workspace** — st-ws-server has no path to a `RoomManager`
   at all. So `plan_eviction`'s `c.viewers == 0` filter (`rooms.rs:789`) is a tautology and the
   documented guarantee "NEVER evicts a room with viewers" (`:775-776`) **does not exist**. Two
   other doc comments (`:1504-1509`, `:1684-1690`) reason from that false premise.
3. **Rooms are permanently at the cap.** `rt_rooms_active` = exactly 2000, and
   `route_or_activate` (`rooms.rs:1847`) creates rooms with **no cap check**, so overflow is
   constant. In production, interest ≈ 100 mints and the visible set is at most 600, leaving
   **~1300 of 2000 rooms as unprotected LRU fodder at any moment.** The protected set is not the
   constraint — the interest TTL is.

**The failure chain, corrected:** the tab stops making HTTP calls → interest lapses after 600 s
→ the room becomes unprotected and is LRU-evicted under constant cap pressure → the next trade
hits the gate with `viewing = false` and `has_room = false` → **discarded before the first
counter** → no frame is emitted, so `seq` never advances, no gap appears, and the browser never
rehydrates → the user silently stops seeing trades on a socket that looks perfectly healthy.

**Status: mechanism CONFIRMED by code and production evidence; attribution of the specific
2026-09-21 loss still needs the counter to prove it.** Every element of the chain is verified —
the gate is uncounted, interest is HTTP-only with a 600 s TTL, the refcount is dead, the cap is
saturated. What is not yet proven is that this particular mint took this particular path, and
that cannot be proven retroactively *because there is no metric* — which is the finding.

### 3.1a A second, independent silent corruption found while confirming the above

**`room_ledger::remove` is dead code, so the API serves frozen tape for evicted rooms as if it
were live.** `RoomHandle`'s `Drop` calls `task.abort()` (`rooms.rs:1473-1477`), cancelling the
actor *before* the post-loop cleanup at `rooms.rs:1633` — the only `room_ledger::remove` call —
can ever run. Consequences, all silent:

- `traders_global()` / `tape_global()` (`room_ledger.rs:36-45`) have **no cap and no sweep**.
- `GET /terminal/{mint}/trades` returns early on `if ram.len() >= limit` (`http_server.rs:2222`)
  and **never consults ClickHouse**. For a token whose room was evicted, it returns the tape
  frozen at eviction time, presented as the newest trades. Same for `/snapshot` first paint.

**This one bites the audit itself.** The canary's oracle diffs the live tape against this same
HTTP surface. A stale-but-larger REST answer and a genuinely-lossy live tape produce the same
`missing` verdict, so **`RealtimeCanaryTapeLoss` cannot currently distinguish real delivery loss
from a frozen ledger.** Fixing I-7 is a prerequisite for trusting the oracle.

### 3.2 The prior bug, for the pattern (fixed, st#2537)

Room `bar`/`stats`/`cohorts` were paced and conflated while `trades` was not. Because all
kinds share one `seq`, every superseded state frame left a hole the browser read as *tape*
loss: ~22,267 false `seq_gap` verdicts and 35× the rehydrates per day, with zero real loss.

**The lesson generalises:** anything sharing a client-checked sequence with tape must ride the
tape's lane. More broadly — a correctness signal (`seq`) was silently coupled to an unrelated
performance decision (pacing). Look for other such couplings.

---

## 4. Failure modes discovered so far

### 4.1 Backend

All citations verified against `origin/main` @ `81ab6199e`.

| # | Failure mode | Severity | Where |
|---|---|---|---|
| **F1** | **The ingest interest gate discards a trade before any counter exists**, with no drop reason that could even express it. The pipeline's first metric sits *after* its largest loss surface. | **CRITICAL** | `st-indexerd.rs:5916`, `:1012`; labels at `metrics_realtime.rs:140-170` |
| **F2** | **`viewers` refcount is dead** — `RoomManager::subscribe`/`unsubscribe` have no production callers. `plan_eviction`'s `c.viewers == 0` is a tautology; the documented "NEVER evicts a room with viewers" guarantee does not exist, and two other doc comments reason from it. | **CRITICAL** | `rooms.rs:789`, `:775-776`, `:1504-1509`, `:1684-1690` |
| **F1b** | **A `subscribe_room` never reaches the indexer.** No control channel exists. `interest` is written only by st-indexerd HTTP handlers, TTL 600 s — so interest tracks *asking for candles*, not *subscribing*. | **CRITICAL** | `manager.rs:3633-3653`; `interest.rs:19,23`; writers in `http_server.rs` |
| **F22** | **`room_ledger::remove` is unreachable** (`Drop` aborts the actor before the post-loop cleanup), so the ledger never shrinks and `/terminal/{mint}/trades` returns the tape **frozen at eviction time, skipping ClickHouse entirely**. Also makes the canary oracle ambiguous (§3.1a). | **CRITICAL** | `rooms.rs:1473-1477`, `:1631-1633`; `http_server.rs:2222` |
| **F23** | 92.5% of received room frames are never sent to anyone (2h prod: 676,320 received vs 50,438 sent) and no counter distinguished "nobody subscribed" from "routing failed". **CORRECTED 2026-09-21 during remediation: `room:events` is a FAN-OUT channel — every ws pod receives every room frame — so most of this gap is STRUCTURAL, not loss.** The severity was overstated when first reported. The fix is still worth it: `ws_room_frame_route_total{outcome}` now separates the benign bulk (`no_subscriber`, `no_session`) from the genuine fault case (`encode_skipped`), so the number becomes provable instead of alarming. | MEDIUM — was mis-ranked HIGH | `ws-server/redis_bridge.rs:1308-1321`; fixed in st#2572 |
| **F24** | **Pre-warm is inert in production.** `plan_prewarm` returns empty once at cap; Loki shows `activated=0` on every tick since 13:44. A newly trending board token never gets a warm room — the module's entire purpose is unmet. | **HIGH** | `rooms.rs:750-752`; prod logs |
| **F25** | **Room `seq` is not epoch-qualified.** Eviction+recreation or a restart rewinds `seq` to 1 while the browser holds a high watermark. Structural root of the false-gap class. | **HIGH** | `rooms.rs:1398-1401` |
| **F26** | **Eviction aborts the actor mid-flight**: up to 1024 queued inputs plus the current coalesce window vanish, uncounted. | **HIGH** | `rooms.rs:1473-1477`, `:1887-1889` |
| **F27** | **Reaped sessions leak `token_sub_hook` refcounts.** `reap_dead_clients` omits the unsubscribe loop that both other removal paths perform — so every 90 s-reaped tab permanently leaks a refcount per mint. | **HIGH** | `manager.rs:5028-5048` vs `:3252-3254`, `:3533-3535` |
| **F28** | **Lock poisoning silently blinds a session forever.** `default_pulse_set()` yields an **empty** set on poisoning, so every default-viewport session stops receiving all trade/price frames permanently while socket, pings and structural frames stay healthy. | **HIGH** | `manager.rs:2400-2405`, `:4832` |
| **F29** | **A malformed client message is dropped at `debug!`** — invisible at prod log levels. Symptom: "user opens a token and nothing updates" on a healthy-looking socket. Inbound binary control frames are discarded silently too. | **HIGH** | `ws_route.rs:1670`, `:1683` |
| **F30** | **Reconnect gaps are not counted**: `RoomSeqTracker` is declared *inside* the reconnect scope, so after every Redis reconnect the first frame of every room classifies as `ok` and the gap the reconnect just caused is invisible. | **HIGH** | `ws-server/redis_bridge.rs:1246-1248` |
| **F31** | **Twelve unobserved spawns**, including the entire fan-out event loop. A panic leaves `CORE_ATTACHED` true, so **`/ready` answers 200 while the pod serves nothing.** | **HIGH** | `ws-server/redis_bridge.rs` ×12, `main.rs:384-386` |
| **F32** | Broadcast `Lagged(n)` is repaired only with a pulse `resync`; the same window destroys user-scoped `Reliable` facts and **no `user_resync` fires**. | **HIGH** | `manager.rs:5106-5122` |
| **F33** | Burst overflow (200 rows / 250 ms) has **no server-side counter** — you cannot tell from Prometheus that a token ever exceeded the ceiling. | MEDIUM | `rooms.rs:1351` |
| **F34** | Eleven subscribe/unsubscribe ACKs are `let _ = try_send` on the data queue, including the `MAX_ROOMS_PER_SESSION` **rejection** — the client believes a refused subscribe succeeded. | MEDIUM | `manager.rs:3585-3728`, esp. `:3644` |
| **F35** | botd: drain/worker/probe tasks unsupervised. If the **drain** dies, every bot event is dropped with no metric, because both counters are emitted by the task that died. | MEDIUM | `events.rs:959`, `:907`, `:418-421` |
| **F36** | `skipped_no_user` drops the only channel a browser reads while still recording `published ok` on the series operators alert on. | MEDIUM | `events.rs:813-836`, `:1299-1301` |
| F37 | `interest` silently refuses a new mint at `MAX_TRACKED` 4096 (latent; prod ~105). | LOW | `interest.rs:50-55` |
| F38 | `bot_publish_total{channel="critical"}` hard-codes `service="botd"`, misattributing st-api publishes. One-character fix. | LOW | `events.rs:732-736` |
| F3 | Rooms pinned at the 2000 cap with no headroom alert | MEDIUM | `prewarm.rs:23` |
| F4 | Room state frames paced while sharing the tape `seq` | HIGH | **FIXED** st#2537 |
| F5 | Presence gate fails open ~10 min post-deploy | LOW — by design | documented §2.3 |
| F6 | No per-session message-rate histogram; the Phase 2 gate is a fleet average | MEDIUM | open |
| F7 | `ws_discover_form_total{form="full"}` counts hidden sessions whose frame is then suppressed | MEDIUM — misleading | open |

F7 is a good example of the audit's premise: the metric exists, is emitted, is non-zero, and
is *wrong for the question anyone actually asks of it*.

**Instrumented well, and worth saying so.** `fanout/room_bridge.rs` counts every arm
(`encode_failed`, `fenced`, `lock_vacant`, `publish_failed`) and gauges egress depth;
`fanout/redis_bridge.rs` counts `lagged`, `quality_floor`, `encode_failed` and the fence arms;
`terminal/resync.rs` counts its own `egress_full`. The bridge hop is genuinely lossless in
production and the metrics prove it. The gaps are at the **entry** to the pipeline and at the
**exit** to sessions, not in the middle.

### 4.2 Frontend (`trenchers_fe`, audited 2026-09-21, all citations verified)

| # | Failure mode | Severity | Where |
|---|---|---|---|
| **F8** | **`splitBatch` returns `[]` for a truncated batch, an over-long length, or an unknown tag; the caller iterates an empty array. The ENTIRE batch is lost with no counter, no anomaly, no warn.** `VITE_WS_PACED` is ON in production, so *every* message is a batch. | **CRITICAL** | `src/lib/ws-frame.ts:118,122,125` + `src/lib/ws.ts:2300-2304` |
| **F9** | **`onmessage` has no try/catch and `handleFrameData` does not honour its documented "never throws" contract.** A malformed event (`dispatchEvent` with null `data`) or a room frame whose `rows` is not iterable throws, aborting the loop — **every remaining frame in that batch is dropped.** | **CRITICAL** | `ws.ts:2284-2305`, `:2486`, `:2016`; `asRoomFrame` validates the tag only, `terminal-room.ts:326-330` |
| **F10** | **Telemetry trimming deletes the failure evidence first.** Over 12 KiB, `trimReport` drops `latency`, `longtasks`, `worst_tokens`, `events`, then **`anomalies`, `stalls`**. Counters are drained *before* the POST and never re-queued, so a rejected or trimmed report loses its data permanently. | **HIGH** | `realtime-telemetry.ts:940-956`, `:884`, `:888`; `reporter.ts:264` |
| **F11** | **Client telemetry rate limit is per IP (4/min) but the budget is per tab (3/min).** Two tabs, or any NAT (office, mobile carrier, VPN), guarantees rejections. Explains the non-zero `rt_client_reports_total{outcome="rejected_rate"}` in production. | **HIGH** | `realtime-telemetry-reporter.ts:7,34,36` |
| **F12** | **Account change replays the previous account's subscription sets.** `wsClient` is not a participant in `session-reset.ts`. Rooms, wallets, mints, pulse and Discover boards are replayed verbatim onto the new account's socket. Only the useq cursor is correctly session-scoped. | **HIGH** | `ws.ts:2231-2281`; `ws-useq.ts:64-68` is the one correct case |
| **F13** | **Staleness cannot distinguish "quiet" from "dead".** `feedLastUpdateAt` is a **six-key global map**, never per-mint. A dead room for mint X reads healthy while any other mint in the `trades` category ticks; a genuinely illiquid token reads stale. | **HIGH** | `ws.ts:1323`, `use-ws-feed-staleness.ts:40-48` |
| F14 | A user-fact `useq` **gap** is accepted silently and the cursor jumps; gap detection is delegated entirely to the server. No client anomaly exists for the user lane. | MEDIUM | `ws-useq.ts:75-81` |
| F15 | `subscribed` / `unsubscribed` / `snapshot_required` and any future frame type fall off the end of `handleFrameData` uncounted. **The client never confirms a subscription was accepted**, so a silently-dropped `subscribe_room` is indistinguishable from a quiet token. | MEDIUM | `ws.ts:2479-2487` |
| F16 | A guest socket never replays price or wallet subscriptions; they are retained locally but dead for the whole guest session, with no signal. | MEDIUM | `ws.ts:2237-2245` |
| F17 | A failed rehydrate is reported once and **never retried** (`refetchInterval: false`). One failure = a permanently short tape until remount or the next gap. A rehydrate dropped as `dropped_inflight` is likewise never re-armed. | MEDIUM | `query-client.ts:767,779-781`, `:738-741`; `use-trades.ts:98` |
| F18 | Two room tape rows with an **empty** signature in the same second collide on the synthetic key `room-${ts}` and the second is deduped away — a real trade vanishes. | MEDIUM | `room-tape.ts:25` + `terminal-trade.ts:329` |
| F19 | `decode_failed` is emitted under a single `"other"` label for inflate, msgpack, JSON and unknown-room-kind failures alike. A **new backend room kind reads as a decode failure.** | LOW — misleading | `ws-frame.ts:71-73`, `terminal-room.ts:335` |
| F20 | Rehydrates for the `discover`, `trades` and `portfolio` query prefixes map to `null` and are never reported; the declared `candles` stream has no key mapping and can never be emitted. | LOW | `realtime-telemetry-labels.ts:395-402`, `global-refresh.ts:45-64` |
| F21 | The `user` stall stream is defined but `checkStalls` discards `opts.userActive`, so it can never fire. | LOW — dead metric | `realtime-telemetry.ts:786-789` |

### 4.3 What F10 + F11 do to this audit's own evidence

**This is the most important consequence of the frontend audit and it is uncomfortable.**

Section 2.2 reports `seq_gap` anomalies at zero after st#2537, and §2.1 reports client
telemetry "confirmed flowing". Both readings come from `rt_client_anomalies_total`, which is
fed by exactly the reporting path F10 and F11 describe:

- a session busy enough to overflow 12 KiB has its **`anomalies` and `stalls` deleted first**;
- a rejected report's counters were already drained and are **lost, not retried**;
- the rate limit is per IP while the budget is per tab, so **any NAT or multi-tab user is
  systematically under-reported**.

So the true statement is narrower than the one in §2.2: *among sessions whose reports fit and
were accepted, anomalies fell to zero.* The canary corroborates it independently — it saw zero
anomalies of all four kinds over the same window and is not subject to either limit — which is
why the conclusion still stands. But **client anomaly counters are biased low precisely in the
worst sessions**, and no current metric exposes that bias.

`rt_client_reports_total{outcome="rejected_rate"}` is the only visible edge of it, and it was
917 over 24h. That number should be treated as a lower bound on lost client evidence, not as a
tidy rate-limiter statistic.

**This is the audit's premise proving itself twice over:** the observability that told us the
system was healthy has its own silent-loss path, and it drops the failure signal first.

---

## 5. Existing observability — audited against live production

Every claim in this section was checked with a PromQL query against `franktrench-production`
at `origin/main` = `81ab6199e`, which is the image actually running. **136 metric families are
defined; 121 are present in production; 116 are non-zero.**

Two corrections to what this document said earlier:

- **There are 32 realtime alert rules, not 18.** `trenchers.realtime.events` has 18 (from
  `realtime-events-alerts.yaml`); a second group, `trenchers.realtime.rev5`, has 14 more inside
  `monitoring-alerts.yaml`. **The second group contains the worst breakage**, and it was missed
  because nobody was looking at that file.
- **There are two dashboards, not one** (`realtime-events`, 38 panels; `realtime-rev5`, 84
  panels), and both are applied **by hand, not by CI**.

### 5.1 The structural defect behind most of the breakage

**Error and drop counters are not materialized at zero; success counters are.**

`rt_events_total` is fully materialized (240 series across four hops) and `ws_session_end_total`
materializes all 12 `cause` values including the zeros. **Every error/drop counter in the set
does not.** Because this codebase creates most counters lazily, a rare-event counter that has
not fired since the last deploy **has no series at all — indistinguishable from deleted
instrumentation.**

Three consequences, all observed:

1. Dashboards show "No data" where the truth is "zero".
2. Ratio alerts with an unmaterialized numerator **never evaluate at all** (a vector/vector
   division with an absent left side returns no samples — it does not return 0).
3. An operator cannot tell a healthy zero from removed instrumentation, which is exactly the
   confusion this audit exists to remove.

This is the single highest-leverage fix in the document, and it is one helper call at startup.

### 5.2 Alerts that can never fire

> **CORRECTED 2026-09-22, and this is the audit's own biggest mistake.**
> **Four of the seven alerts below CAN fire.** The audit read *"absent in
> Prometheus right now"* as *"no code path exists"* — which is exactly backwards
> for an error counter. `prometheus-rs` creates a labelled series on its FIRST
> INCREMENT, so an absent error series means *it has never fired*, which is the
> intended state, not broken instrumentation. The audit made the very error it
> was written to expose: treating the absence of a signal as evidence, without
> checking the code.
>
> | Alert | What verification found | Verdict |
> |---|---|---|
> | `RealtimeFactPersistFailures` | **THREE call sites, not zero** (`st-api/src/order_executor.rs:147`, `botd_control.rs:104` and `:711`). Production carried `persist/ok` and `publish/ok` within 48h; only `outcome="failed"` has never incremented | **KEPT — the claim below is wrong** |
> | `RealtimeTickGapsPersistent` | `tick_gap` is emitted at `pulse_relay.rs:760` | KEPT |
> | `RealtimeRecoveryFailures` | `catchup_not_servable` is emitted at `pulse_route.rs:679` | KEPT |
> | `RealtimeBotDropRateElevated` | an absent numerator means *no drops*, which is the correct non-fire; the series existed within 14d | KEPT |
> | `RealtimeSnapshotMismatch` (relay half) | live call sites at `pulse_relay.rs:1455`/`:1462` | KEPT |
>
> **In the end, zero alert rules were removed.** The real damage was on the
> dashboards, where a panel over a never-fired counter renders identically to
> deleted instrumentation — and one tile was genuinely broken: *"4 Snapshot
> mismatches (10m)"*, the single tile for the invariant Rev 5 exists to hold,
> computed `A + B` with `B` absent, which returns no samples, so it rendered
> blank instead of showing the indexer half's real zero.
>
> The remediation agent then made the SAME error itself — proposing to delete
> the `subscribe_error` browser branch as dead, when `trenchers_fe/src/lib/ws.ts`
> emits it — and Greptile caught that too. Nine of these series were mistaken
> for dead instrumentation at least once during this work, **including by the
> audit**. `ALERTS.md` now carries the rule that saves the next person: grep
> `crates/` and `trenchers_fe/src/lib/` for a call site BEFORE concluding a
> metric is dead.



| Alert | Group | Why |
|---|---|---|
| **`RealtimeFactPersistFailures`** — severity **critical**, `for: 10m` | rev5 | Watches `st_api_order_fact_steps_total{step="persist",outcome="failed"}`. That family is defined at `metrics_rev5.rs:870` and has **zero call sites anywhere in the repository.** A critical alert on order-fact persistence has never been capable of firing. |
| `RealtimeBotDropRateElevated` | rev5 | Ratio whose numerator `botd_events_dropped_total` is absent, so the division yields no samples. |
| `RealtimeWsHeartbeatStarved` | events | `ws_ping_send_failed_total` has not existed since 2026-09-19. Verified live: no data. |
| `RealtimeTickGapsPersistent` | rev5 | Selects `outcome="tick_gap"`; live values are `adopted`, `snapshot_verified`, `tick_applied`, `waiting`, `keepalive`. Valid label, never emitted. |
| `RealtimeRecoveryFailures` | rev5 | Selects `event="catchup_not_servable"`; live values are `catchup_started`, `catchup_ticks`, `marked_behind`. |
| `RealtimeSubscribeFailures` (2nd branch) | events | Selects browser `event="subscribe_error"`, which the client never emits. The canary branch does work. |
| `RealtimeSnapshotMismatch` | rev5 | Half dead — its `ws_pulse_snapshot_mismatch_total` branch is absent for 14 days; the `or` branch keeps it alive. |

`RealtimeEventsDropped` deserves its own note: it excludes `reason!~"conflated|quality_floor"`,
and **those are the only two reasons that have ever appeared in production.** The intent is
right — "tell me when a new kind of loss starts" — but it has never been exercised, and after
the F1 fix in §13 it becomes the alert that catches the ingest gate.

### 5.3 Metrics that look like coverage and are not

| Metric | State | Why it matters |
|---|---|---|
| `rt_room_egress_depth` | present, **pinned at 0 forever** | The *only* backpressure-depth gauge for the indexer→room bridge. `RealtimeRoomEgressBacklog` (threshold 2000) is structurally inert, and because the gauge has never been non-zero **nobody knows whether it is even wired to the real queue.** |
| `ws_pulse_sessions_behind` | always 0 | Feeds `RealtimeClientsBehindRising`, which also needs `ws_pulse_sessions > 10` while production has 3. Two independent reasons it cannot fire. |
| `ws_user_fact_delivery_seconds` | absent, **zero call sites** | Genuinely dead. A dashboard panel plots it permanently empty. |
| `ws_bot_user_hook_dropped_total` | present, always 0 | Dashboard panel plots a flat line. |
| `ws_room_seq_gap_total` | absent 14 days | Real call site; see §5.4 for why its zero is not reassuring. |

Six dashboard panels are dead and four are permanently flat.

### 5.4 The finding that most changes this document's earlier conclusions

*(Re-measured 2026-09-22: 7,115 unsequenced against 5,905,002 ok — 0.12%. The
finding holds and now has an alert, `RealtimeRoomFramesUnsequenced`.)*

**`ws_room_frames_total{verdict="unsequenced"} = 6,608`** against `ok = 4,906,002` — 0.13% of
room frames carry **no sequence number at all**, and nothing alerts on it.

Unsequenced frames bypass the seq/gap contract entirely. That is also why `ws_room_seq_gap_total`
has been absent for 14 days and `ws_room_resync_total{reason="seq_gap"}` is 0.

So §2.2's headline — room `seq_gap` anomalies fell to zero — needs its third and final caveat:

> **Zero sequence gaps is not evidence of a healthy sequence contract while 6,608 frames
> carried no sequence to check.**

The st#2537 fix is still real: the 22,267/day figure fell to 0, the canary independently agrees,
and the conflation counters moved exactly as predicted. But "no gaps detected" is now known to
rest on three separate blind spots — client reports biased low in the worst sessions (§4.3), a
canary oracle that cannot distinguish loss from a frozen ledger (§3.1a), and 0.13% of frames
exempt from checking altogether. **Each was invisible until it was specifically looked for.**

### 5.5 Live production signals no alert is catching

1. **Canary tape loss is ongoing**: `missing = 302` against `checked = 181,108` over 3.8 h
   (0.17%). `RealtimeCanaryTapeLoss` uses `increase[30m] > 0`, so it flaps in and out instead of
   surfacing a rate. **The most concrete user-visible-loss evidence in the dataset is being lost
   to alert design.**
2. **Rooms at 100% of capacity for at least 7 days**, across all 11 indexer pod generations,
   with no alert. The cap is a hardcoded constant and is **not exported as a metric**, so
   "percent of capacity" cannot even be expressed in PromQL.
3. **Users are 37× slower than the canary** (client p95 180 ms vs 4.8 ms).
   *(Re-measured 2026-09-22 under real load: browser p95 447 ms vs canary
   4.8 ms — **93×**. The floor was lowered to 0.25 s and the alert now fires.)*
   `RealtimeUsersSlowerThanCanary` has a 3× ratio threshold and is held back *only* by its
   absolute `> 0.5 s` floor.
4. **`RealtimeWsSessionsDyingAbnormally` is one bad hour from paging**: the `io_error` share is
   0.417 against a 0.5 threshold.

### 5.6 What is genuinely good, and worth protecting

The latency instrumentation is the strongest part of the system: a seven-hop ladder from
`produced` through `ws_sent` into `client_received` / `client_applied` / `client_rendered`, plus
`rt_client_delivery_class_total` deliberately added as a compact cross-tab instead of widening
an already-3,000-series histogram. Someone thought carefully about cardinality here.
`ws_session_end_total` with all 12 causes materialized is the **reference pattern** the fix in
§5.1 should copy. Total realtime footprint is ~10k series — not a cardinality problem.

### 5.7 Corrections to prior operational knowledge

- **`io_error` and `protocol_error` have swapped.** An older note held that `io_error` was stuck
  at 0 and `protocol_error` was the real bucket. In production now `protocol_error` is 0 and
  `io_error` carries the traffic. Anything reasoning from the old note is wrong.
- **Staging exports zero realtime series** to this Prometheus, so namespace filters are belt and
  braces rather than load-bearing — except for `rt_rooms_active`, where the staging *indexer*
  does report and produced a confidently wrong reading earlier in this investigation.

### 5.8 Coverage gaps, ranked

1. **Room lifecycle — nothing at all.** No room-created, room-evicted, or eviction-reason
   metric exists anywhere in the codebase, while rooms sit permanently at their cap.
2. **Subscription lifecycle — nothing at all.** No subscribe/unsubscribe counter, no duplicate
   detection, no per-room subscriber count, no restore-after-reconnect signal. "Subscribe"
   exists only as a message-kind string, never as a metric.
3. **No `room_missing` drop reason** in `RT_DROP_REASON_LABELS` — the label needed to express
   F1 does not exist.
4. **Backpressure depth is instrumented but unproven** — the one gauge is permanently 0.

---

## 6. Silent-failure map — summary

The complete cited map is §4.1 (backend, 38 modes) and §4.2 (frontend, 14 modes). The shape of
it is worth stating on its own, because it is not what anyone expected going in:

**The middle of the pipeline is well built.** The Redis bridges count every arm — encode
failures, fence rejections, vacant locks, publish failures, lag — and gauge their own egress
depth. Production confirms it: `produced == published` exactly, for every room event type, over
two hours. Whoever instrumented `fanout/room_bridge.rs` and `st-ws-server`'s publish path did
the job properly.

**The losses are at the two ends, and at the observability layer itself.**

| Boundary | What is uncounted |
|---|---|
| **Entry** (ingest gate, §3.1) | trades discarded before the first counter exists, with no label that could name the loss |
| **Exit** (§4.1 F23) | frames reaching no session were indistinguishable from routing failures — though the bulk of that gap turned out to be the fan-out design, not loss (see F23) |
| **Browser** (§4.2 F8, F9) | a whole batch lost on a malformed frame or an uncaught throw, with no telemetry at all |
| **The telemetry itself** (§4.3, §5.1-5.4) | anomalies deleted first under size pressure, error counters that do not exist until they fire, 0.13% of frames exempt from sequence checking, a critical alert watching a metric with no call sites |

That last row is the audit's central result. **The observability layer has the same silent-loss
disease as the pipeline it watches**, and it drops the failure signal preferentially.

## 7-12. Not started

| § | Section | Depends on |
|---|---|---|
| 7 | New observability, each metric tied to a named operational question | §13 steps 1-3 |
| 8 | Reconnect/recovery audit under real conditions (network loss, restart, deploy, sleep/wake, Redis failure) | §13 step 5 |
| 9 | Capacity and backpressure under load | §13 step 1 (the depth gauge is unvalidated) |
| 10 | Alerts rewritten around user impact | §5.2 fixes |
| 11 | Dashboards and single-incident correlation | §7 |
| 12 | Failure-mode tests, then production validation with evidence | all of the above |

---

## 13. Recommended order of work

Ranked by evidence gained per unit of risk. The first three are observability only and change
no delivery behaviour.

**0. Materialize every error and drop counter at zero at startup (§5.1).** One helper call in
`st-ws-server/src/main.rs` and `st-botd`'s startup, copying the pattern
`ws_session_end_total` already uses for its 12 causes. This is listed as step 0 because it is
the cheapest change in the document and it is a **prerequisite for trusting anything else**:
until it lands, every counter added below is invisible until the moment it first fires, and
"no data" stays indistinguishable from "no instrumentation". It alone un-breaks two alerts and
turns roughly ten permanently-empty dashboard panels into honest zeros.

**0b. Delete or implement `st_api_order_fact_steps_total` (§5.2).** A `severity: critical`
alert has been watching a metric with zero call sites. Either wire it up or delete the alert;
leaving a critical alert that cannot fire is worse than having no alert, because it reads as
coverage.

**1. Count the ingest gate (F1).** Add a `not_viewed` / `no_room` reason to
`RT_DROP_REASON_LABELS` and record a drop in the `else` of the gate at `st-indexerd.rs:5916`
and `:1012`, and in `route`'s `None` arm (`rooms.rs:1830`). This is the single highest-value
change in the document: it puts a counter in front of the pipeline's largest loss surface,
where today there is not even a label that could describe the loss. It converts §3.1 from a
confirmed *mechanism* into a measured *attribution*, in minutes.

**2. Count the exit (F23).** 92.5% of received room frames reach no session and nothing says
why. Separate "no session subscribed" from "routing failed" at
`ws-server/redis_bridge.rs:1308-1321`. Until this is split, that number is either completely
benign or a major delivery fault and **we cannot tell which** — which makes it the second most
valuable counter in the system.

**3. Make rejected input loud (F29).** Promote the malformed-`ClientMessage` `debug!` at
`ws_route.rs:1670` to a counter plus `warn!`. Cheapest fix with the highest
"user sees nothing on a healthy socket" payoff.

**4. Fix the frozen ledger (F22) — prerequisite for trusting the canary.** Call
`room_ledger::remove` from `deactivate` before the handle drops, or drain-then-abort instead of
abort-on-drop. Until this lands, `RealtimeCanaryTapeLoss` cannot distinguish real delivery loss
from a stale REST answer, so the one oracle we have is ambiguous.

**5. Fix the client batch holes (F8, F9).** Wrap `onmessage` in try/catch and count a
`batch_decode_failed` when `splitBatch` returns empty. Two small changes that close the largest
silent-loss path on the browser side, where paced batching means one bad batch costs many
frames.

**6. Then, and only then, the structural fixes.** Make a WS room subscription actually reach
the indexer (or stop pretending pre-warm covers viewers, F1b/F24); epoch-qualify the room `seq`
(F25); restore the `viewers` refcount or delete it and its false guarantees (F2); add the
missing unsubscribe loop to the reap path (F27); add panic observers so `/ready` cannot lie
(F31).

### What not to do first

**Do not raise `TERMINAL_MAX_ROOMS`.** It is the obvious-looking fix and it is the wrong first
move: it would mask the symptom, leave the dead refcount and the uncounted gate in place, and
destroy the evidence needed to prove the mechanism. Raise it *after* step 1 is emitting, so the
counter can show the improvement.

**Do not add metrics in bulk.** Every counter proposed above answers a question someone is
currently unable to answer. The audit's own premise — that existing observability is a claim
until verified — applies to anything this document adds.

---

## Appendix A — how to investigate this class of bug

Written down because three plausible theories died on evidence today, and the order mattered.

1. **Start from the oracle, not the pipeline.** The canary's WARN lines name the mint. Loss
   concentrated on one mint is a room/lifecycle question; loss spread across many is a
   transport question.
2. **Check whether the data was ever live.** `ingest_time - block_time` in ClickHouse
   separates genuinely-live rows from healer backfill. Backfilled rows appear in the source of
   truth but were never on the wire, and the canary correctly calls them missing for a reason
   that is not a ws bug.
3. **Walk the hops before reading code.** `rt_events_total{event_type=...}` by `hop`
   (`produced`, `published`, `ws_received`, `ws_sent`) localises the loss to one segment.
   `produced == published` exactly means nothing was lost in transit — look upstream of
   `produced`.
4. **Then, and only then, look for the unmetered path**, because by construction the metrics
   cannot point at it. Grep for ignored returns: `let _ =`, discarded `bool`, `.ok()`,
   `is_err()` without a counter.
5. **Beware `increase()` across restarts and `sum()` across namespaces.** Both produced
   confidently wrong numbers during this investigation.


---

## 14. Remediation ledger

Four workstreams, split so no two touch the same files. Each is its own PR to `dev`, each
carries its own tests and doc updates, and each was required to **re-verify every finding
against current `dev` before changing anything** — the audit was written against `81ab6199e`
and `dev` had moved on.

| Branch | Scope | Findings closed | State (2026-09-22) |
|---|---|---|---|
| `fix/room-lifecycle-observability` | Indexer: ingest gate, room lifecycle, frozen tape | F1, F22, room half of F3/F24, Phase-6 materialization | **Merged to `dev`.** Was PR #2570 at Greptile 5/5. |
| `fix/ws-delivery-observability` | WS delivery boundary | F23, F27, F28, F29, F30, F31, F32, F34, F9/F33, M-11, M-12, Phase-6 materialization | **Merged to `dev`.** Was PR #2572 at 5/5. |
| `fix/ws-client-hardening` (FE) | Browser client | F8, F9, F10-F21, Phase 4 + 5 | **Merged to FE `dev`.** Was PR #6274 at 5/5. |
| `fix/realtime-alerts-dashboards` | Alerts + dashboards | §5.2, §5.3, §5.5 | **Merged to `dev`.** Was PR #2574 at 4/5 — its only gap was the wrong Linear issue. |

Verified by code, not by commit ancestry: the publish lock and orphan sweep, `supervise.rs`,
the route-outcome metric, the new alert rules and their first-ever test file, and both new
browser modules are all present in `dev`.

### The GitHub account deletion (2026-09-22)

The account that authored every PR in this program, `anand91735`, was deleted. **GitHub
removes every pull request authored by a deleted account** — merged ones included. The four
PRs above, plus the earlier #2537, #2526 and #2493, now return 404 as both PRs and issues,
while neighbouring PRs by other authors (#2571, #2575) survive. That pattern is conclusive.

**No code was lost.** The merges are commits and survived; every branch survived at its
exact head. What was lost is the record: the PR descriptions, the comments explaining each
fix, and every Greptile review, including the three 5/5 verdicts. The permanent account is
now `k8-stack`. Worth drawing the obvious lesson: **authorship ties a PR's existence to an
account's existence**, so durable work should be authored from a durable account.

### A doc lost in a merge, and restored

`fix/room-lifecycle-observability` and `fix/ws-delivery-observability` both appended a
section to the end of `docs/architecture/st-common.md`. The conflict needed a keep-both
resolution and was resolved by keeping one side, silently dropping the section on
`metrics_realtime.rs`. Found by checking rather than assuming the merge was clean. Restored
verbatim in **st#2622**, additions only. The section that vanished is the one explaining how a
signal can disappear without anyone being told.

### The pattern that kept recurring: tests that could not fail

Three separate guards in this program were **tautologies** — they passed whatever
the thing they guarded contained:

1. My orphan-sweep test asserted on a process-global count that spanned other
   tests' mints.
2. The channel-inventory test read back a series it had just created with
   `with_label_values`, so it passed for any list — which is exactly why it
   missed two channels.
3. The staleness test was satisfied by a forming candle, the very frame that
   made the feed look alive while the tape was dead.

Each passed while the thing it guarded was broken. The delivery workstream set
the right standard: it proved its replacement guard bites by deleting a channel
on a throwaway branch and watching CI fail. **A guard that has never been seen to
fail is not evidence.** That trap was already written down in `st-common.md`
under `should_need_a_label_touched_for_a_vec_series_to_exist` — and was missed
anyway, by two different workstreams.

### The worst mistake made during remediation

While adding the `st-common` architecture doc the reviewer asked for, I
**overwrote the existing 5,741-line document** instead of appending to it,
deleting the `TradingEvent` contract, the notification classifier, the money
rules and every `shared-update-N` section. I had asked whether the file existed,
decided it did not, and written over it without reading the target.

Greptile caught it; I did not. Restored verbatim, section appended, diff verified
as 81 insertions and 0 deletions. Recorded here because the audit's own thesis is
that an absent signal is not evidence, and this was that error applied to a file
listing.

### Corrections made during remediation

**F23's severity was overstated.** `room:events` is a **fan-out** channel: every ws pod
receives every room frame regardless of who is subscribed, so a pod holding no session for a
mint legitimately delivers nothing. The bulk of the 92.5% gap is therefore structural, not
loss. The instrumentation is still worth having — it separates the benign bulk from the genuine
fault case — but the audit ranked it HIGH on an assumption it had not checked, and the fix is
now MEDIUM. Recorded rather than quietly amended, because *"either completely benign or a major
fault and we cannot tell which"* was exactly the right thing to say and exactly the wrong
severity to attach to it.

**Two audit details did not survive contact with the code.** The reliable-lane clear had
already been half-fixed since `81ab6199e` (the drop loop iterates every frame; only
`ws_frames_dropped_total` still counted once per episode — two metric families disagreeing
about one event, which is the subtler bug). And the unobserved-spawn count is ~11, not 12: the
fee subscriber already had a panic observer, and that existing pattern is what the new
supervision helper generalises.

**Two things the audit missed entirely, found while fixing it.** `record_msgpack_fallback` was
not a Prometheus counter at all — an in-process atomic readable only from a debug handle, so
the "msgpack fallback is instrumented, deflate is not" asymmetry in §4.1 was wrong in a worse
direction than reported: neither was observable. And a control-lane send helper that spills
rather than drops already existed for the heartbeat; the eleven subscribe ACKs simply never
adopted it, which turned F34 from "needs new machinery" into a two-line change per site.

### Issue traceability — now moot for the merged work

The four PRs referenced **TRE-4685**, which is the per-user sequencing and reconnect-replay
feature, not this work. Greptile flagged it independently. None was invented to make the check
pass. The point is now moot for these four since they merged, but a real issue is still worth
creating for the follow-up work below.

### Still to do

1. **Promote `dev` → `main` on both repos.** Nothing here is in production yet.
2. **Verify in production**: `rt_events_dropped_total{hop="ingest",reason="room_evicted"}`, the
   `ws_room_frame_route_total{outcome="encode_skipped"}` fault arm, and the canary tape-loss
   ratio — now trustworthy, since the frozen-ledger bug that made it ambiguous is fixed.
3. **Apply the two dashboards by hand** (CI never applies dashboards).
4. **Expect two alerts to fire on deploy** by design — the canary tape-loss ratio (~1%) and
   browsers ~90× slower than the canary. They are findings, not regressions.
5. **Deliberately unbuilt, each its own PR:** route a real WS subscription through to indexer
   interest (the structural fix for eviction under a live viewer); epoch-qualify the room
   `seq`; fix `dev`'s flaky process-global tests.
