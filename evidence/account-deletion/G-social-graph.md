# G — Social graph: what OTHER users depend on / can see about a user, and what account deletion must do

Researcher G of 7. TRE-3503 (Delete my account). Read-only research.

- Backend: `/home/anand/TrenchersAI/st-wt-deldesign` @ `49d07600f` (origin/dev)
- Frontend: `/home/anand/TrenchersAI/fe-wt-deldesign` @ `ca4cb0ce`
- Prod aggregates: Postgres via the read-only Supabase MCP (prod project), counts only, taken 2026-09-12.
  After five queries, further prod reads (one more Postgres query and a Redis `ZCARD` via `kubectl exec`) were **denied by the auto-mode permission classifier**, so Redis leaderboard sizes are INFERRED from Postgres (see §6).

Tags: **VERIFIED** = read in code/schema or measured; **INFERRED** = reasoned, not directly observed.

---

## 0. TL;DR

1. **Hard delete (`DELETE FROM users`) is the wrong primitive for this area, and today it cannot run anyway.** The FKs sever the referral graph (`referrals.referred_by ON DELETE SET NULL`), CASCADE-delete the upline's referral earnings sourced from D, and CASCADE-delete D's `fee_ledger` revenue history. That breaks the `referral_paid_never_exceeds_earned` accounting invariant for any upline who already claimed. It is also blocked outright by `bot_wallets.user_id` (no ON DELETE, which means NO ACTION) and by the RESTRICT FKs on `bots`. The `bot_wallets` migration says this on purpose: users are "undeletable while a wallet row exists". Use a **tombstone** instead: keep `users.id`, add `deleted_at`, scrub PII.
2. **Referral recommendation: keep every edge (D's own `referrals` row and D's downline's `referred_by = D`) and exclude D as an EARNER in `select_commissions` by treating D's slot like the trader's.** The skipped level is then *consumed*, not shifted, which the existing pure function and its tests already define. D earns nothing. D's upline keeps exactly the L2..L5 it earned before. D's downline is unaffected. D's L1 slice goes to the treasury. Nobody is promoted into a higher tier, and the solvency ceiling (44.5% / 59.5%) still holds.
3. **Retire D's username permanently.** Store a keyed hash in a `retired_usernames` table checked by `PUT /me/username`, `GET /username/{u}/available` and `resolve_referrer`, then NULL `users.username`. Referral codes resolve **at signup time**. If the handle were freed, a squatter would capture every future signup from D's in-the-wild `/r/<handle>` links and earn 35–50% of those users' net fees. Renames already free handles instantly today, with no history, so the same hole exists now without deletion.
4. **Gamification writers only guard `is_system`, and only in some places.** Ancestors are never checked (`add_referral_gold`, `referral_earnings.accrue`, leaderboard `record_gold` for referrers). Share rewards, bot_points, volume rollup and the signup perk are not guarded at all. All of them UPSERT, so on a tombstone they would recreate `user_points` rows and re-add D to the leaderboards after a ZREM. Add one exclusion predicate (`is_system OR deleted_at IS NOT NULL`) at every writer **before** removing D's leaderboard entries.
5. **Leaderboards store only UUIDs.** The FE shows a truncated UUID (`434e…c5d5`), never a name. Deletion must `ZREM` D from every `leaderboard:*` key: 3 boards × daily/weekly/monthly/alltime, plus not-yet-expired past-period keys. The alltime key never expires.
6. **The one surface where another user sees D's identity is the upline's referrals table.** `GET /gamification/referrals` returns the downline's **email** first, then username, then wallet. The share-card PNG (public Azure blob) also has display_name/@username baked into the pixels. There are no public profile pages, no chat, and no social feed.
7. **Prod scale is tiny.** 101 of 1,979 users have an upline and 19 have a downline. The max chain depth is 2, and only 3 users sit mid-chain (the only case where severing would hurt an upline). There are 6 `referral_earnings` rows (about 0.0144 SOL) and 3 users have been paid referral SOL. Arena has 0 entrants and 0 clones in prod. Copy-trade has 0 targets.

---

## 1. Referral graph

### 1.1 Schema (VERIFIED)

| table | columns / keys | FK behaviour on `DELETE FROM users` |
|---|---|---|
| `referrals` | `user_id PK → users`, `code TEXT UNIQUE` (legacy 8-hex of uuid), `referred_by → users` | `user_id` **CASCADE**, `referred_by` **SET NULL** (`migrations/20260405_000001_initial_schema.sql:112-116`) |
| `referral_earnings` | PK `(earner_id, source_user_id)`, `level 1..5` (fixed at first accrual), `commission_lamports ≥0`, `points` | **both** `earner_id` and `source_user_id` **CASCADE** (`migrations/20260801000002_referral_earnings.sql:23-25`) |
| `users.username` | `TEXT`, partial UNIQUE `idx_users_username WHERE username IS NOT NULL` | n/a (`migrations/20260602000001_add_username_to_users.sql`) |
| `rakeback_claims.referral_lamports` | referral part of each payout | `user_id` CASCADE (`20260801000001_rakeback_claims.sql:20`) |
| `fee_ledger` | revenue; `user_id`, `bot_id` | **CASCADE** (`20260427000001_bots_and_admin.sql:226-230`) |

### 1.2 How a referrer is resolved at signup (VERIFIED)

- The username **is** the referral code. The FE `/r/:code` page (`src/pages/referral-capture-page.tsx`) only stores the lowercased, validated code in `localStorage["trenchers.referral"]` and redirects to `/` (`src/lib/referral.ts:38-58`). It makes no server call. The code sits in localStorage until the next `POST /auth/privy` consumes it, which can be weeks later.
- Backend `resolve_referrer` does an exact-match `users.username = $1` lookup (`crates/st-api/src/routes/auth.rs:45-55` → `crates/st-db/src/repo_users.rs:659-668`). It has **no `is_system` / deleted filter**.
- `register_with_referrer` runs on **every** sign-in and does `INSERT … ON CONFLICT (user_id) DO NOTHING` (`auth.rs:305-320`, `crates/st-db/src/repo_gamification.rs:481-493`). So an account that already has a `referrals` row, even with `referred_by = NULL`, is **never re-attached**. An account with **no** row gets one, with whatever code arrives on that sign-in.
- The signup perk (`referral_perk::apply_signup_perk`, `auth.rs:321-345`, `crates/st-api/src/referral_perk.rs:131-136`) reads the referrer's `user_points` with no exclusion check. A Falcon referrer gives a Gold start. A Falcon **Plus** referrer gives a **permanent Diamond floor**.

**Consequence for (c):** a new signup via D's old link attaches to D whenever D's username still resolves, i.e. when a tombstone keeps it. It attaches to **whoever holds that handle at signup time** when the handle is freed and reused. Two things are required: `resolve_referrer` must not resolve a deleted user, and the handle must be retired (§5). If D was Falcon Plus, a tombstone that still resolves would keep handing out permanent Diamond floors (INFERRED from `referral_perk.rs:131-136`: no guard).

### 1.3 Commission chain walk (VERIFIED, `crates/st-gamification/src/referral.rs`)

- Rates: L1 35% (50% if the **direct** referrer's effective rank is Titan/"Falcon"), then L2 5%, L3 3%, L4 1%, L5 0.5% (`:31-39`, `:47-49`, `:63-69`). They apply to the **net** fee, after the trader's rakeback (`trade_hooks.rs` `credit_trade`, doc `st-gamification.md:393-420`).
- Guard: `is_system_user(trader_id)` returns no commissions (`:275-278`). That is the **trader only**. **Ancestors are never checked.**
- Walk: up to 5 sequential `find_referrer` lookups (`referrals.get_by_user(x).referred_by`), which stop at the first missing row or NULL (`:283-291`, `:398-405`).
- Direct-referrer rank: one `user_points` read of `chain[0]` (`:304-320`).
- `select_commissions` (pure, `:433-459`) keeps a `credited` set seeded with the trader. For each level it pays the level's rate unless the id was already credited. **A skipped level is CONSUMED, not shifted** (doc comment `:421-432`).
  - Test `select_commissions_never_pays_the_trader` (`:620-629`): chain `[trader, U1, trader]` pays U1 at **level 2** ("levels are consumed, not shifted down").
  - Test `falcon_boost_does_not_leak_when_level_1_is_skipped` (`:807-815`): when L1 is skipped, L2 still pays 5%, not the 50% boost.
  - Test `select_commissions_never_exceeds_the_tier_table_total` (`:683-709`): the ceilings are 44.5% and 59.5%.
- Per commission it writes three things (`:324-356`):
  1. `PgUserPointsRepo::add_referral_gold`, an **UPSERT** (`repo_gamification.rs:188-203`). No exclusion check, so it creates a `user_points` row for an earner who has none.
  2. `PgReferralEarningsRepo::accrue`, an **UPSERT** per (earner, source) (`repo_referral_earnings.rs:56-84`).
  3. `LeaderboardEngine::record_gold(referrer)`, a ZINCRBY on the overall board for all 4 periods (`leaderboard.rs:141-214`).
- Commission is best-effort and has **no reconciler**. Errors are swallowed and commission is lost (`referral.rs:299-303`, `trade_hooks.rs:281-289`).

### 1.4 Invariants that depend on the graph (VERIFIED, `crates/st-db/src/repo_accounting.rs`)

1. `rakeback_paid_never_exceeds_accrued` (`:244-262`)
2. **`referral_paid_never_exceeds_earned`** (`:264-281`): per user, `SUM(rakeback_claims.referral_lamports)` ≤ `SUM(referral_earnings.commission_lamports WHERE earner_id = user)`
3. `no_self_referral_commission` (`:283-300`)
4. `referral_within_netting_ceiling` (`:302-349`): platform-wide `ref_owed ≤ 64.5% × (revenue − rakeback_owed)`

The claim reservation re-derives referral claimable inside the INSERT (`repo_rakeback_claims.rs:125-141`). The display clamps with `accrued.saturating_sub(claimed).max(0)` (`routes/gamification.rs:530-540`).

### 1.5 Option analysis. Chain `U2 → U1 → D → C1 → C2` (U1 referred D, D referred C1, C1 referred C2)

| | Option A: **Sever** (hard delete, or delete D's row and NULL the downline's `referred_by`) | Option B1: **Keep all edges, exclude D as earner, level CONSUMED** (recommended) | Option B2: Keep edges, exclude D, level **SHIFTED** (compress) | Option C: Keep downline→D edges, delete **D's own** row (D→U1) |
|---|---|---|---|---|
| (a) D stops earning | yes | yes (select skips D) | yes | yes, only with the exclusion check |
| C1 trades: who is paid | nobody (C1's chain is empty) | D slot L1 consumed (treasury keeps 35%). The walk still passes through D, so U1 gets L2 5% and U2 gets L3 3% | U1 promoted to L1 35%, U2 to L2 5% | D slot consumed. The walk stops at D (no D→U1 row), so U1 and U2 get nothing |
| C2 trades | C1 L1 35%. U1 and U2 lose L3/L4 | C1 L1, D L2 consumed, U1 L3, U2 L4 (unchanged) | C1 L1, U1 L2, U2 L3 (U1 gains 3%→5%) | C1 L1, D consumed, U1/U2 nothing |
| (b) upline harmed? | **Yes.** U1/U2 permanently lose all income from D's subtree. On a hard delete, U1 **also loses already-accrued** `referral_earnings(source=D)` via CASCADE. If U1 claimed it, invariant #2 **fails** and their future downline income silently nets against the now-"over-paid" balance (claimable clamps to 0) | **No.** Identical to the pre-deletion income except D's own trades (which stop because D is gone) | No harm, but a **windfall**: U1 earns up to 7× more (5%→35%) from D's downline | Yes, same as A for the upline |
| (b) downline harmed? | Not financially (commissions are platform cost, not charged to traders). C1 loses the durable record behind any perk D conferred (the `referrals` row is "the only durable record of why a perk was granted", `auth.rs:330-333`) | No | No | No |
| Solvency ceiling | holds | holds (consumption only removes payees) | holds numerically, but breaks the documented "nobody is promoted into a higher tier" invariant (`st-gamification.md:275-278`, `referral.rs:427-432`) | holds |
| `referral_earnings.level` consistency | rows deleted | unchanged | **breaks**: `level` is fixed at first accrual (`referral_earnings.sql` comment), but the pair would now accrue at a different level's rate | unchanged |
| Gaming vector | none | none | **yes**: U1 refers a sock puppet D who recruits, then deletes D and gets promoted to L1 over D's whole downline | none |
| Code change | none (FKs do it), but hard delete is blocked (§7) | `select_commissions` gains `excluded: &HashSet<Uuid>` (or seed `credited` with it). Direct-rank read skipped when `chain[0]` is excluded. One batched lookup of chain flags per fill | new shifting logic plus a level-rewrite migration | same as B1, plus losing the upline, for no benefit |

**Recommendation: B1.** It is the smallest correct change and reuses semantics the pure function already has and tests already pin.

- Keep D's `referrals` row, since the walk must traverse D. Keep the downline edges. Keep `referral_earnings` rows in both directions: they are money obligations and settlement history.
- Exclude D at **selection**. Treat an excluded ancestor exactly like the trader in `credited`, so its level is consumed.
- Optionally fold the 5 sequential `find_referrer` calls into one recursive CTE that returns `(referrer_id, excluded)` per level. That replaces up to 5 round-trips plus the flag lookup with one query per fee-bearing fill (INFERRED improvement).
- New pure tests to add:
  - `excluded_direct_referrer_consumes_level_1`: `[D, U1]` pays U1 at L2 5%.
  - `excluded_direct_referrer_does_not_leak_falcon_boost`: `[D(Falcon), U1]` pays U1 5%, not 50%.
  - `excluded_mid_chain_ancestor_is_skipped`: `[C1, D, U1]` pays C1 L1 and U1 L3.
  - `excluded_ancestors_never_exceed_ceiling`.
- **As a trader**, D's in-flight fills that land after deletion (orders or bot legs mid-flight) should still pay D's upline. The fee was collected and the upline earned it. Keep the trader guard as `is_system` only, or decide explicitly (open question Q3).
- **(d) Someone taking D's freed username** would inherit no existing edge (edges are UUIDs, `referrals.referred_by`). They would inherit **future signups from D's links in the wild**, plus the right to confer a Falcon/Falcon Plus perk on those signups if they hold that tier. That is a direct commission hijack. It is not acceptable, so retire the handle (§5).

### 1.6 Re-signup interaction (INFERRED, flag for the identity/re-signup researcher)

If the deleted person can create a fresh account with the same Privy DID, email or X account, the new account gets:

- A **fresh `referrals` row with a new referrer.** This moves the person from U1's downline to someone else's.
- A **fresh signup perk.** Via a Falcon Plus link that is a permanent Diamond floor, which is impossible for an existing user today because the referrer is set once.
- Fresh quests (+1,200 pts) and fresh X-share rewards.

`tier_claim_grants` is already safe because the spent marker is kept by email and `claimed_by_user_id` is `ON DELETE SET NULL` (`20260829000001_falcon_tier_claim.sql:59-66`). Consider a `deleted_identities` table holding keyed hashes of DID, email and x_user_id. It could (a) re-attach the returning person to the same upline and (b) suppress the perk and quest re-grant.

---

## 2. Points / ranks / tiers / quests / streaks / rakeback / tier-claim grants

### 2.1 Storage (VERIFIED)

| data | where | FK on users delete |
|---|---|---|
| gold, trading_gold, referral_gold, rank, streak, freezes, best_tier, plus_tier(+kind, granted_by/at), tier_below_since | `user_points` (PK user_id) | CASCADE (`initial_schema.sql:123-129`) |
| per-day USD volume (tier basis) | `user_volume_daily` | CASCADE (`20260801000008_volume_tiers.sql:20`) |
| per-bot points / win rate | `bot_points` | CASCADE (`20260801000004_bot_points.sql:19-20`) |
| quest and X-share payouts | `user_quest_awards` (`quest_id` incl. `x_share:{id}`) | CASCADE (`20260710000001_user_quest_awards.sql:11`) |
| rakeback accrual (immutable) | `rakeback_accruals` | CASCADE (`20260801000007_rakeback_accruals.sql:30`) |
| payouts | `rakeback_claims` | CASCADE |
| referral SOL/points | `referral_earnings` | CASCADE ×2 |
| email-keyed tier grants | `tier_claim_grants` | `claimed_by_user_id` SET NULL. Email kept, so a re-signup cannot re-claim |
| leaderboards | Redis ZSETs (§3) | none. Survive any SQL delete |

### 2.2 Writers and their guards (VERIFIED unless marked)

| writer | file:line | op | exclusion guard today | recreates a row for a tombstoned D? | needs |
|---|---|---|---|---|---|
| `PointsEngine::award_trade` (+ leaderboard Manual/Overall) | `points.rs:207-259` | upsert user_points + ZINCRBY | `is_system_user` `:215` | yes, only if D still trades | extend guard |
| `award_trade_in_tx` | `points.rs:287-340` | same | `is_system_user_with_conn` `:295` | same | extend |
| `award_bot_points` (+ leaderboard Bots/Overall) | `points.rs:369-387` → `add_bot_trading_gold` `repo_gamification.rs:216-235` | UPSERT + ZINCRBY | `:379` | yes, in-flight bot close legs after deletion | extend |
| `PgBotPointsRepo::add_points` / `record_trade` | `repo_bot_points.rs:49,79` via `trade_hooks.rs:477-545` | UPSERT | **none** | yes | add |
| `PgVolumeRepo::add_volume` | `repo_volume.rs:42` via `trade_hooks.rs:152,530` | UPSERT | **none** | yes | add |
| `add_referral_gold` (**D as ancestor**) | `repo_gamification.rs:188-203` via `referral.rs:327-329` | UPSERT | **none** (only the trader is checked) | **yes, on every downline fill** | handled by B1 exclusion |
| `referral_earnings.accrue` (D as earner) | `repo_referral_earnings.rs:56-84` | UPSERT | none | yes | handled by B1 |
| `record_gold` for referral commissions | `referral.rs:347-355` | ZINCRBY overall | none | **re-adds D to the leaderboards** | handled by B1 |
| quest claim | `repo_gamification.rs:538-584`, leaderboard `routes/gamification.rs:425-440` | INSERT…WHERE NOT is_system, UPSERT, ZINCRBY | `is_system` predicate `:556` | only via D's own session (in flight) | extend |
| X-share reward (share watcher, leader task, 2-min polls, 10-min window) | `repo_user_shares.rs:288-313` via `share_watcher.rs:458-461` | quest_awards insert + user_points UPSERT | **none** | **yes**: a share posted just before deletion pays out afterwards | add guard, or expire D's `watching` shares at deletion |
| rakeback accrual (fill path + 60s sweep) | `repo_rakeback_accruals.rs:101-107` | INSERT…WHERE NOT is_system | `is_system` | no | extend (see the sweep caveat below) |
| `ensure_row_with_conn` (tier-claim, plus-grant, referral perk) | `repo_gamification.rs:340-349` | INSERT…SELECT FROM users ON CONFLICT DO NOTHING | none | yes, if an admin or the perk path targets D | add |
| tier pass (6h) | `tier_job.rs:33-100`, `repo_volume.rs:95-111` | iterates `user_points` rows, row-locked resolve | none | no (only touches existing rows) | skip deleted (noise) |
| signup perk (D as referrer) | `referral_perk.rs:131-136` | writes the new user's floor | none | n/a | `resolve_referrer` must not resolve D |

**Design recommendation (INFERRED):**

- Add `users.deleted_at` and one SQL/Rust predicate, `is_excluded := is_system OR deleted_at IS NOT NULL`. Swap it into the 6 existing `is_system` guard sites and add it to the 5 unguarded writers above.
- **Do not reuse `is_system = TRUE` for deleted users.** `is_system` also hides rows from the ops user list and count (`repo_users.rs:520-526`, `:564-570`) and `admin_privy` totals (`admin_privy.rs:99-119`). Support and audit need to see deleted accounts, and the column comment says "never a person" (`20260909000002_arena_platform.sql:24-25`).
- Delete D's `user_points`, `bot_points`, `user_volume_daily` and `user_quest_awards` only **after** the guards are live. Otherwise an in-flight write recreates them.

**Rakeback sweep caveat (VERIFIED code, INFERRED impact).** The sweep lists unaccrued fees with an anti-join and `ORDER BY f.id LIMIT 500` (`repo_rakeback_accruals.rs:200-222`, `:246-272`, `rakeback_sweep.rs:29,45-90`). A guard that makes `insert_once` write **nothing** (the current `is_system` pattern returns `None`) leaves the fee "unaccrued" forever. It is then re-listed every 60s at the head of the queue. With ≥500 such rows the sweep starves for every user. For deleted users, prefer booking a **0-rate accrual** (`rate_bps = 0`, `accrued = 0`) so the anti-join clears. The same latent issue applies to `is_system` fees, though house entrants are paper, so it is likely dormant.

---

## 3. Leaderboards (VERIFIED, `crates/st-gamification/src/leaderboard.rs`)

- **Keys:** `leaderboard:{board}{period}` (`:83-95`).
  - board ∈ {`` (overall), `manual:`, `bots:`}
  - period ∈ {`daily:YYYY-MM-DD`, `weekly:GGGG-Wnn`, `monthly:YYYY-MM`, `alltime`}
- **TTL:** set by `EXPIRE` after **every** write: daily 2d, weekly 14d, monthly 62d, alltime none (`:198-210`). A past-period key therefore lives 2d/14d/62d after its **last** write. At any moment about 3 × (2 daily + 2–3 weekly + 2–3 monthly + 1 alltime), roughly 20–27 keys, may contain D (INFERRED).
- **Members** are the user UUID string. Scores are gold × 10^10 integers (`:171-196`). `record_gold_on` writes the population board **and** overall (`:148-159`).
- **Reads:** `get_top_on` returns `LeaderboardEntry{rank,user_id,gold}`, with no username join (`:231-266`). The API adds only the trading/referral split from `user_points` (`routes/gamification.rs:46-64`, `:291-303`), and the split is `null` when there is no `user_points` row. The FE renders `truncateUserId` like `434e…c5d5` (`src/components/rewards/rewards-leaderboard-panel.tsx:50-63`).
- **A deleted user left in place** shows as a truncated UUID with gold, and a `null` split once `user_points` is gone. It takes a rank slot on the public board (`GET /leaderboard/{period}` is unauthenticated) and in the alltime board forever.
- **Removal:** `SCAN MATCH leaderboard:*` then `ZREM <key> <uuid>` on each. Or enumerate the deterministic set of today/yesterday, this and the last 2 ISO weeks, this and the last 2 months, alltime, × 3 boards. SCAN is more robust. There is no existing ZREM for leaderboards (grep).
- **Re-add risk:** every `record_gold*` caller (points.rs:259/340/387, referral.rs:348, gamification.rs:433) can re-add D after the ZREM. Order the steps like this: (1) exclusion guard live and `deleted_at` set; (2) bots stopped, orders cancelled, sessions revoked; (3) ZREM; (4) ZREM again from a delayed or idempotent janitor pass to catch in-flight writes.

---

## 4. Public and other-user surfaces

| surface | what others see / depend on | what deletion must do | writers to guard |
|---|---|---|---|
| **Upline's referrals table** `GET /gamification/referrals` | D's **email** if linked, else username, else wallet; plus joined_at, level, points, SOL (`routes/gamification.rs:544-550`, `:690-717`; `repo_referral_earnings.rs:102-124` JOINs `users`; FE `rewards-referrals-table.tsx:25-31`). Pre-existing: every upline sees their downline's emails | Keep the rows (money). Render identity as "Deleted user" when `deleted_at` is set, and do not emit the tombstone's sentinel `wallet_address` (it is NOT NULL UNIQUE) | `accrue` (B1) |
| Upline's `total_referrals` count (`GET /gamification/referral`) | count of `referred_by = U1` (`repo_gamification.rs:496-504`) | Unchanged under B1 (D stays counted). Drops under A | none |
| Public leaderboards | truncated UUID + gold | ZREM across all keys (§3) | all `record_gold*` |
| `/r/<handle>` links in the wild | resolved to a user at the visitor's signup (§1.2) | NULL `users.username` and retire the handle. `resolve_referrer` must skip deleted users (defence in depth) | `resolve_referrer`, `apply_signup_perk` |
| Share cards `/s/:id` + poster PNG | public Azure blob `trenchsharesgwc01/social-media-post/{id}`. PNG has **display_name/@username baked in** (`src/lib/profit-share-poster.ts:95-114`). `/s/:id` HTML is edge-cached `s-maxage=31536000, immutable` (`api/s.ts:113-115`). X caches the card itself | **Before** deleting `user_shares` rows (the only index from user to share ids, CASCADE `20260801000010_user_shares.sql:24`), DELETE each blob. Purge Vercel cache for `/s/{id}` (or accept that the cached HTML points to a now-404 image). Tweets on X are the user's own and out of our control. **No component currently holds a delete-capable credential.** st-api does anonymous HEAD only (`share_watcher.rs:19-20`, `:523`). The FE function holds a create+write SAS (`api/share/pnl.ts` header) (INFERRED: new SAS with `d` or a managed identity is needed) | share-reward watcher |
| `user_shares.tweet_author_id/handle` | D's X identity at verification | scrub, or delete with the rows | — |
| Arena public board / entrant detail | `clone_count` per entrant = `COUNT(arena_clone_origins)` (`routes/arena.rs:710`, `repo_arena.rs:1504`). Aggregate, no identity. Entrants are owned by the `is_system` house user, so **no user's bot is ever the source of a clone**. Clones are users' own bots with provenance pointing to house entrants (`20260909000002_arena_platform.sql:151-164`, `docs/architecture/arena.md:93-102`) | Keep origin rows on D's archived bots (count unchanged) or delete them (count drops). Either is fine. `arena_clone_origins.bot_id` is **ON DELETE RESTRICT**, which blocks any hard delete of D's bots | — |
| Copy-trade targets | `copy_targets.target_wallet` TEXT with no link to users (`initial_schema.sql:99-105`). Others copying D's **wallet** is copying public chain data | nothing for others' rows. D's own rows are D's data | — |
| Tracked wallets / tracker trades | `tracked_wallets(user_id, wallet)`, trades FK to the tracker row (`20260603000002`, `20260608000001`). There is no join from a tracked wallet to `users` anywhere (grep of `JOIN users` outside the users/accounting repos) | Do **not** touch other users' trackers of D's address: it is their data about public chain activity | — |
| Watchlist count (public) `/watchlist/{mint}/count` | aggregate | D's rows cascade, count drops | — |
| X top-subscriptions | aggregate per handle | D's `x_subscriptions` cascade | — |
| Chat / terminal rooms / social | **none exist.** `terminal-rooms.md` is a market-data WS room engine. There are no chat or room tables in migrations. The TradingView avatar identity resolves KOLs only (`src/lib/tradingview/marks-avatar-identity.ts:9-27`) | — | — |
| Public profile pages | **none.** The FE router has no profile or user route (`src/main.tsx` routes: `/r/:code`, `/arena*`, app routes only) | — | — |
| Third parties that other people see | Chatwoot/Discord support threads and analytics identify with username (`src/components/chatwoot-bridge.tsx`, `analytics-bridge.tsx`) | out of scope for G, flag to the relevant researcher | — |

---

## 5. Username / X handle reuse

**Rules (VERIFIED).**

- 3–20 chars, `[a-z0-9_]` (`crates/st-common/src/validation.rs:27-60`). The route lowercases input (`routes/users.rs:309-313`). The partial UNIQUE index enforces uniqueness among non-NULL values.
- There is **no reserved-word list**: `admin`, `support`, `trenchers` and `official` are all claimable (validation.rs tests `:760-795`).
- **Renames are unrestricted and free the old handle immediately** (`update_username` is a plain UPDATE, `repo_users.rs:726-740`). There is no history table.
- Availability: `GET /username/{u}/available` = `get_by_username(u).is_none()` (`routes/users.rs:336-351`).
- X: `x_user_id` has a partial UNIQUE index. `x_username` is display only (`20260817000001_users_x_identity.sql`). If a tombstone keeps `x_user_id`, that X account can never re-verify on any account (409).

**Where a username is seen by others:** the upline's referrals table (when D has no email), the share-card PNG, and links in the wild. The leaderboard shows no names.

**Options.**

| policy | pros | cons |
|---|---|---|
| Free immediately (NULL it) | trivial | Squatter captures future signups from D's links (35–50% L1 commission, and Falcon perks if the squatter is Falcon). Impersonation on shares and links. Already possible via renames today |
| Quarantine N days (e.g. 90), then free | handles cooling-off regret; name returns eventually | needs a holds table anyway. Links in the wild do not die in 90 days, so the hijack only moves later |
| **Never reuse (retire)** | kills the link hijack and impersonation permanently. Cost is negligible: 1,497 handles taken of a namespace of ~37^20 | the handle is lost forever; must store *something* to enforce it |

**Recommendation: retire permanently.**

- Store `HMAC-SHA256(server_pepper, username)` in `retired_usernames(hash PK, retired_at, reason)`. This is not the plaintext: the handle is a pseudonym, and the pepper stops trivial dictionary reversal.
- Check it in `set_username`, `username_available` and `resolve_referrer` (resolve to None).
- NULL `users.username` on the tombstone. Do not write a sentinel: any sentinel must itself satisfy `validate_username`, or it collides with the partial unique index semantics.
- Also NULL `x_user_id`/`x_username`/`display_name` so the same X account can be linked again later. A keyed hash of `x_user_id` may be kept if the re-signup anti-farming design (§1.6) wants it.
- Separately and optionally: apply a 30–90 day hold to **renames** too. The link-hijack hole exists today without deletion. Also add a small reserved list.

---

## 6. Prod aggregates (VERIFIED, Supabase MCP, 2026-09-12)

| metric | value |
|---|---|
| users (of which `is_system`) | 1,979 (1) |
| users with username / verified X / display_name | 1,497 / 197 / 1 |
| `referrals` rows / users with **no** referrals row | 1,977 / 2 |
| users with an upline | **101** (5.1%) |
| users with a downline (distinct referrers) | **19** (all 19 still have a username, so all their links are live) |
| direct-downline size distribution (referrers → referees) | 1: 7→7 · 2–3: 6→13 · 4–10: 3→23 · 11–30: 2→25 · 31+: 1→33. Median 2, max **33** |
| users with a grandparent (depth 2) / depth ≥3 | 11 / **0**, so max chain depth = 2 |
| mid-chain users (have both upline and downline) | **3**. The only ones whose severing would cost an upline |
| self-referrals | 0 |
| `referral_earnings` rows / earners / sources / levels | 6 / 4 / 6 / all level 1 |
| total referral commission accrued | 14,431,360 lamports (~0.0144 SOL) |
| users with nonzero referral SOL | 4 |
| users paid referral SOL (confirmed/sent claims) | 3 users, 3 claims |
| users with `referral_gold > 0` | 4 |
| `user_points` rows / with gold > 0 | 788 / 301 |
| Falcon/Falcon-Plus users **with downline** (their links confer perks) | 9 |
| permanent-floor holders / Falcon Plus / perk-granted floors (`referral-falcon-plus`) | 4 / 3 / 1 |
| `tier_claim_grants` redeemed | 273 |
| `user_shares` / users / verified; `x_share:` quest awards | 62 / 15 / 17; 17 |
| arena entrants / clone origins / users with clones | 0 / 0 / 0 (arena not live in prod) |
| `copy_targets` (and ones targeting a user wallet) | 0 (0) |
| `tracked_wallets` / rows tracking **another user's** embedded wallet | 1,027 / 1 (1 distinct wallet) |
| users with `bot_wallets` (these block hard delete) | 133 (326 wallets) |
| `fee_ledger` rows (CASCADE on hard delete) | 100,891 |

**Leaderboard ZSET sizes: NOT MEASURED.** The prod Redis `kubectl exec` was denied. INFERRED upper bound for the alltime overall key: ≤ 301, the users with gold > 0 in Postgres. Referral gold only reached Redis from the referral-leaderboard change onward, so the Redis total can trail Postgres (`st-gamification.md:570-578`). The bots board is ≤ the distinct `bot_points` users.

---

## 7. Hard-delete blockers and side effects in this area (VERIFIED)

- `bot_wallets.user_id REFERENCES users(id)` with **no ON DELETE** (`20260803000002_bot_wallets.sql:15-20`). The comment says users are "undeletable while a wallet row exists". This affects 133 prod users.
- `bot_wallets.bot_id`, `bot_funding.bot_id` and `arena_clone_origins.bot_id` are **ON DELETE RESTRICT**, so the `users` → `bots` CASCADE fails.
- If forced, CASCADE/SET NULL would do the following:
  - sever the referral graph (§1.5 A);
  - delete the upline's `referral_earnings(source=D)`, which **fails invariant #2** for any upline that already claimed;
  - delete D's `fee_ledger` (rewriting platform revenue history and margin), `rakeback_accruals` and `rakeback_claims` (erasing the record of real SOL paid);
  - `tier_claim_grants.claimed_by_user_id` goes NULL, but the spent marker survives by email, which is good.

---

## 8. Top risks (ranked)

1. **Referral link hijack via a freed username.** Future signups from D's links attach to a squatter, who earns 35–50% L1 of net fees and can hand out Falcon perks. Fix: retire the handle; `resolve_referrer` skips deleted users.
2. **Tombstone without ancestor exclusion keeps paying D.** Every fill by D's downline would upsert `user_points` for D, accrue `referral_earnings` for D (claimable SOL owed to a deleted account) and re-add D to the leaderboards. Today the only guard is on the trader (`referral.rs:276`). Fix: B1 exclusion.
3. **Hard delete breaks accounting.** It causes an invariant #2 failure, lost upline accruals, and erased revenue/payout history. It also cannot execute for 133 users. Fix: tombstone.
4. **Resurrecting writers after cleanup.** Share-reward watcher, bot legs in flight, bot_points, volume rollup, `ensure_row_with_conn`: any of these recreate `user_points` or re-add D to the ZSETs after the ZREM. Fix: guards first, then cleanup, then a delayed second ZREM.
5. **PII shown to other users after deletion.** The upline's referrals table shows D's email/username/wallet. The share PNG shows the name in public blob storage, edge-cached for a year. No component holds a blob-delete credential.
6. **Re-signup farming.** A returning person re-attaches to a new upline (upline U1 loses them) and re-collects the perk (a permanent Diamond floor via a Falcon Plus link), quests and share rewards.
7. **Rakeback sweep head-of-line starvation** if the deleted-user guard follows the `is_system` "write nothing" pattern. Fix: book 0-rate accruals.
8. **Severing loses the perk's justification record** for referees who got a permanent floor from D (1 prod row).

---

## 9. Open questions

- **Q1.** Should the downline still be told who referred them? And should D's upline's "Deleted user" row keep showing points/SOL earned from D? B1 keeps the numbers; only identity is scrubbed.
- **Q2.** D's own unclaimed referral SOL: forfeit to treasury, or pay out in the funds preflight? This is the funds researcher's call. Under B1 D stops accruing immediately, but the existing `referral_earnings(earner=D)` rows are kept for settlement history.
- **Q3.** D's in-flight fills after deletion (orders or bot legs): should D's upline still be paid? Recommendation: yes, as the fee was collected. That means keeping the **trader** guard as `is_system`-only and excluding deleted users only as **earners**.
- **Q4.** Retire-forever vs. quarantine for usernames. Should renames also get a hold, given the same hijack exists today via renames?
- **Q5.** Is keeping the plaintext email in spent `tier_claim_grants` rows acceptable as anti-abuse retention? The redemption match is plain `=` on `lower(users.email)`, so hashing would need a code change.
- **Q6.** Share-card cleanup: who holds a delete-capable SAS or managed identity for `trenchsharesgwc01/social-media-post`? Do we purge the Vercel edge cache for `/s/{id}`?
- **Q7.** Should a deleted account's `referrals` row be visible to ops (audit), and should a support-driven "undo deletion" window exist? B1 makes undo trivial; A makes it impossible.
- **Q8.** Leaderboard sizes in prod Redis: re-run `SCAN leaderboard:*` + `ZCARD` with operator approval.
