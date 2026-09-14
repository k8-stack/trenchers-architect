# C. Serving-path code trace (user-facing tier)

*Traced 2026-09-14, read-only.*

**Pinned code**
- `[main]` = solana-terminal `origin/main` @ `3f057dbae` (prod).
- `[rh]` = `origin/robinhood` @ `379403d60` (ft-1 testing tenant). It forked from main at `232a2f0c2` on 2026-09-09 and is 342 commits behind main.
- `[fe:<ref>]` = trenchers_fe.
  - Prod FE is `origin/main`.
  - The newest Robinhood FE is `origin/ft-1` @ `8d6907fa` (2026-09-14). Every `feat/hood-*` branch is already merged into it.
  - No hood code is in `origin/main` or `origin/dev`, and `ft-1` is 401 commits behind `dev`.
- `[ops]` = trenchers-ops.

**Evidence labels**
- **[INFERENCE]** marks a conclusion drawn from code but not directly stated in it.
- **[OUT-OF-REPO]** marks an operator note (memory or audit doc) that this trace could not verify in code.

**Methodology:** four parallel sub-traces (st-api, st-ws, indexer HTTP + evm-api + ClickHouse, frontend) plus a direct trace of ingress and the other services. Every conflicting claim was re-checked by hand.

> **Important correction about the prior trace** (`research/code-trace-serving-path.md`): it was taken at `6661c87d5`, which is on the **robinhood branch, not main**. Every chain-aware WS feature it described is missing from prod: `WS_CHAINS`, `SetPulseChains`, `pulse_events(chain)`, chain rooms, and "prod pods already hold an idle robinhood subscription". **Prod main is purely Solana in st-ws-server.** Section 10 lists all deltas.

---

## 0. One-page picture

```
Browser (Vercel SPA; beta.trenchers.ai [OUT-OF-REPO])
  │ 5 first-party backend roles; 12-15 third-party origins
  ├─ VITE_API_BASE_URL   → CF → Azure LB (CF CIDRs only) :80→8080 → st-api (HPA 2-3)      ─→ Supabase PG, Redis, CH (http), Helius/Jupiter/Privy, st-ai (ClusterIP)
  ├─ VITE_WS_URL (/ws)   → CF → Azure LB :80→8081 → st-ws-server (HPA 2-3)                ─→ Redis pub/sub (~20 conns/pod), in-cluster st-indexerd for search/candle lanes
  ├─ VITE_PULSE_WS_URL (/pulse, same pods)
  ├─ VITE_PULSE_HTTP_URL → CF → Azure LB :80→8082 → st-indexerd (SINGLETON, Recreate)     ─→ RAM registry, CH, Redis, Helius RPC
  ├─ edge.trenchers.ai (CF Worker, arena/leaderboard/metadata cache) → api.trenchers.ai    [main FE only]
  └─ VITE_HOOD_API_BASE_URL → CF → nginx ingress t-hood-<ns> → evm-api (1 replica)        ─→ clickhouse-evm, Redis (ZADD), Alchemy RPC   [ft-1 only]
CF↔origin leg = plaintext HTTP (Flexible SSL). Single AKS cluster in germanywestcentral. Single Redis pod. Single ClickHouse pod.
```

---

## 1. User-facing servers

### 1.1 st-api (Rust / axum) — `api.*`

**Routes and concurrency.** Route groups each get their own `ConcurrencyLimitLayer` `[main] crates/st-api/src/router.rs:91-1245`.

| Group | Concurrency cap | Cite |
|---|---|---|
| liveness | none | :92-94 |
| public (`/health`, `/auth/privy`, `/auth/refresh`) | 10 | :97-104 |
| tokens | 30 | :120-150 |
| public_reads | 30 | :160-170 |
| leaderboard | 30 | :173-178 |
| protected (`/me`, `/wallets`, `/solana/{blockhash,submit,rpc}`, `/portfolio`, `/bots`, AI SSE streams, `/sniper`, `/copytrade`, `/trackers`, `/x`, `/tax`, `/alerts`, `/watchlist`) | 20 | :181-724 |
| **money** (`/trade/swap`, `/trade/preview`, `/trade/swap/prepare`, `/trade/swap/complete`, `POST /orders`, `DELETE /orders/{id}`) | **10** (`MONEY_CONCURRENCY` :23) | :749-768 |
| arena_public / arena_viewer / arena_clone (main only) | 20 each | :783-800 |
| public_watchlist | 50 | :805-807 |
| admin (JWT + `ADMIN_USER_IDS`) | 5 | :818-859 |
| whitelist_admin (`X-Ops-Token`) | 5 | :865-1040 |
| support_notify | 5 | :1044-1053 |
| internal_ai (`x-internal-token`) | 5 | :1063-1112 |
| internal_ai_market | 4 | :1123-1168 |

- `/ws` also exists on st-api (:1170-1171). The FE does not use it for the session socket, which goes to st-ws-server via `VITE_WS_URL`.
- Global layers:
  - 1 MiB body limit (:1220).
  - gzip level 4, only for bodies ≥1 KiB of known size; SSE, images and 101/204/304 are exempt (:1255-1364).
  - CORS is the outermost layer.
  - `/metrics` is served on a separate internal listener (main.rs:2442-2456).
- **No timeout layer and no load-shed layer anywhere** (:733 says "no timeout anywhere in this file").

**Data sources**
- **Postgres** (Supabase, transaction pooler :6543 per comments `[main] crates/st-db/src/pool.rs:11-13`):
  - Pool max 18 / min 6 per replica (`k8s/frankfurt/apps/st-api.yaml:249-252`).
  - `statement_cache_capacity(0)`, `acquire_timeout` 5 s (pool.rs:48-58).
  - `secrets.example.yaml:15-20` describes Azure Flexible Server :5432 instead. That example is stale or aspirational [INFERENCE].
- **ClickHouse:**
  - Raw `reqwest` over HTTP with a 150 s client timeout and `X-ClickHouse-User` headers (`clickhouse_trades.rs:74-176`).
  - Uses the shared service user `CLICKHOUSE_USER`, plus `st_ai_ro` for AI market reads, with no fallback (:86-109).
  - **Also writes** `INSERT INTO wt.fills` (`wallet_ledger/ch.rs:279-293`).
- **Redis:** a single `ConnectionManager` (main.rs:338-342). Used for:
  - rate limits, leader keys, swap idempotency, live-confirm, client-signing intents and TTL caches;
  - `XADD botcmd:{region}` (`botd_control.rs:555`) and reading `botd:status:{region}`;
  - subscribing to `bots:events` / `bots:events:critical` (st-api.yaml:165-166);
  - publishing `price:updates` (main.rs:1981-1988);
  - reading `chain:blockhash`, which the indexer writes (main.rs:1159-1171).
- **External services:** Helius RPC and sender, Jito, Jupiter, Privy (ES256 verification plus `fetch_identity`), DexScreener, kolscan, twitterapi.io, PostHog/Mixpanel, Pyth.
- **Internal HTTP:** only `st-ai` at `ST_AI_SERVICE_URL=http://st-ai:8000` (st-api.yaml:274-275). There is no st-indexerd or st-botd URL. Coupling to those is through Redis and ClickHouse only.

**Caching**
- `st-cache` is **not a dependency of st-api**. No Cargo.toml references it [INFERENCE: dead crate].
- Hand-rolled Redis TTL caches:

| Cache | TTL | Cite |
|---|---|---|
| wallet chain SOL / SPL | 15 s / 30 s | `wallet_chain_cache.rs:58,64` |
| SOL balance | 10 s | `routes/wallets.rs:275` |
| swap history | 90 s | `routes/portfolio.rs:583` |
| portfolio transfers | 60 s | `routes/portfolio.rs:4015` |
| trackers scan | 300 s | `routes/trackers.rs:796-806` |
| supply | 3600 s | `supply_cache.rs:48` |
| fee mirror | 5 s | `fee_calculator.rs:103` |

- In-process DashMaps, per replica: portfolio_pnl 15 s / 60 s / 30 s (`portfolio_pnl.rs:118-187`), botd status 1 s (`botd_control.rs:56`), and others.
- HTTP `Cache-Control` is set only on arena routes (`routes/arena.rs:55-59`, `routes/arena_feed.rs:42-43`) and on SSE `no-cache`.

**Auth**
- st-api issues its own HS256 JWT with `JWT_SECRET` (`crates/st-users/src/jwt.rs:182-206`).
  - main: 24 h token, 30-day refresh, env-clamped (jwt.rs:16-36).
  - rh: hardcoded 24 h / 168 h.
- Login exchanges a Privy ES256 token (`privy_auth.rs:73-82`, `routes/auth.rs:177-199`).
- `require_auth` re-checks `session_admitted` against Postgres on **every request** and refuses writes from ops read-only sessions (`middleware.rs:20-152`).
- Four service-token stacks, all constant-time compared (middleware.rs:209-345): `ADMIN_USER_IDS`, `X-Ops-Token`, `SUPPORT_NOTIFY_TOKEN`, `x-internal-token`.

**Rate limiting**
- Redis ZSET sliding window, key `rl:user:{subject}:{suffix}`, **fails open** on Redis error (`rate_limit.rs:148-265`).
- Groups (rate_limit.rs:86-131; main-only `refresh_ip` in `routes/auth.rs:554-557`):

| Group | Limit |
|---|---|
| trade | default 30/60 s; **prod env sets 60** (st-api.yaml:317-318) |
| read | 60/60 s |
| export | 3/h |
| paper_request | 5/h |
| prepare_warm | 24/60 s |
| fleet_stats | 120/60 s |
| auth_attempt | 20/60 s per `CF-Connecting-IP` |
| refresh_ip (main only) | 120/60 s |

**CORS**
- Uses the explicit list `ST__SERVER__CORS_ALLOWED_ORIGINS` with credentials and a 24 h max-age (router.rs:1371-1450).
- `*` is refused by a boot `assert!` in production or staging (:1390-1396).
- **That guard and the Swagger-off guard (router.rs:1187-1192) both key on `server.environment`.** It defaults to `"development"` (`crates/st-config/src/lib.rs:61,1115`). `ST__SERVER__ENVIRONMENT` does not appear in any manifest, in `config/default.toml`, or in the key names of `k8s/frankfurt/secrets/secrets.enc.yaml`.
  - [INFERENCE] Prod therefore runs as "development": OpenAPI/Swagger is exposed and the `*` assert is disarmed.
  - The CORS list itself is set, so origins are still restricted.
  - The 2026-09-01 CF audit independently observed a public OpenAPI spec [OUT-OF-REPO].

**Replicas and state**
- HPA min 2 / max 3 at 65% CPU (`k8s/frankfurt/apps/hpa.yaml:34,50,57`). The Deployment comment "min 1, max 4" (st-api.yaml:12) is stale.
- PDB `maxUnavailable: 1` (pdb.yaml:25-28). Surge 1 / unavailable 0, grace period 120 s, pool `apparm`, soft anti-affinity (st-api.yaml:25-65).
- **Not fully stateless.** Per-replica state includes the in-process `event_tx`, the OrderManager, DashMaps, and its own `/ws`.
- Staging and testing run 1 replica.

**Leader locks.** Six real Redis leader keys:

| Key | TTL / notes | Cite |
|---|---|---|
| `st-api:writers:leader` | 15 s TTL, 5 s renew, no fencing. Gates fee/jito mirrors, kolscan poller, portfolio_snapshot, sol_usd hourly/minute/backfill, share_watcher, notification writer, posthog, price_publisher, pg_pulse_parity, tuner, arena scheduler, gamification | `leader.rs:45-51`; main.rs:365-2393 |
| `portfolio:pnl:leader` | 30 s | `portfolio_pnl.rs:97` |
| `deposit:ledger:leader` | ≥900 s | `deposit_ledger.rs:228` |
| `walletstream:leader` | inert in prod (`WALLET_SOURCE=laserstream`) | `wallet_stream.rs:69` |
| `xtracker:leader` | | `providers/x_poller.rs:48` |
| `kolscan:warm:leader` | disabled in prod | `kol_scan_warmer.rs:47` |

- `tuner_scheduler_is_leader` is a **metric gauge, not a lock** (`tuner/metrics.rs:117`).
- These run on **every** replica and rely on Postgres claims instead of a leader: order_executor (`pending→triggered` claim, `order_executor.rs:421-442`), rakeback sweep (unique key), bot_wallet_reconciler, accounting_metrics, tier_pass, wallet_tracker, x_tracker.

**Boot side effects**
- `run_migrations` at `main.rs:292`: one dedicated connection (prefers `MIGRATION_DATABASE_URL`), advisory lock, `lock_timeout 60s`, then an invalid-index sweep (pool.rs:144-222).
- Position-ledger backfill, order rehydrate, wallet backfill, and an ops-view mirror written to Redis (main.rs:302-2197).
- No ClickHouse DDL.
- **Every replica in any region must reach the writer Postgres at boot.**

### 1.2 st-ws-server (Rust / axum, `st-ws` crate) — `ws.*`

**Endpoints**
- `/health`, `/ready`, `/metrics`, `/ws`, `/pulse`, `/pulse/ready`, on port 8081 (`[main] crates/st-ws-server/src/main.rs:81,362-386`).
- There is no `/healthz`.
- `/metrics` is on the public port [INFERENCE: reachable through Cloudflare unless blocked at the edge; the CF audit observed this, OUT-OF-REPO].

**Env and auth**
- Required env is only `REDIS_URL` and `JWT_SECRET` (main.rs:184-185), plus `AppConfig::load`.
- Auth: `?token=` HS256 JWT with 5 s leeway. Missing or invalid tokens are **downgraded to guest** rather than refused (`ws_route.rs:87-209`). An `ro` (ops view) token gets 403 unless Redis `ops_view:enabled` is set (fail-closed, :175-229).
- `/pulse` uses the same guest downgrade.
- **No CORS or Origin check, no per-IP connection cap** (grep finds nothing). The only perimeter is the Cloudflare-CIDR LB (`services.yaml:91-118`).

**Encodings**
- `/ws`: JSON, `msgpack`, or `msgpack+deflate`, compressed once per broadcast and shared via `Arc` (`st-ws/src/manager.rs:544-575`).
- `/pulse`: optional `deflate` (`pulse_relay.rs:525-540`).

**Data sources.** Redis pub/sub only (section 3), plus in-cluster HTTP to `http://st-indexerd` for the search and candle lanes. It has no Postgres and no ClickHouse client.

**Replicas and placement**
- HPA min 2 / max 3, PDB maxUnavailable 1 (hpa.yaml:62-86, pdb.yaml:33-42).
- **Hard** hostname topologySpread, pool `apparm`, limits 1 CPU / 1280 Mi (`st-ws-server.yaml`).
- `sessionAffinity: None` since 2026-09-01 (services.yaml:56-119). **Testing still has ClientIP** (`k8s/testing/apps/services.yaml:70`).

**State and boot**
- Stateless: no leader lock, no disk. Per-pod memory holds sessions, the board ring and the lifecycle ring.
- Boot opens ~20 Redis connections.
- A `token_data` subscribe publishes `birdeye:sub_ref`, which has no consumer [INFERENCE: dead].
- Dead env vars in the manifest: `WS_BOT_PER_USER` and `BOTS_PER_USER_CHANNELS` are read by no code [INFERENCE].

### 1.3 st-indexerd user-facing HTTP (`crates/st-indexer/src/http_server.rs`) — `pulse.*`

**Routes and data sources.** 26 routes (`[main] http_server.rs:5072-5116`), bound on :8082.

| Route | Data source |
|---|---|
| `/pulse/{new,final_stretch,migrated}` (:5074-5076) | RAM published board (`ST_BOARD_PAGES=1`, `k8s/frankfurt/apps/st-indexerd.yaml:126`) or the registry |
| `/discover/*` ×5 | RAM |
| `/search` | RAM, then cold ClickHouse. Only a 10 s negative cache (`search_ch.rs:112-196`) |
| `/pulse/token/{mint}` | RAM, then ClickHouse `pulse.token_card` |
| `/terminal/{mint}/candles` | RAM ring (64 MB) → ClickHouse MV ladder → raw scan. Singleflight coalescer; raw-scan semaphore of 2 (`candles.rs:817-855`) |
| `/trades` | RAM, then ClickHouse with no cap |
| `/marks` | ClickHouse, 32 MB cache, 2 scan permits, 5 s deadline |
| `POST /marks/wallets` | 16 KiB body, per-IP in-flight on `CF-Connecting-IP` |
| `/snapshot` | RAM only |
| `/holders`, `/top-traders` | RAM ledger + ClickHouse aggregates (20 s cache with single-flight, `traders.rs:469,492`) + **uncached Helius `getMultipleAccounts` on every request** (http_server.rs:3866; `terminal/sol_balances.rs:57-90`) |
| `/dev-tokens`, `/status` | ClickHouse, uncached |
| `/open` | Joins ClickHouse candles + status + card with RAM; always `no-store` |
| `/img/{mint}` | Disk cache + upstream fetch; `public, max-age=604800, immutable` |
| `/healthz`, `/backfill/status` | Ungated |
| `/debug/holders`, `/debug/cohorts`, `POST /admin/recompute` | Token-gated, 404 if the token is unset |

**Caching headers.** Candles send `s-maxage` (default 60 s, clamp 5-3600) only when six conditions all hold: the window is settled, the data came from the MV arm, the result is non-empty, the window was not narrowed, the request is bucket-aligned, and the SOL/USD freshness budget allows it. Otherwise the response is `no-store` plus `Link: rel=canonical` (:941-1196). No Cloudflare cache rule for `/terminal/*/candles` is visible in any repo [INFERENCE: the edge may not honor it].

**CORS, compression, limits, runtime**
- `CorsLayer::permissive().vary([])` (:5138).
- gzip level 4.
- **No request-concurrency limit** (the code itself says so at :5238). No rate limit.
- The HTTP server runs on a ≤2-thread read runtime sharing a cgroup with ingest (`runtime.rs:126,180`).

**Ingest and ClickHouse clients**
- Uses the shared ClickHouse client for candles.
- trades, traders, dev-tokens, search and the holder_book fallback each **construct a new ClickHouse client per call** (`trades.rs:449`, `traders.rs:877,1017,1129`, `dev_tokens.rs:116`, `search_ch.rs:754`, http_server.rs:3844).

**Replicas, boot and deploys**
- **1 replica, `Recreate`**, pool `dataarm8`, 6-7 CPU / 26 Gi (st-indexerd.yaml:13-15,62,789-807). No HPA and no PDB (hpa.yaml:92, pdb.yaml:11).
- Redis `indexer:leader` lock (`leader.rs:569-572`).
- Boot order: health plane → wait for lock → registry hydrate → **ClickHouse DDL `ensure_clickhouse_schema_from_env()` at boot** (`st-indexerd.rs:7735`) → only then bind :8082 (:8412).
- **Every deploy is a full outage of `pulse.*`.** Earlier Loki measurements put it at 60-90 s [OUT-OF-REPO memory].
- The image cache is in-container (`image_cache.rs:30`) and is lost on every deploy.
- Standby and Lease manifests exist but are not applied (`k8s/frankfurt/scale-readiness/2.4-indexer-standby.yaml:1-21`, `2.6-lease-election.yaml:1-70`).

### 1.4 evm-api (RH only, `crates/st-indexerd-evm/src/bin/evm_api.rs`) — `t-hood-<ns>.trenchers.ai`

**Where it runs.** It does not exist on main. On RH it is deployed only by `k8s/testing/evm/evm-lane.yaml:335-435` (1 replica, 250m/512Mi → 1/1Gi, nginx Ingress `t-hood-__NS__`).

**Routes** (`[rh] http_server.rs:2838-2862`), all GET:
- `/healthz`
- Under `/{chain}/`: `board`, `pulse`, `search`, `tokens/{t}`, `tokens/{t}/trades`, `terminal/{t}/{candles,holders,dev-tokens,status,top-traders,trades,overview,open,funding,marks}`.
- `check_chain` (:455-465) returns 404 unless the path matches the process's **single** `ST_EVM_CHAIN`. Tests confirm `base` is rejected (:4043-4051).

**Data sources**
- ClickHouse `pulse_evm` on a dedicated `clickhouse-evm` StatefulSet (1 replica). Credentials are the same admin `CH_USER` as the indexer, allowed from `::/0` (evm-lane.yaml:101-118,361-366).
- Client URL settings: `max_execution_time=10`, `max_memory_usage=3e9`, `max_rows_to_read=2e8`, `max_threads=4` (`read.rs:67-94`).
- Optional Alchemy RPC with in-flight capped at 8.
- Coinbase ETH spot every 30 s (`quote_usd.rs`).
- **It writes to Redis:** `ZADD robinhood:holders:wanted` (`wanted.rs:67-109`). evm-api is not a pure reader.

**Caching**

| Route(s) | Cache |
|---|---|
| board, pulse | `Coalesced` 2 s (`coalesce.rs:52`) |
| search | 2 s (`read.rs:936`) |
| holders | 5 s |
| marks | 10 s |
| overview | 2 s / 5 s |
| funding | 600 s |
| candles, status, trades, dev-tokens, tokens, top-traders | **uncached** |
| open | ~8 ClickHouse reads |

- **No Cache-Control headers.**

**Auth and limits.** No auth. CORS `Any/Any/Any`. No rate limit, concurrency limit, compression or timeout layer (:2826-2861).

**Boot.** No DDL; schema is applied manually with `k8s/testing/evm/migrate.sh`.

### 1.5 st-ai (Python FastAPI) — not browser-facing
- **ClusterIP only** (`[main] k8s/frankfurt/apps/services.yaml:208-223`). The browser reaches it through st-api SSE proxy routes (`router.rs:532-571`).
- Routes: `/ai/chat/stream`, `/ai/conversations*`, `/bots/{id}/ai/*`, `/internal/*` (`crates/st-ai/src/st_ai/api/routes_*.py`).
- Auth: the same HS256 JWT contract as st-api (`api/auth.py:3-53`).
- Rate limit: Redis ZSET, 30 turns/min, with a soft downgrade to a fallback model (`api/limits.py:93-131`).
- Data: Postgres and Redis. No ClickHouse; market data comes through st-api `/internal/ai/market/*` (`engine/client.py:854-1059`).
- **Singleton, no HPA, no PDB**, and it is the only AI implementation (`st-ai.yaml:1-34`). Never runs migrations.

### 1.6 Other servers
- **st-botd:** not user-facing. ClusterIP 8083 serves ops/metrics only (`services.yaml:191-206`).
  - 1 replica, `Recreate`, refuses to boot as multi-replica, dedicated `botd` x86 pool (`st-botd.yaml:1-40`).
  - Users reach it only through st-api `XADD botcmd:{region}` (Seam 1), `botd:status:{region}` (Seam 2) and `bots:events[:{user}]` (Seam 3) (`crates/st-common/src/bot_channels.rs:1-60`).
- **Cloudflare Worker `trenchers-edge`:** `edge.trenchers.ai/*` → `https://api.trenchers.ai` (`[main] infra/cloudflare-worker/wrangler.toml:10-14`).
  - It is a URL-keyed edge cache for `/leaderboard/*` (30 s), `/tokens/{[A-Za-z0-9]{32,44}}/metadata` (300 s) and `/arena/*` (10 s-24 h). Requests with `Authorization` bypass it (`src/index.ts:47-117`).
  - It fronts st-api only, not st-indexerd. The FE uses it via `VITE_ARENA_API_BASE_URL` on main only (`[fe:origin/main] src/lib/env.ts:81`).
- **FE Vercel functions:** `api/s.ts` and `api/share/pnl.ts` (share cards) (`[fe:origin/main] api/`).
- **st-support:** a public LB for the ops console and a webhook, gated by `x-internal-token` (`k8s/frankfurt/chatwoot/st-support-public.yaml:1-16`). Third-party-style user-facing: Chatwoot and GlitchTip.
- **treasury-sweep:** a CronJob, not a server.

---

## 2. How the frontend reaches each backend

**Base URL constants** (`[fe:origin/ft-1] src/lib/env.ts`, identical in shape on main)

| Constant | Env var | Default | Cite |
|---|---|---|---|
| `API_BASE_URL` | `VITE_API_BASE_URL` | `http://localhost:8080` | :65-67 |
| `WS_URL` | `VITE_WS_URL` | `ws://localhost:8080/ws` | :68-70 |
| `PULSE_HTTP_URL` | `VITE_PULSE_HTTP_URL` | `:8082` | :127-129 |
| `PULSE_WS_URL` | `VITE_PULSE_WS_URL` | `WS_URL` with `/ws` swapped for `/pulse` | :182-188 |
| `HOOD_API_BASE_URL` | `VITE_HOOD_API_BASE_URL` | `http://localhost:8791` on localhost, **`""` on any deployed host** | :91-104 |
| `ARENA_API_BASE_URL` | `VITE_ARENA_API_BASE_URL` | main only | `[fe:origin/main] env.ts:81` |

- ws/http is upgraded to wss/https on https pages (:58-63).
- There is no hostname-derived routing (no `t-hood-<ns>` or preview logic) and no Vite proxy.
- Preconnect covers only the API, pulse and WS origins (`preconnect-backend.ts:50-57`).
- Actual deployed hostnames live in Vercel env, not in the repo [INFERENCE].
- Hostname evidence:
  - Backend service comments name `api.trenchers.ai`, `ws.trenchers.ai` and `pulse.trenchers.ai` (`[main] k8s/frankfurt/apps/services.yaml:2,56,126`).
  - `k8s/frankfurt/docs/cloudflare-dns.md:12-20` still lists `api-staging`, `ws-staging` and `pulse-staging`.
  - The CF audit reports that prod uses `api-production` / `pulse-production` / `ws-production` and that `ws.trenchers.ai` is NXDOMAIN [OUT-OF-REPO]. The docs are not a reliable hostname source.

**Distinct origins**
- **5 first-party backend roles** on ft-1: st-api, st-ws `/ws`, st-ws `/pulse`, st-indexerd, evm-api. `/ws` and `/pulse` share a host, so that is **4 hosts**.
- main has 5 roles, with the arena edge worker in place of evm-api.
- Plus optional image CDN, OTel, Chatwoot and GlitchTip, and **~12-15 third-party origins** (Privy, PostHog, Mixpanel, Solana RPC, Helius, WalletConnect, DexScreener, Jupiter, dicebear, unavatar, qrserver, IPFS gateways, Onramper).
- CSP `connect-src` is Report-Only and allows `https://*.trenchers.ai wss://*.trenchers.ai` (`[fe:origin/main] vercel.json:10`).

**Chain selection**
- **Address shape is the discriminator.** `isEvmMint` = `/^0x[0-9a-fA-F]{40}$/` (`[fe:origin/ft-1] src/lib/hood-mint.ts:19,28`). `HOOD_CHAIN="robinhood"` (:70). Room keys are `robinhood:<token>` and `robinhood:board` (:84-98).
- The only FE routes are `terminal/:mint`, which goes through a switch to `TerminalSourceRoot`, and `trenches/hood` (`main.tsx:92,292`; `terminal-route-switch.tsx:35-85`). **There is no `/robinhood/` FE route prefix and no chain in the URL.**
- Trenches chain state is a page-local `useState` (`trenches-page.tsx:136-137`), with `TrenchesChain = "solana"|"hood"` (`chain-switch.tsx:25-29`).
- **There is no `apiBaseForChain`.** Each call site does `isEvmMint(mint) ? HOOD_API_BASE_URL/robinhood/... : PULSE_HTTP_URL/...`:
  - `pulse-candles.ts:386-388,1125-1145,1845-1857`
  - `terminal-marks.ts:295`
  - `token-search.ts:67-70`
  - all of `hood-api.ts` (`/${HOOD_CHAIN}/` hardcoded at :365-911)

**REST vs WS**

| Surface | Solana | Hood (ft-1) |
|---|---|---|
| Board | `/pulse` socket in a Worker, **unauthenticated** (`pulse-plane-client.ts:16`), `resume{epoch,tick}`; HTTP `/pulse/{column}` only on boot and reconnect | **4 s HTTP poll** of `/robinhood/pulse?limit=300` (`trenches-feed-source.tsx:107`), plus `/ws` `set_pulse_chains` + `subscribe_room robinhood:board` |
| Terminal | pulse HTTP (snapshot, trades, holders, marks, candles, status); live candles try the WS `kind=candles` lane first (`pulse-candles.ts:1154-1160`) | REST `/open`; polls trades/overview/row every 4 s, holders/top-traders every 15 s, dev-tokens/funding every 60 s (`terminal-source.tsx:162-460`); `/ws` room `robinhood:<t>` for trade/stats/bar/status push; **candles HTTP only** (lane refused for 0x, `pulse-candles.ts:1155`) |
| Search | WS lane → HTTP `/search` | `0x` → Hood only; otherwise both in parallel with a 2.5 s Hood budget (`token-search.ts:61-97`) |

- Portfolio, bots and swaps go over st-api REST plus `/ws` user events. Hood has no trading (`terminal-read-only-trade.tsx`).
- `/ws` client frames (`ws.ts:729-769`): `subscribe_{price,wallet,token_data,room}`, `set_pulse_viewport`, `set_discover_boards`, `set_pulse_chains`, `pong`, `resume`, `request{candles|search}`.
- On open, the client replays all of these (:1911-1963).

**Reconnect and failure behaviour**
- **`/ws`:**
  - Backoff 1.5 s × 2^n, capped at 15 s, jitter ×[0.7, 1.3]. Connect timeout 10 s. A 45 s stale watchdog.
  - Close codes 4001/4008/4009 get the same handling.
  - Pending lane requests are rejected, so callers fall back to HTTP immediately (`ws.ts:961-2325`).
  - `auth_expired` triggers `forceRefreshAuth` and a redial (`ws-auth-bridge.tsx:27-48`).
- **Guest access diverges by branch:**
  - **On ft-1, a null token means no socket at all** (`ws.ts:1825`), so signed-out Hood users get polling only.
  - main has a `mayDial` guest gate (`[fe:origin/main] ws.ts:1209-1227`).
- **`/pulse`:** same backoff, plus a 60 s silence redial (`[fe:origin/main] pulse-plane-client.ts:106-115,581-586`).
- **Pulse HTTP:** a global 429 gate (10 s, or Retry-After up to 60 s) (`pulse-backoff.ts:20-22`). Hood uses plain `fetch` so it is not affected.
- **Hood API:** 12 s timeout, no retry. An empty base URL throws a visible "not set" error instead of spinning (`hood-api.ts:493-518`, `use-launchpad-filtered-feed.ts:344-363`).
- **st-api:** reads time out at 15 s, long reads and non-chain mutations at 30 s, **on-chain mutations have no timeout**. A 401 triggers one refresh and retry (`[fe:origin/main] api-auth.ts:254-496`).
- **When a backend is down:**
  - pulse down: board, terminal and search are dead. Only CF-cached `/img` and aligned candle windows survive.
  - ws down: HTTP fallback for candles and search, but no bot or price push.
  - api down: login, portfolio, trading and AI are all gone.

---

## 3. WebSocket architecture

**Session plane `/ws`** (`st-ws/src/manager.rs`)

*Client frames* (`[main] :326-352`):
- `subscribe_price`, `subscribe_wallet`, `subscribe_token_data`, and `subscribe_room` (≤5 rooms, `MAX_ROOMS_PER_SESSION` :28), each with an unsubscribe.
- `set_pulse_viewport` (≤256), `set_discover_boards` (≤32).
- `pong`, `resume{last_epoch,last_seq}`, `request{id,kind,...}`.
- **RH only:** `set_pulse_chains` (≤8, `[rh] :62,403`).

*Server frames* (`:464-500`):
- `connected{enc,proto=2}`, `ping`, `event`, `error`, `snapshot_required`, `user_resync`, `subscribed`/`unsubscribed`, `response`.
- Raw pre-serialized pulse bodies, including `{"kind":"resync","reason":…}`.
- Binary msgpack room frames.

**Rooms**

| Room | main | rh |
|---|---|---|
| Token room (bare mint) | fed by `room:events` (`mint\|msgpack`, `redis_bridge.rs:1160`) and room-scoped `terminal_trade` pulse frames (`WS_SCOPE_TERMINAL_TRADE`, main.rs:219-226) | same for Solana |
| Chain token room `"{chain}:{mint}"` | absent | `[rh] manager.rs:3376`; receives non-Solana `stats`/`bar`/`status` only (`room_only_frame` :3365, from feat/ws-room-only-kinds) |
| Chain board room `"{chain}:board"` | absent | `[rh] :43`; every `terminal_trade` of that chain, conflation keyed `tx_hash:log_index` |
| Solana board room | none; the Solana board is `/pulse` | none |

- Room keys are **unvalidated client strings** (`[rh] :2671-2692`).

**Conflation and bounds** (identical on main and rh)

| Constant | Value | Cite |
|---|---|---|
| `CLIENT_BUFFER_SIZE` | 256 | `st-ws-server/src/main.rs:83` |
| `BROADCAST_CAPACITY` | 4096 | :82 |
| `LATEST_BACKLOG_MAX_KEYS` | 4096 (keyed latest-wins; eviction marks resync debt) | `manager.rs:198-205` |
| `RELIABLE_BACKLOG_MAX` | 512 | `manager.rs:179` |
| `RELIABLE_BACKLOG_RESYNC_MAX` | 64; over it the lane clears and one `user_resync` is owed | `manager.rs:188,1902` |
| `SLOW_CLIENT_DISCONNECT_AFTER` | 10 s → close **4008** | `manager.rs:81` |

- `user_resync` and `bot_per_user` are hardcoded `true` (main.rs:251-252).
- Other close codes: 4001 session_expired, 4009 server_restarting.
- Event-loop `Lagged` triggers a `ws_event_loop_lag` resync, throttled to 1 per 2 s (:3538-3553). **[rh] :3715 routes it through the Solana-gated broadcast, so a Hood-only session never receives it** [INFERENCE].
- Shutdown: broadcast 4009 → 5 s flush → drain ≤10 s, inside the 30 s grace (main.rs:92,423-470).

**Board plane `/pulse`**
- One `PulseRelay` per pod on a single channel `board:pulse` (`redis_bridge.rs:1353-1420`), published by the leader-fenced st-indexerd board publisher (`st-indexer/src/bin/st-indexerd.rs:8384`).
- Ring 226 ticks (10 Hz × 15 s + checkpoint), stale after 5 s, `WS_PULSE_MAX_SESSIONS` 4096. Measured memory ceilings: ~2,040 sessions at 1 Gi, ~3,460 at 500 m CPU (`pulse_relay.rs:146-232`).
- Per-session state is one `behind` flag and a one-slot channel.
- **Not chain-aware on main or rh.** RH only re-aliases `CHANNEL` to `BOARD_PULSE_BASE` (`[rh] board_contract.rs:37`).

**Fan-out sources.** Each subscription is its own pub/sub connection (`[main] crates/st-ws-server/src/redis_bridge.rs`).

| # | Channel | Publisher | Status |
|---|---|---|---|
| 1-3 | `grpc:new_tokens`, `grpc:pump_trades`, `grpc:raydium_pools` (:78-80) | none found | legacy/idle [INFERENCE] |
| 4 | `grpc:wallet:*` (psub, :83) | st-indexerd (`st-indexerd.rs:458`), st-api (`wallet_stream.rs:492`) | live |
| 5-9 | `pulse:new_listings`, `whale:trades`, `pf:state:{new,final_stretch,migrated}` (:579-591) | none | dead [INFERENCE] |
| 10 | `pulse:events` (:667) | st-indexer fanout | live |
| 11 | `room:events` (:1160) | st-indexer room_bridge | live |
| 12 | `token:*` (psub, :780-795) | none | dead [INFERENCE] |
| 13 | `price:updates` | st-api | live |
| 14 | `fee:updates` | st-api | live |
| 15 | `ops_view:control` | st-api | live |
| 16 | `blockhash:updates` | st-indexer | live |
| 17 | `tip:updates` | st-api | live |
| 18 | `board:pulse` | st-indexerd | live |
| 19 | one shared connection with dynamic `SUBSCRIBE bots:events:{uuid}` (:1496-1640) | st-botd `events.rs:393-480` (dual-publishes aggregate + per-user) | live |

- Per-user subscription mechanics: `user_online` fires on a user's first session and `user_offline` after the last one leaves, via an 8192-slot mpsc queue (a full queue **drops** the signal). The whole set is resubscribed on reconnect.
- The aggregate `bots:events` is not subscribed by ws (main.rs:330-332).
- **~20 Redis connections per pod on main; 21 on rh** (adds `robinhood:pulse:events`).

**Robinhood frames into st-ws (rh only)**
- `extra_chains_from_env(WS_CHAINS)` defaults to `["robinhood"]`, drops `solana`, lowercases (`[rh] redis_bridge.rs:673-684`). It starts one `start_pulse_events_channel_for_chain` task per chain (`[rh] main.rs:301-305`).
- Channel `robinhood:pulse:events` is published by evm-indexer (`[rh] st-indexerd-evm/src/publisher.rs:341-387`). The envelope is `mint|{json}` with seq and epoch. Kinds: `terminal_trade`, `new`, `metadata_update`, `cohort_update`, `stats`, `status`, `bar`, `resync`. The publisher uses `try_send` into a 4096-slot queue, so frames can drop.
- Sessions start as `{solana}` (`[rh] manager.rs:1079`). `SetPulseChains` replaces the set wholesale with no check against `WS_CHAINS`, so a client can drop Solana (:2762-2790).
- Non-Solana conflation keys are `{chain}:{kind}:{mint}` (:3416).

**Generic or special-cased?**
- The mechanics are generic, but string-keyed with **no chain registry** (`redis_keys::channel_for(chain, base)`).
- Solana is asymmetric: unprefixed channels, bare-mint rooms, `solana_chain()` checks (`[rh] manager.rs:39,3320,3376`).
- Solana-only pieces remaining in rh:
  - the `/pulse` relay (single channel);
  - `room:events` (`[rh] redis_bridge.rs:1211-1217`);
  - the resync lane `is_safe_mint` base58 32-44 check (`resync.rs:358`);
  - the search lane upstream (Solana st-indexerd only);
  - `note_new_mint`;
  - lag resync;
  - unscoped `price`/`fee`/`blockhash`/`tip`.
- Helper keys `board_pulse(chain)`, `room_events(chain)`, `signals_trades(chain)`, `trenches_row_update(chain)` and `wallet_created_zset(chain)` still have **zero non-test call sites** on rh.

**In-cluster lanes**

| Lane | Default | Upstream | Bounds |
|---|---|---|---|
| Search | on | `WS_SEARCH_INDEXER_URL`, default `http://st-indexerd` → `/search` | 2 s timeout, 4 in-flight + 20/s per socket, guests refused. **No pod-wide ceiling** (`search_lane.rs:66-100,395-410`) |
| Candles resync | on | `WS_RESYNC_INDEXER_URL`, default `http://st-indexerd` → `/terminal/{mint}/candles` | 3 s timeout, 4 in-flight/socket, **pod-wide `WS_RESYNC_MAX_INFLIGHT` 64**, 5/s burst 10, must be subscribed to the room (`resync.rs:66-232,560-567`) |

- rh has no evm-api upstream.

---

## 4. Ingress, edge, TLS, region

**Prod** (`[main] k8s/frankfurt/apps/services.yaml`)
- **No Ingress object.** Three `type: LoadBalancer` Services, st-api 80→8080 (:1-54), st-ws-server 80→8081 (:56-124), st-indexerd 80→8082 (:126-169).
- Each has `loadBalancerSourceRanges` set to Cloudflare's 15 IPv4 CIDRs (TRE-944) and Azure TCP idle timeout 30 min (the 2026-08-22 504 fix).
- Health probes: `/health/live`, `/health`, `/healthz`.
- ClusterIP-only: `st-indexerd-tee` :50052, `st-botd` :8083, `st-ai` :8000.
- **IPv4 only; the IPv6 CF ranges are commented out.**

**Staging** (`k8s/staging/apps/services.yaml`)
- The same three LBs (ws host comment `ws-dev.trenchers.ai`, :44).
- `st-indexerd-tee` is a **LoadBalancer** on staging (:200-209).
- Whether staging LB source ranges are CF-locked should be checked per Service. The 2026-07-09 note said staging was left open [OUT-OF-REPO].

**Testing tenants** (`[main] k8s/testing/tenant/spawn.sh`)
- Cloudflare A records are created proxied via the API (:1270-1284).
- nginx `Ingress` objects: `t-api-${NS}`, `t-ws-${NS}` (proxy read/send timeout 3600), and `t-pulse-${NS}` for `ft` tenants only (:1286-1327).
- rh adds `t-hood-__NS__` → evm-api (`[rh] k8s/testing/evm/evm-lane.yaml:415-435`).
- Tenant CORS allow-list: `t-fe-{ns}.trenchers.ai` plus localhost (spawn.sh:802-823).

**TLS**
- Zone SSL mode is Full. A Configuration Rule forces **Flexible** SSL for the backend hostnames because the origins serve **HTTP :80 only** (`k8s/frankfurt/docs/cloudflare-dns.md:22-45`).
- **The Cloudflare→Azure leg is plaintext** (JWTs, swap payloads, WS frames). There is no cert-manager or origin cert in any repo.
- The Cloudflare zone has no IaC: DNS, WAF, rate-limit and config rules are dashboard/API state. The ops repo only lists Cloudflare as a cost provider (`[ops] src/lib/services/registry.ts:145-151`).
- Edge rate limiting and WAF rules exist only out-of-repo [OUT-OF-REPO].

**Geo steering and region**
- **None.** No CF Load Balancer, no Argo, no geo rules in code.
- Single AKS cluster: `LOCATION="germanywestcentral"` (`k8s/frankfurt/cluster/provision-azure.sh:30`).
- **`REGION` is a bot-engine shard/owner label, not geography:**
  - `bots.region TEXT DEFAULT 'us-east'`, described as "which BotEngine instance owns this bot" (`migrations/20260427000001_bots_and_admin.sql:68-69,102`).
  - `DEFAULT_REGION="us-east"` (`st-common/src/bot_channels.rs:31-35`). Read at `st-api/src/main.rs:1135,1269` and `st-botd/src/main.rs:235,283`.
  - Not set in any manifest (only mentioned in a comment at `k8s/staging/apps/st-botd.yaml:9`), so **Frankfurt prod runs as "us-east"**.
  - `bot_engine_heartbeat (region, instance_id)` exists for future re-homing (`migrations/20260428000002_bot_engine_heartbeat.sql:5-31`).
- The only other `REGION`-like vars: `HELIUS_LASERSTREAM_REGION` (ingest endpoint, `fra`) and `AZURE_REGION` (the alert bridge).

---

## 5. ClickHouse query path from user requests

**Prod server** (`[main] k8s/frankfurt/data/clickhouse.yaml`)
- **1 replica, not replicated**, 24.8.14.39, 2-4 CPU / 24 Gi, 512 Gi PVC (:1353-1459,1746). `max_server_memory_usage` 20e9 (:16-17).
- Default profile, which the service user `trenchers` runs on:
  - `max_execution_time` 600, `max_concurrent_queries_for_user` **56**, `max_memory_usage` 4e9, per-user 12e9 (:375-426).
  - Constraints cap memory at ≤4.5e9 and time at ≤1800 but set no minimum (:446-461).
- `st_interactive` (priority 1) and `st_background` (priority 10) profiles are defined, but the file says **"Nothing selects them yet"** (:356-359).
- `st_ai_ro` / `st_ai_sql`: readonly=2, 30 s, 1.5e9, 4 concurrent, 1000 rows, limited to selected `pulse` tables (:1136-1339).
- No quotas. **No chproxy anywhere.** Server `max_concurrent_queries` is unset, so the default of 100 applies [INFERENCE].
- One ClickHouse instance serves both ingest writes and user reads. No backups [OUT-OF-REPO memory: clickhouse-storage-adjudication].

**Who queries**

| Service | Client | User | Settings | App-side bound |
|---|---|---|---|---|
| st-indexerd candles | shared `clickhouse` 0.13 client (http_server.rs:144) | `trenchers` | `ChLane::Interactive` priority 1, 4 threads, 5 s (`candles.rs:717,753`; `trade_backfill.rs:1382-1501`) | ring → coalescer → raw semaphore 2 |
| st-indexerd marks | per-state | trenchers | Interactive 5 s | 2 scan permits, 32 MB cache |
| st-indexerd trades | **new client per call** (`trades.rs:449`) | trenchers | Interactive 5 s, 72 h window | **none** |
| st-indexerd trader aggregates (holders, top-traders) | new client per call | trenchers | 8 s, 7 d window (`traders.rs:113-144`) | 20 s cache + single-flight + refresh semaphore 2 |
| st-indexerd search / dev-tokens / status / cold card | new client per call | trenchers | `ch_mem_guard_interactive`, 60 s (`CH_QUERY_MAX_SECS`), `CH_QUERY_MEM_BYTES` **4e9 in prod** (st-indexerd.yaml:348) | **none** (search: 10 s negative cache) |
| st-indexerd holder_state_reader | | trenchers | no SETTINGS (`holder_state_reader.rs:772-785`) | circuit breaker |
| st-api portfolio / trades / trackers / wallet_ledger / wallet_scan / kol | one `reqwest`, 150 s client timeout | trenchers | identity 5 s/512 MB; wallet ledger 1 thread/256 MB; KOL 120 s | Redis TTL caches; route concurrency groups |
| st-api `/internal/ai/market/*` (st-ai → st-api) | same | **st_ai_ro** | 10 s, 512 MB, 2 threads; free-form model SQL never cached | `ConcurrencyLimitLayer(4)`, 30 s in-process cache (`router.rs:1113-1168`) |
| evm-api | `clickhouse` client | admin `CH_USER` | 10 s / 3e9 / 4 threads (URL) | coalescers on some routes |
| st-ws-server, st-ai | none | — | — | — |

- **No global limiter**; the only shared cap is the 56-per-user server cap, and all Solana user reads, indexer ingest and st-api share user `trenchers` [INFERENCE from single `CLICKHOUSE_USER` key in `secrets.enc.yaml` and `persistence/clickhouse.rs:114-140`].
- A burst of uncached `/trades`, `/search` or `/dev-tokens` can therefore consume the same concurrency budget the indexer's writers use.

---

## 6. User write and mutation paths

| Mutation | Path | Idempotency / fence | Single-region because |
|---|---|---|---|
| Swap (`POST /trade/swap`) | st-api money group → claim → sign (Privy/keystore) → Helius/Jito submit. With `ST_TRADE_SUBMIT_BOUNDARY=1` (st-api.yaml:319) it returns at SubmitReady; a detached task confirms, writes PG and publishes (`submit_boundary.rs:1-63`; `routes/trades.rs:817,966-988`) | `swap:idem:{scope}{user}:{key}`, TTL 900 s, SHA-256 body fingerprint; InFlight → 409, Done/Failed → replay (`swap_idempotency.rs:57-197`; trades.rs:875-915). **A claim error fails OPEN** (swap_idempotency.rs:199-257) | `SET NX` needs one Redis primary; failing open means a Redis split re-enables double-submit |
| Client-signed swap (`/trade/swap/prepare`, `/complete`) | `ST_CLIENT_SIGNING=1` | intents 900 s, warm 200 s, settle lock `SET NX` (`client_signing.rs:1119-1587`) | same |
| Orders (limit/DCA) | `POST /orders` → PG row + in-memory OrderManager; order_executor on every replica | PG `pending→triggered` claim, per-DCA-leg claim (`order_executor.rs:421-442,1029`) | one PG primary |
| Bots create/start/stop/config | st-api PG state machine → `XADD botcmd:{region}` → st-botd consumer group; DB is truth, reconciled via `list_active_in_region` (`routes/bots.rs:3213-3240`; `botd_control.rs:150-219`) | `seq` fence = `Utc::now().timestamp_micros()` (bots.rs:503-505); live-confirm token 5 min, spawn claim 5 min, mint lock 30 s (`live_confirm.rs:64-550`) | one stream + consumer group; wall-clock fence breaks under cross-region clock skew [INFERENCE]; st-botd is 1 replica |
| AI-driven bot actions | st-ai → st-api `/internal/ai/bots/*` → same seams (router.rs:1055-1112) | same | same |
| Settings / profile / watchlist / trackers / alerts | st-api protected → PG (+ Redis cache invalidation) | none special | PG primary |
| Auth login/refresh | st-api `/auth/privy` → Privy verify + `fetch_identity` → PG upsert → JWT | per-IP limiter | PG; `JWT_SECRET` shared |
| Rate limits, leader keys | Redis ZSET / `SET NX` | — | a regional Redis would give per-region budgets and double leaders |

- **evm-api is also a writer:** it ZADDs the wanted set (`[rh] wanted.rs:109`).
- **st-api also writes ClickHouse:** `wt.fills`.

---

## 7. What would need to change

### 7a. Running st-api, st-ws and evm-api in a second geographic region

**st-ws-server (easiest)**
1. **Pub/sub source.** Redis replication does propagate `PUBLISH` to replicas (Redis semantics, not repo code), so an in-region **read replica** of the home Redis carries every channel in section 3.
   - Today Redis is a single StatefulSet with no replica (`k8s/frankfurt/data/redis.yaml:17-23`).
   - A cross-region replication link over plaintext needs TLS/auth. ACLs are built but not applied [OUT-OF-REPO memory: redis-ha-auth-hardening].
   - The link must carry ~37 KB/s of processed board traffic plus the rest of the bus [OUT-OF-REPO memory: multi-region-fanout-plan].
   - Note: the ws-server sub-agent claimed pub/sub does not replicate; that is incorrect for primary→replica.
2. **Per-user subscriptions.** The dynamic `SUBSCRIBE bots:events:{uuid}` works on a replica too.
   - `ops_view:enabled` is a GET, which a replica can serve.
   - The `birdeye:sub_ref` publish would fail on a read-only replica. It is dead anyway, so remove it (main.rs:45-79).
3. **Secrets.** Same `JWT_SECRET`.
4. **Lanes.** Set `WS_SEARCH_INDEXER_URL` / `WS_RESYNC_INDEXER_URL` to a reachable indexer, which means cross-region HTTP; or disable the lanes and let clients fall back to HTTP.
5. **Hygiene.** Expose `/metrics` internally only.

**st-api (hard)**
1. **Split read from write.**
   - Pure-read groups: tokens, public_reads, leaderboard, public_watchlist, `/portfolio*` GETs, `/trades` and `/orders` GETs, trackers reads, `/tax`, `/x/feed`, `/bots` GETs.
   - These could run regionally against a PG read replica + Redis replica + ClickHouse replica.
   - The money, bots, orders, auth, admin and internal groups must stay home. Route those paths to the home region at the edge, or proxy them.
2. **Boot.** Remove `run_migrations` from regional replicas (main.rs:292), e.g. behind an env flag or a migration Job.
3. **Background work.** Disable all background tasks and leader loops in the region, including the non-leader loops that claim in PG (order_executor, rakeback, reconcilers). Otherwise they act against the home PG from far away.
4. **Redis writes in reads.** Read-through cache writes need a regional Redis (a separate cache instance). Rate limiting would then be per region; the limiter already fails open.
5. **`require_auth`.** It does a PG lookup on every request (`middleware.rs:100-152`), so a regional replica is needed or every request pays the cross-region round trip.
6. **Environment.** Set `ST__SERVER__ENVIRONMENT=production`.
7. **Latency.** Helius/Jupiter calls are latency-sensitive for money; keep submit in Frankfurt.

**evm-api**
- Not deployed to prod. It is a single-chain process reading a single-node `clickhouse-evm` and ZADDing Redis.
- A regional copy needs a ClickHouse read replica (ReplicatedMergeTree or remote reads) and the wanted-set write redirected home or disabled.

**Edge**
- There is no geo steering today. You would need CF Load Balancing with geo steering (a Pro-plan constraint), per-region hostnames chosen by the FE (the Axiom model: WS host only), or Workers routing.
- Add origin TLS before sending traffic over longer plaintext paths.
- The FE has **no region concept**; base URLs are build-time env.

**The indexer HTTP (`pulse.*`) is the actual blocker for regional reads.** It serves RAM state from one leader pod, so a region must either proxy to Frankfurt or run a follower indexer. The standby design binds no HTTP (`2.4-indexer-standby.yaml:1-21`).

### 7b. Serving chain #2 (Base) and #3 through the same API, WS and FE with no new per-chain services or base URLs

**Backend today:** one evm-indexer + evm-api pair per chain, `check_chain` against a single `ST_EVM_CHAIN` (`[rh] config.rs:65-160`), one venue (`venues/pons.rs`). Required changes:

1. **evm-api multi-chain.**
   - Replace the single `ST_EVM_CHAIN` with a chain registry (id, name, RPC, venues, quote assets, confirmations).
   - `check_chain` becomes a registry lookup that returns 404 for unknown chains and routes known ones.
   - Keep `pulse_evm` keyed by `(chain, …)`; it already sorts by `chain` first. Coalescer and caches must be keyed by chain (today they have one slot per process).
   - The wanted-set key already uses `{chain}:holders:wanted`.
   - Per-chain RPC pools with separate in-flight caps.
2. **One public hostname.**
   - Put evm-api behind the same host as the Solana reads, e.g. `pulse.*` path routing `/{chain}/…` → evm-api and `/…` or `/solana/…` → st-indexerd, at nginx or a Cloudflare Worker.
   - Prod today has no ingress controller (LB-per-service), so this means adding one (which also enables origin TLS) or using a Worker.
   - Align CORS and auth across the two backends: evm-api is `Any` with no auth, st-indexerd is permissive.
3. **st-ws-server.**
   - Streaming already works by config: `WS_CHAINS=robinhood,base`, `base:pulse:events`, rooms `base:{addr}` / `base:board` (`[rh]` only; **none of this is on main yet**, so rh must merge first).
   - For parity, it needs:
     - a chain registry to validate `set_pulse_chains` and room keys (currently unvalidated);
     - chain-aware lane upstreams (evm-api URL per chain and `0x` validation, replacing `is_safe_mint`);
     - a lag resync that is not Solana-gated;
     - a per-chain `/pulse` relay map, or a decision that EVM boards stay on `/ws` rooms;
     - `<chain>:room:events`.
   - Cost: +1 Redis pub/sub connection per chain per pod.
   - The per-session cap of 5 rooms constrains a multi-chain board view.
4. **st-api.** Zero chain awareness on main and rh: 1,417 `lamports` references, base58-only wallet validation (`wallet_ledger/ch.rs:260,875`), and Postgres with no chain column.
   - Read-only chains need nothing from st-api.
   - **Trading, bots, portfolio and PnL on chain #2 need a chain dimension** in PG schema, idempotency keys, rate-limit keys, `botcmd`, and the Privy EVM signer. That is a much larger project than serving market data.
5. **FE** (`[fe:origin/ft-1]`).
   - Replace `isEvmMint` as the chain selector: `0x`+40 hex cannot tell Base from Robinhood.
   - Add an explicit chain in route and state (`/terminal/:chain/:token`), and chain-qualify mint-keyed caches (`hood-mint.ts:4-9`).
   - Add one `apiPathForChain(chain)` on a single base, replacing `HOOD_API_BASE_URL` and the ternaries in `pulse-candles.ts:386,1125,1845`, `terminal-marks.ts:295`, `token-search.ts:67` and `hood-api.ts`.
   - Generalise `TrenchesChain` into a registry. Add per-chain dispatch in the WS chain gate (`ws.ts:1321-1330` currently sends every non-Solana chain to Hood listeners).
   - Fix the candle wire rename (`volume_quote→volume_sol`, `pulse-candles.ts:134-137`) at the server.
   - Merge main's guest WS gate so signed-out users get push.
   - Drop `VITE_HOOD_API_BASE_URL`. Hosts under `*.trenchers.ai` already pass CSP.

---

## 8. SPOFs and horizontal-scaling blockers (serving tier)

| Component | Replicas | SPOF? | Blocker detail |
|---|---|---|---|
| st-indexerd (`pulse.*`) | 1, Recreate | **Yes** | RAM state + Redis leader; HTTP binds after hydrate + ClickHouse DDL, so **every deploy is 60-90 s of full outage** for board, terminal, search and img. Holders/top-traders cost Helius per request. No concurrency limit. ≤2-thread read runtime shares a cgroup with ingest |
| Redis | 1 StatefulSet, noeviction, no replica | **Yes** | pub/sub bus, leader locks, swap:idem, rate limits, botcmd stream, caches. Restart bounces the indexer leader (exit 70) |
| ClickHouse | 1 | **Yes** | read + write shared, one user, 56-concurrent cap, no chproxy, no priority profile selected, no backups [OUT-OF-REPO] |
| Postgres (Supabase) | external | **Yes** (single primary) | st-api maxReplicas was cut 6→3 because Supabase saturated (hpa.yaml:41-49); `require_auth` hits PG per request; migrations at boot |
| st-ai | 1, no PDB | **Yes** for AI chat | st-api returns 502 with no fallback (`st-ai.yaml:11-15`) |
| st-botd | 1, Recreate | **Yes** for bots | refuses multi-replica; `botcmd:{region}` single consumer |
| st-api | 2-3 | no | leader-gated writers (sticky, no fencing); no timeout or load-shed; per-replica OrderManager; bounded by PG |
| st-ws-server | 2-3 | no | memory-bound (~2-2.5 k `/pulse` sessions/pod); every pod subscribes the full bus (~20 conns); search lane has no pod-wide cap; no per-IP/Origin limit |
| evm-api / clickhouse-evm | 1 / 1 (testing) | yes (testing) | single chain per process |
| Edge | Cloudflare → 3 Azure LBs in one region | region-level SPOF | plaintext origin leg; no IaC for zone rules; IPv4-only source ranges |

---

## 9. Top 10 serving-tier risks

1. **st-indexerd is a singleton user-facing read server.** Each deploy or crash takes pulse.* fully down for 60-90 s (Recreate + lock wait + hydrate + ClickHouse DDL before bind; `st-indexerd.rs:7577-8412`). No standby serves HTTP.
2. **Plaintext Cloudflare→origin leg.** Flexible SSL, origins on :80 only (`cloudflare-dns.md:22-45`). JWTs, signed transactions and WS frames cross the internet unencrypted between the CF PoP and Azure.
3. **Swap idempotency fails open on Redis errors** (`swap_idempotency.rs:199-257`), and Redis is a single pod. A Redis blip or split-brain can allow a duplicate submit on the money path. Rate limits also fail open.
4. **ClickHouse has no read/write isolation.** A single node and a single service user carry ingest and all user reads. Uncached per-request queries (`/trades`, `/search`, `/dev-tokens`, `/status`, st-api tracker reads) have no app-side cap and spend the same 56-query budget. Priority profiles are defined but unused.
5. **`server.environment` is never set in prod** (`st-config/src/lib.rs:61,1115`; absent from manifests and SOPS keys). [INFERENCE] Swagger/OpenAPI is exposed and the CORS-`*` production assert is disarmed.
6. **No timeouts or load-shedding in st-api or st-indexerd.** Concurrency groups are semaphores, not shedders. A slow ClickHouse or Supabase queues requests until Cloudflare 504s. The FE sets no timeout on on-chain mutations.
7. **Anonymous, unbounded WS surface.** Guest downgrade, no Origin or per-IP limits on `/ws` or `/pulse`, `/metrics` on the public port, and no pod-wide search-lane cap into the singleton indexer (`search_lane.rs:66-100`).
8. **Per-request paid RPC on public routes.** `/terminal/{mint}/holders` and `/top-traders` call Helius `getMultipleAccounts` uncached on every request (`sol_balances.rs:57-90`), with no auth or rate limit at the origin. This is a credit-burn and DoS vector.
9. **Chain support is a branch fork, not a platform.** Everything multi-chain in WS lives only on `robinhood` (342 commits behind main). evm-api is unauthenticated, single-chain and testing-only. The FE uses address shape (`0x`) as the chain selector, which cannot distinguish chain #2 from #3. st-api and PG have no chain dimension.
10. **Single-region, single-primary state with no geo path.** One AKS cluster (germanywestcentral), one Redis, one ClickHouse, Supabase primary, and `REGION` means bot shard ("us-east" in Frankfurt). There is no edge steering and no FE region concept. st-ai and st-botd are singletons without PDBs.

*Also noted:*
- The testing ws Service still has `sessionAffinity: ClientIP`.
- The stale "min 1, max 4" comment in `st-api.yaml:12`.
- Several dead Redis subscriptions in st-ws (`grpc:*` ×3, `pf:state:*`, `whale:trades`, `token:*`).
- `st-cache` is unused.
- The per-user bot subscribe queue drops signals when full.
- The image cache is lost on every indexer deploy.
- The Cloudflare worker mint regex is `[A-Za-z0-9]` (not strict base58; `index.ts:49`).

---

## 10. Delta vs prior trace (`6661c87d5`, robinhood branch)

| Prior claim | Now |
|---|---|
| Trace represented the serving path | **It was the rh branch.** `6661c87d5` is not an ancestor of main. Main has **no** `WS_CHAINS`, `SetPulseChains`, `pulse_events(chain)` or chain rooms |
| "Prod pods already hold an idle `robinhood:pulse:events` subscription" | **False for prod (main).** True only for an rh image (`[rh] redis_bridge.rs:673-684`) |
| `SetPulseChains` sessions start Solana-only at manager.rs:1062 | rh only, now `:62/:1079/:2762` |
| ~17 static Redis subs + shared bots conn at redis_bridge.rs:1561 | main: 18 static + shared at `:1496` (~20 conns); rh: 19 + shared at `:1561` |
| `RELIABLE_BACKLOG_MAX=512` → user_resync | Refined: with user_resync hardcoded on, the effective cap is `RELIABLE_BACKLOG_RESYNC_MAX=64` (`manager.rs:188`) |
| Hood board uses no rooms; `/ws` push + 4 s poll | Poll still 4 s (now `trenches-feed-source.tsx:107`), **plus** `robinhood:board` room and `robinhood:<t>` token rooms with room-only stats/bar/status (`feat/ws-room-only-kinds`) |
| evm-api `/terminal/*` uncoalesced; Coalesced 2 s on 2 routes | **Stale.** holders 5 s, marks 10 s, overview 2 s/5 s, funding 600 s and search 2 s now cached; new routes `overview`, `open`, `funding`, `marks`; candles/status/trades/dev-tokens/top-traders still uncached |
| evm-api is a pure reader | **New:** it ZADDs `robinhood:holders:wanted` in Redis, and calls Alchemy RPC and Coinbase |
| Newest FE hood code at `feat/hood-bundler-cohort` | Newest is **`origin/ft-1`** (all hood branches merged); not in main or dev |
| FE WS guest behaviour | **New divergence:** ft-1 opens no `/ws` without a token (`ws.ts:1825`); main has a guest `mayDial` gate |
| `ARENA_API_BASE_URL` | **New on main:** FE → `edge.trenchers.ai` Worker → st-api |
| st-api 7 leader locks | **6 Redis locks**; `tuner_scheduler_is_leader` is a gauge; walletstream and kolscan warmer are inert in prod; arena scheduler added on the writers leader |
| st-api CORS assert router.rs:1294-1302; money router :704-723 | Moved to `:1390-1396` and `:749-768`; order writes now in money; **the assert is likely disarmed** (risk 5) |
| Rate-limit groups | Added `paper_request` 5/h and `refresh_ip` 120/60 s (main); **prod trade limit 60/60 s via env** |
| st-api reads through `st-cache` | **False:** st-cache is not a dependency; caches are hand-rolled |
| st-api uses Postgres + ClickHouse reads | Also **writes ClickHouse** (`wt.fills`) and uses a separate `st_ai_ro` user for AI market SQL |
| JWT lifetime | main: env-driven, 30-day refresh; rh: 24 h / 168 h hardcoded |
| st-indexerd routes at :5061-5063, CORS :5112 | main `:5074-5076`, CORS `:5138` (rh `:5061`, `:5125`) |
| `ch_mem_guard` default 2 GB | Code default yes; **prod overrides to 4 GB** (`st-indexerd.yaml:348`) |
| Holders: 20 s aggregate cache | Holds; **missed before:** uncached per-request Helius RPC + per-call ClickHouse client (holder_book, traders, trades, search, dev-tokens) |
| No global ClickHouse limiter | Holds; also: prod ClickHouse is 1 replica, 56/user cap, priority profiles defined but unused, no chproxy |
| Edge: no ingress in prod, 3 CF-locked LBs, 30 min idle | Holds; added: staging tee is a LoadBalancer; testing ws still ClientIP; Flexible-SSL plaintext origin leg documented |
| st-ws needs only REDIS_URL + JWT_SECRET for a second region | Holds for required env; lanes default to in-namespace `http://st-indexerd`, and the dead `birdeye:sub_ref` publish would fail against a read-only replica |
| Prod ws limits 1 Gi (~2,040 sessions) | Prod limit is **1280 Mi** (~2,560 by the model [INFERENCE]); 1 Gi is staging |
| st-ai not covered | **Added:** ClusterIP singleton, only AI implementation, JWT contract shared with st-api, no ClickHouse |
| REGION | **Verified:** bot shard label defaulting to "us-east", unset in prod; the cluster is Frankfurt |
