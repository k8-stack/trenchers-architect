# C. Identity, sessions, revocation, and Privy: research for account deletion (TRE-3503)

Researcher C of 7. Read-only. Sources:
- backend `/home/anand/TrenchersAI/st-wt-deldesign` @ origin/dev `49d07600f`
- frontend `/home/anand/TrenchersAI/fe-wt-deldesign` @ `ca4cb0ce`
- ops `/home/anand/TrenchersAI/trenchers-ops` (checkout is on `feat/pager-call-banners`, so view-as code was read from `origin/main` `25c4b65` with `git show`)
- Privy docs, pulled as raw markdown from `docs.privy.io/*.md` (URLs cited inline), plus the `@privy-io/node@0.34.0` npm tarball.

Labels: **VERIFIED** means I read the code or doc text myself. **INFERRED** means reasoned from verified facts but not tested. **UNKNOWN** means neither the docs nor the code answer it, so it needs an experiment.

---

## 0. TL;DR

1. **Every authenticated HTTP request already reads the `users` row by primary key** (`require_auth` → `session_admitted` → `get_by_id`, `crates/st-api/src/middleware.rs:100,126`). In prod it also runs one `login_whitelist` EXISTS query (`middleware.rs:136-142`). st-ai does the same (`crates/st-ai/src/st_ai/api/limits.py:302-310,372`). A tombstone/`deleted_at` (or `sessions_valid_after`) column read in that same row revokes every HTTP session on its next request **at zero extra round trips**. A Redis denylist or `jti` list would add a hop for no gain.
2. **WebSockets are the gap.** st-ws-server and st-api `/ws` check only the signature at upgrade (`crates/st-ws-server/src/auth.rs:67-89`, `crates/st-api/src/routes/ws.rs:71-82`) and never re-check afterwards. A socket stays authed as long as it stays connected, and a reconnect with the still-valid 24h JWT is admitted again. st-ws-server has **no Postgres** (only Redis), so closing this needs (a) a Redis revocation key checked at upgrade and (b) a Redis pub/sub "kick user" control message. The existing `ops_view:control` channel is a working template.
3. **The FE silently re-signs-in after a 401.** When a session is rejected, `deauthorize` clears the JWT and the Privy bridge immediately re-exchanges the still-live Privy session (`fe src/lib/api-auth.ts:158-193`, `src/hooks/use-privy-auth-bridge.ts:869-914`). If the Privy user is **not** deleted, the laptop either re-enters the tombstoned account (login branch 1 finds it by DID) or, if we null the DID, **silently creates a brand-new account** seconds after the phone deleted the old one. The login path has to refuse a tombstoned DID explicitly, and the Privy user has to be deleted.
4. **Re-signup as a brand-new user requires deleting the Privy user.** Privy docs: after `DELETE /v1/users/{did}`, "if the user logs into your app again, they will have a new user ID, will create a new embedded wallet address, and will have to relink any formerly linked accounts" (VERIFIED). If the Privy user is kept, the same Google/email/wallet resolves to the same DID and the **same embedded wallet**, plus the old per-bot and imported wallets under that DID. There is then no clean slate, and the old wallets leak into the new account.
5. **Privy deletion does not destroy wallets. It "soft deletes" (disassociates and archives) them, and recovery is "not guaranteed" and needs Privy support.** Archived wallets block signing (400) but **can still receive funds**, which would then be stranded. The funds preflight is therefore a hard gate, and it must cover every Privy wallet under the DID: main, imported, legacy agents, and every per-bot `bot_wallets` wallet. It must also account for inbound payouts that could land after deletion. What deletion does to server-created, user-owned per-bot wallets is **UNKNOWN**; test it on a staging Privy app before shipping.
6. Uniqueness traps for re-signup: `users.wallet_address` (NOT NULL UNIQUE), `idx_users_x_user_id`, `idx_users_username`, `idx_users_privy_user_id`, `privy_wallets.address`/`privy_wallet_id` UNIQUE, and **login branch 2 (`get_by_wallet`)**. Branch 2 can re-link a new DID to a tombstoned legacy row through a Phantom address. The tombstone must scrub or rewrite these columns, or every lookup must exclude tombstones.

---

## 1. Login flow, end to end

### 1.1 Frontend (VERIFIED)
- Privy owns login (email OTP / Google / X / wallet). The bridge hook runs when `ready && authenticated && !isAuthed` and a main embedded wallet exists (`fe src/hooks/use-privy-auth-bridge.ts:869-888`).
- Token: **`usePrivy().getAccessToken()`**, which is the Privy **access** token (ES256 JWT, 1h default life), not the identity token (`use-privy-auth-bridge.ts:902`).
- It posts `POST /auth/privy` with body `{privy_token, wallet_address: <main embedded address>, referral_code?, whitelist_bypass_token?}` and also `Authorization: Bearer <privyToken>` (`src/lib/api-auth.ts:~928-951`, 15s `EXCHANGE_TIMEOUT_MS`).
- The response is stored as `AuthBlob` in **localStorage** `${NS}.blob` (`src/lib/auth.ts:131-172`), shared across tabs through the `storage` event. Ops view sessions live in **sessionStorage** (per tab, `auth.ts:177-201`).
- Error handling after the exchange: 4xx keeps the de-dupe guard (no loop) and shows the message. 403 means the allow-list waitlist card. 5xx/network counts as transient, releases the guard, and allows a retry (`use-privy-auth-bridge.ts:968-989`).

### 1.2 Backend `POST /auth/privy` (`crates/st-api/src/routes/auth.rs:125-530`) (VERIFIED)
In order:
1. Per-IP Redis rate limit `authip:<CF-Connecting-IP>` (`auth.rs:140-147`).
2. Local ES256 verification of the Privy token against the pinned `PRIVY_VERIFICATION_KEY`: `iss=privy.io`, `aud=app id`, `exp` with leeway 0, `sub` required (`crates/st-users/src/privy_auth.rs:80-111`). **No network call. `sid` is ignored.** It yields the DID (`auth.rs:177`).
3. `fetch_identity(did)`: one `GET https://api.privy.io/v1/users/{did}` giving email (from `email` or `google_oauth` only, `crates/st-signing/src/privy.rs:907-921`), the external Solana wallet, and **every** Solana wallet on the DID, embedded and external (`privy.rs:888-942`). If Privy is unreachable, login fails closed (`auth.rs:199`).
   - Doc drift: `docs/architecture/st-signing.md:70-75` says `apple_oauth` email is read, but the code handles only `email` and `google_oauth` (`privy.rs:910-914`). No `email_from_linked_account` exists.
   - A Privy **404** (deleted DID) maps to `AppError::ExternalApi`, i.e. **502 "privy unavailable", retryable** (`privy.rs:1079-1097`). The FE treats that as transient. After a deletion this gives confusing UX; it is not a security hole.
4. Allow-list gate (prod enforced by default): `whitelist_repo.is_allowed(email, external_wallet)`, or the `wl_bypass` token (`auth.rs:207-250`). On deny it records a pending access request and returns 403.
5. `wallet_is_linked = identity.owns_solana_wallet(req.wallet_address)` (`auth.rs:257`).
6. `AuthService::verify_privy` (`crates/st-users/src/auth.rs:120-315`). It re-verifies the token, then:
   - **Branch 1**: `get_by_privy_user_id(did)` → issue JWT (`auth.rs:138-158`).
   - Guard: refuses if `!wallet_is_linked` (`auth.rs:168-176`).
   - **Branch 2 (legacy SIWS link)**: `get_by_wallet(req.wallet_address)` → `set_privy_identity(user, did)` → issue JWT (`auth.rs:177-204`). `solana_wallets` includes **external** wallets (`privy.rs:896-905`), so a client can post its Phantom address here and match a row whose `wallet_address` is that Phantom address.
   - **Branch 3 (new user)**: `INSERT ... ON CONFLICT DO NOTHING` with no conflict target (`crates/st-db/src/repo_users.rs:670-707`). A race re-reads by DID (`auth.rs:253-291`).
7. Post-verify side effects, all **after** the user is resolved: `set_privy_identity(user, did, email)` on every login with an email (`routes/auth.rs:278-286`), `register_with_referrer` (idempotent, `auth.rs:305-320`), `ensure_delegated_wallet` (hard requirement: inserts `privy_wallets` main row and registers the in-memory signer, `auth.rs:354-368`, `crates/st-api/src/privy_wallets.rs:377-427`), the legacy-signer check (`auth.rs:385-402`), `set_funding_wallet` (`auth.rs:418-430`), analytics identify/capture.

**Implication:** a tombstone check has to happen **inside `verify_privy`** (branches 1, 2, and the race re-read), before any of the step-7 writes. Otherwise a login could re-populate `email`, re-insert `privy_wallets`, and re-register referrals on a deleted row.

### 1.3 Every lookup by identity value, and what it does to a tombstoned vs removed row

| Identity value | Lookup site(s) | Unique? | Removed row (hard delete) | Tombstoned row (row kept, no filter added) |
|---|---|---|---|---|
| `id` (JWT `user_id`) | `get_by_id`, used by `require_auth`/`session_admitted` (`middleware.rs:126`), refresh (`st-users auth.rs:327-331`, `routes/auth.rs:585-589`), `mint_view_token` (`routes/admin_users.rs:309-316`), st-ai `session_identity` (`limits.py:302-310`), `bots.rs:154-164` | PK | 401 everywhere (existing behavior, VERIFIED) | **Admitted.** Needs a new check |
| `privy_user_id` (DID) | login branch 1 + race re-read (`st-users auth.rs:138,256`) | partial UNIQUE `idx_users_privy_user_id` (`migrations/20260601000001...sql:18-20`) | Falls through to branch 2/3 → **silent new account** if the Privy user still exists | **Logs the user back into the deleted account** |
| `privy_did` | none. The column and unique index exist (`migrations/20260604000001_users_privy_did.sql:11-15`) but no code reads or writes them (VERIFIED by grep) | partial UNIQUE | n/a | n/a. Dead column; include it in the scrub anyway |
| `wallet_address` (embedded or legacy SIWS) | login branch 2 `get_by_wallet` (`st-users auth.rs:177`) | **NOT NULL UNIQUE** (`migrations/20260405_000001_initial_schema.sql:10`) | n/a | **Re-links a new DID to the deleted row** when the posted address is on the DID (external Phantom address on a legacy row). Also blocks a re-insert with the same embedded address if the Privy user was not deleted |
| `username` (also the referral code) | `resolve_referrer` at login (`routes/auth.rs:45-55`), availability check (`routes/users.rs:346`), `update_username` 409 | partial UNIQUE `idx_users_username` (`20260602000001...sql:18-20`) | freed | Stays **reserved**, so the returning person can't reclaim it. Old `/r/<username>` links keep crediting the deleted user as referrer |
| `x_user_id` | `set_x_identity` unique violation → 409 "already linked to another Trenchers account" (`repo_users.rs:846-858`) | partial UNIQUE `idx_users_x_user_id` (`20260817000001...sql:31-33`) | freed | **The new account's X verification 409s** until nulled |
| `email` | not a login key. Allow-list (`repo_whitelist.rs:86-121`), tier claims (`repo_tier_claims.rs:76,111`), admin search ILIKE (`repo_users.rs:536`), st-support reads (`crates/st-support/.../db_read.py:62`) | not unique on `users` | n/a | No collision. PII retention question only |
| `funding_wallet_address` | allow-list re-check per request (`middleware.rs:139-140`), bots display (`routes/bots.rs:154-164`) | not unique | n/a | No collision |
| embedded wallet `privy_wallets.address` / `privy_wallet_id` | `ensure_delegated_wallet` inserts; PK `(user_id, role)` (`migrations/20260707000001_privy_wallet_roles.sql:14-18`) | **both UNIQUE** (`20260416000001_privy_wallets.sql:20-21`) | cascades (`ON DELETE CASCADE`) | A new user adopting the same Privy wallet (Privy user not deleted) collides. `ensure_delegated_wallet` then falls back to reading **its own** row, which is missing, and returns `Internal` → login fails (`privy_wallets.rs:409-425`) |
| per-bot `bot_wallets` | `user_id REFERENCES users(id)` with no ON DELETE, i.e. NO ACTION (`migrations/20260803000002_bot_wallets.sql:18-31`) | `privy_wallet_id`, `address` UNIQUE | **blocks hard delete of `users`** | No collision (new bots get new wallets) |
| `login_whitelist (kind,value)` | allow-list | UNIQUE | n/a | Re-signup passes as long as the entry stays enabled. **Deletion must not disable it** unless product wants re-signup blocked |
| `tier_claim_grants (email,campaign)` | `claimed_by_user_id ... ON DELETE SET NULL` (`20260829000001_falcon_tier_claim.sql:66,73`) | UNIQUE | spent grant stays spent (by design) | same. The returning person cannot re-claim the tier. Product call |

---

## 2. Sessions today

### 2.1 App JWT (`crates/st-users/src/jwt.rs`) (VERIFIED)
- HS256 with the shared `JWT_SECRET` (≥32 bytes). Used by st-api, st-ws-server, and st-ai.
- Claims: `sub`, `user_id`, `wallet`, `iat`, `exp`, `wl_bypass`, `ro`, `act`, `pur` (`jwt.rs:50-87`). There is **no `jti`, no token version, no session id, and no server-side session table.**
- Lifetime is `JWT_EXPIRY_HOURS`, default **24h**. The refresh window is `JWT_MAX_REFRESH_AGE_HOURS`, default **720h (30 days)** from `iat` (`jwt.rs:16-37`). Neither env var is set in `k8s/` (grep), so prod runs the defaults.
- Refresh: `POST /auth/refresh {token}` accepts an expired token up to 30 days after `iat` (`jwt.rs:205-237`) and reissues with a fresh `iat`. That makes an active session effectively indefinite. The route checks the user still **exists** and is still on the allow-list (`routes/auth.rs:539-619`; `st-users auth.rs:318-354`). It does **not** check any status flag, because none exists.
- Ops "view as user": same shape with `ro:true`, `act:<operator email>`, `pur:"ops_view"`, a **30 min** TTL, and refresh refused (`jwt.rs:92,140-169,222-226`). Minted by `POST /admin/users/{id}/view-token` on the `X-Ops-Token` stack. It requires `x-ops-actor` and the `ops_view` flag set to `everyone`, and it **404s only on a missing row** (`routes/admin_users.rs:287-340`). A tombstoned row would still get a view token today.
- The only global kill switch is rotating `JWT_SECRET`, which logs everyone out (`deploy/SECRETS.md:85`).

### 2.2 Per-request checks
- `require_auth` (`middleware.rs:20-114`): signature + exp (`decode_token`, default jsonwebtoken leeway 60s) → `ro` write refusal + `ops_view` flag read, both only for `ro` tokens → **`session_admitted`**. That is one `SELECT <15 cols> FROM users WHERE id=$1` (PK), then, unless the wall is down or `wl_bypass` applies, one `SELECT EXISTS(... login_whitelist ...)` (`middleware.rs:122-143`, `repo_whitelist.rs:104-118`). Either failure gives 401. **There is no cache**; the code comment suggests adding one if it becomes hot (`middleware.rs:97-99`).
- `OptionalAuthUser` is signature-only and used on public routes for decoration (`middleware.rs:172-201`). Harmless after revocation because it grants nothing.
- `arena_gate::viewer_of` reuses `session_admitted` (`middleware.rs:116-121`).
- Rate limiting is **per handler/group**, not a universal per-request middleware (`crates/st-api/src/rate_limit.rs`; `/auth/*` IP buckets at `routes/auth.rs:140-147,553-574`). There is no existing per-request Redis hit to piggyback on. **The per-request PG PK read is the piggyback.**
- Scale for context (prod Prometheus, now): `sum(rate(http_requests_total{service=~"st-api.*"}[1h])) ≈ 9.3 req/s`, `ws_active_connections ≈ 27` (st-ws-server). A prod `pg_stat_statements` read was denied by the permission classifier and not attempted any other way.

### 2.3 st-ai (Python) (VERIFIED)
- st-api's AI gateway forwards the caller's bearer JWT unchanged (`crates/st-api/src/routes/ai.rs:28,295-297`).
- st-ai verifies HS256 itself (`crates/st-ai/src/st_ai/api/auth.py:decode_claims`, 60s leeway) and then `require_served_user` → `require_live_session`: `SELECT email, funding_wallet_address FROM users WHERE id=$1` plus the whitelist EXISTS (`limits.py:302-310,346-382`). The same one-column addition revokes st-ai.
- st-ai → st-api is service-to-service: `/internal/ai/*` behind `x-internal-token` (`ST_INTERNAL_TOKEN`), with `user_id` in the **request body** and **no user-liveness check** (`crates/st-api/src/routes/internal_ai.rs:30-36,398-420`). An AI turn admitted before deletion can still spawn or control paper bots for the deleted user mid-stream. Add a tombstone check there too (cheap).

### 2.4 WebSocket auth (VERIFIED)
- st-ws-server `/ws` and pulse: `verify_claims`, signature + exp with 5s leeway, and **no DB** (`crates/st-ws-server/src/auth.rs:62-89`; `ws_route.rs:169-208`; `pulse_route.rs:256`). A rejected token is **downgraded to guest** with an `auth_expired`/`auth_invalid` notice. st-ws-server has **no Postgres dependency** (no `sqlx`/`DATABASE_URL`), only Redis.
- st-api `/ws`: `decode_token`; an invalid token gets 401 and no DB check (`crates/st-api/src/routes/ws.rs:71-82`).
- After upgrade nothing re-validates. The `4001 session_expired` close is **idle-liveness reaping**, not JWT expiry (`crates/st-ws/src/manager.rs:62,3481-3501`). The only forced per-identity kill today is the ops-view kill switch: Redis key `ops_view:enabled`, pub/sub `ops_view:control`, and a 15s sweep that drops tracked `ro` sessions (`st-ws-server/src/redis_bridge.rs:382-450`, `st-common/src/ops_view.rs:24-58`).
- `WsManager` keeps `sessions: DashMap<Uuid, ClientSession>` and `user_sessions: DashMap<UserId, usize>` (a count only) (`st-ws/src/manager.rs:1293-1306`). Kicking a user therefore means scanning `sessions` for the `user_id` and calling `disconnect`. O(n), fine for a rare event.
- FE reaction: `lib/ws-auth-notice.ts`. `auth_expired` triggers `forceRefreshAuth` and a redial. A new `auth_revoked` notice would route into refresh → 401 → `deauthorize`.

### 2.5 Allow-list and `wl_bypass`
- Default-deny `login_whitelist` keyed on lowercased email or external wallet, enforced at login, refresh, and **every request** (st-api and st-ai). The bypass claim is honored only while `LOGIN_WHITELIST_BYPASS_TOKEN` is configured (`middleware.rs:145-154`).
- X-only users have no email and are denied by design (`docs/architecture/st-signing.md:77-79`).

### 2.6 In-memory state keyed by user
- `PrivySigner.wallets: DashMap<Uuid, PrivyWalletRef>`: `user_id → main wallet`, hydrated at boot and on each login, **per st-api replica** (`privy.rs:166-168,258-260`; `privy_wallets.rs:430-440`). It has no unregister. After deletion the entry lingers until restart. It is unreachable through user HTTP (auth rejects), but server-side actors (order executor, sniper/copytrade) sign via registry lookups. Once the Privy wallet is archived, Privy rejects signing (400 per archive docs), which fails safe. INFERRED.
- st-botd resolves per-bot wallets **fresh from PG on every spawn**, with no hydration (`crates/st-botd/src/main.rs:154-155`).
- st-api runs under an HPA with **1-4 replicas** (`k8s/frankfurt/apps/st-api.yaml:12`). Any in-process revocation cache has to be invalidated cross-replica, which is another reason to use the DB column.

---

## 3. Revocation design space

Goal: kill all of one user's sessions on every device within seconds, across the HTTP API, st-ai, both WS servers, refresh, login, and view-as.

| Option | HTTP per-request cost | Covers WS? | Covers refresh/login? | Failure mode | Verdict |
|---|---|---|---|---|---|
| **A. Status column on `users`** (`deleted_at` / `status` / `sessions_valid_after`), checked in `session_admitted`, refresh, `verify_privy`, st-ai `session_identity`, `mint_view_token`, `/internal/ai/*` | **0 extra round trips.** One more column in a PK lookup that already runs on every authed request (`middleware.rs:126`). Same in st-ai (`limits.py:303`) | No (no PG in st-ws-server) | Yes, same row | Same as today (DB down means 500) | **Recommended for HTTP, refresh, login, st-ai, view-as** |
| B. Redis denylist `revoked:user:{id}` with TTL = access-token life | +1 Redis GET per request (sub-ms, but a new hop and a new fail-open/closed decision). Also needs st-ai | Yes, and it is the only cheap check st-ws-server can do | Refresh would also need it (TTL ≥ refresh window if refresh skipped the DB, but refresh already reads the DB) | Redis flush/eviction silently un-revokes | **Use only at WS upgrade**, TTL = `JWT_EXPIRY_HOURS` (+leeway). Reconnects carry an unexpired JWT at most 24h old; expired ones are already refused |
| C. `token_version`/`sessions_valid_after` + `iat` compare | Same as A (0 extra) if read from the same row | Needs the Redis mirror for WS | Refresh must reject `iat < sessions_valid_after` | none new | **Worth folding into A** as `sessions_valid_after TIMESTAMPTZ`. Gives "sign out all devices" and admin kick without deletion |
| D. `jti` list / session table | +1 read per request, plus write on mint/refresh | Needs a mirror | Yes | table growth, cleanup | Overkill: every request already does a user read |
| E. Shorter JWT TTL | 0, but more refresh traffic | Only after TTL, and WS sockets never re-check | Refresh still needs a check | still a window | Does not solve it |
| F. Rotate `JWT_SECRET` | 0 | logs **everyone** out | — | global | Break-glass only |

### Recommended mechanism
1. Add `users.deleted_at TIMESTAMPTZ NULL` (or `status` with `active|deleting|deleted`, where `deleting` is set first) and optionally `users.sessions_valid_after TIMESTAMPTZ NULL`. Add both to `USER_COLUMNS` and `UserRecord` (`repo_users.rs:619`).
   - Do **not** change `get_by_id` to hide tombstones globally. Ops/admin surfaces need to see them. Check explicitly in these places:
     - `session_admitted` → false (401; the FE already treats 401 after a refresh attempt as a dead session).
     - `AuthService::refresh` and the `/auth/refresh` route → 401 (an FE "definitive" refusal, `api-auth.ts:663-665`).
     - `verify_privy` branches 1, 2, and the race re-read → a distinct refusal (for example 410 or 403 with `code: "account_deleted"`) **before** any side-effect writes, so the FE can call `privy.logout()` instead of retrying.
     - `mint_view_token` → 404/410.
     - `/internal/ai/*` → 404.
     - `resolve_referrer` → skip deleted referrers.
   - st-ai: `SELECT ... WHERE id=$1 AND deleted_at IS NULL` (or return the column).
   - **Cost: zero additional DB round trips per request.**
2. Mirror the revocation to Redis at deletion time: `SET auth:revoked:{user_id} 1 EX <JWT_EXPIRY_HOURS*3600 + 60>`. st-ws-server and st-api `/ws` check it at upgrade: 1 Redis GET per WS connect (tiny: ~27 live sockets in prod). st-ws-server already does a Redis GET at upgrade for `ro` tokens (`ws_route.rs:180,217-229`). On a hit, downgrade to guest and send a new `auth_revoked` notice.
3. Live-socket kick: `PUBLISH session:control {"kick_user":"<uuid>"}`. Every st-ws-server replica (and st-api's `/ws`) scans its `sessions` for that `user_id`, including `ro` view sessions of that user, and disconnects with a close notice. Pattern: `start_ops_view_control` (`redis_bridge.rs:382-450`). Pub/sub is lossy, so add a sweep like the ops-view 15s sweep, or rely on the upgrade check plus the FE's HTTP 401 to stop the redial. Watch the known redis-rs pub/sub backlog issue (memory: st-api/st-ws-server OOM). A low-volume control channel is fine.
4. Delete the Privy user (§5), which stops new Privy access tokens and kills the laptop's silent re-exchange at the `fetch_identity` step. Map a Privy `getUser` 404 during login to 401/410 `account_deleted` instead of 502 (`privy.rs:1079-1097`).
5. Optional: `PrivySigner::unregister_wallet(user_id)` over the same control message, for hygiene.

End-to-end latency: HTTP and st-ai are immediate on the next request. WS is immediate with pub/sub, or at most the sweep interval. Refresh and login are immediate.

---

## 4. Re-signup semantics ("same person, same login method → brand-new user id")

### Must be true at Privy
- The old Privy user must be **deleted**. Then the next login gets a **new DID**, a **new embedded wallet address**, and "will have to relink any formerly linked accounts" (VERIFIED, [Deleting users](https://docs.privy.io/user-management/users/managing-users/deleting-users)). This also releases the X/Google/email link from the old Privy user, so `linkTwitter()` on the new user shouldn't hit `LINKED_TO_ANOTHER_USER`. INFERRED from the "relink" wording.
- No cooldown before the same email or Google can create a new Privy user is documented. **UNKNOWN**; test it on staging.
- Do **not** add the person to Privy's **denylist**, which blocks login and account creation by email/wallet ([Denylist](https://docs.privy.io/user-management/users/managing-users/denylist)). Our own `login_whitelist` must stay enabled for them.
- Alternative considered, **not recommended**: keep the Privy user and **unlink** every login method (`POST /v1/users/{did}/accounts/unlink` in the node SDK, or `POST https://auth.privy.io/api/v1/apps/<app>/users/unlink`). The client rule is "at least one more linked account", and passkey/custom_auth/guest can't be unlinked via the API ([Unlinking](https://docs.privy.io/user-management/users/unlinking-accounts)). It leaves orphaned Privy users holding wallets, and whether the embedded wallet counts as the "one more" account is UNKNOWN. Its only advantage is that wallets stay signable for a post-hoc sweep.

### Must be true in our code
- Login must not resolve the new DID to the old row. Branch 1 is safe because the DID is new, but branch 2 (`get_by_wallet`) must not match the tombstone. Rewrite `users.wallet_address` to a non-base58 sentinel like `deleted:<uuid>` (the precedent is the arena house user's `'arena-house'`, `migrations/20260909000002_arena_platform.sql:31-38`), or filter tombstones in `get_by_wallet`.
- Branch 3 insert must not collide. With a new DID and a new embedded wallet there is no collision on `privy_user_id`, `wallet_address`, or `privy_wallets.*`. `username` and `x_user_id` are NULL at insert.
- Later collisions to pre-empt by nulling on tombstone: `x_user_id` (the X re-verify would 409), and `username` (the person can't reclaim it). Product decision: reserve the old username for N days against referral-link hijack, or release it.
- `privy_user_id`: can be kept for audit (the old DID is never reissued; INFERRED from "new user ID") or nulled. If kept, the partial unique index is harmless.
- The deletion window: between marking `deleting` and the Privy delete completing, a login with the still-live DID must get `account_deleted`, **never** branch 3. Otherwise the laptop's silent re-exchange creates a new account bound to the old DID and wallet.
- Referral: the new user gets a new `referrals` row (keyed by the new `user_id`). An old referral cookie pointing at the deleted user must resolve to None.
- Tier claims: already spent, so they stay spent. Allow-list: unchanged.

### If the Privy user is NOT deleted (why it fails)
The same DID means branch 1 returns the tombstone. If the DID is nulled, the same embedded wallet address would collide on `users.wallet_address` UNIQUE and `privy_wallets.address` UNIQUE, and `fetch_embedded_solana_wallets` (managed-wallet listing) would show the **old account's imported, agents, and bot wallets** to the new account. That is a cross-account data and funds exposure.

---

## 5. Privy facts

| Claim | Source | Confidence |
|---|---|---|
| `DELETE /v1/users/{user_id}` on `https://api.privy.io`, Basic auth `app_id:app_secret` + `privy-app-id` header. **204** deleted, **404** "User not found" (text/html). The guide also shows `https://auth.privy.io/api/v1/users/<did>` | [API ref: Delete user](https://docs.privy.io/api-reference/users/delete.md) OpenAPI; [Deleting users](https://docs.privy.io/user-management/users/managing-users/deleting-users.md); `@privy-io/node@0.34.0` `resources/users/users.mjs:57-62` | VERIFIED |
| Idempotency: no idempotency key is documented. A repeat delete returns 404, so treat 404 as already deleted | same OpenAPI (only 204/404) | VERIFIED (404 semantics); INFERRED (idempotent handling) |
| Rate limits: "Privy rate limits REST API endpoints"; 429 means back off. **No numbers published.** Our code notes limits are per APP, shared with login's `getUser` (`privy.rs:698-704`) | [API intro § Rate limits](https://docs.privy.io/api-reference/introduction.md) | VERIFIED (existence); UNKNOWN (thresholds) |
| Embedded wallet on user delete: "Privy does not delete the embedded wallet, and instead 'soft deletes' it by disassociating it from the deleted user and archiving the data" | [Deleting users](https://docs.privy.io/user-management/users/managing-users/deleting-users.md) | VERIFIED |
| Recovery: "may be technically possible if the user still has access to their login method ... significant internal coordination ... no guarantee". "Treat all user deletions as permanent and irreversible." The dashboard says "This action cannot be undone" | same | VERIFIED |
| Re-login after delete gets a new user ID (DID), a new embedded wallet address, and must relink accounts | same | VERIFIED |
| Archived wallet: hidden from reads (404 unless `include_archived=true`), **RPC/signing/transfer → 400**, **address still receives funds**, `external_id` stays reserved, `wallet.archived` webhook. Restore only through Privy support | [Archive a wallet](https://docs.privy.io/wallets/wallets/archive-a-wallet.md) | VERIFIED for explicit wallet archive; INFERRED that user-delete "archiving" behaves the same |
| What user delete does to **server-created user-owned wallets** (`POST /v1/wallets` with `owner:{user_id: did}`, i.e. our per-bot wallets, `privy.rs:315-327`), and to our app authorization-key signer on them | not documented | **UNKNOWN**. Test on the staging Privy app |
| Our bot and manual signing: `POST /v1/wallets/{id}/rpc` `signMessage` with Basic auth + `privy-authorization-signature` from `PRIVY_AUTHORIZATION_KEY` (the app key as a session signer / key-quorum member) (`privy.rs:582-678`; `docs/architecture/st-signing.md:89-149`). Per-bot wallets are user-owned (`owner.user_id = did`) | code | VERIFIED |
| Users can remove signers client-side (`useSigners().removeSigners`), after which "your app will no longer be able to take actions" | [Remove signers](https://docs.privy.io/wallets/using-wallets/signers/remove-signers.md) | VERIFIED. A server-side self-removal path is UNKNOWN; our docs say `PATCH /v1/wallets/{id}` needs an owner signature (`st-signing.md:110-113`) |
| Unlink linked account: server `POST /v1/users/{id}/accounts/unlink {type, handle, provider?}` (node SDK) / `POST https://auth.privy.io/api/v1/apps/<app>/users/unlink`. 200 ok, 400 no match. Passkey/custom_auth/guest are not unlinkable via the API. Client rule: "only permitted to unlink an account so long as they have at least one more linked account" | [Unlinking accounts](https://docs.privy.io/user-management/users/unlinking-accounts.md); SDK `users.mjs:285-286` | VERIFIED (client rule); UNKNOWN whether the server API enforces the sole-account rule |
| User disable/suspend: **no such API or dashboard feature documented**. The closest are the app **allowlist**/**denylist** (block login/creation by email, email domain, phone, EVM or Solana address; OAuth only with verified email; no Telegram/Farcaster) | llms.txt index grep; [Denylist](https://docs.privy.io/user-management/users/managing-users/denylist.md) | VERIFIED (absence in the docs index) |
| Webhooks: `user.deleted` "fired when a user is deleted from your app, **for any reason (manual deletion or account merge)**", payload `{type:'user.deleted', user: User}`. Delivered via Svix, **at-least-once** with retries and signed headers | [User deleted webhook](https://docs.privy.io/api-reference/webhooks/user/deleted.md); [Webhooks overview](https://docs.privy.io/api-reference/webhooks/overview.md); SDK `webhooks.d.ts:1146-1155` | VERIFIED |
| Lookup users: `POST /v1/users/email/address`, `/wallet/address`, `/phone/number`, `/twitter/subject`, `/twitter/username`, `/discord/username`, `/telegram/*`, `/farcaster/fid`, `/custom_auth/id`, `/smart_wallet/address`; `POST /v1/users/search` (emails/phones/wallets/term). **No Google-subject lookup** | [Querying users](https://docs.privy.io/user-management/users/managing-users/querying-users.md); SDK `users.mjs:88-258` | VERIFIED |
| Access token: ES256, **1h** default (configurable), claims include `sid`, auto-refreshed by `getAccessToken`. Refresh token: opaque, **30 days** default, SDK-managed. Identity token: 10h, opt-in | [Tokens](https://docs.privy.io/authentication/user-authentication/tokens.md) | VERIFIED |
| Logout is client-side ("clear the user state and delete the persisted user session"). **No server-side "revoke all sessions" API documented** | [Logout](https://docs.privy.io/authentication/user-authentication/logout.md) | VERIFIED (absence) |
| After deleting a Privy user, an already-issued Privy access token still verifies locally until `exp` (≤1h), because our verifier makes no network call. Our login still fails because `fetch_identity` 404s | `privy_auth.rs:80-111` + tokens doc | INFERRED (high) |
| Cooldown before the same email/Google can create a new Privy user after delete | not documented | UNKNOWN |

Pages that could not be fetched: `https://docs.privy.io/api-reference/users/unlink-account.md` (404, "Page Not Found"). `https://docs.privy.io/guide/troubleshooting/recovery` is live but says nothing about deleted users. `docs.privy.io/basics/get-started/rate-limits.md` (404).

---

## 6. Multi-device and edge cases

**A. Delete on phone while a laptop session is open.**
Today with a hard delete, the laptop's next HTTP call gets 401, then refresh gets 401 ("user no longer exists"), then `deauthorize` clears the blob **without** logout-pending (the loop guard fires only within 60s of a mint, `api-auth.ts:175-190`, `privy-runtime.ts:500-512`). Then the bridge re-exchanges the live Privy session:
- Privy user deleted: the cached Privy access token verifies, `fetch_identity` returns 404, the backend answers **502**, and the FE treats it as transient ("Sign-in failed") and may retry. Safe but ugly. Fix: map to 401/410 `account_deleted` and have the FE `logout()`.
- Privy user not yet deleted, row tombstoned without a login check: **the laptop logs back into the deleted account**. With the DID nulled: **a new account is silently created**. The login check from §3 is mandatory.
- Laptop WS: stays connected and authed (no re-check) and keeps receiving user-scoped frames until kicked. A redial with the same JWT is readmitted unless the Redis upgrade check exists.
- Laptop can still sign on-chain client-side with the Privy embedded wallet until the Privy user is deleted. That is the user's own money, but it breaks the funds preflight. INFERRED.

**B. Deletion while a trade is signing or confirming.**
Swaps detach after the submit boundary and are drained only at shutdown. The tracker is **process-global, not per-user** (`crates/st-api/src/inflight.rs:1-30,85-130`), and engine confirm takes up to 30s. Sequence:
1. Set `deleting`, which blocks new requests.
2. Stop bots, orders, snipers, and copytrade (other researchers).
3. Wait at least the drain bound (≈ confirm timeout + settle) or poll for no pending trades for the user.
4. Run the **final** balance preflight.
5. Delete the Privy user.
A sell landing after the preflight but before the Privy delete puts SOL on a wallet that becomes archived and stranded.

**C. Admin-initiated deletion.**
There is no endpoint today. The ops stack is `require_ops_token` (`X-Ops-Token`) with `x-ops-actor` for attribution (`middleware.rs:250-274`; `admin_users.rs:260-300`). It must use the same state machine and the same funds gate; it should not skip it. Privy-dashboard deletions made outside our flow orphan our row. Subscribing to the `user.deleted` webhook would detect them, but that event also fires on Privy **account merge**, which must not be treated as a product deletion without inspection.

**D. User being "viewed as" in ops.**
The view token passes `require_auth`, so it dies on the next HTTP request once `session_admitted` checks the tombstone. The FE `deauthorize` then calls `endView("refused")` (`api-auth.ts:163-166`). The view WS (`ro`) must be included in the user kick; the ops-view kill only fires on the global flag. `mint_view_token` must refuse tombstones (today it only 404s a missing row, `admin_users.rs:309-316`).
The ops console keeps its own copies: `deskContact` (`userId`, `email`), the `deskEvent` timeline, and the AuditLog `DESK_VIEW_AS` (`trenchers-ops origin/main src/app/desk/actions.ts:~354-380`). Those are PII outside the platform DB and need scrubbing (flag for the data researcher).

**E. The deleted user as a referrer.**
`resolve_referrer` by username (`routes/auth.rs:45-55`) would attach new signups to a tombstoned user if the username is retained.

**F. Multi-replica st-api (HPA 1-4).**
The DB column is replica-safe. Any in-process cache or signer registry needs a pub/sub invalidation.

---

## 7. Existing disable/ban mechanisms

| Mechanism | What it blocks | Reusable as a "deactivated" gate? |
|---|---|---|
| `login_whitelist.enabled=false` / removing the entry (`repo_whitelist.rs:86-121`) | login, refresh, **every** st-api/st-ai request (401) | Keyed on **identity** (email or external wallet), not the account: it is shared across accounts and X-only users have no key. Disabling it would also **block re-signup**. Do not use it for deletion |
| Row absent (hard delete) | every HTTP path returns 401 (`session_admitted` → false; refresh "user no longer exists"; st-ai 401) | Works for free, but a hard delete is blocked by FKs (e.g. `bot_wallets.user_id` NO ACTION) and ledgers. Doesn't cover WS |
| `users.is_system` | only gamification writers (`migrations/20260909000002_arena_platform.sql:21-28`); **not checked in auth** | No |
| `is_onboarded`, `ai_onboarded_at` | FE flow flags | No |
| `live_trading_enabled` | the live-trading entitlement | Partial (money-path kill), not auth |
| `user_feature_flags` / `/me` effective map | FE and feature gates, not enforced in middleware | No |
| `ops_view` flag + Redis mirror + `ops_view:control` | read-only sessions globally | **Template** for the per-user WS kick |
| `admin_users` roles ("root — suspend users") | comment only; no user-suspend implementation (`crates/st-db/src/repo_admin.rs:5-8`) | No |
| `JWT_SECRET` rotation | everyone | Break-glass |

Conclusion: **there is no per-account disable today.** The `deleted_at` / `status` + `sessions_valid_after` column is new, and it doubles as a future "suspend" or "sign out everywhere" primitive.

---

## 8. Risks, ranked

1. **Silent resurrection or silent new account** through the FE's automatic Privy re-exchange after a 401, if login doesn't refuse a tombstoned DID or if the Privy user is left alive (§1.2, §6A). Severity: high. The user sees "deleted" and is back in the app seconds later, possibly as a new account bound to the old wallet.
2. **Funds stranded on archived Privy wallets.** Privy deletion archives wallets, which still receive funds, with no guaranteed recovery. The preflight has to cover every wallet under the DID, including per-bot wallets whose fate on user delete is UNKNOWN, and has to be the last step before the Privy delete, after in-flight trades drain.
3. **WS sessions outlive revocation.** They are signature-only, never re-checked, and redials are readmitted. Deleted users (and ops viewers of them) keep receiving user-scoped frames.
4. **Branch-2 wallet relink.** A new DID holding an external wallet equal to a tombstoned legacy row's `wallet_address` re-links to the deleted account (`st-users/src/auth.rs:177-204`) unless the tombstone rewrites `wallet_address`.
5. **Unique-constraint collisions** on re-signup (`x_user_id` 409, `username` reserved, `wallet_address`/`privy_wallets` if the Privy user isn't deleted), plus orphaned data if the delete is partial.
6. **Non-transactional cross-system delete.** Privy is external. Its delete can fail (429, 5xx) after we tombstone. Use an outbox with retries; 404 counts as success.
7. **Server-to-server paths with no liveness check** (`/internal/ai/*` spawn/control with body `user_id`; server-side order/sniper/copytrade actors; the in-memory signer registry).
8. **Privy `user.deleted` fires on account merge**, so a naive webhook consumer could delete accounts.
9. **Privy 404 surfaces as 502 "privy unavailable"** at login: bad UX and misleading alerts.
10. **PII copies outside the platform DB** (ops desk contacts, audit log, analytics identify with lowercased email in `routes/auth.rs:466-483`, Mixpanel/PostHog). This belongs to other researchers.

---

## 9. Open questions
1. What does `DELETE /v1/users/{did}` do to wallets created server-side with `owner.user_id = did` (per-bot wallets) and to their app-key signer? Are they archived, orphaned-but-signable, or deleted? Test on the staging Privy app: create a user and an owned wallet, add the signer, delete the user, then call `GET /v1/wallets/{id}?include_archived=true` and try `signMessage`.
2. Is there a cooldown or cache before the same email or Google can mint a new Privy DID after deletion? (Test it.)
3. Does Privy revoke the deleted user's refresh tokens server-side, so SDK sessions on other devices end within one access-token TTL? (The docs are silent. Test by watching `usePrivy().authenticated` on a second browser.)
4. Product: on re-signup, should the old `username` be released immediately, reserved for N days, or kept forever? The same question applies to spent tier claims and the referral linkage.
5. Product: should admin-initiated deletion ever bypass the funds gate (e.g. an abandoned dust account)? If yes, who signs off on forfeiting stranded funds?
6. Should we subscribe to Privy `user.deleted` (Svix) to reconcile dashboard-initiated deletions, and how do we tell merge from manual?
7. Is the prod Privy access-token TTL still the default 1h (dashboard setting)? It bounds how long a deleted user's cached Privy token verifies locally.
8. Keep `privy_user_id` on the tombstone for audit, or null it? Both are safe once the Privy user is gone, since DIDs aren't reissued. INFERRED.
