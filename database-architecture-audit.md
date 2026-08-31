# Database Architecture Audit — Solana Terminal

**Date:** 2026-08-31
**Scope:** Entire solana-terminal codebase + live production measurement
**Method:** 5 parallel code investigations (storage map, write paths, read paths, schema/index/retention, observability/config) cross-checked against live Postgres, ClickHouse, Redis and Prometheus.
**Constraint:** Investigation only. No code, schema, migration or config was changed.

Every finding is tagged:

- **CONFIRMED** — proven by code, configuration, or direct measurement
- **LIKELY** — strongly indicated, needs runtime confirmation
- **UNKNOWN** — not determinable from the repo; requires instrumentation

---

## 1. Executive Summary

**The database problem is not Postgres. It is ClickHouse read amplification — and the fix for it is a file that already exists in the repo and was never applied.**

| | Postgres | ClickHouse |
|---|---|---|
| Size | 3.0 GB | **231 GiB** (153 cold / 78 hot) |
| Load | 202 q/s, **97 ms busy per second** | **~17 TiB, ~240 billion rows per 6 h** |
| Saturation | 19 % connections, **0.097 concurrent queries** | **23,199 Mi / 24 Gi memory (94.5 %)** |
| Verdict | idle | the real system of load |

Five things matter, in order:

1. **`0036_trades_mint_slot_projection.sql` was never applied.** `pulse.trades` is `ORDER BY (slot, signature, event_index)` but the dominant queries filter by `mint`. Its sibling `0037` (creates/creator projection) **was** applied and is materialised — one landed, the more important one did not.
2. **The `mint_daily` rollup that exists to avoid those scans is gated shut.** `st_indexer_mint_daily_gate_open = 0`; `StIndexerdMintDailyGateClosed` firing. It fails closed on every restart.
3. **st-api is capped at 3 pods by a stale relief valve.** The cap's own comment says raise it "once the DB can feed them" — the tier upgrade it was waiting for happened on 2026-08-30.
4. **Postgres is ~40× over-provisioned on connections and largely unobserved** — 4 of 5 services export no pool metrics.
5. **Nothing in Postgres has retention.** 27+ append-only tables; exactly one prune job in the whole schema.

**The database is responsible for far less user-visible latency than it appears.**
`ingest_lag p95 = 2,416 ms` vs `publish_lag p95 = 23 ms` — market-data delay is **upstream of us**, not in our writes or reads.

---

## 2. Current Database Architecture

**CONFIRMED.** Four stores. No read replicas, no sharding, no Postgres partitioning.

```
Solana → LaserStream / gRPC
              │
              ▼
       st-indexerd  (singleton, Redis leader-locked, epoch-fenced)
       ├── in-RAM TokenRegistry (600k cards, 7-day evict)
       ├── ClickHouse  pulse.* / wt.*        [WRITE owner]
       ├── Redis pub/sub ──► st-ws-server ──► frontend
       └── own public HTTP API (/terminal/*, /discover/*)  ← 2nd read surface

st-api (3 pods, HPA max 3)
       ├── Postgres  (Supabase Large, :6543 PgBouncer, transaction mode)
       ├── ClickHouse (read-only over reqwest HTTP)
       └── Redis (cache + Streams botcmd:{region})

st-botd (singleton) ── Postgres (own pool) + Redis Streams consumer
st-ai   (Python)    ── Postgres direct (asyncpg); ClickHouse only via st-api seam
st-ws-server        ── Redis only; NO Postgres connection at all
```

Load-bearing facts, all **CONFIRMED**:

- st-api and st-indexer **share zero Rust code**. They integrate only through Redis and shared stores.
- st-indexerd serves **its own public HTTP API** (`crates/st-indexer/src/http_server.rs:2719-2752`) — a second latency-critical read surface that most architecture summaries undercount.
- Migrations run on a **dedicated direct connection** (`:5432`), never the pooler — a fix from the 2026-07-10 stranded-advisory-lock outage.

---

## 3. Complete Data Flow

**Write path.** Solana event → parser (47 `try_send` call sites in `bin/st-indexerd.rs`) → in-RAM registry update + bounded channel send → single writer task → batched ClickHouse insert.

The hot path performs **zero DB round trips**. A full channel drops the row and marks the slot for the gap healer rather than blocking ingestion (`persistence/clickhouse.rs:16-25`). This is a genuinely good design and should not be changed.

**Read path.** Frontend → st-api (Postgres + ClickHouse over HTTP) **and** → st-indexerd (`/terminal/*`, ClickHouse direct), fronted by a 64 MB candle ring and a 2,000-room manager.

---

## 4. Database Inventory

| Store | Purpose | Volume | Criticality | Retention |
|---|---|---|---|---|
| Postgres (Supabase Large) | System of record: users, bots, trades, money | 3.0 GB, 89 tables | **money path** | **1 prune job total** |
| ClickHouse `pulse` / `wt` | Market events, candles, rollups | 231 GiB; `trades` 1.2 B rows | market data | TTL on 8 tables; all `wt.*` **none** |
| Redis | Bus + Streams + cache + leader lock | 409 MB / 1.95 GB, 6,862 ops/s | control plane | TTL'd keys; `noeviction` |
| Azure Blob (CH cold tier) | Partitions ≥ 60 days | 153 GiB | archival | **never deleted** |

Postgres compute: **Large** (2 dedicated vCPU, 8 GB, 160 `max_connections`, 800 pooler clients) since 2026-08-30.

---

## 5. Write-Path Analysis

**CONFIRMED — this is the strongest part of the system.**

| Path | Batching | Idempotent | Backpressure |
|---|---|---|---|
| `pulse.trades` | 5,000 rows / 1,000 ms, single writer | ReplacingMergeTree + dedup token | bounded 100k channel; drop → gap-heal |
| `tracked_wallet_trades` | one `UNNEST` per tx | `ON CONFLICT` | `TRADE_DB_CONCURRENCY = 4` semaphore |
| wallet meta | 2 statements per 2 s window | `ON CONFLICT` | buffer retained on failure |
| `bot_gate_stats` | 60 s flush from in-RAM deltas | upsert | — |

### W1 — Insert batches below target (P2, CONFIRMED)

Average insert batch is **697 rows**, under the 1,000-row alert threshold (`ClickHouseLowInsertBatchRows` firing). The 1 s `max_batch_age` fires before the 5,000-row `batch_size` fills, because 638 rows/s spread across ~13 tables gives each lane a fraction. Parts/partition is 293 against a 1,500 guard.

Not urgent, but this is the precursor mechanism of the **34-hour ingest outage of 2026-07-23** (parts bomb, `Code 252`).

### W2 — Trade recording is four non-transactional writes (P2, CONFIRMED)

`record_trade` writes `trades`, positions, `fee_ledger` and `trade_audit` as four separate round trips after the on-chain fill. The `trades` insert has no `ON CONFLICT` and no retry. The code acknowledges the gap:

> `"trade recorded on-chain but DB insert failed — reconciliation needed"` — `crates/st-engine/src/trade_service.rs:1050`

### Non-finding worth stating

**No transaction anywhere in the workspace spans a non-DB await.** Verified across every `st-db` repo module. That is unusual and correct.

---

## 6. Read-Path Analysis

### R1 — The dominant cost in the entire system (P0, CONFIRMED)

```sql
SELECT min(slot), max(slot), count() FROM pulse.trades WHERE mint = ?
```

- **7,766 calls / 6 h, 11.7 million rows read per call, 543 ms average**
- Sibling `count / countIf / sum` shape: 7,258 calls, 11.8 M rows, 904 ms
- Together: **~8.7 TiB read per 6 hours**
- No `block_time` bound → scans all **466 day-partitions** (2024-08-20 → today), reaching into Azure Blob

The codebase quantifies this itself (`crates/st-indexer/src/mint_daily.rs:1-22`, measured on prod 2026-08-01):

| Caller | Calls / 24 h | Query-hours / day |
|---|---|---|
| `coverage()` | 1,414 | 10.0 |
| `min(slot)` fallback | 5,341 | **39.8** |
| `rebuild_counters()` | 1,626 | 31.3 |

> *"Roughly 81 of the ~328 daily query-hours."*

Caller: `crates/st-indexer/src/trade_backfill.rs:1906` (rollup coverage probe, falls back when the rollup returns `None`).

### R2 — OFFSET pagination (P2, CONFIRMED)

- `/trades` default path (no cursor): `crates/st-db/src/repo_trades.rs:199,214` — kept for backward compatibility
- `/admin/accounting/user-ledger`: `crates/st-db/src/repo_accounting.rs:172-238` — a 5-CTE full-table aggregate re-run per page view

### R3 — Queries with no LIMIT (P3, CONFIRMED)

~20 list queries bounded only by per-user cardinality assumption: `repo_trackers`, `repo_alerts`, `repo_bots`, `repo_orders`, `repo_positions`, `repo_copytrade`. None individually dangerous today; none has a backstop.

### R4 — N+1 (P3, CONFIRMED)

`crates/st-api/src/portfolio_pnl.rs:449-470` — one query per active user per 2 s tick, mitigated by a 15 s TTL cache.

### R5 — Documented ClickHouse read incident (CONFIRMED)

> *"every prod Code-159 timeout in the audited 12 h came from the lifetime-unbounded form of this query on long-history mints"* — `crates/st-indexer/src/terminal/traders.rs:412-414`

---

## 7. Schema Audit

**CONFIRMED.** 89 Postgres tables. **Zero `DROP TABLE` ever.** **No partitioning.** **No `pg_cron`.**

### S1 — Tables with no index beyond the PK (P1)

`tokens`, `sniper_configs`, `user_ai_memory`, `wallet_balances`, `bot_sell_claims`, `bot_sweeps`, `kol_wallets`, `sol_usd_hourly`, `sol_usd_minute`, `wallet_deposit_cursor`, `user_quest_awards`, `rakeback_accruals_usdc_quarantine`, `admin_users`, `dca_leg_settlements`, `wallet_token_snapshots`, `wallet_token_accounts`, `pf_aggregator_state`, `pf_oracle`, `system_flags`.

Two are documented deliberate design decisions (`wallet_token_accounts`, `wallet_token_snapshots` — *"an unused index is pure write cost on a table the stream writes to on every trade"*). The rest are unexamined.

### S2 — Hot-update tables with extreme dead-tuple ratios (P2, measured live)

| Table | Live rows | Updates | Dead % |
|---|---|---|---|
| `wallet_balances` | 555 | **111 M** | **88.8 %** |
| `tracked_wallets` | 633 | **20.6 M** | **83.4 %** |
| `bot_tx_attempts` | 64,038 | 64 k | 14.0 % (+ **6.4 M seq scans**) |
| `tracked_wallet_trades` | 1.84 M | 6.0 M | 10.0 % |

---

## 8. Index Audit

### I1 — The headline finding (P0, CONFIRMED)

`pulse.trades` carries bloom-filter skip indexes on `mint` and `trader` (`GRANULARITY 4`), but **they cannot prune**: trades arrive interleaved by slot, so nearly every granule contains a row for any active mint. The sort key and the filter column are orthogonal.

`migrations/clickhouse/0036_trades_mint_slot_projection.sql` exists to fix exactly this and **contains zero executable SQL — it is a comment-only runbook file.**

Verified live against production:

| Table | Projection |
|---|---|
| `pulse.creates` | `PROJECTION p_by_creator` — **materialised**, 155.72 MiB, 7 parts, 2,684,050 rows |
| `pulse.trades` | **none** |

So `0037` was hand-run and `0036` was not. This asymmetry is the single highest-value finding in the audit.

### I2 — Redundant indexes (P3, CONFIRMED)

Three exact duplicates, each a `UNIQUE` constraint plus a redundant plain index created a few lines later in the same migration, never dropped:

- `users.wallet_address` — `20260405_000001_initial_schema.sql:10` vs `:15`
- `referrals.code` — `:114` vs `:118`
- `privy_wallets.address` — `20260416000001_privy_wallets.sql:21` vs `:25`

Plus 5 composite-prefix redundancies: `trades.user_id`, `copy_targets.user_id`, `portfolio_snapshots.user_id`, `tracked_wallets.user_id`, `tracked_wallet_trades.tracked_wallet_id`.

### I3 — An index that can never be used (P2, CONFIRMED)

`bot_tx_attempts_bot_idx` is partial on `cost_lamports > 0`, and **zero rows satisfy that predicate** — the column is never populated. Result: 6.4 M sequential scans of a 64 k-row table. Tracked as TRE-1850; PR in flight.

---

## 9. Query Performance Audit

### The measurement trap

**`pg_stat_statements` is cumulative since 2026-05-22 and actively misleads.** Its #1 entry — 74.8 % of all database time — is the `tracked_wallet_trades user + mint` query, which was **already fixed** by the 2026-08-25 index. A 19-second delta measurement shows it now runs at **~1 ms**.

Any audit reading those totals naively will spend its effort on a solved bug. **Reset the stats.**

### Live workload (delta-measured, 19 s window)

- 3,856 queries → **202 q/s**
- 1,847 ms execution → **97 ms of DB busy-time per second**
- By Little's Law: **0.097 average concurrent connections**

---

## 10. Connection Pool Audit

**CONFIRMED.** Apps use `:6543` (pooler); migrations use `:5432` (direct). That split is correct and documented.

| Service | Pods | Max/pod | Total | Min held | Origin |
|---|---|---|---|---|---|
| st-api | 3 | 18 | 54 | 18 | chosen (`st-api.yaml:167-170`) |
| st-ws-server | 3 | 20 | 60 | 15 | **library default** |
| st-botd | 1 | 20 | 20 | 5 | **library default** |
| st-indexerd | 1 | 6 ad-hoc pools of 1–2 | ~10 | — | **bypasses `pool.rs`** |
| st-ai | 1 | 10 | 10 | 10 | **asyncpg default** |
| **Total** | **9** | | **~164** | **53** | vs **800** pooler / **157** usable direct |

### C1 — st-indexerd bypasses the pooler-safety settings (P1, CONFIRMED)

Six ad-hoc `PgPoolOptions` at `bin/st-indexerd.rs:985, 9168, 9214, 9252, 9429, 9470`. Five set **no `acquire_timeout`, no `statement_cache_capacity(0)`** — exactly the settings `pool.rs` documents as mandatory against PgBouncer transaction mode. Same class as the **2026-08-01 `search_path` poisoning incident**.

### C2 — st-ai asyncpg pool is unconfigured (P1, CONFIRMED)

`create_pool(settings.st_ai_database_url)` passes no `min_size`, `max_size` or `command_timeout` → library defaults (10/10, no timeout). Its own manifest flags this: *"UNVERIFIED AGAINST asyncpg"* (`k8s/frankfurt/apps/st-ai.yaml:71-86`).

### Non-finding

In-use connections measured at **4 / 0 / 0** across st-api pods; 24 h peak 22 % of one pod's pool. Connections are not scarce. Provisioning exceeds peak demand ~40× and average demand ~1,700×.

---

## 11. Transaction + Locking Audit

Measured before remediation:

| Statement | Calls | Mean | Max |
|---|---|---|---|
| `SELECT state FROM bots … FOR UPDATE` | 332 | 1,855 ms | **113,775 ms** |
| `SELECT config, … FROM bots … FOR UPDATE` | 343 | 1,731 ms | 102,075 ms |
| `SELECT $3 FROM bots … FOR UPDATE` (uncontended) | 34 | **0.1 ms** | 0 ms |
| `pg_advisory_xact_lock` | 2,778 | **24.3 ms** | 36,971 ms |

The uncontended control row proves the lock itself is free; everything above it is waiting. The advisory lock is cheap, so the long waits are on a `bots` row held by a path that **never took the advisory lock**.

`SET LOCAL lock_timeout = '5s'` + `AppError::Busy` (HTTP 409) shipped as TRE-1852. **`idle_in_transaction_session_timeout` is still 0** — a dead client can hold a `bots` row lock indefinitely.

---

## 12. Batch / Bulk Write Audit

Already strong. `UNNEST` batching is used in exactly the paths that used to be N-round-trips-per-fan-out. ClickHouse uses native multi-row RowBinary inserts. The only gap is W1 (697-row batches).

---

## 13. Retention + Storage Audit

### D1 — Postgres has one retention job in the entire schema (P1, CONFIRMED)

`user_volume_daily`, pruned every 6 h (`crates/st-api/src/tier_job.rs:28-56`). Two other prune functions exist with **zero callers**: `repo_provider_health.rs:68`, `repo_wallet_holdings.rs:279`.

**27+ tables grow forever:** `access_logs`, `trade_audit`, `admin_audit`, `bot_config_history`, `runtime_config_audit`, `order_events`, `bot_notifications` (**112,446 rows/day**), `bot_gate_stats`, `bot_trade_failures`, `ai_interactions`, `ai_sessions`, `portfolio_snapshots`, `bot_tx_attempts`, all `pf_*`, `trades`, `bot_trades`, `fee_ledger`, `wallet_deposits`, `x_events`, `rakeback_*`, `referral_earnings`, `tracked_wallet_trades`, `benchmark_*`.

The repo self-reports this for one table: *"There is no retention policy on this table yet; it is worth one when the row count starts mattering."* — `docs/architecture/st-db.md:3091`

### D2 — ClickHouse tiers but never deletes (P1, CONFIRMED)

`pulse.trades` TTL is `block_time + 60 days TO VOLUME 'cold'`. 466 day-partitions retained (2 years). Every unbounded `WHERE mint = ?` scan therefore reaches **Azure Blob** — which is where the cold-storage operation cost originates.

Growth: **~3 GiB/day, ~20 M rows/day** for `trades`.

### D3 — `wt.*` has no TTL at all (P2, CONFIRMED)

All 13 `wt.*` tables (`fills`, `flows`, `user_feed`, `holdings`, …) carry no TTL clause, partitioned by `intDiv(slot, 216000)` — unbounded bucket count. Structurally the fastest unbounded growth in the schema.

### D4 — Cold-tier rules not applied (P3, CONFIRMED)

`CH_COLD_RETENTION` is **unset in production**, so the `0021` cold-tier DDL for `holder_snapshots` / `cohorts` / `coverage` / `exports` is not in effect.

---

## 14. Backfill + Migration Audit

Backfills are unusually well-bounded: leaky-bucket RPC limiter (~145 RPS), one-partition-at-a-time staging via Null-engine tables, `TRADE_BACKFILL_MAX_INFLIGHT=1` capped after a saturation incident, `MAX_SHARDS` clamped to 16.

### B1 — Backfill queue is dropping work (P1, CONFIRMED)

**`st_indexer_trade_backfill_queue_evictions_total` = 15,088 in 6 hours** (~0.7/s). Queue depth is 0, so this is eviction under cap, not backlog. **No alert covers it.** Needs root-cause explanation.

### B2 — ClickHouse migrations have no ledger (P1, CONFIRMED)

`ensure_schema` re-applies every bundled `.sql` at **every boot**, and several are `ALTER TABLE … MODIFY QUERY` on materialized views. An **older image actively reverts** newer DDL rather than merely lagging. Guarded by `scripts/check-schema-not-behind.sh` after the 2026-08-06/07 candle-MV revert incident.

Three files in `migrations/clickhouse/` (`0028`, `0036`, `0037`) are **comment-only runbooks**, not executable migrations. Reading the directory listing alone would wrongly suggest they are applied schema state.

---

## 15. Caching Audit

**This is the best-engineered part of the system. Do not add caching.**

| Cache | Bound | Invalidation | Measured effect |
|---|---|---|---|
| Candle RAM ring | 64 MB, byte-LRU | 90 s settle fence; mutable tail never cached | p99 **123 ms → 17 ms**, 10.7× fewer bytes |
| Terminal RoomManager | 2,000 rooms | LRU, never evicts viewer-pinned | ClickHouse cost paid once per room, not per viewer |
| Wallet chain cache | Redis | logical 15/30 s, physical 4× | serves stale on RPC outage rather than erroring |
| Portfolio position cache | in-process | 15 s TTL | mitigates the R4 N+1 |

**The one gap (P3):** `st-ai` re-runs a 5-table catalog JOIN **per chat turn** with no cache (`crates/st-ai/src/st_ai/db/catalog.py:166-220`), and again in `resolve_summariser_model`.

---

## 16. Database Observability Audit

### O1 — No Postgres query-latency metric exists anywhere (P1, CONFIRMED)

- No `sqlx` latency histogram
- **Zero `#[tracing::instrument]` in `crates/st-db`** — no DB spans, despite Tempo being wired into 4 binaries
- No `log_min_duration_statement` anywhere in the repo

**You cannot currently answer "what is our DB p95?"** Slow-query detection is retrospective and manual.

### O2 — Pool metrics cover 33 % of connections (P1, CONFIRMED)

`db_pool_connections_{open,idle,max}` is exported by **st-api only**. st-botd, st-indexerd and st-ai all hold Postgres pools and export nothing. The `DbPoolSaturated` alert therefore watches **54 of ~164** connections. st-ws-server has the largest pool in the fleet (60) and holds no Postgres connection at all — its 60 is pure phantom budget.

### Strengths

~35 ClickHouse alerts, 9 Redis alerts, PSI coverage, per-table freshness alerts, and **18 documented incidents** with root causes recorded in code comments and `docs/incidents/`. ClickHouse alerting is genuinely excellent and was clearly built from real outages.

---

## 17. Current Bottlenecks (ranked)

1. **ClickHouse read amplification** — 11.7 M rows per mint probe. Root cause: sort key ⊥ filter column; the fix exists and is unapplied.
2. **st-api CPU capped at 3 pods** — 90 % vs a 65 % target, `HpaMaxedOut` firing, cap rationale obsolete.
3. **ClickHouse memory at 94.5 %** of its 24 Gi limit.
4. **`mint_daily` gate closed** — routes every counter rebuild to the expensive fallback.
5. **Not bottlenecks:** Postgres, connection capacity, Redis, WebSocket publish.

---

## 18. Likely Future Bottlenecks

| Scale | First wall | Why | Revealing metric |
|---|---|---|---|
| 2× | ClickHouse memory | already 94.5 % | `ClickHouseMemoryNearCap` |
| **5×** | **CH hot disk** | 78 GiB hot → ~390 GiB of 503 GiB (77 %) | `node_filesystem_avail_bytes` |
| 10× | **CH hot disk overflows** | ~780 GiB > 503 GiB | same |
| 10× | PG connections | 164 → ~500 of 800 pooler | pool gauges (missing) |
| 20× | PG write throughput | `bot_notifications` 112 k/day → 2.2 M/day | **UNKNOWN — must measure** |

---

## 19. Risk Register

| # | Risk | Severity | Likelihood | Mitigation |
|---|---|---|---|---|
| 1 | ClickHouse OOM at 94.5 % memory | P0 | Medium | raise limit or cap query concurrency |
| 2 | `wt.*` unbounded growth, no TTL | P1 | High (slow) | add TTL before 20 GiB |
| 3 | st-indexerd ad-hoc pools → `search_path` poisoning class | P1 | Low / severe | normalise onto `pool.rs` |
| 4 | Redis `noeviction` → write failures at cap | P1 | Low | repeat of 2026-08-11; alerts exist |
| 5 | No PG latency metric → next regression invisible | P1 | High | Phase 0 histogram |
| 6 | Backfill evictions dropping work | P1 | **Occurring now** | RCA required |
| 7 | Unbounded PG tables | P2 | Certain | retention on top 3 |
| 8 | CH migrations revert on old image | P2 | Low | guard exists |

---

## 20. Measurement / SLO Framework

| Metric | Current | Target | Warn | Critical | Source |
|---|---|---|---|---|---|
| PG query p95 | **UNKNOWN — MUST MEASURE** | < 50 ms | 100 ms | 500 ms | needs sqlx histogram |
| PG connections | 31 / 160 (19 %) | < 50 % | 70 % | 85 % | `pg_stat_activity` |
| Pool in-use (fleet) | 4 / 54 (st-api only) | < 60 % | 70 % | 85 % | needs 4 exporters |
| CH memory | **23,199 / 24,576 Mi (94.5 %)** | < 80 % | 85 % | 92 % | container metric |
| CH rows read per query | **11.7 M** (mint probe) | < 100 k | 1 M | 10 M | `system.query_log` |
| CH hot disk | 136 / 503 GiB (27 %) | < 60 % | 70 % | 85 % | `system.disks` |
| CH parts per partition | 293 | < 500 | 1,000 | 1,500 | existing alert |
| Insert batch rows | **697** | > 2,000 | < 1,000 | < 500 | existing alert |
| Ingest lag p95 | **2,416 ms** | < 1,000 ms | 3 s | 10 s | existing |
| Publish lag p95 | 23 ms | < 100 ms | 250 ms | 1 s | existing |
| Backfill evictions | **15,088 / 6 h** | 0 | > 100/h | > 1,000/h | **NO ALERT** |
| `mint_daily` gate | **0 (closed)** | 1 | 0 for 1 h | 0 for 6 h | existing |
| PG storage growth | ~0.4 GB/mo | — | 2 GB/mo | 5 GB/mo | needs tracking |
| CH storage growth | **3 GiB/day** | — | 6 GiB/day | 10 GiB/day | `system.parts` |
| Deadlocks | 2,462 cumulative; 0 in 24 h | 0 | > 1/h | > 10/h | `pg_stat_database` |
| Redis memory | 409 MB / 1.95 GB (21 %) | < 60 % | 70 % | 85 % | existing |
| Lock wait p95 | **UNKNOWN — MUST MEASURE** | < 50 ms | 500 ms | 3 s | needs `log_lock_waits` |

---

## 21. Recommended Target Architecture

**The current architecture is close to right. Add three things; remove nothing.**

| Change | Why | When | Downside |
|---|---|---|---|
| Apply `0036` projection on `pulse.trades` | Removes the 11.7 M-row scan | **now** | ~15 % storage on trades, slower merges |
| Postgres retention on 2–3 tables | 27 tables grow forever | now | none |
| Pool gauges on 4 services + PG latency histogram | 67 % of connections invisible | now | none |
| **No read replica** | PG runs at 0.097 concurrency | only if PG CPU > 50 % sustained | cost, replication lag |
| **No sharding** | 3 GB database | — | — |
| **No new cache tier** | existing caching is excellent | — | — |
| **No further tier upgrade** | Large is 19 % utilised | — | — |

---

## 22. DO NOW / DO LATER / DON'T DO

### DO NOW

1. **Raise st-api `maxReplicas` 3 → 8 and lower `max_connections` 18 → 8 in the same commit.** The cap's own documented exit condition is satisfied. Fleet total moves 164 → 174 against an 800 ceiling — further from the limit, not closer.
2. **Apply `0036_trades_mint_slot_projection.sql`** per `docs/architecture/clickhouse-projection-runbook.md`. Directly targets ~8.7 TiB per 6 h.
3. **Investigate the closed `mint_daily` gate.** All backfill-gap gauges read 0; `fee_model_current = 0` is the likely blocker.
4. **`SELECT pg_stat_statements_reset();`** — one minute, stops the whole team chasing a fixed bug.
5. **Explain the 15,088 backfill evictions.**

### DO LATER (threshold-triggered)

6. Retention on `bot_notifications`, `bot_gate_stats`, `portfolio_snapshots` — when any exceeds 5 GB.
7. Pool gauges on 4 services + PG latency histogram — before the next scale-up.
8. `wt.*` TTL — when the `wt` database exceeds 20 GiB.
9. Normalise st-indexerd's 6 ad-hoc pools onto `pool.rs`.
10. `idle_in_transaction_session_timeout = 60s`.
11. Drop the 3 duplicate indexes.
12. Cache the st-ai model-catalog query.

### DON'T DO

- **Don't add a read replica.** Postgres runs 0.097 concurrent queries. A replica adds lag and cost to solve nothing.
- **Don't shard.** The database is 3 GB.
- **Don't add caching.** The candle ring and room manager are the best-engineered components in the system.
- **Don't upgrade the Supabase tier again.** It was upgraded on 2026-08-30 and is 19 % utilised.
- **Don't add Postgres indexes** beyond TRE-1849/1850/1851 already in flight. Measure first.
- **Don't autoscale connection pools at runtime.** The bound *is* the admission control — Postgres has none of its own.
- **Don't delete ClickHouse cold data.** Tiering is correct; the problem is queries reaching into it, not that it exists.

---

## 23. Phased Execution Plan

| Phase | Task | Priority | Evidence | Expected impact | Risk | Effort | Success metric |
|---|---|---|---|---|---|---|---|
| **0 — Measure** | Reset `pg_stat_statements` | P1 | totals since 2026-05-22 | true baseline | none | 1 min | fresh stats |
| 0 | PG latency histogram in `st-db` | P1 | O1 | first-ever DB p95 | low | 1 d | p95 in Grafana |
| 0 | Pool gauges × 4 services | P1 | O2 | 164 vs 54 covered | low | 0.5 d | all pools visible |
| 0 | Enable `log_lock_waits` | P2 | §11 | names the lock holder | low | 15 min | waits in logs |
| **1 — Immediate** | HPA 3→8 + pool 18→8 | **P0** | `hpa.yaml:26-33` | unblocks CPU cap | low | 30 min | `HpaMaxedOut` clears |
| 1 | Apply `0036` projection | **P0** | I1 | ~8.7 TiB / 6 h | med | 2 h | rows/call < 100 k |
| 1 | Reopen `mint_daily` gate | P0 | gate = 0, firing | 81 query-h/day | med | 1 d | `gate_open = 1` |
| 1 | Backfill eviction RCA | P1 | B1 | data completeness | low | 0.5 d | evictions → 0 |
| **2 — Query/schema** | TRE-1849/1850/1851/1852 | P1 | in flight | PG tail latency | low | done | merged |
| 2 | Insert batch tuning | P2 | W1 | parts pressure | low | 2 h | > 2,000 rows/insert |
| 2 | Drop 3 duplicate indexes | P3 | I2 | write cost | low | 1 h | index count −3 |
| **3 — Lifecycle** | PG retention × 3 tables | P1 | D1 | bounded growth | med | 2 d | tables stop growing |
| 3 | `wt.*` TTL | P2 | D3 | CH growth | med | 1 d | TTL present |
| 3 | Decide `CH_COLD_RETENTION` | P3 | D4 | cold tiering | low | 2 h | explicit decision |
| **4 — Architecture** | Normalise indexer pools | P1 | C1 | removes incident class | med | 1 d | single pool path |
| 4 | `idle_in_transaction_timeout` | P2 | §11 | lock safety | low | 15 min | set |
| 4 | Configure asyncpg pool | P1 | C2 | removes unknown | low | 2 h | explicit sizes |
| **5 — Scale prep** | CH memory headroom | P1 | 94.5 % | OOM risk | med | — | < 80 % |
| 5 | CH disk plan for 5× | P1 | §18 | capacity wall | — | — | written plan |

---

## 24. Scaling Trigger Rules

Each threshold is derived from a measured value, not invented.

- **CH rows-read per query > 1 M sustained 1 h** → a sort-key/filter mismatch has returned.
  *Basis: 11.7 M measured today; < 100 k expected after the projection.*
- **CH memory > 85 % for 15 min** → raise the limit or cap query concurrency.
  *Basis: 94.5 % today.*
- **CH hot disk > 70 %** → shorten the 60-day TTL or grow the disk.
  *Basis: 27 % today; 5× traffic ≈ 77 %.*
- **PG pool in-use > 70 % for 5 min** → raise the budget **or** cut query hold time.
  *Basis: existing alert fires at 85 %; peak observed 22 %.*
- **PG client connections > 400 of 800 pooler** → re-derive per-pod budgets from `maxReplicas`.
- **PG p95 > 100 ms for 10 min** → investigate.
  **BASELINE REQUIRED — cannot be set until Phase 0 ships the histogram.**
- **Any single PG table > 5 GB** → retention required.
  *Basis: whole database is 3 GB today.*
- **Ingest lag p95 > 3 s while `ingest_queue_depth = 0`** → the problem is **upstream**, not ours.
  *Basis: 2,416 ms with depth 0 today.*
- **Ingest lag high AND queue depth > 0** → then it is ours.
- **Insert batch < 500 rows for 15 min** → parts-bomb precursor; check lane batching.
  *Basis: 697 today, 1,000 alert threshold, 293/1,500 parts.*

---

## 25. Final Prioritized Action List

1. **Raise the HPA cap and lower the per-pod pool** — unblocks production today; the precondition is already met.
2. **Apply the `0036` projection** — the largest single load reduction available anywhere in the system.
3. **Reopen the `mint_daily` gate** — 81 query-hours/day.
4. **Reset `pg_stat_statements`** — one minute; stops the team optimising a bug that is already fixed.
5. **Explain the 15,088 backfill evictions** — work is being silently dropped.
6. **Add the PG latency histogram and 4 pool exporters** — you cannot manage what you cannot see.
7. **Ship TRE-1849 / 1850 / 1851 / 1852** (in flight).
8. **Retention on the three fastest-growing Postgres tables.**
9. **Normalise st-indexerd's ad-hoc pools** onto `pool.rs`.
10. **Plan ClickHouse memory and disk for 5×.**

---

## Where the database is *not* at fault

Stated explicitly, because effort is currently at risk of going to the wrong layer:

| Symptom | Actually caused by |
|---|---|
| Market-data freshness (2.4 s) | **Upstream Solana delivery** — publish lag is 23 ms, queue depth 0, never saturated |
| WebSocket delivery | **Not the DB** — st-ws-server holds no Postgres connection at all |
| st-api 500s under load | **CPU saturation at the HPA cap**, not DB capacity |
| API latency generally | Fine outside `/trades` and the notification endpoints |
| Connection capacity | 40× headroom |

Directing capacity work at Postgres would be optimising the one component in the system with the most headroom.

---

## Appendix — Confirmation status of key claims

| Claim | Status | Source |
|---|---|---|
| `pulse.trades` has no projection; `creates` does | **CONFIRMED** | `system.tables`, `system.projection_parts` |
| `mint_daily` gate closed, alert firing | **CONFIRMED** | Prometheus `ALERTS`, gauge = 0 |
| 11.7 M rows/call on the mint probe | **CONFIRMED** | `system.query_log`, 6 h window |
| PG at 0.097 concurrent queries | **CONFIRMED** | `pg_stat_statements` delta, 19 s |
| CH memory 94.5 % | **CONFIRMED** | `kubectl top pod` |
| HPA cap rationale obsolete | **CONFIRMED** | `hpa.yaml:26-33` + tier upgrade 2026-08-30 |
| 15,088 backfill evictions / 6 h | **CONFIRMED** | Prometheus counter |
| 27+ PG tables without retention | **CONFIRMED** | full migration sweep + `grep DELETE FROM` |
| Backfill eviction root cause | **UNKNOWN** | requires code trace + runtime |
| PG query p95 | **UNKNOWN** | no metric exists |
| Lock-holder identity (§11) | **UNKNOWN** | requires `log_lock_waits` |
| PG write ceiling at 20× | **UNKNOWN** | requires load test |
| `provider_health` truly unused | **LIKELY** | no callers in repo; external caller not excludable |
