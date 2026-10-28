# 02 — Architecture and trust boundaries (as deployed on 2026-10-27)

Reconstructed from `solana-terminal@894447ef3` (code, `k8s/frankfurt/**`, `docs/architecture/**`),
`trenchers_fe@96fd1238a`, `trenchers-ops@c97869e2`, live read-only `kubectl` against
`franktrench-production`, Cloudflare zone configuration and DNS, and Azure role assignments.
Where the repository and the live cluster disagree, the live state is stated and the drift is flagged.

## 1. Platform at a glance

| Layer | Component | Where | Exposure | Trust level |
|---|---|---|---|---|
| Browser SPA | `trenchers_fe` (Vite + React + TradingView charting library + Privy) | Vercel, **`trenchers.ai` apex + `www`** (DNS-only CNAME to Vercel, **not Cloudflare-proxied**); `beta.trenchers.ai` now 308-redirects to the apex except the legacy `session-bridge.html` (sunset 2026-11-10) | public | untrusted client |
| Edge | Cloudflare zone `trenchers.ai` (Pro) | — | proxies all `*-production`/`*-dev`/`mcp`/ops/support/observability hosts | semi-trusted boundary (edge) |
| Public HTTP API | `st-api` (axum) | AKS ns `trenchers`, LB `4.182.3.94:80→8080`, hosts `api-production`, `franktrench-api` | internet via CF only (LB `loadBalancerSourceRanges` = 15 CF CIDRs) | **public, authenticated + anonymous routes** |
| Public market-data API | `st-indexerd` HTTP (axum, inside the indexer process) | LB `4.182.101.29:80→8082`, hosts `pulse-production`, `franktrench-pulse` | internet via CF only | **public, anonymous** |
| Public WebSocket | `st-ws-server` | LB `20.113.126.88:80→8081`, hosts `ws-production`, `franktrench-ws` | internet via CF only | **public, anonymous + token** |
| Public MCP server | `st-mcpd` (`crates/st-mcp`) | LB `9.141.149.91:80→8080`, host `mcp.trenchers.ai` | internet via CF only | public, OAuth |
| Bot engine | `st-botd` | ClusterIP `:8083` (ops only) | internal | **privileged (signs & submits trades)** |
| AI gateway | `st-ai` | ClusterIP `:8000` | internal (called by st-api) | internal |
| Tuner lab | `st-labd` | ClusterIP `:8084` | internal | internal |
| Wallet tracker | `st-wallet-tracker` (+ `-api`, `-walker`) | ClusterIP `:8086` (`x-wt-token` header) / `:8085` ops | internal | internal |
| ALT fleet daemon | `alt-fleetd` (st-api image) | no Service | internal | privileged (on-chain ALT admin) |
| Canary | `st-rt-canary` (ws-server image) | — | internal | internal |
| Cron | `treasury-sweep`, `st-ai-summary-prewarm`, `st-ai-lab-cycle`, `clickhouse-workload-rollup` | CronJobs ns `trenchers` | internal | `treasury-sweep` = **privileged (moves SOL)** |
| Data | Redis `redis:7-alpine` StatefulSet `redis:6379` | ns `trenchers`, ClusterIP | cluster-wide (no NetworkPolicy) | **crown-jewel bus/cache** |
| Data | ClickHouse `24.8.14.39` StatefulSet `clickhouse:8123/9000` (+ `clickhouse-lab`) | ns `trenchers`, ClusterIP | cluster-wide (no NetworkPolicy) | **crown-jewel analytics store (no backups)** |
| Data | PostgreSQL = Supabase project `bynujapzlohulagszxoe` (direct host + pooler) | external SaaS | internet (Supabase-managed), app connects over TLS | **crown-jewel system of record (users, wallets, bots, keystore ciphertext)** |
| Object storage | Azure Blob `trenchsharesgwc01`, `trenchersimg` (+ `img.trenchers.ai`), Cloudflare R2 `assets.trenchers.ai` | external | public read | low |
| Support | Chatwoot (`chatwoot-web` LB `20.79.125.62`, open), `st-support` + `st-support-public` LB `9.141.151.255` (open), Discord bridge, Telegram webhook | ns `chatwoot` | **internet, LB not restricted to CF** | PII |
| Observability | kube-prometheus, Grafana (LB `9.141.1.24`, open), Loki, Promtail, Tempo, OTel collector, GlitchTip (LB `20.113.8.92`, open), alert→Linear/Slack/Azure bridges | ns `monitoring` | **internet for Grafana/GlitchTip** | operational secrets, logs |
| Ops control plane | `trenchers-ops` (Next.js + Prisma + MCP server, `ops.trenchers.ai` → Azure VM `74.162.155.245`) | outside AKS | internet via CF (flexible SSL) | **highly privileged (mutating platform tools, secret reveal, kube access)** |
| CI/CD | GitHub Actions (`deploy-frankfurt.yml` etc.), GHCR images `ghcr.io/trenchersai/solana-terminal/*:<sha>`, SA `ci-deployers/gh-deploy-prod` | GitHub → AKS | — | **cluster-admin** |
| Staging | ns `staging` in the *same* cluster; LBs `st-api 20.170.70.19`, `st-indexerd 4.182.168.161`, `st-ws-server 20.79.94.251`, `st-mcpd 4.182.83.160` (CF-locked), `arena-gateway-public 20.113.112.98:443` (open), internal LBs `redis-seed-ingress`, `st-indexerd-tee` | AKS | internet (via CF) | shares cluster network with prod |
| Testing | separate cluster `trenchers-testing` (`t-*` hosts → `48.201.225.136`, `api-testing`, `ws-testing`) | AKS | internet via CF | out of scope except exposure |

External providers used by the backend (from code references): Helius (RPC `mainnet.helius-rpc.com`, LaserStream gRPC `laserstream-mainnet-fra`, `sender`/`fra-sender` tx senders, DAS), Jupiter (`lite-api.jup.ag`, `static-create.jup.ag`), Jito block engines (`mainnet`/`ny.mainnet.block-engine.jito.wtf`), pump.fun / Pinata / IPFS gateways (`ipfs.io`, `ipfs.filebase.io`, `dweb.link`, `pump.mypinata.cloud`), DexScreener, Privy (`api.privy.io`), Anthropic/Claude (`claude.ai` MCP origin), x.com/fxtwitter, SendGrid (DNS), Slack, Linear, PostHog/Mixpanel (frontend), Onramper (frontend), TradingView (frontend).

## 2. Request and data flows

### 2.1 Browser → API (REST)
```
browser (trenchers.ai, Vercel)  --HTTPS-->  Cloudflare edge (WAF custom rules, 2 rate limits, L7 DDoS managed)
   --HTTP (ssl=flexible → PLAINTEXT) -->  Azure Standard LB 4.182.3.94:80 (sourceRanges = CF)  -->  st-api :8080
   st-api  --TLS-->  Supabase Postgres (pooler/direct)   --plain-->  redis:6379   --HTTP plain-->  clickhouse:8123
           --HTTP-->  st-ai:8000 (AI)   --HTTPS-->  Helius / Jupiter / Jito / Privy / DexScreener
```
`st-api` router (`crates/st-api/src/router.rs:733-760`) is composed of named groups, each with its own
`ConcurrencyLimitLayer` and, where protected, `require_auth` (`:221`, `:265`, `:291-298`) or
`require_auth`+`require_admin` (`:355-356`): `liveness`, `public`, `telemetry`, `tokens`, `public_reads`,
`leaderboard`, `mcp_oauth`, `protected`, `money`, `public_watchlist`, `arena_*`, `admin`, `whitelist_admin`,
`support_notify`, `internal_ai`, `internal_ai_market`, `internal_lab`, `ws_route`. A global
`request_body_limit` (1 MiB, `:760`) and compression + CORS (`:1576`) wrap everything. Swagger UI/OpenAPI are
merged at `/api/swagger` + `/api/docs/openapi.json` (`:780`) subject to an environment gate (see 07).

### 2.2 Browser → market data (pulse / terminal)
```
browser  --HTTPS-->  Cloudflare  --HTTP plain-->  LB 4.182.101.29:80 (CF-locked)  -->  st-indexerd :8082 (axum inside the indexer)
   routes: /terminal/{mint}/candles|trades|holders|marks|…, /pulse/*, /discover/*, /search, /img/{mint}, /healthz, /backfill/status, admin/debug (token-gated)
   reads: in-RAM token registry + ClickHouse (candles, trades) ; /img fetches remote token images and caches on local disk
```
This is the path flooded on 2026-10-27. The HTTP server shares the process, heap and allocator with the
LaserStream ingest, parsers, candle rooms and ClickHouse writers, so request-side memory pressure directly
threatens ingestion (single replica with a leader lease; standby takeover).

### 2.3 Real-time (WebSocket)
```
Helius LaserStream --gRPC--> st-indexerd --broadcast--> redis_bridge --PUB pulse:events / grpc:* --> Redis
Redis --SUB once per pod--> st-ws-server (relay, per-session bounded buffer 256 frames) --WS--> Cloudflare --WSS--> browser
browser --WS /ws?token=<JWT>|anonymous--> st-ws-server : subscribe_room / subscribe_* ; st-api also exposes a ws_route
```
Anonymous sessions are permitted (guest sessions reaped after ~95 s per prior audit; re-verified in 07/06).

### 2.4 Trading and custody
```
user (Privy-authenticated JWT) --> st-api money routes (fund/withdraw/manual sell/archive/sweep) --> Postgres (bots, bot_wallets, keystore ciphertext)
st-botd (single replica) --> loads bot keys via st-signing (BOT_KEYSTORE_MASTER_KEY) --> builds tx (st-engine: Jupiter/pump/raydium/meteora/DBC)
        --> signs --> submits via Helius sender / Jito / RPC --> confirms --> writes trades/positions (Postgres + ClickHouse facts)
treasury-sweep CronJob (TREASURY_MASTER_SEED) --> sweeps fees --> on-chain
```
All eight prod Deployments/CronJobs (`st-api`, `st-botd`, `st-indexerd`, `st-ws-server`, `st-ai`,
`alt-fleetd`, `treasury-sweep`, `st-ai-lab-cycle`) mount the **same** `trenchers-secrets` Secret via
`envFrom` (`k8s/frankfurt/apps/*.yaml`), so every public-facing pod carries the custody master keys in its
environment (see 09 / K8S findings).

### 2.5 Ops control plane
```
operator browser / Claude MCP client --HTTPS--> Cloudflare --HTTP plain (flexible)--> ops.trenchers.ai VM (74.162.155.245)
trenchers-ops: Next.js UI + MCP server; tokens with scope full|read; tools: prom/loki/k8s read, db_query, secrets_list/reveal,
platform_set_live_trading, platform_whitelist_*, platform_set_flag_mode, platform_api_write, slack_post … (36 mutating tools)
ops VM --> kube API (prod) ; --> Supabase prod (ops_mcp_readonly role) ; --> ClickHouse (ops_mcp_ro via apiserver proxy) ; --> Azure APIs
```
In the last 24 h `ops.trenchers.ai` served ~1.9 M requests (10.9 GB) through Cloudflare (`evidence/cf-http-requests-by-host-status-24h.txt`).

### 2.6 Build and deploy
```
developer PR → dev → promotion PR → main  (rulesets protect-main/protect-dev; Greptile gate; flow-guard)
GitHub Actions build-images.yml → GHCR (tag = commit sha) → deploy-frankfurt.yml: kubectl set image … using SA token gh-deploy-prod (cluster-admin)
secrets: SOPS-encrypted k8s/frankfurt/secrets/*.enc.yaml, applied by hand (kubectl apply) by an operator with cluster-admin
frontend: Vercel Git integration / vercel-deploy.yml → beta.trenchers.ai
```

## 3. Trust boundaries (Mermaid)

```mermaid
flowchart LR
  subgraph Internet["Internet (untrusted)"]
    U[Users / bots / attackers]
    B[Browser SPA trenchers.ai on Vercel]
  end
  subgraph CF["Cloudflare Pro edge (semi-trusted)"]
    WAF[Custom rules + 2 rate limits + L7 DDoS managed\nNO managed WAF ruleset\nssl=flexible to origin]
  end
  subgraph AKS["AKS franktrench-production (flat network: 0 NetworkPolicies, no PSS)"]
    subgraph Pub["Public LBs (source-locked to CF)"]
      API[st-api :8080\nJWT/admin/internal-token routes]
      IDX[st-indexerd :8082\nanonymous market data + ingest]
      WS[st-ws-server :8081\nanonymous + token WS]
      MCP[st-mcpd :8080 OAuth]
    end
    subgraph OpenLB["Public LBs OPEN to 0.0.0.0/0"]
      GRAF[Grafana]
      GT[GlitchTip]
      CW[Chatwoot + st-support-public]
      AG[staging arena-gateway :443]
    end
    subgraph Priv["Privileged internal"]
      BOTD[st-botd: signs trades]
      TS[treasury-sweep CronJob]
      ALT[alt-fleetd]
      AI[st-ai]
    end
    subgraph Data["Data stores"]
      R[(Redis 6379)]
      CH[(ClickHouse 8123/9000\nno backups)]
    end
    STG[ns staging: same cluster,\nown LBs, same Redis/CH reachable]
    SEC[[Secret trenchers-secrets\nmounted by ALL 8 workloads\nincl. custody master keys]]
  end
  subgraph Ext["External (trusted third parties)"]
    PG[(Supabase Postgres)]
    HEL[Helius RPC / LaserStream]
    JUP[Jupiter / Jito / venues]
    PRV[Privy]
  end
  subgraph Ops["Ops control plane"]
    OPS[ops.trenchers.ai VM\nMCP: 36 mutating tools, secret reveal]
    GH[GitHub Actions\nSA gh-deploy-prod = cluster-admin]
  end
  U --> B
  B -- HTTPS --> WAF
  U -- HTTPS --> WAF
  WAF -- HTTP plaintext --> API & IDX & WS & MCP
  WAF -- HTTP plaintext --> GRAF & GT & CW & OPS
  U -. direct IP, no CF .-> GRAF & GT & CW & AG
  API --> R & CH & PG & AI & PRV & JUP
  IDX --> R & CH & HEL
  WS --> R
  BOTD --> PG & R & HEL & JUP
  TS --> PG & HEL
  SEC -.-> API & IDX & WS & BOTD & TS & AI & ALT
  STG -.-> R & CH
  GRAF & GT & CW -.-> R & CH
  OPS --> PG & CH & AKS
  GH --> AKS
```

## 4. Trust boundary analysis

| Boundary | What crosses it | Controls present (verified) | Gaps (→ findings) |
|---|---|---|---|
| Internet → Cloudflare | all HTTP/WS to proxied hosts | always-HTTPS, TLS ≥1.2, 2 IP rate limits, custom rules (scanner paths, empty UA, odd methods, incident IP/ASN + fingerprint), L7 DDoS managed (default sensitivity) | no managed WAF ruleset deployed; per-IP limits only (Pro); WS not rate-limited; browser challenge actions break XHR; see CF-* |
| Cloudflare → origin | plaintext HTTP for every api/ws/pulse/mcp/ops/support/observability host (`ssl=flexible` config rule) | LB source ranges restrict prod app LBs to CF CIDRs | **no transport confidentiality/integrity on the CF→Azure leg** (JWTs, trade payloads, WS frames); no Authenticated Origin Pulls; 4 LBs open to any IP (CF bypass) |
| Internet → Vercel SPA (`trenchers.ai`) | SPA assets, legacy session-bridge on `beta.`, `/connect/*` | HSTS, XFO, Referrer-Policy, Permissions-Policy; CSP **Report-Only** | no enforced CSP; JWT in localStorage (per prior audit; re-verified in FE-*) |
| Anonymous → st-indexerd / st-ws-server | market-data reads, WS subscriptions | #4049 candle-page semaphores; per-session WS buffer bound | most expensive routes unbounded; anonymous WS firehose (egress) |
| Authenticated user → st-api | JWT routes incl. money routes | `require_auth` layered per group; per-group concurrency limits; 1 MiB body limit; ownership checks (see APP-*) | admin/internal exposure on the same host; CORS/env gates |
| Pod ↔ pod (intra-cluster) | Redis, ClickHouse, st-ai, wallet-tracker, kube API | none (0 NetworkPolicies; default SA with token automount; root containers) | any compromised pod (incl. public Grafana/GlitchTip/Chatwoot/staging) reaches Redis/CH and can read all secrets if it is an `st-*` pod |
| Cluster → cloud | node managed identity, IMDS | unknown (az not fully inspected) | SSRF→IMDS path unverified |
| CI → cluster | `kubectl set image` with SA token | GitHub rulesets on main/dev; sha-tagged images | SA is cluster-admin; long-lived legacy token Secret; no image signing/attestation verified |
| Operator laptop → everything | kubeconfig cluster-admin (local account), CF token, az login, SOPS key | — | single workstation compromise = full platform compromise (IAM-*) |
| Ops VM → platform | MCP tokens (`full`/`read`) | read-only enforcement for read tokens (server-side, verified in Sept) | `full` tokens can reveal secrets and flip live trading; VM reachable via plaintext origin leg; see INF-* |

## 5. Critical assets

1. Custody keys: `BOT_KEYSTORE_MASTER_KEY`, `TREASURY_MASTER_SEED`, Privy app secret, bot wallet ciphertext in Postgres, session/managed wallets.
2. Authentication secrets: JWT signing secret, Privy verification keys, MCP OAuth client/token tables.
3. Production data: Postgres (users, wallets, trades, PII, AI conversations, access logs), ClickHouse (1.5 B trades, no backups), Redis (registry snapshots, pub/sub bus, nonces/sessions).
4. Availability of the single-replica `st-indexerd` (ingest + public reads) and `st-botd` (trading loop).
5. Deployment identities: `gh-deploy-prod` SA token, GHCR pull/push tokens, SOPS age keys, Cloudflare/Azure/Vercel tokens on the operator workstation.
6. The ops control plane (`ops.trenchers.ai`) and its MCP tokens.

## 6. Drift between repository and live state (observed)

- `st-indexerd` env was hand-patched on 2026-10-27 (`kubectl set env`: backfills off, `GLIBC_TUNABLES`); the
  manifest on `main` is the source for `deploy-frankfurt.yml` only via `set image`, so a manual `kubectl apply`
  would revert the mitigation (see OBS-/K8S- findings for the current manifest vs live comparison).
- `st-labd` runs image `296fd725b` while all other services run `8cd98cfdb`.
- Manifests declare the `ssl=flexible` origin model implicitly (port 80 only); no TLS termination exists in the
  cluster (no ingress controller).
