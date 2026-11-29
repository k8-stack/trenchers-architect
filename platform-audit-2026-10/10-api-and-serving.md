# 10 — API and read-serving tier (st-api, st-mcpd, st-ai, wallet-tracker-api)

Status: DRAFT · 2026-10-29 · Stream 10 · Sources: backend `d0dc05d9a` (`/home/anand/TrenchersAI/st-wt-audit-main`), frontend `96fd1238a` (`fe-wt-audit-main`), prod images `5a5c9f8a6` (st-api, st-ai) and `b02340a44` (st-mcpd, wallet-tracker*). Live telemetry windows are stated per claim; 7-day windows end 2026-10-29 ~18:02Z. Raw outputs: `evidence/10-api/`.

**Deployed vs pinned.** `git log 5a5c9f8a6..d0dc05d9a -- crates/st-api crates/st-db/src/pool.rs crates/st-db/src/repo_trackers.rs crates/st-mcp crates/st-ai k8s/frankfurt/apps/st-api.yaml` returns nothing [Verified], so every st-api, st-mcp and st-ai code citation below is also what runs in prod.

## Summary

1. st-api is the only read/write HTTP tier in front of Postgres for user state. It serves ~10.88 M requests per 7 days (18.0 req/s mean, `http_requests_total`, 2026-10-22 18:00Z to 10-29 18:02Z) from 2 pods (HPA min 2, max 3, CPU target 65%, currently 30%). 348 method+path registrations are in `router.rs`, plus about 60 more in merged sub-routers (social, private chat, arena, admin arena, telemetry) [Verified count, sub-router figure Inferred].
2. **The serving plane is Postgres-bound, not ClickHouse-bound.** The API's ClickHouse footprint is small and shape-labelled (identity lookups, KOL job, AI reads: about 4.9 TB read per 7 days, 31 % of it from one background job). Every pool timeout in the live incident is a Postgres pool timeout. One pool of 18 connections per pod is the real admission limit; the per-group `ConcurrencyLimitLayer` permits add up to about 276 in-flight requests per pod, 15 times the pool.
3. **Live incident root cause (17:13Z, 17:19Z, 17:47-17:48Z bursts).** A background/WS-triggered "position card" recompute reads *every* `tracked_wallet_trades` row for one `(user, mint)`; the largest observed read returned 99,786 rows and the slowest hit the 120 s server `statement_timeout`. That one statement held on average 5.4 of the 36 pool connections across both pods for the 42 min measured (13,571 connection-seconds, a lower bound), and the burst minutes empty the pool. It runs even though `TRACKED_TRADE_DB_WRITES=0` (PA-10-01).
4. **Auth couples the money path to the read path.** `require_auth` does two uncached Postgres reads per authenticated request (`users` by id, then the allow-list) before any handler runs. When the shared pool is empty, `/trade/swap/prepare`, `/orders` and every other route fail or queue at the same point (PA-10-02). Money routes have their own concurrency semaphore (10) but not their own pool.
5. No handler deadline exists, server role `statement_timeout` is 120 s and `idle_in_transaction_session_timeout` is 0 for the role st-api uses [Verified, `db_query` 18:05Z]. Pool acquire is 5 s. Together: a request can wait 5 s then 500, while a query can hold its connection for 120 s (PA-10-03; security-audit DOS-005 and DOS-015 already cover the absence of timeouts).
6. Per-user rate limiting exists on only 54 call sites in 24 handler files. The five most expensive routes by busy-time (`/portfolio/holdings`, `/bots`, `/portfolio`, `/bots/{id}/*`) have none; they are bounded only by the group semaphore and Cloudflare per-IP (PA-10-05).
7. `/tokens/{mint}/exec-context` is 47 % of all request volume (5.10 M, 8.4 req/s) and unauthenticated. It is cheap per call (mean 28 ms) and its upstream spend is globally capped (5 Helius/s, 5 aggregator/s in the full scope; the FE only calls `scope=slippage`, which costs no upstream calls) [Verified].
8. AI market-SQL guardrail probe returns 503 on 100 % of calls for 7 days (2,553 of 2,554) because the `st_ai_ro` ClickHouse role fails authentication (Code 516); st-ai therefore withholds its free-form query tool (PA-10-06).
9. st-mcpd and wallet-tracker-api are low-risk and almost idle: MCP saw 7,576 requests and 1 registered OAuth client in 7 days; wallet-tracker-api used 1 millicore and logged nothing in 60 min with `WT_TRACKER_READS=off`.
10. Multi-replica: st-api already runs 2-3 replicas; the 2026-07 double-execution blockers for orders are fixed in code (`try_claim_triggered`). What still blocks *regional* st-api is the boot-time `run_migrations`, singleton leaders, `swap:idem` claims, per-replica pubsub subscriptions and about 30 cache-fill Redis writes (PA-10-11). HPA scales on CPU only while the bottleneck is the DB pool (PA-10-10).

## Scope and method

In scope: st-api (`crates/st-api`, `k8s/frankfurt/apps/st-api.yaml`, `hpa.yaml`, `services.yaml`), st-mcpd (`crates/st-mcp`, `st-mcpd.yaml`), st-ai (`crates/st-ai`, `st-ai.yaml`), wallet-tracker-api (`st-wallet-tracker-api.yaml`). Out of scope here (other streams): WebSocket delivery (08), bots and execution (09), Redis internals (06), ClickHouse/Postgres schema audit (07).

Method:
- Route inventory by parsing `router.rs` (every `.route(` with its enclosing group, auth layer and concurrency layer) into `evidence/10-api/st-api-route-inventory.csv` (348 rows). The `traits_heuristic` column is a grep of the handler body and under-reports (rate limits applied through helpers are missed); it is a lead, not evidence.
- Cost ranking from 7-day Prometheus on `http_requests_total` and `http_request_duration_seconds` (metric defined at `crates/st-common/src/metrics.rs:3500-3535`, recorded in `crates/st-api/src/middleware.rs:599-622 @ d0dc05d9a`). Busy-seconds = histogram `_sum`.
- ClickHouse bytes per API shape from `system.query_log` grouped by the `shape=` token in `log_comment` (`crates/st-common/src/ch_shapes.rs:94-102`). This attributes bytes to a *query shape*, not an HTTP route; the mapping shape to route is by code reading.
- RPC credits from `helius_credits_estimated_total{lane="st-api"}`. The label set is `{method, lane}`; there is no route label, so route attribution is by call-site reading (Inferred).
- Incident evidence from `kubectl logs` of both st-api pods (`--since=6h`, redacted copy in `evidence/10-api/st-api-pool-timeout-log-extract-redacted.txt`), `st_db_pool_connections`, and `db_query` (read-only) on `platform_production`.
- Redis: `kubectl exec redis-0` was refused by the auto-mode classifier, so no `CLIENT LIST`/`INFO`. Redis facts below come from code and from the Redis exporter metrics only.

## Findings

### 1. Serving-plane diagram

```mermaid
flowchart LR
  FE[Browser FE\npolls: holdings 30 s, wallets 60 s,\nwatchlist 10 s, realized 60 s]
  CF[Cloudflare Pro\nflexible SSL, 5 custom rules,\n2 per-IP rate limits]
  AGENT[MCP clients\nclaude.ai chatgpt.com ...]
  LBA[Azure LB st-api :80\nsource ranges = CF CIDRs]
  LBM[Azure LB st-mcpd :80\nsource ranges = CF CIDRs]
  API[st-api x2 (HPA 2-3)\naxum :8080, metrics :9090\npool 18 + 1 migration conn per pod]
  MCP[st-mcpd x2 (HPA 2-4)\nstateless MCP gateway]
  AI[st-ai x1\nFastAPI :8000, asyncpg pool 2-10]
  WT[st-wallet-tracker-api x2\ninternal :8086 x-wt-token]
  PG[(Supabase Postgres\nPgBouncer :6543 transaction mode\nmax_connections 160)]
  RD[(Redis redis-0\n3.4 GB, 125 clients)]
  CH[(ClickHouse\nHTTP :8123)]
  IDX[st-indexerd\n/pulse /terminal APIs]
  RPC[Helius RPC + Priority Fee]
  EXT[Jupiter / DexScreener / Jito / Privy]
  FE --> CF --> LBA --> API
  AGENT --> CF --> LBM --> MCP
  MCP -->|ST_API_INTERNAL_URL http://st-api\nx-st-mcp-gateway header| API
  API -->|http://st-ai:8000 /ai/* forward| AI
  AI -->|http://st-api /internal/ai/* + ST_INTERNAL_TOKEN| API
  AI --> PG
  API --> PG
  API --> RD
  API -->|ChConfig::shared HTTP| CH
  API --> RPC
  API --> EXT
  API -.->|/wallets/addr/tracker/* proxy\nWT_TRACKER_READS=off, 0 traffic| WT
  WT --> PG
  WT --> CH
  FE -.->|market data, candles, holders\nnot via st-api| IDX
  RD -. pulse:events price:updates\nbots:events:critical wallets:* .-> API
```

Legend: solid = verified connection (code or manifest); dashed = inferred or currently unused. Candle/holder/token-board traffic goes straight from the FE to st-indexerd and is not an st-api route (stream 08).

### 2. Edge, auth and groups

`build_router` (`crates/st-api/src/router.rs:101-780 @ d0dc05d9a`) builds 16 router groups, each with its own `ConcurrencyLimitLayer` (a tower semaphore: requests wait, they are not shed [Verified, router.rs:221-222 comments]). Constants at `router.rs:23-32`: `MONEY_CONCURRENCY=10`, `PROTECTED_CONCURRENCY=20`, `ARENA_CONCURRENCY=20`, `PUBLIC_READS_CONCURRENCY=30`.

| Group | Routes (method+path) | Auth | Concurrency | Notes |
|---|---:|---|---:|---|
| liveness `/health/live` | 1 | none | none | kubelet probe; decoupled from DB |
| public `/health`, `/auth/privy`, `/auth/refresh` | 3 | none; per-IP `AuthAttempt` 20/min, `RefreshIp` 120/min | 10 | `/health` does `SELECT 1` and Redis `PING` per call (`routes/health.rs:40-52`) |
| tokens | 8 | none | 30 | metadata, **exec-context**, onchain-metadata, market, `/price/sol`, fees, wallet created-mints (CH), wallet sol-balance (RPC, 10 s cache) |
| public_reads | 4 | none; per-IP `Read` budget | 30 | `/public/kols`, `/public/tokens-meta`, deletion-status |
| leaderboard | 1 | none | 30 | |
| mcp_oauth | 5 | none; per-IP `McpOauth` 60/min, `McpRegister` 10/h | 10 | OAuth 2.1 AS for st-mcpd |
| public_watchlist | 1 | optional | 50 | |
| telemetry (flag) | 2 | none; 4/min/IP, 12 KiB | own | `ST_CLIENT_TELEMETRY=1` in prod; 69,807 req/7d |
| **protected** | 232 (+~30 sub-router) | `require_auth` (JWT, or MCP token via gate) | **20 shared by ~260 routes** | all user reads/writes except money |
| money | 6 | `require_auth` | 10 | `/trade/swap`, `/trade/preview`, prepare/complete, `POST/DELETE /orders` |
| arena_public / viewer / clone | 13 | `arena_gate` (+`require_auth` for 2) | 20 each | gated by rollout cohort |
| admin (JWT + `ADMIN_USER_IDS`) | 11 | `require_auth`+`require_admin` | 5 | |
| ops_token_admin | 51 (+21 admin_arena) | `X-Ops-Token` | 5 | API-002 |
| support_notify | 1 | `X-Support-Notify-Token` | 5 | |
| internal_ai | 11 | `x-internal-token` | 5 | st-ai only |
| internal_ai_market | 9 | `x-internal-token` | 4 | model-authored SQL lives here |
| internal_lab | 3 | `x-internal-token` | 2 | |
| ws | 1 | `?token=` query | none | `/ws` compatibility route |

Sum of permits per pod = 276 (counting each arena group and all admin groups at their caps) against a pool of 18. [Verified arithmetic from `router.rs` constants]. This is why the pool, not the semaphores, is the real limiter; excess requests sit in `sqlx` acquire for up to 5 s and then fail with `Database("pool timed out while waiting for an open connection")` (`crates/st-db/src/pool.rs:57`).

Layers outside the groups (`router.rs:756-772`): `track_http_metrics`, `trace_http`, a 1 MiB body limit (bounded profile uploads excepted), CORS, compression. There is no `TimeoutLayer` and no load shed (security-audit DOS-005, cited, not redone).

**Auth cost per request.** `require_auth` (`middleware.rs:20-144`) verifies the JWT, then calls `session_admitted` (`middleware.rs:169-196`), which runs `user_repo.get_by_id` (`SELECT id, wallet_address, display_name, ... FROM users`) and, unless the wall is down, `whitelist_repo.is_allowed` (`repo_whitelist.rs:86-116`, `SELECT EXISTS ... login_whitelist`). No cache sits in between [Verified: neither function holds a cache; the lifecycle check reuses the loaded row "so revocation costs no extra round trip"]. At ~1,000 req/min cluster-wide that is about 2,000 extra PG acquires per minute, before handlers run (PA-10-02).

RBAC summary: user JWT (`ro` claim for ops "view as user" sessions, refused on writes by `ops_view::rejects_method`), admin = `ADMIN_USER_IDS` env allow-list (never a DB role), four distinct shared-secret headers for service callers (ops, support-notify, internal AI, MCP gateway). 24 `/internal/*` routes live on the public listener (API-004, cited).

### 3. Route inventory (families)

Full list: Appendix A and `evidence/10-api/st-api-route-inventory.csv`. The families below group the 348 registrations; "RL" is the per-user Redis sliding-window group called inside the handler.

| Family | Representative routes | Stores touched | Cache layer and TTL | Rate limit | Upstream |
|---|---|---|---|---|---|
| Identity/session | `/auth/privy`, `/auth/refresh`, `/me`, `/me/settings` | PG users, Redis | none | `AuthAttempt` 20/min/IP, `RefreshIp` 120/min/IP, `SettingsWrite` 120/min | Privy fetch_identity |
| Portfolio reads | `/portfolio`, `/portfolio/holdings`, `/portfolio/positions`, `/portfolio/realized`, `/portfolio/history` | PG (ledger, trades), Redis, CH (identity), RPC | on-chain SOL 15 s, SPL 30 s (`wallet_chain_cache.rs:58-64`), swap history 90 s (`portfolio.rs:632`), transfers 60 s (`:4448`) | **none** in `portfolio.rs` | Helius `getTokenAccountsByOwner`, `getBalance`; Jupiter/DexScreener prices |
| Bots reads | `/bots`, `/bots/{id}`, `/bots/{id}/trades`, `/stats`, `/positions`, `/pnl/window`, `/watching`, `/rejected-mints`, `/bots/stats`, `/bots/notifications*` | PG (`bot_trades` 3.0 M rows, `bot_notifications` 5.2 M rows), Redis | `/bots/leaderboard` 60 s (`bot_leaderboard.rs:85`); others none | `FleetStats` 120/min on `/bots/stats` only; 1 call site in 41 `bots.rs` handlers | none |
| Bot control (writes) | start/pause/allocate/withdraw/config, `POST /bots*` | PG, Redis (`botcmd:{region}` stream), st-botd | n/a | per-handler | st-botd |
| Wallets | `/wallets`, `/wallets/{addr}/scan`, `/wallets/{addr}/sol-balance`, import/export, `/auth/*-wallet` | PG, Redis, RPC | sol-balance 10 s (`wallets.rs:850`) | `Export` 3/h on export | Helius |
| Trackers/KOL/X | `/trackers*`, `/trackers/monitor`, `/trackers/tokens-meta`, `/public/kols`, `/x/*` | PG (`tracked_wallet_trades` 19.8 M rows / 14 GB), Redis, CH (KOL job), RPC | monitor 300 s (`trackers.rs:794`), transfers 60 s, scan balance 60 s | `Read` 60/min on 5 trackers sites, 7 on x | Helius gTFA, X API (breaker open on `api_x_tracker`) |
| Trading (money) | `/trade/swap*`, `/trade/preview`, `/trade/quote`, `/orders` | PG, Redis (`swap:idem`, `swap:intent`), RPC, Jupiter | exec-context per-mint (see below) | `Trade` 60/min (`TRADE_RATE_LIMIT_MAX=60`), `TradeQuote` 30, `PrepareWarm` 24, `SellInitSubmit` 20 | Helius, Jupiter/DFlow, Jito |
| Token reads (public) | `/tokens/{mint}/exec-context`, `/market`, `/metadata`, `/price/sol`, `/fees/recommendation` | in-process maps, Redis `pulse:events` tape, PG none | exec-context 200 ms interval, 10 s stale max, 30 s idle prune, 2,048 mints cap (`exec_context.rs:73-82`) | none (CF per-IP only) | Helius priority fee 5/s, aggregator 5/s (full scope only) |
| AI forward | `/ai/*`, `/bots/{id}/ai/*` | st-ai (HTTP) | none | owned by st-ai (`rl:user:{id}:ai_chat`) | Anthropic via st-ai |
| Internal AI | `/internal/ai/market/*`, `/internal/ai/bots/*`, `/internal/ai/lab/*` | CH (read-only role), PG, Redis `botcmd` | none | service token; own semaphores 4-5 | CH |
| Admin/ops | `/admin/*` (62 rows) | PG, Redis, Slack | n/a | semaphore 5 | Privy, Slack |
| Social/chat/arena | `/conversations*`, `/arena/*`, `/profile-images` | PG, Redis | arena public cache | `ChatRead/Write/Lookup/Search` fail closed | none |
| MCP surface | `/oauth/*`, `/mcp/whoami`, `/me/mcp/*` | PG, Redis | none | `McpOauth`, `McpRegister` | CIMD fetch |
| WebSocket | `/ws` | Redis pubsub | n/a | none (DOS-007) | none |

Rate-limit coverage [Verified by grep]: `check_rate_limit*(` appears 54 times in 24 files under `st-api/src/routes`. `routes/portfolio.rs` has 8 handlers and 0 call sites; `routes/bots.rs` has 41 handlers and 1. Redis limiter errors fail open for everything except chat, account deletion and the MCP step-up (`rate_limit.rs:140-148`).

### 4. Route cost ranking (7 days)

Window 2026-10-22 18:00Z to 2026-10-29 18:03Z. Data: `evidence/10-api/prom-7d-route-cost.txt`. Rank is by busy-seconds (sum of handler latency), which is the best available proxy for held connections and CPU.

| # | Route | Requests | req/s | Busy s | Mean ms | p50 ms | p99 ms | Main store |
|---:|---|---:|---:|---:|---:|---:|---:|---|
| 1 | `/portfolio/holdings` | 1,833,693 | 3.03 | 231,608 | 126 | 50 | 1,098 | PG + Redis + RPC + CH identity |
| 2 | `/tokens/{mint}/exec-context` | 5,099,161 | 8.43 | 144,419 | 28 | n/a | 246 | in-process, Redis tape |
| 3 | `/bots` | 425,908 | 0.70 | 54,336 | 128 | 81 | 800 | PG |
| 4 | `/bots/notifications` | 617,202 | 1.02 | 31,591 | 51 | 26 | 401 | PG (5.2 M row table) |
| 5 | `/portfolio` | 82,627 | 0.14 | 22,316 | 270 | 139 | 1,976 | PG + RPC |
| 6 | `/bots/{id}/trades` | 283,511 | 0.47 | 16,668 | 59 | 32 | 421 | PG (3.0 M row table) |
| 7 | `/bots/{id}` | 109,841 | 0.18 | 13,393 | 122 | 77 | 776 | PG |
| 8 | `/bots/{id}/stats` | 110,513 | 0.18 | 13,174 | 119 | 74 | 668 | PG |
| 9 | `/bots/{id}/pnl/window` | 110,100 | 0.18 | 12,041 | 109 | 77 | 561 | PG |
| 10 | `/portfolio/realized` | 82,106 | 0.14 | 11,822 | 144 | 87 | 886 | PG |
| 11 | `/bots/stats` | 31,622 | 0.05 | 9,597 | 303 | n/a | 2,992 | PG, sequential walk of up to 50 bots |
| 12 | `/bots/{id}/positions` | 220,231 | 0.36 | 9,111 | 41 | 22 | 326 | PG |
| 13 | `/bots/notifications/unread-count` | 150,760 | 0.25 | 7,566 | 50 | 25 | 390 | PG |
| 14 | `/portfolio/positions` | 89,270 | 0.15 | 7,327 | 82 | 38 | 818 | PG + prices |
| 15 | `/trades` | 82,609 | 0.14 | 3,801 | 46 | 24 | 344 | PG |
| 16 | `/trackers/tokens-meta` | 44,954 | 0.07 | 3,759 | 84 | n/a | 1,323 | PG + Redis + DexScreener |
| 17 | `/wallets/{addr}/scan` | 574 | 0.001 | 2,361 | **4,114** | n/a | n/a | RPC walk |

Reading it:
- The top eight cost routes are all Postgres reads that the FE polls (`/portfolio/holdings` every 30 s with `staleTime` 20 s: `use-portfolio-holdings-query.ts:50-67`; `/wallets` every 60 s: `use-wallets.ts:134`; watchlist 10 s: `use-watchlist.ts:33`). Request volume scales with open tabs, not with trading.
- Trading is a rounding error on this plane: `/trade/swap` 0 requests, `/trade/swap/prepare` 920, `/trade/swap/complete` 68, `/orders` (reads+writes) 82,565 in 7 days. Bot trades run in st-botd.
- Errors: 5xx totals about 3,960 per 7 days (0.036 %), of which 2,553 are the permanently failing AI guardrail route (PA-10-06). User-facing 5xx are 500s on pool-timeout routes (`/portfolio/holdings` 241, `/bots/{id}/trades` 56, `/bots/{id}/stats` 45) and `/price/sol` 502 (316, upstream).
- 429 count is 364 in 7 days: the per-user limiter almost never fires.
- CH bytes per route are not attributable (no route label on CH shapes); see section 6.
- PG pool wait per route is not exported as a metric; the nearest evidence is the log of slow acquires. In 16:11-18:02Z logs the routes with the most "time to acquire exceeded slow threshold" WARNs were `/bots/{id}/trades` 152, `/portfolio/holdings` 110, `/bots/{id}/stats` 95, plus **10 on `/trade/swap/prepare`** and 550 with no route (background tasks) (`evidence/10-api/st-api-slow-acquire-by-route.txt`).

### 5. Route family to stores to cost to freshness to failure mode

"When a store is slow" means: that store's latency rises to multiple seconds. Behaviours are from code unless stated.

| Route family | Stores (in order of dependence) | Cost (7 d busy-s share of top 17) | Freshness | Failure mode when PG is slow | When Redis is slow | When CH is slow | When RPC/upstream is slow |
|---|---|---:|---|---|---|---|---|
| `/portfolio/holdings` | PG (user row, ledger cost basis 250 ms budget), Redis chain cache, RPC, CH identity (6 s deadline) | 41 % | balances 15-30 s cached | auth fails at `session_admitted` (500/401), ledger part drops to "holdings without PnL" (`get_holdings: wallet-set lookup timed out`) | `ConnectionManager` has no response timeout (DOS-006) so handler hangs holding a semaphore slot | identity gap-fill silently skipped | serves stale chain-cache accounts (log: "serving stale accounts") |
| Bots reads (`/bots*`, notifications) | PG only (+Redis leaderboard) | 29 % | live (no cache) | 500 on pool timeout; FE retries; cluster-wide pool contention | rate limiter fails open | none | none |
| `/portfolio`, `/realized`, `/positions` | PG, RPC, prices (Jupiter/DexScreener) | 8 % | 15-90 s caches | same as above | same | none | partial prices |
| exec-context | in-process maps fed by Redis `pulse:events`; Helius+Jito+aggregator for full scope | 25 % | 200 ms refresh, 10 s stale then `null` | not touched | tape stops, fields become `null` after 10 s | not touched | last value held while younger than 10 s |
| Trackers monitor/scan | PG `tracked_wallet_trades` (19.8 M rows), Redis 300 s card cache, RPC | 1 % but drives incident | 60-300 s | the position-card recompute (section 8) | cache miss storm | n/a | Helius gTFA walk |
| Trading `/trade/*`, `/orders` | PG (auth, intent, idem), Redis `swap:idem` NX, RPC, Jupiter/DFlow, Jito | <1 % | live | auth reads fail first; `prepare` showed slow acquires | `swap:idem` failure blocks submit (fail-safe) | none | confirm path up to ~30 s holds a money slot |
| AI forward | st-ai, which uses PG, Redis, Anthropic | p50 4.3 s / p95 18.1 s | live | st-ai pool 2-10, `command_timeout` 10 s | st-ai limiter | free-form SQL tool withheld (guardrail 503) | model latency dominates |
| MCP | Redis (st-mcpd limits), st-api (all authz), PG via st-api | negligible | live | structured 503 with Retry-After from st-mcpd | reads fail open, writes fail closed | n/a | n/a |
| Admin/ops | PG, Redis | negligible | live | 5-slot semaphore | n/a | n/a | n/a |

### 6. ClickHouse footprint of the API

Data: `evidence/10-api/ch-api-shapes-7d.txt` (query_log 2026-10-23 00:00Z to 10-29 18:06Z). Route-to-shape mapping is by code reading (`clickhouse_trades.rs`, `wallet_ledger/ch.rs`, `routes/internal_ai.rs`, `consistency_parity.rs`).

| Shape (lane) | Called from | Queries | Read (GB) | p50 / p99 ms | Errors |
|---|---|---:|---:|---|---:|
| `api_kol_day_chunk` (background) | KOL leaderboard job (`providers/kol_leaderboard.rs`), not a request path | 612 | **1,564.8** | 3,547 / 105,741 (max 120,050) | 3 |
| `ai_token_summary` (ai) | `/internal/ai/market/token-analysis` | 10,064 | 1,316.6 | 11 / 1,299 | 5 |
| `api_identity_lookup` (interactive) | `enrich_identity_via_clickhouse` in holdings/positions (`portfolio.rs:155-200`) | 43,945 | 805.4 | 7 / 251 | 5 |
| `wt_token_identity` (interactive) | wallet ledger token identity | 5,700 | 370.5 | 302 / 1,990 | 130 |
| `ai_pulse_window`, `ai_token_traders`, `ai_migrations` (ai) | `/internal/ai/market/*` | 7,177 | 610.4 | 11-234 / 41-1,635 | 5 |
| `wt_fills_read` (interactive) | wallet ledger | 221 | 39.4 | 1,123 / 7,271 | 3 |
| other `api_*` background | KOL increment, parity, part_log, frontier | 3,933 | 68 | 3-42 / 18-1,666 | 0 |
| `wt_token_identity` (**writer**) | ledger write-back | 33,530 | 0.2 | 2 / 12 | **7,176 (21.4 %)** |

Observations:
- Total API-attributed read about 4.9 TB per 7 days. No request path scans `pulse.trades` any more (the 29 TiB/day tracked-wallet scan described in `clickhouse_trades.rs:1-45` is removed). Cited prior work: `architect/clickhouse-optimization/workload-map.md` row for the `ai` lane (line 365); this audit adds the KOL background shape.
- `api_kol_day_chunk` is the single largest API-attributed ClickHouse reader and has timeouts at 120 s (3 errors). It belongs to the background lane, so it competes with interactive reads only through shared server resources (security-audit DOS-004).
- `wt_token_identity` writer: 7,176 of 33,530 INSERTs fail with `CANNOT_READ_ALL_DATA` (code 33, 4,650) and `ATTEMPT_TO_READ_AFTER_EOF` (code 32, 814): a truncated RowBinary body. [Verified failure rate; cause Hypothesis: client builds the body from a row layout that does not match the table, or the HTTP body is cut at a size limit]. See PA-10-08.

### 7. Helius RPC credits from the API

Metric: `helius_credits_estimated_total{lane="st-api"}`, a published-rate estimate, not billed credits. Window 7 days to 2026-10-29 18:02Z (`evidence/10-api/prom-pool-and-misc.txt`).

| Method (lane st-api) | Calls | Est. credits | Likely caller (Inferred from call sites) |
|---|---:|---:|---|
| `getProgramAccounts` | 206,001 | 2,059,893 (10 credits/call, `st-solana/src/client.rs:1628,1763`) | pool discovery by memcmp in `st-engine/src/executor.rs` (pumpswap bridge scans at 13987, 17596, 18054, ...); reached through quote/route enrichment, not through user swaps (only 920 `prepare` calls in 7 days) |
| `getTokenAccountsByOwner` | n/a | 974,334 | `wallet_chain_cache.rs` (holdings, SPL 30 s TTL) |
| `getTransactionsForAddress` | 40,724 | 778,806 | tracked-wallet RPC backfill walks in `wallet_tracker.rs` |
| `getBalance` | 736,218 | 736,220 | SOL balance paths (`wallet_chain_cache.rs` 15 s TTL, `/wallets`, bot wallets) |
| `getPriorityFeeEstimate` | 732,715 | 732,712 | fee mirror at 500 ms (`FEE_MIRROR_INTERVAL_MS=500`, leader-gated) and exec-context full scope (5/s cap) |
| `getMultipleAccounts` | 293,024 | n/a | pool/venue reads |
| rest | | about 600 k | |
| **Total st-api lane** | | **5.89 M** (0.84 M/day) | |

Context: st-api is the second-largest lane after `cohort_backfill` (6.54 M), ahead of `wt_walk` (4.98 M, walker, not the API). Active alerts at 18:08Z include `RpcCreditBurnRateCeiling` (>3 M/day, critical) and `HeliusCreditsProjectedExhaustion`. API-only credit use is 28 % of the 3 M/day ceiling.

Route attribution is not possible from metrics: there is no route or request-class label on the credit counters. A safe collection plan is in "Measurements not available".

`/solana/rpc`, `/solana/submit`, `/solana/blockhash` are authenticated relays to the keyed Helius URL (API-006): 5, 73 and 1,175 requests in 7 days, so negligible today.

### 8. Postgres pool, end to end

**Configuration chain [Verified].**
- Env: `ST__DATABASE__MAX_CONNECTIONS=18`, `ST__DATABASE__MIN_CONNECTIONS=6` (live deploy env, `evidence/10-api/st-api-live-env.txt`; manifest `st-api.yaml` lines ~341-344). Defaults 20/5 (`st-config/src/lib.rs:1474-1479`). `max_lifetime` 1800 s, `idle_timeout` 600 s (defaults, not overridden in prod).
- Pool builder `crates/st-db/src/pool.rs:49-66`: `statement_cache_capacity(0)`, `acquire_timeout(5 s)` hard-coded, no client-side `statement_timeout`.
- Boot: `connect_pool_with_retry` (20 attempts, 0.5 s to 5 s backoff, `main.rs:129-175`), then `run_migrations` on one dedicated connection preferring `MIGRATION_DATABASE_URL` (direct :5432, session mode) because sqlx's migrator takes a session `pg_advisory_lock` that strands under transaction pooling (`pool.rs:100-150`). Whether `MIGRATION_DATABASE_URL` is set in prod is [Unknown] (secret; not read).
- Endpoint: `DATABASE_URL` points at the Supabase dedicated PgBouncer on :6543, transaction mode (`st-api.yaml:79-84`, `pool.rs:9-30`); value not read.
- Pools per pod: exactly **one** application pool (18) plus the one-shot migration connection. All other `PgPoolOptions::new` sites under `st-api/src` are test fixtures or `bin/` tools [Verified by grep and `#[cfg(test)]` positions]. Background tasks share the same pool as request handlers, so a background burst competes directly with user requests.
- Pool gauge: `st_db_pool_connections{state=size|idle}` sampled every 10 s (`pool.rs:94-110`), plus `db_pool_connections_*` every 15 s (`main.rs:233-246`).

**Budget against the server.**

| Consumer | Replicas | Pool max each | Total max | Source |
|---|---:|---:|---:|---|
| st-api | 2 now, HPA max 3 | 18 | 36 now, **54** at max | `hpa.yaml:34,50`, live env |
| st-botd | 1 | 20 (default) | 20 | prior doc `db-pool-timeout-sell-path-diagnosis.md` §3.2; not re-verified |
| st-ai | 1 | min 2 / max 10 (`settings.py:38-60`) | 10 | prior doc said "10 fixed"; **now configurable and 2-10** |
| st-indexerd | 1 | ad hoc pools of 1-2 | about 10 | prior doc |
| st-wallet-tracker (+api, walker) | 1+2+1 | `wt_app` 7 and `wt_shared_ro` 3 seen | 10 | `pg_stat_activity` 18:05Z |
| **Application ceiling** | | | about 130 at HPA max, about 112 today | |
| Server `max_connections` | | | 160, 3 reserved | `db_query` 18:05Z |

At 18:05Z 41 backends were visible to the ops role; 20 more owned by role `postgres` are listed with NULL state (the read-only role cannot see another role's activity). PgBouncer multiplexes client connections onto server backends, so client-side pool totals are not server connections. The binding constraint is the app-side pool of 18 per pod, not Postgres: this matches `db-pool-timeout-sell-path-diagnosis.md` §8.4 (2026-09-02) and has not changed.

**Server-side timeouts for the role st-api uses.** `statement_timeout=120000 ms`, `lock_timeout=0`, `idle_in_transaction_session_timeout=0` (`pg_settings`, 18:05Z). Roles `wt_app` (5 s / 2 s / 10 s) and `wt_shared_ro` (2 s / 1 s / 10 s) are bounded; st-api is not. So an idle-in-transaction session in st-api would never be reaped by the server.

**Which routes and jobs hold connections.** Measured as connection-seconds held by slow statements logged by sqlx (threshold-limited, so a lower bound), both pods, 17:20:00Z to 18:02:00Z (2,520 s; capacity 36 connections), `evidence/10-api/pool-connection-seconds-by-statement.txt`:

| Statement | Origin | Statements | Conn-seconds | Avg connections held |
|---|---|---:|---:|---:|
| `tracked_wallet_trades WHERE user_id=$1 AND mint=$2 ORDER BY detected_at` | `emit_position_card` (`wallet_tracker.rs:2985-3005`, repo `repo_trackers.rs:1066-1082`) | 327 | 13,571 | **5.4** |
| `WITH legs AS (... bot_trades ... PARTITION BY mint)` | tuner scheduler `closed_full_exits_since` (`repo_tuner.rs:1585-1610`, `tuner/scheduler.rs:507,536`) | 385 | 922 | 0.4 |
| `bot_trades JOIN bots ... WHERE t.user_id=$1 ... LIMIT` | `/trades`-style list | 58 | 377 | 0.1 |
| `users get_by_id` | auth path | 21 | 34 | 0.0 (but see PA-10-02) |

Size of the position-card reads (from `rows_returned` in the same logs): median 18.9 s, p90 120.0 s, maximum 120.2 s, with row counts up to 99,786 per call. The table has an index `(user_id, mint, detected_at)` (`db_query`, `pg_indexes`), so the cost is the volume of rows returned (about 100 k wide rows), not a missing index. Table `tracked_wallet_trades` is about 19.8 M rows and 14 GB (`pg_class.reltuples`, `pg_total_relation_size`).

### 9. The live pool-timeout incident (2026-10-29 17:13Z to 17:48Z)

Timeline from `kubectl logs` (counts of "pool timed out while waiting for an open connection", 10-minute buckets, `evidence/10-api/st-api-pool-timeout-timeline.txt`):

| Bucket (UTC) | pod pnkmm | pod 5gcrt | Notes |
|---|---:|---:|---|
| 16:10 | 13 | n/a (log starts 17:19) | |
| 16:40 | 4 | n/a | |
| 17:10 | 15 | 55 | burst at 17:13Z (26 5xx/min) and 17:19Z (52 5xx/min) |
| 17:20 | 0 | 1 | |
| 17:40 | 29 | 160 | burst 17:47-17:48Z (72 5xx/min at 17:48) |
| 17:50 onward | 0 | 0 | quiet through 18:09Z |

`st_db_pool_connections{state="idle"}` hit 0 at 17:13, 17:19, 17:23 (pod 5gcrt), 17:13 (6sjdr), 17:19 and 17:48 (pnkmm). Idle-zero minutes in the last 6 h: 15.5, 8.5 and 0.5 on the three pods. Cluster 5xx/min peaked at 26, 52 and 72 out of about 1,000 requests/min. The 17:40 bucket also produced 97 "analytics: account-state read failed; event dropped (fail closed)" lines (PostHog events lost while the pool was empty).

What failed (message and route, both pods): `/portfolio/holdings` 23, `/bots/{id}/trades` 18, `/bots/{id}/stats` 15, `/bots/{id}/rejected-mints` 7, `/wallets` 4, `/bots/stats` 4, and about 35 other routes once each; background callers: `analytics` 97, `wallet_tracker` 34, `live_config` 6, `tuner::scheduler` 6, `alerts` 5, `trade_hooks` 4, `bot_archive` 3.

What held the connections. In the 17:46:30Z-17:49:30Z window alone the pods logged 497 slow acquires, 138 slow statements and 65 "archive step incomplete" lines. Across the full retained logs the dominant statement was the position-card read (405 slow executions; p90 = 120.0 s, so at least 10 % ran into the 120 s server timeout), then the tuner window query (391 executions, median 1.7 s, max 12.1 s).

Mechanism [Verified for the statement and its cost; trigger path Inferred]:
1. A tracked-wallet trade event arrives over `wallets:*` pattern subscription. After the (now disabled) DB insert, the handler calls `emit_position_card` once per `(user, mint)` per 2 s (`CARD_RECOMPUTE_MIN_GAP`, `wallet_tracker.rs:635,1793`), also after RPC backfills (`:2960`).
2. `emit_position_card` calls `list_trades_by_user_mint`, which `fetch_all`s every historical row for that pair (up to about 100 k rows) on the shared pool. There is no row cap, no concurrency semaphore and no deadline on this call (the semaphore `trade_db_sem` only guards the insert branch, `:1695-1700`).
3. With `TRACKED_TRADE_DB_WRITES=0` (manifest line ~345-368, alert `TrackedTradePersistenceDisabled` firing since 10-27) the table stops growing but the recompute still reads the old rows, so the read amplification survives the "rollback".
4. Each such read holds one of 18 connections for 19 s median and 120 s at the server timeout. A few hot mints tracked by several users in the same seconds consume the pool; every other route then fails at `session_admitted` or at its own query after the 5 s acquire timeout.
5. The same pool also serves the tuner window query, `bot_archive` steps, analytics and the auth reads, which widens the blast radius.

This is the same shape as the 2026-09-17 incident that produced the kill switch (manifest comment: "Pulled during the st-api DB pool exhaustion incident"; re-arm ticket TRE-4492 "bound the per-trade Monitor-card recompute") and as the 08-26/08-27 chronic phase in `architect/db-pool-timeout-sell-path-diagnosis.md` §5. The tracked-trades kill switch removed the write side only.

Not established: which specific `(user, mint)` pairs, how many concurrent recomputes ran in the burst minutes (statement start times are not logged), and whether Supabase compute (CPU/IO) was saturated during the bursts. The sell-path doc's open question 4 ("why does utilisation reach 1.0 daily") is answered for today by this evidence but not proven for other days.

Sell-path diagnosis doc (`architect/db-pool-timeout-sell-path-diagnosis.md`, 2026-09-02) status of its claims against today:
- st-api pool 18 per pod: unchanged. Replica count: doc said 3; now 2 (HPA min 2, max 3).
- Retry coverage ~1.3 % (`with_pool_retry`, 9 sites): not re-measured; the retained st-api logs of 2026-10-29 (6 h) contain 0 "db pool acquire timed out; retrying" lines against 277 pool-timeout errors, consistent with st-api paths being unprotected.
- st-ai pool: doc said hard 10; it is now 2-10 with a 10 s command timeout (`settings.py:38-60`).
- Recommendation 4 (metric-backed alert on pool acquire failures): `DbPoolSaturated` exists (`main.rs:230-246` comment); not re-verified whether it fired for these bursts.

### 10. Redis use in st-api

Facts from code at `d0dc05d9a`; live Redis state could not be sampled (`exec` refused). Exporter: 3.40 GB used, 125 clients at 18:11Z (shared by every service; stream 06 owns the capacity analysis).

| Use | Key / channel | Behaviour | Replica effect |
|---|---|---|---|
| Per-user rate limits | `rl:user:{id}:{group}` ZSET, atomic `ZREMRANGEBYSCORE/ZADD/ZCARD/EXPIRE` (`rate_limit.rs:206-228`) | fails open except chat, deletion, MCP step-up | shared, safe |
| Per-IP budgets | `authip:`, `rl:ip` (OAuth, `/telemetry`, public reads) | per-IP, trust of `CF-Connecting-IP` | shared |
| Singleton leader | `st-api:writers:leader` `SET NX EX 15`, renew 5 s, sticky (`leader.rs:48-54`) | gates price publisher, snapshot, sol/kol feeders, notifications, gamification, PostHog, tuner scheduler | one active replica |
| Own leaders | `portfolio:pnl:leader`, `deposit:ledger:leader`, `xtracker:leader`, `walletstream:leader`, `kolscan:warm:leader` | per-task | safe |
| Pub/sub subscriptions (per replica) | `pulse:events` x2 (`exec_context.rs:1185`, `price_publisher.rs:81`), `price:updates` x3 (`order_executor`, `portfolio_pnl`, `alerts`), `wallets:*` pattern x2 (`wallet_tracker.rs:1426`, `wallet_meta_consumer.rs:260`), `bots:events:critical` via `ST_API_BOT_EVENTS_CHANNEL=critical`, `botd_control` channels, `xtracker` | every replica ingests everything it subscribes to | fan-in cost scales with replicas |
| Caches | `tokens:meta:`, `trackers:scan*:`, `trackers:monitor:` (300 s), `chain:sol:` 15 s / `chain:spl:` 30 s, `wallets:solbal:` 10 s, `portfolio:swaphist:` 90 s, `portfolio:transfers:` 60 s, `das:hit:`/`das:miss:`, `tokens:watchlist_count:` 300 s | fills are Redis writes from read paths | blocks read-only regional pods (about 30 writing sites) |
| Idempotency/intents | `swap:idem` SET NX, `swap:intent:`, `swap:settling:`, `unrecorded_fills:` | money-path | needs the primary Redis |
| Streams | `bots:facts` producer/consumer (`BOTS_FACTS_STREAM`, `ST_API_FACTS_CONSUMER` both commented out in prod manifest, i.e. legacy leader-gated writers active), `botcmd:{region}` | | |
| MCP | `mcp:idem:*`, `mcp:stepup:rl:*` | | |

**bots:events and the OOM history.**
- 2026-07-23: ~3 OOMs/day from redis-rs unbounded pubsub buffers when `alerts.rs` did two table scans per `price:updates` message (memory `st-api-oom-redis-pubsub-leak`).
- 2026-09-10 06:26-06:30Z: all three pods OOM-looped at 1,792 Mi because they ingested the aggregate `bots:events` bus (5,847 msg/s of `bot_watch_update`); the fix was `ST_API_BOT_EVENTS_CHANNEL=critical`.
- Today: `ST_API_BOT_EVENTS_CHANNEL=critical` and `BOTS_PER_USER_CHANNELS=1` are set in the live deployment [Verified, `st-api-live-env.txt`]. st-api memory is 1,201 Mi and 1,074 Mi on the two pods against 1,792 Mi (67 % and 60 %), 6 h max 1,348 Mi. `kube_pod_container_status_last_terminated_reason` shows four st-api pods whose last termination reason in the 7-day window was `OOMKilled` (pods `57d68bb666-224fs`, `78b846f9b9-5l5fk`, `798c89b66c-j5rhh`, `798c89b66c-v9jgw`); their timestamps were not collected, so whether any occurred after the 09-10 fix rollout date is [Unknown]. The residual risk is the one in `st-api-glibc-retention-ratchet`: working set drifts to about 1.2-1.35 GiB with `GLIBC_TUNABLES` arena_max=2.
- No pubsub consumer in st-api is bounded in bytes; a slow consumer on any of the 9 subscriptions above grows an unbounded redis-rs channel [Verified for the redis-rs behaviour by the 07-23 heap profile; not re-profiled].

**Migrations at boot.** Every st-api start runs `run_migrations` (once per rolling-update pod, surge pod included). Two services (st-api, st-botd) take the same advisory lock; the 2026-10-05 deadlock and 2026-07-10 CrashLoop history are documented in `pool.rs:100-170`. This is the first blocker for read-only regional replicas.

### 11. What blocks multi-replica and regional st-api

Status of the 2026-07-27 list (`memory: st-api-multi-replica-blockers`) against code at `d0dc05d9a`:

| Item (2026-07) | Status now |
|---|---|
| A1 orders double fire | **Fixed**: `PgOrderRepo::try_claim_triggered` (`order_executor.rs:445`) and `try_claim_dca_leg` with `AND status='pending'` guards (`repo_orders.rs:349,446`) [Verified] |
| A2 sniper, A3 copytrade double execution | [Unknown]: not re-traced; sniper has click-claim logic (`st-sniper/src/coordinator.rs:158-166`) but spend-limit locality was not checked. Needs a read of `engine.rs` spend limiter. |
| B duplicate writers | Mitigated by `SingletonLeader` (`leader.rs`), tuner scheduler gated by it [Verified] |
| C delivery gaps | Not re-verified |
| E process-local state served over HTTP | Not re-verified |

Running at 2 replicas is therefore proven by operation (pods Running 6 h, 0 restarts) but the money-adjacent items A2/A3 are unaudited here. What still blocks a *read-only regional* st-api (design in memory `redis-bus-and-edge-architecture`, `multi-region-fanout-plan`):
1. `run_migrations` at boot and the migration advisory lock.
2. Single-writer leader (`st-api:writers:leader`) and five own leaders: a regional pod cannot be leader but must not elect itself if it has a local Redis.
3. `swap:idem` SET NX, `swap:intent` and rate-limit windows need the primary Redis; a regional cache Redis would split user budgets.
4. About 30 read-path cache-fill writes to Redis.
5. Postgres is a single Supabase Frankfurt primary reached through a transaction pooler; every authenticated request makes two PG round trips (PA-10-02). A regional pod adds a WAN RTT to each, so the auth read cache is a prerequisite.
6. HPA signals: CPU only (target 65 %, now 30 %) while the pool is the bottleneck; `maxReplicas: 3` is a relief valve from the 2026-08-23 Micro-instance incident (`hpa.yaml:35-50`) and caps the pool total at 54.
7. `/ws` compatibility route hosts a `WsManager` in st-api and consumes `event_tx`, so st-api also carries a WS fan-out per pod (`main.rs:1857-1866`).

### 12. st-mcpd (public MCP gateway)

Exposure [Verified]: `Service/st-mcpd` type LoadBalancer `9.141.149.91`, `loadBalancerSourceRanges` = 15 Cloudflare CIDRs (`st-mcpd.yaml:~135-160`), proxied `mcp.trenchers.ai` over Cloudflare Flexible SSL (origin HTTP :80). Pods: 2 (HPA 2-4, CPU 1 %), `runAsNonRoot`, read-only root FS, drop ALL caps, no service-account token, 512 Mi limit, 10-11 Mi used.

What it exposes: one `POST /mcp` Streamable HTTP endpoint with tools in `crates/st-mcp/src/tools/` (account, ai, autotune, bots, config, lifecycle, operations, portfolio, positions, wallet), resources and prompts. All authorization is in st-api (opaque hashed `trn_mcp_*` tokens accepted only with `x-st-mcp-gateway`; deny-by-default route policy `crates/st-api/src/mcp/policy.rs`; OAuth 2.1 AS at `/oauth/*` on the public st-api listener).

Limits (docs/architecture/st-mcp.md §14, not re-tested): reads 120/min per grant, writes 30/min, live writes 10/min per user, `ai_ask` 6/min, identical-call guard, invalid-token windows 120/min per (IP, token prefix) and 600/min per IP, body 256 KiB, 3 in-flight per grant, st-api `MCP_MAX_INFLIGHT=8` per replica. Live scope: `MCP_LIVE_SCOPE_ENABLED=true`, `MCP_LIVE_APPROVALS=off` [Verified, live env]. Prior verdict (memory `st-mcp-public-mcp-server-program`): live scope NO-GO until an approved live action was proven; today live scope is on with approvals off. The doc §6 defines per-action human approval for fund/withdraw; whether `MCP_LIVE_APPROVALS=off` disables that approval or only the optional extra step was not traced [Unknown]. Treat as a question for the security stream.

Live traffic (7 days, `mcp_requests_total`, `mcp_auth_failures_total`, `mcp_oauth_events_total`): 7,576 requests; auth failures `missing` 4,567, `unavailable` 12, `invalid` 0; OAuth: 1 client registered, 3 codes issued, 2 tokens issued, 391 refreshes, **2,182 `refresh_reuse`**. The reuse count is 5.6x the refreshes; reuse detection is expected to revoke the grant family. Cause [Hypothesis]: a client retrying an already-rotated refresh token in a loop. Safe check: log filter on `refresh_reuse` events by client id.

Abuse surface: low. Unauthenticated work per request is bounded by CF per-IP limit, the per-IP invalid-token windows and the 10-slot `mcp_oauth` semaphore on st-api; `/oauth/authorize` may fetch a client-metadata document (CIMD) so it is an outbound-fetch primitive limited to 60/min/IP (`rate_limit.rs` `McpOauth`). `/oauth/register` writes a stranger-chosen row at 10/h/IP. Cloudflare has no rate-limit rule for `mcp` (security-audit CF-004).

### 13. st-ai

- Topology: Deployment 1 replica on `apparm`, 100 m / 512 Mi requests, 1 CPU / 1 Gi limit, using 2 m CPU and 374 Mi now. `ST_API_INTERNAL_URL=http://st-api` (Service round-robin across st-api pods, through the public-listener `/internal/ai/*` routes with `x-internal-token`). st-api forwards every `/ai/*` and `/bots/{id}/ai/*` request to `http://st-ai:8000`; blank `ST_AI_SERVICE_URL` makes all of them 503 (manifest comment). So st-ai and st-api are mutually dependent: user turns go api to ai, tool calls go ai to api.
- Stores: asyncpg pool min 2, max 10, `command_timeout` 10 s, acquire 5 s (`settings.py:38-60`); Redis; Anthropic and other model APIs.
- Latency (`ai_request_duration_seconds`, 7 d): p50 4.26 s, p95 18.1 s; `ai_requests_total` ok 13,585, auth_failed 16, server_error 0.
- Internal reads by st-ai through st-api (7 d requests): `market/token-analysis` 3,556 (mean 423 ms, p99 2.3 s), `market/pulse` 2,875, `market/recent-migrations` 2,811, `market/guardrails` 2,554 (**100 % 503**), `runtime-status/{id}` 325, `market/token-traders` 384. Bot-control writes are rare (`start` 0, `fund` 0, `pause` 1, `withdraw` 3).
- `AiClaimsFailingClosed` (expr `sum(increase(ai_ungrounded_claim_total{resolution="failed_closed"}[6h])) > 0`, `monitoring-alerts.yaml:2268-2274`) has been firing since 2026-10-29 13:47Z. 7-day counts: `failed_closed` 52, `corrected` 11. It fires on any single trip, so with a steady rate it is effectively always on and carries no new information; the underlying signal (the model repeated a false "done" claim after being told) needs a rate or ratio threshold. The 6-hour log filter query did not run (`logs_query` returned a client error), so per-conversation causes are [Unknown].
- Tuner subsystem (runs in st-api, uses st-ai models): `TunerFailing` for `claude-haiku-4-5` (196 consecutive failures), `gpt-5.6-luna` (65) and `gpt-5.6-sol` (13), `TunerFailingFleetWide`, `TunerOwnerBudgetStarving` all firing since about 12:00Z. This stream did not investigate the tuner's model calls; flagging as an owner question.

### 14. wallet-tracker-api

Deployment `st-wallet-tracker-api` x2 (`WT_ROLE=api`), internal read API on :8086 with `x-wt-token`, ops port :8085, 1 m CPU and 252-283 Mi each, no log lines in 60 min. Roles `wt_app` (5 s statement timeout) and `wt_shared_ro` (2 s), CH reader role, `WT_CH_API_PERMITS=12`. st-api reaches it through `routes/wallet_tracker_proxy.rs` (`/wallets/{addr}/tracker/*`) with `ST_WALLET_TRACKER_URL`; prod pins `WT_TRACKER_READS=off`, `WT_TRACKER_CARD=off`, `WT_TRACKER_STRICT=off` (owner decision 2026-10-18/19), and the prometheus query for tracker proxy paths returns nothing, so there is zero st-api to tracker-api read traffic [Verified, 7 d]. Only `/wallets/{addr}/ledger/status` (1,324 requests) is served from st-api's own ledger path. The two replicas are therefore idle capacity; the active load lives in the single `st-wallet-tracker` and walker (`wt_walk` 4.98 M credits per 7 days, `AppErrorRateSpike` firing since 13:03Z), outside this stream.

### 15. Security and operations at the API edge (Phase 7 block)

Cite, do not redo: `architect/security-audit/` (134 + 55 findings). Relevant IDs: CF-001 (flexible SSL, origin plaintext), CF-002 (origin lock is IP-range only), CF-003 (no managed WAF), CF-004 (per-IP rate limits only), API-001 (`ST__SERVER__ENVIRONMENT` unset in prod), API-002 (~55 `/admin/*` routes behind one `X-Ops-Token`), API-004 (24 `/internal/*` routes on the public listener), API-006 (open Helius relay), DOS-005 (no timeouts, queueing semaphores), DOS-006 (Redis `ConnectionManager` has no response timeout), DOS-007 (anonymous `/ws`), DOS-015.

What this stream adds, with evidence:

| Topic | Evidence | Assessment |
|---|---|---|
| Exposed services | `kubectl get svc` 18:00Z: LoadBalancers `st-api 4.182.3.94`, `st-indexerd`, `st-mcpd`, `st-ws-server`, all :80; `loadBalancerSourceRanges` on st-api and st-mcpd are the 15 Cloudflare CIDRs (live JSONPath, `evidence/10-api/svc-loadbalancers.txt`). `externalTrafficPolicy: Cluster`. Metrics port 9090 is a ClusterIP service. | Verified. Consistent with CF-002: anyone with a Cloudflare account can route to the origin IP, bypassing this zone's rules. |
| Expensive-endpoint resource exhaustion | pool 18 per pod vs 276 semaphore permits; no timeouts; 120 s statement timeout; unauthenticated `/health` does PG + Redis per call (356 k per 7 d, 402 returned 503) | The cheapest way to degrade st-api is a few dozen requests to any DB-backed route, authenticated or via `/health` (10 concurrent slots, each holds one pool acquire). Authentication is not needed for `/health`. P2 (PA-10-14). |
| Unauthenticated work | tokens group (8 routes, semaphore 30, no per-IP budget in handler): exec-context (capped upstream), `/wallets/{addr}/created-mints` (CH, 65 queries/7 d), `/wallets/{addr}/sol-balance` (RPC, 10 s cache, any address) | Bounded by caches and global caps; per-address cache keys mean an attacker can iterate addresses to defeat the 10 s cache, each miss costing one `getBalance` credit. [Inferred] |
| Cloudflare lesson 10-28 | `memory: indexerd-oom-flood-2026-10-27`: a 40 req/10 s per-IP rule on `/candles` blocked real users (FE 1 s preloads, `warm=1`) and was deleted 07:19Z | Applies to st-api: do not put tight per-IP limits on high-fan-out FE routes (`/portfolio/holdings`, `/bots/*`, `/wallets`); route-class budgets must be derived from FE poll rates in section 4. A safe starting ceiling per IP for `/portfolio/holdings` would be well above 1 request per 30 s per tab times tabs per NAT. |
| Cloudflare config in repo | `k8s/frankfurt/docs/cloudflare-dns.md` documents DNS and the Flexible SSL rule only; hostnames in it still say `-staging` and list 3 hosts; the live rule is "grown beyond" (doc line 28). The 5 custom rules and 2 rate limits are not in the repo | [Verified] config drift risk: the real edge posture is not reviewable from code. |
| Overprivileged identities | st-api connects as role `postgres` (owner, BYPASSRLS) with no role timeouts; `ops_mcp_readonly` has no `rolconfig`; st-ai gets the full `trenchers-secrets` via `envFrom` | Cite security-audit; the pool incident shows the cost of an unbounded role. |
| Malformed input | `validate_mint` accepts base58-shaped strings; ClickHouse paths guard identifiers with a base58 alphabet check (`clickhouse_trades.rs:56-77`); 1 MiB body cap | Bounded, [Verified]. |
| Deployment-induced downtime | `maxSurge 1 / maxUnavailable 0`, `terminationGracePeriodSeconds 120` (`st-api.yaml:10-60`); each new pod runs `run_migrations` while old pods serve | Zero-downtime design; the risk is surge-pod migration lock wait. |
| Alert gaps relevant here | `StApiErrors` and `ApiHighLatencyP99` fire on symptoms. No alert fires on "pool idle==0 for N minutes per pod" (the 15.5 and 8.5 idle-zero minutes in 6 h) other than `DbPoolSaturated` [not verified firing]. No alert on the AI guardrail 100 % 503. `AiClaimsFailingClosed` fires on any single occurrence | PA-10-06, PA-10-15 |

## Findings table

| ID | Severity | Status | One line | Evidence |
|---|---|---|---|---|
| PA-10-01 | P1 | Verified (cause), open | Position-card recompute `list_trades_by_user_mint` returns up to 99,786 rows per `(user, mint)` on the shared pool, 19 s median and 120 s at timeout, still active with `TRACKED_TRADE_DB_WRITES=0`; held 5.4 of 36 pool connections on average over 42 min and empties the pool in bursts | `wallet_tracker.rs:635,1693-1800,2960,2985-3005 @ d0dc05d9a`; `repo_trackers.rs:1066-1082`; `evidence/10-api/pool-connection-seconds-by-statement.txt`, `st-api-slow-statements-1740Z.txt`; logs 17:10-17:50Z |
| PA-10-02 | P1 | Verified | Every authenticated request makes two uncached PG reads (`users`, `login_whitelist`) before the handler; money routes share the pool, so pool exhaustion fails prepare/orders at the auth step | `middleware.rs:20-144,169-196`; `repo_whitelist.rs:86-116`; 10 slow acquires on `/trade/swap/prepare` (`st-api-slow-acquire-by-route.txt`) |
| PA-10-03 | P1 | Verified | No handler timeout; server `statement_timeout` 120 s, `idle_in_transaction_session_timeout` 0, `lock_timeout` 0 for the st-api role; pool acquire 5 s; 276 semaphore permits vs 18 connections | `pool.rs:49-66`; `router.rs:23-32`; `db_query pg_settings` 18:05Z; security-audit DOS-005/015 |
| PA-10-04 | P2 | Verified | Tuner scheduler runs a full-history window query on `bot_trades` for each active bot every 60 s (385 slow runs in 42 min, median 1.7 s, max 12.1 s), plus `stats_snapshot`; competes with request traffic on the same pool | `repo_tuner.rs:1585-1610`; `tuner/scheduler.rs:44,507,536` |
| PA-10-05 | P2 | Verified | Per-user rate limiting covers 54 call sites in 24 files; `/portfolio/*` (0 of 8 handlers) and `/bots/*` (1 of 41) have none, and these are the top cost routes; limiter fails open on Redis error | grep of `check_rate_limit*`; `rate_limit.rs:140-148`; section 4 |
| PA-10-06 | P2 | Verified (symptom), cause Verified | `/internal/ai/market/guardrails` returned 503 on 2,553 of 2,554 calls in 7 days: ClickHouse `st_ai_ro` authentication fails (Code 516), so st-ai withholds the free-form market-query tool | log line "guardrail probe could not be answered ... AUTHENTICATION_FAILED"; `internal_ai.rs:3594-3680`; Prom 7 d |
| PA-10-07 | P2 | Verified (volume), Inferred (callers) | st-api spends 5.89 M estimated Helius credits per 7 days; 2.06 M from `getProgramAccounts` (206 k calls, 10 credits each) not driven by user swaps; no route label to attribute | `helius_credits_estimated_total` 7 d; `st-solana/src/client.rs:1628,1763`; `executor.rs:13987` |
| PA-10-08 | P2 | Verified (rate), Hypothesis (cause) | 21.4 % (7,176 of 33,530) of `wt_token_identity` ClickHouse INSERTs fail with `CANNOT_READ_ALL_DATA` / `ATTEMPT_TO_READ_AFTER_EOF` | `system.query_log` 2026-10-23 to 10-29, `ch-api-shapes-7d.txt` |
| PA-10-09 | P2 | Verified | `api_kol_day_chunk` background job reads 1.56 TB per 7 days with p99 105.7 s and max 120.05 s; largest API-attributed CH reader | `ch-api-shapes-7d.txt` |
| PA-10-10 | P2 | Verified | HPA scales on CPU only (30 % vs 65 % target) while the binding limit is the 18-connection per-pod pool; `maxReplicas 3` caps pool total at 54 because of the 2026-08-23 Micro-instance incident; 4 st-api pods OOMKilled in 7 days (timestamps not collected) | `hpa.yaml:34-61`; `kube_pod_container_status_last_terminated_reason` |
| PA-10-11 | P2 | Verified (list), Unknown (sniper/copytrade) | Regional/read-only st-api blocked by boot `run_migrations`, singleton leaders, `swap:idem`, per-replica pubsub fan-in (9 subscriptions) and about 30 cache-fill writes; sniper/copytrade spend-limit locality not re-traced | sections 10-11 |
| PA-10-12 | P2 | Verified | `/tokens/{mint}/exec-context` is 47 % of request volume (5.10 M per 7 d), unauthenticated, no per-IP budget; cost bounded by global upstream caps (5/s Helius, 5/s aggregator, full scope) and the free `scope=slippage` path | `router.rs:132-163`; `exec_context.rs:240-270`; `use-exec-context.ts:111` |
| PA-10-13 | P2 | Verified (symptom) | `/wallets/{addr}/scan` mean 4.1 s over 574 calls (2,361 busy-s); RPC walk on the request path with a shared 20-slot group | Prom 7 d |
| PA-10-14 | P3 | Verified | `/health` (public, 356 k per 7 d) takes a PG connection and a Redis PING per call and returns 503 under pool saturation (402 times); st-mcpd readiness and external monitors depend on it | `routes/health.rs:40-110`; Prom 7 d |
| PA-10-15 | P3 | Verified | `AiClaimsFailingClosed` fires on any single trip (>0 in 6 h), so it has been on since 13:47Z with 52 trips per 7 d; no rate threshold | `monitoring-alerts.yaml:2268-2274`; Prom 7 d |
| PA-10-16 | P3 | Verified (counts), Hypothesis (cause) | MCP OAuth `refresh_reuse` 2,182 vs 391 refreshes in 7 days; one registered client | `mcp_oauth_events_total` 7 d |
| PA-10-17 | P3 | Verified | `MCP_LIVE_SCOPE_ENABLED=true` with `MCP_LIVE_APPROVALS=off`; earlier program verdict required one approved live action proven before enabling; effect of `off` on per-action approval not traced | live env; memory `st-mcp-public-mcp-server-program` |
| PA-10-18 | P3 | Verified | wallet-tracker-api x2 idle (1 m CPU, 252-283 Mi each, 0 st-api read traffic, flags `off`) | `kubectl top`, Prom 7 d |
| PA-10-19 | P3 | Verified | Edge config is not in the repo: `cloudflare-dns.md` lists 3 staging hostnames and one rule; live custom rules and rate limits are unreviewable from code | doc lines 7-45 |
| PA-10-20 | P3 | Verified | Prior docs stale: sell-path doc says st-ai pool fixed at 10 and st-api 3 replicas; now 2-10 and 2 | section 9 |
| PA-10-21 | P2 | Verified | Analytics events are dropped "fail closed" on account-state read failure when the pool is empty (97 in the 17:40 bucket) | log 17:40-17:50Z |

## Measurements not available (and the safe way to collect each)

| Gap | Why | Safe collection |
|---|---|---|
| Idle-in-transaction and per-session holders in Postgres | `ops_mcp_readonly` sees NULL state for role `postgres` sessions | A `pg_monitor`-granted read-only role, or Supabase `query_logs` via the Supabase MCP (read) filtered on long `duration` |
| Postgres CPU/IO during bursts | Supabase metrics not scraped | Supabase MCP `get_advisors` / metrics export for 17:10-17:50Z |
| Per-route PG pool wait | sqlx exposes no per-acquire histogram; only size/idle gauges | Wrap `acquire` in a metric with a `route` label from the tracing span; interim: count `sqlx::pool::acquire` WARNs by `http.route` (done for 16:11-18:02Z) |
| Statement start time and concurrency of the position-card reads | sqlx logs elapsed at finish | Add `started_at` span attribute; or sample `pg_stat_activity` every 5 s using a role that can see them |
| Which `(user, mint)` pairs cause 100 k-row reads | not logged | `SELECT user_id, mint, count(*) ... GROUP BY ... ORDER BY 3 DESC LIMIT 20` on `tracked_wallet_trades` is a heavy scan (a bounded variant timed out at 30 s via `db_query`); run against the user_mint index with a per-user filter or use `pg_stats` |
| Redis `CLIENT LIST`, per-key sizes, subscriber counts, maxmemory | `kubectl exec` refused by classifier | Ask the owner to allow exec for `redis-cli INFO/CLIENT LIST` under the CONVENTIONS allow-list, or add `redis_exporter` per-DB key and `client_recv_buffer` metrics |
| RPC credits per route | counters have `{method, lane}` only | Add a `route` or request-class label via a task-local in `MeteredHttpSender`; interim: Tempo traces filtered by `rpc.method` |
| ClickHouse bytes per HTTP route | shapes, not routes | Put the route name into `log_comment` for interactive shapes |
| Timing of the 4 st-api OOMKills | `last_terminated_timestamp` not exported | `kubectl get pod -o jsonpath` on running pods only shows current; query Loki/Prom range `kube_pod_container_status_restarts_total` per pod over 7 d (the MCP range tool is clamped to 1 h per call; repeat in 1 h steps) |
| CF edge rules and WAF events | repo does not hold them; zone token not used | Read via the owner-held Cloudflare token (`memory: cloudflare-api-token`), GET-only |
| Per-conversation AI claim failures | `logs_query` returned a client error | `kubectl logs deploy/st-ai --since=24h \| grep "ungrounded claim in turn tail"` |
| `MIGRATION_DATABASE_URL` set in prod? | secret value not read | `secrets_list` name-only listing |

## Unresolved questions

1. Why does a single `(user, mint)` pair have about 100 k tracked trades: how many wallets does that user track and is the table retained forever (14 GB, 19.8 M rows)? Retention or a row cap on the recompute would remove the incident class.
2. Are the 17:13, 17:19 and 17:48 bursts triggered by a specific mint going viral (many tracked wallets trading at once) or by a periodic job? The `wallets:*` event volume per minute for those minutes would answer it.
3. Did the pool-exhaustion bursts coincide with Supabase compute saturation, or is the database idle and only the client pool full?
4. Why do `getProgramAccounts` lookups reach 206 k per week from the API lane when user swaps are about 1,000 per week? Which path calls them (exec-context venue enrichment, order executor, quote)?
5. What does `MCP_LIVE_APPROVALS=off` do to the per-action human approval for fund/withdraw?
6. Is `st_ai_ro` missing in ClickHouse (never created in this cluster), or did its password rotate?
7. Are sniper and copytrade engines in st-api safe at N replicas (spend limits and claims)?
8. Why does the `wt_token_identity` writer's RowBinary body truncate for 21 % of INSERTs?

## Reproducible commands/queries (read-only)

Window for all: 2026-10-22 18:00Z to 2026-10-29 18:03Z unless stated.

```
# Route cost (expected: list of {path, value}; /portfolio/holdings first by busy-seconds)
topk(25, sum by (path) (increase(http_request_duration_seconds_sum[7d])))
topk(40, sum by (path) (increase(http_requests_total[7d])))
histogram_quantile(0.99, sum by (path, le) (rate(http_request_duration_seconds_bucket[7d])))
sum by (path, status) (increase(http_requests_total{status=~"5.."}[7d]))

# Pool saturation (expected: idle=0 minutes per pod)
sum by (pod)(count_over_time((st_db_pool_connections{state="idle",namespace="trenchers",pod=~"st-api.*"} == 0)[6h:15s])) * 15 / 60

# Helius credits (expected: lane=st-api about 5.9 M over 7 d)
topk(15, sum by (lane, method)(increase(helius_credits_estimated_total{namespace="trenchers"}[7d])))

# Incident logs (expected: ERROR "pool timed out while waiting for an open connection", sqlx::query WARN slow statements)
kubectl --context franktrench-production-admin -n trenchers logs <st-api-pod> --since=6h
# per statement conn-seconds: parse sqlx::query WARN lines, field elapsed_secs, group by db.statement prefix

# ClickHouse API shapes (expected: ~16 rows, api_kol_day_chunk largest read)
SELECT extract(log_comment,'shape=(\w+)') shape, extract(log_comment,'lane=(\w+)') lane, count(), round(sum(read_bytes)/1e9,1) read_gb, quantile(0.99)(query_duration_ms)
FROM system.query_log WHERE event_date >= today()-7 AND log_comment LIKE 'shape=api_%' GROUP BY shape, lane ORDER BY read_gb DESC

# Postgres settings and role timeouts (db_query, platform_production)
select name, setting from pg_settings where name in ('max_connections','statement_timeout','idle_in_transaction_session_timeout','lock_timeout');
select rolname, rolconfig from pg_roles where rolname in ('postgres','wt_app','wt_shared_ro');
select relname, reltuples::bigint, pg_size_pretty(pg_total_relation_size(oid)) from pg_class where relname in ('tracked_wallet_trades','bot_trades','bot_notifications');
select indexname, indexdef from pg_indexes where tablename='tracked_wallet_trades';

# Services and exposure
kubectl --context franktrench-production-admin -n trenchers get svc,hpa,pods
kubectl --context franktrench-production-admin -n trenchers get svc st-api -o jsonpath='{.spec.loadBalancerSourceRanges}'

# Route inventory (re-generate)
python3 parse of crates/st-api/src/router.rs  (see evidence/10-api/st-api-route-inventory.csv header)

# Pinned-vs-deployed check
git -C st-wt-audit-main log --oneline 5a5c9f8a6..d0dc05d9a -- crates/st-api crates/st-mcp crates/st-ai
```

Evidence files under `/home/anand/TrenchersAI/architect/platform-audit-2026-10/evidence/10-api/`: `prom-7d-route-cost.txt`, `prom-pool-and-misc.txt`, `ch-api-shapes-7d.txt`, `st-api-route-inventory.csv`, `st-api-live-env.txt`, `st-api-pool-timeout-timeline.txt`, `st-api-pool-timeout-log-extract-redacted.txt`, `st-api-slow-statements-1740Z.txt`, `st-api-slow-acquire-by-route.txt`, `pool-connection-seconds-by-statement.txt`, `svc-loadbalancers.txt`, `pods.txt`, `hpa.txt`.

## Appendix A. st-api route registrations in `router.rs` (348, generated from `evidence/10-api/st-api-route-inventory.csv`)

Source lines are `crates/st-api/src/router.rs @ d0dc05d9a`. Sub-routers merged from `routes::social`, `profile_images`, `private_chat`, `arena*`, `admin_arena`, `telemetry` and `tokens::retired_security_router` add about 60 more and are not listed. `hint` is the heuristic from the handler body (`rl:` = a `RateLimitGroup` named in the handler; `pg`, `redis/cache`, `ch`, `rpc`, `st-ai`, `indexer-http`, `ext-http` = keywords found); it under-reports and is a lead, not evidence.

### liveness (1): no auth, no limit

| Method | Path | Handler | Line | Hint |
|---|---|---|---:|---|
| GET | `/health/live` | `health::health_live` | 104 | - |

### public (3): no auth, semaphore 10

| Method | Path | Handler | Line | Hint |
|---|---|---|---:|---|
| GET | `/health` | `health::health_check` | 108 | pg redis/cache |
| POST | `/auth/privy` | `auth::privy_login` | 112 | rl:AuthAttempt pg redis/cache rpc |
| POST | `/auth/refresh` | `auth::refresh` | 113 | rl:AuthAttempt,RefreshIp pg redis/cache ch |

### tokens (8): no auth, semaphore 30

| Method | Path | Handler | Line | Hint |
|---|---|---|---:|---|
| GET | `/tokens/{mint}/metadata` | `tokens::get_token_metadata` | 134 | rpc ext-http |
| GET | `/tokens/{mint}/exec-context` | `tokens::get_exec_context` | 138 | - |
| GET | `/tokens/{mint}/onchain-metadata` | `tokens::get_onchain_metadata` | 142 | rpc ext-http |
| GET | `/tokens/{mint}/market` | `tokens::get_token_market` | 146 | redis/cache rpc ext-http |
| GET | `/price/sol` | `price::get_sol_price` | 150 | redis/cache |
| GET | `/fees/recommendation` | `fees::get_fee_recommendation` | 151 | redis/cache rpc ext-http |
| GET | `/wallets/{addr}/created-mints` | `wallets::get_created_mints` | 155 | redis/cache ch rpc |
| GET | `/wallets/{addr}/sol-balance` | `wallets::get_sol_balance` | 159 | rl:Read redis/cache rpc |

### public_reads (4): no auth, per-IP Read budget, semaphore 30

| Method | Path | Handler | Line | Hint |
|---|---|---|---:|---|
| POST | `PUBLIC_TOKENS_META_PATH` | `trackers::post_tokens_meta_public` | 174 | ext-http |
| GET | `PUBLIC_KOLS_PATH` | `trackers::kols_public` | 178 | redis/cache |
| GET | `/deletion-status/{receipt}` | `account_deletion::get_deletion_status` | 181 | pg |
| GET | `PUBLIC_KOLS_REGISTRY_PATH` | `trackers::kols_registry_public` | 185 | - |

### leaderboard (1): no auth, semaphore 30

| Method | Path | Handler | Line | Hint |
|---|---|---|---:|---|
| GET | `/leaderboard/{period}` | `gamification::get_leaderboard` | 193 | - |

### mcp_oauth (5): no auth, per-IP budgets, semaphore 10

| Method | Path | Handler | Line | Hint |
|---|---|---|---:|---|
| GET | `/.well-known/oauth-authorization-server` | `crate::mcp::oauth::get_metadata` | 206 | ? |
| GET | `/oauth/authorize` | `crate::mcp::oauth::authorize` | 210 | ? |
| POST | `/oauth/token` | `crate::mcp::oauth::token` | 211 | ? |
| POST | `/oauth/revoke` | `crate::mcp::oauth::revoke` | 212 | ? |
| POST | `/oauth/register` | `crate::mcp::oauth::register` | 213 | pg redis/cache rpc |

### public_watchlist (1): optional auth, semaphore 50

| Method | Path | Handler | Line | Hint |
|---|---|---|---:|---|
| GET | `/watchlist/{mint}/count` | `watchlist::count` | 304 | - |

### money (6): require_auth, semaphore 10

| Method | Path | Handler | Line | Hint |
|---|---|---|---:|---|
| POST | `/trade/swap` | `trades::execute_swap` | 248 | - |
| POST | `/trade/preview` | `trades::preview_swap` | 252 | ext-http |
| POST | `/trade/swap/prepare` | `trades::prepare_swap` | 256 | - |
| POST | `/trade/swap/complete` | `trades::complete_swap` | 257 | redis/cache rpc |
| POST | `/orders` | `orders::create_order` | 263 | rl:Trade pg redis/cache rpc |
| DELETE | `/orders/{order_id}` | `orders::cancel_order` | 264 | pg |

### protected (232): require_auth, semaphore 20 shared

| Method | Path | Handler | Line | Hint |
|---|---|---|---:|---|
| GET | `/me` | `users::get_me` | 860 | - |
| DELETE | `/me` | `account_deletion::delete_me` | 860 | pg redis/cache |
| GET | `/me/deletion` | `account_deletion::get_deletion_preflight` | 864 | rl:AccountDeletionRead redis/cache |
| POST | `/me/deletion/confirmation` | `account_deletion::post_deletion_confirmation` | 868 | rl:AccountDeletionCommit redis/cache |
| POST | `/me/onboarded` | `users::complete_onboarding` | 872 | pg |
| POST | `/me/ai-onboarded` | `users::complete_ai_onboarding` | 873 | pg |
| PUT | `/me/username` | `users::set_username` | 877 | pg |
| POST | `/me/x/verify` | `users::verify_x` | 878 | rl:Read pg redis/cache |
| GET | `/me/settings` | `users::get_settings` | 879 | pg |
| PUT | `/me/settings` | `users::set_settings` | 879 | rl:SettingsWrite pg redis/cache |
| GET | `/username/{username}/available` | `users::username_available` | 889 | pg |
| GET | `/wallets` | `wallets::list_wallets` | 893 | - |
| POST | `/wallets` | `wallets::create_wallet` | 894 | - |
| POST | `/wallets/import` | `wallets::import_wallet` | 895 | - |
| POST | `/wallets/export` | `wallets::export_wallet` | 896 | rl:Export redis/cache |
| GET | `/rewards` | `rewards::get_rewards` | 897 | rl:Read pg redis/cache rpc |
| POST | `/rewards/claim` | `rewards::claim_reward` | 898 | rl:Trade pg redis/cache rpc |
| POST | `/rewards/claim-all` | `rewards::claim_all_rewards` | 899 | rl:Trade pg redis/cache rpc |
| POST | `/rewards/tier-claim` | `tier_claim::claim_tier` | 906 | pg |
| GET | `/feature-updates/unseen` | `feature_updates::get_unseen` | 908 | ch |
| POST | `/feature-updates/{id}/seen` | `feature_updates::mark_seen` | 912 | - |
| GET | `/solana/blockhash` | `solana::get_blockhash` | 918 | redis/cache rpc ext-http |
| POST | `/solana/submit` | `solana::submit_transaction` | 919 | rpc |
| POST | `/solana/rpc` | `solana::rpc_proxy` | 920 | rpc ext-http |
| POST | `/wallets/sol-balances` | `wallets::get_sol_balances` | 924 | ch rpc |
| POST | `/wallets/last-active` | `wallets::get_last_active` | 928 | ch rpc |
| PUT | `/wallets/{wallet_id}/primary` | `wallets::set_primary` | 932 | - |
| GET | `/portfolio` | `portfolio::get_portfolio` | 936 | pg redis/cache ch rpc indexer-http ext-http |
| GET | `/portfolio/positions` | `portfolio::get_positions` | 937 | pg redis/cache ch rpc indexer-http ext-http |
| GET | `/portfolio/realized` | `portfolio::get_realized` | 941 | redis/cache rpc |
| GET | `/portfolio/realized/history` | `portfolio::get_realized_history` | 942 | pg redis/cache |
| GET | `/portfolio/holdings` | `portfolio::get_holdings` | 946 | pg |
| GET | `/portfolio/onchain-activity` | `portfolio::get_onchain_activity` | 947 | pg redis/cache rpc |
| GET | `/portfolio/transfers` | `portfolio::get_transfers` | 951 | pg redis/cache ch rpc |
| GET | `/trades` | `trades::list_trades` | 955 | rl:PrepareWarm,Trade pg rpc ext-http |
| GET | `/trades/{signature}/execution` | `trades::get_trade_execution` | 958 | pg |
| POST | `/trade/quote` | `trade_quote::quote_swap` | 965 | rl:TradeQuote redis/cache ext-http |
| POST | `/trade/sell-init/quote` | `sell_init::quote_sell_init` | 968 | rl:TradeQuote redis/cache |
| GET | `/orders` | `orders::list_orders` | 974 | pg |
| GET | `/orders/{order_id}` | `orders::get_order` | 975 | - |
| GET | `/orders/{order_id}/events` | `orders::get_order_events` | 976 | pg |
| GET | `/orders/{order_id}/slices` | `orders::get_twap_slices` | 980 | pg |
| GET | `/gamification/me` | `gamification::get_my_gamification` | 984 | pg |
| GET | `/gamification/referral` | `gamification::get_my_referral` | 988 | - |
| GET | `/gamification/referrals` | `gamification::get_my_referrals` | 992 | pg |
| POST | `/gamification/claim` | `gamification::claim_referral_commissions` | 996 | - |
| GET | `/gamification/quests` | `gamification::get_my_quests` | 1000 | pg |
| POST | `/gamification/quests/claim` | `gamification::claim_my_quests` | 1004 | pg |
| GET | `/gamification/rakeback` | `gamification::get_my_rakeback` | 1008 | pg |
| POST | `/gamification/rakeback/claim` | `gamification::claim_rakeback` | 1012 | rl:Trade pg redis/cache rpc |
| GET | `/gamification/bots/{bot_id}/rewards` | `gamification::get_bot_rewards` | 1019 | pg |
| POST | `/gamification/bots/{bot_id}/claim` | `gamification::claim_bot_rewards` | 1023 | rl:Trade pg redis/cache rpc |
| GET | `/leaderboard/{period}/me` | `gamification::get_my_leaderboard_rank` | 1031 | - |
| GET | `/auth/agents-wallet` | `agents_wallet::get_agents_wallet` | 1035 | pg |
| POST | `/auth/agents-wallet` | `agents_wallet::register_agents_wallet` | 1035 | pg rpc |
| GET | `/auth/agents-wallet/summary` | `bots::agents_wallet_summary` | 1044 | pg |
| POST | `/auth/agents-wallet/retire` | `agents_wallet::retire_agents_wallet` | 1050 | pg |
| GET | `/auth/imported-wallet` | `imported_wallet::get_imported_wallet` | 1054 | pg |
| POST | `/auth/imported-wallet` | `imported_wallet::register_imported_wallet` | 1054 | pg ch rpc |
| POST | `/auth/session-wallet/challenge` | `crate::session_wallets::challenge` | 1059 | redis/cache |
| POST | `/auth/session-wallet` | `crate::session_wallets::register` | 1063 | pg redis/cache rpc |
| GET | `/auth/session-wallet` | `crate::session_wallets::list` | 1063 | pg rpc |
| GET | `/auth/managed-wallets` | `managed_wallets::list_managed_wallets` | 1067 | pg |
| POST | `/auth/managed-wallets` | `managed_wallets::register_managed_wallet` | 1067 | pg rpc |
| POST | `/bots` | `bots::create_bot` | 1072 | - |
| POST | `/bots/paper` | `bots::create_paper_bot` | 1074 | pg |
| GET | `/bots` | `bots::list_bots` | 1075 | pg redis/cache |
| GET | `/bots/defaults` | `bots::get_bot_defaults` | 1076 | - |
| GET | `/fees/bot-plan` | `fees::get_bot_fee_plan` | 1077 | - |
| GET | `/bots/launchpads` | `bots::get_bot_launchpads` | 1078 | redis/cache |
| POST | `BOTS_CONFIG_IMPORT_PREVIEW_PATH` | `bots::preview_bot_config_import` | 1081 | - |
| GET | `BOTS_STATS_BATCH_PATH` | `bots::get_bot_stats_batch` | 1093 | rl:FleetStats pg redis/cache |
| GET | `BOTS_LEADERBOARD_PATH` | `bot_leaderboard::get_bot_leaderboard` | 1099 | pg redis/cache |
| GET | `/bots/{id}/arena-publication` | `arena_paper_bots::get_publication` | 1103 | pg |
| PUT | `/bots/{id}/arena-publication` | `arena_paper_bots::publish` | 1103 | pg |
| DELETE | `/bots/{id}/arena-publication` | `arena_paper_bots::unpublish` | 1103 | pg redis/cache |
| GET | `/bots/notifications` | `bots::list_notifications` | 1111 | pg |
| POST | `/bots/notifications/read` | `bots::mark_notifications_read` | 1112 | pg |
| GET | `/bots/notifications/unread-count` | `bots::notifications_unread_count` | 1116 | pg rpc |
| GET | `BOTS_BY_ID_PATH` | `bots::get_bot` | 1122 | pg |
| DELETE | `BOTS_BY_ID_PATH` | `bots::delete_bot` | 1122 | pg |
| PUT | `BOTS_BY_ID_CONFIG_PATH` | `bots::update_bot_config` | 1126 | pg rpc |
| PATCH | `BOTS_BY_ID_CONFIG_PATH` | `bots::patch_bot_config` | 1126 | pg |
| POST | `/bots/{id}/config/rollback` | `bots::rollback_bot_config` | 1130 | pg |
| POST | `/bots/{id}/start` | `bots::start_bot` | 1134 | - |
| POST | `/bots/{id}/pause` | `bots::pause_bot` | 1135 | - |
| POST | `/bots/{id}/allocate` | `bots::allocate_bot` | 1136 | pg |
| POST | `/bots/{id}/deallocate` | `bots::deallocate_bot` | 1137 | pg ch rpc |
| GET | `/bots/{id}/withdrawable` | `bots::bot_withdrawable` | 1141 | pg |
| GET | `/paper-wallet` | `bots::get_paper_wallet` | 1147 | pg |
| POST | `/paper-wallet/request` | `paper_request::request_paper_sol` | 1149 | rl:PaperRequest redis/cache ext-http |
| POST | `/bots/live-confirm` | `bots::mint_live_confirmation` | 1155 | pg |
| POST | `/bots/{id}/resume` | `bots::resume_bot` | 1159 | - |
| POST | `/bots/{id}/pnl-limit/rearm` | `bots::rearm_pnl_limit` | 1162 | pg |
| GET | `/bots/{id}/archive` | `crate::bot_archive::get_archive` | 1166 | pg |
| POST | `/bots/{id}/archive` | `bots::archive_bot` | 1166 | pg |
| POST | `/bots/{id}/withdraw` | `bots::withdraw_bot` | 1170 | pg rpc |
| GET | `/bots/{id}/wallet` | `bot_wallet::get_bot_wallet` | 1175 | pg |
| POST | `/bots/{id}/wallet` | `bot_wallet::create_bot_wallet` | 1175 | pg |
| POST | `/bots/{id}/wallet/delegated` | `bot_wallet::confirm_bot_wallet_delegated` | 1179 | pg rpc |
| POST | `/bots/{id}/wallet/fund` | `bot_wallet::fund_bot_wallet` | 1183 | pg rpc |
| POST | `/bots/{id}/wallet/withdraw` | `bot_wallet::withdraw_bot_wallet` | 1187 | pg rpc |
| GET | `/bots/{id}/wallet/locked-rent` | `bot_wallet::locked_rent::get_locked_rent` | 1195 | rl:Read pg redis/cache rpc |
| POST | `/bots/{id}/wallet/locked-rent/claim` | `bot_wallet::locked_rent::claim_locked_rent` | 1199 | rl:Trade redis/cache |
| GET | `/bots/{id}/wallet/funding/{funding_id}` | `bot_wallet::get_bot_funding` | 1205 | pg rpc |
| GET | `/bots/wallets` | `bot_wallet::list_bot_wallets` | 1211 | pg rpc |
| GET | `/bots/trades` | `bot_mint_trades::list_agent_mint_trades` | 1215 | pg ext-http |
| POST | `/bots/{id}/wallet/sweep` | `bot_wallet::sweep_bot_wallet` | 1221 | rpc |
| GET | `/bots/wallet-migration/eligible` | `bot_wallet::migrate::list_migration_eligible` | 1227 | pg |
| POST | `/bots/{id}/wallet/migrate` | `bot_wallet::migrate::migrate_bot_wallet` | 1231 | pg rpc |
| GET | `/bots/wallet-migration/dead-positions` | `bot_wallet::writeoff::list_dead_positions` | 1238 | pg rpc ext-http |
| POST | `/bots/{id}/positions/{mint}/write-off` | `bot_wallet::writeoff::write_off_position` | 1242 | pg rpc ext-http |
| GET | `/agents-wallet/retirement` | `agents_wallet::agents_wallet_retirement` | 1249 | - |
| GET | `/bots/{id}/positions` | `bots::list_bot_positions` | 1253 | - |
| POST | `/bots/{id}/positions/{mint}/close` | `bots::close_bot_position` | 1257 | - |
| POST | `/bots/{id}/positions/{mint}/hold` | `bots::set_bot_position_hold` | 1261 | pg redis/cache |
| GET | `/bots/{id}/rejected-mints` | `bots::list_bot_rejected_mints` | 1267 | pg |
| PUT | `/bots/{id}/rejected-mints/{mint}` | `bots::reject_bot_mint` | 1271 | pg |
| DELETE | `/bots/{id}/rejected-mints/{mint}` | `bots::allow_bot_mint` | 1271 | pg |
| POST | `/bots/{id}/positions/{mint}/buy` | `bots::open_bot_position` | 1275 | pg rpc |
| GET | `/bots/{id}/trades` | `bots::list_bot_trades` | 1279 | - |
| GET | `/bots/{id}/trades/page` | `bots::list_bot_trades_page` | 1280 | - |
| GET | `/bots/{id}/stats` | `bots::get_bot_stats` | 1284 | pg |
| GET | `/bots/{id}/pnl/window` | `bot_pnl_window::get_bot_pnl_window` | 1286 | pg |
| GET | `/bots/{id}/reconciliation` | `bots::get_bot_reconciliation` | 1290 | pg |
| GET | `/bots/{id}/notifications` | `bots::list_bot_notifications` | 1294 | pg |
| GET | `/bots/{id}/watching` | `bots::list_bot_watching` | 1298 | indexer-http |
| GET | `/bots/{id}/config-history` | `bots::list_bot_config_history` | 1299 | - |
| GET | `/bots/{id}/auto-tune` | `tuner::get_auto_tune` | 1305 | pg |
| PUT | `/bots/{id}/auto-tune` | `tuner::put_auto_tune` | 1305 | pg |
| GET | `/bots/{id}/auto-tune/transcript` | `tuner::get_auto_tune_transcript` | 1309 | pg |
| POST | `/bots/{id}/auto-tune/pause` | `tuner::pause_auto_tune` | 1313 | pg |
| POST | `/bots/{id}/auto-tune/resume` | `tuner::resume_auto_tune` | 1317 | pg |
| POST | `/bots/{id}/auto-tune/detach` | `tuner::detach_auto_tune` | 1321 | pg |
| POST | `/ai/chat/stream` | `ai::general_chat_stream` | 1329 | - |
| POST | `/ai/conversations` | `ai::create_conversation` | 1333 | pg |
| GET | `/ai/conversations` | `ai::list_conversations` | 1333 | - |
| GET | `/ai/conversations/{id}` | `ai::get_conversation` | 1337 | - |
| PATCH | `/ai/conversations/{id}` | `ai::patch_conversation` | 1337 | - |
| GET | `/ai/conversations/{id}/sessions` | `ai::list_conversation_sessions` | 1341 | - |
| POST | `/ai/conversations/{id}/chat/stream` | `ai::conversation_chat_stream` | 1345 | - |
| POST | `/ai/conversations/{id}/regenerate/stream` | `ai::conversation_regenerate_stream` | 1349 | - |
| POST | `/bots/{id}/ai/chat/stream` | `ai::chat_stream` | 1359 | - |
| POST | `/bots/{id}/ai/insight/stream` | `ai::bot_insight_stream` | 1364 | - |
| GET | `/bots/{id}/ai/history` | `ai::history` | 1368 | - |
| GET | `/sniper/config` | `sniper::get_config` | 1375 | - |
| PUT | `/sniper/config` | `sniper::put_config` | 1376 | rl:Trade redis/cache |
| GET | `/sniper/log` | `sniper::get_log` | 1377 | - |
| POST | `/sniper/enable` | `sniper::enable` | 1378 | rl:Trade redis/cache |
| POST | `/sniper/disable` | `sniper::disable` | 1379 | rl:Trade redis/cache |
| GET | `/sniper/presets` | `sniper::list_presets` | 1380 | - |
| GET | `/sniper/config/history` | `sniper::get_history` | 1381 | - |
| POST | `/sniper/config/revert` | `sniper::revert_config` | 1382 | rl:Trade redis/cache |
| GET | `/copytrade/targets` | `copytrade::list_targets` | 1383 | - |
| POST | `/copytrade/targets` | `copytrade::add_target` | 1384 | rl:Trade redis/cache |
| PUT | `/copytrade/targets/{target_id}` | `copytrade::update_target` | 1385 | rl:Trade redis/cache |
| DELETE | `/copytrade/targets/{target_id}` | `copytrade::delete_target` | 1389 | rl:Trade redis/cache |
| GET | `/copytrade/targets/{target_id}/history` | `copytrade::target_history` | 1393 | - |
| GET | `/callouts/gate` | `callouts::gate` | 1398 | pg |
| GET | `/callouts` | `callouts::global_feed` | 1399 | pg |
| POST | `/callouts` | `callouts::create` | 1399 | pg |
| DELETE | `/callouts/{id}` | `callouts::delete` | 1403 | pg |
| POST | `/callouts/{id}/vote` | `callouts::vote` | 1404 | pg |
| GET | `/tokens/{mint}/callouts` | `callouts::token_feed` | 1405 | pg |
| GET | `/trackers` | `trackers::list_trackers` | 1406 | redis/cache ch rpc |
| POST | `/trackers` | `trackers::add_tracker` | 1407 | redis/cache ch rpc ext-http |
| DELETE | `/trackers` | `trackers::delete_all_trackers` | 1409 | - |
| POST | `/trackers/import` | `trackers::import_trackers` | 1410 | rl:Export redis/cache |
| GET | `/trackers/export` | `trackers::export_trackers` | 1411 | rl:Read redis/cache |
| GET | `/trackers/groups` | `trackers::list_groups` | 1413 | pg |
| POST | `/trackers/groups` | `trackers::create_group` | 1414 | pg |
| PUT | `/trackers/groups` | `trackers::update_group` | 1415 | pg |
| DELETE | `/trackers/groups` | `trackers::delete_group` | 1416 | pg rpc ext-http |
| GET | `/trackers/trades` | `trackers::list_trades` | 1417 | redis/cache rpc |
| POST | `PROTECTED_TOKENS_META_PATH` | `trackers::post_tokens_meta` | 1418 | rl:Read redis/cache |
| GET | `/trackers/monitor` | `trackers::monitor` | 1422 | redis/cache ch rpc indexer-http |
| GET | `/trackers/transfers` | `trackers::tracker_transfers` | 1425 | redis/cache ch rpc |
| POST | `/trackers/backfill` | `trackers::backfill_trackers` | 1429 | rl:Read redis/cache |
| GET | `PROTECTED_KOLS_PATH` | `trackers::kols` | 1433 | - |
| GET | `PROTECTED_KOLS_REGISTRY_PATH` | `trackers::kols_registry` | 1434 | rl:Read redis/cache |
| GET | `/trackers/{id}/scan` | `trackers::scan_wallet` | 1438 | redis/cache ch |
| GET | `/trackers/{id}/scan/core` | `trackers::scan_wallet_core` | 1442 | redis/cache ch |
| GET | `/wallets/{addr}/scan` | `trackers::scan_any_wallet` | 1447 | redis/cache ch rpc |
| GET | `/wallets/{addr}/scan/core` | `trackers::scan_any_wallet_core` | 1451 | redis/cache ch ext-http |
| POST | `/wallets/{addr}/prewarm` | `wallet_ledger::prewarm_wallet` | 1458 | rl:Read redis/cache ch rpc ext-http |
| GET | `/wallets/{addr}/ledger/status` | `wallet_ledger::ledger_status` | 1465 | rl:Read redis/cache ch |
| GET | `/wallets/{addr}/tracker/pnl` | `wallet_tracker_proxy::tracker_pnl` | 1472 | - |
| GET | `/wallets/{addr}/tracker/activity` | `wallet_tracker_proxy::tracker_activity` | 1476 | - |
| GET | `/wallets/{addr}/tracker/coverage` | `wallet_tracker_proxy::tracker_coverage` | 1480 | - |
| POST | `/wallets/{addr}/tracker/prewarm` | `wallet_tracker_proxy::tracker_prewarm` | 1484 | rpc |
| GET | `/wallets/{addr}/transfers` | `trackers::wallet_transfers` | 1489 | redis/cache ch |
| GET | `/trackers/{id}/balance` | `trackers::scan_balance` | 1493 | redis/cache |
| PUT | `/trackers/{id}` | `trackers::update_tracker` | 1497 | - |
| DELETE | `/trackers/{id}` | `trackers::delete_tracker` | 1498 | - |
| PUT | `/trackers/{id}/group` | `trackers::move_tracker_group` | 1499 | rpc |
| GET | `/x/subscriptions` | `x::list_subscriptions` | 1505 | rl:Read pg redis/cache |
| POST | `/x/subscriptions` | `x::subscribe` | 1506 | rl:Read pg redis/cache |
| DELETE | `/x/subscriptions` | `x::unsubscribe_all` | 1507 | rl:Read pg redis/cache |
| GET | `/x/curated-handles` | `x::curated_handles` | 1509 | pg |
| POST | `/x/subscriptions/import` | `x::import_subscriptions` | 1510 | rl:Export pg redis/cache |
| GET | `/x/subscriptions/export` | `x::export_subscriptions` | 1514 | rl:Read pg redis/cache |
| PUT | `/x/subscriptions/{handle_id}` | `x::update_toggles` | 1518 | rl:Read pg redis/cache |
| DELETE | `/x/subscriptions/{handle_id}` | `x::unsubscribe` | 1522 | rl:Read pg redis/cache |
| GET | `/x/top-subscriptions` | `x::top_subscriptions` | 1526 | pg redis/cache |
| GET | `/x/feed` | `x::feed` | 1527 | rl:Read pg redis/cache |
| GET | `/tax/summary` | `tax::get_tax_summary` | 1528 | - |
| GET | `/tax/trades` | `tax::get_tax_trades` | 1529 | - |
| GET | `/tax/export/schedule-vda` | `tax::export_schedule_vda` | 1530 | - |
| GET | `/alerts` | `alerts::list_alerts` | 1534 | pg |
| POST | `/alerts` | `alerts::create_alert` | 1535 | rl:Trade pg redis/cache |
| DELETE | `/alerts/{alert_id}` | `alerts::delete_alert` | 1536 | pg |
| PUT | `/alerts/{alert_id}/toggle` | `alerts::toggle_alert` | 1537 | pg |
| GET | `/portfolio/history` | `portfolio::get_history` | 1541 | pg indexer-http |
| POST | `/share/record` | `share::record_share` | 1543 | rl:Trade pg redis/cache ext-http |
| GET | `/watchlist` | `watchlist::list` | 1545 | pg |
| POST | `/watchlist/{mint}` | `watchlist::add` | 1546 | pg |
| DELETE | `/watchlist/{mint}` | `watchlist::remove` | 1547 | pg |
| GET | `/ai/reference/bot-config` | `ai::bot_config_reference` | 1551 | st-ai |
| GET | `/mcp/whoami` | `crate::mcp::whoami` | 1556 | ? |
| GET | `/mcp/approvals/{id}` | `crate::mcp::get_mcp_approval` | 1557 | ? |
| GET | `/oauth/consent/context` | `crate::mcp::oauth::consent_context` | 1563 | ? |
| POST | `/oauth/consent` | `crate::mcp::oauth::consent` | 1567 | ? |
| GET | `/me/mcp/grants` | `crate::mcp::list_grants` | 1568 | ? |
| DELETE | `/me/mcp/grants/{grant_id}` | `crate::mcp::revoke_grant` | 1569 | ? |
| GET | `/me/mcp/tokens` | `crate::mcp::list_tokens` | 1573 | ? |
| POST | `/me/mcp/tokens` | `crate::mcp::create_token` | 1573 | ? |
| DELETE | `/me/mcp/tokens/{token_id}` | `crate::mcp::revoke_token` | 1577 | ? |
| POST | `/me/mcp/step-up/challenge` | `crate::mcp::open_step_up_challenge` | 1581 | ? |
| GET | `/me/mcp/audit` | `crate::mcp::list_audit` | 1585 | ? |
| GET | `/me/mcp/approvals` | `crate::mcp::list_approvals` | 1586 | ? |
| GET | `/me/mcp/approvals/{id}` | `crate::mcp::get_approval` | 1587 | ? |
| POST | `/me/mcp/approvals/{id}/decision` | `crate::mcp::decide` | 1591 | ? |

### admin_jwt (11): require_auth + require_admin, semaphore 5

| Method | Path | Handler | Line | Hint |
|---|---|---|---:|---|
| GET | `/admin/trading/status` | `admin::get_trading_status` | 317 | pg |
| POST | `/admin/trading/pause` | `admin::pause_trading` | 321 | pg |
| POST | `/admin/trading/resume` | `admin::resume_trading` | 322 | pg ch |
| POST | `/admin/users/{user_id}/live-trading` | `admin::set_user_live_trading` | 323 | pg |
| GET | `/admin/accounting/summary` | `admin_accounting::get_accounting_summary` | 327 | pg |
| GET | `/admin/accounting/users` | `admin_accounting::get_user_ledger` | 331 | pg |
| GET | `/admin/accounting/invariants` | `admin_accounting::get_accounting_invariants` | 335 | pg |
| GET | `/admin/config/{namespace}` | `admin::list_runtime_config_namespace` | 339 | pg |
| GET | `/admin/config/{namespace}/{key}` | `admin::get_runtime_config` | 343 | pg |
| POST | `/admin/config/{namespace}/{key}` | `admin::write_runtime_config` | 347 | pg redis/cache |
| GET | `/admin/config/{namespace}/{key}/history` | `admin::list_runtime_config_audit` | 351 | pg |

### ops_token_admin (51): X-Ops-Token, semaphore 5

| Method | Path | Handler | Line | Hint |
|---|---|---|---:|---|
| GET | `/admin/whitelist` | `admin_whitelist::list_entries` | 364 | pg |
| POST | `/admin/whitelist` | `admin_whitelist::add_entry` | 364 | pg |
| PATCH | `/admin/whitelist/{id}` | `admin_whitelist::set_enabled` | 368 | pg |
| DELETE | `/admin/whitelist/{id}` | `admin_whitelist::remove_entry` | 368 | pg |
| GET | `/admin/users` | `admin_users::list_users` | 378 | pg ch |
| PATCH | `/admin/users/{id}` | `admin_users::update_user` | 379 | pg |
| PATCH | `/admin/users/{id}/flags` | `admin_users::set_user_flag` | 382 | pg |
| PATCH | `/admin/users/{id}/plus-tier` | `admin_users::set_plus_tier` | 388 | pg |
| POST | `/admin/users/{id}/view-token` | `admin_users::mint_view_token` | 395 | pg |
| GET | `/admin/user-volume` | `admin_user_volume::list_user_volume` | 403 | pg |
| GET | `/admin/daily-volume` | `admin_user_volume::list_daily_volume` | 408 | pg |
| GET | `/admin/wallet-migration/overview` | `admin_wallet_migration::overview` | 413 | pg ch rpc |
| GET | `/admin/wallet-migration/users/{id}` | `admin_wallet_migration::user_detail` | 417 | pg rpc |
| GET | `/admin/ai-interactions` | `admin_ai_chat::export_interactions` | 423 | pg |
| GET | `/admin/privy/stats` | `admin_privy::stats` | 428 | pg |
| GET | `/admin/privy/assets` | `admin_privy::assets` | 430 | pg rpc |
| GET | `/admin/privy/deposits` | `admin_privy::deposits` | 432 | pg |
| GET | `/admin/ai/providers` | `admin_ai_catalog::list_providers` | 438 | pg |
| POST | `/admin/ai/providers` | `admin_ai_catalog::configure_provider` | 438 | pg st-ai |
| PATCH | `/admin/ai/providers/{id}` | `admin_ai_catalog::set_provider_enabled` | 443 | pg |
| GET | `/admin/ai/models` | `admin_ai_catalog::list_models` | 447 | pg |
| POST | `/admin/ai/models` | `admin_ai_catalog::create_model` | 447 | pg |
| PATCH | `/admin/ai/models/{id}` | `admin_ai_catalog::update_model` | 451 | pg |
| PATCH | `/admin/ai/models/{id}/enabled` | `admin_ai_catalog::set_model_enabled` | 455 | pg |
| PATCH | `/admin/ai/models/{id}/tunable` | `admin_ai_catalog::set_model_tunable` | 459 | pg |
| GET | `/admin/ai/model-sets` | `admin_ai_catalog::list_model_sets` | 463 | pg |
| POST | `/admin/ai/model-sets` | `admin_ai_catalog::create_model_set` | 463 | pg |
| PATCH | `/admin/ai/model-sets/{id}` | `admin_ai_catalog::update_model_set` | 468 | pg |
| DELETE | `/admin/ai/model-sets/{id}` | `admin_ai_catalog::delete_model_set` | 468 | pg |
| PATCH | `/admin/ai/model-sets/{id}/default` | `admin_ai_catalog::set_default_model_set` | 473 | pg |
| GET | `/admin/feature-flags` | `feature_flags::list_flags` | 478 | pg |
| PATCH | `/admin/feature-flags/{key}` | `feature_flags::update_flag` | 482 | pg redis/cache |
| GET | `/admin/feature-updates` | `feature_updates::admin_list` | 489 | - |
| POST | `/admin/feature-updates` | `feature_updates::admin_create` | 489 | - |
| GET | `/admin/feature-updates/{id}` | `feature_updates::admin_get` | 493 | - |
| PATCH | `/admin/feature-updates/{id}` | `feature_updates::admin_update` | 493 | - |
| DELETE | `/admin/feature-updates/{id}` | `feature_updates::admin_delete` | 493 | - |
| PATCH | `/admin/users/{id}/paper-seed` | `admin_users::set_user_paper_seed` | 500 | pg |
| POST | `/admin/paper-wallet/credit` | `admin_users::credit_user_paper_seed` | 505 | pg |
| GET | `/admin/paper-seed-default` | `admin_users::get_paper_seed_default` | 509 | pg |
| PATCH | `/admin/paper-seed-default` | `admin_users::set_paper_seed_default` | 509 | pg |
| GET | `/admin/indexer/ingest-source` | `indexer_control::get_ingest_source` | 517 | rpc indexer-http |
| PATCH | `/admin/indexer/ingest-source` | `indexer_control::set_ingest_source` | 517 | rpc indexer-http |
| GET | `/admin/tuner/cap` | `admin_tuner::get_cap` | 524 | pg |
| PATCH | `/admin/tuner/cap` | `admin_tuner::patch_cap` | 524 | pg |
| GET | `/admin/tuner/runs` | `admin_tuner::list_runs` | 528 | pg |
| GET | `/admin/tuner/runs/{id}` | `admin_tuner::get_run` | 529 | pg |
| GET | `/admin/tuner/lab/verdicts` | `admin_tuner::list_lab_verdicts` | 532 | pg |
| GET | `/admin/tuner/lab/verdicts/{id}` | `admin_tuner::get_lab_verdict` | 536 | pg |
| GET | `/admin/tuner/lab/cycles` | `admin_tuner::list_lab_cycles` | 540 | pg |
| POST | `/admin/arena/paper-publications/bulk` | `admin_arena_publications::bulk_publish` | 548 | pg |

### support_notify (1): X-Support-Notify-Token, semaphore 5

| Method | Path | Handler | Line | Hint |
|---|---|---|---:|---|
| POST | `/internal/support/notifications` | `support::store_support_notification` | 561 | pg |

### internal_ai (11): x-internal-token, semaphore 5

| Method | Path | Handler | Line | Hint |
|---|---|---|---:|---|
| GET | `/internal/ai/runtime-status/{bot_id}` | `internal_ai::internal_runtime_status` | 580 | - |
| GET | `/internal/ai/watching/{bot_id}` | `internal_ai::internal_watching` | 584 | - |
| GET | `/internal/ai/default-bot-config` | `internal_ai::internal_default_bot_config` | 588 | pg |
| POST | `/internal/ai/token-identity` | `internal_ai::internal_token_identity` | 592 | ch |
| GET | `/internal/ai/bots/{bot_id}/wallet-balance` | `internal_ai::internal_wallet_balance` | 596 | pg redis/cache rpc |
| POST | `/internal/ai/bots/spawn` | `internal_ai::internal_spawn_bot` | 600 | redis/cache |
| POST | `/internal/ai/bots/{bot_id}/start` | `internal_ai::internal_start_bot` | 604 | - |
| POST | `/internal/ai/bots/{bot_id}/pause` | `internal_ai::internal_pause_bot` | 608 | - |
| POST | `/internal/ai/bots/{bot_id}/fund` | `internal_ai::internal_fund_bot` | 612 | - |
| POST | `/internal/ai/bots/{bot_id}/withdraw` | `internal_ai::internal_withdraw_bot` | 616 | - |
| POST | `/internal/ai/bots/{bot_id}/config-applied` | `internal_ai::internal_config_applied` | 620 | redis/cache rpc |

### internal_ai_market (9): x-internal-token, semaphore 4

| Method | Path | Handler | Line | Hint |
|---|---|---|---:|---|
| GET | `/internal/ai/market/recent-migrations` | `internal_ai::internal_market_migrations` | 640 | redis/cache ch rpc st-ai |
| GET | `/internal/ai/market/pulse` | `internal_ai::internal_market_pulse` | 644 | redis/cache ch |
| GET | `/internal/ai/market/token-analysis` | `internal_ai::internal_market_token_analysis` | 648 | redis/cache ch indexer-http |
| GET | `/internal/ai/market/token-traders` | `internal_ai::internal_market_token_traders` | 652 | redis/cache ch |
| GET | `/internal/ai/market/kol-leaderboard` | `internal_ai::internal_market_kol_leaderboard` | 656 | redis/cache ch rpc |
| GET | `/internal/ai/market/wallet-activity` | `internal_ai::internal_market_wallet_activity` | 660 | redis/cache st-ai |
| GET | `/internal/ai/market/guardrails` | `internal_ai::internal_market_guardrails` | 666 | redis/cache ch st-ai |
| GET | `/internal/ai/market/schema` | `internal_ai::internal_market_schema` | 672 | ch |
| POST | `/internal/ai/market/query` | `internal_ai::internal_market_query` | 676 | ch |

### internal_lab (3): x-internal-token, semaphore 2

| Method | Path | Handler | Line | Hint |
|---|---|---|---:|---|
| POST | `/internal/ai/lab/cycles` | `internal_lab::begin_cycle` | 690 | pg |
| POST | `/internal/ai/lab/cycles/{id}/verdicts` | `internal_lab::post_verdicts` | 694 | pg ch |
| POST | `/internal/ai/lab/cycles/{id}/finish` | `internal_lab::finish_cycle` | 698 | pg |

### ws (1): ?token= query, no semaphore

| Method | Path | Handler | Line | Hint |
|---|---|---|---:|---|
| GET | `/ws` | `ws::ws_upgrade` | 709 | pg |
