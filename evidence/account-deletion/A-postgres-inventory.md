# A. Postgres user-data inventory, for account deletion (TRE-3503)

Researcher A. Date: 2026-09-12. Sources:
- Backend code at `/home/anand/TrenchersAI/st-wt-deldesign` (origin/dev 49d07600f). All paths below are relative to that root unless stated.
- Prod platform Postgres (Supabase ref `bynujapzlohulagszxoe`). I only ran catalog queries (`pg_constraint`, `pg_class`, `pg_index`, `information_schema.columns`, `pg_trigger`, `pg_policies`, `pg_roles`, `pg_stat_activity` grouped by role) and aggregate counts. I selected no personal rows. Raw catalog dumps: `scratchpad/research/prod/*.json` (`cols.json`, `idx.json`, `trig.json`, `owners.json`, `counts.json`, `agg*.json`).
- Ops dashboard Postgres (`ops`) table list via the ops MCP, plus `trenchers-ops/prisma/schema.prisma`.

Legend: **V** = VERIFIED (I read the code/catalog); **I** = INFERRED.

---

## 0. Headline facts (all V unless marked)

- **Prod schema and migrations do not drift.** Prod has 99 public relations: 98 tables plus the view `bot_deployed_sol`. Every table matches a `CREATE TABLE` in `migrations/`, and every FK to `users(id)` in migrations (33) exists in prod with the same ON DELETE action. The only thing on dev that prod lacks is `20260911000001/2` (`bot_trades.position_pnl_lamports` column plus its index), which adds no user reference. `fee_ledger_trade_id_fkey` is absent in prod on purpose; `migrations/20260727000002_fee_ledger_manual.sql:32` drops it.
- Supabase `auth.users` has 0 rows and `storage.objects` has 0 rows, so Supabase Auth and Storage are unused. Identity is Privy only. There are no publications with tables, no replication slots and no `pg_cron`.
- **The app connects as `postgres`**: 20 sessions in `pg_stat_activity`. That role owns all 99 tables and has BYPASSRLS. **RLS is off on every table, there are no rules, and there are no DELETE REVOKEs.** The only DB-level delete guard is the `system_flags` singleton triggers (`system_flags_no_delete`, `system_flags_no_truncate`). Every other "append-only" table is append-only by convention only. `trade_audit` documents a `REVOKE ... DELETE` that was never applied (`migrations/20260416000003_trade_audit.sql:37-42`; prod ACL `postgres=arwdDxtm`).
- **SECURITY SURPRISE (outside deletion scope, flag urgently):** every public table has ACL `anon=arwdDxtm, authenticated=arwdDxtm`, RLS is off, PostgREST 14.5 is running (an `authenticator` session is live), and the Management API reports `db_schema = "public,graphql_public"`. Anyone holding the project's anon key can therefore SELECT, UPDATE or DELETE any row in any table, `users` included, through `https://bynujapzlohulagszxoe.supabase.co/rest/v1/*`. The FE does not use supabase-js (nothing in `fe-wt-deldesign/src` or `package.json`). Supabase does not treat anon keys as secrets. I did not probe the endpoint.
- `users` has **no** `deleted_at`, disabled or banned column. The access controls that exist are `login_whitelist.enabled` (a default-deny login gate keyed by email or wallet value) and `users.live_trading_enabled`.
- Tables with a `user_id` column but **no FK** (a users-row delete leaves them orphaned): `ai_conversations`, `ai_sessions`, `ai_interactions`, `ai_idempotency_keys`, `user_ai_memory`, `bot_notifications`, `trade_audit`, `user_positions`, `watchlist`, `bot_funding.user_id`, `bot_tx_attempts.user_id`, `bot_trade_failures.user_id`, `bot_withdrawals.user_id`, `tracked_wallet_trades.user_id`, `rakeback_accruals_usdc_quarantine`. This set includes **the most sensitive free text on the platform** (AI chats and AI memory).

---

## 1. FK graph (prod `pg_constraint`, V)

### 1a. Direct FKs to `users(id)` (33)
| child.column | ON DELETE |
|---|---|
| alerts.user_id, bot_points.user_id, bot_trades.user_id, bots.user_id, copy_targets.user_id, **fee_ledger.user_id**, managed_wallets.user_id, orders.user_id, portfolio_snapshots.user_id, privy_wallets.user_id, **rakeback_accruals.user_id**, **rakeback_claims.user_id**, **referral_earnings.earner_id**, **referral_earnings.source_user_id**, referrals.user_id, session_wallets.user_id, sniper_configs.user_id, tracked_wallets.user_id, tracker_groups.user_id, **trades.user_id**, tuner_runs.owner_user_id, user_feature_flags.user_id, user_points.user_id, user_quest_awards.user_id, user_settings.user_id, user_shares.user_id, user_volume_daily.user_id, **wallet_deposits.user_id**, wallets.user_id, x_subscriptions.user_id | CASCADE |
| referrals.referred_by, tier_claim_grants.claimed_by_user_id | SET NULL |
| **bot_wallets.user_id** | **NO ACTION (blocks)**. `migrations/20260803000002_bot_wallets.sql:20` has no ON DELETE clause. |

Plus `users.seen_feature_update_id -> feature_updates(id)` SET NULL.

### 1b. FKs to `bots(id)` (the second hub)
| child | ON DELETE |
|---|---|
| bot_config_history, bot_exit_only, bot_gate_stats, bot_points, bot_positions, bot_sell_claims, bot_sweeps, bot_trade_failures, **bot_trades**, bot_tuners, **bot_tx_attempts**, **bot_withdrawals**, **fee_ledger.bot_id**, tuner_runs | CASCADE |
| rakeback_accruals.bot_id, rakeback_claims.bot_id | SET NULL ("deleting a bot must never delete a money record", `migrations/20260801000007_rakeback_accruals.sql:31-33`) |
| **bot_wallets.bot_id, bot_funding.bot_id, arena_entrants.bot_id, arena_clone_origins.bot_id** | **RESTRICT** |
| NO FK: `ai_interactions.bot_id`, `ai_conversations.focus_bot_id`, `bot_notifications.bot_id`, `bot_notifications.trade_id`, `user_shares.trade_id`, `fee_ledger.trade_id`, `bot_trades.config_version` | none |

### 1c. Other transitive chains
- `tracked_wallets -> tracked_wallet_trades` CASCADE (`migrations/20260608000001_tracked_wallet_trades.sql:17`).
- `orders -> order_events`, `orders -> dca_leg_settlements` CASCADE.
- `ai_conversations -> ai_interactions` CASCADE, `-> ai_sessions` CASCADE, `-> bot_tuners.tuning_conversation_id` SET NULL, `-> ai_conversations.superseded_by` SET NULL, `-> ai_interactions/ai_sessions.collapsed_from_conversation_id` SET NULL.
- `ai_sessions -> ai_interactions.session_id` SET NULL.
- **`ai_interactions -> tuner_runs.research_ai_interaction_id / write_ai_interaction_id` NO ACTION** (`migrations/20260908000001_tuner.sql:138-139`). 252 prod tuner_runs rows set one of them.
- `x_handles -> x_subscriptions, x_events` CASCADE. x_handles are shared, third-party public accounts.
- `arena_* -> arena_*` RESTRICT throughout (`migrations/20260909000002_arena_platform.sql:105-165`).

---

## 2. The big table

~rows: an exact `count(*)` where the table is small, otherwise `reltuples` (marked ~). "Max/user" is the largest per-user group (aggregate query).
Categories: **P** personal, **FT** personal free text (highest sensitivity), **M** money ledger, **A** audit/compliance, **D** derived/rebuildable, **T** telemetry, **S** shared with or owned by other users, **C** platform config (no user).
Dispositions assume the tombstone model argued in section 3. That is: keep `users.id`, scrub its identity, and delete the leaves explicitly.

### Identity and wallets
| table | user-ref / identity cols | FK action | cat | ~rows | disposition | notes |
|---|---|---|---|---|---|---|
| users | id; wallet_address (NOT NULL, full UNIQUE `users_wallet_address_key`); privy_user_id (partial UNIQUE); privy_did (partial UNIQUE, **0 non-null in prod**); username (partial UNIQUE, lowercased at `crates/st-api/src/routes/users.rs:312,341`); x_user_id (partial UNIQUE); email (**not unique**: 7 duplicate groups, 1 mixed-case); display_name, x_username, x_verified_at, funding_wallet_address (137), current_rank, rank_score, paper_* , is_system (1 row) | parent | P | 1,979 | **RETAIN+PSEUDONYMISE (tombstone)**. Keep id and created_at. Set wallet_address to a unique sentinel (NOT NULL). NULL privy_user_id, privy_did, email, username, display_name, x_*, funding_wallet_address. Add `deleted_at`. | Never delete the `is_system` user. username is the canonical referral code (`crates/st-gamification/src/referral.rs:186-190`). |
| privy_wallets | user_id, address (UNIQUE), privy_wallet_id (UNIQUE); PK (user_id, role) | CASCADE | P/M | 2,379 (main 1,978; agents 338 plus 16 retired; imported 47) | RETAIN (tombstone-owned) **only if the Privy user is also deleted**, otherwise DELETE | Plain INSERT with no ON CONFLICT (`crates/st-api/src/privy_wallets.rs:348-357`), so a retained row plus the same Privy wallet at re-signup gives a unique violation. |
| managed_wallets | user_id, address (UNIQUE), privy_wallet_id (PK), imported | CASCADE | P/M | 23 | same as privy_wallets | `crates/st-api/src/managed_wallets.rs:128` plain INSERT |
| bot_wallets | user_id, bot_id (PK), address (UNIQUE), privy_wallet_id (UNIQUE), state, retired_at | user **NO ACTION**; bot RESTRICT | M/A | 326 (delegated 224, retired 96, created 6); 133 users | **RETAIN** after every row is `retired` (preflight) | Migration says the row is "the audit trail of which address ever held user money" (`migrations/20260803000002_bot_wallets.sql:14-17`). This row blocks a naive user delete. |
| session_wallets | address (PK), user_id, label | CASCADE | P | 318 | DELETE (after a funds check: it is the fee payer and can hold SOL) | Retaining it makes re-enrolment fail with "enrolled by another account" (`crates/st-api/src/session_wallets.rs:108-124`). |
| wallets | user_id, address, encrypted_key | CASCADE | P | 0 | DELETE | legacy |
| login_whitelist | none. Keyed by (kind, value) = email or external wallet; note, added_by | none | P/A | 10,647 (email/admin 10,458; email/request 137; wallet/request 52); 731 emails match a user | **POLICY**: remove the user's email/wallet rows to block re-signup, or keep them to allow it | Also re-checked on `/auth/refresh` against `users.email` / `funding_wallet_address` (`crates/st-api/src/routes/auth.rs:596-610`) |
| tier_claim_grants | email (NOT NULL, lowercase CHECK), claimed_by_user_id; UNIQUE index (email, campaign) | SET NULL | P/A | 14,199 (273 claimed) | **RETAIN AS-IS** (the claimed_at latch prevents a second claim; SET NULL is designed for exactly this, `migrations/20260829000001_falcon_tier_claim.sql:63-66`) | Email is waitlist PII. Hashing it breaks `= lower(users.email)` matching. |

### Money and ledger (must not be cascaded away)
| table | user-ref cols | FK action | cat | ~rows | disposition | notes |
|---|---|---|---|---|---|---|
| **fee_ledger** | user_id, bot_id, trade_id (no FK), fee_account | user **CASCADE**, bot **CASCADE** | M (platform revenue: "source of truth for ALL platform revenue", `migrations/20260727000002_fee_ledger_manual.sql:7-8`) | ~96k (bot 98,699 / manual 2,172 / order 14) | **RETAIN AS-IS** (keyed to the tombstone) | Already being destroyed by DELETE /bots (hazard 3) |
| **bot_trades** | user_id, bot_id; signature; platform_priority_capture_lamports (revenue), pnl, fees; reason, rationale (jsonb, AI text) | user CASCADE, bot CASCADE | M | ~986k; max/user 70,123 | RETAIN+PSEUDONYMISE (optionally blank `rationale`) | Target of fee_ledger.trade_id, bot_sell_claims, bot_tx_attempts.trade_id, user_shares.trade_id, bot_notifications.trade_id (none has an FK) |
| **trades** | user_id, wallet, signature (UNIQUE) | CASCADE | M | 2,347 | RETAIN+PSEUDONYMISE | fee_ledger kind=manual points here |
| **trade_audit** | user_id (no FK) | none | A | 2,961 | RETAIN (compliance record, `migrations/20260416000003_trade_audit.sql:11-15`) | a DELETE REVOKE is documented but not applied |
| **rakeback_accruals** | user_id, bot_id, source_ref | user CASCADE, bot SET NULL | M | ~32.6k | RETAIN (unclaimed balance is forfeited or recorded) | source_ref = fee_ledger.id for source='bot' |
| rakeback_accruals_usdc_quarantine | user_id (no FK) | none | M | 0 | RETAIN / no-op | |
| **rakeback_claims** | user_id, destination (address), signature, bot_id | user CASCADE, bot SET NULL | M/A | 487 | **RETAIN AS-IS** (real SOL left the treasury) | Partial unique `idx_rakeback_claims_one_inflight` (user_id WHERE pending/sent). Preflight: none in flight. |
| **referral_earnings** | earner_id, source_user_id; PK (earner, source) | both CASCADE | M/**S** | 6 (14,431,360 lamports total) | Rows where the user is the **source**: RETAIN (this is the OTHER user's money). Rows where the user is the earner: RETAIN as the forfeited record. | Claimable = SUM(commission) - claimed (`crates/st-db/src/repo_rakeback_claims.rs:125-140`) |
| referrals | user_id (PK), referred_by, code (UNIQUE, from the uuid prefix) | user CASCADE, referred_by SET NULL | S | 1,977 (101 referred; 19 referrers) | **POLICY**: keep the user's row pointing at the tombstone so the downline chain survives. Otherwise SET NULL cuts the upline's L2-L5 commissions. | |
| wallet_deposits | user_id, wallet, counterparty (external third-party addresses) | CASCADE | M/A | 21,841 | RETAIN (AML/tax, legal question) or DELETE | ops "Privy Assets & Deposits" source |
| bot_funding | bot_id, user_id (no FK), signature | bot **RESTRICT** | M | 683; 61 users | **RETAIN** (require every row confirmed or failed) | Blocks a bot or user delete. `delete_bot` deletes it today. |
| bot_withdrawals | signature (PK), bot_id, user_id (no FK) | bot CASCADE | M/A | 6 | RETAIN | |
| bot_tx_attempts | signature (PK), bot_id, user_id (no FK), payer, trade_id | bot CASCADE | M | ~78.6k | RETAIN (feeds the agents-wallet free-balance derivation) | |
| orders | user_id, wallet | CASCADE | M-ish | 46 | Cancel open orders (preflight), then DELETE or RETAIN | |
| order_events, dca_leg_settlements | via orders | CASCADE | M-ish | 106 / 5 | follow orders | |
| treasury_sweeps | none (platform shards) | none | C | 13,484 | n/a | |

### Bots (per-bot state)
| table | refs | FK | cat | ~rows | disposition | notes |
|---|---|---|---|---|---|---|
| bots | user_id; name (user text), config, signer_kind (privy 416 / local-paper 1,269, 0 with encrypted keys) | user CASCADE | P/M-parent | 1,685 (834 archived) | **RETAIN+PSEUDONYMISE** (state archived, scrub name). This row is the parent of the M ledgers and RESTRICT rows. | |
| bot_config_history | bot_id; config, change_note, changed_by/approved_by (role strings) | bot CASCADE | P-ish | ~7,849 | DELETE (or keep to explain config_version) | trigger `trg_tuner_foreign_config_write` fires on INSERT/UPDATE only |
| bot_positions | bot_id | CASCADE | M-state | 335 | Preflight requires no open live positions, then DELETE | `bot_deployed_sol` view reads it |
| bot_sell_claims | bot_id, trade_id | CASCADE | T | ~552k; max/user 40,834 | DELETE (batched) | |
| bot_gate_stats | bot_id | CASCADE | T | ~3.03M (814 MB); max/user 108,756 | DELETE (batched) | |
| bot_trade_failures | bot_id, user_id (no FK) | CASCADE | T | ~44.7k | DELETE | |
| bot_points | user_id, bot_id | CASCADE | D | 678 | DELETE | |
| bot_tuners | bot_id; tuning_brief/plan (system-authored) | CASCADE | D | 43 | DELETE | |
| tuner_runs | owner_user_id, bot_id; analysis, trade_theses, research_note (LLM output), cost_micros_usd, billing_settled | CASCADE, CASCADE | FT-ish/M(AI cost) | 406 | DELETE, **before** ai_interactions (NO ACTION FK) | 252 rows reference ai_interactions |
| bot_exit_only, bot_sweeps | bot_id | CASCADE | D | 0 / 0 | DELETE | |
| arena_clone_origins | bot_id | **RESTRICT** | S | 0 | DELETE the provenance row explicitly before the bot is removed | Otherwise it blocks deleting the user's cloned bot |
| arena_entrants / arena_season_results / arena_seasons / arena_templates / arena_roster | bot_id RESTRICT (system-user bots); arena_roster.updated_by (operator) | RESTRICT | C | 0-1 | n/a | Bots belong to `is_system` |
| bot_notifications | user_id, bot_id, trade_id: **no FKs**; title/body (server-rendered copy) | none | P/T | ~1.95M (1.44 GB); max/user 340,888 | DELETE (batched) | **Never pruned**: no `DELETE FROM bot_notifications` anywhere in the code. 1 orphan user_id; 26,798 rows point at deleted bots. |

### AI (st-ai Python writes these; none has an FK to users)
| table | refs | FK | cat | ~rows | disposition | notes |
|---|---|---|---|---|---|---|
| **user_ai_memory** | user_id PK; facts jsonb (name, risk appetite, goals) | none | **FT** | 23 | DELETE | `migrations/20260606000002_user_ai_memory.sql:1-19` |
| **ai_interactions** | user_id, bot_id, conversation_id, session_id; **user_message, assistant_text, thinking_text, tool_calls, working_draft_before**; tokens, cost_micros_usd, model | conv CASCADE; session SET NULL | **FT** + M(AI cost) | 12,524 (46 MB); max/user 1,279 | DELETE, or RETAIN+PSEUDONYMISE ('' for the NOT NULL text columns; keep tokens/cost/model/kind/created_at) if AI-spend history is needed | Delete tuner_runs first; 219 rows already point at deleted bots |
| **ai_conversations** | user_id, focus_bot_id; title (LLM title from user text), working_draft | none | FT | 3,019 | DELETE (cascades interactions and sessions) | 53 point at deleted bots |
| **ai_sessions** | user_id, conversation_id; title, **summary**, working_draft | conv CASCADE | FT | 2,216 | DELETE | |
| ai_idempotency_keys | user_id; receipt jsonb | none | T | 564 | DELETE | |

### Trackers, social, settings
| table | refs | FK | cat | ~rows | disposition | notes |
|---|---|---|---|---|---|---|
| tracked_wallets | user_id; wallet (third-party address), label, group_name, emoji | CASCADE | P | 1,024 | DELETE | |
| **tracked_wallet_trades** | tracked_wallet_id, user_id (no FK), wallet | CASCADE via tracked_wallets | D | **~11.2M (11 GB); one user holds 7,582,483** | DELETE, **batched** | Single-txn cascade risk |
| tracker_groups | user_id, name | CASCADE | P | 5 | DELETE | |
| wallet_balances | wallet (shared per address) | none | S/D | 772 (3 are user wallets) | leave (shared cache of public chain data) | `migrations/20260616000001_wallet_balances.sql:1-5` |
| wallet_token_accounts / wallet_token_snapshots | wallet | none | D | 384 / 2,050 (all snapshots are user wallets) | DELETE for the user's wallets (rebuildable) | |
| wallet_deposit_cursor | wallet | none | D | 247 (all user wallets) | DELETE for the user's wallets | |
| portfolio_snapshots | user_id, wallet ('all' sentinel or address) | CASCADE | D | ~586k; max/user 64,831 | DELETE (batched) | |
| user_positions | user_id (no FK) | none | D | 463 | DELETE | |
| user_points | user_id; plus_tier_granted_by (operator email) | CASCADE | D | 788 | DELETE | Redis leaderboards are a separate concern |
| user_volume_daily | user_id | CASCADE | D | 1,782 | DELETE | |
| user_quest_awards | user_id, quest_id | CASCADE | D/A | 33 | DELETE | |
| user_shares | user_id, tweet_id (UNIQUE), tweet_author_id/handle (X identity), trade_id | CASCADE | P/A | 62 | DELETE (or PSEUDONYMISE the tweet_author_* columns) | |
| user_settings | user_id, ui_prefs | CASCADE | P | 1,517 | DELETE | |
| user_feature_flags | user_id | CASCADE | P | 4 | DELETE | |
| x_subscriptions | user_id, handle_id | CASCADE | P | 30 | DELETE | |
| x_handles / x_events / x_curated_handles / kol_wallets | third-party public identities | n/a | S/C | 6 / 0 / 3 / 109 | RETAIN | 0 overlap with user X ids or wallets |
| copy_targets, sniper_configs, alerts, watchlist | user_id | CASCADE (watchlist none) | P | 0 each | DELETE | |

### Platform, legacy and empty (no user data in practice)
admin_users (0), admin_audit (0; admin_id, target, payload, ip), access_logs (0), runtime_config (0) and runtime_config_audit (0) (changed_by uuid = admin, no FK by design, `migrations/20260427000001_bots_and_admin.sql:282`), feature_updates (3; created_by = operator), system_flags (1; paused_by), ai_models/ai_providers/ai_model_sets, benchmark_*, bot_engine_heartbeat, provider_health, sol_usd_*, tokens, pf_* (pf_holders.owner, pf_trades.trader and pf_wallet_pnl.wallet would be public chain data; empty or legacy in prod), _sqlx_migrations. No action.

### Other Postgres stores holding copies (not the platform DB)
- **Ops DB** (`trenchers-ops/prisma/schema.prisma`), all keyed by the platform userId string with no FK: `ChatTurn` (~6.7k; a **full copy of ai_interactions text** plus userEmail/username/displayName), `ChatDaySummary` (248; LLM summary per user and day), `ChatIssueOccurrence` (260; userEmail plus evidence quotes), `DeskContact` (1,728; email, username, walletAddress) with `DeskNote`/`DeskEmail`/`DeskEvent` (CASCADE from the contact), `PaperSolRequest` (81; email, username, wallet). A deletion must propagate here, or the chat text survives.
- **st-support DB** (`crates/st-support/migrations/0001_init.sql:109-164`): `user_support_profiles.product_user_id`, `user_memory_items`, `support_sessions`/`support_turns`, `precedent_cases.user_identifier`. Chatwoot keeps its own contact records.
- Supabase PITR and daily backups keep everything for the retention window (I).

---

## 3. Cascade hazards: what `DELETE FROM users WHERE id=$1` does today

**Case A: the user has any live-bot history** (133 users with bot_wallets rows; bot_funding touches 61). **The delete fails.** `bot_wallets.user_id` is NO ACTION. The cascade into `bots` hits RESTRICT from `bot_wallets.bot_id` and `bot_funding.bot_id`, and from `arena_clone_origins` too once clones exist. The failure is safe but useless. The only existing code path past these guards is `PgBotWalletsRepo::delete_bot` (`crates/st-db/src/repo_bot_wallets.rs:427-489`). It deletes the `bot_funding` journal (:462) and the retired `bot_wallets` row (:467), then the bot (:474).

**Case B: paper-only or manual-only users. The delete succeeds and silently destroys:**
1. **Platform revenue**: `fee_ledger` rows with kind=manual/order (user_id CASCADE) and, through bots, kind=bot. 60 users have manual fee rows.
2. **Another user's money**: `referral_earnings` rows where the deleted user is `source_user_id`. The referrer's claimable (`SUM(commission) - claimed`, `repo_rakeback_claims.rs:125-140`) drops. If they already claimed, it goes negative, and the accounting invariant `referral_paid_never_exceeds_earned` (`crates/st-db/src/repo_accounting.rs:262-296`) turns red.
3. **Payout history**: `rakeback_claims` (real SOL sent to `destination`), `rakeback_accruals`, `wallet_deposits`, `trades`, `bot_trades` (incl. `platform_priority_capture_lamports`).
4. **The referral tree**: `referrals.referred_by` goes SET NULL for the user's downline (19 users are referrers). The upline's future L2-L5 commissions from that subtree stop.
5. **Volume**: `tracked_wallet_trades` cascades through `tracked_wallets` (up to 7.58M rows for one user), plus up to 108k gate stats, 64k snapshots and 70k bot_trades, all in one transaction.
6. And it **leaves behind** every FK-less table: AI chats and memory, notifications, trade_audit, user_positions and so on.

**Deleting a user's bots** through the existing `DELETE /bots/{id}` (`crates/st-api/src/routes/bots.rs:3363-3393`, router `crates/st-api/src/router.rs:383`) CASCADEs `fee_ledger` (revenue), `bot_trades`, `bot_tx_attempts`, `bot_withdrawals` and `tuner_runs`, and explicitly removes `bot_funding` and the retired `bot_wallets` row. It leaves orphans in `bot_notifications`, `ai_interactions` and `ai_conversations`. **Prod evidence (V, aggregates):** 855 `rakeback_accruals` rows with source='bot' reference fee_ledger ids that no longer exist. That is 327,937,007 lamports (about 0.328 SOL) of platform fee records destroyed while the accruals survived with `bot_id` NULL. 62 distinct deleted bot ids are still visible through notifications.

**Required delete ordering** (from the FK actions):
tuner_runs before ai_interactions (NO ACTION); arena_clone_origins before bots; bot_funding and bot_wallets before bots (or keep the bots row); ai_conversations cascades interactions and sessions.

---

## 4. Immutability and grants (V)
- Owner of all tables is `postgres`, and the app role is `postgres` (BYPASSRLS, owner). Nothing stops the app deleting anything.
- Triggers: `system_flags_no_delete`/`_no_truncate` (singleton guard); `ai_models`/`ai_providers`/`ai_model_sets` refuse-disable (UPDATE only); `bot_config_history.trg_tuner_foreign_config_write` (AFTER INSERT/UPDATE OF status). No row-delete guard on any user table.
- `pg_policies`: none. `pg_rules`: none. RLS: disabled on all 99.
- Roles: `st_support_ro` has SELECT on all (st-support product reads). `anon`/`authenticated`/`service_role` have full DML, and PostgREST exposes `public` (see the security surprise).

## 5. Uniqueness on identity values and re-signup collisions (V)
Auth resolution (`crates/st-users/src/auth.rs:138-296`) runs in this order: (1) `get_by_privy_user_id`; (2) `get_by_wallet(wallet_address)`, then link the DID (only if Privy says the wallet is linked); (3) INSERT with `ON CONFLICT DO NOTHING` and a re-read by DID (`crates/st-db/src/repo_users.rs:670-706`).
| identity | constraint | tombstone consequence |
|---|---|---|
| users.privy_user_id | `idx_users_privy_user_id` UNIQUE partial WHERE NOT NULL (`migrations/20260601000001_users_privy_identity.sql:18`) | If kept, a returning Privy user **logs straight into the tombstone**. Must NULL. |
| users.wallet_address | `users_wallet_address_key` full UNIQUE, NOT NULL (`migrations/20260405_000001_initial_schema.sql:10`) | If kept (DID nulled), step 2 **re-links the new DID to the tombstone**. If kept and the insert races, the ON CONFLICT swallow plus a failed DID re-read gives a 500 "concurrent signup conflict". Must be a unique sentinel such as `deleted:<uuid>`. Code that parses every users.wallet_address as a Pubkey must tolerate it (I). |
| users.privy_did | `users_privy_did_key` UNIQUE partial (`migrations/20260604000001_users_privy_did.sql:13-15`) | 0 populated in prod; NULL it anyway |
| users.username | `idx_users_username` UNIQUE partial (lowercased) | If kept, the name stays taken. If released, someone else can take it and **inherit incoming referral links** (username is the referral code). Policy question. |
| users.x_user_id | `idx_users_x_user_id` UNIQUE partial (`migrations/20260817000001_users_x_identity.sql:31`) | If kept, re-verifying the X account gives 409 "already linked" (`repo_users.rs:846-856`). Must NULL. |
| users.email | none (7 duplicate groups today) | no collision; but `tier_claim_grants` and `login_whitelist` key off the email value |
| privy_wallets.address / .privy_wallet_id | UNIQUE constraints | Retaining them collides if the same Privy wallet re-appears (the Privy account was not deleted) |
| managed_wallets.address, bot_wallets.address, bot_wallets.privy_wallet_id | UNIQUE | same; bot wallets are per-bot and new on re-signup (I) |
| session_wallets.address | PK | retained, it blocks re-enrolling the same browser key |
| referrals.code | UNIQUE (uuid prefix) | the new user gets a new uuid, so no collision |
| tier_claim_grants (email, campaign) | UNIQUE index | the retained claimed row blocks a second claim, by design |
| login_whitelist (kind, value) | UNIQUE index | keeping the row lets the person back in (policy) |
| user_shares.tweet_id | UNIQUE | if retained, the same tweet can't be re-rewarded |

## 6. st-ai (Python) writes (V)
Pool: asyncpg on `st_ai_database_url` (`crates/st-ai/src/st_ai/settings.py:32`), the same prod DB.
- `ai_conversations` INSERT/UPDATE (`crates/st-ai/src/st_ai/db/conversations.py:93,216,227,248,258,266,277`)
- `ai_sessions` INSERT/UPDATE/DELETE (`db/interactions.py:349,379,585`; `db/sessions.py:218,254,278`)
- `ai_interactions` INSERT/UPDATE/DELETE (`db/interactions.py:465,567,661,705`; `db/sessions.py:298`)
- `ai_idempotency_keys` INSERT/UPDATE (`db/writes.py:818,878`)
- `user_ai_memory` UPSERT (`db/writes.py:935`)
- `bots` UPDATE config/name (`db/writes.py:708,908`) and `bot_config_history` INSERT (`db/writes.py:721`)

None of the AI tables has an FK to users. This is deliberate (`migrations/20260821000001_per_bot_chat_history_expand.sql:372`: "no FK, matching ai_conversations.user_id and the rest of the AI tables"). The st-ai tests `DELETE FROM users` (`crates/st-ai/tests/test_db_writes.py:202`), which orphans AI rows in test DBs as well.

## 7. Soft-delete and disable conventions in the schema (V)
There is no `deleted_at` anywhere. The existing conventions:
- `ai_conversations.archived_at` (soft delete)
- `bots.state='archived'`
- `bot_wallets.state='retired'` + `retired_at`
- `privy_wallets.retired_at` (agents role only, `migrations/20260805000004`)
- `bot_tuners.paused_at/detached_at`
- `arena_entrants.withdrawn_at`
- `enabled` booleans on login_whitelist, tracked_wallets, alerts, copy_targets, sniper_configs, admin_users, ai_models/providers
- `tier_claim_grants.claimed_at` latch
- Access control: `login_whitelist` (default deny, enforced on `/auth/privy` and `/auth/refresh`) and `users.live_trading_enabled`

There is no user disable or ban flag.

## 8. Highest-sensitivity free text (FT)
- `user_ai_memory.facts`
- `ai_interactions.user_message / assistant_text / thinking_text / tool_calls / working_draft_before`
- `ai_sessions.summary / title / working_draft`
- `ai_conversations.title / working_draft`
- `tuner_runs.analysis / trade_theses / research_note` (LLM prose about the user's bot)
- `bots.name`, `bot_config_history.change_note`
- `tracked_wallets.label / group_name`, `tracker_groups.name`, `session_wallets.label` ("Chrome on Victus")
- `user_settings.ui_prefs`, `alerts.config`
- `bot_trades.rationale`
- Copies: ops `ChatTurn` / `ChatDaySummary` / `ChatIssueOccurrence.evidence` / `DeskNote.body` / `DeskEmail.bodyText`

## 9. Open questions
1. Is the Privy user (and its embedded wallets) deleted as well? The answer decides whether wallet-registry rows can stay on the tombstone without breaking re-signup (address/privy_wallet_id UNIQUE plus plain INSERTs).
2. Legal retention for M/A tables (trades, bot_trades, fee_ledger, rakeback_claims, wallet_deposits, trade_audit): how long, and do wallet addresses count as personal data?
3. Unclaimed rakeback and referral balances: forfeit, or pay out in the preflight?
4. Referral tree: keep the tombstone as a pass-through node, or accept the SET NULL cut of other users' upline income? Release the username (the referral code) or keep it reserved?
5. login_whitelist: remove the user's email/wallet rows, which blocks re-signup?
6. AI spend history: keep ai_interactions and tuner_runs cost rows with the text blanked, or hard delete?
7. Should `fee_ledger.bot_id` / `fee_ledger.user_id` move from CASCADE to SET NULL or RESTRICT, and should `DELETE /bots/{id}` be fixed first? It is actively losing revenue records today.
8. The anon-key/PostgREST full-DML exposure needs an owner now, whatever happens with deletion.
