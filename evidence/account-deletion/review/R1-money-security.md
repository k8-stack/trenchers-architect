# R1: Adversarial review of account-deletion-architecture.md (rev 1)

**Lens:** money safety, security, correctness, concurrency
**Verified against:** backend `st-wt-deldesign` @ 49d07600f, frontend `fe-wt-deldesign` @ ca4cb0ce, plus read-only prod catalog and aggregate queries (2026-09-12).
Paths are relative to `crates/` in the backend unless prefixed `FE:`.

Severity scale: **BLOCKER** means it strands or loses money, or a core safety claim is false. **MAJOR** means it breaks correctness or security, or makes deletion impossible for some users. **MINOR** means a bounded defect or doc error. **NIT** is polish.

---

## BLOCKERS

### B1. A funds hold ends in forced forfeiture of unacknowledged money, and the design itself triggers holds (S2 → S3 → 7-day auto-release)
- **Attacks:** §10.3 S2/S3 ("Excess → funds_hold … Hold auto-releases after 7 days … acknowledged-forfeit semantics. Other steps continue"), §8.3, R2.
- **Claim:** late value is "not stranded" because S2 re-sweeps it, and S3 is a binding check.
- **Evidence:**
  - S2 sweeps late bot-wallet value **into the main wallet**. `execute_sweep` always drains to `privy_wallet_repo.get(user, Main)` (`st-api/src/routes/bot_wallet.rs:1873-1880`). S3 then compares the main wallet against the amount acknowledged at commit. By construction, any S2 sweep pushes main above the acknowledged figure plus epsilon (one tx fee), which trips a hold.
  - Other inflows that land after commit trip it too:
    - a rakeback payout in flight (see B2);
    - a sell submitted just before commit;
    - a deposit the user started before deleting (for example, an exchange withdrawal);
    - cashback.
  - During the hold the user **cannot act**:
    - login returns 410 (§13.1);
    - the FE runs a real Privy `logout()` (§13.3), so they can't export the key either;
    - `funding_wallet_address` was NULLed at commit, so there's no user-controlled destination on file.
  - "Other steps continue", so S4 erases `privy_wallets`, and `execute_sweep` needs that row. After S4 the platform has no way left to sign or route the money, even manually. After 7 days the hold auto-releases, S6 deletes Privy, and the funds are archived for good.
  - The whole point of R2 is "never strand money the user did not knowingly accept." Here the user never saw or acknowledged the amount.
- **Also:** S3's unit is undefined. It says "user-wallet total" but the ack covers SOL plus token raw amounts. If S3 values tokens in SOL or USD, memecoin price swings will trip it or wave it through. If it compares per mint, any sell or buy inside the window trips it. The manifest's `wallets` list (§10.2) also doesn't say that S3 covers bot wallets in every state or the Pump cashback accumulators (SOL **and** USDC).
- **Fix:**
  1. Move quiescence **before** commit. `can_commit` should require:
     - every live bot archived, its wallet `retired`, and its balance at most dust;
     - engine tasks gone from `botd:status` for at least the confirm window;
     - no journaled in-flight rows.
     That way no platform-originated inflow can exist after commit, and S2 becomes an assertion ("found >0 → alert") rather than a routine sweep.
  2. **Delete the auto-release.** A hold is resolved only by ops, and S4 must not erase `privy_wallets` / `managed_wallets` / `bots` signer material while `funds_hold` is set.
  3. At commit, capture an optional user-consented "late-funds destination" (an external address such as `funding_wallet_address`, or an explicit paste) that ops or the job can forward late inflows to before S6.
  4. Define S3 per `(wallet, mint)` on raw amounts:
     - pass only if every amount is ≤ acknowledged;
     - any new mint or any increase is a hold;
     - cover all bot wallets (every state) and SOL+USDC cashback accumulators;
     - bot-wallet value > dust is **always** a hold, never released.

### B2. The commit re-check "under `user_advisory_lock_key`" doesn't serialize against the writers it re-checks (TOCTOU), and `live_trading_enabled` survives commit
- **Attacks:** §9.3 item 4 and §10.1 step 3 ("Re-read the DB-side blockers inside the lock: in-flight funding, triggered orders, claims, active bots").
- **Evidence:**
  - Only four functions take the lock: `paper_allocate`, `restore_admit`, `live_allocate` (`st-db/src/repo_bots.rs:1738,1926,2104`) and `set_agents_retired` (`st-api/src/privy_wallets.rs:187`).
  - None of the re-checked writers take it:
    - the rakeback claim's `insert_pending` (`routes/gamification.rs:879-893`), which is on the closing allow-list;
    - bot_funding `insert_intent` for fund, withdraw and sweep (`routes/bot_wallet.rs:1218,1310,1985`), including the job's **own** W4 sweeps running on another replica under the job lease;
    - bot start/resume through `transition_handler` (`routes/bots.rs:2986`; only restore-from-archive takes the lock);
    - order triggering (`repo_orders.rs:205-215`);
    - cancel (`DELETE /me/deletion`).
  - A request that passed `require_auth` a millisecond before commit, or a W-step already past its snapshot, can therefore insert its row after the commit's re-read.
  - A plain `SELECT account_state` inside those writers doesn't help either: READ COMMITTED reads don't block on the commit's row lock.
  - §10.1 never revokes `live_trading_enabled` ("rank, paper and settings columns → defaults" does not name it; §9.1 item 6 revokes it only in W6). On the fast path a raced `POST /bots/{id}/start` therefore spawns a live bot after commit. S1 only waits: "Stuck > 30 min → ops alert".
- **Why it breaks:** every such race becomes a post-commit inflow, and B1 turns that into forfeiture.
- **Fix:**
  - Commit takes `pg_advisory_xact_lock(key)`, exclusive.
  - Every money or bot-state writer takes `pg_advisory_xact_lock_shared(key)`, or `SELECT … FROM users WHERE id=$1 FOR SHARE`, in its own transaction, and refuses when `account_state NOT IN ('active','closing')`. That includes claim insert, funding intents, bot transitions, order claim, cancel, and W-steps. `FOR SHARE` blocks on the commit's row lock and re-reads the committed state.
  - Commit also fences the job row (`FOR UPDATE` on `account_deletions`, and refuses while another replica holds a W-step lease).
  - Commit sets `live_trading_enabled=false`.
  - S1 **remediates** rather than waits: mark exit-only, stop or drain, then re-enter S2.

### B3. W3 reuses write-off, which works only on the agents wallet; for 197 live own-wallet bots it books the loss against the wrong wallet and can burn another wallet's tokens
- **Attacks:** §9.2 W3 ("Unroutable/dead → write-off + token sweep (W4b)", reuses `writeoff.rs`).
- **Evidence:**
  - The whole write-off module operates on the **agents wallet**:
    - the dead gate reads `WalletRole::Agents` inventory (`routes/bot_wallet/writeoff.rs:875-890`);
    - the dust leg burns and closes the agents wallet's accounts of that mint (`:1047-1075`).
  - Its eligibility gate refuses a bot only when it has a *confirmed `migrate`* funding row (`:251-272`, `:869-870`).
  - Bots created natively with their own wallet have no `migrate` row. Prod has **326 own-wallet bots, 318 with no migrate row, 197 of them live and not archived** (aggregate query). They pass `ensure_agents_ledger_bot`.
  - Result: write-off books the loss and deletes the `bot_positions` row while the tokens stay in the bot wallet. `clear_dust:true` burns whatever of that mint sits in the **agents** wallet.
  - This is also a latent bug in today's route.
- **Fix:**
  - Don't reuse the route.
  - Build an own-wallet write-off that probes and burns against `bot_wallets.address`, fee payer = the bot wallet, journaled in `bot_funding`.
  - Fix `ensure_agents_ledger_bot` to refuse any bot with a `bot_wallets` row that isn't mid-migration (separate ticket, now).

---

## MAJOR

### M1. Step-up (D9.3) doesn't protect against the stated threat, and its `iat ≤ 10 min` rule can't be met on demand
- **Attacks:** D9, §10.1 step 1, §18.
- **Evidence:**
  - The Privy session sits in **localStorage** next to the app JWT: `privy:token`, `privy:refresh_token`, `privy:id_token` (`FE:src/lib/legacy-session-bridge.ts:39-50`).
  - The threat D9 names is "stolen app JWT in localStorage (audit H3)", which means XSS or storage theft. The same theft yields the Privy refresh token (30-day lifetime), which mints fresh access tokens. An in-page XSS can simply call `getAccessToken()`.
  - Privy access tokens live 1h, and `getAccessToken()` returns the **cached** token, refreshing only near expiry (Privy docs). There's no forced refresh. So `iat within 10 min` fails for most real attempts unless the FE forces a full re-login.
  - The verifier currently discards `iat` (`st-users/src/privy_auth.rs:100-111` returns only the DID).
- **Fix:**
  - Be honest in §18: the step-up only covers leaks of the app JWT alone (logs, non-browser leaks, `ro` tokens).
  - For real step-up, pick one:
    - an **email OTP** to `users.email` (Resend already exists) for the roughly 95% of accounts with email;
    - for wallet-only accounts, a Privy re-login (OTP/OAuth) inside the flow;
    - or accept XSS as out of scope, and add a short post-commit notice window (email with "this wasn't me") before S6.
  - Drop the 10-minute `iat` check, or tie it to an interactive re-login.

### M2. The login gate runs after the allow-list gate; commit deletes the allow-list rows, so tombstones get 403 and their email is re-recorded
- **Attacks:** D7, §13.1 ("refuse **before** any side-effect write"), §10.1 ("delete the `login_whitelist` rows").
- **Evidence:**
  - `privy_login` runs `fetch_identity` and then the allow-list gate **before** `verify_privy` (`routes/auth.rs:199-250`).
  - On denial it calls `whitelist_repo.record_request("email", email)` (`:231-240`), a **write that re-creates the deleted email** as a pending access request in the ops panel. Then it returns 403.
  - The FE treats 403 as the waitlist card and keeps the Privy session, so there's no logout and every page load repeats the exchange (`FE:src/hooks/use-privy-auth-bridge.ts:985-990`).
  - The 410 in `verify_privy` is never reached. This happens whenever the wall is enforced: staging, the testing tenants, or any prod re-enable. The prod `LOGIN_WHITELIST_ENFORCED` ciphertext is 5 bytes, consistent with `"false"`, so prod is probably unaffected today.
- **Fix:** right after `verifier.verify` yields the DID, look up the users row by DID (and the retired-DID digest, see M3). If it's a tombstone or on the retired list, return 410 before `fetch_identity` or the allow-list. Put a test on "no `login_whitelist` insert for a tombstone".

### M3. NULLing `privy_user_id` at S6 re-opens branch 3 for the old DID and old wallet
- **Attacks:** D7, §10.3 S6, §13.4.
- **Evidence:**
  - Branch 3 inserts `users(wallet_address = client-supplied address, privy_user_id = DID)` whenever branches 1 and 2 miss and `wallet_is_linked` holds (`st-users/src/auth.rs:192-296`).
  - After S6, branch 1 misses for the old DID because the column is NULL, and branch 2 misses because of the sentinel.
  - Suppose any path still presents the old DID with its old embedded wallet:
    - a cached Privy access token (1h validity);
    - Privy's user read being eventually consistent after the delete;
    - a Privy account-merge edge.
    Then a **new account is created bound to the old DID and old wallet address**, which is exactly what D7 and R4 forbid.
  - That insert happens before `ensure_delegated_wallet`, so even when signing later fails, an orphan row remains.
- **Fix:** don't rely on NULL. At S6, write `retired_identifiers(kind='privy_did', HMAC(did))`, plus `kind='wallet'` for every old privy/managed/imported address. The DID gate from M2 and branch 3 both refuse matches forever. Old DIDs never legitimately return, so this costs nothing.

### M4. W3 `drain_bot` as specified strands positions: no DB transition, closes expire on restart, and cancel re-arms buying
- **Attacks:** §9.2 W3, §9.2 cancel and 30-day expiry, F11.
- **Evidence:**
  - The only existing caller, the arena, first transitions the bot **to `Active` in the DB** and then calls `drain_bot(respawn)` (`st-api/src/arena_rollover.rs:865-887`). Without that transition, st-botd's reconcile loop stops any task whose bot isn't in `list_active_in_region` (`st-botd/src/main.rs:330-334`), killing the respawned task mid-close.
  - `ClosePosition` commands are freshness-bounded. After an st-botd restart or XAUTOCLAIM they're dropped as `command_expired` (`st-botd/src/control.rs:386-417`), so W3 must **re-dispatch every tick**, as the arena does. The doc says only "wait for `bot_positions` to empty".
  - The arena also needs "every mark already standing when this tick began" before it trusts an empty book (`arena_rollover.rs:428-445`), because a buy already past its exit-only check can still land.
  - Cancel ("exit-only marks are cleared; bots stay archived"): during W3 the bots are **Active** (respawned), not archived. Clearing the mark lets them resume **opening** positions on their next attempt. `clear_exit_only` takes effect immediately (`repo_bots.rs:1075-1097`). The 30-day idle auto-cancel does the same without the user touching anything.
- **Fix:**
  - W3 mirrors `HouseSeasonDriver::drain_bot`: DB transition to Active, then Spawn plus Close, re-dispatched each tick, with the two-tick convergence rule.
  - Cancel and auto-expire must first move every Active drained bot to Paused (or keep the exit-only mark and require the user to restart explicitly).
  - W3 must also be wired only after `live_trading_enabled` has been checked as true, because spawn gates on it.

### M5. The W4 leg order is infeasible: archiving drains SOL to 0 and retires the wallet before the token, rent and USDC-cashback legs can pay fees
- **Attacks:** §9.2 W4a/W4b/W4c/W5, §8.2 `CASHBACK_CLAIMABLE`.
- **Evidence:**
  - Archiving triggers `execute_sweep` synchronously (`routes/bots.rs:3260-3271`).
  - `plan_sweep` drains `balance − fee`, leaving the system account at **0** (`bot_wallet.rs:1373-1383`), and the wallet goes to `retired`.
  - W4b then needs the bot wallet to pay the transfer fee **and** about 0.00204 SOL to create the destination ATA in main. W4c's close needs a fee payer. W5's cashback claim ("where the fee payer can cover it") runs after W4, on an empty wallet.
  - Sweep-time cashback recovery is **SOL-only** (`bot_wallet.rs:1693-1696`; `ClaimCurrency::Usdc` exists in `st-engine/src/rewards/claim_service.rs:69-74`), so USDC cashback in bot wallets is never recovered.
  - `build_close_account_ix` is private to `st_engine::executor` (`bot_wallet.rs:1515-1519`).
  - Outcome: `BOT_WALLET_TOKENS` / `RENT_LOCKED` / cashback never clear. Since bot-wallet value can't be acknowledged (§8.3), the account is **undeletable**, or someone relaxes the rule and strands the value.
- **Fix:**
  - Move the bot to Paused or Drained (not Archived).
  - Run, in order: cashback claims (SOL+USDC), then the token leg, then the rent leg, then the SOL sweep last.
  - Or fold the token and rent legs into `execute_sweep` before its balance read.
  - Transfer a token only if its value exceeds ATA rent plus fees. Otherwise burn it (under the sell consent) and close.
  - Add a rule for when the bot wallet can't pay the fee: top it up from main with a journaled `fund` hop.

### M6. Some block/wait items never clear, so some accounts can never be deleted
- **Attacks:** §8.2, D4 ("never make deletion unnecessarily difficult").
- **Evidence:**
  - `POSITION_FROZEN` is "wait for graduation", but the token may never graduate (`writeoff.rs:363-400`).
  - Frozen or non-transferable Token-2022 accounts can't be transferred, burned or closed, and bot-wallet value can't be acknowledged.
  - `WALLET_NOT_SIGNABLE` for a *retired* bot wallet says "FE does this silently at login", but the FE re-delegates only the main wallet at login (`FE:src/lib/privy-delegation.ts:95-99`). Bot-wallet delegation is per bot (`FE:src/lib/api-bot-wallet.ts:314-323`) and not exposed for retired wallets.
  - Pending rakeback claims have no reconciler (the doc admits this).
  - A crash leaves `triggered` orders that are "never auto-retried" (`repo_orders.rs:195-204`).
  - Each of these is `wait`/`block` forever. Prod has 0 such rows today, but nothing clears them.
- **Fix:**
  - Add an explicit "provably unmovable" class (frozen, non-transferable, zero-route and consented) that may be acknowledged even in bot wallets, with an ops-approved override.
  - Give every `wait` item an age-out to an ops task with a runbook.
  - Surface bot-wallet re-delegation in the checklist.

### M7. The FK RESTRICT migration takes strong locks on `users` and `bots`, queueing every authenticated request behind a 60s `lock_timeout`
- **Attacks:** §7 item 5 ("VALIDATE takes only SHARE UPDATE EXCLUSIVE, which matters for bot_trades").
- **Evidence:**
  - `DROP CONSTRAINT` on an FK removes RI triggers on **both** tables, so it takes ACCESS EXCLUSIVE on the referenced table.
  - `ADD … NOT VALID` takes SHARE ROW EXCLUSIVE on both.
  - The referenced tables here are `users` (read on **every** request by `session_admitted`, `middleware.rs:122-146`) and `bots`.
  - The runner sets session `lock_timeout = '60s'` (`st-db/src/pool.rs:155-159`) and runs each file in one transaction. While waiting for the lock the migration sits in the lock queue and blocks every new reader of `users`: up to about 60s of API-wide stall per attempt, then a failed boot and crash-loop.
  - If DROP, ADD and VALIDATE share one file, VALIDATE scans the roughly 1M-row / 971 MB `bot_trades` while holding the stronger locks.
  - The same hazard applies to §7 item 1: the `rewards_excluded` STORED column rewrites `users` under ACCESS EXCLUSIVE.
- **Fix:**
  - One constraint per file with `SET LOCAL lock_timeout = '2s'` inside it (retry on the next boot).
  - `VALIDATE CONSTRAINT` in its own later migration.
  - Run in a low-traffic window.
  - Consider a plain column plus a trigger, or a view, instead of a generated column.

### M8. Wallets the platform can sweep are classed as `ack` (user-controlled), and "export key" is offered for wallets the UI can't export
- **Attacks:** §8.2 `WALLET_SOL_BALANCE` / `WALLET_TOKEN_BALANCE` (main/imported/managed/agents/session → "export key · acknowledge forfeit"), §8.3.
- **Evidence:**
  - Managed wallets are delegated and server-signed through a per-trade scoped signer (`routes/managed_wallets.rs:1-45`).
  - The imported singleton warms a server signer registry.
  - The agents wallet has a drain path (`routes/agents_wallet.rs:1-15`).
  - By the doc's own §8.3 rule, value the platform can move must be moved, not forfeited.
  - The FE exports **only** the main embedded wallet (`FE:src/components/wallets-manage-dialog.tsx:335-365`), so "I exported my key" for managed, agents or session wallets is an attestation the user can't have made truthfully.
- **Fix:**
  - Add a W-step that consolidates delegated managed, imported and agents SOL and tokens into main (between the user's own wallets, which D5 allows).
  - Offer "export key" only for main (and for session wallets once an export exists).
  - Leave `ack` only for main, undelegated imported wallets, and session wallets.

### M9. Wallets from previously hard-deleted bots are invisible to the preflight and S3
- **Attacks:** §8.1 ("`bot_wallets` in **every** state, including retired"), F4.
- **Evidence:**
  - `delete_bot` deletes the retired `bot_wallets` row **and** all `bot_funding` rows (`st-db/src/repo_bot_wallets.rs:427-489`).
  - `bot_trades` and `bot_tx_attempts` cascade.
  - Prod already shows hard-deleted bots: 855 orphaned bot accruals with `bot_id` set NULL (aggregate).
  - Those Privy wallets are still owned by the user's DID. Any tokens, ATA rent or late cashback in them (12% of sweeps left token accounts) is stranded at S6 with no item ever shown.
- **Fix:** enumerate wallets from **Privy**: all wallets owned by the DID (`GET /v1/wallets` filtered by the user, or the linked accounts). Diff against the DB. An unknown wallet with value, or an unreadable one, is a block. Keep the P0 "bot delete → archive" so the set stops growing.

### M10. The closing allow-list blocks the flows the checklist sends users to, and can't stop user-signed transactions anyway
- **Attacks:** §9.1 item 1.
- **Evidence:**
  - Non-GET routes the wind-down needs are missing from the allow-list:
    - `POST /trade/preview`;
    - `/trade/swap/prepare` + `/complete` (the client-signed sell flow);
    - `POST /solana/rpc` (balance reads; it **also** forwards `sendTransaction`, `routes/solana.rs:164-200`);
    - `DELETE /orders/{id}`;
    - `POST /bots/{id}/pause`;
    - `POST /bots/{id}/wallet/delegated`;
    - the managed and imported auto-heal re-POSTs.
    Router: `st-api/src/router.rs:199-420`.
  - Separately, the browser already fans signed transactions to keyless rails (Helius Sender, Jito), bypassing the API (`routes/solana.rs:97-104`). "No buys" can't cover main-wallet user-signed transactions at all.
  - Sell detection needs the request body inside `require_auth`.
- **Fix:**
  - Invert to a **deny-list** of exposure-opening routes (buy-side swap checked in the handler, order create, bot create/start/resume/allocate, sniper/copytrade enable, wallet import/create).
  - State plainly that user-signed main-wallet activity isn't frozen and is covered only by the preflight and S3 re-reads.

---

## MINOR

- **m1. Lock and timeout order.** §10.1 step 3 takes `pg_advisory_xact_lock` and then sets `SET LOCAL lock_timeout`. With prod `lock_timeout=0` the lock waits up to `statement_timeout` (120s). Existing code arms the timeout first (`repo_bots.rs:2103`).
- **m2. Batched purge.**
  - `SET LOCAL statement_timeout='30s'` is a no-op outside an explicit BEGIN under PgBouncer transaction pooling. Wrap each batch.
  - `tracked_wallet_trades` is 11M rows / 11 GB with 5 indexes. Deleting one user's 7.58M rows is about 1,500 batches and several GB of WAL on Micro. Throttle (sleep between batches, IO guard) and relax the "1h" SLA for such users.
- **m3. Bot config scrub.** `bots.config='{}'` fails `BotConfig` deserialization: fields are required (`st-common/src/types.rs:976`), and `row_to_record` errors "bad bot config json in db" (`st-sniper/src/bot_lifecycle.rs:306-307`). Any loader that touches tombstone bots will 500. Write a valid minimal config and strip only free-text fields.
- **m4. S8 completes too early.**
  - S8 sets `completed`, NULLs the manifest and sends "deletion complete" while `manual` tasks (Apple revoke, Slack/Linear) are still open. Those tasks lose the identifiers they need, the email is premature, and the Stuck/SLA alerts (keyed on open state) stop covering them.
  - Keep a minimal task-scoped identifier set until each task is done, and send the email only when every task is done.
- **m5. Audit-row retention.** `account_deletions.last_error` (vendor error bodies can echo emails or identifiers), `forfeit_ack` (wallet addresses) and `ops_ticket` are kept forever on the "no PII" audit row. NULL or sanitize them at completion, or move them to the `financial_record` class.
- **m6. Allow-list row deletion.** Deleting `login_whitelist` rows by **funding wallet** can lock out another account that shares that external wallet. `session_admitted` re-checks the allow-list on every request when it's enforced (`middleware.rs:132-145`). Delete only when no other active user references the value.
- **m7. Unreachable statuses.**
  - "410 if already deleted" on `DELETE /me` is unreachable: `require_auth` returns 401 first.
  - "Timeout → pending → poll status" (§15.1) and "status visible until sign-out" (§16.1) are impossible after commit because every route 401s.
  - Return a status handle usable without a session (for example, the request_id plus a signed token in the 202), or accept "401 → re-exchange → 410" as the confirmation.
- **m8. Revocation TTL.** The `auth:revoked` TTL is hard-coded to 90,000s, but `JWT_EXPIRY_HOURS` can be set up to 168h (`st-users/src/jwt.rs:24-36`). Derive the TTL from config.
- **m9. Endless re-consent.** An account with an active downline gains referral accruals every few minutes, and dust-spam deposits change balances. Both break the digest or ack-plus-epsilon check (§8.3), so commit can 409 forever. Acknowledge "all rewards accrued through completion" rather than an exact amount, and ignore inbound-only changes under a dust threshold.
- **m10. Retention sweeper vs invariants.** The P5 sweeper that "deletes or aggregates" `financial_record` rows re-creates F3: deleting D's **source-side** `referral_earnings` shrinks another user's earned total and breaks invariant 2 (`repo_accounting.rs:266-283`). It must never delete rows whose earner is someone else, and must delete accruals and claims only together.
- **m11. Doc inconsistencies.**
  - The §5 diagram calls Privy before S4, while §10.3 orders S4 before S6.
  - D2 says Privy is "last", yet S7/S8 come after it.
  - `try_claim_triggered` doesn't join `users` today (`repo_orders.rs:205-215`), so this is new work, not reuse.
  - `build_close_account_ix` isn't reachable from st-api.
- **m12. Ops path hardening.** `POST /admin/users/{id}/deletion` and the MCP `platform_delete_user` rely on the shared ops token alone. Add a per-day cap and an out-of-band confirmation (an email OTP to the account email) for off-app requests.
- **m13. RESTRICT side effects.**
  - After RESTRICT, `DELETE /bots/{id}` for paper or legacy bots with `bot_trades` or fees will 409 (mapped by `bots_delete_restrict_error`).
  - st-ai test fixtures that `DELETE FROM users/bots` break if they seed trades or fees: `st-ai/tests/test_db_writes.py:202,559,815` and `test_tools_read_db.py:56,283,355,647,721`.
  - Sequence the P0 archive change first and update the fixtures.
- **m14. Copytrade registry.** The copytrade in-memory registry is per replica (`st-copytrade/src/engine.rs:243-273`), so a DB-only disable in W2 doesn't reach other replicas. It's paper-log only today; fold it into `purge_user` before copytrade moves money.
- **m15. Mobile.** Mobile's handling of `410` and `auth_revoked` on *other* devices isn't specified (§15.2 covers only the 202 path).
- **m16. S1 remediation.** S1 "stuck > 30 min → alert" should remediate automatically (mark exit-only, stop), per B2.

## NIT
- `attempts = attempts + 1` on every lease claim counts ticks, not failures. Release the lease at the end of a tick so another replica needn't wait 5 minutes.
- Treating Privy `404` as done should be confirmed with a `GET` so a wrong or merged DID in the manifest is caught.
- st-ai `require_live_session` adds `account_state` but not `sessions_valid_after`, which matters only for the P5 "sign out everywhere" feature.
- `OptionalAuthUser` is signature-only (`middleware.rs:164-192`). It's harmless after erasure, but note it in §13.1.
- A pump.fun creator vault, if a user ever launched tokens from an imported key, is another off-wallet claimable. Out of scope, but worth disclosing.

---

## Claims CONFIRMED (held up against code and prod)
- **F1 FK actions.** Matches the prod catalog exactly: `bot_wallets.user_id` NO ACTION; `bot_wallets` / `bot_funding` / `arena_*` `.bot_id` RESTRICT; ledgers and both ends of `referral_earnings` CASCADE; `rakeback_*.bot_id` SET NULL.
- **F5.** `session_admitted` does an uncached PK read of `users` on every request (`middleware.rs:122-146`, `repo_users.rs:622-632`), so a users-column revocation really is zero extra round trips.
- **`mark_exit_only`.** A durable row read on every buy through `try_buy`, covering auto **and** manual buys. It fails closed on a read error, and sells are untouched (`repo_bots.rs:1061-1073`, `st-sniper/src/bot_engine.rs:7916-7935`).
- **`drain_bot`.** An ordered Spawn plus Close with a seq fence (`botd_control.rs:276-311`), subject to M4.
- **`user_advisory_lock_key` users.** Taken by `paper_allocate`, `restore_admit`, `live_allocate` and `set_agents_retired`, exactly as stated. B2 is about everyone who **doesn't** take it.
- **`get_token_accounts`.** Fail-closed across both token programs (`st-solana/src/client.rs:1761-1813`). `get_balance` and `get_multiple_accounts_with_lamports` also return errors instead of zeros.
- **Sweep behaviour.**
  - `decide_sweep_entry` refuses `Retired` (409) and admits `Created` only at a verified-zero balance (`bot_wallet.rs:1413-1450`).
  - The sweep destination is always privy Main.
  - Cashback recovery aborts on an unconfirmed claim.
  - It is SOL-only (M5), and its probe-failure path relies on the Benefits tab, which vanishes for a deleted user; hence S3 must check accumulators.
- **Privy signing.** No Privy wallet policies or quorums restrict instructions: signers are added with no `policyIds` (`FE:privy-delegation.ts:98`, `use-privy-auth-bridge.ts:603`), and server wallet creation sets none (`st-signing/src/privy.rs:310-330`). SPL transfer and closeAccount legs are signable through the same wallet-scoped path.
- **"Export key keeps control forever".** True for the **main** embedded wallet: it's a raw ed25519 keypair that survives Privy deletion. Only main is exportable in the UI (M8).
- **Invariants 1-6** read only `users` plus retained ledger tables (`repo_accounting.rs:241-405`), so the retain/erase split keeps them green (except the P5 caveat, m10).
- **No schema-coupling risk from new `users` columns.** There are no `sqlx::query!` macros and no `SELECT *` on `users`; `USER_COLUMNS` and the st-ai asyncpg queries use explicit column lists. `is_system` is NOT NULL, so `rewards_excluded` is never NULL.
- **No durable nonces exist**, so a ≥120s S1 quiesce outlasts every transaction's validity.
- **Order erasure is safe.** No FK points from `trades` / `fee_ledger` into `orders`; `order_events` and `dca_leg_settlements` cascade.
- **`privy_wallets` uniqueness.** `UNIQUE(address)` and `UNIQUE(privy_wallet_id)`, so the re-import rationale for erasing the registry holds. `users.privy_did` is an unused column.
- **Prod right now:** 0 triggered orders, 0 in-flight `bot_funding`, 0 in-flight claims, 0 `sweeping` wallets, 6 `created` bot wallets.
