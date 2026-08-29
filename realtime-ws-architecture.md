# Realtime WebSocket Architecture — Final (rev 4.1)

> Final architecture from the original architects, reworked against the
> independent review (`realtime-ws-architecture-review.md`), the code at
> `origin/main` `9c91a1db` (the image in prod), and production telemetry
> re-queried for this revision (2026-08-29). Every claim carries one tag:
> **PROD** (measured), **CODE** (read), **TEST** (exercised), **DECISION**
> (ours), **ASSUMPTION** (unverified), **FUTURE** (scale-gated). No code was
> written or changed. The Final Decision is §F at the end.
>
> **rev 4.1 (2026-08-29) — cache-size requirement confirmed.** The WS
> current-state cache holds **only the current 60 tokens of each of the 3
> Pulse/Trenches boards: 3 × 60 = a maximum of 180 token cards per WS pod.**
> Not 200 per board, not the indexer's 7-day registry (~380 k–600 k cards,
> which stays in st-indexerd because the indexer needs it), no additional
> cache. The FE renders ~30 rows per column; the server-side board requirement
> is 60 per board. Every size, limit, warm-up and capacity figure below is
> restated on that basis. **Code note:** the Phase 2 publisher shipped in PR
> #1679 uses `LIMIT = 200` per board; it must be brought to 60 in a follow-up
> before the Phase 3 cache consumes it (no code changed in this revision).

---

## 1. Executive Summary

The product is a **current-state market interface**: boards of cards whose
membership and cells must converge to the indexer's truth, per client, as fast
as that client's link allows. It is not an event log. That semantic — confirmed
by the code's own data model — drives everything here.

The production defect is a **per-connection convergence-repair failure**
(CODE + PROD): one 256-frame buffer per session carries pulse, room, bot and
control frames; the newest frames are discarded when it fills; the `resync`
repair frame is queued *behind* the frames that filled it; and the FE, told by
a proto-2 server that it may trust that repair, has switched its steady poll
off. Repair therefore takes 3–6 s for a briefly-stalled client and 12–25 s for
a client that gets kicked, while a steadily-slow client sits in a permanent
drop → resync → hydrate loop. Firehose is not the cause (peak 1 session);
neither is Redis, the indexer, or a pod.

**Final architecture (DECISION): replicated current state with authoritative
board snapshots published by the indexer, a registry-assigned per-card
version, typed per-session delivery planes drained as current state, and
stateless `sync{have} → patch` reconciliation — with readiness and staleness
made explicit and observable.** It keeps the core the review approved, closes
its four P0 blockers by changing *who owns what* (indexer owns membership and
versions; the WS pod owns nothing authoritative; the client owns its `have`),
and brings the two workloads rev 3 ignored — **bot events (88 % of pod ingest)
and terminal trades (global fan-out)** — into the model with their own
semantics. One WebSocket, Redis Pub/Sub, no Streams, no per-token keys, no
event log, bounded memory everywhere — the WS board cache is **≤ 180 cards per
pod (3 boards × 60)**, never a copy of the indexer registry.

---

## 2. Product Requirements

1. **Convergence, not replay.** A client returning after 5 s or 2 h receives
   the *current* board and its *current* subscribed data, then live updates.
   Never a replay of what happened while away.
2. **No silent correctness loss.** A client must never *believe* it is current
   while showing a stale or empty board (P0-3), and no update may be reverted
   by an older one (P0-4). "Lossless" is defined per data class in §4.
3. **Isolation.** One slow client affects only itself; no unbounded server
   backlog for it.
4. **Money facts are facts.** Order fills, bot trades, balance changes must not
   vanish (today they can).
5. **Fresh:** a launch appears on a healthy client well under a second after
   the indexer sees it; board cells within one tick.
6. **Horizontal to ~10 k** without redesign; measured gates beyond.
7. Deployable behind flags with FE/BE skew in both directions.

---

## 3. Current System — verified facts that bind the design

| Fact | Tag |
| --- | --- |
| One `mpsc(256)` per session for pulse + room + bot + control; **drop the incoming (newest)** frame when full (`manager.rs` struct comment saying "drop oldest" is wrong) | CODE |
| `resync` sent through the same buffer; re-owed if refused; retried on the next successful pulse send, else `ping_all` 30 s; a room send does not flush it | CODE |
| Kick 4008 after ≥10 s continuously full; FE treats it as an ordinary close (jittered redial 1.5–15 s) then forced 3-column hydrate | CODE |
| FE steady poll skipped while open+visible on proto ≥ 2 (`WS_TRUST_RESYNC` default "1"); prod Vercel sets neither var → defaults | CODE + PROD |
| Gap detector disabled in viewport mode; hidden tab has **no** repair path (`trenches-store.ts:900-906` returns before the backstop) | CODE |
| Board membership = `page_new_fresh_in_sources` / `page_about_to_migrate_in_sources` / `page_migrated_served` (quality floor, metadata gate, liveness, `migration_anchored`, 7-day age-off, rank overflow); final-stretch **demotion emits no event** (`registry/mod.rs:4088-4123`); healed cards "emit nothing" (`:3864`) | CODE |
| `seq` is one process-global counter taken **before** the card is re-read (`seq_and_fresh`, `:2496`); "a frame may carry a newer state under an older seq" (`:4943`); `price_update` reuses its trade's seq (`redis_bridge.rs:146`); `TokenState.last_updated` exists but is wall-clock per write, not on the wire | CODE |
| `/ready` returns `"ok"` from bind (`st-ws-server/main.rs:228`); k8s probes are TCP; Redis subscriber loops reconnect with backoff and **emit no gap signal and do no re-warm** | CODE |
| `terminal_trade` is **not** a volatile kind (`is_volatile_pulse_kind` = `trade|price_update`) ⇒ routed to **every session**; the FE tape is fed by it; room `Trades` frames are decoded and discarded; no tape rehydrate on reconnect | CODE |
| Non-pulse `TradingEvent`s (bot/order/position/balance) are `resync_worthy = false` ⇒ dropped as volatile on a full buffer; `render_notification` → `_ => None` for `OrderFilled` ⇒ **no durable path** | CODE |
| FE hydrate/patch merge is field-wise `{ ...prev, ...r }` (`trenches-store.ts:522,571`); `live-mints-store` has no version/monotonic check | CODE |
| FE upserts by mint; column for a live card chosen client-side by `feedForState(phase)`; 60 rows kept / 30 rendered / virtualised | CODE |
| No per-IP/user/total connection cap, no inbound rate/size limits, per-token subs uncapped | CODE |
| `st-api` runs its own `WsManager` (`st-api/main.rs:1533`) whose `ws_event_loop_lagged_total` is in the millions/week (2.23 M on one pod) — pollutes the `ws_*` namespace | CODE + PROD |
| `/pulse/*` reads the watermark before the page; `discover_top` is published as a full ranked list on change (the template for board snapshots) | CODE |

## 4. Production Evidence (re-measured for rev 4)

| Signal | Value | Tag |
| --- | --- | --- |
| Concurrent sessions | avg ~13, peak 19 (24 h), 31 (7 d) | PROD |
| Firehose sessions | peak 1, usually 0 | PROD |
| **Pod ingest by channel (msg/s, one pod)** | `bots:events` **4,684** · `pulse:events` 278 · `price:updates` 204 · `room:events` 169 · wallet 1.5 ⇒ **88 % bots** | PROD |
| Pod network RX | **12.7 MB/s per pod** (×3 pods) | PROD |
| Frames sent, fleet | pulse 632/s · bot 160/s ⇒ ~105 frames/s/session, ~107 kB/s/session | PROD |
| Structural frames dropped | **12,706 / 24 h**; peak **1,246/min** (1-min resolution; rev 3's 271/min was 5-min) | PROD |
| Volatile frames dropped | ~63 k / 24 h | PROD |
| Queue depth (of 256), sampled every 30 s | p50 0 · p95 ~3.5 · p99 ~5–10; **≥1 % of samples at 255** | PROD |
| Slow-consumer kicks / session-expired reaps | 96 / 224 per 24 h | PROD |
| Publish → WS hop | p95 22 ms; create → publish p95 25 ms, **p99 373 ms** | PROD |
| WS CPU | 0.24 core/pod, 0 throttling; 3 pods on one node; HPA at max | PROD |
| Redis (post 08-28 migration) | 178 MB, 18 k keys, 5.8 k cmd/s (mostly PUBLISH); 90 subscriber reconnects / 7 d, none signalled | PROD |
| Indexer | 48.8 k cards now (rebuilt from ~0 on 08-28; was at the 600 k **indexer store** cap — the indexer's own 7-day registry, never replicated into WS); **13 container restarts / 7 d**; leader-epoch changes on most pods | PROD |
| Bridge lag | 1–3 fleet-wide `resync{bridge_lag}` / day, 14 k–256 k events skipped each | PROD (Loki) |
| Steadily-slow sessions | several pinned at `queue_depth=256` for 20+ min with 1,000–2,550 drops/min, never kicked; structural drops at `connection_age_secs: 0` (boot hydrate stalls the main thread) | PROD (Loki) |

## 5. Root Cause (final statement)

Two failure classes, one mechanism (CODE + PROD):

- **Transient stall** (GC, render, hidden tab, radio sleep): buffer fills in
  0.5–2 s; newest frames — launches — dropped; `resync` re-owed; delivered on
  the next successful send *behind up to 255 stale frames*; FE hydrates 3
  columns. **3–6 s** stale; if fully stalled ≥10 s: kick + redial + hydrate,
  **12–25 s**. The 30 s `ping_all` sweep is rarely the binding path (the kick
  pre-empts it) — rev 3 over-weighted it.
- **Steady slowness** (drains at ~60 % of arrival): a continuous drop → resync
  → hydrate (180 full-card applies on the main thread) → slower → drop loop;
  the board is a stale mixture the whole time. This is the case the final
  design fixes most decisively.
- The defect is the **drop-newest single buffer** plus **repair-behind-
  congestion**; the trigger is client-side drain stalls whose causes are
  **UNKNOWN** (no client telemetry; code points at synchronous decode in
  `onmessage` and the 180-card hydrate).

Also real, separately: fleet-wide holes from bridge lag (1–3/day) and silent
Redis subscriber reconnects (90/7 d), repaired today only by per-client full
hydrates; and `OrderFilled` with no durable path at all.

## 6. Data Semantics (per class — the basis for every delivery rule)

| Data | Nature | Authoritative source | Client needs | Coalesce | Reconstruct | Miss ⇒ | "Lossless" means | Tag |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Board membership (new / final-stretch / migrated) | **state** (a set + order) | indexer **page functions** — not the event stream | current set | set replace | `/pulse/*` | converge to current set | client set == server set within one drain | CODE |
| Token card | state | registry `by_mint` | latest card | latest per mint | `/pulse/*`, `registry:snapshot` | resend current | version never goes backwards | CODE |
| Price / MC / liquidity / counters / volumes | state (cells) | registry | latest cells | latest per mint | keyframe ≤10 s | resend current cells | same | CODE |
| Metadata | state | registry | latest | latest | page | resend | same | CODE |
| New-token / migration / final-stretch "events" | **membership transitions** | page functions | current membership + card | set op | page | add/move if still on board | not an event to preserve | DECISION |
| Eviction | membership removal (one of four removal paths) | page functions | current membership | set op | page | remove | same | CODE |
| Discover ranked boards | state (ordered list) | ranker (1 Hz, on change) | latest list | latest per board | `discover_top` | resend | same | CODE |
| Terminal tape | **bounded recent window** (200 rows, display-only) | RAM cap 200 → ClickHouse `pulse.trades` | complete *window* | none | `GET /terminal/{mint}/trades` | rehydrate window | window complete; not every historical row forever | CODE |
| Candles / stats / cohorts | state per bar / per mint | ClickHouse MVs + ring; `/candles` 2 s poll heals | latest | per bar | `/candles` | resend | same | CODE |
| Position / watch ticks | state per position (already shed-first at st-botd) | st-botd / st-api | latest per key | latest per key | DB | resend | same | CODE |
| **Money facts** (`OrderFilled/Failed`, `BotTradeOpened/Closed`, balance) | **facts** | Postgres (`bot_notifications`; **none** for `OrderFilled` today) | every fact | none | DB rehydrate | must be recoverable | every fact reaches the user or triggers a rehydrate; never silently dropped | CODE + DECISION |

Rules that follow: state planes deliver *current values keyed by identity*
and may coalesce freely; the tape is a bounded window repaired by rehydrate;
money facts are the only per-session **never-drop** queue in the system, and it
is tiny.

## 7. Resolution of the four P0 findings

### P0-1 — Board membership ownership → **ACCEPTED, redesigned**
- **DECISION:** the indexer publishes `board_snapshot{board, epoch, board_v,
  mints: [ordered, ≤ 60], cards_v: {mint → v}}` for `new`, `final_stretch`,
  `migrated` **on change, ≤ 1 Hz per board**, computed by the *same page
  functions* `/pulse/*` serves with **limit 60 per board** — exactly how
  `discover_top` already publishes ranked lists. `PageResponse` carries the
  same fields so warm-up and stream agree. Full list, not op-diffs:
  self-healing (no op-chain gaps), ≤ ~3 kB per board per change (60 mints +
  60 versions), and the WS pod diffs it locally. The 60 is the product's
  current-board requirement (rev 4.1); the HTTP page limit (`clamp 1..=200`)
  remains available to other callers but is **not** what the cache holds.
- The WS pod **stores** membership; it never derives it. `new`/`evict`/
  `migrated`/`final_stretch_entry` pulse frames continue to flow for cards and
  FE compatibility, but membership truth is the snapshot. Silent demotion,
  quality/metadata gate flips and time-driven age-off are therefore covered.
- FE: on proto 3 the column is taken from server membership ops in `patch` /
  `board_op`; `feedForState(phase)` remains the fallback for older servers.

### P0-2 — Versioning → **ACCEPTED, redesigned**
- **DECISION:** `v` = a **registry-wide monotonic u64 assigned under each card
  write** (one counter for all cards, so it is unique across mints and
  strictly increasing across evict/re-add of the same mint — closes race §17.7
  of the review). Carried on every card/cells frame, in `board_snapshot`
  (`cards_v`) and in `PageResponse`. `(epoch, seq)` stays as **stream identity
  only** (gap hints, tracing). `last_updated` **rejected** as the version: it
  is wall-clock, per-worker, and not monotonic under concurrency.
- Comparison everywhere (WS cache, FE stores, `sync` diff): order by
  `(epoch, v)`; equal ⇒ no-op; lower ⇒ ignore; different epoch ⇒ the newer
  epoch wins and all older-epoch state is considered stale (full patch).
- Handles: out-of-order frames (higher `v` wins regardless of arrival), multi-
  worker execution (counter taken inside the write), rapid updates, duplicate
  delivery (idempotent), pod restart (versions come from the indexer, not the
  pod), epoch change (namespace switch).

### P0-3 — Cache readiness and staleness → **ACCEPTED, redesigned (with one
change to the reviewer's proposal)**
- Cache state machine (DECISION):
  `COLD → WARMING → READY ⇄ STALE → REWARMING → READY`.
  - **WARMING:** subscribe to all realtime channels *first* (buffering
    frames), then `GET /pulse/{new,final_stretch,migrated}?limit=60` + discover
    boards (≤ 180 cards total), apply the pages, then apply the buffered
    frames with version compare. Sub-second (≤ 180 × ~2 kB ≈ 360 kB fetched).
  - **READY:** all subscriptions connected ∧ warmed ∧ `cache_age < 5 s`
    (age = seconds since the last applied pulse/board frame) ∧ epoch adopted.
    **Kubernetes readiness = READY** (replaces `"ok"` + TCP probe).
  - **STALE:** any subscription disconnected, or `cache_age ≥ 5 s`, or a
    `bridge_lag` resync received. Triggers REWARMING.
  - **REWARMING:** re-run warm-up; rate-limited to once per 10 s; on success →
    READY. Triggers: pubsub reconnect (today: nothing), `bridge_lag`, epoch
    change, age threshold, boot.
- **Empty/cold-registry protection (DECISION):** a re-warm is **adopted only
  if** the indexer reports `registry_ready` in `PageResponse` (snapshot
  restore complete ∧ `card_count ≥ floor`) and the new boards do not shrink
  by > 70 % versus last-good; otherwise the pod keeps **last-good** state and
  stays STALE. "The market is empty" is never inferred from a rebuilding
  registry.
- **Epoch monotonicity:** frames with `epoch <` adopted epoch are ignored;
  a higher epoch is adopted only through a successful (gated) re-warm.
- **Where I differ from the review:** the review suggests refusing `sync`
  while stale. **Rejected.** A stale-but-consistent last-good board is more
  useful than nothing; the pod **serves it and flags it**: every `sync` reply
  and a periodic `status` control frame carry `cache_age_ms`, `stale`,
  `epoch`; the FE renders a "delayed" indicator above 5 s. Only a **COLD** pod
  refuses traffic — and it is not Ready, so it receives none.
- Drift: membership drift is eliminated by P0-1; cells drift is bounded by the
  ≤10 s keyframe; a periodic re-warm is **not** a steady-state mechanism
  (rejected as the membership detector once snapshots exist) — it remains the
  boot/reconnect/epoch path only. `ws_cache_board_drift_total` compares
  snapshot vs page on each re-warm.

### P0-4 — Frontend version safety → **ACCEPTED**
- **DECISION:** `trenches-store` and `live-mints-store` apply **latest-wins by
  `(epoch, v)`** for hydrate rows, `patch` entries, `board_op`, `card` and
  cell frames; equal or lower ⇒ no-op; field-wise merges only within the same
  or higher version. Membership from server ops (proto 3).
- **Snapshot/patch boundary:** on (re)connect the client subscribes first and
  **buffers** live frames, sends `sync{have}`, applies the `patch`, then
  applies the buffered frames through the same version compare. Because
  frames in flight from a previous drain may arrive after the patch, version
  compare — not ordering — is the correctness guarantee (the server cannot
  retract frames already handed to the socket writer).
- Duplicates and out-of-order frames are absorbed by the compare; a live frame
  reflected in the patch is a no-op; a live frame newer than the patch is
  applied. **Convergence-safety argument:** every store value is the max-`(epoch,
  v)` value ever received for its key; the server's value for that key is the
  max the indexer ever assigned; deliveries are monotone in `v` per key or
  repaired by `patch`; hence the client converges to the server value and can
  never regress. ∎

## 8. Architecture (final)

```
Helius LaserStream ─► st-indexerd registry (authoritative: cards with version v,
                      pages = board membership, ranked boards; epoch per leader)
      │ pulse:events (cards/cells/kinds, seq+epoch+v)   board_snapshot (on change, ≤1 Hz)
      │ room:events (tape/bars, per-room seq)           bots:events (user-scoped)
      ▼ Redis Pub/Sub (unchanged; no Streams, no per-token keys)
┌───────────────────────────── st-ws-server pod ──────────────────────────────┐
│ MarketStateCache ≤180 cards (3×60) {COLD|WARMING|READY|STALE|REWARMING}      │
│   boards ← board_snapshot (3×60, stored, never derived) cards ← stream v-cmp  │
│   ranked ← discover_top        rooms ← latest bars/stats                     │
│   warm-up: subscribe → /pulse/*?limit=60 + boards (registry_ready) → apply   │
│ Fan-out: apply → mark dirty on interested sessions (index at gate)           │
│ per session (bounded by subscription: viewport ⊆ boards, ≤32 boards, ≤5 rooms│
│   ▸ MoneyFacts FIFO (≤64, never dropped; overflow ⇒ user_resync)   [facts]   │
│   ▸ DirtySet  {board:*, card:*, cells:*, ranked:*, pos:*, bars:*}   [state]   │
│   ▸ TapeBuffer per room (≤512 rows, per-room seq; overflow ⇒ room_sync)      │
│   ▸ Control (ping/pong/status/sync replies) — separate small queue           │
│   Drainer: woken by socket writability; order = control → money facts →      │
│     board membership → cards/cells (cell deltas, shared encoded frames per   │
│     (key, v, encoding)) → position ticks → ranked → tape                     │
└──────────────────────────────────┬──────────────────────────────────────────┘
                     one WebSocket per tab  ─ Cloudflare ─ browser
browser: decode → buffer-then-apply on connect → stores with (epoch,v) latest-wins
  sync{boards, viewport, rooms, have:{mint→(epoch,v)}} ⇒ patch{add,update,remove,
  ranked, cache_age, stale, epoch} ⇒ live;  room_sync ⇒ tape rehydrate;
  user_resync ⇒ orders/positions rehydrate;  status ⇒ "delayed" indicator
```

### 8.1 Delivery planes and their guarantees (DECISION)

| Plane | Contents | Structure | Overflow behaviour | Guarantee |
| --- | --- | --- | --- | --- |
| **Facts** | money facts (`OrderFilled/Failed`, `BotTrade*`, balances) | per-session FIFO ≤ 64 | overflow ⇒ `user_resync` (FE rehydrates orders/positions/balances from Postgres) | every fact delivered or explicitly rehydrated; never silent |
| **State** | board membership, cards, cells, ranked, position/watch ticks, bars/stats | per-session dirty set of typed keys ≤ ~300 | none possible (a set); latest value sent on drain | client == server for every key within one drain |
| **Tape** | terminal trade rows | per-room FIFO ≤ 512 with per-room seq | overflow ⇒ `room_sync` ⇒ window rehydrate | window complete |
| **Control** | ping/pong, `status`, `sync`/`patch` | small dedicated queue | never behind data | repair never imprisoned |

### 8.2 Dirty set — bounds and proofs (reassessed)
- Keys are **typed state keys** (`card:{mint}`, `cells:{mint}`, `board:{name}`,
  `ranked:{board}`, `pos:{id}`, `bars:{mint}`), never event IDs — DECISION:
  the drainer sends the *current* value for a key, so the key is the natural
  unit; event IDs would re-introduce a backlog.
- Max size = subscription cardinality: viewport ≤ 256 (CODE cap) but
  **viewport ⊆ boards enforced server-side** (mints not on a subscribed board
  are rejected) ⇒ card/cells keys ≤ 180 (3 boards × 60) + 3 `board:*` + ≤ 32
  ranked + ≤ 5 rooms + positions ⇒ **≤ ~300 keys, a few KB per session**
  (CODE caps + DECISION).
- Worst drain = ≤ 300 current frames (≤ 180 full cards ≈ 360 kB worst case;
  far less with cell deltas). 100 launches/s ⇒ ≤ 3 `board:*` keys + ≤ 60 card
  keys per board dirty; a token changing 100 k×/s ⇒ one dirty bit. 10 k
  off-board mints changing ⇒ **discarded at the pod** (not on any board ⇒ not
  cached, nobody marked).
- Marking cost, not size, is the scaling term: global keys mark every session
  (10/s × N, trivial); volatile keys need the interested set ⇒ O(sessions)
  scan today (400 × 1 k = 400 k checks/s, fine) ⇒ **SubscriptionIndex at
  ~300–1 k sessions** (FUTURE).
- Offline for hours ⇒ dirty set saturates at ≤ 300; TCP window fills; drainer
  waits; 90 s pong reap. No growth. Stuck dirty state is a bug class ⇒
  `ws_dirty_age_seconds` max gauge alert (> 30 s while writable).
- **Hidden cost accepted from the review:** frames must be encoded once per
  `(key, v, encoding)` and shared by `Arc` across sessions; the drainer must
  emit **cell deltas** for volatile keys (full cards only for `card:*`), or
  bytes and CPU per session rise instead of falling.

### 8.3 MarketStateCache — reassessed (rev 4.1 bound)
- Holds **the current boards only: 3 boards × 60 tokens = ≤ 180 token cards
  per pod** (`new` 60, `final_stretch` 60, `migrated` 60; ordered membership
  lists + the current card for each member, tagged `(epoch, v)`), plus the 20
  discover ranked lists (mint + score only, no cards) and per-room latest
  bars/stats for currently subscribed rooms. **≤ 180 cards × ~2 kB ≈ ≤ 0.4 MB
  per pod, independent of session count** (viewport ⊆ boards). A mint on two
  boards is stored once.
- **What it never holds (DECISION, product requirement):** not 200 cards per
  board; not the indexer's 7-day registry (~380 k–600 k cards — that store
  stays in st-indexerd, which needs it for its own pages, healing and
  reconciliation); no LRU or side cache of off-board mints; no additional
  cache of any kind. A card/cells frame for a mint that is not a current board
  member is **discarded** on arrival. Rev 3's "5 GB if viewports are disjoint"
  scenario is eliminated by construction.
- Populated by warm-up (§7 P0-3), updated by stream with `(epoch, v)` compare,
  invalidated/rebuilt by the state machine, validated by drift metrics.
- Per-pod eventual consistency; cross-pod skew bounded by hop latency + warm-up
  skew; **exported `ws_cache_age_seconds` per pod; alert on skew > 5 s.**
- Alternatives considered: (a) no cache, `sync` served by proxying `/pulse/*`
  — rejected: puts the indexer HTTP path on every reconnect and every repair
  (today's hydrate storms), and cannot serve cell deltas; (b) shared cache in
  Redis — rejected: adds Redis keys/reads on the hot path for a < 0.5 MB
  structure every pod can hold. **Per-pod replica wins.**

### 8.4 `sync → patch` — reassessed
`sync{boards, viewport, rooms, have:{mint → (epoch, v)}}` → under the cache
lock: `remove` = in `have` ∧ not in any subscribed board; `add` = on board ∧
not in `have`; `update` = both ∧ cache `(epoch,v)` > client's; plus current
ranked lists, room windows, position keys, `cache_age`, `stale`, `epoch`; the
session's dirty set is cleared at that instant. O(|have| + |boards|) ≤ ~360
set ops (`have` ≤ 180, boards ≤ 180). Scenario results (all yield **current correct state**, never replay):

| Gap / event | Result |
| --- | --- |
| 5 s · 30 s | small add/update/remove |
| 5 min · 30 min · 2 h | ≈ full board add + ≈ full `have` remove; ≤ 180 cards |
| Pod restart | client lands on a READY pod (readiness-gated) → diff |
| Redis outage / reconnect | pod STALE → serves last-good with `stale:true`; re-warm on reconnect → sessions marked dirty → converge |
| Indexer restart / epoch change | pod re-warms only when `registry_ready`; then full patch (versions incomparable across epochs) |
| Cold registry rebuild | pod keeps last-good (shrink guard), flags stale; adopts when ready |
| Cache rebuild mid-session | dirty-all after re-warm; clients converge with one drain |
| Rapid updates during `sync` | in-flight frames absorbed by client version compare |
| Membership change during `sync` | next `board_snapshot` marks `board:*` dirty |

## 9. Bot / user-scoped traffic (new in rev 4)
- **PROD:** `bots:events` = 4,684 of ~5,337 msg/s ingested per pod (88 %),
  yet only ~160 bot frames/s are delivered fleet-wide — pods deserialise the
  whole bus to deliver ~3 %.
- **DECISION (semantics):** position/watch ticks are **state** (already
  shed-first at st-botd) → `pos:*` keys in the dirty set. Money facts are
  **facts** → the per-session **MoneyFacts FIFO** (never dropped; overflow ⇒
  `user_resync`). `OrderFilled` gets a `bot_notifications` row (today
  `render_notification → None`), so the FE's rehydrate can find it.
- **Isolation (DECISION):** bot frames never enter the board dirty set or the
  data queue; drain priority puts money facts first and position ticks after
  board state, so a bot burst cannot starve a launch, and a launch burst
  cannot delay a fill notification.
- **Ingest (FUTURE gate):** route `bots:events` **per user** (`bots:events:
  {user}` subscribed/unsubscribed with sessions) before ~10 pods; at 3 pods
  the full-bus ingest is affordable (12.7 MB/s/pod) but it is the first thing
  that scales with pod count.

## 10. Terminal / trade traffic (new in rev 4)
- **CODE:** the tape is fed by global `terminal_trade` pulse frames (every
  session pays for every viewed token's trades, 10-min interest TTL); room
  `Trades` frames are decoded and discarded; no rehydrate on reconnect; rooms
  carry no sequence; three silent drop points.
- **DECISION:** one tape path — the **room lane**: `terminal_trade` is retired
  from global routing (routed per mint to room subscribers only); room `Trades`
  frames (coalesced 250 ms, ≤ 25 rows) carry a **per-room seq** and `dropped_n`;
  the FE orders by `(ts, signature)`, detects a seq gap or `dropped_n > 0` ⇒
  `room_sync` ⇒ `GET /terminal/{mint}/trades` (100 rows, RAM path when warm);
  **rehydrate on every reconnect/rejoin**. Bars/stats remain state keys.
  Chart candles keep their self-healing 2 s poll (CODE).
- Guarantee: the displayed window is complete; the tape is display-only and
  bounded (CODE: `TAPE_SNAPSHOT_CAP=200`), so no per-trade durability in the
  WS tier is required.

## 11. Slow-client model (final)
```
CONNECTED ──sync──▶ LIVE ──dirty age > 1 s──▶ LAGGING ──drain──▶ LIVE
LAGGING ──socket unwritable ≥ 10 s──▶ STALLED (metric; keep draining when writable)
any ──no pong 90 s──▶ DEAD (reap)      any ──money FIFO overflow──▶ user_resync (stay LIVE)
```
- No correctness kick: the 10 s 4008 is **retired**; a stalled socket costs
  one bounded dirty set + one small FIFO. Keep the 90 s pong reap (pong is
  answered from JS, so a wedged main thread is reaped).
- Drainer woken by **socket writability**, never by a timer (a tick would add
  latency for healthy clients); coalescing happens by key, not by time.
- Hidden tab: the socket stays open; the kernel buffer fills; the drainer
  waits; on `visibilitychange → visible` the FE sends `sync` if its last
  decoded frame is older than 5 s (closes the hidden-tab hole).

## 12. Backpressure by boundary

| Boundary | Behaviour |
| --- | --- |
| Chain → indexer | ingest queue; publish-lag metric (p99 373 ms observed) |
| Indexer broadcast → bridge | `tokio::broadcast` lag ⇒ `resync{bridge_lag}` ⇒ pods REWARM + dirty-all; **clients never poll** |
| Bridge → Redis | batched pipeline; unchanged |
| Redis → pod | pubsub mpsc 1024; disconnect ⇒ STALE ⇒ re-warm on reconnect (today: silent) |
| Pod → session | facts FIFO (never drop; overflow ⇒ rehydrate signal); state dirty set (latest wins); tape FIFO (gap ⇒ rehydrate); control separate |
| Session → socket → CF → browser | TCP; drainer waits on writability |
| Browser decode → store | version compare; (P3) rAF-batched applies |
| Store → UI | cell store + virtualisation (unchanged, already good — CODE) |

## 13. Multi-pod and failure model
- Pods are independent replicas of the same stream; `sync` is stateless; a
  client moving A → B reaches the correct state because B is READY (gated) and
  the diff is against B's current state. Conditions: readiness = READY;
  `ws_cache_age_seconds` skew alert; epoch monotonic per pod; re-warm
  rate-limit (split-brain: two epochs interleaved ⇒ at most one flip per 10 s,
  lower epoch ignored).
- Rolling deploy: SIGTERM → stop accept → close 4009 → clients `sync` onto
  READY pods; new pods warm **before** Ready; `terminationGracePeriod ≥ flush
  + 10 s`. Topology spread + anti-affinity (3 pods on one node today).
- Load balancing: `sessionAffinity: ClientIP` keys on Cloudflare edge IPs —
  irrelevant to correctness (stateless `sync`), relevant to balance; keep.
- `st-api`'s embedded `WsManager`: confirm it serves no clients and remove it
  (its lag counters pollute every `ws_*` query).

## 14. Redis
Pub/Sub only (PROD: 5.8 k cmd/s, mostly PUBLISH; 18 k keys / 178 MB after
the migration). **No Streams, no per-token keys, no cursor store, no
presence.** Facts the design carries: each WS pod pulls **12.7 MB/s**
(88 % bots) — every added pod adds that egress; Redis pubsub
`client-output-buffer-limit` can disconnect a slow subscriber and the loops
reconnect silently ⇒ the re-warm in P0-3 is mandatory. SPOF unchanged (warm
replica + promotion pending); under this design an outage freezes updates
*visibly* (`stale`) and converges on recovery. `registry:snapshot` (HGET per
mint) is a **fallback** card source for warm-up only.

## 15. Browser
- Keep: virtualised columns, cell-level store, 200 ms flush — the render path
  is already good (CODE). The expensive path is the **hydrate** (180 full-card
  applies on boot, every reconnect, every resync); this design removes it
  from steady state.
- Required now: `(epoch, v)` latest-wins (P0-4); `sync` on open and on
  visibility; tape rehydrate on rejoin; buffer-then-apply on connect; sampled
  **beacons** (per-launch receive/apply/render keyed by `(epoch, seq)`,
  `visibilityState`, long-task count, decode time p95, `tabs_open`).
- Deferred on evidence: rAF batching of applies (P3, cheap), Worker (only if
  measured apply cost > ~4 ms/frame), SharedWorker (only if tabs/user ≥ 1.5 at
  ≥ 1 k users), binary changes (msgpack already exists).

## 16. Security
Keep JWT + guest downgrade and the 256/32/5 caps. **Add:** per-IP and
per-user connection caps; inbound frame ≤ 64 kB; inbound ≤ 20 msg/s; `sync`
≤ 1/s burst 3 with `have` ≤ viewport cap; **viewport ⊆ boards** (reject
others); caps on per-token subs (uncapped today, each first `SubscribeTokenData`
costs a Redis PUBLISH); `resync`/`sync` per-session throttle ≥ 5 s in the
interim Phase 1. A malicious slow client then costs one dirty set, one 64-entry
FIFO, one socket.

## 17. Capacity (re-derived from PROD)

Base: 105 frames/s and 107 kB/s per session; 12.7 MB/s ingest per pod; fan-out
O(sessions) per event; 0.24 core per pod at ~4 sessions.

| Clients | Egress | Pod ingest (today's bus model) | First bottleneck | Mechanism |
| --- | --- | --- | --- | --- |
| 25 | 2.7 MB/s | 3 × 12.7 MB/s | none | — |
| 100 | 10.7 MB/s | 3 × 12.7 | none | — |
| 1,000 | **107 MB/s ≈ 0.86 Gbit/s** (~9 TB/day egress cost) | ~6 pods × 12.7 = 76 MB/s from Redis | **bytes/session; node NIC; egress cost** | cell deltas + tick coalescing (Phase 2, not later); SubscriptionIndex |
| 10,000 | ~1 GB/s | 30 pods × 12.7 = 380 MB/s — single-Redis pubsub saturates | **`bots:events` full-bus ingest; Redis output** | per-user bot routing (before ~10 pods); shard `pulse:events`; fewer bytes/session |
| 100,000 | ~10 GB/s | — | everything | fan-out tier + sharded ingest + SharedWorker; a different byte model |

Memory: cache ≤ ~0.4 MB/pod (≤ 180 cards); per session < 100 kB. Reconnect
storm at 10 k after a real indexer restart: worst case 10 k × a full 180-card
patch (~360 kB) ≈ 3.6 GB of egress burst if every client needed every card;
in practice `have` diffing sends only what changed, and jitter + the
registry-ready gate spread the rest.

## 18. SLOs (DECISION, tied to PROD)

| SLO | Target | Basis |
| --- | --- | --- |
| Launch, indexer publish → session send (healthy client) | p95 < 100 ms, p99 < 250 ms | hop p95 22 ms + one writable drain |
| Board convergence after a stall | ≤ one drain of ≤ 300 keys; p95 < 2 s | dirty set |
| Reconnect convergence (`sync`) | p95 < 1 s | one patch |
| Board **correctness**: client set == server set after convergence | 100 %; drift metric 0 | P0-1 |
| Version regression (an older value overwriting a newer) | 0 | P0-2/P0-4 |
| Money-fact loss | 0 (delivered or `user_resync`) | facts FIFO + durable row |
| Cache readiness | no `sync` served from COLD; STALE flagged within 5 s | P0-3 |
| Tape window | no unrepaired gap; rehydrate < 1 s | room seq + rehydrate |
| Isolation | fleet dirty-size p95 unchanged when any session lags | per-session structures |

## 19. Observability (what proves the system)
- **Counters/gauges (low-cardinality, add to Phase 0's):** `ws_resync_sent_
  total{reason}` (none exists today), `ws_cache_state{state}`,
  `ws_cache_age_seconds`, `ws_cache_epoch`, `ws_cache_warmups_total{reason,
  outcome}`, `ws_cache_board_drift_total{board}`, `ws_dirty_set_size`
  (histogram), `ws_dirty_age_seconds` (max gauge), `ws_drain_latency_seconds`
  (mark → sent, by plane), `ws_sync_total{outcome}`, `ws_patch_bytes`,
  `ws_money_fifo_overflow_total`, `ws_room_sync_total`, room drop counters,
  indexer `st_indexer_pulse_published_total{kind}` and
  `st_indexer_pulse_bridge_lagged_total` (tracing-only today).
- **Logs:** per-session lagging/stalled episodes (1/min), sync outcomes,
  rejected subscriptions. `session_id`/`user_id`/`mint` stay in logs.
- **Traces:** launch `(epoch, seq, v)` bridge publish → cache apply → session
  send (sampled), joined to the client beacon.
- **Attribution of "why late":** indexer `publish_lag` → hop → `drain_latency`
  (server stall) → beacon receive − server send (network incl. Cloudflare) →
  apply → render (client stall).

## 20. Failure matrix (final)

| Failure | Detect | Behaviour | Recovery | Loss? | Stale visible? |
| --- | --- | --- | --- | --- | --- |
| Slow / stalled browser | dirty age, LAGGING/STALLED | state coalesces; facts FIFO waits; tape gaps flagged | drain latest; `room_sync`; `user_resync` if FIFO overflowed | none | no |
| Hidden tab | — | buffer fills; drainer waits | `sync` on visible if > 5 s | none | no |
| WS disconnect / CF reset | close | — | `sync` on a READY pod | none | no |
| WS pod crash / deploy | pod down / 4009 | — | reconnect elsewhere + `sync`; new pods gated | none | no |
| Redis outage | subs down ⇒ STALE | last-good served, `stale:true` | re-warm on reconnect; dirty-all | none | **yes, flagged** |
| Redis pubsub buffer disconnect | reconnect counter ⇒ STALE | same | same | none | flagged |
| Indexer restart / epoch change | epoch, `registry_ready` | keep last-good until ready | gated re-warm; full patch | none | flagged while waiting |
| Cold registry rebuild | shrink guard | keep last-good | adopt when ready | none | flagged |
| Split-brain publishers | epoch < adopted | ignored | re-warm ≤ 1/10 s | none | — |
| Bridge lag (1–3/day) | `resync{bridge_lag}` | pods REWARM, dirty-all | one drain per session; **no client HTTP** | none | no |
| Launch burst | dirty size ↑ | bounded by boards | drain | none | no |
| Bot burst | facts FIFO / pos keys | isolated planes; facts first | `user_resync` on overflow | none | no |
| Trade burst (terminal) | tape overflow | `room_sync` | window rehydrate | none (window) | no |
| Reconnect storm | conns/s | rate-limited `sync` + jitter | — | none | no |
| Many tabs | conns ≫ users | N× cost | SharedWorker (gated) | none | no |
| Malicious client | caps / rate limits | bounded | reject over-cap | none | — |
| Mixed FE/BE versions | — | additive frames; old FE keeps hydrate path | — | none | no |
| Out-of-order / duplicate frames | — | `(epoch, v)` compare | — | none | no |
| Clock skew | dropped negative hop samples | metrics only | versions are counters, not clocks | none | no |
| Cache/registry cells drift | drift metric | ≤ keyframe (10 s) | keyframe | none | no |

## 21. Candidate architectures compared (final)

| | A. Improved event/queue (priority slot + hydrate) | **B. State replica + dirty set (rev 3)** | C. Snapshot/delta only (no pod cache; proxy `/pulse/*`) | D. Separate delivery planes only (no cache/sync) | **E. B + authoritative snapshots + versions + typed planes (rev 4)** |
| --- | --- | --- | --- | --- | --- |
| Membership correctness | client-side | **derived — wrong (P0-1)** | server | client-side | **indexer-published** |
| Version safety | none | seq — unsafe (P0-2) | none | none | registry `v` |
| Stale/empty cache guard | n/a | missing (P0-3) | n/a | n/a | state machine + gates |
| Slow client converges to latest | ❌ | ✅ | ✅ (via HTTP) | partial | ✅ |
| Money facts | dropped | ignored | dropped | possible | **never-drop FIFO + durable row** |
| Terminal fan-out | global | global | global | per-mint | **per-mint, room lane** |
| Repair cost | 3 HTTP hydrates | patch | HTTP per reconnect (storms) | hydrate | patch (no HTTP) |
| Bytes/session | same | same unless deltas | same | same | **cell deltas + shared frames** |
| Complexity | low | moderate | low | moderate | moderate (contained: `st-ws` + small indexer contract + FE stores) |
| Verdict | interim only | approved-with-changes | rejected (HTTP on hot path) | insufficient | **FINAL** |

## 22. Implementation phases (no code)

| Phase | Goal | Components | Flag | Tests | Metrics / success | Rollback |
| --- | --- | --- | --- | --- | --- | --- |
| **0** | Instrument the baseline | `ws_resync_sent_total`, indexer pulse counters, cache-age scaffolding, FE beacons (sampled) | — | metric unit tests | baseline SLO numbers exist | — |
| **1** | Interim repair unblocking | dedicated control queue for `resync`/ping; per-session resync throttle ≥ 5 s; `st-api` `WsManager` removal | `WS_CONTROL_LANE` | starvation test | drop→hydrate latency ≈ drain time; hydrate rate not increased | unset |
| **2** | Indexer contract | per-card `v` (registry counter) on all card/cells frames, `PageResponse`, `board_snapshot` publishing (page functions, **limit 60 per board**, ≤1 Hz), `registry_ready`, `OrderFilled` durable row, per-room seq + `dropped_n` | additive (old WS ignores) | version monotonicity tests; snapshot == page tests | `st_indexer_pulse_published_total{kind="board_snapshot"}` | revert publisher |
| **3** | `st-ws` state engine | `MarketStateCache` (**≤ 180 cards: 3 boards × 60**, nothing else) + state machine + readiness; DirtySet drainer (writability-woken, cell deltas, shared frames); MoneyFacts FIFO; room lane + `terminal_trade` per-mint routing; caps; viewport ⊆ boards | `WS_STATE_SYNC` (per-plane sub-flags) | parity harness old-vs-new; overflow-impossible; isolation; epoch/shrink guard; readiness | structural drops → 0; dirty age p99 bounded in bursts; cache age flat; no COLD serving | unset ⇒ 256 queue + Phase 1 |
| **4** | FE protocol | `(epoch, v)` latest-wins; buffer-then-apply; `sync{have}` on open/visible; `patch`/`board_op`; `room_sync` + tape rehydrate on rejoin; `user_resync`; `status`/delayed indicator; proto 3 | FE flag | store version tests; race tests | reconnect hydrate HTTP → ~0; zero regressions in beacons | FE revert (old path kept) |
| **5** | Retire legacy | ring/cursor/`Resume` (Phase 2 of the old plan), 4008 correctness kick, full-hydrate-on-resync, global `terminal_trade`, per-reconnect hydrate; keep hidden-tab `sync` | proto bump | — | poll-driven recoveries → 0 | — |
| **6** (FUTURE) | Scale gates | SubscriptionIndex (~300 sessions); per-user `bots:events` routing (before ~10 pods); tick batching; sharded `pulse:events` (Redis output); topology spread now | per flag | load tests 1×–10× | §17 | per flag |
| **7** (FUTURE) | Client | rAF batching; Worker / SharedWorker only on beacon evidence | FE flags | — | — | — |

Rollout gates: canary one pod at a time with HPA pinned; Phase 3 only after
Phase 2 is live in prod (the pod must receive `board_snapshot` and `v`);
Phase 4 only after Phase 3 proves structural drops → 0 on staging **and** a
controlled 30 s slow-client test converges to the exact current board (TEST,
to be re-run against the new engine).

---

# F. Final Decision

**1. Final architecture.** Option **E** — replicated current state per WS pod
(boards from indexer-published `board_snapshot`, cards from the stream with a
registry-assigned per-card version; **the replica is bounded to the current
3 boards × 60 = ≤ 180 cards and never mirrors the indexer registry**), a cache state machine that gates
readiness and makes staleness visible, typed per-session delivery planes
(money-facts FIFO never dropped; state dirty set drained as current cell
deltas; per-room tape with gap-rehydrate; separate control queue), and
stateless `sync{have} → patch` reconciliation with `(epoch, v)` latest-wins on
the client. One WebSocket. Redis Pub/Sub. No Streams, no per-token keys, no
event log.

**2. Why it is correct.** Every board datum is state (CODE); the design
delivers current values keyed by identity, so overflow cannot exist and a
returning client gets the current board, never history. Membership has one
owner (the indexer's page functions), so the WS replica and the client cannot
drift from what `/pulse/*` serves. Versions are assigned where the write
happens and are monotone per key, so no delivery order, duplicate, or race can
regress a value — the convergence proof in §7 (P0-4). The only facts in the
system (money) have a never-drop queue with an explicit rehydrate signal and
a durable row. Readiness is a property of cache warmth, so an empty or
rebuilding registry can never masquerade as an empty market. Isolation holds
because every per-session structure is bounded by that session's own
subscriptions.

**3. What changed from rev 3.** (a) Membership is stored from
`board_snapshot`, not derived from events. (b) `v = seq` replaced by a
registry-wide per-card counter; `(epoch, seq)` demoted to stream identity.
(c) A cache state machine with readiness, staleness flags, `registry_ready`
gating, shrink guard, epoch monotonicity and re-warm on every reconnect.
(d) FE latest-wins by `(epoch, v)` and buffer-then-apply. (e) Bot traffic
modelled: facts FIFO + durable `OrderFilled`; position ticks as state keys;
per-user routing as a gate. (f) Terminal: `terminal_trade` no longer global;
room lane with per-room seq and rehydrate on rejoin. (g) Capacity re-derived
from 12.7 MB/s/pod and 107 kB/s/session: cell deltas and shared encoded frames
move into Phase 3, the Redis gate moves to ~10 pods. (h) Cache bounded to
the current boards — 3 × 60 = ≤ 180 cards, < 0.5 MB (rev 4.1; rev 4 said
≤ 200/board ≈ 600) — the 5 GB scenario removed. (i) Drainer woken by writability,
not a tick. (j) Structural-drop numbers restated at 1-min resolution
(12.7 k/day, peak 1,246/min); the 30 s sweep de-emphasised in the timing.

**4. Findings accepted.** All four P0s; P1-5 (terminal), P1-6 (bot planes,
`OrderFilled` row), P1-7 (epoch monotonicity, re-warm rate limit, cold-registry
gate), P1-8 (caps), P1-9 (metrics), P1-10 (interim control lane with
throttle); P2-11 (cell deltas + shared frames, now in Phase 3), P2-12
(SubscriptionIndex gate, per-user bot routing, topology spread, `st-api`
`WsManager` removal); P3-13 (rAF, beacons, Worker on evidence); the corrected
production numbers; the observation that the 10 s kick, not the 30 s sweep,
binds the tail.

**5. Findings rejected and why.** (i) *Refuse `sync` while stale* — rejected:
a last-good, consistent, **flagged** board beats an empty screen; only COLD
refuses, and COLD is not Ready. (ii) *Periodic re-warm as the steady-state
membership drift detector* — rejected once `board_snapshot` exists: it would
put indexer HTTP back on a timer per pod; re-warm stays event-driven
(boot/reconnect/epoch/lag). (iii) *Either room lane or scoped
`terminal_trade`* — decided: room lane only; the global frame is retired
rather than scoped, to remove the duplicate path. (iv) *`registry:snapshot`
as a warm-up source* — accepted only as a fallback, not the primary (no order,
no watermark). (v) *Per-user `bots:events` routing before pods scale* — kept
as a gate at ~10 pods, not Phase 3: at 3 pods the full-bus ingest is
affordable and in-pod plane isolation already protects boards.

**6. Remaining risks.** Client stall causes remain **UNKNOWN** until beacons
ship (the design neutralises stalls; it does not shorten them). The indexer's
restart rate (13/7 d) makes the `registry_ready` gate load-bearing — if it is
wrong, pods hold last-good longer than they should (visible, not silent).
`board_snapshot` at ≤1 Hz introduces up to 1 s of membership latency versus
today's immediate `new` frame — mitigated by delivering the `new` card
immediately as a *card* and the membership op within the next snapshot (the
card appears; its column is confirmed ≤ 1 s later; FE fallback places it by
phase meanwhile). Migration surface in `st-ws/manager.rs` is real; the parity
harness and per-plane flags contain it.

**7. Required implementation phases.** 0 instrument → 1 interim control lane →
2 indexer contract (`v`, `board_snapshot`, `registry_ready`, `OrderFilled`
row, room seq) → 3 `st-ws` state engine → 4 FE protocol → 5 retire legacy →
6/7 gated scale and client work (§22).

**8. Production rollout gates.** Phase 1: `ws_resync_sent_total` visible,
hydrate rate not increased. Phase 2: `board_snapshot` observed in prod at the
expected cadence and equal to `/pulse/*` in a shadow comparison. Phase 3:
canary pod READY-gated; structural drops → 0 on the canary; dirty age p99
< 2 s during a launch burst; cache age < 5 s; staging slow-client test
converges to the exact board. Phase 4: reconnect hydrate HTTP → ~0; beacons
show no version regressions; then proto bump.

**9. Exact success criteria.** In production, over a full peak day:
`ws_frames_dropped_total{class="structural"}` = 0 and replaced by coalesce
counters; `ws_cache_board_drift_total` = 0; zero version regressions in
beacons; `ws_money_fifo_overflow_total` ≈ 0 with every overflow paired to a
`user_resync`; launch publish→send p95 < 100 ms; reconnect `sync` p95 < 1 s;
fleet dirty-size p95 unchanged while individual sessions lag; the original
symptom — two users on the same pod seeing a launch seconds apart — no longer
reproducible on a controlled slow client, and the client beacons show
launch-receive spread across users collapsing to the drain scale.
