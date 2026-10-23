# Cloudflare Pro Architecture — Independent Review

**Reviewer:** second, adversarial pass. No changes were made to production or to
`cloudflare-pro-architecture.md`.
**Date:** 2026-09-01 (evidence captured 2026-08-31T20:38Z → 21:10Z UTC)
**Subject:** `architect/cloudflare-pro-architecture.md` (1,035 lines, dated 2026-09-01)
**Repos inspected:** `solana-terminal` @ `fe287fe6` (HEAD; the original doc cites `dbadd4c7`,
one merge behind), `trenchers_fe` @ `feat/rev51-drop-worker-coalescer`
**Live systems inspected:** Cloudflare REST + GraphQL Analytics API (zone
`9a9ae49d2a6507c93cfba49096cd35a4`), AKS `franktrench-production` via `kubectl`,
Prometheus via the ops MCP, the deployed Vercel bundle at `beta.trenchers.ai`,
and direct network probes of every public origin IP.

Severity keys: 🔴 CRITICAL · 🟠 HIGH · 🟡 MEDIUM · 🟢 LOW · ℹ️ INFORMATIONAL.
Where I could not verify something I say **UNVERIFIED** rather than guess.

---

## Executive Verdict

**APPROVE WITH CHANGES.**

The original document is a genuinely strong piece of work. Its Cloudflare
capability research is accurate and correctly cited, its structural map of the
system matches reality, and four of its six headline findings hold up under
independent testing — two of them I reproduced from scratch and found *worse*
than described.

But the document's **number-one finding is false**, and it is false in a way
that has already distorted the plan: it gates the entire rollout ("Do not deploy
WAF, bot protection or rate limiting until this is understood") behind
diagnosing an epidemic that does not exist. That single error is enough to
withhold unqualified approval.

### The three things that must change before implementation

| | Change | Why |
|---|---|---|
| **1** | **Delete F1 and un-gate the rollout.** There is no 504 epidemic. The "~1.45 M 504s/day" is an artifact of the `httpRequestsAdaptiveGroups` dataset. The unsampled dataset records **zero** 504s zone-wide. | The doc blocks all P1/P2 work on a phantom. |
| **2** | **Do not deploy custom rules C2 and C3 as written.** They `skip` the entire managed-WAF phase for the money path (`/trade/*`, `/solana/*`) and for the whole public read surface (`/terminal/*`, `/pulse/*`, `/img/*`) — i.e. for ~100% of real traffic — to pre-empt a base58 false-positive risk that does not exist (base58 is strictly alphanumeric). | This is a security regression dressed as prudence, and it is exactly the "Cloudflare hides application vulnerabilities" failure mode. |
| **3** | **Re-rank the P0 list.** F2 (anonymous WS firehose) is the only finding with an unbounded, actively-exploitable cost and availability impact, and I reproduced it at **530 KiB/s from an unauthenticated shell with a forged `Origin`**. It should be P0-1, not P3-1. | The doc puts the real fix for its own most dangerous finding at position 17 of 23. |

### Two things the original missed entirely, both of which outrank most of its P2 list

- 🟠 **Both `st-api` and `st-ws-server` are pinned at HPA `maxReplicas: 3` with
  utilisation above target** (`162%/65%` and `105%/65%` observed; sustained over
  a 12 h window). There is **zero autoscaling headroom**. This reframes the
  doc's "origin p95 676 ms is not a Cloudflare problem" into "origin p95 is a
  *capacity* problem with a one-line fix", and it means F2's blast radius is far
  smaller than the doc's per-connection cost model implies — the fleet saturates
  long before the egress bill does.
- 🔴 **`ops.trenchers.ai`'s origin (EC2 `43.205.159.122`) is directly reachable
  on port 80, bypassing Cloudflare entirely.** The doc audited only the AKS
  `LoadBalancer` services and so missed the highest-privilege surface in the
  estate — the ops dashboard fronts secrets reveal, the live-trading kill
  switch, feature flags, and 79 MCP tools.

### One thing the original got right that deserves more credit than it gave itself

The Pro upgrade's India re-homing is **verified at population scale**, not just
by the 8 curl samples the doc relied on. Across 253k Indian requests on
2026-08-30 the serving colo was **SIN 87%**; in the six hours to 2026-08-31T21Z
it is **DEL 70% / BOM 25% / SIN 0.9%**. Population p50 edge TTFB moves from
~465 ms (SIN) to ~247 ms weighted. The doc's own evidence was weaker than the
truth.

---

## Review Methodology

I treated the document as a set of falsifiable claims and tried to break each one.

| Method | What it covered |
|---|---|
| Cloudflare GraphQL Analytics, **two independent datasets** (`httpRequests1dGroups` unsampled, `httpRequestsAdaptiveGroups` sampled) | F1, F6, traffic volumes, latency, colo routing. Cross-checking the two datasets is what broke F1. |
| Cloudflare REST API (`/settings`, `/rulesets`, `/dns_records`, `/dnssec`) with the same `CF_API_TOKEN` the first agent used | Every configuration claim |
| `kubectl` against `franktrench-production` | `loadBalancerSourceRanges`, deployment env, HPA state, images |
| Direct TCP probes of all 11 public origin IPs, with and without the correct `Host` | Origin bypass |
| Live unauthenticated HTTP probes of every endpoint the doc names | F4, metrics/telemetry exposure, authorization, CORS |
| **Bounded** WebSocket experiments: 1 connection × 30 s, 2 × 8 s, 5 × 5 s (~35 MB total) | F2 |
| 105 sequential HTTP requests through Cloudflare across HTTP/1.1 and HTTP/2 | F1 reproduction |
| Deployed production bundle download + static analysis | F5 |
| `git log`/`git log -S` on the manifests and secrets | Root causes and intent |
| Prometheus via ops MCP | Origin latency, CPU |
| `developers.cloudflare.com` fetched live | Every Pro capability claim |

**Not destructive, no production changes.** The only writes anywhere were to my
own scratchpad. The WS experiments cost an estimated **35 MB of egress (~$0.003)**
and momentarily raised `st-ws-server` CPU; I note this because it is visible in
the 21:00Z Prometheus sample.

**What I could not verify:** anything requiring a wider Cloudflare token (SBFM
state, IP Access Rules, Zone Lockdown, Workers/Tunnels/LB/Health-Check
inventory, Transform Rules, DDoS overrides, billing). The token's scope gaps are
exactly as the doc describes. Those items remain **UNVERIFIED** in both documents.

---

## Original Document Summary

The document argues that Cloudflare Pro was bought for one thing — fixing Indian
routing — that it delivered that, and that six problems outrank anything else
Cloudflare can be configured to do:

- **F1** ~1.45 M `504`s/day, generated in the CF→origin leg 🔴
- **F2** unauthenticated WebSocket firehose, 475 KB/s, 75% of zone egress 🔴
- **F3** `ssl: flexible` on 17 hostnames — CF→origin is plaintext 🔴
- **F4** public OpenAPI spec + Swagger UI in production 🔴
- **F5** Helius API key extractable from the production bundle 🔴
- **F6** 0.31% cache hit ratio 🟠

It then proposes seven custom WAF rules, a two-rule rate-limit split, a
cache-tier classification, a staged managed-WAF rollout, an origin-TLS target
architecture, and a five-phase rollout gated on diagnosing F1 first.

---

## Verified Claims

These I independently reproduced and confirm.

| # | Claim | My evidence |
|---|---|---|
| V1 | Zone is **Pro**, `plan.legacy_id = pro`, `price: 0` | `GET /zones` — plan object identical to the doc's. Billing state still **UNVERIFIED** (token lacks the scope). |
| V2 | **`ssl: flexible` forced on 17 hostnames** by a `set_config` Configuration Rule, enabled, `last_updated 2026-08-05T15:01:27Z` | Ruleset `13ea2c44…`, expression matches the doc's byte-for-byte. Zone default is `full`. |
| V3 | **No TLS at any origin.** Every public `Service` is a bare Azure LB on **port 80 only**; no Ingress, no cert-manager | `kubectl get svc -A` — 10 LoadBalancers, all `80/TCP`. Flipping to Full (Strict) would be an instant total outage, exactly as the doc warns. |
| V4 | **4 AKS services open to `0.0.0.0/0`**: `chatwoot-web`, `st-support-public`, `glitchtip-web`, `monitoring-grafana` | Confirmed by manifest audit **and by live probe**: glitchtip serves a 200 HTML app, grafana 302→`/login`, chatwoot 406, st-support a live JSON 404. The three prod app LBs correctly time out (packets filtered). |
| V5 | **`/metrics` publicly served on `ws-production`** | `HTTP 200`, 4,645 bytes, 57 metric families / ~95 series. Leaks `ws_bus_messages_total` per channel, connection counts, encoding split, session-auth outcomes. Root cause confirmed in source: `st-ws-server/src/main.rs:332` mounts `/metrics` on the *same* public listener as `/ws`, while `st-api` correctly uses a dedicated internal `metrics_port` (`st-config/src/lib.rs:49-54`, TRE-947). |
| V6 | **Indexer telemetry public**: `/healthz` 200 (1,444 B, leaks leader-lock age and daemon state), `/backfill/status` 200 (4,851 B) | Live probe. |
| V7 | **F4 — public OpenAPI + Swagger.** `/api/docs/openapi.json` → **200, 109,374 bytes, 94 paths, first entry `/admin/trading/pause`**; `/api/swagger` → 303 | Live probe + spec parse. 13 sensitive paths including `/wallets/export`, `/trade/swap`, `/internal/support/notifications`. `securitySchemes` is empty, so the spec does not even document which routes need auth. |
| V8 | **F4 root cause** — `ST__SERVER__ENVIRONMENT` is never set | Confirmed twice: absent from `k8s/frankfurt/apps/st-api.yaml`, and absent from the **live** `Deployment` (13 env vars, none of them it). The gate itself exists and is correct (`router.rs:1048-1053`, commit `c5369b26`, 2026-08-24) and is in the deployed image's lineage. `server.environment` therefore defaults to `"development"` in production. |
| V9 | **F5 — Helius key in the production bundle** | Downloaded `beta.trenchers.ai/assets/terminal-chart-CWDfRoCo.js` (601,809 B): `VITE_SOLANA_RPC_URL:"https://mainnet.helius-rpc.com/?api-key=b4b818f4…"`. The whole `import.meta.env` object is inlined — see **M5** for the full extent, which is larger than the doc reports. |
| V10 | **The keyed RPC is inert** — removing it is free | `SOLANA_RPC_URL` feeds only `ConnectionProvider` (`solana-providers.tsx:75`); the code's own comment (`env.ts:401`) says the provider has no `useConnection` consumers. All real RPC goes through `api-auth.ts:402` → `${API_BASE_URL}/solana/rpc`. |
| V11 | **F6 — cache is effectively off**, and the root cause is the backend | 14-day unsampled totals: **19,560,303 requests, 1,177.8 GB, 4.75 GB cached = 0.40% of bytes / 0.83% of requests**. Live probes on `/pulse/new`, `/discover/top`, `/health` return **no `Cache-Control` at all** and `cf-cache-status: DYNAMIC`. Source confirms `Cache-Control` is set on exactly one route family (`st-indexer/src/http_server.rs:1601` → `public, max-age=604800, immutable` for `/img/`) plus one `no-store`. |
| V12 | **Rules deployed: 3 custom, 1 rate-limit, 3 cache (2 pointing at dead hosts), 1 config, managed-WAF entrypoint NOT deployed** | All four zone rulesets dumped. `GET /rulesets/phases/http_request_firewall_managed/entrypoint` → `could not find entrypoint ruleset`. Managed/OWASP/Exposed-Credentials rulesets exist as *available*, none deployed. `main.trenchers.ai` → Vercel `DEPLOYMENT_NOT_FOUND`, `alpha.trenchers.ai` → Azure Web App 404. Both dead, both carrying a cache rule. |
| V13 | **The single rate-limit rule is shared across three hostnames**, 600 req/10 s, `block` | Ruleset `e946b7da…`: `characteristics: ["ip.src","cf.colo.id"]`, `period 10`, `mitigation_timeout 10`. The rule's own description records the 2026-07-11 incident where 100/10 s blocked real terminal users. |
| V14 | **DNSSEC is `pending`, never activated** | `GET /dnssec` → `status: pending`; `dig DS trenchers.ai @1.1.1.1` → empty. The doc is right and the memory note claiming DNSSEC is enabled is wrong. |
| V15 | **HSTS disabled at the edge**; **zero security headers on the proxied API hosts**; the FE (Vercel, not proxied) has the full set with **CSP in Report-Only** | `security_header.enabled: false, max_age: 0`. `curl -I api-production/health` → no HSTS, no `nosniff`, no XFO, no CSP. `beta.trenchers.ai` → HSTS 2 y + preload, `nosniff`, `X-Frame-Options: SAMEORIGIN`, Referrer-Policy, Permissions-Policy, `content-security-policy-report-only`. |
| V16 | **`beta.trenchers.ai` is the app and is DNS-only** | `HTTP/2 200`, `server: Vercel`, `x-vercel-id: bom1::…`, no `cf-ray`. Same for `prod`, `dev`, apex, `www`. Cloudflare covers **zero** app page views. |
| V17 | **F2 — no `Origin` check anywhere in `st-ws-server`** | `grep -rni origin crates/st-ws-server/src` returns one unrelated comment in `pulse_route.rs:527`. Confirmed in `ws_route.rs:120-148`: the token is `Option`, a missing/expired/forged token **downgrades to guest** rather than rejecting. |
| V18 | **No caps on `/ws`**: no per-IP, no per-user, no global session cap, no handshake rate limit, no inbound message-size limit | Source. `/pulse` has `MAX_INBOUND_BYTES = 4096` (`pulse_route.rs:154`) and a `ResumeLimiter`; `/ws` has neither. |
| V19 | **`/internal/*` = 21 routes, guarded by `require_internal_token`, constant-time, fails closed** | Route table `router.rs:907-1022`. Live probe: `POST /internal/ai/bots/spawn` with no token and with a wrong token both → **403**. 6 of the 21 move money (`spawn/start/pause/fund/withdraw/wallet-balance`); the doc said 5. |
| V20 | **`POST /wallets/sol-balances` and `/wallets/last-active` accept up to 1000 base58 addresses**; 1 MiB global body limit | `wallets.rs:336` `MAX_BALANCE_ADDRESSES = 1000`; `router.rs:1077` `RequestBodyLimitLayer::new(1_048_576)`. |
| V21 | **JWT travels in the WebSocket query string** | `trenchers_fe/src/lib/ws.ts:814` — `if (token) params.set("token", token)`. |
| V22 | **The four ungated FE pollers are real**, and **`API_BASE_URL` has no 429 gate** | `use-wallets.ts:237` and `use-launchpad-filtered-feed.ts:188` are bare `setInterval` with no `visibilityState` check. `pulse-backoff.ts` is deliberately scoped to pulse ("one host's 429 must not gate another's"). |
| V23 | **Argo is not compatible with WebSockets** | Fetched `developers.cloudflare.com/network/websockets/` — verbatim: *"Argo is not compatible with WebSockets."* |
| V24 | **WAF inspects only the 101 upgrade, never the stream** | Same page, verbatim: *"The initial HTTP 101 request is subject to WAF managed rules, custom rules, rate limiting rules… However, once a connection has been established, the WAF does not perform any further inspections."* |
| V25 | **No documented Cloudflare WebSocket idle timeout** | Same page: *"Cloudflare will close a WebSocket connection when no data is transmitted in either direction for a period of time"* — no number given. The doc's scepticism about the folkloric "~100 s" is correct. |
| V26 | **Rate limiting on Pro: 2 rules, IP-only keying, period ≤ 60 s** | Fetched the rate-limiting-rules docs: Free 1 / **Pro 2** / Business 5 / Ent 100; characteristics Free & Pro = "IP address only"; Pro period "up to 1 min"; Pro mitigation timeout "up to 1 h". Exactly as the doc states. |
| V27 | **Cache key customisation is Enterprise-only** | Fetched the cache-keys docs: Query string / Headers / Cookie / Host / User features all "No" for Free, Pro *and* Business. The doc's cache-safety reasoning ("only cache what is unauthenticated for every caller") is therefore sound and necessary. |
| V28 | **Pro bots = "Definitely automated" only; "Likely automated" is Business+** | Fetched `bots/plans/pro/`. Confirmed. |
| V29 | **The India re-homing is real** — and better evidenced than the doc claims | See §Latency Benchmark Review. Verified at population scale over 253k–849k Indian requests/day, not 8 samples. |
| V30 | **`assets.trenchers.ai` is broken** (CNAME → `public.r2.dev`, a non-functional R2 target) and referenced nowhere in the FE | DNS record + live probe. |
| V31 | **`LOGIN_WHITELIST_ENFORCED` is `"false"` in live production** | `kubectl get secret trenchers-secrets -o jsonpath=…` → `false`. But see **X4** — this is a *deliberate decision*, not drift, and the doc left it as an open question it could have closed from `git log`. |

---

## Incorrect Claims

### ❌ I1 — 🔴 F1: "~1.45 M `504`s/day" is **FALSE**. There is no 504 epidemic.

This is the most consequential correction in this review. See **§504
Investigation** for the full proof. In summary:

- The unsampled `httpRequests1dGroups` dataset for 2026-08-30 records
  **1,790,903 requests across 28 distinct status codes and not a single 504.**
  It *does* record Cloudflare-generated origin errors — 522 (1,382), 521 (280),
  520 (4), 524 (3), 525 (1) — so it is demonstrably not filtering CF-generated
  failures.
- Every "504" in the adaptive dataset carries `clientRequestHTTPProtocol = "UNK"`,
  `originResponseStatus = 0`, `originResponseDurationMs = -1` (the "no origin
  request was made" sentinel), `edgeResponseContentTypeName = empty`, and an
  `edgeTimeToFirstByteMs` of 1.5–8 ms.
- Filtering `clientRequestHTTPProtocol != "UNK"` out of the adaptive dataset
  reproduces the unsampled dataset **to within 0.02%** — 1,790,527 vs 1,790,903
  — with a matching status distribution.
- The phantom rows pair **1:1 with the real 200s** at ASN/colo granularity.
  India/SIN/Airtel: 56,492 phantom "504s" against 56,497 real 200s.
- Phantom rate tracks browser HTTP/2+HTTP/3 traffic and is ~zero on HTTP/1.1:
  `ops.trenchers.ai` (99.6% HTTP/1.1) shows **0.1%**, `pulse-production` (100%
  H2/H3) shows **46%**.
- **105 live requests through Cloudflare returned 200 — 105 out of 105**, across
  HTTP/1.1 and HTTP/2.

**The real user-facing 5xx rate is ~0.2%**, dominated by 522/500/502 in the low
hundreds per day.

The document's own evidence contained the falsification and it was set aside:
"Not reproducible from a single client: 120/120 requests returned 200." At a
claimed 47% failure rate, 120 consecutive successes has probability ~10⁻³⁴. That
observation should have ended the investigation, not been listed alongside the
claim.

The reasoning was also methodologically unsound independently of the outcome.
The doc argues: *"Origin logs show only 200s at 0–107 ms, therefore 504s are
generated in the CF→origin leg."* But the origin's `terminal request` line comes
from `log_terminal_latency` (`st-indexer/src/http_server.rs:2729`), which logs
**after** `next.run(req).await` returns. A request that timed out upstream is
structurally incapable of appearing in that log. The absence of 504s in the
origin log is therefore not evidence of anything. The conclusion happened to be
wrong for an entirely different reason.

**What the phantom rows actually are: UNVERIFIED.** The `UNK` protocol + `-1`
origin duration + near-zero TTFB signature, and the 1:1 pairing with real
responses, are consistent with a companion/duplicate record class emitted for a
fraction of multiplexed (H2/H3) streams. I could not obtain a control zone (the
two other local tokens have no analytics scope on any zone) and Cloudflare does
not document the `UNK` value. **This does not matter for decision-making** — the
unsampled dataset is authoritative and says zero — but if you want certainty,
open a Cloudflare support ticket citing the reconciliation above.

**Impact of the correction:** P0-1 disappears. The rollout gate ("Do not deploy
WAF, bot protection or rate limiting until this is understood") is lifted. The
`ssl: full` staging experiment proposed as 504 diagnosis (step 5) should still
happen, but as Phase-5 origin-TLS work, not as incident response.

### ❌ I2 — The per-host "24 h" traffic table is **internally impossible**

The doc's table sums to **5.93 M requests/day** across eight hosts. The zone's
own 14-day daily totals never exceed **2.54 M/day** and averaged 1.40 M/day.
No 24-hour window can contain the doc's numbers.

The cause: the figures come from `httpRequestsAdaptiveGroups`, which is
**sampled**, and were reported without reconciling against the unsampled
dataset. Compare (my window, 2026-08-30T20:38Z → 2026-08-31T20:38Z, `UNK` rows
excluded):

| Host | Doc "24 h" | Actual real requests | Error |
|---|---:|---:|---|
| `pulse-production` | 1,773,280 | **236,769** | 7.5× |
| `pulse-dev` | 1,086,010 | **67,668** | 16× |
| `ops.trenchers.ai` | 1,354,894 | **769,272** | 1.8× |
| `api-production` | 933,117 | **441,979** | 2.1× |
| `api-dev` | 778,664 | **207,765** | 3.7× |
| `ws-production` | 933 upgrades / 67.2 GB | **988 / 69.34 GB** | ✅ accurate |
| `ws-dev` | 798 / 20.9 GB | **690 / 16.53 GB** | ✅ close |

Every derived figure inherits the error: "1.77 M req/day on pulse", "15.7 req/s
sustained on ops", the R1 threshold sizing, and the 5xx *rates* (which were
computed as phantom ÷ inflated-total).

**Real prod origin-bound load through Cloudflare is 7.9 req/s**
(`api-production` 5.12 + `pulse-production` 2.74). That is consistent with the
doc's own Prometheus figure of 9.2 req/s, which the doc noticed disagreed with
its edge numbers and explained away with the phantom 504s instead of doubting
the edge numbers.

### ❌ I3 — "SBFM breaks WebSocket handshakes" is a **misreading of the source**

The doc states, with a 🚨: *"Cloudflare explicitly documents that SBFM breaks
WebSocket handshakes (`websocket: bad handshake`)."*

I fetched the cited page. The actual text is a warning about **Cloudflare
Tunnel**: *"keep **Definitely Automated** set to **Allow**. Otherwise, Super Bot
Fight Mode may block tunnel connections, causing failures with a `websocket: bad
handshake` error."* `cloudflared` uses WebSocket to reach the edge; the warning
is about the tunnel's own control connection, **not** about your application's
`/ws` endpoint.

Amusingly the same document cites this correctly later ("Cloudflare's SBFM doc
warns tunnels break if Definitely Automated isn't set to Allow"), so the same
source is used for two claims, one of which it does not support.

**Does this change the recommendation?** No — rule **C1** (skip `http_request_sbfm`
for `/ws`) is still the right thing to deploy, because the 101 upgrade *is* an
ordinary HTTP request subject to SBFM, and a challenge on it would break
realtime. But the justification must be "the upgrade is a challengeable HTTP
request" and the rollout must be **empirical** (enable → watch
`ws_connections_total`), not "Cloudflare documented this failure."

Related: the doc's claim that Cloudflare documents *"You must not run this field
on websocket endpoints"* about JavaScript Detections does **not** appear on
either bots page I fetched. It may be on the rules-language field reference for
`cf.bot_management.js_detection.passed`. **UNVERIFIED — wrong page cited.**
Leaving JS Detections off is still the right call for an endpoint set that is
mostly API and WebSocket.

### ❌ I4 — `http3: on` is **FALSE**; HTTP/3 is **off** at the zone

The doc's zone-settings table lists `http3 / brotli / early_hints` as
`on / on / on`. `GET /zones/{z}/settings/http3` returns **`"off"`**, and no
`alt-svc` header is advertised on `api-production`, `pulse-production` or
`ops.trenchers.ai`.

This is not cosmetic. HTTP/3 / QUIC is materially better than TCP+TLS on lossy,
high-RTT mobile links — precisely the Indian Airtel/Jio/Vi population this whole
Pro purchase was made for. It is a **free toggle** on every plan.

One unresolved oddity, flagged honestly: the analytics dataset reports 419k–1.33 M
HTTP/3 requests/day across the whole 8-day retention window, which is
inconsistent with the setting being off throughout. The H3 count also dropped
41% on 2026-08-31 while total real traffic dropped only 11%, which is consistent
with the toggle being flipped off *today*, possibly during the Pro migration.
**Check the Cloudflare audit log** for who changed it and when. Either way the
current state is off and should be on.

### ❌ I5 — "OWASP CRS will block real trades because of base58" is **overstated**

Base58 is `[1-9A-HJ-NP-Za-km-z]` — **strictly alphanumeric**, with `0`, `O`, `I`
and `l` removed. I verified this against live mints from the traffic
(`CTPoyCwkjMvoJwU4xvZZqoD8tiYk6yDchySiN5gGpump` — alphanumeric-only: true).
OWASP CRS injection rules match on metacharacters, SQL/JS keywords, protocol
handlers and encodings. **A base58 string in a path segment has essentially no
way to trigger them.**

The residual risk the doc correctly identifies but under-separates:

| Surface | Real CRS risk |
|---|---|
| base58 mint/address in path or query | **Negligible.** Alphanumeric only. |
| base64 transaction bodies (`/solana/submit`, `/trade/swap/complete`) | **Real but low.** base64 admits `+ / =` and can accidentally contain keyword substrings. PL1 is unlikely to fire; PL2+ might. |
| **JWT in the `/ws` query string** | **Real.** Long dot-separated base64url in a request line is the most plausible trigger of the three — and this is the doc's own V21 finding, which it lists under WAF but does not connect to its own remediation. |

So the mitigation should be inverted: deploy managed rules, observe, and add
**narrow, rule-ID-scoped exclusions** for whatever actually fires. See
**§WAF Review** for the corrected design.

### ⚠️ I6 — "WS is 75% of zone egress" **understates** it

Over my 24 h window: `ws-production` 69.34 GB + `ws-dev` 16.53 GB = **85.87 GB
of ~95.4 GB total = 90%**. The doc's directional conclusion (WS dominates,
HTTP request volume is irrelevant to bandwidth, Argo is therefore pointless) is
right and is if anything strengthened.

### ⚠️ I7 — `/price/sol` is not a cacheable pulse route; it does not exist

The doc's SHORT cache tier includes `/price/sol` on `pulse-production`. Live
probe: **404**. Any cache rule written against the doc's route list needs each
route re-verified against the live router first.

### ⚠️ I8 — F4's severity is overstated; the fix's risk is overstated in the other direction

**Severity down.** The doc rates F4 🔴 P0 and frames it as an exposure of admin
surfaces. Authorization actually holds everywhere I probed:

| Probe | Result |
|---|---|
| `GET /admin/trading/status` (no auth) | 401 `authentication required` |
| `GET /admin/trading/status` (bogus bearer) | 401 `invalid or expired token` |
| `GET /admin/users`, `/admin/whitelist`, `/me` | 401 |
| `POST /internal/ai/bots/spawn` (no / wrong token) | 403 `internal access required` |
| `GET pulse/admin/recompute` | 405 (fails closed — 404 when no token configured) |

F4 is **information disclosure and attack-surface mapping**, not an authorization
vulnerability. That is 🟠 HIGH on a trading platform — it hands an attacker the
complete route table, parameter shapes and admin surface — but it is not the
same class of finding as F2 or the open ops origin. Ranking it alongside them
distorts the priority list.

**Fix risk down.** The doc warns the env-var fix is 🟠 risky because it "flips
the CORS branch simultaneously — the `assert!` on `*` origins and the 'no
origins in production' branch both activate", and therefore recommends doing
the edge block (C4) first. Both branches are **empirically dead**:

- The `assert!` fires only if `cors_allowed_origins` contains `*`
  (`router.rs:1244-1252`). With `*` the layer becomes `AllowOrigin::mirror_request()`
  and would echo any caller's `Origin`. Live probe with
  `Origin: https://evil.example.com` returns **no `Access-Control-Allow-Origin`
  header at all**, while `https://beta.trenchers.ai` is echoed exactly. So the
  configured list is an explicit allowlist and contains no `*`. **The assert
  cannot fire.**
- The "no origins configured in production" branch (`router.rs:1308`) is reached
  only when the list is *empty*, which it demonstrably is not.

`ST__SERVER__ENVIRONMENT=production` is a safe, boring one-line change. C4 first
is harmless but unnecessary; do the env var and skip the edge rule, which
otherwise becomes permanent config debt.

### ⚠️ I9 — "root cause unknown" on F1 was accepted too readily; the open question on the whitelist was not answered at all

See **X4**. `git log -S` on `k8s/frankfurt/secrets/secrets.enc.yaml` answers open
question #2 in one command.

---

## Unverified Claims

Neither document can settle these with the current Cloudflare token.

| Claim | Status | How to close it |
|---|---|---|
| SBFM current state | **UNVERIFIED** | Dashboard, or a token with Bot Management Read |
| IP Access Rules / Zone Lockdown / UA Blocking inventory | **UNVERIFIED** | Zone WAF Read |
| Workers / Snippets / Tunnels / Load Balancers / Health Checks inventory | **UNVERIFIED** | Account Workers Read, Cloudflare Tunnel Read, Zone LB Read |
| Transform Rules, Origin Rules, `managed_headers`, DDoS overrides | **UNVERIFIED** | Zone Transform Rules Edit + Config Rules Edit |
| Billing state (`price: 0`) | **UNVERIFIED** | Billing Read |
| Argo pricing | **UNVERIFIED** | Not published on developers.cloudflare.com. The doc is right that the widely-quoted "$5 + $0.10/GB" is forum folklore. Irrelevant anyway — Argo is WS-incompatible. |
| The exposed Helius key is the source of the unattributed ~2.5 M RPC req/day | **UNVERIFIED, and I think unlikely** | Current cycle: 25.2 M RPC requests over 17 days = **1.48 M/day**, not 2.5 M. Helius does not expose per-key attribution through the ops tool. The decisive test is cheap: rotate the key, watch `rpc` credits for 48 h. Rotate regardless — the reason to rotate is that it is public and free to remove, not that it is provably being abused. |
| What the `UNK`/504 phantom rows are | **UNVERIFIED** | Cloudflare support ticket. Does not block anything. |
| Whether `st-api`'s `/ws` hard-rejects a bad token with 401 while `st-ws-server` downgrades | **UNVERIFIED** | `GET /ws` without upgrade headers returns 400 `Connection header did not include 'upgrade'`, which tests nothing. Needs a real upgrade attempt with a bad token. |

---

## Critical Security Findings

Ordered by my assessment, not the original document's.

### 🔴 S1 — Anonymous WebSocket firehose (the doc's F2) — CONFIRMED, WORSE THAN REPORTED

**Finding.** `wss://ws-production.trenchers.ai/ws` accepts connections with no
token, no `Origin`, no per-IP cap, no global cap and no inbound message-size
limit, and immediately begins streaming the full public event firehose.

**Evidence — Benchmark (mine, from an unrelated machine, no credentials):**

| Test | Result |
|---|---|
| 1 connection, 30 s, no token, **no `Origin` header** | **8,742 frames, 16,304,250 bytes → 291.4 f/s, 530.7 KiB/s**, max inter-frame gap 0.58 s, no server-initiated close |
| 1 connection, 8 s, **forged `Origin: https://evil.example.com`** | Accepted. 2,598 frames, 559 KiB/s |
| 5 concurrent connections, 5 s | **5/5 accepted**, 1,400–1,666 frames each |

**Evidence — Repository:** `ws_route.rs:120-148` (token is `Option`, failure
downgrades to guest); `grep -rni origin crates/st-ws-server/src` → one unrelated
comment; `/ws` has no analogue of `pulse_route.rs:154`'s `MAX_INBOUND_BYTES`.

**Why it matters — and where I disagree with the original's framing.** The doc
leads with disclosure ("any page on the internet can stream the full guest
firehose"). I sampled the frames: **100% are `type: "event"` public market
data** — the same data served unauthenticated over HTTP on `pulse-production`.
Confidentiality impact is **LOW**. The real impact is economic and availability:

- **Egress:** 530.7 KiB/s = 43.7 GiB/day/connection ≈ **$113/month per
  connection** at $0.08/GB. Ten connections ≈ $1,130/mo. This is a bill an
  anonymous attacker can write against you from a laptop.
- **Availability — and this is the part the doc's cost table misses:**
  `st-ws-server` is at `replicas: 3/3`, `maxReplicas: 3`, CPU **105% of the 65%
  HPA target**, with `limits: 1 CPU / 1 Gi` per pod. **There is no autoscaling
  headroom.** The fleet saturates and starts dropping real users long before the
  egress bill becomes the story. The doc's "$7,882/mo at 100 connections" implies
  100 connections is survivable-but-expensive; it is not survivable.
- **Mitigating factor, confirmed:** guest sessions are reaped at ~95 s. Trivially
  defeated by reconnecting, and reconnecting is *worse* — each new handshake is a
  fresh subscription build.

**Previous agent's conclusion:** 🔴 P0 finding, but the origin-side fix is
scheduled at **P3-1** (position 17 of 23), with the edge `Origin` allow-list
(C7) as the near-term control.

**My conclusion:** This is the single most dangerous finding in either document
and belongs at **P0-1**. Furthermore, **C7 is close to worthless as a control**:
I demonstrated that a forged `Origin` header is accepted, and any non-browser
client can set any `Origin` it likes. C7 stops a hostile *web page*; it stops
nothing else. Shipping C7 and deferring the origin fix to P3 would create
exactly the false sense of security §17 of the review brief warns about.

**Confidence:** VERY HIGH (reproduced three times, two independent sessions,
plus the original agent's own measurement).

**Recommended fix — origin first, edge second:**

1. **Per-IP concurrent-connection cap** on `/ws` (suggest 5, matching a
   reasonable multi-tab user) and a **handshake rate limit** (suggest 10/min/IP).
   Both must key on `CF-Connecting-IP`, not the socket peer — behind Cloudflare
   the peer is always a Cloudflare edge IP, which is also why
   `sessionAffinity: ClientIP` on the Service is decorative (the doc is right
   about that).
2. **Global session cap** with a friendly close code, sized from the pod's CPU
   budget, so the fleet sheds load rather than degrading.
3. **Inbound message-size cap** on `/ws` (mirror `/pulse`'s 4096) — closes a
   memory-amplification vector that costs nothing to fix.
4. **Scope the guest subscription.** A guest does not need 291 frames/s. Either
   require auth for the full firehose, or give guests a rate-ceiling-coalesced
   subset. This is the only change that removes the cost rather than capping it.
5. **Then** deploy C7 at the edge as defence-in-depth, understanding it is a
   speed bump.
6. Independently: turn on `WS_BOT_PER_USER` + `BOTS_PER_USER_CHANNELS`.
   `ws_bus_messages_total{channel="bots:events"} = 7,924,872` against
   `pulse:events` 495,220 and `room:events` 343,636 confirms `bots:events`
   dominates ingest. **Neither flag is set on the live `st-ws-server`
   Deployment** — I checked; the env has no `WS_*` keys at all.

### 🔴 S2 — `ops.trenchers.ai` origin is directly reachable, bypassing Cloudflare — MISSED BY THE ORIGINAL

**Finding.** `curl -H 'Host: ops.trenchers.ai' http://43.205.159.122/` returns
**307 → `https://ops.trenchers.ai/login?callbackUrl=…` in 57 ms**. The EC2
origin answers directly on port 80. The doc's origin-protection audit covered
only AKS `LoadBalancer` services and so never looked at the two EC2-backed
proxied hostnames.

**Why it matters.** `ops.trenchers.ai` is the highest-privilege surface in the
estate: secrets reveal, the live-trading kill switch, feature-flag mutation, the
whitelist, user administration and 79 MCP tools. Every Cloudflare control the
document proposes — the WAF, the rate limit, bot protection, the empty-UA block,
the exploit-path block — is bypassed by addressing the IP directly.
`ops.trenchers.ai` is also the zone's **largest host by request count**
(769,272/day real).

The application's own auth still stands in front (307 → login), so this is not
an immediate compromise. It is the removal of every perimeter layer from the
place they matter most.

**Previous agent's conclusion:** not examined.

**My conclusion:** 🔴 CRITICAL as a defence-in-depth failure. Confidence: HIGH
(direct probe).

**Recommended fix.** Restrict the EC2 security group's ingress on 80/443 to the
Cloudflare IPv4 + IPv6 ranges (the same list `scripts/gen-cf-source-ranges.sh`
generates for AKS), plus whatever admin CIDR you need for break-glass SSH.
Do the same for `freescout.trenchers.ai` (`15.252.96.10`) — port 80 was filtered
from my vantage point, but confirm it rather than assume it.

### 🔴 S3 — Four AKS services open to `0.0.0.0/0` (the doc's finding) — CONFIRMED

| Service | IP | Direct-probe result | Data |
|---|---|---|---|
| `monitoring/glitchtip-web` | 20.113.8.92 | **200, 28,671 B HTML app** | stack traces, source paths, request context |
| `monitoring/monitoring-grafana` | 9.141.1.24 | **302 → `/login`** | infrastructure metrics, dashboards |
| `chatwoot/chatwoot-web` | 20.79.125.62 | **406** (app responding) | customer support conversations — **PII** |
| `chatwoot/st-support-public` | 9.141.151.255 | **404 JSON** (API live) | support API |

All plaintext HTTP, all bypassing every Cloudflare control. The doc is right and
the fix (P0-4) is right. Note that Grafana and GlitchTip are also *listed in the
`ssl: flexible` config rule*, so authentication to them crosses the public
internet in cleartext — S4 and S3 compound on these two hosts specifically.

**Confidence:** VERY HIGH. **Fix:** `loadBalancerSourceRanges` per P0-4, plus S2.

### 🔴 S4 — `ssl: flexible` — CF↔origin is plaintext (the doc's F3) — CONFIRMED

Confirmed exactly as documented, including the specific Configuration Rule, its
17-hostname expression and its 2026-08-05 timestamp. Confirmed that no origin
has a TLS listener (10 LoadBalancers, all `80/TCP`, no Ingress, no cert-manager).

Traffic that crosses Frankfurt-bound public internet in cleartext today:

```
Browser ──HTTPS──► Cloudflare edge ──HTTP:80──► Azure LB (germanywestcentral) ──► pod
```

- every bearer JWT on every authenticated request
- `POST /solana/submit` — base64 **signed transactions**
- `POST /trade/swap`, `/trade/swap/complete`, `/orders`
- **`GET /ws?token=<JWT>` — the JWT in the request line** (V21), the worst of the
  set because it also lands in every intermediate access log
- Grafana and Chatwoot session credentials

**Nuance the doc gets right and which I want to reinforce:** signed Solana
transactions are not *forgeable* by an observer (they are already signed and
replay is bounded by the recent blockhash), so the confidentiality loss is
mostly **session tokens** and **trade-intent intelligence** — which, on a
trading platform, is itself material: an observer on the CF→Azure path sees
every user's trades before they land.

**Do not flip to Full (Strict).** The doc's warning is correct and I confirm the
prerequisite: there is no `:443` anywhere to flip to.

**Ordered fix, and I endorse the doc's evaluation of the alternative:**
1. Terminate TLS at the origin — either an ingress controller with a free
   **Cloudflare Origin CA** certificate, or **Cloudflare Tunnel**, which removes
   the public IPs entirely, needs no ingress controller or certificate rotation,
   and *also closes S2 and S3 by construction*. Given that three of my four
   origin findings are "a public IP answers directly", Tunnel is the stronger
   option and I would weight it higher than the doc does.
2. Then `ssl: full` on one staging hostname for a week.
3. Then delete the Configuration Rule and add Authenticated Origin Pulls with a
   **custom** certificate (the doc is right that the Global cert only proves
   "some Cloudflare account").
4. If you adopt Tunnel: heed the SBFM/Definitely-Automated interaction — this
   time the citation genuinely applies (see I3).

### 🟠 S5 — Public OpenAPI spec + Swagger UI (the doc's F4) — CONFIRMED, severity adjusted

See **V7**, **V8** and **I8**. Confirmed live: 109,374 bytes, 94 paths,
`/admin/trading/pause` first. Root cause confirmed: `ST__SERVER__ENVIRONMENT`
unset, so `server.environment` defaults to `"development"`.

Down-rated from 🔴 to 🟠 because authorization holds on every route I probed.
Fix risk down-rated from 🟠 to 🟢 because both CORS branches the doc worries
about are provably unreachable (I8).

**Fix:** set `ST__SERVER__ENVIRONMENT: "production"` in
`k8s/frankfurt/apps/st-api.yaml`. One line, `kubectl rollout undo` to reverse.
Validate `/api/docs/openapi.json` → 404 and one CORS smoke test. Skip C4.

**Additional finding the doc did not make:** the same unset variable means any
*future* safety rail keyed on `server.environment` will silently fail open in
production. Today there are only two consumers (`router.rs:1048`, `router.rs:1230`);
the class of bug is the thing to fix.

### 🟠 S6 — Full `import.meta.env` inlined into the production bundle (the doc's F5) — CONFIRMED AND LARGER

Confirmed: `?api-key=b4b818f4…` is in
`beta.trenchers.ai/assets/terminal-chart-CWDfRoCo.js`. The doc's remediation
(rotate + static env map + a `check-no-secrets-in-bundle.mjs` post-build guard)
is correct and V10 confirms removal is free.

**What the doc did not enumerate.** I extracted **52 inlined keys**. Beyond the
Helius key:

| Class | Keys | Assessment |
|---|---|---|
| Public client credentials, correct to ship | `VITE_PRIVY_APP_ID`, `VITE_POSTHOG_KEY`, `VITE_MIXPANEL_TOKEN`, `VITE_GLITCHTIP_DSN`, `VITE_CHATWOOT_WEBSITE_TOKEN`, `VITE_CHATWOOT_INBOX_IDENTIFIER` | ℹ️ fine |
| Genuine secret | `VITE_SOLANA_RPC_URL` (Helius key) | 🟠 rotate |
| **Needs a decision** | `VITE_PRIVY_AUTHORIZATION_KEY_ID` | 🟡 **UNVERIFIED.** If this is the public *identifier* of a Privy authorization key it is fine; if it is key material it is not. Confirm against Privy's docs before dismissing. |
| **Build/deploy internals — new finding** | `VITE_VERCEL_PROJECT_ID`, `VITE_VERCEL_DEPLOYMENT_ID`, `VITE_VERCEL_GIT_REPO_ID`, `VITE_VERCEL_GIT_COMMIT_SHA`, `VITE_VERCEL_GIT_COMMIT_AUTHOR_LOGIN`, `VITE_VERCEL_GIT_COMMIT_MESSAGE`, `VITE_VERCEL_URL`, `VITE_VERCEL_BRANCH_URL`, `VITE_VERCEL_OBSERVABILITY_CLIENT_CONFIG` | 🟡 The private repo's exact commit SHA and PR title are public. Not a vulnerability; it does let an attacker pin the exact code they are attacking. |
| Dead env var | `VITE_CLARITY_PROJECT_ID` | ℹ️ Set in Vercel, **not referenced anywhere in `src/`**, and `clarity.ms` does not appear in the served page. Not a second session recorder today — but delete the variable so nobody wires it up by accident on a wallet-signing app. |

Good news, verified: **`VITE_LOGIN_WHITELIST_BYPASS_TOKEN` is NOT in the
production bundle** (0 occurrences). The dev-bypass mechanism is correctly
absent from prod builds.

**Fix:** as the doc specifies, plus explicitly strip the `VITE_VERCEL_*` family.
Replace the dynamic `import.meta.env[name]` lookup in `src/lib/env.ts:1-5` (and
`pulse-diag.ts:697`) with a static map so Rolldown can tree-shake, and add the
post-build grep to CI.

### 🟡 S7 — `http://localhost:5173` and `:5174` are credentialed CORS origins in production

**Evidence:** live preflight to `POST /trade/swap` with
`Origin: http://localhost:5173` returns
`access-control-allow-origin: http://localhost:5173` and
`access-control-allow-credentials: true`.

Also confirmed **not** exploitable by the usual bypasses: `https://evil.example.com`,
`https://beta.trenchers.ai.evil.com` and `Origin: null` all get no ACAO header.
It is a strict exact-match allowlist.

**Why it matters:** any process a user runs on `localhost:5173` — a malicious npm
`postinstall`, a compromised dev server, a browser extension proxying through a
local page — can make credentialed cross-origin calls to the production trading
API as that logged-in user. The `http://` scheme also means a local network
attacker can serve that origin.

**Previous agent's conclusion:** open question #5, "is this intentional?"

**My conclusion:** whether it is intentional or not, it is a real
credentialed-origin grant on a money API and it should not exist in the
production allowlist. Move it to the dev/staging config. 🟡 MEDIUM.
Confidence: HIGH.

### 🟡 S8 — JWT in the WebSocket query string

`ws.ts:814` puts the bearer token in the URL. Consequences: it lands in
Cloudflare's request records, in any intermediate proxy log, in
`Referer` if the URL ever leaks into a document context, and — because of S4 —
it crosses CF→origin in cleartext. It is also the most plausible OWASP-CRS
trigger in the whole surface (I5).

**Fix:** move the token to the `Sec-WebSocket-Protocol` subprotocol header (the
standard workaround for the browser WebSocket API's lack of custom headers), or
issue a short-lived single-use ticket over HTTPS and pass the ticket instead.
Not urgent; do it when S1's origin work touches the handshake anyway.

### 🟢 S9 — Non-constant-time comparison on the indexer admin/debug tokens

`http_server.rs:2621` — `if presented != Some(expected)`. The doc flags this.
Confirmed. But: it fails closed (404 when no token is configured), the token is
a header not a query param, and a remote timing attack against a string compare
across the public internet *through Cloudflare's edge* is not a realistic
threat. Note that `st-api`'s equivalent (`require_internal_token`,
`middleware.rs:234`) **does** use a constant-time compare, so this is an
inconsistency worth closing for hygiene. 🟢 LOW, fix opportunistically.

### ℹ️ S10 — Positive findings worth recording

Things I tried to break and could not. The original document did not verify
these, and one of them is load-bearing for its own cache recommendation.

- **`Access-Control-Allow-Origin` on `pulse-production` is a literal `*`, not a
  reflection.** I checked with two different `Origin` values — both get `*`.
  This matters: Cloudflare cannot vary the cache key on `Origin` (Enterprise
  only, V27), so an origin that *reflected* `Origin` would create a
  cross-origin cache-poisoning bug the moment you added the doc's cache rules.
  It does not. **The doc's cache plan is safe on this axis — but it never
  checked, and it should have before recommending it.**
- `/img/{mint}` correctly returns `cache-control: no-store` +
  `cf-cache-status: BYPASS` for an unknown mint, so the cached route does not
  pollute the cache with 404s.
- Every authorization boundary I probed holds (I8 table).
- `require_internal_token` is constant-time and fails closed.
- The CORS allowlist resists prefix/suffix/`null` bypasses.
- WS reconnect backoff is jittered; client-side backpressure is a bounded
  256-slot mpsc with keep-latest conflation. The doc says both; I found nothing
  contradicting either.

---

## Critical Reliability Findings

### 🟠 R1 — No autoscaling headroom on either public tier — MISSED BY THE ORIGINAL

```
NAME           REFERENCE                 TARGETS        MINPODS MAXPODS REPLICAS
st-api         Deployment/st-api         cpu: 162%/65%     1       3        3
st-ws-server   Deployment/st-ws-server   cpu: 105%/65%     1       3        3
```

Both are at `maxReplicas` and above target. Prometheus over 12 h shows `st-api`
at 0.3–2.36 cores and `st-ws-server` at 0.15–1.09 cores across the fleet, with
`st-api` above target for most of the window. `st-ws-server` limits are
`1 CPU / 1 Gi` per pod.

**Three conclusions follow, and all three revise the original document:**

1. **The origin p95 is partly saturation, not intrinsic slowness.** The doc
   concludes "a p95 of 676 ms at the origin is the dominant latency term…
   Cloudflare cannot fix this" and moves on. I measure p95 **0.629 s** (matching
   theirs) — but a service pinned at max replicas with 162% CPU utilisation is
   queueing. Raising `maxReplicas` is a far cheaper first move than any of the
   application work the doc implies, and it should be tested before concluding
   the latency is intrinsic.
2. **F2's blast radius is availability, not just cost** (see S1).
3. **Any edge change that *increases* origin load is dangerous right now.** This
   cuts the other way from the doc's caution: cache rules (P1-2) *reduce* origin
   load and should be moved **earlier**, not left behind the WAF rollout.

**Fix:** raise `maxReplicas` (and revisit `requests`) on both HPAs; confirm the
`apparm` node pool can absorb it (autoscale 1→3 per `architect/apparm.md`). Then
re-measure origin p95 before drawing conclusions about application latency.

### 🟡 R2 — `st-indexerd` is a single replica with `Recreate` and no PDB

The doc states this and calls it "by design", which matches
`architect/dataarm4.md` / `indexer-dataarm8-migration`. I confirm `replicas: 1`.
Recording it here because it is the availability floor for *all* market data and
it is invisible in the Cloudflare framing: no edge configuration mitigates it,
and standalone Health Checks (which I do endorse, see below) will detect it but
cannot route around it.

### 🟡 R3 — Break-glass is documented but not rehearsed

The doc's rollback table proposes "widen `loadBalancerSourceRanges` to
`0.0.0.0/0` temporarily" during a Cloudflare incident. That is the right
mechanism, but with `ssl: flexible` today it is also the mechanism that would
expose plaintext origins to the internet during exactly the moment nobody is
watching. After S4 is fixed this is fine. Before then, write the runbook to say
"widen to `0.0.0.0/0` **and** accept that origins are plaintext for the
duration", so the decision is made calmly rather than at 3 a.m.

### ℹ️ R4 — The doc's expired-JWT reconnect-loop analysis

The doc describes a self-amplifying reconnect loop: the server sends
`auth_expired`, the FE dispatcher has no `error` branch so it is dropped, and
receiving it refreshes `lastMessageAt` — satisfying the very watchdog meant to
catch a dead session. I confirmed the server side (`ws_route.rs` sends
`AUTH_EXPIRED_NOTICE`) but did not trace the FE dispatcher end-to-end.
**PARTIALLY VERIFIED.** The mechanism is plausible and the doc's quantification
(176 expired-token upgrades / 24 h) is consistent with the live
`ws_sessions_auth_total{outcome="expired_token"}` counter I read. Treat as real
and fix it; it is cheap.

---

## Critical Performance Findings

### ✅ P1 — The Pro India re-homing is real and is delivered

See §Latency Benchmark Review. Verified at population scale.

### 🟠 P2 — HTTP/3 is off (I4)

Free, zero-risk, and aimed squarely at the exact user population the Pro
purchase was for. Turn it on and watch the H3 share and TTFB.

### 🟡 P3 — Delhi's backhaul to Frankfurt is ~120 ms worse than Mumbai's

Last 6 h, Indian traffic on the two production API hosts:

| Colo | Share | edge TTFB p50 |
|---|---:|---:|
| **DEL** | **69.9%** | **292 ms** |
| BOM | 24.9% | **169 ms** |
| FRA | 3.1% | 44 ms |
| SIN | 0.9% | 465 ms |

70% of Indian users land on DEL, which is the *slower* of the two Indian colos
to Frankfurt by ~120 ms. Nothing on Pro exposes colo selection. The levers are
Argo (WS-incompatible, and irrelevant for HTTP at 1.6 GB/day) or a regional
origin. Record it as the ceiling on further latency work: **~170 ms is the floor
for an Indian user against a Frankfurt origin**, and you are at 292 ms.

### 🟡 P4 — Cache is the biggest remaining Cloudflare-addressable win, and it is now *more* urgent, not less

Because of R1, cache rules do double duty: they cut Indian TTFB from ~290 ms to
a ~10 ms edge hit **and** they take load off a saturated origin. The doc puts
this at P1-2 behind the WAF; I move it ahead.

---

## WebSocket Review

**Verdict: keep WebSocket on Cloudflare. The doc's structural analysis is correct.**

| Claim | Verdict |
|---|---|
| Nothing in the code fights the proxy; server pings every 30 s so the socket is never idle | **VERIFIED** — my 30 s session had a max inter-frame gap of **0.58 s**. Idle timeouts are irrelevant. |
| Cloudflare's WS idle timeout is undocumented; the folkloric "~100 s" is not in the docs | **VERIFIED** verbatim (V25). The doc is right to have called this out. |
| WAF gates *who opens* a socket, never *what flows through it* | **VERIFIED** verbatim (V24). Message-rate abuse is an origin problem. Correct and important. |
| Auth is validated before upgrade, so path-based edge rules are meaningful | **VERIFIED** — but the server downgrades rather than rejects, so "meaningful" only in the sense that the edge can block the upgrade. |
| No permessage-deflate is deliberate and correct (app-level DEFLATE compressed once, shared as `Arc`) | **VERIFIED** by inspection; strictly better at this fanout. Cloudflare adds nothing here. |
| Redis pub/sub uses `unbounded_channel()` — the pattern that OOM-killed st-api | **VERIFIED** as a pattern; risk assessment (low here) is reasonable. |
| `sessionAffinity: ClientIP` is decorative behind Cloudflare | **VERIFIED** — and this is the same reason any origin-side per-IP cap must key on `CF-Connecting-IP`. |
| `WS_BOT_PER_USER` / `BOTS_PER_USER_CHANNELS` built and off in prod | **VERIFIED** — the live Deployment has no `WS_*` env keys at all. `bots:events` = 7.92 M of ~9.0 M bus messages ≈ **88%**, matching the doc. |
| C7 (edge `Origin` allow-list) is the F2 fix | **DISAGREE.** I bypassed the check it implements by sending `Origin: https://evil.example.com` and being accepted. C7 is defence-in-depth against hostile web pages only. Deploy it, but never as the fix. |
| F2 severity is primarily disclosure | **DISAGREE.** 100% of guest frames are public market data. The impact is cost and availability (S1). |

**Corrected WS fix stack** (origin work is not optional and is not P3):

| Order | Layer | Change |
|---|---|---|
| 1 | Origin | Inbound message-size cap on `/ws` (mirror `/pulse`'s 4096). Trivial, closes memory amplification. |
| 2 | Origin | Per-IP concurrent-connection cap + handshake rate limit, keyed on `CF-Connecting-IP`. |
| 3 | Origin | Global session cap with graceful shed. |
| 4 | Origin | `Origin` allow-list on the upgrade handler (rejects, does not downgrade). |
| 5 | Origin | Scope or authenticate the guest firehose — the only change that removes the 530 KiB/s rather than capping it. |
| 6 | Edge | C1 (skip SBFM for `/ws`) **before** enabling SBFM anywhere. |
| 7 | Edge | C7 `Origin` allow-list, `managed_challenge` → `block` after soak. |
| 8 | Ops | `WS_BOT_PER_USER=1` + `BOTS_PER_USER_CHANNELS` — −88% per-pod Redis ingest, which also buys back CPU headroom against R1. |

---

## 504 Investigation

The review brief asks for a root cause rather than "unknown". Here it is: **the
504s are not real.**

### The two datasets disagree, and one of them is authoritative

For **2026-08-30 00:00–24:00 UTC**, same zone, same window:

| Dataset | Total rows | 504s |
|---|---:|---:|
| `httpRequests1dGroups` (unsampled, backs the dashboard Traffic page) | 1,790,903 | **0** |
| `httpRequestsAdaptiveGroups` (sampled) | 2,326,504 | ~525,084 |

The unsampled dataset carries **28 distinct status codes** including every
Cloudflare-generated origin error — 522 (1,382), 521 (280), 520 (4), 524 (3),
525 (1). It is demonstrably not suppressing CF-generated failures. It contains
no 504s at all.

### Splitting the adaptive dataset reconciles them exactly

| Adaptive subset (Aug 30) | Rows | Status distribution |
|---|---:|---|
| `clientRequestHTTPProtocol = "UNK"` | 535,977 | 504: **525,084** · 404: 10,689 · 499: 163 · 200: 23 · 204: 18 |
| `clientRequestHTTPProtocol != "UNK"` | **1,790,527** | 200: 1,750,816 · 404: 27,996 · 204: 1,941 · 101: 1,796 · 522: 1,436 · … **no 504** |
| Unsampled `1dGroups` for comparison | **1,790,903** | 200: 1,751,661 · 404: 27,649 · 204: 2,006 · 101: 1,793 · 522: 1,382 · … **no 504** |

Non-`UNK` adaptive rows reproduce the unsampled dataset to **0.02%** on the
total and match on every individual status code. The `UNK` rows are a disjoint
record class, and they are ~98% "504".

### The phantom rows carry the signature of records that never happened

| Field | Phantom "504" | Real 200 |
|---|---|---|
| `clientRequestHTTPProtocol` | `UNK` | `HTTP/2` / `HTTP/3` |
| `originResponseStatus` | `0` | 200 |
| `originResponseDurationMs` | **`-1`** (no origin request made) | 183–1,068 ms |
| `edgeTimeToFirstByteMs` | 1.5–8 ms | 35–981 ms |
| `edgeResponseContentTypeName` | `empty` | `json` |
| `userAgentBrowser` | `Unknown` | Chrome / Safari / Edge |
| `cacheStatus` | `miss` | `dynamic` |

A genuine gateway timeout has a **large positive** origin duration. `-1` is the
sentinel for "the edge never issued an origin request".

### They pair 1:1 with real traffic

`pulse-production`, last 24 h, top rows by ASN/colo:

| Population | Phantom "504" | Real 200 |
|---|---:|---:|
| IN / SIN / Airtel | **56,492** | **56,497** (HTTP/3) |
| US / DFW / Comcast | 19,906 | 17,894 |
| CA / YYZ / TELUS | 10,138 | 13,153 (H2 + H3) |
| IN / DEL / Airtel | 8,655 | 10,146 |
| IN / SIN / Vodafone | 7,274 | 7,986 |
| EG / MRS / TE-AS | 6,028 | 6,573 |

56,492 against 56,497 is not a coincidence at that precision.

### The phantom rate tracks protocol, not origin

| Host | Protocol mix | Phantom rate | Origin |
|---|---|---:|---|
| `ops.trenchers.ai` | 99.6% HTTP/1.1 | **0.1%** | AWS EC2, Mumbai |
| `pulse-production` | 100% H2/H3 | **46.0%** | Azure, Frankfurt |
| `api-production` | 99.7% H2/H3 | **25.6%** | Azure, Frankfurt |
| `api-dev` | H2/H3 | 25.1% | Azure, Frankfurt |
| `grafana` | mixed | 13.7% | Azure, Frankfurt |
| `franktrench-*` aliases | H1-dominated | 0.0–0.4% | **same Azure IPs as prod** |

The last row is decisive against every origin-side hypothesis: `franktrench-api`
and `api-production` resolve to the **same IP** (`4.182.3.94`) and the same
Azure LB, and show 0.2% vs 25.6%. The variable is the client protocol, not the
origin.

### Client reproduction

105 sequential requests through Cloudflare to `pulse-production`
(`/pulse/new`, `/discover/top`) across HTTP/1.1 and HTTP/2: **105 × HTTP 200,
zero errors.** (Local `curl` lacks HTTP/3 support, so H3 could not be tested
client-side — noted as a gap, though the dataset reconciliation makes it moot.)

### Alternative hypotheses, tested and eliminated

| Hypothesis (from the review brief) | Verdict |
|---|---|
| Origin logs miss timed-out requests | **True as a criticism of the doc's method** (the logging middleware runs after the handler returns) — but irrelevant: the unsampled edge dataset independently shows zero 504s. |
| Azure LB / connection exhaustion / ephemeral ports | **Eliminated** — `franktrench-api` and `api-production` share the LB and differ 100×. |
| Connection reuse against a plaintext origin (the doc's leading hypothesis, tied to F3) | **Eliminated** — same reason, plus `ops.trenchers.ai` is also `ssl: flexible` and shows 0.1%. |
| Origin timeout on expensive ClickHouse queries for hot mints | **Eliminated** — `originResponseDurationMs = -1` means no origin request was made. |
| Backend queueing / DB / Redis saturation | **Eliminated** — same. |
| Health checks, retries, bots | **Eliminated** — `userAgentBrowser` distribution mirrors real users, and phantoms pair 1:1 with real 200s. |
| Cloudflare `proxy_read_timeout` (125 s, not editable below Enterprise) | **Eliminated** — phantom TTFB is 1.5–8 ms, not 125 s. |

### Recommended diagnostic plan (much shorter than the original's)

1. **Nothing operational.** Stop treating this as an incident.
2. Fix every dashboard, alert and report that reads 5xx from
   `httpRequestsAdaptiveGroups` to add `clientRequestHTTPProtocol != "UNK"`, or
   to read `httpRequests1dGroups` / `httpRequests1hGroups` instead. If the ops
   dashboard's planned daily GraphQL pull (the doc's observability
   recommendation) is written against the adaptive dataset, it will page you on
   a 47% failure rate that does not exist.
3. Optionally file a Cloudflare support ticket with the reconciliation table
   above to learn what `UNK` rows are. Low priority.
4. **Keep** the doc's step 5 (`ssl: full` on one staging hostname) — but as the
   first step of the origin-TLS project, not as 504 diagnosis.

**One residual caveat, stated honestly.** My conclusion rests on
`httpRequests1dGroups` being a complete request log. That is Cloudflare's
documented zone-analytics dataset and it contains the full spectrum of
CF-generated 5xx codes, which is strong evidence for completeness. The
independent corroboration — 105/105 client successes, the `-1` origin-duration
sentinel, the 1:1 pairing, the protocol correlation, the identical-origin
`franktrench-*` control, and the fact that a 47% failure rate on a live trading
terminal would be immediately obvious to every user — makes the conclusion safe
to act on.

---

## TLS Review

### Actual path today

```
Browser
   │  HTTPS  (TLS 1.2 min, TLS 1.3 on, Universal LE cert covering apex + *.trenchers.ai,
   │          always_use_https on, HSTS NOT set at edge, 0-RTT off, HTTP/3 OFF)
   ▼
Cloudflare edge  (104.26.x / 172.67.72.57 — Airtel-peered Indian prefixes)
   │  Config Rule set_config { ssl: flexible } on 17 hostnames
   │  ═══> HTTP, port 80, CLEARTEXT, across the public internet to Germany
   ▼
Azure LoadBalancer :80  (germanywestcentral)   ── 10 services, ALL port 80 only
   │  no Ingress controller, no cert-manager, no TLS listener anywhere
   ▼
pod
```

Zone default `ssl` is `full`; the Configuration Rule overrides it to `flexible`
for every hostname that actually carries traffic. `automatic_https_rewrites` is
`off` and `opportunistic_encryption` is `on` — neither changes the origin leg.

**Which hostnames:** all 17 in the rule —
`ops`, `api-staging`, `ws-staging`, `pulse-staging`, `api-dev`, `ws-dev`,
`pulse-dev`, `api-production`, `ws-production`, `pulse-production`,
`franktrench-api`, `franktrench-ws`, `franktrench-pulse`, `grafana`,
`glitchtip`, `chatwoot`, `freescout`. Prod and staging are **not** different —
they are all flexible. Three of them (`*-staging`) have **no DNS record** and
are dead entries in the rule.

**What actually traverses HTTP:** see S4. Including the JWT-in-URL case.

**Is Full (Strict) immediately possible? No.** There is no `:443` to connect to.
Required infrastructure, in order: (1) a TLS terminator — ingress controller +
Cloudflare Origin CA cert, or Cloudflare Tunnel; (2) `ssl: full` on one staging
hostname for a week; (3) delete the Config Rule; (4) Authenticated Origin Pulls
with a **custom** certificate.

I endorse the doc's analysis and weight **Cloudflare Tunnel higher than it
does**, because Tunnel simultaneously closes S2, S3 and S4 and removes the
public-IP class of finding entirely. Its cost — a `cloudflared` deployment and a
new failure domain — is real but bounded, and it removes certificate rotation
from the ops burden permanently.

### Other TLS/DNS items

| Item | State | My finding |
|---|---|---|
| DNSSEC | `status: pending`, no DS at registry, no AD flag | **VERIFIED.** Publish the DS record at the registrar. Note the internal memory claiming DNSSEC is enabled is wrong. |
| HSTS at edge | `enabled: false, max_age: 0` | **VERIFIED.** The FE already sends `max-age=63072000; includeSubDomains; preload` from Vercel; the proxied API hosts send nothing. |
| Universal certificate | active, Let's Encrypt, 90 d, apex + `*.trenchers.ai` | Fine. |
| `min_tls_version` / `tls_1_3` | 1.2 / on | Good. |
| `0rtt` | off | Safe to enable — the doc's correction is right: Cloudflare restricts 0-RTT early data to GET/HEAD/OPTIONS, so a trade POST can never travel as replayable early data. |
| `http3` | **off** | 🟠 turn it on (I4). |
| Dead hostnames in config | `main`, `alpha` (both 404, both carry a cache rule); `api-staging`/`ws-staging`/`pulse-staging` (no DNS, in the SSL rule); `assets` (broken R2 CNAME); `freescout` (proxied, origin unreachable through CF); `prakhar`, `gama`, `abhi` (proxied/DNS-only Vercel previews the doc never mentions) | Clean all of it. `prakhar.trenchers.ai` is **proxied** and returns Vercel `DEPLOYMENT_NOT_FOUND` — an abandoned preview host holding a live proxy record. |

---

## WAF Review

### Where I agree with the original

- Custom rules run **before** rate limiting, managed rules and SBFM, so a single
  `skip` can exempt a path from all three. Phase order verified against
  Cloudflare's `phases-list`.
- Pro: 20 custom rules, **no regex** (Business+), no `log` action (Enterprise),
  no `cf.waf.score` (Business+). All verified.
- The three existing rules are sensible and their inline documentation
  (especially the Telegram empty-UA exception) is exemplary.
- Rollout order — Cloudflare Managed → Exposed Credentials → OWASP last — is right.
- Exposed Credentials Check is high-value on a Privy-auth platform, especially
  now that the login allowlist is deliberately down (X4).

### Where I disagree — C2 and C3 must not ship as written

| Rule | What it does | My verdict |
|---|---|---|
| **C2** | `skip` → `http_request_firewall_managed` for **all** of `/trade/*` and `/solana/*` on `api-production` | 🔴 **Reject.** This removes the managed WAF from the money path — signed-transaction relay, swap execution, order placement. That is the highest-value target in the system. |
| **C3** | `skip` → `http_request_firewall_managed` for **all** of `/terminal/*`, `/pulse/*`, `/img/*` on the pulse hosts | 🔴 **Reject.** That is ~100% of `pulse-production`'s traffic. You would deploy a WAF and then exempt the entire host from it. |

The justification for both is the base58 false-positive risk, which I5 shows is
essentially nonexistent — base58 is strictly alphanumeric and cannot match CRS
injection signatures. The document has invented a preventive measure with a
large, certain security cost against a speculative, near-zero risk. This is the
exact anti-pattern §17 of the review brief names.

### Corrected WAF strategy

**Principle: never skip a phase for a path class. Skip individual rule IDs, and
only after you have seen them fire.**

1. **Deploy the Cloudflare Managed Ruleset at default.** Low false-positive
   profile by design. Do not pre-emptively skip anything.
2. **Soak 72 h.** Watch Security Events (24 h, sampled) and Security Analytics
   (7 d). Because there is no `log` action on Pro, run a **synthetic trade
   canary** during the soak: submit a real end-to-end swap and one
   `/solana/submit` on a low-value wallet, at intervals, and alert on a non-200.
   That gives you the signal the missing `log` action would have.
3. **If, and only if, a rule fires on legitimate traffic,** add a WAF *exception*
   scoped to that **rule ID** and that path — not a phase skip. Pro supports
   rule-level overrides within the managed-ruleset execute rule.
4. **Deploy Exposed Credentials Check.** No trade-path interaction.
5. **Deploy OWASP Core at PL1, threshold Low (60), last.** Soak 72 h with the
   canary running. Tighten only after clean.
6. **Deploy C1 (skip SBFM for `/ws`) before enabling SBFM.** Keep this one — but
   for the correct reason (the 101 upgrade is a challengeable HTTP request), and
   validate empirically via `ws_connections_total`.
7. **Keep C4/C5/C6 as written** — they are pure blocks of surfaces that should
   never be public. Two caveats:
   - **C4** (`/api/docs`, `/api/swagger`) becomes redundant the moment
     `ST__SERVER__ENVIRONMENT=production` ships. Since I8 shows that change is
     safe, just ship the env var and skip C4 rather than accumulating a
     permanent edge rule that hides a config bug.
   - **C6** blocking `/internal/*`: I verified the premise —
     `k8s/frankfurt/apps/st-ai.yaml` points st-ai at `http://st-api` (cluster
     DNS), so no legitimate `/internal/*` traffic traverses Cloudflare. Safe.
     But note the routes already fail closed with a constant-time 403 (V19), so
     C6 is defence-in-depth on a boundary that is already correct — which is
     fine, and is the right relationship between edge and application.
8. **C5** (`/metrics`, `/healthz`, `/backfill/status`): ship it, **and** fix the
   origin. `st-api` already serves `/metrics` on a dedicated internal listener
   (`metrics_port`, TRE-947); `st-ws-server` does not (V5). Port the same pattern
   to `st-ws-server`. The edge rule is the stopgap; the internal listener is the
   fix. Note `/healthz` and `/backfill/status` will need an in-cluster path for
   the Azure LB health probe (`168.63.129.16`) and Prometheus — those do not go
   through Cloudflare, so the edge block is safe.

**Budget after corrections:** 3 existing + C1 + C5 + C6 + C7 = **7 of 20**.
Comfortable.

---

## Rate Limiting Review

### Constraints, verified

Pro: **2 rules**, **IP-only** keying, period **≤ 60 s**, `mitigation_timeout`
≤ 1 h, and — per Cloudflare's `request-rate` docs — **per-datacenter counters**
(`cf.colo.id` is mandatory in the characteristics; the live rule already has it).

### Problems with the proposed R1/R2

| Issue | Assessment |
|---|---|
| **Thresholds were sized from inflated traffic data** | R1 is justified as "pulse is the chatty one (1.77 M req/day)". Real: **236,769/day = 2.74 req/s** across *all* users (I2). R2's "5 req/s per IP; whole platform does 9.2 req/s" is closer to right but the platform figure is the Prometheus one, not the edge one. **Re-derive both thresholds from the unsampled dataset before deploying.** |
| **Per-datacenter counters + a re-homed zone** | Now that Indian traffic is split DEL 70% / BOM 25%, a single Indian user's requests are counted in **two independent budgets**, and a user who roams between them effectively gets 2× the limit. The doc flags this; with the new colo split it matters more. Size generously and accept the leakage. |
| **NAT / carrier-grade NAT** | Indian mobile carriers (Airtel, Jio, Vi) heavily use CGNAT. A single public IP can front thousands of subscribers. Airtel is your largest ASN. **IP-only keying on Pro means one abusive subscriber can rate-limit an entire carrier NAT pool of legitimate users.** This is the concrete form of the 2026-07-11 incident, and it is the strongest argument for keeping edge limits loose and putting the real limits in the application. |
| **Attackers rotate IPs; users cannot** | Per-IP limiting on Pro is an anti-scraping and anti-accident control, not an anti-adversary control. It raises the cost of naive abuse and does nothing against a distributed one. Budget it accordingly. |
| **No auth-endpoint limit** | The doc accepts st-api's in-app `/auth/privy` + `/auth/refresh` throttle as the auth control. That is the right call **and it just became more important**: with `LOGIN_WHITELIST_ENFORCED=false` (X4), account creation is open, so `/auth/privy` is now a registration endpoint as well as a login endpoint. Verify that throttle's threshold explicitly. |
| **Prerequisite ordering is right** | The four ungated FE pollers (V22) and the missing `API_BASE_URL` 429 gate are genuine and must be fixed before R2. I confirm both. |

### Corrected division of responsibility

| Control | Where it belongs | Why |
|---|---|---|
| Coarse per-IP flood protection | **Cloudflare** (R1/R2) | Cheap, absorbs volumetric noise before it costs origin CPU — which matters given R1 (no headroom). |
| Per-**user** request limits | **Application** | Cloudflare cannot key on identity below Enterprise. |
| Per-user **trade** limits | **Application** — already exists (`TRADE_RATE_LIMIT_MAX: 60` on the live Deployment) | Money endpoints must never depend on an edge control that a distributed attacker bypasses and a CGNAT user trips. |
| **Idempotency** on trade submission | **Application** | A rate limit is not a substitute for idempotency. `ST_TRADE_SUBMIT_BOUNDARY: 1` is set in prod; confirm it provides duplicate-submission protection rather than only a tracing boundary. Cloudflare's `block` action returns a 429 the client may retry — under a rate limit, a client-side retry of an in-flight trade is exactly the double-submission scenario. This is the most important trading-specific point in this section and neither document raises it. |
| WS connection limits | **Application** (S1), edge as backstop | Rate-limiting rules would need a 3rd rule (Business+); use custom rule C7 instead, as the doc correctly notes — custom rules do not consume the 2-rule cap. |

**Also:** the doc is right that a 429 from Cloudflare carries **no CORS headers**,
so the browser reports it as a network failure and the FE cannot distinguish
"rate limited" from "offline". That is what produced the console-spam and
lost-candles incident. It is an argument for `managed_challenge` over `block` on
R2 — but note `mitigation_timeout` **must be `0`** with a challenge action on
Pro (verified in the parameters docs).

---

## Bot Protection Review

| Claim | Verdict |
|---|---|
| Pro gives "Definitely automated" only; "Likely automated" is Business+ | **VERIFIED** |
| SBFM can be skipped by a custom rule with the `skip` action | **VERIFIED** verbatim |
| "Cloudflare explicitly documents that SBFM breaks WebSocket handshakes" | **INCORRECT** — the cited warning is about Cloudflare **Tunnel** (I3) |
| "Cloudflare documents: you must not run JS Detections on websocket endpoints" | **UNVERIFIED** — not on either bots page I fetched; possibly on the rules-language field reference |
| Static-resource protection is irrelevant because the app is not proxied | **VERIFIED** (V16) |

**The allow-listing step is the important one and the doc gets it right.** Before
enabling anything, enumerate: the ops box (`43.205.159.122`), the Azure LB health
probe (`168.63.129.16`), Prometheus/blackbox, the Telegram webhook (already has
a UA exception in the existing empty-UA rule), GlitchTip and Chatwoot webhooks,
and any uptime monitor.

**One addition:** the `franktrench-*` aliases and `ops.trenchers.ai` carry
almost entirely HTTP/1.1 traffic with programmatic user agents. Enabling SBFM
in `block` mode without allow-listing them first would break the ops dashboard
and the alert bridges. Start at **Managed Challenge**, not Block, and soak.

**Current SBFM state remains UNVERIFIED** — the token lacks Bot Management
scope. Check the dashboard before touching anything.

---

## Cache Review

### Baseline, corrected

**0.40% of bytes / 0.83% of requests** cached over 14 days (4.75 GB of 1,177.8 GB;
162,269 of 19,560,303 requests). The doc's 0.31% is the same story with a
slightly different window.

**Root cause confirmed and it is entirely in the backend:** `Cache-Control` is
set on exactly one route family. Cloudflare does not cache JSON by default. The
doc is right.

### Cache safety — I endorse the doc's rules and add two verifications it skipped

The doc's non-negotiables are correct:

- Cache-key customisation is **Enterprise-only** (V27), so you cannot key on
  `Authorization` or a cookie. Therefore **only cache routes that are
  unauthenticated for every caller.**
- Never put a cache rule on `api-production` except an explicit **Bypass** — it
  serves authenticated and public JSON on one hostname.
- Never set an explicit Edge TTL on a rule that could match an authenticated
  path — an explicit Edge TTL *strips* `Set-Cookie` and caches the response.

**What the doc asserted but did not verify, and I did:**

1. **`pulse-production` has no auth layer at all.** Confirmed in source:
   `CorsLayer::permissive()` at `http_server.rs:2860`, no auth middleware in the
   router. The only guarded routes are `/admin/recompute` (`X-Admin-Token`) and a
   debug route (`X-Debug-Token`), both of which the Bypass/block rules cover.
2. **`Access-Control-Allow-Origin` is a literal `*`, not a reflection** (S10). If
   it had been a reflection, the doc's cache plan would have introduced a
   cross-origin cache-poisoning bug on day one, because Cloudflare cannot vary
   the cache key on `Origin`. **This should have been checked before the plan was
   written, not after.**

### The `User A → cache → User B` test

For every route in the proposed SHORT/MEDIUM/LONG tiers, all three must hold:

1. The route is on `pulse-production` / `franktrench-pulse` (no auth layer). ✅
2. The response body contains no caller-derived data — no wallet, no user id, no
   personalisation. **Verify per route; do not assume.** `/portfolio/*` takes
   `?wallet=` as a query param and is on `api-production` — it must never be
   cached, and the Bypass rule must land before any Cache Everything rule.
3. The response carries no `Set-Cookie` and no varying `Access-Control-Allow-Origin`. ✅

### Corrected recommendations

- **Move cache work ahead of the WAF work.** Because of R1, cache hits are the
  cheapest available capacity relief as well as the biggest latency win.
- **Start with a Bypass rule on `api-production`**, before any positive cache
  rule anywhere. Fail-safe first.
- Then `/pulse/new` + `/discover/*` at **5 s edge TTL, 0 browser TTL**, measure
  for 24 h, then extend. The FE polls `/pulse/new` every 2 s per tab, so even
  5 s collapses most of it.
- **Re-verify every route in the doc's tier table against the live router.**
  `/price/sol` is a 404 (I7); assume others may be too.
- Add `Cache-Control: private, no-store` on every authenticated `st-api`
  response in code. Today `st-api` sets essentially no `Cache-Control` at all,
  which means the *only* thing standing between an authenticated response and
  the cache is the absence of a cache rule. That is one mistaken rule away from
  a catastrophe. Do this **before** adding any cache rule to the zone.
- Enable **Smart Tiered Cache** (free, all plans).
- Delete the two cache rules pointing at `main`/`alpha`.
- Validation gate, exactly as the doc specifies and worth repeating:
  `curl -sI -H 'Authorization: Bearer …' .../portfolio` must **always** return
  `cf-cache-status: DYNAMIC` or `BYPASS`. Automate this as a recurring check,
  not a one-off.

---

## Origin Protection Review

`Internet → Origin` is still possible for **6 of 11** public endpoints.

| Service | Public IP | Port | Protocol | Auth at origin | Data | Reachable direct? | Risk | Action |
|---|---|---|---|---|---|---|---|---|
| `trenchers/st-api` | 4.182.3.94 | 80 | HTTP | JWT / ops token / internal token | trading API | **No** (filtered) | — | Keep. Add TLS (S4). |
| `trenchers/st-ws-server` | 20.113.126.88 | 80 | HTTP | **none on `/ws`** | public market stream + `/metrics` | **No** (filtered) | — | Keep. Fix `/metrics` listener + S1. |
| `trenchers/st-indexerd` | 4.182.101.29 | 80 | HTTP | none (admin token on 2 routes) | public market data | **No** (filtered) | — | Keep. |
| `staging/st-api`, `st-indexerd`, `st-ws-server` | 20.170.70.19, 4.182.168.161, 20.79.94.251 | 80 | HTTP | as prod | staging | **No** (locked, 15 CIDRs) | — | Keep. |
| **`chatwoot/chatwoot-web`** | 20.79.125.62 | 80 | HTTP | app login | **customer PII** | **YES — 406, app live** | 🔴 | `loadBalancerSourceRanges` |
| **`chatwoot/st-support-public`** | 9.141.151.255 | 80 | HTTP | app | support API | **YES — 404 JSON** | 🔴 | `loadBalancerSourceRanges` |
| **`monitoring/glitchtip-web`** | 20.113.8.92 | 80 | HTTP | app login | **stack traces, source paths** | **YES — 200 HTML** | 🔴 | `loadBalancerSourceRanges` |
| **`monitoring/monitoring-grafana`** | 9.141.1.24 | 80 | HTTP | app login | infra metrics | **YES — 302 /login** | 🔴 | `loadBalancerSourceRanges` |
| **`ops.trenchers.ai` (EC2)** | 43.205.159.122 | 80 | HTTP | NextAuth | **secrets, kill switch, flags, 79 MCP tools** | **YES — 307 /login, 57 ms** | 🔴 **highest** | **EC2 security group → CF ranges** |
| `freescout.trenchers.ai` (EC2) | 15.252.96.10 | 80 | HTTP | app | support eval | No on :80 from my vantage | 🟡 | Verify the security group explicitly |

**The `loadBalancerSourceRanges` mechanism works** — all six locked services
dropped my packets (8 s timeout, no RST), confirming a filter rather than a
closed port.

**Two additions to the doc's plan:**

- Extend origin lockdown to the **EC2-backed** hosts (S2). The doc's mental model
  was "AKS services"; the zone has two AWS origins.
- **Add IPv6.** `scripts/gen-cf-source-ranges.sh` produces 15 IPv4 CIDRs. If any
  origin ever gets an AAAA record or a dual-stack LB, the IPv4-only allowlist
  silently stops being a boundary. Generate both lists now.
- **Automate the refresh.** Cloudflare's IP ranges change. A stale allowlist
  either breaks production or silently widens. Put the regeneration in CI with a
  diff alert.

---

## Cloudflare Plan / Feature Verification

| Feature | On Pro? | Included / Add-on | Required for Trenchers? | Recommendation |
|---|---|---|---|---|
| WAF custom rules (20, no regex) | ✅ | Included | Yes | Deploy C1, C5, C6, C7. **Not** C2/C3. Skip C4 in favour of the env var. |
| Cloudflare Managed Ruleset | ✅ | Included | Yes | Deploy first, at default, no pre-emptive skips |
| OWASP Core Ruleset (PL1–PL4) | ✅ | Included | Yes, eventually | PL1 / threshold Low (60), last, with a trade canary running |
| Exposed Credentials Check | ✅ | Included | **Yes — more so now** that registration is open (X4) | Deploy |
| WAF attack score (`cf.waf.score`) | ❌ | Business+ | No | Skip |
| `log` action | ❌ | Enterprise | Would help | Substitute: synthetic trade canary + Security Analytics |
| Rate limiting (2 rules, IP-only, ≤60 s) | ✅ | Included | Yes | R1/R2, thresholds **re-derived** from unsampled data |
| Super Bot Fight Mode (definitely-automated only) | ✅ | Included | Marginal | Managed Challenge, after C1 + allow-listing. Low priority. |
| "Likely automated" bots | ❌ | Business+ | No | Skip |
| JavaScript Detections | ✅ | Included | **No** | Leave off — API + WebSocket surface |
| Transform Rules (25 combined, no regex) | ✅ | Included | Yes | Security headers on proxied API hosts. **XFO must be `SAMEORIGIN` and must replace, not append** — the doc's warning about the TradingView same-origin iframe is a real, previously-experienced outage. |
| Cache Rules (25) | ✅ | Included | **Yes — highest CF-addressable value** | Bypass first, then SHORT tier |
| Cache key customisation | ❌ | Enterprise | Would help | **Constrains the whole cache design** — only cache universally-public routes |
| Smart Tiered Cache | ✅ | Included, all plans | Yes | Enable |
| Cache Reserve | ❌ | Smart Shield Advanced | No | Skip |
| Snippets (25, 5 ms CPU) | ✅ | Included | No | Hold in reserve |
| Workers | ✅ | Account-level; Free 100k/day, Paid $5/mo | **No** | Delete the dead `infra/cloudflare-worker/` (targets `edge.trenchers.ai`, which does not resolve). Revisit only for Trace Events Logpush. |
| Zone Lockdown (3 rules) | ✅ | Included | Yes | Lock the ops-token admin paths to the ops IP |
| IP Access Rules (50k, no country blocking) | ✅ | Included | Marginal | Available if needed |
| User-Agent Blocking (50) | ✅ | Included | No | Already covered by the empty-UA custom rule |
| Health Checks (standalone, 10) | ✅ | Included | **Yes** | `/health` (st-api), `/ready` (st-ws), `/healthz` (indexer). External availability signal independent of in-cluster Prometheus — directly relevant given staging has no metrics. Cheap, do it. |
| Authenticated Origin Pulls | ✅ | Included, all plans | Yes, after origin TLS | **Custom** certificate only |
| Origin CA certificates | ✅ | Free | Yes, if not using Tunnel | No expiry notifications — calendar it |
| Cloudflare Tunnel | ✅ | Free | **Strongly consider** | Closes S2 + S3 + S4 together |
| HSTS | ✅ | Included | Yes | 6 months, no preload initially |
| 0-RTT | ✅ | Included | Yes | GET/HEAD/OPTIONS only — trade POSTs can never be early data |
| **HTTP/3** | ✅ | Included, all plans | **Yes** | **Currently OFF. Turn it on.** |
| Polish / Mirage / WebP | ✅ | Included (Pro unlocked) | Marginal | Polish for `/img/*` after cache rules land |
| **Argo Smart Routing** | 💰 | Add-on, pricing **UNVERIFIED** | **No** | WS-incompatible; WS is 90% of egress; the eyeball leg is already fixed |
| Load Balancing | 💰 | Add-on | **No** | One origin per service; useful steering (Dynamic/Geo/Proximity) needs Enterprise or the Traffic Steering add-on |
| Page Shield policy enforcement | ❌ | Business+ | Would help | Substitute: enforce the existing Report-Only CSP |
| Logpush / Logpull / Instant Logs | ❌ | Enterprise (Instant Logs Business+) | Would help | Substitute: daily GraphQL pull — **using the unsampled dataset** |
| Security Analytics (7 d) / Security Events (24 h, sampled) / Cache Analytics (7 d) | ✅ | Included | Yes | Accept the retention limits |
| Business upgrade ($200/mo) | — | — | **Not yet** | Revisit only if you need regex rules, 5 rate-limit rules, Page Shield, or "likely automated" |

---

## Latency Benchmark Review

### The doc's methodology, critiqued

The headline table is 8 curl samples per host from one machine on one ISP,
comparing a 2026-08-30 free-plan capture with a 2026-09-01 Pro capture. Against
the brief's checklist:

| Control | Held? |
|---|---|
| Same endpoint / payload / client / ISP / device | ✅ presumably |
| Same time of day | ❌ two days apart, different hours |
| Same origin / DNS / HTTP version / headers / auth | ✅ likely, ❌ unstated |
| Sample size | ❌ **8** — far too few for TTFB, which is heavy-tailed |
| p50 / p95 / p99 reported | ❌ a range is given, not quantiles |
| Cold vs warm connection, TLS session reuse | ❌ uncontrolled — and this matters most for the *TCP 104→6 ms* and *TLS 222→60 ms* figures |
| Causality established | ❌ inferred from before/after |

Eight samples, two days apart, from one vantage point, is not enough to claim
"−58 to −72% TTFB" as a number. The doc presents it as measured fact.

### Independent verification at population scale

I reproduced the claim properly, using the edge's own record of **every** Indian
request. Serving-colo share, prod `api-production` + `pulse-production`, real
rows only:

| Day | n | Colo distribution |
|---|---:|---|
| 2026-08-24 | 75,237 | **SIN 94%** · MRS 4% · DEL 2% |
| 2026-08-25 | 257,870 | **SIN 77%** · MRS 13% · BOM 9% |
| 2026-08-26 | 382,992 | **SIN 82%** · AMS 6% · DEL 5% |
| 2026-08-27 | 849,019 | **SIN 74%** · MRS 14% · AMS 5% |
| 2026-08-28 | 610,216 | **SIN 93%** · AMS 3% |
| 2026-08-29 | 260,236 | **SIN 87%** · AMS 7% |
| 2026-08-30 | 253,264 | **SIN 87%** · DEL 6% · AMS 4% |
| **2026-08-31** (transition) | 198,048 | SIN 48% · **BOM 24% · DEL 22%** |
| **last 6 h** | 49,303 | **DEL 70% · BOM 25%** · FRA 3% · **SIN 0.9%** |

Edge TTFB p50 by colo, last 6 h: **DEL 292 ms · BOM 169 ms · SIN 465 ms · FRA 44 ms.**

**Verdict: the claim is VERIFIED, and the evidence is stronger than the doc's own.**
Population-weighted p50 edge TTFB moves from ~465 ms (SIN-dominated) to ~247 ms
(DEL/BOM) — a **~47% reduction at p50** across all Indian users, not the
−58…−72% the 8-sample curl suggested, but real, causal (the anycast prefixes
demonstrably changed) and durable.

### Corrections and additions

- **Report −47% at population p50, not −58…−72%.** The larger number is a
  single-client artifact.
- **The transition completed on 2026-08-31**, not instantaneously at purchase.
  Anyone who benchmarked on 2026-08-30 was still on SIN.
- **DEL is the slower Indian colo** (292 ms vs BOM's 169 ms) and now carries 70%
  of Indian traffic (P3). This is the residual, and it is a Cloudflare routing
  outcome you cannot influence on Pro.
- **Origin duration as Cloudflare measures it includes the edge→origin network.**
  `api-production` p50 217 ms / p95 620 ms / p99 1,015 ms; `pulse-production`
  p50 231 ms / p95 633 ms / p99 2,373 ms. Prometheus origin-side p95 is 0.629 s.
  The doc's framing that "origin p95 676 ms is the dominant term, larger than the
  ~290 ms network round trip" is **true at p95 and false at p50** — at the median
  a BOM user's entire origin round trip is 167 ms, so the network dominates and
  origin processing is small. And per R1, the p95 is partly saturation.
- **`ingest_lag_ms ≈ 976–1,219 ms` in the indexer** — I did not independently
  re-measure; **PARTIALLY VERIFIED** from the doc. The conclusion that Cloudflare
  contributes ~6 ms of a ~1 s realtime pipeline is directionally right regardless
  and is the correct thing to keep saying.

---

## Cost Review

| Item | Doc | My assessment |
|---|---|---|
| Cloudflare Pro $20–25/mo | ✅ worth it | **Agree, and the case is stronger than the doc made it** — verified at population scale, not 8 samples |
| Argo | ❌ no | **Agree.** WS-incompatible and WS is 90% (not 75%) of egress |
| Load Balancing | ❌ not yet | **Agree** |
| Cache Reserve | ❌ N/A on Pro | **Agree** |
| Workers Paid $5/mo | ⚠️ only for Trace Events Logpush | **Agree** — and reconsider only after the observability fix below |
| Business $200/mo | ⚠️ revisit | **Agree** |
| Azure egress ≈ $210/mo | — | **Recheck.** 14-day egress is 1,177.8 GB ≈ 84 GB/day ≈ 2.5 TB/mo ≈ **$202/mo** at $0.08/GB. Close enough; the composition matters more. |
| Cache 0.31% → 40% saves $20–40/mo | — | **Agree, and the number is right for the wrong reason.** HTTP is only ~10% of egress (not 25% — WS is 90%), so the cache ceiling is more like **$15–20/mo**. **Cache's value here is latency and origin-capacity relief (R1), not money.** Sell it that way. |
| `ws-dev` 20.9 GB/day ≈ $50/mo | free to reclaim | **VERIFIED at 16.53 GB/day ≈ $40/mo.** Real and free. |
| `ops.trenchers.ai` 1.35 M req/day of polling | free to reclaim | **Corrected to 769,272/day = 8.9 req/s.** Still the zone's largest host by request count and still worth cutting, but it is 3.91 GB/day — a rounding error on egress. |
| The real egress lever is WS payload/scoping | — | **Strongly agree, and it is the only cost lever that matters.** WS is 85.87 GB of ~95.4 GB/day. `WS_BOT_PER_USER` (−88% Redis ingest) plus guest-firehose scoping (S1) is worth an order of magnitude more than every cache rule combined. |
| **New: anonymous WS is an unbounded, attacker-controlled line item** | not costed as a threat | At **530.7 KiB/s = $113/mo per connection**, with no cap and no auth, this is the largest cost risk in the estate — but see R1: the fleet fails before the bill does. |

---

## Missing Architecture Components

Gaps in the original document's coverage.

1. **Capacity as an architectural input.** The doc analyses latency, security and
   cost, but never asks whether the origin has headroom. It does not (R1), and
   that changes several of its conclusions.
2. **The EC2 tier.** `ops.trenchers.ai` and `freescout.trenchers.ai` are
   Cloudflare-proxied production hostnames with AWS origins. They are absent from
   the architecture diagram, the traffic classification and the origin-protection
   table — and one of them is directly exposed (S2).
3. **Idempotency and duplicate-submission safety under rate limiting.** A
   Web3-specific concern that neither the rate-limiting nor the failure-modes
   section addresses. A 429 invites a client retry; a client retry of an
   in-flight trade is a double-submit.
4. **Observability of the edge is proposed against the wrong dataset.** The doc
   recommends "a daily GraphQL pull into the existing ops dashboard — 5xx rate,
   cache ratio, egress by host". Written naively against
   `httpRequestsAdaptiveGroups`, that dashboard will report a permanent 25–46%
   failure rate. Specify the dataset and the `UNK` filter explicitly.
5. **IPv6 in the origin allowlist.**
6. **Cloudflare IP-range drift automation.**
7. **A synthetic trade canary** as the substitute for Pro's missing `log` action.
   Without it there is no safe way to roll out managed WAF rules on a money path.
8. **Preview/abandoned hostnames as attack surface.** `prakhar.trenchers.ai` is
   **proxied** and dead; `gama`, `abhi`, `*.preview` are DNS-only Vercel hosts;
   `alpha` points at an Azure Static Web App. None appear in the doc.
9. **What happens to the Cloudflare configuration when a service is redeployed.**
   The repo's own convention doc says imperative changes drift on the next
   deploy. Cloudflare rules are entirely imperative today — no Terraform, no
   `wrangler`, no drift check. Every rule this plan adds is undocumented state in
   someone's dashboard. **Put the ruleset JSON in the repo** and diff it in CI.

---

## Recommended Corrections

To be applied to `cloudflare-pro-architecture.md`. I have not edited that file.

| § | Correction |
|---|---|
| Executive Summary, F1 | **Delete.** There is no 504 epidemic. Replace with a note that the adaptive dataset emits `UNK`-protocol phantom rows and must be filtered. |
| Executive Summary, F2 | Re-measure at **530.7 KiB/s**; re-frame severity as cost + availability, not disclosure; promote the origin fix from P3-1 to P0-1. |
| Executive Summary, F4 | Down-rate 🔴 → 🟠 (authorization holds). Note the fix is 🟢 low-risk, not 🟠. |
| Executive Summary, F6 | 0.40% of bytes / 0.83% of requests. |
| "Traffic reality" + "Per-host, 24 h" | **Replace both tables** with unsampled figures (I2). |
| Zone settings table | `http3` is **off**, not on. |
| Bot Protection | Correct the SBFM/`bad handshake` attribution — it is about Tunnel (I3). Mark the JS-Detections quote UNVERIFIED. |
| WAF Architecture | **Remove C2 and C3.** Replace with rule-ID-scoped exceptions applied reactively, plus a trade canary. |
| Rate Limiting | Re-derive R1/R2 thresholds from unsampled data. Add the CGNAT analysis and the idempotency caveat. |
| Cache | Remove `/price/sol` (404). Add: verify ACAO is `*` before caching (it is). Move cache ahead of WAF in the rollout. |
| Origin Protection | Add `ops.trenchers.ai` (exposed) and `freescout.trenchers.ai`. Add IPv6 and range-drift automation. |
| Open Question 2 (whitelist) | **Answered** — commit `6c829425`, 2026-08-26, "disable login whitelist in prod (open access)". Deliberate. |
| Open Question 1 (504s) | **Answered** — measurement artifact. |
| Performance Model | Note that origin p95 is partly HPA saturation (R1), and that Cloudflare's `originResponseDuration` includes network. |
| Baseline numbers (Appendix C) | Correct req/day, 5xx, WS KiB/s, cache ratio. |
| Appendix B | Add: the memory note claiming DNSSEC is enabled is wrong (the doc already says this — good). |

---

## Corrected Target Architecture

```
                            ┌──────────────────────────────┐
                            │        Internet              │
                            └───────────────┬──────────────┘
                                            ▼
  ┌───────────────────────────────────────────────────────────────────────────┐
  │  CLOUDFLARE (Pro)                                                          │
  │   ddos_l7 (managed, automatic)                                             │
  │   custom rules (7 of 20):                                                  │
  │     C1 skip SBFM for /ws        C5 block /metrics,/healthz,/backfill       │
  │     C6 block /internal, indexer /admin                                     │
  │     C7 WS Origin allow-list (defence-in-depth ONLY — forgeable)            │
  │     + the 3 existing (exploit paths, empty UA, unusual methods)            │
  │   ✗ NO C2/C3 phase skips on the money or read paths                        │
  │   rate limiting (2 of 2): R1 pulse · R2 api — thresholds from UNSAMPLED    │
  │   managed WAF: Cloudflare Managed → Exposed Creds → OWASP PL1/Low,         │
  │                staged, with a synthetic trade canary running               │
  │   SBFM: definitely-automated → Managed Challenge, after allow-listing      │
  │   transform rules → HSTS, nosniff, Referrer-Policy, XFO **SAMEORIGIN**     │
  │   cache rules: BYPASS on api-production FIRST, then SHORT tier on pulse    │
  │   Smart Tiered Cache ON · HTTP/3 ON · 0-RTT ON · Polish on /img            │
  │   Zone Lockdown → ops-token admin paths                                    │
  │   10 standalone Health Checks                                              │
  └──┬────────────────┬────────────────┬────────────────┬─────────────────────┘
     │ HTTPS          │ HTTPS          │ HTTPS          │ HTTPS
     │ Full (Strict)  │                │                │
     │ + AOP (custom) │                │                │
     ▼                ▼                ▼                ▼
  st-api :443    st-ws-server :443  st-indexerd :443  ops / freescout (EC2)
  HPA 1→N        HPA 1→N            1 replica          SG → CF ranges only
  (raise max)    (raise max)        by design
     │                │                                ⚑ NEW: EC2 tier is in
     │                │  ORIGIN-SIDE WS CONTROLS          scope for lockdown
     │                │   · per-IP conn cap (CF-Connecting-IP)
     │                │   · handshake rate limit
     │                │   · global session cap + graceful shed
     │                │   · Origin allow-list (REJECT, not downgrade)
     │                │   · inbound message-size cap (4096)
     │                │   · scoped/authenticated guest firehose
     │                │   · /metrics moved to an internal listener
     │                │   · WS_BOT_PER_USER=1  (−88% Redis ingest)
     └────────┬───────┴──────────────┬─────────────────┘
              ▼                      ▼
            Redis                ClickHouse
              ▲                      ▲
              └──── st-indexerd ─────┘
                        ▲
               Helius LaserStream (fra)

  TLS terminator: Cloudflare Tunnel PREFERRED over an ingress controller —
  it closes the plaintext leg, the four open AKS origins and the exposed
  EC2 origin in one change, with no certificate rotation to own.

  beta.trenchers.ai → Vercel bom1, DNS-only (leave it)
  Browser → Helius Sender / Jito / Privy directly (correct, unchanged)
```

---

## Corrected Implementation Plan

Every item: **Why · Change · Risk · Rollback · Validation**

### P0 — now

**P0-1 · Cap and scope the anonymous WebSocket firehose (was P3-1)**
*Why* 530.7 KiB/s per unauthenticated connection, no cap, and the WS fleet has
zero HPA headroom. *Change* inbound message-size cap (mirror `/pulse`'s 4096) →
per-IP connection cap + handshake rate limit on `CF-Connecting-IP` → global
session cap → `Origin` allow-list that rejects → scope or authenticate the guest
firehose. *Risk* 🟠 a too-tight per-IP cap breaks multi-tab users; start at 5
concurrent and measure. *Rollback* raise/remove the cap, one env var. *Validation*
`ws_active_connections` unchanged for real users; a from-scratch anonymous
connection is refused or rate-ceilinged; egress per WS connection drops.

**P0-2 · Close the exposed `ops.trenchers.ai` origin (new)**
*Why* the highest-privilege surface in the estate answers directly on its EC2 IP,
bypassing every Cloudflare control. *Change* EC2 security group ingress on 80/443
→ Cloudflare IPv4 + IPv6 ranges, plus your admin CIDR for break-glass. Verify
`freescout` the same way. *Risk* 🟠 locks out any direct-IP access you rely on —
check monitoring and the alert bridges first. *Rollback* re-add the rule.
*Validation* `curl http://43.205.159.122/` times out; `https://ops.trenchers.ai/`
still works.

**P0-3 · `loadBalancerSourceRanges` on the four open AKS services**
*Why* Chatwoot (customer PII), GlitchTip (stack traces), Grafana (infra metrics),
st-support are reachable by raw IP. *Change* per the doc's P0-4, from
`scripts/gen-cf-source-ranges.sh`; generate IPv6 too. *Risk* 🟠 as above.
*Rollback* remove the field. *Validation* direct-IP curl times out; via-Cloudflare
works.

**P0-4 · `ST__SERVER__ENVIRONMENT: "production"`**
*Why* closes the 109 KB public OpenAPI spec and re-arms the environment-keyed
rails. *Change* one env var in `k8s/frankfurt/apps/st-api.yaml`. *Risk* 🟢 — both
CORS branches the original doc worried about are provably unreachable (I8).
*Rollback* `kubectl rollout undo`. *Validation* `/api/docs/openapi.json` → 404;
one CORS smoke test from `beta.trenchers.ai`. **Skip C4.**

**P0-5 · Rotate the Helius key; stop inlining `import.meta.env`**
*Why* publicly extractable; removal is free (V10). *Change* Vercel prod
`VITE_SOLANA_RPC_URL` → a keyless endpoint; replace the dynamic
`import.meta.env[name]` in `src/lib/env.ts:1-5` and `pulse-diag.ts:697` with a
static map; strip the `VITE_VERCEL_*` family; delete `VITE_CLARITY_PROJECT_ID`;
add `check-no-secrets-in-bundle.mjs` to CI. *Risk* 🟢. *Rollback* revert the env
var. *Validation* grep the deployed bundle for `api-key=` → no match. Watch
Helius `rpc` credits for 48 h — this also settles whether the key was being
abused.

**P0-6 · Edge-block the operational surfaces (C5, C6)**
*Why* `ws-production/metrics` (95 series), indexer `/healthz` + `/backfill/status`,
`/internal/*`, indexer `/admin/*`. *Change* two WAF custom rules. *Risk* 🟢 —
verified that st-ai reaches st-api via cluster DNS, and that the Azure LB probe
and Prometheus do not traverse Cloudflare. *Rollback* delete the rules.
*Validation* all four paths → 403 from the internet; st-ai still functional;
Prometheus targets still up.

### P1 — this sprint

**P1-1 · Move `st-ws-server`'s `/metrics` to an internal listener**
Port `st-api`'s `metrics_port` pattern (TRE-947). The C5 edge rule is the stopgap;
this is the fix.

**P1-2 · Raise `maxReplicas` on `st-api` and `st-ws-server`; re-measure origin p95**
*Why* both are pinned at 3/3 above target. *Risk* 🟡 node-pool capacity — confirm
`apparm` autoscale headroom first. *Validation* HPA utilisation drops below 65%;
re-measure p95 before drawing any further conclusion about application latency.

**P1-3 · Cache: Bypass rule on `api-production` first, then SHORT tier on pulse**
*Why* biggest CF-addressable latency win **and** origin-capacity relief.
*Order* fail-safe rule before any positive rule. Add `Cache-Control: private,
no-store` on authenticated `st-api` responses in code before either.
*Validation* `curl -sI -H 'Authorization: …' .../portfolio` → always `DYNAMIC`
or `BYPASS`, automated as a recurring check. `MISS`→`HIT` on `/pulse/new`.

**P1-4 · Enable HTTP/3, Smart Tiered Cache, 0-RTT, HSTS**
All free. Check the Cloudflare audit log for who turned HTTP/3 off and when.

**P1-5 · Fix the four ungated FE pollers + add a 429 gate on `API_BASE_URL`**
Prerequisite for P1-6.

**P1-6 · Split the rate limits (R1/R2), thresholds re-derived from unsampled data**
Consider `managed_challenge` over `block` on R2 given the missing-CORS-on-429
problem — remembering `mitigation_timeout` must be `0` with a challenge on Pro.

**P1-7 · Deploy managed WAF, staged, with a synthetic trade canary**
Cloudflare Managed → soak 72 h → Exposed Credentials → soak → OWASP PL1/Low →
soak. **No pre-emptive phase skips.** Rule-ID exceptions only, reactively.

**P1-8 · Security headers at the edge via Transform Rules**
HSTS, `nosniff`, Referrer-Policy on the proxied API hosts. 🔴 XFO must be
`SAMEORIGIN` and must **replace**, not append — the TradingView same-origin
iframe has already caused one outage.

**P1-9 · `WS_BOT_PER_USER=1` + `BOTS_PER_USER_CHANNELS`**
−88% per-pod Redis ingest; also buys CPU headroom against P1-2.

**P1-10 · Standalone Health Checks (10)**
`/health`, `/ready`, `/healthz`. External availability signal independent of
in-cluster Prometheus.

**P1-11 · Fix every 5xx dashboard/alert that reads the adaptive dataset**
Add `clientRequestHTTPProtocol != "UNK"` or switch to `httpRequests1dGroups`.
Do this **before** building the daily GraphQL pull, or it will page on a
phantom 47%.

### P2 — this quarter

- **P2-1 · Origin TLS → Full (Strict) → Authenticated Origin Pulls.** Evaluate
  Cloudflare Tunnel first — it closes P0-2, P0-3 and this in one change.
- **P2-2 · Move the WS JWT out of the query string** (subprotocol header or a
  short-lived ticket).
- **P2-3 · Remove `http://localhost:5173/5174` from the production CORS allowlist.**
- **P2-4 · Publish the DNSSEC DS record** at the registrar.
- **P2-5 · Fix the expired-JWT reconnect loop** (add an `error` branch to the FE
  dispatcher; do not let `auth_expired` refresh `lastMessageAt`).
- **P2-6 · SBFM definitely-automated → Managed Challenge**, after C1 and after
  allow-listing the ops box, the Azure probe, Prometheus and the webhooks.
- **P2-7 · Zone Lockdown** on the ops-token admin paths.
- **P2-8 · Enforce CSP** (flip from Report-Only; drop the dead `api.dicebear.com`
  and `jup.ag` sources first). This is the Pro-tier answer to Page Shield.
- **P2-9 · Put the Cloudflare ruleset JSON in the repo and diff it in CI.**
  Every rule in this plan is otherwise undocumented dashboard state.
- **P2-10 · Clean up:** the `main`/`alpha` cache rules; the `*-staging` entries in
  the SSL config rule; `assets.trenchers.ai`; `prakhar.trenchers.ai` (proxied,
  dead); the `edge.trenchers.ai` Worker; the stale `DEPLOYMENT.md` /
  `cloudflare-dns.md` docs.
- **P2-11 · Constant-time compare** on the indexer admin/debug tokens.
- **P2-12 · Confirm `VITE_PRIVY_AUTHORIZATION_KEY_ID` is a public identifier**,
  not key material.
- **P2-13 · Automate Cloudflare IP-range refresh** in CI with a diff alert.
- **P2-14 · Reduce `ops.trenchers.ai` polling; turn off `ws-dev`** outside test
  windows (~$40/mo).
- **P2-15 · Decide on PostHog session replay** (`disable_session_recording: false`,
  `maskAllInputs: false`) on a wallet-signing app.

### P3 — later

- Decide whether to proxy `beta.trenchers.ai` (WAF/bot/Page-Shield coverage vs an
  extra hop in front of Vercel's `bom1`). Low value on Pro — Page Shield is
  Business+ anyway.
- Regional origin (10×/100× scale). Constrained by `st-indexerd` being a
  Redis-leader-locked singleton, `st-botd` being deliberately single-replica,
  and the DB living in Supabase.
- Revisit Workers Trace Events Logpush ($5/mo) only if 24 h sampled Security
  Events proves insufficient.
- Revisit Business ($200/mo) only for regex rules, 5 rate-limit rules,
  Page Shield, or unsampled events.

### Sorted by discipline

| Discipline | P0 | P1 | P2 |
|---|---|---|---|
| **Security** | P0-1, P0-2, P0-3, P0-4, P0-5, P0-6 | P1-1, P1-7, P1-8 | P2-1, P2-2, P2-3, P2-4, P2-6, P2-7, P2-8, P2-11, P2-12, P2-13 |
| **Reliability** | P0-1 | P1-2, P1-9, P1-10 | P2-5, P2-9 |
| **Latency** | — | P1-3, P1-4 | — |
| **Cost** | P0-1 | P1-9 | P2-14 |
| **Observability** | — | P1-10, P1-11 | P2-9 |

---

## Evidence Matrix

| # | Claim | Previous agent | Verified? | Evidence | Confidence | Correction |
|---|---|---|---|---|---|---|
| 1 | ~1.45 M 504s/day, CF→origin leg | 🔴 F1, P0-1, gates the rollout | **FALSE** | Unsampled dataset: 0 of 1,790,903. Non-`UNK` adaptive reconciles to it within 0.02%. `originResponseDurationMs = -1`. 1:1 pairing with 200s. 105/105 client successes. | VERY HIGH | Delete. Real 5xx ≈ 0.2%. Un-gate the plan. |
| 2 | Per-host 24 h request counts | stated as fact | **FALSE** | Sums to 5.93 M/day; max observed daily zone total 2.54 M | VERY HIGH | Replace with unsampled figures (I2) |
| 3 | Anonymous WS firehose, 475 KB/s | 🔴 F2, fix at P3-1 | **VERIFIED, worse** | 530.7 KiB/s, 291 f/s, forged `Origin` accepted, 5/5 concurrent | VERY HIGH | Promote to P0-1; re-frame as cost + availability |
| 4 | `ssl: flexible` on 17 hostnames | 🔴 F3 | **VERIFIED** | Ruleset `13ea2c44…`; 10 LBs all port 80 | VERY HIGH | — |
| 5 | Public OpenAPI + Swagger | 🔴 F4 | **VERIFIED** | 200, 109,374 B, 94 paths | VERY HIGH | Severity 🔴→🟠 (authz holds) |
| 6 | Root cause = `ST__SERVER__ENVIRONMENT` unset | stated | **VERIFIED** | Absent from manifest and live Deployment | VERY HIGH | — |
| 7 | Setting it risks a CORS panic | 🟠 risk, do C4 first | **FALSE** | No `*` in the list (evil origin gets no ACAO); list non-empty | HIGH | Fix is 🟢; skip C4 |
| 8 | Helius key in the bundle | 🔴 F5 | **VERIFIED** | `terminal-chart-CWDfRoCo.js` | VERY HIGH | 52 keys inlined, not just one |
| 9 | Keyed RPC is inert; removal is free | stated | **VERIFIED** | `env.ts:401`, `solana-providers.tsx:75` | HIGH | — |
| 10 | Key is a candidate for 2.5 M unattributed Helius req/day | stated | **UNVERIFIED** | Current rate 1.48 M/day; no per-key attribution available | LOW | Rotate anyway; the rotation is the test |
| 11 | Cache hit 0.31% | 🟠 F6 | **VERIFIED** | 0.40% bytes / 0.83% requests over 14 d | VERY HIGH | — |
| 12 | Backend sets `Cache-Control` on one route family | stated | **VERIFIED** | `http_server.rs:1601`; live probes bare | VERY HIGH | — |
| 13 | 4 services open to `0.0.0.0/0` | 🟠 | **VERIFIED** | Manifest + live probe | VERY HIGH | Add `ops.trenchers.ai` — **also exposed** |
| 14 | `ws-production/metrics` public | 🟠 | **VERIFIED** | 200, 4,645 B, 57 families | VERY HIGH | — |
| 15 | Indexer `/healthz` + `/backfill/status` public | 🟠 | **VERIFIED** | 200 / 200 | VERY HIGH | — |
| 16 | 21 `/internal/*` routes, shared header | stated | **VERIFIED** | Route table; live 403 | VERY HIGH | 6 move money, not 5; compare is constant-time |
| 17 | Indexer admin token compare not constant-time | flagged | **VERIFIED** | `http_server.rs:2621` | HIGH | 🟢 LOW in practice |
| 18 | `LOGIN_WHITELIST_ENFORCED: false` in prod | 🔴 open question | **VERIFIED live** | `kubectl get secret` → `false` | VERY HIGH | **Answered: deliberate.** Commit `6c829425` 2026-08-26 "(open access)" |
| 19 | India routing fixed by Pro | headline | **VERIFIED, stronger** | Population colo share SIN 87% → DEL 70% / BOM 25% / SIN 0.9% | VERY HIGH | −47% p50, not −58…−72%; completed 2026-08-31 |
| 20 | 8-sample latency methodology | presented as measured | **WEAK** | n=8, two days apart, no quantiles, no connection-state control | HIGH | Report population p50 |
| 21 | Origin p95 676 ms is the dominant term | stated | **PARTIALLY** | Prom p95 0.629 s ✓; but true only at p95 — BOM p50 origin round trip is 167 ms | HIGH | And it is partly HPA saturation |
| 22 | WS is 75% of zone egress | stated | **UNDERSTATED** | 85.87 of 95.4 GB/day = 90% | VERY HIGH | Strengthens the anti-Argo case |
| 23 | Argo is not WS-compatible | 🚨 | **VERIFIED** verbatim | developers.cloudflare.com | VERY HIGH | — |
| 24 | WAF inspects only the 101 upgrade | stated | **VERIFIED** verbatim | same page | VERY HIGH | — |
| 25 | No documented CF WS idle timeout | 🔬 | **VERIFIED** | same page | VERY HIGH | — |
| 26 | SBFM breaks WebSocket handshakes | 🚨 | **INCORRECT** | The warning is about Cloudflare **Tunnel** | VERY HIGH | Keep C1, change the justification |
| 27 | JS Detections must not run on websocket endpoints | quoted | **UNVERIFIED** | Not on either bots page | — | Wrong page cited; recommendation still fine |
| 28 | Pro: 2 rate-limit rules, IP-only, ≤60 s | matrix | **VERIFIED** | rate-limiting-rules docs | VERY HIGH | — |
| 29 | Cache key customisation is Enterprise-only | matrix | **VERIFIED** | cache-keys docs | VERY HIGH | — |
| 30 | Pro bots: definitely-automated only | matrix | **VERIFIED** | bots/plans/pro | VERY HIGH | — |
| 31 | OWASP CRS will block trades on base58 | 🔴 | **OVERSTATED** | base58 is strictly alphanumeric | HIGH | Real risk is base64 bodies + JWT-in-query |
| 32 | C2/C3 phase skips are the mitigation | proposed | **REJECT** | Would exempt the money path and ~100% of pulse from the WAF | HIGH | Rule-ID exceptions, applied reactively |
| 33 | DNSSEC pending, never activated | 🟠 | **VERIFIED** | API `pending`; `dig DS` empty | VERY HIGH | — |
| 34 | HSTS off at edge; API hosts have no security headers | 🟠 | **VERIFIED** | settings + `curl -I` | VERY HIGH | — |
| 35 | `http3: on` | zone table | **FALSE** | setting is `off`, no `alt-svc` | VERY HIGH | Turn it on |
| 36 | `beta.trenchers.ai` DNS-only; CF covers zero app views | structural | **VERIFIED** | `server: Vercel`, no `cf-ray` | VERY HIGH | — |
| 37 | 3 custom rules, 1 rate limit, 3 cache (2 dead), managed WAF not deployed | config | **VERIFIED** | All rulesets dumped | VERY HIGH | — |
| 38 | `sessionAffinity: ClientIP` is decorative behind CF | stated | **VERIFIED** | Standard proxy behaviour | HIGH | Same reason origin caps must use `CF-Connecting-IP` |
| 39 | 4 ungated FE pollers; no 429 gate on `API_BASE_URL` | 🟠 | **VERIFIED** | source | HIGH | — |
| 40 | JWT in the WS query string | flagged under WAF | **VERIFIED** | `ws.ts:814` | VERY HIGH | Promote to its own 🟡 finding |
| 41 | `assets.trenchers.ai` broken | 🟠 | **VERIFIED** | CNAME → `public.r2.dev`; 404 | HIGH | — |
| 42 | No autoscaling headroom on either public tier | not examined | **NEW 🟠** | HPA 162%/65% and 105%/65%, both at max 3 | VERY HIGH | Changes the origin-latency conclusion |
| 43 | `ops.trenchers.ai` origin directly reachable | not examined | **NEW 🔴** | 307 in 57 ms on the raw IP | VERY HIGH | Add to P0 |
| 44 | ACAO on pulse is literal `*`, not reflected | not examined | **NEW ℹ️** | two-origin probe | HIGH | Load-bearing for the cache plan — verify before caching |
| 45 | Vercel build internals inlined in the bundle | not examined | **NEW 🟡** | 9 `VITE_VERCEL_*` keys incl. commit SHA | HIGH | Strip them |
| 46 | `ingest_lag_ms ≈ 976–1,219 ms` | stated | **PARTIALLY** | not re-measured | MEDIUM | Conclusion holds regardless |
| 47 | Expired-JWT reconnect loop | 🟠 | **PARTIALLY** | server side confirmed; FE dispatcher not traced | MEDIUM | Treat as real; cheap to fix |
| 48 | SBFM / IP Access Rules / Lockdown / Workers / LB / Transform state | UNVERIFIED | **still UNVERIFIED** | token scope | — | Mint a wider token before Phase 2 |
| 49 | Plan `price: 0` — credits or coupon? | UNVERIFIED | **still UNVERIFIED** | no billing scope | — | — |
| 50 | Argo pricing | UNVERIFIED | **still UNVERIFIED** | not published | — | Moot — Argo is rejected |

---

## Final Verdict

| Dimension | Score | Reasoning |
|---|---:|---|
| **Overall architecture quality** | **6/10** | The system is coherent and its hard parts are well-reasoned: trade submission deliberately bypasses Cloudflare, internal traffic uses cluster DNS, the indexer singleton is a documented choice, `st-api` already isolates a money semaphore from a read pool. What drags it down is the perimeter: plaintext origins, six directly-reachable public IPs, and a public tier with no scaling headroom. |
| **Cloudflare usage quality** | **4/10** | Pro is bought and one thing is genuinely well done — origin lockdown on the three app LBs, plus the routing fix. Everything else is unused or broken: managed WAF not deployed, 1 of 2 rate-limit rules and it is mis-scoped, 2 of 3 cache rules point at dead hosts, 0.4% cache ratio, HSTS off, DNSSEC pending, HTTP/3 off, and a Configuration Rule that forces plaintext to the origin on every hostname that matters. The zone is configured as if it were still Free. |
| **Security posture** | **5/10** | Application-layer authorization is genuinely good — every boundary I probed holds, constant-time compares where they matter, fail-closed defaults, CORS resistant to bypasses, and the code comments show real security thinking (TRE-947/948/955). The perimeter is the opposite: an unauthenticated 530 KiB/s firehose, plaintext CF→origin, five directly-exposed origins including the ops control plane, and a 109 KB public API map. Application 8, perimeter 2. |
| **Reliability** | **5/10** | Sound instincts — jittered backoff, bounded client backpressure, keep-latest conflation, a fenced indexer singleton, an Azure LB idle timeout deliberately raised. But both public tiers are pinned at max replicas above their HPA target, the market-data tier is a single replica with no PDB, and the team has been chasing a phantom failure epidemic that a second dataset would have disproven in one query. |
| **Performance architecture** | **6/10** | The realtime path is well-engineered: app-level DEFLATE compressed once and shared as an `Arc`, no permessage-deflate, msgpack, viewport scoping. The Pro routing fix is real and population-verified. But caching is effectively off, HTTP/3 is off, and the origin is saturated. All three are cheap to fix. |
| **Evidence quality of the original document** | **6/10** | Genuinely high craft in most respects — every claim tagged, Cloudflare limits cited to URL, uncertainty labelled `UNKNOWN` rather than papered over, the base rates gathered rather than assumed, and it corrects its own prior internal docs. It also made two calls I would praise: refusing to accept the folkloric "100 s WebSocket timeout" and refusing to buy Argo. What costs it four points is that its single largest finding is a measurement artifact, its per-host traffic table is internally impossible, and it had the falsifying evidence (120/120 successes) in hand and set it aside. An investigation that cross-checks a second dataset before declaring a 47% failure rate would have scored 9. |

### Would I approve the original architecture document for implementation?

## **APPROVE WITH CHANGES**

**Why not DO NOT APPROVE.** Because most of it is right, and the parts that are
right are the parts that are hard. Four of six headline findings hold up under
adversarial testing, two of them worse than reported. The Cloudflare capability
research is accurate — I checked it against live documentation and found one
misattribution in roughly forty citations. The cache-safety analysis is correct
and correctly reasons from a real Pro constraint. The refusal to buy Argo and
the refusal to flip to Full (Strict) are both right and both well-argued.
Throwing this away and starting over would lose a great deal of genuine work.

**Why not APPROVE.** Because three specific things in it would actively harm the
system if implemented as written:

1. **The rollout is gated on diagnosing an epidemic that does not exist.** F1 is
   an artifact of a sampled dataset. Following the plan means the team spends its
   next cycle chasing phantom rows while an unauthenticated 530 KiB/s firehose
   stays open and the ops control plane stays reachable by IP.
2. **C2 and C3 would exempt the money path and the entire public read surface
   from the managed WAF** — to prevent a base58 false-positive that base58's
   alphabet makes impossible. Deploying a WAF and then skipping it for ~100% of
   traffic is worse than not deploying one, because it looks like protection.
3. **The real fix for the document's own most dangerous finding sits at position
   17 of 23**, behind an edge rule (C7) that I bypassed with a one-line forged
   header.

**The conditions of approval** are the three changes in the Executive Verdict,
plus the P0 list above. Implement the corrected plan in
§Corrected Implementation Plan and the document becomes a good one.

**A note on the process.** The single highest-leverage habit this investigation
was missing is cheap: **when a metric says something extraordinary, check it
against a second source before building on it.** One query against
`httpRequests1dGroups` would have saved the F1 chapter, the derived traffic
table, the rate-limit sizing, the rollout gate, and the "do not deploy anything
until we understand this" recommendation. The same habit, applied to the
`Access-Control-Allow-Origin` header before writing the cache plan, would have
turned an assumption into the verified fact it happens to be.

---

## Appendix

### A. Evidence sources

- **Cloudflare GraphQL Analytics API** — `httpRequests1dGroups` (unsampled) and
  `httpRequestsAdaptiveGroups` (sampled), zone `9a9ae49d…`, using the
  `CF_API_TOKEN` from the shell environment. All F1 conclusions rest on
  cross-checking these two.
- **Cloudflare REST API** — `/settings`, `/rulesets` (all four zone rulesets
  dumped in full), `/dns_records` (44 records), `/dnssec`, `/zones`.
- **`kubectl`** against `franktrench-production` — `get svc -A -o json`,
  `get deploy -o json`, `get hpa`, `get secret trenchers-secrets` (read-only).
- **Prometheus** via the ops MCP — `http_request_duration_seconds_bucket`,
  `container_cpu_usage_seconds_total`.
- **Direct network probes** — all 11 public origin IPs with the correct `Host`,
  8 s timeout, HTTP only.
- **Live HTTP probes** through Cloudflare — every endpoint named in the original
  document, plus authorization and CORS matrices.
- **Bounded WebSocket experiments** — Python `websockets` 15.0.1:
  1 conn × 30 s (no `Origin`), 1 × 8 s (no `Origin`), 1 × 8 s (forged `Origin`),
  5 × 5 s concurrent. ~35 MB egress total.
- **Deployed bundle** — `beta.trenchers.ai/assets/index-*.js` (968,378 B) and
  `terminal-chart-*.js` (601,809 B), plus a sweep of all entry chunks for
  `api-key=`.
- **`git log` / `git log -S`** on `k8s/frankfurt/secrets/secrets.enc.yaml`,
  `crates/st-api/src/router.rs`.
- **developers.cloudflare.com** fetched live: `network/websockets`,
  `waf/rate-limiting-rules`, `bots/get-started/super-bot-fight-mode`,
  `bots/plans/pro`, `cache/how-to/cache-keys`.

### B. Reproduction commands for the F1 correction

```bash
# The one query that settles it — unsampled, full status map, one day.
# 1,790,903 requests, 28 distinct statuses, ZERO 504s.
curl -s -X POST https://api.cloudflare.com/client/v4/graphql \
  -H "Authorization: Bearer $CF_API_TOKEN" -H 'Content-Type: application/json' \
  --data '{"query":"{viewer{zones(filter:{zoneTag:\"9a9ae49d2a6507c93cfba49096cd35a4\"}){
    httpRequests1dGroups(limit:2,filter:{date:\"2026-08-30\"}){
      sum{requests responseStatusMap{edgeResponseStatus requests}}}}}}"}'

# The reconciliation: adaptive rows with protocol != UNK reproduce the above
# to within 0.02% (1,790,527 vs 1,790,903) and contain no 504s either.
#   filter: {..., clientRequestHTTPProtocol_neq: "UNK"}
# while protocol == UNK is 535,977 rows of which 525,084 are "504".

# The signature: originResponseDurationMs = -1 means no origin request was made.
#   dimensions{clientRequestHTTPProtocol clientCountryName clientASNDescription coloCode}
#   avg{edgeTimeToFirstByteMs originResponseDurationMs}
#   filter: {edgeResponseStatus: 504, clientRequestHTTPHost: "pulse-production.trenchers.ai"}
```

### C. Corrected baseline (2026-08-31, unsampled where possible)

```
Edge (14 d):   19,560,303 requests · 1,177.8 GB · cache 0.40% of bytes / 0.83% of requests
Edge (24 h):   1,750,024 real requests (+460,995 UNK phantom rows — EXCLUDE THESE)
Per host/24h:  ops 769,272 (8.90 rps) · api-prod 441,979 (5.12) · pulse-prod 236,769 (2.74)
               api-dev 207,765 · pulse-dev 67,668 · ws-prod 988 upgrades · ws-dev 690
Egress/24h:    ws-prod 69.34 GB + ws-dev 16.53 GB = 85.87 of ~95.4 GB total = 90% WebSocket
5xx (real):    ~0.2% zone-wide. 504s: ZERO. Codes seen: 522, 500, 502, 521, 520, 524, 525
Origin:        st-api p95 0.629 s (Prometheus) · CF-measured api p50 217 / p95 620 / p99 1,015 ms
               pulse p50 231 / p95 633 / p99 2,373 ms (CF figures include edge→origin network)
Capacity:      st-api HPA 3/3 @ 162%/65% · st-ws-server HPA 3/3 @ 105%/65% — NO HEADROOM
India routing: pre-Pro SIN 74-94% · post-Pro (last 6 h) DEL 70% / BOM 25% / SIN 0.9%
India TTFB:    p50 by colo — DEL 292 ms · BOM 169 ms · SIN 465 ms · FRA 44 ms
Anon WS:       291.4 f/s · 530.7 KiB/s · 43.7 GiB/day/conn · ~$113/mo/conn · reaped ~95 s
               Forged Origin accepted · 5/5 concurrent accepted
WS bus:        bots:events 7,924,872 · pulse:events 495,220 · room:events 343,636
               grpc:wallet:* 72,690 · price:updates 255,149  (bots:events ≈ 88%)
Open origins:  chatwoot-web · st-support-public · glitchtip-web · monitoring-grafana
               + ops.trenchers.ai (EC2, 307 in 57 ms) — NEW
Helius:        25.2 M RPC requests / 17 d = 1.48 M/day · 46.5% of the 200 M cycle used
```

### D. Claims I could not test, and what it would take

| Claim | Blocker | Cost to close |
|---|---|---|
| SBFM / IP Access Rules / Zone Lockdown / Workers / Tunnels / LB / Health Checks / Transform Rules / DDoS overrides | Token scope | Mint a token with Zone WAF Edit, Config Rules Edit, Transform Rules Edit, Bot Management Read, LB Read, Account Workers Read, Tunnel Read — 10 minutes |
| Billing state behind `price: 0` | Billing Read scope | 5 minutes |
| Whether the exposed Helius key is being abused | No per-key attribution | Rotate and watch `rpc` credits for 48 h |
| What `UNK`-protocol rows are | Undocumented | Cloudflare support ticket; not blocking |
| Whether HTTP/3 was disabled deliberately and when | No audit-log access via this token | Cloudflare dashboard → Audit Log |
| Whether `VITE_PRIVY_AUTHORIZATION_KEY_ID` is key material | Privy docs | 10 minutes |
| FE dispatcher's handling of `auth_expired` | Not traced end-to-end | 30 minutes of reading `ws.ts` |
| `st-api` `/ws` reject-vs-downgrade behaviour | Needs a real upgrade with a bad token | 10 minutes |
