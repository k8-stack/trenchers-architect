# Auth / AuthZ / API security audit (Rust backend) - 2026-10-27
Snapshot: solana-terminal @ 894447ef (prod 8cd98cfd). Paths relative to solana-terminal/. Prefixes APP- (application/identity), API- (API surface).

## Live requests made (5 of 5 budget, all plain unauthenticated GET)
1. GET https://api-production.trenchers.ai/api/docs/openapi.json -> 200 application/json (spec exposed)
2. GET https://api-production.trenchers.ai/health with `Origin: https://evil.example` -> 200; no `access-control-allow-origin` echoed (only `access-control-allow-credentials: true`, `server: cloudflare`; no HSTS/XCTO/XFO headers)
3. GET https://api-production.trenchers.ai/metrics -> 404
4. GET https://pulse-production.trenchers.ai/backfill/status -> 200 JSON (public, unauthenticated)
5. GET https://ws-production.trenchers.ai/metrics -> 200 (Prometheus scrape public)
kubectl and ops-MCP (platform_whitelist) were attempted for the prod env value of LOGIN_WHITELIST_ENFORCED and were denied by the harness; not obtained.

## Route tables (evidence: crates/st-api/src/router.rs)
st-api (single public listener :8080 behind CF; `/metrics` is on a separate in-cluster :9090 listener, router.rs:104-106, live 404):
| Group | Routes | Auth | Enforcement |
|---|---|---|---|
| liveness/public | /health/live, /health, POST /auth/privy, POST /auth/refresh | none (per-IP Redis limit 20/min; refresh 120/min IP) | auth.rs:145,604 |
| tokens/public_reads/leaderboard/watchlist-count/telemetry(off by default) | /tokens/{mint}/*, /price/sol, /fees/recommendation, /wallets/{addr}/created-mints, /sol-balance, /trackers public twins, /deletion-status/{receipt}, /leaderboard/{period} | none | router.rs:127-205 |
| mcp_oauth | /.well-known/oauth-authorization-server, /oauth/authorize,token,revoke,register | none, per-IP limits (60/min, 10/h register) | router.rs:206-220 |
| protected (~170 routes: /me*, /wallets*, /portfolio*, /bots/**, /orders GET, /ai/**, /gamification/**, /rewards*, /sniper*, /copytrade*, /callouts*, /trackers*, /x/*, /solana/*, social, private chat, profile images) | JWT or MCP token | router layer `require_auth` (router.rs:221); per-handler `AuthUser` extractor + `enforce()` RBAC log |
| money | POST /trade/swap, /trade/preview, /trade/swap/prepare|complete, POST /orders, DELETE /orders/{id} | JWT | layer require_auth (router.rs:265) |
| arena_public/viewer/clone | /arena/** | gate (rollout) / +require_auth | router.rs:282-298 |
| admin (JWT stack) | /admin/trading/{status,pause,resume}, /admin/users/{id}/live-trading, /admin/accounting/*, /admin/config/** | JWT + `ADMIN_USER_IDS` allowlist (middleware.rs:267; prod secret value = "" in secrets.enc.yaml:18 so all 403) | layers require_auth+require_admin (router.rs:355) |
| whitelist_admin (ops-token stack, ~55 routes) | /admin/whitelist*, /admin/users*, /admin/users/{id}/{flags,plus-tier,view-token,paper-seed}, /admin/paper-wallet/credit, /admin/paper-seed-default, /admin/user-volume, /admin/daily-volume, /admin/wallet-migration/*, /admin/ai-interactions, /admin/privy/*, /admin/ai/{providers,models,model-sets}*, /admin/feature-flags*, /admin/feature-updates*, /admin/indexer/ingest-source, /admin/tuner/*, /admin/arena/* | `X-Ops-Token` == OPS_SERVICE_TOKEN, constant-time (middleware.rs:303-327) | layer (router.rs:552) |
| support_notify | POST /internal/support/notifications | `X-Support-Notify-Token` | router.rs:565 |
| internal_ai (11) + internal_ai_market (9) + internal_lab (3) | /internal/ai/** (spawn/start/pause/fund/withdraw paper bots, config-applied, market SQL query, lab cycles) | `x-internal-token` == ST_INTERNAL_TOKEN, 403 on mismatch | router.rs:620-700 |
| ws | GET /ws?token= | optional JWT, guest fallback | routes/ws.rs |
| docs | /api/swagger, /api/docs/openapi.json | none; mounted unless ENVIRONMENT in {production,staging} (router.rs:725-780) | |
No route found mounted outside its intended layer; every protected handler with a Path id takes AuthUser (scripted scan of all routes/*.rs `Path(` handlers: only admin/internal/public handlers lack AuthUser). Fallback is axum 404, wrapped in CORS. Method confusion: `/admin/users/{id}` PATCH vs JWT `/admin/users/{user_id}/live-trading` POST are deliberately disjoint (router.rs:380-384).

st-indexerd (crates/st-indexer/src/http_server.rs:10914-10990), public via pulse-production, NO auth layer, CORS permissive: GET /pulse/{new,final_stretch,migrated,token/{mint}[/quality|/pools]}, POST /pulse/tokens, /discover/*, /search, /terminal/{mint}/{candles,trades,marks,snapshot,holders,top-traders,holders/window,traders/window,dev-tokens,status,first-candle,open}, POST /terminal/candles/mini, POST /terminal/{mint}/marks/wallets, /img/{mint}, /healthz, /backfill/status (live 200); /debug/* (X-Debug-Token; DEBUG_ROUTES_TOKEN is NOT provisioned in any secret -> 404); POST /admin/{recompute,creator-launch-repair,ath-candle-basis,candle-pool-backfill,candle-quote-backfill,unanchor-pool-init-births} (X-Admin-Token == INDEXER_ADMIN_TOKEN; key exists in k8s/frankfurt/secrets/st-indexerd-secrets.enc.yaml -> routes enabled in prod).
st-ws-server: /health, /ready, /metrics, /ws, /pulse, /pulse/ready (main.rs:644-700), all on the public port.
st-mcpd: /mcp (bearer, Host+Origin guard), RFC9728 metadata, probes; metrics on :9090 separate. st-wallet-tracker-api, st-labd (/metrics,/healthz only), alt-fleetd (/metrics,/healthz on 0.0.0.0:9090), st-ai (FastAPI): ClusterIP only (services.yaml; only st-api, st-ws-server, st-indexerd, st-mcpd are LoadBalancers). st-wallet-tracker-api requires x-wt-token/x-wt-admin-token on every route incl. unknown paths, SHA-256-then-compare (api/auth.rs:44-120); st-ai /internal/* use hmac.compare_digest on ST_INTERNAL_TOKEN (routes_internal.py:60-80); st-ai user routes re-check session (auth.py:171-200).

## Prior-audit status
- H3 JWT in localStorage: FE domain, not assessed here (backend accepts header only; no cookies, so no CSRF).
- M1 /metrics public: st-api FIXED (live 404, router.rs:104); st-ws-server STILL OPEN (API-005).
- M2 swagger: OPEN/REGRESSED in effect: code gate exists (TRE-948) but ST__SERVER__ENVIRONMENT is unset so spec is live 200 (API-001).
- M3 auth rate limit: FIXED (RateLimitGroup::AuthAttempt 20/min/IP via CF-Connecting-IP, rate_limit.rs; refresh also per-user + 120/min/IP, auth.rs:604-624).
- M6 shared OPS_SERVICE_TOKEN: PARTLY; support-notify (SUPPORT_NOTIFY_TOKEN) and internal (ST_INTERNAL_TOKEN) have dedicated tokens, but ~55 admin routes still share one static token (API-002).
- M7 CORS: allowlist works live (evil origin not reflected). Wildcard-refusal assert only runs when ENVIRONMENT is production/staging (router.rs:1693) which is unset, so a `*` in the secret would not abort boot (covered in API-001). `ST__SERVER__CORS_ALLOWED_ORIGINS` is in secrets.enc.yaml (value not read).
- "21 /internal/* reachable": CONFIRMED by code, actually 24 routes (11+9+3+1) mounted on the public listener (API-004).
- LOGIN_WHITELIST_ENFORCED: code is fail-safe (middleware.rs:449) but prod value lives in SOPS (secrets.enc.yaml:75); repo diagram says "false (wall down)" and the CF doc says false; unverified (APP-003).

## Findings

### APP-001  Session JWT: single shared HS256 secret, no iss/aud/jti, indefinite sliding refresh, no user-initiated revocation
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: High
- Affected: st-users jwt/auth, st-api require_auth, st-ws-server, st-ai
- Evidence: crates/st-users/src/jwt.rs:16,244-250 (`Validation::new(HS256)`, default leeway 60s, no issuer/audience), :123-153 (24h lifetime, claims only sub/user_id/wallet/iat/exp); jwt.rs:268-306 + auth.rs:359-409: an EXPIRED token is refreshable up to 720h after its `iat`, and each refresh issues a new token with a fresh `iat`, so a stolen token yields indefinite access as long as it is refreshed once per 30 days; only revocation is `sessions_valid_after`, set solely at account deletion (account_deletion/commit.rs:280) - no logout/sign-out-everywhere/rotation endpoint found. Same secret JWT_SECRET verifies in st-api, st-ws-server (auth.rs:81, leeway 5), st-ai (auth.py:99) and is in the shared Secret mounted by every pod (APP-002). View-as-user and MCP-delegated tokens are signed with the same key (jwt.rs:158,193).
- Missing property: bounded, revocable sessions; key separation per audience.
- Attack scenario: XSS or malware on a user device steals the localStorage JWT (FE finding H3) -> attacker refreshes forever; user cannot kill the session. Any pod compromise (APP-002) yields JWT_SECRET -> forge tokens for any user_id (including view tokens).
- Impact: persistent account takeover (trading, bot control, wallet export subject to passphrase), forging of any identity.
- Exploitability conditions: token theft or secret exposure.
- Validation: static only. Algorithm is pinned (HS256 only; `none`/RS confusion not possible), exp required, tokens accepted only via `Authorization: Bearer` (middleware.rs:25-30) and WS `?token=`; no cookies.
- Existing controls: per-request user existence + allow-list + lifecycle recheck (middleware.rs:118,169-196); ro/MCP tokens refused as sessions (jwt.rs:256).
- Remediation: add per-user session epoch revocable by user ("sign out everywhere", bump on password-equivalent events), cap absolute session age (do not extend iat past a max), add iss/aud and separate keys for ws/ai/view tokens, consider asymmetric signing for verifiers that only verify.
- Regression test: refresh chain older than N days must fail; bumping epoch invalidates old token on HTTP and WS.
- References: CWE-613, CWE-324, OWASP ASVS 3.3
- Related: APP-002, APP-005

### APP-002  Whole `trenchers-secrets` mounted into internet-facing pods (st-ws-server, st-indexerd) and most workloads
- Class: CONFIRMED-MISCONFIG   Severity: High   Confidence: High
- Affected: k8s/frankfurt/apps/st-ws-server.yaml:154-156, st-indexerd.yaml (envFrom x2), st-api, st-botd, st-ai, st-labd, alt-fleetd, st-wallet-tracker*, treasury-sweep, st-rt-canary
- Evidence: `envFrom: secretRef: trenchers-secrets`; the Secret holds (key names only, secrets.enc.yaml) JWT_SECRET, DATABASE_URL/MIGRATION_DATABASE_URL, BOT_KEYSTORE_MASTER_KEY, TREASURY_MASTER_SEED, PRIVY_APP_SECRET/PRIVY_AUTHORIZATION_KEY, OPS_SERVICE_TOKEN, ST_INTERNAL_TOKEN, MCP_GATEWAY_TOKEN, CLICKHOUSE_PASSWORD, HELIUS_API_KEY. Contrast: st-mcpd picks keys one by one and says why (st-mcpd.yaml:10-14); st-wallet-tracker-api has no envFrom.
- Missing property: least privilege / blast-radius isolation. st-ws-server needs JWT_SECRET+REDIS_URL; st-indexerd needs CH/Redis/Helius.
- Attack scenario: any RCE/SSRF/dependency compromise in the public ws-server or indexer (root, no netpol, default SA - lead facts) -> read env -> forge any JWT, call all ops-token/internal routes, read/modify Postgres, decrypt bot keystore, drain Privy-delegated wallets.
- Impact: full platform and fund compromise from the least-hardened internet-facing component.
- Exploitability conditions: a code-exec primitive in any such pod.
- Validation: static manifest read. Remediation: per-workload Secrets with explicit secretKeyRef lists; ws-server gets only JWT_SECRET/REDIS_URL; separate TREASURY/KEYSTORE secrets to the pods that sign. Regression: CI test asserting no envFrom of trenchers-secrets on LB-fronted deployments.
- References: CWE-269, CWE-250, CIS K8s 5.4.1. Related: APP-001, API-002, API-004

### APP-003  Login allow-list ("LOGIN_WHITELIST_ENFORCED") production value unverified; repo artifacts indicate wall down
- Class: PLAUSIBLE-NEEDS-VALIDATION   Severity: Medium   Confidence: Low
- Affected: st-api /auth/privy, require_auth, st-ai
- Evidence: semantics are fail-safe: only false/0/no/off lowers the wall (middleware.rs:449-454); enforced on login (auth.rs:241-249), refresh (auth.rs:649-657) and every request (middleware.rs:118,182-195). Prod value is in secrets.enc.yaml:75 (encrypted, not read) - NOT in k8s/frankfurt/apps/st-api.yaml (only staging sets it, k8s/staging/apps/st-api.yaml:129). docs infra-diagram.excalidraw:2492 says prod `LOGIN_WHITELIST_ENFORCED=false`; architect/cloudflare-pro-architecture.md:995 lists it as false.
- Missing property: default-deny access gate (if false: any Privy login creates an account).
- Attack scenario: if false, anyone can register unlimited accounts (resource abuse, referral farming, paper-SOL, AI quota, Helius credit via /solana/rpc, API-006). Live trading still needs per-user `live_trading_enabled` (default false, auth.rs:261).
- Impact: abuse/cost; no direct fund access.
- Validation needed: `kubectl -n trenchers exec deploy/st-api -- printenv LOGIN_WHITELIST_ENFORCED` or boot log line, or decrypt via sops by an authorized operator; or ops `platform_whitelist` (read-only, denied here).
- Existing controls: per-IP auth limits, Privy signup friction. Remediation: confirm intended; if intentional, document and add per-account quotas. References: CWE-284. Related: API-006

### APP-004  WebSocket tier: no connection caps, no frame/size caps, unbounded per-session subscription sets, no Origin check
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: Medium
- Affected: crates/st-ws-server/src/ws_route.rs, crates/st-ws/src/manager.rs
- Evidence: ws_handler (ws_route.rs:357-481) upgrades guests with no token, no Origin check (no origin logic anywhere in st-ws-server/st-ws), no per-IP/global session limit (only /pulse has a cap, main.rs:624-650), no `max_message_size`/`max_frame_size` configuration (grep empty -> axum/tungstenite defaults 64 MiB/16 MiB). `SubscribePrice`/`SubscribeWallet`/`SubscribeTokenData` insert arbitrary client strings into uncapped HashSets (manager.rs:5493,5509,5530); room/exec_ctx/viewport/boards have caps (manager.rs:29,70,115,121). No CF rate-limit rule on the ws host (lead facts: only api+pulse).
- Missing property: resource limits per session/IP.
- Attack scenario: unauthenticated clients open many sockets and send huge/many subscribe strings -> memory growth on a single-purpose pod (A).
- Impact: availability of realtime tier. Confidentiality is NOT affected: user-scoped events are routed only to sessions whose verified user_id equals the event's scoped user, nil guarded (manager.rs:2625-2650,2662); guests carry nil. CSWSH not applicable (token in URL, not cookie).
- Validation: static only. Remediation: cap sets, validate mint/wallet length (base58 <=44), `WebSocketUpgrade::max_message_size(64KiB)`, per-IP session cap (CF-Connecting-IP), CF rate limit on ws host. Regression: test that 10k distinct SubscribePrice does not grow set past cap.
- References: CWE-770, CWE-1284. Related: API-005

### APP-005  WebSocket sessions are not re-admitted against the allow-list/account; token travels in URL
- Class: DEFENSE-IN-DEPTH   Severity: Low   Confidence: High
- Evidence: st-ws-server verifies only signature+exp(+5s)+deletion revocation key (ws_route.rs:398-417, auth.rs:75-107); it never checks whitelist or existence (no Postgres). st-api /ws does check lifecycle (routes/ws.rs:60-80) but not allow-list. Token is read from `?token=` only (ws_route.rs:397; st-api routes/ws.rs:35); header form documented in auth.rs:3 is not implemented. URL tokens can land in CF/edge logs; st-api TraceLayer::new_for_http default span carries the full URI at DEBUG (router.rs:763); trace_http uses matched path only (middleware.rs:514).
- Impact: a user removed from the allow-list keeps private frames up to 24h; token exposure in logs. Remediation: short-lived single-use WS ticket minted by an authenticated POST; periodic revalidation. References: CWE-598. Related: APP-001

### APP-006  MCP OAuth: auto-approve rules and consent-phishing surface (design is otherwise strong)
- Class: DEFENSE-IN-DEPTH   Severity: Low   Confidence: Medium
- Evidence: crates/st-api/src/mcp/oauth.rs:164-186: consent auto-approved for loopback redirects, listed native schemes, and CIMD clients whose client_id host is in a trusted list (github.com, google.com, openai.com, ...); `bots:live` can be requested explicitly and is auto-approved with "No step-up" (oauth.rs:~765-771), each live money action still needs an in-app approval (policy.rs:34-40 WalletMove always approval). DCR client with https redirect is never auto-approved.
- Impact: a malicious local app registering a custom scheme/loopback listener can obtain a token (scopes up to bots:write, plus bots:live request ability) after the user merely visits a crafted link while logged in. Money movement still gated by human approval.
- Remediation: require explicit click for any grant that includes bots:live; drop broad domains (google.com, github.com) from trusted CIMD hosts. References: RFC 9700 4.x, CWE-1021.

### APP-007  Ownership checks rely on the service layer; repo primitives and error codes leak existence
- Class: DEFENSE-IN-DEPTH   Severity: Informational   Confidence: High
- Evidence: `require_owned_bot` returns 403 "bot {id} not owned by caller" vs 404 for missing (routes/bots.rs:144-155) -> bot-id existence oracle (UUIDv4, infeasible to enumerate; internal AI seam deliberately uses 404 for both, internal_ai.rs:30-34). `CopyTargetRepo::toggle(id, enabled)` updates by id only (st-db/src/repo_copytrade.rs:81-113); the only caller scopes by `list_by_user` first (st-copytrade/src/engine.rs:249-262) so no IDOR today. Delete uses `id AND user_id` (repo_copytrade.rs:128).
- Remediation: return 404 for both; add `AND user_id` to `toggle`.

### API-001  `ST__SERVER__ENVIRONMENT` unset in prod: Swagger/OpenAPI exposed, dev CORS/safety rails
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: High
- Affected: st-api (api-production.trenchers.ai)
- Evidence: default is "development" (st-config/src/lib.rs:1316); the variable appears nowhere in k8s/frankfurt (apps/st-api.yaml env list, secrets key names). router.rs:725-780 mounts SwaggerUi only when env not production/staging. LIVE: GET /api/docs/openapi.json -> 200. Also gates: CORS wildcard refusal (router.rs:1693), admin_arena_publications.rs:53 and arena_paper_bots.rs:307 environment checks.
- Missing property: docs off and prod safety rails on in production.
- Attack scenario: recon of every annotated route (incl. admin/internal shapes, openapi.rs:165-181); lowers cost of finding ops-token surface (API-002/004).
- Impact: information disclosure; the dev-mode arena rules are unverified.
- Remediation: set ST__SERVER__ENVIRONMENT=production in st-api.yaml (and ws/others that read it); keep CI test asserting it. Regression: GET /api/swagger -> 404 in prod.
- References: CWE-200, OWASP API8. Related: M2

### API-002  ~55 state-changing `/admin/*` routes behind ONE static shared token on the public API host
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: Medium
- Evidence: router.rs:370-556 (ops-token stack), middleware.rs:303-327 (`X-Ops-Token`, constant-time; length leak only). Capabilities: grant `live_trading_enabled` (admin_users.rs), mint 30-min read-only view tokens for ANY user (admin_users.rs:285-345; actor is the caller's self-asserted `x-ops-actor`, :262-275), credit paper SOL, change tiers, whitelist add/remove, feature-flag modes, AI model/provider catalog, indexer ingest source, arena controls. Same host/listener as user traffic; CORS allows `x-ops-token` header (router.rs:1741-1746). Audit is `tracing` lines only (audit.rs, admin_users.rs:344), no durable append-only table written by st-api; no lockout on bad tokens beyond CF 600 req/10s/IP. Doc itself notes Zone Lockdown to ops IP was recommended (cloudflare-pro-architecture.md:557).
- Attack scenario: leak of OPS_SERVICE_TOKEN (also mounted in every pod, APP-002; used by ops console and ops MCP) -> from anywhere: enable live trading for attacker accounts, impersonate-read any user (balances, positions, AI chats), alter feature flags/whitelist.
- Impact: High on token compromise; no direct fund transfer path found (JWT admin pause/resume stack is disabled: ADMIN_USER_IDS empty).
- Existing controls: token >=? (length unverified), constant-time compare, view tokens read-only (middleware.rs:73-96) and short-lived.
- Remediation: Cloudflare WAF/Access or IP allow-list for `/admin/*` and `/internal/*`; per-caller tokens with scopes + rotation; signed actor assertion (HMAC over actor+timestamp) or mTLS; write admin audit rows in Postgres. Regression: request to /admin/* from non-ops IP gets 403 at edge.
- References: CWE-798, CWE-306, OWASP API5. Related: APP-002, API-004, M6

### API-003  st-indexerd mutating `/admin/*` routes exposed on the public pulse host; token compared with `!=`
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: Medium
- Evidence: http_server.rs:10985-11002 (six POST routes), handlers compare `presented != Some(expected)` (e.g. :10097-10098, :10542-10543; also debug_gate :9669) - not constant-time; no rate limit besides CF; INDEXER_ADMIN_TOKEN is provisioned in prod (st-indexerd-secrets.enc.yaml key, st-indexerd.yaml:179-183; boot log `admin_route_enabled`). Routes can clear ATH peaks / backfill ClickHouse (alert text pricing-telemetry-alerts.yaml:360 describes "ath_reset ... not recoverable"). pulse-production is reachable (live /backfill/status 200). Unauthenticated `/backfill/status` leaks program/backfill progress.
- Attack scenario: online timing attack is impractical over CF, but token leak or brute force of a short token gives data-integrity damage to platform market data.
- Remediation: constant-time compare; do not route /admin/* on the public LB (second listener or CF block); require leader/ops IP. Regression: GET/POST pulse-production /admin/recompute -> 403/404 at edge.
- References: CWE-208, CWE-306. Related: H1

### API-004  24 `/internal/*` service routes mounted on the public st-api listener
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: High
- Evidence: router.rs:575-700: /internal/support/notifications (SUPPORT_NOTIFY_TOKEN), /internal/ai/** (11 + 9 market + 3 lab; ST_INTERNAL_TOKEN, 403 on mismatch, 503 if unset). Routes include spawn/start/pause/fund/withdraw of PAPER bots (paper-only enforced: internal_ai.rs:20-26), `/internal/ai/market/query` (model-authored SQL under read-only CH role st_ai_ro, router.rs:662-690), lab cycle writes. user_id is caller-supplied but ownership re-checked, 404 for foreign bots (internal_ai.rs:30-34). ST_INTERNAL_TOKEN is in the shared Secret (APP-002).
- Impact: token compromise reachable from the internet; no money-moving real-SOL path on this surface.
- Remediation: serve /internal on a ClusterIP-only listener/port; block `/internal/*` at CF. Regression: `curl https://api-production.../internal/ai/default-bot-config` -> 404 at edge. Related: API-002, APP-002, 21 /internal item

### API-005  st-ws-server `/metrics` and `/ready` on the public port (live 200)
- Class: CONFIRMED-MISCONFIG   Severity: Low   Confidence: High
- Evidence: st-ws-server/src/main.rs:699 (`/metrics` on same router as `/ws`), live GET ws-production.trenchers.ai/metrics -> 200. st-api fixed this (TRE-947). Leaks connection counts, build/route labels, pod names.
- Remediation: bind metrics to separate in-cluster port like st-api. References: CWE-200, M1.

### API-006  `/solana/rpc`, `/solana/submit`, `/solana/blockhash` have no per-user rate limit (Helius credit burn)
- Class: PLAUSIBLE-NEEDS-VALIDATION   Severity: Medium   Confidence: Medium
- Evidence: routes/solana.rs:64-215: AuthUser only; no `check_rate_limit`; method allowlist (getAccountInfo, getMultipleAccounts, simulateTransaction, sendTransaction...) forwards the raw body (incl. all params) to the keyed RPC; shares only ConcurrencyLimit(20) + CF 600/10s/IP. Billed lane is metered but not capped (solana.rs:205-209). With the allow-list possibly off (APP-003) any signup can use it.
- Impact: financial/availability (RPC credit exhaustion affecting trading), not data. Batch arrays are rejected (method read from object).
- Remediation: per-user budget (e.g. new RateLimitGroup), param caps (getMultipleAccounts <=100, simulate size), return 429. Regression: 200 rapid requests -> 429.
- References: CWE-770, OWASP API4.

### API-007  Admin/audit trail is log-only; no security headers at origin
- Class: DEFENSE-IN-DEPTH   Severity: Low   Confidence: High
- Evidence: audit.rs:34-52 emits `AccessLog` to the `audit` tracing target only; live /health response carries no HSTS/X-Content-Type-Options/X-Frame-Options (CF only adds server header); CORS credentials=true with allow-listed origins is fine. JSON API so impact small.
- Remediation: durable admin_audit table; add tower-http SetResponseHeader (nosniff, HSTS at CF). 

## Verified-secure / rejected hypotheses
- REJECTED: JWT algorithm confusion/`none`: Validation pinned to HS256 in all three verifiers (jwt.rs:245, ws auth.rs:81, auth.py:99); exp mandatory in each; ro/mcp_ai delegated tokens refused as sessions at all verifiers.
- REJECTED: Privy account takeover by supplying a victim wallet: login proves wallet ownership via Privy identity before any by-wallet lookup (st-users/src/auth.rs:189-206, routes/auth.rs:281-296); Privy token verified ES256 with iss=privy.io, aud=app id, leeway 0 (privy_auth.rs:88-100). Deleted accounts/retired wallets/usernames blocked.
- REJECTED: auth brute-force: /auth/privy and /auth/refresh are per-IP (CF-Connecting-IP only, not XFF) and per-user limited; tokens are cryptographic, not guessable credentials.
- REJECTED: BOLA on bots/orders/trades/wallets/conversations/callouts/copytrade/gamification: all user-facing Path-id handlers carry AuthUser and ownership scoping (require_owned_bot, owned_order, repo get_by_signature(user_id,...), set_primary(user_id,...), copy delete `id AND user_id`); sampled and scripted over routes/*.rs. MCP routes are deny-by-default via POLICY table proven against real routes (mcp/policy.rs:1-15) and need the gateway header (gate.rs:243-249, constant-time).
- REJECTED: mass assignment: user-facing request structs (settings, username, bots, orders, trackers) contain no tier/points/admin/limit fields; tier/live flags only via ops-token routes.
- REJECTED: MCP OAuth flaws: PKCE S256 mandatory, codes single-use 60s with replay revoking the family, refresh rotation with reuse detection, tokens sha256-hashed at rest (256-bit random), CIMD fetch SSRF-fenced with DNS pinning, exact redirect matching, resource binding, st-mcpd holds no DB/JWT/keystore secrets and has Host/Origin guard; MCP cannot reach /trade/*, /admin, /internal, wallet export (policy.rs).
- REJECTED: error leakage: ApiError returns generic bodies, full detail only logged (error.rs:~480-500); no stack traces/SQL found. Minor: Json parse errors echo serde text (routes/bots.rs:2123).
- REJECTED: wallet export: needs user passphrase to decrypt the stored key, 3/hour rate limit (wallets.rs:101-124, st-users/src/wallet.rs:166-192).
- REJECTED: CORS reflection: live evil Origin not echoed; production wildcard assert exists (but see API-001). Indexer permissive CORS is intentional for public read-only data with no credentials.
- REJECTED: WS cross-user leakage: per-user routing by verified session user id, nil-guard (manager.rs:2620-2660); resync lane validates mint shape (resync.rs:351-359,589).
- Indexer `/debug/*`: closed (DEBUG_ROUTES_TOKEN absent from every secret; 404).
- st-wallet-tracker-api, st-ai, st-labd, alt-fleetd: not internet-exposed; token auth sound.

## Coverage
Inspected: st-api router/middleware/auth/rate_limit/error/admin*/internal_ai/solana/wallets/orders/trades/users/copytrade/mcp (oauth, tokens, cimd, policy, gate), st-users (jwt, auth, privy_auth, wallet), st-ws-server (main, ws_route, auth), st-ws manager (ClientMessage, is_interested), st-indexer http_server router + admin/debug gates, st-mcp http/auth, st-wallet-tracker api/auth, st-ai api auth/internal, st-labd, alt-fleetd bind, k8s/frankfurt apps/services/secrets key names. Tools: grep/sed/python scan (scratchpad aud/fnscan.py), 5 curl GETs listed above. Not done: per-handler SQL review of all ~170 protected routes (sampled: bots, orders, trades, wallets, copytrade, callouts, gamification, feature_updates, users); social/private chat/arena/profile images/referral/rakeback claim internals only skimmed; no decrypted secrets, no live cluster state (kubectl and ops MCP denied by harness).

## Open questions needing access or authorized tests
1. Live value of LOGIN_WHITELIST_ENFORCED, ST__SERVER__ENVIRONMENT, ADMIN_USER_IDS, OPS_SERVICE_TOKEN length/entropy in the running st-api pod (`kubectl exec ... printenv` length-only).
2. Whether CF has any rule blocking /admin/* and /internal/* on api-production and /admin/* on pulse-production (authorized unauthenticated POST with no token should return 401/403/404 from origin, not edge, today).
3. Per-user rate behavior of /solana/rpc under a staging test account.
4. Deep review of social, private_chat, arena clone/publish, rakeback/tier claim, referral for ownership and idempotency.
