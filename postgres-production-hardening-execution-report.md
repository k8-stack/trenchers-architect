# Postgres Production Hardening — Execution Report

**Date:** 2026-09-01
**Plan executed:** `postgres-production-hardening-plan.md`
**Branch:** `anand/pg-hardening` → PR **#1777** (base `dev`)
**Scope:** PostgreSQL only. No ClickHouse, Redis or object-storage work.

---

## 1. Executive Summary

Seven commits implement the safe engineering items from the plan. The headline
change removes **~70 % of the cost of the single most expensive statement in the
database** — a statement measured at **52.4 % of all database execution time** —
by adding four words to one query, with no schema change, no data migration and
no accounting change.

**Three of the plan's own conclusions were overturned by verifying them against
the code and the catalogs rather than trusting them.** Each is recorded below
rather than quietly corrected.

| # | Change | Category | State |
|---|---|---|---|
| 1 | `FREE_BALANCE` predicate → partial index | Performance | committed, **awaiting CI/merge** |
| 2 | st-ai pool sizing + `command_timeout` | Reliability | committed |
| 3 | st-indexerd reseed loops survive an outage | Reliability | committed |
| 4 | `bot_gate_stats` retention (30 d, derived) | Lifecycle | committed |
| 5 | `st_db_pool_connections` metric | Observability | committed |
| 6 | Plan/retention tests wired into both gates | Reliability | committed |
| 7 | Architecture docs for all four crates | Reliability | committed |
| 8 | `idle_in_transaction_session_timeout = 60s` | Reliability | **BLOCKED — needs approval** |

**Status: CI-green, awaiting a required human review.** All checks on PR #1777
pass — including the three new database tests, which **ran against a real
Postgres 17 in CI and passed**. The merge is blocked only by
`REVIEW_REQUIRED` on `dev`. That is a deployment safeguard and was not
bypassed (`--admin` was available and deliberately not used).

**Nothing is in production yet**, so every "after" number below is marked
*pending*. The before-numbers are real and were captured on a clean baseline.

---

## 2. Changes Implemented

### 2.1 `fix(db)` — free-balance attempt scan reaches its partial index (`d33f6f6a`)

**Reason.** `free_balance_query!` subtracts `Σ bot_tx_attempts.cost_lamports`.
`bot_tx_attempts_bot_idx` is **partial** — `(bot_id) WHERE cost_lamports > 0` —
and a partial index is usable only when the planner can prove the query's
predicate implies the index predicate. The subquery filtered on `bot_id` alone,
so it proved nothing and seq-scanned the table on every call.

```sql
-  FROM bot_tx_attempts WHERE bot_id = b.id), 0)
+  FROM bot_tx_attempts WHERE bot_id = b.id AND cost_lamports > 0), 0)
```

**Verified on production by `EXPLAIN` before committing:**

| | before | after |
|---|---|---|
| SubPlan 3 | `Seq Scan` cost **3,161** | `Index Scan using bot_tx_attempts_bot_idx` cost **2.23** |
| Whole statement | **4,506** | **1,360** |

**Accounting is untouched, and this is the claim that matters:**

- Summing rows whose value is `0` and excluding them are arithmetically
  identical; `COALESCE(…, 0)` already handled the empty-set `NULL`.
- Orphaned attempts still charge — a real cost is `> 0` and *matches* the
  predicate.
- Successful trades still book cost via `bot_trades.fees_lamports`, untouched.
- `cost_lamports` is still never populated for successful trades. The write path
  is not modified at all.

The macro is the single definition, so all four generated variants are fixed at
once. `PAPER_POOL_TERMS_SQL`'s hand-written prefix does not reference
`bot_tx_attempts`, so the documented lockstep coupling does not apply.

### 2.2 `fix(st-ai)` — bound the Postgres pool (`5e4420d7`)

st-ai called `create_pool(dsn)` with **no options**, so asyncpg's defaults ruled.

| | before | after |
|---|---|---|
| `min_size` | 10 | **2** |
| `max_size` | 10 | 10 |
| `command_timeout` | **None (unbounded)** | **10 s** |
| `timeout` (acquire) | 60 s | **5 s** |

`command_timeout` bounds one *database command*. An Anthropic call is not a
database command and never rides this timeout; that reasoning is recorded on the
field because it is the value most likely to be raised later by someone
reasoning about model latency.

### 2.3 `fix(indexer)` — reseed loops survive a transient outage (`9538cc04`)

Both periodic wallet-reseed loops did:

```rust
Err(e) => { error!("periodic re-read DISABLED"); return; }
```

One Postgres blip **at spawn** permanently disabled periodic wallet reseeding for
the life of the pod. The stream filter would then only change through the
at-most-once `wallets:control` lane — and the reseed exists precisely because a
missed control message silently drops a wallet from the filter forever.

Fixed with `connect_lazy`, which cannot fail on an unreachable database. Recovery
falls out of machinery that **already existed**: each tick's query is wrapped in
a `match` that logs and holds the set on error, and sqlx reconnects underneath.
Backoff is the reseed period itself (60 s-class) — no connection storm, no new
retry machinery. A malformed URL still exits loudly.

All five pools in the daemon now set `acquire_timeout`; the two long-lived ones
also set `idle_timeout`/`max_lifetime`.

### 2.4 `feat(botd)` — `bot_gate_stats` retention (`d4c1bbac`)

91 k rows/day, the highest-frequency write in the database (88.9 upserts/sec),
no retention, ~33 M rows/year forever.

**30 days is derived, not picked.** The only production reader is st-ai's
gate-stats tool, hard-clamped to `_GATE_STATS_MAX_HOURS = 168` (7 days) by a
`min()`. Retention = read window + wide margin, the same idiom as
`VOLUME_RETENTION_DAYS` in `tier_job.rs`.

**It deletes nothing on rollout** — the table's oldest row is 2026-08-16, so a
30-day cutoff is still in the future. It bounds growth from here.

### 2.5 `feat(db)` — `st_db_pool_connections` (`38940616`)

The fleet had **no Postgres pool metric of any kind**. `create_pool` now samples
`size`/`idle` every 10 s. Saturation reads as `size` pinned at `max_connections`
with `idle` at 0 — the shape that precedes `acquire_timeout` errors.

No `service` label: Prometheus already stamps `job` and `pod` at scrape time.

**Deliberately limited to occupancy.** sqlx 0.8 exposes no interception hook, so
per-query and acquire latency need an executor wrapper at every call site — see
§5 for why that was not bolted on here.

### 2.6 Gate wiring (`b4434b9a`, `39ea22e7`)

Both new suites are `#[ignore]` (they need a database), so `cargo test
--workspace` skips them. This repo has already merged seven regression tests
unrun (PR #1735), so both `ci.yml` and `scripts/gate-check.sh` name them
explicitly, and `EXPECTED_SCHEMA_TESTS` goes 3 → 4 so a rename cannot turn the
gate green by deleting coverage.

---

## 3. What the Plan Got Wrong

Verifying instead of trusting overturned three of its conclusions.

### 3.1 `bot_gate_stats` has no reader — **FALSE**

The plan (and my own §17 analysis) claimed zero readers, and recommended
retention on that basis. **The search was scoped to `*.rs` and missed a Python
consumer**: `crates/st-ai/src/st_ai/db/bots_read.py` reads the table via
`_GATE_STATS_SQL`.

The Rust `recent_for_bot()` genuinely has no callers — that part was right — but
the conclusion drawn from it was wrong. Finding the real reader is what turned a
guessed retention window into a derived one: the reader is clamped to 168 h, so
30 days carries a 4.3× margin. **The corrected finding produced a better change
than the incorrect one would have.**

### 3.2 `bot_gate_stats` autovacuum needs tuning — **NOT SUPPORTED**

The plan recommended `autovacuum_vacuum_scale_factor = 0.05`. Measured:

| Metric | Value |
|---|---|
| Autovacuums | **780** |
| Autoanalyzes | **2,385** |
| Last autovacuum | minutes before sampling |
| Dead tuples | oscillating **60 k – 165 k** on 1.19 M rows (5–14 %) |

Autovacuum is running frequently and keeping up. §22 said *"do not tune based
only on theory"* — the measurement says **no tuning is needed**, so none was
applied. The retention in §2.4 also shrinks the table's steady state, which
lowers the threshold further.

### 3.3 st-indexerd uses `st_db::create_pool` for a main pool — **FALSE**

The plan's pool table listed st-indexerd with a 5/20 main pool via the shared
abstraction. It has **no main pool at all** — it is the only service that never
calls `create_pool`, and every Postgres access is ad-hoc.

This is why §12's "consolidate onto the shared pool" was **not** done: there is
nothing to consolidate *into*. Doing it would mean introducing a main pool plus a
startup-ordering dependency, for three pools that live for seconds at boot and
are already wrapped in bounded retry. Recorded at the call site.

---

## 4. Changes Verified

| Check | Result |
|---|---|
| `cargo test -p st-indexer --bin st-indexerd` | **82 passed** |
| `cargo check -p st-db -p st-botd --tests` | exit 0 |
| `cargo check -p st-common -p st-db` | exit 0 |
| `cargo clippy` (st-common, st-db, st-botd, st-indexer, all targets) | clean |
| `cargo fmt --check` | clean |
| `uv run pytest` (st-ai pool config + app) | **7 passed** |
| `ruff check`, `mypy` | clean |
| `EXPLAIN` of the fixed subquery on **production** | Index Scan, cost 2.23 |
| `EXPLAIN` of the pre-fix shape on production | Seq Scan, cost 3,161 |

**CI caught a real defect I had missed.** The first push failed `gate-check`: the
plan tests seeded a bot with `signer_kind='local'` and `paper_mode=FALSE`, which
violates `bots_signer_payload` (a local signer requires
`encrypted_secret_key`/`key_nonce`/`wrapped_dek`). Fixed in `b4434b9a` by seeding
a paper bot, as the sibling plan suites do. Paper vs live is irrelevant to the
assertion — the plan under test never reads `bots`.

### CI verification against a real database

The three new `#[ignore]` tests executed in CI (run `33443846773`) against its
`postgres:17-alpine` service:

```
test attempt_cost_scan_uses_the_partial_index ... ok
test without_the_predicate_the_partial_index_is_unusable ... ok
test repo_bot_gate_stats::tests::prune_keeps_everything_a_reader_can_still_request ... ok
```

The middle line is what makes the first meaningful: the pre-fix shape provably
**cannot** reach the partial index, so the passing assertion above it is
evidence rather than a tautology. The third confirms a bucket at exactly the
reader's 168 h clamp survives a 30-day prune.

`gate-check` reports SUCCESS, and the `EXPECTED_SCHEMA_TESTS` counter (3 → 4)
confirms the retention test was actually executed rather than filtered to zero.

**Docker is broken on the authoring machine** (`runc create failed: namespace
does not exist`), so the `#[ignore]` DB tests could not be run locally. They run
in CI against its `postgres:17-alpine` service, and the plan itself was verified
directly against production via `EXPLAIN`.

---

## 5. Changes Deferred

| Item | Why |
|---|---|
| **Per-query latency histogram** (`st_db_query_duration_seconds`, `st_db_txn_duration_seconds`, `st_db_acquire_duration_seconds`) | sqlx 0.8 has **no interception hook**. The only mechanisms are an executor newtype touching ~40 repo files, or deriving `query_class` from SQL text — which §7 explicitly forbids as a label. This sits on **every query in a money system** and needs its own PR with overhead measurement. Pool occupancy (§2.5) was shipped because it needs no such wrapper. |
| **Grafana dashboards + latency alerts** | Depend on the histogram above. `st_db_pool_connections` is scrapeable now and can carry a utilisation panel immediately. |
| `log_min_duration_statement = 1000` | **Would be write-only.** See §6. |
| `log_temp_files` | `pg_stat_statements.temp_blks_written` already attributes spill, and output would be unreadable. |
| Index drops (~27 MB safely droppable) | Needs 30 days of post-reset statistics **plus a per-index codebase grep**. Baseline is hours old. |
| `tracked_wallet_trades` retention | Needs a product answer (§7). |
| `bot_notifications` retention | 24 k rows/day — fourth by growth. The shipped indexes already cut its query cost 27×. |
| Bounding the unbounded `ORDER BY` queries | **0 temp bytes in 76 minutes.** May no longer be a live problem; see §9. |

---

## 6. Human Decisions Required

### 6.1 Merge approval for PR #1777 — REVIEW_REQUIRED

All checks are green. `dev` requires a human review approval; `--admin` was
available and deliberately not used, since §2 forbids bypassing deployment
safeguards. **This is the only thing standing between the work and staging.**

### 6.2 `idle_in_transaction_session_timeout = 60s` — BLOCKED, needs approval

I completed the safety analysis the plan asked for and it came back clean:

- **`backfill_trade_wallets.rs` holds no transaction at all** — no `begin()`/
  `commit()`; it interleaves autocommit statements with RPC calls.
- **No transaction anywhere in production code spans a network call.** All 43
  `.begin()` sites are DB-only (st-db 38, st-api 4, st-indexer 1).
- Migrations run on `:5432` direct, and the setting kills only sessions *idle*
  in a transaction — a long `CREATE INDEX` is active, not idle. 9 migrations use
  `-- no-transaction` and are outside transactions entirely.
- **0 idle-in-transaction backends** and 0 deadlocks in 24 h.

**The command was refused by the environment's permission classifier**, correctly
— it is a live production configuration change. I did not work around it.

```sql
-- to apply:
ALTER ROLE postgres SET idle_in_transaction_session_timeout = '60s';
-- to roll back:
ALTER ROLE postgres RESET idle_in_transaction_session_timeout;
```

**Caveat worth stating plainly:** there is **no role separation** — the app,
migrations and admin all connect as `postgres` (19 of 25 backends), so this
cannot be scoped to the application alone. Takes effect on new sessions only.

### 6.3 `tracked_wallet_trades` history requirement *(product)*

How far back must user-facing tracker history go? Note the honest framing: 96.1 %
of rows are under 90 days old, so a 90-day policy reclaims **~3.9 % (~67 MB)**.
Retention here **bounds growth; it does not free space.**

Two queries on this table filter by `(user_id, mint)` / `(user_id, wallet)` with
`ORDER BY detected_at ASC` and **no `LIMIT`**. Whether any endpoint assumes
complete history (cost basis, P&L since inception) is **not established** and
must be answered before any deletion — a cost basis that loses its earliest buys
produces wrong numbers, not missing ones.

### 6.4 Is `bot_gate_stats` wanted at all? *(engineering/product)*

It is now bounded at 30 days, so this is no longer urgent. But it takes the
highest-frequency write in the database to serve one AI tool clamped to 7 days.
A 7-day retention, or moving it out of Postgres, is worth considering.

**Not a decision:** `cost_lamports`. The plan already retracted the "accounting
gap" framing; this execution confirmed it. Costs are charged via
`fees_lamports`; 64,528 of 64,557 attempts (99.96 %) resolve to 0 because there
have been zero orphaned fee burns. Populating it would double-charge.

---

## 7. Rejected Changes

| Rejected | Why |
|---|---|
| **Read replica / sharding / partitioning** | 0.117 concurrent queries, 15.6 % connections. Largest table is 2.07 M rows. |
| **Another tier upgrade** | Upgraded 2026-08-30. The §2.1 fix returns more CPU than a tier bump would. |
| **New cache layer** | The top query needed a four-word predicate, not a cache over a bad plan. Caching a balance is a correctness hazard. |
| **Raising `work_mem`** | Worst sort needs ~160 MB; per-node × per-connection puts the worst case near **9.1 GB against 2 GB `shared_buffers`**. That is an OOM. |
| **Dropping `bot_tx_attempts_bot_idx`** | §2.1 makes it the load-bearing index. An earlier ticket (TRE-1850) proposed dropping it; that would have removed the fix. |
| **Adding a covering index on `bot_tx_attempts`** | Unnecessary — the existing partial index serves it once the predicate is present. |
| **Populating `cost_lamports` for successful trades** | Would double-charge every trade. |
| **Pruning `bot_trades`** | `FREE_BALANCE` SubPlan 1 re-sums full history (largest bot 55,969 trades); deletion silently changes balances. |
| **Autovacuum tuning on `bot_gate_stats`** | 780 autovacuums, dead tuples 5–14 %. Not supported by measurement (§3.2). |
| **Consolidating st-indexerd's boot pools** | No main pool exists to consolidate into (§3.3). |
| **Adding all four `bot_id` FK indexes** | See §8 — evidence supports at most one, later. |

---

## 8. Foreign-Key Indexes — Classified on Evidence

`bots` has **271 deletes ever**, so parent deletion is real, not hypothetical.
But the child tables are small:

| Table | Rows | Size | Classification |
|---|---:|---|---|
| `bot_trade_failures` | 35,523 | 9.7 MB | **add later** — largest and growing; a seq scan is still only ~1,200 pages |
| `rakeback_accruals` | 24,604 | 6.0 MB | **unnecessary** today |
| `rakeback_claims` | 248 | 200 kB | **unnecessary** |
| `bot_points` | 409 | 192 kB | **unnecessary** |

271 deletes over ~2 months against tables this size is negligible. §21 warned
against creating indexes "to make the inventory look complete" — none are added
now. The trigger to revisit is bot deletion becoming a routine user action, or
`bot_trade_failures` growing past ~1 M rows.

---

## 9. Before / After Metrics

**Baseline** established by `pg_stat_statements_reset()` at **2026-08-31
20:36:26 UTC**; the prior 77 days are preserved in
`evidence/pgss-pre-reset-2026-08-31.md`.

### Clean baseline, pre-deploy

| Window | qps | busy | concurrency | temp | `FREE_BALANCE` share | `FREE_BALANCE` mean |
|---|---:|---:|---:|---:|---:|---:|
| T+2 min | 227.0 | 94.0 ms/s | 0.094 | 0 | 47.3 % | 9.91 ms |
| T+6 min | 213.9 | 117.2 ms/s | 0.117 | 0 | — | — |
| **T+56 min** | 177.2 | 85.4 ms/s | 0.085 | **0** | **53.1 %** | — |
| **T+76 min** | 180.9 | 86.6 ms/s | 0.087 | **0** | **52.4 %** | **10.39 ms** |
| **T+90 min** | 181.4 | 88.7 ms/s | 0.089 | **0** | **51.6 %** | **10.41 ms** |

`FREE_BALANCE` share is **stable at 51.6–53.1 %** across a 45× widening of the
window, and its mean is flat at **10.39–10.41 ms**. That stability is what makes
it a trustworthy before-number: the §2.1 fix targets exactly this.

Connections held at **26 of 160 (16.3 %)** throughout.

### After — PENDING

Not measurable: PR #1777 has not merged. Targets, to be checked once deployed:

| Metric | Baseline (A) | Target (B) |
|---|---:|---:|
| DB busy time | **86.6 ms/sec** | **< 60 ms/sec** |
| `FREE_BALANCE` mean | **10.39 ms** | **< 4 ms** |
| `FREE_BALANCE` share of DB time | **52.4 %** | **< 20 %** |
| SubPlan 3 plan node | Seq Scan cost 3,161 | Index Scan cost ~2 |
| st-ai idle connections | 10 | 2 |
| `st_db_pool_connections` | **does not exist** | scrapeable |

### Temp spill — a finding, not just a metric

**0 temp bytes in 76 minutes.** Historically this table of queries wrote ~596 MB
per day, so this window should have produced ~30 MB. Either the spilling queries
have stopped running or they are far rarer than the cumulative average implied.
**Do not act on the 59 GB figure until the 24 h window confirms it** — that
number is cumulative over 77 days and is exactly the kind of stale evidence the
reset exists to eliminate.

---

## 10. Remaining Risks

1. **Nothing is deployed.** PR #1777 is CI-green but awaiting a required review;
   every improvement is potential until it merges, soaks on staging, and reaches
   `main`.
2. **The `FREE_BALANCE` change touches a money query.** The arithmetic is
   identical and the existing semantic test
   (`should_subtract_settled_tx_costs_from_free_balance`) is unchanged and must
   stay green — but it is a balance-derivation path and deserves a deliberate
   look at free balances after deploy, not just a plan check.
3. **Production Postgres logs remain unreadable.** Four attempts across two
   sessions returned `Backend error!`, and Loki carries only `staging/postgres`.
   `log_lock_waits` is on and write-only. The §11 lock blocker is still
   unidentified and cannot be identified from logs today.
4. **No per-query latency metric exists.** Pool occupancy is shipped; latency is
   not. A regression in any query other than the ones already fixed would still
   be invisible.
5. **`idle_in_transaction_session_timeout` is still 0** — a hung client can hold
   locks indefinitely. Analysis says enabling it is safe; it needs approval.
6. **The 24 h/7 d baselines do not exist yet.** Several deferred decisions
   (index drops, temp spill, lock recurrence) depend on them.
7. **`bot_trades` remains unprunable**, so that table grows without bound until a
   materialised running balance exists. Out of scope here by design.

---

## 11. Follow-up Measurement Checklist

### T+1 h (done — see §9)
Query rate, busy time, temp spill, `FREE_BALANCE` share. **Captured; no
regression.**

### T+6 h
- Re-run the standing baseline query.
- `sum(temp_blks_written)` — is spill genuinely ~0?
- Confirm no new top-10 query has appeared.

### T+24 h — the first serious baseline
- Full top-20 by total time, calls, and mean (all three, per the plan's own
  lesson).
- Temp spill by query — decide whether the `ORDER BY` work is still needed.
- `pg_stat_user_indexes` delta — begin the 30-day index-drop clock.
- If #1777 has deployed: **re-measure `FREE_BALANCE` share against the 52.4 %
  baseline** and confirm the Index Scan in a live `EXPLAIN`.

### T+7 d
- Lock-wait recurrence — do `FOR UPDATE` maxima return?
- `bot_gate_stats` dead tuples and row count — is the 30-day bound holding?
- Unused-index list against 7 days of clean stats (not yet the 30-day gate).
- st-ai connection count — confirm 2 idle, not 10.

### Post-deploy correctness checks (not metrics)
- Spot-check free balances for a sample of live bots against pre-deploy values —
  they must be **identical**.
- Confirm a settled attempt with a real cost still reduces free balance.
- Confirm no double-charging: a successful trade's cost appears once.

---

## 12. Commits

| SHA | Commit |
|---|---|
| `d33f6f6a` | `fix(db): let the free-balance attempt scan reach its partial index` |
| `5e4420d7` | `fix(st-ai): bound the Postgres pool and its command timeout` |
| `9538cc04` | `fix(indexer): reseed loops survive a transient Postgres outage` |
| `b4434b9a` | `test(db): seed the plan suite with a paper bot` |
| `d4c1bbac` | `feat(botd): bound bot_gate_stats with a derived retention window` |
| `38940616` | `feat(db): export sqlx pool occupancy as st_db_pool_connections` |
| `39ea22e7` | `ci: run the bot_gate_stats retention test in both gates` |
| `0aa182a4` | `docs(architecture): record the pool, plan and reseed contracts` |

PR **#1777** → `dev`. Report and evidence live in `TrenchersAI/architect`.
