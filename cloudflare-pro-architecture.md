# Cloudflare Pro Architecture — Trenchers

**Status:** Investigation complete, no changes applied
**Date:** 2026-09-01
**Zone:** `trenchers.ai` (`9a9ae49d2a6507c93cfba49096cd35a4`), account `Admin@trenchers.ai's Account` (`046a9996ae75dd657a04cddab754db69`)
**Plan:** Pro Website — active, verified via API (`plan.legacy_id = pro`)
**Repos:** `solana-terminal` @ `dbadd4c7`, `trenchers_fe` @ `feat/rev51-drop-worker-coalescer`

Every claim carries an evidence tag. `UNKNOWN` means not verified — treat as an open question, not a fact.

---

## Executive Summary

The Pro upgrade delivered exactly the one thing it was bought for, and the investigation surfaced six problems that matter more than anything Cloudflare can configure.

### The Pro upgrade worked — measured

| Metric (Delhi, Airtel AS24560) | Free (2026-08-30) | Pro (2026-09-01) | Change |
|---|---|---|---|
| Serving colo | `SIN` (Singapore) | **`DEL` / `BOM`** | fixed |
| TCP connect | 104 ms | **6 ms** | −94% |
| TLS handshake | 222 ms | **60 ms** | −73% |
| TTFB `/health` | 690–1042 ms | **288 ms** | −58 to −72% |
| Anycast prefix | `104.21.x` / `172.67.218.x` | **`104.26.x` / `172.67.72.57`** | re-homed |

**Evidence — Runtime:** 8 samples/host, `cf-ray` suffix + `curl -w`. Free-plan baseline captured in-session 2026-08-30.
The zone moved onto anycast prefixes Airtel peers with in India. This is the whole reason to be on Pro, and it is delivered. Residual ~290 ms TTFB is the Frankfurt origin round-trip, which no Cloudflare plan removes.

### The six findings that outrank any Cloudflare setting

| # | Finding | Severity | Cloudflare can fix? |
|---|---|---|---|
| **F1** | **~1.45 M `504`s/day** across `pulse-production` (47.1%) + `api-production` (29.7%). Origin logs show only `200`s at 0–107 ms. Generated in the **CF→origin leg**. | 🔴 P0 | Diagnose yes, fix probably (see §Failure Modes) |
| **F2** | **Unauthenticated WebSocket firehose.** No token, no `Origin` check, no per-IP cap → **475 KB/s** guest stream. WS is **75% of all zone egress** (67 GB/day prod + 21 GB staging). | 🔴 P0 | Partially — handshake only |
| **F3** | **`ssl: flexible` forced on all 17 prod+staging hostnames** by a Configuration Rule. Every JWT, trade payload and WS frame crosses CF→Azure Germany **in cleartext**. | 🔴 P0 | Yes, but needs origin TLS first |
| **F4** | **Public OpenAPI spec + Swagger UI in production** (`/api/docs/openapi.json`, 109 KB, 94 paths, first entry `/admin/trading/pause`). Root cause: `ST__SERVER__ENVIRONMENT` never set. | 🔴 P0 | Yes (edge block), but one env var is the real fix |
| **F5** | **Helius API key `b4b818f4-…` publicly extractable** from the production bundle; `env.ts` inlines the *entire* `import.meta.env`, so every `VITE_*` var is published. | 🔴 P0 | No |
| **F6** | **Cache hit ratio 0.31%** over 14 days (3.9 GB cached of 1,223 GB). Backend sets `Cache-Control` on exactly one route. | 🟠 P1 | Yes — the biggest CF-addressable win |

### What Cloudflare Pro genuinely buys here

Origin lockdown (already working), the India routing fix (delivered), edge security headers via Transform Rules, a second rate-limit rule, managed WAF, Zone Lockdown for the exposed admin surfaces, and 10 Health Checks. **What it does not buy:** anything on the WS data path (Argo is explicitly WS-incompatible), origin latency, or the 504s' root cause.

---

## Current Architecture

Derived from the repo and verified against the live cluster.

```
                                    ┌──────────────────────────────┐
                                    │   Solana / Helius LaserStream │
                                    │   region: fra (Frankfurt)     │
                                    └──────────────┬───────────────┘
                                                   │ gRPC firehose
                                                   ▼
  AKS  franktrench-production  (Azure germanywestcentral)
  ┌──────────────────────────────────────────────────────────────────────────┐
  │  ns: trenchers                                                            │
  │                                                                            │
  │  st-indexerd  1 replica, Recreate, no HPA   dataarm8 (arm64)  6-7 CPU/26Gi │
  │    :8082 pulse HTTP    :8092 health    :50052 tee gRPC                     │
  │      │  writes                    │ publishes                              │
  │      ▼                            ▼                                        │
  │  ClickHouse (chpoole4, 512Gi + Azure Blob cold)      Redis (dataarm8, 1)   │
  │      ▲                            │ pub/sub                                │
  │      │                            ▼                                        │
  │  st-api  1 repl, HPA 1-3   apparm    st-ws-server  1 repl, HPA 1-3         │
  │    :8080 REST + /ws          :9090     :8081 WS + /health /ready /metrics  │
  │      │                       metrics                                       │
  │      ├──► st-ai      :8000 ClusterIP (Python FastAPI)                      │
  │      └──► st-botd    :8083 ClusterIP (bot engine, never internet-facing)   │
  └──────────────────────────────────────────────────────────────────────────┘
       │ st-api LB        │ st-ws-server LB     │ st-indexerd LB
       │ 4.182.3.94:80    │ 20.113.126.88:80    │ 4.182.101.29:80
       │ HTTP ONLY, locked to 15 Cloudflare IPv4 CIDRs
       ▼
  ┌──────────────────────────────────────────────────────────────────────────┐
  │  CLOUDFLARE  (Pro)   ssl: flexible ⚠  → CF↔origin is PLAINTEXT HTTP:80    │
  │  api-production / franktrench-api → st-api                                │
  │  pulse-production / franktrench-pulse → st-indexerd                        │
  │  ws-production / franktrench-ws → st-ws-server                             │
  └──────────────────────────────────────────────────────────────────────────┘
       ▲                                              ▲
       │ https / wss                                  │ NOT proxied (DNS-only)
       │                                     ┌────────┴──────────────┐
  ┌────┴────────────────────────┐            │  beta.trenchers.ai     │
  │  Browser (the app)          │───────────►│  Vercel bom1  React 19 │
  │                             │            │  + Vite/Rolldown SPA   │
  │  ALSO talks DIRECTLY to:    │            └───────────────────────┘
  │   • sender.helius-rpc.com   │  ← trade submission, bypasses CF by design
  │   • *.block-engine.jito.wtf │  ← 8 regions, browser-selected
  │   • auth.privy.io           │  ← every signature
  │   • ipfs.io / dweb.link     │
  │   • us.i.posthog.com        │
  └─────────────────────────────┘

  trenchers.ai (apex) = SEPARATE Next.js marketing site, DNS-only → Vercel
```

**Key structural facts**

- **`beta.trenchers.ai` is the production app** — the marketing site at `trenchers.ai` links to it 4×. It is **DNS-only**, so Cloudflare WAF/bot/rate-limit/Page-Shield cover **zero** app page views. **Evidence — Runtime:** `dig`, `server: Vercel`, no `cf-ray`; CTA extraction from apex HTML.
- **The apex is a different project entirely** — Next.js + Turbopack (`/_next/static/…`), not in `trenchers_fe`. **Evidence — Runtime:** live HTML.
- **No Ingress controller, no cert-manager, no TLS anywhere in-cluster.** Every public Service is a bare Azure LoadBalancer on **port 80 only**. **Evidence — Runtime:** `kubectl get svc -A`, `kubectl get ingress -A` → `No resources found`. **Repository:** `k8s/frankfurt/apps/services.yaml:52-54,101-103,146-148`.
- **Origin lockdown works for the three app LBs** (15 CF IPv4 CIDRs) but **four services are wide open to `0.0.0.0/0`**: `chatwoot-web`, `st-support-public`, `glitchtip-web`, `monitoring-grafana`. **Evidence — Runtime:** `loadBalancerSourceRanges` audit.
- **`sessionAffinity: ClientIP` on `st-ws-server` is decorative** — behind CF the source IP is a Cloudflare edge IP. Observed pod spread 6/6/2. **Repository:** `services.yaml:98`.

---

## Current Cloudflare Configuration

**Evidence — Runtime:** full API sweep, 2026-09-01.

### Zone settings

| Setting | Value | Assessment |
|---|---|---|
| `ssl` (zone default) | `full` | overridden per-host → see below |
| **Config Rule `set_config`** | **`ssl: flexible` on 17 hostnames** | 🔴 **F3** |
| `min_tls_version` / `tls_1_3` | `1.2` / `on` | good |
| `always_use_https` | `on` | good |
| `security_header` (HSTS) | **`enabled: false`, `max_age: 0`** | 🟠 not set at edge |
| `websockets` | `on` | required |
| `http3` / `brotli` / `early_hints` | `on` / `on` / `on` | good |
| `0rtt` | `off` | safe to enable — see §Latency |
| `security_level` | `medium` | leave |
| `cache_level` | `aggressive` | fine |
| `polish` / `mirage` / `webp` | `off`, now **`editable: true`** | Pro unlocked them |
| `hotlink_protection` | `off` | candidate |
| DNSSEC | **`pending`** — no DS at registry, no AD flag | 🟠 never actually activated |
| Universal cert | `trenchers.ai` + `*.trenchers.ai`, Let's Encrypt, 90 d, active | fine |
| Authenticated Origin Pulls | **0 configured** | see target architecture |

### Rules deployed

| Phase | Count | Contents |
|---|---|---|
| `http_request_firewall_custom` | **3 of 20** | block exploit paths; block empty UA (Telegram exception); managed-challenge unusual methods |
| `http_ratelimit` | **1 of 2** | 600 req/10 s per IP, `block`, shared across `api-production` + `franktrench-api` + `pulse-production` |
| `http_request_cache_settings` | **3 of 25** | `alpha`/`assets` (**dead host, 404**), `main`/`assets` (**dead host, 404**), `/img/` on pulse (**works — verified MISS→HIT**) |
| `http_config_settings` | 1 | the `ssl: flexible` override |
| `http_request_firewall_managed` | **entrypoint NOT DEPLOYED** | Cloudflare Managed, OWASP Core, Exposed Credentials all *available*, none *deployed* |
| Page Rules | 0 of 20 | unused |

**2 of 3 cache rules point at hostnames that return 404.** **Evidence — Runtime:** `curl main.trenchers.ai/assets/` → 404, `alpha` → 404.

### Traffic reality (14 days, GraphQL Analytics API)

| | Value |
|---|---|
| Requests | 20,136,825 (≈1.44 M/day) |
| Egress | 1,223 GB (≈87 GB/day, ≈2.6 TB/mo) |
| Served from cache | **3.9 GB — 0.31%** |
| Threats blocked | 19,437 |
| Daily uniques | 295 – 967 |
| Est. Azure egress cost | ≈**$210/mo** @ $0.08/GB |

### Per-host, 24 h

| Host | Requests | Egress | 5xx rate |
|---|---|---|---|
| `ws-production` | 933 (upgrades) | **67.2 GB** | 1.9% |
| `ws-dev` | 798 | **20.9 GB** | 0% |
| `pulse-production` | 1,773,280 | 14.7 GB | **47.1%** 🔴 |
| `ops.trenchers.ai` | 1,354,894 | 6.5 GB | 0.2% |
| `pulse-dev` | 1,086,010 | 6.5 GB | **42.6%** |
| `api-production` | 933,117 | 1.6 GB | **29.7%** |
| `api-dev` | 778,664 | 1.6 GB | **29.8%** |
| `assets.trenchers.ai` | 504 | ~0 | **922 of 1023 = 403** 🟠 |

**Two things jump out.** WebSocket is **75% of all egress from 1,731 connections**, and HTTP request volume is almost irrelevant to bandwidth. And `ops.trenchers.ai` burns 1.35 M requests/day (15.7 req/s sustained) — pure polling waste.

### API permission gaps

| Endpoint | Result | Consequence |
|---|---|---|
| `/zones/{z}/subscription`, `/available_plans` | Authentication error | cannot confirm billing state (plan object shows `price: 0` — **UNKNOWN** whether credits or coupon) |
| `firewall/access_rules`, `lockdowns`, `ua_rules` | Authentication error | IP Access Rules / Zone Lockdown / UA Blocking state **UNVERIFIED** |
| `workers/routes`, `snippets`, `load_balancers`, `healthchecks` | Authentication error | Worker/LB/Health-Check state **UNVERIFIED** — must check dashboard |
| `bot_management` | Authentication error | SBFM current state **UNVERIFIED** |
| `rulesets/phases/ddos_l7`, `http_response_headers_transform`, `http_request_origin`, `managed_headers` | not authorized | Transform/Origin/DDoS overrides **UNVERIFIED** |
| account-level `cfd_tunnel`, `access/apps`, `workers/scripts`, `r2/buckets` | Authentication error | Tunnels / Access / Workers / R2 **UNVERIFIED** |

**To close these:** mint a token with Zone→Zone WAF Edit, Zone→Config Rules Edit, Zone→Transform Rules Edit, Account→Workers Scripts Read, Account→Cloudflare Tunnel Read, Zone→Bot Management Read, Zone→Load Balancers Read, plus Billing Read.

The repo also contains `infra/cloudflare-worker/` targeting `edge.trenchers.ai` — **that hostname does not resolve**, and its cache allowlist references `/api/`-prefixed routes st-api does not serve. Treat as dead. **Repository:** `infra/cloudflare-worker/wrangler.toml:10-14`, `src/index.ts:20-28`.

---

## Cloudflare Pro Capability Matrix

**Evidence — Cloudflare:** all rows carry official doc URLs.

| Capability | Pro | Limit / caveat | Source |
|---|---|---|---|
| WAF custom rules | ✅ | **20**, **no regex** (Business+) | [waf/custom-rules](https://developers.cloudflare.com/waf/custom-rules/) |
| Cloudflare Managed Ruleset | ✅ | actions: block/log/challenge | [waf/managed-rules](https://developers.cloudflare.com/waf/managed-rules/) |
| OWASP Core Ruleset | ✅ | PL1–PL4; thresholds Low 60 / Med 40 / High 25 | [owasp-core-ruleset](https://developers.cloudflare.com/waf/managed-rules/reference/owasp-core-ruleset/concepts/) |
| Exposed Credentials Check | ✅ | Password Leaked + User-and-Password Leaked | [waf/detections](https://developers.cloudflare.com/waf/detections/) |
| **WAF attack score** | ❌ | Business/Ent only — no `cf.waf.score` rules | [waf/detections](https://developers.cloudflare.com/waf/detections/) |
| **`log` action** | ❌ | Enterprise only; use WAF exceptions + Security Analytics | [rules-language/actions](https://developers.cloudflare.com/ruleset-engine/rules-language/actions/) |
| Rate limiting rules | ✅ | **2 rules**, **IP-only** keying, period ≤60 s, timeout ≤1 h | [rate-limiting-rules](https://developers.cloudflare.com/waf/rate-limiting-rules/) |
| ↳ challenge actions | ✅ | **`mitigation_timeout` must be `0`** on Free/Pro/Business | [rate-limiting-rules/parameters](https://developers.cloudflare.com/waf/rate-limiting-rules/parameters/) |
| ↳ counters | per-datacenter | `cf.colo.id` is mandatory; up to seconds of lag | [request-rate](https://developers.cloudflare.com/waf/rate-limiting-rules/request-rate/) |
| Super Bot Fight Mode | ✅ | "Definitely automated" only; **"Likely automated" is Business+** | [bots/plans/pro](https://developers.cloudflare.com/bots/plans/pro/) |
| ↳ skippable | ✅ | custom rule → skip `http_request_sbfm` | [super-bot-fight-mode](https://developers.cloudflare.com/bots/get-started/super-bot-fight-mode/) |
| Transform Rules (response headers) | ✅ | **25 combined** across all transform types, no regex | [rules/transform](https://developers.cloudflare.com/rules/transform/) |
| Cache Rules | ✅ | **25** | [cache-rules](https://developers.cloudflare.com/cache/how-to/cache-rules/) |
| **Cache key customization** | ❌ | Enterprise only (query include/exclude, header, cookie) | [cache-keys](https://developers.cloudflare.com/cache/how-to/cache-keys/) |
| Smart Tiered Cache | ✅ | all plans | [tiered-cache](https://developers.cloudflare.com/cache/how-to/tiered-cache/) |
| Cache Reserve | ❌ | Smart Shield Advanced, not Free/Pro/Business | [smart-shield](https://developers.cloudflare.com/smart-shield/get-started/) |
| Snippets | ✅ | **25**, 5 ms CPU, 2 MB mem, 32 KB, 2 subrequests | [rules/snippets](https://developers.cloudflare.com/rules/snippets/) |
| Workers | ✅ (account-level) | Free 100 k req/day, Paid $5/mo | [workers/platform/pricing](https://developers.cloudflare.com/workers/platform/pricing/) |
| Zone Lockdown | ✅ | **3 rules** | [zone-lockdown](https://developers.cloudflare.com/waf/tools/zone-lockdown/) |
| IP Access Rules | ✅ | 50,000; **no country blocking** (Ent only) | [ip-access-rules](https://developers.cloudflare.com/waf/tools/ip-access-rules/) |
| User-Agent Blocking | ✅ | 50 rules | [user-agent-blocking](https://developers.cloudflare.com/waf/tools/user-agent-blocking/) |
| Health Checks (standalone) | ✅ | **10** | [health-checks](https://developers.cloudflare.com/health-checks/) |
| Authenticated Origin Pulls | ✅ | all plans; use *custom* cert, not Global | [authenticated-origin-pull](https://developers.cloudflare.com/ssl/origin-configuration/authenticated-origin-pull/) |
| Origin CA certificates | ✅ | free, all plans; **no expiry notifications** | [origin-ca](https://developers.cloudflare.com/ssl/origin-configuration/origin-ca/) |
| HSTS | ✅ | all plans | [hsts](https://developers.cloudflare.com/ssl/edge-certificates/additional-options/http-strict-transport-security/) |
| 0-RTT | ✅ | **GET/HEAD/OPTIONS only, never POST** | [0-rtt](https://developers.cloudflare.com/speed/optimization/protocol/0-rtt-connection-resumption/) |
| Polish / Mirage | ✅ | needs proxied origin | — |
| **Argo Smart Routing** | 💰 add-on | **NOT compatible with WebSockets**; optimizes CF→origin only. Pricing **UNKNOWN** in docs | [network/websockets](https://developers.cloudflare.com/network/websockets/) |
| **Load Balancing** | 💰 add-on | only **Off-Failover / Random** steering without Enterprise or Traffic Steering add-on | [steering-policies](https://developers.cloudflare.com/load-balancing/understand-basics/traffic-steering/steering-policies/standard-options/) |
| Security Analytics | ✅ | **7 d** retention, 7 d window | [security-analytics](https://developers.cloudflare.com/waf/analytics/security-analytics/) |
| Security Events | ✅ | **24 h**, **sampled** | [security-events](https://developers.cloudflare.com/waf/analytics/security-events/) |
| Cache Analytics | ✅ | 7 d | [cache-analytics](https://developers.cloudflare.com/cache/performance-review/cache-analytics/) |
| **Logpush / Logpull / Instant Logs** | ❌ | Enterprise (Instant Logs: Business+). Workaround: Workers Trace Events Logpush on Workers Paid | [logs/logpush](https://developers.cloudflare.com/logs/logpush/) |

### WAF execution order (authoritative)

`http_request_dynamic_redirect` → `http_request_sanitize` → `http_request_transform` → **`http_config_settings`** → `http_request_origin` → `ddos_l7` → **`http_request_firewall_custom`** → **`http_ratelimit`** → **`http_request_firewall_managed`** → **`http_request_sbfm`** → `http_request_late_transform` → **`http_request_cache_settings`** → `http_request_snippets`
**Source:** [phases-list](https://developers.cloudflare.com/ruleset-engine/reference/phases-list/). Custom rules run **before** rate limiting, managed rules and SBFM — so a single `skip` rule can exempt `/ws` from all three.

---

## Traffic Classification

| Class | Traffic | Through Cloudflare? | Rationale |
|---|---|---|---|
| **Static (app shell)** | `beta.trenchers.ai` JS/CSS, hashed `/assets/*` | **NO** today · **CONDITIONAL** target | Vercel already serves from `bom1` at 7 ms with correct `immutable` headers. Proxying adds a hop for marginal gain; the *reason* to proxy is WAF/bot/Page-Shield coverage, not speed. Decide deliberately. |
| **Static (vendored)** | 27 MB TradingView `charting_library/` | **NO** | Service-worker pinned client-side, content-fingerprinted cache. Already optimal. |
| **Cacheable API** | `/img/{mint}` | **YES** — working | Only correctly-cached route in the system. `MISS`→`HIT` verified. |
| **Cacheable API (untapped)** | `/pulse/new`, `/discover/*`, `/terminal/{mint}/candles\|snapshot\|status`, `/price/sol`, `/tokens/{mint}/metadata`, `/leaderboard/{period}` | **YES** — biggest win | Public, unauthenticated, RAM- or CH-backed. Zero `Cache-Control` today → 0.31% hit ratio. |
| **Dynamic API** | all `require_auth` routes, `/trade/*`, `/orders`, `/bots/*`, `/portfolio/*` | **YES**, never cached | Needs WAF + rate limiting; must be explicitly bypassed for cache. |
| **Auth** | `/auth/privy`, `/auth/refresh` | **YES** | Prime rate-limit + Exposed-Credentials target. |
| **Realtime** | `wss://ws-production/ws` | **YES** — keep | Handshake protection is the *only* enforcement point that exists. See §WebSocket. |
| **Trade execution** | browser → `sender.helius-rpc.com`, `*.block-engine.jito.wtf` (8 regions) | **NO — correct** | Adding a hop costs the trade race. Deliberate design. **Repository:** `src/lib/browser-rails.ts:146-179`. |
| **Auth provider** | browser → `auth.privy.io` | **NO** | Third-party TEE. |
| **Internal** | indexer→Redis→WS, st-api→st-ai, tee gRPC | **NO** | Cluster DNS. Correct. |
| **Ops/observability** | `grafana`, `glitchtip`, `chatwoot`, `st-support` | **YES** but origins **open to `0.0.0.0/0`** | 🟠 lockdown gap. |

---

## Security Architecture

### Layered model (real Cloudflare order)

```
Internet
   │
   ├─ DDoS L7 (managed, automatic)                    ddos_l7
   │
   ├─ WAF custom rules  (20 avail, 3 used)            http_request_firewall_custom
   │    └─ can SKIP the three phases below
   │
   ├─ Rate limiting     (2 avail, 1 used)             http_ratelimit
   │
   ├─ Managed WAF       (avail, NOT DEPLOYED)         http_request_firewall_managed
   │
   ├─ Super Bot Fight Mode (state UNVERIFIED)         http_request_sbfm
   │
   ├─ Transform Rules → security headers              http_response_headers_transform
   │
   ├─ Cache Rules       (25 avail, 3 used, 2 dead)    http_request_cache_settings
   │
   ▼
Origin — HTTP:80, locked to 15 CF CIDRs (3 of 7 public services)
```

### Threat model

| Threat | Today | Mitigation |
|---|---|---|
| **Anonymous WS firehose** (F2) | ✅ **live and exploitable** | Origin allow-list at edge + server-side `Origin` check + handshake rate limit |
| **Origin bypass** | ✅ mitigated for 3 app LBs; ❌ 4 services open | `loadBalancerSourceRanges` on the remaining 4 |
| **CF→origin interception** (F3) | ✅ **live** — plaintext | Origin CA cert + Full (Strict) + Authenticated Origin Pulls |
| **API surface disclosure** (F4) | ✅ **live** — 94 paths published | `ST__SERVER__ENVIRONMENT=production` + edge block |
| **Prometheus registry disclosure** | ✅ **live** on `ws-production/metrics` (95 series, incl. `ws_bus_messages_total`) | Move to internal listener; edge block as stopgap |
| **Indexer telemetry disclosure** | ✅ **live** — `/healthz` 200, `/backfill/status` 200 | Edge block |
| **Indexer mutation endpoint** | `/admin/recompute` reachable (405 on GET); fails closed (token unset); **non-constant-time compare** | Zone Lockdown + constant-time compare |
| **Credential stuffing** | unprotected | Exposed Credentials Check + auth rate limit |
| **Scraping public market data** | unprotected | SBFM definitely-automated + rate limit |
| **Key extraction from bundle** (F5) | ✅ **live** | Rotate + stop inlining env |
| **Wallet-drainer via 3rd-party script** | not monitorable | Page Shield is Business+; CSP enforce is the Pro-tier answer |

### The base58 / base64 WAF false-positive surface 🔴

Enabling OWASP CRS naively **will block real trades**. Affected:

- **Path params (base58 mint/address):** all `/terminal/{mint}/*`, `/pulse/token/{mint}`, `/img/{mint}`, `/tokens/{mint}/*`, `/wallets/{addr}/*`, `/bots/{id}/positions/{mint}/{close,buy,hold,write-off}`, `/watchlist/{mint}`
- **Query params:** `?wallet=` on all 8 `/portfolio/*`, `?mint=` on `/trades`, `?q=` on `/search`, `?mints=` on `/admin/recompute`
- **Base64 in body:** `POST /solana/submit` (signed tx), `POST /trade/swap/complete`, `POST /solana/rpc`
- **Batch bodies:** `POST /wallets/sol-balances` and `/wallets/last-active` accept **up to 1000 base58 addresses**
- **JWT in query string:** `GET /ws?token=<JWT>` — dot-separated base64url, long enough to hit request-line rules, and it lands in every access log

**Evidence — Repository:** `crates/st-api/src/router.rs` (route table), `crates/st-indexer/src/http_server.rs:2827-2838`, `crates/st-ws-server/src/ws_route.rs:120`.
**Mitigation:** deploy Cloudflare Managed Ruleset first; add OWASP at **PL1 / threshold Low (60)**; write a `skip` custom rule for the trade + terminal paths *before* enabling; validate with Security Analytics (no `log` action on Pro).

---

## WAF Architecture

**Design principle:** custom rules run first and can skip everything below, so use them as the exemption layer for realtime and trading paths, then let managed rules cover the rest.

Rule budget: 20 custom (3 used → 17 free).

| # | Purpose | Expression (no regex — Pro constraint) | Action |
|---|---|---|---|
| **C1** | Exempt `/ws` from SBFM + managed rules (prevents `websocket: bad handshake`) | `http.host in {"ws-production.trenchers.ai" "franktrench-ws.trenchers.ai"} and starts_with(http.request.uri.path, "/ws")` | `skip` → phases `http_request_sbfm`, `http_request_firewall_managed` |
| **C2** | Exempt trade + submit paths from managed rules (base64 bodies) | `http.host eq "api-production.trenchers.ai" and (starts_with(http.request.uri.path, "/trade/") or starts_with(http.request.uri.path, "/solana/"))` | `skip` → `http_request_firewall_managed` |
| **C3** | Exempt terminal reads from managed rules (base58 paths) | `http.host in {"pulse-production.trenchers.ai" "franktrench-pulse.trenchers.ai"} and (starts_with(http.request.uri.path, "/terminal/") or starts_with(http.request.uri.path, "/pulse/") or starts_with(http.request.uri.path, "/img/"))` | `skip` → `http_request_firewall_managed` |
| **C4** 🔴 | Block public API-docs disclosure (**F4** stopgap) | `starts_with(http.request.uri.path, "/api/docs") or starts_with(http.request.uri.path, "/api/swagger")` | `block` |
| **C5** 🔴 | Block exposed metrics / ops telemetry | `(http.host in {"ws-production.trenchers.ai" "franktrench-ws.trenchers.ai"} and http.request.uri.path eq "/metrics") or (http.host in {"pulse-production.trenchers.ai" "franktrench-pulse.trenchers.ai"} and http.request.uri.path in {"/healthz" "/backfill/status"})` | `block` |
| **C6** 🔴 | Block `/internal/*` and indexer `/admin/*` from the internet | `starts_with(http.request.uri.path, "/internal/") or (http.host in {"pulse-production.trenchers.ai"} and starts_with(http.request.uri.path, "/admin/"))` | `block` |
| **C7** | WS origin allow-list (**F2** edge half) | `http.host in {"ws-production.trenchers.ai" "franktrench-ws.trenchers.ai"} and starts_with(http.request.uri.path, "/ws") and not (any(http.request.headers["origin"][*] in {"https://beta.trenchers.ai" "https://prod.trenchers.ai" "https://dev.trenchers.ai"}))` | `managed_challenge` → `block` after soak |
| **C8** | Keep existing 3 rules | — | — |

⚠️ **C6 caveat:** `/internal/ai/*` is called by `st-ai` **in-cluster** via `http://st-api` — that traffic never traverses Cloudflare, so blocking at the edge is safe. **Verify** before enabling: **Repository:** `k8s/frankfurt/apps/st-ai.yaml:96-100` (`ST_API_INTERNAL_URL=http://st-api`).
⚠️ **C7 caveat:** non-browser WS clients send no `Origin`. Confirm nothing legitimate (ops box, monitoring) opens a WS before moving from challenge to block.

### Managed rulesets — rollout

1. **Cloudflare Managed Ruleset** — deploy at default. Lower false-positive risk than OWASP.
2. **Exposed Credentials Check** — deploy; low risk, high value for a Privy-auth trading platform.
3. **OWASP Core** — deploy **last**, PL1, threshold **Low (60)**, *after* C1–C3 are live. Watch Security Analytics 72 h before tightening.

---

## Rate Limiting Architecture

**Hard constraint: 2 rules on Pro, IP-only keying, ≤60 s period, per-datacenter counters.**

Current single rule shares one 600 req/10 s budget across three hostnames — the exact configuration that produced the pulse 429/CORS incident (`lib/pulse-backoff.ts:5-8` documents it).

### Sizing evidence

- Platform-wide origin load: **9.2 req/s** (GET 8.08, POST 1.12) — **Runtime:** Prometheus
- Edge: 1.44 M req/day ≈ 16.7 req/s across all hosts
- Daily uniques: 295–967
- One open terminal tab steady-state: ~15–25 req/min sustained, bursts to ~60 on terminal open
- ⚠️ **Four FE pollers have no hidden-tab gate** (`use-wallets.ts:237`, `use-launchpad-filtered-feed.ts:188`, `backfill-status-panel.tsx:170`, `trenchers-datafeed.ts:3220`) — background tabs keep hitting the origin
- ⚠️ **`API_BASE_URL` has no 429 backoff** — only pulse does

### Proposed 2-rule split

| # | Scope | Threshold | Action | Rationale |
|---|---|---|---|---|
| **R1** | `http.host in {"pulse-production.trenchers.ai" "franktrench-pulse.trenchers.ai"}` | **900 / 60 s** per IP | `block`, `mitigation_timeout: 60` | Pulse is the chatty one (1.77 M req/day). 15 req/s per IP is ~10× a heavy tab; NAT-safe at office scale. |
| **R2** | `http.host in {"api-production.trenchers.ai" "franktrench-api.trenchers.ai"}` | **300 / 60 s** per IP | `block`, `mitigation_timeout: 60` | 5 req/s per IP. Whole platform does 9.2 req/s. |

**What this costs:** no dedicated auth-endpoint limit (would need a 3rd rule = Business). st-api already has a per-IP throttle on `/auth/privy` and `/auth/refresh` — **Repository:** `crates/st-api/src/routes/auth.rs`. Accept that as the auth control on Pro.

**Do NOT rate-limit `/ws`** in R1/R2 — the WS host is separate, and a dedicated WS limit would need a 3rd rule (Business+). Use custom rule **C7** instead: custom rules have their own budget (20, 3 used) and do **not** consume the 2-rule rate-limit cap.

⚠️ **Per-datacenter counters:** thresholds are per-colo, so a user hitting DEL and BOM has two independent budgets. Size generously.
⚠️ **If you switch to a challenge action, `mitigation_timeout` MUST be `0`** on Pro. **Source:** [parameters](https://developers.cloudflare.com/waf/rate-limiting-rules/parameters/).

**Prerequisite:** fix the four ungated pollers and add a 429 gate on `API_BASE_URL` **before** enabling R2, or background tabs will trip it.

---

## Bot Protection

**Pro gives "Definitely automated" only.** "Likely automated" is Business+.

🚨 **Cloudflare explicitly documents that SBFM breaks WebSocket handshakes** (`websocket: bad handshake`). **Source:** [super-bot-fight-mode](https://developers.cloudflare.com/bots/get-started/super-bot-fight-mode/).

### Safe rollout

1. **First** deploy custom rule **C1** (skip `http_request_sbfm` for `/ws`).
2. Enumerate and allow-list legitimate automation **before** enabling: the ops box (`43.205.159.122`), Azure LB health probe (`168.63.129.16`), Prometheus/blackbox, the Telegram integration (already has a UA exception), GlitchTip/Chatwoot webhooks, uptime monitors.
3. Enable **Definitely automated → Managed Challenge** (not Block) for 72 h. Watch Security Analytics.
4. Only then consider Block.
5. **Leave JavaScript Detections OFF** — Cloudflare documents *"You must not run this field on websocket endpoints."*
6. Static-resource protection: irrelevant — the app isn't proxied.

**Current SBFM state: UNVERIFIED** (token lacks Bot Management scope). Check the dashboard first.

---

## DDoS Protection

Automatic and unmetered on all plans; `ddos_l7` managed ruleset is deployed. Overrides need a token scope I lack — **UNVERIFIED**.

The realistic DDoS exposure is **not** volumetric — it is **F2**: an attacker opening WebSocket connections. Each costs **475 KB/s** of egress and server fanout, with no auth, no `Origin` check and no connection cap.

| Anonymous conns | Egress/day | Est. Azure cost/mo |
|---|---|---|
| 1 | 33 GiB | $79 |
| 10 | 328 GiB | $788 |
| 100 | 3.28 TiB | $7,882 |

**Evidence — Benchmark:** 40 s measured session, 8,467 frames, 16.3 MB → 211.6 msg/s, 398.6 KiB/s. Independently reproduced by a second investigation at 268.7 f/s / 475 KB/s.
**Mitigating factor:** guest sessions are reaped at ~95 s (`4001 session_expired`) — **Benchmark:** measured close at t=95.2 s. Trivially defeated by reconnecting.
**Note:** real users cost far less (48.9 KB/s) because they negotiate `msgpack+deflate` and viewport scoping. The *default* guest path is the expensive one.

---

## Origin Protection

### Current state

| Service | Public IP | Port | Locked? |
|---|---|---|---|
| `trenchers/st-api` | 4.182.3.94 | 80 | ✅ 15 CF CIDRs |
| `trenchers/st-ws-server` | 20.113.126.88 | 80 | ✅ |
| `trenchers/st-indexerd` | 4.182.101.29 | 80 | ✅ |
| `staging/st-api`, `st-indexerd`, `st-ws-server` | 20.170.70.19, 4.182.168.161, 20.79.94.251 | 80 | ✅ |
| **`chatwoot/chatwoot-web`** | 20.79.125.62 | 80 | 🔴 **0.0.0.0/0** |
| **`chatwoot/st-support-public`** | 9.141.151.255 | 80 | 🔴 **0.0.0.0/0** |
| **`monitoring/glitchtip-web`** | 20.113.8.92 | 80 | 🔴 **0.0.0.0/0** |
| **`monitoring/monitoring-grafana`** | 9.141.1.24 | 80 | 🔴 **0.0.0.0/0** |

Chatwoot holds **customer support conversations (PII)**; GlitchTip holds **stack traces**; Grafana holds **infrastructure metrics**. All reachable by raw IP on plaintext HTTP, bypassing every Cloudflare control.

**Evidence — Runtime:** `kubectl get svc -A -o json`, `loadBalancerSourceRanges` audit. **Confirmed** the three app LBs reject my IP (ports filtered).

### Target

```
Internet ──► Cloudflare ──► [Origin CA cert, TLS] ──► Azure LB :443 ──► pods
                              + Authenticated Origin Pulls (custom cert)
                              + loadBalancerSourceRanges = CF CIDRs (ALL services)
```

Three ordered steps:
1. `loadBalancerSourceRanges` on the four open services (regenerate with `scripts/gen-cf-source-ranges.sh`).
2. Terminate TLS at origin — free Cloudflare Origin CA cert. **This requires new infrastructure**: an ingress controller (none exists) or a TLS listener per service.
3. Then `ssl: full_strict` + Authenticated Origin Pulls with a **custom** cert (the Global cert only proves "some Cloudflare account").

**Alternative worth evaluating: Cloudflare Tunnel.** Removes public IPs entirely, encrypts CF↔origin, needs no ingress controller or cert rotation, free on Pro. Cost: a `cloudflared` deployment in-cluster and a new failure domain. ⚠️ Cloudflare's SBFM doc warns tunnels break if "Definitely Automated" isn't set to Allow.

---

## TLS / DNS

### 🔴 F3 — Flexible SSL on all production hostnames

```json
{ "action": "set_config",
  "action_parameters": { "ssl": "flexible" },
  "expression": "(http.host in {\"ops\" \"api-staging\" \"ws-staging\" \"pulse-staging\" \"api-dev\" \"ws-dev\" \"pulse-dev\" \"api-production\" \"ws-production\" \"pulse-production\" \"franktrench-api\" \"franktrench-ws\" \"franktrench-pulse\" \"grafana\" \"glitchtip\" \"chatwoot\" \"freescout\"} ...)",
  "enabled": true, "version": "7", "last_updated": "2026-08-05T15:01:27Z" }
```

Flexible means **CF→origin is plain HTTP**. Every bearer JWT, every `POST /trade/swap`, every `POST /solana/submit` with a signed transaction, and every WS frame crosses the public internet from Cloudflare's edge to Azure Germany unencrypted.

**This was a deliberate workaround, not an accident** — origins genuinely have no TLS. **Repository:** `k8s/frankfurt/docs/cloudflare-dns.md:22-45` documents both the reason and the intended fix.

🔴 **Do not simply flip to Full (Strict) — it will take production down instantly.** Order: origin TLS first, then the SSL mode, then delete the Config Rule.

### Other

| Item | State | Action |
|---|---|---|
| **DNSSEC** | `pending` — no DS at registry, no AD flag from `1.1.1.1` | Publish the DS record. Believed enabled; **it is not**. |
| HSTS at edge | disabled | Enable `max-age` 6 mo, no preload initially. Note the app already sends `max-age=63072000; includeSubDomains; preload` from Vercel — the *proxied API hosts* are the gap. |
| Universal cert | active, LE, 90 d, covers apex + `*.trenchers.ai` | fine |
| `assets.trenchers.ai` | **922/1023 requests = 403**; referenced nowhere in the FE | Delete the record or fix the R2 binding |
| Dead hostnames | `main`, `alpha` → 404 but carry 2 cache rules; `ws.trenchers.ai` NXDOMAIN but named in repo + CI | Clean up records, rules, and docs |

---

## CDN / Cache Architecture

**Baseline: 0.31% hit ratio, 3.9 GB of 1,223 GB over 14 days.** Root cause is unambiguous: **the backend sets `Cache-Control` on exactly one route family** (`/img/{mint}`) — everything else ships bare, and Cloudflare does not cache JSON by default. **Repository:** `crates/st-indexer/src/http_server.rs:1598-1608`. **Evidence — Cloudflare:** [default-cache-behavior](https://developers.cloudflare.com/cache/concepts/default-cache-behavior/) — *"The Cloudflare CDN does not cache HTML or JSON by default."*

### Classification

| Tier | Routes | Edge TTL | Browser TTL | Cache rule |
|---|---|---|---|---|
| **NEVER** | every `require_auth` route, `/trade/*`, `/orders*`, `/bots/*`, `/portfolio/*`, `/wallets/export`, `/auth/*`, `/admin/*`, `/internal/*`, `/ai/*` | — | — | **explicit Bypass rule** |
| **SHORT (5–15 s)** | `/pulse/new`, `/pulse/final_stretch`, `/pulse/migrated`, `/discover/*`, `/terminal/{mint}/snapshot`, `/terminal/{mint}/trades`, `/price/sol` | 5–10 s | 0 | override origin |
| **MEDIUM (60 s)** | `/terminal/{mint}/candles`, `/terminal/{mint}/status`, `/terminal/{mint}/holders`, `/terminal/{mint}/top-traders`, `/pulse/token/{mint}`, `/leaderboard/{period}` | 30–60 s | 0 | override origin |
| **LONG (1 h)** | `/tokens/{mint}/metadata`, `/tokens/{mint}/onchain-metadata`, `/terminal/{mint}/dev-tokens` | 3600 s | 300 s | override origin |
| **IMMUTABLE** | `/img/{mint}` | already `604800, immutable` | same | ✅ working |

Even 5 s of edge TTL on `/pulse/new` is meaningful: the FE polls it every 2 s per tab, and request collapsing already dedupes concurrent misses per colo.

### 🔴 Cache safety rules — non-negotiable

A cache bug that serves one user's portfolio to another is unacceptable. Cloudflare's documented behaviour:

- **Origin Cache Control is ON by default for Pro.** With it on: a response carrying an `Authorization` header is cached **only** if `must-revalidate`, `public`, or `s-maxage` is present; a response with `Set-Cookie` is **not** cached. **Source:** [cache-control](https://developers.cloudflare.com/cache/concepts/cache-control/).
- 🚨 **The footgun:** a "Cache Everything" rule **with an explicit Edge TTL** *strips* `Set-Cookie` and caches the asset. **Never** set an explicit Edge TTL on a rule that could match an authenticated path. **Source:** [cache-behavior](https://developers.cloudflare.com/cache/concepts/cache-behavior/) case 3.
- **Cache key customization is Enterprise-only** — you cannot key by header or cookie on Pro. Therefore: **only cache routes that are unauthenticated for every caller.** All SHORT/MEDIUM/LONG routes above are on `pulse-production`, which has no auth middleware at all (**Repository:** `crates/st-indexer/src/http_server.rs` — `CorsLayer::permissive()`, no auth layer).
- **Never place a cache rule on `api-production`** except an explicit Bypass. It serves authenticated JSON on the same hostname as public JSON, and without cache-key control you cannot separate them safely.

### Defence in depth

1. Backend sends `Cache-Control: private, no-store` on every authenticated response (code change).
2. Cache Rule **Bypass** on `api-production` for `/portfolio/*`, `/bots/*`, `/orders*`, `/trade/*`, `/me*`, `/wallets*`, `/admin/*`, `/internal/*`, `/auth/*`.
3. Cache Rules with explicit Edge TTL **only** on `pulse-production` public paths.
4. Enable **Smart Tiered Cache** (free on Pro) — fewer origin fetches per asset.

### Cleanup
Delete the two cache rules targeting `main`/`alpha` (both 404).

---

## Frontend Performance

**Stack:** React 19.2.5, Vite 8 + **Rolldown**, Tailwind 4, 285 chunks, content-hashed, `sourcemap: hidden`. Deployed to Vercel; served from `bom1`. **Not behind Cloudflare.**

**Already correct — do not change:**
- `/assets/*` → `public, max-age=31536000, immutable`; non-hashed paths (`/charting_library/*`, `/tradingview/*`, `/sw-chart-cache.js`, `/manifest.webmanifest`) explicitly excluded
- Content-fingerprinted service-worker cache for the 27 MB TradingView bundle
- Full security header set: HSTS, `nosniff`, `X-Frame-Options: SAMEORIGIN`, Referrer-Policy, Permissions-Policy (incl. `usb/hid/serial=(self)` for Ledger), COOP

**Gaps:**

| Issue | Detail |
|---|---|
| **CSP is Report-Only** | No enforcing CSP header at all. `docs/security-headers.md` has a 5-step flip procedure. Dead sources to drop first: `api.dicebear.com`, `jup.ag` in `connect-src`. |
| **`vercel.json` ⇄ `public/_headers` drift** | `_headers` is missing `api-js.mixpanel.com` (connect-src) and `chatwoot.trenchers.ai` (script-src + frame-src). Harmless today; breaks support chat + Mixpanel if anyone flips to CF Pages. |
| **Marketing site has almost no headers** | `trenchers.ai` (separate Next.js project) ships only HSTS — no CSP, no XFO, no `nosniff`. |
| **PostHog session replay unsampled + unmasked** | `disable_session_recording: false`, `maskAllInputs: false` on a wallet-signing app. Deliberate decision needed. |
| **Docs name the wrong host** | `DEPLOYMENT.md` says Cloudflare Pages / `app.trenchers.ai`; reality is Vercel / `beta.trenchers.ai`. |

🔴 **Edge frame-protection constraint:** TradingView loads `/charting_library/sameorigin.html` in a **same-origin iframe** (`enabled_features: ["iframe_loading_same_origin"]`). A Transform Rule adding `X-Frame-Options: DENY` or `frame-ancestors 'none'` **breaks the chart for every user** — this already caused an outage. Any edge header must be `SAMEORIGIN`/`'self'`, and must **replace** rather than append (browsers treat conflicting XFO as DENY).

**Good news:** the "4–5 GB per-mint cache leak" in `FRONTEND-WEIGHT-AUDIT.md` is **fixed** — a `BoundedMap` primitive plus subscriber-aware TTL sweeps landed across 11+ sites. That doc is stale. Residual unbounded collections are small: `use-wallet-scan.ts:130`, `global-bot-events.tsx:297`, `terminal-first-paint-span.ts:338`, `portfolio-refetch.ts:176`.

---

## API Performance

**Origin health:** p95 **0.676 s**, p99 **1.611 s**, 9.2 req/s. **Evidence — Runtime:** Prometheus `http_request_duration_seconds_bucket`.

A p95 of 676 ms at the origin is the dominant latency term for an Indian user — larger than the ~290 ms network round-trip. **Cloudflare cannot fix this.** The st-api router already splits a money semaphore (`ConcurrencyLimitLayer(10)`) from a read pool (20) specifically because `/portfolio/history`, `/tax/trades` and `/trackers/{id}/scan` are slow ClickHouse reads. **Repository:** `crates/st-api/src/router.rs:655-677`.

### Endpoint policy (abridged — full inventory in Appendix)

| Class | Example | Auth | Cache | Rate limit | WAF |
|---|---|---|---|---|---|
| Public market read | `/pulse/new`, `/discover/*` | none | **SHORT** | R1 | managed (skip OWASP) |
| Public token read | `/terminal/{mint}/*` | none | **MEDIUM** | R1 | managed (skip OWASP) |
| Image | `/img/{mint}` | none | **IMMUTABLE ✅** | R1 | managed |
| Auth | `/auth/privy`, `/auth/refresh` | none | never | R2 + app throttle | managed + Exposed Creds |
| User read | `/portfolio/*`, `/bots/*` | JWT | **BYPASS** | R2 | managed |
| **Money** | `/trade/swap`, `/orders`, `/solana/submit` | JWT | **BYPASS** | R2 | **skip managed (C2)** |
| Private key | `/wallets/export` | JWT + 3/hr | never | R2 | managed |
| Admin | `/admin/*` | JWT + allowlist | never | R2 | managed |
| Ops-token | `/admin/whitelist`, `/admin/users` | `X-Ops-Token` | never | R2 | **Zone Lockdown to ops IP** |
| Internal | `/internal/*` (21 routes, 5 move money) | shared header | never | — | **block at edge (C6)** |
| Docs | `/api/swagger`, `/api/docs/*` | none 🔴 | — | — | **block (C4)** |

---

## WebSocket Architecture

### Verdict: keep it on Cloudflare. Nothing in the code fights the proxy.

| Timer | Value | Source |
|---|---|---|
| Server app-level ping | **30 s** | `manager.rs:3284`; **measured 30.00 s through CF** |
| FE stale watchdog | 45 s | `ws.ts:847` |
| Server pong reap | 90 s → close `4001` | `manager.rs:1183`; **measured close at 95.2 s** |
| Azure LB TCP idle | **1800 s (30 min)** | `services.yaml:66-68`, set 2026-08-22 |
| Cloudflare WS idle | **UNKNOWN — not documented** | see below |

🔬 **On the "~100 s Cloudflare idle timeout":** it is **not in Cloudflare's documentation**. The docs say only *"Cloudflare will close a WebSocket connection when no data is transmitted in either direction for a period of time"* with no number. The nearby documented figures (400 s client-side HTTP idle, 125 s proxy read timeout) are for HTTP. **Source:** [network/websockets](https://developers.cloudflare.com/network/websockets/), [connection-limits](https://developers.cloudflare.com/fundamentals/reference/connection-limits/).

**Empirically it does not matter:** the socket is never idle. Even a session scoped down as far as the protocol allows still receives 22.2 frames/s with a **0.9 s maximum inter-frame gap**. My own 200 s test never idled — it was closed at 95.2 s by the **server's** guest-session reaper, not by Cloudflare. The 30 s ping clears any plausible idle window regardless.

### What the WAF can and cannot do here

**Source:** [network/websockets](https://developers.cloudflare.com/network/websockets/) — *"The initial HTTP 101 request is subject to WAF managed rules, custom rules, rate limiting rules… once a connection has been established, the WAF does not perform any further inspections."*

So Cloudflare can gate **who opens** a socket, never **what flows through it**. Message-rate abuse must be handled at the origin.

Auth is validated **before** upgrade (`ws_route.rs:120-142`), so path-based edge rules are meaningful. But the server **downgrades to guest instead of rejecting** — a bad token still upgrades. st-api's `/ws` does hard-reject with 401; the two tiers disagree.

### 🔴 F2 in detail

`grep -rn "origin" crates/st-ws-server/src` → **one unrelated comment**. There is no `Origin` check, no per-IP cap, no per-user cap, no global session cap, no handshake rate limit, and no inbound message-size cap on `/ws` (`/pulse` has all of these). WebSockets are exempt from same-origin policy, so **any page on the internet can stream the full guest firehose** — which I did, from a shell, with no credentials.

### Fix stack (edge + origin, both needed)

| Layer | Change | Effect |
|---|---|---|
| **Edge (CF)** | Custom rule **C7**: challenge/block `/ws` upgrades whose `Origin` isn't ours | Stops casual/browser-based abuse |
| **Edge (CF)** | Custom rule **C1**: skip SBFM + managed for `/ws` | Prevents `websocket: bad handshake` |
| **Origin** | `Origin` allow-list on the upgrade handler | Real fix — edge rules are bypassable by any non-browser client that forges `Origin` |
| **Origin** | Per-IP connection cap + handshake rate limit | Real fix for the cost bomb |
| **Origin** | Require auth for the firehose, or scope guest subscriptions | Removes the 475 KB/s anonymous default |
| **Origin** | Inbound message-size cap (`/pulse` has 4096; `/ws` has none — tungstenite defaults 64 MiB) | Closes a memory-amplification vector |

### Other WS findings

- 🟠 **Expired-JWT reconnect loop is live.** The server sends an `auth_expired` error frame; the FE dispatcher branches on five tags and **has no `error` branch**, so it is silently dropped — *and* receiving it refreshes `lastMessageAt`, satisfying the very watchdog meant to catch a dead session. `reconnectAttempts` resets in `onopen`, so an accept-then-close pattern pins the backoff ladder at ~1.5 s forever. **176 expired-token upgrades / 24 h = 16.5% of token-bearing upgrades**; 329 `session_expired` reaps. Invisible at 0.85 connects/min; self-amplifying at 100×.
- ✅ Reconnect backoff **is** jittered (1.5 s → 15 s, ×[0.7,1.3]) — not a tight loop.
- ✅ Client-side backpressure is sound: bounded 256-slot mpsc, keep-latest conflation, 0 slow-consumer kicks in 24 h.
- 🟠 Redis pub/sub uses `get_async_pubsub()` → `unbounded_channel()` — **the same pattern that OOM-killed st-api ~3×/day**. Low risk here (pure in-memory fanout drains faster than 3,060 msg/s ingest) but present on a 1 Gi pod.
- ✅ **No permessage-deflate** — deliberate. App-level raw DEFLATE over msgpack, compressed **once** per broadcast and shared as `Arc`. Strictly better than per-connection compression at this fanout. Cloudflare adds nothing.
- 🟠 `WS_BOT_PER_USER` + `BOTS_PER_USER_CHANNELS` are **built and OFF in prod** — would remove **88% of per-pod Redis ingest**. Prod carries none of the `WS_*` keys; staging has all six.

---

## Realtime Latency

```
Solana event
   │  Helius LaserStream (fra)          ← same region as origin, correct
   ▼
st-indexerd  ingest_lag_ms ≈ 976-1219   ← measured, dominant term
   │  Redis pub/sub
   ▼
st-ws-server  fanout, 3,060 msg/s/pod
   │  WS frame (msgpack+deflate)
   ▼
Cloudflare edge (DEL/BOM)  ~6 ms from Delhi
   ▼
Browser
```

**Cloudflare contributes ~6 ms of a ~1,000 ms+ pipeline.** The dominant term is `ingest_lag_ms ≈ 1.0–1.2 s` inside the indexer. **Evidence — Runtime:** `ingest health` log lines.

Do not credit Cloudflare with realtime improvements. The Pro upgrade improved **connection setup** (94% faster TCP, 73% faster TLS), which matters for page load and reconnects, not for steady-state frame delivery.

---

## Workers Evaluation

**Recommendation: do not deploy a Worker.** The existing `infra/cloudflare-worker/` is dead and should be deleted.

| Candidate use | Verdict |
|---|---|
| Edge JWT validation | ❌ Origin validates in `require_auth` and re-checks the user row per request. A Worker would duplicate logic, add a failure domain, and cannot see the DB. |
| Cache-key normalization | ❌ Cache-key customization is Enterprise-only; a Worker using the Cache API could emulate it but adds latency to the hottest read path. |
| Security headers | ❌ Transform Rules do this natively on Pro. |
| API routing | ❌ One hostname per service already. |
| **Edge logging** | ⚠️ **The one real case.** Logpush is Enterprise-only, but *Workers Trace Events Logpush* works on Workers Paid ($5/mo). If losing 24 h sampled security events is unacceptable, this is the only first-party path. Revisit after Phase 2. |

**Snippets** (25 available on Pro, 5 ms CPU) are a lighter option if a small header/redirect tweak is ever needed. Not required today.

---

## Argo Evaluation

**Recommendation: DO NOT BUY.**

🚨 **"Argo is not compatible with WebSockets."** **Source:** [network/websockets](https://developers.cloudflare.com/network/websockets/).

WebSocket is **75% of zone egress** and the entire realtime experience. Argo would optimize the CF→origin leg for HTTP only — and HTTP is 1.6 GB/day on `api-production` against 67 GB/day on WS. Argo also optimizes only CF→origin, not eyeball→edge; the eyeball leg is already fixed by the Pro re-homing.

Pricing is **UNKNOWN** — not published on developers.cloudflare.com or cloudflare.com (the widely-quoted "$5 + $0.10/GB" appears only in forums). Argo is now packaged as *Smart Shield + Argo*.

**Buy instead (free):** Smart Tiered Cache, included in the base package and available on Pro.

---

## Load Balancing Evaluation

**Recommendation: not now.**

There is exactly **one origin per service** (1 replica of `st-indexerd`, HPA 1–3 for st-api/st-ws). Load Balancing needs ≥2 pools to add value.

More decisively: **only "Off-Failover" and "Random" steering are available** without Enterprise or a paid Traffic Steering add-on. Dynamic (latency), Geo and Proximity steering — the reasons you would want LB for a global trading platform — are gated. **Source:** [steering-policies](https://developers.cloudflare.com/load-balancing/understand-basics/traffic-steering/steering-policies/standard-options/).

**What would make it useful:** a second region (e.g. Central India read replica) — a large project constrained by `st-indexerd` being a Redis-leader-locked singleton, `st-botd` being deliberately single-replica, and the DB living in Supabase. Until then LB is cost without benefit.

**Buy now instead: standalone Health Checks (10 included on Pro).** Point them at `/health` (st-api), `/ready` (st-ws), `/healthz` (indexer) for external availability signal independent of the in-cluster Prometheus — directly relevant given staging has no metrics at all.

⚠️ If LB is ever adopted for WS, **session affinity is mandatory** — and note `sessionAffinity: ClientIP` at the Azure LB is already useless behind Cloudflare.

---

## Observability

**Pro reality:** Security Analytics 7 d; Security Events **24 h and sampled**; Cache Analytics 7 d; **no Logpush, no Logpull, no Instant Logs**.

The GraphQL Analytics API **works with the current token** and is the highest-value tool here — it surfaced the 504 epidemic that origin-side Prometheus completely hides.

### KPIs to track

**Performance**
- `cf-ray` colo distribution per region (regression detector for the India fix)
- TTFB p50/p95/p99 per host at the edge
- **Cache hit ratio** — baseline **0.31%**, target >40% after cache rules
- Origin response time (already in Prometheus: p95 0.676 s, p99 1.611 s)

**Reliability**
- 🔴 **5xx rate per host** — baseline `pulse-production` 47.1%, `api-production` 29.7%. This is the single most important metric to watch.
- 504 / 522 / 524 split (distinguishes origin timeout from connection failure)
- `ws_connections_total` rate (reconnect-storm detector), `ws_forced_disconnects_total`, `ws_sessions_auth_total{expired_token}`

**Security**
- Blocked / challenged counts per rule
- Rate-limit trips per host (watch for legitimate-user impact — this bit before)
- `ws_sessions_auth_total{guest}` — anonymous firehose volume

**Cost**
- Egress GB/day per host (baseline: WS 67 GB prod + 21 GB dev of 87 GB total)
- `ops.trenchers.ai` request rate (1.35 M/day = waste)

### Recommended
1. A daily GraphQL pull into the existing ops dashboard — 5xx rate, cache ratio, egress by host. This is free and covers the Pro retention gap.
2. Standalone Health Checks (10) for external availability.
3. Consider Workers Trace Events Logpush ($5/mo) only if 24 h sampled events proves insufficient.

---

## Failure Modes

| Component | Misconfiguration risk | Blast radius | Detection | Rollback |
|---|---|---|---|---|
| **SSL mode → Full (Strict)** before origin TLS | 🔴 **total outage** — origins have no 443 | all API/WS/app | immediate 5xx | revert Config Rule |
| **OWASP CRS at default PL** | 🔴 blocks real trades (base58/base64) | money path | Security Analytics | disable ruleset |
| **SBFM on `/ws`** | 🔴 `websocket: bad handshake`, all realtime dead | all users | WS connect failures | set Definitely-Automated → Allow |
| **Cache rule on `api-production`** | 🔴 **one user's data served to another** | catastrophic | very hard — assume the worst | delete rule + purge |
| **Rate limit too tight** | 🟠 429s with no CORS headers → console spam, lost candles (has happened) | terminal users | 429 rate | raise threshold |
| **C6 blocking `/internal/*`** | 🟠 breaks st-ai if it ever calls via public hostname | AI features | 403s in st-ai logs | delete rule |
| **Cloudflare incident** | origins unreachable (locked to CF CIDRs) | total | external HC | temporarily widen `loadBalancerSourceRanges` — **document this break-glass** |
| **Origin incident** | CF serves 5xx; no stale-while-error configured | total | 5xx rate | — |
| **Redis failure** | WS fanout stops, indexer loses pub/sub | realtime | `ws_bus_messages_total` flat | — |
| **`st-indexerd` failure** | single replica, `Recreate`, no HPA/PDB **by design** | all market data | `/healthz` | — |
| **DNS misconfiguration** | proxy status flip exposes origin IP | security | DNS audit | re-proxy |

### 🔴 F1 — the 504 epidemic

**What is verified:**
- Cloudflare records **1,037,383 `504`s on `pulse-production` in 24 h (47.1%)** and **416,594 on `api-production` (29.7%)**. Sustained 38–57% every hour with no diurnal pattern. `pulse-dev` 42.6%, `api-dev` 29.8%, `grafana` 17.5%, `chatwoot` 21.1%.
- **The origin logs show no 504s.** Every `terminal request` line reports `status=200` with `elapsed_ms` between **0 and 107**.
- Not reproducible from a single client: **120/120 requests returned 200** across `/pulse/new` and `/health`; a fresh mint's `/terminal/{mint}/open` returned 200 in ~0.30 s, 8/8.
- 504s correlate with `cacheStatus=miss` while 200s correlate with `cacheStatus=dynamic`, and cluster on a handful of **high-traffic mints** (e.g. one mint: 9,696 × 200 alongside 8,962 × 504).

**What this means:** the failures are generated in the **Cloudflare→origin leg**, not by the application. The origin is fast and healthy.

**Root cause: UNCONFIRMED.** Leading hypotheses, in order:
1. **Connection reuse against a plaintext origin.** Ties directly to **F3** — Flexible SSL means CF holds plain HTTP keepalives to an Azure LB. A prior 504 incident on 2026-08-22 was attributed to exactly this and "fixed" by raising the Azure LB idle timeout to 30 min. **The 504s are still here**, so either that fix regressed or it addressed a different mechanism.
2. Azure LB connection handling under concurrent CF edge connections.
3. An origin-side timeout on expensive ClickHouse queries for hot mints that returns before the logging layer records it.

**Diagnostic plan (do this first, before any other change):**
1. Query CF GraphQL for `originResponseStatus` vs `edgeResponseStatus` on the 504s — settles whether the origin ever answered.
2. Split 504 / 522 / 524 counts by host and time.
3. `kubectl logs` the indexer with a request-ID correlated to a known-504 `cf-ray`.
4. Capture connection-level metrics at the Azure LB.
5. Test with `ssl: full` on **one** staging hostname after adding an origin cert — if 504s drop, F3 and F1 are the same bug.

**Do not deploy WAF, bot protection or rate limiting until this is understood** — adding enforcement layers on top of a 47% failure rate will make attribution impossible.

---

## Performance Model

| Leg | Current | After Pro (measured) | Ceiling |
|---|---|---|---|
| Eyeball → edge (Delhi) | 83 ms | **6 ms** ✅ | ~5 ms |
| TLS handshake | 222 ms | **60 ms** ✅ | ~40 ms (0-RTT: ~0 for GET) |
| Edge → origin (DEL→FRA) | ~119–187 ms | unchanged | unchanged without a regional origin |
| Origin processing | p95 676 ms / p99 1.6 s | unchanged | **the biggest remaining term** |
| **Total TTFB** | 690–1042 ms | **288 ms** ✅ | ~200 ms with origin work |

**Available further gains, ranked:**
1. **Cache rules on public reads** — turns a ~290 ms round trip into a ~10 ms edge hit for cached routes. Biggest Cloudflare-addressable win.
2. **Origin p95 (676 ms)** — not a Cloudflare problem.
3. **0-RTT** — safe to enable: Cloudflare supports it for **GET/HEAD/OPTIONS only, never POST**, so trade submissions can never travel as early data. My earlier caution was over-conservative. **Source:** [0-rtt](https://developers.cloudflare.com/speed/optimization/protocol/0-rtt-connection-resumption/).
4. **Polish/WebP on `/img/`** — already edge-cached; Polish would shrink bytes further.

**Possible regressions to watch:** any Transform Rule adds edge work; OWASP adds inspection latency on every request; a Worker would add ~2 ms CPU (documented average) plus its own failure mode.

---

## Recommended Target Architecture

```
                       ┌────────────────────────────────────┐
                       │             Internet                │
                       └───────────────┬────────────────────┘
                                       ▼
   ┌──────────────────────────────────────────────────────────────────────┐
   │  CLOUDFLARE (Pro)                                                     │
   │                                                                        │
   │  ddos_l7 (managed, auto)                                              │
   │  custom rules: C1 skip-SBFM /ws · C2 skip-managed /trade              │
   │                C3 skip-managed /terminal · C4 block /api/docs         │
   │                C5 block /metrics,/healthz · C6 block /internal        │
   │                C7 WS Origin allow-list                                │
   │  rate limiting: R1 pulse 900/60s · R2 api 300/60s                     │
   │  managed WAF: Cloudflare Managed + Exposed Creds + OWASP PL1          │
   │  SBFM: definitely-automated → managed challenge (NOT on /ws)          │
   │  transform rules → HSTS + nosniff + Referrer-Policy (XFO SAMEORIGIN)  │
   │  cache rules: SHORT/MEDIUM/LONG on pulse public · BYPASS on api       │
   │  Smart Tiered Cache ON · Polish ON for /img                           │
   │  Zone Lockdown → ops-token admin paths                                │
   └───────┬──────────────────────┬──────────────────────┬────────────────┘
           │ HTTPS (Full Strict)  │ HTTPS                │ HTTPS
           │ + Authenticated      │                      │
           │   Origin Pulls       │                      │
           ▼                      ▼                      ▼
      st-api :443            st-ws-server :443     st-indexerd :443
      (Origin CA cert on ingress / TLS listener — NEW WORK)
      loadBalancerSourceRanges = CF CIDRs on ALL 7 public services
           │                      │                      │
           └──────────┬───────────┴──────────┬───────────┘
                      ▼                      ▼
                    Redis                ClickHouse
                      ▲                      ▲
                      └──── st-indexerd ─────┘
                                ▲
                       Helius LaserStream (fra)

   beta.trenchers.ai → Vercel bom1 (DNS-only; proxying = separate decision)
   Browser → Helius Sender / Jito / Privy directly (correct, unchanged)
```

---

## Implementation Plan

Format per change: **Why · Feature · Repo impact · Config · Security · Latency · Risk · Rollback · Validation**

### P0-1 · Diagnose the 504 epidemic
**Why** 1.45 M failed requests/day; everything else is unmeasurable until this is understood. **Feature** GraphQL Analytics. **Repo** none. **Config** none (read-only). **Security** none. **Latency** none. **Risk** none. **Rollback** n/a. **Validation** `originResponseStatus` distribution explains the 504s.

### P0-2 · `ST__SERVER__ENVIRONMENT=production` (closes F4)
**Why** Swagger UI + 109 KB OpenAPI spec (94 paths, admin routes first) served publicly; also re-arms two CORS production guards. **Feature** none (origin env var). **Repo** `k8s/frankfurt/apps/st-api.yaml` env block. **Config** `ST__SERVER__ENVIRONMENT: "production"`. **Security** removes full API-surface disclosure. **Latency** none. **Risk** 🟠 **flips the CORS branch simultaneously** — the `assert!` on `*` origins and the "no origins in production" branch both activate. **Rollback** unset the var. **Validation** `/api/docs/openapi.json` → 404 **and** an immediate CORS smoke test from `beta.trenchers.ai`.
**Interim:** custom rule **C4** blocks it at the edge in 2 minutes with zero origin risk. Do C4 first.

### P0-3 · Rotate the Helius key + stop inlining env (F5)
**Why** `b4b818f4-…` publicly extractable; strong candidate for the unattributed ~2.5 M Helius req/day. **Feature** none. **Repo** Vercel prod `VITE_SOLANA_RPC_URL` → `https://api.mainnet-beta.solana.com`; replace the dynamic `import.meta.env[name]` in `src/lib/env.ts:1-5` and `src/lib/pulse-diag.ts:697` with a static map; add a `check-no-secrets-in-bundle.mjs` post-build guard. **Security** removes credential disclosure and the whole class of bug. **Latency** none — the keyed RPC has **zero `useConnection` consumers**, so this is free. **Risk** minimal. **Rollback** revert env var. **Validation** grep the deployed bundle for `api-key=`.

### P0-4 · Close the four open origins
**Why** Chatwoot (customer PII), GlitchTip (stack traces), Grafana (infra metrics), st-support reachable by raw IP, bypassing Cloudflare. **Feature** origin lockdown. **Repo** `k8s/frankfurt/chatwoot/*.yaml`, `k8s/frankfurt/monitoring/*`. **Config** `loadBalancerSourceRanges` from `scripts/gen-cf-source-ranges.sh`. **Security** large. **Latency** none. **Risk** 🟠 locks out any direct-IP access you rely on. **Rollback** remove the field. **Validation** direct-IP curl times out; via-Cloudflare works.

### P0-5 · Edge-block the exposed operational surfaces
**Why** `ws-production/metrics` serves 95 Prometheus series publicly; indexer `/healthz` + `/backfill/status` leak internals; 21 `/internal/*` routes (5 move money) are internet-reachable behind a shared header. **Feature** WAF custom rules C5, C6. **Repo** none (origin fix follows separately: move st-ws `/metrics` to an internal listener as st-api already does). **Security** large. **Latency** none. **Risk** 🟠 verify st-ai calls st-api via cluster DNS, not the public hostname. **Rollback** delete rules. **Validation** all four paths → 403; st-ai still functional.

### P1-1 · Split the rate limit (R1 + R2)
As specified in §Rate Limiting. **Prerequisite:** fix the four ungated FE pollers and add a 429 gate on `API_BASE_URL` first.

### P1-2 · Cache rules for public reads
As specified in §Cache. Start with `/pulse/new` + `/discover/*` at 5 s, measure, then extend. **Never** add a cacheing rule to `api-production`.

### P1-3 · Deploy managed WAF (staged)
Cloudflare Managed → Exposed Credentials → OWASP PL1/Low, **after** C1–C3 skips are live.

### P1-4 · Security headers at the edge (Transform Rules)
HSTS, `X-Content-Type-Options`, `Referrer-Policy` on proxied API hosts. 🔴 **`X-Frame-Options` must be `SAMEORIGIN`**, and must replace not append.

### P2-1 · Origin TLS → Full (Strict) → Authenticated Origin Pulls (closes F3)
Largest piece of new infrastructure. Evaluate Cloudflare Tunnel as the lower-effort alternative.

### P2-2 · Enable Smart Tiered Cache, Polish/WebP, 0-RTT, HSTS, hotlink protection
### P2-3 · Publish the DNSSEC DS record
### P2-4 · Clean up: dead cache rules (`main`/`alpha`), `assets.trenchers.ai` (403), `edge.trenchers.ai` Worker, stale docs
### P3-1 · WS origin allow-list + connection caps at the origin (real F2 fix)
### P3-2 · Fix the expired-JWT reconnect loop
### P3-3 · Turn on `WS_BOT_PER_USER` (−88% Redis ingest)
### P3-4 · Enforce CSP (flip from Report-Only)
### P3-5 · Evaluate proxying `beta.trenchers.ai`
### P3-6 · Regional origin (10×/100× scale)

---

## Rollout Plan

**Phase 0 — Baseline (captured, this document).** Colo/latency per host, 14-day edge analytics, origin p95/p99, WS bandwidth, cache ratio, 5xx rates.

**Phase 1 — Diagnose + zero-risk security.** P0-1 (504 diagnosis), C4/C5/C6 edge blocks, P0-3 key rotation, P0-4 origin lockdown. *No traffic-shaping changes.* Validate: exposures closed, no change in 2xx rate.

**Phase 2 — API protection.** P1-1 rate limits, P1-3 managed WAF staged, SBFM last and only after C1. Validate: no rise in 4xx for real users; Security Analytics shows blocks on the intended patterns. Soak 72 h between each.

**Phase 3 — Cache.** P1-2, Smart Tiered Cache, Polish. Validate: cache hit ratio 0.31% → target >40%; **zero** authenticated responses cached (audit `cf-cache-status` on `/portfolio` — must always be `DYNAMIC` or `BYPASS`).

**Phase 4 — Realtime.** C7 WS origin rule (challenge → block), origin-side caps. Validate: `ws_connections_total` unchanged for real users; guest session volume drops.

**Phase 5 — TLS + advanced.** P2-1 origin TLS → Full (Strict) → AOP. Staging first, one hostname, for a week.

Every phase: change one thing, soak, measure against the Phase 0 baseline, keep the rollback one API call away.

---

## Validation Plan

| Change | Command / check | Pass |
|---|---|---|
| Routing | `curl -s https://api-production.trenchers.ai/cdn-cgi/trace \| grep colo` | `DEL`/`BOM` |
| C4 | `curl -o /dev/null -w '%{http_code}' .../api/docs/openapi.json` | `403` |
| C5 | `curl -o /dev/null -w '%{http_code}' https://ws-production.trenchers.ai/metrics` | `403` |
| Origin lockdown | `curl --max-time 5 http://20.79.125.62/` | timeout |
| Rate limit | replay a real session at 2× peak | no 429 for legit traffic |
| Cache | `curl -sI <public route>` ×3 | `MISS`→`HIT` |
| **Cache safety** | `curl -sI -H 'Authorization: Bearer …' .../portfolio` | **always `DYNAMIC`/`BYPASS`** |
| WAF vs trades | submit a real swap end-to-end | 200, no WAF event |
| WS | connect + hold 5 min through CF | no unexpected close |
| SBFM vs WS | connect after enabling SBFM | no `bad handshake` |
| Key rotation | `curl <bundle> \| grep 'api-key='` | no match |

---

## Rollback Plan

Every Cloudflare change is a single API call away from reversal — keep the ruleset `id` and `version` before each edit.

| Change | Rollback | Time |
|---|---|---|
| Custom rule | `DELETE /rulesets/{id}/rules/{rule_id}` | seconds |
| Rate limit | restore prior rule JSON | seconds |
| Managed ruleset | set `enabled: false` on the execute rule | seconds |
| SBFM | Definitely-Automated → Allow | seconds |
| Cache rule | delete + **purge the affected paths** | seconds + purge |
| Transform rule | delete | seconds |
| SSL mode | restore the `set_config` Config Rule (keep the JSON above) | seconds |
| `ST__SERVER__ENVIRONMENT` | `kubectl rollout undo` | ~1 min |
| Origin lockdown | remove `loadBalancerSourceRanges` | ~1 min |
| **Cloudflare outage break-glass** | widen `loadBalancerSourceRanges` to `0.0.0.0/0` temporarily | ~1 min |

---

## Cost Analysis

| Item | Cost | Verdict |
|---|---|---|
| **Cloudflare Pro** | $20–25/mo (plan object shows `price: 0` — **UNKNOWN**, verify billing) | ✅ **Worth it.** Delivered the India fix: −94% connect, −73% TLS, −58…72% TTFB. |
| Argo Smart Routing | **UNKNOWN** (not published) | ❌ **No** — WS-incompatible, and WS is 75% of egress |
| Load Balancing | **UNKNOWN** | ❌ **Not yet** — one origin; useful steering is gated |
| Cache Reserve | $0.015/GB-mo + ops | ❌ Not available on Pro |
| Workers Paid | $5/mo | ⚠️ Only for Trace Events Logpush, if 24 h sampled events proves insufficient |
| Business upgrade | $200/mo | ⚠️ Revisit only if you need regex rules, 5 rate limits, Page Shield, or unsampled events |

**Savings available now**
- Cache ratio 0.31% → 40% on cacheable routes could cut a meaningful slice of the **$210/mo** egress. HTTP is only 25% of egress, so cap expectations at roughly $20–40/mo.
- **`ws-dev` burns 20.9 GB/day** (~$50/mo) on staging. Free to reclaim.
- **`ops.trenchers.ai`: 1.35 M req/day** of polling. Free to reclaim.
- The real egress lever is **WS payload/scoping** (`WS_BOT_PER_USER`), not Cloudflare.

---

## Included vs Paid

**Included with Pro (use these):** managed WAF (Cloudflare Managed, OWASP, Exposed Credentials), 20 custom rules, 2 rate-limit rules, SBFM (definitely-automated), 25 Transform Rules, 25 Cache Rules, 25 Snippets, Smart Tiered Cache, Polish/Mirage/WebP, 10 Health Checks, Zone Lockdown (3), UA Blocking (50), IP Access Rules (50k), HSTS, 0-RTT, Origin CA, Authenticated Origin Pulls, Security Analytics (7 d), Cache Analytics (7 d), GraphQL Analytics API.

**Paid add-ons (declined):** Argo/Smart Shield, Load Balancing, Traffic Steering, Cache Reserve, Workers Paid.

**Not available on Pro:** regex in rules, WAF attack score, `log` action, cache-key customization, Page Shield policy enforcement, "likely automated" bots, Logpush/Logpull/Instant Logs, country blocking via IP Access Rules, unsampled Security Events.

**Requires architecture change:** Full (Strict) — needs origin TLS. Load Balancing — needs a second origin. Page Shield / app-layer WAF — needs `beta.trenchers.ai` proxied.

---

## P0 / P1 / P2 / P3 Priorities

### 🔴 P0 — now
1. **P0-1** Diagnose the 504 epidemic *(nothing else is measurable until this is understood)*
2. **P0-2** Block `/api/docs` + `/api/swagger` at the edge (C4), then set `ST__SERVER__ENVIRONMENT=production`
3. **P0-3** Rotate Helius key `b4b818f4-…`; stop inlining `import.meta.env`
4. **P0-4** `loadBalancerSourceRanges` on chatwoot, st-support, glitchtip, grafana
5. **P0-5** Edge-block `/metrics`, `/healthz`, `/backfill/status`, `/internal/*`, indexer `/admin/*`

### 🟠 P1 — this sprint
6. Split rate limits R1/R2 *(after fixing the four ungated FE pollers)*
7. Cache rules on public pulse reads + Smart Tiered Cache
8. Managed WAF staged: Cloudflare Managed → Exposed Credentials → OWASP PL1 *(after C1–C3 skips)*
9. Security headers via Transform Rules *(XFO must stay SAMEORIGIN)*
10. WS `Origin` allow-list at the edge (C7)

### 🟡 P2 — this quarter
11. Origin TLS → Full (Strict) → Authenticated Origin Pulls *(or Cloudflare Tunnel)*
12. Publish the DNSSEC DS record
13. Enable 0-RTT, HSTS, Polish/WebP, hotlink protection
14. SBFM definitely-automated → managed challenge *(after C1 + allow-listing)*
15. Clean up dead config: `main`/`alpha` cache rules, `assets.trenchers.ai`, `edge.trenchers.ai` Worker, stale docs
16. Standalone Health Checks (10)

### 🟢 P3 — later
17. Origin-side WS connection caps + auth for the firehose *(the real F2 fix)*
18. Fix the expired-JWT reconnect loop
19. `WS_BOT_PER_USER=1` (−88% Redis ingest)
20. Enforce CSP
21. Decide on proxying `beta.trenchers.ai`
22. Regional origin (10×/100×)
23. Reduce `ops.trenchers.ai` polling; reclaim `ws-dev` egress

---

## Open Questions

1. 🔴 **What actually causes the 504s?** Origin says 200 at 0–107 ms; Cloudflare says 47%/30% failure. **UNCONFIRMED.**
2. 🔴 **Is `LOGIN_WHITELIST_ENFORCED: "false"` on production intentional?** The default-deny access gate is **down** in prod. Post-GA decision or drift? **Requires the owner's answer.**
3. 🟠 **Should `beta.trenchers.ai` be proxied?** Trade-off: WAF/bot/Page-Shield coverage vs an extra hop in front of Vercel's `bom1`.
4. 🟠 **Why does the plan object show `price: 0`?** Credits, coupon, or billing anomaly. Token lacks billing scope. Also confirm the Tools-account charge was refunded.
5. 🟠 **Is prod CORS allowing `http://localhost:5173/5174` + a raw Vercel preview host with `allow_credentials(true)` intentional?**
6. 🟡 Is `ops.trenchers.ai`'s 1.35 M req/day expected?
7. 🟡 Can `ws-dev`'s 20.9 GB/day be turned off outside test windows?
8. 🟡 Should PostHog session replay stay unsampled and unmasked on a wallet-signing app?
9. 🟡 Are `franktrench-*` aliases still needed, or can they be retired?
10. **UNVERIFIED (token scope):** SBFM state, IP Access Rules, Zone Lockdown, Workers/Tunnels/LB/Health Checks, Transform Rules, DDoS overrides. Re-audit with a wider token before Phase 2.

---

## Appendix

### A. Evidence sources
- **Runtime:** Cloudflare REST + GraphQL Analytics API (token `CF_API_TOKEN`); `kubectl` against `franktrench-production`; Prometheus + Loki via the ops MCP; `curl`/`dig`/`ping` from Delhi (Airtel AS24560).
- **Benchmark:** 8 samples/host colo+latency; 120-sample status probe; 40 s and 200 s WebSocket sessions; 14-day analytics series.
- **Repository:** `solana-terminal` @ `dbadd4c7`; `trenchers_fe` @ `feat/rev51-drop-worker-coalescer`.
- **Cloudflare:** developers.cloudflare.com only; every limit in the capability matrix carries its URL.

### B. Corrections to existing internal docs
| Doc | Wrong | Right |
|---|---|---|
| `FRONTEND-WEIGHT-AUDIT.md` | 4–5 GB per-mint cache leak | **fixed** — `BoundedMap` + subscriber-aware sweeps |
| `DEPLOYMENT.md` (fe) | Cloudflare Pages, `app.trenchers.ai` | Vercel, `beta.trenchers.ai` |
| `DEPLOYMENT.md` (backend) | AWS ECS/NLB topology | AKS `franktrench-production` |
| `k8s/frankfurt/docs/cloudflare-dns.md` | eastus IPs, `api-staging` hostnames | current CF IPs, `api-dev`/`ws-dev`/`pulse-dev` |
| `services.yaml:56`, `cloudflare-worker/README.md` | `ws.trenchers.ai` | NXDOMAIN — use `ws-production` |
| `trenchers-fe/docs/trenches-feed.md:1159` | scoping flags default `0` | default `1` |
| memory `cloudflare-azure-security-setup` | zone is Free; DNSSEC enabled | zone is **Pro**; DNSSEC **pending** |

### C. Baseline numbers (2026-09-01)
```
Edge:     1.44M req/day · 87 GB/day · cache hit 0.31% · uniques 295-967
Origin:   9.2 req/s · p95 676ms · p99 1611ms
WS:       17 active conns · 67.2 GB/day prod + 20.9 GB/day dev · 48.9 KB/s per real conn
Anon WS:  211.6 msg/s · 398.6 KiB/s · 32.8 GiB/day/conn · reaped at 95.2s
5xx:      pulse-production 47.1% · api-production 29.7%
Latency:  connect 6ms · TLS 60ms · TTFB 288ms (Delhi→DEL→FRA)
Indexer:  ingest_lag_ms 976-1219
```
