# Adversarial Review — PostgreSQL Architecture Audit (rev 2)

**Reviewing:** `architect/database-architecture-audit.md` @ rev 2 (commit `1ba6e4c`, 670 lines)
**Review date:** 2026-08-31, measurements 14:40–18:20 UTC
**Scope:** **PostgreSQL only**, matching the audit. ClickHouse, Redis and object storage are out of scope.
**Method:** independent reconstruction from `~/TrenchersAI/solana-terminal` @ `2775e609`, verified against live production Postgres (read-only `SELECT` / `EXPLAIN`) and `origin/main` / `origin/dev`.
**Constraint:** no production state was changed; the audit document was not modified.

### Review history

| Rev | What happened |
|---|---|
| rev 1 (`be0d866`) | Multi-store audit; headline findings were ClickHouse |
| review 1 (`70721b0`) | Verdict **C — keep core, rework plan**; 3 headline findings contradicted, 2 Postgres misses found |
| rev 2 (`6712296`, `1ba6e4c`) | Rescoped to Postgres only; **every review-1 correction adopted**; new findings added |
| **this review** | Verifies rev 2, finds **one remaining miss that is the largest Postgres query in the system** |

---

## 1. Executive Summary

### Overall Verdict

# B — APPROVE WITH IMPROVEMENTS

Rev 2 is a genuinely good document. The rescope worked, every correction from review 1 was adopted and marked as auditable rather than quietly overwritten, and in several places it now goes deeper than my own first pass — the `Rows Removed by Filter` insight and the migration-guard analysis are both better than anything I wrote. Its central reframing — *"an idle aggregate with a slow tail is precisely the shape that hides user-facing latency"* — is correct and is the right lesson to carry forward.

It needs three corrections and one addition before execution. One of them is large.

### The one thing rev 2 still misses

**`FREE_BALANCE` — the per-bot spendable-balance query — is the highest-volume query in the database and appears nowhere in either revision.**

6,175,995 calls. ~2 calls/second measured live. `EXPLAIN` total cost 4,477.22, of which **3,150.14 (70 %) is a `Seq Scan` over `bot_tx_attempts` summing a column where 0 of 64,336 rows are non-zero.**

Rev 2's I3 asks exactly the right question — *"if attempt costs are never recorded, they are never deducted from free balance"* — and rates it P1. It never finds the query that would answer it. The answer is **yes, confirmed**, and the query is `crates/st-db/src/repo_bots.rs:1249-1266`. Finding it changes three of rev 2's conclusions (§3 below).

### Biggest correct findings in rev 2

1. **The two slow `bot_notifications` queries are real, diagnosed, and already fixed in `dev`.** I verified this independently: `origin/dev` carries **four** index migrations dated `20260831` that are absent from `origin/main`. Rev 2's framing — *"the action is a deploy, not a design"* — is correct and is the most actionable sentence in the document.
2. **`tracked_wallet_trades` at ~48–50 % of the database**, correctly promoted to the head of the retention list.
3. **`tracked_wallet_trades_pkey`: 77 MB, zero scans.** Excellent find, and the caution *"do not drop primary keys on `idx_scan = 0` alone"* is exactly right.
4. **I3 — the partial index no row satisfies.** Correct, and correctly rated the strongest schema finding.
5. **O1 — no Postgres latency metric of any kind.** Correct, and correctly identified as the *reason* the tail went unseen.
6. **Every review-1 correction landed**, including the ones that reduced the document's own severity ratings (S1 P1→P3, C1 P1→P2, C2 P1→P3, "don't add indexes" withdrawn). Auditing down is harder than auditing up.

### Biggest remaining problems

1. **`FREE_BALANCE` absent** — the #1 query by volume, 70 % dead cost, and an O(bot-history) scaling wall. §3.
2. **The §13 growth model has two tables swapped and one understated 7×.** Measured directly from timestamp columns, twice, at 24 h and 7-day windows. §4.1.
3. **I2 undercounts wasted index by ~2×** — it misses `idx_tracked_wallet_trades_observed_live`, **136 MB for 189 scans**, the second-largest wasted index in the database. §4.2.
4. **59 GB of temp-file spill (596 MB/day) is absent from the document.** §4.3.

### Highest-risk recommendation in rev 2

**Phase 1 "deploy the `dev` migrations" — four new indexes on `bot_notifications`, a table rev 2's own I1 already measures at 43 % index.**

The migrations are well-reasoned and I endorse shipping them. But rev 2 rates index write amplification P2 (Risk #5) and then, in its first action, adds four indexes to the second-largest table without connecting the two. Migration `…000003` plans to retire `idx_bot_notif_user_bot` after a week of `pg_stat_user_indexes` evidence — that discipline is right and should be applied to **all** of them, with the follow-up scheduled, not implied. §5.

### Most important measurement still missing

**Per-query attribution of the 59 GB temp spill.** `log_temp_files` is off, `track_io_timing` is off, and 596 MB/day of sort/hash spill is unattributed. It is the one live signal that could still be hiding a query neither revision has found — exactly as the `bot_notifications` tail was hiding inside an idle aggregate.

### Top 5 actions (revised)

| # | Action | Why |
|---|---|---|
| 1 | **Confirm `cost_lamports` is not pending, then delete the `bot_tx_attempts` term from `free_balance_query!`** | 70 % of the top query's plan cost and 6.4 M sequential scans, in one edit. Also answers I3's open accounting question. |
| 2 | **Deploy the four `dev` migrations to `main`** | Rev 2 is right: already written, already reviewed, not in production. |
| 3 | **Correct the §13 growth model** before it drives retention sequencing | Two tables swapped, one understated 7×. |
| 4 | **Ship the sqlx latency histogram (O1)** | The reason findings 1–3 all needed hand archaeology. |
| 5 | **Enable `log_temp_files`** | 596 MB/day of unattributed spill. |

### What should NOT be done

- **Do not prune `bot_trades` before the running-balance work.** `FREE_BALANCE` derives every bot's spendable balance by summing that table's **entire** history. Deleting rows silently changes balances. This is the one recommendation in either document that can lose money if sequenced wrong, and neither revision states it.
- **Do not treat TRE-1850 as closing the 6.4 M sequential scans.** Dropping the dead index does not remove the `Seq Scan` — §3.3.
- **Do not drop `tracked_wallet_trades_pkey` on `idx_scan = 0`.** Rev 2 already says this; it is worth repeating.
- **Do not reset `pg_stat_statements` before validating the Phase-1 fixes.** Rev 2 puts the reset first; it destroys the evidence that identifies these queries.

---

## 2. Verification of Rev 2's Adoptions

Every correction from review 1 was checked against the live system. All landed.

| Review-1 correction | Rev 2 | Verified |
|---|---|---|
| Fleet ~104, not ~164; st-ws-server holds no Postgres connection | adopted, §2 diagram shows `= 0` | **CONFIRMED** — no `sqlx`/`st-db` in `crates/st-ws-server/Cargo.toml`, no `DATABASE_URL` in its manifest |
| st-api CPU saturation unsupported; HPA comment says 6 not 8 | adopted, struck through in §17 | **CONFIRMED** — CFS throttling 0.14–0.49 %; `hpa.yaml:33` says "back to 6" |
| C1 P1→P2, `pool.rs` misquoted | adopted with the correct quote | **CONFIRMED** — `pool.rs:27-31` |
| C2 P1→P3; `statement_cache_size=0` *is* set | adopted | **CONFIRMED** — `crates/st-ai/src/st_ai/db/pool.py:43` |
| S1 P1→P3, scoped to `bot_sell_claims` | adopted | **CONFIRMED** — measured row counts |
| Dead-tuple percentages need magnitudes | adopted, rescaled | **CONFIRMED** — 1,137 dead tuples on 24 MB |
| "Don't add Postgres indexes" withdrawn | adopted | **CONFIRMED** — and acted on, in `dev` |
| `tracked_wallet_trades` is ~half the DB | adopted as D2, promoted to head of retention | **CONFIRMED** — 1,909 MB of 3,824 MB = 50.1 % |
| Two `bot_notifications` indexes needed | adopted **and shipped to `dev`** | **CONFIRMED** — four migrations on `origin/dev`, none on `origin/main` |

Two numeric differences are *not* errors and rev 2 should say so rather than presenting one as a correction of the other:

- **§1 throughput:** rev 2 shows "202 q/s (review: 186 q/s)" and "97 ms/sec (review: 74 ms/sec)". These are **two samples of the same idle system**, taken hours apart, not a disagreement. My delta today reproduced 186 q/s / 74 ms/s. Both support the same conclusion.
- **§11 locking:** rev 2 keeps rev 1's `332 calls / 1,855 ms`; I measure `343 / 1,795 ms`. Same phenomenon, later sample.

---

## 3. The Remaining Miss — `FREE_BALANCE` (CRITICAL)

### 3.1 What it is

`crates/st-db/src/repo_bots.rs:1249-1266` defines the per-bot spendable-balance formula once, in a macro, and pastes it into several statements. Centralising the formula is good engineering. The formula is the problem:

```sql
GREATEST(0,
  b.allocated_lamports
  + COALESCE((SELECT SUM(COALESCE(pnl_lamports,0) - fees_lamports)
              FROM bot_trades       WHERE bot_id = b.id), 0)
  - COALESCE((SELECT SUM(p.sol_cost)
              FROM bot_positions p  WHERE p.bot_id = b.id), 0)
  - COALESCE((SELECT SUM(cost_lamports)
              FROM bot_tx_attempts  WHERE bot_id = b.id), 0)
)::bigint
```

### 3.2 Volume — it is the largest query in the database

| queryid | Calls | Total time | Mean |
|---|---|---|---|
| `427581266926911800` | **3,896,975** | 53,544,349 ms | 13.7 ms |
| `8294601323778677967` | 1,475,618 | 9,659,392 ms | 6.5 ms |
| `6087197397155935133` | 803,402 | 1,260,249 ms | 1.6 ms |
| **Total** | **6,175,995** | **~64,500 s** | |

**Live delta over 91 s wall clock:** `427581266926911800` gained **182 calls and 1,878 ms → 2.0 calls/s at 10.3 ms mean.** This is not a cumulative ghost — it is running now. Against a whole-database busy-time of 74 ms/s, this one query is ~20 ms/s of it.

Rev 2's §9 correctly warns that cumulative totals mislead and insists on deltas. Applying that same discipline to the *call-count* column, rather than only the *time* column, surfaces this immediately.

### 3.3 The plan — and why TRE-1850 does not fix it

```
Index Scan using bots_pkey on bots b            (cost=0.28..4477.22)
  SubPlan 1  Aggregate over bot_trades          (cost=1319.98)  Bitmap Index Scan idx_bot_trades_bot
  SubPlan 2  Aggregate over bot_positions       (cost=   4.58)  Bitmap Index Scan bot_positions_pkey
  SubPlan 3  Aggregate over bot_tx_attempts     (cost=3150.14)  ← Seq Scan, Filter: bot_id = b.id
```

**SubPlan 3 is 70 % of the query's cost and can never change the answer:**

```sql
SELECT count(*), count(*) FILTER (WHERE cost_lamports > 0) FROM bot_tx_attempts;
--  64336 | 0
```

`SUM` over an all-zero/NULL column is always 0. The subtraction is a no-op.

It is a `Seq Scan` for the same reason rev 2's I3 identifies: the only `bot_id` index on that table is `bot_tx_attempts_bot_idx (bot_id) WHERE cost_lamports > 0`, whose predicate matches **zero rows**, so the planner cannot use it and scans all 64,336 rows instead.

**This query is the source of the 6,472,646 sequential scans on `bot_tx_attempts`.** The scan count and the call count match.

Therefore: **TRE-1850, scoped to dropping the index, will not remove those sequential scans.** The index is unusable *because* the column is empty; the scan happens *because* the query asks for the column. Dropping the index reclaims ~11 MB and some write cost and leaves SubPlan 3 untouched. Rev 2 lists TRE-1850 as the remedy for I3 without noticing this.

### 3.4 It answers rev 2's own open accounting question

Rev 2's I3 and Risk #3 raise *"if attempt costs are never recorded, they are never deducted from free balance… a possible silent accounting gap."*

**Confirmed.** The deduction term exists in the formula, executes on every call, and always evaluates to zero. Costs are computed into the balance and contribute nothing. Whether that is a bug depends on whether `cost_lamports` was ever meant to be populated — **which is a question for whoever owns the fee model, not something the repository answers.** That is the single most important thing to establish before touching this query, because it decides between two opposite fixes:

- If `cost_lamports` is **abandoned** → delete the term. 70 % cost reduction, 6.4 M seq scans gone.
- If `cost_lamports` is **pending** → populate it and index it properly. The accounting gap is then real and the performance problem is a symptom.

### 3.5 The scaling wall underneath

SubPlan 1 re-aggregates a bot's **entire** `bot_trades` history on every call. Measured: 498 bots, **max 55,816 trades for one bot**, mean 1,065. `bot_trades` grows ~29 k rows/day (7-day average) and has no retention.

So this query's cost rises monotonically with trade history, forever, at 2 calls/s. **That is the clearest scaling wall in Postgres, and it is a design wall, not a capacity one** — no tier upgrade fixes an O(history) aggregate.

This should replace or join rev 2's §18 "5× → hot set exceeds `shared_buffers`" as the leading future bottleneck. The `shared_buffers` projection is reasonable but is built on the growth rates corrected in §4.1 below.

**And it creates a hard ordering constraint neither revision states:** `bot_trades` cannot be pruned while `FREE_BALANCE` sums its full history, because deleting rows changes every bot's computed balance. Retention on `bot_trades` requires an incrementally-maintained running balance to exist first.

---

## 4. Corrections to Rev 2

### 4.1 §13 growth model — two tables swapped, one understated 7× (HIGH)

Measured directly by counting rows on each table's own timestamp column, at both 24-hour and 7-day windows:

| Table | Rev 2 says | Measured 24 h | **Measured 7-day avg** | Error |
|---|---|---|---|---|
| `bot_notifications` | 112,446/day | 27,907 | **23,652** | **4.8× over** |
| `bot_gate_stats` | 11,406/day | 112,928 | **90,627** | **7.9× under** |
| `tracked_wallet_trades` | 21,003/day | 562,051 | **144,612** | **6.9× under** |
| `bot_trades` | 43,122/day | 38,268 | **28,878** | 1.5× over |
| `portfolio_snapshots` | 3,369/day | 18,340 | **15,536** | 4.6× under |

`bot_notifications` (112,446) and `bot_gate_stats` (11,406) look **swapped** — 112,446 against my 112,928 for `bot_gate_stats` is plainly the same measurement attached to the wrong table. Rev 1 made this error and rev 2 carried it forward unexamined; review 1 flagged it and it was not picked up.

Use the **7-day averages**, not the 24-hour figures: `tracked_wallet_trades` shows 562 k in the last day against a 144 k weekly mean, so that day was a burst and the single-day number would overstate.

**Why it matters:** rev 2's growth model projects `bot_notifications` to ~2.0 GB in six months and makes it the leading grower. On the corrected rates it is the *slowest* of the three large tables per row, and `tracked_wallet_trades` — already 50 % of the database — is growing at ~6× the rate rev 2 assumes. That inverts the retention ordering the model implies, and it feeds §18's `shared_buffers` projection.

### 4.2 I2 undercounts wasted index by roughly 2× (MEDIUM)

Rev 2's I2 totals "~120 MB of index has answered zero queries". The full per-index breakdown for `tracked_wallet_trades` (1,012 MB of index on an 897 MB heap):

| Index | Size | Scans | Verdict |
|---|---|---|---|
| `tracked_wallet_trades_tracked_wallet_id_signature_key` UNIQUE `(tracked_wallet_id, signature)` | 367 MB | 9,620,839 | keep — idempotency key for the `ON CONFLICT` write path |
| `idx_tracked_wallet_trades_user_mint_time` `(user_id, mint, detected_at)` | 258 MB | 897,565 | keep — the 2026-08-25 fix |
| `tracked_wallet_trades_user_time_idx` `(user_id, detected_at DESC)` | 146 MB | 2,129,168 | keep |
| **`idx_tracked_wallet_trades_observed_live`** `(user_id, observed_live_at DESC) WHERE observed_live_at IS NOT NULL` | **136 MB** | **189** | **missing from rev 2 — the 2nd-largest wasted index in the database** |
| `tracked_wallet_trades_pkey` UNIQUE `(id)` | 80 MB | 0 | rev 2 has this (as 77 MB) |
| `tracked_wallet_trades_tracker_idx` `(tracked_wallet_id)` | 24 MB | 4 | rev 2 has this |

Corrected total for near-dead index on this table alone: **~240 MB across three indexes with 193 combined scans**, not ~120 MB.

Two additions to rev 2's guidance:

- **`tracked_wallet_trades_tracker_idx` is redundant *by construction*, not merely by observation** — it is a strict prefix of the `(tracked_wallet_id, signature)` UNIQUE index. It needs no waiting period; any lookup it serves, the UNIQUE index's leading column serves. Safe to drop now. 24 MB, and one btree insert removed per row at ~145 k inserts/day.
- **`idx_tracked_wallet_trades_observed_live` needs its caller identified before any decision.** 136 MB for 189 scans looks dead, but a low-frequency path can still be important. **UNKNOWN — requires a caller trace.**

### 4.3 59 GB of temp-file spill, unattributed (MEDIUM — absent from rev 2)

`pg_stat_database`: **8,801 temp files, 59 GB, since 2026-05-22 — an average of 596 MB/day**, roughly 7 MB per spill against a `work_mem` of 12 MB.

Something regularly sorts or hashes beyond `work_mem` and spills to disk. The `Sort`-before-`Limit` plan in rev 2's R1 and the multi-CTE accounting aggregate are both credible sources, but `temp_blks_written` is 0 for every shape I sampled, so **the spill is coming from somewhere neither revision has identified.**

The file count did not move between two reads minutes apart, so spill is bursty rather than continuous.

**Do not respond by raising `work_mem`.** At `max_connections = 160` a large `work_mem` is a memory-exhaustion risk, and rev 2's own §18 already names memory as the first wall. The right first move is `log_temp_files`, which names the queries directly.

### 4.4 Autovacuum: rev 2 rescales rev 1's error correctly but misses the one table that needs tuning (MEDIUM)

Rev 2's S2 is right to demolish rev 1's "88.8 % dead tuples" and right that autovacuum is working. But it concludes *"the genuinely actionable row is `bot_tx_attempts`"* and stops. There is one table where the default scale factor genuinely bites:

**`bot_gate_stats`: 1,175,834 live rows, 210,680 dead, 62,952,583 cumulative updates.**

With `autovacuum_vacuum_scale_factor = 0.2`, the vacuum threshold is `0.2 × 1,175,834 ≈ 235,000` dead tuples. The table sits **permanently just below its own trigger**, carrying ~18 % dead tuples indefinitely. A per-table `autovacuum_vacuum_scale_factor = 0.02` fixes it.

For contrast, and supporting rev 2's point: `wallet_balances` (111 M updates) carries 1,008 dead tuples; `tracked_wallets` (21 M updates) carries 848. Autovacuum is comfortably ahead there. **Percentages on small tables are noise; `bot_gate_stats` is the case where the absolute number is real.**

### 4.5 Three foreign keys with no supporting index (LOW — absent from rev 2)

| Table | FK column | Table size |
|---|---|---|
| `ai_interactions` | `collapsed_from_conversation_id` | 30 MB |
| `bot_trade_failures` | `bot_id` | 9,656 kB |
| `rakeback_accruals` | `bot_id` | 5,936 kB |

An unindexed FK means every `DELETE` on the parent sequentially scans the child to check the constraint. `DELETE FROM bots` is a live code path (`crates/st-db/src/repo_bot_wallets.rs:474, 1189, 1845`) with explicit FK-RESTRICT error handling, so these scans do happen. Small tables, trivial fix, but it belongs in the index audit.

### 4.6 Factual nits (LOW/INFO)

- **"125 tables"** counts every schema. The application owns **90** (`public`); the rest are Supabase-managed: `auth` 23, `storage` 8, `realtime` 3, `vault` 1. I1 states "261 indexes over 125 tables" but the 261 is a `public`-only count — the ratio mixes denominators. Say "90 application tables, 261 indexes".
- **`log_lock_waits` is already `on`.** §11 says identifying the lock holder "needs `log_lock_waits`" as though it must first be enabled. It is enabled; the waits should already be in the logs, which makes that `UNKNOWN` cheaper to close than the document implies.
- **`track_io_timing` is `off`** — worth stating in the observability section alongside O1, because it means `pg_stat_statements` carries no I/O time and `EXPLAIN (ANALYZE, BUFFERS)` reports no timing. It narrows what any future investigation can see.
- **Database size** is now 3,824 MB (rev 2 says 3,651 MB) — growth between samples, not an error. Worth dating the figure.
- **Mechanism nit in migration `…000004`:** its comment says the planner *"had no applicable index and seq-scanned all 1.58M rows"*. My `EXPLAIN` shows `Index Scan using idx_bot_notif_user_bot` with `Index Cond: (bot_id = …)` and a filter — a **full index walk**, not a sequential scan. Same "reads everything" outcome; different mechanism. Worth correcting so a future reader who sees `Index Scan` on a similar plan does not conclude it is therefore fine.

---

## 5. Review of the Four Pending `dev` Migrations

**Verified:** `origin/dev` carries four migrations absent from `origin/main`:

```
20260831000001_bot_notif_unread_recent_index.sql
20260831000002_bot_notif_user_id_desc_index.sql
20260831000003_bot_notif_user_bot_id_desc_index.sql
20260831000004_bot_notif_bot_mint_symbol_index.sql
```

**Assessment: ship them.** The analysis in these files is better than my own first pass. In particular, `…000002` and `…000003` identify something I missed entirely — `list_by_cursor` and `list_by_bot` order by `id` (the BIGSERIAL cursor) while every existing index sorts by `created_at`, so the planner falls back to scanning the primary key backwards and filtering. The observation that this cost hides under `Rows Removed by Filter` rather than `Actual Rows` is the sharpest diagnostic note in either document.

Two cautions:

**5.1 — `bot_notifications` will carry seven indexes on a 708 MB table already 43 % index.** Rev 2 rates index write amplification P2 (Risk #5) and then, as its first action, adds four. That is the right trade — the queries are seconds-long and the table takes only ~24 k inserts/day (7-day average, per §4.1, *not* the 112 k the document assumes) — but the two facts should be connected in the document rather than sitting in separate sections.

**5.2 — schedule the retirement pass, do not merely intend it.** `…000003` sets the right precedent:

> *"This makes `idx_bot_notif_user_bot` redundant… It is deliberately NOT dropped here: proving an index is dead needs prod evidence, not inference… check `pg_stat_user_indexes` a week after this lands."*

That discipline is correct and should be applied to the whole set — `…000001` and `…000002` overlap with the existing `idx_bot_notif_user_unread` in the same way. **Put a dated follow-up in the plan.** An intention recorded only in a migration comment is an intention that expires.

---

## 6. Revised Priority List

Changes from rev 2's §25 are marked.

| # | Action | Change |
|---|---|---|
| 1 | **Establish whether `cost_lamports` is abandoned or pending**, then either delete the `FREE_BALANCE` term or populate + index the column | **NEW — #1** |
| 2 | Deploy the four `dev` index migrations to `main` | rev 2 had this first; still top-tier |
| 3 | sqlx latency histogram + 3 pool exporters (O1/O2) | unchanged |
| 4 | Correct the §13 growth model before it drives retention sequencing | **NEW** |
| 5 | Enable `log_temp_files`; attribute the 596 MB/day spill | **NEW** |
| 6 | Validate 1–2 against the histogram, **then** `pg_stat_statements_reset()` | **reordered** — rev 2 resets first |
| 7 | `idle_in_transaction_session_timeout = 60s` | rev 2 has this at P3; raise it — one connection is idle-in-transaction now and another has been idle 27 h |
| 8 | Drop `tracked_wallet_trades_tracker_idx` (redundant by construction, no waiting period needed) | sharpened |
| 9 | Per-table autovacuum on `bot_gate_stats` (`scale_factor = 0.02`) | **NEW** |
| 10 | Identify the caller of `idx_tracked_wallet_trades_observed_live` (136 MB / 189 scans) | **NEW** |
| 11 | Scheduled index-retirement pass one week after the `dev` migrations land | **NEW** |
| 12 | Index the three unindexed FKs | **NEW** |
| 13 | Design the per-bot running-balance rollup — makes `FREE_BALANCE` O(1) | **NEW — and a prerequisite for #14** |
| 14 | Retention, in size order: `bot_gate_stats` → `portfolio_snapshots` → `bot_notifications` → `tracked_wallet_trades` (product call) → **`bot_trades` last, only after #13** | **resequenced with a hard dependency** |
| 15 | Postgres RTO/RPO + a rehearsed restore | **NEW** — absent from both revisions |

**Two hard ordering constraints, neither currently stated in the audit:**

- **Validation before reset.** `pg_stat_statements_reset()` destroys the cumulative evidence identifying these queries. Rev 2's §23 places it in Phase 0.
- **Running balance before `bot_trades` retention.** Pruning that table while `FREE_BALANCE` sums its full history silently changes every bot's spendable balance. This is the only recommendation in either document that can lose money if sequenced wrong.

---

## 7. Verdict

# B — APPROVE WITH IMPROVEMENTS

**Why not A:** the largest query in the database is missing, and its absence leaves rev 2's own P1 accounting question (I3) unanswered, its I3 remedy (TRE-1850) ineffective, and its §18 scaling model pointed at the wrong wall. The growth table also has two rows swapped, which inverts the retention ordering it implies.

**Why not C:** nothing in rev 2 is *wrong in direction*. The rescope succeeded; every review-1 correction was adopted and marked rather than quietly absorbed; the headline finding (a latency tail hiding inside an idle aggregate) is correct, well-evidenced, and already fixed in `dev`. The document's method — deltas over cumulative totals, magnitudes alongside percentages, `EXPLAIN` before recommending an index — is sound. The problems here are additions and arithmetic, not rework.

**The pattern worth naming:** rev 1 failed by reading instantaneous samples as standing state. Rev 2 fixed that and adopted a delta discipline — but applied it only to the *time* column of `pg_stat_statements`. `FREE_BALANCE` is invisible when ranking by mean latency (10 ms looks fine) and obvious when ranking by *call rate* (2/s, 6.18 M cumulative). **Rank by total time, by mean time, and by call count — three orderings, not one.** That single habit would have surfaced this without a review.

Rev 3 needs: §3 added as a P0, §4.1 corrected, §4.2–4.5 folded in, and the two ordering constraints made explicit. Everything else stands.

---

*All measurements taken 2026-08-31 against the production Supabase instance (`bynujapzlohulagszxoe`) and `franktrench-production`, read-only. Cumulative counters are labelled; growth rates are 7-day averages unless stated. Claims that could not be established from the repository or a measurement are marked **UNKNOWN**.*
