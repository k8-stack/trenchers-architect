# Query and serving architecture (rev 2)

*Rev 2, 2026-09-14. This document covers how user-facing reads reach data: the `st-market` service (ADR-008), replicated read models, caching layers, the source and bound for every public query shape, frontend changes, the st-api read/write split, freshness semantics, and protection (timeouts, load-shedding, rate limits). ClickHouse internals are in `clickhouse-architecture.md`; regional placement is in `multi-region-architecture.md`. Evidence: C (serving trace), A §5b (evm-api routes), B §Q9 (indexer HTTP), D §6–§8 (load), E §2.9 (Helius), F §5 (edge). Labels: **FACT**, **INFERENCE**, **DERIVED**, **RECOMMENDATION**.*

---

## 1. What exists today (FACT)

### 1.1 Servers

| Server | Replicas | Routes | Reads from | Protection | Evidence |
|---|---|---|---|---|---|
| st-indexerd HTTP `pulse.*` | **1, Recreate** | 26: boards, discover, search, token, terminal candles/trades/marks/snapshot/holders/top-traders/dev-tokens/status/open, img, debug | RAM registry, ClickHouse (several routes build a **new client per call**), **Helius `getMultipleAccounts` uncached per request** on holders/top-traders | none: no concurrency limit, no rate limit, `CorsLayer::permissive()`; ≤ 2-thread read runtime shared with ingest; binds only after leadership + hydrate + ClickHouse DDL, so **every deploy is a 60–90 s outage** | C §1.3, B §Q9 |
| evm-api `t-hood-<ns>` (ft-1 only) | 1 | 17 + `/healthz` under `/{chain}/…`, exactly one chain per process (`check_chain`) | ClickHouse `pulse_evm` (admin user), Alchemy RPC (8 in flight), Coinbase; **writes** Redis `robinhood:holders:wanted` | no auth, `CORS Any`, no rate limit, no timeout/concurrency layer, no `Cache-Control`; per-process caches on some routes | C §1.4, A §5b |
| st-api `api.*` | HPA 2–3 | REST: auth, tokens, portfolio, trades, orders, bots, AI proxy, arena | Postgres (per-request `session_admitted` check), ClickHouse (reads **and** writes `wt.fills`), Redis, st-ai | per-group concurrency semaphores; **no timeout or load-shed layer**; Redis rate limits fail open | C §1.1 |
| st-ws-server `ws.*` `/ws` `/pulse` | HPA 2–3 | session plane + board plane | Redis pub/sub (~20 connections per pod), in-cluster `http://st-indexerd` for search/candle lanes | guest downgrade, no Origin check, no per-IP cap, `/metrics` on the public port | C §1.2, §3 |
| Cloudflare Worker `edge.*` | CF | leaderboard / token metadata / arena cache | st-api | URL-keyed cache | C §1.6 |

### 1.2 Load and pain (FACT, D §6.3, §8)

| Metric | Value |
|---|---|
| Indexer terminal HTTP | 3.78 req/s (doubled from 1.8 in two days) |
| st-api | 7.43 req/s |
| WS sessions | 34 now, 47 peak (7 d) |
| WS egress | 3.39 MB/s now (~100 KB/s per session), 5.70 MB/s 7-day peak |
| ClickHouse reads | 1.08 M SELECTs/day; 2,476 60 s timeouts/day; 88 % of SELECT time spent on five per-mint shapes scanning 15–30 M rows each (`clickhouse-architecture.md` §1.2) |
| evm-api `/open` | a cold call makes ~17–20 ClickHouse queries, including 3 `pulse_token` reads and 3 chain-wide `tokens` scans (A §5b) |

### 1.3 How the frontend chooses where to go (FACT, C §2)

- **Origins:** 4–5 first-party base URLs at build time: `VITE_API_BASE_URL`, `VITE_WS_URL`, `VITE_PULSE_WS_URL`, `VITE_PULSE_HTTP_URL`, `VITE_HOOD_API_BASE_URL` on ft-1, `VITE_ARENA_API_BASE_URL` on main.
- **Chain selection:** address shape (`/^0x[0-9a-fA-F]{40}$/`), which cannot distinguish Base from Robinhood.
- **Routes:** no chain in the FE route (`terminal/:mint`).
- **Per-call switching:** call sites switch base URLs individually (`pulse-candles.ts`, `terminal-marks.ts`, `token-search.ts`, `hood-api.ts`).
- **Hood board:** a 4 s HTTP poll plus `/ws` rooms. On ft-1, signed-out users get no socket.

---

## 2. Target shape

### 2.1 Diagram: query path

```mermaid
flowchart TB
  U(["browser / app"]) --> CF["Cloudflare<br/>cache rules as code · geo steering · per-IP limits · WAF"]
  CF -->|"market.* /{chain}/…"| MK
  CF -->|"ws.* /ws /pulse"| WS["st-ws-server ×N"]
  CF -->|"api.* (writes → home)"| API["st-api ×N"]

  subgraph REGION["region (home shown)"]
    subgraph MK["st-market ×N (stateless)"]
      RM["per-chain read models<br/>(cards, boards, rooms, windows, holders, search index)"]
      BH["per-chain bulkheads<br/>deadline · concurrency · shed"]
      LC["in-proc TTL + single-flight caches"]
    end
    RTB[("redis-rt<br/>deltas · scalar caches")]
    CP["chproxy<br/>users: market · api · ai · ops"]
    CHB[("ClickHouse replica B<br/>rollups · bounded facts")]
    CHA[("replica A (sink)")]
    PG[("Postgres<br/>users · positions · intents · wallet activity index")]
    ENR[("enrichment tables<br/>balances · funding (bounded jobs)")]
    ST["st-state (per chain)<br/>snapshot RPC · (epoch,tick)"]
  end

  ST -->|"snapshot at boot / resync"| RM
  ST -->|"deltas (epoch,tick)"| RTB --> RM
  RTB --> WS
  BH -->|"history, rollups"| CP --> CHB
  CP -. "failover" .-> CHA
  API --> PG
  API -->|"wallet/ledger reads"| CP
  MK --> ENR
  MK -->|"cold token fallback"| CP
```

### 2.2 `st-market` responsibilities (RECOMMENDATION, ADR-008)

1. **One stateless binary, multi-chain, horizontally scaled per region.** It replaces st-indexerd HTTP and evm-api. `CHAINS=` restricts a deployment to a subset: **the class-A chain (`CHAINS=solana`) runs in its own pool from day one**, all other chains share a second pool. A multi-chain *binary* is the default; a multi-chain *pod* for an elephant chain is not (independent review §5.5).
2. **Replicated read model per served chain, under a byte budget.** It is a subset of `st-state` sufficient for boards, discover, token pages, terminal live edge, holders and search, built from a snapshot and kept current by deltas (§3). Each chain's registry entry carries `read_model_budget_bytes` (initial proposal: ≤ 2 GiB for class A, ≤ 256 MiB for class C); the hot-set window shrinks before the budget is exceeded, and exceeding it is an alert, not an OOM.
   **Ships in Stage 1 (1.7), before the broker** — the most user-visible pain is 15 indexer rollouts/week × 60–90 s market-data outages (D §6.1, C §8), and removing it needs no durable log.
3. **History and aggregates** go through chproxy as user `market`, only through catalogued query shapes (§4.2).
4. **Point lookups and user-scoped data** are never served here. Portfolio, positions and wallet activity belong to st-api over Postgres or a bounded wallet table.
5. **No paid provider calls on request paths** (§7).
6. **No writes to any store** except its own in-process caches. The EVM "wanted" interest signal becomes an explicit subscription message to `st-state` (on `redis-rt` in the home region), not a Redis write from a public GET path.

---

## 3. Read-model replication

### 3.1 Protocol

| Element | Contract |
|---|---|
| Producer | **Stage 1 (1.7):** the existing `st-indexerd` for Solana and `evm-indexer` for Robinhood, via a new internal snapshot RPC, with deltas from the **existing Redis bus** (`board:pulse`, `pulse:events`, `room:events`, `robinhood:pulse:events`). **Stage 3 onward:** the `st-state` leader for chain `c` (lease epoch `E`, Postgres-minted). |
| Clock | monotonic `(epoch E, tick T)` per chain. This extends today's board `(epoch, tick)` protocol (B §Q2 hop 9; rev-5 board plane) to all read-model deltas. |
| Snapshot | `GET /internal/state/{chain}/snapshot?sections=…`: compressed, carries `(E, T, cursor)`; sections are boards, cards (hot set), rooms index, holders top-N, search index. **Once `st-state` exists (Stage 3), pods bootstrap from the Blob checkpoint mirror** (ADR-011) plus log/bus replay to the live tick, not from the leader's RPC, so a deploy or HPA scale-out of 30 pods cannot stampede the leader. The RPC remains the fallback. |
| Deltas | `redis-rt` channels `{chain}:board`, `{chain}:cards`, `{chain}:room:{token}`, `{chain}:holders`; each frame carries `(E, T)` and is idempotent at its tick |
| Boot | subscribe to deltas and buffer → load snapshot (Blob mirror, else RPC) → drop buffered frames with `T ≤ T_snapshot` → apply the rest → `READY`. **Gate: pod ready ≤ 30 s at today's Solana size** (Stage 1.7 and 3 exit). |
| Continuity | `T_next == T_last + 1`, otherwise gap → resync. An epoch change (standby promotion) → full resync. No frame within 5 s → `stale = true` (the board plane's existing 5 s stale threshold; C §3). |
| Edges | the same protocol, with deltas read from the `rt.{chain}.v1` topic into the local `redis-rt` (ADR-007), and the snapshot fetched from home (or from the Blob checkpoint mirror). |
| Memory bound | the read model holds the **hot set**: cards touched within the registry's `serve_hot_window` plus board members, capped by `read_model_budget_bytes`. Cold tokens fall back to a bounded ClickHouse dimension read (`token_card`/`tokens`, key lookup) with a cache. |
| Monotonic reads | every response carries **`X-Tick: {epoch}.{tick}`** (and the `tick` body field, §8). Replicas at different ticks must never make a client go backwards: Cloudflare/ingress routes a client to the same pod by a client-id cookie (sticky), and the client sends its last seen tick as `If-Tick`; a pod behind that tick answers `409 retry` (or waits ≤ 1 tick) instead of an older state. **CDN caching applies only to tick-independent or settled responses** (settled candle windows, token metadata, images, `/chains`, dev-tokens); live read-model responses are `no-store` at the CDN. |

INFERENCE (sizing): today's indexer holds 857,558 cards; 14.1 GB ÷ 857 k ≈ 16 KB is RSS per card (DERIVED), which includes allocator retention and caches, not per-card heap. Read-model cards omit the fold's internal structures (ledgers, windows' raw buckets), so they are smaller still, and the hot-set rule bounds them further. Exact bytes come from a **heap profile** in Stage 1.7 (gates: read model ≤ `read_model_budget_bytes` and ≤ 50 % of pod memory limit; ready ≤ 30 s).

### 3.2 Why replication instead of calling `st-state` per request

- **Availability:** readers survive `st-state` restarts and failovers. That is today's 60–90 s outage, removed.
- **Scale:** read capacity is a pod count, and the ingest side is never in the request loop.
- **Regions:** edges hold the same read model without cross-region request hops.

The cost is an eventual-consistency window of one tick (~100 ms at the board cadence), which is already the product's live semantics, plus the monotonic-read rule above so that pods at different ticks never show a user an older state after a newer one.

---

## 4. Routes

### 4.1 Public API surface (one read hostname, chain in the path)

```
GET  /chains                                         control-plane view: enabled chains, units, finality tiers, capabilities
GET  /{chain}/pulse/{column}                         new | final_stretch | migrated | …  (read model)
GET  /{chain}/discover/{board}                       read model
GET  /{chain}/search?q=                              read-model index; cold fallback bounded
GET  /{chain}/tokens/{token}                         read model; cold → CH dimension key lookup
GET  /{chain}/terminal/{token}/open                  composite first paint (one round trip)
GET  /{chain}/terminal/{token}/snapshot              read model
GET  /{chain}/terminal/{token}/candles?res=&from=&to=  live edge: read model ring; settled: CH rollups
GET  /{chain}/terminal/{token}/trades?cursor=        recent: read model ring; older: CH keyset
GET  /{chain}/terminal/{token}/marks?from=&to=       CH bounded + st-state marks
POST /{chain}/terminal/{token}/marks/wallets         CH trades_by_trader bounded (body ≤ 16 KiB)
GET  /{chain}/terminal/{token}/holders               read model (st-state holder ledger)
GET  /{chain}/terminal/{token}/top-traders           CH trader_daily_v2 + read-model today delta
GET  /{chain}/terminal/{token}/dev-tokens            CH creator-keyed table/projection + read model
GET  /{chain}/terminal/{token}/status                read model (coverage, finality tier, adoption)
GET  /{chain}/terminal/{token}/overview              read model windows
GET  /{chain}/terminal/{token}/funding               enrichment table
GET  /img/{chain}/{token}                            302 → image CDN
GET  /healthz  /readyz                               liveness; readiness = every served chain's read model READY and not stale
```

Internal only, on a separate port, with service tokens: `/internal/*`, `/debug/*`, `/admin/*`, `/metrics`.

### 4.2 Query-shape catalogue: every current route → target

A bound is part of the contract. A route without a bound, a cache and a deadline does not ship.

**Solana indexer HTTP** (C §1.3, B §Q9):

| Current route | Today's source (FACT) | Target route | Target source | Bound | Cache (in-proc / CDN) | Deadline |
|---|---|---|---|---|---|---|
| `/pulse/{new,final_stretch,migrated}` | RAM board | `/solana/pulse/{column}` | read model | ≤ 300 rows per column | 1 tick / CDN `no-store` (live, tick-bearing; the WS board plane is the scale path) | 50 ms |
| `/discover/*` ×5 | RAM | `/solana/discover/{board}` | read model | ≤ 100 rows | 1 s / CDN `no-store` (live) | 50 ms |
| `/search` | RAM → cold ClickHouse, 10 s negative cache | `/solana/search` | read-model index; cold: `token_card` key/ngram lookup via chproxy | ≤ 50 results, q ≤ 64 chars | 2 s single-flight / `s-maxage=5` | 300 ms |
| `/pulse/token/{mint}` | RAM → `pulse.token_card` | `/solana/tokens/{mint}` | read model; cold: `token_card` by `(chain, mint)` | 1 row | 2 s / `s-maxage=5` | 200 ms |
| `/terminal/{mint}/candles` | RAM ring (64 MB) → MV ladder → raw scan (semaphore 2); conditional `s-maxage` | `/solana/terminal/{mint}/candles` | live edge from read model; settled windows from `candles_1s_v2`/`candles_1m_v2`; **no raw fact scan on the public path** | ≤ 2,000 bars, ≤ 32 d span | **settled chunks are immutable CDN objects**: fixed aligned chunk URLs (e.g. `/candles/chunk/{res}/{chunk_start}`) with `Cache-Control: public, max-age=31536000, immutable` once the chunk is fully settled and confirmed; the live chunk is `no-store` and merged client-side with the read-model edge. A correction (rollup rebuild) bumps a `v=` chunk version in the index response rather than purging. | 1 s |
| `/terminal/{mint}/trades` | RAM → ClickHouse, **no cap** | `/solana/terminal/{mint}/trades` | ring (last N) → `trades_v2` keyset `(chain, mint, block_time, event_id)` | page ≤ 200 (≤ 1,000 with trader filter), window ≤ 72 h per page | none / `no-store` | 1 s |
| `/terminal/{mint}/marks` | ClickHouse, 32 MB cache, 2 permits, 5 s | `/solana/terminal/{mint}/marks` | `bundles`, `trades_by_trader` (dev/sniper wallets), `fee_claims`, `token_boosts`, bounded windows | ≤ 1,000 buckets, ≤ 32 d | 10 s / settled windows `s-maxage=30` | 2 s |
| `POST /marks/wallets` | ClickHouse, per-IP in-flight | `POST /solana/terminal/{mint}/marks/wallets` | `trades_by_trader` `(chain, trader IN ≤ 50, mint)` | body ≤ 16 KiB, ≤ 50 wallets | 10 s keyed | 2 s |
| `/terminal/{mint}/snapshot` | RAM | `/solana/terminal/{mint}/snapshot` | read model | 1 token | 1 tick | 50 ms |
| `/terminal/{mint}/holders` | RAM ledger + ClickHouse aggregates (20 s) + **uncached Helius `getMultipleAccounts` per request** | `/solana/terminal/{mint}/holders` | read model holders top-N (from `st-state`, which owns balances via stream B and a budgeted refresh) | top ≤ 100 | 5 s / `s-maxage=5` | 200 ms |
| `/terminal/{mint}/top-traders` | ClickHouse 7 d window + 20 s cache + **uncached Helius per request** | `/solana/terminal/{mint}/top-traders` | `trader_daily_v2` (180 d) + today's delta from the read model; balances/funding from enrichment tables | top ≤ 200 | 20 s single-flight / `s-maxage=15` | 1 s |
| `/terminal/{mint}/dev-tokens` | `pulse.creates WHERE creator = ?`: **full scan** unless the MANUAL 0037 projection was applied (B §4.7) | `/solana/terminal/{mint}/dev-tokens` | `creates` with `(chain, creator)` projection or a creator-keyed table; stats from `mint_daily_v2` | ≤ 100 tokens | 60 s / `s-maxage=60` | 1 s |
| `/terminal/{mint}/status` | ClickHouse, uncached | `/solana/terminal/{mint}/status` | read model (coverage, finality tier, freshness) | 1 token | 1 s | 50 ms |
| `/terminal/{mint}/open` | CH candles + status + card + RAM, `no-store` | `/solana/terminal/{mint}/open` | read model for card/snapshot/holders/status/recent trades/windows; ≤ 2 ClickHouse queries (candles settled window, top-traders rollup), both cached | fixed composition | per-component caches | 1.5 s total; partial results with `errors[]` (evm-api's behaviour, kept) |
| `/img/{mint}` | disk cache (lost per deploy) + upstream fetch | `/img/solana/{mint}` | 302 to image CDN (Blob) | — | `max-age=604800, immutable` | 100 ms |
| `/healthz`, `/backfill/status` | ungated | `/healthz`, internal `/internal/backfill/status` | — | — | — | — |
| `/debug/holders`, `/debug/cohorts`, `POST /admin/recompute` | token-gated, public port | internal port only | — | — | — | — |

**evm-api** (A §5b, C §1.4):

| Current route | Today's source (FACT) | Target route | Target source | Bound | Cache | Deadline |
|---|---|---|---|---|---|---|
| `/{chain}/board` | `trades FINAL` 7 d + **whole `tokens` and `image_mirror` scans**; `Coalesced` 2 s | `/{chain}/pulse/{column}` (board merged into pulse) | read model | ≤ 300 rows | 1 tick / CDN `no-store` | 50 ms |
| `/{chain}/pulse` | 7 d `trades FINAL`, whole `tokens`, whole `token_holders`, `holders FINAL` whole table, whole `image_mirror`; reads 12.2 M rows, avg 2.8 s (D §2.4) | same | read model (holders stats from `st-state`) | ≤ 300 rows | 1 tick | 50 ms |
| `/{chain}/search` | whole-dimension GROUP BY argMax + `startsWith` | `/{chain}/search` | read-model index; cold: `tokens` key/prefix lookup on a `(chain, symbol_lower)` index | ≤ 50 | 2 s | 300 ms |
| `/{chain}/tokens/{token}` | unwindowed trades CTE + chain-wide `tokens`/`image_mirror` | `/{chain}/tokens/{token}` | read model; cold: `tokens` PK | 1 row | 2 s | 200 ms |
| `/{chain}/tokens/{token}/trades` | whole-life token trades `FINAL` | `/{chain}/terminal/{token}/trades` | ring → `pulse_evm.trades` keyset | page ≤ 200 | none | 1 s |
| `/{chain}/terminal/{token}/candles` | ladder (MVs not applied on pod) → trades fallback | same | read-model live edge + `pulse_evm.candles_*_v2` | ≤ 2,000 bars, ≤ 32 d | settled chunks as immutable CDN objects (as Solana) | 1 s |
| `/{chain}/terminal/{token}/holders` | `token_holders`, `holders`, `wallet_cohorts`, whole-life trades aggregate, `pulse_token`; RPC `eth_getBalance` batches | same | read model (holder ledger + cohort flags in `st-state`); balances from enrichment | top ≤ 100 | 5 s | 200 ms |
| `/{chain}/terminal/{token}/dev-tokens` | 3 queries incl. 2 whole-`tokens` scans + `pulse_tokens` | same | `tokens` by `(chain, deployer)` table/projection + read model | ≤ 100 | 60 s | 1 s |
| `/{chain}/terminal/{token}/status` | `tokens`, `watermark` | same | read model (adoption ladder, coverage, finality) | 1 | 1 s | 50 ms |
| `/{chain}/terminal/{token}/top-traders` | rollup or trades agg + `dev_tokens` (2 whole scans) + `pulse_token`; RPC funder/balances | same | `pulse_evm.trader_daily_v2` + read-model delta; funding/balances from enrichment | ≤ 200 | 20 s | 1 s |
| `/{chain}/terminal/{token}/trades` | token CTE (pushdown-dependent), keyset | same | ring → keyset | ≤ 200 / 1,000 filtered | none | 1 s |
| `/{chain}/terminal/{token}/overview` | `pulse_token` + windows (8 d prune) + curve reserve RPC | same | read model windows + curve state from `st-state` (reserves maintained from confirmed events, not `eth_call` per request) | 1 | 1 s | 100 ms |
| `/{chain}/terminal/{token}/open` | `join!` of 6 cores, ~17–20 queries | same | as the Solana `/open` | ≤ 2 CH queries | per component | 1.5 s |
| `/{chain}/terminal/{token}/funding` | `alchemy_getAssetTransfers` (Alchemy-only), 600 s cache | same | `wallet_funding` enrichment table (job-populated, provider-neutral where possible) | ≤ 10 | 600 s | 100 ms |
| `/{chain}/terminal/{token}/marks` | tokens + trades + `wallet_cohorts`, ≤ 1,000 buckets / 32 d | same | `bundles`, `holder_topn` flags, `trades_by_trader`, bounded | ≤ 1,000 buckets | 10 s | 2 s |
| `/healthz` | constant "ok" | `/healthz` + `/readyz` | read-model readiness | — | — | — |

### 4.3 Which store answers which question

| Question class | Store | Why |
|---|---|---|
| "What is happening now" (boards, token card, live candle edge, holders, windows, status) | **read model** (from `st-state`) | sub-50 ms, survives restarts, identical at edges |
| "What happened over time for this token" (candles, trades pages, top-traders, marks) | **ClickHouse rollups / key-bounded facts** via chproxy | columnar scans and aggregates are what ClickHouse is for (F §1) |
| "What did this wallet do" (portfolio history, PnL, tax export) | **st-api**: Postgres (our users' own trades and positions) + `wt.*`/`trades_by_trader` bounded by `(chain, wallet, time window)`; a KV index at scale | random-key lookups degrade on ClickHouse: Helius measured ~60 disk I/Os per signature lookup and moved to RocksDB, p95 350 ms → 30 ms (E §2.9) |
| "Tx by signature / hash" | not a public product query today. If needed: a Postgres or KV index `(chain, signature) → (block, position)`, then a bounded fact lookup | same |
| "Who funded / what balance" | **enrichment tables** populated by bounded, budgeted jobs | keeps paid RPC off request paths (§7) |
| "Which chains exist, what units, which tiers" | **`/chains`** from the control-plane bundle (ADR-016) | FE never hard-codes chains |

---

## 5. Protection: bulkheads, timeouts, shedding, rate limits

### 5.1 Per-chain bulkheads in `st-market` (RECOMMENDATION)

| Resource | Bulkhead | Default |
|---|---|---|
| ClickHouse queries | semaphore per `(chain, route class)` | interactive: 16 per chain per pod; heavy (`/open`, top-traders): 4 |
| Read-model CPU | none needed (in-memory, bounded work per request) | — |
| Request queue | wait deadline per route class; shed on exceed | 250 ms queue wait → 503 `Retry-After: 1` |
| Total in-flight per pod | global cap | 512 |
| Per-chain degraded mode | a chain whose read model is `stale` or whose ClickHouse bulkhead is saturated returns `200` with `stale: true` from the read model, or `503` for history routes; other chains are unaffected | — |

### 5.2 Timeouts (end to end)

| Hop | Timeout |
|---|---|
| Cloudflare → origin | CF plan default; origin must answer first |
| st-market request (overall) | 2 s (`/open` 1.5 s with partial results) |
| st-market → chproxy | route deadline (above) + 100 ms |
| chproxy → ClickHouse | `max_execution_time` per user (market 5 s, api 10 s) |
| st-api read routes | 10 s server-side (today there is none; FE times out at 15 s, C §2) |
| st-api on-chain mutations | explicit per-stage timeouts, idempotent via `order_intents` |
| Redis (every client) | response timeout 250 ms; circuit breaker (today: none, B risk 8) |

### 5.3 Rate limits

| Layer | Limit |
|---|---|
| Cloudflare | per-IP rate rules on `market.*` (e.g. 600 req/min/IP), `/search` stricter; WAF; managed as code (today out-of-repo, C §4) |
| st-market origin | per-IP token bucket in-process (per pod ×N; drift accepted) for heavy routes; authenticated users get higher quotas via JWT claim |
| st-ws-server | Origin allow-list; per-IP connection cap; guest session cap per pod; room keys validated against `/chains` (today unvalidated, C §3) |
| st-api | per-user limits in `redis-rt`; on Redis error, limits **degrade to an in-process limiter** (over-allowance bounded per pod) rather than failing open (today) or refusing trades. The double-spend guard is the Postgres intent row, not the rate limiter (architecture-review §2 row 6). |

---

## 6. Caching layers

| Layer | What | Invalidation | Consistency |
|---|---|---|---|
| L1 read model | hot state per chain | deltas by `(epoch, tick)` | ≤ 1 tick |
| L2 in-process TTL + single-flight | history query results per `(chain, route, params)` | TTL (1–60 s); keys include aligned windows | TTL |
| L3 `redis-rt` scalar caches | token metadata, SOL/USD and quote rates, pool books | TTL; writer-owned | TTL |
| L4 chproxy cache | identical SQL within 5 s (market user only) | expiry | 5 s |
| L5 Cloudflare CDN | **only tick-independent or settled responses**: immutable settled candle chunks, token metadata, images, `/chains`, dev-tokens | `immutable` chunks (versioned URLs); `s-maxage` + `stale-while-revalidate` for metadata; config-version purge for `/chains` | per route; live read-model responses are never CDN-cached (monotonic reads) |

**CDN contract (RECOMMENDATION):**
- **Cacheable:** a response is cacheable only if its key is fully determined by path and query and it carries no user data.
- **Canonical URLs:** aligned windows only. Unaligned requests get `no-store` plus `Link: rel=canonical`, as the Solana candle route already does (C §1.3).
- **As code:** cache rules live in Cloudflare config as code (ADR-016).
- **Evidence needed:** today no Cloudflare cache rule for candle routes is visible in any repo, so the edge may not be honouring `s-maxage` (C §1.3). Stage 3 verifies `cf-cache-status: HIT` rates per route.

---

## 7. Paid RPC removed from public request paths

FACT, today:
- Solana `/holders` and `/top-traders` call Helius `getMultipleAccounts` uncached on every request (C §1.3).
- evm-api calls Alchemy `eth_getBalance` batches, `alchemy_getAssetTransfers` and `eth_call getReserves` from request handlers, bounded only by an 8-in-flight semaphore and caches (A §5b).
- Helius usage is at 134 % of plan (D §9).

RECOMMENDATION:
1. **Balances of displayed holders and traders:**
   - `st-state` maintains them from streamed account/transfer data where the provider supports it (Solana stream B already subscribes token accounts, B §1.3);
   - otherwise a budgeted refresh job writes `wallet_balances(chain, wallet, balance, as_of)` for wallets in current top-N sets, with a per-chain credit budget and circuit breaker.
2. **Funding source:** an enrichment job populates `wallet_funding(chain, wallet, funder, first_funded_at)` on first appearance of a wallet in a top-N set. Provider-specific methods (Alchemy `getAssetTransfers`) are an adapter detail behind a `FundingSource` trait, so the route is provider-neutral.
3. **Curve reserves:** derived from confirmed curve events in `st-state`, not `eth_call` per request.
4. **Freshness:** responses carry `as_of` for every enriched field. A stale enrichment is shown as stale, never fetched synchronously.

---

## 8. Freshness semantics exposed to clients

Every st-market response (and every WS frame) carries:

| Field | Meaning |
|---|---|
| `chain` | registry id |
| `as_of` | wall-clock time of the read-model tick (or of the newest row for history) |
| `tick` | `{epoch, tick}` for read-model responses (also header `X-Tick`); the client compares it with the WS stream and sends `If-Tick` on the next request for monotonic reads |
| `cursor` | chain cursor of the newest applied event (optional, debug) |
| `commitment` | `provisional` (read model) or `confirmed` (history). Mixed responses mark the live edge. |
| `stale` | `true` when the read model has no tick within 5 s, or the chain's ingest is in `CoverageGap` |
| `corrected` | on frames re-issued after `Dead`/`Undo` markers (ADR-009) |

Header `X-Data-Age-Ms` duplicates `now − as_of` for CDN and monitoring. The FE shows a chain-level stale banner rather than silently freezing. These fields feed the freshness SLOs in `observability.md`.

---

## 9. Frontend changes (from C §7b)

| Change | Replaces |
|---|---|
| One read base `market.*` + `/chains` bootstrap; all URLs built by `apiPathForChain(chain, route)` | `VITE_PULSE_HTTP_URL`, `VITE_HOOD_API_BASE_URL`, per-call-site ternaries (`pulse-candles.ts:386,1125,1845`, `terminal-marks.ts:295`, `token-search.ts:67`, `hood-api.ts`) |
| Explicit chain in routes: `/terminal/:chain/:token`, `/trenches/:chain` (old `/terminal/:mint` redirects to `solana`) | address-shape detection (`isEvmMint`) and page-local `TrenchesChain` state |
| Chain-qualified caches and room keys `{chain}:{token}` everywhere | mint-only cache keys (`hood-mint.ts:4-9`) |
| Chain registry drives the chain switcher, units, decimals, explorer links, finality badges | `HOOD_CHAIN` constant, Solana-only unit assumptions |
| WS chain gate dispatches per chain from `/chains` | `ws.ts` sending every non-Solana chain to Hood listeners (`ws.ts:1321-1330`) |
| EVM boards on push (`{chain}:board` room or per-chain `/pulse` relay), no 4 s poll | `trenches-feed-source.tsx:107` poll |
| Guest WS gate from main merged into the chain work | ft-1's no-socket-without-token behaviour (`ws.ts:1825`) |
| Candle wire field names chain-neutral at the server (`volume_quote`) | FE rename shim (`pulse-candles.ts:134-137`) |
| Hood code merged to FE `dev`/`main` behind the registry (`enabled=false`) | the `origin/ft-1` fork, 401 commits behind dev (ADR-015) |

---

## 10. st-api read/write split

FACT, today (C §1.1, §7a):
- Every replica runs migrations at boot, starts leader loops, and runs Postgres-claim loops (order executor, rakeback, reconcilers).
- Every authenticated request re-checks Postgres.
- st-api also writes ClickHouse (`wt.fills`).

RECOMMENDATION:

| Concern | Change |
|---|---|
| Role flag | `ST_API_ROLE = home | read`. `read` replicas: no migrations, no leader loops, no claim loops, no ClickHouse writes, no Redis money keys. |
| Route split | read groups (tokens, public_reads, leaderboard, portfolio GETs, trades/orders GETs, trackers reads, tax, x feed, bots GETs) can run on `read` replicas; money, bots mutations, orders mutations, auth, admin and internal stay `home`. Cloudflare/ingress routes mutations to home by path and method. |
| Auth check per request | **Stage 0.9 (all replicas, home included):** `session_admitted` cached per session (in-process + `redis-rt`, TTL 30–60 s), with explicit revocation push (`config:invalidate:session:{id}`), so st-api stops doing a Postgres round trip on every authenticated request. FACT: Postgres is the measured user-axis bottleneck (st-api HPA cut 6 → 3 on 2026-08-23 for Supabase Micro throughput, `k8s/frankfurt/apps/hpa.yaml:42-49`). Paired with a Supabase compute step. |
| Postgres reads | Supabase read replica for `read` replicas (REST `GET`-shaped queries only per F §5.4; direct SQL connections to the replica for our Rust pool, UNVERIFIED on Supabase plan) |
| ClickHouse | user `api` via chproxy; wallet reads bounded (`clickhouse-architecture.md` §3.3) |
| `wt.fills` write | moves to a home-only writer role (or to `st-sink` when the wallet ledger is event-sourced) |
| Environment | `ST__SERVER__ENVIRONMENT` set explicitly per environment (today unset in every manifest, so prod runs as "development": Swagger exposed and the CORS `*` assert disarmed, C §1.1; verified by grep 2026-09-14) |
| Timeouts and shedding | `TimeoutLayer` per route group + load-shed; money routes keep concurrency 10 but get explicit stage deadlines |

---

## 11. Stage mapping

| Stage | Serving/query change |
|---|---|
| 0 | chproxy + per-workload ClickHouse users; the five §1.2 per-mint shapes rerouted to rollups; uncached Helius calls on `/holders`/`/top-traders` cached with a credit budget (interim); timeouts and load-shed on st-api and indexer HTTP; `ST__SERVER__ENVIRONMENT`; `/metrics` internal; ws Origin check and per-IP caps; origin TLS; **0.9 st-api session/auth cache + Supabase compute step** |
| 1 | `/chains` endpoint from the registry; `(chain, address)` identity in routes, rooms and caches; FE chain registry behind a flag; **1.7 `st-market`** fed by indexer snapshot RPC + existing Redis bus deltas, `CHAINS=solana` pool + shared pool, `X-Tick` monotonic reads, read-model budgets, ready ≤ 30 s; replaces st-indexerd HTTP and evm-api after 7 d response parity per route; FE switches to `market.*` |
| 2c | history routes read `trades_v2`, rollups v2, `pulse_evm` on the home cluster |
| 3 | `st-market` read models switch their producer from the indexer to `st-state` (snapshot from Blob checkpoint mirror + deltas); enrichment jobs replace request-path RPC; immutable settled candle chunks and CDN cache rules as code |
| 4 | reads prefer replica B via chproxy |
| 5 | new chains appear in `/chains` with no serving code change (acceptance test) |
| 6 | edge st-market read models from `rt.{chain}`; `ST_API_ROLE=read` replicas at edges with session cache and Postgres read replica |
