# 07 — Application and API security (solana-terminal + trenchers_fe)

Sources: `_work/auth-api.md`, `_work/trading.md`, `_work/input-validation.md`, `_work/frontend.md`,
`_work/data.md` (DB-010 SQL review). Full finding entries: `05-FINDINGS-REGISTER.md`. Live checks: five
unauthenticated GETs by the auth specialist (logged in 15), two by the lead, five static-asset GET/HEADs by the
frontend specialist, two by the infra specialist against the open support LB.

## 1. Authentication and sessions

**Model.** Privy login (ES256 ID token verified with `iss=privy.io`, `aud=app id`, leeway 0) proves wallet
ownership before any by-wallet lookup; st-api then issues a 24 h HS256 JWT (`sub`, `user_id`, `wallet`, `iat`,
`exp`) with one shared `JWT_SECRET`. Tokens are accepted only as `Authorization: Bearer` (no cookies → no CSRF)
and as `?token=` on WebSocket URLs. `require_auth` re-checks user existence, allow-list and lifecycle on every
request. Read-only "view-as-user" and MCP-delegated tokens are signed with the same key and refused as sessions.

| Verified good | Gaps |
|---|---|
| Algorithm pinned (HS256) in st-api, st-ws-server and st-ai; `exp` required; no `none`/RS confusion (REJ) | **APP-001** no `iss`/`aud`/`jti`; refresh accepts an expired token up to 720 h after its `iat` and issues a fresh `iat` → indefinite sliding sessions; the only revocation is account deletion; no "sign out everywhere" |
| Per-IP (CF-Connecting-IP only) and per-user limits on `/auth/privy` and `/auth/refresh` (prior M3 fixed) | **APP-003** `LOGIN_WHITELIST_ENFORCED=false` in production (verified from the live Secret, boolean only): any Privy identity gets an account |
| Privy account-takeover by supplying a victim wallet rejected (REJ) | **FE-004** JWT in `localStorage`, WS token in the URL; **OBS-007** those WS tokens are recorded in Cloudflare analytics; **APP-005** WS sessions are not re-validated against the allow-list/account |
| Deleted accounts, retired wallets and usernames blocked | **K8S-001** `JWT_SECRET` is present in eight pods incl. the public WS relay and indexer |

## 2. Authorisation

**Model.** Router groups in `crates/st-api/src/router.rs` carry `require_auth`; admin groups add
`require_admin` (JWT + `ADMIN_USER_IDS`, which is **empty** in prod, so that stack is inert) or the ops-token
gate (`X-Ops-Token == OPS_SERVICE_TOKEN`, constant-time). Every user-facing handler with a path id takes
`AuthUser` and scopes by owner (`require_owned_bot`, `owned_order`, `get_by_signature(user_id,…)`,
`set_primary(user_id,…)`, copy delete `id AND user_id`), verified by a scripted scan over `routes/*.rs` and
sampling of bots, orders, trades, wallets, copytrade, callouts, gamification, feature updates, users. MCP tool
routes are deny-by-default via a policy table proven against real routes; money moves need in-app approval.

| Verified good | Gaps |
|---|---|
| No BOLA found on sampled user resources; no mass assignment (no tier/points/admin fields in request structs) | **API-002** ~55 state-changing `/admin/*` routes on the public API host behind one static shared token that also lives in every pod; capabilities include granting live trading, minting read-only view tokens for any user, crediting paper SOL, tiers, flags, whitelist, AI catalogue, indexer ingest source |
| Managed/imported wallet registration proven via Privy's wallet list for the caller's DID | **API-004** 24 `/internal/*` routes on the public listener (paper-bot control, model-authored market SQL under `st_ai_ro`, lab cycles) behind `ST_INTERNAL_TOKEN` (also in every pod) |
| `/internal/ai/*` writes are paper-only and 404 on foreign bots | **API-003** six mutating indexer `/admin/*` routes on the public pulse host, non-constant-time compare, `/backfill/status` public |
| View tokens are read-only, 30 min, non-GET refused centrally | **APP-007** 403-vs-404 existence oracle; `CopyTargetRepo::toggle` by id only (no IDOR today) |
| MCP OAuth: PKCE S256, single-use codes, family revocation, rotation with reuse detection, SHA-256 at rest, SSRF-fenced CIMD, exact redirect match | **APP-006** auto-approval for loopback/native/trusted-CIMD clients incl. `bots:live` requests (money still approval-gated) |
| | **INJ-004** the support bot trusts a client-writable Chatwoot identifier as the product user id (cross-account read of email/wallets/positions/configs) — pending the inbox HMAC setting |
| | **OBS-008** admin actions not durably audited |

## 3. Input validation and injection

| Area | Result |
|---|---|
| SQL / ClickHouse injection | **None found** (DB-010): ~1,100 SQL `format!` sites triaged; request-reachable interpolation gated by base58/32-byte validators; Postgres inputs bound; LIKE escaped; dynamic fragments from enums/constants. Hardening: `identity_ch.rs` strips `'` not `\`; quoting helpers trust callers. |
| SSRF | **INJ-001 (High, confirmed in code)**: token image proxy and metadata enricher fetch attacker-chosen URLs from on-chain metadata with no private-IP guard, redirects followed, body returned (non-blind). The correct guard exists in `mcp/cimd.rs`. **INJ-002**: `/img` serves upstream HTML/SVG with upstream Content-Type, immutable 7 d, no nosniff. **INJ-003**: metadata JSON fetch unbounded. Negative: no user-set webhook URLs; X handle regex; share poster id validated; wallet-tracker proxy constant paths; st-mcp redirects disabled. |
| Path traversal / files | None: `/img/{mint}` base58-gated, canonicalised cache dir, symlink refusal; profile images decoded, bounded, re-encoded, digest-named. |
| Deserialization / parsers | On-chain parsers bounds-checked (no reachable panic from attacker tx data); bot config intentionally ignores unknown fields with anti-crash bounds only (TRD-009); 1 MiB body limit; WS inbound JSON parsed without a frame-size cap (DOS-007). Recommend per-tx `catch_unwind` + alert (RS-001). |
| Numeric safety | `overflow-checks` off in release (RS-001); reviewed money paths use checked/saturating/u128; **TRD-006** `Decimal` overflow panic on `max_fee_sol` (task-local); **TRD-007** unbounded priority fee/tip, `as u64` truncation (self-harm). |
| Header trust | Only `CF-Connecting-IP` is trusted (never XFF/X-Real-IP) across st-api, indexer, batch routes, st-mcp — correct as long as LBs stay CF-locked; the residual is **CF-002** (any Cloudflare tenant can reach origin). |
| Fail-open defaults | **API-001** `server.environment` defaults to "development" (Swagger live, CORS asserts disarmed); allow-list flag parsing is fail-safe (good) but set to false; rate-limit groups fail open on Redis error except deletion/chat (TRD-010). |
| Secret comparisons | st-api, st-support, ops MCP constant-time; indexer admin/debug and two ops webhook routes not (INJ-011). |
| LLM surfaces | **INJ-009** indirect prompt injection (X/web/token text) can reach `apply_config` on live bots within validation bounds; **INJ-008** holmes-api `/ask` unauthenticated with cluster-wide log/configmap read and argv pass-through; **FE-009** chat markdown renders remote images (exfil channel). Money tools are paper-only / human-confirmed (good). |
| Error handling | Generic error bodies; no stack traces/SQL; external-API URL keys redacted (REJ). |

## 4. WebSockets (st-ws-server, st-ws)

| Lifecycle step | State |
|---|---|
| Handshake auth | optional `?token=` JWT (signature + exp + deletion-revocation key); guests allowed with nil user id |
| Origin validation | **none** (DOS-007) |
| Subscription authz | user-scoped events routed only to the verified user id, nil-guarded (REJ); rooms require subscription before `request` frames |
| Limits | rooms 5/session (max 32), exec_ctx 4, pulse mints 256, boards 32; **price/wallet/token_data sets unbounded; no connection or per-IP cap; 64 MiB message / 16 MiB frame defaults; inbound size check after full buffering** |
| Timeouts / heartbeat | 10 s write timeout, TCP keepalive guard, dead-client reap ~90 s without pong |
| Slow clients / backpressure | bounded 256-frame channel, keep-latest conflation, kick 4008 (REJ) |
| Fan-out | one Redis subscription per pod; per-session buffers; `token_data` subscribe spawns a task + Redis PUBLISH per fresh mint |
| Reconnect / replay | FE jittered ladder capped at 15 s, unlimited attempts, resubscribe + hydrate each time (FE-008) |
| In-cluster amplification | resync lane turns WS `request` frames into `GET st-indexerd/.../candles` inside the cluster, bypassing Cloudflare (DOS-008) |
| Metrics | `/metrics` and `/ready` on the public port (API-005) |
| HTTP controls bypassed | WS host has **no Cloudflare rate limit**; tokens in URLs appear in edge analytics (OBS-007) |

## 5. Trading, bots, signing and custody

**Custody model (verified).** User/agent/bot/managed/imported wallets are Privy embedded wallets (keys in
Privy's TEE; DB holds wallet id + pubkey); the backend signs through Privy with one app-wide
`PRIVY_APP_SECRET` + P-256 `PRIVY_AUTHORIZATION_KEY` (delegated signing, no policy attached — FE-006). Legacy
custodial bot keys: per-bot DEK AES-256-GCM, DEK wrapped by an env-var KEK (`env:v1`), no AAD, no rotation
(DB-006). Legacy passphrase wallets: Argon2id(19 MiB, t=2) + AES-GCM. Treasury fee shards (32) are HKDF-derived
on demand from `TREASURY_MASTER_SEED`; `RAKEBACK_PAYOUT_KEYPAIR`, `TREASURY_OPS_PAYER_KEYPAIR` and the ALT fleet
authority are base58 secret keys in env. **All of these live in `trenchers-secrets`, mounted into eight
workloads including the public WS relay and indexer (K8S-001), and the same values are present in staging
(K8S-002); rotation after the June-2026 history leak is unevidenced (IAM-003).**

| Verified good | Gaps |
|---|---|
| No request field names a money-out recipient; all destinations server-derived (withdraw → user's Main Privy wallet; payouts → `users.wallet_address`; archive → main ATA; sweep → manifest destination) | **TRD-004** legacy passphrase-wallet routes live and unused: raw keys in bodies over the plaintext CF→origin hop; export limiter fails open; Argon2 inline on async workers; no caps |
| Server assembles every instruction; `/trade/swap/prepare\|complete` verifies ed25519 over server-stored bytes; `/solana/submit` relays only owner-signed txs | **FE-005** browser signs server-built bytes headlessly without instruction/destination checks — safe only while transport and backend are intact (CF-001) |
| Double-withdraw/claim races: journal-before-chain, keyed replay, one-way sweep state, advisory locks, single-use tier claims, rakeback pending-insert + reconciler | **DB-002** `botcmd` control frames unsigned: any Redis writer (any pod today, DB-001) can force-sell/force-buy on a victim's live bot |
| Deposits not credited from RPC data; `finalized` for archive/expiry proofs; no webhook receivers to forge | **INJ-012** Jupiter prebuilt transactions signed with only forbidden-pool checks + simulation (bridge path has a strict validator) |
| Slippage capped (default 5 000 bps ceiling), amounts positive `Decimal`, DCA/TWAP bounds | **TRD-007/006** unbounded priority fee/tip; `Decimal` overflow panic |
| MCP money moves require in-app approval; fund/withdraw idempotent | **TRD-008** bot creation unlimited (non-atomic 1 000 cap, no rate limit, no botd admission); **TRD-011** rakeback+referral can exceed 100 % of fee for an attacker-owned upline (needs $5 M/30 d volume) |
| AES-GCM random nonces, per-bot DEK, zeroize of intermediates, HKDF | **DB-006** env KEK, no AAD, key ciphertext readable by broad roles; **FE-006** no Privy policy on the server signer |
| No `unsafe` in trading crates; low `unwrap` counts in handlers; no blocking I/O in async except Argon2 | **RS-001** `overflow-checks` off, `panic=unwind`, no `catch_unwind` per on-chain tx |
| On-chain programs: none in repo (off-chain only) | **API-006** `/solana/rpc`/`submit` burn the keyed Helius budget with no per-user limit |

## 6. Frontend (trenchers_fe)

| Area | Verified good | Gaps |
|---|---|---|
| XSS | zero sinks (`dangerouslySetInnerHTML`/`innerHTML`/`eval`…); react-markdown without rehype-raw; links through `safeExternalHref`; postMessage handlers check origin + source; `/connect/*` and the bridge enforce `frame-ancestors`; source maps 403 | **FE-009** markdown `img` from any https host; `support-attachments.tsx` `data_url` href unsanitised (low) |
| Redirects | `safePostAuthTarget` strict; ops-view same-origin; MCP redirect verified | — |
| Secrets in bundle | bypass token absent; mock flags false (guarded) | **FE-001** Helius key in `VITE_SOLANA_RPC_URL`; **FE-002** every `VITE_*` inlined incl. Vercel system vars |
| Session | 24 h expiry; identity-change reset | **FE-004** JWT in localStorage + WS URL; **FE-018** js-tier session-wallet seed in storage (co-sign only) |
| Third-party telemetry | autocapture off, network capture off, URL secrets stripped, `sendDefaultPii:false` | **FE-003** replay unmasked (`maskAllInputs:false`); MCP PAT display not excluded; **FE-017** email/wallet in identify payloads |
| Headers / CSP | HSTS preload, nosniff, XFO SAMEORIGIN, COOP, Permissions-Policy enforced | **FE-011** CSP Report-Only; `img-src https:`; missing App Insights host; stale header files |
| Signing UX | Privy key export in Privy's iframe; import fields masked | **FE-005** headless swap signing; **FE-006** no delegation policy |
| Iframes | clipboard not delegated | **FE-010** no `sandbox`; unvalidated mint in embed URL; unknown-reputation host |
| API/WS client | jittered WS ladder; 429 gate | **FE-007** retry amplification (fix not merged); **FE-008** reconnect cap |
| Serverless | `api/s.ts` safe (regex id, escapeHtml, fixed host) | **FE-014** `api/share/pnl` quota bypass + polyglot uploads |
| Dependencies | no known-compromised npm versions; pnpm 10 blocks dep scripts; no lifecycle scripts | **FE-013** audit never gates; 2 critical / 21 high; overrides below fix |
| CI | greptile-gate safe; autofix constrained | **FE-019 / SCM-003** no required checks, stale approvals, team Vercel token |
| Chatwoot widget | — | **INJ-004** identity set without `identifier_hash` |

## 7. Prior-audit status (Aug-2026 / Sep-2026)

| Prior item | Status 2026-10-27 |
|---|---|
| C1 `.env.frankfurt` in history | still in history; rotation of custody/JWT/Privy keys unevidenced (IAM-003) |
| H1 indexer public LB | by design; CF-locked; mutating admin routes still on it (API-003) |
| H2 LB source ranges | fixed for 8 app LBs; 5 non-app LBs still open (K8S-008) |
| H3 JWT in localStorage | open (FE-004) |
| M1 `/metrics` public | fixed for st-api; open for st-ws-server (API-005) |
| M2 Swagger | code gate exists but env var unset → live (API-001) |
| M3 auth rate limit | fixed |
| M4/M5 Helius key / bypass token in bundle | key regressed via Vercel env (FE-001); bypass token absent |
| M6 shared ops token | partly (dedicated support/internal tokens) but ~55 admin routes still on one token (API-002) |
| M7 CORS | allow-list works live; wildcard assert disarmed by API-001 |
| M8 NetworkPolicies | open (K8S-004) |
| M9 public ops LBs | open (K8S-008) |
| Anonymous WS firehose | open (DOS-007) |
| `ST__SERVER__ENVIRONMENT` unset | confirmed from the live Secret (API-001) |
| `LOGIN_WHITELIST_ENFORCED` false | confirmed from the live Secret (APP-003) |
| 21 `/internal/*` reachable | confirmed, 24 routes (API-004) |

## 8. Remediation direction (details in 12)

1. Split secrets and keep signing authority out of public pods (K8S-001/002); rotate (IAM-003).
2. Sessions: epoch-based revocation, absolute max age, `iss`/`aud`, WS tickets, token out of URLs and
   localStorage (APP-001/005, FE-004, OBS-007).
3. Admin/internal surfaces off the public listeners or behind edge allow-lists; per-caller credentials; durable
   audit (API-002/003/004, OBS-008).
4. Environment default fail-closed and set in manifests (API-001); whitelist decision documented (APP-003).
5. SSRF-safe outbound client for on-chain-derived URLs; image content allow-list + nosniff (INJ-001/002/003).
6. Sign `botcmd` frames and authenticate Redis (DB-002/DB-001).
7. Retire or harden legacy wallet routes; per-user budgets on RPC relay; bot-creation limits (TRD-004, API-006, TRD-008).
8. Frontend: rotate Helius key, static env reads + dist guard, mask replay, enforce CSP, merge retry fix,
   instruction allow-list before signing, Privy delegation policies (FE-001…007).
9. Chatwoot HMAC identity validation (INJ-004); holmes-api auth (INJ-008); confirmation gate for AI writes (INJ-009).
