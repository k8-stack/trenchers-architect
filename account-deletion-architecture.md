# Account deletion: architecture (TRE-3503)

**Status:** **rev 2**. Rev 1 was red-teamed by two independent reviewers (money/security/concurrency, and
compliance/product/ops). Every finding is dispositioned in §24. Research only; nothing implemented.
**Date:** 2026-09-12 · **Linear:** TRE-3503 "Account deletion in Settings: funds preflight and typed confirmation"
**Basis:** 7 independent research passes against `solana-terminal` origin/dev `49d07600f`, `trenchers_fe`
origin/dev `ca4cb0ce`, `trenchers-ops` main, `trenchers-mobile`, live prod catalogs (read-only, aggregates
only), and vendor and policy pages re-fetched on 2026-09-12. Deliberately written **without** reference to the
closed PRs st#2150 / fe#4751 or the earlier soft-delete memo. Evidence: §25.

---

## 0. The answer in one screen

1. **Model: tombstone + erase.**
   - The `users` row survives as an identity-free tombstone: same `id`, `account_state='deleted'`.
   - Every piece of personal data is erased, in Postgres and in 30+ external stores.
   - Money and audit records are kept under **retention classes split by legal basis**, with published
     periods (§11.2).
   - Rejected: a plain `DELETE FROM users`. It is blocked for 133 users with bot wallets, and for everyone
     else it destroys platform revenue and other users' referral money, while missing the AI chats (no FK).
   - Rejected: "freeze / deactivate". Google and Apple both say that is not deletion.
2. **Deleting the Privy user is mandatory. Among the steps that can lose money it runs last, and it is
   gated.**
   - It is the only way the same person signing in again gets a **brand-new identity and wallet**.
   - It is also the only step that can permanently strand money (Privy archives the wallets). So it runs
     only after a per-wallet, per-mint on-chain check proves that nothing unacknowledged is left.
3. **Everything goes quiet before the irreversible commit, not after.** Commit is allowed only when:
   - bots are stopped and drained;
   - bot wallets are swept;
   - no journaled money movement is in flight.

   A **per-user lock that every money writer honours** makes that check binding. After commit, the only
   inflows possible are ones the user explicitly accepted, or third-party deposits. Those go to the
   **user's chosen destination address**, or are held. They are **never auto-forfeited**.
4. **Two ways to delete, one engine.**
   - **Self-serve:** you empty your wallets (withdraw or export the key), then type DELETE. About 95% of
     accounts are already empty, so this is one screen.
   - **"Send everything to my wallet and delete":** you name a destination (your linked external wallet, or
     an address confirmed by an emailed code). The platform:
     - drains bots;
     - moves tokens home as they are (no forced selling);
     - consolidates wallets;
     - sends everything to the destination;
     - commits automatically once it is clean.

     You can cancel until commit. Anything that can't clear in time escalates to support, **with a
     bounded completion promise**.
5. **The system-wide changes that make it safe:**
   - A **login gate** that runs first, before identity fetch and allow-list. It is keyed on a retired-DID
     digest, and it kills the silent re-signup loop.
   - **Session revocation** at zero extra cost via the per-request `users` read.
   - **Rewards exclusion as earners.**
   - **Permanent username retirement.**
   - **Real step-up for the irreversible step:** an emailed code where an email exists.
6. **Ship a Store MVP first.** The MVP is:
   - the correct core;
   - ops-assisted wind-down;
   - manual external-erasure tasks;
   - Sign in with Apple handled;
   - accurate public copy.

   Automation follows. Prerequisite P0 also fixes live problems found along the way (§21):
   - the Supabase anon-key full-DB exposure;
   - `DELETE /bots/{id}`, which has already destroyed 855 revenue records;
   - a write-off route that books losses against the wrong wallet for 197 live bots.

---

## 1. Requirements

### 1.1 Product
- **R1.** "Delete my account" in Settings on web and mobile, and a public web resource for Google Play.
- **R2.** **Funds preflight.** No deletion strands user money the user did not knowingly accept.
  - Value the platform can move is moved, not forfeited.
  - Value the user controls is withdrawn, exported, sent to a destination, or knowingly forfeited.
  - Late inflows are forwarded or held, never silently lost.
- **R3.** **Typed confirmation** before the irreversible step.
- **R4.** The same person signing in again with the same wallet, Google, Apple, X or email is a
  **completely new user** with a new user id. While the login allow-list is enforced, a new user must also
  request access, like anyone else.
- **R5.** Understandable and bounded. The user is told:
  - what is deleted and what is kept, with periods;
  - when it will be complete;
  - a receipt they can check after being signed out.
- **R6.** **Every account can be deleted.** No state may block deletion indefinitely; stuck items escalate
  to support with a deadline.

### 1.2 Store policy (re-verified 2026-09-12; quotes in review R2)
- **Google Play** (answer 13327111, 10144311):
  - an in-app path and a web resource usable without the app;
  - "Temporary account deactivation, disabling, or 'freezing' … does not qualify";
  - retention only "for legitimate reasons such as security, fraud prevention, or regulatory compliance"
    and disclosed;
  - "request the service provider to do the same";
  - "if the user needs to take additional steps … a support flow must be available";
  - the entity named on the store listing must appear in the privacy policy.
- **Apple 5.1.1(v)** and "Offering account deletion in your app":
  - in-app initiation;
  - delete data "the developer isn't legally required to maintain";
  - tell the duration and **confirm completion**;
  - include UGC shared with others;
  - Sign in with Apple: "should use the Sign in with Apple REST API to revoke user tokens"; TN3194 manual
    path otherwise;
  - re-authentication and verification steps are allowed; "unnecessarily difficult" is not;
  - 5.1.1(ix): crypto apps are submitted by a legal entity, and "additional customer service flows" are
    allowed.

### 1.3 Law (for counsel to confirm; the design keeps retention *configurable per class*)
- **GDPR**
  - Art. 17 plus Art. 12(3): one month, extendable by two with notice.
  - Art. 17(3) exemptions are per purpose and need Union or Member-State law. Indian law is not a ground
    for EU users.
  - Recital 26: pseudonymised data is personal data.
  - Art. 20 portability, plus a possible Art. 27 EU representative (the de/fr/es/pt-BR locales are a
    targeting signal).
- **India DPDP**
  - s.8(7) and s.12(3): erasure unless retention is required by law.
  - **Rule 8(3):** logs of processing kept "a minimum period of one year from the date of such processing".
    This runs from processing, not from deletion. Main obligations start around May 2027.
  - Rules 9 and 14: a contact person and a grievance route (90 days).
- **PMLA / FIU-IND**, *if* Trenchers is a VDA service provider:
  - s.12(3): 5 years from the transaction.
  - s.12(4): identity records for 5 years after the relationship ends.
  - This is unresolved (Q-L2) and changes class (c) in §11.2.
- **Tax.** The backend computes schedule-VDA (`routes/tax.rs:54-99`), but the platform deducts no TDS and
  the FE doesn't expose it. Whether this creates a *platform* retention duty is counsel question Q-L3.

### 1.4 Money invariants that must hold
`crates/st-db/src/repo_accounting.rs:241-405`:
1. `rakeback_paid_never_exceeds_accrued`
2. `referral_paid_never_exceeds_earned`
3. `no_self_referral_commission`
4. `referral_within_netting_ceiling`
5. `no_usdc_fees_in_the_lamport_accrual_ledger`
6. `at_most_one_in_flight_claim_per_user`

These read only `users` plus the ledgers this design keeps (confirmed by R1). The P5 retention sweeper
must never delete **source-side** `referral_earnings` rows (the earner is someone else), and must delete
accruals and claims only together.

---

## 2. Facts that shaped the design

All VERIFIED. File:line refers to `solana-terminal` unless it starts with `FE:`.

| # | Fact | Consequence |
|---|---|---|
| F1 | 33 FKs point at `users(id)`. `bot_wallets.user_id` has **no ON DELETE**. The `bot_id` FKs on `bot_wallets`, `bot_funding` and `arena_*` are **RESTRICT**. `fee_ledger`, `trades`, `bot_trades`, `rakeback_*`, `wallet_deposits` and **both** ends of `referral_earnings` CASCADE. Confirmed against the prod catalog. | A hard delete is either blocked or destructive. Use a tombstone. |
| F2 | 15 tables have `user_id` with **no FK**, including every AI table, `user_ai_memory`, `bot_notifications` and `trade_audit`. | A cascade misses the most sensitive data. The purge is an explicit register. |
| F3 | Cascading `referral_earnings.source_user_id` deletes the upline's accrued basis. If they already claimed, invariant 2 fails. | Keep those rows. |
| F4 | `DELETE /bots/{id}` → `delete_bot` (`repo_bot_wallets.rs:427-489`) cascades `fee_ledger` **and deletes the bot's `bot_wallets` and `bot_funding` rows**. Prod has 855 orphaned accruals, ≈0.328 SOL of revenue records lost. | Don't reuse `delete_bot`. The preflight **can't trust the DB wallet list alone**; enumerate from Privy too (§8.1). |
| F5 | Every authenticated request already does an **uncached** PK read of `users` (`middleware.rs:122-146`). st-ai does the same (`limits.py:302-310`). | Revocation through a `users` column costs zero extra round trips. |
| F6 | WS servers check the JWT signature only, at upgrade. st-ws-server has no Postgres. | A Redis revocation check is needed at upgrade. The live kick is optional. |
| F7 | Our JWT is HS256, 24h by default (configurable up to 168h), refreshable for 30 days, with no `jti` or version. | Revocation has to be server-side state, and any TTL is derived from config. |
| F8 | After a 401 the FE silently re-exchanges a live Privy session. `/auth/privy` then runs **`fetch_identity` and the allow-list gate before `verify_privy`**. A denied request calls `record_request`, a write that re-inserts the email, and returns 403 (`routes/auth.rs:198-250`). `verify_privy` resolves by DID, then by wallet, then **creates a new user** (`st-users/src/auth.rs:138-296`). | The tombstone check must be the **first** thing after the token verifies. |
| F9 | Privy `DELETE /v1/users/{did}` returns 204, or 404 if already gone. Wallets are **archived**: signing returns 400, but they **still receive funds**, and restoring them is support-only and "not guaranteed". A re-login gets a **new DID and a new wallet**. Access tokens last 1h and `getAccessToken()` returns the *cached* one. `user.deleted` also fires on **merges**. | Privy delete is the gated money step. The step-up can't depend on token freshness. Never act on that webhook. |
| F10 | Per-bot wallets are **server-created and user-owned**. There are **no Privy policies** on our signer, so SPL transfer and closeAccount are signable. Only the **main** wallet can be exported in the UI (`FE:wallets-manage-dialog.tsx:335-379`). What user-delete does to server-owned wallets is **undocumented**. | The platform sweeps and consolidates everything it can sign. Staging experiment E1. |
| F11 | There is **no per-user freeze**. `user_advisory_lock_key` is taken only by `paper_allocate`, `restore_admit`, `live_allocate` and `set_agents_retired`. **Claims, funding intents, bot transitions, order triggers and cancels do not take it** (`gamification.rs:879`, `bot_wallet.rs:1218,1310,1985`, `bots.rs:2986`, `repo_orders.rs:205-215`). | Commit can't be made binding without new lock discipline (§9.1). |
| F12 | **Pausing a bot strands its positions**, because close needs a live task. The durable sell-only mechanism is `bot_exit_only` plus `drain_bot`. The arena first **transitions the bot to Active in the DB**, then Spawn+Close, **re-dispatched every tick** because closes expire across st-botd restarts, with two-tick convergence (`arena_rollover.rs:428-445,865-887`, `st-botd/src/control.rs:386-417`). | Wind-down copies the arena driver exactly. |
| F13 | **Archiving a bot sweeps immediately.** SOL goes to 0 and the wallet is retired (`bots.rs:3260-3271`, `bot_wallet.rs:1373-1383`). Sweep cashback recovery is **SOL-only**. The retired state rejects further sweeps. `build_close_account_ix` is private to st-engine. | The token, rent and cashback legs must run **before** the SOL sweep, inside one extended sweep. |
| F14 | The write-off route works **only on the agents wallet** (`writeoff.rs:875-890,1047-1075`) and refuses only bots with a confirmed `migrate` row. Prod has **197 live own-wallet bots with no such row**, for which it books the loss while the tokens stay put, or burns the agents wallet's tokens. | It's a live bug (§21). Deletion needs an own-wallet write-off. |
| F15 | Balance caches are stale-on-error. The fail-closed reads are `get_balance`, `get_multiple_accounts_with_lamports` and `get_token_accounts` (both token programs). | The preflight uses fail-closed reads only. |
| F16 | The referral walk checks exclusion on the **trader only**. Skipped levels are **consumed** (pinned by tests). 11 gamification writers UPSERT. | Exclude as an earner by seeding `credited`; guard every writer. |
| F17 | `username` **is** the referral code, resolved at signup. Renames free a handle instantly today. | Retire deleted handles permanently. |
| F18 | st-api runs 2-3 replicas. The leader is non-fenced and its renew isn't CAS. `supervise()` never restarts a task. Shutdown doesn't drain background tasks. | Correctness comes from a Postgres lease. Every step is idempotent and resumable. |
| F19 | Prod PG: `statement_timeout` 120s, `lock_timeout` 0, Micro tier, PgBouncer transaction pooling. The migration runner uses `lock_timeout 60s` in a single transaction. One user has **7.58M** `tracked_wallet_trades` rows. | Batched, throttled purge, each batch its own transaction. FK and column migrations must not queue behind `users` locks. |
| F20 | Mobile (unshipped) already calls `DELETE /me`, which 404s. iOS offers Sign in with Apple via Privy; the web does not. Mobile has no key export, and its AsyncStorage survives sign-out. | Keep `DELETE /me`. SIWA and mobile gaps are in scope. |
| F21 | `docs.trenchers.ai/delete-account` claims the keys are "destroyed" (false), the wallets are "non-custodial" (false for bot wallets) and there is "no trade history" (false). The developer entity "TRENCHERS INC." is unverified. The privacy policy is a placeholder the app never links. | Public copy is rewritten from §16.2. Entity confirmation is a P0 gate. |
| F22 | External stores with no delete path include: public all-time leaderboards; public share posters; PostHog (with unmasked replays); Mixpanel; Chatwoot; the st-support DB; the ops DB; waitlist-v3; mailboxes; Phoenix; ClickHouse `wt.user_*`; App Insights (pending PRs). Server-side `analytics.rs` captures would **re-create** a deleted analytics person. The ops desk sync would re-create a deleted desk contact. | External erasure is an ordered task ledger with a resurrection re-run (§12). |
| F23 | The Privy access and refresh tokens sit in **localStorage** next to our JWT (`FE:legacy-session-bridge.ts:39-50`). | "Live Privy token" proves a session, not the person. Real step-up is an out-of-band code. |

---

## 3. Core decisions

**D1. Tombstone + erase.** Keep `users.id` as an identity-free tombstone. Erase personal data table by table
(§11). Keep money and audit rows only under a named retention class with a published period (§11.2).
- Rejected: hard delete (F1-F4).
- Rejected: deactivation (Play and Apple both reject it).
- Rejected: keeping product state (no basis).

**D2. Delete the Privy user. It is the gated money step.**
- It runs after the binding per-wallet funds check (S2) and after every platform sweep, with the wallet
  registries and signing material still intact until it succeeds.
- Retired-DID and retired-wallet digests make a return of the old DID or wallet impossible forever,
  instead of relying on NULLs.
- Rejected: keeping Privy and unlinking methods (you can't unlink the last method, and old wallets would
  leak into the new account).
- Rejected: the Privy denylist (blocks R4).

**D3. Quiesce before commit.**
- **Commit requires a quiet account.** Bots are archived with wallets retired and at or below dust.
  Engine tasks are gone from `botd:status` for at least one confirm window. There are no journaled
  in-flight rows. The commit re-check is binding because every money writer takes the per-user lock (D4).
- After commit, the job **asserts** quiet (and remediates) rather than hoping for it.
- There is **no post-commit grace period**.
- Rejected: rev 1's "sweep after commit, hold, auto-release after 7 days". It forfeited money nobody
  acknowledged (R1-B1, R2-M4).

**D4. One lock that every money writer honours.**
- Commit takes `pg_advisory_xact_lock(user_advisory_lock_key(user))` **exclusively**.
- Every money or bot-state writer takes the same key **shared** (`pg_advisory_xact_lock_shared`) in its
  own transaction and refuses when `account_state NOT IN ('active','closing')`. Writers include claim
  insert, funding and withdraw intents, bot transitions, order claim and trigger, order cancel, sweeps,
  and wind-down steps.
- Commit also sets `live_trading_enabled=false`.
- Rejected: a plain `SELECT account_state` in writers. READ COMMITTED doesn't block on the commit's
  row lock (R1-B2).

**D5. The platform does the hard money work, and moves value only to where the user says.**
- Wind-down covers every wallet the platform can sign for:
  - bot wallets, in every state;
  - delegated managed wallets;
  - the imported singleton;
  - the legacy agents wallet.
- What it does, per wallet: drains positions (sell only with consent), claims cashback, moves tokens
  **in kind**, closes empty accounts, and sweeps SOL. All of it goes into the main wallet, and then, in
  "send everything" mode, to the **user-nominated destination**.
- Destinations:
  - the linked external wallet (`funding_wallet_address`, already on the withdraw allow-list); or
  - a pasted address confirmed by an emailed code.
- Rejected: forced market-selling (illiquid tokens loop forever, R2-B2).
- Rejected: rev 1's "never send main funds anywhere" (it made one-visit deletion impossible).

**D6. Every blocker is bounded (R6).**
- `wait` and `auto` items have an age-out.
- "Provably unmovable" value can be acknowledged even in platform wallets. That covers frozen,
  non-transferable, zero-route and consented value.
- Anything else stuck becomes **`escalated`**: an ops ticket with a due date. The user may then commit in
  **assisted mode**, where the job keeps registries and signing material and holds the Privy delete until
  ops resolves it.
- The legal ceiling (30 days, extendable by 2 months with notice) is tracked visibly.

**D7. The login gate is first.**
- In `/auth/privy` and `/auth/refresh`, the gate runs immediately after the Privy token verifies and
  yields a DID, **before** `fetch_identity`, the allow-list and any write.
- It looks up the DID against tombstones and `retired_identifiers`. A match returns **410
  `account_deleted`**.
- The FE responds with a real Privy `logout()` and never re-exchanges.

**D8. Revocation via `users` state plus a WS upgrade check. The live WS kick is deferred.**
- Zero-cost HTTP and st-ai revocation (F5).
- One Redis GET at WS upgrade, with TTL derived from `JWT_EXPIRY_HOURS`.
- Bots are stopped before commit, so a stale socket has almost nothing private left to stream. The live
  kick channel (new pub/sub consumer; OOM history) moves to P4.

**D9. Step-up is honest.**
- Commit requires:
  1. the typed word;
  2. a server-minted single-use token bound to the preflight digest;
  3. **an emailed 6-digit code** to the account email (reusing Resend), for the roughly 85% of accounts
     that have an email;
  4. otherwise, an **interactive Privy re-login** inside the flow.
- Any unexpired Privy access token with `sub == DID` proves only a live session. It still helps (a JWT
  leaked without the browser can't delete), but it is not step-up (R1-M1, R2-M5).
- Stated scope: in-page XSS on an email-less account is not fully covered. That is disclosed.

**D10. Referrals use B1. Usernames are retired forever.**
- Keep every referral edge. A deleted account's slot is *consumed*.
- Retire the username digest permanently.
- Rejected: severing (hurts the upline, breaks invariant 2).
- Rejected: shifting levels (sock-puppet promotion).
- Rejected: freeing handles (referral-link hijack).

**D11. The data register is code, and schema drift fails CI (§11).**

**D12. Retention is a set of classes with published periods, not "until counsel rules" (§11.2).**
Launch is gated on counsel choosing the periods. The classes and mechanics ship from day 1.

**D13. A legal hold exists.**
- An ops-set, reasoned, audited `legal_hold` (fraud investigation, dispute, law-enforcement or FIU
  request) blocks commit.
- The user sees a neutral message and the SLA. The hold is never kept longer than the law allows
  without telling the user.

**D14. No irreversible action is reachable from an AI agent.**
- The ops MCP gets **read-only** deletion tools.
- Ops-initiated deletion requires a two-person confirmation in the ops UI. Support transcripts are
  untrusted input to agents (prompt injection).

---

## 4. Lifecycle state machine

`users.account_state` is the single source of truth that every gate reads.
`account_deletions.state` tracks the request.

```mermaid
stateDiagram-v2
    [*] --> active
    active --> closing: POST /me/deletion\n(self-serve: freeze only · send-everything: freeze + authorise auto-commit)
    closing --> active: DELETE /me/deletion (cancel)\ndrained bots → Paused; exit-only kept until user restarts
    active --> deleting: DELETE /me — fast path (already quiet)
    closing --> deleting: DELETE /me, or auto-commit when checklist clears
    closing --> deleting: assisted commit (escalated items handed to ops)
    deleting --> deleted: all erasure tasks done + Privy confirmed
    deleted --> [*]
    note right of closing
      Never silently auto-cancelled.
      Banner + email: "deletion in progress".
      Sells/archival already done are not undone.
    end note
    note right of deleting
      IRREVERSIBLE. Sessions revoked; login → 410.
      Personal data erased; ledgers per retention class.
    end note
```

| `account_state` | Login / refresh | HTTP writes | Earns rewards | Seen by others |
|---|---|---|---|---|
| `active` | yes | all | yes | yes |
| `closing` | yes | **deny-list** blocks exposure-opening routes (§9.2); sells, withdraws, claims, cancels and deletion routes still work | yes | yes |
| `deleting` | **410 `account_deleted`** (checked first) | none (401) | **no** (excluded as earner) | "Deleted account", aggregated |
| `deleted` | 410 for the old DID forever (retired digest); a new DID becomes a new user | none | no | aggregated |

---

## 5. End-to-end flow

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant FE as FE / mobile
    participant API as st-api
    participant PG as Postgres
    participant BOTD as st-botd
    participant J as Deletion job (leased)
    participant PV as Privy
    participant X as External stores

    U->>FE: Settings → Account → Delete account
    FE->>API: GET /me/deletion
    API->>PV: list wallets owned by DID (diff vs DB)
    API->>API: fail-closed per-wallet, per-mint reads + cashback (SOL+USDC)
    API-->>FE: checklist {items[], mode_options, can_commit, digest}
    opt export first
        U->>FE: download trade history (CSV / Schedule VDA) + profile JSON
    end
    alt already quiet (≈95%)
        Note over U,FE: skip to confirmation
    else something to wind down
        U->>FE: choose "Send everything to my wallet and delete" (destination + consents) or self-serve
        FE->>API: POST /me/deletion {mode, destination?, consents, code?}
        API->>PG: account_state=closing (shared-lock writers now refuse exposure)
        J->>BOTD: exit-only → Active+Spawn+Close (re-dispatched each tick) → flat
        J->>J: per bot wallet: cashback (SOL+USDC) → tokens in kind → close ATAs → SOL sweep → retire
        J->>J: consolidate managed/imported/agents → main → destination (send-everything mode)
        Note over J: items past age-out → escalated → ops ticket (due date)
    end
    U->>FE: acknowledge (≤3 grouped lines), type DELETE, enter emailed code
    FE->>API: DELETE /me {confirmation_token, email_code | privy_reauth, idempotency_key}
    API->>PG: EXCLUSIVE user lock → re-check quiet + in-flight → deleting, live_trading=false,<br/>identity scrub, retire username, manifest, receipt
    API-->>FE: 202 {receipt, status_url, sla}
    FE->>FE: signOut() w/ Privy logout-pending; clear device (default on)
    J->>J: S1 assert quiet (remediate) → S2 per-wallet/per-mint funds check
    J->>PG: S3 batched purge of personal data (registries + signer material kept)
    J->>X: S4 external tasks (leaderboards, blobs, Chatwoot, st-support, ops, waitlist, …)
    J->>PV: S5 (after S2 clean) DELETE /v1/users/{did} → retire DID + wallet digests → erase registries
    J->>X: S6 resurrection sweep + analytics deletion (last, after emitters stop)
    J-->>U: completion email (if email) + status page shows "complete"
```

---

## 6. API contract

The commit is `DELETE /me`, which mobile already calls (`trenchers-mobile src/lib/api-account.ts:273`).

| Route | Auth | Purpose |
|---|---|---|
| `GET /me/deletion` | JWT | Preflight and status. Read-only, cached 15s per user, rate group `account_deletion_read` (60/h). |
| `POST /me/deletion/code` | JWT | Email a 6-digit code to the account email. 10 min, 5 attempts, and at most 3 codes per hour. |
| `POST /me/deletion` | JWT + code (send-everything mode) | Start wind-down → `closing`. Body: `{mode: "self_serve" \| "send_everything", destination?: {kind:"funding_wallet" \| "address", address?}, consents: {sell_bot_positions, burn_unroutable_dust, auto_commit}, email_code?, idempotency_key}`. For `send_everything` with `auto_commit`, this authorisation *is* the typed confirmation and step-up; the job commits when clean. |
| `DELETE /me/deletion` | JWT | Cancel (only from `closing`). |
| `POST /me/deletion/confirmation` | JWT | Mint the commit token. Body `{typed, acknowledged: {digest, groups[]}}`. The typed word is `DELETE`, trimmed and case-insensitive; each locale's translated word is also accepted. The token lives in Redis for 5 min, at most 3 live, and **fails closed**. |
| `DELETE /me` | JWT + token + code/re-auth | **Commit.** 202 `{receipt, status_url, sla_days}`. 409 `{code, items[]}` if not committable. 403 for an ops view-as (`ro`) token. 423 `legal_hold`. |
| `GET /deletion-status/{receipt}` | **none** (receipt is a 128-bit random token) | Public status page: `received / erasing / complete`, with dates. No PII. Serves Apple's "confirm completion" for users without email, and after sign-out. |
| `POST /admin/users/{id}/deletion` | ops token + `x-ops-actor` + **second approver** | Ops-assisted deletion (off-app requests, escalations). Same state machine and gates. Daily cap. Requires a verification record (§17.3). Forfeits above dust are refused; the user is routed to self-serve. |
| `POST /admin/users/{id}/legal-hold` | ops token + reason | Set or clear a legal hold (audited). |
| `GET /admin/deletions` | ops token | Queue with SLA countdowns, task status, holds and escalations. No PII. The only deletion tools the MCP exposes are read-only. |

**Checklist item shape** (used by GET and by 409):

```json
{
  "code": "BOT_WALLET_TOKENS",
  "kind": "block | wait | auto | ack | escalated | info",
  "scope": { "wallet": "…", "role": "main|agents|imported|managed|bot|session|unknown", "bot_id": "…", "mint": "…" },
  "lamports": 123456,
  "tokens": [{ "mint": "…", "amount_raw": "…", "decimals": 6, "priced": true, "usd_estimate": "…" }],
  "resolution": ["wind_down","withdraw","sell","export_key","send_to_destination","claim","redelegate","wait","acknowledge","support"],
  "age_out_at": "2026-09-12T14:00:00Z",
  "link": "/ai-agent/bots/<id>/dashboard",
  "message_key": "settings.deletion.item.botWalletTokens"
}
```

- Items carry machine codes only.
- `can_commit` is true when there are no `block`, `wait` or `auto` items, every `ack` group is
  acknowledged, and there is no legal hold.
- `escalated` items allow an **assisted** commit (D6).

---

## 7. Schema changes

Migrations are forward-only. **Each constraint or large change goes in its own file, with `SET LOCAL
lock_timeout = '2s'` inside it**, so a blocked migration retries on the next boot instead of stalling every
`users` reader for 60s (R1-M7).

```sql
-- 1. Lifecycle columns on users. Constant defaults → metadata-only, no rewrite.
--    NO generated column: a STORED generated column rewrites users under ACCESS EXCLUSIVE.
ALTER TABLE users ADD COLUMN account_state TEXT NOT NULL DEFAULT 'active';
ALTER TABLE users ADD CONSTRAINT users_account_state_chk
  CHECK (account_state IN ('active','closing','deleting','deleted')) NOT VALID;   -- VALIDATE in a later file
ALTER TABLE users ADD COLUMN deletion_requested_at TIMESTAMPTZ,
                  ADD COLUMN deleted_at            TIMESTAMPTZ,
                  ADD COLUMN sessions_valid_after  TIMESTAMPTZ,
                  ADD COLUMN legal_hold            TEXT;   -- reason; non-null blocks commit
-- The rewards predicate lives in ONE repo function: is_system OR account_state IN ('deleting','deleted').

-- 2. The request / job
CREATE TABLE account_deletions (
  id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id            UUID NOT NULL REFERENCES users(id),
  receipt            TEXT NOT NULL UNIQUE,              -- public status token (random 128-bit, base32)
  initiated_by       TEXT NOT NULL CHECK (initiated_by IN ('user','ops')),
  ops_actor          TEXT, ops_approver TEXT, verification JSONB,  -- ops path only (§17.3)
  mode               TEXT NOT NULL CHECK (mode IN ('self_serve','send_everything','assisted')),
  state              TEXT NOT NULL CHECK (state IN ('winding_down','committed','completed','cancelled')),
  step               TEXT, step_cursor JSONB,
  consents           JSONB,                             -- sell_bot_positions, burn_unroutable_dust, auto_commit
  destination        TEXT,                              -- validated pubkey; late-funds destination too
  ack                JSONB,                             -- grouped acknowledgement (retention class c, §11.2)
  preflight_digest   BYTEA,
  manifest           JSONB,                             -- §10.2; NULLed when ALL tasks done, hard cap 30 d
  funds_hold         JSONB,                             -- per (wallet,mint) excess; blocks S5
  requested_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  committed_at TIMESTAMPTZ, privy_deleted_at TIMESTAMPTZ, completed_at TIMESTAMPTZ, cancelled_at TIMESTAMPTZ,
  due_at             TIMESTAMPTZ,                       -- legal ceiling (committed/requested + 30 d)
  lease_owner TEXT, lease_expires_at TIMESTAMPTZ,
  next_attempt_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  failures           INT NOT NULL DEFAULT 0,            -- failures, not ticks
  last_error_code    TEXT,                              -- machine code only; never vendor bodies
  updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX account_deletions_one_open ON account_deletions (user_id)
  WHERE state IN ('winding_down','committed');
CREATE INDEX account_deletions_due ON account_deletions (next_attempt_at)
  WHERE state IN ('winding_down','committed');

-- 3. Per-target task ledger (external effects + escalations)
CREATE TABLE account_deletion_tasks (
  deletion_id  UUID NOT NULL REFERENCES account_deletions(id),
  target       TEXT NOT NULL,     -- see §12; also 'escalation:<item_code>:<scope_hash>'
  executor     TEXT NOT NULL CHECK (executor IN ('auto','manual')),
  status       TEXT NOT NULL CHECK (status IN ('pending','in_flight','done','not_applicable','retrying','manual_pending')),
  external_ref TEXT, attempts INT NOT NULL DEFAULT 0, next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  due_at       TIMESTAMPTZ, last_error_code TEXT, done_at TIMESTAMPTZ,
  PRIMARY KEY (deletion_id, target)
);

-- 4. Permanently retired identifiers: keyed digest, no timestamp (unlinkable to the tombstone)
CREATE TABLE retired_identifiers (
  kind   TEXT NOT NULL CHECK (kind IN ('username','privy_did','wallet')),
  digest BYTEA NOT NULL,          -- HMAC-SHA256(IDENTIFIER_PEPPER, normalized value)
  PRIMARY KEY (kind, digest)
);
```

**5. Ledger FK hardening (CASCADE → RESTRICT).** Recommended, but **decoupled from the deletion critical
path**: this design never deletes `users`.
- Sequence: first make bot delete archive-and-hide (§21-2), then one FK per file (`DROP` + `ADD … NOT
  VALID`, `lock_timeout 2s`), then `VALIDATE` in separate later files. Run in a low-traffic window.
- Update the st-ai test fixtures that delete users or bots (`st-ai/tests/test_db_writes.py:202,559,815`,
  `test_tools_read_db.py:56,283,355,647,721`).

---

## 8. Funds preflight

### 8.1 What it reads

One pure `deletion_snapshot(user)` is shared by GET, the confirmation mint, the commit and job step S2 (the
`retirement_snapshot` discipline).

- **Wallet enumeration from two sources, diffed:**
  1. The DB: `privy_wallets` (main, agents, imported), `managed_wallets`, `bot_wallets` in **every** state,
     live `signer_kind='local'` bots, `session_wallets` and legacy `wallets`.
  2. **Privy:** every wallet owned by the DID. This catches wallets orphaned by past hard deletes (F4).
  - A Privy wallet unknown to the DB, holding value or unreadable, becomes `UNKNOWN_WALLET_FUNDED`.
    Wind-down can sweep it through the same signer; otherwise it escalates.
- **Balances:** only `get_balance` / `get_multiple_accounts_with_lamports` / `get_token_accounts` (both
  programs). **Any error means `BALANCE_UNREADABLE`.**
- **Cashback:** Pump.fun accumulators per wallet, **SOL and USDC**. Unreadable counts as a block.
- **DB state:** live `bot_positions` (including the stale-freeze check: `migration_state=1` with no running
  engine task is stale), `bots.state`, pending and triggered `orders`, `bot_funding` in intent/submitted,
  `rakeback_claims` pending/sent, claimable rakeback and referral, automation flags, `legal_hold`.
- **Redis:** swap-idempotency keys in flight, `swap:intent:open`, and `botd:status.running_bot_ids` ∩ the
  user's bots.
- **Paper is ignored entirely.**
- **Token classification:** `priced` (a route exists and the value exceeds rent plus fees) vs `unpriced`
  (spam, dust, zero-route). Only SOL and priced tokens enter the digest and the S2 comparison, so
  unsolicited spam airdrops can't cause re-consent loops or false holds (R2-m1).

### 8.2 Item codes

| Code | Kind | Condition | Resolution | Age-out |
|---|---|---|---|---|
| `BALANCE_UNREADABLE` | block | Any read failed | retry | 1h → escalated |
| `UNKNOWN_WALLET_FUNDED` | auto | A Privy-owned wallet unknown to the DB holds value | wind-down sweeps it | 2h → escalated |
| `WALLET_NOT_SIGNABLE` | block | Sweep needed but the signer is refused (legacy signer, undelegated or retired bot wallet) | **in-flow re-delegate button**, per wallet, including retired ones | 24h → escalated |
| `LEGAL_HOLD` | block | `users.legal_hold` set | support | never; neutral copy with SLA |
| `FUNDING_IN_FLIGHT` / `ORDER_IN_FLIGHT` / `SWAP_IN_FLIGHT` / `REWARD_CLAIM_IN_FLIGHT` | wait | Journaled or Redis markers | auto-clears | 30 min → escalated (pending claim / stuck triggered order go to an ops runbook) |
| `BOT_RUNNING` / `BOT_OPEN_POSITIONS` | auto | Live bots / live positions | W3 drain (sell, needs consent) **or** W4 in-kind token move (no consent needed) | 2h → escalated |
| `POSITION_FROZEN` | wait | Migration freeze, engine-bounded to 30 min | wait; stale mirror is treated as not frozen | 1h → escalated |
| `BOT_WALLET_FUNDED` / `BOT_WALLET_TOKENS` / `RETIRED_WALLET_FUNDED` / `CASHBACK_CLAIMABLE` | auto | Value in any platform-signable bot wallet | W4 extended sweep | 2h → escalated |
| `WALLETS_CONSOLIDATABLE` | auto | Value in delegated managed / imported / agents wallets | W5 consolidate → main | 2h → escalated |
| `ORDERS_PENDING` / `AUTOMATION_ENABLED` | auto | Live pending orders; sniper, copy or tuner enabled | W2 | — |
| `REWARDS_CLAIMABLE` | auto | ≥ `min_claim_sol` and payouts on | W6 claim → main | — |
| `MAIN_WALLET_BALANCE` | ack | Main SOL or priced tokens > dust | withdraw · sell · **export key** · send to destination · forfeit | — |
| `USER_HELD_WALLET_BALANCE` | ack | Undelegated imported wallet (user holds the key) or session wallet | withdraw · (user still holds the key) · forfeit | — |
| `REWARDS_BELOW_MINIMUM` | ack | Claimable below minimum or payouts off | forfeit (booked to the treasury "forfeited" line) | — |
| `UNMOVABLE_VALUE` | ack | Provably unmovable: frozen or non-transferable Token-2022, zero-route and consented, or dust under the fee | forfeit, **allowed even in platform wallets** | — |
| `LATE_FUNDS_NOTICE` | info | Always | "Funds sent to these addresses after deletion go to your destination, or are held for 30 days and then lost" | — |

### 8.3 Acknowledgement

- There are **at most three grouped checkboxes**:
  1. SOL total;
  2. priced tokens total;
  3. "everything else listed (dust, spam, below-minimum rewards)".

  There is never one checkbox per token.
- **Exported key is not the same as forfeit.** Offer `export_key` **only for the main wallet**, the only
  wallet exportable in the UI (F10). It is recorded as the attestation "I exported my key and keep
  control".
- **No acknowledgement is offered for platform-signable value** except `UNMOVABLE_VALUE`. That value must be
  moved.
- **Re-consent tolerance.** Inbound-only changes (rewards accruing from a downline, dust, spam) don't
  re-trigger consent. The acknowledgement covers "rewards accrued through completion". Only a *decrease*
  of something the user said they'd keep, or a new *priced* holding, forces re-confirmation (R1-m9).

---

## 9. Freeze and wind-down

### 9.1 Lock discipline (makes commit binding; R1-B2)

- **Commit:** `SET LOCAL lock_timeout='5s'` **first**, then `pg_advisory_xact_lock(key)`, exclusive
  (R1-m1).
- **Every money or bot-state writer takes `pg_advisory_xact_lock_shared(key)` in its own transaction**, then
  reads `account_state`, and refuses a state that isn't `active`/`closing` (or refuses an exposure-opening
  action in `closing`). The writers are:
  - rakeback claim insert;
  - `bot_funding` insert_intent (fund, withdraw, sweep, migrate);
  - bot transitions (start, resume, allocate);
  - order create, claim and trigger (`try_claim_triggered` gains the check);
  - order cancel;
  - the job's own wind-down steps.

  Shared locks don't contend with each other, so normal traffic is unaffected. The one exclusive taker,
  commit, is rare.
- The commit also fences the job row: `FOR UPDATE` on `account_deletions`, refusing while a wind-down step
  lease is live on another replica.

### 9.2 The freeze (`closing`)

- **Deny-list, not allow-list** (R1-M10). In `closing`, the following are refused:
  - buy-side swaps (checked in the swap handler, where the body is parsed: input SOL/USDC → non-SOL/USDC
    output);
  - order create;
  - bot create / start / resume / allocate;
  - sniper and copy-trade enable;
  - wallet import and create.

  Everything else keeps working: previews, prepare/complete sells, swaps into SOL/USDC,
  `/solana/rpc`, order cancel, bot pause, re-delegation, withdraws and claims.
- **Honest scope.** User-signed main-wallet transactions can be broadcast straight to keyless rails
  (Helius Sender, Jito) without our API, so they **cannot be frozen**. That is the user's own money. The
  preflight and S2 re-read whatever results.
- **Bots:** `mark_exit_only` on every live bot (durable, fails closed, sells unaffected). **Never pause**
  (F12).
- `sniper_configs.enabled=false`, `copy_targets.enabled=false`, `bot_tuners.paused_at=now()`. Also
  publish `user:control purge_user` so per-replica copytrade, tracker and order registries drop the user
  (R1-m14).
- `live_trading_enabled` is **not** touched in `closing`: the drain respawn needs it. Commit sets it false
  (D4).

### 9.3 Wind-down steps

The job row is in state `winding_down`. Each step is idempotent, journaled, and under the shared lock.

| Step | Action | Notes |
|---|---|---|
| W1 | Freeze (§9.2) | — |
| W2 | Cancel pending orders; disable automation | — |
| W3 | **Drain, arena-style** (F12): transition bot → Active in DB → Spawn+Close for the open mints, **re-dispatched every tick**; accept "flat" only after two ticks with every exit-only mark already standing | Only with `sell_bot_positions`. Timeout → fall back to W4 in-kind |
| W4 | **Extended sweep, per bot wallet**, bot Paused (not Archived; F13). Order: (a) claim cashback SOL+USDC; (b) **token leg**: priced tokens → transfer in kind to main's ATA (same program; ATA rent paid by the bot wallet); unpriced → burn + close if `burn_unroutable_dust`, else `UNMOVABLE_VALUE`; (c) **rent leg**: close empty accounts; (d) **SOL sweep last** → retire | If the bot wallet can't pay fees, top up from main via a journaled `fund` hop. Positions moved in kind are booked as a synthetic "transferred" leg (no P&L sale). Needs `build_close_account_ix` exposed from st-engine. Retired wallets with value re-enter via a deletion-only admission (re-verify delegation as restore does) |
| W4′ | **Own-wallet write-off** for dead positions: probe and burn against `bot_wallets.address`, fee payer = bot wallet, journaled | Replaces the agents-only route (F14) |
| W5 | **Consolidate** delegated managed / imported / agents wallets → main (SOL + priced tokens) | Server-signed, as the delegated managed path already does |
| W6 | Claim rakeback + referral (≥ min) and remaining cashback | — |
| W7 | Send-everything mode: **main → destination** (SOL + priced tokens), then auto-commit if `auto_commit` | Destination validated (§18) |

**Progress and notifications.**
- A persistent in-app banner: "Deletion in progress · buying disabled · Cancel".
- Checklist progress with an ETA.
- An email when ready or committed, where an email exists.
- **No silent auto-cancel.** An idle self-serve `closing` sends reminders at 7 and 21 days. At 28 days it
  either auto-commits (if the user authorised auto-commit) or sends a final notice, then escalates to
  support. The request is an erasure request and is treated as one.

**Cancel.**
- Every Active drained bot moves to **Paused**. Exit-only marks are **kept**, and the user restarts bots
  explicitly (R1-M4).
- `live_trading_enabled` is untouched in `closing`, so there's nothing to restore.
- Sells and sweeps already done are not undone. The copy says so.

---

## 10. Commit and the deletion job

### 10.1 The commit (`DELETE /me` or auto-commit)

1. Verify the email code (or the interactive Privy re-auth). Redeem the confirmation token (`GETDEL`).
   Check the idempotency key. Refuse `ro` tokens, `is_system` users and `legal_hold`.
2. Take a fresh `deletion_snapshot`, outside the lock. It must be committable, or assisted-committable
   with escalated items. The digest and the grouped acknowledgement must still cover it (§8.3).
3. `BEGIN; SET LOCAL lock_timeout='5s'; pg_advisory_xact_lock(key);` Then:
   - Re-read the DB-side quiet conditions inside the lock: no active or respawned bots, every bot wallet
     retired (or escalated), no funding intents, triggered orders or pending/sent claims.
   - `UPDATE users SET account_state='deleting', deleted_at=now(), sessions_valid_after=now(),
     live_trading_enabled=false`.
   - **Identity scrub:**
     - `email`, `username`, `display_name`, `x_user_id`, `x_username`, `x_verified_at`,
       `funding_wallet_address` and `privy_did` → NULL;
     - `wallet_address` → `'deleted:'||id` (precedent: `'arena-house'`);
     - rank, paper and settings columns → defaults;
     - `privy_user_id` **stays** until S5.
   - `INSERT retired_identifiers ('username', digest)`.
   - `tier_claim_grants`: `email → HMAC digest`, `claimed_by_user_id → NULL`. The spent latch keeps
     working on the digest (R2-M1).
   - Delete `login_whitelist` rows for the email and funding wallet **only if no other active user
     references the value** (R2-m3).
   - Build the manifest (§10.2), write the job row as `committed` with `receipt` and `due_at`, and seed the
     tasks.
   - Archive paper bots. Expire the user's `watching` share rows (stops the share-reward watcher).
   - `COMMIT`.
4. After commit, best effort (the job repeats these idempotently):
   - `SET auth:revoked:{uid}` with TTL = `JWT_EXPIRY_HOURS` + 1h;
   - `PUBLISH user:control purge_user`;
   - `wallets:control remove` for tracked wallets that no other user tracks.

   Send a **"deletion started" email** (where an email exists: a takeover signal and the duration notice).
5. Return `202 {receipt, status_url, sla_days: 30}`.

### 10.2 Erasure manifest

The ids that later steps need. The manifest is held until **all** tasks are done, with a **hard 30-day cap**
(R2-M8, R1-m4).

```json
{ "privy_did": "did:privy:…", "linked_account_types": ["email","google_oauth","apple_oauth","twitter_oauth"],
  "wallets": [{"address":"…","role":"main"}, …],        // S2 check + retired-wallet digests
  "share_ids": ["…"], "chatwoot_identifier": "<uuid>", "email": "…", "username": "…", "x_username": "…",
  "waitlist_email": "…"                                   // for manual tasks (mailbox, Linear/Slack redaction)
}
```

- Ops-path requests: the user's acknowledgement text and a **hash** of the verification thread are copied
  into `ack` **before** the Chatwoot task deletes the conversation (R2-M8).

### 10.3 Job steps

The runner is a leader-gated tick in st-api. It claims one row with a single-statement lease:

```sql
UPDATE account_deletions SET lease_owner=$me, lease_expires_at=now()+'5 min'
WHERE id = (SELECT id FROM account_deletions
            WHERE state IN ('winding_down','committed') AND next_attempt_at <= now()
              AND (lease_expires_at IS NULL OR lease_expires_at < now())
            ORDER BY next_attempt_at FOR UPDATE SKIP LOCKED LIMIT 1)
RETURNING *;
```

- A heartbeat renews `WHERE lease_owner=$me`.
- Every transition is guarded on `(step, lease_owner)`.
- The lease is **released at the end of the tick**.
- `failures` counts failures, not ticks.

| Step | What | Gate |
|---|---|---|
| S1 assert quiet | `botd:status` (fresh) has none of the user's bots; no journaled or Redis in-flight markers. If not quiet, **remediate** (exit-only, stop, re-dispatch W3/W4) and alert. Never just wait | Normally a no-op, because commit required quiet |
| S2 funds check | Fresh reads **per (wallet, mint), raw amounts**, over the manifest wallets + Privy-owned wallets + bot wallets in every state + cashback SOL/USDC. Pass: every SOL and priced amount ≤ its acknowledged figure (or the user kept control via exported main). Otherwise, excess on a platform-signable wallet → sweep to the destination (or main) and re-check; excess on main with a destination → send it there; **anything else → `funds_hold`** (per wallet and mint) | Hold: **never auto-released**. Ops is notified; the user is emailed if possible; registries and signing material are kept; S5 is blocked. At `due_at` the hold is escalated with a documented decision. Late funds without a destination are forfeited **only** under the disclosure the user accepted at commit (`LATE_FUNDS_NOTICE`) |
| S3 personal-data purge | Walk the register (§11), dependency-ordered. **Each batch is its own transaction** (`BEGIN; SET LOCAL statement_timeout='30s'; DELETE … WHERE ctid = ANY(ARRAY(SELECT ctid … LIMIT 5000)); COMMIT`), with a cursor in `step_cursor`. **Throttled**: sleep between batches, backing off on replica lag and IO | **Wallet registries and bot signer material are NOT touched here**. Heavy users (millions of rows) may take hours; the SLA allows it |
| S4 external tasks | Fan out `account_deletion_tasks` (§12) using intent semantics. A 404 counts as done only after a confirming GET | The analytics tasks wait until S6 |
| S5 Privy | After S2 passes and no hold exists: `DELETE /v1/users/{did}` (204, or 404 confirmed by GET, counts as done; 429/5xx retry with backoff and jitter). Then `INSERT retired_identifiers` for `privy_did` and **every old wallet address**. Then erase `privy_wallets`, `managed_wallets`, `session_wallets` and `wallets`, scrub bot signer material, and set `privy_user_id=NULL` | The only step that can destroy funds, and it is gated |
| S6 resurrection sweep | ≥10 min after S3/S5: re-run every Erase entry (should delete 0 rows; anything more increments `account_deletion_resurrected_rows_total{table}`); second leaderboard ZREM; delete pending `login_whitelist` access requests for the manifest email; **then** run the PostHog and Mixpanel deletions (emitters have stopped) | Catches in-flight writers |
| S7 complete | When every task is `done` or `not_applicable`, Privy is done and no hold exists: `users.account_state='deleted'`, `completed_at`; send the completion email; the status page shows "complete"; **null the manifest**, `ack` → retention class (c), clear `last_error_code` | "Complete" means our systems are erased and every processor has been instructed. Vendor confirmations (Mixpanel ≤30 d) are tracked separately and don't hold the email |

**SLA.** The target for automatic steps is 1 hour, and hours for very heavy users. The legal ceiling is
`due_at` (30 days).
- **Nothing pages.**
- A deletion-queue page in trenchers-ops shows SLA countdowns.
- A daily digest goes to the infra Slack channel (not affected by the app-tier mute).
- Linear issues with due dates cover holds and escalations.
- Escalation starts at day 20 (§17).

---

## 11. Data register

### 11.1 Postgres

The register is code: `st-db::account_erasure::REGISTER`, listing `(table, predicate, action,
retention_class, why)`.
- A drift `sqlx::test` (named in `ci.yml` and in gate-check, or it never runs) fails on any unclassified
  column that references a user or a bot.
- Ordering: `tuner_runs` goes before `ai_interactions` (NO ACTION FK). Bots are never deleted.

| Group | Tables | Action |
|---|---|---|
| Identity | `users` | **Tombstone** at commit (§10.1) |
| AI corpus (highest sensitivity) | `user_ai_memory`, `ai_interactions`, `ai_sessions`, `ai_conversations`, `ai_idempotency_keys`, `tuner_runs` | **Erase** (Q-D11 if AI usage is ever billed) |
| Product state | `user_settings`, `user_feature_flags`, `watchlist`, `alerts`, `tracked_wallets`→`tracked_wallet_trades` (throttled), `tracker_groups`, `x_subscriptions`, `copy_targets`, `sniper_configs`, `portfolio_snapshots`, `user_positions`, the user's `wallet_token_*` / `wallet_deposit_cursor` | **Erase** |
| Orders | `orders`, `order_events`, `dca_leg_settlements` | **Erase** (quiet guaranteed) |
| Bot telemetry | `bot_notifications`, `bot_gate_stats`, `bot_sell_claims`, `bot_trade_failures`, `bot_config_history`, `bot_tuners`, `bot_positions` (must be empty/paper), `bot_exit_only`, `bot_points`, `bot_sweeps` | **Erase** |
| Gamification | `user_points`, `user_volume_daily`, `user_quest_awards`, `user_shares` (the blob keys come from the manifest) | **Erase** (after the writer guards, §14) |
| Wallet registries | `privy_wallets`, `managed_wallets`, `session_wallets`, `wallets` | **Erase in S5**, after Privy. Needed for sweeps until then. Retaining them would make a re-import 500 |
| Bots | `bots` | **Scrub**: `state='archived'`, `name='deleted'`, config → **a valid minimal `BotConfig`** (not `'{}'`, which fails to deserialize, R1-m3), signer material NULL (in S5) |
| Referral graph | `referrals` (D's row and the downline's `referred_by=D`) | **Keep** (B1, §14) |
| Tier grants | `tier_claim_grants` claimed by D | **Pseudonymise** at commit: email → digest, `claimed_by_user_id` → NULL |
| Access | `login_whitelist` rows for the email/wallet not shared with other active users; the user's pending access requests | **Erase** (commit + S6) |
| Money / audit | see §11.2 | **Retain** by class |
| Others' / public | `x_handles`, `kol_wallets`, `wallet_balances`, other users' trackers of D's address, `arena_clone_origins` | **Keep** |
| Deletion audit | `account_deletions` (no PII after S7), `retired_identifiers` (digests, no timestamp) | **Keep** |

### 11.2 Retention classes (R2-M2)

The periods are decided before launch (launch gate). Each is published in the privacy policy.

| Class | Tables | Basis | Proposed period (counsel to set) | After the period |
|---|---|---|---|---|
| **(a) other users' money** | `referral_earnings` where D is the **source**; rows behind other users' open claims | Contract / the upline's rights | As long as the earner's balance depends on it, capped at class (b) | Aggregate, never delete on its own (invariant 2) |
| **(b) platform books** | `fee_ledger`, `rakeback_accruals`, `rakeback_claims`, `bot_trades` (revenue columns), `bot_funding`, `bot_withdrawals`, `bot_tx_attempts`, `bot_wallets` | Books of account and treasury reconciliation | e.g. up to 8 years (a statutory books period; counsel confirms) | Aggregate per month, then drop rows |
| **(c) user's own records** | `trades`, `bot_trades` (the user's side, with `rationale` scrubbed), `wallet_deposits` (**including `counterparty`, the external wallet the user deposited from: disclosed**), `trade_audit`, the `ack` on the deletion row | **Only if counsel names a law** (PMLA if a VDA SP: 5 years; DPDP Rule 8(3) logs: 1 year from processing) | 0 (erased in S3) unless a named law applies | Erase |

- **Access restriction** is implemented, not merely claimed:
  - tombstone rows are excluded from `/admin/users`, analytics exports and the ops desk sync;
  - class (b) and (c) reads for tombstones go through a restricted role (P4). This also starts moving the
    app off the `postgres` superuser.
- **Retention sweeper (P4):** enforces the periods, never deletes class (a) rows independently, and deletes
  accruals and claims together.
- The §16.2 user-facing copy is generated from this table.

---

## 12. External stores: erasure tasks

| Target | Data | Mechanism | Exec (MVP → later) |
|---|---|---|---|
| `leaderboard` | UUID + gold on public boards; all-time **never expires** | `SCAN leaderboard:*` → ZREM; again in S6 | auto |
| `redis_misc` | `walletfree/inflight/seq/floor:{uuid}` | DEL | auto |
| `share_blobs` | Public posters with name/@handle; edge-cached 1y | Delete per manifest `share_ids`; purge Vercel `/s/{id}` | manual → auto (needs a delete-scoped managed identity or SAS) |
| `chatwoot` | Contact (identifier = uuid) **and contacts matched by email** (Telegram/Discord); transcripts; attachments | `DELETE /contacts/{id}`; a 422 while the contact is online → retry; the Discord thread (id read first) is deleted | manual → auto (admin token) |
| `st_support` | Profiles, memory + embeddings, sessions, verbatim turns, **precedent cases** | New internal delete route in st-support | manual (SQL runbook) → auto |
| `ops` | `ChatTurn`, `ChatDaySummary`, `ChatDayRollup.watchList`, `ChatIssueOccurrence`, `Desk*`, `PaperSolRequest`, Holmes investigations | Signed `user.deleted` webhook → ops purge, plus a daily reconcile. **Desk sync skips non-active accounts** (otherwise it re-creates them) | auto (small) |
| `waitlist` | waitlist-v3 Postgres (email, referral graph, survey) | Erase by email (small internal route, or runbook) | manual → auto |
| `posthog` | Person props (email, wallet, username), events, **unmasked replays** | `persons/bulk_delete` with events + recordings, **in S6**; `analytics.rs` stops sending captures for non-active users | auto (personal key `person:write` in SOPS) |
| `mixpanel` | Same, without replays | **Drop Mixpanel** (FE and `analytics.rs`) before launch; otherwise GDPR API v3 in S6 | removed |
| `app_insights` | IP, user_id, username (90d), if st#2144 / fe#4730 merge | Set retention ≤30d and drop the user fields before merge, or use the Purge API | pre-merge config |
| `clickhouse` | `wt.user_*` (probably empty) | Confirm empty → `not_applicable`; otherwise lightweight DELETE | n/a pending check |
| `phoenix` | AI traces with prompts and user.id | Confirm the 30d project retention → `not_applicable` (disclosed age-out) | n/a pending check |
| `apple_revoke` | Sign in with Apple tokens | **P0 decision** (§15.2): our own Apple credentials + a captured refresh token → the job calls `appleid.apple.com/auth/revoke` (**auto**), or the TN3194 in-app path (user instructions + credential-state handling). **Never an ops task** (R2-B1) | auto / in-app |
| `mailbox` | support@ handoff previews, off-app deletion requests, desk emails | Workspace retention rule on support labels (e.g. 90d, disclosed); manual search-and-delete with the manifest email | manual |
| `slack_linear` | Support handoffs and auto-filed issues quoting email and chat | Redact Linear bodies (`issueUpdate`); bot-token Slack posts via `chat.delete`; set workspace retention ≤30d on support channels; **stop putting emails into Slack and Linear** | manual |
| Age-out (disclosed) | Loki 7d, Tempo 48h, GlitchTip events 30d, Resend 30d, LLM providers ~30d, Chatwoot backups 30d, Cloudflare, Vercel logs, the `botcmd` stream (~10k entries), Supabase backups (per plan) | none | — |
| Fix before launch | GlitchTip **issues kept forever** (scrub `?wallet=` query strings); **st-support backups** (fix the CronJob **and** add the 30d lifecycle rule); legacy support bot logging emails | config | — |
| Not ours / not erasable | On-chain history; public `pulse.*` market data; the user's own tweets | disclosed | — |

---

## 13. Identity, sessions, re-signup

### 13.1 Gates

All read the same `users` row. They are explicit; there is no global `get_by_id` filter, because ops must
see tombstones.

| Site | Check | Response |
|---|---|---|
| `/auth/privy` and `/auth/refresh`, **right after the Privy token verifies** | DID matches a tombstone (`privy_user_id`) or `retired_identifiers('privy_did')`, **before** `fetch_identity`, the allow-list and `record_request` | **410 `account_deleted`** |
| `verify_privy` branch 2 / branch 3 | the posted wallet ∈ `retired_identifiers('wallet')` | 410 |
| `fetch_identity` Privy 404 | today: 502 | 410 |
| `session_admitted` | `account_state IN ('deleting','deleted')` or `iat < sessions_valid_after` | 401 |
| Closing deny-list | §9.2 | 423 `account_closing` |
| `mint_view_token` | tombstone | 410 |
| `/internal/ai/*` | user not active | 404 |
| st-ai `require_live_session` | `account_state IN ('active','closing')` | 401 |
| `resolve_referrer` | retired digest, or not active | none |
| Username set / availability | retired digest | 409 / unavailable |
| `OptionalAuthUser` | signature only (decoration) | no change (harmless) |

### 13.2 WebSockets

- **MVP:** check `auth:revoked:{sub}` at upgrade, in both `st-ws-server` and st-api `/ws` (one Redis GET
  per connect). A hit downgrades to guest with the `auth_revoked` notice.
- A 60s leader task re-asserts revocations from Postgres, because Redis is non-durable.
- **P4:** add the live kick: a dedicated-connection `user:control` subscriber, plus
  `WsManager::disconnect_user` covering `ro` view sessions.

### 13.3 Frontend loop (web and mobile)

On `410 account_deleted`, or a WS `auth_revoked`:
1. `signOut()` with `logout_pending` set (a real Privy `logout()`).
2. Wipe local user data (web: auth blob, per-user latches, zustand stores; mobile: SecureStore **and**
   AsyncStorage).
3. Show "This account was deleted".
4. **Never** re-exchange.

This loop is what stops F8 on every other tab and device.

### 13.4 Re-signup (R4)

- **Before S5**, the old DID is refused (410). The copy reads: "This account was deleted. You can sign up
  again once deletion completes (usually within an hour)."
- **After S5**, the same login method mints a **new DID and new wallet** at Privy (E2 confirms). Branches 1
  and 2 miss, and the retired digests block the old DID and wallets forever. Branch 3 creates a **new
  `users.id`**.
- **While the allow-list is enforced**, the new user must request access. The copy says so.
- **What the new account does not get back:**
  - the old username (retired);
  - the old referral upline;
  - spent tier grants (digest latch).
- **Accepted risk:** perk and quest re-farming at current scale (Q-D7).

---

## 14. Referrals, gamification, analytics, public surfaces

- **B1 commissions.** After walking the chain, batch-read `SELECT id FROM users WHERE id = ANY($chain) AND
  (is_system OR account_state IN ('deleting','deleted'))` and **seed** `credited` with the result.
  - The level is consumed.
  - The Falcon boost can't leak.
  - The rank read is skipped when `chain[0]` is excluded.
  - New tests: `excluded_direct_referrer_consumes_level_1`, `…_does_not_leak_falcon_boost`,
    `excluded_mid_chain_ancestor_is_skipped`, `excluded_ancestors_never_exceed_ceiling`.
  - The trader guard stays `is_system` only, so D's in-flight fills still pay D's upline.
- **Writer guards** go live before the first deletion. Every `is_system` guard switches to the exclusion
  predicate. The unguarded upserts gain one:
  - `bot_points`
  - `add_volume`
  - the share reward (plus expiring `watching` shares at commit)
  - `ensure_row_with_conn`
  - quest claim
  - rakeback insert

  For excluded users, the rakeback sweep books a **0-rate accrual**, so the anti-join doesn't starve the
  sweep.
- **Analytics.** `analytics.rs` skips non-active users entirely; no `$set`, no capture. The PostHog
  deletion runs in S6, after emitters stop.
- **Upline's referral view.** Deleted referees fold into one line, "Deleted accounts (n)", with aggregated
  totals. There are no per-person rows and no email (R2-m9).
- **Leaderboards:** ZREM in the task and again in S6. **Share cards:** blobs deleted (X's cache is outside
  our control, and that is disclosed).
- **Separately recommended:** a hold period on renames, plus a reserved-name list. Renames already free a
  handle instantly today (the same hijack class).

---

## 15. Frontend and mobile

### 15.1 Web

**Entry points**
- An **Account** group in the Platform Settings dialog, placed last, leading to "Delete account".
- The canonical URL **`/settings/delete-account`**, for Play, support replies and mobile hand-off.
- Hidden under an ops view-as session.
- Add a **privacy-policy link** to the app chrome (the app has none today).

**Flow** (one component; state derived from server reads)
1. **Before you go**
   - What is deleted and what is kept, with periods (§16.2).
   - Timing.
   - "Signing in again creates a new account."
   - "Your username is retired."
   - **Download my trade history (CSV / Schedule VDA)** using the existing `/tax/export/schedule-vda`, plus
     a profile JSON (Art. 20; R2-M14).
   - An open-support-conversation warning.
   - An optional, non-blocking **reason survey**, stored only as aggregates and never linked to the
     tombstone.
2. **Your money**
   - A live checklist, grouped: Bots & bot wallets · Your wallets · Rewards · In progress.
   - Each row shows ✓, action, working, **unknown** or escalated. Unknown blocks.
   - Two buttons:
     - **"Send everything to my wallet and delete"**: pick the linked wallet or paste an address. The
       address is confirmed by an emailed code and shown with its first and last 4 characters to
       re-type. Consent checkboxes, and auto-commit on.
     - **"I'll empty my wallets myself"**: deep links to the withdraw drawer, the distribute panel,
       `/terminal/<mint>` sells, and main-wallet key export.
3. **Confirm**
   - At most three grouped acknowledgements.
   - Type `DELETE` (the locale's word is also accepted).
   - Enter the emailed code (or Privy re-login when there's no email).
   - A danger button.
4. **Done**
   - A receipt screen with a **status link** (the public receipt page).
   - Then `signOut()` and **clear this device**, which is on by default. The `trenchers-session-wallet`
     IndexedDB is never wiped while its balance is above 0.

**Plumbing**
- Global open-stores for the withdraw drawer, export dialog and rewards tab.
- A `danger` button variant, plus `docs/design-system.md`.
- 10 locales (the `check-i18n.mjs` gate).
- A mutation timeout means "pending": poll `GET /me/deletion` while the session lives, otherwise the
  receipt page. Never auto-retry.
- Ships behind the per-user flag `account_deletion`.

### 15.2 Mobile (`trenchers-mobile`)

- Profile → Account → Delete account. Replace the main-wallet-only warning with the shared `GET
  /me/deletion` checklist.
- Hide the `export_key` option (mobile has no key export) or deep-link it to the web.
- Wind-down actions the app lacks deep-link to the web, or use send-everything mode.
- Handle `410` and `auth_revoked` from **remote** deletion (another device). Wipe SecureStore **and**
  AsyncStorage.
- Fix the copy ("signed out immediately … removed").
- Add tappable Privacy, Terms and Support links.
- **Sign in with Apple, decided in P0:**
  - **Option A (recommended):** configure Privy's Apple login with **our own** credentials, capture the
    refresh token via `useOAuthTokens`, store it server-side (encrypted), and the job revokes it
    automatically.
  - **Option B:** the TN3194 manual path, built into the app. Post-deletion instructions (Apple support
    article 102571), `getCredentialState` at launch, and an S2S `consent-revoked` endpoint.
  - Also **register the Resend sending domain with Apple's private email relay**. Otherwise every email to
    `@privaterelay.appleid.com`, including codes and receipts, is dropped.
  - Confirm the X credential revocation behaviour with Privy.

### 15.3 Public explainer and legal pages

- **Rewrite `docs.trenchers.ai/delete-account`** from §16.2, with the verified entity and the exact store
  developer name. Remove the three false claims.
- Off-app path: a support request, then the **verification matrix** (§17.3), then the ops-assisted
  deletion.
- **Rewrite the privacy policy.** It needs:
  - the entity and app name;
  - processors;
  - retention classes with periods;
  - the on-chain disclosure;
  - a contact and grievance route (DPDP Rules 9/14).
- **Store forms (P1 scope):**
  - Play Data safety "Data deletion" answers and the web URL;
  - the App Store privacy "nutrition label".

---

## 16. Compliance mapping

### 16.1 Requirement → design element

| Requirement | Met by |
|---|---|
| In-app path (Play); in-app initiation (Apple) | §15.1 Account group; §15.2 mobile |
| Web resource, all Android login methods | `/settings/delete-account` (email, Google, X and wallet can all sign in on the web) + the off-app path (§17.3) for lost access |
| Not a freeze | `closing` is only a cancellable preparation, never an end state; it is never silently abandoned (§9.3) |
| Retention disclosed | §11.2 classes with periods → §16.2 copy → privacy policy, delete page, flow step 1 |
| Processors | §12 task ledger (Privy, PostHog, Chatwoot, st-support, ops, waitlist, blobs; Mixpanel removed) |
| Support flow for extra steps (Play) | Age-outs → `escalated` → ops ticket with a due date (D6) |
| Apple: duration + completion confirmation | 202 `sla_days`; "started" email; **public receipt status page** (works without email or session); completion email |
| Apple: UGC | Share blobs deleted, username retired, aggregated "Deleted accounts" |
| Apple: Sign in with Apple | P0 decision A/B (§15.2), plus relay domain registration |
| Apple 5.1.1(ix): legal entity | P0 entity gate (§20) |
| GDPR one month / DPDP 90-day grievance | `due_at` tracked; escalation at day 20 |
| GDPR Art. 20 | Export in step 1 |
| EDPB on-chain | The off-chain user↔wallet link is erased (registries in S5, digests unlinkable); ledgers only per class, access-restricted |
| DPDP Rule 8(3) (from ~May 2027) | Class (c) configurable; P4 item: an "erase → restricted vault" option per register entry for Indian scope |

### 16.2 What we tell the user (the privacy policy uses the same source)

| Category | Outcome |
|---|---|
| Email, username, X link, display name, settings, watchlists, trackers, alerts, **AI chats and AI memory**, bot configs, notifications, share cards, points/ranks/leaderboard presence, support conversations, analytics profile and recordings, waitlist entry | **Deleted.** Identity at commit; everything else within 30 days, usually within an hour |
| Platform accounting records (fees, rewards paid, bot money movements) | **Kept for [class (b) period]**, without your name, email or username. Linked only to an internal number and to wallet addresses. Access-restricted |
| Commission records that other users' earnings depend on | Kept while their balances depend on them, within the same period |
| Your own trade, deposit and compliance records | **[Deleted within 30 days / kept for X years because the law requires it]**, as counsel decides |
| On-chain transactions | Public and permanent; not ours to delete |
| Wallets | Removed from Trenchers and archived at our wallet provider. **Anything left in them becomes unreachable** unless you exported your main wallet key or gave us a destination |
| Username | Retired permanently |
| Signing in again | A brand-new, empty account (subject to the access list while it is enforced) |
| Logs and backups | Age out on fixed schedules: logs 2-30 days, error-issue records scrubbed of identifiers, backups per provider (listed) |

---

## 17. Operations

### 17.1 Signals

**Metrics.** No user or bot ids appear as labels.
- `account_deletion_requests_total{mode,initiated_by}`
- `…_commits_total`
- `…_steps_total{step,outcome}`
- `…_tasks_total{target,outcome}`
- `…_escalations_total{code}`
- `…_funds_hold_open`
- `…_resurrected_rows_total{table}`
- `…_oldest_open_seconds`
- leader and tick gauges (seeded at acquisition)

**Delivery**, designed around the app-tier Slack/email mute that has been in place since 08-23 (R2-M12):
- **The deletion queue page** in trenchers-ops: SLA countdowns, escalations, holds, manual tasks.
- **A daily digest** to the infra Slack channel (the `tier != app` route).
- **A Linear issue with a due date** for every hold, escalation and manual task.
- `error!` on step failures (job id only) → GlitchTip.
- **Nothing pages.** Escalation starts at day 20 of 30. A `…Resurrection` > 0 alert opens a Linear issue
  (an unguarded writer).
- The Stuck clock measures automatic steps only, not vendor confirmation windows.

### 17.2 Runbooks
- Funds hold.
- Escalated item, one per code.
- Stuck vendor task.
- Privy outage.
- Pending-claim or triggered-order cleanup.
- Ops-assisted wind-down (MVP).
- Manual erasure tasks.
- Legal hold.
- Minors (a parent's request → verify, delete).
- **Deceased users** (heirs usually want **funds**, not deletion → route to recovery).
- DPDP nominees (2027).
- Update the support KB (`SUPPORT-KNOWLEDGE.md:589-607`, which says no delete option exists).

### 17.3 Off-app requests: verification matrix (R2-M9)

| Login method | Verification |
|---|---|
| Email / Google | A code sent to the account email |
| X | A DM from the linked X account to the official account, containing a support-issued nonce |
| Wallet | A signed message with a nonce, from the login wallet |
| Apple relay | A code sent from the relay-registered domain |
| None of the above possible | Refuse, with an Art. 12(6) explanation, and offer to proceed once identity can be shown |

- Ops-initiated deletion requires `x-ops-actor` plus a **second approver** in the ops UI, a stored
  verification record, and a daily cap.
- It refuses forfeits above dust. The user is sent to self-serve or send-everything mode.
- **The MCP never exposes it.**

---

## 18. Security

- **Step-up (D9).**
  - An emailed code for accounts with an email; an interactive Privy re-login otherwise.
  - A leaked app JWT, or a leaked JWT plus Privy token, can't commit on an email account.
  - Stated gap: in-page XSS on an email-less account.
  - Refused outright: `ro` tokens and `is_system` users.
- **Destination addresses.**
  - Must be a valid pubkey that is **not** any of the user's own or platform addresses.
  - A pasted address is confirmed by an emailed code and a re-type of the first and last 4 characters.
  - Stored on the job and audited.
  - The server-signed transfer to it exists **only** inside the deletion job, under the step-up. That
    is a new capability, deliberately fenced.
  - The linked external wallet (`funding_wallet_address`) is preferred and pre-filled.
- **Rate limits.** `account_deletion_read` (60/h), `account_deletion_code` (3/h) and
  `account_deletion_commit` (5/day). The commit and code paths fail **closed**.
- **Idempotency.** The idempotency key plus the DB mutex (`account_deletions_one_open`).
- **Takeover.** A "deletion started" email goes out at commit, with the receipt. An attacker holding the
  email, the Privy session **and** the app session could already withdraw, so deletion adds little.
- **PII hygiene.**
  - The manifest is capped at 30 days.
  - `last_error_code` holds machine codes only, never vendor bodies.
  - Retired digests carry no timestamp.
  - Logs carry ids only.
- **Privy `user.deleted` webhook.** Not consumed; merge semantics make it dangerous.

---

## 19. Testing

| Layer | Tests |
|---|---|
| Pure | `select_commissions` exclusion; item classification (paper never blocks, unknown blocks, spam excluded from the digest); grouped acknowledgement and re-consent rules; token priced/unpriced classification; destination validation |
| DB (`sqlx::test`, `#[ignore]`, **named in `ci.yml` and gate-check**) | Register drift; commit transaction; **lock race: a claim insert, funding intent, bot start or order trigger concurrent with commit either lands before the commit re-check or refuses after it (never after)**; batched purge resumes from its cursor; invariants 1-6 green after deleting D with seeded referral, rakeback and claims; one-open mutex; lease can't double-claim; 0-rate accrual clears the sweep anti-join; the tier-grant digest latch still blocks a re-claim |
| API (wiremock Privy/PostHog/Chatwoot/Resend) | 410 on `/auth/privy` for a tombstone and a retired DID **with no `login_whitelist` or `record_request` write**; retired wallet refused on branches 2 and 3; 401 on refresh and every protected route; `/internal/ai` 404; view-token refusal; Privy 404 → 410; commit refuses a stale digest, a missing or incorrect code, an `ro` token or a legal hold; closing deny-list |
| Money (staging chain) | Arena-style drain converges across an st-botd restart; extended sweep order (cashback → tokens → rent → SOL) on a wallet holding priced tokens, unpriced tokens, empty ATAs and USDC cashback; top-up hop when the fee payer is empty; own-wallet write-off; consolidation; send-everything to a destination; S2 hold path on an injected late deposit (never auto-released) |
| WS | Revoked sub at upgrade → guest + `auth_revoked` |
| Resurrection | Late bot close leg, share reward, st-ai turn, referral fill and analytics capture after S3 → not recreated, or removed in S6 with the metric incremented |
| FE / mobile | Checklist states including unknown and escalated; confirm gating; 410 → logout-pending with no re-exchange; local wipe (AsyncStorage on mobile); session-wallet guard |
| End to end (staging) | A throwaway user with main, imported and managed wallets, 3 bot wallets (tokens / retired with dust / orphaned by hard delete), positions, orders and rewards → send-everything → commit → verify every store → sign in again with the same Google → a new user id and a new wallet; the old DID gets 410 forever |
| Dry-run | Ops-only `?dry_run=1` returns row counts per register entry and the planned tasks; run on prod accounts before the first real deletion |

---

## 20. Rollout plan

Sizes are rough engineer-weeks, to order the work, not to promise dates.

| Phase | Scope | Size |
|---|---|---|
| **P0 gates and prerequisites** | **Entity + store developer name confirmed** (counsel's first question); **SIWA decision** (A/B) + relay domain; counsel retention periods decided (launch gate); Privy experiments E1-E6; §21 items 1-3 (Supabase exposure, bot delete → archive, own-wallet write-off bug); remove Mixpanel | ~1 + counsel |
| **P1 Store MVP** | Schema (§7.1-7.4); lock discipline (§9.1); login gate first + retired digests + FE/mobile 410 loop; session revocation + WS upgrade check; preflight with Privy wallet enumeration; self-serve commit with emailed code; job S1-S7 with register + drift test; B1 + writer guards + analytics skip; leaderboard + ops + st-support + blob tasks (manual allowed); `escalated` + **ops-assisted wind-down runbook** for anything auto; receipt status page; export in step 1; public page + privacy policy + store forms; web + mobile UI; metrics, queue page, digest | ~3.5 |
| **P2 Wind-down automation** | `closing` + deny-list; arena-style drain; extended sweep (cashback → tokens → rent → SOL) + retired admission + top-up hop; consolidation; send-everything mode + auto-commit + destination | ~2 |
| **P3 External automation** | Chatwoot/st-support/blob/waitlist/PostHog tasks auto; App Insights config; Slack/Linear hygiene | ~1 |
| **P4 Hardening** | WS live kick; RESTRICT FK migrations; retention sweeper + restricted role; rename hold + reserved names; DPDP restricted-vault option | ~2 |

**Launch gate:**
- P0 complete; P1 complete.
- Dry-runs clean on prod.
- 3 internal prod accounts deleted end to end (one with bots via ops-assisted wind-down).
- Counsel sign-off.
- Flag set to everyone.
- iOS is paper-only (`LIVE_TRADING_AVAILABLE = Platform.OS !== 'ios'`), so App Store reviewers only ever
  see the fast path.

---

## 21. Prerequisites and live problems found

| # | Problem | Action |
|---|---|---|
| 1 | **Supabase anon/authenticated have full DML on all 99 public tables, RLS off, PostgREST exposes `public`.** Supabase advisor `rls_disabled_in_public` ×99 (ERROR). | Disable the Data API / unexpose `public` (nothing of ours uses it). **Today.** |
| 2 | `DELETE /bots/{id}` cascades `fee_ledger` and deletes wallet and funding rows. 855 orphaned accruals, ≈0.328 SOL of revenue records lost. | Bot delete → archive-and-hide |
| 3 | **The write-off route acts on the agents wallet for own-wallet bots.** It books a loss while the tokens stay in the bot wallet, and `clear_dust` can burn the agents wallet's tokens of the same mint (197 live bots exposed). | Fix `ensure_agents_ledger_bot` to refuse bots with a `bot_wallets` row that isn't mid-migrate; add an own-wallet write-off |
| 4 | Order cancel vs fill: an unguarded `persist_status`; a `triggered` order can re-execute after restart | Guard the status UPDATE |
| 5 | `pending` rakeback claims have no reconciler | Reconciler or escalation |
| 6 | st-support DB backups failing for 27 days; no lifecycle rule | Fix the CronJob, create the container, add the 30d rule |
| 7 | Renames free handles instantly; no reserved words | Rename hold + reserved list |
| 8 | Privy 404 at login shows as 502 | → 410 (P1) |
| 9 | The public delete page makes false claims; the privacy policy is a placeholder and unlinked; the entity is unverified | P0/P1 |
| 10 | `bot_notifications` never pruned (1.44 GB); PostHog replays unmasked; every st-api log line has the client IP; the legacy support bot logs emails; GlitchTip issues keep `?wallet=` URLs forever | Hygiene tickets |
| 11 | `supervise()` never restarts; the leader renew isn't CAS | Separate fixes (the design doesn't depend on them) |
| 12 | `trade_audit`'s documented REVOKE was never applied; the app connects as `postgres` | Dedicated app role (P4) |
| 13 | Privy session tokens are in localStorage beside our JWT (XSS blast radius, audit H3) | Tracked with H3 / CSP enforcement |

---

## 22. Open decisions, experiments, counsel

### 22.1 Product (recommendation first)

| # | Decision | Recommendation |
|---|---|---|
| Q-D1 | Funds policy | **Hybrid**: platform-signable value must be moved; user-held value is withdrawn, exported, sent or forfeited; unmovable value may be acknowledged; everything is bounded by escalation |
| Q-D2 | Post-commit grace | **None** |
| Q-D3 | Username | **Retire forever** (digest, no timestamp) |
| Q-D4 | Referral edges | **B1** |
| Q-D5 | Positions | **No forced selling.** Default is in-kind token move; selling is an opt-in consent |
| Q-D6 | Mixpanel | **Remove** before launch |
| Q-D7 | Re-signup farming | Accept at current scale |
| Q-D8 | Typed word | `DELETE`, plus the locale's word accepted |
| Q-D9 | Allow-list entry | Erase unless shared with another active account; while the wall is enforced, a returning person requests access |
| Q-D10 | D's in-flight fills pay D's upline | Yes |
| Q-D11 | AI cost history | Erase with the text |
| Q-D12 | Forfeited liabilities | Book to a treasury "forfeited" line |
| Q-D13 | Send-everything destination | Linked wallet pre-filled; pasted address with emailed-code confirmation |
| Q-D14 | Idle `closing` | Reminders at 7 and 21 days; day 28 auto-commit if authorised, else final notice → support; **never silent cancel** |

### 22.2 Staging experiments (P0)

- **E1.** Privy user delete with server-created, user-owned bot wallets plus our signer. Are they
  archived? Still signable? Listed in `GET /v1/wallets` by owner?
- **E2.** The same Google/email after delete: a new DID immediately? Any cooldown?
- **E3.** Does a second device's Privy session die?
- **E4.** Chatwoot delete of an online contact (422), and the async attachment cascade.
- **E5.** PostHog `bulk_delete` with recordings: latency and semantics.
- **E6.** Enumerating the wallets owned by a DID via the Privy API (the query shape for §8.1).

### 22.3 Privy
- Written confirmation of E1-E3 and E6.
- Apple / Google / X token revocation on user delete.
- Our own Apple credentials + `useOAuthTokens` in Expo.

### 22.4 Counsel
- **Q-L1.** Entity, jurisdiction and store developer name (**the P0 gate**); EU exposure and an Art. 27
  representative; California.
- **Q-L2.** Is Trenchers a VDA service provider? Delegated bot signing and per-swap fees are the facts to
  assess. This decides class (c) and whether FIU registration is needed.
- **Q-L3.** Do the tax features create a platform retention duty, and for how long?
- **Q-L4.** The class (b) books period. DPDP Rule 8(3) scope and the grievance officer.
- **Q-L5.** The tier-grant digest latch (anti-abuse); retired-identifier digests (legitimate interest:
  referral-link hijack prevention).

---

## 23. Rejected alternatives (summary)

| Alternative | Why not |
|---|---|
| `DELETE FROM users` + cascades | Blocked for 133 users; destroys revenue and others' money; misses FK-less AI data |
| Deactivate / freeze only | Not deletion under Play or Apple |
| Keep product state, erase identity only | No basis; Play requires deleting associated data |
| Keep Privy user, unlink methods | Can't unlink the last method; old wallets leak into the new account |
| Privy denylist | Blocks re-signup |
| Sweep after commit + hold + auto-release (rev 1) | Forfeits money nobody acknowledged |
| Commit re-check under a lock writers don't take (rev 1) | TOCTOU; post-commit inflows |
| Relying on NULL `privy_user_id` after Privy delete (rev 1) | Re-opens new-account creation on the old DID and wallet |
| Step-up via a fresh Privy token `iat` (rev 1) | Unmeetable (cached 1h token) and doesn't stop XSS |
| Archive first, then token and rent legs (rev 1) | Archive drains SOL to 0 first; the legs can't pay fees |
| Reusing the write-off route | Agents-wallet only |
| Allow-list freeze (rev 1) | Blocks the flows the checklist needs |
| Forced market-sell of positions | Illiquid tokens never flatten; consent |
| Silent 30-day auto-cancel (rev 1) | Ignores an erasure request |
| Ops-worked Apple revocation (rev 1) | TN3194's manual path is user- and app-side |
| Irreversible deletion tool in the MCP | Prompt-injection path from support transcripts |
| Paging on stuck deletions | Wrong tool for a 30-day clock; routes are muted anyway |
| Free usernames / quarantine | Referral-link hijack |
| Shift referral levels | Breaks fixed-level accounting; sock-puppet promotion |

---

## 24. Review log (rev 1 → rev 2)

Every finding from both reviews is dispositioned. "Adopted" means the fix above implements it. Full text is
in `evidence/account-deletion/review/`.

**R1 (money, security, concurrency)**

| ID | Sev | Finding | Disposition |
|---|---|---|---|
| B1 | BLOCKER | S2 → S3 hold → 7-day auto-release forfeits unacknowledged money; S4 erased registries needed to sweep | **Adopted**: quiesce before commit (D3); holds never auto-release; registries kept until S5; per-(wallet, mint) raw S2; destination address |
| B2 | BLOCKER | Commit lock not taken by writers; `live_trading_enabled` survives commit | **Adopted**: shared/exclusive lock discipline (§9.1); commit sets live_trading false; S1 remediates |
| B3 | BLOCKER | Write-off is agents-wallet only (197 live bots) | **Adopted**: own-wallet write-off (W4′) + §21-3 live bug |
| M1 | MAJOR | Step-up doesn't stop XSS; `iat` window unmeetable | **Adopted**: emailed code / Privy re-login (D9); honest scope |
| M2 | MAJOR | Allow-list gate before tombstone gate | **Adopted**: gate first (D7, §13.1) |
| M3 | MAJOR | NULL `privy_user_id` re-opens branch 3 | **Adopted**: retired DID + wallet digests |
| M4 | MAJOR | Drain lacks DB transition, re-dispatch; cancel re-arms buying | **Adopted**: arena-style W3; cancel → Paused, marks kept |
| M5 | MAJOR | Archive-first leg order infeasible; USDC cashback | **Adopted**: extended sweep order + top-up hop (W4) |
| M6 | MAJOR | Blockers that never clear | **Adopted**: age-outs, `UNMOVABLE_VALUE`, escalation, re-delegate button (D6) |
| M7 | MAJOR | FK/generated-column migrations lock `users` | **Adopted**: no generated column; one change per file, 2s lock_timeout; RESTRICT decoupled to P4 |
| M8 | MAJOR | Platform-signable wallets classed as ack; export offered for non-exportable | **Adopted**: W5 consolidation; export main only |
| M9 | MAJOR | Hard-deleted bots' wallets invisible | **Adopted**: Privy wallet enumeration + diff (§8.1) |
| M10 | MAJOR | Allow-list blocks needed flows; user-signed tx can't be frozen | **Adopted**: deny-list + honest scope (§9.2) |
| m1-m16, NITs | MINOR | lock order; batch txns + throttle; `'{}'` config; S8 early; audit PII; whitelist sharing; unreachable statuses; TTL from config; re-consent loop; sweeper vs invariant 2; doc order; ops cap/OTP; RESTRICT side effects; copytrade registry; mobile 410; S1 remediation; lease/failures; 404 confirm | **All adopted** (§7, §8.3, §10, §11, §13, §17.3, §18) |

**R2 (compliance, product, ops)**

| ID | Sev | Finding | Disposition |
|---|---|---|---|
| B1 | BLOCKER | SIWA modelled as an ops task | **Adopted**: P0 decision A/B, never ops; relay domain (§15.2) |
| B2 | BLOCKER | Some users can never delete | **Adopted**: in-kind move, age-outs, escalation, stale-freeze, W3 timeout (D6) |
| B3 | BLOCKER | Entity unverified | **Adopted**: P0 gate |
| M1 | MAJOR | Tombstone re-identifiable (tier grants email, counterparty, ack) | **Adopted**: tier-grant digest; counterparty disclosed in class (c); ack → class (c); copy reworded |
| M2 | MAJOR | "Retain until counsel" isn't a disclosure | **Adopted**: classes (a)/(b)/(c) with periods; launch gate; access restriction implemented |
| M3 | MAJOR | Two-visit flow, no notification; "fully reversible" false; live trading lost on cancel | **Adopted**: send-everything + auto-commit, banner, emails, no silent cancel; wording; live_trading untouched in closing |
| M4 | MAJOR | Funds hold forfeits | **Adopted** (with R1-B1) |
| M5 | MAJOR | `iat` check rejects users | **Adopted** (with R1-M1) |
| M6 | MAJOR | Allow-list order, email re-written | **Adopted** (with R1-M2) + pending-request cleanup in S6 |
| M7 | MAJOR | Missed stores; resurrection via desk sync and analytics; "≤30d logs" false | **Adopted**: waitlist, mailbox, App Insights, Chatwoot-by-email, ops rollup, desk-sync skip, analytics skip + S6 ordering; §16.2 rewritten |
| M8 | MAJOR | Manifest nulled early; ops proof erased | **Adopted**: manifest until all tasks done (30d cap); ack copied first |
| M9 | MAJOR | Social engineering; MCP; no legal hold | **Adopted**: verification matrix, two-person, no MCP mutation, legal_hold (D13, D14, §17.3) |
| M10 | MAJOR | Interim fallback not credible | **Adopted**: explicit Store MVP with ops-assisted wind-down (§20) |
| M11 | MAJOR | No completion confirmation without email | **Adopted**: public receipt status page, started email |
| M12 | MAJOR | Alerting vs reality | **Adopted**: queue page, digest, Linear due dates, no paging (§17.1) |
| M13 | MAJOR | Mobile gaps | **Adopted** (§15.2, §13.3) |
| M14 | MAJOR | No export before deletion | **Adopted**: step 1 export |
| m1-m12, NITs | MINOR | grouped acks + spam; digest timestamp; whitelist sharing; last_error PII; DPDP/PMLA wording; store forms; reason survey; SOL→USDC; aggregate referees; Slack retention; Art 27; clear-device default; ru/uk token; runbook minors/deceased/nominees | **All adopted** |
| Scope cuts | — | Defer WS kick; drop Mixpanel; CH/Phoenix n/a; decouple RESTRICT; drop webhook | **Adopted** (WS kick → P4; RESTRICT → P4) |

---

## 25. Evidence index

Everything is in `architect/evidence/account-deletion/`:

| Evidence | File |
|---|---|
| A: Postgres inventory, FK graph, cascade hazards, uniqueness | `A-postgres-inventory.md` |
| B: 32 external stores, erase mechanics | `B-external-stores.md` |
| C: identity, sessions, revocation, Privy facts | `C-identity-auth.md` |
| D: money locations, movers, preflight | `D-money-live-activity.md` |
| E: runtime topology, job templates, signalling | `E-runtime-patterns.md` |
| F: FE reuse, mobile, compliance quotes | `F-frontend-mobile-compliance.md` (+ `F-compliance-raw.md`, `F-mobile-legal-raw.md`) |
| G: referral graph, gamification writers, public surfaces | `G-social-graph.md` |
| Review R1: money, security, concurrency | `review/R1-money-security.md` |
| Review R2: compliance, product, ops | `review/R2-compliance-product-ops.md` |
| Rev 1 of this document | `review/rev1-account-deletion-architecture.md` |
