# D. Money and live activity: where a user's value sits, what can move it, and a deletion preflight that never strands funds

Scope: TRE-3503 account deletion ("Delete my account" in Settings, funds preflight, typed confirmation).

Sources:
- Backend `/home/anand/TrenchersAI/st-wt-deldesign` at origin/dev `49d07600f`.
- Frontend `/home/anand/TrenchersAI/fe-wt-deldesign`.
- Paths are relative to those roots. `FE:` marks a frontend path.

Prod numbers are read-only aggregates taken 2026-09-12 around 12:45 UTC, via the Supabase MCP and the ops `privy_assets` tool, which reads live on chain. No personal rows are reproduced here.

**V** = VERIFIED by reading the code, schema or prod. **I** = INFERRED.

---

## 0. Headline findings

1. **There is no per-user freeze anywhere, and no delete-user path** (V).
   - `users` has no `deleted_at`, `banned` or `suspended` column.
   - `users.live_trading_enabled` is read only when a bot is spawned (`crates/st-sniper/src/bot_engine.rs:1563-1586, 3599-3620`). Running tasks, orders, manual swaps and the legacy sniper never re-check it.
   - `require_auth` does re-load the user row on every request (`crates/st-api/src/middleware.rs:81-111, 120-127`). That makes it the right single place for an HTTP freeze.
   - It does not cover the internal-token AI routes (`crates/st-api/src/router.rs:1081-1110`) or any background loop.
2. **Deleting the Privy user must come last. Treat everything still in a Privy wallet at that moment as lost.**
   - Privy "soft deletes" embedded wallets by disassociating them from the user. Recovery "requires significant internal coordination… no guarantee… treat all user deletions as permanent" ([Privy: deleting users](https://docs.privy.io/user-management/users/managing-users/deleting-users)).
   - Per-bot wallets are **server-created, user-owned** Privy wallets (`docs/architecture/st-signing.md` §"Server-side wallet creation"). Per [Privy: export](https://docs.privy.io/wallets/wallets/export), those can only be exported through Privy's server SDK or API, not the React `exportWallet`. The FE offers key export only for the **main** wallet (`FE:src/components/wallets-manage-dialog.tsx:363-379`).
   - So the user cannot rescue a bot wallet themselves. The platform has to drain it while delegation still works (I, based on the Privy docs).
3. **Value that no drain route can reach** (V):
   - SPL and Token-2022 tokens sitting in a **bot wallet** outside any `bot_positions` row. Neither sweep nor withdraw moves tokens (`crates/st-api/src/routes/bot_wallet.rs:571-591`, which only builds System transfers), and `TradeWallet` has no Bot variant (`crates/st-api/src/user_wallets.rs:116-133`).
   - Token-account rent in every wallet. There is no ATA closer in st-api (`bot_wallet.rs:1513-1521`) and no `closeAccount` in the FE.
   - Non-USDC SPL tokens in the main wallet. The withdraw drawer sends only SOL and USDC (`FE:src/components/withdraw-drawer.tsx:125`).
   - Anything that lands in a `retired` bot wallet. The sweep refuses `retired` (`bot_wallet.rs:1413-1428`), and only a restore reopens the wallet.
   - Pump.fun cashback on **managed** wallets. `all_claimable_wallets` covers only `privy_wallets` and `bot_wallets` (`crates/st-db/src/repo_users.rs:410-440`).
   - In prod, **13 of 110 confirmed sweeps (12%)** left token accounts open, and **10 of those** still held tokens.
4. **A naive `DELETE FROM users` is dangerous both ways** (V, from prod `pg_constraint`).
   - It is **blocked** by `bot_wallets.user_id` (NO ACTION), `bot_funding.bot_id` (RESTRICT), and `arena_clone_origins.bot_id` / `arena_entrants.bot_id` (RESTRICT).
   - Otherwise it **cascades away** `fee_ledger`, `trades`, `bot_trades`, `rakeback_accruals`, `rakeback_claims`, `wallet_deposits`, and `referral_earnings` by **both** `earner_id` and `source_user_id`.
   - The `source_user_id` cascade deletes the **upline's** earned commission. That breaks `referral_paid_never_exceeds_earned` for the referrer, or silently lowers what they can claim.
5. **Paused bots cannot sell** (V). Pausing kills the task, and `close_position` needs a live task (`docs/architecture/st-sniper.md:161-169`; `bot_engine.rs:4048-4055`). In prod, **32 of 39 open live-bot positions** sit on bots that are not active.
   - The existing sell-only mechanism is the durable `bot_exit_only` mark (`crates/st-db/src/repo_bots.rs:1061-1107`), plus `BotControl::drain_bot(respawn, mints)` (`crates/st-api/src/botd_control.rs:276-311`).
   - Only arena rollover uses it today (`crates/st-api/src/arena_rollover.rs:449`). It is the right thing to reuse for "stop buying, keep exiting".

---

## 1. Where value can sit for one user

### 1.1 Location table

"Exportable" answers one question: can the user still move this money after we delete their Privy account?

**Main embedded wallet**
- **Source:** `privy_wallets` row with `role='main'`, which equals `users.wallet_address` in 1978 of 1979 prod rows. The one exception is the system user.
- **Exportable:** yes, before deletion. Privy `exportWallet` is in the Manage-wallets dialog (`FE:wallets-manage-dialog.tsx:363-379`). After deletion, only through Privy recovery.
- **Correct read:** `SolanaClient::get_balance` (`crates/st-solana/src/client.rs:1127`, confirmed commitment, errors propagate) plus `get_token_accounts` (`client.rs:1720-1813`, legacy SPL and Token-2022, **fails closed** on either program).
- **Drain path:** the Withdraw drawer (SOL/USDC only, client-signed via `/solana/submit`; `FE:withdraw-drawer.tsx:531-628`), manual sells via `POST /trade/swap` with `sell_all`, or key export.
- **Freeze:** the HTTP freeze proposed in §7. Its movers are manual swaps, orders, rakeback payouts (inbound), and bot funding (outbound).

**Agents wallet (legacy)**
- **Source:** `privy_wallets` `role='agents'`. Prod: 354 rows, 338 without `retired_at`, about 0.06 SOL total.
- **Exportable:** no UI export (I). It is an HD wallet, so Privy `exportWallet({address})` might work, but the FE does not offer it.
- **Correct read:** same as main.
- **Drain path:** client-signed agents→main transfer (`FE:src/lib/agents-wallet-transfer.ts:201-327`), plus `POST /bots/{id}/deallocate`. Also the force-retire runner (`FE:src/stores/force-retire-store.ts:305-373`) and `POST /auth/agents-wallet/retire` (a latch only).
- **Freeze:** nothing signs for it any more. Engine lane deleted in Phase 4 (`docs/architecture/st-api.md:7714-7720`). Only `migrate.rs` still server-signs from it.

**Per-bot wallet, `delegated`**
- **Source:** `bot_wallets`. Prod: 224 rows, 43 with observed balance above 0 (about 13.3 SOL across 35 users, from the cached column).
- **Exportable:** **no.** It is server-created and user-owned. The FE has no export, and Privy allows export only server-side (I).
- **Correct read:** `get_balance` (the same call `list_bot_wallets` uses, `bot_wallet.rs:1009-1026`) plus `get_token_accounts` plus the cashback probe.
- **Drain path:** `POST /bots/{id}/wallet/withdraw {"all"}` (to main only, server-signed; `bot_wallet.rs:1255-1342`) or the archive sweep (`bot_wallet.rs:1853`, `bots.rs:3035-3068`). Both move **SOL only**.
- **Freeze:** pause or archive, which stops the task. `bot_exit_only` gives sell-only. The switch to `sweeping` only stops respawns, because the signer is fixed at spawn (`bot_engine.rs:4383-4388`).

**Per-bot wallet, `created`**
- **Source:** `bot_wallets`. Prod: 6 rows.
- **Exportable:** no.
- **Correct read:** `get_balance`.
- **Drain path:** none until delegation completes. The sweep retires it only at exactly 0 lamports (`bot_wallet.rs:1438-1450`).
- **Freeze:** it cannot trade, because the Go Live gate needs `delegated` (`st-api.md:8300-8304`).

**Per-bot wallet, `sweeping`**
- **Source:** `bot_wallets`. Prod: 0 rows.
- **Exportable:** no.
- **Correct read:** `get_balance`.
- **Drain path:** re-run the sweep (re-entry, `bot_wallet.rs:1416`).
- **Freeze:** already frozen for respawn.

**Per-bot wallet, `retired`**
- **Source:** `bot_wallets`. Prod: 96 rows. 2 show a non-zero *cached* balance (stale: retired wallets are not polled).
- **Exportable:** no.
- **Correct read:** `get_balance`, token accounts, cashback.
- **Drain path:** **none** (`decide_sweep_entry` returns 409 on `retired`, `bot_wallet.rs:1425-1427`). The only way back is a bot restore, then another sweep. Cashback can still be claimed *into* it.
- **Freeze:** not applicable.

**Local-signer (custodial) bot**
- **Source:** `bots` with `signer_kind='local'` and `paper_mode=false`. Keys are `encrypted_secret_key`, `key_nonce` and `wrapped_dek` under `BOT_KEYSTORE_MASTER_KEY` (`crates/st-signing/src/bot_keystore.rs:30-40`). **Prod: 0 live local bots.** All 1269 local bots are paper.
- **Exportable:** no user export. The platform can decrypt.
- **Correct read:** `get_balance` of `bots.wallet_pubkey`.
- **Drain path:** `POST /bots/{id}/withdraw`, destination restricted to `user_withdraw_allowlist` = main plus funding wallet (`bots.rs:157-170, 3415-3460`).
- **Freeze:** pause or archive.

**Imported wallet (singleton)**
- **Source:** `privy_wallets` `role='imported'`. Prod: 47 rows, about 1.26 SOL on chain.
- **Exportable:** the user imported the key, so presumably still holds it (I). No export UI.
- **Correct read:** same as main.
- **Drain path:** Distribute panel (SOL only, `FE:src/components/portfolio/wallet-distribute-panel.tsx`), selling as the trade-from wallet, or using it as a fund source. **Not** the Withdraw drawer.
- **Freeze:** HTTP freeze (manual swaps).

**Managed wallets (created or extra imports)**
- **Source:** `managed_wallets`. Prod: 23 rows (4 imported) across 19 users, about 0.014 SOL.
- **Exportable:** created ones have no UI export (I). Imported ones: the user holds the key (I).
- **Correct read:** same as main.
- **Drain path:** Distribute panel (SOL only) or sells. **No cashback claim** (`repo_users.rs:410-440` excludes `managed_wallets`).
- **Freeze:** HTTP freeze.

**Session wallets**
- **Source:** `session_wallets`. Prod: 318 rows.
- **Exportable:** the key is non-extractable in browser IndexedDB. Under the current co-sign model it **holds no funds**; the main wallet pays fees (`FE:src/components/terminal/session-wallet-enrolment.tsx:1-22`). The backend doc still describes the older funded model (`st-api.md:3359-3386`).
- **Correct read:** `get_balance` (informational only).
- **Drain path:** none. The server structurally refuses to sign (`Signer::SessionPubkey`, `st-api.md:3372-3376`).
- **Freeze:** it cannot move anything alone. It only co-signs main-wallet trades.

**Legacy `wallets` table** (passphrase-encrypted, SIWS era)
- **Source:** `wallets`. **Prod: 0 rows.**
- **Exportable:** yes, via `POST /wallets/export` (`crates/st-api/src/routes/wallets.rs:99-133`).
- **Correct read:** n/a.
- **Drain path:** n/a.
- **Freeze:** n/a.

**Funding wallet**
- **Source:** `users.funding_wallet_address`, the user's external linked wallet. Prod: 137 users.
- It is the **user's own external wallet** and not custodied by us. Nothing to read or drain. It is a legitimate *destination* (`user_withdraw_allowlist`).
- No freeze needed.

**SPL / Token-2022 balances**
- **Source:** on chain, per wallet. `user_positions` (manual, prod 125 rows over 46 users) and `wallet_token_accounts` are **caches only**.
- **Exportable:** they follow the wallet they sit in.
- **Correct read:** `get_token_accounts` (fail-closed).
- **Drain path:** main/imported/managed: sell via `/trade/swap` (any SPL), or withdraw USDC. Bot wallet: only through the bot engine while the task is alive.
- **Freeze:** as for the wallet.

**Token-account rent (about 0.002 SOL each)**
- **Source:** on chain.
- **Correct read:** `get_multiple_accounts_with_lamports` (`client.rs:1254`) or the token-account census.
- **Drain path:** **none**, except the write-off dust leg, which serves the agents wallet only (`st-api.md:8535-8569`). The engine closes the ATA on a full sell (`build_close_account_ix`, private to `st_engine::executor`).
- **Freeze:** n/a.

**Open bot positions (live)**
- **Source:** `bot_positions`. Prod: 39 live positions over 10 users. 29 are on legacy agents-ledger bots with no wallet row, and 32 are on bots that are not `active`.
- **Correct read:** the `bot_positions` row plus the on-chain token balance of the signing wallet.
- **Drain path:** `POST /bots/{id}/positions/{mint}/close`, which needs a live task. Dead positions go through `POST …/write-off`.
- **Freeze:** `bot_exit_only` plus `drain_bot`.

**Open bot positions (paper)**
- **Source:** `bot_positions` on paper bots. Prod: 62 users.
- **Exportable / drain:** fake money.
- **Must never block** deletion.

**Unclaimed rakeback SOL**
- **Source:** `rakeback_accruals` minus settled `rakeback_claims.rakeback_lamports`. Prod: 91 users above 0, 25 above 0.001 SOL, about 0.284 SOL total (I: same formula as `gamification.rs:803-810`).
- **Exportable:** a treasury liability, not in the user's wallet.
- **Correct read:** DB ledger. Claimable = `SUM(accrued) − SUM(non-failed claimed)`.
- **Drain path:** `POST /gamification/rakeback/claim`, paid from the `RAKEBACK_PAYOUT_KEYPAIR` hot wallet to `users.wallet_address` (`gamification.rs:837-848`, `crates/st-engine/src/rakeback_payout.rs:1-12`).
- **Freeze:** block new claims once frozen, and wait for `pending`/`sent` to settle.

**Unclaimed referral SOL**
- **Source:** `referral_earnings` (by `earner_id`) minus settled `referral_lamports`. Prod: 1 user above 0, about 23k lamports.
- **Drain path:** paid by the same claim.
- **Freeze:** same as rakeback.

**Pump.fun cashback (SOL and USDC)**
- **Source:** on-chain accumulator PDA per wallet. Not in the DB.
- **Exportable:** only the wallet's key can claim.
- **Correct read:** `PumpCashbackCombinedResolver` through `GET /rewards`. It has an `unreadable` state and `complete:false` (`st-api.md:11082-11090`).
- **Drain path:** `POST /rewards/claim-all`, where each wallet pays its own fee. It fails for 0-SOL wallets (`FeePayerCannotCoverFee`, `st-api.md:11148-11172`). The sweep auto-claims SOL cashback before draining (`bot_wallet.rs:1668-1786`).
- **Freeze:** HTTP freeze.

**Tier claim grants**
- **Source:** `tier_claim_grants`, keyed by email. Prod: 13,926 unclaimed, 273 claimed.
- It grants a rank, not money. **Not a blocker.**
- There is a PII leftover (email): cascade does not remove it.

**Arena**
- **Source:** `arena_entrants`, `arena_clone_origins`. Prod: 0 entrants.
- No user funds: house-owned paper bots belong to an `is_system` user (`docs/architecture/arena.md:3-5, 93-96`).
- **Not a money blocker.** It is a schema blocker at purge time (RESTRICT FK).

**Paper pool**
- **Source:** `users.paper_seed_lamports` and `paper_credit_lamports`, derived (`st-api.md:3456-3536`).
- Fake money. **Must never block.**

### 1.2 Reading balances correctly and failing closed

**Use (V):**
- `SolanaClient::get_balance` / `get_balance_with_slot` (`client.rs:1127-1189`). Confirmed commitment, throttled retry, errors propagate.
- For batches, `get_multiple_accounts_with_lamports` (`client.rs:1254-1275`). `None` means the account does not exist, which is a real 0, and is distinct from an `Err`.
  - `get_multiple_balances` maps `None` to 0 (`client.rs:1211-1216`). That is correct for existence but loses the difference between "never created" and "closed"; harmless here.
- `get_token_accounts` (`client.rs:1720-1813`). It queries both token programs and **returns Err if either program read fails**. That behaviour exists precisely because a partial read trapped positions.
- `TokenAccountInfo.program_id` (`client.rs:50-63`) carries the program needed to close each account.

**Do not use for a gate (V):**
- `wallet_chain_cache` (`crates/st-api/src/wallet_chain_cache.rs:37-44`) is **stale-on-error by design**: the physical TTL is 4× the logical TTL and serves the old value when RPC fails.
  - `GET /portfolio/holdings` and the tracker panel read through it.
- The `wallet_token_accounts` / `wallet_balances` Postgres tier. The ops doc notes `wallet_balances` is empty for user wallets (`st-api.md:9770-9774`).
- `bots.observed_balance_lamports`. It is a best-effort write-through; a failed write leaves it stale (`bot_wallet.rs:1049-1068`), and retired wallets are never re-polled.
- `user_positions`. It is a display fold.
- `GET /bots/wallets`. It **excludes `retired`** wallets (`bot_wallet.rs:908`), so it cannot be used to enumerate the wallets that hold value.
- `/me` or portfolio aggregates of any kind.

**Rule for the preflight:** any RPC error → blocker `BALANCE_UNREADABLE` naming the wallet. Never read an unknown as 0. This follows the house posture already used by `list_bot_wallets` (fail closed as one unit, `bot_wallet.rs:1080-1085`) and the rewards `unreadable` state.

---

## 2. What can move money after a preflight

| # | Mover | Where it runs | Stop / freeze lever | Propagation | Checks a per-user freeze? |
|---|---|---|---|---|---|
| R1 | **Live bot tasks** (buys and sells) | st-botd, 1 replica per region (`k8s/frankfurt/apps/st-botd.yaml:15-17`) | `POST /bots/{id}/pause` or `/archive` → DB state, then `XADD botcmd:{region}` (`botd_control.rs:810-850`) → `stop_bot` sets the `stopping` AtomicBool, which is checked at the top of each turn and on the first line of `try_buy` (`st-sniper.md:68-85`) | Stream `XREADGROUP BLOCK 5000`, under ~1s (I). A 10s reconcile stops any task whose bot is not `active` (`bot_engine.rs:335, 2415-2435`) | No. `live_trading_enabled` is checked only at spawn |
| R1a | A buy already past the stop check | same | none. It can land within the 30s confirm window | ≤30s (I) | — |
| R1b | Bot sells | same | Sells are **never** gated by stop, the kill switch or exit-only (`st-sniper.md:84-85, 136`) | — | — |
| R2 | Bot respawn after restart | st-botd reconciler respawns every `active` bot | Only `bot_exit_only` survives a respawn and is re-read each buy (`st-sniper.md:101-124`). A missing user row means no entitlement (`bot_engine.rs:1574-1575`) | next buy attempt | exit-only yes; entitlement at spawn |
| R3 | **Limit / TP / SL / DCA orders** | every st-api replica, not leader-elected (`crates/st-api/src/main.rs:1946-1979`); 10s price poll plus the price pub/sub | `DELETE /orders/{id}` → `UPDATE … 'cancelled' WHERE status IN ('pending','triggered')` (`crates/st-db/src/repo_orders.rs:175-185`). Firing needs to win the `pending→triggered` claim first (`repo_orders.rs:205-215`) | Immediate via the DB guard | No |
| R3a | A cancel racing a `triggered` fire | same | `persist_status` → `update_status … WHERE id=$3` has **no status guard** (`crates/st-api/src/order_executor.rs:875-895`, `repo_orders.rs:145-155`), so a fill overwrites `cancelled`. A `triggered` row left non-terminal can **re-execute on restart** (comment at `order_executor.rs:884-887`) | — | — |
| R4 | **Manual swaps** (`/trade/swap`, prepare/complete) | st-api | HTTP freeze. Once submitted they finish detached (`crates/st-api/src/inflight.rs:1-30`). The counter is per process, not per user | ≤45s drain; confirm ≤30s | Only via `require_auth` (existence and allow-list) |
| R4a | Client-signed late `/complete` | st-api | Intent TTL 900s (`st-api.md:3387-3389`). Flag off by default | ≤900s | — |
| R5 | **Bot funding hops** (fund, withdraw, sweep, migrate, rent_reclaim) | st-api handlers plus the reconciler every 60s (`bot_wallet.rs:2197-2267`) | HTTP freeze on the routes. Rows in `intent`/`submitted` settle within 600s (`st-api.md:8263-8284`) | ≤600s worst case | No |
| R6 | **Rakeback / referral payout** (inbound to main) | st-api, hot wallet | HTTP freeze. At most one `pending`/`sent` per user (partial unique index). `sent` is reconciled at 300s. **`pending` has no reconciler** (from the rewards agent: `repo_rakeback_claims.rs:251-275`) | ≤300s; `pending` never | No |
| R7 | Pump.fun cashback claim (inbound to the wallet) | st-api `/rewards/claim*` | HTTP freeze | confirm window | No |
| R8 | **Legacy per-user sniper** (`sniper_configs`) | every st-api replica, in memory from boot (`crates/st-api/src/main.rs:1328-1343`; `crates/st-sniper/src/engine.rs:133-197`) | `POST /sniper/disable` updates the DB and **only that replica's** map. There is no cross-replica signal | until restart | No. **Prod: 0 rows**, so latent |
| R9 | Copy-trade (`copy_targets`) | st-api | Execution is paper-log only (`crates/st-copytrade/src/engine.rs:477-493`) | — | **Moves no money**. Prod: 0 rows |
| R10 | **AI assistant** (st-ai → internal routes) | st-api `require_internal_token`, bypasses `require_auth` (`router.rs:1081-1110`) | start/pause/fund/withdraw are **paper only** (`crates/st-api/src/ai_spawn_adapter.rs:326-333, 360-366`; `internal_ai.rs:680-682`) | — | No, but it cannot touch live money |
| R11 | Auto-tuner | st-api, leader-gated, 60s | Never trades. It applies config to paper bots only and proposes drafts for live ones (`crates/st-api/src/tuner/apply.rs:53-71`). It restarts `active` tasks after applying | 60s | Stand down with `bot_tuners.enabled=false` / `paused_at` / `detached_at` |
| R12 | Funding watcher | st-botd | Only `draft→funded` promotion and the observed-balance write (`crates/st-sniper/src/funding_watcher.rs:82-90`). Never starts a bot | 10s | — |
| R13 | **Global levers** | — | `runtime_config system.bot_buy_kill_switch` / `trading_enabled`: bot **buys** only, live via Redis invalidation (`st-sniper.md:4090-4097`). `system_flags.trading_paused`: manual only, and **only on the replica that served the admin call** (rewards/botd agents: `crates/st-api/src/routes/admin.rs:104-125`, `main.rs:490-512`) | — | Global, not per-user |
| R14 | **Inbound funds from third parties** | on chain | none | — | see §5 |

### Freeze facts that shape the ordering

- **Stop means unmanaged positions.**
  - Pause removes the task, and with it the exit ladder, stop-loss and trailing stop (`st-sniper.md:87-91`).
  - `close_position` refuses when there is no live task.
  - So "pause everything, then ask the user to sell" is a dead end. The correct sell-only freeze is `mark_exit_only` for every bot, then `drain_bot(respawn=true, mints)`, then wait for `bot_positions` to empty. That is exactly the arena roll pattern (`arena_rollover.rs:449`, `botd_control.rs:260-311`).
- **Revoking `live_trading_enabled` while positions are open strands them.** The respawn that `drain_bot` needs would refuse to sign (`bot_engine.rs:3608-3620`). Revoke it only after the book is flat.
- **Flipping a wallet to `sweeping` is not a mid-run kill switch.** The signer is fixed at spawn (`bot_engine.rs:4383-4388`). The sweep route and the archive flow both require a stopped bot first (`bot_wallet.rs:1460`, `ensure_bot_not_running`).
- **There is no single per-user "nothing in flight" query.** It has to be assembled from:
  - `bot_funding.state IN ('intent','submitted')`
  - `orders.status='triggered'`
  - `rakeback_claims.status IN ('pending','sent')`
  - Redis `swap:idem:*{user}:*` InFlight (`crates/st-api/src/swap_idempotency.rs:196-197`)
  - `swap:intent:open` ZSET members
  - `botd:status:{region}.running_bot_ids`
  - a wall-clock quiescence window of ≥ 90s (blockhash validity plus confirm).

---

## 3. Existing drain / withdraw flows and their gaps

### 3.1 Flows (V)

**Main wallet**
- Withdraw drawer (`FE:withdraw-drawer.tsx`): SOL via `SystemProgram.transfer`, USDC via `transferChecked` on the legacy token program.
- Max keeps 5,000 lamports for the fee. It sends everything when the leftover would sit below the 890,880 rent minimum (`withdraw-drawer.tsx:85-90, 594-604`).
- Signed with Privy `signTransaction`, broadcast through `POST /solana/submit` (`router.rs:224`).

**Imported / managed wallets**
- Distribute panel. SOL only, keeps 0.005 SOL (`FE:wallet-distribute-panel.tsx:53, 221, 414`).

**Bot wallet**
- `POST /bots/{id}/wallet/withdraw` with `"all"` (`bot_wallet.rs:1255-1342`), destination **main only**.
- Archive → sweep (`bots.rs:3035-3068` guard; the sweep is `bot_wallet.rs:1853-2045`).
- `POST /bots/{id}/wallet/sweep` exists, but no UI calls it (from the FE agent: `FE:src/lib/api-bot-wallet.ts:374`).

**Agents wallet**
- Client-signed drain, plus deallocate, plus the retire latch.
- The force-retire runner does pause → close → write-off → archive → retire → drain (`FE:force-retire-store.ts:305-373`).

**Positions**
- Bot: `POST /bots/{id}/positions/{mint}/close` (`router.rs:480`).
- Manual: `/trade/swap` with `sell_all`.

**Claims**
- `POST /gamification/rakeback/claim` (`router.rs:298`).
- `POST /rewards/claim-all` (`router.rs:205`).

### 3.2 Reusable decommission patterns

**A. Bot termination sweep** (`bot_wallet.rs:1344-2045`; `st-api.md:7903-8079`). This is the best template.
- It is a guarded state machine: `delegated → sweeping` (kill switch before any money moves) → drain → `retired`.
- It is journaled in `bot_funding` (`intent → submitted → confirmed|failed`) and re-entrant from `sweeping`.
- The reconciler finishes a confirm that timed out (`advance_swept_wallet`).
- **Cashback recovery runs before the drain**, with a strict abort when submission is ambiguous (`bot_wallet.rs:1668-1786, 1824`).
- Dust fast-retire applies when the balance is below 6,000 lamports (`plan_sweep`, `bot_wallet.rs:1383-1393`).
- It takes a token-account **census** (`census_token_accounts`, `bot_wallet.rs:1522-1543`) and reports honestly, including "census unavailable".
- Gaps: SOL only, no ATA close, and it cannot re-open `retired`.

**B. Agents-wallet retirement snapshot** (`st-api.md:8591-8739`). This is the template for a *preflight read + atomic latch*.
- `retirement_snapshot` is a pure core: `retirement_reasons` lists **every** blocker, running bots, open positions and in-flight migrate hops.
- The GET and the POST share one helper, so the two can never disagree.
- The POST is a **fast pre-check**. The real gate is `set_agents_retired` under `pg_advisory_xact_lock(user_advisory_lock_key(user))` (`crates/st-db/src/repo_bots.rs:1569`), with an **in-lock re-read** of the blockers.
- The latch is one-way and idempotent: it returns the original stamp.
- This is precisely the preflight → freeze → re-check shape deletion needs.

**C. Write-off + dust clear** (`crates/st-api/src/routes/bot_wallet/writeoff.rs`). The template for "dead value cannot block forever".
- The dead criterion is a live Jupiter probe that classifies `is_jupiter_unroutable`. Any other probe error is UNKNOWN, not dead.
- A migration-frozen position is never dead.
- The loss is booked atomically (DELETE the position plus a synthetic `bot_trades` leg).
- The dust leg burns the tokens and closes the accounts against each account's own program, under a single-flight unique index.
- **Caveat (V):** `ensure_agents_ledger_bot` (`writeoff.rs:251-273`) refuses only paper, custodial and *confirmed-migrate* bots. A bot **born** on its own wallet has a `bot_wallets` row but no `migrate` row, so it passes.
  - The unroutable leg then writes its position off (`writeoff.rs:869-870, 903-930`), while the tokens stay in the bot wallet.
  - The dust leg targets the **agents** wallet, not the bot wallet.
  - So for own-wallet bots, write-off clears the *ledger* blocker but leaves real tokens and rent behind in a wallet that is about to be retired.

**D. Custodial withdraw destination allowlist** (`bots.rs:157-170`). `user_withdraw_allowlist` = `users.wallet_address` + `users.funding_wallet_address`. It is reusable if deletion ever auto-sends to the user's external wallet.

**E. `mark_exit_only` / `drain_bot`** (`repo_bots.rs:1061-1107`, `botd_control.rs:260-311`). This is sell-only-then-close. There is no user or admin route today.

### 3.3 Gaps the deletion flow must close or explicitly accept

| Gap | Evidence | Resolution options |
|---|---|---|
| **G1: tokens in bot wallets with no route out** | Sweep and withdraw are System transfers only (`bot_wallet.rs:571-591`); no `TradeWallet::Bot` (`user_wallets.rs:116-133`); 10 of 110 prod sweeps left token-holding ATAs | (a) Close through the bot before retiring (exit-only + drain_bot). (b) A new server-signed "token sweep" (transfer SPL to main, or burn + close) inside the sweep, reusing the write-off dust instruction encoder. (c) Accept forfeiting with explicit per-mint consent |
| **G2: ATA rent is unrecoverable** (about 0.002 SOL per account) | No closer in st-api (`bot_wallet.rs:1513-1521`); no `closeAccount` in the FE | Add a close-empty-ATAs leg (the encoder already exists in `writeoff.rs` for legacy and Token-2022). Otherwise forfeit below a threshold |
| **G3: the retired wallet is a dead end** | `decide_sweep_entry(Retired)` → 409 | A deletion-only "final sweep" that admits `retired` when the live balance or cashback is above 0 (re-verify delegation as restore does, `st-api.md:8099-8114`) |
| **G4: non-USDC SPL tokens in the main wallet** | Drawer supports SOL/USDC only | The user must sell (`/trade/swap` `sell_all`) or export the key. Unsellable dust → forfeit with consent |
| **G5: managed-wallet cashback** | `all_claimable_wallets` omits `managed_wallets` (`repo_users.rs:410-440`) | Add managed wallets to the preflight cashback probe (read-only), even if claiming stays manual |
| **G6: paused-bot positions** | `close_position` needs a task | Use exit-only + `drain_bot(respawn=true)`, never pause |
| **G7: own-wallet write-off leaves the tokens** | §3.2 C | Pair it with G1(b) |
| **G8: pending rakeback claim with no reconciler** | from the rewards agent: `repo_rakeback_claims.rs:251-275` | The preflight blocks on `pending` older than N minutes, routes it to ops, and never purges over it |
| **G9: Privy-legacy (`needs_redelegation`) wallets cannot be server-signed** | `st-signing.md` §"Key rotation" | Server sweeps return 401 until the user re-delegates. Preflight blocker `WALLET_NOT_SIGNABLE`, fixed by re-delegating silently at login (the FE already does this) |

---

## 4. Server-side key custody: can the platform still sign after deletion?

**Privy delegated wallets** (main, agents, imported, managed, bot)
- We sign through `/v1/wallets/{id}/rpc`, using the app secret plus a P-256 authorization signature from `PRIVY_AUTHORIZATION_KEY` (`st-signing.md` §"Privy signing model").
- This works **only while our key is in the wallet's signer quorum** and the wallet is still owned by the DID.
- After Privy deletes the user, the wallet is "disassociated and archived". Whether our session-signer survives on an archived wallet is **undocumented**. Assume no (I). Verify on staging before relying on anything else.
- **So every platform-side sweep must finish before the Privy user is deleted.**
- Retired bot wallets keep their delegation; archive never revokes it (`st-api.md:8091-8098`). The platform *can* still sign for them, but no route does so today (G3).

**Bot keystore** (`BOT_KEYSTORE_MASTER_KEY`, local-signer bots)
- The platform holds the keys (`bot_keystore.rs:30-40`) and can always sign, even after the user row is gone, as long as the encrypted columns are kept.
- `bots` cascades on user delete, which destroys `encrypted_secret_key`. With 0 live local bots in prod this is latent, but the purge must refuse any `signer_kind='local' AND NOT paper_mode` bot with a balance.

**Session wallets**
- Signing is impossible by construction. No custody.

**Should deletion auto-sweep bot wallets to main? Yes.** Recommended (I, design):
- It is the only safe custodian move. Destination is the user's own main wallet, which they can then withdraw from or export.
- Every building block already exists and is journaled: archive → sweep, with cashback recovery.
- Leaving it to the user means per-bot UI trips, and the sweep UI is missing for `/wallet/sweep` anyway.
- Pre-conditions: positions flat (exit-only + drain_bot, or write-off), wallet `delegated`/`sweeping`/`created`=0. A `created` wallet with a non-zero balance is a **hard user blocker**: it must be delegated first.
- Do **not** auto-send main-wallet funds anywhere. There is no user-chosen destination. The server *could* sign main→`funding_wallet_address` with the allowlist, but that is a consent and regulatory decision (open question Q3).

---

## 5. Funds that arrive after deletion

**What watches today (V)**
- **Deposit poller** (`crates/st-api/src/deposit_ledger.rs:717-760`). Leader-locked, 900s base with up to 8× dormancy backoff. Its wallet list is `privy_wallets ∪ managed_wallets ∪ session_wallets`. It does **not** include `bot_wallets`.
- **LaserStream user-wallet subscription** (`crates/st-db/src/repo_trackers.rs:195-232`). `list_stream_wallets_with(include_user_wallets)` and `list_user_wallets` read only `privy_wallets`.
- **Funding watcher** (st-botd). Reads bot wallets for bots in `{draft, funded}`, plus a sweep every 30th tick over `{active, paused}` (`st-sniper.md:5286-5310`).
- **Portfolio ticker** / `wallet_meta_consumer`. Only portfolio-active wallets.

**After purge**
- Every one of those lists is driven by rows that cascade away, so **watching stops at the next tick or filter refresh** (I).
- A third party sending SOL or tokens to the deleted user's main address:
  - The platform has no row and no signing path.
  - The user can recover it only if they **exported the main key** before deletion, or through Privy's best-effort recovery.
- For bot and managed wallet addresses, nobody can recover it except Privy (I).
- Pump.fun cashback that accrues to a deleted wallet (for example from a late fill) is unclaimable for the same reason.

**Mitigations (I, design)**
1. **Make key export part of the typed-confirmation flow** for the main wallet ("export your key or accept that later deposits are lost"). It is the only user-held escape hatch.
2. Keep a **tombstone of the user's addresses** (address, role, deleted_at; no PII) and keep polling it through the deposit poller for a grace period, for example 30-90 days. Alert ops on any inbound transfer.
   - Pure addresses are pseudonymous. Retention is a legal call.
   - Without it, a post-deletion deposit is silent.
3. **Delay the Privy delete** (for example 7-30 days after the local purge, or after freeze). Late inbound and in-flight settlements then remain server-sweepable, provided the delegation still stands.

---

## 6. Money ledgers and invariants

Invariants live in `crates/st-db/src/repo_accounting.rs:241-405`. They are exposed at `GET /admin/accounting/invariants` / `/summary` (`crates/st-api/src/routes/admin_accounting.rs:86-170`) and exported to Prometheus every 5 minutes (`crates/st-api/src/accounting_metrics.rs:44-112`).

| Invariant | What breaks on user deletion |
|---|---|
| 1. `rakeback_paid_never_exceeds_accrued` (per user) | Safe only if accruals and claims go together. Keeping one side breaks it |
| 2. `referral_paid_never_exceeds_earned` (per earner) | **Breaks for the upline** when a referee is deleted (the `referral_earnings.source_user_id` CASCADE). 101 prod users have a referrer |
| 3. `no_self_referral_commission` | Unaffected |
| 4. `referral_within_netting_ceiling` (platform-wide: commission ≤ 0.645 × (SOL fees − accrued)) | Removing one user's revenue, accruals and referral rows together can flip it (I) |
| 5. `no_usdc_fees_in_the_lamport_accrual_ledger` | It goes blind for accruals whose `fee_ledger` row cascaded away (already true on bot hard-delete) |
| 6. `at_most_one_in_flight_claim_per_user` | Deleting with a `pending`/`sent` claim loses the reconciler's handle on a transfer that may still land |

**Must retain** (anonymise by pseudonymous id, do not cascade) (I, policy; FKs V):
- `fee_ledger`: platform revenue, reconciled against `treasury_sweeps`.
- `trades` and `bot_trades`: the only input to tax export (`crates/st-api/src/routes/tax.rs:54-99`, Indian FY FIFO), and to AML.
- `rakeback_accruals` / `rakeback_claims`: the liability and the record of payout-wallet outflow.
- `referral_earnings`: the upline's rows at least.
- `wallet_deposits`: on-chain in and out flows, AML-relevant.
- `bot_wallets`, `bot_funding`, `bot_withdrawals`: which addresses held user money, and every custodial hop.
- `trade_audit`: already has no FK and is append-only.

**Needs an explicit decision:**
- `tier_claim_grants.email`. The cascade does not touch it, and an unclaimed grant stays claimable by a new account with the same email.
- The raw address set, which feeds the §5 tombstone.

**Schema blockers to plan for:**
- `bot_wallets.user_id` NO ACTION.
- `bot_funding.bot_id` RESTRICT.
- `arena_clone_origins.bot_id` RESTRICT.
- `arena_entrants.bot_id` RESTRICT.
- `PgBotWalletsRepo::delete_bot` (`crates/st-db/src/repo_bot_wallets.rs:427-490`) **hard-deletes** `bot_funding` and cascades `fee_ledger` for that bot. **Do not reuse it for account deletion**: it destroys the revenue and hop history the purge must keep.

---

## 7. Recommended preflight contract

### 7.1 Phases (strict order)

```
P0 PREFLIGHT (GET, read-only, no side effects)
   snapshot = assemble(all wallets incl. retired bot wallets, positions, orders, claims,
                       in-flight, cashback, rewards)  -- fail-closed RPC; any unknown = blocker
   returns {eligible, blockers[{code, severity, wallet?, bot_id?, mint?, amount, action}],
            auto_resolvable[], forfeit_candidates[], total_recoverable_lamports}

P1 FREEZE (POST, typed confirmation; ONE tx under pg_advisory_xact_lock(user_advisory_lock_key))
   - users.deletion_state = 'freezing', deletion_requested_at = now()   (new column; one-way
     until cancel)
   - require_auth: when deletion_state='freezing', refuse every non-GET except an allowlist
     {withdraw/transfer via /solana/submit, /trade/swap sells, /rewards/claim*,
     /gamification/rakeback/claim, the deletion routes}  -- same mechanism as
     ops_view::rejects_method (middleware.rs:55-79)
   - server-side re-checks where require_auth is bypassed: internal_ai routes (paper-only
     today, still gate spawn), order_executor fire, legacy SniperEngine (per replica!),
     rakeback claim insert
   - for every bot: mark_exit_only (bot_exit_only)  -> no new buys on next attempt, exits
     keep running
   - orders: cancel all 'pending'; note 'triggered' as in-flight
   - sniper_configs.enabled=false, copy_targets.enabled=false, bot_tuners paused
   - NOT yet: revoke live_trading_enabled (would block drain_bot respawn)

P2 AUTO-RESOLVE (server, journaled, idempotent, re-entrant)
   a. positions: drain_bot(respawn=true, open mints) for live bots with open positions;
      dead/unroutable -> write-off (+ token sweep, G1/G7)
   b. once flat: archive each live bot -> termination sweep (cashback recovery -> drain ->
      retired). created@0 -> fast retire. retired with value -> final sweep (G3, new)
   c. close empty ATAs per wallet (new leg, G2) -- or forfeit below threshold
   d. rakeback/referral: claim if >= minimum (payout to users.wallet_address); else forfeit
      with consent
   e. cashback: claim-all per wallet where fee payer can cover; else forfeit with consent
   f. now revoke live_trading_enabled; archive paper bots (no money, never blocks)

P3 USER-OWED (user action; the flow shows exact per-wallet/per-mint to-do list)
   main/imported/managed/agents SOL+tokens above dust -> withdraw / sell / distribute,
   or export main key and accept (typed) that remaining balance stays in a wallet the
   user controls

P4 RE-CHECK / QUIESCE (POST /account/delete/commit)
   - wait >= 120s since last money event (blockhash 60-90s + 30s confirm)
   - under the same advisory lock: re-run P0 snapshot with FRESH RPC; require:
     no bot_funding intent/submitted, no orders triggered, no rakeback_claims pending/sent,
     no swap:idem InFlight for user, no swap:intent:open member, no bot in botd running set,
     every wallet (incl. retired bot wallets) below dust or explicitly forfeited with the
     exact amount the user consented to (re-consent if it grew)
   - flip deletion_state='purging' (one-way)

P5 PURGE (local): anonymise retained ledgers (§6), delete PII/config, write address
   tombstone (§5); keep polling tombstone for grace period
P6 PRIVY DELETE: last, after P5 and (optionally) a grace delay
```

### 7.2 Blocker codes

| Code | Severity | Condition (fail-closed) | Resolution |
|---|---|---|---|
| `BALANCE_UNREADABLE` | block | Any `get_balance` / `get_token_accounts` / cashback read errors, for any wallet | retry |
| `WALLET_NOT_SIGNABLE` | block | A server sweep is needed but Privy returns 401 (legacy signer) or the bot wallet is `created` with a balance above 0 | user re-delegates |
| `BOT_RUNNING` | auto | `bots.state='active'`, non-paper | P1 exit-only, then P2 archive |
| `BOT_OPEN_POSITIONS` | auto, then user | Live `bot_positions` rows | P2a drain; a dead position goes to write-off; migration-frozen **blocks** until it graduates (never write off, `writeoff.rs` freeze carve-out) |
| `BOT_WALLET_FUNDED` | auto | `bot_wallets` state other than `retired` with a balance, or `retired` with a balance above dust | P2b sweep / final sweep |
| `BOT_WALLET_TOKENS` | block, or auto once G1 exists | A bot wallet holds a non-zero token account with no position row | token sweep to main, or per-mint forfeit consent |
| `FUNDING_IN_FLIGHT` | wait | `bot_funding.state IN ('intent','submitted')` | the reconciler settles it (≤600s) |
| `ORDERS_PENDING` | auto | `orders.status='pending'`, non-paper | P1 cancel |
| `ORDER_IN_FLIGHT` | wait | `orders.status='triggered'` | wait; ops if stale (re-execution risk R3a) |
| `SWAP_IN_FLIGHT` | wait | Redis `swap:idem:*{user}:*` InFlight, a `swap:intent:open` member, or the last swap younger than 120s | wait |
| `REWARD_CLAIM_IN_FLIGHT` | wait, then ops | `rakeback_claims.status IN ('pending','sent')`. A `pending` older than 10 minutes goes to ops (G8) | reconciler / ops |
| `REWARDS_UNCLAIMED` | user choice | claimable rakeback + referral ≥ the claim minimum | claim (P2d) or forfeit consent |
| `CASHBACK_UNCLAIMED` | user choice | Accumulator above fee on any wallet, including retired bot and managed wallets | claim-all or forfeit consent |
| `WALLET_SOL_BALANCE` | user | main/imported/managed/agents SOL above the dust threshold | withdraw, or export the key plus an acknowledgement |
| `WALLET_TOKEN_BALANCE` | user | non-zero token accounts in main/imported/managed/agents | sell, or withdraw USDC |
| `RENT_LOCKED_ACCOUNTS` | warn / auto | empty token accounts | close (G2) or forfeit (list the total) |
| `AGENTS_WALLET_UNRETIRED` | auto / user | a legacy agents wallet with balance, or `retirement_reasons` non-empty | existing force-retire flow |
| `CUSTODIAL_BOT_FUNDED` | block | `signer_kind='local' AND NOT paper_mode` with a balance (0 in prod) | `POST /bots/{id}/withdraw` |
| `ARENA_CLONE_ORIGIN` | purge-time | a bot referenced by `arena_clone_origins` | purge plan: anonymise, do not delete (not a money blocker) |
| *(never)* | — | Paper bots, paper positions, paper orders, paper pool, tier grants, session wallets with 0 balance | — |

**Dust threshold (I, policy).**
- Below 5,000 lamports is unrecoverable by the wallet itself; it cannot pay its own fee.
- A reasonable auto-forfeit line is `max(5_000, recoverable − fee)` ≤ about 0.001 SOL per wallet, **with the total shown and typed-acknowledged**.
- Rent reclaim changes the maths: a wallet with 5 empty ATAs holds about 0.0102 SOL of recoverable rent. It must never be silently forfeited once G2 exists.

### 7.3 Why this ordering closes the races

- **Freeze before auto-resolve.**
  - The HTTP freeze is per-request DB-read, so it lands on the next request on every st-api replica. That covers manual swaps, new orders, funding and claims.
  - The exit-only mark is read on every buy attempt, so it lands on the bot's next buy with no control message and survives st-botd restarts. That covers R1, R2 and R12.
- **Sell through exit-only + drain_bot, never pause.** Pause strands positions (G6).
- **Revoke `live_trading_enabled` only after the book is flat.** Otherwise the drain respawn cannot sign.
- **Sweep only after flat and stopped.** This is the existing sweep and archive guard. The `sweeping` flip then blocks every respawn.
- **Re-check under the same per-user advisory lock** that `live_allocate`, `restore_admit` and `set_agents_retired` take, with fresh RPC. This is the retirement pattern (§3.2 B): a fast pre-check plus a binding in-lock re-read.
- **Wait out every confirm window before purge:**

  | Window | Length |
  |---|---|
  | swap | 30s |
  | blockhash | 90s |
  | funding reconciler | 600s |
  | rakeback `sent` | 300s |
  | client-signed intent | 900s (if enabled) |

- **Privy delete last.** It is the only irreversible, value-destroying step.

**Known residuals (I):**
- The legacy per-replica `SniperEngine` map ignores DB disables until restart (R8). It has 0 prod rows. The purge must still refuse `sniper_configs.enabled` on any replica, or delete the feature.
- `system_flags.trading_paused` is per replica (R13). Do not rely on it.

---

## 8. Top risks, ranked

1. **Privy delete before every server sweep has finished** strands main, bot (including retired), managed and agents balances. Bot wallets are not user-exportable. Mitigation: Privy delete last, optional grace delay, and verify on staging whether the delegation survives a Privy delete.
2. **Tokens and rent stranded in bot wallets** (G1/G2/G3/G7), a real prod pattern (12% of sweeps). Mitigation: a token sweep plus an ATA close leg in the sweep, a final sweep for retired wallets, and per-mint forfeit consent.
3. **No per-user freeze.**
   - Running bots, orders, the legacy sniper and in-flight swaps keep going after a preflight.
   - Order cancel/fill overwrite and re-execution of `triggered` rows (R3a).
   - Mitigation: the `users.deletion_state` freeze in `require_auth` plus bypass-route checks, exit-only marks, and a quiescence re-check.
4. **The DB cascade destroys ledgers** (fee_ledger, trades, rakeback, wallet_deposits) and the **upline's** referral_earnings, breaking invariant 2. Mitigation: anonymise instead of cascade; change the `referral_earnings.source_user_id` behaviour.
5. **Paused-bot positions cannot be closed.** 32 of 39 live positions are on bots that are not active. Mitigation: exit-only + drain_bot.
6. **Stale-on-error balance caches** used by mistake (`wallet_chain_cache`, `observed_balance_lamports`, `GET /bots/wallets` excluding retired). Mitigation: preflight reads only through `SolanaClient` fail-closed helpers.
7. **Post-deletion inbound funds are silent and unrecoverable.** Mitigation: key export in the flow plus an address tombstone watcher.
8. **A `pending` rakeback claim with no reconciler** blocks deletion forever, or loses a payout if purged. Mitigation: an ops escalation path.

---

## 9. Prod aggregates (2026-09-12)

Users and Privy wallets:
- users 1979, including 1 `is_system`. `live_trading_enabled` = 1979, all of them.
- Privy wallets (main/agents/imported/managed): 2402, of which **117 are funded (4.9%)** and 2285 are empty.
  - SOL held: about 19.02 SOL total (main 17.68, imported 1.26, agents 0.06, managed 0.014). Bot wallets are not in this figure.
- Wallet counts: main 1978, agents 354 (338 unretired), imported singleton 47, managed 23 (4 imported, 19 users), session 318, legacy `wallets` 0.

Bots:
- 572 users have bots; 338 have more than one. 147 users have live bots; 43 have a running live bot.
- Live bots are all `signer_kind='privy'`: 62 active, 111 funded, 43 paused, 200 archived. 95 live privy bots have no wallet row (legacy).
- Paper bots are all `local`: 1269.
- `bot_wallets`: 224 delegated, 6 created, 96 retired, 0 sweeping.
  - 23 archived bots have a wallet that is not retired.
  - 43 delegated wallets have an observed balance above 0 (about 13.3 SOL, 35 users, from the cached column).
- `bot_funding`: 0 in flight. Sweep: 110 confirmed (71 zero-amount fast-retire, 13 left ATAs open, 10 with tokens). Withdraw: 152 confirmed, 3 failed. Fund: 399 confirmed.

Positions and orders:
- Open bot positions: 312, of which 39 are live (10 users, 10 on own-wallet bots, 32 on bots that are not active) and the rest paper (62 users).
- Manual `user_positions` with amount above 0: 125 (46 users). This is a cache.
- Orders: 5 `pending` live, 0 `triggered`.
- `sniper_configs` 0, `copy_targets` 0, `arena_entrants` 0, `bot_exit_only` 0.

Rewards:
- Rakeback: 100 users with accruals, 91 with unclaimed above 0, 25 with unclaimed above 0.001 SOL, about 0.284 SOL total (I, formula). 0 claims in flight. Claims: 415 confirmed, 72 failed.
- Referral: 4 earners, 1 with unclaimed above 0 (about 23k lamports). 101 referred users.
- `tier_claim_grants`: 13,926 unclaimed, 273 claimed.

---

## 10. Open questions

| # | Question | Why it matters |
|---|---|---|
| Q1 | Does our session-signer remain valid on a Privy-deleted (archived) user-owned wallet? | Decides whether any post-deletion recovery is possible (§4, §5). Test on staging with a disposable user and bot wallet |
| Q2 | Can the user export a server-created bot wallet at all (Privy server API with user JWT)? | If yes, offer it as an escape hatch. If no, the platform sweep is mandatory |
| Q3 | Should deletion ever auto-send main-wallet funds to `funding_wallet_address`, using the existing allowlist? | Consent and regulatory call. The current recommendation is no |
| Q4 | Forfeit policy for dust, rent, unclaimed rakeback/referral/cashback, and unsellable tokens: thresholds, and where forfeited liability is booked | Needs product + legal. It affects invariants 1, 2 and 4 |
| Q5 | Retention period and anonymisation scheme for `fee_ledger`, `trades`, `bot_trades`, rakeback, `wallet_deposits`, `bot_funding`, and address tombstones (tax: Indian FY; AML) | Decides purge SQL and FK changes |
| Q6 | Fix `referral_earnings.source_user_id` ON DELETE CASCADE (to SET NULL, or anonymise) before shipping? | Otherwise deleting any referee corrupts the upline's balance |
| Q7 | Build G1 (token sweep) and G2 (ATA close) now, or ship with explicit forfeit consent? | Drives the scope of TRE-3503 |
| Q8 | Grace delay between the local purge and the Privy delete, and whether a user can cancel during `freezing` | UX and safety |
| Q9 | Delete the legacy `SniperEngine` and the `system_flags.trading_paused` per-replica path, or fix them? | They are latent race paths |
