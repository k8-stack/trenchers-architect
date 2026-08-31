# PostgreSQL Architecture Audit — Solana Terminal

**Date:** 2026-08-31
**Scope:** **PostgreSQL only.** ClickHouse, Redis and object storage are out of scope and appear only where they change a Postgres conclusion.
**Method:** 5 parallel code investigations across the whole codebase, cross-checked against the live production database (Supabase project `bynujapzlohulagszxoe`, Frankfurt) and Prometheus.
**Constraint:** Investigation only. No code, schema, migration or configuration was changed.

Findings are tagged **CONFIRMED** (proven by code, config or measurement), **LIKELY** (strongly indicated, needs runtime confirmation), or **UNKNOWN** (not determinable from the repo).

---

## 1. Executive Summary

**Postgres is not a performance problem. It is a maintenance and observability problem.**

Measured on the live database:

| Metric | Value | Assessment |
|---|---|---|
| Database size | 3,651 MB | small |
| Query rate | 202 q/s | modest |
| **Execution time consumed** | **97 ms of busy-time per second** | **0.097 concurrent queries** |
| Connections in use | 31 of 160 (19 %) | 40× headroom |
| Peak pool utilisation, 24 h | 22 % of one pod's pool | never close to saturation |

By Little's Law the entire fleet needs **under one connection busy at any moment**. There is no capacity argument for a replica, a shard, a proxy, or another tier upgrade.

What *is* wrong:

1. **Indexes are 49 % of the database** — 1,785 MB of indexes against 1,843 MB of heap, 261 indexes across 125 tables. Several of the largest are **never used**, including a **77 MB primary key with 0 scans**.
2. **The workload is update-heavy in a way nobody tuned for** — **204 million updates against 23.6 million inserts** (8.6 : 1), with autovacuum left on stock defaults. Two tables sit above 83 % dead tuples.
3. **There is exactly one retention job in the entire schema.** 27+ append-only tables grow forever.
4. **There is no Postgres query-latency metric anywhere** — no histogram, no DB spans, no slow-query log. We cannot answer "what is our p95".
5. **Pool metrics cover 54 of ~164 possible connections.** Three services hold pools and export nothing.
6. **st-api is capped at 3 pods by a relief valve whose stated exit condition has been met.**

The single highest-leverage action is not a database change at all: **raise the st-api replica cap**, because the constraint it was protecting no longer exists.

> **Scope note.** The heaviest database load in this system is not in Postgres. That analysis was removed from this document at your request; it is preserved in git history at commit `be0d866` if it is ever wanted.

---

## 2. Current Postgres Architecture

**CONFIRMED.** One primary. No replicas, no sharding, no partitioning, no `pg_cron`.

```
                    ┌─────────────────────────────────────────┐
                    │  Supabase Postgres 17.6 — "Large"       │
                    │  2 dedicated vCPU · 8 GB RAM            │
                    │  shared_buffers 2 GB · eff_cache 6 GB   │
                    │  max_connections 160 (157 usable)       │
                    └───────────────┬─────────────────────────┘
                                    │
              ┌─────────────────────┴──────────────────────┐
              │  PgBouncer — transaction mode :6543         │  ← all app traffic
              │  800 client connections (Large tier)        │
              └─────────────────────┬──────────────────────┘
                                    │
   ┌──────────────┬─────────────────┼──────────────────┬─────────────────┐
   │              │                 │                  │                 │
st-api        st-botd          st-indexerd           st-ai        (st-ws-server:
3 pods        1 pod            1 pod                 1 pod         NO Postgres
18/pod        20/pod           6 ad-hoc pools        asyncpg        connection)
= 54          = 20             of 1–2 each           10/10

                     :5432 direct  ← migrations ONLY
```

Two structural decisions, both **CONFIRMED** and both correct:

- **Apps use the pooler (`:6543`), migrations use the direct port (`:5432`).** Migrations run on a single dedicated connection, never the pooled path — a fix from the 2026-07-10 stranded-advisory-lock outage where sqlx's session-scoped `pg_advisory_lock` stranded on a recycled PgBouncer backend and crash-looped st-botd (`crates/st-db/src/pool.rs:69-133`).
- **`statement_cache_capacity(0)`** on the canonical pool (`pool.rs:51`) — required under transaction-mode pooling.

---

## 3. Data Flow Through Postgres

**Writes reaching Postgres:**

```
Redis grpc:wallet:*  → st-api wallet_tracker  → tracked_wallet_trades (UNNEST batch)
                                              → wallet_balances / tracked_wallets (2-stmt flush /2s)
User swap / bot fill → st-engine record_trade → trades, positions, fee_ledger, trade_audit
Bot engine           → st-botd               → bot_trades, bot_gate_stats (60s flush), bot_notifications
AI chat turn         → st-ai (asyncpg)       → ai_conversations, ai_sessions, ai_interactions
```

**Reads from Postgres:** st-api HTTP handlers, st-botd/st-sniper engine loops, st-ai chat turns. **st-ws-server never touches Postgres** — every value it pushes over WebSocket arrives via Redis from a producer loop.

That last point matters for attribution: **WebSocket latency can never be a Postgres problem.**

---

## 4. Inventory

**CONFIRMED.** 125 tables in `pg_stat_user_tables`, 89 created by migrations, **261 indexes**, 3,651 MB total.

### Largest tables

| Table | Total | Heap | Index | Index % | # idx | Inserts/day | Dead % |
|---|---|---|---|---|---|---|---|
| `tracked_wallet_trades` | 1,770 MB | 817 MB | **953 MB** | **54 %** | 6 | 21,003 | 10.0 |
| `bot_notifications` | 706 MB | 402 MB | 304 MB | 43 % | 3 | **112,446** | 0.1 |
| `bot_trades` | 465 MB | 261 MB | 204 MB | 44 % | 6 | 43,122 | 0.0 |
| `bot_gate_stats` | 275 MB | 127 MB | 149 MB | **54 %** | 2 | 11,406 | 3.6 |
| `portfolio_snapshots` | 102 MB | 37 MB | **65 MB** | **64 %** | 4 | 3,369 | 0.0 |
| `sol_usd_minute` | 74 MB | 44 MB | 30 MB | 41 % | 1 | 5,346 | 0.0 |
| `bot_sell_claims` | 68 MB | 34 MB | 33 MB | 49 % | 1 | 7,157 | 0.1 |
| `fee_ledger` | 32 MB | 21 MB | 11 MB | 35 % | 6 | 14,940 | 0.0 |
| `bot_tx_attempts` | 29 MB | 18 MB | 11 MB | 39 % | 3 | 634 | **14.0** |

### Small tables with extreme update rates

| Table | Live rows | Updates | Dead % | Index scans |
|---|---|---|---|---|
| `wallet_balances` | 555 | **111,087,934** | **88.8 %** | 431 M |
| `tracked_wallets` | 633 | **20,672,058** | **83.4 %** | 125 M |

---

## 5. Write-Path Analysis

**CONFIRMED — the write paths are well engineered.** They were rebuilt after a real incident and the design reflects it.

| Path | Batching | Idempotent | Concurrency control |
|---|---|---|---|
| `tracked_wallet_trades` | one `UNNEST` multi-row insert per transaction, covering every user tracking that wallet | `ON CONFLICT (tracked_wallet_id, signature) DO UPDATE` | `TRADE_DB_CONCURRENCY = 4` semaphore, scoped tightly around only the DB call |
| `wallet_balances` + `tracked_wallets` | coalesced in a DashMap, flushed as exactly **2 statements per 2 s window** regardless of event rate | `ON CONFLICT` | buffer retained on failure |
| `bot_gate_stats` | in-RAM deltas, 60 s flush | upsert | — |
| `bot_notifications` | batch insert | — | — |

The wallet-meta design replaced a per-frame round-trip pattern that caused a production P0: *"an unbounded `tokio::spawn` per frame drained the sqlx pool"* (`crates/st-db/src/repo_trackers.rs:493-497`, 2026-08-21). Rows are pre-sorted by conflict key so deadlocks between concurrent st-api replicas are structurally impossible rather than merely rare, with 2 immediate retries as backstop (`repo_trackers.rs:577-599, 640-664`).

### W1 — Trade recording is four non-transactional writes (P2, CONFIRMED)

`TradeService::record_trade` performs four separate round trips after the on-chain fill has already landed:

1. `trades` insert — **plain INSERT, no `ON CONFLICT`, no retry** (`repo_trades.rs:300-326`)
2. position ledger read + update
3. `fee_ledger.insert_realised` — the only one with pool-level retry
4. `trade_audit` — best-effort, errors swallowed

None share a transaction. The code documents the accepted risk explicitly:

> `"trade recorded on-chain but DB insert failed — reconciliation needed"` — `crates/st-engine/src/trade_service.rs:1050-1055`

This is a deliberate trade-off (the on-chain fill cannot be rolled back), but it means a Postgres blip produces silent divergence between chain truth and ledger truth, repaired only by reconciliation.

### Non-finding worth stating

**No transaction anywhere in the workspace spans a non-database await.** Verified across every `st-db` repo module — no `reqwest`, no `RpcClient`, no `solana_client` inside a `begin()`/`commit()` span. Transaction boundaries exist exclusively in `st-db`; `st-engine` and `st-botd` contain no `.begin()` calls at all. That is unusual discipline and should be preserved.

---

## 6. Read-Path Analysis

### R1 — OFFSET pagination on a user-facing route (P2, CONFIRMED)

`GET /trades` has two branches. The cursor branch is clean keyset pagination. The **default branch — hit whenever the client omits `before`** — uses `LIMIT $n OFFSET $((page-1)*size)` (`crates/st-db/src/repo_trades.rs:199,214`), kept deliberately for backward compatibility (`routes/trades.rs:284-286`). OFFSET re-scans skipped rows, so cost grows with page depth.

`GET /admin/accounting/user-ledger` is worse in kind but admin-only: a **5-CTE aggregate over every money table**, re-run per page view with `OFFSET` (`repo_accounting.rs:172-238`). `limit` is clamped to 1000 with an explicit comment that an unbounded limit *"is a trivial way to pin a database connection"*.

### R2 — Queries with no LIMIT (P3, CONFIRMED)

Roughly 20 list queries `fetch_all` with no row cap, bounded only by an assumption about per-user cardinality:

`repo_trackers::list_by_user`, `repo_copytrade::list_by_user`, `repo_alerts::list_by_user`, `repo_bots::list_by_user` / `list_active_in_region`, `repo_positions::list_by_user`, `repo_orders::list_active_by_user` / `list_all_active`, `repo_users::all_privy_wallets*`, `repo_user_feature_flags::flags_for_user`.

None is dangerous today. None has a backstop either — a single user who accumulates thousands of alerts or orders turns a page load into an unbounded read.

### R3 — Per-request aggregates (P2, CONFIRMED)

`PgAccountingRepo::totals()` runs full `SUM`/`COUNT`/`GROUP BY` over `fee_ledger`, `rakeback_accruals`, `referral_earnings`, `rakeback_claims` and `users` on **every call**. The module defends this deliberately — *"no summary table… would create a second version of the truth"* (`repo_accounting.rs:1-7`) — and the background ticker limits it to a 5-minute cadence. But the admin HTTP route re-runs the same aggregate on every page view with no cache.

`PgTradeRepo::quest_stats` similarly runs a per-user `COUNT` + `SUM` over `trades` on every Rewards page load.

### R4 — N+1 inside a 2-second tick (P3, CONFIRMED)

`crates/st-api/src/portfolio_pnl.rs:449-470` loops active users and issues `list_by_user` per user, every 2 s. Mitigated by a 15 s in-process TTL cache (`pos_cache`), so the real rate is one query per user per 15 s — but the shape is a query inside a loop over users.

### R5 — Notification badge queries (P1, fix in flight)

The unread-count and inbox endpoints were the two slowest user-facing paths in the database. Root cause: `read_at IS NULL` is a NullTest, not equality, so the `(user_id, read_at, created_at DESC)` index could not supply the ordering — the `LIMIT` bounded the output but never the work. Tracked as TRE-1849; PR #1735 merged 2026-08-31.

---

## 7. Schema Audit

**CONFIRMED.** No declarative partitioning, no inheritance partitioning, **no `pg_cron`** anywhere in the repo. **Zero `DROP TABLE` in 155 migrations** — every table ever created still exists.

### S1 — 19 tables have no index beyond the primary key (P2)

`tokens`, `sniper_configs`, `user_ai_memory`, `wallet_balances`, `bot_sell_claims`, `bot_sweeps`, `kol_wallets`, `sol_usd_hourly`, `sol_usd_minute`, `wallet_deposit_cursor`, `user_quest_awards`, `rakeback_accruals_usdc_quarantine`, `admin_users`, `dca_leg_settlements`, `wallet_token_snapshots`, `wallet_token_accounts`, `pf_aggregator_state`, `pf_oracle`, `system_flags`.

Two are documented deliberate decisions — `wallet_token_accounts` / `wallet_token_snapshots` carry an in-migration comment: *"No second index: nothing queries these rows by mint today, and an unused index is pure write cost on a table the stream writes to on every trade"* (`20260804000001_wallet_token_holdings.sql:82-85`). That reasoning is exactly right, and §8 shows it was not applied consistently elsewhere.

### S2 — The workload is update-heavy and nothing is tuned for it (P1, CONFIRMED)

Since 2026-05-22: **23,646,987 inserts** against **204,000,000 updates** — a **8.6 : 1 update-to-insert ratio**.

Autovacuum runs on stock defaults:

| Setting | Value | Implication |
|---|---|---|
| `autovacuum_vacuum_scale_factor` | **0.2** | a 1.8 M-row table accumulates **~368 k dead tuples** before vacuum triggers |
| `autovacuum_analyze_scale_factor` | 0.1 | planner statistics lag on churning tables |
| `autovacuum_max_workers` | 3 | shared across 125 tables |
| `autovacuum_naptime` | 60 s | — |

The consequence is visible: `wallet_balances` at **88.8 % dead tuples** (555 live rows in 24 MB), `tracked_wallets` at **83.4 %**, `bot_tx_attempts` at 14 %. Supabase's advisor independently flags `wallet_balances` for bloat.

These are small tables so the absolute waste is modest, but they are also the **hottest-read tables in the database** (431 M and 125 M index scans respectively) — every read pays for the bloat.

---

## 8. Index Audit

**This is the most substantial Postgres finding in the audit.**

### I1 — Indexes are 49 % of the database (P1, CONFIRMED)

| | Size |
|---|---|
| Total heap | 1,843 MB |
| **Total indexes** | **1,785 MB** |
| Database | 3,651 MB |

261 indexes across 125 tables. On the biggest tables the ratio is worse than average: `portfolio_snapshots` is **64 % index**, `tracked_wallet_trades` and `bot_gate_stats` **54 %**.

Every index is write amplification on a workload doing 204 M updates.

### I2 — Large indexes that are never used (P1, CONFIRMED)

Measured from `pg_stat_user_indexes` since 2026-05-22:

| Index | Size | Scans |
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

**~120 MB of index that has answered zero queries in three months.**

The headline case is `tracked_wallet_trades_pkey`: a **77 MB UUID primary key with 0 scans**, on a table taking 21 k inserts and heavy updates per day. Nothing ever looks a row up by `id` — access is by `(user_id, mint)`, `(user_id, detected_at)` or `(tracked_wallet_id, signature)`. It is pure write cost and 4 % of the entire database.

**Caveat before anyone drops a primary key:** a PK also enforces uniqueness and may be required for replication identity. `fee_ledger_pkey`, `treasury_sweeps_pkey` and `bot_trade_failures_pkey` are `BIGSERIAL` surrogate keys — the *index* is unused for lookup but the *constraint* may still be doing work. This needs a per-table decision, not a sweep. **LIKELY safe to drop the non-PK entries; the PKs need review.**

### I3 — Three exact duplicate indexes (P3, CONFIRMED)

Each is a `UNIQUE` column constraint (which creates its own index) plus a redundant plain index created a few lines later in the same migration, never dropped:

| Column | UNIQUE at | Duplicate at |
|---|---|---|
| `users.wallet_address` | `20260405_000001_initial_schema.sql:10` | `:15` |
| `referrals.code` | `:114` | `:118` |
| `privy_wallets.address` | `20260416000001_privy_wallets.sql:21` | `:25` |

Plus five composite-prefix redundancies where a later composite index made an earlier single-column one redundant: `trades.user_id`, `copy_targets.user_id`, `portfolio_snapshots.user_id`, `tracked_wallets.user_id`, `tracked_wallet_trades.tracked_wallet_id`.

### I4 — An index that can never be used (P2, CONFIRMED)

`bot_tx_attempts_bot_idx` is partial on `cost_lamports > 0`, and **zero rows satisfy that predicate** — confirmed by direct query. The column is never populated. Result: **6.4 million sequential scans** of a 64 k-row table, because the free-balance query's subquery has no usable index.

That subquery also always returns 0, which raises a second question: if attempt costs are never recorded, they are never deducted from free balance. **That is a possible silent accounting gap, not just a performance one.** Tracked as TRE-1850.

---

## 9. Query Performance Audit

### The measurement trap — read this before optimising anything

**`pg_stat_statements` is cumulative since 2026-05-22 and actively misleads.**

Its #1 entry accounts for **74.8 % of all recorded database time**: the `tracked_wallet_trades WHERE user_id AND mint` query, at a 397 ms cumulative mean. That query was **fixed on 2026-08-25** by `idx_tracked_wallet_trades_user_mint_time`.

A 19-second delta measurement taken during this audit shows it now runs at **~1 ms**. Anyone reading the cumulative totals today would spend their effort re-optimising a solved bug.

**Action: `SELECT pg_stat_statements_reset();`** — one minute of work, and it is a precondition for every other measurement in this document.

### Live workload (delta-measured, 19 s window)

| | |
|---|---|
| Queries | 3,856 → **202 q/s** |
| Execution time | 1,847 ms → **97 ms busy per second** |
| Little's Law | **0.097 average concurrent connections** |

### Historical query costs, for calibration

Two queries were, at their peak, the #2 and #4 costs in the entire database — both documented in code with their measured numbers, both since fixed:

- `unread_count_by_bot` — **2.3 s average × 21 k calls**
- `unread_count` — **760 ms average × 42 k calls**
  (`crates/st-db/src/repo_bot_notifications.rs:310-338`)

This is the healthiest pattern in the codebase: measured cost recorded in the comment beside the fix.

---

## 10. Connection Pool Audit

**CONFIRMED.** Apps connect through the pooler; migrations direct.

| Service | Pods | Max/pod | Total | Min held | Origin | Pool metrics |
|---|---|---|---|---|---|---|
| st-api | 3 | 18 | 54 | 18 | explicit (`st-api.yaml:167-170`) | ✅ |
| st-ws-server | 3 | 20 | 60 | 15 | **library default** | ❌ *(and it holds no PG connection at all)* |
| st-botd | 1 | 20 | 20 | 5 | **library default** | ❌ |
| st-indexerd | 1 | 6 ad-hoc pools, 1–2 each | ~10 | — | **bypasses `pool.rs`** | ❌ |
| st-ai | 1 | 10 | 10 | 10 | **asyncpg default** | ❌ |
| **Total** | **9** | | **~164** | **53** | | **54 covered** |

Ceilings: **800** pooler client connections, **157** usable direct backends.

### C1 — st-indexerd bypasses every pooler-safety setting (P1, CONFIRMED)

Six ad-hoc `PgPoolOptions` are built inline at `crates/st-indexer/src/bin/st-indexerd.rs:985, 9168, 9214, 9252, 9429, 9470`. Only the first sets `acquire_timeout`. **None of the other five sets `statement_cache_capacity(0)`** — the setting `pool.rs`'s own doc comment declares mandatory against PgBouncer transaction mode.

This is the same failure class as the **2026-08-01 `search_path` poisoning incident**, where session state leaked across pooled connections and 25–40 % of app queries returned `relation "..." does not exist`.

### C2 — st-ai's asyncpg pool is entirely unconfigured (P1, CONFIRMED)

`create_pool(settings.st_ai_database_url)` is called with **no `min_size`, no `max_size`, no `command_timeout`** (`crates/st-ai/src/st_ai/api/app.py:142`) → asyncpg defaults of 10/10 and no query timeout. Its own manifest carries a dated warning that this is **"UNVERIFIED AGAINST asyncpg"** and cross-references the same 2026-08-01 incident class (`k8s/frankfurt/apps/st-ai.yaml:71-86`).

A pool with no `command_timeout` means a single wedged query holds a connection until the server's 120 s `statement_timeout` fires.

### C3 — 60 connections of phantom budget (P3, CONFIRMED)

st-ws-server is configured with a 20-connection pool per pod × 3 pods, but **holds no Postgres connection at all** — verified by grep: no `sqlx`, no `PgPool`, no `st-db` import. Its 60 connections are budget that will never be used but also never accounted for.

### Non-finding

In-use connections measured at **4 / 0 / 0** across st-api pods, 24 h peak 22 %. Provisioning exceeds observed peak ~40× and average demand ~1,700×. **Connections are not scarce and no pool needs to grow.**

---

## 11. Transaction and Locking Audit

Measured before remediation:

| Statement | Calls | Mean | Max |
|---|---|---|---|
| `SELECT state FROM bots … FOR UPDATE` | 332 | 1,855 ms | **113,775 ms** |
| `SELECT config, … FROM bots … FOR UPDATE` | 343 | 1,731 ms | 102,075 ms |
| `SELECT $3 FROM bots … FOR UPDATE` *(uncontended control)* | 34 | **0.1 ms** | 0 ms |
| `pg_advisory_xact_lock` | 2,778 | **24.3 ms** | 36,971 ms |

The uncontended control row is the proof: a `FOR UPDATE` on a primary key costs 0.1 ms, so everything above that is **pure waiting**. And because the advisory lock — taken *first* by all four money paths — averages 24 ms, the long waits are on a `bots` row held by a transaction that **never took the advisory lock**. The holder is therefore outside the paper/live-allocate family.

**Identifying it definitively requires `log_lock_waits`, which prod does not set. UNKNOWN.**

Remediation shipped as TRE-1852 (merged): `SET LOCAL lock_timeout = '5s'` on the three advisory-locked money transactions, with Postgres `55P03` mapped to a new `AppError::Busy` → HTTP 409 carrying an actionable message. Retry is safe because `lock_timeout` aborts the statement, rolling the whole transaction back — a refused operation wrote nothing.

### Server-level settings still open

| Setting | Value | Risk |
|---|---|---|
| `idle_in_transaction_session_timeout` | **0** | a client that dies mid-transaction holds its row locks indefinitely |
| `lock_timeout` (server default) | 0 | overridden per-transaction on money paths only; every other path still waits out `statement_timeout` |
| `statement_timeout` | 120 s | the effective ceiling for any wedged query |

Cumulative deadlocks: **2,462** since 2026-05-22, but **0 in the last 24 hours** — the lock-ordering fixes worked.

---

## 12. Batch Write Audit

Already correct where it matters. `UNNEST` multi-row batching is used in exactly the paths that used to be N-round-trips-per-fan-out:

- `insert_trades_observed_live_batch` — one statement per transaction covering every watcher (`repo_trackers.rs:571-635`)
- `upsert_wallet_meta_batch` — two statements per 2 s window (`repo_trackers.rs:512-556`)
- `repo_bot_gate_stats::upsert_batch`, `repo_sol_usd_minute` chunked upsert

No single-row-insert-in-a-loop pattern exists on any production write path. **No action needed.**

---

## 13. Retention and Storage Audit

### D1 — One retention job in the entire schema (P1, CONFIRMED)

The only live, scheduled Postgres retention anywhere:

- `user_volume_daily`, pruned every 6 h by `crates/st-api/src/tier_job.rs:28-56` → `repo_volume.rs:115-116`

Two other prune functions exist and are **never called**:

- `PgProviderHealthRepo::delete_stale` (`repo_provider_health.rs:68-74`) — zero callers; the whole `provider_health` table appears unused in production
- `PgWalletHoldingsRepo::prune_zero_balances` (`repo_wallet_holdings.rs:279`) — referenced only from its own unit tests

### D2 — 27+ tables grow forever (P1, CONFIRMED)

`access_logs`, `trade_audit`, `admin_audit`, `bot_config_history`, `runtime_config_audit`, `order_events`, `bot_notifications`, `bot_trade_failures`, `bot_gate_stats`, `ai_interactions`, `ai_sessions`, `ai_idempotency_keys`, `bot_tx_attempts`, `portfolio_snapshots`, `trades`, `bot_trades`, `fee_ledger`, all `pf_*`, `wallet_deposits`, `bot_withdrawals`, `x_events`, `rakeback_accruals`, `rakeback_claims`, `referral_earnings`, `tracked_wallet_trades`, `benchmark_runs`, `benchmark_metrics`.

The repo self-reports the pattern honestly for one of them:

> *"There is no retention policy on this table yet; it is worth one when the row count starts mattering."* — `docs/architecture/st-db.md:3091`

### Growth model

| Table | Rows/day | Current | 6-month projection |
|---|---|---|---|
| `bot_notifications` | **112,446** | 706 MB | ~2.0 GB |
| `bot_trades` | 43,122 | 465 MB | ~1.2 GB |
| `tracked_wallet_trades` | 21,003 | 1,770 MB | ~2.3 GB |
| `fee_ledger` | 14,940 | 32 MB | ~90 MB |
| `bot_gate_stats` | 11,406 | 275 MB | ~600 MB |

Whole-database growth is roughly **0.4 GB/month at current traffic** — comfortable against 8 GB of RAM, but the trajectory is monotone and nothing bounds it.

**At 5× traffic** the hot set (~2.4 GB today) approaches the 2 GB `shared_buffers` and starts falling out of cache. That, not disk, is the first Postgres capacity wall.

---

## 14. Backfill and Migration Audit

### Migration mechanics (CONFIRMED)

`sqlx::migrate!` embedded at compile time, run at **pod boot before the server binds** — so a failing migration is a service that never starts. `set_ignore_missing(true)` is deliberate.

Two guards, each built from a real outage:

- `scripts/check-migrations.sh` — duplicate versions and cross-branch collisions vs the merge base *(2026-07-12 staging crash-loop)*
- `scripts/check-migrations-vs-db.sh` — compares the target database's `_sqlx_migrations` checksums against the deploying ref *(2026-08-07 outage where the collision existed only in the database, not in any git ref)*

### B1 — The migration guard is blind to other open PRs (P2, CONFIRMED)

`check-migrations.sh` compares only against `origin/dev`. It **cannot see another open pull request's migrations**. This was demonstrated twice during this audit alone: two separate version collisions between concurrent branches, each of which would have surfaced only as a broken `dev` after the first merge.

### B2 — Concurrent-index migrations accept an invalid index (P2, CONFIRMED, fix merged)

`CREATE INDEX CONCURRENTLY IF NOT EXISTS` is the house pattern, chosen after removing `IF NOT EXISTS` wedged the 2026-08-24 17:14 production deploy. The cost of that choice: an interrupted build leaves `indisvalid = false`, `IF NOT EXISTS` skips the rebuild, and sqlx records the migration as applied — the planner can never use the index and nothing says so.

Closed by TRE-1851 (PR #1741, merged): `run_migrations` now sweeps `pg_index` after every run and logs invalid indexes at ERROR, three-valued so *"could not check"* alerts at the same severity as *"found one broken"*.

### Backfill jobs touching Postgres

All bounded: `wallet_backfill` (per-wallet, RPC-paged), `sol_usd_backfill` (one-time, provider-capped), `backfill_trade_wallets` (one-shot binary), `deposit_ledger` repair (200-row batches every 5 s, leader-locked, `DEPOSIT_LEDGER_REPAIR` default OFF). **No unbounded Postgres backfill exists.**

---

## 15. Caching in Front of Postgres

Modest and appropriate:

| Cache | Fronts | TTL | Bound |
|---|---|---|---|
| `pos_cache` (`portfolio_pnl.rs:111`) | `positions` reads in the 2 s tick | 15 s | per active user |
| `WALLET_LIST_TTL` | active-wallet set | 60 s | — |
| Accounting ticker | full-table money aggregates | 300 s cadence *is* the cache | — |

### The one gap (P3, CONFIRMED)

`st-ai` re-runs a **5-table JOIN** (`ai_model_sets × ai_models ×2 × ai_providers ×2`) **on every chat turn**, with no cache — and again independently in `resolve_summariser_model` (`crates/st-ai/src/st_ai/db/catalog.py:166-220`, callers at `limits.py:645,686`). The table is tiny and rarely written, so this is cheap in absolute terms, but it is a per-request round trip on config data that changes weekly.

**Do not add caching beyond this.** Postgres is at 0.097 concurrency; there is no read load worth removing.

---

## 16. Observability Audit

### O1 — No Postgres query-latency metric exists (P1, CONFIRMED)

- **No `sqlx` latency histogram** anywhere in the repo
- **Zero `#[tracing::instrument]` in `crates/st-db`** — no DB spans, despite Tempo being wired into four binaries and tracing being at Phase 3 of 6
- **No `log_min_duration_statement`** configured anywhere

**We cannot answer "what is our Postgres p95".** Every slow-query discovery in this codebase has been retrospective and manual — the 2026-08-25 migration comment records *"Measured on prod: 16.891 s to return 19 rows"*, found by hand.

### O2 — Pool metrics cover a third of the fleet (P1, CONFIRMED)

`db_pool_connections_{open,idle,max}` is exported by **st-api only** (`crates/st-common/src/metrics.rs:1898-1922`, set at `main.rs:335,339`). st-botd, st-indexerd and st-ai all hold pools and export nothing.

Consequence: `DbPoolSaturated` (>85 % for 5 m) and `ApplicationDatabaseConnectivityCritical` watch **54 of ~164** connections. A leak in st-botd's pool would first be visible as an incident.

### What exists and works

| Alert | Expression | Source |
|---|---|---|
| `DbPoolSaturated` | in-use / max > 0.85 for 5 m | `monitoring-alerts.yaml:1486` |
| `ApplicationDatabaseConnectivityCritical` | open == 0 or idle == 0 for 2 m | `:3301` |
| `DbMissingRelation` | Loki: `relation "..." does not exist` | `loki-alerts.yaml:134` |
| `DbConnectionExhaustion` | Loki: `PoolTimedOut\|max clients reached` | `:142` |

The two Loki rules were written directly from the 2026-08-01 pooler-poisoning incident, and are the closest thing to a latency signal that exists.

### Gaps with no metric and therefore no possible alert

Postgres query latency · slow-query rate · lock wait time · st-botd / st-indexerd / st-ai pool saturation · asyncpg pool state · per-table growth rate · index bloat.

---

## 17. Current Bottlenecks

**Postgres is not currently a bottleneck for anything.** Stated plainly because it is the most important conclusion in this document.

| Candidate | Status |
|---|---|
| Query throughput | 0.097 concurrent queries — no |
| Connections | 19 % of ceiling — no |
| Storage | 3.6 GB of 8 GB RAM — no |
| Locking | worst case bounded to 5 s since TRE-1852 — no |
| **Maintenance debt** | **49 % index ratio, 88 % dead tuples on hot tables — yes, slowly** |
| **Observability** | **no latency metric — yes, structurally** |

The genuine production constraint sitting next to Postgres is **st-api CPU**, capped at 3 pods by an HPA relief valve whose documented exit condition has been satisfied (§22).

---

## 18. Future Bottlenecks

| Scale | First wall | Why | Metric that reveals it |
|---|---|---|---|
| 2× | none | 0.2 concurrent queries | — |
| 5× | **hot set exceeds `shared_buffers`** | 2.4 GB working set vs 2 GB buffers | cache hit ratio falling below ~95 % |
| 5× | pool budget needs re-derivation | 164 → ~300 of 800 | pool gauges *(missing)* |
| 10× | connection ceiling approached | ~500 of 800 pooler | pool gauges |
| 10× | `bot_notifications` at ~1.1 M rows/day | no retention | table size |
| 20× | **write throughput** | 204 M updates already; autovacuum on defaults | **UNKNOWN — requires load test** |

Note the ordering: **memory pressure arrives before connection pressure**, which is the opposite of the intuitive worry.

---

## 19. Risk Register

| # | Risk | Sev | Likelihood | Evidence |
|---|---|---|---|---|
| 1 | No latency metric → next regression invisible until users complain | P1 | **High** | O1 |
| 2 | st-indexerd ad-hoc pools reintroduce `search_path` poisoning | P1 | Low / severe | C1 |
| 3 | st-ai asyncpg has no `command_timeout` — a wedged query holds a connection 120 s | P1 | Medium | C2 |
| 4 | Unbounded tables reach uncomfortable size in 2027 | P2 | **Certain** | D1, D2 |
| 5 | Index write amplification grows with every migration | P2 | Certain | I1, I2 |
| 6 | `idle_in_transaction_session_timeout = 0` → indefinite lock hold | P2 | Low | §11 |
| 7 | Migration guard blind to concurrent PRs | P2 | Medium | B1 |
| 8 | `bot_tx_attempts.cost_lamports` never populated → costs never deducted | P2 | **Confirmed present** | I4 |
| 9 | Autovacuum defaults on an 8.6:1 update workload | P3 | Certain | S2 |

---

## 20. Measurement / SLO Framework

| Metric | Current | Target | Warn | Critical | Source |
|---|---|---|---|---|---|
| Query p95 | **UNKNOWN — MUST MEASURE** | < 50 ms | 100 ms | 500 ms | needs sqlx histogram |
| Query p99 | **UNKNOWN — MUST MEASURE** | < 200 ms | 500 ms | 2 s | same |
| Slow-query rate (>1 s) | **UNKNOWN — MUST MEASURE** | < 0.1 % | 1 % | 5 % | needs `log_min_duration_statement` |
| Backend connections | 31 / 160 (19 %) | < 50 % | 70 % | 85 % | `pg_stat_activity` |
| Pool in-use, fleet | 4 of 54 covered | < 60 % | 70 % | 85 % | needs 3 more exporters |
| Pooler clients | ~164 max of 800 | < 50 % | 70 % | 85 % | **UNKNOWN — not exported** |
| Cache hit ratio | 99.62 % | > 99 % | 98 % | 95 % | `pg_stat_database` |
| Dead tuple % (hot tables) | **88.8 % worst** | < 20 % | 30 % | 50 % | `pg_stat_user_tables` |
| Index / heap ratio | **49 %** | < 40 % | 50 % | 65 % | `pg_indexes_size` |
| Largest table | 1,770 MB | < 5 GB | 5 GB | 10 GB | `pg_total_relation_size` |
| DB growth | ~0.4 GB/mo | — | 2 GB/mo | 5 GB/mo | needs tracking |
| Deadlocks | 0 / 24 h | 0 | > 1/h | > 10/h | `pg_stat_database` |
| Lock wait p95 | **UNKNOWN — MUST MEASURE** | < 50 ms | 500 ms | 3 s | needs `log_lock_waits` |
| Transaction duration p95 | **UNKNOWN — MUST MEASURE** | < 100 ms | 1 s | 5 s | needs instrumentation |
| Temp file bytes | 58 GB cumulative | — | 1 GB/day | 5 GB/day | `pg_stat_database` |

**Seven of fifteen metrics are currently unmeasurable.** That is the finding, not an incidental gap.

---

## 21. Target Postgres Architecture

**No topology change is justified. The target is the current architecture, maintained and observed.**

```
CURRENT                             TARGET
───────                             ──────
Single primary                      Single primary          ← unchanged
PgBouncer transaction pool          PgBouncer               ← unchanged
No replica                          No replica              ← justified: 0.097 concurrency
No partitioning                     No partitioning         ← justified: largest table 1.7 GB
No retention (1 job)                Retention on top 3 tables      ← ADD
Pool metrics: st-api only           Pool metrics: all 4 services   ← ADD
No latency metric                   Query latency histogram        ← ADD
261 indexes, 49% of DB              ~250 indexes after audit       ← REMOVE unused
Autovacuum defaults                 Per-table tuning on hot tables ← TUNE
```

Every addition is observability or maintenance. **Nothing new is introduced into the data path.**

### Why each rejected option is rejected

| Option | Why not | Trigger that would change this |
|---|---|---|
| Read replica | 0.097 concurrent queries; a replica adds lag and cost to solve nothing | PG CPU > 50 % sustained, or read p95 > 100 ms with writes healthy |
| Partitioning | largest table 1.7 GB; partitioning below ~50 GB adds planning cost | any table > 20 GB |
| Sharding | 3.6 GB total | not foreseeable |
| Further tier upgrade | Large is 19 % utilised, upgraded 2026-08-30 | sustained CPU > 60 % |
| New cache tier | no read load worth removing | read p95 > 100 ms after indexes are correct |
| Materialised accounting summary | code argues correctness over cost, and it is right | admin ledger becomes a user-facing route |

---

## 22. DO NOW / DO LATER / DON'T DO

### DO NOW

1. **Raise st-api `maxReplicas` 3 → 8 and lower `ST__DATABASE__MAX_CONNECTIONS` 18 → 8 in one commit.**
   The cap exists because of a 2026-08-23 incident where 6 replicas saturated the *Micro* tier. Its own comment states the exit condition:
   > *"This is a RELIEF VALVE, not a cure — the durable fix is upgrading the Supabase compute tier (Micro → Small+); raise this back to 6 once the DB can feed them."* — `k8s/frankfurt/apps/hpa.yaml:26-33`

   The tier is now **Large** and Postgres is measurably idle. `HpaMaxedOut` is firing at 90 % CPU against a 65 % target. Fleet connections move 164 → 174 of 800 — *further* from the ceiling, not closer.

2. **`SELECT pg_stat_statements_reset();`** — one minute. Precondition for every measurement below.

3. **Ship the four in-flight tickets** — TRE-1849 (merged), TRE-1850, TRE-1851 (merged), TRE-1852 (merged).

### DO LATER — with explicit triggers

4. Query-latency histogram in `st-db` + pool gauges on st-botd / st-indexerd / st-ai — **before the next scale-up**.
5. Retention on `bot_notifications`, `bot_gate_stats`, `portfolio_snapshots` — **when any exceeds 5 GB**.
6. Drop the 3 duplicate indexes and the unused non-PK indexes — **after 30 days of post-reset statistics**.
7. Per-table autovacuum tuning on `wallet_balances`, `tracked_wallets` — **when dead tuples exceed 50 % sustained**.
8. Normalise st-indexerd's 6 ad-hoc pools onto `pool.rs`.
9. Configure st-ai's asyncpg pool explicitly (`min_size`, `max_size`, `command_timeout`).
10. `idle_in_transaction_session_timeout = 60s`.
11. Extend the migration guard to see open PRs.
12. Decide whether `bot_tx_attempts.cost_lamports` should be populated or removed.

### DON'T DO

- **Don't add a read replica.** 0.097 concurrent queries.
- **Don't partition anything.** Largest table is 1.7 GB.
- **Don't shard.** 3.6 GB.
- **Don't upgrade the tier again.** 19 % utilised.
- **Don't add caching.** There is no read load worth removing.
- **Don't add indexes** beyond the in-flight tickets. The database is already 49 % index.
- **Don't autoscale connection pools at runtime.** The bound *is* the admission control — Postgres has none of its own.
- **Don't drop primary keys** on the strength of `idx_scan = 0` alone. Uniqueness and replica identity are separate concerns from lookup.

---

## 23. Phased Execution Plan

| Phase | Task | Pri | Evidence | Impact | Risk | Effort | Success metric |
|---|---|---|---|---|---|---|---|
| **0 — Measure** | `pg_stat_statements_reset()` | P1 | §9 | true baseline | none | 1 min | fresh stats |
| 0 | Query-latency histogram in `st-db` | P1 | O1 | first-ever p95 | low | 1 d | p95 in Grafana |
| 0 | Pool gauges × 3 services | P1 | O2 | 164 vs 54 covered | low | 0.5 d | all pools visible |
| 0 | `log_min_duration_statement = 1000` | P2 | O1 | slow queries visible | low | 15 min | slow log populated |
| 0 | `log_lock_waits = on` | P2 | §11 | names the lock holder | low | 15 min | waits logged |
| **1 — Immediate** | HPA 3→8 + pool 18→8 | **P0** | `hpa.yaml:26-33` | unblocks CPU cap | low | 30 min | `HpaMaxedOut` clears |
| 1 | Merge TRE-1850 | P1 | I4 | removes 6.4 M seq scans | low | in flight | seq_scan flat |
| **2 — Query/schema** | Drop 3 duplicate indexes | P3 | I3 | write cost | low | 1 h | index count −3 |
| 2 | Review 10 unused indexes | P2 | I2 | ~120 MB + write cost | **med** | 0.5 d | per-index decision |
| 2 | Cursor-only `/trades` | P3 | R1 | removes OFFSET | med | 1 d | no OFFSET on hot path |
| **3 — Lifecycle** | Retention: `bot_notifications` | P1 | D2 | 112 k rows/day | med | 1 d | table bounded |
| 3 | Retention: `bot_gate_stats`, `portfolio_snapshots` | P2 | D2 | growth | med | 1 d | bounded |
| 3 | Autovacuum tuning, hot tables | P2 | S2 | 88 % dead | low | 2 h | dead < 20 % |
| **4 — Hardening** | Normalise st-indexerd pools | P1 | C1 | removes incident class | med | 1 d | one pool path |
| 4 | Configure asyncpg pool | P1 | C2 | removes unknown | low | 2 h | explicit sizes |
| 4 | `idle_in_transaction_timeout` | P2 | §11 | lock safety | low | 15 min | set to 60 s |
| 4 | Migration guard sees open PRs | P2 | B1 | prevents broken dev | low | 0.5 d | guard catches it |
| **5 — Scale prep** | Load-test write ceiling | P1 | §18 | unknown at 20× | med | 3 d | documented ceiling |
| 5 | Re-derive pool budgets from `maxReplicas` | P2 | §10 | correct-by-construction | low | 0.5 d | CI asserts budget |

---

## 24. Scaling Trigger Rules

Each threshold derives from a measured value. Where no baseline exists, that is stated rather than invented.

- **Cache hit ratio < 98 % for 1 h** → the hot set has outgrown `shared_buffers`; upgrade RAM.
  *Basis: 99.62 % today; 2.4 GB working set vs 2 GB buffers.*
- **Backend connections > 80 of 160** → investigate before it becomes urgent.
  *Basis: 31 today.*
- **Pooler clients > 400 of 800** → re-derive per-pod budgets from `maxReplicas`.
  *Basis: ~164 max today.*
- **Pool in-use > 70 % for 5 m** → raise the budget **or** cut query hold time.
  *Basis: existing alert fires at 85 %; peak observed 22 %.*
- **Any table > 5 GB** → retention required.
  *Basis: largest is 1.77 GB; whole DB 3.65 GB.*
- **Dead tuples > 50 % on a table with > 1 M index scans** → per-table autovacuum tuning.
  *Basis: `wallet_balances` 88.8 % with 431 M scans.*
- **Index / heap ratio > 65 %** → index audit required.
  *Basis: 49 % today.*
- **PG CPU > 50 % sustained 1 h** → the first genuine trigger for a read replica.
  *Basis: currently idle at 0.097 concurrency.*
- **Query p95 > 100 ms for 10 m** → investigate.
  **BASELINE REQUIRED — cannot be set until Phase 0 ships the histogram.**
- **Write throughput ceiling** → **UNKNOWN. Requires a load test (Phase 5).** No threshold should be invented before that.

---

## 25. Final Prioritized Action List

1. **Raise the st-api replica cap and lower the per-pod pool.** Unblocks a live production constraint; the precondition is already satisfied.
2. **Reset `pg_stat_statements`.** One minute; stops the team optimising a bug fixed six days ago.
3. **Ship TRE-1850** — removes 6.4 M sequential scans and answers whether attempt costs are silently unbilled.
4. **Add the query-latency histogram and three pool exporters.** Seven of fifteen SLO metrics are currently unmeasurable.
5. **Enable `log_min_duration_statement` and `log_lock_waits`.** 30 minutes for the two biggest blind spots.
6. **Retention on `bot_notifications`** — the fastest-growing table at 112 k rows/day.
7. **Audit the 10 unused indexes** after 30 days of clean statistics — ~120 MB and ongoing write amplification.
8. **Normalise st-indexerd's ad-hoc pools and configure st-ai's.** Both are latent repeats of a known incident class.
9. **Tune autovacuum** on the two tables above 83 % dead tuples.
10. **Load-test the write ceiling** — the only genuinely unknown scaling limit.

---

## Where Postgres is *not* at fault

Stated explicitly, because effort is at risk of going to the wrong layer:

| Symptom | Actual cause |
|---|---|
| WebSocket latency / freshness | **Not Postgres** — st-ws-server holds no Postgres connection at all |
| Market-data staleness | Upstream ingestion, not the database |
| st-api 500s under load | **CPU saturation at the HPA cap**, not database capacity |
| Connection pressure | 19 % utilised, 40× headroom |
| Query throughput | 0.097 concurrent queries |

Directing capacity spend at Postgres would be optimising the component with the most headroom in the system.

---

## Appendix — Confirmation status

| Claim | Status | Source |
|---|---|---|
| 0.097 average concurrent queries | **CONFIRMED** | `pg_stat_statements` delta, 19 s window |
| Indexes are 49 % of the database | **CONFIRMED** | `pg_indexes_size` vs `pg_relation_size` |
| `tracked_wallet_trades_pkey` 77 MB, 0 scans | **CONFIRMED** | `pg_stat_user_indexes` |
| 204 M updates vs 23.6 M inserts | **CONFIRMED** | `pg_stat_user_tables` |
| `wallet_balances` 88.8 % dead | **CONFIRMED** | `pg_stat_user_tables` |
| `bot_tx_attempts.cost_lamports` never > 0 | **CONFIRMED** | direct `count(*)` |
| HPA cap rationale obsolete | **CONFIRMED** | `hpa.yaml:26-33` + tier upgrade 2026-08-30 |
| One retention job in schema | **CONFIRMED** | full migration sweep + `grep DELETE FROM` |
| Pool metrics cover 54 of 164 | **CONFIRMED** | `metrics.rs:1898`, `main.rs:335` |
| st-indexerd bypasses pool safety | **CONFIRMED** | `bin/st-indexerd.rs:985,9168,9214,9252,9429,9470` |
| Lock-holder identity | **UNKNOWN** | requires `log_lock_waits` |
| Query p95 / p99 | **UNKNOWN** | no metric exists |
| Write ceiling at 20× | **UNKNOWN** | requires load test |
| Unused PKs safe to drop | **LIKELY NOT** | uniqueness / replica identity unverified |
| `provider_health` unused in prod | **LIKELY** | no callers in repo; external caller not excludable |
