# PostgreSQL Architecture Audit — Solana Terminal

**Date:** 2026-08-31 (rev 2)
**Scope:** **PostgreSQL only.** ClickHouse, Redis and object storage are out of scope and appear only where they change a Postgres conclusion.
**Method:** 5 parallel code investigations across the whole codebase, cross-checked against the live production database (Supabase `bynujapzlohulagszxoe`, Frankfurt) and Prometheus.
**Constraint:** Investigation only. No code, schema, migration or configuration was changed.

**Revision note.** Rev 1 was independently reviewed (`database-architecture-audit-review.md`, verdict *C — keep core, rework plan*). That review corrected several findings and found two the original missed. **Every correction is adopted below**, and the places where rev 1 was wrong are marked so the change is auditable rather than quietly overwritten.

Findings are tagged **CONFIRMED** / **LIKELY** / **UNKNOWN**.

---

## 1. Executive Summary

**Postgres has no capacity problem. It does have a latency tail — and the fixes for it are already written and sitting in `dev`, not in production.**

That distinction is the correction at the heart of this revision. Rev 1 measured the aggregate, found it idle, and concluded "not a problem". An idle aggregate with a slow tail is precisely the shape that hides user-facing latency.

| Metric | Value | Reading |
|---|---|---|
| Database size | 3,651 MB | small |
| Query rate | 202 q/s (review: 186 q/s) | modest |
| Busy-time consumed | **97 ms/sec** (review: 74 ms/sec) | **0.097 concurrent queries** |
| Connections in use | 31 of 160 (19 %) | large headroom |
| **Slowest live query** | **7,054 ms mean × 1,516 calls** | **the tail the aggregate hid** |

### The five things that matter

1. **Two genuinely slow Postgres queries are live in production**, both on `bot_notifications` — a 7,054 ms mean index walk and a 1,075 ms `Sort`-before-`Limit`. Both were diagnosed and fixed during this work (TRE-1851, TRE-1849); **both migrations are merged to `dev` and absent from `main`.** The action is a deploy, not a design.
2. **`tracked_wallet_trades` is 48 % of the entire database** (1,743 MB of 3,651 MB) and rev 1 omitted it from the retention shortlist. That was the biggest miss.
3. **Indexes are 49 % of the database**, and ~120 MB of index has answered zero queries in three months — led by a **77 MB primary key with 0 scans**.
4. **There is no Postgres latency metric of any kind.** No histogram, no DB spans, no slow-query log. That absence is *why* finding 1 went unseen for months.
5. **`bot_tx_attempts_bot_idx` is a partial index on a predicate no row satisfies**, driving 6.4 M sequential scans — and raising whether transaction costs are silently never deducted from balances.

### What rev 1 got wrong

| Rev 1 claim | Correction |
|---|---|
| Fleet total ~164 connections | **~104.** st-ws-server holds **no** Postgres connection; its 60 were phantom. Rev 1 noted this and failed to propagate it. |
| "st-api CPU saturation" justifies `maxReplicas` 8 | **Unsupported.** CFS throttling is 0.14–0.49 %; 0.42–0.52 cores against a 1000m limit. The HPA's own comment says **6**, not 8. |
| C1 (indexer pools) = P1, "same class as the 2026-08-01 incident" | **P2.** The causal link is false, and `pool.rs:27-31` is misquoted — it calls `statement_cache_capacity(0)` "a low-cost safety margin", not mandatory. |
| C2 (asyncpg) = P1 | **P3.** `pool.py:43` *does* set `statement_cache_size=0` deliberately; only `command_timeout` is genuinely missing. |
| S1 (19 tables without indexes) = P1 | **P3**, scoped to `bot_sell_claims` alone — most of the list has 0–138 rows. |
| "88.8 % dead tuples" | True but misleading: that is **1,137 dead tuples** on a 24 MB table. Autovacuum absorbed 111 M updates successfully. |
| "Don't add Postgres indexes" | **Withdrawn.** Two indexes are justified by measured plans. |

---

## 2. Current Postgres Architecture

**CONFIRMED.** One primary. No replicas, no sharding, no partitioning, no `pg_cron`.

```
        ┌──────────────────────────────────────────┐
        │  Supabase Postgres 17.6 — "Large"        │
        │  2 dedicated vCPU · 8 GB RAM             │
        │  shared_buffers 2 GB · eff_cache 6 GB    │
        │  max_connections 160 (157 usable)        │
        └──────────────────┬───────────────────────┘
                           │
        ┌──────────────────┴───────────────────────┐
        │  PgBouncer — transaction mode :6543       │  ← all application traffic
        │  800 client connections                   │
        └──────────────────┬───────────────────────┘
                           │
   ┌───────────┬───────────┼────────────┬──────────────────────┐
 st-api     st-botd    st-indexerd    st-ai          st-ws-server
 3 pods     1 pod      4 long-lived   asyncpg        ── NO Postgres
 18/pod     20/pod     + 3 boot       10/10             connection
 = 54       = 20       ≈ 10           = 10              = 0

                  :5432 direct  ← migrations ONLY
```

Two structural decisions, both **CONFIRMED** and both correct:

- **Apps use the pooler; migrations use the direct port** on a single dedicated connection — a fix from the 2026-07-10 outage where sqlx's session-scoped `pg_advisory_lock` stranded on a recycled PgBouncer backend and crash-looped st-botd (`crates/st-db/src/pool.rs:69-133`).
- **`statement_cache_capacity(0)`** on the canonical pool (`pool.rs:51`). Note the actual rationale — *"retained as a low-cost safety margin; can be dropped to re-enable caching for perf (the Dedicated Pooler handles prepared-statement caching across backends, so caching is also fine)"* (`pool.rs:27-31`). Rev 1 misquoted this as mandatory.

---

## 3. Data Flow Through Postgres

```
Redis grpc:wallet:*  → st-api wallet_tracker  → tracked_wallet_trades (UNNEST batch)
                                              → wallet_balances / tracked_wallets (2 stmts / 2 s)
User swap / bot fill → st-engine record_trade → trades, positions, fee_ledger, trade_audit
Bot engine           → st-botd               → bot_trades, bot_gate_stats (60 s), bot_notifications
AI chat turn         → st-ai (asyncpg)       → ai_conversations, ai_sessions, ai_interactions
```

**Reads:** st-api HTTP handlers, st-botd/st-sniper engine loops, st-ai chat turns.

**st-ws-server never touches Postgres.** Every value it pushes over WebSocket arrives via Redis from a producer loop. **WebSocket latency can therefore never be a Postgres problem** — and its 60 configured connections do not exist.

---

## 4. Inventory

**CONFIRMED.** 125 tables, **261 indexes**, 3,651 MB.

### By size — and by share of the database

| Table | Total | Heap | Index | Index % | Inserts/day | **Share of DB** |
|---|---|---|---|---|---|---|
| **`tracked_wallet_trades`** | **1,743 MB** | 817 MB | **953 MB** | 54 % | 21,003 | **48 %** |
| `bot_notifications` | 706 MB | 402 MB | 304 MB | 43 % | **112,446** | 20 % |
| `bot_trades` | 465 MB | 261 MB | 204 MB | 44 % | 43,122 | 13 % |
| `bot_gate_stats` | 275 MB | 127 MB | 149 MB | 54 % | 11,406 | 8 % |
| `portfolio_snapshots` | 101 MB | 37 MB | 65 MB | **64 %** | 3,369 | 3 % |
| `bot_sell_claims` | 68 MB | 34 MB | 33 MB | 49 % | 7,157 | 2 % |
| `fee_ledger` | 32 MB | 21 MB | 11 MB | 35 % | 14,940 | 1 % |
| `bot_tx_attempts` | 29 MB | 18 MB | 11 MB | 39 % | 634 | 1 % |

**Five tables are 92 % of the database.** Any storage conversation that does not start with `tracked_wallet_trades` is not addressing the problem.

### `bot_notifications` per-user cardinality (measured)

| | Rows |
|---|---|
| Users with notifications | 260 |
| **Maximum** | **338,524** |
| p95 | 18,994 |
| Average | 6,190 |

That maximum is the input to both slow queries in §6.

---

## 5. Write-Path Analysis

**CONFIRMED — the write paths are well engineered**, and were rebuilt after a real incident.

| Path | Batching | Idempotent | Concurrency control |
|---|---|---|---|
| `tracked_wallet_trades` | one `UNNEST` insert per tx, covering every watcher | `ON CONFLICT … DO UPDATE` | `TRADE_DB_CONCURRENCY = 4`, scoped to the DB call only |
| `wallet_balances` + `tracked_wallets` | coalesced, **2 statements per 2 s** regardless of event rate | `ON CONFLICT` | buffer retained on failure |
| `bot_gate_stats` | in-RAM deltas, 60 s flush | upsert | — |

The wallet-meta design replaced a per-frame round-trip that caused a production P0 — *"an unbounded `tokio::spawn` per frame drained the sqlx pool"* (`repo_trackers.rs:493-497`, 2026-08-21). Rows are pre-sorted by conflict key so cross-replica deadlocks are structurally impossible, with 2 retries as backstop.

### W1 — Trade recording is four non-transactional writes (P2, CONFIRMED)

`TradeService::record_trade` performs four separate round trips after the on-chain fill: `trades` (plain INSERT, **no `ON CONFLICT`, no retry**), position ledger, `fee_ledger` (the only one with retry), `trade_audit` (best-effort). None share a transaction. The code states the accepted risk:

> `"trade recorded on-chain but DB insert failed — reconciliation needed"` — `crates/st-engine/src/trade_service.rs:1050-1055`

A deliberate trade-off — the chain fill cannot be rolled back — but a Postgres blip produces silent divergence repaired only by reconciliation.

### Non-finding worth preserving

**No transaction anywhere spans a non-database await.** Verified across every `st-db` module: no `reqwest`, no `RpcClient` inside a `begin()`/`commit()` span. `st-engine` and `st-botd` contain no `.begin()` at all. Unusual discipline; keep it.

---

## 6. Read-Path Analysis

### R1 — Two slow queries live in production, both on `bot_notifications` (P1, CONFIRMED)

**This is the section rev 1 missed, and it is the most important Postgres finding.**

**(a) The token-identity read — 1,516 calls at 7,054 ms mean**

```sql
SELECT DISTINCT ON (mint) mint, symbol FROM bot_notifications
WHERE bot_id = $1 AND mint = ANY($2::text[]) AND symbol IS NOT NULL AND symbol <> ''
ORDER BY mint, created_at DESC
```
`crates/st-ai/src/st_ai/db/bots_read.py:379-386`

`EXPLAIN` shows `Index Scan using idx_bot_notif_user_bot` with `Index Cond: (bot_id = …)` **only** — a full index walk at **cost 33,267** — because `bot_id` is the *second* column of `(user_id, bot_id, created_at DESC)` and the query never constrains `user_id`. A btree can only be entered on its leading column.

The code comment above the SQL asserted *"the composite index … already covers the scan"*. **That comment was wrong**, and being wrong is why the query survived unnoticed.

**(b) The capped unread-by-bot query — 12,956 calls at 1,075 ms mean**

`crates/st-db/src/repo_bot_notifications.rs:347-355`. `EXPLAIN` shows **`Sort` before `Limit`**: the `UNREAD_COUNT_SCAN_CAP = 100` bounds the *output*, never the *work*. For the user holding **338,524** rows, it sorts the whole pile to return 100.

Root cause: `read_at IS NULL` is a NullTest, not an equality, so the `(user_id, read_at, created_at DESC)` index cannot supply the ordering.

**Status — both are already fixed, and neither fix is in production:**

| Fix | Migration | `dev` | `main` (prod) |
|---|---|---|---|
| `idx_bot_notif_bot_mint_symbol (bot_id, mint, created_at DESC) INCLUDE (symbol)` | `20260831000004` | ✅ merged | ❌ **absent** |
| `idx_bot_notif_unread_recent (user_id, created_at DESC) INCLUDE (bot_id) WHERE read_at IS NULL` | `20260831000001` | ✅ merged | ❌ **absent** |

The independent review measured production, found these two queries, and derived exactly these two indexes without seeing the tickets. That is strong mutual validation — and it means **the action is to deploy `dev` to `main`, not to design anything.**

### R2 — OFFSET pagination (INFO, downgraded from P2)

`GET /trades` default branch uses `LIMIT/OFFSET` (`repo_trades.rs:199,214`). Rev 1 rated this P2. **The `trades` table holds 571 live rows / 680 kB.** OFFSET over 571 rows is free. Correct only if the table grows by orders of magnitude.

The admin ledger (`repo_accounting.rs:172-238`) is a 5-CTE aggregate over every money table re-run per page view — genuinely expensive per call, but admin-only and clamped to 1000 rows.

### R3 — Queries with no LIMIT (P3, CONFIRMED)

~20 `fetch_all` list queries bounded only by an assumption about per-user cardinality (`repo_trackers`, `repo_alerts`, `repo_bots`, `repo_orders`, `repo_positions`). Harmless today; no backstop either. Note §4's cardinality table shows one user at 338 k `bot_notifications` rows — the assumption is not uniformly safe.

### R4 — N+1 inside a 2-second tick (P3, CONFIRMED)

`crates/st-api/src/portfolio_pnl.rs:459-470` loops active users issuing `list_by_user` each. Mitigated by a 15 s `pos_cache`, so the effective rate is one query per user per 15 s.

---

## 7. Schema Audit

**CONFIRMED.** No partitioning, no `pg_cron`, **zero `DROP TABLE` in 155 migrations**.

### S1 — "Tables without a secondary index" (P3, downgraded from P1)

Rev 1 listed 19 tables and assigned P1 while conceding they were unexamined. Measured, the list collapses:

| Table | Live rows | Size | Verdict |
|---|---|---|---|
| `tokens`, `sniper_configs`, `bot_sweeps` | **0** | 16 kB | non-issue |
| `user_quest_awards` | 12 | 32 kB | non-issue |
| `kol_wallets` | 109 | 64 kB | non-issue |
| `wallet_deposit_cursor` | 138 | 96 kB | non-issue |
| `system_flags` | 1 | 32 kB | singleton by design |
| `wallet_balances` | 555 | 24 MB | 432 M scans — the PK serves them |
| `sol_usd_hourly` | 12,538 | 1.3 MB | non-issue |
| **`bot_sell_claims`** | **276,261** | **68 MB** | **the only one worth review — and it was not in rev 1's list** |

A sequential scan of a 64 kB table is two pages in shared buffers. **P3, scoped to `bot_sell_claims`.**

### S2 — Update-heavy workload on stock autovacuum (P3, CONFIRMED but rescaled)

Since 2026-05-22: **23,646,987 inserts against 204,000,000 updates** — an **8.6 : 1** ratio. Autovacuum runs on defaults (`scale_factor 0.2`, `analyze 0.1`, 3 workers, 60 s naptime).

Rev 1 reported "88.8 % dead tuples" on `wallet_balances` without the magnitude. **That is 1,137 dead tuples on a 24 MB table.** Autovacuum absorbed 111 M updates successfully — it is *working*, not failing. The percentage is real; the alarm was not.

The genuinely actionable row is `bot_tx_attempts` (6.4 M sequential scans), which is I3 below.

---

## 8. Index Audit

### I1 — Indexes are 49 % of the database (P2, CONFIRMED)

| | Size |
|---|---|
| Heap | 1,843 MB |
| **Indexes** | **1,785 MB** |
| Database | 3,651 MB |

261 indexes over 125 tables. `portfolio_snapshots` is **64 % index**; `tracked_wallet_trades` and `bot_gate_stats` 54 %. Every index is write amplification against 204 M updates.

### I2 — ~120 MB of index has answered zero queries (P2, CONFIRMED)

| Index | Size | Scans since 2026-05-22 |
|---|---|---|
| `tracked_wallet_trades_pkey` | **77 MB** | **0** |
| `tracked_wallet_trades_tracker_idx` | 23 MB | 4 |
| `portfolio_snapshots_pkey` | 14 MB | 1 |
| `fee_ledger_pkey` | 2,032 kB | 0 |
| `bot_trade_failures_pkey` | 1,392 kB | 0 |
| `idx_fee_ledger_bot_realised` | 704 kB | 0 |
| `idx_treasury_sweeps_shard` | 512 kB | 0 |
| `idx_treasury_sweeps_swept_at` | 416 kB | 0 |
| `treasury_sweeps_pkey` | 240 kB | 0 |
| `privy_wallets_address_key` | 144 kB | 0 |

The headline is `tracked_wallet_trades_pkey`: a **77 MB UUID primary key with 0 scans** — 2 % of the whole database — on a table taking 21 k inserts/day. Access is by `(user_id, mint)`, `(user_id, detected_at)` or `(tracked_wallet_id, signature)`; nothing looks up by `id`.

**Do not drop primary keys on `idx_scan = 0` alone.** A PK also enforces uniqueness and may serve replica identity. The non-PK entries are LIKELY safe; the PKs need a per-table decision.

### I3 — An index no row can satisfy (P1, CONFIRMED — the strongest Postgres finding)

`bot_tx_attempts_bot_idx` is partial on `cost_lamports > 0`. Direct count: **64,091 rows, 0 matching**. The column is never populated, so the index can never be used, and the free-balance subquery falls back to **6.4 million sequential scans**.

The second-order question is larger than performance: **if attempt costs are never recorded, they are never deducted from free balance.** That is a possible silent accounting gap. Tracked as TRE-1850.

### I4 — Three duplicate indexes (P3, CONFIRMED)

Each is a `UNIQUE` constraint plus a redundant plain index a few lines later in the same migration:

| Column | UNIQUE | Duplicate |
|---|---|---|
| `users.wallet_address` | `20260405_000001_initial_schema.sql:10` | `:15` |
| `referrals.code` | `:114` | `:118` |
| `privy_wallets.address` | `20260416000001_privy_wallets.sql:21` | `:25` |

Correctly P3 — the tables are small and low-write, so the saving is near zero. Cleanliness, not performance.

---

## 9. Query Performance Audit

### The measurement trap

**`pg_stat_statements` is cumulative since 2026-05-22 and actively misleads.** Its #1 entry — 74.8 % of all recorded time — is the `tracked_wallet_trades user+mint` query, **fixed on 2026-08-25**. A 19 s delta shows it now runs at ~1 ms. The #2 and #4 entries are the two notification counts, also already capped.

**Action: `SELECT pg_stat_statements_reset();`** — a precondition for every other measurement here.

### Aggregate vs tail — the correction

| | Rev 1 | Independent review |
|---|---|---|
| Query rate | 202 q/s | 186 q/s |
| Busy-time | 97 ms/s | 74 ms/s |
| Concurrency | 0.097 | 0.074 |

The aggregate reproduces. **The error was the inference.** The correct conclusion is *"Postgres has no capacity problem"* — not *"Postgres has no problem"*. The same window contains a 7-second query serving live traffic. An idle mean with a heavy tail is exactly what an aggregate hides, and §16 explains why nobody saw it: there is no latency metric.

---

## 10. Connection Pool Audit

| Service | Pods | Max/pod | Total | Origin | Pool metrics |
|---|---|---|---|---|---|
| st-api | 3 | 18 | 54 | explicit (`st-api.yaml:167-170`) | ✅ |
| st-botd | 1 | 20 | 20 | library default | ❌ |
| st-indexerd | 1 | 4 long-lived + 3 boot | ≈10 | bypasses `pool.rs` | ❌ |
| st-ai | 1 | 10 | 10 | asyncpg default | ❌ |
| **st-ws-server** | 3 | — | **0** | **holds no Postgres connection** | n/a |
| **Fleet** | | | **≈104** | | **54 covered (52 %)** |

Ceilings: **800** pooler clients, **157** usable backends. **Rev 1's 164 was inflated by 60 phantom st-ws-server connections**; every derived figure has been recomputed.

### C1 — st-indexerd's ad-hoc pools (P2, downgraded from P1)

Six inline `PgPoolOptions` (`bin/st-indexerd.rs:985, 9168, 9214, 9252, 9429, 9470`); the `:985` one is staging-only (`ST_INGEST_SOURCE=dynamic`).

Rev 1 called the missing settings *"exactly what `pool.rs` documents as mandatory"* and linked them to the 2026-08-01 `search_path` incident. **Both claims are wrong.** `pool.rs:27-31` calls `statement_cache_capacity(0)` a *"low-cost safety margin"* and says caching would also be fine. The 2026-08-01 incident was an external `pg_dump`-style client leaving an empty `search_path` on pooled connections — neither missing setting can cause it.

**The real defect is narrower:** five pools omit `acquire_timeout`, so sqlx's 30 s default lets a boot seed hang. P2 hygiene.

### C2 — st-ai's asyncpg pool (P3, downgraded from P1)

`pool.py:43` **does** set `statement_cache_size=0` with a documented PgBouncer rationale — the pooler-critical setting is handled. The genuine gap is `min_size`/`max_size`/`command_timeout` at `api/app.py:142`. With Postgres at 31/160 connections, **only the absent `command_timeout` matters**: a wedged query holds a connection until the server's 120 s `statement_timeout`.

### Non-finding

In-use connections **4 / 0 / 0** across st-api pods; 24 h peak 22 %. Against a corrected fleet of ~104 against 800, headroom is ~8× on the pooler and comfortable on backends. **No pool needs to grow.**

---

## 11. Transaction and Locking Audit

| Statement | Calls | Mean | Max |
|---|---|---|---|
| `SELECT state FROM bots … FOR UPDATE` | 332 | 1,855 ms | **113,775 ms** |
| `SELECT config, … FOR UPDATE` | 343 | 1,731 ms | 102,075 ms |
| `SELECT $3 FROM bots … FOR UPDATE` *(uncontended control)* | 34 | **0.1 ms** | 0 ms |
| `pg_advisory_xact_lock` | 2,778 | **24.3 ms** | 36,971 ms |

The control row is the proof: a `FOR UPDATE` on a PK costs 0.1 ms, so everything above is waiting. Because the advisory lock — taken *first* by all four money paths — averages 24 ms, the long waits are on a `bots` row held by a transaction that **never took the advisory lock**. Identifying it needs `log_lock_waits`. **UNKNOWN.**

Shipped as TRE-1852: `SET LOCAL lock_timeout = '5s'` on the three advisory-locked money transactions, `55P03` → `AppError::Busy` → HTTP 409. Retry is safe: `lock_timeout` aborts the statement and rolls the transaction back whole, so a refused operation wrote nothing.

Still open: **`idle_in_transaction_session_timeout = 0`** — a client that dies mid-transaction holds its row locks indefinitely. Deadlocks: 2,462 cumulative, **0 in the last 24 h**.

---

## 12. Batch Write Audit

`UNNEST` multi-row batching is used in exactly the paths that were once N-round-trips-per-fan-out (`repo_trackers.rs:571-635`, `:512-556`, `repo_bot_gate_stats::upsert_batch`). **No single-row-insert-in-a-loop exists on any production write path. No action.**

---

## 13. Retention and Storage Audit

### D1 — One retention job in the entire schema (P1, CONFIRMED)

`user_volume_daily`, pruned every 6 h (`crates/st-api/src/tier_job.rs:52-56`). Two other prune functions exist and are **never called**: `repo_provider_health.rs:68` (whole table appears unused) and `repo_wallet_holdings.rs:279` (referenced only from its own tests).

### D2 — Retention must start with the table rev 1 omitted (P1, CORRECTED)

Rev 1 listed 27 tables as "growing forever" and shortlisted `bot_notifications`, `bot_gate_stats`, `portfolio_snapshots`. Two problems: the list was padded with **empty tables** (`access_logs` has **0 rows**; `trade_audit` 972), and it **omitted the table that is half the database**.

Ranked by measured size:

| Table | Size | Share | In rev 1 shortlist? |
|---|---|---|---|
| **`tracked_wallet_trades`** | **1,743 MB** | **48 %** | **No** ← the miss |
| `bot_notifications` | 706 MB | 20 % | yes |
| `bot_trades` | 465 MB | 13 % | no |
| `bot_gate_stats` | 275 MB | 8 % | yes |
| `portfolio_snapshots` | 101 MB | 3 % | yes |

Retention on `tracked_wallet_trades` is a **product decision** — it is user-facing tracker history — which is a reason to raise it explicitly, not to leave it out.

### Growth model

| Table | Rows/day | Now | +6 months |
|---|---|---|---|
| `bot_notifications` | 112,446 | 706 MB | ~2.0 GB |
| `bot_trades` | 43,122 | 465 MB | ~1.2 GB |
| `tracked_wallet_trades` | 21,003 | 1,743 MB | ~2.3 GB |
| `bot_gate_stats` | 11,406 | 275 MB | ~600 MB |

~0.4 GB/month overall. **At 5× traffic the hot set approaches `shared_buffers` (2 GB)** — memory pressure, not disk, is the first Postgres wall.

---

## 14. Backfill and Migration Audit

Migrations run at **pod boot before the server binds**, so a failing migration is a service that never starts. Two guards, each built from a real outage: `check-migrations.sh` (duplicate/collision vs merge base — 2026-07-12) and `check-migrations-vs-db.sh` (checksums vs the target database's ledger — 2026-08-07).

### B1 — The guard cannot see other open PRs (P2, CONFIRMED)

`check-migrations.sh` compares only against `origin/dev`. Two separate version collisions between concurrent branches occurred *during this audit*, each of which would have surfaced only as a broken `dev` after the first merge.

### B2 — Concurrent-index migrations accept an invalid index (P2, fix merged)

`CREATE INDEX CONCURRENTLY IF NOT EXISTS` is the house pattern, adopted after removing `IF NOT EXISTS` wedged the 2026-08-24 17:14 production deploy. Its cost: an interrupted build leaves `indisvalid = false`, the retry skips it, and sqlx records the migration applied — the planner can never use it and nothing says so.

Closed by TRE-1851 (PR #1741): `run_migrations` now sweeps `pg_index` after every run and logs invalid indexes at ERROR — three-valued, so *"could not check"* alerts at the same severity as *"found one broken"*.

Postgres-touching backfills are all bounded: `wallet_backfill` (per-wallet, RPC-paged), `sol_usd_backfill` (one-time), `deposit_ledger` repair (200-row batches / 5 s, leader-locked, default OFF). **No unbounded Postgres backfill exists.**

---

## 15. Caching in Front of Postgres

| Cache | Fronts | TTL |
|---|---|---|
| `pos_cache` (`portfolio_pnl.rs:111`) | `positions` in the 2 s tick | 15 s |
| `WALLET_LIST_TTL` | active-wallet set | 60 s |
| Accounting ticker | money aggregates | 300 s cadence *is* the cache |

**One gap (P3):** `st-ai` re-runs a 5-table JOIN on **every chat turn** with no cache (`catalog.py:166-220`), and again in `resolve_summariser_model`. Cheap in absolute terms, but a per-request round trip on config data that changes weekly.

**Do not add caching beyond this.** At 0.097 concurrency there is no read load worth removing — and the two slow queries in §6 need *indexes*, not a cache in front of a bad plan.

---

## 16. Observability Audit

### O1 — No Postgres latency metric exists (P1, CONFIRMED)

- No `sqlx` latency histogram anywhere
- **Zero `#[tracing::instrument]` in `crates/st-db`** — no DB spans, despite Tempo being wired into four binaries
- No `log_min_duration_statement`, no `log_lock_waits`

**This is why §6 went unseen.** A 7,054 ms query served live traffic for months and no dashboard could show it. Every slow-query discovery in this codebase has been retrospective and manual — the 2026-08-25 migration records *"Measured on prod: 16.891 s to return 19 rows"*, found by hand.

### O2 — Pool metrics cover ~52 % of the fleet (P2, corrected from "33 %")

`db_pool_connections_{open,idle,max}` is exported by **st-api only** (`metrics.rs:1898-1922`). st-botd, st-indexerd and st-ai hold pools and export nothing. Against the corrected fleet of ~104, coverage is 54/104 ≈ **52 %**, not the 33 % rev 1 implied from an inflated denominator.

### What exists and works

`DbPoolSaturated` (>85 % for 5 m), `ApplicationDatabaseConnectivityCritical` (open==0 for 2 m), plus two Loki rules — `DbMissingRelation` and `DbConnectionExhaustion` — written directly from the 2026-08-01 pooler incident.

**Gaps with no metric and therefore no possible alert:** query latency, slow-query rate, lock wait time, three services' pool state, per-table growth, index bloat.

---

## 17. Current Bottlenecks

| Candidate | Verdict |
|---|---|
| Query throughput | 0.097 concurrent — **not a bottleneck** |
| Connections | 19 % of backends, ~13 % of pooler — **not a bottleneck** |
| Storage | 3.6 GB — **not a bottleneck** |
| Locking | bounded to 5 s since TRE-1852 — **not a bottleneck** |
| **Query latency tail** | **`bot_notifications` at 7,054 ms and 1,075 ms — YES** |
| **Observability** | **no latency metric; the tail was invisible — YES** |
| Maintenance debt | 49 % index ratio, ~120 MB unused — yes, slowly |
| ~~st-api CPU cap~~ | **Unsupported.** CFS throttling 0.14–0.49 %, 0.42–0.52 cores against a 1000m limit |

---

## 18. Future Bottlenecks

| Scale | First wall | Why | Revealing metric |
|---|---|---|---|
| 2× | none | 0.2 concurrent queries | — |
| **5×** | **hot set exceeds `shared_buffers`** | ~2.4 GB working set vs 2 GB buffers | cache hit ratio < 98 % |
| 5× | `bot_notifications` cardinality | max user already at 338 k rows | per-user row count |
| 10× | pooler clients ~320 of 800 | *(corrected from "500" — phantom 60 removed)* | pool gauges *(missing)* |
| 20× | **write throughput** | 204 M updates on default autovacuum | **UNKNOWN — requires load test** |

Memory pressure arrives before connection pressure — the opposite of the intuitive worry.

---

## 19. Risk Register

| # | Risk | Sev | Likelihood | Evidence |
|---|---|---|---|---|
| 1 | Two slow queries remain in prod until `dev` ships | **P1** | **Certain until deployed** | §6 |
| 2 | No latency metric → the next tail regression is equally invisible | P1 | High | O1 |
| 3 | `bot_tx_attempts.cost_lamports` never populated → costs possibly never deducted | P1 | **Confirmed present** | I3 |
| 4 | `tracked_wallet_trades` unbounded at 48 % of DB | P2 | Certain | D2 |
| 5 | Index write amplification grows per migration | P2 | Certain | I1, I2 |
| 6 | st-ai has no `command_timeout` | P3 | Medium | C2 |
| 7 | `idle_in_transaction_session_timeout = 0` | P3 | Low | §11 |
| 8 | Migration guard blind to concurrent PRs | P2 | Medium | B1 |
| 9 | st-indexerd pools lack `acquire_timeout` | P2 | Low | C1 |

---

## 20. Measurement / SLO Framework

| Metric | Current | Target | Warn | Critical | Source |
|---|---|---|---|---|---|
| Query p95 | **UNKNOWN — MUST MEASURE** | < 50 ms | 100 ms | 500 ms | needs sqlx histogram |
| Query p99 | **UNKNOWN — MUST MEASURE** | < 200 ms | 500 ms | 2 s | same |
| **Slowest query mean** | **7,054 ms** | < 100 ms | 500 ms | 2 s | `pg_stat_statements` |
| Slow-query rate (>1 s) | **UNKNOWN — MUST MEASURE** | < 0.1 % | 1 % | 5 % | needs `log_min_duration_statement` |
| Backend connections | 31 / 160 (19 %) | < 50 % | 70 % | 85 % | `pg_stat_activity` |
| Pool in-use, fleet | 4 of 54 covered (~52 % of fleet) | < 60 % | 70 % | 85 % | needs 3 exporters |
| Cache hit ratio | 99.62 % | > 99 % | 98 % | 95 % | `pg_stat_database` |
| Index / heap ratio | **49 %** | < 40 % | 50 % | 65 % | `pg_indexes_size` |
| Largest table | **1,743 MB (48 % of DB)** | < 5 GB | 5 GB | 10 GB | `pg_total_relation_size` |
| Max per-user notification rows | **338,524** | < 50,000 | 100,000 | 500,000 | direct count |
| DB growth | ~0.4 GB/mo | — | 2 GB/mo | 5 GB/mo | needs tracking |
| Deadlocks | 0 / 24 h | 0 | > 1/h | > 10/h | `pg_stat_database` |
| Lock wait p95 | **UNKNOWN — MUST MEASURE** | < 50 ms | 500 ms | 3 s | needs `log_lock_waits` |

**Five of thirteen metrics are unmeasurable today.** That is the finding, not an incidental gap.

---

## 21. Target Postgres Architecture

**No topology change is justified. The target is the current architecture, deployed, maintained and observed.**

```
CURRENT                          TARGET
───────                          ──────
Single primary                   Single primary              ← unchanged
PgBouncer transaction pool       PgBouncer                   ← unchanged
No replica                       No replica                  ← justified: 0.097 concurrency
No partitioning                  No partitioning             ← justified: largest table 1.7 GB
Two slow queries in prod         Two indexes deployed        ← DEPLOY (already in dev)
No retention on the top table    Retention incl. tracked_wallet_trades  ← ADD
Pool metrics: st-api only        Pool metrics: 3 real pools  ← ADD (not st-ws-server: no pool)
No latency metric                Query latency histogram     ← ADD
261 indexes, 49 % of DB          ~250 after audit            ← REMOVE unused
```

Every change is a deploy, a measurement, or a deletion. **Nothing new enters the data path.**

| Rejected option | Why | Trigger that would change it |
|---|---|---|
| Read replica | 0.097 concurrent queries | PG CPU > 50 % sustained |
| Partitioning | largest table 1.7 GB | any table > 20 GB |
| Sharding | 3.6 GB total | not foreseeable |
| Further tier upgrade | Large is 19 % utilised | sustained CPU > 60 % |
| New cache tier | no read load worth removing | read p95 > 100 ms *after* indexes ship |

---

## 22. DO NOW / DO LATER / DON'T DO

### DO NOW

1. **Deploy `dev` → `main`.** Migrations `20260831000001` and `20260831000004` fix a 7,054 ms and a 1,075 ms live query. They are merged to `dev` and absent from production. This is the highest-value action in the document and it requires no new work.
2. **`SELECT pg_stat_statements_reset();`** — one minute; precondition for everything else.
3. **Ship TRE-1850** — drops the dead `bot_tx_attempts_bot_idx`, removes 6.4 M sequential scans, and forces the question of whether attempt costs are ever deducted.
4. **Add the sqlx latency histogram and pool exporters for st-api, st-botd, st-ai** (not st-ws-server — it has no pool). Without this, the next §6 stays invisible.

### DO LATER — with triggers

5. Retention design for **`tracked_wallet_trades`** (48 % of the DB) — a product decision, so raise it explicitly.
6. Retention on `bot_notifications` — 112 k rows/day, one user at 338 k.
7. `log_min_duration_statement = 1000` and `log_lock_waits = on` — 30 minutes for the two biggest blind spots.
8. Review the 10 unused indexes **after 30 days of post-reset statistics**; treat PKs separately from secondary indexes.
9. Add `acquire_timeout` to st-indexerd's five pools; add `command_timeout` to st-ai's.
10. `idle_in_transaction_session_timeout = 60s`.
11. Extend the migration guard to see open PRs.
12. Drop the 3 duplicate indexes (cleanliness; saving ≈ 0).

### DON'T DO

- **Don't add a read replica, partition, or shard.** 3.6 GB, 0.097 concurrency.
- **Don't upgrade the tier again.** Upgraded 2026-08-30; 19 % utilised.
- **Don't add caching.** The two slow queries need indexes, not a cache over a bad plan.
- **Don't raise `maxReplicas` to 8.** Rev 1 recommended this on a CPU-saturation argument that **CFS throttling data does not support** (0.14–0.49 %). The HPA's own comment names **6** as the exit value. If it is raised at all, raise it to 6, on a stated capacity case, not to 8 on this one.
- **Don't drop primary keys** on `idx_scan = 0` alone — uniqueness and replica identity are separate from lookup.
- **Don't treat autovacuum as broken.** It absorbed 111 M updates on `wallet_balances`; the "88.8 % dead" figure is 1,137 rows.
- **Don't prioritise S1.** Most of those tables have 0–138 rows.

---

## 23. Phased Execution Plan

| Phase | Task | Pri | Evidence | Impact | Risk | Effort | Success metric |
|---|---|---|---|---|---|---|---|
| **0 — Ship what exists** | Deploy `dev` → `main` | **P0** | §6 | 7,054 ms → sub-ms | low | deploy | query mean < 100 ms |
| 0 | `pg_stat_statements_reset()` | P1 | §9 | true baseline | none | 1 min | fresh stats |
| **1 — See** | sqlx latency histogram | P1 | O1 | first-ever p95 | low | 1 d | p95 in Grafana |
| 1 | Pool gauges × 3 real pools | P1 | O2 | 52 % → 100 % | low | 0.5 d | all pools visible |
| 1 | `log_min_duration_statement`, `log_lock_waits` | P2 | O1, §11 | slow queries + lock holder | low | 30 min | logs populated |
| **2 — Verify** | Re-measure after deploy + reset | P1 | §9 | confirms Phase 0 | none | 1 d | tail gone |
| 2 | Ship TRE-1850 | P1 | I3 | 6.4 M seq scans | low | in flight | seq_scan flat |
| 2 | Decide `cost_lamports` semantics | P1 | I3 | accounting correctness | — | 0.5 d | documented |
| **3 — Lifecycle** | `tracked_wallet_trades` retention decision | P1 | D2 | 48 % of DB | **product** | 2 d | policy agreed |
| 3 | `bot_notifications` retention | P2 | D2 | 112 k rows/day | med | 1 d | bounded |
| **4 — Hygiene** | Review 10 unused indexes | P2 | I2 | ~120 MB + writes | med | 0.5 d | per-index decision |
| 4 | `acquire_timeout` ×5, `command_timeout` ×1 | P2 | C1, C2 | boot hangs | low | 2 h | set |
| 4 | `idle_in_transaction_timeout` | P3 | §11 | lock safety | low | 15 min | 60 s |
| 4 | Migration guard sees open PRs | P2 | B1 | prevents broken dev | low | 0.5 d | guard catches it |
| **5 — Scale prep** | Load-test write ceiling | P1 | §18 | unknown at 20× | med | 3 d | ceiling documented |
| 5 | Autovacuum tuning *(only if warranted)* | P3 | S2 | — | low | 2 h | dead tuples stable |

---

## 24. Scaling Trigger Rules

- **Cache hit ratio < 98 % for 1 h** → the hot set has outgrown `shared_buffers`; add RAM. *(99.62 % today; ~2.4 GB working set vs 2 GB buffers.)*
- **Any query mean > 500 ms** → investigate immediately. *(A 7,054 ms query survived months because nothing watched this.)*
- **Backend connections > 80 of 160** → investigate. *(31 today.)*
- **Pooler clients > 400 of 800** → re-derive per-pod budgets from `maxReplicas`. *(~104 today.)*
- **Pool in-use > 70 % for 5 m** → raise budget or cut hold time. *(Alert fires at 85 %; peak 22 %.)*
- **Any table > 5 GB** → retention required. *(Largest 1.74 GB.)*
- **Any user > 500 k rows in one table** → per-user cardinality is now a query-plan risk. *(Max 338 k today.)*
- **Index / heap ratio > 65 %** → index audit. *(49 % today.)*
- **PG CPU > 50 % sustained 1 h** → the first genuine trigger for a read replica. *(Idle today.)*
- **Query p95 > 100 ms for 10 m** → investigate. **BASELINE REQUIRED — not settable until Phase 1.**
- **Write throughput ceiling** → **UNKNOWN. Requires load test (Phase 5).** No threshold should be invented before then.

---

## 25. Final Prioritized Action List

1. **Deploy `dev` to `main`.** Two indexes fixing a 7,054 ms and a 1,075 ms live query are merged and undeployed. No new work required.
2. **Reset `pg_stat_statements`.** One minute; stops the team optimising queries fixed a week ago.
3. **Ship TRE-1850** — 6.4 M sequential scans, and answers whether attempt costs are silently unbilled.
4. **Add the latency histogram + 3 pool exporters.** Five of thirteen SLO metrics are unmeasurable; this is why finding §6 took an audit to surface.
5. **Enable `log_min_duration_statement` and `log_lock_waits`.** 30 minutes for the two largest blind spots.
6. **Decide retention for `tracked_wallet_trades`** — 48 % of the database, and a product decision rather than a purely technical one.
7. **Audit the 10 unused indexes** after 30 days of clean statistics.
8. **Add the missing pool timeouts** (`acquire_timeout` ×5, `command_timeout` ×1).
9. **Extend the migration guard** to see concurrent PRs.
10. **Load-test the write ceiling** — the only genuinely unknown scaling limit.

---

## Where Postgres is *not* at fault

| Symptom | Actual cause |
|---|---|
| WebSocket latency / freshness | **Not Postgres** — st-ws-server holds no Postgres connection |
| Market-data staleness | Upstream ingestion |
| Connection pressure | 19 % of backends; ~13 % of pooler clients |
| Query throughput | 0.097 concurrent queries |
| st-api replica cap | A policy value, not a database limit — and the CPU case for raising it is **unproven** |

Directing capacity spend at Postgres would optimise the component with the most headroom. **Directing it at the two undeployed indexes and the missing latency metric addresses the only Postgres problem that reaches users.**

---

## Appendix — Confirmation status

| Claim | Status | Source |
|---|---|---|
| 0.097 concurrent queries | **CONFIRMED** ×2 | delta measurement, independently reproduced at 0.074 |
| 7,054 ms token-identity query | **CONFIRMED** | `pg_stat_statements` + `EXPLAIN` cost 33,267 |
| 1,075 ms capped unread query, Sort-before-Limit | **CONFIRMED** | `EXPLAIN` |
| Both fixes in `dev`, absent from `main` | **CONFIRMED** | `git ls-tree origin/main` vs `origin/dev` |
| `tracked_wallet_trades` = 48 % of DB | **CONFIRMED** | `pg_total_relation_size` |
| Indexes 49 % of database | **CONFIRMED** | `pg_indexes_size` vs `pg_relation_size` |
| `tracked_wallet_trades_pkey` 77 MB, 0 scans | **CONFIRMED** | `pg_stat_user_indexes` |
| `bot_tx_attempts.cost_lamports` never > 0 | **CONFIRMED** | direct `count(*)` |
| Max per-user notifications 338,524 | **CONFIRMED** | direct count |
| Fleet ≈104 connections, not 164 | **CONFIRMED** | st-ws-server has no `sqlx`/`st-db`/`DATABASE_URL` |
| st-api CPU saturation | **CONTRADICTED** | CFS throttling 0.14–0.49 % |
| `pool.rs` mandates `statement_cache_capacity(0)` | **CONTRADICTED** | `pool.rs:27-31` says the opposite |
| C1 linked to the 2026-08-01 incident | **CONTRADICTED** | that was an external client's `search_path` |
| Lock-holder identity | **UNKNOWN** | requires `log_lock_waits` |
| Query p95 / p99 | **UNKNOWN** | no metric exists |
| Write ceiling at 20× | **UNKNOWN** | requires load test |
| Unused PKs safe to drop | **LIKELY NOT** | uniqueness / replica identity unverified |
| `provider_health` unused in prod | **LIKELY** | no callers in repo |
