# Realtime WS Architecture — Independent Review

> Independent review of `architect/realtime-ws-architecture.md` (2026-08-29).
> Method: four full code traces (indexer fan-out, `st-ws`/`st-ws-server`, `trenchers_fe`, terminal/tape path), ~60 Prometheus + Loki queries against `franktrench-production`, verbatim spot-checks of the buffer/drop/resync code. Code cited is `origin/main` (`9c91a1db`, the image running in prod) — the local checkout is byte-identical for the WS crates. No code was modified.
> Evidence tags: **CODE** / **PROD** (metrics or logs) / **TEST** / **DOC** / **INFERENCE** / **UNKNOWN**.

---

## 1. Executive Verdict

**APPROVE WITH REQUIRED CHANGES.**

The central idea — *replicate current market state per pod, keep a bounded per-session dirty set instead of an event queue, reconcile a returning client with a stateless `sync{have} → patch` diff* — is the right architecture for this product. It matches the data semantics (every board datum is state), it eliminates the overflow class rather than racing it, it is contained in `st-ws`, and it is strictly better than both the "minimal fix" (A) and the event-log family (C, including the withdrawn ring). The root-cause narrative is confirmed by code and production data.

It should **not be implemented as written**. Four correctness holes must be closed first:

| # | Blocker | Why it breaks the design |
|---|---|---|
| P0-1 | **Board membership has no single owner.** The doc has the WS pod derive `new`/`final_stretch`/`migrated` membership by applying `new/evict/migrated/final_stretch_entry` events. In code, membership is *not* those events: it is the output of `page_new_fresh_in_sources`, `page_about_to_migrate_in_sources`, `page_migrated_served` (quality floor, metadata gate, liveness windows, `migration_anchored`, 7-day age-off, silent final-stretch *demotion* that emits no event). The FE additionally decides a live card's column client-side from `phase`. A third derivation in `st-ws` will drift from both. | wrong board membership, "duplicate"/"missing" tokens after `sync` |
| P0-2 | **`v = seq` is not a per-card version.** `seq` is one process-global counter taken *before* the card is re-read (`seq_and_fresh`), on a multi-worker ingest runtime; the code itself documents that a newer card can carry an older seq. Downsampled `price_update` frames reuse the parent trade's seq. Latest-wins-by-seq will keep stale state until the next 10 s keyframe. | stale price/MC after reconnect; `sync` diff computes wrong direction |
| P0-3 | **Readiness / staleness are not designed.** Readiness today is a TCP probe and `/ready → "ok"`; Redis reconnects (90 in 7 d) produce *no* gap signal; a pod can be Ready with a cold or stale cache. The design says "warm before readiness" and "re-warm on reconnect" but neither exists and neither is specified (what is "stale"? who tells the client?). | clients converge to a stale replica and believe they are current |
| P0-4 | **The FE has no version discipline.** Hydrate overwrites newer live values field-wise (`{...prev, ...r}`, `applyRowToLiveStore` with no monotonicity check). `sync/patch` racing an in-flight drain needs latest-wins by version on the client or it reintroduces reverts. | visible price rewinds; patch/live ordering races |

And three things the document does not see:

1. **The pod's ingest is dominated by `bots:events`, not pulse.** Per pod: ~5.8k msg/s and **13.2 MB/s** from Redis, of which `bots:events` is ~5k msg/s (85 %); `pulse:events` is ~400/s. ~25 % of frames sent to a session are bot/position ticks. These share the same 256-slot buffer and are outside the doc's model ("user facts, out of scope"). `OrderFilled` has *no* durable backstop (`render_notification` returns `None` for it) and is dropped as "volatile".
2. **`terminal_trade` is a global frame.** The FE tape is fed by per-trade `terminal_trade` *pulse* frames, which `st-ws` routes to **every session** (never viewport-filtered). The room `Trades` frames the doc's "TapeBuffer" lane assumes are decoded by the browser and discarded. Every session pays for the tape of every token anyone is viewing (10-minute interest TTL).
3. **The indexer restarts ~4×/day** (26 leader-epoch changes in 7 d, 33 pods) and its registry was rebuilt from ~0 cards at the 08-28 migration (13k → 47k over 12 h; it had been at the 600k cap). "Indexer restart → re-warm → full patch" will faithfully converge every client to a near-empty board. Today's hydrate does the same, so it is not a regression, but a design whose only truth is "whatever the registry says right now" must gate on the registry's own readiness.

Ranked required changes are in §23; the recommended build order in §24. The single most valuable amendment is to **move board membership to the indexer** as a published, diffed board snapshot (exactly how `discover_top` already works) so that `st-ws` stores membership instead of deriving it.

---

## 2. What the architecture is trying to solve

A user watching the New-Token board sees a launch late (10–30 s, sometimes never until refresh) while another user on the same pod sees it instantly. The board is a *current state view*: the correct fix is to make every client converge to the server's current board as fast as its own link allows, independently of other clients, without replaying history. The doc proposes: per-pod `MarketStateCache` replica → per-session `DirtySet` + drainer → `sync{have}` ⇒ `patch` on (re)connect.

## 3. Current production problem (as measured by this review)

| Signal | Doc | Measured (this review, 24 h to 2026-08-29 11:15 UTC unless noted) | Tag |
|---|---|---|---|
| Concurrent sessions | avg ~14, peak 24 | avg 12.7, peak 19 (24 h), 31 (7 d) | PROD |
| Firehose sessions | peak 1 | peak 1, currently 0 | PROD |
| Structural frames dropped | 9,261 / 24 h, peak 271/min | **11,694 / 24 h**, peak **1,246/min** at 1-min resolution; 0 for the 8 low-traffic night hours | PROD |
| Volatile frames dropped | 46,899 | 63,259 | PROD |
| Queue depth (of 256) | p50 0 / p95 3.7 / p99 10; peak p99 255 | p50 0 / p95 3.5 / p99 4.6 (1 h); peak p99 **255**. Note: sampled per session only in `ping_all` every 30 s (`manager.rs:2298`) — "p99 = 255" means ≥1 % of 30-second samples caught a session full | PROD + CODE |
| Slow-consumer kicks | 104 / 24 h | 96 / 24 h (`slow_consumer`), plus 224 `session_expired` | PROD |
| Publish→WS hop | p95 22 ms | p95 21.8 ms; indexer create→publish p95 25 ms, **p99 373 ms** | PROD |
| Per-session delivery | ~130 frames/s, 100 KB/s | 931 frames/s fleet ÷ ~9 sessions ≈ 105/s (pulse 671/s + **bot 213/s**); 107 KB/s/session | PROD |
| WS CPU | ~22 % of 1 core | 0.24 core/pod, 0 throttling, 22 MB RSS; 3 pods on one node (`aks-apparm-…-vmss000004`) | PROD |
| WS event-loop lag | 0 | 0 on `st-ws-server` (no series). The 3.4 M/7 d on this metric is from **st-api's embedded `WsManager`** (`st-api/src/main.rs:1533`), a separate finding | PROD |
| Redis | ~1 GB, 292k keys, 4.5k cmd/s | **Stale.** Redis pod was replaced ~2026-08-28 22:00 UTC (dataarm8 migration): now 173 MB, 17.6k keys and growing; 6.3k cmd/s (5.7k `PUBLISH`/s); 79 MB/s output to 117 clients | PROD |
| Tracked tokens | ~380k | **Stale.** Prod registry rebuilt from ~0 at the same time: 46.7k cards at review time, was at the 600k cap before (`DEFAULT_CARD_STORE_MAX`, `registry/mod.rs:2185`) | PROD + CODE |
| Indexer restarts | "indexer restart" treated as rare | 13 container restarts, 26 leader-epoch changes, 33 distinct pods in 7 d | PROD |
| Bridge lag resyncs | not quantified | ~1–3/day, each `skipped` 14k–256k events → a **fleet-wide** `resync` → every client does a 3-column hydrate (Loki: `pulse bridge: receiver lagged`) | PROD |
| Redis subscription reconnects | not quantified | 90 in 7 d (55 clustered at 08-23 03:18), **no gap signal emitted on any of them** | PROD + CODE |

What a dropping session looks like in prod (Loki, `st_ws::manager` WARN, 24 h): mostly `class=volatile`, `queue_depth=256`, `subscription_mode=viewport`; several sessions pinned at 256 for 20+ minutes with 1,000–2,550 drops/min (e.g. session `9d017917…`, user `9854490b…`, 00:45–01:05 UTC) — **never kicked** because they drain just enough to reset the 10 s streak. Also structural drops at `connection_age_secs: 0` — the boot burst (hydrate + first render) stalls the main thread while the buffer fills.

So the doc's characterisation — a per-connection convergence problem, not fleet throughput — is **confirmed**. Two refinements: (a) "stall" is not only a 0.5–2 s hiccup; steadily-slow sessions exist and are the worst case for the current design (continuous resync → hydrate loop); (b) fleet-wide holes also exist (bridge lag 1–3×/day, silent Redis reconnects) and are currently repaired only by the same per-client full hydrate.

## 4. Evidence validation

Every claim in the doc's "Verified facts" table (§3) was checked against code. All hold, with these corrections and additions:

| Claim | Verdict | Evidence |
|---|---|---|
| One `mpsc(256)` for pulse + room + control | **CODE ✅** | `main.rs:77` → `manager.rs:1507`; pulse `:2245`/`:1972`, room `:1891`, ping `:2310`, acks, `resync` `:1347`, `Connected` `:1512` all share it. The struct doc-comment at `manager.rs:1000` ("drop oldest") is **wrong**; the code drops the incoming (newest) frame |
| `resync` re-owed if refused; backstop `ping_all` 30 s | **CODE ✅** with caveat | `flush_resync` `manager.rs:1333-1377`; retried at `:1988`, `:2258`, `:2309`. A successful **room** send does not flush; `ping_all` skipped when 0 sessions |
| Kick ≥10 s continuously full, 4008 | **CODE ✅** | `SLOW_CLIENT_DISCONNECT_AFTER` `:80`, `note_drop` `:855-863`, `CLOSE_CODE_SLOW_CONSUMER` `:56` |
| FE poll off when open + visible + proto ≥ 2 | **CODE ✅** | `trenches-store.ts:935-936`, `gap-detector.ts:119-133`, `env.ts:275/300`; prod Vercel does not set `VITE_FEED_POLL_MS`/`VITE_WS_TRUST_RESYNC` → defaults (2000 / "1"). Resolves the doc's UNKNOWN |
| Gap detector disabled in viewport mode | **CODE ✅** | `trenches-store.ts:630-632`; `prime()` is dead in the shipping config |
| Structural global, volatile viewport-scoped; full card on `new`/`metadata_update`/keyframes | **CODE ✅** | `manager.rs:501-503`, `:2116`; `broadcast.rs:71-229`. **Addition:** `terminal_trade` and `discover_top` are also global-routed (`discover_top` board-filtered) |
| `/pulse/*` watermark before page | **CODE ✅** | `http_server.rs:291-302` and all 8 other call sites |
| FE upserts by mint, evicts by mint, 30 rows/column | **CODE ✅** | `MAX_ROWS=60` kept, `DISPLAY_ROWS=30` rendered (`trenches-store.ts:130,139`); virtualised (`virtual-token-rows.tsx:80-102`, overscan 10). **Addition:** membership for live frames is decided client-side by `feedForState(phase)` (`pulse.ts:17-61`); New and About-to-Migrate overlap by design |
| No connection caps; one socket per tab; no Worker | **CODE ✅** and understated | no per-IP/user/total cap, no inbound rate limit, no frame-size limit, no middleware (`main.rs:226-237`); per-token subs uncapped (`manager.rs:1660,1674,1691`) |
| Registry ~380k, cap 600k | cap **CODE ✅**; 380k **stale PROD** | see §3 |
| seq process-local monotonic; epoch boot-millis | **CODE ✅** with the caveat in P0-2 | `registry/mod.rs:2477-2479`, `:2447`; send order ≠ seq order acknowledged at `registry/mod.rs:4944-4948` |
| `~85 %` of trades → `price_update` | **DOC**, not a constant | emergent from `1/(10 s × trade rate)`; hot mints ≫ 85 %, mints trading < 0.1/s get 0 % (`redis_bridge.rs:118-124`) |
| "Indexer, Redis, pods ruled out" | **partly** | for the per-session symptom yes; but fleet-wide bridge-lag resyncs (1–3/day) and silent Redis reconnects are real, separate loss sources |
| Cloudflare part of the drain pipe | **INFERENCE** | no measurement exists; needs the send-vs-receive delta beacon the doc proposes |

Contradictions inside the current code/doc base that the design should not inherit:
- `gap-detector.ts:114-117` and `docs/trenches-feed.md:583` promise a hidden-tab backstop poll; `trenches-store.ts:900-906` returns before it runs. **A hidden tab has no repair path** until it becomes visible.
- `rooms.rs:948-951` describes FE gap-rehydrate "via seq/epoch" for room frames; `RoomFrame` carries neither (`rooms.rs:704-741`).
- `broadcast.rs:51-55` says the FE detects seq gaps and rehydrates; the bridge's quality-floor filter (`redis_bridge.rs:427-429`) silently drops frames *with their seq* in normal operation, and the FE does not gap-detect anyway.
- `fanout/trenches_row_bridge.rs` (464 lines) is never started; `st-ws-server` and `st-api` still subscribe to its channels.

## 5. Current architecture validation (root cause)

The mechanism the doc describes is real (CODE, verbatim at `manager.rs:2241-2275` and `:1333-1377`). The *timing* attribution is partly INFERENCE and should be restated:

- `resync` is retried on the **next successful pulse send**, i.e. the moment the client frees one slot — not "when it drains". It is then appended **behind up to 255 queued (stale) frames**. Repair latency for a recovering client ≈ stall + (256 ÷ client drain rate ≈ 2–3 s at ~100 f/s) + 3 parallel `GET /pulse/*` + a 200 ms flush ≈ **3–6 s**.
- For a client fully stalled ≥10 s: kick (4008) + 1.5–15 s jittered redial (`ws.ts:788-806`; 4008 gets no special handling, `ws.ts:1556-1560`) + forced 3-column hydrate ≈ **12–25 s**. This, not the 30 s `ping_all` sweep, is the 10–30 s tail. The sweep is only reachable if no pulse frame succeeds for 30 s, which the 10 s kick pre-empts.
- For a *steadily* slow client (drains at, say, 60 % of arrival rate — observed), the loop is continuous: full → structural drop → resync behind 256 frames → hydrate (3 HTTP, ~144 kB, 180 full-card applies on the main thread) → main thread busier → still full → repeat. The board is a stale mixture the whole time. This is the case the proposed design fixes most convincingly.
- The `drop newest` policy is the real defect: a stalled client works through 256 obsolete frames while the launch it needed was discarded.
- Why clients stall is **UNKNOWN** (no client telemetry, `ws.ts` has no `performance.now`). Code evidence points at the main thread: `trenches-store.ts:369-378` cites "[Violation] 'message' handler took 2306ms"; decode (`JSON.parse`/msgpack/`inflateSync`) runs synchronously in `onmessage` (`ws.ts:1492-1544`); the hydrate applies 180 ~70-field cards; hidden tabs are timer-throttled and never repair.

Verdict on §6 of the doc: root cause **confirmed**; replace "imprisoned behind the very congestion it is meant to repair" with the concrete latencies above.

## 6. Data-semantic review

| Data | Needs every event? | Needs latest? | Reconstructible? | Coalescable? | Authoritative store | Miss ⇒ | Notes from code |
|---|---|---|---|---|---|---|---|
| Board membership (`new`/`final_stretch`/`migrated`) | no | **yes** | yes, from the indexer's page functions | set op | indexer registry **pages**, not the event stream | client must add/remove to match current page | membership = `page_*_in_sources` output incl. quality floor, metadata gate, liveness, `migration_anchored`, 7 d age-off, `about_to_migrate` sorted by bonding %, **silent demotion** with no event (`registry/mod.rs:4088-4141`). Not derivable from events alone |
| Token card (`new`, `metadata_update`, keyframe `trade`, `migrated`, `final_stretch_entry`) | no | yes | yes (`/pulse/*`, `registry:snapshot` HGET) | latest per mint | registry `by_mint` | resend current | needs a **per-mint version**; today there is none (`last_updated` is not on the wire) |
| Price / MC / liquidity / counters / volumes | no | yes | yes | latest per mint | registry | resend current cells | `price_update` reuses the trade's seq (`redis_bridge.rs:146-147`); volatile, viewport-filtered per session but the pod receives all |
| Metadata | no | yes | yes | latest | registry | resend | full card frame, global |
| New-token event | no (it is a membership add + card) | yes | yes | set op | registry page | add if still on the board | |
| Migration / final stretch | no | yes | yes | set op | registry page | move column | FE decides column from `phase` today; overlap New/ATM is intended |
| Eviction | no | yes | yes | set op | registry page | remove | `evict` is one of **four** removal paths (evict frame, 7 d age-off, rank overflow > 60, reconcile non-membership) — `trenches-store.ts:432-445, 527-535` |
| Discover ranked boards | no | yes | yes | latest list | ranker (1 Hz diff, publish on change, 20 boards × 200) | resend list | already modelled as state — the template for P0-1 |
| Terminal tape | **bounded window** | n/a | yes: RAM `TAPE_SNAPSHOT_CAP=200` then ClickHouse `pulse.trades` (72 h window, ≤200) | no | ClickHouse (≤1 s flush lag) | rehydrate window | FE keeps 200 rows, arrival order, dedupe by signature, **no rehydrate on reconnect** (`use-trades.ts:87-89`), `dropped_n` never read. Display-only by design (`http_server.rs:760-761`) |
| Candles | no | latest bar | yes | per bar | ClickHouse MVs + ring | 2 s poll heals | `trenchers-datafeed.ts:1342, 2992-3010` — chart is self-healing already |
| Position ticks (`BotPositionTick`, `UserPositionTick`, `BotWatchUpdate`) | no | yes | yes | latest per position | st-botd / st-api | resend | shed-first at source (`st-botd/src/events.rs:157-160`); **state, not events** — belong in the same model |
| Money facts (`OrderFilled/Failed`, `BotTradeOpened/Closed`, balances) | **yes** (each is a fact) | — | from Postgres | no | Postgres (`bot_notifications` for bot events; **nothing** for `OrderFilled`, `types.rs:3883`) | rehydrate | dropped as `volatile` today (`manager.rs:1936`); orders list polls 15 s, toast + chart order-line lost |

Conclusion: the doc's "everything on the board is state" is **correct**. Its "user facts have their own contracts" is **DOCUMENTATION** that the code does not honour for `OrderFilled`. And "terminal tape rides the room lane" is **wrong today**: it rides global `terminal_trade` pulse frames.

## 7. MarketStateCache review

**Ownership.** Authoritative = indexer registry. The cache must be a replica of *what the registry serves* (pages), not of what it emits. See P0-1.

**What must it hold?** Boards (3 × ≤200 mints, order) + cards for board mints + discover lists (20 × 200 ids) + per-room latest bars/stats. Today the FE viewport is the union of the three column snapshots (≤90 mints, `trenches-store.ts:326-336`), i.e. **viewport ⊆ boards**. Make that a server rule (ignore viewport mints not in the cache) and the cache is bounded by boards alone: ~600 cards × ~2 kB ≈ **1–2 MB per pod**, independent of session count. The doc's "5 GB if all viewports disjoint" scenario is eliminated by construction; do not build LRU-of-non-board-mints.

**Consistency model.** Per-pod eventual consistency, freshness = hop latency (p95 22 ms) while healthy. Cross-pod divergence is bounded by hop latency + warm-up skew unless one pod's subscription is down — then unbounded until it reconnects (backoff up to 30 s, `redis_bridge.rs:28-34`) and re-warms. Requires a **cache age** signal (seconds since last applied pulse event) exported as a metric, included in `sync` replies, and used for readiness.

**Versioning.** Do not use `seq` (P0-2). Options, in order of preference: (1) registry-assigned per-mint monotonic `v` incremented under the card write and carried on every card/cells frame and in `PageResponse`; (2) `last_updated` micros from the registry, same placement. Either also fixes the FE hydrate-revert race (P0-4). Keep `(epoch, seq)` only as a stream identity/gap hint.

**Recovery / warm-up.** `GET /pulse/{new,final_stretch,migrated}?limit=200` (server max, `http_server.rs:266-268`) + discover boards + apply every buffered live frame received during the fetch (idempotent with versions). Warm-up is sub-second; it must precede Ready. Also re-warm on: Redis subscription reconnect (today: nothing), `bridge_lag` resync, epoch change, and periodically (30–60 s) as long as membership is derived in the pod (unnecessary once P0-1 is done).

**Drift detection.** Compare pod board membership with the indexer page every N s (the periodic re-warm *is* the detector); export `ws_cache_board_drift_total`. Cells drift is bounded by the 10 s keyframe.

**Cold start / serving wrong state.** Today's `/ready` is `"ok"` from bind (`main.rs:227`) and k8s uses a TCP probe. A cold pod under the doc would serve empty boards and answer `sync` with "remove everything". **Blocker** until readiness = subscribed + warm + age < threshold.

**Multi-pod.** Independent replicas are fine because recovery is a diff against a *fresh* replica; the design must make "fresh" observable (age) and refuse `sync` (or answer with `stale: true`) when it is not.

**Indexer restart with a cold registry.** `st_indexer_card_count` went 401k → 13k on 08-28 22:00 and the leader epoch changed 26 times in 7 d. On epoch change the design re-warms and patches every client toward the new registry's boards. If the registry restored its snapshot (`persistence/snapshot.rs`, 1 s cadence) the boards are intact; if it did not (as on 08-28), clients lose their board. Gate re-warm on an indexer readiness signal (snapshot-restore-complete / `card_count` above a floor / a `ready` field on `/pulse/*`), and rate-limit re-warms (split-brain, §16).

## 8. Dirty-set review

Bounds (CODE caps): viewport ≤ 256 (`MAX_PULSE_MINTS_PER_SESSION`), discover boards ≤ 32, rooms ≤ 5, plus 3 pulse boards ⇒ **≤ ~300 keys per session**, a few KB. With viewport ⊆ boards the practical size is ≤ 90 mints.

1. Bounded: yes, by subscription cardinality, provided marks are only recorded for keys the session subscribes to and un-subscribed keys are dropped on subscription change.
2. Worst case: all ~300 keys dirty ⇒ one drain of ≤300 current frames (~250 kB at today's ~800 B/frame; less with cell deltas).
3. Many tokens subscribed: capped at 256; enforce viewport ⊆ boards.
4. Launch burst (100 `new`/s): 100 membership marks + ≤100 card marks per subscribed session; board membership is itself capped, so a slow client receives at most the board, never the burst.
5. One token changing 100,000×: one dirty bit; the drainer sends the current card once per drain cycle.
6. 10,000 tokens simultaneously: only board/viewport members mark; off-board changes are applied to the cache (or ignored if not retained) and mark nobody.
7. Bottleneck: **marking cost**, not dirty-set size. Structural events must mark every subscribed session: 10 structural/s × N sessions — trivial. Volatile events must find interested sessions: without an index this is O(sessions) per event (as today's scan): 400 `price_update`/s × 1,000 sessions = 400k checks/s per pod — fine; ×10k = 4M/s — the doc's SubscriptionIndex gate at ~300–1k is right.
8. Malicious client: 256-mint viewport, 32 boards, 5 rooms = bounded; `sync` rate-limit + `have` cap as the doc says. Add per-token-sub caps (uncapped today) and viewport ⊆ boards.
9. Offline for hours: dirty set saturates at the subscription size; TCP window fills; the drainer waits; pong timeout (90 s) reaps. No growth.
10. Stuck dirty state: possible only by bug (drainer not woken on mark or on socket readiness). Require `ws_dirty_age_seconds` max gauge + alert; a session with dirty age > 30 s while its socket is writable is a defect.

**Hidden cost the doc omits:** frames today are encoded once per event and shared by `Arc` across sessions (`manager.rs:349-362`, test at `:3443`). A drainer that emits "current state per session at drain time" must not re-serialize per session. Cache the encoded frame per `(card, version, encoding)` and share it; invalidate on version bump. Otherwise CPU per session rises ~10× at 1k sessions.

## 9. Sync/patch review

`sync{boards, viewport, rooms, have:{mint→v}}` → `patch{add[], update[], remove[]}` computed under the cache lock with the dirty set cleared atomically. With **per-card versions** and **server-owned membership** this is correct for every gap length; cost O(|have| + |board|) ≈ 200–400 set ops; bytes = the diff.

Scenario test:

| Gap | Result | Correct? |
|---|---|---|
| 5 s / 30 s | small add/update/remove diff | yes |
| 5 min / 30 min / 2 h | ≈ full board add + ≈ full `have` remove; ≤ 200 cards | yes; never replays launches that aged off |
| Pod restart | client lands on a warm pod (readiness gated) → diff | yes if P0-3 |
| Indexer restart | epoch differs → versions incomparable → full patch | yes, but see cold-registry caveat (§7) |
| Split-brain (two epochs interleaved) | cache flip-flops → repeated full patches | **needs** epoch monotonicity in the pod (§16) |
| Redis outage | `sync` against a stale cache returns a stale-consistent board | acceptable **only if** the reply carries `cache_age` and the FE shows "delayed" |
| Mixed FE/BE versions | old FE ignores `patch`; keeps hydrate path | yes (additive frames) |

Races that can produce wrong boards under the doc as written (all closed by P0-1/P0-2/P0-4): a card with newer state under an older seq is rejected as stale; a client-side `feedForState` placing a card in a column the server page excludes (quality floor / metadata gate) yields a "phantom" card the patch will not remove because the server never had it; a `sync` answered while a previous drain's frames are still in flight without version checks on the FE reorders updates.

Duplicate token: impossible if the FE upserts by mint (it does). Wrong ranking: ranking is client-side sort (`trenches-store.ts:205-228`) over server-provided fields — unchanged by the design.

## 10. Slow-client review

Under the design a slow client costs a bounded dirty set, receives membership ops then latest cards on each drain, and converges at its own rate. This removes the resync→hydrate loop that today's steadily-slow sessions sit in (§5), which is the single biggest user-visible win. The 10 s correctness kick is rightly retired; keep the 90 s pong reap (pong is a JSON control frame answered from JS, so a blocked main thread is reaped — good).

Two requirements: (a) the drainer must be woken by socket writability, not by a timer, or "one drain per tick" becomes latency for healthy clients; (b) cell-level coalescing needs the drainer to send *cells* for dirty viewport mints, not full cards, or the per-session byte rate does not fall.

## 11. Reconnect review

Today: every reconnect = forced 3-column hydrate (`trenches-store.ts:1000-1012`); ~45 connects/h fleet; 4008/4009 are treated as ordinary closes. Under the design: `sync` on open, no HTTP. The FE already replays subscriptions on open (`ws.ts:1453-1489`); `have` is the union of the three column maps (≤180 mints).

Reconnect storm (deploy, CF reset): N × `sync` on the WS pods, each a set diff — cheap; egress ≈ N × diff bytes, small unless the boards changed. Keep client jitter. The indexer sees **zero** HTTP from reconnects — a large win versus today (3 GETs per reconnect per tab, plus 2.5 s launchpad-filter polls while `liveRows.length === 0`, `use-launchpad-filtered-feed.ts:149-191`).

Hidden tab: no repair today. Under the design the socket stays open; the browser throttles JS but the kernel buffer fills, the drainer waits, and on visibility the client drains current state. Add: on `visibilitychange → visible`, send `sync` if `lastDecodedFrameAt` is older than a threshold (cheap belt-and-braces).

## 12. Browser review

Facts (CODE): one socket per tab, main thread; msgpack (+ optional inflate) decoded synchronously in `onmessage`; store applies batched at 200 ms (`TRENCHES_FLUSH_MS`, `LIVE_MINTS_FLUSH_MS`), tape 150 ms; per-cell `useSyncExternalStore` so a price tick re-renders one cell (`live-mints-store.ts:203-231`, `live-cells.tsx`); columns virtualised (`@tanstack/react-virtual`, overscan 10, ≤30 items, ~12–18 mounted); viewport ≤90 mints regardless of scroll. Message rate ≈ 105 frames/s per session (~80 pulse, ~25 bot), ~107 kB/s. No frames/s, decode-time or apply-time telemetry exists.

Assessment: the render path is already good. The expensive path is **hydrate**: 180 full cards → `reconcileAll` → 180 `applyRowToLiveStore` → column rebuild, executed on boot, every reconnect, every `resync`, and by the launchpad-filter poller — exactly when the client is already behind. The design removes it. rAF batching of applies is a fine P3; a Worker is not justified by evidence; a SharedWorker is gated on tab telemetry that does not exist — agree with the doc. What *is* justified now: sampled client beacons (receive/apply/render per launch keyed by `(epoch, seq)`, `visibilityState`, long-task count).

One FE correctness item is required regardless (P0-4): latest-wins by version in `trenches-store`/`live-mints-store`.

## 13. Terminal / trade review

Product semantics from code: the tape is **display-only, bounded (200 rows), best-effort**, and the chart heals itself from `/candles` every 2 s. Nothing accumulates trades client-side; volumes/PnL come from server stats. So the terminal user needs the *latest state* plus a *complete recent window*, not every trade. The doc's "TapeBuffer + `room_sync` → rehydrate window" is the right model.

But the doc's assumptions about the current path are wrong and the fix is cheap:
- The tape is fed by `terminal_trade` **pulse** frames (`use-trades.ts:123-137`), which are per-trade, un-coalesced, and **global-routed** to every session (`manager.rs:2116`, `docs/trenches-feed.md:563-566`). The indexer emits them for any mint with `interest` in the last 600 s (`interest.rs:19`). Cost per session = Σ trade rate of every viewed token. This is the one fan-out that scales with *what other users are doing*. **Route `terminal_trade` per mint (room or viewport).** The design's `SubscriptionIndex` cannot help while the frame is global.
- Room `Trades`/`Bar` frames are published, forwarded, decoded and discarded (`use-terminal-fast-paint.ts:23, 54-105`); `dropped_n` is never read. Either the tape moves to the room lane (coalesced 250 ms, ≤25 rows/frame, `dropped_n` → rehydrate) or the room lane stops sending them.
- Tape rows carry `ts` + `signature`, no slot; FE keeps arrival order. Order by `(ts, slot?, signature)` on insert.
- No tape rehydrate on reconnect (`use-trades.ts:87-89`): trades during a disconnect are permanently missing. Add rehydrate on open (100-row GET) — the RAM path serves it without ClickHouse when ≥ limit rows are warm (`http_server.rs:787-796`).
- Room frames have no sequence (`rooms.rs:704-741`) and three uninstrumented drop points (`rooms.rs:1065, 1113`, `drain_frames`). Add a per-room counter so the FE can detect a hole.

None of this breaks the board work; it must simply be scheduled (P1) rather than assumed.

## 14. Redis review

Pub/Sub only for the realtime path (`PUBLISH` 5.7k/s, `XADD` ≈ 0) — confirmed; keep it. Facts the doc should carry:
- Redis fan-out output is **79 MB/s** to 117 clients; each WS pod pulls **13.2 MB/s**, of which `bots:events` ≈ 85 % by message count. Every additional WS pod adds ~13 MB/s of Redis egress and ~5.8k deserialisations/s of mostly-irrelevant bot ticks. The doc's "≈4.6 MB/s × pods" undercounts by ~3×, and the sharding gate ("≥20–30 pods") should be re-derived from 13 MB/s/pod and, more importantly, from **routing `bots:events` per user** (or at least per shard) before pods scale.
- `client-output-buffer-limit pubsub` (Redis default 32 MB hard / 8 MB-60 s soft) will disconnect a slow subscriber; the subscriber loops reconnect silently (`redis_bridge.rs` all loops) with **no re-warm and no client signal**. 90 reconnects/7 d. The design's "re-warm on reconnect" must be built; it does not exist.
- Redis is a SPOF with a warm replica and manual promotion (memory: not yet applied). Under the design an outage freezes updates but clients converge on recovery; the stale window must be visible (cache age).
- `registry:snapshot` (HASH, gzip JSON per mint, 1 s cadence, `persistence/snapshot.rs:69`) is a viable **card** source for warm-up (`HGET` per mint) but has no board order and no watermark; use it only if `/pulse/*` is unavailable.

## 15. Multi-pod review

Per-pod replicas of the same stream, stateless `sync`: correct and simplest. Conditions: readiness gated on warmth; cache age exported and compared across pods (alert on skew > 5 s); epoch monotonic per pod; re-warm rate-limited. LB `sessionAffinity: ClientIP` keys on Cloudflare edge IPs (`services.yaml:98`), so affinity is weak and uneven — irrelevant to correctness under stateless `sync`, relevant to load balance. HPA max 3, all on one node: add topology spread (doc agrees). `st-api` also runs a `WsManager` that lags millions of events/week (`ws_event_loop_lagged_total` on `st-api-*` pods) — confirm it serves no clients and remove it, or it will mislead every future investigation.

## 16. Failure analysis

| Failure | Today | Under the design (with required changes) | Residual |
|---|---|---|---|
| Slow browser / stall | structural drop → resync behind 256 → hydrate; steady-slow = loop | dirty set; converges on drain | none |
| Slow network | same | same | none |
| Hidden tab | socket open, no repair until visible | drainer waits; `sync` on visible | none |
| Mobile suspension | 90 s reap, reconnect + hydrate | reap, reconnect + `sync` | none |
| WS disconnect / CF reset | reconnect + 3 HTTP | `sync` | none |
| WS pod crash | reconnect elsewhere + 3 HTTP | `sync` on a warm pod | new pod must be gated Ready |
| Deploy (4009) | reconnect + hydrate storm on indexer | `sync` storm on WS pods (cheap) | jitter |
| Redis outage | feed frozen, **no signal**; reconnect silent | cache age ↑ → `stale` in `sync`, FE indicator; re-warm + dirty-all on recovery | stale window visible |
| Redis slow | hop ↑ | hop ↑ | — |
| Redis pubsub buffer disconnect | silent hole | re-warm on reconnect | — |
| Indexer restart (~4×/day) | epoch change ignored by WS; FE hydrates on next resync/reconnect | re-warm + full patch; gate on registry readiness | cold-registry boards |
| Indexer split-brain | two epochs interleaved, unfenced publish | epoch-monotonic pod + re-warm rate limit | brief flip |
| Bridge lag (1–3/day, 14k–256k skipped) | fleet-wide resync → every client hydrates | pod re-warm; sessions marked dirty; no client HTTP | — |
| Launch burst | peak 1,246 structural drops/min | bounded by board size; coalesced | — |
| Reconnect storm | indexer HTTP spike | WS set-diffs | — |
| Mixed versions | — | additive frames | — |
| Cache drift | n/a | periodic re-warm + drift metric; or eliminated by indexer-published boards | — |
| Out-of-order / duplicate updates | FE has no version check; hydrate reverts | per-card version, latest-wins | — |
| Lost Redis messages | invisible | invisible until re-warm (≤60 s) or keyframe (10 s) | bounded staleness |
| Malicious subscription | uncapped per-token subs; no conn caps | caps + viewport ⊆ boards + `sync` rate limit | — |
| `bots:events` overload | st-botd sheds 94 M/7 d at source; WS drops as volatile | out of the doc's scope — **must be included** (§23 P1-6) | — |

## 17. Race-condition analysis

1. **Seq vs state order** (`registry/mod.rs:4944-4948`): newer card under older seq. Any "newer if seq greater" rule keeps stale state until the next keyframe. Fix: per-card version (P0-2).
2. **Warm-up vs live**: frames arriving during the `/pulse/*` fetch must be buffered and applied after the page with latest-wins by version; with `seq` alone the watermark-before-page ordering is insufficient because of (1).
3. **`sync` during an in-flight drain**: frames from the previous dirty set are already in the socket buffer; the patch follows them. Safe only with client-side latest-wins (P0-4). Alternatively, the server must drop the session's undelivered frames before answering `sync` — impossible with an mpsc already handed to the writer task; so the FE rule is the fix.
4. **Silent membership changes**: final-stretch demotion emits no event (`registry/mod.rs:4088-4141`); quality/metadata gating flips membership without an event; 7-day age-off is time-driven. A pod deriving membership from events is wrong until re-warm. Fix: indexer-published board snapshots (P0-1) or periodic re-warm.
5. **Epoch flip-flop**: split-brain publishers interleave epochs (`leader.rs:17-24`, publish unfenced). Fix: pod accepts only epoch ≥ current; re-warm at most once per 10 s; ignore frames from a lower epoch.
6. **Subscription change mid-drain**: viewport shrink while dirty keys reference removed mints → drop those keys under the same lock as the subscription update.
7. **Evict then re-add** (mint recycled, `evict_terminal_card`): a `remove` followed by `add` of the same mint with a *lower* version (new registry entry) — version must be per (mint, generation) or the registry must never restart a mint's version below its last value; simplest: version = registry-wide monotonic counter assigned per card write (not per event), which is unique and monotonic across cards too.

## 18. Security review

Existing surface (CODE): no per-IP/user/total connection cap; no inbound rate limit; no inbound frame-size limit; guest downgrade on any auth failure (`ws_route.rs:120-141`); `SubscribePrice/Wallet/TokenData` uncapped with a Redis `PUBLISH` per first `SubscribeTokenData` (`manager.rs:1693`); viewport whole-set replace at any rate.

Under the design the new abuse levers are `sync` (O(have + board)) and viewport-driven dirty marking. Both bounded by: `sync` rate limit (1/s burst 3), `have` ≤ viewport cap, viewport ⊆ boards (reject others), 256/32/5 caps kept, plus the missing generic caps (per-IP ≤ N, per-user ≤ M, inbound ≤ 64 kB, inbound ≤ 20 msg/s). A slow or malicious client then costs one dirty set and one socket. Cloudflare origin lockdown exists at the LB; keep it.

## 19. Capacity analysis

Measured base (PROD): per session ≈ 105 frames/s ≈ 107 kB/s (~80 pulse + ~25 bot); per pod ingest 5.8k msg/s ≈ 13.2 MB/s; fan-out O(sessions) per event; WS CPU 0.24 core at ~4 sessions/pod.

| Clients | Egress (today's 107 kB/s) | Pod ingest (today's model) | Fan-out checks/s per pod (no index, 3 pods) | First bottleneck |
|---|---|---|---|---|
| 25 | 2.7 MB/s | 3 × 13 MB/s | 5.8k × 8 ≈ 46k | none |
| 100 | 10.7 MB/s | 3 × 13 MB/s | 5.8k × 33 ≈ 190k | none |
| 1,000 | **107 MB/s ≈ 0.86 Gbit/s** | 6 pods × 13 MB/s = 78 MB/s Redis egress | 5.8k × 170 ≈ 1M | **node NIC + Azure egress cost** (~9 TB/day ≈ $450–800/day at list rates); SubscriptionIndex needed |
| 10,000 | 1.07 GB/s | 30 pods × 13 MB/s = 390 MB/s Redis egress — Redis single-thread pubsub saturates | — | **bytes per session** and **`bots:events` full-bus ingest** |
| 100,000 | 10 GB/s | — | — | requires a different byte model (cells-only deltas, tick batching, per-user bot routing) before any fan-out tier |

Consequences for the design:
- The dirty-set drainer only lowers bytes if it emits **cell deltas** for volatile keys and coalesces per tick; full-card resends would raise them. Make cell-delta frames part of Phase 2, not a later gate.
- `terminal_trade` global routing and `bots:events` full-bus ingest are the two scaling defects the doc does not list; fix both before 1k.
- Cache memory is trivial (§7). Dirty sets are trivial. Reconnect-storm `sync` cost at 10k ≈ 10k × diff; after a real indexer restart the diff is the whole board (≈ 90 cards × 800 B × 10k ≈ 720 MB burst), ~4×/day at today's restart rate — spread with jitter and gate on registry readiness.
- Indexer HTTP load drops to pod warm-ups only.

## 20. Observability review

The proposed metric set is right and low-cardinality. Add, because they are missing today:
- `ws_resync_sent_total{reason}` — **no counter exists** for the legacy resync path; `ws_sessions_behind` is a 30 s gauge sampled after the debt is usually discharged.
- `ws_cache_age_seconds` (per pod), `ws_cache_epoch`, `ws_cache_warmups_total{reason}`, `ws_cache_board_drift_total{board}`.
- `ws_dirty_age_seconds` max gauge and `ws_drain_latency_seconds` histogram (mark → sent).
- Indexer: `st_indexer_pulse_published_total{kind}` and `st_indexer_pulse_bridge_lagged_total` — today tracing-only (`redis_bridge.rs:354, 484`), so "the bridge is dropping events" cannot be alerted on.
- Room lane: counters at the three silent drop points.
- Keep `session_id`/`user_id`/`mint` out of Prometheus; they belong in the throttled WARN logs (already present) and in sampled client beacons joined by `(epoch, seq)`.

With those, "why did this user see this token late" decomposes as: indexer `publish_lag` → hop (`structural_delivery_latency`) → `drain_latency` (server-side stall) → beacon receive/apply/render (client-side stall) → Cloudflare = beacon receive − server send. The doc's attribution model then works.

## 21. Red-team findings

**Correctness (5)**: (1) membership derived from events ≠ page membership; (2) `v = seq` keeps stale state; (3) `sync` against a cold/stale cache removes the user's board; (4) FE field-wise hydrate/patch application reverts newer data; (5) evict/re-add with version reset.

**Scalability (5)**: (1) per-session bytes (107 kB/s) — the drainer must send cell deltas; (2) `terminal_trade` global fan-out grows with viewed tokens; (3) `bots:events` full-bus ingest per pod (13 MB/s, 85 % of messages); (4) per-session serialization in the drainer unless encoded frames are shared per `(card, version, encoding)`; (5) marking cost without an index above ~1k sessions.

**Operational (5)**: (1) readiness = TCP probe; (2) Redis reconnect with no re-warm/no signal; (3) indexer restarts 4×/day with a possibly cold registry; (4) `st-api`'s embedded `WsManager` lagging millions/week and polluting the `ws_*` metric namespace; (5) three WS pods on one node, HPA at max.

**Races (5)**: §17 items 1, 3, 4, 5, 7.

**Assumptions needing proof (5)**: (1) that clients stall mainly on the main thread (no telemetry); (2) that a 1-tick drain keeps p95 < 100 ms at 1k sessions (needs a load test); (3) that Cloudflare adds no material stall (no measurement); (4) that boards from `/pulse/*` at `limit=200` are sufficient for `sync` at any viewport (FE keeps 60/col, displays 30 — yes, but discover boards are 200 each); (5) that Redis pubsub output at 30 pods × 13 MB/s is within a single Redis's capacity (it is not — shard or route first).

## 22. Old vs proposed

| Scenario | OLD (prod today) | PROPOSED (with required changes) | Failure mechanism removed |
|---|---|---|---|
| Normal client | frame per event, ~105/s | ≤ one current frame per dirty key per tick | none needed |
| Slow client (stall 1–3 s) | newest frames dropped; resync behind 256 stale frames; 3 HTTP; 3–6 s stale | dirty marks; converges on drain; 0 HTTP | drop-newest + repair-behind-congestion |
| Steadily slow client | continuous drop/resync/hydrate loop; board a stale mixture | converges continuously at own rate | resync storm |
| Launch burst | peak 1,246 structural drops/min | bounded by board; coalesced | overflow |
| Reconnect (any) | 3 HTTP + full apply | `sync` diff | indexer HTTP per reconnect |
| 30-min absence | 3 HTTP, replace board | patch ≈ board | same result, cheaper, no history |
| WS pod restart | hydrate storm on indexer | `sync` on warm pods (readiness-gated) | indexer spike |
| Redis outage | frozen, silent, no repair on reconnect | frozen with visible staleness; re-warm on recovery | silent gap |
| Bridge lag | fleet-wide client hydrate | pod re-warm only | client HTTP storm |
| Browser stall / hidden tab | no repair while hidden | drain on wake | hidden-tab hole |
| Terminal | global `terminal_trade` to all; no tape rehydrate | per-mint tape lane; `room_sync`/rehydrate | unbounded tape fan-out (once P1-5 is done) |
| Multi-pod | stateless relay | stateless replica | none; adds readiness/age |
| Scaling | O(sessions) fan-out; 107 kB/s/session | index at ~300; cell deltas cut bytes | needs the byte work to matter |

## 23. Required changes

**P0 — correctness blockers**
1. **Board membership owned by the indexer.** Publish `board_snapshot{board, epoch, v, mints[]}` for `new`/`final_stretch`/`migrated` on change (1 Hz diff, like `discover_top`, `registry/mod.rs:10059-10088`), computed with the same page functions `/pulse/*` uses. `st-ws` stores it; never derives it. Also send the ordered list in `PageResponse` (already is) so warm-up and stream agree.
2. **Per-card version** assigned by the registry on every card write; carried on every card/cells frame, `board_snapshot`, and `PageResponse`. Replace "v = seq" throughout the design. Keep `(epoch, seq)` as stream identity only.
3. **Readiness and staleness.** Pod Ready ⇔ all realtime subscriptions connected ∧ cache warm ∧ `cache_age < T`. Re-warm on every subscription reconnect, on `bridge_lag`, on epoch change (gated on an indexer-ready signal, rate-limited), and periodically until (1) lands. `sync` reply carries `cache_age`; FE renders a "delayed" state above a threshold.
4. **FE latest-wins by version** in `trenches-store`/`live-mints-store` for hydrate, patch and live frames; membership taken from server ops in patch, `feedForState` retained only as the pre-patch fallback for old servers.

**P1 — production reliability**
5. Route `terminal_trade` per mint (room subscription or viewport), never global; make the tape ride one lane (room `Trades` with `dropped_n` → rehydrate, or `terminal_trade` scoped), add tape rehydrate on reconnect and `(ts, signature)` ordering.
6. Bring user-scoped events into the model: position/watch ticks are state keys (latest per position) in the dirty set; money facts (`OrderFilled/Failed`, `BotTrade*`, balances) go in a small per-session never-dropped FIFO whose overflow emits `user_resync` (FE rehydrates orders/positions), and `OrderFilled` gets a `bot_notifications` row (today `render_notification → None`).
7. Epoch monotonicity in the pod + re-warm rate limit (split-brain), and the "cold registry" gate.
8. Caps: per-IP, per-user, inbound frame size, inbound message rate, `sync` rate, `have` size, viewport ⊆ boards, per-token subs.
9. Metrics in §20, especially `ws_resync_sent_total`, cache age, dirty age, indexer pulse counters.
10. A Phase-1 "priority control slot" is fine but throttle per-session resyncs to ≥ 5 s apart, or unblocking the repair simply raises the hydrate rate for steadily-slow clients.

**P2 — scalability**
11. Cell-delta frames + tick coalescing in the drainer (not a later gate); shared encoded frames per `(card, version, encoding)`.
12. `bots:events` per-user (or per-shard) routing so WS pods stop ingesting the full bus; SubscriptionIndex at ~300 sessions; topology spread; remove `st-api`'s idle `WsManager`.

**P3 — optimisation**
13. rAF/idle batching of store applies; sampled client beacons; Worker/SharedWorker only on measured triggers (agree with the doc).

## 24. Recommended implementation order

0. **Instrument (1–2 days):** `ws_resync_sent_total`, indexer pulse counters, cache-age scaffolding, sampled FE beacons. Establish the baseline the SLOs will be judged against.
1. **Indexer contract (small, contained):** per-card version on all card frames and pages; `board_snapshot` publishing. Backward compatible (additive fields, new kind ignored by old WS).
2. **`st-ws` Phase 2 behind `WS_STATE_SYNC`:** `MarketStateCache` (boards from snapshots, cards from stream, warm from `/pulse/*`), dirty-set drainer emitting today's frame shapes (so an unchanged FE keeps working), readiness gating, re-warm on reconnect/epoch/bridge-lag, epoch monotonicity. Parity harness old-vs-new as the doc proposes. Success: structural drops → 0, dirty-age p99 bounded in bursts, cache age flat.
3. **FE version discipline + `sync/patch`:** latest-wins store; `sync` on open and on visibility; hydrate HTTP → ~0.
4. **Terminal lane (P1-5) and user-event lanes (P1-6).**
5. **Caps and remaining metrics (P1-8/9).**
6. **Retire legacy:** ring/cursor/`Resume`, 10 s kick, full-hydrate-on-resync, per-reconnect hydrate; keep the hidden-tab `sync`.
7. **Gated:** cell deltas + SubscriptionIndex at ~300 sessions; `bots:events` routing before ~10 pods; sharding/fan-out tier on measured Redis egress.

Defer: Streams/rings/cursors (rejected, agree), Worker/SharedWorker, second socket, snapshot-on-reconnect from the indexer.

## 25. Final verdict

**APPROVE WITH REQUIRED CHANGES.** The architecture selects the correct primitive — state replication with bounded per-session dirty sets and stateless diff reconciliation — for a product whose board is a current-state view, and the production evidence (11.7k structural drops/day concentrated in a few pinned sessions, hop p95 22 ms, firehose ≈ 0) supports both its diagnosis and its choice over A and C. It must not ship until board membership has one owner (the indexer), cards carry a real per-card version, pods gate readiness on cache warmth and expose staleness, and the FE applies latest-wins by version. Independently of the board design, `terminal_trade` global routing and the `bots:events` full-bus ingest are the two scaling defects to fix before the first real growth step, and `OrderFilled` needs a durable path today.

---

### Appendix A — key code citations

- Session buffer and drop: `crates/st-ws-server/src/main.rs:77,191`; `crates/st-ws/src/manager.rs:1507, 2241-2275, 1971-2005, 1333-1377, 1386-1422, 2297-2330, 2392-2409`
- Classification: `manager.rs:501-503, 523-528, 2116`; `crates/st-indexer/src/fanout/broadcast.rs:382-391`
- Caps and absence of caps: `manager.rs:27,35,41,1660,1674,1691,1714-1723`; `main.rs:226-237`; `ws_route.rs:120-145`
- Redis ingest and reconnect: `crates/st-ws-server/src/redis_bridge.rs:19,28-34,77-82,96,184,248-265,341-375,871-931`
- Readiness: `main.rs:226-227`; `k8s/frankfurt/apps/st-ws-server.yaml` (tcpSocket probes)
- Indexer seq/epoch/version: `crates/st-indexer/src/registry/mod.rs:2077,2446-2447,2472-2503,4944-4948`; bridge `fanout/redis_bridge.rs:66,71,118-124,146-147,222,241-248,352-402,427-437`
- Boards/pages: `registry/mod.rs:1998-2015,4081-4141,4448-4476,9145-9273,9396,9575,9704,10059-10088`; `http_server.rs:266-268,291-317,343-376`
- Leader/split-brain: `crates/st-indexer/src/leader.rs:10-52`; `bin/st-indexerd.rs:1242-1305`
- Rooms/tape: `crates/st-indexer/src/terminal/rooms.rs:50,704-741,892-942,947-962,1046-1085,1109-1114`; `terminal/interest.rs:19`; `terminal/trades.rs:26-28,62-68,113-144`
- FE socket/store: `trenchers_fe/src/lib/ws.ts:755-806,1252-1256,1359-1489,1492-1544,1556-1565,1761-1798,1833`; `src/store/trenches-store.ts:130-197,205-228,303-336,385-475,504-549,562-586,630-677,755-775,894-1012`; `src/store/live-mints-store.ts:83-231`; `src/lib/pulse.ts:17-61,383-408`; `src/lib/gap-detector.ts:42-133`; `src/lib/env.ts:230,275,300-303`
- FE terminal: `src/hooks/use-trades.ts:20,56-137`; `src/lib/terminal-trade.ts:271-321,393`; `src/hooks/use-terminal-fast-paint.ts:23,54-105`; `src/lib/tradingview/trenchers-datafeed.ts:1342,2948-3010`
- User events: `manager.rs:433-517,1927-1936`; `st-botd/src/events.rs:140-175`; `st-common/src/types.rs:3251-3884`; `st-api/src/main.rs:233-236,1533,1611-1640`

### Appendix B — production queries used (franktrench-production, 2026-08-29 ~11:15 UTC)

`sum(increase(ws_frames_dropped_total[24h])) by (class)` · `max_over_time(sum(rate(ws_frames_dropped_total{class="structural"}[1m]))[24h:1m])*60` · `histogram_quantile(0.5|0.95|0.99, sum(rate(ws_session_queue_depth_bucket[24h|1h])) by (le))` · `max_over_time(histogram_quantile(0.99, sum(rate(ws_session_queue_depth_bucket[5m])) by (le))[24h:1m])` · `histogram_quantile(0.95, sum(rate(ws_structural_delivery_latency_seconds_bucket[24h])) by (le))` · `sum(increase(ws_forced_disconnects_total[24h])) by (reason)` · `max_over_time(sum(ws_sessions_by_subscription_mode) by (mode)[24h:1m])` · `sum(rate(ws_bus_messages_total[1h])) by (channel)` (and `{pod=~"st-api.*"}`) · `sum(rate(ws_frames_sent_total[1h])) by (kind)` · `sum(rate(ws_egress_bytes_total[1h])) / sum(ws_active_connections)` · `sum(rate(ws_event_loop_lagged_total[30m])) by (pod)` (7 d) · `sum(increase(ws_redis_sub_reconnects_total[10m]))` (7 d) · `sum(rate(container_cpu_usage_seconds_total{container=~"st-ws.*"}[1h])) by (pod)` · `container_network_receive_bytes_total{pod=~"st-ws-server.*"}` · `redis_memory_used_bytes`, `redis_db_keys`, `redis_commands_total by (cmd)`, `redis_net_output_bytes_total`, `redis_connected_clients` · `st_indexer_card_count{namespace="trenchers"}` (7 d) · `changes(st_indexer_leader_epoch[7d])`, `kube_pod_container_status_restarts_total{container="st-indexerd"}` · `st_indexer_publish_lag_ms` p95/p99 · `botd_events_published_total`, `botd_events_dropped_total by (reason)`, `botd_events_lagged_total` · Loki: `{pod=~"st-ws-server.*"} |= "dropped" |= "queue_depth"`, `|~ "lagged|resync"`, `{pod=~"st-indexerd.*"} |~ "pulse bridge: (receiver lagged|published resync)"`.
