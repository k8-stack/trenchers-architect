# 08 — Cloudflare and internet-edge security

Inspected 2026-10-27 ~14:55–15:05Z with the zone-scoped API token (read-only GET + GraphQL analytics).
Raw captures: `evidence/cf-*.json|txt`, `evidence/cloudflare-dns-records.txt`. Plan-eligibility facts are
from the Cloudflare docs fetched the same day (`14-RESEARCH-AND-REFERENCES.md` §6, marked **[V]**).

## 1. What was actually inspected (verified state)

| Item | Live value | Source |
|---|---|---|
| Zone / plan | `trenchers.ai`, **Pro Website**, active | `GET /zones/{id}` |
| TLS to visitors | `always_use_https=on`, `min_tls_version=1.2`, `tls_1_3=on`, `http3=off`, `0rtt=off`, `tls_client_auth=off` | zone settings |
| TLS to origin | zone `ssl=full`, **overridden to `ssl=flexible`** by Configuration Rule `e131c2ba…` for `ops, api-staging, ws-staging, pulse-staging, api-dev, ws-dev, pulse-dev, mcp-dev, mcp, api-production, ws-production, pulse-production, franktrench-api/ws/pulse, grafana, glitchtip, chatwoot, freescout, api-testing, ws-testing` and every `t-*` host | `evidence/cf-ruleset-13ea2c44….json` |
| Managed WAF | **No `http_request_firewall_managed` entrypoint ruleset exists** (API error 10003) → Cloudflare Managed Ruleset and OWASP Core (both included in Pro) are **not deployed** | `evidence/cf-managed-entrypoint.json` |
| Custom WAF rules (5 of 20 allowed on Pro) | `block` `/candles` + `to=1793073114` (2026-10-27); `block` AS54600 + 2 IPs on 3 prod API hosts (2026-10-27); `block` scanner paths (`.env`, `/.git`, `/wp-`, `phpmyadmin`, `.aws/`, `/.ssh`); `block` empty User-Agent (Telegram webhook exempt); `managed_challenge` for non-standard HTTP methods | `evidence/cf-ruleset-a42eda97….json` |
| Rate limiting (2 of 2 allowed on Pro) | R1 `600 req / 10 s / (ip, colo)`, block 10 s, hosts `api-production, franktrench-api, pulse-production`; R2 `40 req / 10 s / (ip, colo)` on `path contains "/candles"` for the same hosts, block 60 s | `evidence/cf-ruleset-e946b7da….json` |
| L7 DDoS managed ruleset | present (`ddos_l7`, version 3477, last modified 2026-10-27 11:42Z); the zone-level override endpoint returned "not authorized" → **sensitivity/action override state unknown** (default High / managed challenge per docs) | ruleset list; `evidence/cf-ddos-l7-entrypoint.json` |
| Bot products | `GET /bot_management` → authentication error → **Bot Fight Mode / Super Bot Fight Mode state unknown**; firewall events show `source=bic` (browser integrity check) blocks only | `evidence/cf-bot-management.json` |
| Page Shield | disabled (irrelevant for `beta.trenchers.ai`, which is not proxied) | `GET /page_shield` |
| DNSSEC | **`pending`** (never activated at the registrar) | `GET /dnssec` |
| Cache rules | 3: hashed assets on `alpha`/`main` (1 y edge), `/img/*` on pulse hosts (respect origin) — no caching of any JSON API path | `evidence/cf-ruleset-0a6c4890….json` |
| Config rules | only the flexible-SSL rule | — |
| `security_level=medium`, `browser_check=on`, `challenge_ttl=1800`, `websockets=on`, `waf=off` (legacy toggle, expected) | zone settings |
| Proxied hosts | all `A` records to Azure LBs and the ops VM are proxied (orange); **`beta.trenchers.ai`, `dev`, `prod`, apex, `www`, `docs`, `waitlist`, `*.preview`, `ft-*` are DNS-only** (Vercel handles TLS/WAF for those) | `evidence/cloudflare-dns-records.txt` |
| Origin IPs in DNS | prod `4.182.3.94` (api), `4.182.101.29` (pulse), `20.113.126.88` (ws), `9.141.149.91` (mcp); staging `20.170.70.19 / 4.182.168.161 / 20.79.94.251 / 4.182.83.160`; ops `74.162.155.245`; grafana `9.141.1.24`; glitchtip `20.113.8.92`; chatwoot `20.79.125.62`; freescout `15.252.96.10`; testing `48.201.*` | DNS |

### 1.1 Traffic and security events, last 24 h (sampled analytics)

| Host | 403 | 499 | 504 | 429 | 521/522/520 | 200 |
|---|---|---|---|---|---|---|
| pulse-production | 17.0 M | 9.0 M | 6.06 M | 1.11 M | 292 k / 281 k / 109 k | 619 k |
| api-production | 3.75 M | 971 k | 2.06 M | 86 k | 180 k / 39 k / 10 k | 1.16 M |

Security events by source (24 h): L7 DDoS `managed_challenge` 12.6 M + `block` 2.27 M (pulse), 1.52 M + 1.02 M (api);
fingerprint custom rule `cb881fc2` 1.44 M blocks; rate-limit R1 994 k (pulse) + 84 k (api); R2 119 k; ASN rule 115 k.
(`evidence/cf-firewall-events-24h.txt`, `evidence/cf-http-requests-by-host-status-24h.txt`.)

Reading: the botnet was **still active at inspection time**, producing ~17 M blocked requests/day on pulse
alone, and the origin was still returning millions of 504/499/52x — i.e. edge mitigation is absorbing most of
it but origin availability is not fully restored. Only ~2 % of pulse requests completed with 200.

## 2. Incident-specific analysis (2026-10-27)

| Question (mission §8) | Answer | Evidence / confidence |
|---|---|---|
| How did the attacker reach the chart endpoint? | Through Cloudflare, as an ordinary anonymous HTTPS client of `pulse-production.trenchers.ai` → origin `st-indexerd:8082` `/terminal/{mint}/candles`. No auth is required on that route. Origin LBs are CF-locked, so direct-to-origin was not used. | Linear TRE-8292; `evidence/k8s-loadbalancer-services.txt`; High |
| Evidence for the source IPs / network | Cloudflare analytics during the incident (two PEG TECH IPs `198.200.57.153`, `198.2.214.3`, AS54600, ~215 req/s reaching origin), then dozens of IPs after the ASN block. Origin logs cannot corroborate because `st-indexerd` does not log `CF-Connecting-IP`/UA. | TRE-8292 timeline; OBS-* findings; Medium (attribution rests solely on edge analytics) |
| How was `to=1793073114` identified and used? | Every bot request carried the identical query `?res=1S&to=1793073114&limit=301`. `1793073114` = **2026-10-27T03:51:54Z**, i.e. the bot froze "now" at ~03:52Z and replayed it for hours. The custom rule blocks `path contains "/candles" and query contains "to=1793073114"`. | `date -u -d @1793073114`; rule `cb881fc2`; High |
| Reliable signature or incident-specific indicator? | **Incident-specific.** It identifies one bot build, not the technique. Any change of `to`, `limit`, `res`, mint or path ordering evades it. | Rule expression; High |
| Could blocking it reject legitimate traffic? | Only a legitimate client that requests a candle page whose `to` is exactly `1793073114` would be hit — a one-second window in the past that real charts only pass through transiently. Residual false-positive risk is negligible but non-zero (cached deep links). The rule should be time-boxed and removed. | Frontend sends moving `to`; Medium |
| Could the attacker vary parameters? | Yes: `to` is free-form; `limit`, `res`, mint are free-form; the origin semaphore (#4049) is the only control that does not depend on the fingerprint. | DOS-* findings; High |
| Could distributed IPs evade existing controls? | Yes. Both rate limits count by `ip.src` + colo (the only Pro characteristic). A botnet with N IPs gets N × 40 `/candles` requests per 10 s before any rate limit triggers; at 100 IPs that is 400 req/s against a route that, pre-#4049, held each request in memory for 30–80 s. The L7 DDoS managed ruleset did engage (it is the largest blocker in the 24 h data) but its detection is asynchronous and challenge-based. | Rules; docs **[V]**; High |
| Why were origin concurrency controls absent? | The candle route had no admission control before #4049 (now 24 global / 4 per mint with 500 ms wait → 503). Other expensive routes remain without limits (see 06). | `crates/st-indexer/src/http_server.rs` (DOS-*); High |
| Which controls prevented recurrence; which are unverified? | Prevented: fingerprint block (stopped origin flood within a minute), #4049 semaphores, #4050 malloc_trim. Unverified: DDoS sensitivity/action, bot-mode state, whether R2 (40/10 s) would hold a slower distributed flood, FE retry fix (merged to dev `76d6719c0`, **not on main**). | this doc; 06; FE-*; Medium |

## 3. Findings (edge) — summary; full entries in `05-FINDINGS-REGISTER.md`

| ID | Severity | Class | Title |
|---|---|---|---|
| CF-001 | High | CONFIRMED-MISCONFIG | CF→origin leg is plaintext HTTP (`ssl=flexible` config rule) for every API/WS/ops/observability host; JWTs, Privy tokens, trade payloads, WS frames and Grafana/Chatwoot sessions traverse the public internet between Cloudflare PoPs and Azure in clear (CWE-319). No origin TLS exists (LBs listen on :80 only), so Authenticated Origin Pulls cannot be enabled either. |
| CF-002 | High | CONFIRMED-MISCONFIG | Origin "lock" is IP-range only. `loadBalancerSourceRanges` admits all 15 shared Cloudflare IPv4 CIDRs; any Cloudflare tenant can point a proxied hostname at `4.182.101.29` and reach the origin, bypassing this zone's WAF/rate limits entirely. No AOP/mTLS, no secret origin header, no Host validation at origin verified. IPv6 CF ranges are not listed (irrelevant while LBs are IPv4-only, but note). |
| CF-003 | High | CONFIRMED-MISCONFIG | Managed WAF rulesets (Cloudflare Managed + OWASP Core, included in Pro) are not deployed; only 5 custom rules exist. No protection against generic exploitation payloads, scanners beyond six path fragments, or credential stuffing patterns. |
| CF-004 | High | CONFIRMED-MISCONFIG | Rate-limit coverage is per-IP only (Pro constraint) and both rule slots are used; `ws-production`/`mcp` hosts have **no** rate limit; the WebSocket upgrade path is unlimited; the 600/10 s global budget is shared by api + pulse; thresholds are far above the origin's per-route capacity (pre-#4049 the indexer died at ~400 req/s total). Distributed low-rate floods pass. |
| CF-005 | Medium | CONFIRMED-MISCONFIG | Four public LBs (`grafana`, `glitchtip`, `chatwoot-web`, `st-support-public`) and staging `arena-gateway-public` have no source restriction: Cloudflare can be bypassed by IP for them (no WAF, no DDoS L7, plaintext). |
| CF-006 | Medium | CONFIRMED-MISCONFIG | Challenge actions (`managed_challenge` from L7 DDoS and the odd-method rule) are applied to pure API hosts. Non-browser clients cannot solve them, and challenge/429 pages carry no CORS headers, so a legitimate SPA `fetch` sees opaque errors (the July 2026 symptom). 12.6 M managed challenges in 24 h on `pulse-production` are wasted work and mask the block count. |
| CF-007 | Medium | DEFENSE-IN-DEPTH | No caching of idempotent public market-data responses (`/terminal/*/candles` historical pages, `/pulse/*`, `/discover/*`); cache-hit ratio ~0 %; every identical bot request reaches origin. Pro has 25 cache rules available. |
| CF-008 | Medium | CONFIRMED-MISCONFIG | DNSSEC stuck in `pending` since July (never activated at the registrar). Zone is vulnerable to DNS spoofing/cache-poisoning of `trenchers.ai` records, including the unproxied `beta.trenchers.ai` CNAME. |
| CF-009 | Medium | PLAUSIBLE-NEEDS-VALIDATION | Bot Fight Mode / Super Bot Fight Mode state and the single L7 DDoS sensitivity/action override could not be read with the token; incident notes say "consider raising sensitivity". Until verified, assume defaults (High sensitivity, managed challenge). |
| CF-010 | Low | DEFENSE-IN-DEPTH | Incident rules (`to=1793073114`, AS54600) are permanent custom rules with no expiry; they consume 2 of 20 slots and will silently stop matching when the bot changes. They need an owner and a review date. |
| CF-011 | Low | DEFENSE-IN-DEPTH | Security Events/Analytics retention on Pro is 31 days and sampled; no Logpush/export configured (availability on Pro to be verified in dashboard). Evidence of the 10-27 botnet ages out by 2026-11-27; origin has no client-IP logs to compensate. |
| CF-012 | Low | DEFENSE-IN-DEPTH | API token in use could not self-inspect its scopes (two older tokens also present on the workstation, per memory notes); DDoS/Bot/API-Shield reads failed with auth errors, so the token is broader than DNS-read but its exact permissions are unknown → see IAM-*. |
| CF-013 | Informational | REJECTED | "Pro cannot rate-limit by user/JWT/header" is a plan limitation, not a misconfiguration; per-user and per-endpoint limits must be implemented at the origin. |

## 4. Recommended edge controls (plan-aware; not implemented)

For every control: target traffic class, objective, false-positive risk, plan dependency, verification.

| # | Control | Target | Objective | False positives | Pro? | Verify |
|---|---|---|---|---|---|---|
| E1 | Origin TLS: issue Cloudflare Origin CA certs, terminate TLS in-cluster (ingress or per-service listener on :443), switch zone + config rule to **Full (strict)**, then enable **Authenticated Origin Pulls** (zone-level, own CA preferred) and keep LB source ranges | all proxied origins | confidentiality/integrity CF→origin; prove requests came from *this* zone's proxy | staging/ops hosts must be migrated in the same change or carved out; AOP breaks if an origin lacks the client-CA | yes **[V]** | `curl --resolve` to origin :443 without client cert → 4xx; CF `ssl` setting `strict`; synthetic trade through `api-production` succeeds |
| E2 | Deploy **Cloudflare Managed Ruleset** (then OWASP Core at low paranoia) via `http_request_firewall_managed` entrypoint; start with per-rule `log`→ review → `block`; pre-write **skip** rules for base58 path params, base64 tx bodies, `/ws?token=` | api, pulse, ws, mcp, ops, chatwoot, grafana, glitchtip | generic exploit/scanner/credential-stuffing coverage | CRS will flag base58/base64 and JSON bodies; test on staging hosts first | yes **[V]** | Security Events show `firewallManaged` matches; synthetic trades/charts unaffected for 24 h |
| E3 | Re-cut rate limits: R1 → api hosts only (login/nonce/trade paths at a lower budget); R2 → pulse `/terminal/*` (all expensive sub-routes, not just `/candles`) at a budget sized to origin capacity (e.g. 20/10 s/IP); block, not challenge | API hosts | per-IP ceiling closer to origin capacity | legit multi-tab users; measure p99 per-IP rate first from analytics | 2 rules, IP only **[V]** | rate-limit events vs legit 429s in FE telemetry |
| E4 | Custom rule: block `ws-production`/`mcp` upgrade floods per IP is impossible on Pro (needs a 3rd rule) → add a **custom rule** for `http.request.uri.path eq "/ws" and not http.request.headers["origin"] in {allowed}` (blocks non-browser anonymous WS; keep for token-bearing clients if needed) | ws host | cut anonymous WS firehose/egress | legitimate non-browser clients (MCP/Claude?) — enumerate first | yes | WS connections by Origin at origin metrics |
| E5 | Set the single L7 DDoS override to **action = Block** (sensitivity High) for the zone; stop `managed_challenge` on API hosts (change odd-method rule to `block` for api/pulse/ws/mcp) | zone | no challenge pages for XHR; faster mitigation | real browsers hit by DDoS heuristics get a block instead of a challenge — acceptable for API hosts; HTML hosts are not proxied anyway | one override **[V]** | 24 h after: `managed_challenge` events ≈ 0 on API hosts |
| E6 | Cache Rules: `GET /terminal/*/candles` where `to` < now−N (historical, immutable pages) → edge TTL 60 s–1 h keyed by full query; `/discover/*`, `/pulse/snapshot` → 1–2 s; **never** on hosts/paths that set cookies or `Authorization` | pulse | absorb identical floods at edge; cut origin reads | stale candles if TTL too long; cache-key by query means varied queries still miss | 25 rules **[V]** | cache-hit ratio on pulse rises from ~0 %; origin `/candles` rate falls |
| E7 | Lock `grafana`, `glitchtip`, `chatwoot-web`, `st-support-public` LBs to CF ranges (+E1) or move Grafana/GlitchTip behind Cloudflare Access (Zero Trust free tier, 50 users) | ops/observability | remove IP-bypass | Chatwoot inbound webhooks (Telegram, Discord) must still work — they come via CF if DNS-proxied | Access: free tier | `nmap`-free check: `curl http://9.141.1.24` from outside CF times out |
| E8 | Activate DNSSEC (registrar DS) | zone | DNS integrity | none if DS published correctly | yes | `dig +dnssec trenchers.ai` AD flag |
| E9 | Retire incident rules on a date; keep the technique rule (E3) | — | hygiene | — | — | rule list |
| E10 | Enable Logpush (if the dashboard confirms Pro eligibility) for `http_requests` + `firewall_events` to Azure Blob; otherwise schedule a GraphQL export job before 2026-11-27 | zone | evidence retention; origin lacks client IPs | cost | verify **[V]** | export exists |
| E11 | Scope the API token used for automation to the minimum (read-only for audits; a separate write token kept in a vault); revoke the two older tokens | — | IAM | — | — | `GET /user/tokens/verify` for each |

Ordering matters: E1 before AOP; E2 in log mode before block; E5 and E3 after E2 so challenge noise does not hide WAF matches.

## 5. Update (2026-10-28): E3 withdrawn, live state changed

- **E3 is withdrawn.** On this platform one real browser sends about 2,000 `/candles` requests per minute
  (warm preloads, 1S polls, USD companions). Any per-IP limit tight enough to matter for a bot blocks real
  users. The emergency 40/10 s rule did exactly that for about 19 h (CF-014, CF-015). Protect `/candles` with:
  1. E6 caching of count-mode pages;
  2. DOS-001 origin fairness;
  3. FE-021 client volume reduction;
  4. OBS-001 alerts.

  Any new edge limit needs an offline 7-day analytics dry run first.
- **Live state:**
  - Rate limiting uses **1 of 2** slots (R1 600/10 s). R2 (`74a8f190…`) was deleted 10-28 07:19Z.
  - The duplicate AS54600 rule (`35ddb065…`) was deleted 10-27.
  - The fingerprint rule (`cb881fc2…`) and the ASN rule (`ab0584f9…`) remain, with no owner or expiry (CF-010).
- **Missing process:** edge changes have no source of truth or change procedure (GOV-001, GOV-002).
