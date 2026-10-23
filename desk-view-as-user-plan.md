# Trench Desk "View as user" — plan of record

Status: PLAN, not started. Author: Anand + Claude, 2026-09-08.
Repos touched: solana-terminal (st-api, st-users, st-ai), trenchers_fe, trenchers-ops.

## 1. What we are building

A button on every Trench Desk contact profile (`ops.trenchers.ai/desk/<userId>`) that opens the
real product frontend on `/ai-agent`, showing **that user's live state** (fleet, positions,
watch feed, PnL, paper balance, AI conversations, notifications), in a **read-only** session
that cannot change anything, cannot spend anything, and cannot be turned into a real session.

The product frontend renders it. Ops does not re-implement any UI. The backend serves the
user's data through the exact endpoints and WebSocket frames the user's own browser uses.

## 2. Why this design (one sentence per load-bearing fact)

- st-api mints its own HS256 session JWT (`st-users/src/jwt.rs`, `Claims{user_id, sub, wallet, wl_bypass}`) and **all four verifiers** (st-api HTTP `middleware.rs:36`, st-api `/ws` `routes/ws.rs:72`, st-ws-server `auth.rs:47`, st-ai `api/auth.py:70`) accept the same secret and read `user_id`/`sub`. So a token minted server-side for user X is honoured everywhere with **zero data-path changes**.
- The frontend has exactly one identity source: the `trenchers.auth.blob` in localStorage read by `loadAuth()` (`src/lib/auth.ts`). HTTP bearer, WS `?token=`, and every user-scoped cache key (`botQueryKeys` via `currentAccountId()`) derive from it. Swapping identity is already a supported transition (`auth-context.tsx:88` clears caches on `user_id` change). So "become user X" is one storage write.
- WebSocket scoping is purely server-side from the JWT (`st-ws/manager.rs:1101 owns()`); there is no client-selectable user topic, which means the ops viewer gets live bot frames for free and cannot request anyone else's.
- There is **no** central mutation layer, but `require_auth` (`router.rs:652, 696, 755`) is the single layer every user-facing mutating route shares. A method check there is a real server-side read-only guarantee; frontend hiding is only UX.
- The `whitelist_admin` route group is guarded by `X-Ops-Token` and already receives `x-ops-actor: <operator email>` from trenchers-ops (`whitelist-api.ts:192-193`). The mint endpoint slots in there with the actor known.

Rejected alternatives:
- Rebuild the /ai-agent page inside ops from admin endpoints: duplicates ~4.5k lines of page + ~15 components, drifts within weeks, and would never match the live WS behaviour.
- A dedicated "viewer" FE deployment (`view.trenchers.ai`): unnecessary because view mode is data-driven from the token; a separate host adds CORS/Privy/Vercel work for no isolation gain.
- Giving ops the user's Privy session: impossible and undesirable; Privy never enters this design. The viewer is never Privy-authenticated as the user, so on-chain signing is structurally impossible in view mode.

## 3. Architecture

```
ops desk profile ──(server action, requireOperator)──► POST /admin/users/{id}/view-token   [X-Ops-Token + x-ops-actor]
                                                            │ st-api mints HS256 JWT:
                                                            │   user_id=X, sub=X, wallet=X.wallet,
                                                            │   ro=true, act="<operator email>", pur="ops_view",
                                                            │   exp = now + 15 min
                                                            ▼
   window.open("https://www.trenchers.ai/ops-view#t=<jwt>&to=/ai-agent", "_blank", "noopener")
                                                            │
   FE /ops-view route (outside AuthGuard): parse fragment ─► sessionStorage["trenchers.auth.view"] ─► navigate to /ai-agent
                                                            │
   loadAuth() prefers the view blob when present ──► bearer + ws token + cache keys all become user X
                                                            │
   Every request carries ro=true ──► st-api require_auth: non-GET ⇒ 403 read_only_session
                                     st-ai require_served_user: non-GET ⇒ 403
                                     /auth/refresh: ro ⇒ 403 (token cannot be extended)
                                     /solana/rpc: ro ⇒ deny sendTransaction/simulateTransaction
```

Token transport is the URL **fragment**, never the query string: fragments are not sent to the
server, so Vercel, Cloudflare, st-api and Referer logs never see it. The FE strips it from the
address bar on consumption. Storage is **sessionStorage**, so the view lives and dies with that
tab and never overwrites the operator's own login in other tabs.

## 4. Backend (solana-terminal) — PR 1

### 4.1 Claims
`crates/st-users/src/jwt.rs`
- Add to `Claims`: `#[serde(default)] ro: bool`, `#[serde(default, skip_serializing_if = "Option::is_none")] act: Option<String>`, `#[serde(default, skip_serializing_if = "Option::is_none")] pur: Option<String>`.
- `serde(default)` means every existing token decodes with `ro=false`; no rollout ordering problem, no re-login for users.
- New `issue_view_token(config, user_id, wallet, actor, ttl)` — same secret, `exp = now + ttl`, `ro=true`, `pur="ops_view"`. TTL constant `VIEW_TOKEN_TTL_SECS = 900`.
- `decode_token_allow_expired` (refresh path) must return an explicit error for `ro` tokens.

### 4.2 Mint endpoint
`router.rs` `whitelist_admin` group (X-Ops-Token): `POST /admin/users/{id}/view-token`.
Handler in `routes/admin_users.rs`:
- 404 if the user does not exist.
- **Require** a non-empty `x-ops-actor` header (already sent by ops for browser-originated calls). This means the ops MCP `platform_api_write` tool, which sends no actor, cannot mint one; it is also disabled by default in `deploy/env.template`.
- Response `{ token, expires_at, user_id }`.
- `tracing::info!(target = "ops_view", user_id, actor)` so Loki has the mint.

### 4.3 Read-only enforcement (the actual guarantee)
`crates/st-api/src/middleware.rs` `require_auth`:
- After `decode_token`, if `claims.ro && !matches!(method, GET | HEAD | OPTIONS)` → `403 {"error":"read_only_session"}`.
- Record `viewer = claims.act` on the request span so every read done in view mode is attributable in Tempo/Loki.
- Insert a `ViewOnly` extension so specific handlers can branch (used by 4.4).
Because `protected`, `money` and `admin` all sit behind this layer, this single check covers every mutation the page can reach (bot lifecycle, config, allocate/withdraw, buy/sell, wallet fund/sweep, notifications-read, onboarding flags, live-confirm).

`routes/auth.rs` refresh: `ro` → 403. A view token can never be extended or exchanged.

### 4.4 Reads that need a second look under `ro`
- `POST /solana/rpc` (`routes/solana.rs:158`, method-allowlisted proxy). The frontend's keyless relay uses it for on-chain reads (balances). Under `ro`, allow the POST but deny `sendTransaction`, `simulateTransaction`, `requestAirdrop`. This is the one POST exception, and it is narrowed by JSON-RPC method, not opened wholesale.
- Sweep every route under `/auth/*`, `/wallets*`, `/me*` for responses containing key material or secrets (`private_key`, `secret`, `seed`, export endpoints). Anything found → 403 under `ro`. Expected result: none, since Privy holds keys, but the sweep is part of the PR and its result is written into the PR description.
- Rate limits (`rate_limit.rs`, key `rl:user:{subject}`): key by `act` when `ro` so an operator's browsing never burns the user's own Read bucket.
- `WS_MAX_CONNS_PER_USER` (default 12) is shared with the user; accepted for v1.

### 4.5 st-ai
`crates/st-ai/src/st_ai/api/auth.py`: decode `ro`; in `require_served_user`, `ro and request.method != "GET"` → 403. GET history/conversations still works, so the ops viewer can read the user's AI conversations. Chatting as the user is blocked (the model has server-side write tools; a single "hello" could spawn a bot).

### 4.6 st-ws-server
No change needed: the client protocol is subscriptions only; scoping comes from the token. Optional: emit a `ws_sessions{kind="ops_view"}` label for visibility.

### 4.7 Tests
- jwt: `ro` round-trips; a pre-change token decodes with `ro=false`; `decode_token_allow_expired` rejects `ro`.
- middleware: GET with `ro` passes; POST/PUT/PATCH/DELETE with `ro` → 403; refresh with `ro` → 403.
- solana relay: `ro` + `sendTransaction` → 403; `ro` + `getBalance` → proxied.
- st-ai: pin with a test in the style of `test_every_authenticated_route_re_checks_the_session` that every non-GET route rejects `ro`.

## 5. Frontend (trenchers_fe) — PR 2

### 5.1 Identity plumbing (the only load-bearing FE change)
`src/lib/auth.ts`
- `loadAuth()` returns `sessionStorage["trenchers.auth.view"]` when present, else the normal localStorage blob. One read path, so HTTP, WS and cache keys all follow.
- `isViewOnly()` decoded from the token's `ro` claim (no network; base64 decode like `decodeJwtExpiry`). `viewActor()`, `viewExpiresAt()` likewise.
- `clearViewSession()`; `signOut()` in view mode clears only the view blob and never the operator's own blob.

New route `/ops-view` (outside `AuthGuard`, next to `/login` in `main.tsx`): parses `#t=&to=`, validates `ro=true` and unexpired, writes the view blob, `history.replaceState` to remove the fragment, then `Navigate` to `to` (default `/ai-agent`; must be a same-origin path). Malformed or expired → a plain "This view link is invalid or expired. Reopen it from Trench Desk." page.

### 5.2 Hard guard (belt to the backend's braces)
`src/lib/api-auth.ts` `apiSend`, `authedFetch`, `buildRelayConnection`: if `isViewOnly()` and method is not GET → throw `ViewOnlyError` **before** the network call and raise one global toast ("Read-only view: nothing was changed"). Sends nothing even for a button we forgot to hide. Also:
- `ensureFreshAuth()`: skip refresh in view mode.
- 401/403 `read_only_session` handling: never call `deauthorize()` (which wipes localStorage and redirects to `/login`); instead surface the toast, or on expiry show the "View expired" overlay from 5.4.

### 5.3 Do not pollute the user's own telemetry (important, easy to miss)
Trench Desk computes "last seen" and activity **from PostHog by `distinct_id`**. If the viewer's tab identifies as user X, every ops look would show the user as active, create session recordings under their id, and open Chatwoot as them. In view mode:
- `analytics-bridge.tsx`: do not identify PostHog/Mixpanel as the user; identify as `ops-view:<actor>` or opt out entirely, and disable session replay.
- `auth-context.tsx:79` Sentry: tag `ops_view=true`, `viewer=<actor>`, user = actor not X.
- `chatwoot-bridge.tsx`: do not set identity; hide the Support button.
- Feature-update "seen", tour completion, onboarding writes: suppressed (they would 403 anyway; suppress to avoid noise).

### 5.4 Visible mode
- A persistent amber top banner on every page: "Viewing **<username or email>** · read-only · opened by <actor> · expires in mm:ss · Exit view". The banner is what stops an operator from ever mistaking the state for their own account.
- On expiry: full-page overlay "View expired. Reopen it from Trench Desk." with a link back to the desk profile. No auto-refresh by design.
- `useViewOnly()` hook. Hide or disable the primaries: Spawn agent, Ask AI composer (history stays readable), Add balance / Request SOL, Allocate, Buy on Watch Feed, Sell / Sell all, Fund / Withdraw / Sweep, Deposit / Withdraw drawers, control bar Start/Pause/Resume/Archive/Delete, config Save / Rollback, Go Live ceremony, account menu writes, notification mark-read. This is progressive polish; 5.2 is the safety.

### 5.5 Browser-local state that is not user-keyed (be honest in the UI)
- **Transactions tab** is a browser-local ledger (`lib/bot-funding-history.ts`), it has no backend. In view mode show: "Transactions are kept in the user's own browser and are not available here. Use Closed Positions / per-agent Activity for server-side history." Do not show the operator's own ledger.
- **Paper/Live lens** (`localStorage trenchers.environment`) is not user-keyed. In view mode default the lens from the user's fleet (live bots exist → Live, else Paper) and keep it per view session, not persisted.
- First-visit welcome, demo scratch bot, tours, `ai-agent-first-trade-gate` flags: all disabled in view mode.

### 5.6 Tests
- `/ops-view` consumer: valid token → blob written, fragment stripped, redirected; expired/`ro=false`/foreign `to` → rejected.
- `apiSend` under view mode never calls `fetch` for non-GET.
- `loadAuth()` precedence and `signOut()` isolation.

## 6. Ops (trenchers-ops) — PR 3

- `src/lib/view-as-api.ts`: `mintViewToken(env, userId)` → `opsCall(env, "POST", "/admin/users/${id}/view-token")`. The actor header is already added by `opsCall` when a browser session exists.
- `src/app/desk/actions.ts` `openViewAs(contactId, to = "/ai-agent")`: `requireOperator()` → mint → `recordEvent(kind: "viewed_as", detail: to)` (shows in the profile's Relationship timeline: "anand viewed the AI-agent page") → `logAudit("DESK_VIEW_AS", targetType: "platform_user")` → return `{ url }`. The URL is built server-side as `${appUrl}/ops-view#t=${token}&to=${to}`.
- `profile-rail.tsx`: new top section "Product view" with one primary button "Open AI-agent as this user ↗ (read-only, 15 min)". Client does `window.open(url, "_blank", "noopener,noreferrer")`. Later: a small menu for Fleet / Open positions / Watch feed / per-agent, all the same token with a different `to`.
- Env: `PLATFORM_APP_URL_PRODUCTION=https://www.trenchers.ai`, `PLATFORM_APP_URL_STAGING=https://dev.trenchers.ai` (desk is hard-wired to production via `DESK_ENV`; staging value exists for the e2e test in §8).
- Audit UI: add `DESK_VIEW_AS` to `ACTION_META` in admin/access, per the sync note in `audit.ts:3`.
- Permission: v1 = anyone with `desk` dashboard access (the outreach team is exactly who needs it; the session is read-only; every open is audited three times: ops AuditLog, DeskEvent, st-api log). The access model is per-dashboard-key only, so a finer "view-as" permission would need a new concept; defer until someone asks.

## 7. Security review checklist (must all be true before prod)
1. Server rejects every non-GET with a `ro` token (test-pinned), including refresh.
2. A `ro` token cannot be minted without `X-Ops-Token` **and** a non-empty `x-ops-actor`.
3. Token never appears in a query string, a server log, Referer, or localStorage.
4. TTL 15 min, no extension path.
5. Secret-bearing read routes enumerated and denied under `ro` (result recorded in PR 1).
6. Telemetry never identifies as the viewed user.
7. Every open is attributable: DeskEvent + AuditLog (who, whom, when, which page) + `viewer` on every backend span.
8. Frontend guard throws before the network for any non-GET.
9. On-chain signing impossible: viewer holds no Privy session for the user.
10. Privacy policy / ToS mention that support staff can view account state read-only (legal to confirm wording).

## 8. Rollout order
1. PR 1 (backend) → dev → staging. Inert: nothing calls the mint endpoint yet.
2. PR 2 (frontend) → dev → dev.trenchers.ai. Inert: `/ops-view` only accepts `ro` tokens, which only the backend can mint.
3. e2e on staging: mint with curl against `api-dev` using the staging ops token + actor header, paste `https://dev.trenchers.ai/ops-view#t=...` and walk every /ai-agent surface as a real staging user; try every button; confirm 403s and zero PostHog events for that user.
4. Promote PR 1 then PR 2 to main (backend first; the FE route is useless without the mint, harmless if early).
5. PR 3 (ops) → main. Ops auto-deploys. First real use from the desk, then check AuditLog + DeskEvent + Loki `target=ops_view`.

## 9. Size
Backend ~250 lines Rust + ~30 Python + tests. Frontend ~400 lines across auth.ts, api-auth.ts, one route, one banner, one hook, ~12 hide sites. Ops ~150 lines. Roughly two to three working days including review, in three independently reviewable PRs.

## 10. Decisions for Anand
1. Who can open it: any desk user (recommended) or admins only.
2. TTL 15 min (recommended) or 30.
3. Scope: the token makes the **whole app** view-only as that user, not just /ai-agent. Recommendation: accept, deep-link to /ai-agent, and let the banner carry the context. Terminal, portfolio and PnL then come for free.
4. Ask AI: read history only (recommended). Chatting as the user stays blocked.
5. Transactions tab: accept that it cannot be shown (browser-local by design).
