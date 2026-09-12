# Code trace: the serving path (st-api, st-ws-server, st-indexerd HTTP, evm-api, frontend)

*Traced 2026-09-12 against `origin/robinhood` @ `6661c87d5` and the frontend's `origin/feat/hood-*` branches. Input for `../query-architecture.md`, `../multi-region-architecture.md`, `../security-and-isolation.md`.*

---

## Serving-path architecture review — `robinhood` @ 6661c87d5

All citations are `file:line` in `/home/anand/TrenchersAI/st-wt-arch` unless prefixed with a branch (frontend, `/home/anand/TrenchersAI/trenchers_fe`). Inferences are labelled **[INFERENCE]**.

---

## 1. Request-path table

| User-visible need | FE host / env var | Service | Store read | Cache + TTL | Auth | Chain-specific? |
|---|---|---|---|---|---|---|
| Board hydrate (Solana) | `VITE_PULSE_HTTP_URL` → `pulse.trenchers.ai` | st-indexerd `GET /pulse/{new,final_stretch,migrated}` `http_server.rs:5061-5063` | in-RAM `TokenRegistry`, or the published board when `ST_BOARD_PAGES=1` (`http_server.rs:337`, set in `k8s/frankfurt/apps/st-indexerd.yaml:126`) | none | **none** | Solana-implicit |
| Board live (Solana) | `VITE_PULSE_WS_URL` → `ws.trenchers.ai/pulse` | st-ws-server `/pulse` `main.rs:375` | `PulseRelay` RAM (snapshot + ≤226-tick ring) fed by Redis `board:pulse` | relay state only | JWT optional, guest downgrade `pulse_route.rs:252-267` | **Solana only** |
| Board (Hood) | `VITE_HOOD_API_BASE_URL` → `t-hood-<ns>` | evm-api `GET /robinhood/pulse` | ClickHouse `pulse_evm` | `Coalesced` **2 s** (`coalesce.rs:52`), fetched at cap 500 | **none** | path-scoped |
| Board live (Hood) | `VITE_WS_URL` (session socket) | st-ws-server `/ws` → `robinhood:pulse:events` | Redis pub/sub | none | JWT optional | yes |
| Token card | `pulse.trenchers.ai/pulse/token/{mint}` | st-indexerd `:5070` | RAM registry; cold fallback → CH `pulse.token_card` | none | none | Solana |
| Terminal candles | `/terminal/{mint}/candles` `:5071`, or WS resync lane | st-indexerd | RAM closed-candle ring → CH MV ladder → query-time raw | **edge `s-maxage`** default 60 s, only when settled+MV+aligned (`http_server.rs:1091`, `TERMINAL_CANDLE_EDGE_TTL_SECS`); else `no-store` | none | Solana |
| Terminal candles (Hood) | `HOOD_API_BASE_URL/robinhood/terminal/{t}/candles` | evm-api `:954` | CH `pulse_evm` ladder/fallback | **none** | none | yes |
| Trade tape | `/terminal/{mint}/trades` `:5072` | st-indexerd | RAM warm-room tape first (`ram_trades` `:4349`), CH when short/filtered | none | none | Solana |
| Holders | `/terminal/{mint}/holders` `:5081` | st-indexerd | RAM holder ledger + CH per-trader aggregates + batched RPC `getMultipleAccounts` | agg cache **20 s**, single-flighted | none | Solana |
| Top traders | `:5082` | st-indexerd | CH aggregates + RAM ledger + `pulse.wallet_links FINAL` | same 20 s | none | Solana |
| Dev tokens | `:5083` | st-indexerd | CH `pulse.creates` only | none | none | Solana |
| Search | `GET /search` `:5069`, or WS `kind=search` lane | st-indexerd | RAM search index, CH cold-token fallback | none | none | Solana |
| Price ticks | `ws.trenchers.ai/ws` | st-ws-server | Redis `price:updates` → broadcast to every session | — | guest OK | Solana (SOL/USD) |
| Portfolio / wallet PnL | `api.trenchers.ai` | **st-api** `/portfolio/*` | Postgres + ClickHouse + Redis (53 redis refs, 10 CH refs in `routes/portfolio.rs`) + Helius RPC | `st-cache` read-through Redis, per-call TTL | **JWT** | Solana |
| Bot events | `/ws` | st-ws-server | Redis `bots:events:{user}`, subscribed per connected user (`redis_bridge.rs:1561`) | — | JWT (user-scoped) | Solana |
| Trade execution | `api.trenchers.ai` | st-api `money` router `router.rs:704-723` | Postgres + Redis idem + Jupiter/Jito RPC | Redis idempotency key | **JWT** | Solana only |

The headline: **st-api serves no market data at all**. Birdeye removal (`docs/architecture/st-api.md:1464`) left it with Jupiter metadata, a SecurityScanner report, RPC proxies, and everything user-owned (auth, bots, orders, portfolio, trackers). Every card, candle, tape and board comes from st-indexerd or evm-api directly to the browser. st-api never calls st-indexerd over HTTP — only st-ws-server does (`search_lane.rs:75`, `resync.rs:202`).

---

## 2. Three serving surfaces

**Why three.** They are split by *store ownership*, not by domain. st-api owns Postgres and the money path. st-indexerd owns the in-RAM registry — its `/terminal/{mint}/snapshot` (`http_server.rs:4377`) serves the whole terminal header from RAM with **zero ClickHouse and zero RPC**, which is only possible in the process that holds the firehose. evm-api is a separate *binary* from evm-indexer on the stated ground that "a read spike must not stall ingest, and ingest is the half that cannot be retried later" (`docs/architecture/st-indexerd-evm.md:386-390`).

**Overlaps.** Real but small: `/tokens/{mint}/metadata` (st-api, Jupiter) vs `/pulse/token/{mint}` (st-indexerd, registry) both answer "what is this token". `/wallets/{addr}/created-mints` (st-api) reads a `wallet:created:*` ZSET that **st-indexerd writes** — a cross-surface coupling through Redis with no API contract between them.

**Auth / CORS / rate limiting diverge sharply:**

| | st-api | st-indexerd | evm-api |
|---|---|---|---|
| Auth | JWT + 4 service-token stacks (`router.rs:678, 780, 955, 1027`) | 3 of 26 routes, env-token, 404-when-unset | **none, zero routes** |
| CORS | env allowlist; `*` **asserts at boot** in prod (`router.rs:1294-1302`) | `permissive().vary([])` (`:5112`) | `Any/Any/Any` (`http_server.rs:938`) |
| Rate limit | Redis sliding window per user/IP, fails **open** (`rate_limit.rs`, doc `st-api.md:393`) | none, except per-IP in-flight on one POST | **none** |
| Concurrency | 6 tower groups: money 10, protected 20, tokens 30, public 10, admin 5, ai-market 4 | none | none |
| Compression | gzip L4, ≥1 KiB, SSE-exempt (`router.rs:1242`) | gzip L4, ≥1 KiB | **none** |
| Body limit | 1 MiB global | 16 KiB on one POST | none |

**Ingress.** Production has **no Ingress object at all** — three Azure LoadBalancers with `loadBalancerSourceRanges` pinned to Cloudflare's ranges (`k8s/frankfurt/apps/services.yaml:2, 56, 126`), 80→8080/8081/8082, TCP idle raised 4→30 min after the 2026-08-22 504 incident. Testing tenants invert this: shared nginx, ClusterIP, **CF source-range lock dropped** — which is why `marks_client_ip` documents `CF-Connecting-IP` as forgeable there (`http_server.rs:1601-1613`). evm-api exists **only** under `k8s/testing/` — it is not deployed to prod or staging.

**A unified `/{chain}/...` gateway would need:** (a) a chain registry — there is none (§4); (b) a chain→upstream routing table, since the three surfaces read three unrelated stores and cannot be merged into one process; (c) reconciling three CORS postures and two auth models — today a gateway fronting evm-api would be the *first* thing ever to authenticate it; (d) the response-shape unification described in §4; (e) deciding whether `/solana/...` aliases exist, which the EVM doc already commits to ("the agreed shape is to alias those to `solana`", `st-indexerd-evm.md:399-401`). **[INFERENCE]** The cheapest real version is a path-routing layer at Cloudflare or nginx, not a new Rust service — the three origins already speak near-identical grammars (`res`/`from`/`to`/`limit`/`trader`/`before` are deliberately identical, `http_server.rs:296-299`).

---

## 3. WebSocket architecture

**Two planes, two different designs, on one pod.**

*Session plane `/ws`* (`ws_route.rs`, backed by `st-ws::WsManager`): multiplexed, per-session subscription state (mints, wallets, rooms, viewport, discover boards, pulse chains). Auth is `?token=` JWT; missing/invalid downgrades to guest. `?enc=` negotiates `msgpack` / `msgpack+deflate`.

*Board plane `/pulse`* (`pulse_route.rs` + `st-ws::pulse_relay`): one relay per pod consuming `board:pulse`, holding the latest `board_snapshot` bytes plus a ring of `board_tick` bytes. Per session it keeps **one `behind` flag and one one-slot channel** — no cursor store, no per-session board, no Redis writes (`pulse_relay.rs:14-20`).

**Fan-out is O(sessions) per frame** on both planes. `broadcast_pulse_raw_for_chain` builds the shared text/msgpack/deflate frames once, then walks `self.sessions` (`manager.rs:3413`), applying in order: chain gate (`:3422`), viewport filter, terminal-tape room scope, discover-board filter. The board plane does the same one-slot `try_send` per session.

**Per-connection buffers and loss contracts.** Session buffer is a bounded mpsc of `CLIENT_BUFFER_SIZE = 256` (`st-ws-server/src/main.rs:83`). Since the conflation backlog a refused frame **parks** rather than drops: keyed latest-wins for state streams, FIFO reliable lane for user-scoped frames. Genuine loss exists at exactly two caps — `LATEST_BACKLOG_MAX_KEYS = 4096` eviction and `RELIABLE_BACKLOG_MAX = 512` overflow (`manager.rs:177-201`), the latter now sending `user_resync` instead of the 4008 kick. A session whose queue refuses *every* frame for `SLOW_CLIENT_DISCONNECT_AFTER = 10s` is force-closed 4008 (`manager.rs:84`). Pre-fan-out loss is separate and total: `RecvError::Lagged(n)` in the event loop increments `ws_event_loop_lagged_total` (`metrics.rs:1968`, raised at `manager.rs:3629`) and every client missed those events — alerted at `increase(...[15m]) > 0`, `for: 0s`.

**Redis subscriptions per pod** (all from `st-ws-server/src/main.rs:283-343`): 3 exact `grpc:*` + 1 pattern `grpc:wallet:*`; 5 legacy pulse/pf channels; `pulse:events`; `room:events`; **one per extra chain** (`robinhood:pulse:events`); `token:*` pattern; `price:updates`; `fee:updates`; `ops_view:control`; `blockhash:updates`; `tip:updates`; `board:pulse`. ≈17 static connections, plus **one shared connection** carrying dynamic `SUBSCRIBE bots:events:{user}` per connected user (`redis_bridge.rs:1561-1608`). Adding replicas adds no publisher cost — each pod subscribes the same set.

**Statelessness.** The crate is explicitly a stateless edge; `docs/architecture/st-ws-server.md:27-90` enumerates every piece of session state and shows each is rebuilt from the client on reconnect. `sessionAffinity: ClientIP` was removed 2026-09-01 after measuring that behind Cloudflare the hashed IP is an *edge PoP*, not a browser (1000/0 split on staging). Prod runs min 2 / max 3 replicas (`hpa.yaml:75-76`) with hard `topologySpreadConstraints`.

**To run N replicas or a second region it needs exactly:** `REDIS_URL` and `JWT_SECRET` (`main.rs:184-185`) — nothing else. No Postgres, no leader lock, no shared disk. The in-cluster upstreams (`WS_SEARCH_INDEXER_URL` / `WS_RESYNC_INDEXER_URL`, both defaulting to `http://st-indexerd`) must resolve, or those two lanes answer `lane_disabled` and clients fall back to HTTP. A second region therefore needs a Redis **replica carrying the pub/sub channels** and the same JWT secret. **[INFERENCE]** Redis replicas do propagate pub/sub, so a read-replica in-region is sufficient for the board/pulse planes; the `bots:events:{user}` lane and the two HTTP lanes would need a local indexer or a cross-region hop. The costs named in the doc are more `board_snapshot`s (~360 kB each) and more `snapshot_required` on young pods — cost, not correctness.

**`robinhood:pulse:events` relay.** `extra_chains_from_env` (`redis_bridge.rs:673`) defaults to `["robinhood"]` when `WS_CHAINS` is unset — and it **is** unset in every prod/staging manifest, so prod pods already hold an idle Hood subscription. Each chain gets its own subscriber task (`:696`) publishing through `broadcast_pulse_raw_for_chain`. A session receives them only after `SetPulseChains` (`manager.rs:2745-2773`, wholesale replace, lowercased, capped at 8); every session starts Solana-only (`manager.rs:1062`), so the existing product is byte-identical. Channel-level namespacing was chosen over envelope-widening precisely so an old consumer gets **silence, not corruption** (`redis_keys.rs:110-118`).

---

## 4. Chain coupling in serving

**There is no chain registry anywhere.** Repo-wide there is no `enum Chain`, no `ChainId`, no `SUPPORTED_CHAINS`. `st-config` contains **zero** occurrences of `chain`/`chain_id`. What exists: `CHAIN_SOLANA: &str = "solana"` (`redis_keys.rs:130`), `CHAIN_ROBINHOOD: &str = "robinhood"` (`st-indexerd-evm/src/lib.rs:66`, in a crate `st-common` cannot see), and `channel_for(chain, base)` (`redis_keys.rs:147`) — a `&str`-keyed namespacing function. Chain is a free-form `String` at every boundary: Redis key, ClickHouse `LowCardinality(String)`, HTTP path segment, WS frame field. The only validation anywhere is `check_chain`'s single-value equality (`st-indexerd-evm/src/http_server.rs:160`), which cannot distinguish an unknown chain from a known-but-wrong one — both 404.

**Naming is already inconsistent across four layers:** wire/DB `robinhood`, hostname `t-hood-`, FE env `VITE_HOOD_API_BASE_URL`, FE UI type `"hood"` (`origin/feat/hood-chain-trenches:src/components/trenches/chain-switch.tsx:25`). The FE's UI name and wire name are never compared to each other.

**Solana assumptions in the serving path, by layer:**

- **Postgres:** `grep -l "chain_id\|chain TEXT" migrations/*.sql` returns **nothing**, while 35 migration files carry `lamports` columns. `mint TEXT PRIMARY KEY` (`migrations/20260405_000001_initial_schema.sql:36`). Every trade, order, position and bot is implicitly Solana with no discriminator.
- **st-api:** grepping for `chain_id|ChainId|evm|"robinhood"` across `crates/st-api/src` returns **zero hits**. `LAMPORTS_PER_SOL` hardcoded (`routes/portfolio.rs:868`). st-api is entirely chain-unaware.
- **ClickHouse:** `pulse.*` sorts by `(slot, signature, event_index)` / `mint` (`migrations/clickhouse/0001_init.sql:104,129`) — no chain axis. `pulse_evm.trades` sorts by `(chain, token, block_number, tx_hash, log_index)` (`0051:278`). The rationale for a separate database is written out at `0051:28-52`: `parts_to_throw_insert` is per-table, so one jammed EVM partition would throw **Solana money-path inserts** in a shared table.
- **WS:** `board_pulse(chain)`, `room_events(chain)`, `signals_trades(chain)`, `trenches_row_update(chain)` and `wallet_created_zset(chain)` all exist in `redis_keys.rs:155-192` and have **zero non-test call sites**. Only `pulse_events(chain)` is wired. So the `/pulse` board plane, terminal rooms, the bot signal feed (`st-sniper/src/bot_engine.rs:4840`, a hardcoded `"signals:trades"`), and the dev-tokens index are all Solana-only in practice.
- **WS resync lane:** `is_safe_mint` requires 32–44 base58 bytes (`resync.rs:358`), so a `0x` address — or the chain-qualified room key `robinhood:0x...` — can **never** use the WS candles lane. `pulse-candles.ts:1154-1157` on the FE forces `laneFirst = null` for EVM accordingly.
- **Holder math:** `TOTAL_SUPPLY_RAW = 1_000_000_000_000_000` (`holder_ledger.rs:58`) is a Pump.fun 1e9×1e6 constant used as the default percentage denominator.
- **Edge worker:** `infra/cloudflare-worker/src/index.ts:21-26` hardcodes `[A-Za-z0-9]{32,44}` base58 in its cache-key regexes.

**How the FE reaches the EVM lane today.** A separate base URL and a separate client module. `HOOD_API_BASE_URL` (`origin/feat/hood-bundler-cohort:src/lib/env.ts:97-104`) defaults to `http://localhost:8791` on localhost and to **empty string** on any deployed host — which caused the ft-1 outage where the board spun forever because `VITE_HOOD_API_BASE_URL` is still absent from `.env.example` (`docs/hood-chain.md:508-510`). There is no `apiBaseForChain`. The two forks are:

```ts
// pulse-candles.ts:386-390
return isEvmMint(mint)
  ? `${HOOD_API_BASE_URL}/${HOOD_CHAIN}/terminal/${mint}/candles`
  : `${base}/terminal/${mint}/candles`;
```

and `hood-api.ts:357-385`'s `getJson`, a standalone unauthenticated `fetch` client that never touches `api.ts`. **The discriminator is address shape, not a chain variable** — `isEvmMint` in `hood-mint.ts:28`, documented as "the ONLY place that decision is made" because base58 excludes `0`.

**The FE's chain concept is deliberately minimal.** `type TrenchesChain = "solana" | "hood"` lives in the switcher component, and `trenches-page.tsx:136-137` holds it in a plain `useState` with the comment "Page-local, not global". No zustand slice, no localStorage, no URL param — a refresh returns to Solana. The stated reason is that a global "current chain" would claim surfaces are chain-aware that are not.

**The most consequential coupling is the candle wire shape.** Rather than add a second type, the FE renames at the boundary (`pulse-candles.ts:125-140`): `volume_quote → volume_sol`, `quote_usd → sol_usd`. So on a Hood chart **`volume_sol` holds ETH/USDG/NVDA units under a SOL name**, and the volume axis label is wrong by design. The rate source is forked (`candleConversionRate`, `:473-479`) specifically so the Pyth SOL/USD oracle can never multiply an ETH candle — the comment notes it "draws a plausible chart that is wrong by a factor nobody on screen can see." Hood also has no `/status` route, so `fetchTerminalStatus` synthesises one locally (`:1845, 1856-1861`), and `getMarks` returns empty.

`set_pulse_chains` is sent only on the **session socket**, from four call sites, on socket `open` (not on `connected`) at `ws.ts:1927-1928`, always including `"solana"` (`:1625-1629`). The FE does **not** use the `/pulse` board socket for Hood at all — `pulse-board.ts` and `pulse-plane-client.ts` are byte-identical to main. Hood is `/ws` push plus a **4-second HTTP poll** of `/robinhood/pulse?limit=300` as reconciler (`trenches-feed-source.tsx:104`).

---

## 5. Multi-replica / multi-region blockers in st-api

st-api already runs **min 2 / max 3** replicas in prod (`hpa.yaml:34,50`), so these are constraints rather than blockers — but they bind it to one home Redis and one home Postgres.

- **`run_migrations` at boot, on every replica** (`main.rs:292`). Serialized by a Postgres advisory lock on a dedicated session-mode connection with `lock_timeout = '60s'` (`st-db/src/pool.rs:144-169`). Safe, but it means every replica in every region must reach the writer Postgres at boot.
- **Leader locks — seven distinct ones**, all Redis: `st-api:writers:leader` (`leader.rs:46`, the shared election covering `price_publisher`, portfolio snapshot, SOL/USD feeders, KOL leaderboard, notification writer, gamification, PostHog), plus `portfolio:pnl:leader`, `deposit:ledger:leader`, `walletstream:leader`, `xtracker:leader`, `kolscan:warm:leader`, `tuner_scheduler_is_leader`. Semantics are deliberately **sticky and availability-first**: the flag flips false only when another replica *provably* holds the lock, so a Redis blip never stops production (`leader.rs:22-33`). A brief double-leader window during a partition is accepted.
- **`swap:idem`** — `SET NX` claim per `(user, idempotency_key)` in the home Redis (`swap_idempotency.rs`). A second region writing to a different Redis would break duplicate suppression on the money path outright.
- **Rate limiters** — Redis sorted-set sliding windows, per-user or per-`CF-Connecting-IP`. Fails **open** on any Redis error, a deliberate reversal after a staging `maxmemory` OOM turned a full cache into a total trading outage (`st-api.md:393-430`).
- **Cache-fill writes** — `st-cache` is unconditional read-through/write-back to the same Redis (`st-cache/src/lib.rs:77`), plus `supply_cache`, `wallet_chain_cache`, `das_verdict`, `das_hit`.
- **Real ceiling is the database, not the code.** `maxReplicas` was cut 6→3 on 2026-08-23 because 6 replicas' concurrent query volume saturated the Micro Supabase instance and returned 500s on `/me`, `/portfolio/holdings`, `/bots` (`hpa.yaml:41-49`). Pool is 18 per replica through the PgBouncer transaction pooler.

**Pure-read route groups** (no writes, safe to serve from anywhere with a read replica): the entire `tokens` group (`router.rs:95-125`), `leaderboard` (`:128`), `public_watchlist` (`:728`), and within `protected` the whole `/portfolio/*`, `/trades`, `/orders` GETs, `/tax/*`, `/trackers/*` reads, `/x/feed`, `/bots/*` GETs, `/gamification` GETs. Everything in the `money` router (`:704-723`) and all `POST/PUT/PATCH/DELETE` are writes.

---

## 6. Data freshness signalling

Four independent mechanisms, none of them a stated SLO:

1. **Registry watermark.** Every `PageResponse` carries `seq`, `epoch`, `ready`, and optionally `board_epoch`/`board_tick` (`http_server.rs:293-318`), read *before* the page so it can never overstate freshness. The FE stitches hydrate to stream with it.
2. **Board clock.** `(epoch, tick)` on every `board_tick`/`board_snapshot`; a missing tick always means downstream loss (`board_contract.rs:18-21`). Relay lifecycle is COLD→WARMING→READY⇄STALE/REWARMING with `DEFAULT_STALE_AFTER = 5s` (`pulse_relay.rs:194`) — the closest thing to a freshness threshold in code. `GET /pulse/ready` returns 503 + `{state, reason}` when not READY.
3. **`status` and `diag` frames.** Every `/pulse` session gets `{"type":"status", state, reason, epoch, tick, ready, age_ms}` on change (`pulse_route.rs:211-222`). A `?diag=1` session additionally gets `{epoch, tick, pub_ms, relay_rx_ms, relay_applied_ms, ws_send_ms, bytes, replay}` after **every** frame (`pulse_route.rs:575-589`) — a full per-frame hop breakdown, budgeted per pod.
4. **`resync` frames.** Where the backend *knows* it destroyed events it says so, with three reasons: `bridge_lag`, `ws_event_loop_lag`, `session_drop`. Broadcast-wide reasons are throttled to 1 per 2 s.

**HTTP headers are thin**: `Server-Timing: app;dur=` on exactly three routes (candles, open, search), `Link: rel=canonical` on unaligned candle windows, `ETag` on `/img`. **There are no `X-*` lag or freshness headers anywhere** — lag lives in the `/healthz` body (`ingest_lag_ms`, `publish_lag_ms`, `hotpath_us`, `oracle_age_secs`, `blockhash_age_secs`, `http_server.rs:4667-4680`).

**Closest thing to an SLO** is `RealtimePublisherWindowP95High`: the publisher targets a **100 ms** window (`board_publisher.rs:76`) and p95 over it for 15 m alerts. `docs/architecture/realtime-delivery.md:280-284` lists *proposed* targets (chain→WS p50 ~2 s / p95 < 4 s, structural loss 0, enqueue→send p95 < 50 ms, gap-fill p95 < 1.5 s) explicitly marked "to be finalised". Browser-side stage timings exist (`POST /telemetry/pulse`) but the flag is **staging-only** — prod has no client-side freshness signal.

The EVM lane has its own honesty field worth flagging: `following_trades: false` once a token graduates, because post-graduation trading moves to a Uniswap v4 pool this indexer does not subscribe to, so `complete: true` holds forever while price and market cap freeze (`st-indexerd-evm/src/http_server.rs:514-569`).

---

## 7. Backpressure at the edge

**Slow WS clients:** parked-not-dropped conflation backlog, two hard caps (4096 keys / 512 reliable), 10 s all-refused grace then 4008, and a 4009 goodbye broadcast on SIGTERM bounded by `CLOSE_NOTICE_FLUSH_TIMEOUT` + `SHUTDOWN_DRAIN_LIMIT = 10s` inside k8s's 30 s grace (`st-ws-server/src/main.rs:92, 440-473`). Board-plane sessions are capped at `WS_PULSE_MAX_SESSIONS` (4096) — but the measured ceilings are **lower**: ~2,040 at a 1 Gi memory limit, ~3,460 at 500 m CPU, so the pod OOMs before the cap engages.

**WS request lanes** (client frames → in-cluster reads). Resync/candles: per-socket 5/s sustained, burst 10, 4 concurrent; **pod-wide `WS_RESYNC_MAX_INFLIGHT` = 64**; 3 s upstream timeout; four ordered gates (kind, shape, subscription, budget) decided synchronously, refusals never queue. Search: per-socket 4 concurrent and 20/s, 2 s timeout — but **no pod-wide ceiling** (`search_lane.rs:77-99`). That asymmetry is a real gap: N sockets × 4 is unbounded against st-indexerd.

**API rate limiting:** only st-api has any. Groups are `trade` 30/60 s (env-tunable), `read` 60/60 s shared across ~170 routes, `export` 3/h, `prepare_warm` 24/60 s, `fleet_stats` 120/60 s, `auth_attempt` 20/60 s per `CF-Connecting-IP`. Concurrency is a **semaphore, not a shedder**, with no timeout layer anywhere in `router.rs` — which is exactly why the money path was split out at `MONEY_CONCURRENCY = 10` after slow ClickHouse reads held all 20 `protected` permits and queued buys behind them (`router.rs:681-703`). `tower`'s load-shed feature is not enabled.

**ClickHouse concurrency:** no global limiter. Bounds are per-query and per-lane: `ch_mem_guard()` binds `max_memory_usage` (default 2 GB, `CH_QUERY_MEM_BYTES`, clamped 200 MB–16 GB) plus `max_execution_time` (`CH_QUERY_MAX_SECS`, default 60; trader aggregates use 8 s). `ChLane::Interactive` (priority 1) vs `Background` (priority 10) with `max_threads=1` on background — and **both** priorities are required, since ClickHouse treats priority 0 as "no priority" and such a query neither waits nor makes anyone wait (`trade_backfill.rs:1382-1422`). Trader full-refresh is semaphore-gated; marks scans have their own permit pool. evm-api's only backpressure is the 2 s coalescer on two routes — `/terminal/*` is one uncoalesced CH query per request (three for top-traders).

**Nothing rate-limits inbound traffic at the edge.** No nginx rate-limit annotation, no LB throttle, no WAF rule in this repo. Cloudflare-side rules may exist but are not in version control.

---

## 8. Flowchart

```mermaid
flowchart TB
  FE["Browser (trenchers_fe)<br/>VITE_API_BASE_URL · VITE_WS_URL<br/>VITE_PULSE_HTTP_URL · VITE_PULSE_WS_URL<br/>VITE_HOOD_API_BASE_URL"]
  CF["Cloudflare proxy<br/>TLS · flexible SSL · default cache"]
  FE --> CF

  CF -->|api.trenchers.ai| LB1["Azure LB :80→8080<br/>CF source-ranges only"]
  CF -->|ws.trenchers.ai| LB2["Azure LB :80→8081"]
  CF -->|pulse.trenchers.ai| LB3["Azure LB :80→8082"]
  CF -->|"t-hood-<ns> (testing only)"| NGX["nginx ingress"]

  LB1 --> API["st-api (HPA 2-3)<br/>JWT + 4 token stacks<br/>6 concurrency groups<br/>CORS allowlist"]
  LB2 --> WS["st-ws-server (HPA 2-3)<br/>/ws session plane<br/>/pulse board plane<br/>~17 Redis subs/pod"]
  LB3 --> IDX["st-indexerd (singleton)<br/>26 routes · CORS permissive<br/>no auth · no rate limit"]
  NGX --> EVM["evm-api (testing)<br/>/{chain}/... · check_chain<br/>CORS Any · NO AUTH"]

  PG[("Postgres<br/>Supabase pooler<br/>no chain column")]
  RD[("Redis<br/>pubsub + cache + locks<br/>leader keys · swap idem")]
  CH[("ClickHouse<br/>pulse.*")]
  CHE[("ClickHouse<br/>pulse_evm.*")]
  RAM[["st-indexerd RAM<br/>TokenRegistry · HolderLedger<br/>room tapes · candle ring"]]
  RPC["Helius / Jupiter / Jito RPC"]

  API --> PG
  API --> RD
  API --> CH
  API --> RPC
  WS --> RD
  WS -.->|"in-cluster search + resync lanes"| IDX
  IDX --> RAM
  IDX --> CH
  IDX --> RD
  IDX --> RPC
  EVM --> CHE

  IDX -->|"pulse:events · board:pulse · room:events"| RD
  EVMIDX["evm-indexer"] -->|"robinhood:pulse:events"| RD
  EVMIDX --> CHE
```

---

### Three things I would raise first at the review

1. **The board plane is structurally single-chain.** `board_pulse(chain)` exists with zero call sites; `board_contract::CHANNEL` is a hardcoded Solana constant; the FE's `/pulse` client is byte-identical to main. Hood gets a 4-second HTTP poll where Solana gets a snapshot+tick relay. Any "chain parity" claim is false until a board publisher and a per-chain relay exist.
2. **evm-api is completely unauthenticated and unthrottled**, with `CORS: Any/Any/Any`, and a `/terminal/*` family where every request is 1–3 uncoalesced ClickHouse queries. That is acceptable in a testing tenant behind a wall; it is not a production shape.
3. **The renamed candle fields are a correctness trap.** `volume_quote → volume_sol` and `quote_usd → sol_usd` make a Hood chart render under a SOL label, and the fork that keeps the Pyth oracle away from ETH candles is one `isEvmMint` call in one function. A unified gateway should normalise this at the wire, not in the client.
