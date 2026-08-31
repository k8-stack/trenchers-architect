# Postgres Production Hardening — Investigation + Execution Plan

**Date:** 2026-09-01
**Scope:** PostgreSQL only (Supabase `bynujapzlohulagszxoe`, Frankfurt, PG 17.6).
**Status of prior work:** PR #1753 shipped and independently verified. This document does **not** reopen it.
**Constraint honoured:** No application code, migration, schema, index or configuration was changed. The single production action taken was `pg_stat_statements_reset()`, explicitly authorised by the brief (§2), with the prior 77 days preserved first to `evidence/pgss-pre-reset-2026-08-31.md`.

**Predecessors:** `database-architecture-audit.md` (rev 3.1) and `database-architecture-audit-review.md`. Treated as context, not truth — and this investigation **retracts one of that document's headline findings** (§12).

---

## 0. Execution Status (added 2026-09-01)

This plan has been **executed**. See
`postgres-production-hardening-execution-report.md` for what shipped, the
evidence, and what is still pending. Eight commits on `anand/pg-hardening`,
PR **#1777** → `dev`.

**Three conclusions in this document were overturned during execution.** They
are left in place below rather than edited away, so the correction is auditable:

| § | Claim here | Corrected by execution |
|---|---|---|
| §13, §17 | `bot_gate_stats` has **zero readers** ("verified across the repo") | **False.** The search was scoped to `*.rs` and missed a Python consumer: st-ai's `_GATE_STATS_SQL` reads it. The Rust `recent_for_bot()` is genuinely uncalled, but the conclusion drawn from that was wrong. The real reader is clamped to 168 h, which is what turned a guessed retention window into a **derived** one. |
| §16, §20 | `bot_gate_stats` needs `autovacuum_vacuum_scale_factor = 0.05` | **Not supported.** Measured: 780 autovacuums, 2,385 autoanalyzes, last run minutes before sampling, dead tuples oscillating 5–14 %. Autovacuum is keeping up. No tuning applied. |
| §7, §8 | st-indexerd has a main pool via `st_db::create_pool` | **False.** It is the only service that never calls `create_pool` and has **no main pool at all**. This is why the boot-seed pools were bounded rather than consolidated — there is nothing to consolidate into. |

One further correction, to the fix itself: §12 recommended adding a covering
index on `bot_tx_attempts`. **Not needed.** Adding `AND cost_lamports > 0` to
the query makes the *existing* partial index usable — no new index, no schema
change. Verified on production: SubPlan 3 `Seq Scan` cost 3,161 → `Index Scan`
cost 2.23; whole statement 4,506 → 1,360.

---

## 1. Executive Summary

**The single most expensive thing in this database is fixed by adding four words to one query.**

`FREE_BALANCE` is **47.3 % of all database execution time** measured on a clean baseline, from **2.3 % of the calls**. Seventy percent of its cost is a sequential scan over `bot_tx_attempts.cost_lamports`. A partial index for exactly that scan already exists and has been sitting unused since it was created — because the query is **missing the predicate that would make it usable**.

```sql
-- current  (SubPlan 3: Seq Scan, cost 3,161)
- COALESCE((SELECT SUM(cost_lamports) FROM bot_tx_attempts WHERE bot_id = b.id), 0)

-- proposed (SubPlan 3: Index Scan, cost 2.23)
- COALESCE((SELECT SUM(cost_lamports) FROM bot_tx_attempts
            WHERE bot_id = b.id AND cost_lamports > 0), 0)
```

Verified by `EXPLAIN` on production: **total query cost 4,506 → 1,360 (−70 %)**. No schema change, no new index, no data migration, and **no finance decision**. Summing rows whose value is `0` and excluding rows whose value is `0` are arithmetically identical.

### The retraction

Rev 3 of the previous audit claimed `cost_lamports = 0` meant *"transaction costs are never deducted from any bot's free balance"* and escalated it to a finance/product decision about real money. **That was wrong, and this investigation withdraws it.** The code path proves the design is deliberate and working:

- `repo_bots.rs:2996` — *"A SUCCESSFUL trade books its own cost via `fees_lamports`; charging the attempt too would double-count it."*
- Successful-trade costs **are** charged, through `SUM(pnl_lamports - fees_lamports)` in SubPlan 1.
- `bot_tx_attempts.cost_lamports` exists only to charge **orphaned** attempts — fee burns with no resulting trade.
- **64,528 of 64,557 attempts (99.96 %) are resolved**, every one to `0`.

`cost_lamports = 0` everywhere means **zero orphaned fee-burning attempts in 28 days**. That is a *health signal*, not an accounting gap. The correct reading is: the accounting is right, and the query is merely paying to prove it 5.9 times a second.

### The five things that matter

1. **The `FREE_BALANCE` predicate** — 47.3 % of DB time, one-line fix, no decision required. P1.
2. **There is no way to read production Postgres logs.** `log_lock_waits` is on, but prod is Supabase-managed: its logs are not in Loki (only `staging/postgres` is), and the Supabase log API returns `Backend error!` on even a trivial query. **The Postgres logging pillar is write-only.** Turning on `log_min_duration_statement` or `log_temp_files` today produces output nobody can read.
3. **Temp spill is already fully attributed** — from `pg_stat_statements.temp_blks_written`, no logging change needed. Three recurring queries account for **58.15 of 59 GB**.
4. **`st-ai` runs on asyncpg defaults** — `min_size=10, max_size=10, command_timeout=None`. Ten connections held permanently and **no query timeout at all**.
5. **`st-indexerd` has six ad-hoc pools, not five**, and the distinction that matters is not `acquire_timeout` — it is that **two are long-lived background loops** holding connections for the process lifetime while three are boot-time and already retry-wrapped.

### What this investigation corrects

| Prior claim | Correction |
|---|---|
| `cost_lamports` = silent accounting gap, finance decision required | **Retracted.** Design is correct and working; 99.96 % resolved; the fix is a query predicate. |
| "Drop the dead index" / "add a covering index" | **Neither.** The existing partial index becomes the right index once the predicate is added. |
| "Lock-wait evidence is sitting in Loki now" | **False.** No prod Postgres logs reach Loki; the Supabase log API is erroring. |
| `log_temp_files = 0` needed to attribute 59 GB | **Not needed.** `pg_stat_statements` already attributes it exactly. |
| Retention on `tracked_wallet_trades` frees 48 % of the DB | **No.** 96.1 % of its rows are < 90 days old; a 90-day policy reclaims ~3.9 % (~67 MB). Retention **bounds growth**, it does not reclaim space. |
| `alerts` poll = 275 M wasted queries | **Already fixed 2026-07-23** (in-memory snapshot). Clean baseline shows 0.9 q/s and 0.0 % of DB time. Pre-fix history only. |
| treasury-sweep CronJob is on a stale image | **Wrong — mine, from the previous turn.** The CronJob spec is on `fe287fe6` = main HEAD. I had read a completed pod from an earlier run. No action. |

---

## 2. Current Verified State

| Item | Verified |
|---|---|
| Prod image | `fe287fe6` on st-api ×3, st-botd, st-ai, st-indexerd, st-ws-server — **equals `origin/main` HEAD** |
| Migrations | 4 applied 2026-08-31 20:19:35–41 UTC, `success = true` |
| Index health | all 4 `indisvalid` + `indisready`; **0 invalid indexes** in `public` |
| Query fixes | 7,054 ms → 0.468 ms; 2,261 ms → 83.9 ms; 750 ms → 85.4 ms (re-measured) |
| treasury-sweep | CronJob `10 * * * *`, image `fe287fe6`, last run 20:10 UTC — **current, no action** |
| Connections | **25 of 160 backends (15.6 %)**, 0 idle-in-transaction, 19 app backends behind PgBouncer |
| `DATABASE_URL` | `db.<ref>.supabase.co:**6543**` — Dedicated Pooler (PgBouncer, transaction mode) ✓ as documented |
| `MIGRATION_DATABASE_URL` | `:**5432**` direct session mode ✓ |
| Migration guards | `check-migrations.sh` + `check-migrations-vs-db.sh`, both wired into **both** deploy workflows |
| Tables | **90 in `public`** (125 total incl. Supabase-managed schemas) |

---

## 3. Fresh Baseline

`pg_stat_statements_reset()` executed **2026-08-31 20:36:26.593 UTC** via the direct `:5432` endpoint (the MCP role lacks the privilege). The prior window (2026-06-15 → 2026-08-31, 77 days) is preserved in `evidence/pgss-pre-reset-2026-08-31.md`.

### Why the reset was necessary — proven three times over

| Query | Cumulative (77 d) | Clean baseline | Verdict |
|---|---|---|---|
| `twt user_id+mint` | 382.4 ms mean | **0.73 ms** | ghost of the pre-2026-08-25 index |
| `alerts` poll | 275.5 M calls, 31.5 q/s | **0.9 q/s, 0.0 % of time** | ghost of the pre-2026-07-23 cache |
| token identity | 7,054 ms mean | **0.468 ms** | ghost of the 2026-08-31 index |

Three separate "top problems" in the old stats were **already-solved work**. Anyone optimising from the cumulative view would have spent weeks re-fixing fixed things.

### Baseline, t + 346 s

| Metric | Value |
|---|---|
| Query rate | **213.9 calls/s** |
| Busy time | **117.2 ms/sec** |
| Concurrency | **0.117 concurrent queries** |
| Distinct query shapes | 145 |
| Temp spill | **0 bytes in 346 s** |
| Connections | 25/160 (15.6 %) |

**The capacity conclusion survives the clean measurement.** 0.117 concurrent queries against 160 available connections. Postgres has no capacity problem.

### Top of the clean baseline

| ms/sec | % of DB time | calls/s | mean | Query |
|---:|---:|---:|---:|---|
| **58.1** | **47.3 %** (all variants) | 5.9 | 9.91 ms | **`FREE_BALANCE`** |
| 12.6 | 10.7 % | 10.1 | 1.25 ms | tracked_wallets + balances join |
| 10.6 | 9.0 % | 14.5 | 0.73 ms | twt `user_id+mint` (was the 382 ms ghost) |
| 9.1 | 7.7 % | 33.5 | 0.27 ms | INSERT tracked_wallet_trades |
| 6.4 | 5.4 % | **88.9** | 0.07 ms | INSERT bot_gate_stats (highest-frequency write) |

**Windows not yet elapsed.** 1 h / 6 h / 24 h baselines are **not** reported — the reset is minutes old. Re-run the queries in §26 at those marks. Per the brief, no measurement is fabricated for a window that has not passed.

---

## 4. Temp Spill Investigation

**No configuration change is required. `pg_stat_statements.temp_blks_written` already attributes every byte** — a fact the previous audit missed when it recommended `log_temp_files = 0`.

### Full attribution of the 59 GB

| temp GB | calls | KB/call | Query |
|---:|---:|---:|---|
| **30.36** | 396,259 | 80 | `tracked_wallet_trades WHERE user_id=$1 AND wallet=$2 ORDER BY detected_at ASC` — **no LIMIT** |
| **24.93** | 131,180 | 199 | `bot_trades` + 3 joins, `ORDER BY created_at DESC LIMIT $2` |
| **2.86** | 21,981 | 137 | same shape, variant without `venue` |
| ~1.0 | 1 each | — | 14 one-off analyst/migration queries (incl. this investigation's own `EXPLAIN`s and `CREATE INDEX CONCURRENTLY`) |

**58.15 GB of 59 GB is three recurring production queries.** Not batch jobs, not analytics.

### Mechanism — and why `work_mem` is the wrong lever

`work_mem` is **12 MB**. The average spill is 80–199 KB/call, far *below* `work_mem`, which looks contradictory until the distribution is considered:

- Query 1 returns **1,958 rows/call on average** at ~322 bytes wide ≈ 630 KB — comfortably in memory.
- But one `(user_id, mint)` pair holds **486,533 rows** (24 % of the table). At ~322 bytes that is **~156 MB** — 13× `work_mem`.

So the spill is **not** a uniform slight overflow. It is a small number of pathological calls on users with enormous history, averaged across hundreds of thousands of cheap calls.

**Therefore raising `work_mem` does not fix it.** To keep the worst call in memory you would need ~160 MB. The risk model:

> `work_mem` is per **sort/hash node**, per **connection** — not per query. A single query with 3 sort nodes at 160 MB is 480 MB. Against 19 active backends that is a **9.1 GB** worst case on an instance whose `shared_buffers` is 2 GB. This is an OOM, not an optimisation.

**Recommendation: do not raise `work_mem`.** The real fixes are, in order:
1. **Bound query 1.** It has no `LIMIT` at all. A user-facing history endpoint returning 486 k rows is a product bug before it is a database one.
2. **Retention / archival** on `tracked_wallet_trades` (§13) shrinks the worst-case sort input.
3. Only then consider a **per-transaction** `SET LOCAL work_mem` on the two known-heavy endpoints — scoped, not global.

### On `log_temp_files`

| Value | Verdict |
|---|---|
| `0` (log all) | **Rejected.** Would log every spill including the ~0.06/s trickle, and **the output is unreadable** (§5). |
| `1024` (≥ 1 MB) | Reasonable *if* logs were readable. Currently pointless. |
| `-1` (current) | **Keep, for now.** `pg_stat_statements` already answers the question this setting was meant to answer. |

**Caveat, honestly stated:** the clean baseline shows **0 temp bytes in 346 s**. That is consistent with the spilling queries being infrequent (~1 call/17 s historically) but the window is too short to conclude they have stopped. **MEASURE FIRST** — recheck `sum(temp_blks_written)` at the 24 h mark before deciding whether any spill work is needed at all.

---

## 5. Slow Query Logging

**Recommendation: do NOT enable `log_min_duration_statement` yet. Fix log *readability* first.**

This is the finding that changes the previous audit's advice. `log_lock_waits = on` was cited as a free win because "the evidence is in Loki". It is not:

| Source | Reality |
|---|---|
| Loki `job` labels | Contains `staging/postgres` (self-hosted). **No production Postgres stream** — prod is Supabase-managed and outside our promtail scrape. |
| Supabase log API | `mcp__supabase__query_logs` returns **`Backend error! Retry your query.`** on even `select ... from postgres_logs limit 5`. Three attempts, all failed. |

**Consequence:** every Postgres `log_*` setting is currently **write-only**. We can turn knobs; we cannot read output. Enabling `log_min_duration_statement = 1000` today would add IO and log volume for zero observability gain.

**Ordered plan:**

1. **Establish a readable path first.** Options, cheapest to most expensive:
   - Supabase dashboard **Logs Explorer** (the UI may work while the API errors) — verify manually, zero cost.
   - Supabase **log drain** → Loki, if available on the current plan. This is the durable fix and makes every later logging decision real.
   - If neither: accept that Postgres-side logging is unavailable and rely on **application-side instrumentation** (§6), which we control completely.
2. **Only then** set `log_min_duration_statement = 1000`. At the measured 213.9 q/s with a p-max around 60 ms in the clean window, a 1 s threshold should log approximately nothing in steady state — which is exactly the point: it fires only on regression.
3. `log_lock_waits` is already `on` — no change needed, it simply becomes useful once step 1 lands.

**Do not set `log_min_duration_statement = 0` or any sub-100 ms value.** At 213.9 q/s that is a log line per query, which is a logging incident.

---

## 6. Query-Latency Observability

**This is the highest-value durable engineering work in the document, and it is now the *only* viable observability path given §5.**

### Current state — verified by grep, not assumed

| Signal | Exists? |
|---|---|
| `db_query_duration` / `query_duration_seconds` / `db_latency` histogram | **None anywhere in `crates/`** |
| Pool gauges (`pool_size`, `pool_idle`) | Present in `st-common/src/metrics.rs`, `st-api/src/main.rs`, `st-config` — partial coverage |
| Postgres p50/p95/p99 | **Does not exist** |
| Tempo tracing | Operational (per `distributed-tracing-tempo` memory), 100 % sampling — DB spans are the gap |

### The instrumentation point

`crates/st-db/src/pool.rs::create_pool` is the single choke point for **all Rust services** (st-api, st-botd, st-indexerd main pool). It already centralises `acquire_timeout`, `idle_timeout`, `max_lifetime`, `statement_cache_capacity`. Instrument here and every Rust caller is covered at once.

**Recommended mechanism:** a `sqlx` connection/executor wrapper, or `sqlx::postgres::PgConnectOptions::log_statements` combined with a custom layer. The cleanest is a thin `Executor` newtype in `st-db` that times each call — but this must be measured for overhead before adoption, because it sits on every query.

### Metric contract

| Metric | Type | Labels | Notes |
|---|---|---|---|
| `st_db_query_duration_seconds` | histogram | `service`, `query_class`, `outcome` | buckets 1 ms → 30 s |
| `st_db_txn_duration_seconds` | histogram | `service`, `txn_class` | catches long-held transactions (§10) |
| `st_db_query_total` | counter | `service`, `query_class`, `outcome` | `outcome` = ok/error/timeout |
| `st_db_acquire_duration_seconds` | histogram | `service` | pool wait — the `acquire_timeout` early-warning |
| `st_db_pool_connections` | gauge | `service`, `state` | size/idle/in-use |

**`query_class` must be a normalized constant** (`free_balance`, `notif_unread_count`, `twt_by_user_mint`), never raw SQL and never a bind parameter. Raw SQL in a label is both a cardinality explosion and a data-leak risk — wallet addresses and user IDs appear in these queries.

**Propagation:** Prometheus (existing `/metrics` scrape) → Grafana panel per service → alerts on p95/p99 regression → optional Tempo span attributes reusing the same `query_class`.

**Not implemented.** Per the brief, this is a plan only.

---

## 7. Connection Pool Audit

Every pool in the repository, found by grepping `PgPoolOptions`, `create_pool`, `asyncpg`, `connect_lazy` — **not** by trusting the central abstraction.

| Service | Pool | Min | Max | Acquire TO | Query TO | Idle TO | Metrics | Prod? |
|---|---|---:|---:|---|---|---|---|---|
| st-api ×3 | `st-db::create_pool` | 5 | 20 | **5 s ✓** | none | 600 s | partial | ✓ |
| st-botd | `st-db::create_pool` | 5 | 20 | **5 s ✓** | none | 600 s | partial | ✓ |
| st-indexerd | `st-db::create_pool` (main) | 5 | 20 | **5 s ✓** | none | 600 s | partial | ✓ |
| st-indexerd | `:1028` ingest-source control | — | 1 | **5 s ✓** | none | — | none | staging only |
| st-indexerd | `:9294` boot seed tracked | — | 2 | **missing** | none | — | none | ✓ |
| st-indexerd | `:9340` boot seed own | — | 2 | **missing** | none | — | none | ✓ |
| st-indexerd | `:9378` **reseed loop** | — | 2 | **missing** | none | — | none | ✓ **long-lived** |
| st-indexerd | `:9555` boot seed bot-wallets | — | 2 | **missing** | none | — | none | ✓ |
| st-indexerd | `:9596` **bot-wallet reseed loop** | — | 2 | **missing** | none | — | none | ✓ **long-lived** |
| st-ai | asyncpg `create_pool(dsn)` | **10** | **10** | n/a | **none** | default | none | ✓ |
| st-support | asyncpg support + product-RO | 0 | configurable | n/a | none | default | none | **not deployed** |
| st-ws-server | — | — | — | — | — | — | — | **holds no Postgres pool** ✓ |
| st-copytrade `:532`, st-bench `:76`, st-indexer `pipeline_bench:84`, st-api `bot_wallet.rs:4013`, `backfill_trade_wallets.rs:140`, `xtracker.rs:321` | test / bench / one-off bins | — | — | — | — | — | — | not prod-serving |

### Fleet connection arithmetic

- **App-side ceiling:** (3 × 20) + 20 + 20 + 4 permanent ad-hoc + 10 asyncpg = **114**
- **Minimum held:** 15 + 5 + 5 + 4 + 10 = **39**
- **Actual Postgres backends:** **19** app + 6 infra = **25 of 160 (15.6 %)**

PgBouncer transaction mode is doing exactly its job — 114 app-side slots collapse onto 19 real backends. **This is why the fleet count was never a capacity risk**, and it is the reason the previous audit's connection anxiety was misplaced.

**No pool sets a query/statement timeout.** `acquire_timeout` bounds *waiting for a connection*; nothing bounds *a query that has started*. Server-side `statement_timeout` (120 s, per the migration comments) is the only backstop.

---

## 8. st-indexerd Pool Safety

**The previous audit said "five pools missing `acquire_timeout`". That is true on current main — but it is the wrong frame.** The pools are not equivalent, and treating them as one bullet hides the only one that matters.

| Line | Purpose | Lifetime | Retry-wrapped | Real risk |
|---|---|---|---|---|
| `:1028` | read `runtime_config` ingest source | seconds | no | **none** — already has `acquire_timeout(5s)`, staging-only (`ST_INGEST_SOURCE=dynamic`), max 1 conn |
| `:9294` | boot seed tracked wallets | seconds | ✓ 3 attempts, 2s/4s | **low** — sqlx's 30 s default applies; failure degrades loudly to empty set |
| `:9340` | boot seed own/privy wallets | seconds | ✓ | **low** — same |
| `:9555` | boot seed bot-wallet addresses | seconds | ✓ | **low** — same |
| `:9378` | **periodic wallet reseed** | **process lifetime** | ✗ | **the real one** |
| `:9596` | **periodic bot-wallet reseed** | **process lifetime** | ✗ | **the real one** |

### Why `:9378` and `:9596` are different

Both are `tokio::spawn`ed loops that build a pool once and hold it forever:

- They hold **2 connections each = 4 permanently**, never recycled (`idle_timeout`/`max_lifetime` unset, so sqlx defaults apply rather than the tuned 600 s/1800 s the central abstraction uses).
- Their error path on pool-build failure is `return` — which **kills the reseed loop for the process lifetime**. The code says so: *"periodic re-read DISABLED (control lane still applies)"*. That is a documented, deliberate degradation, but it means one transient DB blip at spawn permanently stops periodic reseeding until the pod restarts.
- Without `acquire_timeout`, a saturated pool blocks the reseed tick for sqlx's 30 s default instead of failing fast.

### Should these pools exist at all?

**Three should not.** `:9294`, `:9340`, `:9555` are boot-time seeds that each build a pool, run one query, and drop it — three pool constructions where the daemon already has a main `st-db::create_pool` pool. They exist because they run *before*/independently of main-pool setup and because `retry_with_backoff` rebuilds on each attempt (up to 3 pools per seed).

**Recommendation, in priority order:**

1. **P2 — `:9378` and `:9596`:** add `acquire_timeout(5s)`, `idle_timeout`, `max_lifetime`, and make the spawn-failure path **retry** rather than `return`. A permanently-disabled reseed loop is a silent staleness bug.
2. **P3 — `:9294`, `:9340`, `:9555`:** migrate to the shared `st-db::create_pool` (or a single shared boot pool). Adding `acquire_timeout` alone is treating the symptom.
3. **P3 — `:1028`:** leave alone. Correct as written.

### PgBouncer transaction-mode safety

**Verified safe, contrary to the previous audit's C1 concern.** All six ad-hoc pools connect with `db_url` (the `:6543` Dedicated Pooler) and none set `statement_cache_capacity(0)`. `pool.rs:27-31` documents why this is fine:

> *"The Dedicated Pooler is PgBouncer with `max_prepared_statements>0`, which tracks protocol-level prepared statements and re-prepares them per backend — so sqlx works in transaction mode."*

The central abstraction keeps the cache off as *"a low-cost safety margin"*, not as a requirement. **The risk is configuration drift, not current state**: if `DATABASE_URL` were ever pointed at the *shared* Supavisor pooler (`*.pooler.supabase.com:6543`), these six pools would break with `prepared statement "sqlx_s_NN" already exists`. That is a config-guard concern, not a code fix.

---

## 9. st-ai Pool Safety

**Worse than the previous audit reported.** It said only `command_timeout` was missing. In fact **no options are passed at all**:

```python
# crates/st-ai/src/st_ai/api/app.py:142
state.pool = await create_pool(settings.st_ai_database_url)
```

`create_pool` sets only `statement_cache_size=0` (correctly, and well-documented for the PgBouncer path). Everything else is asyncpg defaults:

| Setting | Effective | Consequence |
|---|---|---|
| `min_size` | **10** | 10 connections opened at boot and **held forever**, whether or not st-ai is serving traffic |
| `max_size` | **10** | no headroom above 10; an 11th concurrent request queues |
| `command_timeout` | **None** | **a hung query blocks that connection indefinitely** |
| `timeout` (acquire) | 60 s | 12× the Rust fleet's 5 s |

### Recommended values — derived, not copied

st-ai is a **request/response AI service** whose DB work is short reads (conversation history, bot context) while the *slow* part is the model call, which is not a DB operation. So:

| Setting | Recommend | Reasoning |
|---|---|---|
| `min_size` | **2** | 10 idle connections for a single-replica service with modest DB traffic is waste. 2 keeps warm capacity without hoarding. |
| `max_size` | **10** | keep — it is the burst ceiling and PgBouncer multiplexes anyway. |
| `command_timeout` | **10 s** | st-ai's DB queries are short reads. Anything past 10 s is a hang, not slowness. **Do not** size this to the AI model latency — the model call is not a DB command. |
| `timeout` (acquire) | **5 s** | align with the Rust fleet. |

**Net effect:** 8 permanently-held connections returned, and a hung query surfaces in 10 s instead of never. **P2** — worth doing, but the fleet is at 15.6 % connection utilisation so this is hygiene, not relief.

**st-support** is in the repo with two asyncpg pools (including a read-only pool on the product DB with an `st_support_ro` role and `min_size=0`) but is **not deployed to the `trenchers` namespace** — it runs in `chatwoot`. Its product-DB pool is the better-engineered of the two Python pools. **No action; noted so it is not rediscovered as a surprise.**

---

## 10. Idle Transaction Timeout

**Current: `idle_in_transaction_session_timeout = 0` (disabled). Recommendation: enable at 60 s — but the justification is different from the one previously given, and weaker.**

### Verifying the previous claim

The audit said *"a client that dies mid-transaction holds its row locks indefinitely."* Partially wrong under this topology:

- The app connects through **PgBouncer in transaction mode**. A server backend is assigned only for the duration of a transaction. If the *client* dies, PgBouncer detects the disconnect and resets/returns the server connection — the lock does not strand indefinitely.
- The genuine exposure is a **hung but alive** client: it holds an open transaction, PgBouncer keeps the server connection pinned to it, and locks are held for as long as the hang lasts.

### Measured evidence

| Metric | Value |
|---|---|
| `idle in transaction` backends, now | **0** |
| Longest transaction age, now | **none** |
| Deadlocks, last 24 h | **0** (2,462 cumulative, pre-existing) |
| Historical `FOR UPDATE` max wait | **113,775 ms** (pre-reset snapshot) |

So there is **no active incident**. This is a guardrail, not a fix.

### Safety analysis — what 60 s could break

| Path | Risk | Verdict |
|---|---|---|
| sqlx migrations | Run on `:5432` **direct**, and the setting kills only sessions **idle** inside a transaction, never a running statement. A long `CREATE INDEX` is unaffected. 9 migrations use `-- no-transaction` (CONCURRENTLY) and are outside transactions entirely. | safe |
| `pg_advisory_xact_lock` money paths | Advisory lock is taken, work proceeds, transaction commits. Idle gaps are sub-second. TRE-1852 already bounds these at `lock_timeout = 5s`. | safe |
| `backfill_trade_wallets.rs` one-off bin | **The one to check.** If it opens a transaction and does slow client-side work (RPC calls) between statements, 60 s could abort it mid-run. | **verify before enabling** |
| Interactive `psql` / analyst sessions | Would be killed after 60 s idle-in-transaction. Annoying, not dangerous. | acceptable |

**Recommendation:** enable at **60 s**, but set it **per-role or per-database**, not globally, and confirm the backfill binary's transaction shape first. If backfills do hold long transactions, set it on the application role only and leave the migration/admin role at `0`.

**Priority: P3.** Zero current incidents; this is defence-in-depth.

---

## 11. Lock-Wait Investigation

**Cannot be completed. The evidence is not reachable — and that is itself the finding.**

| Attempt | Result |
|---|---|
| Loki `job` label enumeration | Only `staging/postgres`. **No production Postgres log stream exists.** |
| `mcp__supabase__query_logs` (3 queries, incl. trivial `limit 5`) | `Backend error! Retry your query.` every time |
| `pg_stat_activity` wait events, live | 1 active backend, **no lock waits** |
| `pg_locks` | no contention at time of sampling |

**Historical evidence (preserved, pre-reset):**

| Statement | Calls | Mean | **Max** |
|---|---:|---:|---:|
| `SELECT state FROM bots … FOR UPDATE` | 332 | 1,855 ms | **113,775 ms** |
| `SELECT config, … FOR UPDATE` | 343 | 1,731 ms | 102,075 ms |
| `SELECT $3 FROM bots … FOR UPDATE` (uncontended control) | 34 | **0.1 ms** | 0 ms |
| `pg_advisory_xact_lock` | 2,778 | 24.3 ms | 36,971 ms |
| `DISCARD ALL` | 2,243 | 711 ms | **67,180 ms** |

The control row proves the waits are contention, not query cost. The `DISCARD ALL` max of 67 s is new and notable — that is **PgBouncer's session-reset command blocking for over a minute**, which only happens under severe pooler pressure.

### Historical vs currently recurring

**Historical.** All figures above are cumulative over 77 days and predate TRE-1852. Whether the pathology recurs **cannot be determined** from the clean baseline yet — 346 s is far too short to catch an event that happened O(100) times in 77 days.

### Is TRE-1852 sufficient?

**Partially, and its limits should be stated honestly.** TRE-1852 added `SET LOCAL lock_timeout = '5s'` to the three advisory-locked money transactions, converting `55P03` into `AppError::Busy` → HTTP 409.

- It **bounds the victim**: no money path now waits 113 s. ✓
- It **does not identify or fix the blocker.** The pre-reset analysis showed the long waits were on a `bots` row held by a transaction that **never took the advisory lock** — i.e. a path outside the three that TRE-1852 hardened. That path is still unidentified.
- **Failure mode if it recurs:** the blocker holds a `bots` row; money paths now fail fast with 409 instead of hanging. Users see "try again in a few seconds" rather than a 113-second stall. **Degraded, not broken** — which is the correct trade, but it converts an availability bug into a visible error rather than eliminating it.

**Next step is gated on §5.** Until Postgres logs are readable, the blocker cannot be identified from logs. The alternative that does not depend on Supabase: the **`st_db_txn_duration_seconds` histogram from §6** would surface a long-held transaction by service and class, from our own instrumentation. **This is a concrete argument for doing §6 before more Postgres-side logging work.**

---

## 12. `cost_lamports` — Decision Analysis

**The brief asked for two options and a FINANCE / PRODUCT DECISION label. After tracing the full path, that framing does not survive contact with the code: there is no finance decision here.** The previous audit's escalation was based on an incomplete read, and this section retracts it.

### Why the column exists

`bot_tx_attempts` records **every submitted transaction signature**, so that a fee burn which never produced a trade can still be charged. The design is stated in the code:

```
crates/st-db/src/repo_bots.rs — immediately after the UPDATE:
/// Does a `bot_trades` row already exist for this signature? A SUCCESSFUL
/// trade books its own cost via `fees_lamports`; charging the attempt too
/// would double-count it.
```

### The complete path

| Stage | Location | Behaviour |
|---|---|---|
| Write | `repo_bots.rs:2923` `record_tx_attempt` | `INSERT (signature, bot_id, user_id, trade_id, payer)` — **`cost_lamports` deliberately not in the column list**, so it defaults to 0 |
| Called from | `st-sniper/src/bot_engine.rs:11357` | off the critical path, spawned |
| Resolve | `repo_bots.rs:2979` `resolve_tx_attempt` | `SET cost_lamports = $2, resolved_at = NOW() WHERE signature = $1 AND resolved_at IS NULL` |
| Guard | `repo_bots.rs:9010` (test) | *"an unresolved attempt must not charge anything"* |
| Read | `repo_bots.rs:1249-1266` `FREE_BALANCE` | `- COALESCE((SELECT SUM(cost_lamports) … WHERE bot_id = b.id), 0)` |

### Measured state

| Metric | Value |
|---|---|
| Total attempts | 64,557 |
| **Resolved** | **64,528 (99.96 %)** |
| Unresolved (in flight) | 29 |
| **Rows with `cost_lamports > 0`** | **0** |
| Range | 2026-08-03 → 2026-08-31 |

**The resolver runs, works, and resolves essentially everything to zero.** That means every attempt in 28 days had a matching `bot_trades` row, so charging it would have double-counted. **Zero orphaned fee-burning attempts.**

### Are transaction costs charged? Yes.

Via `bot_trades.fees_lamports`, inside `FREE_BALANCE` SubPlan 1: `SUM(COALESCE(pnl_lamports,0) - fees_lamports)`. The previous audit's claim that *"transaction costs are never deducted from any bot's balance"* was wrong — it looked at one of the two mechanisms.

Separately, `bot_trades.total_cost_lamports` (migration `20260702100001`) captures a bundled wallet-delta figure, is **4.8 % populated** (26,104 of 542,319), explicitly best-effort, and **no balance formula uses it** — correctly, per the reasoning already written in `bot_reconciliation.rs:69-85`. It is not a candidate for balance accounting.

### The actual options

**Option A — add the missing predicate (RECOMMENDED, no decision required)**

```sql
- COALESCE((SELECT SUM(cost_lamports) FROM bot_tx_attempts
            WHERE bot_id = b.id AND cost_lamports > 0), 0)
```

- **Correctness:** identical. Excluding zero-valued rows from a `SUM` cannot change it. `COALESCE` already handles the empty→`NULL` case.
- **Effect:** SubPlan 3 `Seq Scan cost 3,161` → `Index Scan cost 2.23` on the **existing** `bot_tx_attempts_bot_idx`. Total **4,506 → 1,360 (−70 %)**. Verified by `EXPLAIN` on production.
- **Semantics preserved:** an orphaned attempt with a real cost is still charged, because such a row would have `cost_lamports > 0` and therefore *match* the predicate.
- **Bonus:** converts the "dead index" into the correct index. Nothing to drop, nothing to add.
- **Risk:** essentially zero. Two query-shape changes in one file.

**Option B — drop SubPlan 3 entirely**

- Removes the same 70 %, but **abandons the orphaned-attempt mechanism**. The moment a fee burn produces no trade, it is silently unbilled. Given the mechanism is currently correct and costs nothing once Option A lands, this trades away correctness for no additional gain. **Rejected.**

**Option C — populate `cost_lamports` for successful trades**

- **Would introduce a double-count bug**, charging every trade twice: once via `fees_lamports`, once via the attempt. The existing code comment exists precisely to prevent this. **Rejected — this is what the previous audit came close to recommending.**

### Verdict

**NO FINANCE / PRODUCT DECISION REQUIRED.** This is an engineering fix: Option A, one line, P1. The only thing worth confirming with product is unrelated to the query — *should an orphaned fee burn be charged to the user at all?* — and today the answer is moot, because there have been none in 28 days.

---

## 13. Retention Analysis

**The previous audit put `tracked_wallet_trades` first because it is 48 % of the database. Measured, that reasoning is wrong: retention will reclaim almost nothing there. Its value is bounding growth, not freeing space.**

### Measured age distribution

| Table | Rows | Oldest | < 7 d | < 30 d | < 90 d | **> 90 d** |
|---|---:|---|---:|---:|---:|---:|
| `tracked_wallet_trades` | 2,068,546 | **2022-01-04** | 52.6 % | 90.2 % | **96.1 %** | **3.9 %** |
| `bot_gate_stats` | 1,185,690 | 2026-08-16 | 53.9 % | 100 % | 100 % | **0 %** |
| `bot_notifications` | 1,620,504 | 2026-07-10 | 10.5 % | 56.4 % | 100 % | **0 %** |
| `bot_trades` | 542,208 | 2026-07-10 | 39.2 % | 79.4 % | 100 % | **0 %** |

### What this means

**`tracked_wallet_trades`** — the range reaches back to 2022 but the *volume* does not: 96.1 % of rows are under 90 days old. A 90-day policy deletes ~79,666 rows ≈ **67 MB of 1,743 MB (3.9 %)**. A 30-day policy deletes ~203,510 rows ≈ **172 MB (~10 %)**.

> **Retention here is a growth *bound*, not a space *reclaim*.** At the measured 150,468 rows/day, a 90-day policy pins the table at ~13.5 M rows (~11 GB steady state) instead of unbounded. That is the real argument — and it should be made honestly, because "free up 48 % of the database" is not true.

**Open question — MEASURE FIRST:** the two heaviest queries on this table filter by `(user_id, mint)` and `(user_id, wallet)` with `ORDER BY detected_at ASC` and **no** `LIMIT`. Whether any endpoint assumes complete history (P&L since inception, cost basis) is **not determined by this investigation** and must be answered before any deletion. A cost-basis calculation that silently loses its earliest buys produces wrong numbers, not missing ones.

**`bot_gate_stats` — the best candidate, and it is not close.**

- 90,950 rows/day, oldest row **2026-08-16** (15 days). No retention exists; it simply has not existed long enough to look big.
- **Written by:** `st-botd/src/gate_stats.rs` → `upsert_batch`, at **88.9 calls/s — the highest-frequency write in the database.**
- **Read by:** `repo_bot_gate_stats.rs:91 recent_for_bot` — and grep finds **zero callers anywhere in the repository.** The only non-repo references are the writer (`st-botd`), the delta producer (`st-sniper/bot_engine.rs:4008`), and the module declaration.
- It is per-bot/hour/gate telemetry: *evaluated / passed / skipped* counters.

> **This is effectively write-only operational telemetry, growing at 91 k rows/day toward ~33 M rows/year, with no reader.** It is the cleanest retention target in the schema. A 30-day policy is defensible on its own; confirming `recent_for_bot` is genuinely dead would justify a much shorter window or moving the data out of Postgres entirely.

**`bot_notifications`** — 24,057/day (not the 112,446 the previous audit claimed). A user-facing inbox; one user holds 338,551 unread. Retention is reasonable but it is **fourth** by growth, and the §1 index work already cut its query cost 27×.

**`bot_trades` — DO NOT PRUNE. Proven, not assumed.**

`FREE_BALANCE` SubPlan 1 re-aggregates a bot's **entire** trade history on every call: `SUM(COALESCE(pnl_lamports,0) - fees_lamports) FROM bot_trades WHERE bot_id = b.id`. The largest single bot has **55,969** trades. Deleting any row **silently changes that bot's free balance** — a money bug with no error message.

**Precondition for ever pruning `bot_trades`:** a materialised running balance (e.g. `bots.realised_pnl_lamports` maintained incrementally, or a periodic checkpoint row) so the sum no longer depends on full history. Until that exists, `bot_trades` retention is off the table. Note this also constrains Option A of §12 — the predicate fix does not change SubPlan 1.

---

## 14. Index Cleanup

**Important measurement note:** `pg_stat_statements_reset()` does **not** reset `pg_stat_user_indexes`. Index scan counts below retain their full history since 2026-05-22 and are unaffected by §3.

### Candidates

| Index | Size | Scans | Classification |
|---|---:|---:|---|
| `idx_tracked_wallet_trades_observed_live` | **141 MB** | **189** | **longer observation** — 1 scan per 750 kB; not zero, so something uses it |
| `tracked_wallet_trades_pkey` | 80 MB | **0** | **must remain** (PK) |
| `tracked_wallet_trades_tracker_idx` | 25 MB | 4 | **safe candidate** after 30 d |
| `portfolio_snapshots_pkey` | 14 MB | 1 | **must remain** (PK) |
| `fee_ledger_pkey`, `bot_trade_failures_pkey`, `treasury_sweeps_pkey` | 2 MB / 1.4 MB / 240 kB | 0 | **must remain** (PK) |
| `idx_fee_ledger_bot_realised` | 704 kB | 0 | **safe candidate** |
| `idx_treasury_sweeps_shard`, `idx_treasury_sweeps_swept_at` | 512 kB / 416 kB | 0 | **safe candidate** |
| `privy_wallets_address_key` | 144 kB | 0 | **must remain** — `UNIQUE` constraint |
| 3 duplicate indexes (`users.wallet_address`, `referrals.code`, `privy_wallets.address`) | ~ 0 | — | **safe candidate**, saving ≈ 0 |
| **`bot_tx_attempts_bot_idx`** | 8 kB | 2 | **KEEP — §12 makes it the load-bearing index** |

**Corrected total:** ~**260 MB** of low-value index, but only ~**27 MB** is safely droppable today. The two large entries are a PK (80 MB) and a genuinely-used index (141 MB). **The previous audit's "~120 MB unused, drop it" framing overstates the recoverable amount in both directions.**

**Is 30 days of fresh statistics enough?** For secondary indexes on high-traffic tables, yes. For anything serving a monthly/quarterly job, no — 30 days can miss an index used 12 times a year. **Before dropping, grep the codebase for the query shape** rather than trusting `idx_scan` alone. Never drop a PK or `UNIQUE` on scan count: they enforce constraints and may serve replica identity.

**Note on the 141 MB index:** it costs write amplification on **150,468 inserts/day**. Even at 189 scans it may be net-negative — but that is a measured trade-off to make deliberately, not a drop-on-sight.

---

## 15. Foreign-Key Index Analysis

The previous audit reported three unindexed FKs; the measured count is **eleven**.

| Table | Column | Classification |
|---|---|---|
| `bot_points` | `bot_id` | **add later** — gated on bot deletion |
| `bot_trade_failures` | `bot_id` | **add later** — gated on bot deletion |
| `rakeback_accruals` | `bot_id` | **add later** — gated on bot deletion |
| `rakeback_claims` | `bot_id` | **add later** — gated on bot deletion |
| `ai_conversations` | `superseded_by` | **unnecessary** — self-reference, low volume |
| `ai_interactions` | `collapsed_from_conversation_id` | **unnecessary** |
| `ai_sessions` | `collapsed_from_conversation_id` | **unnecessary** |
| `ai_model_sets` | `fallback_model_id` | **unnecessary** — tiny table |
| `referral_earnings` | `source_user_id` | **unnecessary** today |
| `referrals` | `referred_by` | **unnecessary** today |
| `tier_claim_grants` | `claimed_by_user_id` | **unnecessary** today |

**Add now: none.** Postgres does not require an index on the *referencing* side for normal operation; it needs one to make a parent `DELETE`/`UPDATE` efficient. Parent deletes are currently rare-to-nonexistent.

**The trigger to watch:** the four `bot_id` FKs become **P2 the moment bot deletion is exposed as a user action**. Deleting one bot would then sequential-scan four tables — including `bot_trade_failures` — while holding locks. **This is a dependency, not a task: file it against whatever ticket introduces bot deletion.**

---

## 16. Autovacuum Analysis

**Measured, not theorised.** Every table checked has `reloptions = NULL` — **there is no per-table autovacuum tuning anywhere in the schema.** All 90 tables run on cluster defaults (`scale_factor 0.2`, `analyze 0.1`).

| Table | Dead | Live | Threshold (`50 + 0.2×live`) | Above? | Last autovacuum |
|---|---:|---:|---:|:--:|---|
| `bot_gate_stats` | 165,251 | 1,180,754 | 236,201 | no | 2026-08-31 18:16 |
| `tracked_wallet_trades` | 54,879 | 2,031,869 | 406,424 | no | 2026-08-31 17:19 |
| `bot_notifications` | 1,134 | 1,618,591 | 323,768 | no | 2026-08-27 19:55 |
| `wallet_balances` | 2,560 | 555 | 161 | **yes** | 2026-08-31 19:34 |

### `bot_gate_stats`

The previous review called it *"permanently below its own threshold"*. **Overstated — it autovacuumed on 2026-08-31 18:16.** The accurate statement: it carries ~165 k dead tuples as steady state because a `0.2` scale factor scales the bar with a table growing 91 k rows/day, so the trigger recedes as fast as the dead tuples accumulate.

**Is `autovacuum_vacuum_scale_factor = 0.02` appropriate?** Directionally yes, but the number needs justification rather than adoption:

- At `0.02`, the threshold becomes `50 + 0.02 × 1,180,754 ≈ 23,665` — vacuum would run roughly **10× more often**.
- The table takes an **upsert at 88.9/s** (`ON CONFLICT DO UPDATE`), so every write creates a dead tuple. High churn is inherent.
- More frequent vacuum on a 275 MB table is cheap; the risk is autovacuum worker contention (3 workers cluster-wide).

**Recommendation: `0.05` first, not `0.02`.** Threshold ≈ 59 k, roughly 3× more frequent — a measurable step that cannot starve the other two workers. Move to `0.02` only if dead tuples remain above ~60 k after a week. **Pair it with `autovacuum_analyze_scale_factor = 0.02`**: stale statistics on a fast-growing table cause bad plans, which matters more than the bloat.

**`wallet_balances` needs nothing.** 2,560 dead on 555 live looks alarming as a ratio and is meaningless in absolute terms on a 24 MB table; autovacuum is firing correctly and has absorbed 111 M updates.

**Priority: P3.** Real, measured, and not urgent — no query in the clean baseline is suffering from bloat.

---

## 17. Migration Safety

**The guards are better than the previous audit implied, and both are wired into both deploy paths.**

| Guard | Catches | Wired into |
|---|---|---|
| `scripts/check-migrations.sh` | two files sharing a version prefix (repo vs **branch**) — 2026-07-12 staging outage | `deploy-frankfurt.yml:101`, `deploy-staging.yml:101` |
| `scripts/check-migrations-vs-db.sh` | repo checksums vs **the target database's ledger**, pre-rollout — 2026-08-07 staging outage | `deploy-frankfurt.yml:496`, `deploy-staging.yml:381` |

157 migrations; 9 use `-- no-transaction` for `CREATE INDEX CONCURRENTLY`.

**Verified strengths:**
- Migrations run on a **single dedicated connection** over `MIGRATION_DATABASE_URL` (`:5432`, session mode), not the transaction-mode pool — the fix for the 2026-07-10 st-botd advisory-lock CrashLoop.
- A bounded `lock_timeout` prevents the silent 120 s `statement_timeout` crash-loop.
- `migrate!` embeds `migrations/` at **compile time**, so a new file forces a recompile — a migration cannot ship without its binary.

**Remaining gaps:**

1. **Open PRs are invisible.** `check-migrations.sh` compares against a merge base. Two unmerged PRs can each claim `20260901000001` and both pass CI; the collision only appears at merge. This bit twice during the previous cycle. **P2.**
2. **No rollback path.** With zero `DROP TABLE` in 157 migrations the schema is additive, so an older image generally tolerates a newer schema — but this is a *property*, not a guarantee. A migration adding a `NOT NULL` column without a default would break the previous image instantly. **Document the additive-only convention explicitly. P3.**
3. **Deploy ordering** is correct today (migrations at pod boot, before the server binds) — a failing migration is a pod that never becomes ready, which is the safe failure. No change.

---

## 18. Treasury-Sweep Status

**Reported, not modified — and this corrects an error I made in the previous turn.**

| Field | Value |
|---|---|
| Schedule | `10 * * * *` (hourly at :10) |
| CronJob image | `ghcr.io/trenchersai/solana-terminal/st-api:fe287fe6363cc33f1ff13114efb566a059ec6e4a` |
| `origin/main` HEAD | `fe287fe6363cc33f1ff13114efb566a059ec6e4a` |
| Match | **identical** |
| Last schedule | 2026-08-31 20:10:00 UTC |

**Action required: none.** I previously reported this CronJob as running a stale image (`895fcd88`). That was wrong — I read the image from a *completed pod* left over from an earlier run, not from the CronJob spec. The spec is current, and it will keep picking up whatever the deploy sets.

---

## 19. Capacity vs Performance vs Reliability vs Correctness vs Observability

| # | Finding | Capacity | Performance | Reliability | Correctness | Observability | Lifecycle |
|---|---|:--:|:--:|:--:|:--:|:--:|:--:|
| F1 | `FREE_BALANCE` missing predicate — 47.3 % of DB time | | **✓** | | | | |
| F2 | No production Postgres logs readable | | | | | **✓** | |
| F3 | No query-latency histogram | | | | | **✓** | |
| F4 | st-ai: no `command_timeout`, 10 conns pinned | | | **✓** | | | |
| F5 | st-indexerd reseed loops: no `acquire_timeout`, `return`-on-failure | | | **✓** | | | |
| F6 | `bot_gate_stats` grows 91 k/day with no reader, no retention | | | | | | **✓** |
| F7 | `bot_trades` cannot be pruned (full-history sum) | | | | **✓** | | **✓** |
| F8 | Temp spill 59 GB from 3 unbounded `ORDER BY` queries | | **✓** | | | | |
| F9 | `idle_in_transaction_session_timeout = 0` | | | **✓** | | | |
| F10 | Lock blocker unidentified (TRE-1852 bounds victim only) | | | **✓** | | **✓** | |
| F11 | Migration guard blind to open PRs | | | **✓** | | | |
| F12 | ~27 MB safely-droppable index; 141 MB needs observation | | **✓** | | | | **✓** |
| F13 | 4 `bot_id` FKs unindexed | | | **✓** | | | |
| F14 | `bot_gate_stats` autovacuum below threshold | | **✓** | | | | |
| F15 | `tracked_wallet_trades` unbounded growth (150 k/day) | | | | | | **✓** |

**No finding is a Capacity finding.** At 0.117 concurrent queries and 15.6 % connection utilisation, the clean baseline confirms it independently of the previous audit.

**Only one finding touches Correctness (F7), and it is a *constraint to respect*, not a bug to fix.**

---

## 20. Prioritized Engineering Backlog

| P | Task | Category | Evidence | Risk | Effort | Dependency | Success Metric |
|---|---|---|---|---|---|---|---|
| **P1** | Add `AND cost_lamports > 0` to `FREE_BALANCE` SubPlan 3 (`repo_bots.rs:1249-1266`, 2 shapes) | Performance | `EXPLAIN`: cost 4,506→1,360; 47.3 % of DB time | **Very low** — arithmetically identical | 1 h | none | DB busy-time ↓ from 117.2 ms/s to **< 80 ms/s**; `FREE_BALANCE` mean ↓ 9.91 ms → **< 4 ms** |
| **P1** | Establish a readable Postgres log path (dashboard check, then log drain → Loki) | Observability | Loki has no prod PG stream; Supabase log API erroring | Low | 2–4 h | none | A lock-wait line from prod is retrievable |
| **P1** | `st_db_query_duration_seconds` + txn/acquire histograms at `st-db::create_pool` | Observability | No latency metric exists anywhere | Medium — sits on every query | 2–3 d | none | p50/p95/p99 visible per service in Grafana |
| **P2** | st-ai pool: `min_size=2, max_size=10, command_timeout=10s, timeout=5s` | Reliability | asyncpg defaults; hung query blocks forever | Low | 2 h | none | 8 connections returned; hung query fails in ≤ 10 s |
| **P2** | st-indexerd `:9378`/`:9596`: `acquire_timeout`, `idle_timeout`, `max_lifetime`; retry instead of `return` | Reliability | Long-lived loops; permanent disable on one blip | Low | 4 h | none | Reseed loop survives a transient DB outage |
| **P2** | `bot_gate_stats` retention (confirm `recent_for_bot` is dead first) | Lifecycle | 91 k rows/day, **zero readers found** | Low | 1 d | grep confirm | Table bounded < 3 M rows |
| **P2** | Migration guard: detect version collisions across **open PRs** | Reliability | Two collisions in one cycle | Low | 4 h | none | A colliding PR fails CI before merge |
| **P3** | Bound the unbounded `ORDER BY` queries (add `LIMIT`/pagination) | Performance | 30.36 GB temp from one no-`LIMIT` query | Medium — product-visible | 1–2 d | §13 history question | `temp_blks_written` ≈ 0 over 24 h |
| **P3** | `idle_in_transaction_session_timeout = 60s` (app role only) | Reliability | Currently 0; 0 incidents now | Low | 1 h | verify backfill txn shape | No legitimate session killed in 7 d |
| **P3** | `bot_gate_stats`: `autovacuum_vacuum_scale_factor = 0.05`, `analyze = 0.02` | Performance | 165 k dead, no per-table tuning anywhere | Low | 1 h | none | Dead tuples < 60 k sustained |
| **P3** | Drop ~27 MB of confirmed-unused index + 3 duplicates | Performance | `idx_scan` since 2026-05-22 | Low | 2 h | 30 d fresh stats + grep | Index bytes ↓ ~27 MB, no plan regression |
| **P3** | `tracked_wallet_trades` retention design | Lifecycle | 150 k rows/day; **only 3.9 % is > 90 d** | Medium | 1 d | product: history requirement | Growth bounded; **not** a size reduction |
| **P3** | `log_min_duration_statement = 1000` | Observability | Currently `-1` | Low | 15 min | **P1 log readability** | Slow queries appear in a readable sink |
| **P3** | Document additive-only migration convention | Reliability | 0 `DROP TABLE` in 157 — a property, not a guarantee | None | 1 h | none | Convention stated in `CLAUDE.md` |
| **P3** | Index the 4 `bot_id` FKs | Reliability | 11 unindexed; parent deletes rare | Low | 2 h | **bot-deletion feature** | Parent delete does not seq-scan |

---

## 21. DO NOW

Safe to execute immediately, no further evidence needed.

1. **Add the `FREE_BALANCE` predicate.** One line, two query shapes, `EXPLAIN`-verified, no decision required. Removes ~33 % of total database CPU.
2. **Check whether the Supabase dashboard Logs Explorer works** while the API errors. Five minutes; determines whether §5/§11 are blocked or merely awkward.
3. **Confirm `recent_for_bot` has no callers** (grep found none) before designing `bot_gate_stats` retention.

*Already done during this investigation: `pg_stat_statements_reset()` — 2026-08-31 20:36:26 UTC, with 77 days preserved to `evidence/`.*

## 22. MEASURE FIRST

Requires the clean baseline to mature. **Do not act on these before the window elapses.**

1. **1 h / 6 h / 24 h baselines.** Re-run §26 queries at each mark. The current window is 346 s.
2. **Temp spill.** 0 bytes in 346 s. Recheck `sum(temp_blks_written)` at 24 h before doing any spill work — the problem may not be current.
3. **Does the lock pathology recur?** 113 s waits are 77-day historical and predate TRE-1852. Needs a week of clean stats plus §6 instrumentation.
4. **Unused indexes.** 30 days of fresh statistics **plus a codebase grep** per index. Never drop on `idx_scan` alone.
5. **The 141 MB `observed_live` index.** 189 scans is not zero. Determine the caller before judging it.
6. **`FREE_BALANCE` after the P1 fix.** Re-measure its share; it may cease to be the top query entirely.

## 23. HUMAN DECISION REQUIRED

1. **`tracked_wallet_trades` history requirement** *(product)* — how far back must user-facing tracker history go? Blocks retention design. Note: retention **bounds growth**, it does not reclaim meaningful space (96.1 % of rows are < 90 days).
2. **Is `bot_gate_stats` still needed?** *(engineering/product)* — 91 k rows/day, no reader found in the repository. If genuinely dead, stop writing it rather than retaining it.
3. **Orphaned-attempt policy** *(product, currently moot)* — should a fee burn that produces no trade be charged? There have been **zero** in 28 days, so this is theoretical. **Explicitly NOT the finance decision the previous audit claimed** — see §12.

## 24. LATER

- Materialised running balance for `bots` — the **precondition** for ever pruning `bot_trades`.
- Index the four `bot_id` FKs — file against the bot-deletion feature.
- `idle_in_transaction_session_timeout` — no current incidents.
- Duplicate index cleanup — saving ≈ 0.
- Migrating st-indexerd's three boot-seed pools onto the shared abstraction.

## 25. DON'T DO

| Rejected | Why |
|---|---|
| **Read replica** | 0.117 concurrent queries. Adds replication lag and a correctness hazard to money reads for zero relief. |
| **Sharding** | 3.6 GB. Not a serious proposal at this scale. |
| **Partitioning** | Largest table is 2.07 M rows. Partitioning adds planning overhead and migration risk; revisit past ~50 M rows. |
| **Another tier upgrade** | Upgraded to Large 2026-08-30. 15.6 % connections, 0.117 concurrency. **The P1 fix returns more CPU than a tier bump.** |
| **New cache layer** | The top query needs a four-word predicate, not a cache over a bad plan. Caching a balance is a correctness hazard. |
| **Global pool autoscaling** | PgBouncer already collapses 114 app-side slots to 19 backends. Solved. |
| **Raising `work_mem`** | Would need ~160 MB for the worst sort; per-node × per-connection puts worst case at ~9.1 GB against 2 GB `shared_buffers`. **This is an OOM.** |
| **`log_temp_files = 0`** | `pg_stat_statements` already attributes all 59 GB, and the output would be unreadable. |
| **`log_min_duration_statement` today** | Write-only until §5 lands. |
| **Dropping `bot_tx_attempts_bot_idx`** | §12 makes it the load-bearing index for the top query. |
| **Populating `cost_lamports` for successful trades** | Would **double-charge every trade**. The code comment exists to prevent exactly this. |
| **Pruning `bot_trades`** | Silently changes user balances. |
| **Adding a covering index on `bot_tx_attempts`** | Unnecessary once the predicate lands — the existing partial index serves it. |

---

## 26. Success Metrics

Baseline is **2026-08-31 20:36:26 UTC**, window 346 s. Where a target cannot yet be set, it is marked **BASELINE FIRST** rather than guessed.

| Change | Metric | Baseline (A) | Target (B) |
|---|---|---|---|
| `FREE_BALANCE` predicate | Total DB busy time | **117.2 ms/sec** | **< 80 ms/sec** |
| | `FREE_BALANCE` mean | **9.91 ms** | **< 4 ms** |
| | `FREE_BALANCE` share of DB time | **47.3 %** | **< 20 %** |
| | SubPlan 3 plan node | Seq Scan, cost 3,161 | Index Scan, cost ~2 |
| Latency histogram | Postgres p95 / p99 | **does not exist** | **BASELINE FIRST**, then alert on regression |
| st-ai pool | Idle connections held | **10** | **2** |
| | Hung-query bound | **none (infinite)** | **≤ 10 s** |
| st-indexerd loops | Reseed survives DB blip | **no — permanent disable** | **yes** |
| `bot_gate_stats` retention | Row count | 1,185,690, +90,950/day | **bounded < 3 M** |
| Autovacuum tuning | Dead tuples | **165,251** | **< 60,000 sustained** |
| Bounding `ORDER BY` | `temp_blks_written` / 24 h | **BASELINE FIRST** (0 in 346 s) | ~0 |
| Index cleanup | Index bytes | 1,785 MB | **−27 MB**, no plan regression |
| Log readability | Prod PG log line retrievable | **no** | **yes** |
| Migration guard | Colliding open PRs caught | **no** | **fails CI pre-merge** |

**Standing baseline query** (re-run at 1 h / 6 h / 24 h):

```sql
SELECT round(extract(epoch FROM now()-(SELECT stats_reset FROM extensions.pg_stat_statements_info))) win_s,
       sum(calls) calls,
       round((sum(calls)/extract(epoch FROM now()-(SELECT stats_reset FROM extensions.pg_stat_statements_info)))::numeric,1) qps,
       round((sum(total_exec_time)/extract(epoch FROM now()-(SELECT stats_reset FROM extensions.pg_stat_statements_info)))::numeric,1) ms_per_s,
       sum(temp_blks_written) tmp_blks
FROM extensions.pg_stat_statements;
```

---

## 27. Final Recommended Sequence

The brief's suggested order is changed in two places, for evidence-driven reasons.

**Step 1 — Ship the `FREE_BALANCE` predicate.** *(moved to first)*
The brief put observability first. But this is a one-line, `EXPLAIN`-verified change that removes ~33 % of total database CPU with no dependency on anything else. Shipping it first also makes every subsequent baseline cleaner — measuring latency around a query that is about to lose 70 % of its cost wastes the measurement.

**Step 2 — Make Postgres logs readable.** *(moved ahead of enabling logging)*
Nothing in the logging plan is worth doing until output can be read. Cheapest first: dashboard Logs Explorer, then a log drain to Loki. If neither is available, say so explicitly and let Step 3 carry the whole observability burden.

**Step 3 — Build the query-latency histogram.** The durable fix, and the **only** observability path we fully control. It also supplies the transaction-duration signal needed to identify the §11 lock blocker without depending on Supabase.

**Step 4 — Pool safety.** st-ai's `command_timeout` and the two st-indexerd reseed loops. Low risk, bounded scope, removes two silent-failure modes.

**Step 5 — Let the baseline mature, then re-measure.** At 24 h and 7 d, re-run §26. Confirm the `FREE_BALANCE` gain, decide whether temp spill is a live problem, and check whether the lock pathology recurs.

**Step 6 — Lifecycle work, cheapest first.** `bot_gate_stats` (highest growth, no reader) before `tracked_wallet_trades` (needs a product answer, and reclaims little). **Not `bot_trades` — blocked on a materialised balance.**

**Step 7 — Measured cleanup.** Index drops and autovacuum tuning, only after 30 days of fresh statistics plus a per-index codebase grep.

**Step 8 — Do not reassess capacity.** *(changed from the brief)*
The brief's Step 8 was "reassess capacity after the clean baseline exists." The clean baseline **already exists** and says 0.117 concurrent queries at 15.6 % connection utilisation. **There is no capacity question open.** Re-open it only if a measured metric moves — not on schedule.

---

## Appendix — Confirmation Status

| Claim | Status | Source |
|---|---|---|
| `FREE_BALANCE` = 47.3 % of DB time | **CONFIRMED** | clean baseline, 346 s |
| Predicate fix: cost 4,506 → 1,360 | **CONFIRMED** | `EXPLAIN` on prod |
| 64,528/64,557 attempts resolved, all to 0 | **CONFIRMED** | direct count |
| "Transaction costs never deducted" (rev 3) | **RETRACTED** | `fees_lamports` charges them; code comment + resolver evidence |
| Temp spill = 3 queries, 58.15 of 59 GB | **CONFIRMED** | `pg_stat_statements.temp_blks_written` |
| No prod Postgres logs in Loki | **CONFIRMED** | `logs_labels` job enumeration |
| Supabase log API erroring | **CONFIRMED** | 3 failed queries incl. trivial |
| st-ai on full asyncpg defaults | **CONFIRMED** | `app.py:142`, no kwargs |
| st-indexerd: 6 pools, 5 without `acquire_timeout` | **CONFIRMED** | source read at all 6 sites |
| 2 of those are long-lived loops | **CONFIRMED** | `tokio::spawn` + `interval` |
| `bot_gate_stats` has no reader | **CONFIRMED** | grep: `recent_for_bot` has 0 callers |
| `tracked_wallet_trades`: 96.1 % < 90 days | **CONFIRMED** | direct count |
| "Retention frees 48 % of DB" (rev 3 implication) | **CONTRADICTED** | 90-day policy reclaims 3.9 % |
| `bot_trades` unsafe to prune | **CONFIRMED** | SubPlan 1 sums full history |
| treasury-sweep stale (my prior claim) | **CONTRADICTED** | CronJob spec = main HEAD |
| `alerts` poll wasteful | **CONTRADICTED** | fixed 2026-07-23; 0.0 % of clean baseline |
| 11 unindexed FKs (not 3) | **CONFIRMED** | `pg_constraint` vs `pg_index` |
| No per-table autovacuum tuning exists | **CONFIRMED** | `reloptions` NULL on all checked |
| Both migration guards wired to both deploys | **CONFIRMED** | workflow grep |
| Postgres has no capacity problem | **CONFIRMED ×2** | clean baseline reproduces the old figure |
| Lock blocker identity | **UNKNOWN** | logs unreachable |
| p95 / p99 | **UNKNOWN** | no metric exists |
| Whether temp spill is current | **UNKNOWN** | 0 in 346 s; needs 24 h |
