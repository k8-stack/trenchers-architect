# Realtime WebSocket Architecture — Final (rev 5)

> **rev 5 (2026-08-29) SUPERSEDES rev 4.1.** Rev 4/4.1 chose a per-pod state
> replica fed by raw events, **per-session dirty sets**, `sync{have} → patch`
> and one WebSocket. Rev 5 keeps the semantics rev 4 got right (state vs facts,
> indexer-owned membership, readiness gating) and replaces the delivery model:
> the Pulse board is an **indexer-published current-state broadcast** — net
> diffs (`board_tick`) on a logical clock `(epoch, tick)` with periodic
> checkpoints (`board_snapshot`) — relayed by WS pods to a **dedicated Pulse
> WebSocket** terminated in a **Web Worker**, resumed by cursor, repaired by
> snapshot; everything token- or user-specific rides a separate Session
> WebSocket with its own contracts. §26 lists every rev 4.1 concept removed.
>
> Every claim carries one tag: **PROD** (measured), **CODE** (read on `dev`
> `80d437b0`, prod image `9c91a1db`), **TEST** (exercised), **DECISION** (ours),
> **ASSUMPTION** (unverified), **FUTURE** (scale-gated). No code was written for
> this revision. The Final Decision is §F.

---

## 1. Executive Summary

The product is a **current-state market interface**: three boards (New,
Final Stretch, Migrated) of at most 60 cards each whose membership and cells
must converge to the indexer's truth, per client, as fast as that client's
link allows — **never a history of what happened while the client was away.**

The production defect (§4–5, PROD + CODE) is a **per-connection convergence-
repair failure**: every plane of traffic — board cards, per-token tape, bot
ticks, control — shares one per-session queue and one TCP stream on one
browser main thread; when one slow client stalls, structural launch frames
are the ones lost, and the repair (`resync` → 3-column HTTP hydrate) is queued
behind the congestion that caused it. 11–13 k structural drops/day, peak
1,246/min, concentrated in a handful of slow sessions; transport is healthy
(hop p95 22 ms); firehose clients do not exist (peak 1).

**Final architecture (DECISION, Option C):**

- The **indexer owns the current Pulse board** (3 × ≤ 60 = **≤ 180 cards**) and
  publishes it as a **broadcast**: `board_tick` = net current-state diff every
  ≤ 250 ms *when something changed*, `board_snapshot` = full current-state
  checkpoint every ~10 s, both stamped with a **fenced logical clock
  `(epoch, tick)`**.
- **WS pods are relays**, not derivers: they hold the last snapshot plus a
  ≤ 15 s ring of ticks per board group (< 1 MB), encode each tick **once** and
  write identical bytes to every Pulse session. **Never the 7-day registry.**
- The browser runs Pulse on a **dedicated WebSocket in a Web Worker**; it
  resumes with a 16-byte cursor and receives a merged catch-up diff or a
  snapshot — the *current* board — then live ticks. A user away for 30 min
  gets the 60/60/60 of right now, nothing older.
- A **separate Session WebSocket** (main thread) carries token rooms (latest
  state + bounded tape window with per-room seq), **durable user/money facts**
  (Postgres row first, id-ordered push, `since_id` rehydrate) and user state
  (latest-by-key), each with its own loss contract; bot traffic is routed
  **per user** so a pod ingests only its own users' events.
- One extremely slow client costs one cursor and one socket; 999 healthy
  clients are untouched. Redis Pub/Sub only — no Streams, no per-token keys,
  no event log, no per-session board queues.

---

## 2. Product Requirements

1. **Current state, not replay.** Opening or returning to Pulse yields the
   current board. A token that launched 30 min ago and is no longer on the
   board is never delivered because it was "missed".
2. **No silent correctness loss.** A client must never believe it is current
   while showing a stale or empty board; no update may be reverted by an
   older one.
3. **Isolation.** One slow client affects only itself; no server-side backlog
   grows on its behalf.
4. **Money facts are facts.** Order fills, bot trades, balance changes must
   not vanish (today they can).
5. **Fresh.** A launch is visible on a healthy client well under a second
   after the indexer sees it; board cells within one tick.
6. **Horizontal to ~10 k** without redesign; measured gates beyond.
7. Deployable behind flags with FE/BE skew in both directions.

---

## 3. Current System — verified facts that bind the design

Re-read against `dev` (`80d437b0`) for rev 5. Where rev 4.1 was wrong, the
row says so.

| Fact | Tag |
| --- | --- |
| Prod (`9c91a1db`): one `mpsc(256)` per session for pulse + room + bot + control; the incoming frame is dropped when full; `resync` re-owed and retried behind up to 255 stale frames; 4008 kick after ≥ 10 s continuously full | CODE + PROD |
| **`dev` only (`a38d6e6c`, 2026-08-29, not in prod):** a per-session **conflation backlog** — a Reliable FIFO lane (money/lifecycle facts, cap 512, overflow ⇒ kick) and a Latest-by-key lane (pulse frames keyed `kind:mint`, rooms by mint, position/watch ticks by `bot:mint`, cap 4096 keys); structural pulse frames are *parked*, not dropped. **Rev 4.1's "drop the incoming frame" is stale on `dev`.** | CODE |
| FE: one main-thread socket, synchronous decode (`JSON.parse` / msgpack / `inflateSync`) in `onmessage`; **no Worker or SharedWorker anywhere**; 4008/4009 handled as ordinary closes; steady poll off while open + visible on proto ≥ 2; hidden tab has no repair path; reconnect = forced 3-column HTTP hydrate; store merges `{...prev, ...r}` with no version check; none of the Phase 1 fields (`v`, `board_snapshot`) are read | CODE |
| Board membership = `page_new_fresh_in_sources` / `page_about_to_migrate_in_sources` / `page_migrated_served` (quality floor, metadata gate, liveness, `migration_anchored`, 7-day age-off, rank overflow); final-stretch demotion and healing emit **no event**; the FE additionally picks a live card's column client-side by `phase` | CODE |
| Indexer `seq` is process-global, taken *before* the card is re-read ⇒ not a version; the bridge silently drops frames failing the FE quality floor *with their seq* ⇒ seq gaps are meaningless; `epoch` = boot millis, leader publishes **unfenced** | CODE |
| Phase 1 (PR #1679, `dev`): `board_snapshot` (on change, ≤ 1 Hz, **limit 200/board — must become 60**), per-card `v`, `registry_ready` + `PageResponse.ready`, `OrderFilled/Failed` rendered and persisted behind `ORDER_NOTIF_ROWS` | CODE |
| Phase 2 (PR #1680, `dev`): per-pod `MarketStateCache` (3 × 60 = 180, COLD/WARMING/READY/STALE/REWARMING, `registry_ready` + shrink-guard + epoch gates, HTTP warm-up from `/pulse/*?limit=60`), fed by **raw events**, behind `WS_STATE_CACHE`; no session reads it | CODE |
| **Tape:** fed by **global** `terminal_trade` pulse frames routed to every session (`is_volatile_pulse_kind` = `trade|price_update` only); the room lane (`room:events`, 250 ms coalesce, ≤ 25 rows/frame, `dropped_n`, msgpack) is published end-to-end and the FE **decodes and discards** its `Trades` frames; no tape rehydrate on reconnect; room frames carry no seq | CODE |
| Room actor drop points (`ROOM_INPUT_CAP` 1024, `ROOM_EGRESS_CAP` 8192, per-room broadcast 256) are unmetered except `dropped_n` on the wire | CODE |
| **Bot bus:** `bots:events` = 88 % of pod ingest (~4.7 k of ~5.3 k msg/s), ~3 % of delivery; publishers are st-botd (shed-first classes: `BotWatchUpdate`/`BotPositionTick`; everything else critical), st-api's `UserPnlTicker` (2 s, **diffed per position** ⇒ not frame-conflatable) and the `botd_control` re-emit; every WS pod deserialises the whole bus | CODE + PROD |
| `OrderFilled` reaches the FE as a toast only; open-orders panels **poll every 15 s** | CODE |
| `st-api` also **mounts `/ws`** (`router.rs:960`); the FE dials `st-ws-server`; whether any client uses the st-api socket is **unverified** | CODE |
| `/ready` returns `"ok"` from bind; k8s probes are TCP; HPA min 1 / max 3; `sessionAffinity: ClientIP` on Cloudflare edge IPs; 3 pods on one node | CODE + PROD |
| `discover_top`: 20 boards × 200, recomputed ~1 Hz, published **on change only** — the template rev 5 generalises | CODE |
| No per-IP/user/total connection caps, no inbound rate/size limits, per-token subs uncapped | CODE |

## 4. Production Evidence (re-measured for rev 4; unchanged for rev 5)

| Signal | Value | Tag |
| --- | --- | --- |
| Concurrent sessions | avg ~13, peak 19 (24 h), 31 (7 d) | PROD |
| Firehose sessions | peak 1, avg 0.014 | PROD |
| **Pod ingest by channel (msg/s, one pod)** | `bots:events` **4,684** · `pulse:events` 278 · `price:updates` 204 · `room:events` 169 ⇒ **88 % bots** | PROD |
| Pod network RX | **12.7 MB/s per pod** (× 3 pods) | PROD |
| Frames sent, fleet | pulse 632/s · bot 160/s ⇒ ~105 frames/s/session, **~107 kB/s/session** | PROD |
| Structural frames dropped | **9,261–12,706 / 24 h**; peak **1,246/min** at 1-min resolution | PROD |
| Volatile frames dropped | ~47–63 k / 24 h | PROD |
| Queue depth (of 256) | p50 0 · p95 ~3.5 · p99 ~5–10; ≥ 1 % of 30-s samples at 255 | PROD |
| Slow-consumer kicks / session-expired reaps | 96–104 / 224 per 24 h | PROD |
| Publish → WS hop | p95 22 ms (14 ms off-peak); create → publish p95 25 ms, p99 373 ms | PROD |
| WS CPU | 0.24 core/pod, 0 throttling | PROD |
| Redis (post 08-28) | 178 MB, 18 k keys, 5.8 k cmd/s (mostly PUBLISH); 90 subscriber reconnects / 7 d, none signalled | PROD |
| Indexer | 48.8 k cards (rebuilt from ~0 on 08-28; store cap 600 k); **13 container restarts / 7 d**; leader-epoch changes on most pods | PROD |
| Bridge lag | 1–3 fleet-wide `resync{bridge_lag}` / day, 14 k–256 k events skipped each | PROD (Loki) |
| Steadily-slow sessions | several pinned at `queue_depth=256` for 20+ min, 1,000–2,550 drops/min, never kicked; structural drops at `connection_age_secs: 0` | PROD (Loki) |

## 5. Root Cause (final statement)

Two failure classes, one mechanism (CODE + PROD): the **drop-newest single
buffer** plus **repair-behind-congestion**, triggered by client-side drain
stalls whose causes remain **UNKNOWN** (no client telemetry; code points at
synchronous decode in `onmessage` and the 180-card hydrate on the main thread).

- *Transient stall:* buffer fills in 0.5–2 s; launches dropped; `resync`
  delivered behind ≤ 255 stale frames; 3-column hydrate ⇒ **3–6 s** stale;
  ≥ 10 s stall ⇒ kick + redial + hydrate ⇒ **12–25 s**.
- *Steady slowness* (drains at ~60 % of arrival): continuous drop → resync →
  hydrate (180 card applies on the main thread) → slower → drop; the board is
  a stale mixture the whole time.

Also real: fleet-wide holes from bridge lag (1–3/day) and silent Redis
subscriber reconnects (90/7 d), repaired today only by per-client full
hydrates; `OrderFilled` with no durable path (until Phase 1); every session
paying for every viewed token's tape; every pod deserialising every bot event.

**The deeper diagnosis (rev 5):** four workloads with incompatible semantics
were forced through one per-session event queue, one TCP stream and one
browser thread, and the Board — a *broadcast of a small current state* — was
delivered as a per-user *event feed*. Rev 4 made that shape safer; rev 5
changes the shape.

---

## 6. Data Semantics — the four planes

Nothing may blur these. Each plane has its own truth, delivery unit and loss
contract.

| Plane | Data | Nature | Truth | Delivery unit | Coalesce | "Lossless" means | Tag |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **P1 Board** | Pulse tables New / Final Stretch / Migrated (≤ 60 each) + Discover ranked tables | **current state, identical for every user** | indexer page functions | net diff on a logical clock; snapshot | by tick | client set == server set after one catch-up; never history | CODE + DECISION |
| **P2 Token room** | bars, stats, cohorts (state); trades tape (bounded window) | per-mint latest state + **bounded recent window** (200 rows, display-only) | indexer room actor; ClickHouse | latest per key; tape frames with per-room seq | state yes; tape rows within a frame | state: resend latest; tape: window complete or rehydrated | CODE + DECISION |
| **P3 User facts** | `OrderFilled/Failed`, `BotTrade*`, balance changes, bot lifecycle | **events** | Postgres | id-ordered per-user push | never | every fact delivered or the client is told to rehydrate `since_id` | DECISION |
| **P4 User state** | positions, watch, PnL ticks | per-user latest by key | st-botd / st-api | merged key→value deltas | by key | resend latest per key | CODE + DECISION |

Candles keep their self-healing 2 s HTTP poll plus live `Bar` frames (CODE).

**Trades/tape, settled (DECISION):** a trade is neither durable in the WS
tier nor current state. It is one row of a bounded window; rows may be
coalesced into a frame (≤ 25 per 250 ms); a hole must be detectable (per-room
`seq` + `dropped_n`) and is repaired by rehydrating the window
(`GET /terminal/{mint}/trades`, RAM path when warm), never by replay.

---

## 7. Architecture (final)

```
                 ┌──────────────── st-indexerd leader (epoch = fenced lease term) ────────────────┐
                 │ 7-day registry (stays here) → page functions → CURRENT BOARD (3×≤60) + Discover │
                 │ BoardPublisher: board_tick ≤ every 250 ms on change (+1 s keepalive)            │
                 │                 board_snapshot every ~10 s and at epoch start                   │
                 │ RoomManager: 250 ms coalesced Bar/Stats/Cohorts/Trades{seq, dropped_n}          │
                 └──────────┬────────────────────────────────┬─────────────────────────────────────┘
      Redis Pub/Sub         │ board:pulse                    │ room:events (mint|frame)
      (no Streams, no       │ board:discover:{tab}:{window}  │ bots:events:{user}  ← st-botd, st-api (per user)
       per-token keys)      ▼                                ▼
                 ┌────────────────────── st-ws-server pod ───────────────────────────────────────┐
                 │ BOARD RELAY per group: snapshot + ring of ≤15 s of ticks (<1 MB)               │
                 │   COLD→WARMING→READY⇄STALE→REWARMING; registry_ready + shrink guard + epoch   │
                 │   tick encoded ONCE per encoding → identical bytes to every Pulse session      │
                 │   per session: cursor {group→(epoch,tick)}, groups, ONE slot; behind ⇒ catch-up│
                 │ SESSION SERVICE: rooms (latest-by-key + tape seq), user facts (reliable, ids), │
                 │   user state (merge-by-key), control — the existing conflation backlog        │
                 └──────┬───────────────────────────────────────┬───────────────────────────────┘
        /pulse WebSocket (Worker; SharedWorker later)     /ws Session WebSocket (main thread)
                 │                                                │
      Pulse Worker: board model, cursor,                app: rooms, orders/positions, toasts;
      resume{cursor} → snapshot | catch-up → ticks;     facts: since_id rehydrate (HTTP);
      posts changed rows to main thread ~100 ms         tape: window rehydrate on join/gap
```

**Why two physical WebSockets (DECISION).** The planes have different fan-out
topologies (P1 broadcast, P2 per-mint, P3/P4 per-user), different client
threads (P1 must keep draining while the main thread renders), and must have
independent backpressure (a tape or bot burst must never sit in front of a
launch at the TCP or renderer level — the three head-of-line layers behind
§5). Both terminate in `st-ws-server` under different paths; the Pulse plane
becomes a separate deployable only if §19 says so.

---

## 8. P1 Board plane — precise semantics

### 8.1 State and groups
A **table group** is the unit of publication and subscription. Group `pulse`
= tables `new`, `final_stretch`, `migrated`, each the **first 60** of the
page order (the product's current-board requirement); mandatory for every
Pulse session. Groups `discover:{tab}:{window}` (20 today, 200 members) are
optional, ≤ 32 per session. A table's state = ordered member list + one card
per member (the `TokenState` projection the FE renders). Total Pulse cards
per pod: **≤ 180**.

### 8.2 `board_tick` — a net current-state diff (DECISION)
- `tick{group, epoch, tick, ts_ms, tables:{name:{add:[{mint,pos,card}], remove:[mint], move:[{mint,pos}], cells:{mint:{field:value}}}}}`.
- **Single publisher** (the indexer leader). **Batching window 250 ms,
  published only on change:** the publisher accumulates changes into a
  pending diff; at each window boundary a non-empty diff is published and
  the tick number advances; an empty window publishes nothing. A token that
  traded 40 times in the window yields **one** `cells` entry with the latest
  values; add-then-remove inside a window cancels. The 250 ms is a coalescing
  window, not a correctness timer.
- **Keepalive:** after 1 s of silence a tick with empty tables is published
  (numbering still advances) so consumers can tell "quiet market" from "dead
  feed" and loss is detectable within ≤ 1 s.
- **Mergeable:** merge(t₁..tₙ) = apply in order to an empty diff = one diff.
  This is what makes a bounded ring a *coalescing* structure, not an event log.
- **No gap originates at the publisher:** the tick number advances only on an
  acknowledged Redis publish; a failed publish folds the pending diff into
  the next tick. A missing tick number therefore always means loss
  *downstream* — precisely the cases the relay must repair.
- **Cost:** typical 5–10 kB/s, worst ~30 kB/s, identical for every consumer
  (today ~107 kB/s per session, PROD).

### 8.3 `board_snapshot` — the current-state checkpoint (DECISION)
- `snapshot{group, epoch, tick:N, ready, tables:{name:{order:[mint], cards:[…]}}}`
  = the complete state as of tick N. Invariants: `state(N) = snapshot(N)`;
  `state(M) = snapshot(N) + ticks N+1..M` for M ≥ N.
- Published every **~10 s** and at epoch start on the same channel. Its
  consumers are **relays only** (warm-up without HTTP, gap repair, a
  self-healing floor against any diff bug). **Clients never receive periodic
  snapshots**; a client receives a snapshot only when its cursor cannot be
  served from the ring. Board freshness is a property of ticks.
- Carries `ready` (`registry_ready`) so relays never adopt a rebuilding
  registry (§13). ~360 kB / 10 s per pod of ingest — replaces ~280 parsed
  events/s.

### 8.4 The board clock `(epoch, tick)` — sufficient under three conditions (DECISION)
It gives exact gap detection (contiguous per epoch, single publisher), a
16-byte resume cursor, snapshot fallback, deterministic convergence (state is
a pure function of snapshot + ticks), and a clean epoch switch (new epoch ⇒
cursor invalid ⇒ snapshot through the adoption gates). Conditions:
1. **`epoch` is fenced, not a clock.** Today `epoch` = boot millis and the
   leader publishes unfenced (CODE); clock skew can interleave two leaders'
   epochs unorderably. The epoch becomes the **leader lease term** — the
   Redis `INCR` term `leader.rs` mints at acquisition (CODE, Phase 1) — and
   every publish is Lua-fenced on the lock. **Two facts about that term bind
   the rule (rev 5.1, DECIDED):** (a) the leader module's wall-clock
   *fallback* (used when the `INCR` itself fails) is not a term — the
   publisher idles under it (`fallback_term_windows_total`) and never
   re-enters the term it last published under (`epoch_refused_total`);
   (b) the counter lives in Redis RAM (AOF off), so after a Redis restart a
   later leader — **including the same process re-acquiring the lock in a
   single-replica deployment** — holds a numerically LOWER term; the
   publisher accepts it as a new era (`epoch_era_resets_total`; rev 5.2,
   Phase 1 review P1-1 — refusing it left the sole leader dark until pod
   restart). Therefore consumers do **not** order by
   epoch alone; they apply the **era-takeover rule** (normative
   `board_publisher::epoch_decision`): a higher epoch is adopted only from a
   `ready` snapshot; a lower epoch is adopted only from a `ready` snapshot
   **and** only once the held epoch has been silent ≥ `ERA_TAKEOVER_SILENCE`
   (5 s = 5 keepalives); while the held epoch is live, lower-epoch frames are
   stale in-flight frames and ignored. Sound because the fence guarantees a
   single publisher: a lower term publishing while the higher is silent can
   only mean the counter went backwards. *Durable monotonic epochs* were
   considered and rejected — they require Redis persistence or a new store
   for one integer, whereas the takeover rule is one consumer check.
2. **One clock per table group**; a session's cursor is `{group → (epoch, tick)}`.
3. **HTTP pages carry the same clock.** `/pulse/*` responses are built from
   the same board state at a tick boundary and stamp `(epoch, tick)`, so an
   HTTP-hydrated client (fallback, non-Worker, SEO) resumes from the stream.
   Per-card `v` (Phase 1) is kept **only** as a tie-breaker when a card is
   merged across sources (page vs stream; a mint in two groups); it is no
   longer the Board's ordering primitive.

### 8.5 Relay (WS pod)
Per group: last snapshot, ring of ticks covering ≤ 15 s (≤ ~60 ticks), and
the Phase 2 lifecycle unchanged — COLD/WARMING/READY/STALE/REWARMING,
`registry_ready` gate, shrink guard (> 70 % shrink rejected), epoch
monotonicity, `cache_age`. Warm-up = HTTP snapshot (`/pulse/*?limit=60` with
the clock) for speed *or* the next stream snapshot (≤ 10 s); recovery after a
detected gap = the same. **Memory < 1 MB per group; no per-session copies of
anything.** The relay never derives membership or recomputes state from raw
events — it applies ticks. It stops consuming `pulse:events` for the Board.

### 8.6 Delivery and the slow client (1 slow + 999 fast) (DECISION)
- Each tick is encoded **once** per negotiated encoding and offered to every
  subscribed Pulse session by a **non-blocking `try_send` into a one-slot
  channel**. The 999 healthy sessions take the shared frame; their cursors
  advance.
- The slow session's slot is full (its socket writer is stuck on TCP). The
  tick is **not** queued for it and nothing is allocated for it; the session
  is marked `behind`.
- When its writer drains, it reads its cursor and asks the relay for
  `catchup(cursor+1..now)`: one merged diff from the ring (a few kB), or a
  `snapshot` if the cursor fell out of the ring (> 15 s behind). Then it
  resumes shared ticks.
- Per-session cost: cursor + groups + one slot. No correctness kick; the 90 s
  pong reap stays. A client permanently too slow even for merged catch-ups
  converges to "snapshot every ~15 s" — still the *current* board, never an
  accumulating backlog.

### 8.7 Client — the Pulse Worker (DECISION)
- A dedicated Worker owns the `/pulse` socket and the board model (snapshot +
  ticks; keeps 60 rows per table, renders 30 as today) and stays responsive
  while the main thread renders, so the server rarely sees a slow Pulse
  client at all. It posts coalesced row changes to the main thread at
  ~100 ms; a hidden tab keeps its socket drained and its model current.
- On (re)connect: `resume{groups:{pulse:(epoch,tick), …}}` → per group
  `snapshot` or `catchup`, then live ticks. Away 30 min ⇒ a snapshot of the
  current 60/60/60 and nothing else.
- The client applies **only** diffs and snapshots keyed by the clock; the
  `{...prev, ...r}` field-wise hydrate merge disappears with the hydrate.
- **SharedWorker** (one Pulse socket per browser) when tabs-per-user
  telemetry justifies it (FUTURE); fallback without Workers: same protocol on
  the main thread. Decode stays synchronous but tiny (≤ 4 frames/s).

---

## 9. P2 Token rooms (Session WebSocket)
- Keep the room actor (250 ms coalesce, ≤ 25 rows/frame, dirty-only
  Stats/Cohorts, msgpack `mint|frame`, `room:events`). **Add a per-room `seq`**
  to every frame; keep `dropped_n`.
- FE **consumes the room `Trades` frames** (today decoded and discarded); tape
  ordered by `(ts, signature)`; on join/rejoin, on a seq gap or `dropped_n >
  0` ⇒ rehydrate `GET /terminal/{mint}/trades`. Candles: 2 s HTTP poll + live
  `Bar` frames (unchanged).
- **Retire global `terminal_trade`** once the FE switch lands — the one
  fan-out that scales with what *other* users watch.
- Pod side: rooms stay on the Latest-by-key lane of the existing backlog
  (conflated by mint). The unmetered room-actor drop points get counters.

## 10. P3 User facts (Session WebSocket)
- **Durable first, push second.** The Postgres row (`bot_notifications` for
  bot facts; the orders row for `OrderFilled/Failed`) is committed *before*
  the fact is published; the push carries a monotonic per-user `fact_id`.
- Client keeps `last_fact_id`; on connect/reconnect it fetches
  `…/notifications?since_id=` (bounded); orders/positions panels **invalidate
  on `order_filled`** instead of polling every 15 s.
- Pod side: Reliable lane (exists), cap 64 per session; overflow ⇒ send
  `user_resync` (client rehydrates) — replacing today's kick-on-overflow,
  which turns a burst into a disconnect.
- Facts never share a lane, a socket or a thread with the Board.

## 11. P4 User state and bot isolation (Session WebSocket)
- `BotPositionTick` / `BotWatchUpdate`: latest by `bot:mint` (already, CODE).
  `UserPositionTick`: the producer's per-position diff is correct; the pod
  **merges by position key** (map merge, not frame replacement) so it is
  conflatable and leaves the Reliable lane. Rehydrate = the positions endpoint.
- **Per-user bus channels (DECISION):** st-botd, st-api's `UserPnlTicker` and
  the `botd_control` re-emit publish to `bots:events:{user_id}`; a pod
  subscribes when the first session of that user connects and unsubscribes
  after the last closes. Pod ingest becomes proportional to *connected users*
  instead of the platform's bots (today 88 % of 12.7 MB/s per pod is
  deserialised and discarded). The aggregate channel stays during migration
  for st-api's own consumers. st-botd's shed-first classes stay as they are.

## 12. Redis — transport, failure, recovery
Pub/Sub only (PROD 5.8 k cmd/s, mostly PUBLISH). **No Streams, no per-token
keys, no cursor store, no presence, no event log.** Pub/Sub is not durable
and the design never pretends it is:

| Event | Detection | Recovery |
| --- | --- | --- |
| Subscriber disconnect (pod) | subscription down (bridge loop) | relay → STALE at once, serves last-good flagged `stale`; on reconnect a tick gap is certain ⇒ snapshot (HTTP now or stream ≤ 10 s) ⇒ one catch-up per session |
| Lost message (output-buffer disconnect, blip) | tick number gap (exact) | as above; rooms: seq gap / `dropped_n` ⇒ window rehydrate; facts: `since_id` |
| Redis outage | all subscriptions down | STALE across the fleet, visible (`stale` in status), updates freeze; converge on recovery with one snapshot per pod |
| Slow Redis | hop latency ↑ | metrics only |

Board channel load per pod ≈ 4 msg/s + 36 kB/s of snapshots; per-user bot
channels replace the 4.7 k msg/s full-bus ingest. `registry:snapshot` (HGET
per mint) is not a warm-up source (no order, no clock).

## 13. Indexer epoch and rebuild safety
- The indexer restarts ~2×/day (PROD) and rebuilt from ~0 cards on 08-28. A
  design whose only truth is "what the registry says now" must gate on the
  registry's own readiness — **kept from Phase 1/2:** `registry_ready` on
  every snapshot and page; relays adopt a new epoch **only** through a
  snapshot that is `ready` *and* passes the shrink guard (> 70 % fewer members
  than last-good ⇒ rejected, keep last-good, flag `stale`, retry ≤ 1 per 10 s).
- "The market is empty" is never inferred from a rebuilding registry: a COLD
  relay with a not-ready registry stays COLD (not k8s-Ready); a warm relay
  keeps last-good.
- The fenced term plus the era-takeover rule (§8.4) make split-brain
  publishers harmless: only the lock holder can publish at all; frames from a
  lower epoch are ignored while the held epoch is live and adopted only from a
  ready snapshot after 5 s of silence; a higher epoch is adopted at most once
  per 10 s.

## 14. Snapshot / tick race safety (invariants)
1. Ticks and snapshots for a group come from one publisher on one channel;
   Pub/Sub preserves per-connection order. A relay applies a tick iff
   `tick == last + 1`; otherwise it marks a gap and waits for / fetches a
   snapshot with `tick ≥ last`.
2. `snapshot(N)` may arrive after `tick(N+k)` was already applied (HTTP
   warm-up racing the stream): the relay **buffers** ticks during WARMING /
   REWARMING and, after adopting `snapshot(N)`, replays buffered ticks with
   `tick > N` in order and discards `tick ≤ N` (Phase 2's buffer-then-apply,
   kept).
3. A client's `resume` is answered under the relay's read lock at a fixed
   `now = tick T`; live ticks `> T` handed to that session afterwards are
   applied after the catch-up. Ticks are idempotent per number, so a tick
   seen both in the catch-up and live is a no-op (the client discards
   `tick ≤ cursor`).
4. Cells inside a tick are the latest values at the window close; a card in
   `add` carries the full card at that instant; a later tick's cells for the
   same mint always win — no field-wise merge across versions is ever needed.
5. Epoch change: everything held under the old epoch is discarded on
   adoption of the new snapshot; ticks of the old epoch received afterwards
   are ignored (`epoch < adopted`).
Convergence: every client's state is `snapshot(S) + ticks S+1..T` for some S;
the server's is the same function at a larger T; monotone application of
contiguous ticks (or a fresh snapshot) reaches it. ∎

## 15. Slow-client model (final)
```
CONNECTED ──resume──▶ LIVE ──slot full──▶ BEHIND ──writable──▶ catch-up | snapshot ──▶ LIVE
any ──no pong 90 s──▶ DEAD (reap)      facts FIFO overflow ──▶ user_resync (stay LIVE)
```
No correctness kick; a stalled socket costs one cursor. Hidden tab: the
Worker keeps draining; the UI catches up on visibility. Behind-ness is a
metric (`ws_pulse_sessions_behind`, cursor lag histogram), not a fault.

## 16. Backpressure by boundary
| Boundary | Behaviour |
| --- | --- |
| Chain → indexer | ingest queue; publish-lag metric (p99 373 ms observed) |
| Indexer board state → publisher | coalescing window; a slow publisher emits a bigger tick — **bridge lag cannot produce a Board hole** |
| Publisher → Redis | tick advances only on acknowledged publish |
| Redis → relay | disconnect/gap ⇒ STALE ⇒ snapshot |
| Relay → Pulse session | one-slot `try_send`; behind ⇒ catch-up/snapshot; never a queue |
| Pod → Session socket | Reliable (facts, overflow ⇒ `user_resync`), Latest-by-key (rooms, state), tape seq |
| Socket → browser | TCP; Pulse Worker drains independently of rendering |
| Store → UI | cell store + virtualisation (unchanged, already good) |
**Correctness never depends on backpressure:** any client at any speed can be
brought to the current board by one snapshot; facts have a durable row.

## 17. Multi-pod, restarts, deploys
- Pods are independent replicas of one stream; `resume` is stateless across
  pods (cursor + ring or snapshot). A client moving A → B is correct because
  B is READY (gated) and answers from its own ring/snapshot.
- Pod restart: HTTP snapshot → READY before Ready; a new pod without HTTP
  becomes READY within ≤ 10 s from the stream snapshot.
- Rolling deploy: SIGTERM → stop accept → 4009 → clients resume elsewhere;
  `terminationGracePeriod ≥ flush + 10 s`. Add topology spread (3 pods on one
  node today). Readiness probe = the relay's readiness, not TCP.
- `st-api`'s `/ws`: confirm `ws_active_connections{pod=~"st-api.*"} == 0`,
  then remove (its lag counters pollute every `ws_*` query).

## 18. Security and caps
Keep JWT + guest downgrade. **Add:** per-IP and per-user connection caps
(two sockets per tab budgeted), inbound frame ≤ 64 kB, inbound ≤ 20 msg/s,
`resume` ≤ 1/s burst 3, groups ≤ 32, rooms ≤ 5, per-token subs capped. A
malicious slow client costs one cursor, one 64-entry FIFO, two sockets.

## 19. Scaling path and first bottleneck
Base (PROD): 105 frames/s and 107 kB/s per session today; rev 5 Board plane
≈ 4 frames/s and ~10 kB/s per session of **shared** bytes; pod ingest for the
Board is constant in trade rate.

| Clients | Board egress | First bottleneck | Answer |
| --- | --- | --- | --- |
| 25 (today) | 0.25 MB/s | none | 3 pods |
| 1 k | 10 MB/s | none (bots per user; rooms ∝ viewed tokens) | 3–4 pods |
| 10 k | ~100 MB/s over ~10 pods | Azure egress cost; hot-token room fan-out | shared frames; room coalescing already caps rows/frame |
| 100 k | ~1 GB/s | node NICs | P1 is a pure broadcast: move the relay to an edge tier (e.g. Cloudflare Durable Objects) with the same tick/snapshot protocol — no semantic change (FUTURE) |

The rev 4 O(events × sessions) marking cost no longer exists; fan-out is
O(sessions) per **tick** (≤ 4/s).

## 20. Memory, placement, durability
| | Where | Bound |
| --- | --- | --- |
| Registry (7-day) | indexer only | existing cap (600 k) |
| Board state | indexer (truth); relay (snapshot + ≤ 15 s ring) | 180 Pulse cards + discover; < 1 MB per group per pod |
| Per Pulse session | cursor, groups, one slot | bytes |
| Per Session-socket session | Reliable ≤ 64 facts; Latest keys ≤ rooms + positions | KB |
| Durable | Postgres facts/orders; indexer `registry:snapshot` (indexer's own) | — |
| Ephemeral | ticks, rings, room windows, position maps | — |
| **Never in WS** | the registry, event history, per-session board copies | — |

## 21. Observability (what proves the system)
Existing (`ws_*`, 37 metrics incl. Phase 0–2) plus: `board_tick_published_total{group}`,
`board_tick_bytes`, `board_tick_gap_total{group}` (relay-detected),
`board_snapshot_published_total{group}`, `board_publisher_window_ms`,
`ws_pulse_sessions`, `ws_pulse_sessions_behind`, `ws_pulse_catchup_total{kind=diff|snapshot}`,
`ws_pulse_cursor_lag_ticks` (histogram), `ws_cache_*` (exists),
`room_frames_dropped_total{point}`, `room_seq_gap_total`, `ws_user_resync_total`,
`facts_push_after_commit_seconds`, per-user bot channel count. Sampled client
beacons: tick receive → apply → render, `visibilityState`, worker vs main.
Never a mint/user/session label in Prometheus. **Attribution of "why late":**
publisher window → hop → relay apply → session send (or catch-up) → beacon.


> **Shipped names (2026-08-30 observability pass) supersede the sketch above.** The
> implemented metric set lives in `solana-terminal/crates/st-common/src/metrics_rev5.rs`
> (`st_indexer_board_stage_seconds{stage}`, `st_indexer_board_window_class_total`,
> `ws_pulse_stage_seconds{stage}`, `ws_pulse_snapshot_mismatch_total{reason}`,
> `client_pulse_stage_seconds*`, …) and is catalogued hop-by-hop in
> [rev5-observability.md](rev5-observability.md), together with the `(epoch,tick)` +
> `diag`-frame trace, the mismatch classifier, the bench plan and the dashboard/alerts.
> `board_tick_gap_total` is `ws_pulse_frames_total{outcome="tick_gap"}`; the "client
> beacons" are the bucket-count `POST /telemetry/pulse` reports.
## 22. Failure matrix (final)
| Failure | Detect | Board | Rooms / facts / state | Loss? | Stale visible? |
| --- | --- | --- | --- | --- | --- |
| Slow / stalled / hidden browser | `behind`, cursor lag | catch-up or snapshot on writability; Worker keeps draining | Latest lanes conflate; facts FIFO ⇒ `user_resync` | none | no |
| WS disconnect / CF reset | close | resume by cursor on a READY pod | rooms rejoin + rehydrate; facts `since_id` | none | no |
| WS pod crash / deploy | 4009 | as above; new pods gated | same | none | no |
| Redis disconnect / buffer disconnect | subscription down / tick gap | STALE flagged → snapshot → one catch-up | seq gap ⇒ rehydrate; `since_id` | none | flagged |
| Redis outage | all subs down | frozen, flagged; converge on recovery | same | none | **yes, flagged** |
| Indexer restart / new epoch | fenced epoch, `ready` | keep last-good until a ready, non-shrunk snapshot | rooms seq reset ⇒ rejoin | none | flagged while waiting |
| Cold registry rebuild | `ready:false` / shrink guard | keep last-good | — | none | flagged |
| Split-brain publishers | epoch < adopted | ignored | — | none | — |
| Bridge/publisher lag | bigger tick | **no hole possible** | room egress ⇒ `dropped_n` | none | no |
| Launch burst | tick size ↑ | bounded by 60/table | — | none | no |
| Bot burst | per-user channel rate | isolated socket/plane | facts first; `user_resync` on overflow | none | no |
| Trade burst (terminal) | `dropped_n` / seq | — | window rehydrate | none (window) | no |
| Reconnect storm | conns/s | rate-limited `resume`; ring serves most; snapshots for the rest | `since_id` bounded | none | no |
| Mixed FE/BE versions | — | legacy `/ws` pulse path kept until FE Worker is everywhere | — | none | no |
| Out-of-order / duplicate ticks | tick number | idempotent per number | keys / ids | none | no |

## 23. What changes versus the code today
| | Decision |
| --- | --- |
| **Keep** | Phase 1: `board_snapshot` (becomes the periodic checkpoint at 60/board), `registry_ready`, epoch (to be fenced), durable `OrderFilled`; `v` as tie-breaker. Phase 2: lifecycle + gates (input becomes ticks/snapshots). Room actor + `room:events`. st-botd shed-first classes. The `dev` conflation backlog **for the Session socket**. Redis Pub/Sub. FE virtualised columns / cell store. |
| **Change** | Indexer: `BoardPublisher` (tick + keepalive + snapshot, fenced epoch, 60/board, clock on `/pulse/*`). Relay: consume ticks into a ring; shared-frame fan-out; `resume/catchup`; readiness probe = relay readiness. FE: Pulse Worker + `/pulse`; consume room `Trades`; `order_filled` invalidation + `since_id`. Bus: per-user bot channels. `UserPositionTick`: merge-by-key. Rooms: per-room `seq`. |
| **Remove** | Pulse frames from any per-session queue; global `terminal_trade`; `resync` → 3-column hydrate; the lifecycle ring / `Resume` / `SnapshotRequired`; the 10 s 4008 kick; per-reconnect hydrate; `st-api /ws` (after verification); `WS_ENFORCE_VIEWPORT_DEFAULT` firehose machinery once `/pulse` is the only board path. |
| **Replace** | `sync{have}` → `resume{cursor}`; `seq` gap detection → tick gap detection; kick-on-Reliable-overflow → `user_resync`; raw-event replica → tick relay. |
| **Not built** | Per-session dirty sets for the Board; `sync → patch`; any Board-plane per-session data structure. |

## 24. Rollout (flag-gated, no big bang)
| Step | Goal | Flag | Success gate | Rollback |
| --- | --- | --- | --- | --- |
| 1 | Indexer `BoardPublisher`: `board:pulse` ticks + keepalive + snapshots, fenced epoch, 60/board, clock on pages | `ST_BOARD_PUBLISH` | tick contiguity 100 %; snapshot == page in prod shadow; tick size/rate as §8.2 | unset |
| 2 | Relay ring in `st-ws-server` fed by step 1 (evolving the Phase 2 cache); `/pulse` endpoint with `resume/catchup`; readiness probe | `WS_PULSE_PLANE` | synthetic client converges from any cursor; `board_tick_gap_total` repaired within ≤ 10 s; no COLD serving | unset ⇒ legacy `/ws` pulse path |
| 3 | FE Pulse Worker on `/pulse` | FE flag, canary | structural drops → 0 on the canary; launch publish → client p95 < 250 ms on a throttled client; steady-state HTTP hydrates → 0; no version regressions in beacons | FE revert |
| 4 | Session-socket clean-up: room `Trades` + seq, facts `since_id` + invalidation, per-user bot channels, `UserPositionTick` merge | per flag | pod `bots:events` ingest ∝ connected users; tape gaps repaired; orders panels stop polling | per flag |
| 5 | Retire legacy: global `terminal_trade`, ring/`Resume`, 4008 kick, hydrate-on-resync, `st-api /ws`, firehose machinery | proto bump | poll-driven recoveries → 0 | — |
| 6 (FUTURE) | SharedWorker; edge relay for the broadcast; caps tuning | per flag | tab telemetry; §19 | per flag |

## 25. Risks and open questions
- The indexer is the single Pulse publisher with a fenced epoch; its restart
  rate (13/7 d) makes the adoption gates load-bearing — a wrong gate holds
  last-good longer (visible), never serves empty.
- The 250 ms window adds ≤ 250 ms to launch visibility versus today's raw
  `new` frame; the FE already flushes at 200 ms, so this should be invisible —
  **to be measured by the beacons** (ASSUMPTION until then).
- Two sockets per tab double connection count (fine to 10 k); Cloudflare
  idle behaviour on the low-traffic Pulse socket must be verified (the 1 s
  keepalive tick covers it) (ASSUMPTION).
- Client stall causes remain **UNKNOWN** until beacons ship; the Worker
  neutralises them for the Board, it does not shorten them for the rest of
  the app.
- **Open:** whether Discover tables should ride `/pulse` from step 2 or
  stay on the Session socket until step 5 (both are correct; the former is
  cleaner, the latter smaller). **Open:** whether page order for
  `final_stretch` (bonding %) should be a client sort or a server `move` op
  (server order is authoritative for *which* 60; the sort key is public
  either way). **Open:** `st-api /ws` client count (verify before removal).
- Discipline: the ring must remain a coalescing ring with snapshot fallback.
  If it ever becomes an event log, this is the design rev 4 rejected.
- **Resolved (rev 5.1):** epoch monotonicity across a Redis restart / `INCR`
  failure — see §8.4 (era-takeover rule; fallback terms never published).
  Phase 1 review findings P1-A (pages behind `ST_BOARD_PAGES`, watermark at
  sample time), P1-B (publisher on the read runtime) and P1-C are implemented
  in PR #1681; `board_shadow` is the shadow consumer for §24 step 1.

## 26. Revision history and superseded concepts
| Rev | Model | Why superseded |
| --- | --- | --- |
| 3 | per-pod state replica + per-session dirty set + `sync{have}`; membership derived from events; `v = seq` | independent review (`realtime-ws-architecture-review.md`): four P0s — derived membership, seq not a version, no readiness/staleness, FE without version discipline |
| 4 | rev 3 + indexer `board_snapshot` on change, registry-assigned per-card `v`, cache state machine, FE latest-wins; one socket; typed per-session planes incl. Board dirty set | correct but still per-session and event-shaped for a broadcast; marking O(events × sessions); ~107 kB/s per session unaddressed until deltas; one socket keeps three head-of-line layers; bot ingest untouched |
| 4.1 | rev 4 with the cache bound fixed to 3 × 60 = 180 | bound kept in rev 5 |
| **5** | **indexer-published Board broadcast on `(epoch, tick)`; relays; Pulse socket + Worker; Session socket with per-plane contracts; per-user bot routing** | — |

**Rev 4.1 concepts REMOVED in rev 5:** per-session dirty sets for the Board;
`sync{have} → patch`; the WS pod deriving/re-computing board state from raw
`pulse:events`; `seq` as any ordering or gap primitive; the lifecycle ring /
cursor / `Resume` replay (already marked legacy) and any event-replay ring;
the single-WebSocket assumption; main-thread Pulse; the 4008 correctness
kick; `resync` → 3-column HTTP hydrate as the repair path; the "bridge lag ⇒
fleet resync" mechanism for the Board; whole-bus `bots:events` ingest as an
acceptable steady state; `MarketStateCache` as an event consumer (it survives
as the relay's lifecycle around a tick ring). **Kept unchanged:** the
production evidence, the root-cause statement, the state-vs-facts semantics,
`registry_ready`/shrink-guard/epoch gating, the 180-card bound, Redis Pub/Sub
without Streams.

Companion documents: `realtime-ws-architecture-review.md` (independent review
of rev 3), `prod-ws-observability.md` and `staging-ws-verification.md`
(measurement history).

---

# F. Final Decision

**1. Final architecture.** Option **C** — the indexer owns the current Pulse
board (3 × 60 = ≤ 180 cards) and publishes it as a broadcast of net
current-state diffs (`board_tick`, ≤ 250 ms on change) with periodic
checkpoints (`board_snapshot`, ~10 s) on a fenced logical clock
`(epoch, tick)`; WS pods relay it from a ≤ 15 s coalescing ring with the
Phase 2 lifecycle and adoption gates; clients run Pulse on a dedicated
WebSocket in a Web Worker, resume by cursor, and receive a merged catch-up or
a snapshot — always the current board; a separate Session WebSocket carries
token rooms (latest state + bounded tape with per-room seq), durable
id-ordered user facts, and merge-by-key user state, with bot traffic routed
per user. Redis Pub/Sub only. No Streams, no per-token keys, no event log, no
per-session board queues, never the 7-day registry in WS.

**2. Why it is correct.** The Board is state and a broadcast, so it is
delivered as identical state diffs on one clock from one publisher:
contiguity gives exact loss detection, snapshots give a floor, monotone
application gives convergence (§14), and a returning client receives the
present, never the past. Facts are the only events and they have a durable
row plus an explicit rehydrate signal. Readiness is a property of a warm,
non-rebuilding relay, so an empty registry can never masquerade as an empty
market. Isolation holds because the Board plane allocates nothing per
session beyond a cursor, and the planes never share a queue, a socket or a
thread.

**3. What changed from rev 4.1.** Delivery unit (per-session events → shared
ticks); ownership of Board state on the pod (derived → relayed); resume
(`have` → cursor); gap primitive (`seq` → tick); one socket → two, with a
Worker; bot ingest (full bus → per user); tape (global frames → room lane
with seq); facts (toast → durable + `since_id`). Kept: evidence, root cause,
semantics, gates, bound.

**4. Rollout gates.** §24. Step 3 (FE Worker) only after step 2 proves
convergence from any cursor on staging; step 5 only after structural drops
are 0 on a production canary for a full peak day.

**5. Exact success criteria.** Over a full peak day in production:
`ws_frames_dropped_total{class="structural"}` = 0 for the Board path (retired
metric) and `board_tick_gap_total` repaired within ≤ 10 s every time;
`ws_pulse_catchup_total{snapshot}` ≪ `{diff}`; steady-state `/pulse/*` HTTP
hydrates ≈ 0; launch publish → client p95 < 250 ms including a throttled
client; `ws_user_resync_total` ≈ 0 with every occurrence paired to a
rehydrate; pod `bots:events` ingest ∝ connected users; the original symptom —
two users on the same pod seeing a launch seconds apart — not reproducible on
a controlled slow client, and client beacons show launch-receive spread
across users collapsing to the tick scale.
