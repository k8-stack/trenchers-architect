# 03 — Attack-surface inventory

Status legend: **V** = verified live (DNS/API/kubectl/request), **C** = verified in code/manifest at the
audited commit, **I** = inferred, **U** = unknown / inaccessible. Exposure: Internet-CF = reachable only
through Cloudflare (LB locked to CF CIDRs); Internet-direct = reachable by IP; Cluster = ClusterIP only.

## 1. Public hostnames (Cloudflare zone `trenchers.ai`, Pro)

| Host | Target | Proxied | Exposure | Function | Status |
|---|---|---|---|---|---|
| `trenchers.ai`, `www` | Vercel (`b39c1c76…vercel-dns-016.com`) | no | Internet (Vercel edge) | **production SPA** (`trenchers_fe`) | V |
| `beta.trenchers.ai` | Vercel | no | Internet | 308 → apex; legacy `session-bridge.html` until 2026-11-10 | V |
| `dev`, `prod`, `abhi`, `gama`, `docs`, `waitlist`, `ft-1..3`, `test1st`, `t-fe-*`, `*.preview` | Vercel | no | Internet | dev/preview frontends, docs, waitlist | V (DNS) |
| `main`, `prakhar` | Vercel | yes | Internet-CF | preview frontends | V (DNS) |
| `alpha` | Azure Static Web Apps | yes | Internet-CF | static site | V (DNS) |
| `api-production`, `franktrench-api` | `4.182.3.94` | yes | Internet-CF | st-api :8080 | V |
| `pulse-production`, `franktrench-pulse` | `4.182.101.29` | yes | Internet-CF | st-indexerd HTTP :8082 | V |
| `ws-production`, `franktrench-ws` | `20.113.126.88` | yes | Internet-CF | st-ws-server :8081 | V |
| `mcp` | `9.141.149.91` | yes | Internet-CF | st-mcpd :8080 (public MCP) | V |
| `api-dev`, `pulse-dev`, `ws-dev`, `mcp-dev` | staging LBs `20.170.70.19`, `4.182.168.161`, `20.79.94.251`, `4.182.83.160` | yes | Internet-CF | staging services | V |
| `arena-api-dev` | `20.113.112.98:443` | yes | **Internet-direct** (LB open) | staging arena gateway | V |
| `chatwoot` | `20.79.125.62` | yes | **Internet-direct** | Chatwoot web (Rails) | V |
| `grafana` | `9.141.1.24` | yes | **Internet-direct** | Grafana (Google OAuth, all users Admin) | V |
| `glitchtip` | `20.113.8.92` | yes | **Internet-direct** | GlitchTip | V |
| (no DNS) | `9.141.151.255` | — | **Internet-direct** | `st-support-public` (FastAPI `/internal/*`, webhook, `/openapi.json`, `/metrics` all 200) | V |
| `ops` | `74.162.155.245` (Azure VM, other subscription) | yes | Internet-CF (origin :80/:22 unreachable from outside CF) | trenchers-ops console + MCP | V |
| `freescout` | `15.252.96.10` | yes | U | FreeScout (eval) | U |
| `api-testing`, `ws-testing`, `t-*` | testing cluster `48.201.*` | yes | Internet-CF | testing tenants | V (DNS) |
| `assets` | Cloudflare R2 | yes | Internet-CF | public assets | V (DNS) |
| `img.trenchers.ai`, `trenchersimg.blob…`, `trenchsharesgwc01.blob…` | Azure Blob | — | Internet | token images, share images, announcements (public containers) | V |
| mail: SendGrid, Beehiiv CNAMEs | — | no | — | email auth records | V (DNS) |

Edge posture: `ssl=flexible` to every proxied origin above (CF-001); no managed WAF (CF-003); 2 IP rate
limits on api/pulse hosts only (CF-004); DNSSEC pending (CF-008).

## 2. HTTP routes by service

### 2.1 st-api (`api-production`) — `crates/st-api/src/router.rs`
| Group | Routes (count) | Auth | Concurrency | Notes / findings | Status |
|---|---|---|---|---|---|
| liveness/public | `/health/live`, `/health`, `POST /auth/privy`, `POST /auth/refresh` | none; per-IP 20/min, refresh 120/min | 10 | — | C |
| tokens / public reads / leaderboard / watchlist count / telemetry | `/tokens/{mint}/*`, `/price/sol`, `/fees/recommendation`, `/wallets/{addr}/created-mints`, `/sol-balance`, public tracker twins, `/deletion-status/{receipt}`, `/leaderboard/{period}` | none | 30 / `PUBLIC_READS` | — | C |
| mcp_oauth | `/.well-known/oauth-authorization-server`, `/oauth/{authorize,token,revoke,register}` | none; 60/min/IP, register 10/h | 10 | APP-006 | C |
| protected (~170) | `/me*`, `/wallets*` (incl. legacy create/import/export), `/portfolio*`, `/bots/**`, `/orders` GET, `/ai/**`, `/gamification/**`, `/rewards*`, `/sniper*`, `/copytrade*`, `/callouts*`, `/trackers*`, `/x/*`, `/solana/{rpc,submit,blockhash}`, social, private chat, profile images | JWT or MCP token | 20 (queued, outside auth) | DOS-005, API-006, TRD-004 | C |
| money | `POST /trade/swap`, `/trade/preview`, `/trade/swap/{prepare,complete}`, `POST /orders`, `DELETE /orders/{id}` | JWT | 10 | bulkheaded (good) | C |
| arena | `/arena/**` public/viewer/clone | gate (+JWT) | `ARENA` | dev-mode checks disarmed by API-001 | C |
| admin (JWT) | `/admin/trading/{status,pause,resume}`, `/admin/users/{id}/live-trading`, `/admin/accounting/*`, `/admin/config/**` | JWT + `ADMIN_USER_IDS` (empty → inert) | 5 | — | C+V |
| whitelist_admin (ops token, ~55) | `/admin/whitelist*`, `/admin/users*` (flags, plus-tier, view-token, paper-seed), `/admin/paper-wallet/credit`, `/admin/user-volume`, `/admin/daily-volume`, `/admin/wallet-migration/*`, `/admin/ai-interactions`, `/admin/privy/*`, `/admin/ai/*`, `/admin/feature-flags*`, `/admin/feature-updates*`, `/admin/indexer/ingest-source`, `/admin/tuner/*`, `/admin/arena/*` | `X-Ops-Token` (static, constant-time) | 5 | API-002, OBS-008 | C |
| support_notify | `POST /internal/support/notifications` | `X-Support-Notify-Token` | 5 | — | C |
| internal_ai (11) + market (9) + lab (3) | `/internal/ai/**` | `x-internal-token` | 5 / 4 / 2 | API-004 | C |
| ws | `GET /ws?token=` | optional JWT | — | — | C |
| docs | `/api/swagger`, `/api/docs/openapi.json` | none; gated by env (unset → live) | — | API-001 (live 200) | V |
| metrics | `:9090/metrics` (separate listener) | cluster only | — | fixed (prior M1) | V (404 via CF) |
| global | 1 MiB body limit; gzip; CORS allow-list; no timeout | | | DOS-005 | C |

### 2.2 st-indexerd (`pulse-production`) — `crates/st-indexer/src/http_server.rs:10914-11011`
| Route | Auth | Limits | Findings | Status |
|---|---|---|---|---|
| `GET /pulse/{new,final_stretch,migrated,token/{mint}[/quality\|/pools]}`, `POST /pulse/tokens` | none | batch: permits + per-IP + body | — | C |
| `/discover/*` | none | RAM boards | — | C |
| `GET /search` | none | limit 50; `q` unbounded; cold CH unbounded concurrency | DOS-003/011 | C |
| `GET /terminal/{mint}/candles` | none | #4049 semaphores (count mode), raw arm 2 | DOS-001/002, INJ-007 | C |
| `GET /terminal/{mint}/{trades,marks,snapshot,holders,top-traders,holders/window,traders/window,dev-tokens,status,first-candle,open}` | none | **none** (except traders refresh) | DOS-003 | C |
| `POST /terminal/candles/mini`, `POST /terminal/{mint}/marks/wallets` | none | permits + per-IP + body | — | C |
| `GET /img/{mint}` | none | 16 upstream permits, caps | INJ-001/002 (SSRF, content) | C |
| `GET /healthz`, `GET /backfill/status` | none | — | API-003 (status public) | V (200) |
| `/debug/*` | `X-Debug-Token` (unset → 404) | — | closed | C |
| `POST /admin/{recompute,creator-launch-repair,ath-candle-basis,candle-pool-backfill,candle-quote-backfill,unanchor-pool-init-births}` | `X-Admin-Token` (provisioned) | none; `!=` compare | API-003 | C |
| CORS `*` (public data) | | | by design | C |

### 2.3 st-ws-server (`ws-production`)
| Route | Auth | Findings | Status |
|---|---|---|---|
| `GET /ws` | optional `?token=`; guests | DOS-007/008, APP-005, OBS-007 | C |
| `GET /pulse`, `/pulse/ready` | optional | session cap 4 096/pod | C |
| `/health`, `/ready`, `/metrics` | none | API-005 (`/metrics` live 200) | V |

### 2.4 st-mcpd (`mcp`)
| Route | Auth | Notes | Status |
|---|---|---|---|
| `/mcp` | Bearer (OAuth) + Host/Origin guard | per-grant/user/IP windows, 256 KiB body, deny-by-default tool policy; holds no DB/JWT/keystore secrets | C |
| RFC 9728 metadata, probes | none | — | C |
| `:9090/metrics` | cluster | — | C |

### 2.5 Internal-only HTTP (ClusterIP; reachable by any pod — K8S-004)
| Service | Port | Auth | Notes |
|---|---|---|---|
| st-botd | 8083 | none | `/healthz`, `/metrics`; command bus via Redis (DB-002) |
| st-ai (FastAPI) | 8000 | session re-check for user routes; `ST_INTERNAL_TOKEN` for `/internal/*` | LLM tools incl. `apply_config` (INJ-009) |
| st-labd | 8084 | none | metrics/health |
| st-wallet-tracker | 8086 (`x-wt-token`), 8085 ops | token on every route | hardened |
| alt-fleetd | 9090 | none | metrics/health |
| st-indexerd-tee | 50052 gRPC | none | plain gRPC feed to staging |
| holmes-api (ns holmes) | 80→8000 | **none** | `/ask` LLM with cluster-wide read RBAC (INJ-008) |
| ClickHouse | 8123 HTTP, 9000 native, 7171 backup API, 9363 metrics | password (`trenchers` admin-capable); `st_ai_ro` on `::/0` | DB-008 |
| Redis | 6379 (+9121 exporter) | **none** | DB-001 |
| clickhouse-lab | 8123/9000 | password | — |
| Loki 3100, Prometheus 9090, Alertmanager 9093 | — | **none** | K8S-009/OBS-010 |
| kube-apiserver | public FQDN | client certs / SA tokens | K8S-005/006 |
| IMDS 169.254.169.254 | — | `Metadata:true` header | INF-007 |

### 2.6 Ops control plane (`ops.trenchers.ai`)
| Surface | Auth | Notes |
|---|---|---|
| Console UI | Google OAuth `@trenchers.ai` + console password for `/admin` secrets | INF-005 |
| `/api/mcp` | Bearer / `X-Ops-Mcp-Token`; scopes `full`/`read`; 36 mutating tools incl. `secrets_reveal`, `platform_set_live_trading`, `platform_whitelist_*`, `db_execute` | no failed-auth throttling; no default expiry (INF-005); read-only enforcement verified |
| `/api/alerts/webhook`, `/api/paper-sol/*` | Bearer secret (non-constant-time) | INJ-011 |
| Slack interactivity, Resend/svix webhooks, modal upload | HMAC / svix / session + sniff | verified |
| Deploy | push to unprotected `main` → SSH → `.env` with ~58 secrets | SCM-001 |

## 3. Data stores

| Store | Location | Access path | Sensitive data | Findings | Status |
|---|---|---|---|---|---|
| PostgreSQL (Supabase `izmdbcomwvzkbkydiyxi`) | external | `postgres` role from all services; `st_support_ro`, `ops_mcp_readonly`, `wt_*`; PostgREST/anon (U) | users (email, wallet), privy/managed/session/bot wallets, keystore ciphertext, admin TOTP, trades, orders, fee ledger, AI conversations, access logs (IPs) | DB-003/004/006/007 | V (catalog) |
| ClickHouse `pulse.*` (1.49 B trades) | ns trenchers, 1 replica | shared `trenchers` user; `st_ai_ro`; ops `ops_mcp_ro` | market data, wallet activity, query log | DB-008, DOS-004, INF-004 (no backups) | V |
| Redis | ns trenchers, 1 replica | **unauthenticated** | bot command streams, leader lease, registry, revocation keys, rate limits, live-confirm tokens, pub/sub | DB-001/002, DOS-006 | V |
| Azure Blob `trenchsharesgwc01`, `trenchersimg`, `trenchchcold` | external | account keys in chatwoot/trenchers secrets; two public containers | share images, modal media, chat backups, token images, CH cold tier/backups | DB-012, K8S-010 | V |
| Cloudflare R2 `assets` | external | U | public assets | — | U |
| Local image cache (indexer disk, 1 GiB) | pod | — | token images | INJ-002 | C |
| Loki (7 d), Prometheus (45 d), Tempo (dead) | ns monitoring | unauthenticated in-cluster; Grafana public | logs incl. user ids/IPs | K8S-009, OBS-009 | V |

## 4. Authentication boundaries and credentials

| Boundary | Mechanism | Findings |
|---|---|---|
| User ↔ st-api | Privy ID token → 24 h HS256 JWT (`JWT_SECRET`) | APP-001, FE-004 |
| User ↔ st-ws-server | same JWT via `?token=`; guests | APP-005, OBS-007 |
| Agent ↔ st-mcpd | OAuth 2.1 + PKCE; PAT | APP-006 |
| Ops console ↔ st-api | `OPS_SERVICE_TOKEN` (static) | API-002 |
| Services ↔ st-api `/internal` | `ST_INTERNAL_TOKEN`, `SUPPORT_NOTIFY_TOKEN` (static) | API-004 |
| Ops ↔ indexer `/admin` | `INDEXER_ADMIN_TOKEN` | API-003 |
| Support bot ↔ Chatwoot | contact `identifier` (client-writable) | INJ-004 |
| st-api/botd ↔ Privy | `PRIVY_APP_SECRET` + authorization key (no policy) | K8S-001, FE-006 |
| Services ↔ Postgres | `postgres` superuser-like role | DB-004 |
| Services ↔ Redis | none | DB-001 |
| Services ↔ ClickHouse | shared password | DB-008 |
| CI ↔ cluster | SA token = cluster-admin | K8S-005 |
| Humans ↔ cluster | cert-based `clusterAdmin` | K8S-006 |
| Humans/CI ↔ Azure | SPs with Owner/Contributor + Crypto Officer | INF-001, IAM-001/006 |
| Humans ↔ GitHub | org without 2FA requirement | IAM-002 |
| Cloudflare ↔ origin | IP ranges only, plaintext | CF-001/002 |

## 5. Background jobs and queues

| Job | Trigger | Privilege | Findings |
|---|---|---|---|
| treasury-sweep CronJob (prod and **staging**) | schedule | treasury seed, payer keypair | K8S-001/002 |
| st-ai-summary-prewarm, st-ai-lab-cycle | schedule | shared secret | K8S-001 |
| clickhouse-workload-rollup | schedule | CH | hardened pod |
| indexer backfills (7d, candle 1m, pool, token card, creator sentinel) | boot/takeover; toggled by env | CH writer | drifted env (OBS-012) |
| interest/open-check/backfill wake-ups | **any unauthenticated candle request** | CH reads | INJ-007 |
| metadata enrichment + image prewarm | **any on-chain token create** | outbound HTTP | INJ-001/003 |
| chatwoot-backup, support-backup | schedule | storage account key | K8S-010 |
| ghcr-retention workflow | schedule | `packages: write` | SCM-015 |
| idl-canary | dispatch | ops runner | SCM-014 |

## 6. Third-party dependencies and providers

| Provider | Credential location | Blast radius | Findings |
|---|---|---|---|
| Helius (RPC, LaserStream, sender, DAS) | shared secret; **browser bundle** (FE-001); staging | credit burn, ingest outage | FE-001, API-006, K8S-002 |
| Privy | shared secret (app secret + authorization key); staging | sign for every delegated wallet | K8S-001/002, FE-006 |
| Jupiter / DFlow / Astralane / Jito | shared secret | trade routing | INJ-012 |
| Anthropic / Azure OpenAI / Fireworks / Firecrawl / X API | shared secret; chatwoot ns; staging | spend, data | K8S-001/010 |
| Supabase | DB URLs (postgres role); anon key (U) | all data | DB-003/004 |
| Cloudflare | token in GitHub repo secrets + laptop (2 older tokens) | DNS/WAF | IAM-001/005, CF-012 |
| Vercel | team token in fe repo secrets + laptop | prod frontend | SCM-003, IAM-005 |
| GitHub | org owner tokens; 2FA not required | code + deploy | IAM-002 |
| Azure | SPs with Owner/Contributor; SOPS Crypto Officer | everything | INF-001, IAM-001/006 |
| PostHog / Mixpanel | public tokens; replay unmasked | PII, captured secrets | FE-003/017 |
| Chatwoot / Discord / Telegram / Resend / SendGrid / Slack / Linear / GoDaddy | chatwoot ns secrets, ops repo secrets, laptop | support data, domain | K8S-010, IAM-005/006 |
| npm / crates.io / PyPI / Docker Hub / GHCR | lockfiles; tag-only base images | supply chain | SCM-005…011, K8S-012 |
