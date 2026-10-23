# Account deletion: architecture (TRE-3503)

**Status:** rev 1 draft, awaiting adversarial review. Research only; nothing implemented.
**Date:** 2026-09-12 · **Linear:** TRE-3503 "Account deletion in Settings: funds preflight and typed confirmation"
**Basis:** 7 independent research passes against `solana-terminal` origin/dev `49d07600f`, `trenchers_fe`
origin/dev `ca4cb0ce`, `trenchers-ops` main `25c4b65`, `trenchers-mobile`, live prod catalogs (read-only,
aggregates only) and vendor/policy documentation. Deliberately written **without** reference to the closed
PRs st#2150 / fe#4751 or the earlier soft-delete memo. Evidence files: §24.

---

## 0. The answer in one screen

1. **Model: "tombstone + erase".** The `users` row survives as an identity-free tombstone (same `id`,
   `account_state='deleted'`). Every piece of personal data is erased, in Postgres and in every
   external store. Money and audit ledgers are **kept, keyed to the tombstone**, under a disclosed and
   configurable retention class.
   - A plain `DELETE FROM users` is not an option. It is **blocked** for the 133 users with
     bot wallets. For everyone else it **silently destroys** platform revenue (`fee_ledger`) and **other
     users' referral money**, breaking an accounting invariant. It also **misses** the most sensitive data:
     the AI chats have no foreign key to `users`.
   - A pure "freeze / deactivate" is not an option either: Google Play and Apple both say explicitly
     that it does not count as deletion.
2. **Deleting the Privy user is mandatory, and it is the last irreversible step.** It is the only way
   the same person signing in again with the same Google/email/X/wallet gets a **brand-new identity and
   wallet**. It is also the only step that can permanently strand money: Privy soft-deletes wallets,
   recovery is "not guaranteed", and nobody can export per-bot wallets. So nothing reaches it until
   a fresh, fail-closed, on-chain re-check has passed.
3. **Two phases, split by reversibility.**
   - **Wind-down (reversible, optional).** The account is frozen: no buys, no new bots, no orders. The
     platform does the hard parts for the user: it exits bot positions, sweeps every bot wallet home, and
     claims rewards. The user can cancel at any time.
   - **Commit (irreversible).** Typed confirmation, a step-up proof, and a server-minted single-use
     token. Sessions die everywhere within seconds. A durable, leased, idempotent job then erases data
     and calls the vendors.
   - Users with nothing to wind down (about 95% of prod) skip straight to commit.
4. **Funds rule.**
   - **Block** when a balance is unreadable, when something is still in flight, or when value sits in a
     wallet the platform can sweep but hasn't yet.
   - **Warn and require explicit acknowledgement of exact amounts** for value the user controls: withdraw
     it, export the key, or knowingly forfeit.
   - Never silently strand money. Never make deletion "unnecessarily difficult", which Apple and Google
     both prohibit.
5. **Five system-wide changes make it safe:**
   - **Session revocation** at zero extra cost (the per-request `users` read already exists), plus a WS
     kick channel.
   - A **login gate** that returns 410 `account_deleted` *before* any write, which kills the silent
     re-signup loop.
   - **Rewards exclusion** of deleted accounts **as earners** (not as traders).
   - **Permanent username retirement.**
   - **Money-ledger FKs flipped from CASCADE to RESTRICT**, so nothing can ever silently destroy ledgers
     again.
6. **The build is bigger than an endpoint.** It has 4 phases after a P0 of prerequisites, and P0 found
   two live problems worth fixing today regardless of this feature (§21):
   - Supabase anon-key full-DB exposure.
   - `DELETE /bots/{id}` has already destroyed 855 revenue records.

---

## 1. Requirements

### 1.1 Product
- **R1.** "Delete my account" is available from Settings on web and mobile, and from a public web page for
  Google Play.
- **R2.** **Funds preflight.** No deletion may strand user money without the user knowingly accepting the
  exact amount.
- **R3.** **Typed confirmation** before the irreversible step.
- **R4.** If the same person later signs in with the same wallet, Google, Apple, X or email, they are a
  **completely new user** with a new user id.
- **R5.** Deletion is fast and understandable. The user is told what is deleted, what is kept, why, and
  when it completes.

### 1.2 Store policy (verbatim sources in research F, Appendix B)
- **Google Play**
  - An in-app path.
  - A web resource usable without the app, naming the developer as it appears on the store listing.
  - Freezing does not qualify.
  - Retention is allowed only if disclosed.
  - Processors must be asked to delete too.
- **Apple 5.1.1(v)**
  - In-app initiation.
  - Tell the user how long deletion takes and confirm completion.
  - Includes UGC shared with others.
  - Sign in with Apple token revocation.
  - Extra verification steps are allowed; obstruction is not.

### 1.3 Law (for counsel to confirm; the design keeps retention *configurable* instead of assuming)
- **GDPR** Art. 17 + Art. 12(3): one month. Art. 17(3) exemptions are per purpose. Recital 26:
  pseudonymised data is still personal data.
- **India DPDP** s.8(7)/s.12(3): erasure unless required by law. Rule 8(3), from about May 2027:
  **processing logs kept ≥1 year even after account deletion.**
- **PMLA / FIU-IND**, *if* Trenchers is a VDA service provider: **5-year** record retention after the
  relationship ends. Unresolved; counsel question Q-L2.
- Indian tax: the backend already computes 115BBH/194S schedule-VDA from `trades`/`bot_trades`
  (`routes/tax.rs:54-99`).

### 1.4 Money invariants that must hold
`crates/st-db/src/repo_accounting.rs:241-405`:
1. `rakeback_paid_never_exceeds_accrued`
2. `referral_paid_never_exceeds_earned`
3. `no_self_referral_commission`
4. `referral_within_netting_ceiling`
5. `no_usdc_fees_in_the_lamport_accrual_ledger`
6. `at_most_one_in_flight_claim_per_user`

Deletion must leave all six green.

---

## 2. Facts that shaped the design

All verified unless marked (I). File:line is relative to `solana-terminal` unless prefixed `FE:`.

| # | Fact | Consequence |
|---|---|---|
| F1 | 33 FKs to `users(id)`. `bot_wallets.user_id` has **no ON DELETE** (NO ACTION). `bot_wallets.bot_id`, `bot_funding.bot_id` and `arena_*.bot_id` are **RESTRICT**. `fee_ledger`, `trades`, `bot_trades`, `rakeback_*`, `wallet_deposits` and **both** ends of `referral_earnings` CASCADE. | Hard delete is either blocked or destructive. Tombstone. |
| F2 | 15 tables hold `user_id` with **no FK**, including all AI tables, `user_ai_memory`, `bot_notifications` and `trade_audit` (`migrations/20260821000001…:372`). | A cascade reaches none of the most sensitive data. The purge must be an explicit register. |
| F3 | `referral_earnings.source_user_id` CASCADE: deleting D deletes the rows behind D's **upline's** claimable balance. If they already claimed, invariant 2 fails (`repo_rakeback_claims.rs:125-140`). | Keep those rows. Flip the FK to RESTRICT. |
| F4 | `DELETE /bots/{id}` → `delete_bot` (`repo_bot_wallets.rs:427-489`) cascades `fee_ledger`. Prod already has **855 orphaned `rakeback_accruals` (≈0.328 SOL) whose `fee_ledger` rows are gone**. | Never reuse `delete_bot`. Fix it independently (§21). |
| F5 | Every authenticated request already runs `session_admitted` → `get_by_id` (PK read of `users`) (`middleware.rs:100,122-146`). st-ai does the same (`st_ai/api/limits.py:302-310`). | Revocation via a `users` column costs **zero extra round trips**. |
| F6 | WS servers verify JWT signature only, at upgrade, and never again. st-ws-server has **no Postgres** (`st-ws-server/src/auth.rs:62-89`). The ops-view kill switch (Redis mirror + `ops_view:control` + 15s sweep) is a working template (`redis_bridge.rs:382-450`). | A WS kick needs Redis plus a control channel. |
| F7 | JWT is HS256, 24h, refreshable for 30 days, with no `jti` or version (`st-users/src/jwt.rs:16-37`). | Revocation must be server-side state. |
| F8 | After a 401 the FE silently re-exchanges the still-live Privy session (`FE:api-auth.ts:158-193`, `use-privy-auth-bridge.ts:869-914`). `verify_privy` then resolves by DID, then by wallet, then **creates a new user** (`st-users/src/auth.rs:138-296`). | Without a login gate, deletion is undone seconds later by another tab or device. |
| F9 | Privy `DELETE /v1/users/{did}`: 204, or 404 if already gone. Wallets are **soft-deleted/archived**: signing gives 400, the address **still receives funds**, and restore is support-only and "not guaranteed". Re-login gives a **new DID and new wallet**. There is no suspend API. The `user.deleted` webhook also fires on **account merge**. | Delete Privy last, after a fresh funds check. Never auto-delete on the webhook. |
| F10 | Per-bot wallets are **server-created, user-owned** Privy wallets (`st-signing/src/privy.rs:288-327`). The FE can export only the **main** wallet (`FE:wallets-manage-dialog.tsx:363-379`). What user-delete does to server-owned wallets and our app signer is **undocumented**. | The platform must sweep bot wallets before the Privy delete. Staging experiment E1. |
| F11 | There is **no per-user freeze** today. `live_trading_enabled` is checked only at bot spawn. **Pausing a bot strands its positions**: `close_position` needs a live task, and 32 of 39 open live-bot positions are on non-active bots. The durable sell-only mechanism is `bot_exit_only` + `drain_bot` (`repo_bots.rs:1061-1107`, `botd_control.rs:260-311`). | Freeze = HTTP gate + exit-only. Never pause. |
| F12 | Value no route can move today: tokens in bot wallets (sweep and withdraw are SOL-only, `routes/bot_wallet.rs:571-591`; 12% of prod sweeps left token accounts), ATA rent (no closer), non-USDC SPL in the main wallet (the drawer is SOL/USDC only), and anything in a `retired` bot wallet (the sweep returns 409). | New "final sweep" legs (§9.3), or explicit forfeit. |
| F13 | Balance caches are stale-on-error: `wallet_chain_cache`, `bots.observed_balance_lamports`, and `GET /bots/wallets`, which excludes retired wallets. Fail-closed reads: `SolanaClient::get_balance` and `get_token_accounts` (both token programs, errors if either fails) (`st-solana/src/client.rs:1127,1720-1813`). | The preflight uses only fail-closed reads. |
| F14 | The referral walk checks exclusion on the **trader only** (`st-gamification/src/referral.rs:275-278`). Skipped levels are **consumed, not shifted** (`select_commissions`, `:433-459`, pinned by tests). 11 gamification writers UPSERT, and only some check `is_system`. | Exclude deleted accounts as earners by seeding `credited`, and guard every writer. |
| F15 | `username` **is** the referral code, resolved at the referee's signup (`routes/auth.rs:45-55`). Renames free a handle instantly today, with no reserved list. | Retire deleted handles permanently. |
| F16 | st-api runs 2-3 replicas. Leader election is availability-first with a non-CAS renew (`leader.rs:24-33,133-149`). `supervise()` never restarts. Shutdown does not drain background tasks. | Correctness from a Postgres **lease**, not the leader. Every step idempotent and resumable. |
| F17 | Prod PG: `statement_timeout` 120s, `lock_timeout` 0, Micro tier. One user owns **7.58M** `tracked_wallet_trades` rows; the per-user max is 340k `bot_notifications`. | The purge is batched with a cursor, never one transaction. |
| F18 | Mobile (`trenchers-mobile`, unshipped) already has Profile → Delete account (type "DELETE", warn-only on the main balance) and calls `DELETE /me`, which **404s today**. iOS offers Sign in with Apple via Privy; the web does not. | Keep the `DELETE /me` contract. Apple revocation question Q-P4. |
| F19 | `docs.trenchers.ai/delete-account` is live and claims the keys are "destroyed" (false), the wallets are "non-custodial" (bot wallets are delegated), and no trade history is kept (false). The privacy policy is an April waitlist placeholder that the app never links. | The public copy must be rewritten from this design's retention table (§16.2). |
| F20 | Personal data outside Postgres, with no delete path: all-time leaderboard ZSETs (public), public share-poster blobs (name baked into the pixels), PostHog (email, wallet, **unmasked replays**), Mixpanel, Chatwoot, st-support DB (memory, embeddings, **precedent cases shown in other users' prompts**), the ops DB (chat-text mirror, desk contacts), Phoenix traces, and ClickHouse `wt.user_*`. | An external-erasure task ledger (§12). |

---

## 3. Core decisions

Each decision lists what was chosen and what was rejected.

**D1. Tombstone + erase, not hard delete and not freeze.**
- Keep `users.id` as an identity-free tombstone.
- Erase personal data table by table (§11).
- Keep financial and audit ledgers under retention class `financial_record`, keyed to the tombstone id
  and **purged by a retention sweeper once the class expires**. The period is set by counsel.
- Rejected:
  - Hard delete (F1-F4).
  - Instagram-style deactivation (Google/Apple: not deletion).
  - Keeping product state "just in case" (no retention basis; Play requires deleting associated data).

**D2. Delete the Privy user, last.**
- It is the only mechanism that gives R4 (a fresh DID and wallet on return) (F9).
- It runs after a binding fresh funds check (§10, step S3) and after platform sweeps.
- Rejected:
  - Keep Privy and unlink login methods. You can't unlink the last method, orphaned wallets remain, and
    the old wallets would leak into the new account (research C §4).
  - Privy denylist. It blocks re-signup, which contradicts R4.

**D3. Split by reversibility, not by time.**
- `closing` (wind-down) is fully reversible and optional.
- `deleting` begins at commit and is irreversible. **There is no post-commit grace period.**
- Rejected:
  - A 7-14 day scheduled deletion. It adds a limbo where the account is neither usable nor deleted, and
    re-signup must be refused throughout.
  - Its anti-takeover value is weak. An attacker with a live Privy session can already drain funds, and
    commit requires a live Privy proof (D9).
- Revisit only if support sees accidental-deletion tickets.

**D4. Funds policy is a hybrid (§8.3).**
- Block on:
  - unknown or unreadable balances;
  - anything in flight;
  - platform-sweepable value that hasn't been swept.
- Acknowledge exact amounts for user-controlled value (withdraw, export the key, or forfeit).
- Rejected:
  - A hard block on any balance. Apple's "unnecessarily difficult" rule, and dust can make an account
    undeletable.
  - Warn-only, which is what mobile does today. It lets the platform strand bot-wallet money the user
    could never have reached.

**D5. The platform does the hard money work.**
- In wind-down, the server:
  - exits bot positions (exit-only + drain, with consent);
  - archives bots and runs the existing termination sweep **to the user's own main wallet**;
  - adds legs for tokens, rent and retired wallets;
  - claims rewards.
- It never sends main-wallet funds anywhere. The user moves or exports those.
- Rejected: asking users to do per-bot surgery. Paused bots can't sell (F11), and several value types
  have no user-facing route (F12).

**D6. Revoke sessions via `users` state, and kick WebSockets over a control channel.**
- Zero extra round trips on HTTP/st-ai (F5). One Redis GET per WS upgrade. Pub/sub kick plus a sweep.
- Rejected:
  - A per-request Redis denylist (a new hop; Redis is non-durable and eviction silently un-revokes).
  - A `jti` table.
  - Shorter JWTs (doesn't fix WebSockets).
  - Rotating `JWT_SECRET` (everyone logs out).

**D7. The login gate refuses tombstones with 410 `account_deleted` before any write.**
- The FE then does a real Privy `logout()`.
- The tombstone keeps `privy_user_id` until Privy confirms the deletion, so branch 1 keeps hitting the
  tombstone and never falls through to branch 3 (F8).

**D8. The job is a Postgres-leased durable state machine in st-api, ticked by the leader.**
- It follows the tuner-scheduler template (`repo_tuner.rs:895-957`, `tuner/scheduler.rs:303-390`),
  hardened with a one-statement claim + lease.
- External calls use intent-ledger rows, like `bot_funding` / `rakeback_claims`.
- Rejected:
  - A CronJob (minute latency, second alert wiring).
  - The st-support worker pattern (the claim commits and releases the lock, with no reaper).

**D9. The commit guard is layered.**
1. The typed word.
2. A server-minted single-use token (5 min, `GETDEL`), bound to the preflight digest (the
   `live_confirm.rs` pattern).
3. **Step-up:** a fresh Privy access token whose `sub` equals the account's DID. A stolen app JWT alone
   (24h, in localStorage, audit H3) cannot delete an account.
4. A dedicated fail-closed rate limit.

**D10. Referrals use option B1. Usernames are retired forever.**
- Keep every referral edge.
- A deleted account's slot is *consumed* (it pays no one), so upline and downline incomes are unchanged.
- Old `/r/<handle>` links resolve to nobody, forever (HMAC digest in `retired_identifiers`).
- Rejected:
  - Severing edges (upline loses income; invariant 2).
  - Shifting levels (breaks fixed-level accounting and invites sock-puppet promotion).
  - Freeing the handle (a squatter captures 35-50% L1 commission plus Falcon perks).

**D11. Money-ledger FKs become RESTRICT.**
- A schema-level guarantee: no code path, ad-hoc SQL or future feature can cascade away revenue, trade,
  rakeback, deposit or referral rows.
- Paired with changing bot hard-delete to archive-and-hide (§21, P0).

**D12. The data register is code, and drift is a test failure.**
- Every column that references a user or bot is classified in a Rust register.
- A `sqlx::test` introspects the live schema and fails CI when a new user-referencing table or column is
  unclassified.

---

## 4. Lifecycle state machine

`users.account_state` is the single source of truth that every gate reads.
`account_deletions.state` tracks the request.

```mermaid
stateDiagram-v2
    [*] --> active
    active --> closing: POST /me/deletion (start wind-down)\nfreeze: no buys/new bots/orders
    closing --> active: DELETE /me/deletion (cancel)\nbots stay archived; nothing auto-restarts
    closing --> active: auto-expire after 30d idle (notify)
    active --> deleting: DELETE /me (commit) — fast path, preflight clean
    closing --> deleting: DELETE /me (commit)
    deleting --> deleted: job completes (all auto tasks done, Privy confirmed)
    deleted --> [*]
    note right of deleting
      IRREVERSIBLE from here.
      Sessions revoked everywhere; login → 410.
      Personal data erased by the job; ledgers kept.
    end note
```

| `users.account_state` | Login / refresh | HTTP writes | Earns rewards | Visible to others |
|---|---|---|---|---|
| `active` | yes | all | yes | yes |
| `closing` | yes | **allow-list only**: GETs, sells, withdraw/transfer submits, reward claims, the deletion routes | yes (can still cancel) | yes |
| `deleting` | **410 `account_deleted`** | none (401) | **no**: excluded as an earner | "Deleted user", no identity |
| `deleted` | 410 until Privy confirms, then new-user signup (new DID) | none | no | "Deleted user" |

---

## 5. End-to-end flow

```mermaid
sequenceDiagram
    autonumber
    actor U as User (web/mobile)
    participant FE as FE / mobile
    participant API as st-api
    participant PG as Postgres
    participant R as Redis
    participant BOTD as st-botd
    participant J as Deletion job (leased)
    participant PV as Privy
    participant X as External stores

    U->>FE: Settings → Account → Delete account
    FE->>API: GET /me/deletion
    API->>PG: wallets, bots, positions, orders, claims, in-flight
    API->>API: fail-closed RPC reads (every wallet incl. retired bot wallets)
    API-->>FE: checklist {items[], can_commit, digest}
    alt something to wind down
        U->>FE: "Prepare my account" (+ consent: sell bot positions)
        FE->>API: POST /me/deletion
        API->>PG: account_state=closing; job row state=winding_down
        API->>R: XADD botcmd (exit-only / drain)
        J->>BOTD: drain → flat → archive → sweep bot wallets → main
        J->>API: claim rewards / cashback
        FE->>API: GET /me/deletion (poll) until only user items remain
        U->>FE: withdraw / sell / export key (existing flows, deep-linked)
    end
    U->>FE: acknowledge exact forfeits, type DELETE
    FE->>API: POST /me/deletion/confirmation {typed, ack}
    API-->>FE: single-use token bound to digest (5 min)
    FE->>PV: getAccessToken() (fresh)
    FE->>API: DELETE /me {token, privy_token, idempotency_key}
    API->>API: step-up (privy sub == DID), fresh preflight, digest/ack compare
    API->>PG: advisory lock → in-flight re-check → account_state=deleting,<br/>sessions_valid_after=now, identity scrub, retire username, manifest
    API->>R: SET auth:revoked:{uid}; PUBLISH user:control kick
    API-->>FE: 202 {state: deleting, sla_days: 30}
    FE->>FE: signOut() with Privy logout-pending; clear device
    J->>J: S1 quiesce ≥120s → S2 verify stopped/flat
    J->>PV: (S3 fresh funds check passed) DELETE /v1/users/{did}
    J->>PG: S4 batched register purge (cursor)
    J->>X: S5 tasks: leaderboards, PostHog, Mixpanel, Chatwoot, st-support, ops, blobs, CH, Phoenix
    J->>PG: S6 resurrection sweep → account_state=deleted
    J-->>U: completion email (if an email existed), then the manifest is dropped
```

---

## 6. API contract

All routes are on the protected stack. Mobile's existing `DELETE /me` call (`trenchers-mobile
src/lib/api-account.ts:273`) is kept as the commit.

| Route | Purpose | Notes |
|---|---|---|
| `GET /me/deletion` | Preflight and status | Read-only, safe to poll. Returns state, checklist, forfeit summary, retention summary, SLA. Cached in Redis for 15s per user; rate group `account_deletion_read`. |
| `POST /me/deletion` | Start wind-down → `closing` | Body: `{consent: {sell_bot_positions: bool}, idempotency_key}`. Idempotent. 409 if `deleting`/`deleted`. |
| `DELETE /me/deletion` | Cancel wind-down → `active` | Only from `closing`. |
| `POST /me/deletion/confirmation` | Mint the commit token | Body `{typed, acknowledged: {digest, forfeit_lamports, items[]}}`. Server checks `typed` (trim, case-insensitive `"DELETE"`) and that `digest` equals a fresh preflight. Returns `{token, expires_at}`: Redis, 5 min, max 3 live per user, fails **closed** if Redis is down. |
| `DELETE /me` | **Commit** | Body/headers: `{confirmation_token, privy_token, idempotency_key}`. 202 `{state:"deleting", request_id, sla_days}`. 409 `{code, items[]}` when not committable (same item shape as the GET). 410 if already deleted. 403 under an ops view-as (`ro`) token. |
| `POST /admin/users/{id}/deletion` | Ops-initiated deletion | For off-app requests via the Play web page. Ops-token stack, requires `x-ops-actor` and `reason`. Same state machine and gates; forfeits must be recorded as acknowledged by the user in the support ticket (ticket id stored). |
| `GET /admin/deletions` | Ops view of jobs | State, step, task status, holds; no PII. Surfaced in trenchers-ops and the MCP. |

**Preflight item shape (shared by GET and 409):**

```json
{
  "code": "BOT_WALLET_FUNDED",
  "kind": "block | wait | auto | ack | info",
  "scope": { "wallet": "…", "role": "main|agents|imported|managed|bot|session", "bot_id": "…", "mint": "…" },
  "lamports": 123456,
  "tokens": [{ "mint": "…", "amount_raw": "…", "decimals": 6, "usd_estimate": "…" }],
  "resolution": ["wind_down" | "withdraw" | "sell" | "export_key" | "claim" | "redelegate" | "wait" | "acknowledge"],
  "link": "/ai-agent/bots/<id>/dashboard",
  "message_key": "settings.deletion.item.botWalletFunded"
}
```

Machine codes only, never display text (i18n lives in the FE).
`can_commit = no items of kind block|wait|auto`. Every `ack` item must be covered by the acknowledgement
bound to the digest.

---

## 7. Schema changes

Migrations are forward-only, per the repo's collision guards.

```sql
-- 1. Lifecycle on users (1,979 rows: constant-default ADD COLUMN is metadata-only; CHECK scan trivial)
ALTER TABLE users
  ADD COLUMN account_state TEXT NOT NULL DEFAULT 'active'
      CHECK (account_state IN ('active','closing','deleting','deleted')),
  ADD COLUMN deletion_requested_at TIMESTAMPTZ,
  ADD COLUMN deleted_at            TIMESTAMPTZ,   -- stamped at COMMIT; terminal
  ADD COLUMN sessions_valid_after  TIMESTAMPTZ;   -- JWT iat < this ⇒ refused (also gives "sign out everywhere")

-- One definition every gamification writer reads. NOT is_system: that also hides rows from ops lists.
ALTER TABLE users ADD COLUMN rewards_excluded BOOLEAN
  GENERATED ALWAYS AS (is_system OR account_state IN ('deleting','deleted')) STORED;

-- 2. The request / job (one row per request; the durable audit proof, no PII after completion)
CREATE TABLE account_deletions (
  id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id           UUID NOT NULL REFERENCES users(id),     -- tombstone id; NO ACTION
  initiated_by      TEXT NOT NULL CHECK (initiated_by IN ('user','ops')),
  ops_actor         TEXT, ops_ticket TEXT,
  state             TEXT NOT NULL CHECK (state IN ('winding_down','committed','completed','cancelled')),
  step              TEXT,                   -- current job step (S1..S6) / wind-down step (W1..W6)
  step_cursor       JSONB,                  -- per-register-entry watermark for batched purge
  consent           JSONB,                  -- {sell_bot_positions: bool}
  forfeit_ack       JSONB,                  -- exact amounts/items acknowledged at commit
  preflight_digest  BYTEA,
  manifest          JSONB,                  -- erasure manifest (§10.2); NULLED at completion
  funds_hold        TEXT,                   -- non-null ⇒ Privy delete held (§10.3)
  requested_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  committed_at      TIMESTAMPTZ, privy_deleted_at TIMESTAMPTZ,
  completed_at      TIMESTAMPTZ, cancelled_at TIMESTAMPTZ,
  lease_owner       TEXT, lease_expires_at TIMESTAMPTZ,
  next_attempt_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  attempts          INT NOT NULL DEFAULT 0,
  last_error        TEXT,
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX account_deletions_one_open
  ON account_deletions (user_id) WHERE state IN ('winding_down','committed');   -- DB-held mutex
CREATE INDEX account_deletions_due
  ON account_deletions (next_attempt_at) WHERE state IN ('winding_down','committed');

-- 3. External-effect intent ledger (one row per target per request)
CREATE TABLE account_deletion_tasks (
  deletion_id   UUID NOT NULL REFERENCES account_deletions(id),
  target        TEXT NOT NULL,   -- privy|leaderboard|posthog|mixpanel|chatwoot|st_support|ops|share_blobs|
                                 -- clickhouse|phoenix|apple_revoke|slack_linear_manual
  executor      TEXT NOT NULL CHECK (executor IN ('auto','manual')),
  status        TEXT NOT NULL CHECK (status IN
                  ('pending','in_flight','done','not_applicable','retrying','manual_pending')),
  external_ref  TEXT,            -- vendor task id (Mixpanel/PostHog) to poll
  attempts      INT NOT NULL DEFAULT 0,
  next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_error    TEXT, done_at TIMESTAMPTZ,
  PRIMARY KEY (deletion_id, target)
);

-- 4. Permanently retired identifiers (keyed digest, never plaintext)
CREATE TABLE retired_identifiers (
  kind       TEXT NOT NULL CHECK (kind IN ('username')),
  digest     BYTEA NOT NULL,     -- HMAC-SHA256(IDENTIFIER_PEPPER, lower(value))
  retired_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (kind, digest)
);
```

**5. Ledger FK hardening (P0, separate migrations).** These move from CASCADE to **RESTRICT** (see D11):
- `fee_ledger.user_id`, `fee_ledger.bot_id`
- `bot_trades.user_id`, `bot_trades.bot_id`
- `trades.user_id`
- `rakeback_accruals.user_id`, `rakeback_claims.user_id`
- `referral_earnings.earner_id`, `referral_earnings.source_user_id`
- `wallet_deposits.user_id`
- `bot_tx_attempts.bot_id`, `bot_withdrawals.bot_id`

Method: `DROP CONSTRAINT` + `ADD … NOT VALID` + `VALIDATE CONSTRAINT`. VALIDATE takes only SHARE UPDATE
EXCLUSIVE, which matters for `bot_trades` (~1M rows). Safe only once bot hard-delete no longer relies on
the cascade (§21).

---

## 8. Funds preflight

### 8.1 What it reads

One pure `deletion_snapshot(user)` is shared by the GET, the confirmation mint, the commit and job step
S3, so they can never disagree. This is the `agents_wallet::retirement_snapshot` discipline.

- **Wallets**
  - `privy_wallets`: main, agents, imported.
  - `managed_wallets`.
  - `bot_wallets` in **every** state, **including retired**.
  - Live `signer_kind='local'` bots.
  - `session_wallets`.
  - The legacy `wallets` table.
  - Balances come only from `SolanaClient::get_balance` + `get_token_accounts` (both programs). SOL is
    batched via `get_multiple_accounts_with_lamports`. Any error gives item `BALANCE_UNREADABLE`
    (block), naming the wallet. **Never** read from `wallet_chain_cache`,
    `observed_balance_lamports`, `wallet_token_accounts`, `user_positions` or `GET /bots/wallets`.
- **Pump.fun cashback** per wallet, including managed and retired bot wallets. `unreadable` → block.
- **DB state:**
  - live `bot_positions`;
  - `bots.state`;
  - `orders` pending and triggered;
  - `bot_funding` in `intent`/`submitted`;
  - `rakeback_claims` in `pending`/`sent`;
  - unclaimed rakeback and referral, using the claim gate's own arithmetic;
  - `sniper_configs.enabled`, `copy_targets.enabled`, `bot_tuners`.
- **Redis:**
  - swap idempotency keys in flight for the user;
  - `swap:intent:open` members;
  - `botd:status:{region}.running_bot_ids` ∩ the user's bots.
- **Paper** bots, positions, orders and pool are ignored entirely. They never block.

Cost is about 2-3 RPC calls per wallet: a user with 10 bots is roughly 40 calls, run in parallel, a
seconds-scale GET. It is cached for 15s and rate-limited.

### 8.2 Item codes

| Code | Kind | Condition | Resolution |
|---|---|---|---|
| `BALANCE_UNREADABLE` | block | Any balance, token or cashback read failed | retry |
| `WALLET_NOT_SIGNABLE` | block | A sweep is needed but the wallet can't be server-signed: legacy Privy signer 401, or a `created` bot wallet with a balance | re-delegate (FE does this silently at login) |
| `CUSTODIAL_BOT_FUNDED` | block | Live `signer_kind='local'` bot with a balance (0 in prod) | `POST /bots/{id}/withdraw` |
| `POSITION_FROZEN` | block | A position frozen during token migration (never written off, per `writeoff.rs`) | wait for graduation |
| `FUNDING_IN_FLIGHT` / `ORDER_IN_FLIGHT` / `SWAP_IN_FLIGHT` / `REWARD_CLAIM_IN_FLIGHT` | wait | Journaled or Redis in-flight markers. A `pending` rakeback claim older than 10 min goes to ops (it has no reconciler) | auto-clears |
| `BOT_RUNNING` | auto | Non-paper bot `active` | wind-down W3 |
| `BOT_OPEN_POSITIONS` | auto (needs `sell_bot_positions` consent) | Live `bot_positions` rows | W3 drain; dead → write-off |
| `BOT_WALLET_FUNDED` / `BOT_WALLET_TOKENS` / `RETIRED_WALLET_FUNDED` | auto | Value in any bot wallet, retired included | W4 sweeps (§9.3) |
| `ORDERS_PENDING` | auto | Live `orders.status='pending'` | W2 cancel |
| `AUTOMATION_ENABLED` | auto | Sniper, copy target or tuner enabled | W2 disable |
| `REWARDS_CLAIMABLE` | auto | Claimable ≥ `min_claim_sol` and payouts enabled | W5 claim → main |
| `CASHBACK_CLAIMABLE` | auto | Accumulator > fee and the wallet can pay the fee | W5 claim |
| `WALLET_SOL_BALANCE` | ack | main / imported / managed / agents / session SOL > dust | withdraw · consolidate to main · export key · acknowledge forfeit |
| `WALLET_TOKEN_BALANCE` | ack | Token accounts with a balance in a user wallet | sell · withdraw (USDC) · export key · acknowledge |
| `REWARDS_BELOW_MINIMUM` | ack | Claimable < min, or payouts disabled | acknowledge forfeit (amount shown) |
| `RENT_LOCKED` | info → ack | Empty token accounts (≈0.002 SOL each) | closed by W4 for bot wallets; otherwise acknowledge |
| `LATE_FUNDS_WARNING` | info | Always shown | "Don't send funds to these addresses after deletion; export your key to keep access" |

### 8.3 Forfeit and acknowledgement rules

- Dust (< 5,000 lamports: it can't pay its own fee) is always listed and folded into the acknowledgement.
- **Exported key ≠ forfeit.** A user who exports the main wallet key keeps control of that address
  forever: it is a raw Solana keypair and survives the Privy deletion. The acknowledgement copy
  distinguishes "I exported my key and keep control" from "I forfeit these funds". The server cannot
  verify an export, so both are user attestations recorded in `forfeit_ack`.
- For value in **platform-sweepable** wallets (bot wallets), acknowledgement is **not** offered. It must be
  swept first. This is the one hard rule that prevents the platform from stranding money the user never
  controlled.
- **Re-consent on drift.** At commit, the fresh snapshot's ack-able total must be ≤ the acknowledged total
  + epsilon (the fee of one tx). Otherwise 409, with the new items.

---

## 9. Freeze and wind-down

### 9.1 The freeze

It is entered at `closing`, and again implicitly at commit.

1. **HTTP gate.** In `require_auth`, when `account_state='closing'`, refuse non-GET routes outside an
   allow-list. The allow-list covers:
   - swap **sells** (`/trade/swap`, input mint ≠ SOL/USDC);
   - `/solana/submit` (user-signed withdraw/transfer);
   - reward and cashback claims;
   - bot close-position and withdraw;
   - `/me/deletion*`.

   It reuses the ops-view method-rejection mechanism. Cost is zero, because the `users` row is already
   loaded (F5).
2. **Paths that bypass `require_auth`** check `account_state` themselves:
   - `/internal/ai/*` (st-ai → st-api, `internal_ai.rs:30-36`);
   - the order executor's fire (`try_claim_triggered` joins `users`);
   - the legacy `SniperEngine` (0 prod rows; refuse at load and at fire);
   - the rakeback claim insert.
3. **Bots.** `mark_exit_only` for every live bot. It is read on every buy attempt, survives st-botd
   restarts, and **keeps sells running**. Never pause (F11).
4. **Orders.** Cancel all `pending`. Treat `triggered` as in-flight. Also fix the cancel/fill overwrite
   race (§21).
5. `sniper_configs.enabled=false`, `copy_targets.enabled=false`, `bot_tuners.paused_at=now()`.
6. **Not yet:** revoking `live_trading_enabled`. The drain respawn needs it (F11). It is revoked only once
   the book is flat (W6).

### 9.2 Wind-down steps

The job row is in state `winding_down`. Every step is idempotent and journaled, and each is visible as
checklist progress.

| Step | Action | Reuses |
|---|---|---|
| W1 | Freeze (§9.1) | `mark_exit_only`, order cancel, config disables |
| W2 | Cancel orders; disable automation | `repo_orders` cancel; flags |
| W3 | If consent: `drain_bot(respawn=true, open_mints)` per live bot, then wait for `bot_positions` to empty. Unroutable/dead → write-off + token sweep (W4b). Frozen → `POSITION_FROZEN` block | `botd_control.rs:260-311`, `writeoff.rs` |
| W4a | Once flat: archive → **termination sweep** to main (cashback recovery before drain; journaled in `bot_funding`) | `bot_wallet.rs:1344-2045` |
| W4b | **NEW token leg:** transfer each non-zero SPL/Token-2022 account in the bot wallet to the main wallet's ATA (same token program); burn + close if unroutable dust and consented | write-off dust instruction encoder |
| W4c | **NEW rent leg:** close empty token accounts to the bot wallet, then the SOL sweep carries the rent home | `build_close_account_ix` |
| W4d | **NEW final sweep:** admit `retired` wallets with live value > dust (re-verify delegation as restore does) | `decide_sweep_entry` extension |
| W5 | Claim rakeback + referral (≥ min) and cashback where the fee payer can cover it | `/gamification/rakeback/claim`, `/rewards/claim-all` internals |
| W6 | Once flat and swept: revoke `live_trading_enabled`; archive paper bots | `admin_users.rs:193-211` path |

After W6, the checklist shows only `ack` items for user wallets, with deep links to the withdraw drawer,
the distribute panel (`/portfolio?tab=wallets`), `/terminal/<mint>` sells, and key export.
- **Cancel** (`DELETE /me/deletion`) returns to `active`. Bots stay archived and exit-only marks are
  cleared; nothing auto-restarts.
- **Idle `closing` for 30 days** auto-cancels, with a notification.

### 9.3 Why this order closes the races

1. The freeze lands on the next request on every replica (a DB column).
2. Exit-only lands on the bot's next buy attempt and survives restarts. Sells continue.
3. Sweeps run only after the book is flat and the bot is stopped (the existing sweep guard). The
   `sweeping` flip blocks respawns.
4. The commit re-check runs **under `user_advisory_lock_key(user)`**, the lock `live_allocate`,
   `restore_admit` and retire already take, with `SET LOCAL lock_timeout='5s'`.
5. Job step S1 waits out every confirm window before the irreversible step:

   | Window | Length |
   |---|---|
   | swap confirm | 30s |
   | blockhash validity | 90s |
   | funding reconciler | 600s (checked, not waited) |
   | client-signed intent TTL | 900s (if that flag is on) |

---

## 10. Commit and the deletion job

### 10.1 The commit transaction

The whole of `DELETE /me`, synchronous, targeting < 2s after the RPC re-check.

1. Verify the step-up: decode the Privy access token locally with the same verifier as login; require
   `sub == users.privy_user_id` and `iat` within 10 min. Then redeem the confirmation token (`GETDEL`)
   and check the idempotency key.
2. Run a fresh `deletion_snapshot` (RPC), outside the lock. Require `can_commit`, the digest to match the
   token's, and ack coverage (§8.3).
3. `BEGIN; pg_advisory_xact_lock(user_advisory_lock_key(user)); SET LOCAL lock_timeout='5s';`
   - Re-read the DB-side blockers inside the lock: in-flight funding, triggered orders, claims, active
     bots.
   - `UPDATE users SET account_state='deleting', deleted_at=now(), sessions_valid_after=now()`.
   - **Identity scrub, now, in the same transaction:**
     - `email`, `username`, `display_name`, `x_user_id`, `x_username`, `x_verified_at`,
       `funding_wallet_address` and `privy_did` → NULL;
     - `wallet_address` → `'deleted:'||id`, a non-base58 sentinel (precedent: `'arena-house'`,
       `migrations/20260909000002…:32`);
     - rank, paper and settings columns → defaults.
     - `privy_user_id` **stays** until Privy confirms (D7).
   - `INSERT retired_identifiers(username digest)`.
   - Build the erasure manifest (§10.2) from the pre-scrub values, captured before the UPDATE.
   - Insert or advance the `account_deletions` row to `committed`, with `forfeit_ack`, digest and
     manifest. Seed the `account_deletion_tasks` rows.
   - Archive paper bots; delete the `login_whitelist` rows for the email and funding wallet.
   - `COMMIT`.
4. After commit, best-effort (the job re-does these idempotently):
   - `SET auth:revoked:{uid} EX 90000`;
   - `PUBLISH user:control {"kick_user":uid}`;
   - `PUBLISH user:control {"purge_user":uid}`, so each st-api replica drops its in-memory
     WalletTracker, OrderManager, PrivySigner and XTracker entries;
   - `wallets:control remove` for tracked wallets no other user tracks.
5. Return `202 {state:"deleting", request_id, sla_days:30}`.

Why scrub identity at commit rather than at the end of the job: the user disappears from other users'
view (upline referral table, share rendering) at once. It is also a few columns on one row, so it's
cheap. `privy_user_id` alone is kept, for the login gate and the Privy call.

### 10.2 Erasure manifest

The ids the job needs *after* the scrub. They are captured once so that no step depends on data another
step deletes.

```json
{ "privy_did": "did:privy:…", "linked_account_types": ["email","google_oauth","apple_oauth"],
  "wallets": [{"address":"…","role":"main"}, …],        // for S3 funds check only
  "share_ids": ["…"],                                      // blob keys (user_shares is purged in S4)
  "chatwoot_identifier": "<user uuid>",
  "completion_email": "…"                                 // only to send the completion notice
}
```

It is nulled at `completed`. It is personal data held temporarily for the erasure itself; that is
disclosed.

### 10.3 Job steps

The runner is a leader-gated 60s tick in st-api. Each row is claimed with:

```sql
UPDATE account_deletions SET lease_owner=$me, lease_expires_at=now()+'5 min', attempts=attempts+1
WHERE id = (SELECT id FROM account_deletions
            WHERE state IN ('winding_down','committed') AND next_attempt_at<=now()
              AND (lease_expires_at IS NULL OR lease_expires_at<now())
            ORDER BY next_attempt_at FOR UPDATE SKIP LOCKED LIMIT 1)
RETURNING *;
```

- A heartbeat renews the lease every 60s with `WHERE lease_owner=$me`.
- Each step transition is guarded on `(step, lease_owner)`.
- A lost lease aborts the step.

| Step | What | Gate / notes |
|---|---|---|
| S1 quiesce | Wait ≥120s since commit. Confirm `botd:status` (fresh <6s) lists none of the user's bots; no `bot_funding` intent/submitted, `orders` triggered, `rakeback_claims` pending/sent, swap in-flight | Re-poll each tick. Stuck > 30 min → ops alert |
| S2 platform re-sweep | Re-read bot wallets; any value > dust → run the W4 sweeps again (still signable pre-Privy) | Late cashback / in-flight sells land here, not stranded |
| **S3 binding funds check** | Fresh snapshot of every manifest wallet. User-wallet total ≤ acknowledged + epsilon → pass | Excess → `funds_hold` set, **Privy delete held**, ops alerted. Hold auto-releases after 7 days with an audit line (acknowledged-forfeit semantics). Other steps continue |
| S4 local purge | Walk the register (§11) in dependency order. Batched `DELETE … WHERE ctid = ANY(ARRAY(SELECT ctid … LIMIT 5000))` per entry, `SET LOCAL statement_timeout='30s'`, cursor in `step_cursor` | Idempotent; resumes mid-table after a deploy |
| S5 external tasks | Fan out `account_deletion_tasks` (§12); each advances independently with intent semantics (record → call → 404/already-gone = done; unknown = retry; outage skips, never ages to failure) | Vendor async tasks polled by `external_ref` |
| S6 Privy | After S3 passes: `DELETE /v1/users/{did}` (204/404 = done; 429/5xx retry with backoff + jitter). Then `privy_user_id=NULL`; `PUBLISH user:control purge_user` | The only funds-destroying step, gated by S3 |
| S7 resurrection sweep | ≥10 min after S4: re-run every `Erase` register entry (should delete 0 rows; >0 is logged with metric `account_deletion_resurrected_rows_total{table}`, meaning a writer isn't guarded), plus a second leaderboard ZREM pass | Catches in-flight writers (st-ai turn, bot close leg, share watcher) |
| S8 complete | All `auto` tasks `done`/`not_applicable` and Privy done → `users.account_state='deleted'`, `completed_at`, send completion email (Resend) if `completion_email`, **null manifest** | `manual` tasks may still be open; they keep the row visible in ops until done (the 30-day SLA covers them) |

**SLA.** Target: all automatic steps within 1 hour of commit.

| Condition | Action |
|---|---|
| Not complete after 24h | Warning |
| Not complete after 7 days | Critical, `pager: push` |
| 30 days | The legal ceiling |

---

## 11. Postgres data register

The register is code (`st-db::account_erasure::REGISTER`): `(table, predicate, action, retention_class,
why)`.
- **Actions:** `Erase`, `Scrub(cols)`, `Retain(class)`, `Keep` (belongs to someone else or is public),
  and `Tombstone` (the users row, handled by commit).
- **Drift test:** introspect `pg_constraint` and `information_schema.columns` for every FK to `users`/`bots`
  and every uuid column matching `%user%`/`owner%`/`earner%`/`source_user%`. Fail if any is unclassified.
- **Order:**
  1. `tuner_runs` before `ai_interactions` (NO ACTION FK);
  2. `orders` before `order_events` via cascade;
  3. bots are never deleted, so the RESTRICT children are irrelevant.

| Group | Tables | Action | Why |
|---|---|---|---|
| Identity | `users` | **Tombstone** at commit (§10.1) | Keeps every retained row's FK valid. Identity-free. |
| AI corpus (**highest sensitivity**) | `user_ai_memory`, `ai_interactions`, `ai_sessions`, `ai_conversations`, `ai_idempotency_keys`, `tuner_runs` (before interactions) | **Erase** | No FK; free text; no retention basis. AI spend is not a user money ledger (confirm Q-D11). |
| Product state | `user_settings`, `user_feature_flags`, `watchlist`, `alerts`, `tracked_wallets` → `tracked_wallet_trades` (**batched**, up to 7.6M rows), `tracker_groups`, `x_subscriptions`, `copy_targets`, `sniper_configs`, `portfolio_snapshots` (batched), `user_positions`, `wallet_token_snapshots`/`wallet_token_accounts`/`wallet_deposit_cursor` (user's addresses) | **Erase** | Personal / derived; rebuildable; no basis |
| Orders | `orders`, `order_events`, `dca_leg_settlements` | **Erase** after the preflight guarantees none live | Settled fills live in `trades` (retained) |
| Bot telemetry | `bot_notifications` (batched, 1.44 GB table), `bot_gate_stats` (batched), `bot_sell_claims` (batched), `bot_trade_failures`, `bot_config_history`, `bot_tuners`, `bot_positions` (must be empty/paper), `bot_exit_only`, `bot_points`, `bot_sweeps`* | **Erase** | Diagnostics, not money (*`bot_sweeps` is 0 rows; retain if it gains money data) |
| Gamification | `user_points`, `user_volume_daily`, `user_quest_awards`, `user_shares` (after blob task has keys from manifest) | **Erase** (after guards are live; §14) | Derived; the guards stop recreation |
| Wallet registries | `privy_wallets`, `managed_wallets`, `session_wallets`, `wallets` | **Erase** | Registries, not ledgers. Retaining them makes a re-import of the same imported key a 500 (UNIQUE address). Addresses survive in the retained ledgers. |
| Bots | `bots` | **Scrub**: `state='archived'`, `name='deleted'`, `config='{}'`, signer material NULL | Parent of the ledgers and the RESTRICT rows; keeps FKs valid |
| Bot money | `bot_wallets` (all `retired`), `bot_funding`, `bot_withdrawals`, `bot_tx_attempts` | **Retain(`financial_record`)** | Which addresses held user money, and every hop |
| Revenue and trades | `fee_ledger`, `trades`, `bot_trades` (**Scrub** `rationale`, which is AI text), `trade_audit` | **Retain(`financial_record`)** | Platform revenue, tax export, compliance log |
| Rewards money | `rakeback_accruals`, `rakeback_claims`, `referral_earnings` (both directions), `rakeback_accruals_usdc_quarantine` | **Retain(`financial_record`)** | Invariants 1-6; the upline's claimable |
| Deposits | `wallet_deposits` (incl. third-party `counterparty`) | **Retain(`financial_record`)** | AML/tax (counsel) |
| Referral graph | `referrals` (D's own row + downline's `referred_by=D`) | **Keep** | B1: the walk must pass through D (§14.1) |
| Access / grants | `login_whitelist` rows for the email / funding wallet | **Erase** at commit | A returning person is a new user and re-requests access like anyone else |
| | `tier_claim_grants` (claimed by D) | **Keep** (email, spent latch) | Anti-abuse; disclosed. Later: replace email with a digest |
| Arena | `arena_clone_origins` on D's bots | **Keep** | Aggregate only; RESTRICT |
| Others' / public | `x_handles`, `kol_wallets`, `wallet_balances`, other users' `tracked_wallets` of D's address | **Keep** | Not D's data |
| Audit | `account_deletions`, `retired_identifiers` | **Keep** | Proof the request was honoured; no PII after completion |

**Retention class `financial_record`:**
- The period is set by counsel. Candidates to evaluate: PMLA 5 years after relationship end (if a VDA SP),
  tax and company-law book retention, DPDP Rule 8(3) 1-year logs.
- Until counsel rules, the default is "retain".
- A later **retention sweeper** deletes or aggregates `financial_record` rows for tombstones whose
  `deleted_at` + period has passed. It is phase 5, not a launch blocker, but the class exists from day 1.
- Pseudonymised is still personal data (Recital 26), so these rows are access-restricted and never used
  for analytics.

---

## 12. External stores: erasure tasks

Each is a row in `account_deletion_tasks`.

| Target | Data | Mechanism | Exec | Prereq |
|---|---|---|---|---|
| `leaderboard` (Redis) | UUID + gold on public boards; all-time **never expires** (`leaderboard.rs:93,209`) | `SCAN MATCH leaderboard:*` → `ZREM` (3 boards × 4 periods + unexpired past periods); second pass in S7 | auto | Guards live (§14.2) |
| Redis misc | `walletfree/inflight/seq/floor:{uuid}` (no TTL) | `DEL` | auto | — |
| `share_blobs` | Public posters with name/@handle baked in, `max-age=31536000 immutable` | Delete blob per `share_ids` in the manifest; purge Vercel cache for `/s/{id}` | auto | **New delete-scoped credential** (managed identity/SAS `d`) for `trenchsharesgwc01/social-media-post` |
| `posthog` | Person props (email, wallet, username), events, **unmasked replays** | `persons/bulk_delete` by distinct_id=user_id with `delete_events=true, delete_recordings=true` | auto | Personal API key with `person:write` in cluster secrets |
| `mixpanel` | Same, no replay | GDPR API `data-deletions/v3.0` → poll task id | auto | Service-account credential; **or drop Mixpanel** (Q-D6) |
| `chatwoot` | Contact (identifier=user_id), transcripts, attachments | `DELETE /contacts/{id}`; 422 while online → retry later; read the Discord thread id first → `DELETE /channels/{thread}` | auto | Admin token |
| `st_support` | Profiles, memory with embeddings, sessions, verbatim turns, **precedent cases** | **New** internal `DELETE /internal/users/{id}` in st-support (it owns its schema) | auto | Build the route |
| `ops` | `ChatTurn` (full chat mirror), `ChatDaySummary`, `ChatIssueOccurrence`, `Desk*`, `PaperSolRequest`, `AuditLog` user refs | Signed `user.deleted` webhook st-api → ops (st-api already calls ops outbound, `paper_request.rs:115-118`); ops purges; plus a daily reconcile (ops pulls `GET /admin/deletions?since=`) | auto | Ops endpoint |
| `clickhouse` | `wt.user_feed`, `wt.user_wallet_position`, `wt.user_daily`, `wt.subs` (likely empty) | Lightweight `DELETE FROM … WHERE user_id=` per table | auto | Confirm emptiness; skip as `not_applicable` if the tables are dropped |
| `phoenix` | AI traces with `user.id`, prompts, replies | Rely on 30d project retention **if confirmed**, else `DELETE /v1/traces/{id}` by user search | auto / n.a. | Confirm the retention policy (Q-E3) |
| `apple_revoke` | Sign in with Apple tokens (iOS via Privy) | Privy-held? → ask Privy; else TN3194 manual path | manual | Q-P4 |
| `slack_linear_manual` | Support handoffs and auto-filed issues quoting email and verbatim chat | Ops runbook: redact Linear bodies (`issueUpdate`); Slack admin retention | manual | Also stop putting emails in Slack/Linear going forward |
| Age-out (no task) | Loki 7d, Tempo 48h, GlitchTip events 30d, LLM providers ~30d, Resend 30d, Chatwoot backups 30d, Supabase backups, Vercel logs | Disclosed retention | — | GlitchTip **issues** are kept forever: scrub `?wallet=` query strings from URLs |
| Not erasable / not ours | On-chain history; `pulse.*` public market data; tweets the user posted on X | Disclosed | — | Off-chain user↔wallet link erased |

---

## 13. Identity, sessions, re-signup

### 13.1 Gates

Every one of these reads the same `users` row, and every check is explicit. `get_by_id` is not
globally filtered, because ops must still see tombstones.

| Site | Check | Response |
|---|---|---|
| `session_admitted` (`middleware.rs:122`) | `account_state IN ('deleting','deleted')` or `claims.iat < sessions_valid_after` | 401 |
| `require_auth` closing allow-list | `account_state='closing'` and the route is not allow-listed | 423 `account_closing` |
| `/auth/refresh` + `AuthService::refresh` | same as session_admitted | 401 |
| `verify_privy` branch 1, branch 2, and the race re-read (`st-users/src/auth.rs:138-296`) | resolved row not `active`/`closing` → refuse **before** any side-effect write (email persist, `privy_wallets` insert, referral register) | **410 `{code:"account_deleted"}`** |
| `fetch_identity` Privy 404 (`privy.rs:1079-1097`) | today it maps to 502 "privy unavailable" | **410 `account_deleted`** (fix) |
| `mint_view_token` (`admin_users.rs:309-316`) | tombstone | 410 |
| `/internal/ai/*` (`internal_ai.rs:30-36`) | user not active | 404 |
| st-ai `require_live_session` (`limits.py:302-310`) | add `AND account_state IN ('active','closing')` | 401 |
| `resolve_referrer` (`routes/auth.rs:45-55`) | retired digest or non-active → None | — |
| Username set/availability (`routes/users.rs:309-351`) | retired digest → unavailable | 409 |

### 13.2 WebSockets

Both `st-ws-server` and st-api `/ws`:
- **At upgrade:** `GET auth:revoked:{sub}`, one Redis GET per connect (~27 live sockets in prod). On a
  hit, downgrade to guest and send the new notice `auth_revoked`. TTL = JWT life + 1h (90,000s).
- **Live kick:** a dedicated-connection subscriber on `user:control` (isolated from firehose backlog, per
  the OOM history). On `kick_user`, scan `sessions` for that `user_id`, **including `ro` view sessions of
  that user**, and `disconnect` with close code `4003 account_deleted`. This needs a new
  `WsManager::disconnect_user`.
- **Reconcile sweep:** Redis is non-durable (AOF off, RDB every 15 min). A 60s leader task in st-api
  re-asserts `auth:revoked:*` for every account that entered `deleting`/`deleted` within the JWT life,
  from Postgres, and ws-server sweeps its sessions against the set every 30s. This is the ops-view
  lease-mirror pattern.

### 13.3 Frontend loop

On `410 account_deleted` from `/auth/privy`, or on WS `auth_revoked`:
1. Call `signOut()` with `logout_pending` **set**, so the Privy island runs a real `logout()`.
2. Show a static "This account was deleted" card.
3. **Never** re-exchange.

This kills F8's silent-resurrection loop on every other tab and device.

### 13.4 Re-signup (R4)

**Before Privy confirms the delete** (minutes after commit; longer only if the funds hold is active),
the old DID still exists. Login finds the tombstone by `privy_user_id` and returns 410:

> "This account was deleted. You can create a new account shortly."

This window is deliberate. A new account must never bind to the old DID and wallet.

**After Privy confirms**, the same login method mints a **new DID** and a **new embedded wallet** at
Privy (F9). Then:
- branch 1 misses, because `privy_user_id` is NULL on the tombstone and the DID is new anyway;
- branch 2 misses, because the tombstone's `wallet_address` is the sentinel and the embedded address is
  new;
- branch 3 inserts a **new `users.id`**.

Nothing collides:

| Identifier | Why it's clear |
|---|---|
| `x_user_id` | NULLed at commit |
| `username` | NULL at insert; the old handle is retired |
| `privy_wallets` | new addresses |
| imported key | the old registry row was erased |

**What the returning person does NOT get:**
- their old username (retired);
- their old referral upline (a fresh `/r/` link attaches them anew);
- their spent tier-claim grants (the email latch).

**Accepted risk:** re-signup perk and quest farming. It is low-value at current scale (101 referred
users); revisit with a keyed email digest if it's abused (Q-D7).

**Staging experiment E2** confirms there's no Privy cooldown and that a new DID is issued for the same
Google/email.

---

## 14. Referrals, gamification, public surfaces

### 14.1 Referral commissions (B1)

- **`calculate_commissions`.** After walking the chain (≤5 lookups), batch-read
  `SELECT id FROM users WHERE id = ANY($chain) AND rewards_excluded` and **seed** `select_commissions`'
  `credited` set with the result.
  - A skipped level is consumed. Deeper ancestors keep their own level and rate.
  - The Falcon L1 boost can't leak.
  - The rank read is skipped when `chain[0]` is excluded.
- **New pure tests:**
  - `excluded_direct_referrer_consumes_level_1`
  - `excluded_direct_referrer_does_not_leak_falcon_boost`
  - `excluded_mid_chain_ancestor_is_skipped`
  - `excluded_ancestors_never_exceed_ceiling`
- **The trader guard stays `is_system` only.** D's in-flight fills that land after commit still pay D's
  upline: the fee was collected, and the upline earned it (Q-D10).
- **Retention.** D's own `referrals` row, the downline's `referred_by=D`, and all `referral_earnings` rows
  are kept. Invariants stay green, and D's upline sees "Deleted user" with the numbers intact.

### 14.2 Writer guards

These go live before the first real deletion. Switch every `is_system` guard to `rewards_excluded`, and
add guards to the unguarded upserts:

| Writer | Location |
|---|---|
| `PgBotPointsRepo::add_points` / `record_trade` | `repo_bot_points.rs:49,79` |
| `PgVolumeRepo::add_volume` | `repo_volume.rs:42` |
| X-share reward | `repo_user_shares.rs:288-313`; also expire D's `watching` shares at commit |
| `ensure_row_with_conn` | `repo_gamification.rs:340-349` |
| quest claim | — |
| rakeback insert | — |

**Rakeback sweep:** for excluded users, book a **0-rate accrual** instead of writing nothing. Otherwise
the anti-join re-lists their fees at the head of every 500-row batch and starves the sweep for everyone
(`repo_rakeback_accruals.rs:200-272`).

### 14.3 Public surfaces

- **Upline referral table** (`GET /gamification/referrals`): identity becomes "Deleted user" when the
  referee is non-active. Never emit the sentinel `wallet_address`.
- **Leaderboards:** ZREM in task `leaderboard` and again in S7 (§12).
- **Share cards:** blobs deleted (§12); X copies are outside our control (disclosed).
- **Arena:** aggregate clone count only; unaffected.
- **Copy-trade and trackers of D's public address by other users:** untouched; they are public chain data.
- **Out of scope but noted:** renames free a handle instantly today, with no reserved list. That is the same
  hijack class. Recommend a rename hold plus a small reserved list separately.

---

## 15. Frontend and mobile

### 15.1 Web

- **Entry points.**
  - The in-app path is an **Account** group, placed last in the Platform Settings dialog
    (`FE:platform-settings-dialog-content.tsx:98-170`) → "Delete account".
  - The canonical URL is **`/settings/delete-account`**. It is used by the Play web resource, support
    replies and the mobile hand-off. `/settings` already renders a sign-in card in place for signed-out
    visitors.
  - Hidden under an ops view-as session.
- **Flow** (Base UI Dialog/route; one component; derived-from-server state, like the migration wizard):
  1. **What happens:** deleted / kept (retention table §16.2) / timeline / irreversible / "a new sign-in
     is a new account" / username retired.
  2. **Checklist:** live `GET /me/deletion`, polling every 10s while open. Grouped into Bots & bot
     wallets, Your wallets, Rewards, In progress. Every row shows ✓ / action / working / **unknown**;
     unknown blocks, "unknown is not zero". The **"Prepare my account"** button starts wind-down, with
     the consent checkbox "Sell my bots' open positions at market". "Keep my account" cancels.
  3. **Confirm:** the exact forfeit and keep-control lines as checkboxes; type **`DELETE`** (untranslated
     token, as on mobile; the server token is the real guard); a danger button. The FE fetches a fresh
     Privy access token for the step-up.
  4. **Done:** a receipt screen, then `signOut()` (logout-pending) and an optional "also clear this
     device" (12 zustand stores, search history, per-user latches).
     - **Never** wipe the `trenchers-session-wallet` IndexedDB while its balance is > 0.
- **Needed plumbing:**
  - global open-stores for the withdraw drawer, the manage-wallets/export dialog, and the rewards tab
    (pattern: `stores/feature-update-dialog-store.ts`);
  - a `danger` button variant + `docs/design-system.md`;
  - 10 locales (the `check-i18n.mjs` build gate);
  - mutation timeout → "pending", then poll status (never auto-retry DELETE; the idempotency key held in
    a ref);
  - ships dark behind the per-user flag `account_deletion` (ops `/flags`).

### 15.2 Mobile (`trenchers-mobile`)

- Keep Profile → Account → Delete account and the typed `DELETE`.
- **Replace** the main-balance-only warning with the same `GET /me/deletion` checklist, so the rules are
  identical across platforms.
- Wind-down actions deep-link to the web for bot flows the app doesn't have.
- On 202: `signOut()` + wipe AsyncStorage keys.
- Add tappable Privacy, Terms and Support links (5.1.1(i)).
- Apple token revocation per Q-P4.

### 15.3 Public explainer

Rewrite `docs.trenchers.ai/delete-account` (waitlist-v3) from §16.2:
- remove "destroys the keys", "non-custodial" and "no trade history";
- give an off-app path for **every** login method: email-verified request → ops `POST
  /admin/users/{id}/deletion` runbook;
- use the developer name exactly as it appears on the store listing;
- link to `/settings/delete-account`.

Rewrite the placeholder privacy policy with the retention table, processors and a grievance contact
(DPDP Rule 9/14), and link it from the web app and mobile.

---

## 16. Compliance mapping

### 16.1 Requirement → design element

| Requirement | Met by |
|---|---|
| Google in-app path; Apple in-app initiation | §15.1 Account group; §15.2 mobile |
| Google web resource without the app, every login method | `/settings/delete-account` + public explainer with an ops-assisted path for Apple-only/X/wallet users (§15.3) |
| Not a freeze | Commit erases (§10-§12); `closing` is only a pre-commit, user-cancellable preparation, never the end state |
| Retention disclosed | §16.2 table published in the privacy policy, the delete page and step 1 of the flow |
| Processors deleted | §12 task ledger (Privy, PostHog, Mixpanel, Chatwoot, st-support, ops, blobs, Phoenix; LLM vendors age out, disclosed) |
| Apple: tell duration + confirm completion | 202 carries `sla_days`; S8 completion email; status visible until sign-out |
| Apple: UGC shared with others | Share blobs, username retired, "Deleted user" rendering |
| Apple: SIWA revocation | `apple_revoke` task (Q-P4) |
| GDPR one month; DPDP | 30-day ceiling, 1h target; alerts at 24h and 7d |
| Erasure of the off-chain link to public on-chain data (EDPB 02/2025) | Registries erased; ledgers under `financial_record` only, access-restricted and time-limited |
| DPDP Rule 8(3) 1-year logs (from ~May 2027) | `financial_record`/log classes exist; configurable per class |

### 16.2 What we tell the user (also the privacy-policy source)

| Category | Outcome |
|---|---|
| Profile: email, username, X link, display name, settings, watchlists, trackers, alerts, AI chats and AI memory, bot configs, notifications, share cards, points/ranks/leaderboard presence, support conversations, analytics profile and recordings | **Deleted** (immediately at commit for identity; within 30 days for everything else, usually within an hour) |
| Trade, fee, deposit, withdrawal, reward-payout and referral-commission records | **Kept** for `financial_record` retention (period per counsel), with no name, email or login attached, access-restricted |
| On-chain transactions | Public and permanent; not ours to delete |
| Wallets | Deleted from Trenchers and archived at our wallet provider. **Funds left in them become unreachable** unless you exported your key |
| Your username | Retired permanently (can't be reused by anyone) |
| Signing in again | Creates a brand-new, empty account |
| Logs and backups | Age out on fixed schedules (logs ≤30 days; backups per provider) |

---

## 17. Observability and operations

- **Metrics** (no user/bot ids as labels):
  - `account_deletion_requests_total{initiated_by}`, `account_deletion_commits_total`
  - `account_deletion_steps_total{step,outcome}`, `account_deletion_tasks_total{target,outcome}`
  - `account_deletion_oldest_open_seconds`, `account_deletion_funds_hold_total`
  - `account_deletion_resurrected_rows_total{table}`
  - `account_deletion_is_leader`, `account_deletion_last_tick_timestamp_seconds` (seeded at acquisition,
    never zeroed)
  - Outcome series materialized at boot.
- **Alerts** (`monitoring-alerts.yaml`, `tier: app`, entry in `docs/architecture/alerting.md`):
  - `AccountDeletionTickStale`, `…NoLeader`, `…MetricsAbsent`;
  - `…Stuck` (oldest open > 24h warning, > 7d critical + `pager: push`);
  - `…FundsHold` (any hold → ops);
  - `…Resurrection` (> 0, meaning an unguarded writer);
  - `…TaskFailing` (attempts > 10 per target).
  - `error!` on every step failure (job id, never email) → GlitchTip → Linear.
- **Ops surface:**
  - trenchers-ops page + MCP tool `platform_deletions` (read) and `platform_delete_user` (mutating,
    confirm first);
  - manual-task checklist (Apple, Slack/Linear);
  - runbooks: off-app request verification, funds-hold handling, stuck vendor task, Privy outage.
- **Support KB:** update `SUPPORT-KNOWLEDGE.md:589-607` (today it says no delete option exists).
- **Audit:** the `account_deletions` row *is* the durable proof. The ops `AuditLog` records ops-initiated
  deletions. `admin_audit` (never written today) is out of scope.

---

## 18. Security considerations

- **Step-up (D9):**
  - A stolen 24h app JWT alone can't delete; a live Privy session is required.
  - An ops view-as (`ro`) token is refused outright.
  - `is_system` users are refused.
- **Rate limits:** new groups `account_deletion_read` (60/h) and `account_deletion_commit` (5/day).
  Commit-path checks fail **closed** (the `live_confirm` posture), unlike the default rate limiter, which
  fails open.
- **Idempotency:** the idempotency key on POST/DELETE, plus the DB mutex
  (`account_deletions_one_open`), mean double-clicks and retries converge.
- **Takeover and griefing:** deletion can't move funds anywhere but the user's own main wallet, and
  wind-down consent is explicit. The worst an account-takeover attacker achieves is already achievable
  with a live Privy session (drain). The completion email goes to the pre-scrub address (a signal for the
  real owner).
- **PII minimization in the job:** the manifest is nulled at completion; the job logs ids only; no user
  ids in metric labels.
- **Webhook safety:** Privy `user.deleted` (if consumed) only **alerts**, because it also fires on
  merges. It never triggers our deletion.

---

## 19. Testing strategy

| Layer | Tests |
|---|---|
| Pure | `select_commissions` exclusion tests (§14.1); preflight item classification (paper never blocks, unknown blocks, digest stability); ack coverage and re-consent drift; typed-word matcher |
| DB (`sqlx::test`, `#[ignore]`, **named in `ci.yml` + gate-check**, or they never run) | Register drift (introspection); commit transaction (state, scrub, retire, manifest); batched purge resumes from the cursor mid-table; purge leaves invariants 1-6 green (seed referral + rakeback + claims, delete D, assert); FK RESTRICT blocks `DELETE FROM users` and bot hard-delete; the one-open-deletion mutex; lease claim can't double-claim (two claimers); 0-rate accrual clears the sweep anti-join |
| API (wiremock Privy/PostHog/Chatwoot) | 410 on login for a tombstone *before* writes (assert no `privy_wallets` insert and no email persist); 401 on refresh and every protected route; `/internal/ai` 404; view-token refusal; Privy 404 at login → 410; commit refuses a stale digest, a missing step-up, or an `ro` token; the closing allow-list |
| WS | Upgrade with a revoked sub → guest + `auth_revoked`; `kick_user` disconnects user and `ro` view sessions; the sweep catches a lost pub/sub message |
| Resurrection | After S4, simulate a late bot close leg, share reward, st-ai turn and referral fill → rows are not recreated, or S7 removes them with the metric incremented |
| FE | Checklist states, including unknown; confirm gating; 410 → logout-pending and no re-exchange; timeout → pending + poll; the session-wallet IndexedDB guard |
| Staging end-to-end | A throwaway Privy user with main + imported + 2 bot wallets (one with tokens, one retired with dust), open positions, orders, rewards → wind-down → commit → verify every store → sign in again with the same Google → a new user id and a new wallet |
| Dry-run | An ops-only `?dry_run=1` purge that returns per-register-entry row counts without deleting; run it against prod accounts before the first real deletion |

---

## 20. Rollout plan

Sizes are rough engineer-weeks, to order the work, not to promise dates.

| Phase | Scope | Size |
|---|---|---|
| **P0 prerequisites** | §21 items 1-3; staging Privy experiments E1-E5; counsel questions opened; the `account_deletion` feature flag | ~1 |
| **P1 core** | §7 schema (lifecycle, jobs, tasks, retired ids); §13 gates + WS revocation + FE 410 loop; §8 preflight GET (all wallets, fail-closed); commit (token, step-up, transaction, manifest); job runner S1-S4, S6-S8 with the register + drift test; B1 + writer guards + leaderboard ZREM; admin deletion endpoint; metrics/alerts | ~2.5 |
| **P2 wind-down** | `closing` state + freeze allow-list; exit-only drain orchestration; token leg, rent leg, final sweep of retired wallets; auto-claims; cancel/expiry | ~1.5 |
| **P3 external erasure** | Tasks: PostHog, Mixpanel (or its removal), Chatwoot, the st-support delete route, the ops webhook + reconcile, blobs + Vercel purge, CH, Phoenix; manual-task runbooks; credentials into SOPS | ~1.5 |
| **P4 UX + legal** | Web wizard + plumbing + i18n; mobile wiring; public explainer rewrite; privacy policy; support KB | ~1.5 (parallel with P2/P3) |
| **Launch gate** | P1-P4 done; E1-E5 answered; counsel sign-off on retention; dry-runs clean on prod; 3 internal prod accounts deleted end-to-end; flag → everyone | — |
| P5 later | `financial_record` retention sweeper; rename hold + reserved usernames; optional `sessions_valid_after` "sign out everywhere" button | — |

**Interim store fallback:** if a mobile build must ship before P2/P3 land, P1 alone is compliant *only*
with the P3 tasks run as `manual` executor rows worked by ops within the 30-day SLA. The task ledger
supports this from day 1.

---

## 21. Prerequisites and live problems found

These are worth fixing regardless of deletion.

| # | Problem | Evidence | Action |
|---|---|---|---|
| 1 | **Supabase anon/authenticated roles have full DML on all 99 public tables, RLS off, and PostgREST exposes `public`.** Anyone with the anon key can read or write every table | Supabase security advisor `rls_disabled_in_public` ×99 (ERROR); research A §0 | Disable the Data API / remove `public` from exposed schemas (nothing of ours uses it). **Today.** |
| 2 | `DELETE /bots/{id}` cascades `fee_ledger`: 855 orphaned accruals, ≈0.328 SOL of revenue records already destroyed | `repo_bot_wallets.rs:427-489`; prod aggregate | Bot delete → archive-and-hide (keep the row); then the §7.5 RESTRICT migration |
| 3 | `referral_earnings.source_user_id` CASCADE can break invariant 2 | F3 | Part of the §7.5 hardening |
| 4 | Order cancel vs fill: `persist_status` has no status guard; a `triggered` row can re-execute on restart | `order_executor.rs:875-895` | Guard the UPDATE on the expected status |
| 5 | `pending` rakeback claims have no reconciler | `repo_rakeback_claims.rs:251-275` | Reconcile or escalate |
| 6 | st-support DB backups failing for 27 days (target container missing) | research B | Fix the CronJob + container |
| 7 | Renames free handles instantly; no reserved words | F15 | Rename hold + reserved list |
| 8 | Privy 404 at login shows as 502 "privy unavailable" | `privy.rs:1079-1097` | → 410 (in P1) |
| 9 | Public delete-account page makes false claims; privacy policy is a placeholder and unlinked | F19 | P4 |
| 10 | `bot_notifications` never pruned (1.44 GB); PostHog replay unmasked; every st-api log line carries client IP; legacy support bot logs emails | research A/B | Separate hygiene tickets |
| 11 | `supervise()` never restarts; the leader renew isn't CAS | F16 | The deletion design doesn't depend on either; fix separately |
| 12 | `trade_audit`'s documented `REVOKE DELETE` was never applied | `migrations/20260416000003…:37-42` | Apply with a dedicated app role (longer-term: the app shouldn't connect as `postgres`) |

---

## 22. Open decisions, experiments, counsel

### 22.1 Product decisions (recommendation first)

| # | Decision | Recommendation |
|---|---|---|
| Q-D1 | Funds: hard block vs warn | **Hybrid** (D4) |
| Q-D2 | Post-commit grace period | **None**; reversible `closing` instead (D3) |
| Q-D3 | Username after deletion | **Retire forever** (D10) |
| Q-D4 | Referral edges | **B1** keep + consume (D10) |
| Q-D5 | Auto-sell bot positions in wind-down | **Only with the explicit consent checkbox**; otherwise they stay a blocker the user resolves manually |
| Q-D6 | Mixpanel | **Drop it** unless someone uses it: one fewer processor to erase and disclose |
| Q-D7 | Re-signup farming (perk, quests) | **Accept** at current scale; revisit with a keyed digest if abused |
| Q-D8 | Typed token | **`DELETE`**, untranslated, case-insensitive (matches mobile) |
| Q-D9 | Login allow-list entry | **Erase** (a returning person is new) |
| Q-D10 | D's in-flight fills after commit pay D's upline? | **Yes** (exclude D only as an earner) |
| Q-D11 | AI cost history | **Erase with the text**, unless AI usage is billed to users (then keep cost rows, blank the text) |
| Q-D12 | Forfeited liabilities (rewards below minimum, acknowledged dust) | Book them to a treasury "forfeited" line so invariant 1/2 accounting stays explainable |

### 22.2 Staging experiments (before P1 ships)

- **E1.** Privy user delete with **server-created, user-owned bot wallets** + our app signer: are they
  archived, still signable, or reachable with `include_archived`? This decides whether S2/S6 ordering has
  any slack.
- **E2.** Same Google/email after delete: new DID immediately? Any cooldown?
- **E3.** A second device's Privy SDK session after delete: does it die (refresh-token revocation)?
- **E4.** Chatwoot contact delete while the contact is online (422) and the async cascade to attachments.
- **E5.** PostHog `bulk_delete` with recordings on our plan: latency and confirmation semantics.

### 22.3 For Privy

- **Q-P1..P3:** E1-E3 above, confirmed in writing.
- **Q-P4.** Does user delete revoke Sign in with Apple (and Google/X) tokens? Can we get the Apple refresh
  token (Expo, our own credentials) to call `appleid.apple.com/auth/revoke`?

### 22.4 For counsel

- **Q-L1.** The incorporation entity and jurisdiction; EU/California exposure.
- **Q-L2.** Is Trenchers a VDA service provider under PMLA? Delegated bot signing and per-swap fees are the
  facts to assess. If yes, the retention period and scope of `financial_record`.
- **Q-L3.** Do the tax features oblige the platform (not the user) to retain trade records, and for how
  long?
- **Q-L4.** DPDP Rule 8(3) scope for our logs; the grievance officer.
- **Q-L5.** Is keeping `tier_claim_grants.email` for spent grants acceptable (anti-abuse)?

---

## 23. Rejected alternatives (summary)

| Alternative | Why not |
|---|---|
| `DELETE FROM users` + cascades | Blocked for 133 users; destroys revenue and other users' money; misses FK-less AI data (F1-F3) |
| Deactivate/freeze only ("Instagram deactivate") | Not deletion under Play/Apple |
| Keep product state, erase identity only | No retention basis; Play requires deleting associated data |
| Keep the Privy user, unlink methods | Can't unlink the last method; old wallets leak into the new account; R4 fails |
| Privy denylist | Blocks re-signup (contradicts R4) |
| Post-commit scheduled deletion (7-14d) | Limbo state; re-signup refused throughout; little anti-takeover value given the step-up |
| Redis-only session denylist | New per-request hop; non-durable Redis silently un-revokes |
| Rely on the leader for job correctness | Leader is non-fenced, with a non-CAS renew (F16) |
| Pause bots to freeze | Strands positions (F11) |
| Auto-send the main balance to the funding wallet | Consent/regulatory; the user moves or exports it themselves |
| Free usernames / quarantine N days | Referral-link hijack persists (links outlive any quarantine) |
| Shift referral levels on deletion | Breaks fixed-level accounting; sock-puppet promotion vector |

---

## 24. Evidence index

Research reports (scratchpad of session 03d2907d, 2026-09-12). The prod catalog dumps are in `prod/`
next to them.

| Report | File |
|---|---|
| A: Postgres inventory, FK graph, cascade hazards, uniqueness | `research/A-postgres-inventory.md` |
| B: 32 external stores, erase mechanics | `research/B-external-stores.md` |
| C: identity, sessions, revocation, Privy facts | `research/C-identity-auth.md` |
| D: money locations, movers, preflight contract | `research/D-money-live-activity.md` |
| E: runtime topology, job templates, signalling, conventions | `research/E-runtime-patterns.md` |
| F: FE reuse map, mobile status, compliance quotes | `research/F-frontend-mobile-compliance.md` |
| G: referral graph, gamification writers, public surfaces | `research/G-social-graph.md` |
