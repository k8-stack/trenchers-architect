# Adversarial Review — Database Architecture Audit (Solana Terminal)

**Reviewing:** `architect/database-architecture-audit.md` (572 lines, dated 2026-08-31)
**Review date:** 2026-08-31, measurements taken 14:40–14:52 UTC
**Reviewer stance:** independent reconstruction of the system from source + live production, treating the audit as an unverified hypothesis
**Constraint honoured:** the original document was not modified; no implementation code was written; no production state was changed (every query issued was `SELECT` / `EXPLAIN` / read-only PromQL).

---

## 1. Executive Summary

### Overall Verdict

# C — KEEP CORE, REWORK PLAN

The audit's **central thesis is correct and valuable**: ClickHouse read amplification on `pulse.trades` is the dominant load in the system, and Postgres is not saturated. I independently confirmed both. The document is also unusually honest about measurement traps and correctly refuses several bad ideas (no replica, no shard, no new cache tier).

But **three of its five headline findings are wrong, transient, or built on the wrong metric**, and the "DO NOW" list is built on those three. Separately, the **single largest ClickHouse read consumer** and the **two genuinely-slow live Postgres queries** are absent from the document entirely, and one of them would have been forbidden by the audit's own "Don't add Postgres indexes" rule.

The diagnosis survives. The action list does not.

### Biggest Correct Findings

1. **R1 / I1 — the mint-keyed scan on `pulse.trades` is real and is the largest single cost.** Independently reproduced from `system.query_log`: the coverage probe ran **8,013 calls / 4.57 TiB / 4,493 s / 11.81 M avg rows** in the last 6 h. `pulse.trades` is `ORDER BY (slot, signature, event_index)` while the hot readers filter on `mint`. Confirmed against `system.tables`.
2. **`0036` is genuinely unapplied while `0037` is applied.** `system.projection_parts` shows exactly one active projection, `p_by_creator` (155.78 MiB). No `p_mint_slot`.
3. **§9/§10 — Postgres is idle in aggregate.** My own delta (17 s wall clock, `extensions.pg_stat_statements`) gives **186 q/s, 74 ms of DB busy-time per second, 0.074 average concurrent queries**. The audit said 202 q/s / 97 ms/s / 0.097. Independently CONFIRMED. `max_connections = 160`, 32 connections open, **1 active**.
4. **I3 — the dead partial index is real.** `bot_tx_attempts` holds 64,091 rows and **exactly 0** satisfy `cost_lamports > 0`; `seq_scan = 6,425,638` against `idx_scan = 208,724`.
5. **I2 — all three duplicate indexes exist in the live database** (`users_wallet_address_key`/`idx_users_wallet`, `referrals_code_key`/`idx_referrals_code`, `privy_wallets_address_key`/`idx_privy_wallets_address`).
6. **O1/O2 — the observability gap is real.** `db_pool_connections_*` is referenced from exactly one binary (`crates/st-api/src/main.rs:325`). No sqlx latency histogram exists anywhere.
7. **The "where the DB is not at fault" framing is directionally right** and is the most useful contribution in the document.

### Biggest Incorrect Findings

1. **ClickHouse is NOT at 94.5 % memory.** The audit used `container_memory_working_set_bytes` (23,187 Mi / 24,576 Mi). ClickHouse's actual process RSS is **`ClickHouseAsyncMetrics_MemoryResident` = 3,477 Mi (14.1 %)** and its tracked allocation is **`ClickHouseMetrics_MemoryTracking` = 2,828 Mi (11.5 %)**. ~19.7 GiB of that "working set" is page cache for a 191 GiB table — reclaimable, not an OOM risk. `ClickHouseMemoryNearCap` is **not firing**. This kills Risk #1 (P0), §17 bottleneck #3, §18's "2× → CH memory is the first wall", and the §20 SLO row.
2. **The `mint_daily` gate is not shut — it was a restart artifact the audit sampled at the wrong instant.** `StIndexerdMintDailyGateClosed` **fired 12:53:07Z and resolved 14:38:54Z**; `st_indexer_mint_daily_gate_open` reads `1` now and read `1` continuously for the preceding 24 h on the previous pod. Hourly `system.query_log` shows the counter-rebuild shape at ~1,150/h with the gate open and 1,511/h then 647/h while closed — no step change. DO NOW #3 and Phase 1 "Reopen the gate (P0, 1 d)" chase a warm-up state.
3. **The 15,088 backfill evictions are not dropped work.** With labels: **`reason="capacity"` is 0 across every state**; 100 % of evictions are `reason="ttl", state="served"` — already-served entries ageing out of the dedup structure. The audit read the aggregate counter without its labels and manufactured a data-loss incident (DO NOW #5, Risk #6 "Occurring now", a new alert in §20).
4. **The `idx_mint` bloom filter DOES prune — the audit repeats an error its own cited source explicitly retracts.** I1 states the skip indexes "cannot prune". `migrations/clickhouse/0036_trades_mint_slot_projection.sql:29-45` carries a dated **CORRECTION**: measured `EXPLAIN indexes=1` gives `Granules 122529/122529 → 1127/122529`, i.e. **99.08 % pruned**, and the file warns the claim is "WRONG, and dangerously so: acting on it means dropping an index that is doing most of the work."
5. **`wt.*` is not "the fastest unbounded growth in the schema."** The entire `wt` database is **2.51 MiB / 21,565 rows**; 12 of its 15 tables are empty. It is rated Risk #2, P1, "Likelihood High". Off by roughly four orders of magnitude.
6. **The ~164-connection fleet total is inflated by 60 phantom connections.** `crates/st-ws-server/Cargo.toml` has no `sqlx` and no `st-db` dependency; there is no `DATABASE_URL` in `k8s/frankfurt/apps/st-ws-server.yaml`. The audit *says this itself* in O2 — and then never corrects §10's total, §18's 10× projection, or O2's own "33 % covered" figure.
7. **st-api is not CPU-saturated.** Per-pod CPU is 0.42–0.52 cores against a **1000m limit**; CFS throttling is **0.14 %–0.49 %**. `HpaMaxedOut` fires because the 65 % target is measured against a **500m request**, not because the pods are out of CPU. "st-api 500s under load = CPU saturation at the HPA cap" is unsupported at current load.
8. **S2's dead-tuple table is a percentage without a magnitude.** `wallet_balances` is 555 live / **1,137 dead tuples** on a 24 MB table; `tracked_wallets` is 633 / 1,274 on 3.8 MB. Autovacuum is keeping up. The audit also derives these from cumulative `n_tup_upd` — the exact cumulative-statistics trap it correctly warns about in §9.

### Biggest Missing Findings

1. **The `trader` aggregation is the #2 ClickHouse read consumer and the #1 source of timeouts, and no proposed change touches it.** 6 h: **749 calls / 4.28 TiB / 39.19 M avg rows per call** — 3.3× the rows-per-call of the mint probe. 3 h exceptions: **290 × Code 159** (more than the coverage probe's 236). It is the *already-bounded* form (`block_time >= now() - INTERVAL n DAY`); bounding did not fix it. The `(mint, slot)` projection cannot help it — it needs `trader`, `side`, `sol_amount_lamports`, `fee_lamports`, `venue`.
2. **Two genuinely slow, currently-live Postgres queries with fixable plans — both on `bot_notifications`.**
   - `SELECT DISTINCT ON (mint) mint, symbol FROM bot_notifications WHERE bot_id = $1 …` (`crates/st-ai/src/st_ai/db/bots_read.py:379-386`): **1,516 calls at 7,054 ms mean**. `EXPLAIN` shows `Index Scan using idx_bot_notif_user_bot` with `Index Cond: (bot_id = …)` **only** — a full index walk, cost **33,267**, because `bot_id` is the *second* column of `(user_id, bot_id, created_at DESC)` and the query never filters `user_id`. The code comment above it asserts "the composite index … already covers the scan". **That comment is wrong.**
   - The *capped* unread-by-bot query (`repo_bot_notifications.rs:347-355`) still averages **1,075 ms** over 12,956 calls. `EXPLAIN` shows `Sort` **before** `Limit`: the cap bounds the *output*, not the *work*. For the user holding **338,524** notification rows, it sorts the whole pile to return 100.
   - Per-user cardinality measured: 260 users, **max 338,524**, avg 6,190, p95 18,994.
3. **`tracked_wallet_trades` is 1,743 MB — 48 % of the entire Postgres database** — and is absent from the audit's retention shortlist, which names `bot_notifications`, `bot_gate_stats`, `portfolio_snapshots`.
4. **`ClickHouseQueryTimeouts` is firing right now** (154 in 15 m) and **Code 307 "too many bytes"** hit a candle query 100 times in 3 h. Neither appears in the document, though both support its thesis.
5. **The ClickHouse `system` database is 9.88 GiB / 282 M rows** — 7 % of hot disk, 4× the whole `wt` database. Unmentioned, despite a prior production outage from exactly this cause.
6. **`0036`'s ongoing cost is not modelled.** It requires `deduplicate_merge_projection_mode = 'rebuild'`, which makes **every merge on a continuously-merging table also rebuild the projection**. The audit budgets "2 h, risk med".

### Highest-Risk Recommendation

**Phase 1: "Apply `0036` projection — effort 2 h, risk med", sequenced before Phase 5's ClickHouse capacity work.**

The failure mode: `MATERIALIZE PROJECTION` must run **per partition across 466 partitions**, each a mutation, on a server that is *currently* emitting 154 query timeouts per 15 minutes. The runbook itself says "run it PER PARTITION, NEWEST first… watch the disk between steps" and "be ready to drop the projection if merge throughput suffers". A queue of mutations against a box already shedding queries is precisely the 2026-07-23 parts-bomb / `Code 252` shape the audit cites in W1. Two hours is not the honest estimate; the runbook describes a multi-day supervised operation.

### Most Important Measurement Missing

**Per-shape ClickHouse read attribution over a full day, joined to caller.** Everything in §17–§18 is ranked from a single 6 h window that happened to contain a pod restart. Without `system.query_log` aggregated by `normalized_query_hash` across ≥24 h — including the `trader` shape the audit never sampled — the bottleneck ranking is not trustworthy, and the projection's expected benefit cannot be sized. Runner-up: the sqlx latency histogram (audit O1) — correctly identified, correctly prioritised.

### Top 5 Actions (revised)

| # | Action | Why |
|---|---|---|
| 1 | **Add `bot_notifications (bot_id, mint, created_at DESC)`** | Turns a cost-33,267 index walk into a seek; 1,516 calls × 7 s of live DB time. Fully measured. |
| 2 | **Add `bot_notifications (user_id, created_at DESC) WHERE read_at IS NULL`** | Removes the `Sort`-before-`Limit`; makes the shipped 100-row cap actually bound work. |
| 3 | **Re-measure ClickHouse over ≥24 h by query shape, then decide** — including the `trader` aggregation | The current ranking omits the #2 consumer and #1 timeout source. |
| 4 | **Ship the sqlx latency histogram + 3 real pool exporters (st-api, st-botd, st-ai)** | Audit's O1/O2, minus st-ws-server which has no pool. |
| 5 | **Ship TRE-1850 (drop the dead `bot_tx_attempts_bot_idx`)** | 6.4 M seq scans, zero-risk, already in flight. |

### What Should NOT Be Done

- **Do not act on the ClickHouse "94.5 % memory" number.** It is page cache. Raising the limit or capping query concurrency to "fix" it solves nothing and costs money.
- **Do not spend a day investigating the `mint_daily` gate.** It resolved on its own at 14:38:54Z.
- **Do not open an RCA on the backfill evictions.** They are `reason=ttl, state=served`.
- **Do not adopt "Don't add Postgres indexes."** Two indexes are justified by measured plans today.
- **Do not raise `maxReplicas` to 8.** The HPA comment's own exit condition says **6**; CFS throttling is <0.5 %, so the capacity case is unproven either way.
- **Do not apply `0036` as a 2-hour Phase-1 task.** Treat it as a supervised multi-day operation, after the 24 h re-measurement, and after deciding whether the `trader` shape needs a different fix.
- **Do not treat `wt.*` TTL as a P1 risk.** It is 2.5 MiB.

---

## 2. Method and Evidence Base

I reconstructed the system independently before reading the audit's conclusions as anything but hypotheses.

**Repository:** `~/TrenchersAI/solana-terminal` @ `2775e609` (branch `anand/infra-slack-channel`). 24 crates; 153 Postgres migrations; 41 ClickHouse migration files.

**Live evidence collected (read-only):**

| Source | What I pulled |
|---|---|
| ClickHouse `system.query_log` | top read consumers by `normalized_query_hash`, 6 h; hourly shape counts, 8 h; `ExceptionWhileProcessing` by shape, 3 h |
| ClickHouse `system.parts` / `system.projection_parts` / `system.tables` / `system.disks` | table sizes, partition counts, sort keys, active projections, disk fill |
| Prometheus (prod) | `st_indexer_mint_daily_gate_open` (instant + 24 h range), `st_indexer_trade_backfill_queue_evictions_total` (by label), `ClickHouseMetrics_MemoryTracking`, `ClickHouseAsyncMetrics_MemoryResident`, `container_memory_working_set_bytes`, `kube_pod_container_resource_limits`, st-api CPU + CFS throttling |
| ops alert store | 32 firing alerts; historical state of `StIndexerdMintDailyGateClosed` |
| Postgres (Supabase prod, read-only) | `pg_stat_activity`, `pg_stat_user_tables`, `pg_indexes`, `extensions.pg_stat_statements` (cumulative **and** a wall-clock delta), `EXPLAIN` on two live shapes, per-user cardinality |

**Two corrections I made to my own working notes, recorded for honesty:**

- I initially flagged `pg_stat_statements` as absent. It exists, in the `extensions` schema. The audit's §9 method is legitimate and its numbers reproduce.
- I initially read the `bot_notifications` cumulative top-10 as four live problems. `repo_bot_notifications.rs:307-315` and `:337-345` document that two of them were already capped and fixed — the same trap the audit correctly warns about. Only the *remaining* two survive as live findings.

---

## 3. Section-by-Section Review (all 25 + Appendix)

### §1 Executive Summary — **MAJOR REWORK**

The framing sentence — "the fix for it is a file that already exists in the repo and was never applied" — is rhetorically strong and substantively misleading. `0036` is not a missed migration. Its own header, lines 5-11, reads: *"THIS FILE IS A MIGRATION RECORD, NOT A BOOT MIGRATION. DO NOT WIRE IT INTO `ensure_schema` OR ANY FILE LOADER."* Neither `0036` nor `0037` is in the `include_str!` list in `crates/st-indexer/src/persistence/clickhouse.rs`. The asymmetry the audit calls "the single highest-value finding" is that one hand-run runbook was run and another was not — a scheduling fact, not a defect.

Of the five numbered points: #1 is real but mis-framed, **#2 is contradicted** (gate open), #3 is unproven (throttling <0.5 %), #4 is real but rests on the inflated 164, #5 is real but padded.

The summary table's "ClickHouse: 23,199 Mi / 24 Gi (94.5 %)" is the wrong metric.

The closing point — market-data delay is upstream, not in our writes — is the most valuable sentence in the document and should be kept verbatim.

### §2 Current Database Architecture — **ACCEPT**

Verified. st-ws-server holds no Postgres connection (`Cargo.toml` has neither `sqlx` nor `st-db`). st-indexerd does serve its own HTTP API. Migrations do run on a dedicated connection (`crates/st-db/src/pool.rs:100-130`, `MIGRATION_DATABASE_URL`, documented against the 2026-07-10 stranded-advisory-lock outage). The "st-api and st-indexer share zero Rust code" claim is consistent with the crate graph.

One omission: the diagram does not show that `st-indexerd` opens **six ad-hoc Postgres pools of its own** — the subject of the document's own C1.

### §3 Complete Data Flow — **ACCEPT**

The characterisation of the hot path (bounded channel, drop-and-gap-heal rather than block) matches `persistence/clickhouse.rs`. Calling it "a genuinely good design [that] should not be changed" is correct and worth preserving.

### §4 Database Inventory — **ACCEPT WITH CHANGE**

| Audit | Measured | Note |
|---|---|---|
| Postgres 3.0 GB | **3,609 MB** | |
| ClickHouse 231 GiB | `pulse` = **231.20 GiB** | but total server is ~241 GiB — `system` alone is **9.88 GiB** |
| `trades` 1.2 B rows | **1,201,990,965 rows / 191.01 GiB / 466 partitions** | |

The `system` database at 9.88 GiB is missing from the inventory. Given the 2026-07-13 disk-full incident was caused by ClickHouse system logs, an inventory that omits them is incomplete. Three scratch databases (`athprobe`, `scratch_cg`, `scratch_ladder`, ~126 MiB combined) also go uncounted.

### §5 Write-Path Analysis — **ACCEPT**

W1 CONFIRMED by a live firing alert (`ClickHouseLowInsertBatchRows`, since 06:09Z). W2 CONFIRMED — `crates/st-engine/src/trade_service.rs:1047-1057` inserts the trade with no `ON CONFLICT` and no retry, logging `"trade recorded on-chain but DB insert failed — reconciliation needed"`. Correctly rated P2 (the on-chain fill is the source of truth; the DB row is derived).

The "non-finding" — *no transaction spans a non-DB await* — is the kind of claim that should carry its verification method. There are ~20 `.begin()` sites in `crates/st-db`; I did not re-derive the property. **PARTIALLY CONFIRMED — method not stated, not independently verified.** If true it is genuinely notable and deserves the two lines needed to say how it was checked.

### §6 Read-Path Analysis — **ACCEPT WITH CHANGE (incomplete)**

R1 reproduces almost exactly (my 6 h: 8,013 calls / 11.81 M rows; audit: 7,766 / 11.7 M). R2, R3, R4 confirmed in source. R4's mitigation is real (`crates/st-api/src/portfolio_pnl.rs:459-470`, 15 s `pos_cache`).

R2's severity is overstated: the `trades` table holding the OFFSET path has **571 live rows / 680 kB**. OFFSET on 571 rows is free. P2 → INFO.

**The section is incomplete.** It ranks two shapes and omits the one that reads the most rows per call. Full 6 h picture:

| Shape | Calls | Read | Time | Avg rows | Helped by `0036`? |
|---|---|---|---|---|---|
| `min/max(slot), count()` coverage | 8,013 | 4.57 TiB | 4,493 s | 11.81 M | **yes** |
| **`trader, sumIf(...)` (bounded)** | **749** | **4.28 TiB** | **1,358 s** | **39.19 M** | **no** |
| `count/countIf/sum` rebuild_counters | 6,924 | 4.13 TiB | 6,829 s | 11.84 M | **no — explicitly excluded by `0036`** |
| mint price/liq rollup | 2,509 | 743.82 GiB | 949 s | 5.91 M | no |
| reserves/venue probe | 927 | 617.92 GiB | 1,417 s | 13.23 M | no |
| `trader, sumIf(...)` (unbounded) | 537 | 569.15 GiB | 283 s | 13.91 M | no |
| `candles_1s` max/min | 6,909 | 402.95 GiB | 680 s | 1.18 M | no |

### §7 Schema Audit — **REQUIRES MEASUREMENT / over-prioritised**

**S1 (P1) does not survive contact with the data.** Measured, the "no index beyond the PK" list is:

| Table | Live rows | Size | Verdict |
|---|---|---|---|
| `tokens`, `sniper_configs`, `bot_sweeps` | **0** | 16 kB | non-issue |
| `user_quest_awards` | 12 | 32 kB | non-issue |
| `kol_wallets` | 109 | 64 kB | non-issue |
| `system_flags` | 1 | 32 kB | singleton by design |
| `wallet_deposit_cursor` | 138 | 96 kB | non-issue |
| `wallet_balances` | 555 | 24 MB | 432 M index scans — PK serves it |
| `sol_usd_hourly` | 12,538 | 1.3 MB | non-issue |
| **`bot_sell_claims`** | **276,261** | **68 MB** | the only one worth a look — and it is not in the audit's list |

A sequential scan of a 64 kB table is two pages in shared buffers. The audit concedes "The rest are unexamined" and still assigns **P1**. That is priority without evidence. **P1 → P3**, scoped to `bot_sell_claims` alone.

**S2 is a misleading statistic.** The percentages are real; the magnitudes are not. `wallet_balances` = 1,137 dead tuples. Reporting "88.8 % dead" without "on a 24 MB table where autovacuum absorbed 111 M updates" inverts the reader's sense of scale. The `bot_tx_attempts` row (6.4 M seq scans) is the only genuinely actionable one, and it is already I3/TRE-1850.

### §8 Index Audit — **REJECT I1's mechanism; ACCEPT I2/I3**

**I1's stated mechanism is wrong, and the audit's own primary source says so.** The claim "bloom-filter skip indexes … cannot prune" is retracted in `0036`'s dated CORRECTION (lines 29-45): measured `EXPLAIN indexes=1` on prod gives `Parts 1453→150, Granules 122529→1127` — **99.08 % pruned** — with a controlled A/B (`use_skip_indexes=1`: 3,752 ms / 10.1 M rows; `use_skip_indexes=0`: timed out at 55 s, would have scanned 956 M).

The *conclusion* (add the projection) survives; the *reasoning* does not. This matters operationally: an engineer reading I1 and concluding `idx_mint` is useless might drop it — the exact action the source file warns against. The correct statement is: **the bloom filter prunes 99 % and leaves an arithmetic false-positive floor of ~1,191 granules (a 1 % FPR over 30,393 blocks); the projection removes the floor by clustering.**

I2 CONFIRMED against `pg_indexes` — all three duplicates live. Correctly P3: the tables are small and low-write, so the saving is near zero.

I3 CONFIRMED and is the strongest Postgres finding in the document: 64,091 rows, **0** matching `cost_lamports > 0`, 6.4 M sequential scans.

### §9 Query Performance Audit — **ACCEPT (method is exemplary)**

The warning that `pg_stat_statements` totals are cumulative and actively misleading is the best methodological paragraph in the document, and it is validated twice over: the two `bot_notifications` count queries still sitting at #2 and #4 by total time were **already fixed** (`repo_bot_notifications.rs:307-315`, `:337-345` — capped at `UNREAD_COUNT_SCAN_CAP = 100`).

My independent 17 s delta: **186 q/s, 74 ms busy/s, 0.074 concurrent queries.** The audit's 202 / 97 / 0.097 reproduces.

**The gap is what the audit did with the delta.** It computed an aggregate, declared Postgres idle, and stopped. An idle aggregate with a slow tail is exactly the shape that hides user-facing latency — and the tail here contains a 7-second query (§ Missed Findings, below). The right conclusion from §9 is "Postgres has no *capacity* problem", not "Postgres has no problem".

### §10 Connection Pool Audit — **ACCEPT WITH CHANGE**

The `:6543` / `:5432` split is correct and correctly explained (`pool.rs:9-26`, `:68-99`).

The fleet table needs three corrections:

| Row | Audit | Actual |
|---|---|---|
| st-ws-server | 3 pods × 20 = **60** | **0** — no `sqlx`, no `st-db`, no `DATABASE_URL` |
| st-api min held | 18 | `ST__DATABASE__MIN_CONNECTIONS = 6` × 3 = 18 (fleet total; per-pod is 6 — ambiguous as written) |
| st-indexerd | "~10" | 4 long-lived (two 2-conn reseed loops) + 3 transient boot pools; the 6th (`:985`) is `ST_INGEST_SOURCE=dynamic`, **staging only** |

**Fleet total is ~104, not ~164.** The audit states the st-ws-server error in O2 and never propagates the correction back. Every derived figure — "40× over-provisioned", O2's "33 % covered" (really ~52 %), §18's "10× → ~500 of 800" (really ~320) — inherits the error.

**C1 is over-stated and mis-attributed.** The six ad-hoc pools exist (`bin/st-indexerd.rs:985, 9168, 9214, 9252, 9429, 9470`) and it is right to normalise them. But:
- The audit calls `statement_cache_capacity(0)` and `acquire_timeout` "exactly the settings `pool.rs` documents as mandatory against PgBouncer transaction mode." `pool.rs:27-31` says the opposite: *"retained as a low-cost safety margin; can be dropped to re-enable caching for perf (the Dedicated Pooler handles prepared-statement caching across backends, so caching is also fine)."* Misquoted.
- "Same class as the 2026-08-01 `search_path` poisoning incident" is a **false causal link**. That incident was an external `pg_dump`-style client leaving an empty `search_path` on pooled connections. Neither missing setting can cause it.
- The real defect is the missing `acquire_timeout` on five pools — sqlx's 30 s default lets a boot seed hang. That is a P2 hygiene fix, not a P1 incident class.

**C2 is over-stated.** `crates/st-ai/src/st_ai/db/pool.py:43` does `kwargs.setdefault("statement_cache_size", 0)` with a documented PgBouncer rationale — the pooler-critical setting is handled deliberately. The genuine gap is only `min_size`/`max_size`/`command_timeout` at `api/app.py:142`. With Postgres at 32/160 connections, an unbounded `command_timeout` is the only part that matters. **P1 → P3.**

The "Non-finding" paragraph (connections are not scarce) is correct and independently confirmed: 32 open, 1 active.

### §11 Transaction + Locking Audit — **ACCEPT**

Well-reasoned. Using the uncontended control row (0.1 ms) to prove the lock itself is free, then inferring that the waits come from a path that never took the advisory lock, is exactly the right inference. The `UNKNOWN — needs `log_lock_waits`` tag is honest.

I confirmed `idle_in_transaction_session_timeout = 0`, and there is **one connection currently `idle in transaction`**. That makes the §22 item #10 slightly more urgent than "DO LATER".

### §12 Batch / Bulk Write Audit — **ACCEPT**

Short and correct. The `UNNEST` batching and native RowBinary inserts are real. Nothing here proposes batching that would break ordering, atomicity, or idempotency — the recommendation set is safe on this axis.

### §13 Retention + Storage Audit — **ACCEPT WITH CHANGE**

D1's core claim is right — `crates/st-api/src/tier_job.rs:52-56` is the only live prune, and it is scoped to `user_volume_daily`.

But **the 27-table list is padded and mis-ranked.** `access_logs` has **0 rows**; `trade_audit` has **972**. Listing empty tables as "growing forever" dilutes the finding. Measured, the real ranking is:

| Table | Size | Share of DB |
|---|---|---|
| **`tracked_wallet_trades`** | **1,743 MB** | **48 %** |
| `bot_notifications` | 706 MB | 20 % |
| `bot_trades` | 465 MB | 13 % |
| `bot_gate_stats` | 275 MB | 8 % |
| `portfolio_snapshots` | 101 MB | 3 % |

The audit's retention shortlist (`bot_notifications`, `bot_gate_stats`, `portfolio_snapshots`) **omits the table that is half the database.** Retention on `tracked_wallet_trades` is a product decision (it is user-facing tracker history) — which is a reason to *raise* it, not to leave it out.

**D3 is contradicted.** `wt` = **2.51 MiB / 21,565 rows**; `fills` 2.47 MiB, `token_identity` 42 kB, `wallet_coverage` 5.6 kB, and **12 tables at 0 bytes**. "Structurally the fastest unbounded growth in the schema" was inferred from the partition key without looking at the data. Risk #2 (P1, "Likelihood High") is unsupportable.

D2 and D4 are fine. D2's insight — that the cold tier is not the problem, unbounded queries reaching into it are — is correct and should be kept.

### §14 Backfill + Migration Audit — **REJECT B1; ACCEPT B2**

**B1 is contradicted by the metric's own labels.** `st_indexer_trade_backfill_queue_evictions_total` is declared with `&["state", "reason"]` (`crates/st-common/src/metrics.rs:3009-3016`). Live, prod:

```
reason="capacity", state={pending,coverage,heavy,served}  →  0
reason="ttl",      state="served"                          →  ~3,046/h
reason="ttl",      state={pending,coverage,heavy}          →  0
```

Zero capacity refusals. All evictions are TTL expiry of entries already in the `served` state — cache housekeeping. `record_pending_capacity` / `record_pending_ttl` (`trade_backfill.rs:5152-5175`) are separate call sites precisely so the two can be told apart. The audit summed across labels and inferred data loss. DO NOW #5, Risk #6 ("Occurring now"), and the §20 "NO ALERT" row all fall.

B2 is a genuinely good finding, well-evidenced. The observation that three files in `migrations/clickhouse/` are comment-only runbooks that a directory listing would misread as applied schema is exactly the kind of thing an audit should surface. I confirmed `0036` contains zero executable statements.

### §15 Caching Audit — **ACCEPT**

The strongest section. "Do not add caching" is the correct recommendation and the measured evidence (candle ring p99 123 ms → 17 ms) supports it. The st-ai catalog gap is real, correctly rated P3.

### §16 Database Observability Audit — **ACCEPT (adjust one number)**

O1 confirmed: no sqlx histogram, no `log_min_duration_statement` in the repo. This is the most important *structural* finding in the document and its P1 is deserved — everything I found in §9's tail is invisible today.

O2 confirmed in substance (`db_pool_connections_*` referenced only from `crates/st-api/src/main.rs:325`), but "33 % of connections" should be **~52 % (54 of ~104)**, and the fix is **three** exporters, not four — st-ws-server has nothing to export.

The praise for ClickHouse alerting is deserved and independently visible: `ClickHouseLowInsertBatchRows` and `ClickHouseQueryTimeouts` are both firing and both are correctly aimed.

### §17 Current Bottlenecks — **MAJOR REWORK**

| Audit rank | Verdict |
|---|---|
| 1. ClickHouse read amplification | **CONFIRMED** — keep at #1 |
| 2. st-api CPU capped at 3 pods | **UNSUPPORTED** — 0.42–0.52 cores against a 1000m limit, CFS throttling 0.14–0.49 % |
| 3. ClickHouse memory at 94.5 % | **CONTRADICTED** — process RSS 3,477 Mi (14.1 %) |
| 4. `mint_daily` gate closed | **CONTRADICTED** — open; alert resolved 14:38:54Z |
| 5. Not bottlenecks: PG, connections, Redis, WS publish | **CONFIRMED** |

Corrected ranking: (1) ClickHouse read amplification on `pulse.trades`, split across **three** shapes not two; (2) `bot_notifications` per-user cardinality driving a 7 s and a 1 s Postgres query; (3) ClickHouse query timeouts as the user-visible symptom of (1); (4) absence of any Postgres latency metric, which is why (2) went unseen.

### §18 Likely Future Bottlenecks — **REQUIRES MEASUREMENT**

The 2× row ("CH memory, already 94.5 %") is void. The 10× PG-connections row inherits the phantom 60. The 20× row is honestly tagged UNKNOWN.

The **5× hot-disk** row is the one worth keeping and is well-derived: 78 GiB hot → ~390 GiB of 503 GiB. Measured today: `system.disks` shows **136.40 GiB used of 503.6 GiB (27.1 %)**. Sound.

But no row models what the audit's own recommendation adds: `0036` with `deduplicate_merge_projection_mode = 'rebuild'` adds projection-rebuild work to **every merge** on a table taking ~20 M rows/day. A growth model for a proposed change should appear in the growth section.

### §19 Risk Register — **MAJOR REWORK**

| # | Risk | Audit | Review |
|---|---|---|---|
| 1 | CH OOM at 94.5 % | P0 | **VOID** — wrong metric; RSS 14.1 % |
| 2 | `wt.*` unbounded, no TTL | P1 High | **P4** — 2.51 MiB total |
| 3 | indexerd ad-hoc pools | P1 | **P2** — real hygiene, false incident linkage |
| 4 | Redis `noeviction` | P1 Low | ACCEPT (not re-verified) |
| 5 | No PG latency metric | P1 High | **ACCEPT — and the highest-value item on the list**; §9's tail proves it |
| 6 | Backfill evictions | P1 "Occurring now" | **VOID** — `reason=ttl, state=served` |
| 7 | Unbounded PG tables | P2 Certain | ACCEPT, re-rank to lead with `tracked_wallet_trades` |
| 8 | CH migrations revert | P2 Low | ACCEPT |
| — | *missing* | — | **`bot_notifications` per-user cardinality (338 k rows for one user) driving live multi-second queries — P1** |
| — | *missing* | — | **`trader` aggregation: #1 timeout source, 4.28 TiB/6 h, no proposed fix — P1** |

Two of eight risks are void; one is off by four orders of magnitude; two real P1s are absent.

### §20 Measurement / SLO Framework — **ACCEPT WITH CHANGE**

Structurally good — the discipline of pairing each threshold with its basis is right and should be kept.

Rows to fix: **CH memory** (wrong metric — use `ClickHouseAsyncMetrics_MemoryResident` and/or `ClickHouseMetrics_MemoryTracking`, currently 14.1 % / 11.5 %); **Backfill evictions** (delete, or re-scope to `reason="capacity"` only — an alert on the aggregate would page immediately and permanently); **`mint_daily` gate** (the existing alert already has the right 1 h/6 h shape — which is why it self-resolved; no change needed); **Pool in-use (fleet)** (denominator ~104).

Rows to add: **`ClickHouse rows read per query` broken out by shape, not one number** — the single "11.7 M (mint probe)" row hides the 39.19 M `trader` shape. **`ClickHouseQueryTimeouts` by query shape** — currently firing, currently unattributed.

### §21 Recommended Target Architecture — **ACCEPT the shape, REWORK the contents**

"The current architecture is close to right. Add three things; remove nothing." — the right posture, and the four "No" rows are all correctly argued. Per-component:

| Component | Classification |
|---|---|
| Apply `0036` projection | **MEASURE FIRST** — halves one of three shapes; needs the 24 h re-measurement and a realistic operational plan |
| Postgres retention on 2–3 tables | **KEEP** — but lead with `tracked_wallet_trades` (48 % of DB) |
| Pool gauges + PG latency histogram | **KEEP** — highest value/effort ratio in the document; 3 services, not 4 |
| No read replica | **KEEP** — 0.074 concurrent queries; correct |
| No sharding | **KEEP** |
| No new cache tier | **KEEP** |
| No further tier upgrade | **KEEP** |
| *missing:* two `bot_notifications` indexes | **ADD — MUST DO** |
| *missing:* a decision on the `trader` shape | **ADD — MEASURE FIRST** |

The proposal introduces no new distributed components, no new consistency surfaces, and no new failure modes. On the "is this simpler?" axis it passes cleanly. The one architectural cost it under-declares is the projection's permanent merge amplification.

### §22 DO NOW / DO LATER / DON'T DO — **MAJOR REWORK**

**DO NOW, item by item:**

1. *HPA 3→8, pool 18→8.* **REJECT as written.** The HPA's own comment (`hpa.yaml:26-33`) says *"raise this back to **6**"*, not 8 — the audit inflates its own cited exit condition. And the capacity case is unproven: throttling is <0.5 %. Lowering the pool 18→8 simultaneously is a second, independent change with its own failure mode (`acquire_timeout(5s)` → HTTP 500 on a burst) bundled into one commit. If raising at all: go to **6**, per the comment, and change the pool separately, after the pool gauges from Phase 0 exist.
2. *Apply `0036`.* **MEASURE FIRST + re-scope.** The claim "directly targets ~8.7 TiB per 6 h" is **contradicted by `0036` itself**, which says it covers the two slot probes (1.90 TiB of 3.73 TiB in its own window) and *"DELIBERATELY NOT COVERED: `rebuild_counters`"*. The audit sums both shapes and attributes both to the projection — roughly a 2× overstatement.
3. *Investigate the closed gate.* **DROP.** Resolved at 14:38:54Z.
4. *`pg_stat_statements_reset()`.* **ACCEPT with a caveat.** Cheap and correct — but reset *after* capturing a baseline, and note it will erase the evidence for the two index findings below. Sequence: measure → fix → reset.
5. *Explain the 15,088 evictions.* **DROP.** `reason=ttl, state=served`.

**DO LATER:** items 6–12 are all reasonable. Item 10 (`idle_in_transaction_session_timeout`) should move up — there is a connection idle-in-transaction right now, and §11 documents a 113 s lock wait.

**DON'T DO:** five of seven are correct and well-argued. Two need changing:
- *"Don't add Postgres indexes beyond TRE-1849/1850/1851. Measure first."* — the measurement exists and justifies two indexes today. Change to: *"Don't add Postgres indexes without an `EXPLAIN` showing the plan they fix."*
- *"Don't delete ClickHouse cold data."* — correct as stated, but should be paired with a note that the **`system` database (9.88 GiB) is not cold data and does need a TTL**.

### §23 Phased Execution Plan — **REWORK for dependency order**

The Phase 0 → 1 → … structure is right in spirit (measure first) and wrong in execution: **Phase 0 measures Postgres, then Phase 1 acts on ClickHouse**. The measurement phase does not gate the actions that follow it.

Concrete dependency inversions:

- **Phase 1 applies `0036`; Phase 5 addresses ClickHouse capacity.** The projection materialisation is a capacity event. Capacity assessment must precede it. `A → C → B`.
- **Phase 1 changes the connection-pool size; Phase 0 ships the pool gauges.** Right order, wrong phase boundary — the pool change is bundled into the HPA commit in Phase 1, so it lands before its own instrumentation is trusted.
- **Phase 2 "insert batch tuning" and Phase 1 "`0036`" both alter ClickHouse merge behaviour** and are scheduled without an ordering constraint between them.

Missing prerequisites throughout: no rollback step for `0036` (the file has one — metadata-only `DROP PROJECTION`); no `EXPLAIN`-validation gate before any index change; no statement of what data `wt.*` TTL and the Postgres retention jobs would destroy, or who signs off.

Effort estimates that do not survive: `0036` at "2 h" (466 partition-by-partition mutations under supervision); "Reopen `mint_daily` gate, 1 d" (nothing to do).

### §24 Scaling Trigger Rules — **ACCEPT (best section in the document)**

Every threshold carries its basis. This is the right pattern and should be preserved verbatim as a pattern. Three edits:

- **CH memory > 85 %** — void as written; re-derive against `MemoryResident` (14.1 % today), not working set.
- **Insert batch < 500 rows** — good, and note that `ClickHouseLowInsertBatchRows` is *already firing* at the 1,000 threshold.
- **"Ingest lag high AND queue depth > 0 → then it is ours"** — the sharpest rule in the document. Keep.

Missing trigger: **ClickHouse query timeouts > N/15 m → a read shape has regressed.** This is firing right now (154/15 m) and has no rule.

### §25 Final Prioritized Action List — **REWORK**

Items 3 (gate) and 5 (evictions) are void. Item 1 (HPA) is unproven and overshoots its own cited target. Item 2 (`0036`) is real but oversold ~2×. Items 4, 6, 7, 8, 9, 10 are sound. Item 6 (histogram + pool exporters) should be **#1** — it is the only item that would have caught the two findings this review adds.

### "Where the database is *not* at fault" — **ACCEPT, one row excepted**

The best-conceived table in the document. Three of five rows are solidly right. Two need care:

- *"st-api 500s under load = CPU saturation at the HPA cap"* — **UNSUPPORTED**; throttling <0.5 %.
- *"API latency generally: Fine outside `/trades` and the notification endpoints"* — the parenthetical concedes the notification endpoints and then never examines them. That parenthetical is where the review's largest Postgres finding lives.

### Appendix — Confirmation Status — **REWORK**

Independently re-graded:

| Claim | Audit | Review |
|---|---|---|
| `pulse.trades` has no projection; `creates` does | CONFIRMED | **CONFIRMED** — `system.projection_parts`: only `p_by_creator`, 155.78 MiB |
| `mint_daily` gate closed, alert firing | CONFIRMED | **CONTRADICTED** — gauge = 1; alert resolved 14:38:54Z after 1 h 46 m |
| 11.7 M rows/call on the mint probe | CONFIRMED | **CONFIRMED** — 11.81 M over my own 6 h window |
| PG at 0.097 concurrent queries | CONFIRMED | **CONFIRMED** — 0.074 in an independent 17 s delta |
| CH memory 94.5 % | CONFIRMED | **CONTRADICTED** — `kubectl top` measures working set; RSS is 14.1 % |
| HPA cap rationale obsolete | CONFIRMED | **PARTIALLY** — the tier precondition is met; the *capacity need* is not demonstrated, and the comment says 6, not 8 |
| 15,088 backfill evictions / 6 h | CONFIRMED | **CONTRADICTED as a defect** — count is right, meaning is not (`reason=ttl, state=served`) |
| 27+ PG tables without retention | CONFIRMED | **PARTIALLY** — true literally; list padded with 0-row tables and omits the largest table's ranking |
| PG query p95 | UNKNOWN | **UNKNOWN — agreed**, and the highest-value gap |

An appendix that grades a self-resolving warm-up gauge and a mislabelled counter as "CONFIRMED" shows the failure mode: **the audit confirmed that a number had a value, not that the number meant what it claimed.**

---

## 4. Load-Bearing Claim Verification

| Claim | Status | Evidence |
|---|---|---|
| `pulse.trades` sorted by `(slot, signature, event_index)`, filtered by `mint` | **CONFIRMED** | `system.tables`: `trades ReplacingMergeTree slot, signature, event_index` |
| `pulse.trades` = 466 partitions / 1.202 B rows / 191.01 GiB | **CONFIRMED** | `system.parts WHERE active` |
| Mint coverage probe reads ~11.7 M rows/call | **CONFIRMED** | `system.query_log` 6 h: 8,013 calls, 11.81 M avg |
| Applying `0036` removes ~8.7 TiB / 6 h | **CONTRADICTED** | `0036` lines 88-100: covers the two slot probes only; explicitly excludes `rebuild_counters`. ~4.57 of **17.69 TiB** read in 6 h (443,172 queries) |
| Bloom skip indexes on `mint` "cannot prune" | **CONTRADICTED** | `0036` lines 29-45: 99.08 % granule pruning, controlled A/B |
| `0036` unapplied, `0037` applied | **CONFIRMED** | `system.projection_parts`: only `p_by_creator` |
| `0036`/`0037` are boot migrations that were "missed" | **CONTRADICTED** | Both headers: "DO NOT WIRE IT INTO `ensure_schema`"; neither in the `include_str!` list |
| `mint_daily` gate closed, fails closed on every restart | **CONTRADICTED** | Gauge = 1; 24 h range = 1 throughout on the prior pod; alert resolved 14:38:54Z |
| Closed gate routes every rebuild to the expensive fallback | **UNSUPPORTED** | Hourly rebuild counts: ~1,150/h gate-open vs 1,511/h then 647/h gate-closed |
| ClickHouse at 94.5 % memory, OOM risk | **CONTRADICTED** | `MemoryResident` 3,477 Mi / `MemoryTracking` 2,828 Mi vs 24,576 Mi limit; `ClickHouseMemoryNearCap` not firing |
| CH hot disk 27 % | **CONFIRMED** | `system.disks`: 136.40 GiB / 503.6 GiB = 27.1 % |
| `wt.*` = fastest unbounded growth | **CONTRADICTED** | `wt` = 2.51 MiB / 21,565 rows; 12 of 15 tables empty |
| 15,088 backfill evictions = dropped work | **CONTRADICTED** | `reason="capacity"` = 0; 100 % `reason="ttl", state="served"` |
| Postgres ≈ 202 q/s, 0.097 concurrent | **CONFIRMED** | Independent 17 s delta: 186 q/s, 0.074 |
| Postgres 3.0 GB | **PARTIALLY** | 3,609 MB |
| `max_connections` 160, ~19 % used | **CONFIRMED** | 32 connections, 1 active |
| Fleet ≈ 164 Postgres connections | **CONTRADICTED** | ~104 — st-ws-server holds none |
| st-ws-server holds no Postgres connection | **CONFIRMED** | `Cargo.toml`: no `sqlx`, no `st-db`; no `DATABASE_URL` in manifest |
| `db_pool_connections_*` exported by st-api only | **CONFIRMED** | Single reference: `crates/st-api/src/main.rs:325` |
| Zero `#[tracing::instrument]` in `crates/st-db` | **CONFIRMED** (spot-checked) | no sqlx histogram; no `log_min_duration_statement` in repo |
| st-ai pool entirely unconfigured | **PARTIALLY** | `statement_cache_size=0` is set deliberately (`pool.py:43`); only sizes + `command_timeout` are defaults |
| `pool.rs` mandates `statement_cache_capacity(0)` vs PgBouncer | **CONTRADICTED** | `pool.rs:27-31`: "can be dropped… caching is also fine" |
| indexerd's 6 ad-hoc pools ≈ 10 connections | **PARTIALLY** | 4 long-lived + 3 transient; one is staging-only |
| st-api CPU-saturated at the HPA cap | **UNSUPPORTED** | 0.42–0.52 cores vs 1000m limit; CFS throttling 0.14–0.49 % |
| HPA exit condition met → raise to 8 | **PARTIALLY** | Tier precondition met; `hpa.yaml:33` says raise to **6** |
| `bot_tx_attempts_bot_idx` can never be used | **CONFIRMED** | 64,091 rows, 0 with `cost_lamports > 0`; 6.4 M seq scans |
| Three duplicate indexes | **CONFIRMED** | `pg_indexes` |
| `record_trade` = 4 non-transactional writes, no `ON CONFLICT` | **CONFIRMED** | `trade_service.rs:1047-1057` |
| No transaction spans a non-DB await | **PARTIALLY** | Plausible; ~20 `.begin()` sites; verification method not stated, not re-derived |
| One retention job in the entire schema | **CONFIRMED** | `tier_job.rs:52-56` |
| `wallet_balances` 88.8 % dead tuples | **PARTIALLY** | 555 live / **1,137 dead** on a 24 MB table — true ratio, misleading framing |
| OFFSET pagination on `/trades` | **CONFIRMED but trivial** | `repo_trades.rs:199,214`; table = 571 rows / 680 kB |
| N+1 in `portfolio_pnl` with 15 s cache | **CONFIRMED** | `portfolio_pnl.rs:459-470` |
| PG query p95 | **UNKNOWN** | no metric exists — agreed |
| Lock-holder identity | **UNKNOWN** | agreed; needs `log_lock_waits` |

---

## 5. Finding-by-Finding Review

| ID | Original Section | Finding | Severity | Verdict | Evidence | Required Action |
|---|---|---|---|---|---|---|
| RV-01 | §1, §17, §19, §20 | ClickHouse "94.5 % memory / P0 OOM" uses container working set; real RSS is 14.1 % | CRITICAL | **REJECT** | `MemoryResident` 3,477 Mi, `MemoryTracking` 2,828 Mi vs 24,576 Mi limit | Delete Risk #1, bottleneck #3, the 2× wall, the SLO row |
| RV-02 | §1, §22, §23, §25 | `mint_daily` gate "closed, fails closed every restart" is a restart transient | CRITICAL | **REJECT** | gauge = 1; alert fired 12:53:07Z, resolved 14:38:54Z | Delete DO NOW #3 and the Phase-1 task |
| RV-03 | §14 B1, §19, §20, §22 | Backfill evictions are `reason=ttl, state=served`, not dropped work | CRITICAL | **REJECT** | `reason="capacity"` = 0 across all states | Delete DO NOW #5, Risk #6, the proposed alert |
| RV-04 | §8 I1 | "Bloom filters cannot prune" — retracted by the cited file | HIGH | **ACCEPT WITH CHANGE** | `0036` lines 29-45: 99.08 % pruned; A/B measured | Restate mechanism as false-positive *floor*; keep the projection conclusion |
| RV-05 | §1, §22 #2, §23, §25 | `0036` credited with ~8.7 TiB/6 h; it covers ~half of that | HIGH | **ACCEPT WITH CHANGE** | `0036` lines 88-100 explicitly exclude `rebuild_counters` | Restate as ~4.57 TiB of ~15.6 TiB |
| RV-06 | §6, §17, §21 | The `trader` aggregation — #2 by bytes, #1 by timeouts — is absent | HIGH | **MISSING ANALYSIS** | 749 calls / 4.28 TiB / 39.19 M rows; 290 Code-159 in 3 h | Add as a first-class bottleneck; `0036` does not address it |
| RV-07 | §9, §22 "DON'T" | Two live slow Postgres queries with fixable plans, both missed | HIGH | **MISSING ANALYSIS** | `EXPLAIN` cost 33,267 (bot_id walk); `Sort` before `Limit`; 338 k rows for one user | Add both indexes; amend "don't add indexes" |
| RV-08 | §10, §16, §18 | Fleet connection total inflated by 60 phantom st-ws-server connections | HIGH | **ACCEPT WITH CHANGE** | no `sqlx`/`st-db` in `st-ws-server` | Restate as ~104; re-derive O2 (52 %) and §18's 10× row |
| RV-09 | §1, §17, §22 #1, §23 | st-api CPU saturation unproven; HPA target is vs a 500m request | HIGH | **REQUIRES MEASUREMENT** | 0.42–0.52 cores vs 1000m limit; throttling <0.5 % | Either raise the CPU *request* or accept the alert; if raising max, go to 6 per the comment |
| RV-10 | §13 D3, §19 #2 | `wt.*` rated P1 "fastest unbounded growth"; it is 2.51 MiB | HIGH | **REJECT** | `system.parts`: 21,565 rows, 12 empty tables | Demote to P4 / threshold-only |
| RV-11 | §13 D1 | Retention shortlist omits `tracked_wallet_trades` (48 % of the DB) | MEDIUM | **ACCEPT WITH CHANGE** | 1,743 MB of 3,609 MB | Lead the retention list with it |
| RV-12 | §7 S1 | "No index beyond PK" rated P1 on tables of 0–555 rows | MEDIUM | **ACCEPT WITH CHANGE** | measured row counts and sizes | Demote to P3, scoped to `bot_sell_claims` |
| RV-13 | §7 S2 | Dead-tuple percentages without magnitudes; cumulative-stat trap | MEDIUM | **ACCEPT WITH CHANGE** | 1,137 dead tuples on 24 MB | Report absolute bloat; keep only the `bot_tx_attempts` row |
| RV-14 | §10 C1 | `pool.rs` misquoted; false link to the `search_path` incident | MEDIUM | **ACCEPT WITH CHANGE** | `pool.rs:27-31`; incident cause was an external client | Re-scope to the missing `acquire_timeout`; P1 → P2 |
| RV-15 | §10 C2 | st-ai pool "unconfigured"; the PgBouncer-critical setting is deliberate | MEDIUM | **ACCEPT WITH CHANGE** | `pool.py:43` `setdefault("statement_cache_size", 0)` | Re-scope to `command_timeout`; P1 → P3 |
| RV-16 | §23 | Measurement phase does not gate the actions that follow it | MEDIUM | **ACCEPT WITH CHANGE** | Phase 1 acts on CH; Phase 0 measures PG; Phase 5 sizes CH | Reorder — see §9 roadmap |
| RV-17 | §4, §13 | ClickHouse `system` database (9.88 GiB) absent from inventory and retention | MEDIUM | **MISSING ANALYSIS** | `system.parts` by database | Add a `system.*` TTL item; prior outage precedent |
| RV-18 | §18, §21 | `0036`'s permanent merge amplification not modelled | MEDIUM | **MISSING ANALYSIS** | `0036` lines 133-140: `rebuild` mode rebuilds on every merge | Add to the growth model and to the projection's cost |
| RV-19 | §22 #1 | HPA and pool changes bundled into one commit | MEDIUM | **ACCEPT WITH CHANGE** | `acquire_timeout(5s)` → 500s on burst | Split; gate the pool change on Phase 0 gauges |
| RV-20 | §16, §20, §24 | `ClickHouseQueryTimeouts` firing now; no rule, no attribution | MEDIUM | **MISSING ANALYSIS** | 154/15 m, firing since 14:23Z | Add a trigger rule and per-shape attribution |
| RV-21 | §6 R2 | OFFSET pagination rated P2 on a 571-row table | LOW | **ACCEPT WITH CHANGE** | `trades` = 571 rows / 680 kB | P2 → INFO |
| RV-22 | §5 | "No transaction spans a non-DB await" stated without method | LOW | **REQUIRES MEASUREMENT** | ~20 `.begin()` sites, unverified | State the verification method |
| RV-23 | §11, §22 #10 | `idle_in_transaction_session_timeout = 0` deferred to DO LATER | LOW | **ACCEPT WITH CHANGE** | one connection idle-in-transaction now; 113 s lock wait recorded | Move up |
| RV-24 | §4 | Postgres 3.0 GB | LOW | **ACCEPT WITH CHANGE** | 3,609 MB | Correct |
| RV-25 | §13 D1 | 27-table list padded with 0-row tables | LOW | **ACCEPT WITH CHANGE** | `access_logs` 0 rows, `trade_audit` 972 | Rank by size |
| RV-26 | §9 | The cumulative-statistics warning | INFO | **ACCEPT** | validated twice over in my own work | Keep verbatim; best method paragraph |
| RV-27 | §24 | Every trigger carries its basis | INFO | **ACCEPT** | — | Keep as a pattern |
| RV-28 | §15 | "Do not add caching" | INFO | **ACCEPT** | measured 123 → 17 ms | Keep |

---

## 6. What the First Agent Got Wrong

### 6.1 ClickHouse memory: measured the wrong thing, then built a P0 on it

**Original claim:** "ClickHouse `23,199 Mi / 24 Gi` (94.5 %)"; Risk #1 "ClickHouse OOM at 94.5 % memory — P0"; §18 "2× → CH memory is the first wall"; §22 "raise the limit or cap query concurrency".

**Why it is wrong:** The audit's own appendix says the source was `kubectl top pod`, which reports `container_memory_working_set_bytes`. For a process that reads 191 GiB of MergeTree files, that number is dominated by page cache — reclaimable under pressure, never a cause of OOM-kill.

**Repository / runtime evidence:**
```
container_memory_working_set_bytes{pod="clickhouse-0"} = 23,187 Mi   (94.3 %)
ClickHouseAsyncMetrics_MemoryResident                  =  3,477 Mi   (14.1 %)
ClickHouseMetrics_MemoryTracking                       =  2,828 Mi   (11.5 %)
kube_pod_container_resource_limits{resource="memory"}  = 24,576 Mi
ClickHouseMemoryNearCap                                = not firing
```

**Correct interpretation:** ClickHouse is using 14 % of its memory limit. ~19.7 GiB of the working set is file cache doing exactly what it should. There is no memory bottleneck at 1×, 2×, or 5×.

**Replacement:** Delete Risk #1, §17 bottleneck #3, and the §18 2× row. In §20, track `ClickHouseAsyncMetrics_MemoryResident / limit`, currently 14.1 %, warn 60 %, critical 80 %.

*This exact trap is already recorded in this team's own operating notes from the st-indexerd memory work — page cache billed against a container limit. It was rediscovered and misread.*

### 6.2 The `mint_daily` gate: a single sample taken during a restart, reported as a standing defect

**Original claim:** "`st_indexer_mint_daily_gate_open = 0`; `StIndexerdMintDailyGateClosed` firing. **It fails closed on every restart.**" — Executive Summary #2, bottleneck #4, DO NOW #3, Phase 1 (P0, 1 day), Final Action List #3, Appendix "CONFIRMED".

**Why it is wrong:** The gauge is `1` now. Over the preceding 24 h it read `1` continuously on pod `st-indexerd-677c786cbb-p4r8r`. A new pod (`6876d4d676-52qnb`) started ~12:23Z with the gauge at `0` and flipped to `1` at 14:41Z. The alert **fired 12:53:07Z and resolved 14:38:54Z**.

**Correct interpretation:** "Fails closed on every restart" is right as a *mechanism* and is **correct behaviour** — the gate protects readers from an unwarmed rollup and opens once it catches up, here after ~1 h 45 m. The audit observed the safety mechanism working and classified it as a P0 outage.

The causal claim ("routes every counter rebuild to the expensive fallback", "81 query-hours/day") does not hold either. Hourly `system.query_log` counts for the `rebuild_counters` shape:

```
gate OPEN   07:00 1021 | 08:00 1179 | 09:00 1297 | 10:00 1161 | 11:00 1157
gate CLOSED 12:00  883 | 13:00 1511 | 14:00  647
```

No step change. If the closed gate forced every rebuild down the expensive path, this is where it would show.

**Replacement:** Delete the finding. If anything is warranted, it is a *lower-priority* question: why does warm-up take 1 h 45 m, and should the existing alert's `for:` window exceed it to stop paging on a healthy restart?

### 6.3 Backfill evictions: an aggregate counter read without its labels

**Original claim:** "`st_indexer_trade_backfill_queue_evictions_total = 15,088` in 6 hours… Queue depth is 0, so this is eviction under cap, not backlog. **No alert covers it.** Needs root-cause explanation." — Risk #6 "Occurring now", DO NOW #5, Final Action List #5, §20 "NO ALERT".

**Why it is wrong:** The counter is declared `&["state", "reason"]` (`crates/st-common/src/metrics.rs:3009-3016`) specifically so capacity refusals and TTL expiry can be told apart — `record_pending_capacity` and `record_pending_ttl` are separate functions (`trade_backfill.rs:5152-5175`). Live production:

```
reason="capacity", state=pending|coverage|heavy|served  →  0    (all four)
reason="ttl",      state="served"                       →  ~3,046/h
reason="ttl",      state=pending|coverage|heavy         →  0
```

**Correct interpretation:** Zero work is being refused. Every eviction is an already-*served* entry ageing out — routine housekeeping. "Queue depth is 0" is not evidence of silent dropping; it is evidence there is nothing to drop.

**Replacement:** Delete. Had the proposed alert (`> 100/h`) shipped, it would have paged immediately and permanently on healthy behaviour.

### 6.4 The bloom-filter mechanism: repeating an error the cited file explicitly retracts

**Original claim (I1, "the headline finding"):** "`pulse.trades` carries bloom-filter skip indexes on `mint` and `trader`, but **they cannot prune**: trades arrive interleaved by slot, so nearly every granule contains a row for any active mint."

**Why it is wrong:** `migrations/clickhouse/0036_trades_mint_slot_projection.sql:29-45` carries a dated correction:

> *"CORRECTION, 2026-08-20. An earlier revision of this header said the filter answers "maybe present" ALMOST EVERYWHERE… IT IS WRONG, and dangerously so: acting on it means dropping an index that is doing most of the work.*
> *before idx_mint: Parts 1453/1453 Granules 122529/122529*
> *after idx_mint: Parts 150/1453 Granules 1127/122529*
> *That is 99.08% of granules pruned."*

With a controlled A/B: `use_skip_indexes=1` → 3,752 ms / 10,096,191 rows; `use_skip_indexes=0` → timed out at 55 s, would have scanned 956 M.

**Correct interpretation:** `idx_mint` prunes 99 % and leaves an arithmetic false-positive floor (~1,191 granules; a 1 % FPR over 30,393 bloom blocks). The projection is worth building because clustering removes that floor — as an **addition to** `idx_mint`, never a replacement.

**Replacement:** Keep the recommendation; replace the mechanism paragraph with the corrected one. An engineer acting on I1 as written could drop the index that is doing most of the work.

### 6.5 The projection's benefit: roughly a 2× overstatement, against the audit's own source

**Original claim:** R1 sums the coverage probe and `rebuild_counters` — "Together: ~8.7 TiB read per 6 hours" — and DO NOW #2 says applying `0036` "Directly targets ~8.7 TiB per 6 h."

**Why it is wrong:** `0036` lines 88-100:

> *"Those two [slot probes] are 1.90 TiB and 9,098 s of the 3.73 TiB / 21,010 s above. Roughly half the cost…*
> *DELIBERATELY NOT COVERED: `rebuild_counters` (1.83 TiB, 11,912 s). It needs side, sol_amount_lamports, fee_lamports, creator_fee_lamports and venue… Serving it from a projection means paying ~90 GiB."*

**Correct interpretation:** In my 6 h window the server read **17.69 TiB across 443,172 queries**. The projection addresses the coverage probe (4.57 TiB) and the cohort birth probe — **~26 % of server read bytes**. The audit's 8.7 TiB would be ~49 %. `rebuild_counters` (4.13 TiB) is untouched by design; `0036` recommends repairing `pulse.mint_daily` for that shape instead and warns *"Do not bundle the two."*

**Replacement:** State the projection's benefit as ~4.6 TiB / 6 h, and carry `0036`'s own recommendation — that `rebuild_counters` is a separate decision with a ~90 GiB price tag — into the plan.

### 6.6 Phantom connections: an error the audit itself identifies and never propagates

**Original claim:** §10's table lists st-ws-server at 3 pods × 20 = 60 connections, "library default", inside a fleet total of "~164".

**Why it is wrong:** `crates/st-ws-server/Cargo.toml` lists no `sqlx` and no `st-db`; a full-crate grep finds no Postgres reference; `k8s/frankfurt/apps/st-ws-server.yaml` has no `DATABASE_URL`. The audit **states this correctly in O2** — "its 60 is pure phantom budget" — and then leaves §10, §18 and O2's own percentage computed on the inflated number.

**Correct interpretation:** Fleet ≈ **104**. O2's coverage is ~52 %, not 33 %. §18's "10× → ~500 of 800" becomes ~320. The remediation is **three** exporters, not four.

**Replacement:** Recompute every derived figure.

### 6.7 st-api CPU: an HPA signal mistaken for saturation

**Original claim:** §17 bottleneck #2 "st-api CPU capped at 3 pods — 90 % vs a 65 % target"; "st-api 500s under load = **CPU saturation at the HPA cap**"; DO NOW #1 "unblocks production today".

**Why it is weak:** HPA utilisation is measured against the **request** (`cpu: 500m`), not the limit (`cpu: "1"`). Measured now: 0.42–0.52 cores per pod — ~90 % of request, ~45 % of limit — with **CFS throttling of 0.14 %–0.49 %**. Pods are not being denied CPU.

**Correct interpretation:** `HpaMaxedOut` is firing (confirmed, since 12:41Z) and means the HPA *wants* more pods against a low request. It does not establish that pods are CPU-starved. The 2026-08-23 500s were attributed to *Micro-tier DB query throughput*, not to st-api CPU — so "CPU saturation" also does not describe the incident the cap was created for.

Note also that `hpa.yaml:33` says *"raise this back to **6**"*. The audit cites that comment as its authority and then proposes **8**.

**Replacement:** Either raise the CPU request so the HPA target reflects real headroom, or raise `maxReplicas` to 6 per the documented condition. Do not present it as unblocking a demonstrated saturation.

### 6.8 Statistics presented without magnitude

**Original claim (S2):** `wallet_balances` 88.8 % dead, `tracked_wallets` 83.4 % — "extreme dead-tuple ratios", P2.

**Why it is weak:** `wallet_balances` = 555 live / **1,137 dead** on **24 MB**. `tracked_wallets` = 633 / **1,274** on **3.8 MB**. Autovacuum absorbed 111 M and 20.6 M updates respectively and is keeping the outstanding bloat in the low thousands of tuples. The `n_tup_upd` figures are cumulative since the last stats reset — the exact trap §9 warns about, committed two sections earlier.

**Correct interpretation:** A high dead-tuple *ratio* on a table of a few hundred rows is the normal steady state of a hot-update table under a working autovacuum. Nothing to do.

---

## 7. What the First Agent Missed

Ranked by evidence strength × impact. Every item is measured, not hypothesised.

### M1 — The `trader` aggregation: #2 by bytes, #1 by timeouts, and no proposed fix touches it (HIGH)

6 h, `system.query_log`:

| Shape | Calls | Read | Avg rows/call |
|---|---|---|---|
| `trader, sumIf(...)` **bounded** | 749 | **4.28 TiB** | **39,192,429** |
| `trader, sumIf(...)` unbounded | 537 | 569.15 GiB | 13,908,751 |

3 h `ExceptionWhileProcessing`: **290 × Code 159** on the trader shape — more than the coverage probe's 236.

Two things make this important:

1. **The bounded form is the expensive one.** `crates/st-indexer/src/terminal/traders.rs:407-421` introduced `build_trader_agg_sql_bounded` specifically because *"every prod Code-159 timeout in the audited 12 h came from the lifetime-unbounded form."* Adding `block_time >= now() - INTERVAL n DAY` **did not fix it** — the bounded form now reads 39 M rows per call and produces most of the timeouts. The audit quotes the code comment as a closed incident (R5) and does not check whether the fix worked.
2. **`0036` cannot help it.** The projection is `SELECT mint, slot ORDER BY (mint, slot)` — deliberately narrow. The trader aggregation needs `trader`, `side`, `sol_amount_lamports`, `fee_lamports`, `venue`. A covering projection would drag in the 75 GiB `signature` column, which is exactly the cost `0036` refuses to pay.

**Action:** Attribute the shape to its caller; measure whether a `(trader, ...)` projection, a rollup, or a tighter window is the right answer. This is a decision the audit never posed.

### M2 — `bot_notifications (bot_id, mint, created_at DESC)`: a live 7-second query with a wrong code comment (HIGH)

`crates/st-ai/src/st_ai/db/bots_read.py:379-386`:
```sql
SELECT DISTINCT ON (mint) mint, symbol FROM bot_notifications
 WHERE bot_id = $1 AND mint = ANY($2::text[])
   AND symbol IS NOT NULL AND symbol <> ''
 ORDER BY mint, created_at DESC
```
`pg_stat_statements`: **1,516 calls, 7,054 ms mean, 10,694 s total.**

`EXPLAIN`:
```
Unique  (cost=33267.66..33267.67 rows=1)
  -> Sort  (Sort Key: mint, created_at DESC)
    -> Index Scan using idx_bot_notif_user_bot  (cost=0.55..33267.65)
         Index Cond: (bot_id = ...)
         Filter: symbol IS NOT NULL AND mint = ANY(...) AND symbol <> ''
```

`idx_bot_notif_user_bot` is `(user_id, bot_id, created_at DESC)`. This query never filters `user_id`, so `bot_id` is a **non-leading** column: Postgres walks the entire 1.6 M-entry index applying a filter. Cost 33,267 where a seek would be ~10.

The comment directly above the SQL asserts *"the composite index `(user_id, bot_id, created_at DESC)` already covers the scan."* **That is incorrect** — the index is *scanned*, not *seeked*, and the plan proves it.

**Action:** `CREATE INDEX CONCURRENTLY idx_bot_notif_bot_mint ON bot_notifications (bot_id, mint, created_at DESC);` and correct the comment. Selectivity is good (260 users, ~hundreds of bots); write amplification is one index on an insert-mostly table.

### M3 — `bot_notifications (user_id, created_at DESC) WHERE read_at IS NULL`: the shipped cap does not bound the work (HIGH)

`crates/st-db/src/repo_bot_notifications.rs:347-355` caps the unread-by-bot tally at `UNREAD_COUNT_SCAN_CAP = 100`. `pg_stat_statements` still shows **12,956 calls at 1,075 ms mean**.

`EXPLAIN`:
```
GroupAggregate
  -> Sort (Sort Key: capped.bot_id)
    -> Subquery Scan on capped
      -> Limit
        -> Sort  (Sort Key: bot_notifications.created_at DESC)   <-- before the Limit
          -> Index Scan using idx_bot_notif_user_unread
               Index Cond: (user_id = ... AND read_at IS NULL)
```

The planner does not recognise that `idx_bot_notif_user_unread (user_id, read_at, created_at DESC)` already delivers `created_at DESC` order within the `read_at IS NULL` range, so it materialises and sorts every matching row before applying `LIMIT 100`. Measured per-user cardinality: **260 users, max 338,524, avg 6,190, p95 18,994**. For the heaviest user this sorts ~338 k rows to return 100.

**The cap bounds the output, not the work** — which is what the mitigation was for.

**Action:** `CREATE INDEX CONCURRENTLY idx_bot_notif_user_unread_created ON bot_notifications (user_id, created_at DESC) WHERE read_at IS NULL;` A partial index gives the planner an ordered path, removing the `Sort`. Cheap: 99.6 % of the table is unread, so it is not much smaller than the existing index — **measure the size before committing**, and consider dropping `idx_bot_notif_user_unread` if the new one subsumes it.

### M4 — `tracked_wallet_trades` is 48 % of the Postgres database (MEDIUM)

1,743 MB of 3,609 MB — larger than `bot_notifications`, `bot_trades` and `bot_gate_stats` combined. It appears in the audit's 27-table list but never in the retention shortlist and never in the ranking. Any retention conversation that does not start here is not a retention conversation about this database.

### M5 — `ClickHouseQueryTimeouts` and Code 307 are firing and unattributed (MEDIUM)

`ClickHouseQueryTimeouts` firing since 14:23Z — **154 in 15 minutes**. And 3 h of exceptions include **100 × Code 307 (too many bytes)** on a candle query the audit never mentions. These are the user-visible symptom of the read amplification the audit correctly diagnoses; omitting them means the document has no measure of user impact for its own headline finding.

### M6 — The ClickHouse `system` database is 9.88 GiB and has no retention (MEDIUM)

`system` = 9.88 GiB / 282 M rows across 9 tables — 7 % of the hot disk, and ~4× the entire `wt` database the audit rates P1. This team has already had a production incident from ClickHouse system logs filling a disk. It belongs in the inventory and in the retention plan. (`athprobe`, `scratch_cg`, `scratch_ladder` add ~126 MiB of leftover scratch that should simply be dropped.)

### M7 — `0036`'s permanent merge cost is not modelled (MEDIUM)

`0036` lines 128-140 require `deduplicate_merge_projection_mode = 'rebuild'` and state:

> *"`rebuild` is not free: every merge that touches a part now also rebuilds that part's projection… this table merges continuously. WATCH `system.merges` and background pool time for a day after enabling, and be ready to drop the projection if merge throughput suffers."*

The audit's Phase-1 entry reads "risk med, effort 2 h" with no mention of an ongoing cost, no soak period, and no rollback step — even though `0036` supplies one (metadata-only `DROP PROJECTION`, instant). On a table taking ~20 M rows/day while `ClickHouseLowInsertBatchRows` is already firing, added merge work is the one thing that plausibly makes W1 worse.

### M8 — No disaster-recovery, backup, or migration-rollback analysis anywhere (MEDIUM)

Across 25 sections and a risk register there is nothing on: Postgres PITR / restore-time objective; ClickHouse backup (none is visible, and a 191 GiB `pulse.trades` with 153 GiB on Azure Blob has a non-trivial rebuild time); migration rollback; or recovery-after-outage for the money path. For a system whose Postgres is explicitly labelled "**money path**", the absence of an RTO/RPO statement is a larger gap than most of what is in the register.

---

## 8. Revised Recommendation Set

### MUST DO — justified by measurement today

1. **`CREATE INDEX CONCURRENTLY idx_bot_notif_bot_mint ON bot_notifications (bot_id, mint, created_at DESC);`** — fixes a cost-33,267 index walk behind 1,516 calls at 7,054 ms mean (M2). Correct the false comment at `bots_read.py:377`.
2. **`CREATE INDEX CONCURRENTLY idx_bot_notif_user_unread_created ON bot_notifications (user_id, created_at DESC) WHERE read_at IS NULL;`** — removes the `Sort`-before-`Limit` (M3). Check size before/after; consider superseding `idx_bot_notif_user_unread`.
3. **Ship TRE-1850** — drop `bot_tx_attempts_bot_idx` (0 of 64,091 rows match; 6.4 M seq scans). Already in flight.
4. **Ship the sqlx latency histogram** (audit O1) — the only change that would have surfaced items 1 and 2 without a manual audit.
5. **Ship pool gauges on st-api, st-botd, st-ai** — three services, not four.
6. **Correct the audit document itself** for RV-01/02/03 before anyone executes from it. Three void P0/P1 items sit at the top of its action list.

### SHOULD DO

7. **Retention on `tracked_wallet_trades` first**, then `bot_notifications`, `bot_gate_stats`, `portfolio_snapshots`. `bot_notifications` retention is also the durable fix for M3 — it removes the 338 k-row user rather than indexing around them. Requires a product decision on how much tracker history to keep.
8. **`idle_in_transaction_session_timeout = 60s`** — one connection is idle-in-transaction now; §11 records a 113 s lock wait.
9. **Normalise st-indexerd's ad-hoc pools onto `pool.rs`** — for the missing `acquire_timeout`, not for the incident class the audit attributes to it.
10. **Set `command_timeout` on the st-ai asyncpg pool**, plus explicit sizes.
11. **TTL on ClickHouse `system.*`; drop the three scratch databases.**
12. **Drop the three duplicate indexes** — near-zero benefit, near-zero risk.
13. **Add a `ClickHouseQueryTimeouts`-by-shape attribution panel** and a trigger rule.

### MEASURE FIRST

14. **24 h ClickHouse read attribution by `normalized_query_hash`, joined to caller** — the prerequisite for every §17/§18 ranking, and the only way to size `0036` honestly.
15. **`0036`** — after (14), with the corrected benefit (~4.6 TiB / 6 h), a per-partition plan across 466 partitions, a merge-throughput soak, and the rollback step. Not a 2-hour task.
16. **The `trader` aggregation** — attribute, then decide between a `(trader, …)` projection, a rollup, and a tighter window. Do not bundle with `0036`.
17. **`rebuild_counters`** — `0036` recommends repairing `pulse.mint_daily` rather than projecting it (~90 GiB). Evaluate that, separately.
18. **st-api sizing** — decide whether to raise the CPU *request* or `maxReplicas`. If the latter, **6**, per `hpa.yaml:33`. Change the pool size in a separate commit, after the gauges land.
19. **`log_lock_waits`** — audit §11's own `UNKNOWN`. Correct.

### LATER

20. ClickHouse hot-disk plan for 5× (27.1 % today; the audit's derivation is sound).
21. `wt.*` TTL — as a threshold rule at 20 GiB, not a P1 risk (2.51 MiB today).
22. Cache the st-ai model-catalog query (audit's P3; agreed).
23. Insert-batch tuning for W1 — after any `0036` decision, since both affect merges.
24. **Postgres RTO/RPO + ClickHouse backup posture** (M8) — currently unexamined.

### DO NOT DO

25. **Do not act on "ClickHouse 94.5 % memory."** Wrong metric; real figure 14.1 %.
26. **Do not investigate the `mint_daily` gate.** Resolved 14:38:54Z; the mechanism is correct.
27. **Do not open a backfill-eviction RCA**, and do not ship the proposed `>100/h` alert — it would page permanently on healthy behaviour.
28. **Do not raise `maxReplicas` to 8.** Unsupported by throttling data and beyond the documented exit condition of 6.
29. **Do not drop or weaken `idx_mint` on `pulse.trades`.** It prunes 99.08 % of granules; I1 as written invites exactly this.
30. **Do not apply `0036` as a Phase-1 2-hour task**, and do not credit it with `rebuild_counters`' savings.
31. **Do not treat `wt.*` TTL as P1.**
32. **Do not adopt a blanket "no new Postgres indexes" rule.** Replace with: *no index without an `EXPLAIN` showing the plan it fixes.*
33. **Retain the audit's four correct refusals** — no read replica, no sharding, no new cache tier, no further tier upgrade. All independently supported (0.074 concurrent queries, 3.6 GB database, measured cache effectiveness).

---

## 9. Revised Execution Roadmap

Ordered by engineering dependency: **Measure → Diagnose → Low-risk fixes → Validate → Optimise → Scale.**

| Step | Action | Why | Evidence | Dependency | Risk | Success Metric |
|---|---|---|---|---|---|---|
| **0.1** | Correct RV-01/02/03 in the audit document | Three void P0/P1s head its action list | gate resolved 14:38:54Z; evictions `reason=ttl`; RSS 14.1 % | none | none | No void item survives review |
| **0.2** | Capture a 24 h ClickHouse read attribution by `normalized_query_hash` + caller | Current ranking omits the #2 consumer and #1 timeout source | 6 h sample: `trader` = 4.28 TiB, 39.19 M rows/call | none | none | Every shape > 1 %/day named with its caller |
| **0.3** | sqlx latency histogram in `st-db` | No PG p95 exists; §9's tail hid a 7 s query | audit O1 (CONFIRMED) | none | low | p50/p95/p99 by query in Grafana |
| **0.4** | Pool gauges on st-api, st-botd, st-ai | Fleet ~104, only 54 observed | O2, corrected | none | low | All three pools visible |
| **0.5** | Enable `log_lock_waits` | §11's lock holder is `UNKNOWN` | audit §11 | none | low | Holder named in logs |
| **1.1** | `idx_bot_notif_bot_mint (bot_id, mint, created_at DESC)` | cost 33,267 index walk; 1,516 × 7,054 ms | `EXPLAIN` (M2) | 0.3 (to measure the win) | low — `CONCURRENTLY` | mean < 50 ms; plan shows a seek |
| **1.2** | `idx_bot_notif_user_unread_created (user_id, created_at DESC) WHERE read_at IS NULL` | `Sort` before `Limit`; 338 k-row user | `EXPLAIN` (M3) | 0.3 | low — check index size first | `Sort` node gone; mean < 100 ms |
| **1.3** | TRE-1850 — drop `bot_tx_attempts_bot_idx` | 0/64,091 rows match; 6.4 M seq scans | I3 (CONFIRMED) | none | low | seq_scan rate falls |
| **1.4** | `idle_in_transaction_session_timeout = 60s` | one idle-in-txn conn now; 113 s lock wait | §11 + live | 0.5 | low | Setting non-zero |
| **1.5** | Drop the 3 duplicate indexes | confirmed redundant | I2 (CONFIRMED) | none | low | Index count −3 |
| **2.1** | Validate 1.1–1.3 against 0.3's histogram | Prove the fix before optimising further | — | 0.3, 1.1–1.3 | none | p95 improvement attributable |
| **2.2** | `pg_stat_statements_reset()` | Stop the team chasing fixed bugs | §9 (excellent) | **after 2.1** — the reset erases the evidence | none | Fresh baseline |
| **2.3** | Decide st-api sizing: CPU request vs `maxReplicas` (→ 6) | Throttling <0.5 %; comment says 6 | live CPU + `hpa.yaml:33` | 0.4 | med if pool changed | `HpaMaxedOut` clears without a 500 rate rise |
| **2.4** | Pool size change, **separate commit** | `acquire_timeout(5s)` → 500s on burst | RV-19 | 0.4, 2.3 | med | Pool in-use < 60 % at peak |
| **3.1** | From 0.2, decide `0036` scope and the `trader` shape separately | `0036` covers ~29 %, not 56 %; nothing covers `trader` | `0036` lines 88-100 | 0.2 | none | Written decision with sized benefit |
| **3.2** | ClickHouse capacity check before any mutation | Materialisation is a capacity event | disk 27.1 %; timeouts firing | 0.2 | none | Headroom stated |
| **3.3** | Apply `0036`: `MODIFY SETTING` → `ADD PROJECTION` → materialise **newest-first, one partition at a time** | Removes the false-positive floor on the coverage probe | `0036` procedure | **3.1, 3.2** | **med-high** | rows/call < 100 k; `system.merges` stable 24 h; rollback rehearsed |
| **3.4** | Soak: merge throughput + insert batch for 24 h | `rebuild` mode rebuilds on every merge | `0036` lines 133-140 | 3.3 | med | `ClickHouseLowInsertBatchRows` no worse |
| **4.1** | Retention: `tracked_wallet_trades` → `bot_notifications` → `bot_gate_stats` → `portfolio_snapshots` | 1,743 MB = 48 % of DB | measured sizes | product sign-off | **med — destructive** | Growth flattens; no user-visible history loss |
| **4.2** | TTL on ClickHouse `system.*`; drop scratch DBs | 9.88 GiB; prior disk-full precedent | `system.parts` | none | low | `system` bounded |
| **4.3** | Normalise indexer pools; set st-ai `command_timeout` | missing `acquire_timeout` / unbounded query hold | C1/C2, re-scoped | 0.4 | med | Single pool path |
| **5.1** | Insert-batch tuning (W1) | alert firing; parts-bomb precursor | live alert | 3.4 | low | > 2,000 rows/insert |
| **5.2** | ClickHouse hot-disk plan for 5× | 27.1 % → ~77 % at 5× | `system.disks` | 0.2 | — | Written plan |
| **5.3** | Postgres RTO/RPO + ClickHouse backup posture | absent from the audit entirely | M8 | none | — | Documented objectives |

**Key ordering changes vs the original plan:**

- `0036` moves **Phase 1 → 3.3**, behind measurement (0.2) *and* capacity assessment (3.2). The audit ran it before both.
- `pg_stat_statements_reset()` moves **before → after** validation. Resetting first destroys the evidence for steps 1.1–1.2.
- The Postgres index work moves **"DON'T DO" → 1.1/1.2**. It is the best-evidenced, lowest-risk, highest-certainty work available.
- The HPA and pool changes are **split**, and both are gated on the pool gauges.
- Retention leads with `tracked_wallet_trades`, not `bot_notifications`.

---

## 10. Dangerous Recommendations and Their Failure Modes

| Recommendation | Failure mode |
|---|---|
| **`0036` in Phase 1, "2 h, risk med"** | 466 sequential partition mutations against a server already emitting 154 timeouts/15 m. A mutation queue on a loaded MergeTree is the 2026-07-23 parts-bomb / `Code 252` shape the audit itself cites. Underestimating the window means it gets started on a Friday. |
| **`0036` without modelling `deduplicate_merge_projection_mode='rebuild'`** | Every merge on a ~20 M-row/day table also rebuilds the projection. `ClickHouseLowInsertBatchRows` is *already* firing; added merge pressure is the one change that plausibly worsens W1. Mitigation exists (instant `DROP PROJECTION`) but is not in the plan. |
| **I1 as written ("bloom filters cannot prune")** | An engineer could drop `idx_mint` as useless. Measured, that turns a 3,752 ms / 10 M-row query into a >55 s timeout scanning 956 M rows. The source file calls this out as "dangerous". |
| **Alert on `st_indexer_trade_backfill_queue_evictions_total > 100/h`** | Fires immediately and permanently at ~3,046/h of healthy TTL housekeeping. Adds noise to a pager that already carries 32 firing alerts. |
| **"Raise `maxReplicas` 3→8 **and** lower `max_connections` 18→8 in the same commit"** | Two independent changes, one rollback. If the smaller pool causes `acquire_timeout(5s)` exhaustion under burst, st-api returns 500s and the operator cannot tell which half caused it. Also overshoots the documented exit condition of 6. |
| **Acting on "CH memory 94.5 %" by capping query concurrency** | Would throttle the read path to relieve pressure that does not exist (RSS 14.1 %), degrading exactly the queries the audit wants to speed up. |
| **Retention rollout without a data-requirements decision** | `bot_notifications` and `tracked_wallet_trades` are user-visible history. The plan lists "PG retention × 3 tables, risk med, 2 d" with no statement of what is destroyed or who signs off. Deletion is irreversible; this is the only genuinely destructive item on the list. |
| **`pg_stat_statements_reset()` before measuring** | Erases the cumulative evidence that identifies slow shapes. Ordered first in the audit's Phase 0; would have destroyed the evidence for M2 and M3. |

Nothing in the audit recommends batching that breaks ordering or atomicity, retries that duplicate writes, replicas where strong consistency is needed, or caching of stale financial data. On those axes the recommendation set is clean.

---

## 11. Architectural Blind Spots

Areas absent from all 25 sections:

1. **Recovery and DR.** No RTO/RPO for a Postgres explicitly labelled "money path". No ClickHouse backup posture for 231 GiB across two storage tiers. No migration-rollback story beyond the `_sqlx_migrations` orphan-row note in `pool.rs`.
2. **The correctness consequence of W2.** The audit records that a trade can land on-chain and fail to persist, and rates it P2 — but never asks how often it happens, whether a reconciliation job exists, or what a user sees in the gap. That is a financial-consistency question, not a performance one.
3. **User impact of the ClickHouse finding.** 154 timeouts/15 m is the read amplification's user-visible face. The document quantifies TiB and query-hours but never a failed request or a blank chart.
4. **Backpressure across the ClickHouse read path.** The write path's backpressure is analysed well. The read path — where timeouts are actually occurring — has no equivalent analysis: no admission control, no per-shape concurrency budget, no degradation strategy.
5. **The tail-vs-aggregate distinction.** §9 computes an excellent aggregate and draws a conclusion the aggregate cannot support. An idle database with a 7-second query is the normal shape of a latency problem.
6. **Cost.** ClickHouse cold-tier operations are named as the origin of the cost problem, but no figure is attached and no recommendation is sized against it.
7. **Who executes.** Several items require a change window, a product decision, or a supervised multi-day operation. All are given effort estimates as if they were engineering tasks.

---

## 12. Final Verdict

# C — KEEP CORE, REWORK PLAN

**Why not B (approve with improvements):** three of the five headline findings are void, and they are not incidental — they are the basis for three of the five DO NOW items, two of eight risk-register entries, two of the five current bottlenecks, and three appendix rows graded CONFIRMED. A plan whose top-priority list is majority-void needs rework, not improvement.

**Why not D (major rework required):** the core diagnosis is right and was reached by real measurement. ClickHouse read amplification on `pulse.trades` is the dominant load; I reproduced the numbers within a few percent. Postgres is not saturated; I reproduced that too. The refusals — no replica, no shard, no new cache, no tier upgrade — are correct and well-argued, and refusing work is the hardest thing an audit does. §9's warning about cumulative statistics is genuinely excellent and was validated twice in the course of this review. §24's discipline of pairing every threshold with its basis should be adopted as a house standard.

**The pattern behind the errors is a single, correctable one:** the audit confirmed that a number *had a value*, not that the number *meant what it claimed*.

- A gauge read `0` — but it was a warm-up state that resolved on its own 1 h 45 m later.
- A counter read `15,088` — but its labels said `reason=ttl, state=served`.
- `kubectl top` read `94.5 %` — but that metric counts page cache.
- A CPU utilisation read `90 %` — but against a request, with throttling at 0.4 %.
- A dead-tuple ratio read `88.8 %` — of 1,692 tuples.

Every one of these is a *reading* error, not a *reasoning* error, and every one is fixable in an afternoon. The reasoning, where the inputs were right, was sound.

**The document's own strongest section is the one it failed to apply to itself.** §9 warns, correctly and memorably, that a cumulative statistic can send a team to optimise a bug that is already fixed. That is precisely what happened five more times, with instantaneous samples instead of cumulative ones.

**What to do with it:** keep §2, §3, §5, §9, §11, §12, §15, §24, and the "where the database is not at fault" table close to verbatim. Correct §1, §7, §8's mechanism, §10's arithmetic, §13's D3, §14's B1, §16's percentage, §17, §18, §19, §20, §22, §23, and §25. Add the `trader` aggregation, the two `bot_notifications` indexes, `tracked_wallet_trades`' true size, the ClickHouse `system` database, the projection's merge cost, and a DR posture.

After those changes this becomes a strong document. It is not one yet, and it should not be executed from in its current form.

---

*All figures in this review were measured on 2026-08-31 between 14:40 and 14:52 UTC against `franktrench-production` and the production Supabase instance, read-only. Where a claim could not be established from the repository or a measurement, it is marked **UNKNOWN — runtime measurement required** rather than inferred. No production state was modified.*
